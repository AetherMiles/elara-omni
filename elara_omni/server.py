"""ELARA Omni Microkernel HTTP + SSE Host Server (Desktop Web + LAN Mobile App Backend).

All `/api/*` endpoints live declaratively in `elara_omni/routes/*` and hot-pluggable
`elara_omni/modules/*/plugin.py` packages assembled via `build_runtime_router()`.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import socket
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from elara_omni import VERSION
from elara_omni.apk_relay import APK_RELAY, list_local_lan_ips, render_apk_download_page
from elara_omni.config import get_build_info, get_lan_ip
from elara_omni.engine import OmniEngine
from elara_omni.feature_plugins import FeatureRegistry
from elara_omni.pairing import (
    create_devhub_handoff as create_devhub_handoff,
)
from elara_omni.pairing import (
    create_pair_request as create_pair_request,
)
from elara_omni.pairing import (
    decide_pair_request as decide_pair_request,
)
from elara_omni.pairing import (
    exchange_pairing_code as exchange_pairing_code,
)
from elara_omni.pairing import (
    get_devhub_handoff as get_devhub_handoff,
)
from elara_omni.pairing import (
    get_short_pin as get_short_pin,
)
from elara_omni.pairing import (
    list_pending_pair_requests as list_pending_pair_requests,
)
from elara_omni.pairing import (
    poll_pair_request as poll_pair_request,
)
from elara_omni.router import OmniRouter
from elara_omni.routes.agents_channels_routes import register_agents_channels_routes
from elara_omni.routes.bots_routes import register_bots_routes
from elara_omni.routes.companion_routes import register_companion_routes
from elara_omni.routes.conversations_routes import register_conversations_routes
from elara_omni.routes.hive_routes import register_hive_routes
from elara_omni.routes.phone_routes import register_phone_routes
from elara_omni.routes.system_host_routes import register_system_host_routes
from elara_omni.stt_audio import (
    _decode_audio_to_f32_16k as _decode_audio_to_f32_16k,
)
from elara_omni.stt_audio import (
    _find_ffmpeg_bin as _find_ffmpeg_bin,
)

WEB_DIR = Path(__file__).resolve().parent / "web"

_LOCAL_ASSET_RE = re.compile(
    r'((?:src|href)=["\'])(/[A-Za-z0-9_./-]+\.(?:js|css))(?:\?[^"\']*)?(["\'])'
)

STATIC_SHELL_FILES: frozenset[str] = frozenset(
    {
        "/",
        "/index.html",
        "/css_tokens.css",
        "/css_shell.css",
        "/css_chat.css",
        "/css_pages.css",
        "/css_modules_mobile.css",
        "/styles.css",
        "/voice.css",
        "/call.css",
        "/planner.css",
        "/app.js",
        "/chat_stream.js",
        "/agents_view.js",
        "/settings_view.js",
        "/auth_models.js",
        "/host_link.js",
        "/cortex_ui.js",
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
        "/module_registry.js",
        "/mobile_pilot_ui.js",
        "/mobile_local_backend.js",
        "/station.css",
        "/lab.js",
        "/lab.css",
        "/hive.css",
        "/manifest.json",
        "/elara-icon.png",
    }
)


def render_versioned_index_html(web_dir: Path = WEB_DIR) -> bytes:
    """Serve `index.html` with automatic file-mtime cache-busting on local JS/CSS assets."""
    raw = (web_dir / "index.html").read_text(encoding="utf-8")

    def _stamp(match: re.Match[str]) -> str:
        prefix, rel_url, suffix = match.group(1), match.group(2), match.group(3)
        rel = rel_url.lstrip("/")
        if rel.startswith("vendor/") or ".." in rel:
            return match.group(0)
        asset = (web_dir / rel).resolve()
        if asset.is_file():
            tag = format(int(asset.stat().st_mtime), "x")
            return f"{prefix}{rel_url}?v={tag}{suffix}"
        return match.group(0)

    return _LOCAL_ASSET_RE.sub(_stamp, raw).encode("utf-8")


def build_runtime_router(engine: OmniEngine) -> tuple[OmniRouter, FeatureRegistry]:
    """Assemble the declarative HTTP router, runtime disable guard, and all FeaturePlugins."""
    router = OmniRouter()
    features = FeatureRegistry()
    features.discover()

    register_system_host_routes(router, engine)
    register_conversations_routes(router, engine)
    register_agents_channels_routes(router, engine)
    register_hive_routes(router, engine)
    register_bots_routes(router, engine)
    register_companion_routes(router, engine)
    register_phone_routes(router, engine)

    features.mount_routes(router, engine)
    if getattr(engine, "registry", None) is not None:
        features.mount_tools(engine.registry)

    plugin_ids = {p.id for p in features.list_plugins()}

    def _is_owner_active(owner: str) -> bool:
        if owner not in plugin_ids:
            return True
        if getattr(engine, "settings", None) is None:
            return True
        return owner not in set(engine.settings.get().disabled_modules or ())

    router.set_owner_active_checker(_is_owner_active)
    return router, features


def _make_handler(engine: OmniEngine, port: int) -> type[BaseHTTPRequestHandler]:
    router, features = build_runtime_router(engine)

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

            if path in STATIC_SHELL_FILES:
                fname = "index.html" if path == "/" else path.lstrip("/")
                fpath = WEB_DIR / fname
                if fpath.exists():
                    if fname == "index.html":
                        self._send_bytes(
                            render_versioned_index_html(WEB_DIR),
                            "text/html; charset=utf-8",
                            extra_headers={"Cache-Control": "no-store, must-revalidate"},
                        )
                        return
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

            if path.startswith("/modules/"):
                mod_asset = features.serve_static(path)
                if mod_asset is not None:
                    raw_mod, mod_ct = mod_asset
                    self._send_bytes(
                        raw_mod,
                        mod_ct,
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

            if router.dispatch("GET", path, parsed, qs, self, engine, port):
                return
            if not self._check_auth(parsed):
                self._send_json({"error": "需要主机配对码（X-Elara-Token）"}, status=401)
                return
            self._send_json({"error": "Not Found"}, status=404)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if router.dispatch("POST", parsed.path, parsed, qs, self, engine, port):
                return
            if not self._check_auth(parsed):
                self._send_json({"error": "需要主机配对码（X-Elara-Token）"}, status=401)
                return
            self._send_json({"error": "Not Found"}, status=404)

        def do_DELETE(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if router.dispatch("DELETE", parsed.path, parsed, qs, self, engine, port):
                return
            if not self._check_auth(parsed):
                self._send_json({"error": "需要主机配对码（X-Elara-Token）"}, status=401)
                return
            self._send_json({"error": "Not Found"}, status=404)

    return OmniHandler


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
            if (
                not os.environ.get("ELARA_SKIP_APK_AUTO_SYNC")
                and APK_RELAY.cached_info().get("stale")
            ):
                APK_RELAY.sync_latest(engine.settings.get().ota_manifest_url)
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
