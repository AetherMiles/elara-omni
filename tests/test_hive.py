"""Offline regression tests for per-member dispatch, persistence and cancellation."""

import json
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from elara_omni import control
from elara_omni.acp_hub import AcpAgentHub
from elara_omni.engine import OmniEngine
from elara_omni.providers import ProviderResponse, ToolCall
from elara_omni.store import OmniStore


class HiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        workdir = patch("elara_omni.workrooms.DATA_DIR", Path(tmp.name) / "store")
        workdir.start()
        self.addCleanup(workdir.stop)
        eng = self.engine = OmniEngine.__new__(OmniEngine)
        eng.store = OmniStore(Path(tmp.name) / "test.db")
        eng._aborts = {}
        eng._lock = threading.Lock()
        eng._pending_approvals = {}
        eng.settings = eng.channels = eng.bus = MagicMock()
        eng.settings.get.return_value.default_workspace = tmp.name
        eng.resolve_effective_channel = MagicMock(return_value=("effective", {}, "local_free"))
        eng.hub = MagicMock()
        eng.hub.get_descriptor.side_effect = lambda aid: (
            SimpleNamespace(name=aid, builtin=aid == "elara")
            if aid in ("elara", "cli", "bad")
            else None
        )
        self.done = threading.Event()
        eng.bus.publish.side_effect = lambda cid, event: (
            self.done.set() if event["type"] == "done" else None
        )
        mock = patch("elara_omni.hive.call_channel", return_value=ProviderResponse(text="建议"))
        self.call = mock.start()
        self.addCleanup(mock.stop)

    def finish(self, cid):
        self.assertTrue(self.done.wait(5))
        self.assertNotIn(cid, self.engine._aborts)
        self.assertEqual(self.engine.store.get_conversation(cid)["status"], "idle")
        data = self.engine.store.hive_dashboard(cid)
        self.assertNotIn("mission", self.engine.store.hive_dashboard(cid, data["revision"]))
        return data["mission"]

    def test_single_cli_and_cleanup(self):
        self.engine.hub.run_external_agent.return_value = True, "交付"
        cid = self.engine.run_hive_async("目标", ["cli", "cli"], roles={"cli": "产品验证"})["id"]
        m = self.finish(cid)
        self.assertEqual(m["status"], "done")
        self.assertEqual([a["agent_id"] for a in m["members"]], ["cli"])
        self.assertIn("产品验证", self.engine.hub.run_external_agent.call_args.args[1])
        self.call.assert_not_called()
        self.engine.store.delete_conversation(cid)
        self.engine.store.save_hive(m)
        self.assertIsNone(self.engine.store.hive_dashboard(cid)["mission"])

    def test_hive_handoff_receipt_attachment(self):
        cid = self.engine.run_hive_async("交接目标", ["elara"])["id"]
        self.finish(cid)
        hid = "abcdef0123456789abcdef01"
        updated = self.engine.store.attach_hive_handoff(cid, hid, "蜂巢送审标题", "knowledge_topic")
        self.assertIsNotNone(updated)
        board = self.engine.store.hive_dashboard(cid)
        self.assertEqual(board["devhub_handoffs"][0]["handoff_id"], hid)
        # Same revision still surfaces devhub_handoffs so approval status refreshes live
        polled = self.engine.store.hive_dashboard(cid, board["revision"])
        self.assertNotIn("mission", polled)
        self.assertEqual(polled["devhub_handoffs"][0]["handoff_id"], hid)

    def test_partial_failure(self):
        self.engine.hub.run_external_agent.side_effect = RuntimeError("error")
        m = self.finish(self.engine.run_hive_async("目标", ["elara", "cli"], mode="parallel")["id"])
        self.assertEqual(m["status"], "partial")
        self.assertEqual([a["status"] for a in m["members"]], ["done", "failed"])
        self.assertEqual(self.call.call_count, 1)
        self.assertEqual(self.call.call_args.args[0], "effective")
        self.assertEqual(self.engine.hub.finish_run.call_count, 2)

    def test_explicit_dual_synthesis(self):
        m = self.finish(
            self.engine.run_hive_async("目标", ["elara"], mode="parallel", dual=True)["id"]
        )
        self.assertEqual(self.call.call_count, 3)
        self.assertEqual(m["summary"], "建议")
        self.assertNotEqual(m["members"][0]["role"], m["members"][1]["role"])

    def test_stop(self):
        started = threading.Event()

        def external(*args, **kwargs):
            started.set()
            return kwargs["abort_event"].wait(3), "忽略"

        self.engine.hub.run_external_agent.side_effect = external
        cid = self.engine.run_hive_async("目标", ["cli"])["id"]
        self.assertTrue(started.wait(2))
        with self.assertRaises(ValueError):
            self.engine.send_message_async(cid, "重复")
        self.engine.stop_conversation(cid)
        m = self.finish(cid)
        self.assertEqual(m["status"], "stopped")
        self.assertEqual(m["members"][0]["status"], "stopped")

    def test_invalid_input(self):
        for ids in ([], ["unknown"], "elara", ["cli"] * 13):
            with self.assertRaises(ValueError):
                self.engine.run_hive_async("目标", ids)
        self.assertFalse(self.engine.store.list_conversations())

    def test_model_error(self):
        self.call.return_value = ProviderResponse(error="无可用通道")
        m = self.finish(self.engine.run_hive_async("目标", ["elara"])["id"])
        self.assertEqual(m["status"], "failed")

    def test_recovery(self):
        store = self.engine.store
        cid = store.create_conversation()["id"]
        store.save_hive(
            dict(
                id=cid,
                status="running",
                members=[
                    dict(status="running"),
                    dict(status="done", output="保留"),
                    dict(status="queued"),
                ],
            )
        )
        previous = store.hive_dashboard()["revision"]
        store.recover_hives()
        store.recover_hives()
        m = store.hive_dashboard(cid, previous)["mission"]
        self.assertEqual(m["status"], "interrupted")
        self.assertEqual(m["members"][1]["output"], "保留")
        self.assertEqual(m["members"][2]["status"], "interrupted")
        self.assertEqual(store.get_conversation(cid)["status"], "idle")

    def test_silent_cli_cancel(self):
        hub = AcpAgentHub()
        event = threading.Event()
        descriptor = SimpleNamespace(
            name="test",
            binary="test",
            builtin=False,
            exec_template=["test", "-c", "import time; time.sleep(10)"],
        )
        with (
            patch.object(hub, "get_descriptor", return_value=descriptor),
            patch("elara_omni.acp_hub._find_binary", return_value=sys.executable),
        ):
            threading.Timer(0.3, event.set).start()
            ok, output = hub.run_external_agent(
                "test", "", Path.cwd(), MagicMock(), on_chunk=lambda _: None, abort_event=event
            )
        self.assertFalse(ok)
        self.assertIn("已中止", output)

    def test_synthesis_failure_retains_both(self):
        def reply(ch, prompt, *args, **kwargs):
            if "综合成员提案" in prompt:
                return ProviderResponse(error="无法汇总")
            return ProviderResponse(text="成员方案")

        self.call.side_effect = reply
        m = self.finish(
            self.engine.run_hive_async("目标", ["elara"], mode="parallel", dual=True)["id"]
        )
        self.assertEqual(m["status"], "partial")
        self.assertEqual([a["output"] for a in m["members"]], ["成员方案", "成员方案"])

    def test_command_handoff_and_recipe(self):
        seen = []

        def reply(ch, prompt, messages, *args, **kwargs):
            if prompt == control.PLAN:
                return ProviderResponse(
                    text=json.dumps(
                        {
                            "tasks": [
                                dict(agent="elara", role="设计", task="准备数据", after=[]),
                                dict(agent="elara", role="验收", task="复核设计", after=[1]),
                            ]
                        }
                    )
                )
            if prompt == control.REVIEW:
                return ProviderResponse(
                    text=json.dumps(
                        dict(
                            coverage=90,
                            evidence=80,
                            usability=100,
                            summary="可交付",
                            feedback="补充边界用例",
                        )
                    )
                )
            seen.append(messages[0]["content"])
            return ProviderResponse(text="独立成果")

        self.call.side_effect = reply
        m = self.finish(self.engine.run_hive_async("目标", ["elara", "cli"], mode="command")["id"])
        self.assertEqual(m["status"], "done")
        self.assertIn("独立成果", seen[1])
        self.assertEqual(m["audit"]["score"], 88)
        self.assertTrue(m["audit"]["passed"])
        self.engine.hub.run_external_agent.assert_not_called()
        store = self.engine.store
        v1 = store.save_recipe(m["id"], "设计检查", "列清要求")
        v2 = store.save_recipe(m["id"], "设计检查", "列清要求和风险")
        self.assertEqual(v2["version"], 2)
        self.assertEqual(store.save_recipe(m["id"], "设计检查", "列清要求和风险"), v2)
        self.done.clear()
        self.finish(
            self.engine.run_hive_async("新目标", ["elara"], mode="command", recipe_id=v2["id"])[
                "id"
            ]
        )
        self.assertIn("列清要求和风险", seen[-1])
        self.assertEqual(store.get_recipe(v2["id"])["passed"], 1)
        self.assertEqual(store.get_recipe(v1["id"])["uses"], 0)
        store.delete_recipe(v2["id"])
        with self.assertRaises(ValueError):
            store.get_recipe(v2["id"])

    def test_untrusted_plan(self):
        payload = dict(
            tasks=[
                dict(agent="cli", role="开发", task="越权"),
                dict(agent="elara", role="测试", task="审核", after=[1]),
            ]
        )
        self.call.return_value = ProviderResponse(text=json.dumps(payload))
        m = self.finish(self.engine.run_hive_async("目标", ["elara"], mode="command")["id"])
        self.assertEqual(m["status"], "failed")
        self.assertEqual(self.call.call_count, 2)
        self.engine.hub.run_external_agent.assert_not_called()
        payload["tasks"][0].update(agent="elara", after=[2])
        with self.assertRaises(ValueError):
            control.plan(json.dumps(payload), [dict(agent_id="elara", name="ELARA")])

    def test_blocked_branch(self):
        a = [dict(status="queued", after=deps) for deps in [[], [1], [], [2], [3]]]

        def run(i):
            a[i]["status"] = "failed" if i == 0 else "done"

        control.dispatch(a, run, lambda m, **kw: m.update(**kw), threading.Event())
        self.assertEqual([m["status"] for m in a], ["failed", "blocked", "done", "blocked", "done"])

    def test_workrooms_do_not_share_files(self):
        src = Path(self.engine.settings.get().default_workspace) / "demo"
        src.mkdir()
        (src / "sample.py").write_text("original")
        (src / ".env").write_text("ignored")
        (src / "secrets.json").write_text("ignored")

        def external(aid, prompt, path, *args, **kwargs):
            if (
                (path / "sample.py").read_text() != "original"
                or (path / ".env").exists()
                or (path / "secrets.json").exists()
            ):
                return False, "unexpected file"
            if shutil.which("git") and not (path / ".git").is_dir():
                return False, "missing git boundary"
            (path / "sample.py").write_text(aid)
            return True, "done"

        self.engine.hub.run_external_agent.side_effect = external
        m = self.finish(self.engine.run_hive_async("test", ["cli", "bad"], source=str(src))["id"])
        self.assertEqual(m["status"], "done")
        self.assertEqual((src / "sample.py").read_text(), "original")
        for t in m["members"]:
            self.assertEqual((Path(t["room"]) / "sample.py").read_text(), t["agent_id"])
            self.assertEqual(t["changes"], ["修改 sample.py"])
        with self.assertRaises(ValueError):
            self.engine.run_hive_async("test", ["cli"], source=str(Path.home()))

    def test_invalid_audit(self):
        with self.assertRaises(ValueError):
            control.review('{"coverage":101}', True)
        audit = control.review(
            json.dumps(
                dict(coverage=100, evidence=100, usability=100, summary="all done", feedback="none")
            ),
            False,
        )
        self.assertFalse(audit["passed"])

    def test_opted_in_elara_file_loop(self):
        response = ProviderResponse(
            tool_calls=[ToolCall("id", "write_file", {"path": "answer.txt", "content": "verified"})]
        )
        with patch(
            "elara_omni.file_runtime.call_channel",
            side_effect=[response, ProviderResponse(text="已交付")],
        ):
            m = self.finish(self.engine.run_hive_async("交付", ["elara"], file_tools=True)["id"])
        self.call.assert_not_called()
        self.assertEqual(m["status"], "done")
        self.assertEqual(m["members"][0]["runtime"]["verified"], 1)
        self.assertEqual(m["members"][0]["changes"], ["新增 answer.txt"])

    def test_downstream_inherits_upstream_files_and_confirmed_merge(self):
        from elara_omni import workrooms

        src = Path(self.engine.settings.get().default_workspace) / "relay_proj"
        src.mkdir()
        (src / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf8")
        (src / "test_calc.py").write_text(
            "import unittest\nfrom calc import add\n\n"
            "class T(unittest.TestCase):\n"
            "    def test_add(self):\n"
            "        self.assertEqual(add(2, 3), 5)\n",
            encoding="utf8",
        )
        prompts_seen: list[str] = []

        def chair_reply(ch, prompt, messages, *args, **kwargs):
            if prompt == control.PLAN:
                return ProviderResponse(
                    text=json.dumps(
                        {
                            "tasks": [
                                dict(agent="cli", role="修复代码", task="修复 calc.py", after=[]),
                                dict(
                                    agent="bad",
                                    role="补充文档与核查",
                                    task="基于修复结果写 changelog.md",
                                    after=[1],
                                ),
                            ]
                        }
                    )
                )
            if prompt == control.REVIEW:
                return ProviderResponse(
                    text=json.dumps(
                        dict(
                            coverage=95,
                            evidence=90,
                            usability=95,
                            summary="接力修复并补全文档",
                            feedback="无",
                        )
                    )
                )
            return ProviderResponse(text="ok")

        def external(aid, prompt, path, *args, **kwargs):
            prompts_seen.append(prompt)
            if aid == "cli":
                (path / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf8")
                return True, "已将 calc.py 中的减号改为加号"
            # Downstream member ("bad") MUST already see cli's modified calc.py in its own room!
            self.assertIn("return a + b", (path / "calc.py").read_text(encoding="utf8"))
            (path / "changelog.md").write_text("# Fixed add()\n", encoding="utf8")
            return True, "已核查上游修改并补充 changelog.md"

        self.call.side_effect = chair_reply
        self.engine.hub.run_external_agent.side_effect = external

        cid = self.engine.run_hive_async(
            "修复 calc.py 并补写 changelog.md", ["cli", "bad"], mode="command", source=str(src)
        )["id"]
        m = self.finish(cid)
        self.assertEqual(m["status"], "done")
        # Original source directory is untouched before explicit user merge!
        self.assertIn("return a - b", (src / "calc.py").read_text(encoding="utf8"))
        self.assertFalse((src / "changelog.md").exists())
        # Downstream member received inherited files + structured upstream diff packet
        downstream = m["members"][1]
        self.assertEqual(
            downstream["inherited"], [{"path": "calc.py", "op": "modified", "from_task": 1}]
        )
        self.assertIn("上游文件变更", prompts_seen[1])
        self.assertIn("+    return a + b", prompts_seen[1])
        self.assertIn("新增 changelog.md", downstream["changes"])
        self.assertIn("修改 calc.py", downstream["changes"])

        # Preview & confirmed merge back to src
        root = workrooms.DATA_DIR / "workrooms" / cid
        before = workrooms.load_baseline(root)
        self.assertIsNotNone(before)
        assert before is not None
        room2 = Path(downstream["room"])
        prev = workrooms.preview_merge(room2, src, before)
        self.assertTrue(prev["ok"])
        self.assertEqual(prev["pending_count"], 2)
        self.assertIn("+    return a + b", prev["diff"])

        # Simulate external conflict in src -> merge MUST abort without modifying any file
        (src / "calc.py").write_text("def add(a, b):\n    return a * b\n", encoding="utf8")
        with self.assertRaises(workrooms.MergeConflictError):
            workrooms.apply_merge(room2, src, before)
        self.assertFalse((src / "changelog.md").exists())

        # Restore baseline in src -> confirmed merge succeeds atomically with undo backup
        (src / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf8")
        applied = workrooms.apply_merge(room2, src, before, backup_root=root)
        self.assertTrue(applied["ok"])
        self.assertEqual(applied["count"], 2)
        self.assertTrue(applied["backup_id"])
        self.assertIn("return a + b", (src / "calc.py").read_text(encoding="utf8"))
        self.assertEqual((src / "changelog.md").read_text(encoding="utf8"), "# Fixed add()\n")

        # Post-merge manual edit in src -> undo MUST abort with MergeConflictError
        (src / "calc.py").write_text("def add(a, b):\n    return a + b + 1\n", encoding="utf8")
        with self.assertRaises(workrooms.MergeConflictError):
            workrooms.undo_merge(root, applied["backup_id"], src)
        self.assertTrue((src / "changelog.md").exists())

        # Restore post-merge content -> undo succeeds cleanly & removes added changelog.md
        (src / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf8")
        undone = workrooms.undo_merge(root, applied["backup_id"], src)
        self.assertTrue(undone["ok"])
        self.assertEqual(undone["count"], 2)
        self.assertIn("return a - b", (src / "calc.py").read_text(encoding="utf8"))
        self.assertFalse((src / "changelog.md").exists())

        # Workroom cleanup respects active_ids and keep_recent
        extra_old = workrooms.DATA_DIR / "workrooms" / "c_old_stale"
        extra_old.mkdir(parents=True, exist_ok=True)
        (extra_old / "tmp.txt").write_text("x" * 2048, encoding="utf8")
        stats_before = workrooms.workroom_storage_stats(active_ids={cid}, keep_recent=0)
        self.assertGreaterEqual(stats_before["cleanable_dirs"], 1)
        cleaned = workrooms.cleanup_workrooms(active_ids={cid}, keep_recent=0)
        self.assertEqual(cleaned["removed"], 1)
        self.assertFalse(extra_old.exists())
        self.assertTrue(root.exists())
