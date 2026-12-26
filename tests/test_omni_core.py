"""Automated core regression tests for ELARA Omni Host, Store, DSH Bridge & Plugins."""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.error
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
                "/skydive.js",
                "/features.js",
                "/lab.css",
                "/api/agents/capabilities",
                "/station.css",
                "/api/hive/recipes",
                "/api/hive/dashboard",
                "/api/hive/project-presets",
                "/api/hive/workrooms",
                "/vendor/marked.min.js",
                "/api/health",
            ):
                r = urllib.request.urlopen(f"http://127.0.0.1:{port}{p}", timeout=5)
                self.assertEqual(r.status, 200)
                if p == "/":
                    html_txt = r.read().decode("utf-8")
                    self.assertIn('<section id="view-home" class="view-pane">', html_txt)
                    self.assertIn(
                        '<aside id="inspector-pane" class="inspector-pane hidden">', html_txt
                    )
                if p == "/api/hive/dashboard":
                    board = json.loads(r.read().decode("utf-8"))
                    self.assertIn("recent", board)
                    self.assertIn("divide", board["roles"])
                    self.assertIn("recommendations", board)
                if p == "/api/agents/capabilities":
                    cap = json.loads(r.read().decode("utf-8"))
                    self.assertIn("suites", cap)
                    self.assertIn("bugfix-v1", cap["suites"])
                    self.assertIn("policy_comparison", cap)
                    self.assertIn("recommendations", cap)
                if p == "/api/health":
                    obj = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(obj["version"], VERSION)
                    self.assertIn("commit", obj)
                    self.assertIn("started_at", obj)
            # /api/hive/merge must require explicit confirmed=true
            req_unconfirmed = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/hive/merge",
                data=json.dumps({"id": "c_none", "member": 0}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx_err:
                urllib.request.urlopen(req_unconfirmed, timeout=5)
            self.assertEqual(ctx_err.exception.code, 400)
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

    def test_devhub_readonly_bridge_and_platform_tool_desc(self) -> None:
        import sqlite3
        import sys
        from unittest.mock import patch

        from elara_omni.tools import build_omni_registry
        from plugins.comfyui_bridge import register_tools as register_comfy
        from plugins.devhub_bridge import (
            query_active_memories,
            query_handoff_approvals,
            query_knowledge_and_projects,
            query_workspace_snapshot,
            query_workspace_summary,
        )

        reg = build_omni_registry()
        shell_spec = reg.get("run_shell")
        assert shell_spec is not None
        if sys.platform != "win32":
            self.assertNotIn("PowerShell", shell_spec.description)
            self.assertIn("Bash", shell_spec.description)

        # Missing DB degrades cleanly
        ok_miss, msg_miss = query_workspace_summary(Path("/nonexistent/devhub.sqlite3"))
        self.assertFalse(ok_miss)
        self.assertIn("HUB_DATA_DIR", msg_miss)

        # Build isolated synthetic SQLite matching Developer Hub schema
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "db.sqlite3"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE projects_project (
                    id TEXT, name TEXT, summary TEXT, status TEXT, updated_at TEXT
                );
                CREATE TABLE projects_memoryentry (
                    id TEXT, number TEXT, scope TEXT, key TEXT, content TEXT,
                    status TEXT, updated_at TEXT
                );
                CREATE TABLE knowledge_knowledgetopic (
                    id TEXT, title TEXT, content TEXT, updated_at TEXT
                );
                CREATE TABLE model_api_typedcandidate (
                    id TEXT, number INTEGER, candidate_kind TEXT, status TEXT,
                    title TEXT, idempotency_key TEXT, created_at TEXT, updated_at TEXT
                );
                INSERT INTO projects_project VALUES
                    ('p1', '机器人大脑', 'ROS2 与 VLA 协同', 'active', '2026-12-24');
                INSERT INTO projects_memoryentry VALUES
                    ('m1','MEM-001','global','review_policy','必须人工审批','active','2026-12-24'),
                    ('m2','MEM-002','global','secret_deleted','已删除','deleted','2026-12-24'),
                    ('m3','MEM-003','global','stale_rule','已失效','invalidated','2026-12-24');
                INSERT INTO knowledge_knowledgetopic VALUES
                    ('k1', 'RoPE 位置编码', '复平面旋转相对位置编码', '2026-12-24');
                INSERT INTO model_api_typedcandidate VALUES
                    ('11111111222233334444555566667777', 1, 'memory', 'pending', '待审经验',
                     'omni:aaaaaaaaaaaaaaaaaaaaaaaa:memory', '2026-12-24', '2026-12-24'),
                    ('88888888222233334444555566667777', 2, 'knowledge_topic', 'applied',
                     '蜂巢已落地结论', 'omni:bbbbbbbbbbbbbbbbbbbbbbbb:knowledge_topic',
                     '2026-12-25', '2026-12-26');
                """
            )
            conn.commit()
            conn.close()

            ok_s, summary = query_workspace_summary(db_path)
            self.assertTrue(ok_s)
            self.assertIn("机器人大脑", summary)
            self.assertIn("可维护有效记忆：1 条", summary)
            self.assertIn("APR-001[memory]", summary)

            aprs = query_handoff_approvals(
                ["aaaaaaaaaaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbbbbbbbbbb", "invalid"], db_path
            )
            self.assertEqual(len(aprs), 2)
            by_hid = {a["handoff_id"]: a for a in aprs}
            self.assertEqual(by_hid["aaaaaaaaaaaaaaaaaaaaaaaa"]["code"], "APR-001")
            self.assertEqual(by_hid["aaaaaaaaaaaaaaaaaaaaaaaa"]["status_label"], "待审阅")
            self.assertEqual(by_hid["bbbbbbbbbbbbbbbbbbbbbbbb"]["code"], "APR-002")
            self.assertEqual(by_hid["bbbbbbbbbbbbbbbbbbbbbbbb"]["status_label"], "已写入正式库")
            self.assertEqual(
                by_hid["bbbbbbbbbbbbbbbbbbbbbbbb"]["detail_path"],
                "/ai/approvals/88888888-2222-3333-4444-555566667777/",
            )

            snap = query_workspace_snapshot(db_path)
            self.assertTrue(snap["available"])
            self.assertEqual(snap["active_projects"], 1)
            self.assertEqual(snap["active_memories"], 1)
            self.assertEqual(snap["knowledge_topics"], 1)
            self.assertEqual(snap["pending_approvals"], 1)
            self.assertFalse(query_workspace_snapshot(Path("/nonexistent/db.sqlite3"))["available"])

            ok_m, mem_txt = query_active_memories("", 10, db_path)
            self.assertTrue(ok_m)
            self.assertIn("review_policy", mem_txt)
            self.assertNotIn("secret_deleted", mem_txt)
            self.assertNotIn("stale_rule", mem_txt)

            ok_k, kn_txt = query_knowledge_and_projects("RoPE", 5, db_path)
            self.assertTrue(ok_k)
            self.assertIn("RoPE 位置编码", kn_txt)

            # ComfyUI bridge path traversal guard
            models_dir = Path(td) / "models"
            models_dir.mkdir()
            with patch.dict("os.environ", {"HUB_AI_MODELS_DIR": str(models_dir)}):
                register_comfy(reg)
                list_spec = reg.get("list_ai_models")
                assert list_spec is not None
                ctx_c = ToolContext(cwd=Path(td), abort_event=threading.Event(), state={})
                res_trav = list_spec.handler({"subdir": "../.."}, ctx_c)
                ok_trav, msg_trav = (
                    res_trav if isinstance(res_trav, tuple) else (res_trav.ok, res_trav.text)
                )
                self.assertFalse(ok_trav)
                self.assertIn("禁止访问", msg_trav)


if __name__ == "__main__":
    unittest.main()
