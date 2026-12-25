"""Automated core regression tests for ELARA Omni Host, Store, DSH Bridge & Plugins."""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

from elara_omni import VERSION
from elara_omni.config import ChannelStore, SettingsStore
from elara_omni.dsh_bridge import DshDeepBridge
from elara_omni.engine import OmniEngine
from elara_omni.evolution import EvolutionEngine
from elara_omni.server import _make_handler
from elara_omni.store import OmniStore
from elara_omni.tools import ToolContext, build_omni_registry


class OmniCoreTests(unittest.TestCase):
    def test_channel_and_settings_stores(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            cs = ChannelStore(p / "channels.json")
            ch = cs.upsert(
                {
                    "id": "test_ds",
                    "name": "Test DeepSeek",
                    "kind": "openai_compat",
                    "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-flash",
                    "api_key": "sk-secret-1234567890",
                }
            )
            pub = ch.public_dict()
            self.assertTrue(pub["has_key"])
            self.assertEqual(pub["api_key"], "")
            self.assertIn("...", pub["api_key_masked"])

            ss = SettingsStore(p / "settings.json")
            old_tok = ss.get().pairing_token
            updated = ss.update({"thinking_effort": "low", "plan_mode": True, "rotate_token": True})
            self.assertEqual(updated.thinking_effort, "low")
            self.assertTrue(updated.plan_mode)
            self.assertNotEqual(updated.pairing_token, old_tok)

    def test_billing_route_resolution(self) -> None:
        eng = OmniEngine()
        orig_route = eng.settings.get().billing_route
        try:
            eng.settings.update({"billing_route": "local_free"})
            eff_ch, hdrs, eff_route = eng.resolve_effective_channel(eng.channels.get_active())
            self.assertEqual(eff_route, "local_free")
            self.assertEqual(eff_ch.kind, "ollama")
            self.assertEqual(hdrs, {})

            eng.settings.update({"billing_route": "api_key"})
            _, hdrs_key, eff_route_key = eng.resolve_effective_channel(eng.channels.get_active())
            self.assertEqual(eff_route_key, "api_key")
            self.assertEqual(hdrs_key, {})
        finally:
            eng.settings.update({"billing_route": orig_route})

    def test_store_wal_crud_and_zip_export(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = OmniStore(Path(td) / "omni.sqlite3")
            conv = st.create_conversation("测试对话", agent_id="elara")
            cid = conv["id"]
            st.add_message(cid, "user", "你好")
            st.add_message(
                cid,
                "assistant",
                "你好！",
                steps=[{"tool": "web_search", "badge": "search", "ok": True}],
                meta={"prompt_tokens": 120, "completion_tokens": 40, "elapsed_ms": 500},
            )
            msgs = st.list_messages(cid)
            self.assertEqual(len(msgs), 2)
            blob = st.export_conversation_zip(cid)
            with zipfile.ZipFile(io.BytesIO(blob), "r") as zf:
                self.assertIn("conversation.json", zf.namelist())
            st.delete_conversation(cid)
            self.assertIsNone(st.get_conversation(cid))

    def test_dsh_bridge_chat_import_json_and_zip(self) -> None:
        sample = [
            {
                "title": "Python 技巧",
                "mapping": {
                    "n1": {
                        "message": {"fragments": [{"type": "REQUEST", "content": "怎么用 pathlib"}]}
                    },
                    "n2": {
                        "message": {
                            "fragments": [{"type": "RESPONSE", "content": "用 Path().read_text()"}]
                        }
                    },
                },
            }
        ]
        raw_json = json.dumps(sample).encode("utf-8")
        parsed = DshDeepBridge.parse_deepseek_export(raw_json, "conversations.json")
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["title"], "Python 技巧")
        self.assertEqual(len(parsed[0]["messages"]), 2)

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("conversations.json", raw_json)
        parsed_zip = DshDeepBridge.parse_deepseek_export(buf.getvalue(), "export.zip")
        self.assertEqual(len(parsed_zip), 1)

    def test_evolution_engine_and_plugins(self) -> None:
        reg = build_omni_registry()
        names = {s.name for s in reg.list_specs()}
        for expected in (
            "browser_read_dom",
            "memory_remember",
            "memory_recall",
            "gui_ground_element",
        ):
            self.assertIn(expected, names)

        ctx = ToolContext(cwd=Path.cwd(), abort_event=threading.Event(), state={})
        spec_rem = reg.get("memory_remember")
        assert spec_rem is not None
        res = spec_rem.handler(
            {"fact": "测试偏好：默认安装到 D:\\software", "category": "test"}, ctx
        )
        ok, msg = res if isinstance(res, tuple) else (res.ok, res.text)
        self.assertTrue(ok)
        self.assertIn("测试偏好", msg)

        evo = EvolutionEngine()
        stats = evo.stats()
        self.assertGreaterEqual(stats["level"], 1)

    def test_live_http_endpoints(self) -> None:
        eng = OmniEngine()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(eng, 0))
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            for p in (
                "/",
                "/styles.css",
                "/app.js",
                "/hive.js",
                "/hive.css",
                "/command.js",
                "/lab.js",
                "/lab.css",
                "/api/agents/capabilities",
                "/station.css",
                "/api/hive/recipes",
                "/api/hive/dashboard",
                "/vendor/marked.min.js",
                "/api/health",
            ):
                r = urllib.request.urlopen(f"http://127.0.0.1:{port}{p}", timeout=5)
                self.assertEqual(r.status, 200)
                if p == "/api/hive/dashboard":
                    board = json.loads(r.read().decode("utf-8"))
                    self.assertIn("recent", board)
                    self.assertIn("divide", board["roles"])
                if p == "/api/health":
                    obj = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(obj["version"], VERSION)
            dsh = json.loads(
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/dsh/status", timeout=5).read()
            )
            self.assertIn("dsh_bridge", dsh)
            self.assertIn("schedules", dsh)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_devhub_root_and_url_env_resolution(self) -> None:
        import os
        from unittest.mock import patch

        from elara_omni.config import SettingsStore, resolve_devhub_root

        with tempfile.TemporaryDirectory() as td:
            fake_hub = Path(td) / "custom-hub"
            fake_hub.mkdir()
            with patch.dict(
                os.environ,
                {
                    "ELARA_DEVHUB_ROOT": str(fake_hub),
                    "ELARA_DEVHUB_URL": "http://192.168.1.99:8018/",
                },
                clear=False,
            ):
                self.assertEqual(resolve_devhub_root(), fake_hub)
                store = SettingsStore(Path(td) / "settings.json")
                self.assertEqual(store.get().devhub_url, "http://192.168.1.99:8018")

    def test_cross_platform_shell_and_devhub_handoff_lifecycle(self) -> None:
        from elara_omni.server import create_devhub_handoff, get_devhub_handoff
        from elara_omni.tools import classify_shell_risk, run_platform_shell

        with tempfile.TemporaryDirectory() as td:
            proc = run_platform_shell("echo omni_cross_platform_ok", Path(td), timeout_s=10)
            self.assertEqual(proc.returncode, 0)
            self.assertIn("omni_cross_platform_ok", proc.stdout)

        rk_rm, _ = classify_shell_risk("rm -rf /")
        rk_mkfs, _ = classify_shell_risk("mkfs.ext4 /dev/sda1")
        self.assertEqual(rk_rm, "blocked")
        self.assertEqual(rk_mkfs, "blocked")

        hid, _ = create_devhub_handoff(
            {
                "kind": "memory",
                "title": "Linux 部署避坑",
                "key": "linux_deploy_tip",
                "content": "优先用 0600 私有密钥文件加载模型 API Key。",
                "source_ref": "omni:lesson:l1",
            }
        )
        fetched = get_devhub_handoff(hid)
        self.assertIsNotNone(fetched)
        assert fetched is not None
        self.assertEqual(fetched["kind"], "memory")
        self.assertEqual(fetched["key"], "linux_deploy_tip")
        self.assertIsNone(get_devhub_handoff("not-a-valid-hex-id"))
        self.assertIsNone(get_devhub_handoff("0" * 24))


if __name__ == "__main__":
    unittest.main()
