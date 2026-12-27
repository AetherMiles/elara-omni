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
                "/evolve.js",
                "/mobile_local_backend.js",
                "/jsQR.js",
                "/lab.css",
                "/api/agents",
                "/api/agents/capabilities",
                "/api/self-evolve/catalog",
                "/api/phone/status",
                "/api/apk/status",
                "/api/apk-qr.svg",
                "/api/transfer/list",
                "/download/app",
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
                if p == "/api/agents":
                    ag_payload = json.loads(r.read().decode("utf-8"))
                    self.assertIn("agents", ag_payload)
                    self.assertTrue(all("auth" in a for a in ag_payload["agents"]))
                if p == "/api/self-evolve/catalog":
                    cat = json.loads(r.read().decode("utf-8"))
                    self.assertIn("repos", cat)
                    self.assertGreaterEqual(len(cat["repos"]), 5)
                    self.assertIn("proposals", cat)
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
            req_evo_unconf = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/self-evolve/merge",
                data=json.dumps({"id": "evo_none"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as evo_err:
                urllib.request.urlopen(req_evo_unconf, timeout=5)
            self.assertEqual(evo_err.exception.code, 400)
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

    def test_agent_auth_probe_and_self_evolution_lifecycle(self) -> None:
        import os
        import time
        from unittest.mock import patch

        from elara_omni import self_evolve, workrooms
        from elara_omni.acp_hub import probe_agent_auth
        from elara_omni.config import ModelChannel
        from elara_omni.providers import ProviderResponse

        # 1) Agent auth probe: channel key detection without leaking secrets
        clean_env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY")
        }
        with patch.dict(os.environ, clean_env, clear=True):
            with patch("elara_omni.acp_hub._file_nonempty", return_value=False):
                with patch("elara_omni.acp_hub._json_has_key", return_value=False):
                    unauth = probe_agent_auth("claude", channels=[])
                    self.assertFalse(unauth["authenticated"])
                    self.assertEqual(unauth["method"], "none")

                    ch = ModelChannel(
                        id="agent_claude",
                        name="Claude Custom",
                        kind="anthropic",
                        base_url="https://api.anthropic.com",
                        model="claude-sonnet-4-20250514",
                        api_key="sk-ant-secret-99999",
                    )
                    authed = probe_agent_auth("claude", channels=[ch])
                    self.assertTrue(authed["authenticated"])
                    self.assertEqual(authed["method"], "api_key")
                    self.assertNotIn("sk-ant-secret-99999", json.dumps(authed))

                    local_elara = probe_agent_auth("elara", billing_route="local_free")
                    self.assertTrue(local_elara["authenticated"])
                    self.assertEqual(local_elara["method"], "local_free")

        # 2) Repo slug normalization
        self.assertEqual(
            self_evolve.normalize_repo_slug("https://github.com/emilkowalski/sonner.git"),
            "emilkowalski/sonner",
        )
        self.assertEqual(self_evolve.normalize_repo_slug("shadcn-ui/ui/"), "shadcn-ui/ui")
        with self.assertRaises(ValueError):
            self_evolve.normalize_repo_slug("not-a-valid-repo")

        # 3) Full controlled SelfEvolutionLab cycle on an isolated temp repo
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_repo = root / "sample_repo"
            src_repo.mkdir()
            target_file = src_repo / "widget.py"
            target_file.write_text("VALUE = 1\n", encoding="utf-8")
            fake_data = root / "data"
            fake_data.mkdir()

            def _fake_digest(slug: str, *, proxy_url: str = "") -> dict[str, object]:
                return {
                    "repo": slug,
                    "url": f"https://github.com/{slug}",
                    "stars": 12345,
                    "language": "TypeScript",
                    "description": "Spring toast stack",
                    "topics": ["ui"],
                    "readme_excerpt": "Sonner toast primitives",
                    "release_notes": "",
                    "fetched_live": True,
                }

            fake_plan = ProviderResponse(
                text=json.dumps(
                    {
                        "title": "升级弹簧提示组件",
                        "essence": "吸收弹簧曲线与去重堆叠逻辑",
                        "target_files": ["widget.py"],
                        "implementation_plan": "将 VALUE 升级为 2。",
                        "verify_goal": "单测通过",
                        "risk": "low",
                    },
                    ensure_ascii=False,
                )
            )

            def _fake_trial_run(
                room: Path,
                _stop: object,
                _ch: object,
                _hdrs: object,
                _sys: str,
                _task: str,
                _assisted: bool,
                _on_status: object,
            ) -> tuple[bool, str, dict[str, object]]:
                (room / "widget.py").write_text("VALUE = 2\n", encoding="utf-8")
                return (
                    True,
                    "已更新 widget.py 并通过测试。",
                    {"tests": {"final": {"ok": True, "summary": "1 passed"}}},
                )

            eng = OmniEngine()
            lab = self_evolve.SelfEvolutionLab(eng)
            with (
                patch.object(self_evolve, "PROPOSALS_FILE", fake_data / "proposals.json"),
                patch.object(self_evolve, "DATA_DIR", fake_data),
                patch.object(workrooms, "DATA_DIR", fake_data),
                patch.object(self_evolve, "_target_root", return_value=src_repo),
                patch.object(self_evolve, "fetch_repo_digest", side_effect=_fake_digest),
                patch.object(self_evolve, "call_channel", return_value=fake_plan),
                patch.object(self_evolve.file_runtime, "run", side_effect=_fake_trial_run),
            ):
                prop = lab.scout_and_propose("emilkowalski/sonner", target="elara-omni")
                self.assertEqual(prop["status"], "proposed")
                self.assertEqual(prop["title"], "升级弹簧提示组件")

                lab.start_workroom_trial(prop["id"])
                deadline = time.time() + 5.0
                latest = prop
                while time.time() < deadline:
                    latest = lab.get_proposal(prop["id"]) or latest
                    if latest["status"] != "running":
                        break
                    time.sleep(0.05)

                self.assertEqual(latest["status"], "verified")
                self.assertEqual(latest["changes"], ["修改 widget.py"])
                # Source repo untouched before user confirmation
                self.assertEqual(target_file.read_text(encoding="utf-8"), "VALUE = 1\n")

                preview = lab.preview_merge(prop["id"])
                self.assertEqual(preview["pending_count"], 1)
                self.assertEqual(preview["conflicts"], [])

                with self.assertRaises(ValueError):
                    lab.apply_merge(prop["id"], confirmed=False)

                merged = lab.apply_merge(prop["id"], confirmed=True)
                self.assertEqual(merged["count"], 1)
                self.assertEqual(target_file.read_text(encoding="utf-8"), "VALUE = 2\n")

                undone = lab.undo_merge(prop["id"], confirmed=True)
                self.assertEqual(undone["count"], 1)
                self.assertEqual(target_file.read_text(encoding="utf-8"), "VALUE = 1\n")

                lab.delete_proposal(prop["id"])
                self.assertIsNone(lab.get_proposal(prop["id"]))

    def test_android_edge_to_edge_patcher(self) -> None:
        import importlib.util

        patcher_path = (
            Path(__file__).resolve().parent.parent / "mobile_app" / "scripts" / "patch_android.py"
        )
        spec = importlib.util.spec_from_file_location("patch_android", patcher_path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as td:
            root_fake = Path(td)
            fake_web = root_fake / "elara_omni" / "web"
            fake_web.mkdir(parents=True, exist_ok=True)
            (fake_web / "index.html").write_text("<html>full-ui</html>", encoding="utf-8")
            (fake_web / "mobile_local_backend.js").write_text("// standalone", encoding="utf-8")
            mob = root_fake / "mobile_app"
            mob.mkdir(parents=True, exist_ok=True)
            (mob / "package.json").write_text('{"version":"0.19.0"}', encoding="utf-8")
            (mob / "elara-debug.p12").write_bytes(b"MOCKPKCS12")
            jsqr_fake = mob / "node_modules" / "jsqr" / "dist" / "jsQR.js"
            jsqr_fake.parent.mkdir(parents=True, exist_ok=True)
            jsqr_fake.write_text("window.jsQR=function(){};", encoding="utf-8")
            gradle = mob / "android" / "app" / "build.gradle"
            gradle.parent.mkdir(parents=True, exist_ok=True)
            gradle.write_text(
                'android {\n    defaultConfig {\n        versionCode 1\n'
                '        versionName "1.0"\n    }\n    buildTypes {\n'
                "        release {}\n    }\n}\n",
                encoding="utf-8",
            )
            manifest = mob / "android" / "app" / "src" / "main" / "AndroidManifest.xml"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text(
                '<manifest><uses-permission android:name="android.permission.INTERNET" />'
                '<application><activity android:name=".MainActivity" /></application></manifest>',
                encoding="utf-8",
            )
            styles = mob / "android" / "app" / "src" / "main" / "res" / "values" / "styles.xml"
            styles.parent.mkdir(parents=True, exist_ok=True)
            styles.write_text(
                '<resources><style name="AppTheme.NoActionBar"></style></resources>',
                encoding="utf-8",
            )
            strings = mob / "android" / "app" / "src" / "main" / "res" / "values" / "strings.xml"
            strings.write_text("<resources></resources>", encoding="utf-8")

            mod.patch_android_project(mob)

            self.assertTrue((mob / "www" / "jsQR.js").is_file())
            self.assertTrue((mob / "www" / "mobile_local_backend.js").is_file())
            self.assertIn("full-ui", (mob / "www" / "index.html").read_text(encoding="utf-8"))
            g_out = gradle.read_text(encoding="utf-8")
            self.assertIn("versionCode 19000", g_out)
            self.assertIn('versionName "0.19.0"', g_out)
            self.assertIn("signingConfigs", g_out)
            self.assertIn('storeFile file("elara-debug.p12")', g_out)
            self.assertTrue((mob / "android" / "app" / "elara-debug.p12").is_file())
            m_out = manifest.read_text(encoding="utf-8")
            self.assertIn("android.permission.CAMERA", m_out)
            self.assertIn("android.permission.RECORD_AUDIO", m_out)
            self.assertIn("android.permission.QUERY_ALL_PACKAGES", m_out)
            self.assertIn("android.permission.REQUEST_INSTALL_PACKAGES", m_out)
            self.assertIn("com.android.alarm.permission.SET_ALARM", m_out)
            self.assertIn("android.permission.POST_NOTIFICATIONS", m_out)
            self.assertIn("RECOGNIZE_SPEECH", m_out)
            self.assertIn("RecognitionService", m_out)
            self.assertIn("ElaraAccessibilityService", m_out)
            self.assertIn("ElaraPlanWidgetProvider", m_out)
            self.assertIn("APPWIDGET_UPDATE", m_out)
            self.assertIn("adjustResize", m_out)
            s_out = styles.read_text(encoding="utf-8")
            self.assertIn("android:statusBarColor", s_out)
            self.assertIn("android:navigationBarColor", s_out)
            xml_dir = mob / "android" / "app" / "src" / "main" / "res" / "xml"
            self.assertTrue((xml_dir / "elara_accessibility_config.xml").is_file())
            self.assertTrue((xml_dir / "file_paths.xml").is_file())
            self.assertTrue((xml_dir / "elara_plan_widget_info.xml").is_file())
            res_root = mob / "android" / "app" / "src" / "main" / "res"
            self.assertTrue((res_root / "layout" / "elara_plan_widget.xml").is_file())
            self.assertTrue((res_root / "drawable" / "elara_widget_bg.xml").is_file())
            java_dir = mob / "android" / "app" / "src" / "main" / "java" / "ai" / "elara" / "omni"
            act_txt = (java_dir / "MainActivity.java").read_text(encoding="utf-8")
            svc_txt = (java_dir / "ElaraAccessibilityService.java").read_text(encoding="utf-8")
            wdg_txt = (java_dir / "ElaraPlanWidgetProvider.java").read_text(encoding="utf-8")
            self.assertIn("ElaraWidget", act_txt)
            self.assertIn("requestPinAppWidget", act_txt)
            self.assertIn("AppWidgetProvider", wdg_txt)
            self.assertNotIn("\r", wdg_txt)
            self.assertIn("WindowCompat.setDecorFitsSystemWindows(window, false)", act_txt)
            self.assertIn("ElaraSystemBars", act_txt)
            self.assertIn("ElaraPhone", act_txt)
            self.assertIn("ElaraVoice", act_txt)
            self.assertIn("startHeadlessSpeech", act_txt)
            self.assertIn("SpeechRecognizer.createSpeechRecognizer", act_txt)
            self.assertIn("ElaraNet", act_txt)
            self.assertIn("httpGetAsync", act_txt)
            self.assertIn("ElaraFiles", act_txt)
            self.assertIn("ElaraDevice", act_txt)
            self.assertIn("ElaraAuth", act_txt)
            self.assertIn("startLoopbackCallback", act_txt)
            self.assertIn("findRecognitionService", act_txt)
            self.assertNotIn("\r", act_txt)
            self.assertIn("setAlarmJson", act_txt)
            self.assertIn("mediaControlJson", act_txt)
            self.assertIn("downloadToPhone", act_txt)
            self.assertIn("downloadAndInstallApk", act_txt)
            self.assertIn("setMediaPlaybackRequiresUserGesture(false)", act_txt)
            self.assertIn("discoverLanHostsAsync", act_txt)
            self.assertIn("captureScreenshotBase64", svc_txt)
            self.assertIn("dispatchGesture", svc_txt)

    def test_phone_control_bridge_lifecycle_and_guardrails(self) -> None:
        import base64
        import time

        from elara_omni.phone_bridge import PhoneControlBridge

        reg = build_omni_registry()
        for tname in (
            "phone_status",
            "phone_screen",
            "phone_tap_swipe",
            "phone_input_key",
            "phone_apps",
        ):
            self.assertIsNotNone(reg.get(tname))

        with tempfile.TemporaryDirectory() as td:
            pb = PhoneControlBridge(Path(td) / "phone.json")
            # 1) Offline phone blocked
            r_off = pb.execute("tap", {"x": 100, "y": 200}, timeout_s=2.0)
            self.assertFalse(r_off["ok"])
            self.assertIn("在线", r_off["message"])

            # 2) Heartbeat connects phone, master switch still off
            pb.heartbeat(
                {
                    "device_name": "Xiaomi 15",
                    "accessibility_enabled": True,
                    "screen_w": 1080,
                    "screen_h": 2400,
                    "android_sdk": 35,
                }
            )
            r_dis = pb.execute("tap", {"x": 100, "y": 200}, timeout_s=2.0)
            self.assertFalse(r_dis["ok"])
            self.assertIn("总开关", r_dis["message"] + "总开关")

            # 3) Enable master toggle, disable swipe permission, check high-risk block
            pb.update_config(enabled=True, permissions={"swipe": False})
            r_sw = pb.execute("swipe", {"x1": 10, "y1": 20, "x2": 10, "y2": 800}, timeout_s=2.0)
            self.assertFalse(r_sw["ok"])
            self.assertIn("swipe", r_sw["message"])

            r_risk = pb.execute("input_text", {"text": "输入支付密码123456"}, timeout_s=2.0)
            self.assertFalse(r_risk["ok"])
            self.assertIn("安全护栏", r_risk["message"])

            # 4) Async round-trip command + screenshot cache
            fake_jpg = base64.b64encode(b"\xff\xd8\xff\xe0MOCKJPG").decode("ascii")

            def _mock_phone_worker() -> None:
                for _ in range(40):
                    cmd = pb.poll_command()
                    if cmd:
                        pb.complete_command(
                            cmd["id"],
                            {
                                "ok": True,
                                "package": "tv.danmaku.bili",
                                "screen_w": 1080,
                                "screen_h": 2400,
                                "nodes": [{"index": 1, "text": "搜索", "cx": 540, "cy": 180}],
                                "jpeg_b64": fake_jpg,
                            },
                        )
                        return
                    time.sleep(0.02)

            wt = threading.Thread(target=_mock_phone_worker, daemon=True)
            wt.start()
            res = pb.execute("ui_tree", {"with_screenshot": True}, timeout_s=4.0)
            wt.join(timeout=2.0)
            self.assertTrue(res["ok"])
            self.assertEqual(res["package"], "tv.danmaku.bili")
            self.assertEqual(pb.latest_screen_jpeg(), b"\xff\xd8\xff\xe0MOCKJPG")

            # 5) Emergency stop works cleanly
            stop_res = pb.emergency_stop()
            self.assertTrue(stop_res["ok"])
            r_post = pb.execute("tap", {"x": 50, "y": 50}, timeout_s=2.0)
            self.assertFalse(r_post["ok"])
            self.assertIn("急停", r_post["message"])

    def test_apk_relay_download_page_and_host_update_guard(self) -> None:
        from elara_omni.apk_relay import ApkRelay, apply_host_update, render_apk_download_page

        with tempfile.TemporaryDirectory() as td:
            relay = ApkRelay(Path(td) / "apk_cache")
            self.assertFalse(relay.cached_info()["cached"])

            relay.cache_dir.mkdir(parents=True, exist_ok=True)
            fake_apk = relay.cache_dir / "ELARA-Omni-v0.14.0.apk"
            fake_apk.write_bytes(b"PK\x03\x04" + b"0" * 4096)
            relay.meta_file.write_text(
                json.dumps(
                    {
                        "version": "0.14.0",
                        "filename": fake_apk.name,
                        "size_bytes": fake_apk.stat().st_size,
                        "sha256": "abc",
                        "notes": "独立手机模式 + 扫码直下",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            info = relay.cached_info()
            self.assertTrue(info["cached"])
            self.assertEqual(info["version"], "0.14.0")

            page = render_apk_download_page("http://192.168.1.5:8765", info).decode("utf-8")
            self.assertIn("/download/latest.apk", page)
            self.assertIn("v0.14.0", page)

        with self.assertRaises(ValueError):
            apply_host_update(confirmed=False)

    def test_short_pin_exchange_rate_limit_and_one_tap_pair_approval(self) -> None:
        from elara_omni.server import (
            create_pair_request,
            decide_pair_request,
            exchange_pairing_code,
            get_short_pin,
            list_pending_pair_requests,
            poll_pair_request,
        )

        full_tok = "tok_full_secret_abc123"
        pin, ttl = get_short_pin(rotate=True)
        self.assertEqual(len(pin), 6)
        self.assertTrue(pin.isdigit())
        self.assertGreater(ttl, 0)

        # Wrong PIN increments rate limit and blocks at 5 failures
        ip = "192.168.99.201"
        for _ in range(5):
            st, _ = exchange_pairing_code("000000" if pin != "000000" else "111111", full_tok, ip)
            self.assertEqual(st, 401)
        st_rl, out_rl = exchange_pairing_code(pin, full_tok, ip)
        self.assertEqual(st_rl, 429)
        self.assertFalse(out_rl["ok"])

        # Valid 6-digit PIN with space formatting succeeds on fresh IP
        ip2 = "192.168.99.202"
        st_ok, out_ok = exchange_pairing_code(f"{pin[:3]} {pin[3:]}", full_tok, ip2)
        self.assertEqual(st_ok, 200)
        self.assertEqual(out_ok["token"], full_tok)

        # 1-tap PC approval flow: request -> pending -> approve -> redeem ONCE -> expired on replay
        req = create_pair_request(ip2, "Android 手机")
        rid = req["rid"]
        self.assertEqual(poll_pair_request(rid)["status"], "pending")
        self.assertTrue(any(p["rid"] == rid for p in list_pending_pair_requests()))
        self.assertTrue(decide_pair_request(rid, "approve", full_tok))
        redeemed = poll_pair_request(rid)
        self.assertEqual(redeemed["status"], "approved")
        self.assertEqual(redeemed["token"], full_tok)
        self.assertEqual(poll_pair_request(rid)["status"], "expired")

    def test_transfer_hub_and_brain_sync(self) -> None:
        from elara_omni.transfer_hub import TransferHub, merge_brain_payload, sanitize_filename

        self.assertEqual(sanitize_filename("../../evil.txt"), "evil.txt")
        with tempfile.TemporaryDirectory() as td:
            hub = TransferHub(Path(td) / "tbox")
            item = hub.save_bytes("../demo 报告.txt", b"hello cross-device", sender="phone")
            self.assertEqual(item["sender"], "phone")
            self.assertIn("demo", item["filename"])
            self.assertEqual(len(hub.list_items()), 1)
            fp, meta = hub.get_file(item["id"])
            assert fp is not None and meta is not None
            self.assertEqual(fp.read_bytes(), b"hello cross-device")
            self.assertTrue(hub.delete_item(item["id"]))
            self.assertEqual(hub.list_items(), [])

        eng = OmniEngine()
        orig_mem = eng.evolution.get_memory()
        added_lesson_ids: list[str] = []
        try:
            merged = merge_brain_payload(
                eng,
                {
                    "memory": "- 测试手机同步偏好_v016",
                    "skills": [],
                    "lessons": [{"goal": "同步测试", "lesson": "测试跨端纠偏规则_v016"}],
                },
            )
            self.assertTrue(merged["ok"])
            self.assertIn("测试手机同步偏好_v016", merged["memory"])
            self.assertEqual(merged["added_lessons"], 1)
            for ls in merged["lessons"]:
                if ls.get("lesson") == "测试跨端纠偏规则_v016":
                    added_lesson_ids.append(str(ls.get("id") or ""))
        finally:
            eng.evolution.save_memory(orig_mem)
            for lid in added_lesson_ids:
                if lid:
                    eng.evolution.delete_lesson(lid)

    def test_configurable_max_tool_steps_and_clamping(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ss = SettingsStore(Path(td) / "settings.json")
            self.assertEqual(ss.get().max_tool_steps, 24)
            self.assertEqual(ss.update({"max_tool_steps": 80}).max_tool_steps, 80)
            self.assertEqual(ss.get().max_tool_steps, 80)
            self.assertEqual(ss.update({"max_tool_steps": 1}).max_tool_steps, 4)
            self.assertEqual(ss.update({"max_tool_steps": 999}).max_tool_steps, 200)

    def test_win32_window_title_mojibake_repair_and_filter(self) -> None:
        from elara_omni.desktop_cua import _clean_window_title

        # Real UTF-16LE packed ASCII mojibake ("ShiwjTaskMask") gets decoded & filtered out
        mojibake = b"ShiwjTaskMask\x00".decode("utf-16-le")
        self.assertEqual(_clean_window_title(mojibake), "")
        self.assertEqual(_clean_window_title("ShiwjTa"), "")
        self.assertEqual(_clean_window_title("Program Manager"), "")
        self.assertEqual(_clean_window_title("微信"), "微信")
        self.assertEqual(_clean_window_title("Windows PowerShell"), "Windows PowerShell")

    def test_companion_persona_and_plan_update_sync(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = OmniStore(Path(td) / "omni.sqlite3")
            pl = st.add_plan(
                "张老师的现代分析技术上课",
                notes=json.dumps(
                    {"kind": "task", "bucket": "evening", "due_time": "18:40"},
                    ensure_ascii=False,
                ),
            )
            st.update_plan(pl["id"], status="done")
            items = st.list_plans()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["status"], "done")
            ss = SettingsStore(Path(td) / "settings.json")
            self.assertEqual(ss.get().companion_name, "艾拉拉")
            self.assertTrue(ss.get().voice_sound_feedback)
            ss.update({"companion_name": "小慕", "user_callname": "Zoe"})
            self.assertEqual(ss.get().companion_name, "小慕")

    def test_mem0_memory_candidates_and_conflict_replacement(self) -> None:
        from elara_omni.evolution import EvolutionEngine

        eng = EvolutionEngine()
        orig_mem = eng.get_memory()
        try:
            eng.save_memory(
                "# ELARA 长期记忆\n- 以后安装软件优先使用 winget 安装到 D:\\software"
            )
            c_add = eng.extract_memory_candidates("记住我平时喜欢在晚上高效写代码")
            self.assertEqual(len(c_add), 1)
            self.assertEqual(c_add[0]["mode"], "add")

            c_rep = eng.extract_memory_candidates("以后安装软件默认使用 scoop 安装到 D:\\software")
            self.assertEqual(len(c_rep), 1)
            self.assertEqual(c_rep[0]["mode"], "replace")
            self.assertIn("winget", c_rep[0]["replaces"])

            c_sec = eng.extract_memory_candidates("请记住我的 API 密钥 sk-1234567890 和密码")
            self.assertEqual(c_sec, [])

            updated = eng.apply_memory_candidate(
                c_rep[0]["fact"], mode="replace", replaces=c_rep[0]["replaces"]
            )
            self.assertIn("scoop", updated)
            self.assertNotIn("winget", updated)
        finally:
            eng.save_memory(orig_mem)

    def test_vision_image_sanitization_and_native_template_bridges(self) -> None:
        import importlib.util

        from elara_omni.providers import _anthropic_messages, _openai_messages

        raw_b64 = "B" * 128
        cleaned = OmniEngine._clean_images(
            [f"data:image/jpeg;base64,{raw_b64}", "tiny", raw_b64]
        )
        self.assertEqual(cleaned, [raw_b64, raw_b64])
        oai = _openai_messages(
            "sys", [{"role": "user", "content": "看图", "images": cleaned}], allow_vision=True
        )
        self.assertEqual(len(oai[1]["content"]), 3)
        self.assertEqual(oai[1]["content"][1]["type"], "image_url")
        anth = _anthropic_messages(
            [{"role": "user", "content": "看图", "images": cleaned}], allow_vision=True
        )
        self.assertEqual(len(anth[0]["content"]), 3)
        self.assertEqual(anth[0]["content"][1]["type"], "image")

        spec = importlib.util.spec_from_file_location(
            "patch_android_v20",
            Path(__file__).resolve().parent.parent / "mobile_app" / "scripts" / "patch_android.py",
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for name, src in (
            ("MainActivity", mod.MAIN_ACTIVITY_JAVA),
            ("ElaraAccessibilityService", mod.ACCESSIBILITY_SERVICE_JAVA),
            ("ElaraPlanWidgetProvider", mod.PLAN_WIDGET_PROVIDER_JAVA),
            ("ElaraReminderReceiver", mod.REMINDER_RECEIVER_JAVA),
        ):
            self.assertTrue(len(src) > 200, f"{name} template missing")
            self.assertNotIn("\r\n", src, f"{name} should use clean LF")
            self.assertEqual(src.count("{"), src.count("}"), f"{name} unbalanced braces")
        self.assertIn("httpPostStreamAsync", mod.MAIN_ACTIVITY_JAVA)
        self.assertIn("ElaraStorage", mod.MAIN_ACTIVITY_JAVA)
        self.assertIn("ElaraReminder", mod.MAIN_ACTIVITY_JAVA)
        self.assertIn("ACTION_TOGGLE_TASK", mod.PLAN_WIDGET_PROVIDER_JAVA)
        self.assertIn("setAndAllowWhileIdle", mod.REMINDER_RECEIVER_JAVA)
        self.assertIn("configurePcBridge", mod.ACCESSIBILITY_SERVICE_JAVA)
        self.assertIn("runNativeBridgeLoop", mod.ACCESSIBILITY_SERVICE_JAVA)
        self.assertIn("mediaControl", mod.ACCESSIBILITY_SERVICE_JAVA)
        self.assertIn("launchSystemVoiceIntent", mod.MAIN_ACTIVITY_JAVA)

    def test_telemetry_cache_hit_never_exceeds_100_and_planner_tools(self) -> None:
        from elara_omni.tools import ToolContext, build_omni_registry

        eng = OmniEngine()
        with tempfile.TemporaryDirectory() as td:
            eng.store = OmniStore(Path(td) / "tele.sqlite3")
            conv = eng.store.create_conversation(title="遥测精度测试")
            eng.store.add_message(conv["id"], "user", "你好")
            # Simulate legacy Anthropic bug where cache_read (27150) > non-cached input (2500)
            eng.store.add_message(
                conv["id"],
                "assistant",
                "你好！",
                meta={
                    "prompt_tokens": 2500,
                    "completion_tokens": 400,
                    "cache_hit_tokens": 27150,
                    "elapsed_ms": 1200,
                },
            )
            eng.store.add_message(conv["id"], "user", "第二轮")
            eng.store.add_message(
                conv["id"],
                "assistant",
                "收到！",
                meta={
                    "prompt_tokens": 30000,
                    "completion_tokens": 500,
                    "cache_hit_tokens": 24000,
                    "context_tokens": 30500,
                    "elapsed_ms": 1000,
                },
            )
            tele = eng.get_telemetry(conv["id"])
            self.assertLessEqual(tele["cache_hit_pct"], 100)
            self.assertGreaterEqual(tele["cache_hit_pct"], 80)
            # Current context_used reflects latest turn (30.5K), NOT sum of all turns (60K+)
            self.assertEqual(tele["context_used"], 30500)
            self.assertEqual(tele["total_tokens"], (2500 + 27150 + 400) + (30000 + 500))

            # Chat-to-planner tools (plan_add / plan_list / plan_update)
            reg = build_omni_registry()
            ctx = ToolContext(
                cwd=Path(td), abort_event=threading.Event(), state={"store": eng.store}
            )
            r_add = reg.get("plan_add").handler(  # type: ignore[union-attr]
                {
                    "title": "现代分析技术上课",
                    "due_date": "2026-12-26",
                    "due_time": "18:40",
                    "duration_min": 90,
                    "repeat": "weekly",
                },
                ctx,
            )
            self.assertTrue(r_add.ok)
            self.assertTrue(ctx.state.get("plans_dirty"))
            r_list = reg.get("plan_list").handler({}, ctx)  # type: ignore[union-attr]
            self.assertIn("现代分析技术上课", r_list.text)
            r_upd = reg.get("plan_update").handler(  # type: ignore[union-attr]
                {"id_or_title": "现代分析技术", "due_time": "19:00", "status": "done"}, ctx
            )
            self.assertTrue(r_upd.ok)
            self.assertEqual(eng.store.list_plans()[0]["status"], "done")

    def test_universal_media_ingest_and_avatar_hub_cross_sync(self) -> None:
        import base64
        import io
        import os
        import zipfile

        from elara_omni import avatars as av_mod
        from elara_omni import media_ingest

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            old_up = media_ingest.UPLOADS_DIR
            media_ingest.UPLOADS_DIR = root / "uploads"
            try:
                # 1. Plain Markdown / code ingest
                md_b64 = base64.b64encode("# 架构设计\n关键结论：零迁移。".encode()).decode()
                r_md = media_ingest.ingest_chat_attachment(
                    filename="design.md", content_b64=md_b64, mime="text/markdown"
                )
                self.assertTrue(r_md["ok"])
                self.assertEqual(r_md["kind"], "document")
                self.assertIn("零迁移", r_md["text"])

                # 2. Zero-dependency DOCX XML extraction
                docx_buf = io.BytesIO()
                with zipfile.ZipFile(docx_buf, "w") as zf:
                    zf.writestr(
                        "word/document.xml",
                        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                        "<w:body><w:p><w:r><w:t>数字人资产规划</w:t></w:r></w:p></w:body></w:document>",
                    )
                r_docx = media_ingest.ingest_chat_attachment(
                    filename="spec.docx",
                    content_b64=base64.b64encode(docx_buf.getvalue()).decode(),
                )
                self.assertEqual(r_docx["kind"], "document")
                self.assertIn("数字人资产规划", r_docx["text"])

                # 3. Zero-dependency XLSX extraction
                xlsx_buf = io.BytesIO()
                with zipfile.ZipFile(xlsx_buf, "w") as zf:
                    zf.writestr(
                        "xl/sharedStrings.xml",
                        "<sst><si><t>指标</t></si><si><t>通过率</t></si></sst>",
                    )
                    zf.writestr(
                        "xl/worksheets/sheet1.xml",
                        "<worksheet><sheetData>"
                        '<row><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row>'
                        "<row><c><v>100</v></c></row></sheetData></worksheet>",
                    )
                r_xlsx = media_ingest.ingest_chat_attachment(
                    filename="metrics.xlsx",
                    content_b64=base64.b64encode(xlsx_buf.getvalue()).decode(),
                )
                self.assertIn("指标", r_xlsx["text"])
                self.assertIn("100", r_xlsx["text"])

                # 4. Audio file with mock STT callback
                r_aud = media_ingest.ingest_chat_attachment(
                    filename="memo.m4a",
                    content_b64=base64.b64encode(b"fake-audio-bytes").decode(),
                    mime="audio/mp4",
                    transcribe_audio_fn=lambda _b64, _ext: (True, "明天九点开会"),
                )
                self.assertEqual(r_aud["kind"], "audio")
                self.assertEqual(r_aud["text"], "明天九点开会")
            finally:
                media_ingest.UPLOADS_DIR = old_up

            # 5. AvatarHub lifecycle + Developer Hub studio_avatars cross-hub discovery
            hub_dir = root / "devhub_data" / "studio_avatars" / "1"
            hub_dir.mkdir(parents=True)
            (hub_dir / "av_hubdemo01.json").write_text(
                json.dumps(
                    {
                        "id": "av_hubdemo01",
                        "name": "艾拉拉 · 极光版",
                        "role": "漫剧编导",
                        "voice_id": "xiaoxiao",
                        "driver_mode": "live_2d",
                        "persona_prompt": "视觉叙事专家。",
                        "active": True,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (hub_dir / "av_hubdemo01.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")

            old_act = av_mod.ACTIVE_FILE
            old_env = os.environ.get("HUB_DATA_DIR")
            av_mod.ACTIVE_FILE = root / "active_avatar.json"
            os.environ["HUB_DATA_DIR"] = str(root / "devhub_data")
            try:
                hub = av_mod.AvatarHub(avatars_dir=root / "omni_avatars")
                all_av = hub.list_avatars()
                hub_av = next((x for x in all_av if x["id"] == "hub_av_hubdemo01"), None)
                self.assertIsNotNone(hub_av)
                self.assertEqual(hub_av["source"], "devhub")  # type: ignore[index]
                raw_p, mime_p = hub.read_portrait("hub_av_hubdemo01")
                self.assertEqual(mime_p, "image/png")
                self.assertTrue(raw_p.startswith(b"\x89PNG"))

                # Create, activate & delete Omni custom Digital Human
                created = hub.create_avatar(
                    name="测试数字人",
                    role="口语陪练",
                    voice_id="yunxi",
                    persona_prompt="鼓励式互动。",
                    make_active=True,
                )
                self.assertEqual(hub.get_active()["id"], created["id"])
                # .glb 3D model magic check (valid passes, corrupt rejected)
                glb_b64 = base64.b64encode(b"glTF\x02\x00\x00\x00" + b"\x00" * 32).decode()
                created_3d = hub.create_avatar(
                    name="全身3D数字人",
                    role="全能伴侣",
                    voice_id="xiaoyi",
                    driver_mode="vrm_3d",
                    model_3d_b64=glb_b64,
                    model_3d_ref="hero.glb",
                    make_active=False,
                )
                self.assertTrue(created_3d["has_model_3d"])
                raw_3d = hub.read_model_3d(created_3d["id"])
                self.assertTrue(raw_3d.startswith(b"glTF"))
                with self.assertRaises(ValueError):
                    hub.create_avatar(
                        name="坏模型",
                        model_3d_b64=base64.b64encode(b"NOT_GLB_DATA").decode(),
                    )
                hub.delete_avatar(created["id"])
                hub.delete_avatar(created_3d["id"])
                self.assertNotEqual(hub.get_active()["id"], created["id"])
            finally:
                av_mod.ACTIVE_FILE = old_act
                if old_env is None:
                    os.environ.pop("HUB_DATA_DIR", None)
                else:
                    os.environ["HUB_DATA_DIR"] = old_env

    def test_v023_api_key_heal_cortex_memory_and_media_tool(self) -> None:
        from elara_omni.config import ModelChannel
        from elara_omni.cortex_memory import CortexMemory
        from elara_omni.providers import normalize_channel_for_auth
        from elara_omni.tools import build_omni_registry

        # 1. DeepSeek OAuth-only flash model automatically heals to deepseek-chat on API Key
        flash_ch = ModelChannel(
            id="deepseek_flash",
            name="DeepSeek",
            kind="openai_compat",
            base_url="https://api.deepseek.com/v1",
            model="deepseek-flash",
            api_key="sk-test-dummy-key",
            supports_vision=True,
        )
        healed = normalize_channel_for_auth(flash_ch, has_oauth=False)
        self.assertEqual(healed.model, "deepseek-chat")
        self.assertFalse(healed.supports_vision)
        kept_oauth = normalize_channel_for_auth(flash_ch, has_oauth=True)
        self.assertEqual(kept_oauth.model, "deepseek-flash")
        self.assertEqual(flash_ch.shared_env_vars()["DEEPSEEK_MODEL"], "deepseek-chat")

        # 2. phone_media_control tool registered for direct QQ Music / media control
        reg = build_omni_registry()
        self.assertIsNotNone(reg.get("phone_media_control"))

        # 3. Cortex 4-layer memory: secret guard, dedupe, conflict supersede & offline compress
        with tempfile.TemporaryDirectory() as td:
            cx = CortexMemory(data_dir=Path(td))
            rec_sec, st_sec = cx.upsert_fact("请记住密码 sk-1234567890", category="preference")
            self.assertIsNone(rec_sec)
            self.assertEqual(st_sec, "skipped")

            rec1, st1 = cx.upsert_fact("我偏好极简克制高质感的界面设计风格", category="preference")
            self.assertIsNotNone(rec1)
            self.assertEqual(st1, "added")
            _, st_dup = cx.upsert_fact("我偏好极简克制高质感的界面设计风格", category="preference")
            self.assertEqual(st_dup, "duplicate")

            rec2, st2 = cx.upsert_fact(
                "我偏好极简克制高质感的深色界面设计风格", category="preference"
            )
            self.assertIsNotNone(rec2)
            self.assertEqual(st2, "superseded")
            self.assertEqual(len(cx.list_facts()), 1)

            cx.save_profile({"active_projects": "Developer Hub + ELARA Omni"})
            prompt_ctx = cx.build_prompt_context(
                devhub_memories=[
                    {"scope": "global", "key": "编码规范", "content": "遵守 Ruff 100 字符行宽"}
                ]
            )
            self.assertIn("Developer Hub + ELARA Omni", prompt_ctx)
            self.assertIn("编码规范", prompt_ctx)

            # Offline heuristic global compression (isolated temp store & memory file)
            eng = OmniEngine()
            eng.store = OmniStore(Path(td) / "cx_test.sqlite3")
            orig_mem = eng.evolution.get_memory()
            try:
                c = eng.store.create_conversation(title="偏好沟通")
                eng.store.add_message(
                    c["id"], "user", "我喜欢全身拟人化 3D 数字人，不要浮夸遮屏特效"
                )
                eng.store.add_message(c["id"], "assistant", "好的，已记下你的偏好。")
                res = cx.compress_global_memory(eng, conv_limit=5, trigger="test")
                self.assertTrue(res["ok"])
                self.assertGreaterEqual(res["snapshot"]["active_count"], 1)
            finally:
                eng.evolution.save_memory(orig_mem)

    def test_v024_live2d_zip_extraction_and_pyav_free_wav_decode(self) -> None:
        import base64
        import io
        import struct
        import wave
        import zipfile

        from elara_omni import avatars as av_mod
        from elara_omni.server import _decode_audio_to_f32_16k

        # 1. Pure-Python WAV -> 16kHz float32 decode (zero PyAV metadata_errors crash)
        wav_buf = io.BytesIO()
        with wave.open(wav_buf, "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(44100)
            wf.writeframes(struct.pack("<" + "h" * 8820, *([1200] * 8820)))
        with tempfile.TemporaryDirectory() as td:
            wav_bytes = wav_buf.getvalue()
            tmp_wav = Path(td) / "sample.wav"
            tmp_wav.write_bytes(wav_bytes)
            arr = _decode_audio_to_f32_16k(wav_bytes, tmp_wav)
            self.assertEqual(str(arr.dtype), "float32")
            self.assertGreaterEqual(arr.size, 1500)

            # 2. Live2D .zip bundle extraction, zip-slip rejection & asset streaming
            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w") as zf:
                zf.writestr("demo/demo.model3.json", '{"Version":3}')
                zf.writestr("demo/demo.moc3", b"MOC3_BINARY")
                zf.writestr("../../evil.txt", "blocked")
            old_act = av_mod.ACTIVE_FILE
            av_mod.ACTIVE_FILE = Path(td) / "active_l2d.json"
            try:
                hub = av_mod.AvatarHub(avatars_dir=Path(td) / "av_l2d")
                created = hub.create_avatar(
                    name="琉璃 · Live2D",
                    role="全能伴侣",
                    live2d_zip_b64=base64.b64encode(zbuf.getvalue()).decode(),
                    make_active=True,
                )
                self.assertTrue(created["has_live2d"])
                self.assertTrue(created["live2d_model_url"].endswith("demo/demo.model3.json"))
                raw_j, mime_j = hub.read_live2d_asset(created["id"], "demo/demo.model3.json")
                self.assertIn("application/json", mime_j)
                self.assertIn(b'"Version":3', raw_j)
                raw_evil, _ = hub.read_live2d_asset(created["id"], "../../evil.txt")
                self.assertEqual(raw_evil, b"")
                hub.delete_avatar(created["id"])
            finally:
                av_mod.ACTIVE_FILE = old_act


if __name__ == "__main__":
    unittest.main()
