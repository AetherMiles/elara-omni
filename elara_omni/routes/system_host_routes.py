"""Dedicated System, Bootstrap, Pairing, LAN/APK, Transfer, DevHub Bridge & Host routes."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import sys
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import asdict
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
    run_adb_reverse,
)
from elara_omni.backup_service import (
    create_omni_backup,
    default_backup_root,
    list_omni_backups,
    next_backup_destination,
    prune_omni_backups,
    validate_omni_backup,
)
from elara_omni.config import CHANNEL_PRESETS, DATA_DIR, get_build_info, get_lan_ip
from elara_omni.pairing import (
    _HANDOFF_TTL_SECONDS,
    create_devhub_handoff,
    create_pair_request,
    decide_pair_request,
    exchange_pairing_code,
    get_devhub_handoff,
    get_short_pin,
    list_pending_pair_requests,
    poll_pair_request,
)
from elara_omni.phone_bridge import PHONE_BRIDGE
from elara_omni.qr_svg import qr_svg_bytes
from elara_omni.router import OmniRouter, RequestContext
from elara_omni.tools import classify_shell_risk, run_platform_shell
from elara_omni.transfer_hub import TRANSFER_HUB, merge_brain_payload


def register_system_host_routes(router: OmniRouter, engine: Any) -> None:
    """Register core host, pairing, LAN/APK, transfer, files, terminal & settings endpoints."""

    # ── Public (Unauthenticated) Health, Pairing & DevHub Handoff Receipt Endpoints ──

    @router.get("/api/health", auth_required=False, owner="system")
    def _health(ctx: RequestContext) -> None:
        binfo = get_build_info()
        ctx.send_json(
            {
                "ok": True,
                "version": VERSION,
                "channel": BUILD_CHANNEL,
                "commit": binfo["commit"],
                "dirty": binfo["dirty"],
                "started_at": binfo["started_at"],
                "host_lan_url": f"http://{get_lan_ip()}:{ctx.port}",
            }
        )

    @router.get("/api/pair/poll", auth_required=False, owner="system")
    def _pair_poll(ctx: RequestContext) -> None:
        ctx.send_json(poll_pair_request(ctx.query_one("rid").strip()))

    @router.post("/api/pair/exchange-pin", auth_required=False, owner="system")
    def _pair_exchange_pin(ctx: RequestContext) -> None:
        body = ctx.read_json()
        raw_c = str(body.get("code") or "")
        st_c, out_c = exchange_pairing_code(
            raw_c, engine.settings.get().pairing_token, ctx.client_ip
        )
        ctx.send_json(out_c, status=st_c)

    @router.post("/api/pair/request", auth_required=False, owner="system")
    def _pair_request(ctx: RequestContext) -> None:
        body = ctx.read_json()
        dev = str(body.get("device") or "手机设备")
        ctx.send_json(create_pair_request(ctx.client_ip, dev))

    @router.get("/api/devhub/handoff/{hid}", auth_required=False, owner="system")
    def _get_handoff(ctx: RequestContext) -> None:
        item = get_devhub_handoff(ctx.params["hid"].strip("/"))
        if item is None:
            ctx.send_json({"error": "交接票据不存在或已过期"}, status=404)
            return
        ctx.send_json(item)

    # ── Authenticated Bootstrap, System, DevHub Bridge & Workspace Tools ──

    @router.get("/api/bootstrap", owner="system")
    def _bootstrap(ctx: RequestContext) -> None:
        s = engine.settings.get()
        lan = get_lan_ip()
        pair_url = f"http://{lan}:{ctx.port}/?token={s.pairing_token}"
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
        ctx.send_json(
            {
                "version": VERSION,
                "channel": BUILD_CHANNEL,
                "commit": binfo["commit"],
                "dirty": binfo["dirty"],
                "started_at": binfo["started_at"],
                "host": {
                    "lan_ip": lan,
                    "port": ctx.port,
                    "lan_url": f"http://{lan}:{ctx.port}",
                    "pair_url": pair_url,
                    "pairing_token": s.pairing_token,
                    "short_pin": pin_code,
                    "short_pin_ttl": pin_ttl,
                    "is_localhost": ctx.client_ip in ("127.0.0.1", "::1"),
                    "platform": sys.platform,
                    "shell_name": "PowerShell" if sys.platform == "win32" else "Bash / Shell",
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

    @router.get("/api/plugins", owner="system")
    def _plugins_overview(ctx: RequestContext) -> None:
        ctx.send_json({"plugins": engine.list_plugins_overview()})

    @router.get("/api/devhub/approvals", owner="system")
    def _devhub_approvals(ctx: RequestContext) -> None:
        raw_ids = ctx.query_one("handoff_ids")
        h_ids = [x.strip() for x in raw_ids.split(",") if x.strip()]
        try:
            from plugins.devhub_bridge import query_handoff_approvals

            items = query_handoff_approvals(h_ids)
        except Exception:  # noqa: BLE001
            items = []
        ctx.send_json({"approvals": items})

    @router.get("/api/devhub/summary", owner="system")
    def _devhub_summary(ctx: RequestContext) -> None:
        try:
            from plugins.devhub_bridge import query_workspace_snapshot

            ctx.send_json(query_workspace_snapshot())
        except Exception:  # noqa: BLE001
            ctx.send_json({"available": False})

    @router.post("/api/devhub/handoff", owner="system")
    def _create_handoff(ctx: RequestContext) -> None:
        body = ctx.read_json()
        try:
            hid, item = create_devhub_handoff(body)
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=400)
            return
        mission_id = str(body.get("mission_id") or "").strip()
        if mission_id:
            engine.store.attach_hive_handoff(mission_id, hid, item["title"], item["kind"])
        ctx.send_json({"ok": True, "handoff_id": hid, "expires_in": int(_HANDOFF_TTL_SECONDS)})

    @router.get("/api/files", owner="system")
    def _browse_files(ctx: RequestContext) -> None:
        raw_dir = ctx.query_one("path", engine.settings.get().default_workspace)
        p = Path(raw_dir).expanduser()
        if not p.exists():
            ctx.send_json({"error": f"路径不存在：{p}"}, status=404)
            return
        if p.is_file():
            txt = p.read_text(encoding="utf-8", errors="replace")[:30000]
            ctx.send_json({"kind": "file", "path": str(p), "content": txt})
            return
        entries = []
        for c in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:120]:
            try:
                sz = 0 if c.is_dir() else c.stat().st_size
            except OSError:
                sz = 0
            entries.append({"name": c.name, "path": str(c), "is_dir": c.is_dir(), "size": sz})
        ctx.send_json({"kind": "dir", "path": str(p), "parent": str(p.parent), "entries": entries})

    @router.get("/api/media/status", owner="system")
    def _media_status(ctx: RequestContext) -> None:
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
        ctx.send_json(
            {
                "comfyui_url": url,
                "comfyui_online": comfy_ok,
                "queue_running": running,
                "queue_pending": pending,
                "devhub_url": engine.settings.get().devhub_url,
            }
        )

    @router.get("/api/pair/pending", owner="system")
    def _pair_pending(ctx: RequestContext) -> None:
        pin_code, pin_ttl = get_short_pin(rotate=ctx.query_one("rotate", "0") in ("1", "true"))
        ctx.send_json(
            {
                "requests": list_pending_pair_requests(),
                "short_pin": pin_code,
                "short_pin_ttl": pin_ttl,
            }
        )

    @router.post("/api/pair/decide", owner="system")
    def _pair_decide(ctx: RequestContext) -> None:
        body = ctx.read_json()
        rid = str(body.get("rid") or "").strip()
        dec = str(body.get("decision") or "deny").strip()
        ok_d = decide_pair_request(rid, dec, engine.settings.get().pairing_token)
        ctx.send_json({"ok": ok_d, "requests": list_pending_pair_requests()})

    @router.get("/api/pair-qr.svg", owner="system")
    def _pair_qr(ctx: RequestContext) -> None:
        s = engine.settings.get()
        pair_url = f"http://{get_lan_ip()}:{ctx.port}/?token={s.pairing_token}"
        ctx.send_bytes(qr_svg_bytes(pair_url), "image/svg+xml; charset=utf-8")

    @router.get("/api/apk-qr.svg", owner="system")
    def _apk_qr(ctx: RequestContext) -> None:
        dl_url = f"http://{get_lan_ip()}:{ctx.port}/download/app"
        ctx.send_bytes(qr_svg_bytes(dl_url), "image/svg+xml; charset=utf-8")

    @router.get("/api/network/diagnose", owner="system")
    def _net_diag(ctx: RequestContext) -> None:
        ctx.send_json(diagnose_lan_connectivity(http_port=ctx.port, udp_port=8769))

    @router.post("/api/network/adb-reverse", owner="system")
    def _net_adb_reverse(ctx: RequestContext) -> None:
        if ctx.client_ip not in ("127.0.0.1", "::1"):
            ctx.send_json(
                {"ok": False, "error": "仅允许在电脑本机界面触发 USB 调试桥接"}, status=403
            )
            return
        ok_adb, msg_adb = run_adb_reverse(http_port=ctx.port)
        ctx.send_json({"ok": ok_adb, "message": msg_adb}, status=200 if ok_adb else 400)

    @router.post("/api/network/fix-firewall", owner="system")
    def _net_fix_fw(ctx: RequestContext) -> None:
        if ctx.client_ip not in ("127.0.0.1", "::1"):
            ctx.send_json({"ok": False, "error": "仅允许在电脑本机界面触发防火墙放行"}, status=403)
            return
        ok_fw, msg_fw = launch_firewall_fixer(http_port=ctx.port, udp_port=8769)
        ctx.send_json({"ok": ok_fw, "message": msg_fw}, status=200 if ok_fw else 500)

    @router.get("/api/apk/status", owner="system")
    def _apk_status(ctx: RequestContext) -> None:
        lan_url = f"http://{get_lan_ip()}:{ctx.port}"
        ctx.send_json(
            {
                "host_version": VERSION,
                "download_page_url": f"{lan_url}/download/app",
                "direct_apk_url": f"{lan_url}/download/latest.apk",
                **APK_RELAY.cached_info(),
            }
        )

    @router.post("/api/apk/sync", owner="system")
    def _apk_sync(ctx: RequestContext) -> None:
        body = ctx.read_json()
        s = engine.settings.get()
        res_sync = APK_RELAY.sync_latest(s.ota_manifest_url, force=bool(body.get("force", False)))
        lan_url = f"http://{get_lan_ip()}:{ctx.port}"
        res_sync.setdefault("host_version", VERSION)
        res_sync["download_page_url"] = f"{lan_url}/download/app"
        res_sync["direct_apk_url"] = f"{lan_url}/download/latest.apk"
        ctx.send_json(res_sync, status=200 if res_sync.get("ok") else 502)

    @router.get("/api/host/update-check", owner="system")
    def _host_update_check(ctx: RequestContext) -> None:
        ctx.send_json(check_host_update())

    @router.post("/api/host/self-update", owner="system")
    def _host_self_update(ctx: RequestContext) -> None:
        body = ctx.read_json()
        try:
            res_up = apply_host_update(confirmed=bool(body.get("confirmed", False)))
        except ValueError as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)
            return
        ctx.send_json(res_up, status=200 if res_up.get("ok") else 409)

    @router.post("/api/host/restart", owner="system")
    def _host_restart(ctx: RequestContext) -> None:
        body = ctx.read_json()
        if not body.get("confirmed"):
            ctx.send_json({"ok": False, "error": "重启主机需要显式确认"}, status=400)
            return
        ctx.send_json({"ok": True, "message": "主机将在 1 秒内重启以加载新版本…"})

        def _do_restart() -> None:
            time.sleep(0.7)
            os.execv(sys.executable, [sys.executable, *sys.argv])

        threading.Thread(target=_do_restart, daemon=True).start()

    @router.get("/api/transfer/list", owner="system")
    def _transfer_list(ctx: RequestContext) -> None:
        lan_url = f"http://{get_lan_ip()}:{ctx.port}"
        items = [
            {**it, "download_url": f"{lan_url}/api/transfer/download/{it['id']}"}
            for it in TRANSFER_HUB.list_items()
        ]
        ctx.send_json({"items": items})

    @router.get("/api/transfer/download/{tid}", owner="system")
    def _transfer_download(ctx: RequestContext) -> None:
        fp, meta = TRANSFER_HUB.get_file(ctx.params["tid"].strip("/"))
        if not fp or not meta:
            ctx.send_json({"error": "文件不存在或已删除"}, status=404)
            return
        ctype, _ = mimetypes.guess_type(str(fp))
        quoted = urllib.parse.quote(str(meta["filename"]))
        ctx.send_bytes(
            fp.read_bytes(),
            ctype or "application/octet-stream",
            extra_headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
                "Cache-Control": "no-store",
            },
        )

    @router.post("/api/transfer/upload", owner="system")
    def _transfer_upload(ctx: RequestContext) -> None:
        body_t = ctx.read_json(max_bytes=28_000_000)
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
            ctx.send_json({"ok": True, "item": item})
        except (ValueError, OSError) as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    @router.post("/api/transfer/sync-brain", owner="system")
    def _transfer_sync_brain(ctx: RequestContext) -> None:
        ctx.send_json(merge_brain_payload(engine, ctx.read_json()))

    @router.delete("/api/transfer/{tid}", owner="system")
    def _transfer_delete(ctx: RequestContext) -> None:
        ctx.send_json({"ok": TRANSFER_HUB.delete_item(ctx.params["tid"].strip("/"))})

    @router.get("/api/backup/status", owner="system")
    def _backup_status(ctx: RequestContext) -> None:
        bk_root = default_backup_root()
        snaps = list_omni_backups(bk_root, limit=12)
        total_bytes = sum(int(s.get("total_bytes") or 0) for s in snaps)
        ctx.send_json(
            {
                "ok": True,
                "snapshot_count": len(snaps),
                "total_bytes": total_bytes,
                "latest": snaps[0] if snaps else None,
                "snapshots": snaps,
            }
        )

    @router.post("/api/backup/create", owner="system")
    def _backup_create(ctx: RequestContext) -> None:
        bk_root = default_backup_root()
        try:
            dest = next_backup_destination(bk_root, prefix="omni")
            manifest = create_omni_backup(DATA_DIR, dest, include_secrets=False)
            validate_omni_backup(dest)
            snaps = list_omni_backups(bk_root, limit=12)
            ctx.send_json(
                {
                    "ok": True,
                    "name": dest.name,
                    "file_count": len(manifest["files"]),
                    "created_at": manifest["created_at"],
                    "snapshots": snaps,
                }
            )
        except (ValueError, OSError) as exc:
            ctx.send_json({"ok": False, "error": f"备份失败：{exc}"}, status=500)

    @router.post("/api/backup/prune", owner="system")
    def _backup_prune(ctx: RequestContext) -> None:
        body = ctx.read_json()
        if not body.get("confirmed"):
            ctx.send_json({"ok": False, "error": "清理旧快照需要显式确认"}, status=400)
            return
        keep_last = max(1, min(50, int(body.get("keep_last") or 5)))
        bk_root = default_backup_root()
        if not bk_root.is_dir():
            ctx.send_json({"ok": True, "kept": [], "removed": [], "snapshots": []})
            return
        try:
            res = prune_omni_backups(bk_root, keep_last=keep_last)
            snaps = list_omni_backups(bk_root, limit=12)
            ctx.send_json({"ok": True, **res, "snapshots": snaps})
        except (ValueError, OSError) as exc:
            ctx.send_json({"ok": False, "error": f"清理失败：{exc}"}, status=400)

    @router.get("/api/version/check", owner="system")
    def _version_check(ctx: RequestContext) -> None:
        s = engine.settings.get()
        latest = VERSION
        download_url = ""
        notes = "当前已是最新稳定版本。"
        m = fetch_remote_manifest(s.ota_manifest_url)
        if m:
            latest = str(m.get("version") or VERSION)
            download_url = str(m.get("apk_url") or "")
            notes = str(m.get("notes") or "")
        lan_url = f"http://{get_lan_ip()}:{ctx.port}"
        cached = APK_RELAY.cached_info()
        ctx.send_json(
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

    @router.post("/api/terminal/exec", owner="system")
    def _terminal_exec(ctx: RequestContext) -> None:
        body = ctx.read_json()
        cmd = str(body.get("command") or "").strip()
        cwd = str(body.get("cwd") or engine.settings.get().default_workspace)
        if not cmd:
            ctx.send_json({"error": "命令不能为空"}, status=400)
            return
        rk, rsn = classify_shell_risk(cmd)
        if rk == "blocked":
            ctx.send_json({"ok": False, "output": rsn}, status=400)
            return
        proc = run_platform_shell(cmd, Path(cwd), timeout_s=30)
        out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        ctx.send_json(
            {"ok": proc.returncode == 0, "exit_code": proc.returncode, "output": out[:12000]}
        )

    @router.post("/api/settings", owner="system")
    def _update_settings(ctx: RequestContext) -> None:
        updated = engine.settings.update(ctx.read_json())
        ctx.send_json({"settings": asdict(updated)})
