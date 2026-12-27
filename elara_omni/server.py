"""ELARA Omni Host HTTP + SSE Server (Desktop Web + LAN Mobile App Remote Backend)."""

from __future__ import annotations

import argparse
import datetime
import json
import mimetypes
import os
import queue
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from elara_omni import BUILD_CHANNEL, VERSION
from elara_omni.apk_relay import (
    APK_RELAY,
    apply_host_update,
    check_host_update,
    diagnose_lan_connectivity,
    fetch_remote_manifest,
    launch_firewall_fixer,
    list_local_lan_ips,
    render_apk_download_page,
    run_adb_reverse,
)
from elara_omni.config import CHANNEL_PRESETS, get_build_info, get_lan_ip
from elara_omni.engine import OmniEngine
from elara_omni.media_ingest import ingest_chat_attachment
from elara_omni.phone_bridge import PHONE_BRIDGE
from elara_omni.providers import fetch_channel_models, test_channel
from elara_omni.qr_svg import qr_svg_bytes
from elara_omni.skydive import synthesize_tts_mp3
from elara_omni.tools import classify_shell_risk, run_platform_shell
from elara_omni.transfer_hub import TRANSFER_HUB, merge_brain_payload

WEB_DIR = Path(__file__).resolve().parent / "web"
_HANDOFF_LOCK = threading.Lock()
_HANDOFF_STORE: dict[str, dict[str, Any]] = {}
_HANDOFF_TTL_SECONDS = 600.0
_HANDOFF_MAX_ITEMS = 32
_HANDOFF_ID_RE = re.compile(r"^[0-9a-f]{24}$")


def _prune_handoffs_locked(now: float) -> None:
    expired = [
        k
        for k, v in _HANDOFF_STORE.items()
        if now - float(v.get("created_ts", 0)) > _HANDOFF_TTL_SECONDS
    ]
    for k in expired:
        _HANDOFF_STORE.pop(k, None)
    while len(_HANDOFF_STORE) > _HANDOFF_MAX_ITEMS:
        oldest = min(_HANDOFF_STORE, key=lambda k: float(_HANDOFF_STORE[k].get("created_ts", 0)))
        _HANDOFF_STORE.pop(oldest, None)


