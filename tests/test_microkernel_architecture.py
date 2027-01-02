"""Architecture & regression tests for ELARA Omni's microkernel router and FeaturePlugin host."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

from elara_omni.config import PROJECT_ROOT
from elara_omni.engine import OmniEngine
from elara_omni.feature_plugins import FeaturePlugin, FeatureRegistry
from elara_omni.router import OmniRouter, RequestContext
from elara_omni.server import _make_handler, build_runtime_router, render_versioned_index_html


class _DummyHandler:
    def __init__(self, authed: bool = True) -> None:
        self.authed = authed
        self.client_address = ("127.0.0.1", 12345)
        self.sent: list[tuple[int, Any]] = []

    def _check_auth(self, _parsed: Any) -> bool:
        return self.authed

    def _send_json(self, data: Any, status: int = 200) -> None:
        self.sent.append((status, data))

    def _send_bytes(
        self,
        body: bytes,
        ctype: str,
        status: int = 200,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.sent.append((status, (body, ctype, extra_headers)))

    def _read_json(self, max_bytes: int = 12_000_000) -> dict[str, Any]:
        del max_bytes
        return {"ping": "pong"}


class TestMicrokernelArchitecture(unittest.TestCase):
    def test_omni_router_params_auth_and_duplicate_collision(self) -> None:
        router = OmniRouter()

        @router.get("/api/items/{item_id}", owner="demo")
        def _get_item(ctx: RequestContext) -> None:
            ctx.send_json({"id": ctx.params["item_id"], "q": ctx.query_one("q")})

        @router.get("/api/public/ping", auth_required=False, owner="demo")
        def _ping(ctx: RequestContext) -> None:
            ctx.send_json({"pong": True})

        # Parameterized duplicate collision MUST fail loudly at startup.
        with self.assertRaises(ValueError):

            @router.get("/api/items/{other_id}", owner="collision")
            def _dup(ctx: RequestContext) -> None:
                ctx.send_json({})

        # Authenticated parameterized request succeeds.
        h_ok = _DummyHandler(authed=True)
        parsed = urllib.parse.urlparse("/api/items/abc_123?q=hello")
        handled = router.dispatch("GET", parsed.path, parsed, {"q": ["hello"]}, h_ok, None, 8765)
        self.assertTrue(handled)
        self.assertEqual(h_ok.sent, [(200, {"id": "abc_123", "q": "hello"})])

        # Unauthenticated request on protected route returns 401.
        h_no = _DummyHandler(authed=False)
        handled_no = router.dispatch("GET", parsed.path, parsed, {}, h_no, None, 8765)
        self.assertTrue(handled_no)
        self.assertEqual(h_no.sent[0][0], 401)

        # Unauthenticated request on public route succeeds.
        h_pub = _DummyHandler(authed=False)
        p_pub = urllib.parse.urlparse("/api/public/ping")
        handled_pub = router.dispatch("GET", p_pub.path, p_pub, {}, h_pub, None, 8765)
        self.assertTrue(handled_pub)
        self.assertEqual(h_pub.sent, [(200, {"pong": True})])

    def test_feature_registry_discovers_mobile_pilot_and_jails_static_files(self) -> None:
        reg = FeatureRegistry()
        discovered = reg.discover()
        ids = [p.id for p in discovered]
        self.assertIn("mobile_pilot", ids)

        router = OmniRouter()
        reg.mount_routes(router, engine=None)
        manifest = reg.manifest_list(router)
        mp_meta = next((m for m in manifest if m["id"] == "mobile_pilot"), None)
        self.assertIsNotNone(mp_meta)
        assert mp_meta is not None
        self.assertEqual(mp_meta["view_id"], "pilot")
        self.assertTrue(mp_meta["builtin_html"])
        self.assertEqual(mp_meta["route_count"], 7)

        # Verify jailed static asset serving + path traversal rejection.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            web_dir = root / "web"
            web_dir.mkdir()
            (web_dir / "panel.js").write_text("console.log('ok');", encoding="utf-8")
            (root / "secret.txt").write_text("TOP_SECRET", encoding="utf-8")

            reg.register(
                FeaturePlugin(
                    id="demo_ext",
                    name="Demo Ext",
                    static_dir=web_dir,
                    web_scripts=("panel.js",),
                )
            )
            hit = reg.serve_static("/modules/demo_ext/panel.js")
            self.assertIsNotNone(hit)
            assert hit is not None
            self.assertIn(b"console.log", hit[0])

            # Path traversal attempts MUST return None.
            self.assertIsNone(reg.serve_static("/modules/demo_ext/../secret.txt"))
            self.assertIsNone(reg.serve_static("/modules/demo_ext/..\\secret.txt"))
            self.assertIsNone(reg.serve_static("/modules/unknown/panel.js"))

    def test_server_has_no_hardcoded_extracted_routes_and_live_http_roundtrip(self) -> None:
        srv_src = (PROJECT_ROOT / "elara_omni" / "server.py").read_text(encoding="utf-8")
        self.assertLessEqual(
            len(srv_src.splitlines()), 650, "server.py must remain a slim microkernel shell"
        )
        self.assertNotIn('if path == "/api/', srv_src)
        self.assertNotIn('path.startswith("/api/', srv_src)

        engine = OmniEngine()
        router, features = build_runtime_router(engine)
        for pid in ("mobile_pilot", "avatars_live2d", "skydive", "self_evolve"):
            self.assertIsNotNone(features.get(pid), f"Missing builtin FeaturePlugin {pid}")
        self.assertGreaterEqual(len(router.routes_summary()), 140)
        self.assertIsNotNone(router.match("GET", "/api/modules"))
        self.assertIsNotNone(router.match("GET", "/api/bots"))
        self.assertIsNotNone(router.match("POST", "/api/bots/bot_1"))
        self.assertIsNotNone(router.match("DELETE", "/api/bots/bot_1"))
        self.assertIsNotNone(router.match("GET", "/api/phone/status"))
        self.assertIsNotNone(router.match("GET", "/api/mobile-pilot/status"))
        self.assertIsNotNone(router.match("GET", "/api/avatars/av_1/live2d/model/foo.json"))
        self.assertIsNotNone(router.match("GET", "/api/avatars/av_1/rig2d/export.zip"))
        self.assertIsNotNone(router.match("POST", "/api/avatars/av_1/auto-decompose"))

        # Verify runtime module disable enforcement returns 503 when disabled
        router_guard = OmniRouter()
        router_guard.set_owner_active_checker(lambda owner: owner != "skydive")

        @router_guard.get("/api/skydive/status", owner="skydive")
        def _sky(ctx: RequestContext) -> None:
            ctx.send_json({"ok": True})

        h_dis = _DummyHandler(authed=True)
        p_sky = urllib.parse.urlparse("/api/skydive/status")
        self.assertTrue(router_guard.dispatch("GET", p_sky.path, p_sky, {}, h_dis, None, 8765))
        self.assertEqual(h_dis.sent[0][0], 503)
        self.assertTrue(h_dis.sent[0][1]["disabled"])

        # Live ephemeral localhost HTTP round-trip across router + static registry.
        handler_cls = _make_handler(engine, 0)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        port = int(httpd.server_address[1])
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            endpoints = (
                "/api/modules",
                "/api/bots",
                "/api/phone/status",
                "/api/mobile-pilot/status",
            )
            for ep in endpoints:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{ep}", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    payload = json.loads(resp.read().decode("utf-8"))
                    self.assertIsInstance(payload, dict)
                    if ep == "/api/modules":
                        self.assertTrue(payload.get("ok"))
                        mod_ids = [m["id"] for m in payload.get("modules", [])]
                        self.assertIn("mobile_pilot", mod_ids)

            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/module_registry.js", timeout=5
            ) as resp:
                self.assertEqual(resp.status, 200)
                js_body = resp.read().decode("utf-8")
                self.assertIn("window.ElaraModules", js_body)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_scaffold_plugin_generates_valid_python_and_rejects_bad_ids(self) -> None:
        scripts_dir = str(PROJECT_ROOT / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import scaffold_plugin

        files = scaffold_plugin.build_plugin_files("prompt_lab", "提示词工坊")
        self.assertEqual(len(files), 5)
        for rel, content in files.items():
            if rel.suffix == ".py":
                compile(content, str(rel), "exec")
            if rel.suffix == ".js":
                self.assertIn("window.ElaraModuleFactories", content)

        for bad in ("1bad", "bad-slug", "x", "BadCase"):
            with self.assertRaises(ValueError):
                scaffold_plugin.build_plugin_files(bad, "Bad")

    def test_versioned_index_html_auto_stamps_local_assets_by_mtime(self) -> None:
        import os

        with tempfile.TemporaryDirectory() as tmp:
            web = Path(tmp)
            app_js = web / "app.js"
            styles = web / "styles.css"
            app_js.write_text("console.log(1);", encoding="utf-8")
            styles.write_text("body{}", encoding="utf-8")
            (web / "index.html").write_text(
                '<link rel="stylesheet" href="/styles.css?v=1">'
                '<link rel="stylesheet" href="/vendor/highlight.css">'
                '<script src="/app.js?v=41"></script>',
                encoding="utf-8",
            )
            os.utime(app_js, (1700000000, 1700000000))
            os.utime(styles, (1700000100, 1700000100))
            first = render_versioned_index_html(web).decode("utf-8")
            self.assertIn(f'/app.js?v={format(1700000000, "x")}', first)
            self.assertIn(f'/styles.css?v={format(1700000100, "x")}', first)
            self.assertIn('/vendor/highlight.css"', first)

            # Updating mtime MUST automatically change stamped version query.
            os.utime(app_js, (1700009999, 1700009999))
            second = render_versioned_index_html(web).decode("utf-8")
            self.assertIn(f'/app.js?v={format(1700009999, "x")}', second)
            self.assertNotEqual(first, second)

    def test_module_toggle_persists_in_settings_and_ui_card_present(self) -> None:
        from elara_omni.config import SettingsStore

        with tempfile.TemporaryDirectory() as tmp:
            s_store = SettingsStore(Path(tmp) / "settings.json")

            class _FakeEngine:
                settings = s_store

            reg = FeatureRegistry()
            reg.discover()
            router = OmniRouter()
            reg.mount_routes(router, _FakeEngine())

            # Toggle mobile_pilot off via POST /api/modules/toggle
            h_off = _DummyHandler(authed=True)
            h_off._read_json = lambda max_bytes=12_000_000: {  # type: ignore[method-assign]
                "id": "mobile_pilot",
                "enabled": False,
            }
            p_tog = urllib.parse.urlparse("/api/modules/toggle")
            self.assertTrue(
                router.dispatch("POST", p_tog.path, p_tog, {}, h_off, _FakeEngine(), 8765)
            )
            self.assertEqual(h_off.sent[0][0], 200)
            self.assertFalse(h_off.sent[0][1]["active"])
            self.assertIn("mobile_pilot", s_store.get().disabled_modules)

            # Toggle back on
            h_on = _DummyHandler(authed=True)
            h_on._read_json = lambda max_bytes=12_000_000: {  # type: ignore[method-assign]
                "id": "mobile_pilot",
                "enabled": True,
            }
            self.assertTrue(
                router.dispatch("POST", p_tog.path, p_tog, {}, h_on, _FakeEngine(), 8765)
            )
            self.assertTrue(h_on.sent[0][1]["active"])
            self.assertNotIn("mobile_pilot", s_store.get().disabled_modules)

            html = (PROJECT_ROOT / "elara_omni" / "web" / "index.html").read_text(encoding="utf-8")
            self.assertIn('id="set-modules-list"', html)

    def test_v36_version_parity_and_wave2_4_guard(self) -> None:
        from elara_omni import VERSION

        self.assertEqual(VERSION, "0.36.0")
        pkg = json.loads((PROJECT_ROOT / "mobile_app" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg["version"], VERSION)
        web = PROJECT_ROOT / "elara_omni" / "web"
        mob_js = (web / "mobile_local_backend.js").read_text(encoding="utf-8")
        self.assertIn(f'APP_VER = "{VERSION}"', mob_js)
        app_js = (web / "app.js").read_text(encoding="utf-8")
        self.assertLessEqual(
            len(app_js.splitlines()), 2050, "app.js must stay modularized (<= 2050 lines)"
        )
        self.assertIn("window.__elaraBootReady = true", app_js)
        from elara_omni.store import OmniStore

        with tempfile.TemporaryDirectory() as tmp:
            store = OmniStore(Path(tmp) / "wal_check.sqlite3")
            with store._conn() as conn:
                jmode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
                btimeout = int(conn.execute("PRAGMA busy_timeout").fetchone()[0])
                self.assertEqual(jmode, "wal")
                self.assertGreaterEqual(btimeout, 15000)
        for fname in (
            "chat_stream.js",
            "agents_view.js",
            "settings_view.js",
            "css_tokens.css",
            "css_shell.css",
            "css_chat.css",
            "css_pages.css",
            "css_modules_mobile.css",
        ):
            self.assertTrue((web / fname).is_file(), f"Missing modularized asset {fname}")


if __name__ == "__main__":
    unittest.main()