def create_devhub_handoff(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Create a short-lived capability-token handoff record for Developer Hub APR review."""
    kind = str(payload.get("kind") or "knowledge_topic").strip()
    if kind not in ("memory", "knowledge_topic"):
        kind = "knowledge_topic"
    title = str(payload.get("title") or "").strip()[:160]
    key = str(payload.get("key") or "").strip()[:80]
    content = str(payload.get("content") or "").strip()[:24000]
    source_ref = str(payload.get("source_ref") or "elara-omni").strip()[:120]
    diff_summary = str(payload.get("diff_summary") or "").strip()[:1200]
    if not content:
        raise ValueError("交接正文不能为空。")
    if not title:
        title = key or content.splitlines()[0][:80]
    hid = secrets.token_hex(12)
    now = time.time()
    item = {
        "handoff_id": hid,
        "kind": kind,
        "title": title,
        "key": key,
        "content": content,
        "source_ref": source_ref,
        "diff_summary": diff_summary,
        "created_ts": now,
    }
    with _HANDOFF_LOCK:
        _prune_handoffs_locked(now)
        _HANDOFF_STORE[hid] = item
    return hid, item


def get_devhub_handoff(handoff_id: str) -> dict[str, Any] | None:
    if not _HANDOFF_ID_RE.fullmatch(handoff_id):
        return None
    now = time.time()
    with _HANDOFF_LOCK:
        _prune_handoffs_locked(now)
        item = _HANDOFF_STORE.get(handoff_id)
        if item is None:
            return None
        return {k: v for k, v in item.items() if k != "created_ts"}


_PAIR_LOCK = threading.Lock()
_PAIR_PIN_CODE: str = ""
_PAIR_PIN_EXPIRES: float = 0.0
_PAIR_REQUESTS: dict[str, dict[str, Any]] = {}
_PAIR_FAILS: dict[str, list[float]] = {}
_PAIR_PIN_TTL_S = 600.0
_PAIR_REQ_TTL_S = 120.0


def get_short_pin(*, rotate: bool = False) -> tuple[str, int]:
    """Return a rotating 6-digit numeric pairing PIN and remaining seconds."""
    global _PAIR_PIN_CODE, _PAIR_PIN_EXPIRES
    now = time.time()
    with _PAIR_LOCK:
        if rotate or not _PAIR_PIN_CODE or now >= _PAIR_PIN_EXPIRES:
            _PAIR_PIN_CODE = f"{secrets.randbelow(1_000_000):06d}"
            _PAIR_PIN_EXPIRES = now + _PAIR_PIN_TTL_S
        return _PAIR_PIN_CODE, max(1, int(_PAIR_PIN_EXPIRES - now))


def exchange_pairing_code(
    raw_code: str, full_token: str, client_ip: str
) -> tuple[int, dict[str, Any]]:
    """Exchange either the 6-digit rotating PIN or full pairing token with rate limiting."""
    now = time.time()
    code = "".join(ch for ch in raw_code.strip() if ch not in (" ", "-"))
    if not code:
        return 400, {"ok": False, "error": "请输入 6 位数字配对码"}
    with _PAIR_LOCK:
        fails = [t for t in _PAIR_FAILS.get(client_ip, []) if now - t < 60.0]
        _PAIR_FAILS[client_ip] = fails
        if len(fails) >= 5:
            return 429, {"ok": False, "error": "输错次数过多，请 60 秒后重试或点上方一键请求放行"}
    pin, _ = get_short_pin()
    matched = secrets.compare_digest(code, pin) or (
        bool(full_token) and secrets.compare_digest(raw_code.strip(), full_token)
    )
    if matched:
        with _PAIR_LOCK:
            _PAIR_FAILS.pop(client_ip, None)
        return 200, {"ok": True, "token": full_token}
    with _PAIR_LOCK:
        _PAIR_FAILS.setdefault(client_ip, []).append(now)
    return 401, {"ok": False, "error": "配对码不正确或已过期，请核对电脑端 6 位数字码"}


def create_pair_request(client_ip: str, device: str) -> dict[str, Any]:
    """Create a short-lived LAN pairing request awaiting 1-click approval on PC."""
    now = time.time()
    rid = secrets.token_hex(12)
    label = (device or "手机端").strip()[:48]
    with _PAIR_LOCK:
        for k in [k for k, v in _PAIR_REQUESTS.items() if now > float(v["expires_at"])]:
            _PAIR_REQUESTS.pop(k, None)
        if len(_PAIR_REQUESTS) >= 12:
            oldest = min(_PAIR_REQUESTS, key=lambda k: float(_PAIR_REQUESTS[k]["created_at"]))
            _PAIR_REQUESTS.pop(oldest, None)
        _PAIR_REQUESTS[rid] = {
            "rid": rid,
            "client_ip": client_ip,
            "device": label,
            "status": "pending",
            "token": "",
            "created_at": now,
            "expires_at": now + _PAIR_REQ_TTL_S,
        }
    return {"ok": True, "rid": rid, "expires_in": int(_PAIR_REQ_TTL_S)}


def poll_pair_request(rid: str) -> dict[str, Any]:
    """Poll status of a pairing request; redeems token at most once upon PC approval."""
    now = time.time()
    with _PAIR_LOCK:
        item = _PAIR_REQUESTS.get(rid)
        if not item or now > float(item["expires_at"]):
            _PAIR_REQUESTS.pop(rid, None)
            return {"status": "expired"}
        st = str(item["status"])
        if st == "approved":
            tok = str(item["token"])
            _PAIR_REQUESTS.pop(rid, None)
            return {"status": "approved", "token": tok}
        if st == "denied":
            _PAIR_REQUESTS.pop(rid, None)
            return {"status": "denied"}
        return {"status": "pending"}


def list_pending_pair_requests() -> list[dict[str, Any]]:
    now = time.time()
    with _PAIR_LOCK:
        out: list[dict[str, Any]] = []
        for k in list(_PAIR_REQUESTS):
            v = _PAIR_REQUESTS[k]
            if now > float(v["expires_at"]):
                _PAIR_REQUESTS.pop(k, None)
                continue
            if v["status"] == "pending":
                out.append(
                    {
                        "rid": v["rid"],
                        "client_ip": v["client_ip"],
                        "device": v["device"],
                        "expires_in": max(1, int(float(v["expires_at"]) - now)),
                    }
                )
        return out


def decide_pair_request(rid: str, decision: str, full_token: str) -> bool:
    with _PAIR_LOCK:
        item = _PAIR_REQUESTS.get(rid)
        if not item or item["status"] != "pending":
            return False
        if decision == "approve":
            item["status"] = "approved"
            item["token"] = full_token
        else:
            item["status"] = "denied"
        return True


def _make_handler(engine: OmniEngine, port: int) -> type[BaseHTTPRequestHandler]:
    class OmniHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            del format, args

        def _send_json(self, data: Any, status: int = 200) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(raw)

        def _send_bytes(
            self,
            body: bytes,
            ctype: str,
            status: int = 200,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self, max_bytes: int = 12_000_000) -> dict[str, Any]:
            n = int(self.headers.get("Content-Length") or "0")
            if n <= 0 or n > max_bytes:
                return {}
            raw = self.rfile.read(n).decode("utf-8", "ignore")
            try:
                obj = json.loads(raw)
                return obj if isinstance(obj, dict) else {}
            except ValueError:
                return {}

        def _check_auth(self, parsed: urllib.parse.ParseResult) -> bool:
            # Localhost is trusted; LAN/remote mobile clients authenticate via pairing token.
            client_ip = str(self.client_address[0] or "")
            if client_ip in ("127.0.0.1", "::1"):
                return True
            token = engine.settings.get().pairing_token
            hdr = str(self.headers.get("X-Elara-Token") or "").strip()
            qs = urllib.parse.parse_qs(parsed.query)
            q_tok = (qs.get("token") or [""])[0].strip()
            return bool(token) and (hdr == token or q_tok == token)

        def do_OPTIONS(self) -> None:  # noqa: N802
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET,POST,PUT,DELETE,OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type,X-Elara-Token")
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            # Static UI shell (accessible over LAN so mobile browser loads pairing cleanly).
            if path.startswith("/vendor/"):
                vrel = urllib.parse.unquote(path[len("/vendor/") :]).lstrip("/")
                if vrel and ".." not in vrel and "\\" not in vrel:
                    vroot = (WEB_DIR / "vendor").resolve()
                    vpath = (vroot / vrel).resolve()
                    if (
                        str(vpath).startswith(str(vroot) + os.sep)
                        and vpath.exists()
                        and vpath.is_file()
                    ):
                        suf = vpath.suffix.lower()
                        if suf == ".moc3":
                            vct = "application/octet-stream"
                        elif suf == ".json":
                            vct = "application/json; charset=utf-8"
                        elif suf in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                            vct = mimetypes.guess_type(str(vpath))[0] or "image/png"
                        else:
                            gct, _ = mimetypes.guess_type(str(vpath))
                            vct = f"{gct or 'application/octet-stream'}; charset=utf-8"
                        self._send_bytes(
                            vpath.read_bytes(),
                            vct,
                            extra_headers={"Cache-Control": "public, max-age=604800"},
                        )
                        return

            if path in (
                "/",
                "/index.html",
                "/styles.css",
                "/voice.css",
                "/call.css",
                "/planner.css",
                "/app.js",
                "/ui_popovers.js",
                "/call_stage.js",
                "/stage3d.js",
                "/stage_live2d.js",
                "/stage_rig2d.js",
                "/avatars_ui.js",
                "/bots_ui.js",
                "/hive.js",
                "/command.js",
                "/planner.js",
                "/skydive.js",
                "/features.js",
                "/evolve.js",
                "/mobile_local_backend.js",
                "/station.css",
                "/lab.js",
                "/lab.css",
                "/hive.css",
                "/manifest.json",
                "/elara-icon.png",
            ):
                fname = "index.html" if path == "/" else path.lstrip("/")
                fpath = WEB_DIR / fname
                if fpath.exists():
                    ctype, _ = mimetypes.guess_type(str(fpath))
                    final_ct = (
                        ctype
                        if (ctype and ctype.startswith("image/"))
                        else f"{ctype or 'text/plain'}; charset=utf-8"
                    )
                    self._send_bytes(
                        fpath.read_bytes(),
                        final_ct,
                        extra_headers={"Cache-Control": "no-store, must-revalidate"},
                    )
                    return

            if path == "/jsQR.js":
                vendored_jsqr = WEB_DIR / "vendor" / "jsQR.js"
                nm_jsqr = (
                    Path(__file__).resolve().parent.parent
                    / "mobile_app"
                    / "node_modules"
                    / "jsqr"
                    / "dist"
                    / "jsQR.js"
                )
                jsqr_p = vendored_jsqr if vendored_jsqr.is_file() else nm_jsqr
                raw_js = jsqr_p.read_bytes() if jsqr_p.is_file() else b"/* jsQR offline bundle */"
                self._send_bytes(
                    raw_js,
                    "application/javascript; charset=utf-8",
                    extra_headers={"Cache-Control": "public, max-age=86400"},
                )
                return

            if path == "/oauth/callback":
                code = (qs.get("code") or [""])[0]
                st_val = (qs.get("state") or [""])[0]
                status_c, payload = engine.account.handle_oauth_callback(code, st_val)
                if status_c == 302:
                    self.send_response(302)
                    self.send_header("Location", payload)
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return
                html_doc = (
                    "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
                    "<title>ELARA Omni · DeepSeek 授权</title>"
                    "<body style='font-family:sans-serif;padding:40px;text-align:center;"
                    "background:#EBF1FE;color:#1E232E'>"
                    f"<h3>{payload}</h3>"
                    "<script>setTimeout(()=>window.close(),1800)</script></body></html>"
                )
                self._send_bytes(
                    html_doc.encode("utf-8"),
                    "text/html; charset=utf-8",
                    status=status_c,
                    extra_headers={"Cache-Control": "no-store"},
                )
                return

            if path == "/download/app":
                lan = get_lan_ip()
                lan_url = f"http://{lan}:{port}"
                info = APK_RELAY.cached_info()
                self._send_bytes(
                    render_apk_download_page(lan_url, info),
                    "text/html; charset=utf-8",
                    extra_headers={"Cache-Control": "no-store"},
                )
                return

            if path == "/download/latest.apk":
                apk_path, fname = APK_RELAY.cached_apk_path()
                if not apk_path:
                    s = engine.settings.get()
                    APK_RELAY.sync_latest(s.ota_manifest_url)
                    apk_path, fname = APK_RELAY.cached_apk_path()
                if not apk_path or not apk_path.is_file():
                    self._send_json(
                        {"error": "暂未拉取到最新 APK，请稍候或在电脑端点击「同步最新 APK」"},
                        status=503,
                    )
                    return
                self._send_bytes(
                    apk_path.read_bytes(),
                    "application/vnd.android.package-archive",
                    extra_headers={
                        "Content-Disposition": f'attachment; filename="{fname}"',
                        "Cache-Control": "no-store",
                    },
                )
                return

            if path == "/api/pair/poll":
                rid = (qs.get("rid") or [""])[0].strip()
                self._send_json(poll_pair_request(rid))
                return

            if path == "/api/health":
                binfo = get_build_info()
                self._send_json(
                    {
                        "ok": True,
                        "version": VERSION,
                        "channel": BUILD_CHANNEL,
                        "commit": binfo["commit"],
                        "dirty": binfo["dirty"],
                        "started_at": binfo["started_at"],
                        "host_lan_url": f"http://{get_lan_ip()}:{port}",
                    }
                )
                return

            if path.startswith("/api/devhub/handoff/"):
                hid = path[len("/api/devhub/handoff/") :].strip("/")
                item = get_devhub_handoff(hid)
                if item is None:
                    self._send_json({"error": "交接票据不存在或已过期"}, status=404)
                    return
                self._send_json(item)
                return

            if not self._check_auth(parsed):
                self._send_json({"error": "需要主机配对码（X-Elara-Token）"}, status=401)
                return

            if path == "/api/hive/recipes":
                self._send_json(
                    {
                        "recipes": engine.store.hive_recipes(),
                        "lessons": engine.evolution.list_lessons(),
                    }
                )
                return

            if path == "/api/agents/capabilities":
                self._send_json(engine.lab.snapshot())
                return

            if path == "/api/hive/dashboard":
                from elara_omni.hive import ROLES

                data = engine.store.hive_dashboard(
                    qs.get("id", [""])[0], qs.get("revision", [""])[0]
                )
                active_runs = engine.hub.active_runs_snapshot()
                hive_ids = set(engine.store.running_hive_ids())
                data["roles"] = ROLES
                data["active"] = [a["agent_id"] for a in active_runs]
                data["active_runs"] = [
                    {**r, "is_hive": r.get("conv_id") in hive_ids} for r in active_runs
                ]
                data["running_hive_count"] = len(hive_ids)
                data["checked_at"] = datetime.datetime.now().strftime("%H:%M:%S")
                data["recommendations"] = engine.lab.recommendations(
                    mode=(qs.get("mode") or ["divide"])[0],
                    has_code_workspace=(qs.get("has_source") or ["0"])[0] in ("1", "true"),
                )
                h_ids = [
                    str(h.get("handoff_id") or "")
                    for h in (data.get("devhub_handoffs") or [])
                    if h.get("handoff_id")
                ]
                try:
                    from plugins.devhub_bridge import query_handoff_approvals

                    data["devhub_approvals"] = query_handoff_approvals(h_ids) if h_ids else []
                except Exception:  # noqa: BLE001
                    data["devhub_approvals"] = []
                self._send_json(data)
                return

            if path == "/api/hive/merge-preview":
                from elara_omni import workrooms

                cid = (qs.get("id") or [""])[0].strip()
                raw_idx = (qs.get("member") or [""])[0].strip()
                try:
                    idx = int(raw_idx)
                    mission = engine.store.get_hive_mission(cid)
                    if not mission:
                        raise ValueError("协作记录不存在")
                    members = mission.get("members") or []
                    if not 0 <= idx < len(members):
                        raise ValueError("子任务编号无效")
                    member = members[idx]
                    source_raw = str(mission.get("source") or "").strip()
                    room_raw = str(member.get("room") or "").strip()
                    if not source_raw:
                        raise ValueError("本次协作未导入项目目录，不支持直接合入")
                    if not room_raw:
                        raise ValueError("该子任务没有独立工位目录")
                    root = workrooms.DATA_DIR / "workrooms" / cid
                    before = workrooms.load_baseline(root)
                    if before is None:
                        raise ValueError("该历史协作未记录基线清单，无法安全校验合入")
                    preview = workrooms.preview_merge(Path(room_raw), Path(source_raw), before)
                    preview["mission_id"] = cid
                    preview["member_index"] = idx
                    preview["member"] = {
                        "name": member.get("name", ""),
                        "role": member.get("role", ""),
                        "status": member.get("status", ""),
                        "tests": (member.get("runtime") or {}).get("tests"),
                        "merged": member.get("merged"),
                        "inherited": member.get("inherited") or [],
                    }
                    self._send_json(preview)
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/hive/project-presets":
                from elara_omni import workrooms
                from elara_omni.config import PROJECT_ROOT, resolve_devhub_root

                candidates: list[tuple[str, str]] = [
                    ("Developer Hub", str(resolve_devhub_root())),
                    ("ELARA Omni", str(PROJECT_ROOT)),
                    ("默认工作区", engine.settings.get().default_workspace),
                ]
                for recent_src in engine.store.recent_hive_sources():
                    candidates.append((Path(recent_src).name or recent_src, recent_src))
                presets: list[dict[str, str]] = []
                seen_paths: set[str] = set()
                for lbl, raw_p in candidates:
                    try:
                        valid = str(workrooms.project(raw_p))
                    except ValueError:
                        continue
                    if valid not in seen_paths:
                        seen_paths.add(valid)
                        presets.append({"label": lbl, "path": valid})
                self._send_json({"presets": presets[:10]})
                return

            if path == "/api/hive/workrooms":
                from elara_omni import workrooms

                active_ids = engine.store.running_hive_ids()
                self._send_json(workrooms.workroom_storage_stats(active_ids))
                return

            if path == "/api/devhub/approvals":
                raw_ids = (qs.get("handoff_ids") or [""])[0]
                h_ids = [x.strip() for x in raw_ids.split(",") if x.strip()]
                try:
                    from plugins.devhub_bridge import query_handoff_approvals

                    items = query_handoff_approvals(h_ids)
                except Exception:  # noqa: BLE001
                    items = []
                self._send_json({"approvals": items})
                return

            if path == "/api/devhub/summary":
                try:
                    from plugins.devhub_bridge import query_workspace_snapshot

                    self._send_json(query_workspace_snapshot())
                except Exception:  # noqa: BLE001
                    self._send_json({"available": False})
                return

            if path == "/api/bootstrap":
                s = engine.settings.get()
                lan = get_lan_ip()
                pair_url = f"http://{lan}:{port}/?token={s.pairing_token}"
                try:
                    from plugins.devhub_bridge import (
                        fetch_active_memory_items,
                        query_workspace_snapshot,
                    )

                    devhub_snap = query_workspace_snapshot()
                    devhub_mems = fetch_active_memory_items(limit=10)
                except Exception:  # noqa: BLE001
                    devhub_snap = {"available": False}
                    devhub_mems = []
                binfo = get_build_info()
                pin_code, pin_ttl = get_short_pin()
                self._send_json(
                    {
                        "version": VERSION,
                        "channel": BUILD_CHANNEL,
                        "commit": binfo["commit"],
                        "dirty": binfo["dirty"],
                        "started_at": binfo["started_at"],
                        "host": {
                            "lan_ip": lan,
                            "port": port,
                            "lan_url": f"http://{lan}:{port}",
                            "pair_url": pair_url,
                            "pairing_token": s.pairing_token,
                            "short_pin": pin_code,
                            "short_pin_ttl": pin_ttl,
                            "is_localhost": str(self.client_address[0] or "")
                            in ("127.0.0.1", "::1"),
                            "platform": sys.platform,
                            "shell_name": (
                                "PowerShell" if sys.platform == "win32" else "Bash / Shell"
                            ),
                        },
                        "settings": asdict(s),
                        "channels": [c.public_dict() for c in engine.channels.list_channels()],
                        "active_channel_id": engine.channels.get_active().id,
                        "channel_presets": CHANNEL_PRESETS,
                        "api_sync": engine.channels.sync_status(),
                        "agents": engine.list_agents_status(),
                        "conversations": engine.store.list_conversations(),
                        "evolution": engine.evolution.stats(),
                        "skills": engine.store.list_skills(),
                        "lessons": engine.evolution.list_lessons(),
                        "traces": engine.evolution.list_traces(limit=12),
                        "memory": engine.evolution.get_memory(),
                        "skydive": engine.skydive.status(),
                        "phone": PHONE_BRIDGE.status(),
                        "plans": engine.store.list_plans(),
                        "tasks": engine.store.list_tasks(),
                        "plugins": engine.registry.loaded_plugins,
                        "plugins_overview": engine.list_plugins_overview(),
                        "devhub": devhub_snap,
                        "account": engine.account_snapshot(force=False, non_blocking=True),
                        "dsh_bridge": engine.dsh_bridge.dsh_status(),
                        "schedules": engine.dsh_bridge.list_schedules(),
                        "tool_count": len(engine.registry.list_specs()),
                        "mcp_servers": engine.mcp.list_servers(),
                        "pending_approvals": engine.list_pending_approvals(),
                        "avatars": engine.avatars.list_avatars(),
                        "active_avatar": engine.avatars.get_active(),
                        "bots": engine.bots.list_bots(),
                        "cortex": engine.cortex.snapshot(devhub_memories=devhub_mems),
                    }
                )
                return

            if path == "/api/cortex/memory":
                try:
                    from plugins.devhub_bridge import fetch_active_memory_items

                    dm = fetch_active_memory_items(limit=12)
                except Exception:  # noqa: BLE001
                    dm = []
                self._send_json(engine.cortex.snapshot(devhub_memories=dm))
                return

            if path == "/api/live2d/spec":
                self._send_json(
                    engine.avatars.get_live2d_spec_and_pipeline(
                        comfyui_url=engine.settings.get().comfyui_url
                    )
                )
                return

            if path == "/api/live2d/template.zip":
                tpl_bytes = engine.avatars.build_live2d_template_zip()
                self._send_bytes(
                    tpl_bytes,
                    "application/zip",
                    extra_headers={
                        "Content-Disposition": (
                            'attachment; filename="elara-live2d-13layer-template.zip"'
                        ),
                        "Cache-Control": "no-store",
                    },
                )
                return

            if path == "/api/bots":
                self._send_json({"bots": engine.bots.list_bots()})
                return

            if path == "/api/avatars":
                self._send_json(
                    {
                        "avatars": engine.avatars.list_avatars(),
                        "active_avatar": engine.avatars.get_active(),
                    }
                )
                return

            if path.startswith("/api/avatars/") and "/live2d/" in path:
                parts = path.split("/", 4)
                if len(parts) == 5:
                    aid = parts[3]
                    rel_l2d = urllib.parse.unquote(parts[4])
                    raw_l2d, mime_l2d = engine.avatars.read_live2d_asset(aid, rel_l2d)
                    if not raw_l2d:
                        self._send_json({"error": "Live2D 资源不存在"}, status=404)
                        return
                    self._send_bytes(
                        raw_l2d,
                        mime_l2d,
                        extra_headers={
                            "Cache-Control": "private, max-age=600",
                            "X-Content-Type-Options": "nosniff",
                        },
                    )
                    return

            if path.startswith("/api/avatars/") and path.endswith("/auto-decompose"):
                aid = path.split("/")[3]
                try:
                    job = engine.avatars.get_decompose_job(aid)
                    payload_j: dict[str, Any] = {"ok": True, "job": job}
                    if job.get("status") == "done":
                        payload_j["avatars"] = engine.avatars.list_avatars()
                        payload_j["active_avatar"] = engine.avatars.get_active()
                    self._send_json(payload_j)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path.startswith("/api/avatars/") and path.endswith("/icon"):
                aid = path.split("/")[3]
                raw_ico, mime_ico = engine.avatars.read_icon(aid)
                if not raw_ico:
                    self._send_json({"error": "头像图标不存在"}, status=404)
                    return
                self._send_bytes(
                    raw_ico,
                    mime_ico,
                    extra_headers={
                        "Cache-Control": "private, max-age=600",
                        "X-Content-Type-Options": "nosniff",
                    },
                )
                return

            if path.startswith("/api/avatars/") and path.endswith("/rig2d/export.zip"):
                aid = path.split("/")[3]
                try:
                    zblob = engine.avatars.export_rig2d(aid)
                    self._send_bytes(
                        zblob,
                        "application/zip",
                        extra_headers={
                            "Content-Disposition": (
                                f'attachment; filename="{aid}-live2d-rig.zip"'
                            ),
                            "Cache-Control": "no-store",
                        },
                    )
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=404)
                return

            if path.startswith("/api/avatars/") and "/rig2d/" in path:
                parts_rg = path.split("/", 5)
                if len(parts_rg) == 6 and parts_rg[4] == "rig2d":
                    raw_rg, mime_rg = engine.avatars.read_rig2d_asset(parts_rg[3], parts_rg[5])
                    if not raw_rg:
                        self._send_json({"error": "自制 Live2D 骨骼资源不存在"}, status=404)
                        return
                    self._send_bytes(
                        raw_rg,
                        mime_rg,
                        extra_headers={
                            "Cache-Control": "no-store",
                            "X-Content-Type-Options": "nosniff",
                        },
                    )
                    return

            if path.startswith("/api/avatars/") and path.endswith("/model3d"):
                aid = path.split("/")[3]
                raw_glb = engine.avatars.read_model_3d(aid)
                if not raw_glb:
                    self._send_json({"error": "3D 全身模型暂不可用"}, status=404)
                    return
                self._send_bytes(
                    raw_glb,
                    "model/gltf-binary",
                    extra_headers={
                        "Cache-Control": "private, max-age=600",
                        "X-Content-Type-Options": "nosniff",
                    },
                )
                return

            if path.startswith("/api/avatars/") and path.endswith("/portrait"):
                aid = path.split("/")[3]
                raw_img, mime_img = engine.avatars.read_portrait(aid)
                if not raw_img:
                    self._send_json({"error": "形象图片不存在"}, status=404)
                    return
                self._send_bytes(
                    raw_img,
                    mime_img,
                    extra_headers={
                        "Cache-Control": "no-cache",
                        "X-Content-Type-Options": "nosniff",
                    },
                )
                return

            if path == "/api/account":
                force_r = (qs.get("refresh") or ["0"])[0] in ("1", "true", "yes")
                self._send_json(engine.account_snapshot(force=force_r))
                return

            if path == "/api/plugins":
                self._send_json({"plugins": engine.list_plugins_overview()})
                return

            if path == "/api/dsh/status":
                self._send_json(
                    {
                        "dsh_bridge": engine.dsh_bridge.dsh_status(),
                        "schedules": engine.dsh_bridge.list_schedules(),
                    }
                )
                return

            if path == "/api/plans/export.ics":
                lines = [
                    "BEGIN:VCALENDAR",
                    "VERSION:2.0",
                    "PRODID:-//ELARA Omni//Smart Planner//ZH",
                    "CALSCALE:GREGORIAN",
                ]
                now_stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
                for pl in engine.store.list_plans():
                    if pl.get("status") == "done":
                        continue
                    meta_p: dict[str, Any] = {}
                    try:
                        rn = str(pl.get("notes") or "")
                        if rn.startswith("{"):
                            meta_p = json.loads(rn)
                    except ValueError:
                        pass
                    dd = str(meta_p.get("due_date") or "").strip()
                    if not dd:
                        continue
                    dt_t = str(meta_p.get("due_time") or "").strip()
                    dur_m = max(15, int(meta_p.get("duration_min") or 45))
                    summary = str(pl.get("title") or "日程").replace("\n", " ").replace(";", " ")
                    lines.extend(
                        ["BEGIN:VEVENT", f"UID:{pl['id']}@elara.omni", f"DTSTAMP:{now_stamp}"]
                    )
                    if dt_t and ":" in dt_t:
                        try:
                            st_dt = datetime.datetime.strptime(f"{dd} {dt_t}", "%Y-%m-%d %H:%M")
                            en_dt = st_dt + datetime.timedelta(minutes=dur_m)
                            lines.append(f"DTSTART:{st_dt.strftime('%Y%m%dT%H%M00')}")
                            lines.append(f"DTEND:{en_dt.strftime('%Y%m%dT%H%M00')}")
                        except ValueError:
                            lines.append(f"DTSTART;VALUE=DATE:{dd.replace('-', '')}")
                    else:
                        lines.append(f"DTSTART;VALUE=DATE:{dd.replace('-', '')}")
                    rep = str(meta_p.get("repeat") or "none")
                    if rep == "daily":
                        lines.append("RRULE:FREQ=DAILY")
                    elif rep == "weekdays":
                        lines.append("RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR")
                    elif rep == "weekly":
                        lines.append("RRULE:FREQ=WEEKLY")
                    lines.extend(
                        [
                            f"SUMMARY:{summary}",
                            "BEGIN:VALARM",
                            "TRIGGER:-PT10M",
                            "ACTION:DISPLAY",
                            f"DESCRIPTION:{summary}",
                            "END:VALARM",
                            "END:VEVENT",
                        ]
                    )
                lines.append("END:VCALENDAR")
                self._send_bytes(
                    "\r\n".join(lines).encode("utf-8"),
                    "text/calendar; charset=utf-8",
                    extra_headers={
                        "Content-Disposition": 'attachment; filename="elara-schedule.ics"'
                    },
                )
                return

            if path == "/api/conversations":
                status_f = (qs.get("status") or ["all"])[0]
                agent_f = (qs.get("agent_id") or [""])[0]
                q_f = (qs.get("q") or [""])[0]
                self._send_json(
                    {
                        "conversations": engine.store.list_conversations(
                            status=status_f, agent_id=agent_f, query=q_f
                        )
                    }
                )
                return

            if path.startswith("/api/conversations/") and path.endswith("/messages"):
                cid = path.split("/")[3]
                engine.store.update_conversation(cid, unread=0)
                self._send_json(
                    {
                        "conversation": engine.store.get_conversation(cid),
                        "messages": engine.store.list_messages(cid),
                        "artifacts": engine.store.list_artifacts(cid),
                        "pending_approvals": engine.list_pending_approvals(cid),
                        "telemetry": engine.get_telemetry(cid),
                    }
                )
                return

            if path.startswith("/api/conversations/") and path.endswith("/export.zip"):
                cid = path.split("/")[3]
                blob = engine.store.export_conversation_zip(cid)
                self._send_bytes(
                    blob,
                    "application/zip",
                    extra_headers={
                        "Content-Disposition": f'attachment; filename="elara-{cid}.zip"'
                    },
                )
                return

            if path == "/api/agents":
                force_a = (qs.get("refresh") or ["0"])[0] in ("1", "true", "yes")
                hive_ids = set(engine.store.running_hive_ids())
                runs = [
                    {**r, "is_hive": r.get("conv_id") in hive_ids}
                    for r in engine.hub.active_runs_snapshot()
                ]
                self._send_json(
                    {
                        "agents": engine.list_agents_status(force_refresh=force_a),
                        "active_runs": runs,
                        "running_hive_count": len(hive_ids),
                        "checked_at": datetime.datetime.now().strftime("%H:%M:%S"),
                    }
                )
                return

            if path == "/api/files":
                raw_dir = (qs.get("path") or [engine.settings.get().default_workspace])[0]
                p = Path(raw_dir).expanduser()
                if not p.exists():
                    self._send_json({"error": f"路径不存在：{p}"}, status=404)
                    return
                if p.is_file():
                    txt = p.read_text(encoding="utf-8", errors="replace")[:30000]
                    self._send_json({"kind": "file", "path": str(p), "content": txt})
                    return
                entries = []
                for c in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:120]:
                    try:
                        sz = 0 if c.is_dir() else c.stat().st_size
                    except OSError:
                        sz = 0
                    entries.append(
                        {"name": c.name, "path": str(c), "is_dir": c.is_dir(), "size": sz}
                    )
                self._send_json(
                    {"kind": "dir", "path": str(p), "parent": str(p.parent), "entries": entries}
                )
                return

            if path == "/api/media/status":
                url = engine.settings.get().comfyui_url.rstrip("/")
                comfy_ok, running, pending = False, 0, 0
                try:
                    with urllib.request.urlopen(f"{url}/queue", timeout=1.5) as r:  # noqa: S310
                        q = json.loads(r.read().decode("utf-8", "ignore"))
                    comfy_ok = True
                    running = len(q.get("queue_running") or [])
                    pending = len(q.get("queue_pending") or [])
                except Exception:  # noqa: BLE001
                    pass
                self._send_json(
                    {
                        "comfyui_url": url,
                        "comfyui_online": comfy_ok,
                        "queue_running": running,
                        "queue_pending": pending,
                        "devhub_url": engine.settings.get().devhub_url,
                    }
                )
                return

            if path == "/api/pair/pending":
                pin_code, pin_ttl = get_short_pin(
                    rotate=(qs.get("rotate") or ["0"])[0] in ("1", "true")
                )
                self._send_json(
                    {
                        "requests": list_pending_pair_requests(),
                        "short_pin": pin_code,
                        "short_pin_ttl": pin_ttl,
                    }
                )
                return

            if path == "/api/pair-qr.svg":
                s = engine.settings.get()
                pair_url = f"http://{get_lan_ip()}:{port}/?token={s.pairing_token}"
                self._send_bytes(qr_svg_bytes(pair_url), "image/svg+xml; charset=utf-8")
                return

            if path == "/api/apk-qr.svg":
                dl_url = f"http://{get_lan_ip()}:{port}/download/app"
                self._send_bytes(qr_svg_bytes(dl_url), "image/svg+xml; charset=utf-8")
                return

            if path == "/api/network/diagnose":
                self._send_json(diagnose_lan_connectivity(http_port=port, udp_port=8769))
                return

            if path == "/api/apk/status":
                lan_url = f"http://{get_lan_ip()}:{port}"
                self._send_json(
                    {
                        "host_version": VERSION,
                        "download_page_url": f"{lan_url}/download/app",
                        "direct_apk_url": f"{lan_url}/download/latest.apk",
                        **APK_RELAY.cached_info(),
                    }
                )
                return

            if path == "/api/host/update-check":
                self._send_json(check_host_update())
                return

            if path == "/api/skydive/status":
                self._send_json(engine.skydive.status())
                return

            if path == "/api/skydive/screen.jpg":
                jpg = engine.skydive.latest_jpeg_bytes()
                if not jpg:
                    self._send_json({"error": "当前窗口受隐私围栏保护或无法截屏"}, status=204)
                    return
                self._send_bytes(jpg, "image/jpeg", extra_headers={"Cache-Control": "no-store"})
                return

            if path == "/api/evolution":
                self._send_json(
                    {
                        "stats": engine.evolution.stats(),
                        "skills": engine.store.list_skills(),
                        "lessons": engine.evolution.list_lessons(),
                        "traces": engine.evolution.list_traces(limit=20),
                        "memory": engine.evolution.get_memory(),
                    }
                )
                return

            if path == "/api/self-evolve/catalog":
                from elara_omni.self_evolve import CURATED_REPOS, search_trending_repos

                q = (qs.get("q") or [""])[0].strip()
                repos = search_trending_repos(q) if q else [
                    {
                        "repo": c["repo"],
                        "stars": 0,
                        "language": "",
                        "category": c["category"],
                        "description": c["summary"],
                        "url": f"https://github.com/{c['repo']}",
                    }
                    for c in CURATED_REPOS
                ]
                self._send_json(
                    {
                        "repos": repos,
                        "proposals": engine.self_evolve.list_proposals(),
                    }
                )
                return

            if path == "/api/self-evolve/preview":
                pid = (qs.get("id") or [""])[0].strip()
                try:
                    self._send_json(engine.self_evolve.preview_merge(pid))
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/transfer/list":
                lan_url = f"http://{get_lan_ip()}:{port}"
                items = [
                    {**it, "download_url": f"{lan_url}/api/transfer/download/{it['id']}"}
                    for it in TRANSFER_HUB.list_items()
                ]
                self._send_json({"items": items})
                return

            if path.startswith("/api/transfer/download/"):
                tid = path[len("/api/transfer/download/") :].strip("/")
                fp, meta = TRANSFER_HUB.get_file(tid)
                if not fp or not meta:
                    self._send_json({"error": "文件不存在或已删除"}, status=404)
                    return
                ctype, _ = mimetypes.guess_type(str(fp))
                quoted = urllib.parse.quote(str(meta["filename"]))
                self._send_bytes(
                    fp.read_bytes(),
                    ctype or "application/octet-stream",
                    extra_headers={
                        "Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
                        "Cache-Control": "no-store",
                    },
                )
                return

            if path == "/api/phone/status":
                self._send_json(PHONE_BRIDGE.status())
                return

            if path == "/api/phone/poll":
                self._send_json({"command": PHONE_BRIDGE.poll_command()})
                return

            if path == "/api/phone/screen.jpg":
                raw_jpg = PHONE_BRIDGE.latest_screen_jpeg()
                if not raw_jpg:
                    self._send_bytes(b"", "image/jpeg", status=HTTPStatus.NO_CONTENT)
                    return
                self._send_bytes(raw_jpg, "image/jpeg")
                return

            if path == "/api/version/check":
                s = engine.settings.get()
                latest = VERSION
                download_url = ""
                notes = "当前已是最新稳定版本。"
                m = fetch_remote_manifest(s.ota_manifest_url)
                if m:
                    latest = str(m.get("version") or VERSION)
                    download_url = str(m.get("apk_url") or "")
                    notes = str(m.get("notes") or "")
                lan_url = f"http://{get_lan_ip()}:{port}"
                cached = APK_RELAY.cached_info()
                self._send_json(
                    {
                        "current_version": VERSION,
                        "latest_version": latest,
                        "has_update": latest != VERSION,
                        "apk_url": download_url,
                        "lan_apk_url": f"{lan_url}/download/latest.apk",
                        "lan_download_page": f"{lan_url}/download/app",
                        "lan_cached_version": cached.get("version", ""),
                        "notes": notes,
                    }
                )
                return

            if path == "/api/stream":
                cid = (qs.get("conv_id") or ["__global__"])[0]
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                sub = engine.bus.subscribe(cid)
                try:
                    self.wfile.write(b": connected\n\n")
                    self.wfile.flush()
                    while True:
                        try:
                            ev = sub.get(timeout=15.0)
                            frame = f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode()
                            self.wfile.write(frame)
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    engine.bus.unsubscribe(cid, sub)
                return

            self._send_json({"error": "Not Found"}, status=404)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            # Unauthenticated LAN pairing helpers (strictly rate-limited or require PC click).
            if path == "/api/pair/exchange-pin":
                body_p = self._read_json()
                raw_c = str(body_p.get("code") or "")
                cip = str(self.client_address[0] or "")
                st_c, out_c = exchange_pairing_code(
                    raw_c, engine.settings.get().pairing_token, cip
                )
                self._send_json(out_c, status=st_c)
                return

            if path == "/api/pair/request":
                body_r = self._read_json()
                cip = str(self.client_address[0] or "")
                dev = str(body_r.get("device") or "手机设备")
                self._send_json(create_pair_request(cip, dev))
                return

            if not self._check_auth(parsed):
                self._send_json({"error": "需要主机配对码（X-Elara-Token）"}, status=401)
                return
            if path == "/api/attachments/ingest":
                body_att = self._read_json(max_bytes=44_000_000)
                try:
                    res_att = ingest_chat_attachment(
                        filename=str(body_att.get("filename") or "attachment.bin"),
                        content_b64=str(body_att.get("content_b64") or ""),
                        mime=str(body_att.get("mime") or ""),
                        transcribe_audio_fn=_transcribe_audio_offline,
                    )
                    self._send_json(res_att)
                except (ValueError, OSError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path == "/api/live2d/spec":
                self._send_json(
                    engine.avatars.get_live2d_spec_and_pipeline(
                        comfyui_url=engine.settings.get().comfyui_url
                    )
                )
                return

            if path == "/api/live2d/template.zip":
                tpl_bytes = engine.avatars.build_live2d_template_zip()
                self._send_bytes(
                    tpl_bytes,
                    "application/zip",
                    extra_headers={
                        "Content-Disposition": (
                            'attachment; filename="elara-live2d-13layer-template.zip"'
                        ),
                        "Cache-Control": "no-store",
                    },
                )
                return

            if path == "/api/avatars":
                body_av = self._read_json(max_bytes=90_000_000)
                try:
                    av = engine.avatars.create_avatar(
                        name=str(body_av.get("name") or ""),
                        role=str(body_av.get("role") or "全能个人伴侣"),
                        persona_prompt=str(body_av.get("persona_prompt") or ""),
                        voice_id=str(body_av.get("voice_id") or "xiaoyi"),
                        driver_mode=str(body_av.get("driver_mode") or "live_2d"),
                        model_3d_ref=str(body_av.get("model_3d_ref") or ""),
                        live_endpoint=str(body_av.get("live_endpoint") or ""),
                        portrait_b64=str(body_av.get("portrait_b64") or ""),
                        icon_b64=str(body_av.get("icon_b64") or ""),
                        model_3d_b64=str(body_av.get("model_3d_b64") or ""),
                        live2d_zip_b64=str(body_av.get("live2d_zip_b64") or ""),
                        auto_forge_rig2d=bool(body_av.get("auto_forge_rig2d", False)),
                        tags=list(body_av.get("tags") or [])
                        if isinstance(body_av.get("tags"), list)
                        else [],
                        make_active=bool(body_av.get("make_active", True)),
                    )
                    self._send_json(
                        {
                            "ok": True,
                            "avatar": av,
                            "avatars": engine.avatars.list_avatars(),
                            "active_avatar": engine.avatars.get_active(),
                        }
                    )
                except (ValueError, OSError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path.startswith("/api/avatars/") and path.endswith("/auto-decompose"):
                aid = path.split("/")[3]
                try:
                    job = engine.avatars.get_decompose_job(aid)
                    payload_j: dict[str, Any] = {"ok": True, "job": job}
                    if job.get("status") == "done":
                        payload_j["avatars"] = engine.avatars.list_avatars()
                        payload_j["active_avatar"] = engine.avatars.get_active()
                    self._send_json(payload_j)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path.startswith("/api/avatars/") and path.endswith("/icon"):
                aid = path.split("/")[3]
                body_ic = self._read_json(max_bytes=16_000_000)
                try:
                    av = engine.avatars.set_custom_icon(aid, str(body_ic.get("icon_b64") or ""))
                    self._send_json(
                        {
                            "ok": True,
                            "avatar": av,
                            "avatars": engine.avatars.list_avatars(),
                            "active_avatar": engine.avatars.get_active(),
                        }
                    )
                except (ValueError, OSError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path.startswith("/api/avatars/") and path.endswith("/generate-q-icon"):
                aid = path.split("/")[3]
                body_gq = self._read_json()
                try:
                    av = engine.avatars.generate_q_icon_via_comfyui(
                        aid,
                        comfyui_url=engine.settings.get().comfyui_url,
                        style_hint=str(body_gq.get("style_hint") or ""),
                    )
                    self._send_json(
                        {
                            "ok": True,
                            "avatar": av,
                            "avatars": engine.avatars.list_avatars(),
                            "active_avatar": engine.avatars.get_active(),
                        }
                    )
                except (ValueError, OSError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path.startswith("/api/avatars/") and path.endswith("/forge-rig2d"):
                aid = path.split("/")[3]
                body_fg = self._read_json(max_bytes=20_000_000)
                try:
                    rig = engine.avatars.forge_rig2d(
                        aid,
                        framing=str(body_fg.get("framing") or "auto"),
                        portrait_b64=str(body_fg.get("portrait_b64") or ""),
                    )
                    all_av = engine.avatars.list_avatars()
                    cur_av = next((x for x in all_av if x["id"] == aid), None)
                    self._send_json(
                        {
                            "ok": True,
                            "rig": rig,
                            "avatar": cur_av,
                            "avatars": all_av,
                            "active_avatar": engine.avatars.get_active(),
                        }
                    )
                except (ValueError, OSError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path.startswith("/api/avatars/") and path.endswith("/rig2d/layer"):
                aid = path.split("/")[3]
                body_ly = self._read_json(max_bytes=24_000_000)
                try:
                    rig = engine.avatars.upload_rig2d_layer(
                        aid,
                        str(body_ly.get("slot_id") or "").strip(),
                        str(body_ly.get("png_b64") or ""),
                    )
                    self._send_json(
                        {
                            "ok": True,
                            "rig": rig,
                            "avatars": engine.avatars.list_avatars(),
                            "active_avatar": engine.avatars.get_active(),
                        }
                    )
                except (ValueError, OSError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path.startswith("/api/avatars/") and path.endswith("/rig2d/import-layers"):
                aid = path.split("/")[3]
                body_iz = self._read_json(max_bytes=120_000_000)
                try:
                    raw_b64 = str(body_iz.get("file_b64") or body_iz.get("zip_b64") or "")
                    fname = str(body_iz.get("filename") or "")
                    rig = engine.avatars.import_rig2d_layers_zip(aid, raw_b64, filename=fname)
                    self._send_json(
                        {
                            "ok": True,
                            "rig": rig,
                            "qa_report": rig.get("qa_report"),
                            "avatars": engine.avatars.list_avatars(),
                            "active_avatar": engine.avatars.get_active(),
                        }
                    )
                except (ValueError, OSError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path.startswith("/api/avatars/") and path.endswith("/auto-decompose"):
                aid = path.split("/")[3]
                body_ad = self._read_json()
                try:
                    st_code, payload_ad = engine.avatars.start_seethrough_decompose(
                        aid,
                        comfyui_url=engine.settings.get().comfyui_url,
                        resolution=int(body_ad.get("resolution") or 1280),
                        steps=int(body_ad.get("steps") or 28),
                    )
                    self._send_json(payload_ad, status=st_code)
                except (ValueError, OSError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path.startswith("/api/avatars/") and path.endswith("/rig2d"):
                aid = path.split("/")[3]
                body_up = self._read_json()
                try:
                    rig = engine.avatars.update_rig2d(
                        aid,
                        bones=(
                            body_up.get("bones")
                            if isinstance(body_up.get("bones"), list)
                            else None
                        ),
                        layer_visibility=(
                            body_up.get("layer_visibility")
                            if isinstance(body_up.get("layer_visibility"), dict)
                            else None
                        ),
                        params=(
                            body_up.get("params")
                            if isinstance(body_up.get("params"), dict)
                            else None
                        ),
                        render_mode=(
                            str(body_up["render_mode"])
                            if "render_mode" in body_up and body_up["render_mode"]
                            else None
                        ),
                    )
                    self._send_json(
                        {
                            "ok": True,
                            "rig": rig,
                            "avatars": engine.avatars.list_avatars(),
                            "active_avatar": engine.avatars.get_active(),
                        }
                    )
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path == "/api/avatars/activate":
                body_act = self._read_json()
                try:
                    av = engine.avatars.set_active(str(body_act.get("id") or ""))
                    self._send_json(
                        {
                            "ok": True,
                            "active_avatar": av,
                            "avatars": engine.avatars.list_avatars(),
                        }
                    )
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=404)
                return

            if path == "/api/transfer/upload":
                import base64

                body_t = self._read_json(max_bytes=28_000_000)
                fname = str(body_t.get("filename") or "file.bin")
                b64 = str(body_t.get("content_b64") or "")
                txt_c = str(body_t.get("content_text") or "")
                try:
                    raw_bytes = base64.b64decode(b64) if b64 else txt_c.encode("utf-8")
                    item = TRANSFER_HUB.save_bytes(
                        fname,
                        raw_bytes,
                        sender=str(body_t.get("sender") or "pc"),
                        note=str(body_t.get("note") or ""),
                    )
                    self._send_json({"ok": True, "item": item})
                except (ValueError, OSError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return
            body = self._read_json()

            if path == "/api/transfer/sync-brain":
                self._send_json(merge_brain_payload(engine, body))
                return

            if path == "/api/pair/decide":
                rid = str(body.get("rid") or "").strip()
                dec = str(body.get("decision") or "deny").strip()
                ok_d = decide_pair_request(rid, dec, engine.settings.get().pairing_token)
                self._send_json({"ok": ok_d, "requests": list_pending_pair_requests()})
                return

            if path == "/api/pet/chat":
                # Unified bridge for 3D Desktop Pet ELARA -> shared ELARA Omni brain & history!
                txt = str(body.get("content") or "").strip()
                if not txt:
                    self._send_json({"error": "消息不能为空"}, status=400)
                    return
                pet_title = "✨ 桌面 3D 艾拉拉"
                convs = engine.store.list_conversations(query=pet_title, limit=5)
                pet_conv = next((c for c in convs if c.get("title") == pet_title), None)
                if pet_conv is None:
                    pet_conv = engine.store.create_conversation(
                        title=pet_title,
                        agent_id="elara",
                        workspace=engine.settings.get().default_workspace,
                    )
                cid = str(pet_conv["id"])
                sub = engine.bus.subscribe(cid)
                try:
                    engine.send_message_async(
                        cid,
                        txt,
                        agent_id="elara",
                        attach_screen=bool(body.get("attach_screen", False)),
                    )
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    while True:
                        try:
                            ev = sub.get(timeout=45.0)
                        except queue.Empty:
                            break
                        frame = f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode()
                        self.wfile.write(frame)
                        self.wfile.flush()
                        if ev.get("type") in ("done", "error", "emergency_stop"):
                            break
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    engine.bus.unsubscribe(cid, sub)
                return

            if path == "/api/dsh/start":
                ch_cur = engine.channels.get_active()
                engine.account.sync_to_dsh_credentials(api_keys=ch_cur.shared_env_vars())
                p_str = (
                    str(engine.account.dsh_account_patch_path(ch_cur.model))
                    if (engine.account.is_signed_in() and not ch_cur.api_key.strip())
                    else ""
                )
                dsh_ok, dsh_msg = engine.dsh_bridge.start_dsh_daemon(ch_cur, patch_path=p_str)
                self._send_json(
                    {
                        "ok": dsh_ok,
                        "message": dsh_msg,
                        "dsh_bridge": engine.dsh_bridge.dsh_status(),
                    }
                )
                return

            if path == "/api/dsh/stop":
                dsh_ok, dsh_msg = engine.dsh_bridge.stop_dsh_daemon()
                self._send_json(
                    {
                        "ok": dsh_ok,
                        "message": dsh_msg,
                        "dsh_bridge": engine.dsh_bridge.dsh_status(),
                    }
                )
                return

            if path == "/api/dsh/import-chat":
                import base64

                b64 = str(body.get("content_b64") or "")
                raw_txt = str(body.get("content_text") or "")
                fname = str(body.get("filename") or "conversations.json")
                try:
                    raw_b = base64.b64decode(b64) if b64 else raw_txt.encode("utf-8")
                    res_imp = engine.import_deepseek_history(raw_b, fname)
                    self._send_json({"ok": True, **res_imp})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path == "/api/schedules":
                item = engine.dsh_bridge.add_schedule(
                    name=str(body.get("name") or ""),
                    prompt=str(body.get("prompt") or ""),
                    kind=str(body.get("kind") or "daily"),
                    time_hhmm=str(body.get("time_hhmm") or "09:00"),
                    interval_minutes=int(body.get("interval_minutes") or 60),
                    agent_id=str(body.get("agent_id") or "elara"),
                )
                self._send_json({"schedule": item, "schedules": engine.dsh_bridge.list_schedules()})
                return

            if path == "/api/schedules/toggle":
                lst = engine.dsh_bridge.toggle_schedule(
                    str(body.get("id") or ""), bool(body.get("enabled", True))
                )
                self._send_json({"schedules": lst})
                return

            if path == "/api/schedules/run":
                ran = engine.dsh_bridge.trigger_now(str(body.get("id") or ""))
                self._send_json({"ok": ran, "schedules": engine.dsh_bridge.list_schedules()})
                return

            if path == "/api/account/sign-in":
                cb_origin = f"http://127.0.0.1:{port}"
                res = engine.account.start_sign_in(
                    cb_origin, open_browser=bool(body.get("open_browser", True))
                )
                self._send_json(res, status=200 if res.get("ok") else 400)
                return

            if path == "/api/account/sign-out":
                engine.account.sign_out()
                self._send_json({"ok": True, "account": engine.account_snapshot(force=True)})
                return

            if path == "/api/models/select":
                ch_id = str(body.get("channel_id") or "").strip()
                model_id = str(body.get("model") or "").strip()
                effort = str(body.get("thinking_effort") or "").strip()
                if effort in ("off", "low", "medium", "high"):
                    engine.settings.update({"thinking_effort": effort})
                if ch_id:
                    engine.channels.set_active(ch_id)
                if model_id:
                    cur = engine.channels.get_active()
                    engine.channels.upsert(
                        {
                            "id": cur.id,
                            "name": cur.name,
                            "kind": cur.kind,
                            "base_url": cur.base_url,
                            "model": model_id,
                            "proxy_url": cur.proxy_url,
                        },
                        make_active=True,
                    )
                self._send_json(
                    {
                        "active_channel_id": engine.channels.get_active().id,
                        "channels": [c.public_dict() for c in engine.channels.list_channels()],
                        "settings": asdict(engine.settings.get()),
                    }
                )
                return

            if path.startswith("/api/conversations/") and path.endswith("/rename"):
                cid = path.split("/")[3]
                title = str(body.get("title") or "").strip()
                if title:
                    engine.store.update_conversation(cid, title=title[:48])
                self._send_json({"conversation": engine.store.get_conversation(cid)})
                return

            if path == "/api/conversations":
                conv = engine.store.create_conversation(
                    title=str(body.get("title") or "新对话"),
                    agent_id=str(body.get("agent_id") or engine.settings.get().default_agent),
                    workspace=str(body.get("workspace") or engine.settings.get().default_workspace),
                )
                self._send_json({"conversation": conv})
                return

            if path.startswith("/api/conversations/") and path.endswith("/send"):
                cid = path.split("/")[3]
                txt = str(body.get("content") or "").strip()
                raw_imgs = body.get("images")
                img_list = raw_imgs if isinstance(raw_imgs, list) else []
                raw_atts = body.get("attachments")
                att_list = raw_atts if isinstance(raw_atts, list) else []
                if not txt and not img_list and not att_list:
                    self._send_json({"error": "消息、图片或附件不能同时为空"}, status=400)
                    return
                try:
                    msg = engine.send_message_async(
                        cid,
                        txt,
                        agent_id=str(body.get("agent_id") or "") or None,
                        channel_id=str(body.get("channel_id") or "") or None,
                        attach_screen=bool(body.get("attach_screen", False)),
                        images=[str(x) for x in img_list[:4]],
                        attachments=att_list,
                        is_call=bool(body.get("is_call", False)),
                    )
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=409)
                    return
                self._send_json({"message": msg})
                return

            if path == "/api/skydive/watch":
                st = engine.skydive.set_watching(bool(body.get("enabled", True)))
                self._send_json(st)
                return

            if path == "/api/skydive/interval":
                st = engine.skydive.set_interval(float(body.get("interval_s") or 1.2))
                self._send_json(st)
                return

            if path == "/api/skydive/focus":
                f_ok, f_msg = engine.skydive.focus_app_window(str(body.get("title") or ""))
                self._send_json({"ok": f_ok, "message": f_msg, "skydive": engine.skydive.status()})
                return

            if path == "/api/skydive/click":
                c_ok, c_msg = engine.skydive.click_target(
                    int(body.get("x") or 0),
                    int(body.get("y") or 0),
                    str(body.get("action") or "click"),
                )
                self._send_json({"ok": c_ok, "message": c_msg, "skydive": engine.skydive.status()})
                return

            if path == "/api/channels/sync":
                targets = engine.channels.sync_external_consumers()
                engine.account.sync_to_dsh_credentials(
                    api_keys=engine.channels.get_active().shared_env_vars()
                )
                self._send_json({"ok": True, "api_sync": targets})
                return

            if path == "/api/skydive/interrupt":
                engine.emergency_stop_all(str(body.get("reason") or "Skydive 语音打断急停"))
                self._send_json({"ok": True})
                return

            if path == "/api/stt":
                b64 = str(body.get("audio_b64") or "").strip()
                ext = "".join(c for c in str(body.get("ext") or "wav") if c.isalnum())[:8] or "wav"
                if not b64:
                    self._send_json({"ok": False, "error": "未收到音频数据"}, status=400)
                    return
                ok_stt, txt_stt = _transcribe_audio_offline(b64, ext)
                self._send_json(
                    {
                        "ok": ok_stt,
                        "text": txt_stt if ok_stt else "",
                        "error": "" if ok_stt else txt_stt,
                    },
                    status=200 if ok_stt else 503,
                )
                return

            if path == "/api/tts":
                audio = synthesize_tts_mp3(
                    str(body.get("text") or ""),
                    voice_key=str(body.get("voice") or "xiaoyi"),
                )
                if not audio:
                    self._send_json({"error": "语音合成暂不可用"}, status=503)
                    return
                self._send_bytes(audio, "audio/mpeg", extra_headers={"Cache-Control": "no-store"})
                return

            if path == "/api/evolution/reflect":
                item = engine.evolution.add_lesson(
                    str(body.get("goal") or ""),
                    str(body.get("feedback") or ""),
                )
                self._send_json(
                    {
                        "lesson": item,
                        "lessons": engine.evolution.list_lessons(),
                        "evolution": engine.evolution.stats(),
                    }
                )
                return

            if path == "/api/evolution/memory-apply":
                try:
                    saved = engine.evolution.apply_memory_candidate(
                        str(body.get("fact") or ""),
                        mode=str(body.get("mode") or "add"),
                        replaces=str(body.get("replaces") or ""),
                    )
                    self._send_json(
                        {
                            "ok": True,
                            "memory": saved,
                            "evolution": engine.evolution.stats(),
                        }
                    )
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path == "/api/evolution/crystallize":
                sk = engine.evolution.crystallize_skill(
                    name=str(body.get("name") or ""),
                    goal=str(body.get("goal") or ""),
                    steps=list(body.get("steps") or []),
                    description=str(body.get("description") or ""),
                )
                self._send_json(
                    {
                        "skill": sk,
                        "skills": engine.store.list_skills(),
                        "evolution": engine.evolution.stats(),
                    }
                )
                return

            if path == "/api/self-evolve/scout":
                repo = str(body.get("repo") or "").strip()
                target = str(body.get("target") or "elara-omni").strip()
                focus = str(body.get("focus") or "").strip()
                try:
                    prop = engine.self_evolve.scout_and_propose(repo, target=target, focus=focus)
                    self._send_json({"ok": True, "proposal": prop})
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path == "/api/self-evolve/trial":
                pid = str(body.get("id") or "").strip()
                try:
                    prop = engine.self_evolve.start_workroom_trial(pid)
                    self._send_json({"ok": True, "proposal": prop})
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path == "/api/self-evolve/merge":
                from elara_omni import workrooms

                pid = str(body.get("id") or "").strip()
                files = body.get("files")
                try:
                    res = engine.self_evolve.apply_merge(
                        pid,
                        confirmed=body.get("confirmed") is True,
                        files=files if isinstance(files, list) else None,
                    )
                    self._send_json(res)
                except workrooms.MergeConflictError as exc:
                    self._send_json(
                        {"error": str(exc), "conflicts": exc.conflicts}, status=409
                    )
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/self-evolve/undo":
                from elara_omni import workrooms

                pid = str(body.get("id") or "").strip()
                try:
                    res = engine.self_evolve.undo_merge(
                        pid, confirmed=body.get("confirmed") is True
                    )
                    self._send_json(res)
                except workrooms.MergeConflictError as exc:
                    self._send_json(
                        {"error": str(exc), "conflicts": exc.conflicts}, status=409
                    )
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/memory":
                saved = engine.evolution.save_memory(str(body.get("content") or ""))
                self._send_json({"memory": saved})
                return

            if path == "/api/cortex/compress":
                try:
                    from plugins.devhub_bridge import fetch_active_memory_items

                    dm = fetch_active_memory_items(limit=12)
                except Exception:  # noqa: BLE001
                    dm = []
                res_cx = engine.cortex.compress_global_memory(
                    engine,
                    conv_limit=max(2, min(25, int(body.get("conv_limit") or 10))),
                    trigger="manual",
                    devhub_memories=dm,
                )
                self._send_json(res_cx, status=200 if res_cx.get("ok") else 409)
                return

            if path == "/api/cortex/profile":
                prof = engine.cortex.save_profile(body)
                self._send_json({"ok": True, "profile": prof})
                return

            if path == "/api/cortex/facts":
                rec, status_f = engine.cortex.upsert_fact(
                    str(body.get("content") or ""),
                    category=str(body.get("category") or "preference"),
                    source="manual",
                )
                if rec is None:
                    self._send_json(
                        {"ok": False, "error": "内容过短或包含敏感密钥，已拦截"}, status=400
                    )
                    return
                self._send_json(
                    {
                        "ok": True,
                        "status": status_f,
                        "fact": rec,
                        "facts": engine.cortex.list_facts(),
                    }
                )
                return

            if path.startswith("/api/conversations/") and path.endswith("/stop"):
                cid = path.split("/")[3]
                engine.stop_conversation(cid)
                self._send_json({"ok": True})
                return

            if path == "/api/approvals/resolve":
                aid = str(body.get("approval_id") or "")
                dec = str(body.get("decision") or "deny")
                ok = engine.resolve_approval(aid, dec)
                self._send_json({"ok": ok})
                return

            if path == "/api/channels":
                ch = engine.channels.upsert(body, make_active=bool(body.get("make_active", True)))
                self._send_json(
                    {
                        "channel": ch.public_dict(),
                        "channels": [c.public_dict() for c in engine.channels.list_channels()],
                        "active_channel_id": engine.channels.get_active().id,
                    }
                )
                return

            if path == "/api/channels/activate":
                cid = str(body.get("id") or "")
                engine.channels.set_active(cid)
                self._send_json({"active_channel_id": engine.channels.get_active().id})
                return

            if path == "/api/channels/fetch-models":
                cid = str(body.get("id") or "").strip()
                existing = (
                    next((c for c in engine.channels.list_channels() if c.id == cid), None)
                    if cid
                    else None
                )
                from elara_omni.config import ModelChannel

                probe_ch = ModelChannel(
                    id=cid or "probe",
                    name=str(body.get("name") or (existing.name if existing else "probe")),
                    kind=str(body.get("kind") or (existing.kind if existing else "openai_compat")),
                    base_url=str(
                        body.get("base_url") or (existing.base_url if existing else "")
                    ).strip(),
                    model=str(body.get("model") or (existing.model if existing else "")),
                    api_key=str(
                        body.get("api_key") or (existing.api_key if existing else "")
                    ).strip(),
                    proxy_url=str(
                        body.get("proxy_url") or (existing.proxy_url if existing else "")
                    ).strip(),
                )
                extra_h = (
                    engine.extra_headers_for_channel(probe_ch)
                    if (not probe_ch.api_key and existing is not None)
                    else {}
                )
                ok_m, models_list, msg_m = fetch_channel_models(
                    probe_ch, extra_headers=extra_h
                )
                self._send_json(
                    {"ok": ok_m, "models": models_list, "message": msg_m},
                    status=200 if ok_m else 400,
                )
                return

            if path == "/api/channels/test":
                cid = str(body.get("id") or "")
                found_ch = next((c for c in engine.channels.list_channels() if c.id == cid), None)
                if found_ch is None:
                    self._send_json({"ok": False, "message": "未找到渠道"}, status=404)
                    return
                test_ok, test_msg = test_channel(
                    found_ch, extra_headers=engine.extra_headers_for_channel(found_ch)
                )
                self._send_json({"ok": test_ok, "message": test_msg})
                return

            if path == "/api/agents/install":
                aid = str(body.get("agent_id") or "")
                inst_ok, inst_msg = engine.hub.start_install_agent(aid)
                self._send_json({"ok": inst_ok, "message": inst_msg})
                return

            if path == "/api/bots":
                s_cur = engine.settings.get()
                bot_agent = str(body.get("agent_id") or s_cur.default_agent or "elara").strip()
                bot_ws = str(body.get("workspace") or s_cur.default_workspace).strip()
                goal_cat = str(body.get("goal_category") or "work").strip()
                custom_goal = str(body.get("custom_goal") or "").strip()
                av_id = str(body.get("avatar_id") or "").strip()
                ico_url = str(body.get("icon_url") or "").strip()
                if av_id and not ico_url:
                    av_match = next(
                        (a for a in engine.avatars.list_avatars() if a["id"] == av_id), None
                    )
                    if av_match:
                        ico_url = str(av_match.get("icon_url") or "")
                conv = engine.store.create_conversation(
                    title=str(body.get("name") or custom_goal[:24] or "专属 Bot"),
                    agent_id=bot_agent,
                    workspace=bot_ws,
                )
                bot = engine.bots.create_bot(
                    name=str(body.get("name") or ""),
                    goal_category=goal_cat,
                    custom_goal=custom_goal,
                    role=str(body.get("role") or ""),
                    persona_prompt=str(body.get("persona_prompt") or ""),
                    avatar_id=av_id,
                    icon_url=ico_url,
                    agent_id=bot_agent,
                    workspace=bot_ws,
                    conv_id=str(conv["id"]),
                )
                engine.store.update_conversation(str(conv["id"]), title=str(bot["name"]))
                greeting = (
                    f"Hi！我是你的专属 **{bot['name']}**（{bot['role']}）。\n\n"
                    f"已就绪目标方向：**{bot['goal_summary']}**，"
                    f"当前由 `{bot['agent_id']}` 引擎驱动。"
                    "现在直接告诉我你的第一项任务吧！"
                )
                engine.store.add_message(
                    str(conv["id"]),
                    "assistant",
                    greeting,
                    meta={"bot_id": bot["id"], "agent_id": bot_agent},
                )
                self._send_json(
                    {
                        "ok": True,
                        "bot": bot,
                        "bots": engine.bots.list_bots(),
                        "conversation": engine.store.get_conversation(str(conv["id"])),
                    }
                )
                return

            if path.startswith("/api/bots/") and path.count("/") == 3:
                bid = path.split("/")[3]
                upd = engine.bots.update_bot(bid, **body)
                if upd is None:
                    self._send_json({"ok": False, "error": "未找到该 Bot"}, status=404)
                    return
                if upd.get("conv_id") and upd.get("name"):
                    engine.store.update_conversation(
                        str(upd["conv_id"]),
                        title=str(upd["name"]),
                        agent_id=str(upd.get("agent_id") or "elara"),
                    )
                self._send_json({"ok": True, "bot": upd, "bots": engine.bots.list_bots()})
                return

            if path == "/api/agents/verify-auth":
                aid = str(body.get("agent_id") or "").strip()
                ok_v, msg_v = engine.hub.verify_agent_auth_live(aid)
                self._send_json(
                    {
                        "ok": ok_v,
                        "message": msg_v,
                        "agents": engine.list_agents_status(force_refresh=True),
                    }
                )
                return

            if path == "/api/agents/auth-terminal":
                aid = str(body.get("agent_id") or "").strip()
                auth_ok, auth_msg = engine.hub.launch_auth_terminal(aid)
                self._send_json(
                    {
                        "ok": auth_ok,
                        "message": auth_msg,
                        "agents": engine.list_agents_status(),
                    },
                    status=200 if auth_ok else 400,
                )
                return

            if path == "/api/agents/credentials":
                aid = str(body.get("agent_id") or "").strip()
                if not aid:
                    self._send_json({"ok": False, "error": "缺少 agent_id"}, status=400)
                    return
                try:
                    pub = engine.hub.creds.upsert(
                        aid,
                        pat_token=(
                            str(body["pat_token"])
                            if "pat_token" in body and body["pat_token"] is not None
                            else None
                        ),
                        clear_pat=bool(body.get("clear_pat", False)),
                        region=(
                            str(body["region"])
                            if "region" in body and body["region"] is not None
                            else None
                        ),
                        transport=(
                            str(body["transport"])
                            if "transport" in body and body["transport"] is not None
                            else None
                        ),
                        model=(
                            str(body["model"])
                            if "model" in body and body["model"] is not None
                            else None
                        ),
                    )
                    self._send_json(
                        {
                            "ok": True,
                            "credentials": pub,
                            "agents": engine.list_agents_status(),
                        }
                    )
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if path == "/api/agents/auth-key":
                aid = str(body.get("agent_id") or "").strip()
                api_key = str(body.get("api_key") or "").strip()
                base_url = str(body.get("base_url") or "").strip()
                model = str(body.get("model") or "").strip()
                kind = str(body.get("kind") or "openai_compat").strip()
                if not aid or not api_key:
                    self._send_json({"ok": False, "error": "请填写 API Key"}, status=400)
                    return
                desc = engine.hub.get_descriptor(aid)
                ch_name = f"{desc.name if desc else aid} 专用渠道"
                valid_kind = (
                    kind if kind in ("openai_compat", "anthropic", "ollama") else "openai_compat"
                )
                ch = engine.channels.upsert(
                    {
                        "id": f"agent_{aid}",
                        "name": ch_name,
                        "kind": valid_kind,
                        "base_url": base_url,
                        "model": model,
                        "api_key": api_key,
                        "supports_vision": aid in ("elara", "claude", "codex", "gemini"),
                    },
                    make_active=bool(body.get("make_active", False)),
                )
                self._send_json(
                    {
                        "ok": True,
                        "channel": ch.public_dict(),
                        "channels": [c.public_dict() for c in engine.channels.list_channels()],
                        "agents": engine.list_agents_status(),
                    }
                )
                return

            if path == "/api/agents/custom":
                desc = engine.hub.add_custom_agent(
                    name=str(body.get("name") or ""),
                    binary=str(body.get("binary") or ""),
                    args_template=str(body.get("args_template") or "{prompt}"),
                    subtitle=str(body.get("subtitle") or ""),
                    acp_flag=str(body.get("acp_flag") or ""),
                )
                self._send_json(
                    {"agent": asdict(desc), "agents": engine.list_agents_status()}
                )
                return

            if path == "/api/hive/recipes":
                try:
                    saved_recipe = engine.store.save_recipe(
                        str(body.get("id") or ""),
                        str(body.get("name") or ""),
                        str(body.get("method") or ""),
                    )
                    self._send_json({"recipe": saved_recipe})
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path in {"/api/agents/evaluate", "/api/agents/evaluate/stop", "/api/agents/policy"}:
                try:
                    if path.endswith("/stop"):
                        jid = str(body.get("id") or "")
                        if not jid:
                            raise ValueError("缺少任务编号")
                        engine.lab.cancel(jid)
                        self._send_json({"ok": True})
                    elif path.endswith("/policy"):
                        self._send_json({"policy": engine.lab.policy(str(body.get("mode") or ""))})
                    else:
                        if body.get("confirmed") is not True:
                            raise ValueError("请确认运行合成任务，可能消耗模型额度")
                        suite = str(body.get("suite") or "files-v1").strip() or "files-v1"
                        compare_policies = body.get("compare_policies") is True
                        self._send_json(
                            {
                                "id": engine.lab.start(
                                    body.get("agent_ids", []),
                                    suite=suite,
                                    compare_policies=compare_policies,
                                )
                            }
                        )
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/hive/merge":
                from elara_omni import workrooms

                cid = str(body.get("id") or "").strip()
                raw_member = body.get("member")
                files = body.get("files")
                try:
                    if body.get("confirmed") is not True:
                        raise ValueError("合入原项目前需要显式确认差异（confirmed=true）")
                    if type(raw_member) is not int:
                        raise ValueError("子任务编号必须为整数")
                    mission = engine.store.get_hive_mission(cid)
                    if not mission:
                        raise ValueError("协作记录不存在")
                    members = mission.get("members") or []
                    if not 0 <= raw_member < len(members):
                        raise ValueError("子任务编号无效")
                    member = members[raw_member]
                    source_raw = str(mission.get("source") or "").strip()
                    room_raw = str(member.get("room") or "").strip()
                    if not source_raw or not room_raw:
                        raise ValueError("该子任务未关联源项目目录或工位")
                    root = workrooms.DATA_DIR / "workrooms" / cid
                    before = workrooms.load_baseline(root)
                    if before is None:
                        raise ValueError("缺少任务基线清单，禁止无基线合入")
                    res = workrooms.apply_merge(
                        Path(room_raw),
                        Path(source_raw),
                        before,
                        files=files if isinstance(files, list) else None,
                        backup_root=root,
                    )
                    engine.store.record_hive_merge(
                        cid, raw_member, res["applied"], backup_id=str(res.get("backup_id") or "")
                    )
                    self._send_json(res)
                except workrooms.MergeConflictError as exc:
                    self._send_json(
                        {"error": str(exc), "conflicts": exc.conflicts}, status=409
                    )
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/hive/merge/undo":
                from elara_omni import workrooms

                cid = str(body.get("id") or "").strip()
                raw_member = body.get("member")
                try:
                    if body.get("confirmed") is not True:
                        raise ValueError("撤回合入前需要显式确认（confirmed=true）")
                    if type(raw_member) is not int:
                        raise ValueError("子任务编号必须为整数")
                    mission = engine.store.get_hive_mission(cid)
                    if not mission:
                        raise ValueError("协作记录不存在")
                    members = mission.get("members") or []
                    if not 0 <= raw_member < len(members):
                        raise ValueError("子任务编号无效")
                    member = members[raw_member]
                    merged = member.get("merged") or {}
                    backup_id = str(merged.get("backup_id") or "")
                    if not backup_id:
                        raise ValueError("该次合入未保存备份，无法一键撤回")
                    if merged.get("undone_at"):
                        raise ValueError("该次合入已撤回")
                    source_raw = str(mission.get("source") or "").strip()
                    root = workrooms.DATA_DIR / "workrooms" / cid
                    res = workrooms.undo_merge(root, backup_id, Path(source_raw))
                    engine.store.record_hive_merge_undo(cid, raw_member)
                    self._send_json(res)
                except workrooms.MergeConflictError as exc:
                    self._send_json(
                        {"error": str(exc), "conflicts": exc.conflicts}, status=409
                    )
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/hive/workrooms/cleanup":
                from elara_omni import workrooms

                try:
                    if body.get("confirmed") is not True:
                        raise ValueError("清理旧工位目录需要显式确认（confirmed=true）")
                    keep_recent = max(0, min(20, int(body.get("keep_recent", 3))))
                    active_ids = engine.store.running_hive_ids()
                    res = workrooms.cleanup_workrooms(active_ids, keep_recent=keep_recent)
                    res["stats"] = workrooms.workroom_storage_stats(
                        active_ids, keep_recent=keep_recent
                    )
                    self._send_json(res)
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if path == "/api/hive/run":
                goal = str(body.get("goal") or "").strip()
                try:
                    conv = engine.run_hive_async(
                        goal,
                        body.get("agent_ids", ["elara"]),
                        workspace=str(body.get("workspace") or ""),
                        mode=str(body.get("mode") or "divide"),
                        roles=body.get("roles"),
                        dual=body.get("dual") is True,
                        source=str(body.get("source") or ""),
                        recipe_id=str(body.get("recipe_id") or ""),
                        file_tools=body.get("file_tools") is True,
                    )
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                self._send_json({"conversation": conv})
                return

            if path == "/api/devhub/handoff":
                try:
                    hid, item = create_devhub_handoff(body)
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                mission_id = str(body.get("mission_id") or "").strip()
                if mission_id:
                    engine.store.attach_hive_handoff(
                        mission_id, hid, item["title"], item["kind"]
                    )
                self._send_json(
                    {
                        "ok": True,
                        "handoff_id": hid,
                        "expires_in": int(_HANDOFF_TTL_SECONDS),
                    }
                )
                return

            if path == "/api/terminal/exec":
                cmd = str(body.get("command") or "").strip()
                cwd = str(body.get("cwd") or engine.settings.get().default_workspace)
                if not cmd:
                    self._send_json({"error": "命令不能为空"}, status=400)
                    return
                rk, rsn = classify_shell_risk(cmd)
                if rk == "blocked":
                    self._send_json({"ok": False, "output": rsn}, status=400)
                    return
                proc = run_platform_shell(cmd, Path(cwd), timeout_s=30)
                out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
                self._send_json(
                    {
                        "ok": proc.returncode == 0,
                        "exit_code": proc.returncode,
                        "output": out[:12000],
                    }
                )
                return

            if path == "/api/plans":
                plan = engine.store.add_plan(
                    str(body.get("title") or ""),
                    conv_id=str(body.get("conv_id") or ""),
                    notes=str(body.get("notes") or ""),
                )
                self._send_json({"plan": plan, "plans": engine.store.list_plans()})
                return

            if path == "/api/plans/status":
                engine.store.update_plan(
                    str(body.get("id") or ""),
                    str(body.get("status") or "done"),
                )
                self._send_json({"plans": engine.store.list_plans()})
                return

            if path == "/api/plans/update":
                engine.store.update_plan(
                    str(body.get("id") or ""),
                    status=str(body["status"]) if "status" in body else None,
                    title=str(body["title"]) if "title" in body else None,
                    notes=str(body["notes"]) if "notes" in body else None,
                )
                self._send_json({"ok": True, "plans": engine.store.list_plans()})
                return

            if path == "/api/plans/shutdown":
                reflection = str(body.get("reflection") or "").strip()
                if reflection:
                    cur_mem = engine.evolution.get_memory()
                    stamp = time.strftime("%Y-%m-%d")
                    engine.evolution.save_memory(
                        f"{cur_mem.rstrip()}\n- [{stamp} 每日收尾] {reflection}"
                    )
                rolled = 0
                if body.get("roll_unfinished"):
                    tom = time.strftime("%Y-%m-%d", time.localtime(time.time() + 86400))
                    for pl in engine.store.list_plans():
                        if pl.get("status") == "done":
                            continue
                        raw_n = str(pl.get("notes") or "")
                        if not raw_n.startswith("{"):
                            continue
                        try:
                            meta = json.loads(raw_n)
                        except ValueError:
                            continue
                        if meta.get("kind", "task") == "task" and meta.get("bucket") in (
                            "today",
                            "evening",
                        ):
                            meta["bucket"] = "upcoming"
                            meta["due_date"] = tom
                            meta["date_label"] = "明天"
                            engine.store.update_plan(
                                str(pl["id"]), notes=json.dumps(meta, ensure_ascii=False)
                            )
                            rolled += 1
                self._send_json(
                    {"ok": True, "rolled": rolled, "plans": engine.store.list_plans()}
                )
                return

            if path == "/api/skills":
                sk = engine.store.add_skill(
                    str(body.get("name") or ""),
                    str(body.get("description") or ""),
                    str(body.get("prompt_template") or ""),
                )
                self._send_json(
                    {
                        "skill": sk,
                        "skills": engine.store.list_skills(),
                        "evolution": engine.store.evolution_stats(),
                    }
                )
                return

            if path == "/api/phone/heartbeat":
                self._send_json(PHONE_BRIDGE.heartbeat(body))
                return

            if path == "/api/phone/result":
                cid_cmd = str(body.get("id") or "")
                raw_res = body.get("result")
                res_obj: dict[str, Any] = raw_res if isinstance(raw_res, dict) else {}
                ok_done = PHONE_BRIDGE.complete_command(cid_cmd, res_obj)
                self._send_json({"ok": ok_done})
                return

            if path == "/api/phone/config":
                en = body.get("enabled")
                perms = body.get("permissions")
                self._send_json(
                    PHONE_BRIDGE.update_config(
                        enabled=bool(en) if en is not None else None,
                        permissions=perms if isinstance(perms, dict) else None,
                    )
                )
                return

            if path == "/api/phone/action":
                act = str(body.get("action") or "").strip()
                res_act = PHONE_BRIDGE.execute(act, body)
                self._send_json(res_act)
                return

            if path == "/api/phone/stop":
                self._send_json(PHONE_BRIDGE.emergency_stop())
                return

            if path == "/api/network/adb-reverse":
                client_ip = str(self.client_address[0] or "")
                if client_ip not in ("127.0.0.1", "::1"):
                    self._send_json(
                        {"ok": False, "error": "仅允许在电脑本机界面触发 USB 调试桥接"}, status=403
                    )
                    return
                ok_adb, msg_adb = run_adb_reverse(http_port=port)
                self._send_json({"ok": ok_adb, "message": msg_adb}, status=200 if ok_adb else 400)
                return

            if path == "/api/network/fix-firewall":
                client_ip = str(self.client_address[0] or "")
                if client_ip not in ("127.0.0.1", "::1"):
                    self._send_json(
                        {"ok": False, "error": "仅允许在电脑本机界面触发防火墙放行"}, status=403
                    )
                    return
                ok_fw, msg_fw = launch_firewall_fixer(http_port=port, udp_port=8769)
                self._send_json({"ok": ok_fw, "message": msg_fw}, status=200 if ok_fw else 500)
                return

            if path == "/api/apk/sync":
                s = engine.settings.get()
                res_sync = APK_RELAY.sync_latest(
                    s.ota_manifest_url, force=bool(body.get("force", False))
                )
                lan_url = f"http://{get_lan_ip()}:{port}"
                res_sync["download_page_url"] = f"{lan_url}/download/app"
                res_sync["direct_apk_url"] = f"{lan_url}/download/latest.apk"
                self._send_json(res_sync, status=200 if res_sync.get("ok") else 502)
                return

            if path == "/api/host/self-update":
                try:
                    res_up = apply_host_update(confirmed=bool(body.get("confirmed", False)))
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                    return
                self._send_json(res_up, status=200 if res_up.get("ok") else 409)
                return

            if path == "/api/host/restart":
                if not body.get("confirmed"):
                    self._send_json({"ok": False, "error": "重启主机需要显式确认"}, status=400)
                    return
                self._send_json({"ok": True, "message": "主机将在 1 秒内重启以加载新版本…"})

                def _do_restart() -> None:
                    time.sleep(0.7)
                    os.execv(sys.executable, [sys.executable, *sys.argv])

                threading.Thread(target=_do_restart, daemon=True).start()
                return

            if path == "/api/settings":
                updated = engine.settings.update(body)
                self._send_json({"settings": asdict(updated)})
                return

            self._send_json({"error": "Not Found"}, status=404)

        def do_DELETE(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if not self._check_auth(parsed):
                self._send_json({"error": "Unauthorized"}, status=401)
                return
            if path.startswith("/api/bots/"):
                bid = path.split("/")[3]
                ok_del = engine.bots.delete_bot(bid)
                self._send_json({"ok": ok_del, "bots": engine.bots.list_bots()})
                return
            if path.startswith("/api/conversations/"):
                cid = path.split("/")[3]
                engine.store.delete_conversation(cid)
                self._send_json({"ok": True})
                return
            if path.startswith("/api/channels/"):
                cid = path.split("/")[3]
                engine.channels.delete(cid)
                self._send_json(
                    {"channels": [c.public_dict() for c in engine.channels.list_channels()]}
                )
                return
            if path.startswith("/api/plans/"):
                engine.store.delete_plan(path.split("/")[3])
                self._send_json({"plans": engine.store.list_plans()})
                return
            if path.startswith("/api/hive/recipes/"):
                engine.store.delete_recipe(path.split("/")[-1])
                self._send_json({"ok": True})
                return
            if path.startswith("/api/skills/"):
                engine.store.delete_skill(path.split("/")[3])
                self._send_json({"skills": engine.store.list_skills()})
                return
            if path.startswith("/api/schedules/"):
                lst = engine.dsh_bridge.delete_schedule(path.split("/")[3])
                self._send_json({"schedules": lst})
                return
            if path.startswith("/api/self-evolve/proposals/"):
                engine.self_evolve.delete_proposal(path.split("/")[-1])
                self._send_json({"ok": True})
                return
            if path.startswith("/api/transfer/"):
                tid = path[len("/api/transfer/") :].strip("/")
                self._send_json({"ok": TRANSFER_HUB.delete_item(tid)})
                return
            if path.startswith("/api/avatars/"):
                aid = path.split("/")[3]
                try:
                    engine.avatars.delete_avatar(aid)
                    self._send_json(
                        {
                            "ok": True,
                            "avatars": engine.avatars.list_avatars(),
                            "active_avatar": engine.avatars.get_active(),
                        }
                    )
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return
            if path.startswith("/api/cortex/facts/"):
                fid = path.split("/")[4]
                ok_d = engine.cortex.delete_fact(fid)
                self._send_json({"ok": ok_d, "facts": engine.cortex.list_facts()})
                return
            if path.startswith("/api/lessons/"):
                engine.evolution.delete_lesson(path.split("/")[3])
                self._send_json(
                    {
                        "lessons": engine.evolution.list_lessons(),
                        "evolution": engine.evolution.stats(),
                    }
                )
                return
            self._send_json({"error": "Not Found"}, status=404)

    return OmniHandler


_STT_LOCK = threading.Lock()
_STT_MODEL: Any = None


def _find_ffmpeg_bin() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for pat in (
        Path.home() / "AppData/Local/Microsoft/WinGet/Packages",
        Path("C:/ffmpeg/bin"),
    ):
        if pat.is_dir():
            for cand in pat.rglob("ffmpeg.exe"):
                return str(cand)
    return ""


def _decode_audio_to_f32_16k(raw: bytes, tmp_path: Path) -> Any:
    """Decode WAV/WebM/Opus/MP3/M4A into 16kHz mono float32 numpy array (bypasses PyAV 19 bug)."""
    import io
    import wave

    import numpy as np

    # Fast path 1: standard uncompressed PCM WAV decoded in pure Python (~1 ms)
    if len(raw) >= 44 and raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        try:
            with wave.open(io.BytesIO(raw), "rb") as wf:
                if wf.getcomptype() == "NONE" and wf.getsampwidth() == 2:
                    nch = max(1, wf.getnchannels())
                    sr = max(1, wf.getframerate())
                    frames = wf.readframes(wf.getnframes())
                    arr = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
                    if nch > 1:
                        arr = arr.reshape(-1, nch).mean(axis=1)
                    if sr != 16000 and arr.size > 1:
                        new_len = max(1, int(round(arr.size * 16000.0 / sr)))
                        x_old = np.linspace(0.0, 1.0, arr.size, dtype=np.float32)
                        x_new = np.linspace(0.0, 1.0, new_len, dtype=np.float32)
                        arr = np.interp(x_new, x_old, arr).astype(np.float32)
                    if arr.size >= 800:
                        return arr
        except Exception:  # noqa: BLE001
            pass

    # Universal path 2: FFmpeg -> 16kHz mono f32le PCM pipe (handles WebM/Opus/M4A/MP3/OGG)
    ff = _find_ffmpeg_bin()
    if ff:
        proc = subprocess.run(  # noqa: S603
            [
                ff,
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(tmp_path),
                "-ar",
                "16000",
                "-ac",
                "1",
                "-f",
                "f32le",
                "pipe:1",
            ],
            capture_output=True,
            timeout=20,
            check=False,
        )
        if proc.returncode == 0 and len(proc.stdout) >= 1600:
            return np.frombuffer(proc.stdout, dtype=np.float32).copy()

    # Fallback path 3: PyAV without deprecated metadata_errors kwarg
    import av

    with av.open(str(tmp_path), mode="r") as container:
        resampler = av.audio.resampler.AudioResampler(format="fltp", layout="mono", rate=16000)
        chunks: list[Any] = []
        for frame in container.decode(audio=0):
            for out_f in resampler.resample(frame):
                chunks.append(out_f.to_ndarray().reshape(-1))
        if chunks:
            return np.concatenate(chunks).astype(np.float32)
    raise RuntimeError("音频格式无法解码，请检查麦克风录音格式")


def _transcribe_audio_offline(audio_b64: str, ext: str = "wav") -> tuple[bool, str]:
    """Transcribe voice recording offline via cached faster-whisper (+ cloud fallback)."""
    import base64
    import tempfile

    try:
        raw = base64.b64decode(audio_b64)
    except ValueError:
        return False, "音频解码失败"
    if len(raw) < 400:
        return False, "录音太短，请说话后再发送"

    with tempfile.NamedTemporaryFile(suffix=f".{ext}", delete=False) as tf:
        tf.write(raw)
        tmp_path = Path(tf.name)

    try:
        # Tier 1: Local cached faster-whisper with PyAV-free 16kHz float32 decode (~0.8s offline!)
        try:
            from faster_whisper import WhisperModel

            audio_np = _decode_audio_to_f32_16k(raw, tmp_path)
            global _STT_MODEL
            with _STT_LOCK:
                if _STT_MODEL is None:
                    try:
                        _STT_MODEL = WhisperModel(
                            "base", device="cpu", compute_type="int8", local_files_only=True
                        )
                    except Exception:  # noqa: BLE001
                        _STT_MODEL = WhisperModel("base", device="cpu", compute_type="int8")
                model = _STT_MODEL
            segs, _ = model.transcribe(
                audio_np,
                language="zh",
                vad_filter=True,
                initial_prompt="以下是普通话简体中文语音指令，如打开软件、艾拉拉、切歌、查询。",
            )
            text = "".join(s.text for s in segs).strip()
            if not text:
                segs2, _ = model.transcribe(
                    audio_np,
                    language="zh",
                    vad_filter=False,
                    initial_prompt="以下是普通话简体中文语音指令。",
                )
                text = "".join(s.text for s in segs2).strip()
            if text:
                return True, text
            return False, "未识别到清晰语音，请靠近麦克风重试"
        except Exception as local_exc:  # noqa: BLE001
            last_err = f"{type(local_exc).__name__}: {local_exc}"

        # Tier 2: Cloud Whisper/SenseVoice fallback via any configured SiliconFlow/OpenAI/Groq key
        try:
            from elara_omni.config import ChannelStore

            chs = ChannelStore().list_channels()
            stt_ch = next(
                (
                    c
                    for c in chs
                    if c.api_key.strip()
                    and any(
                        h in (c.base_url or "").lower()
                        for h in ("siliconflow", "openai.com", "groq.com")
                    )
                ),
                None,
            )
            if stt_ch is not None:
                boundary = f"----ElaraStt{secrets.token_hex(6)}"
                base_low = stt_ch.base_url.lower()
                mdl = (
                    "FunAudioLLM/SenseVoiceSmall"
                    if "siliconflow" in base_low
                    else ("whisper-large-v3-turbo" if "groq" in base_low else "whisper-1")
                )
                parts = [
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="model"\r\n\r\n{mdl}\r\n',
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="language"\r\n\r\nzh\r\n',
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="file"; filename="voice.{ext}"\r\n'
                    f"Content-Type: audio/{ext}\r\n\r\n",
                ]
                payload = (
                    "".join(parts).encode()
                    + raw
                    + f"\r\n--{boundary}--\r\n".encode()
                )
                req = urllib.request.Request(
                    f"{stt_ch.base_url.rstrip('/')}/audio/transcriptions",
                    data=payload,
                    headers={
                        "Authorization": f"Bearer {stt_ch.api_key.strip()}",
                        "Content-Type": f"multipart/form-data; boundary={boundary}",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
                    out_j = json.loads(resp.read().decode("utf-8", "ignore"))
                if out_j.get("text"):
                    return True, str(out_j["text"]).strip()
        except Exception:  # noqa: BLE001
            pass

        return False, f"离线语音转文字暂不可用（{last_err}）"
    finally:
        tmp_path.unlink(missing_ok=True)


def _start_lan_discovery_beacon(http_port: int, udp_port: int = 8769) -> None:
    """Reply to LAN UDP broadcast probes so mobile app finds host even if Wi-Fi IP changes."""

    def _loop() -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", udp_port))
            while True:
                data, addr = sock.recvfrom(1024)
                if data.strip() != b"ELARA_OMNI_DISCOVER":
                    continue
                peer_ip = str(addr[0] or "")
                peer_prefix = ".".join(peer_ip.split(".")[:3]) + "." if "." in peer_ip else ""
                all_ips = list_local_lan_ips()
                best_ip = next(
                    (ip for ip in all_ips if peer_prefix and ip.startswith(peer_prefix)),
                    get_lan_ip(),
                )
                reply = json.dumps(
                    {
                        "app": "elara-omni",
                        "host": socket.gethostname(),
                        "lan_url": f"http://{best_ip}:{http_port}",
                        "all_lan_urls": [f"http://{ip}:{http_port}" for ip in all_ips],
                        "port": http_port,
                        "version": VERSION,
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                sock.sendto(reply, addr)
        except OSError:
            pass
        finally:
            sock.close()

    threading.Thread(target=_loop, name="elara-lan-beacon", daemon=True).start()


def main() -> int:
    parser = argparse.ArgumentParser(description="ELARA Omni Host Server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    engine = OmniEngine()
    httpd = ThreadingHTTPServer((args.host, args.port), _make_handler(engine, args.port))
    engine.store.recover_hives()
    _start_lan_discovery_beacon(args.port)

    def _warmup_caches() -> None:
        try:
            engine.hub.list_agents_status()
            engine.account_snapshot(force=False, non_blocking=False)
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=_warmup_caches, name="elara-warmup", daemon=True).start()
    lan = get_lan_ip()
    tok = engine.settings.get().pairing_token
    binfo = get_build_info()
    dirty_tag = "*" if binfo["dirty"] else ""
    print(f"[ELARA Omni v{VERSION} · {binfo['commit']}{dirty_tag}] Host running:")
    print(f"  Desktop : http://127.0.0.1:{args.port}")
    print(f"  Mobile  : http://{lan}:{args.port}/?token={tok}")
    sys.stdout.flush()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
