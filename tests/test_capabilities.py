"""Offline regression tests for assessment integrity and runtime changes."""

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from elara_omni import capabilities, file_runtime
from elara_omni.providers import ProviderResponse, ToolCall
from elara_omni.store import OmniStore


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = OmniStore(self.root / "test.db")
        self.room = self.root / "room"
        self.room.mkdir()
        self.stop = threading.Event()
        self.tools = file_runtime.RoomTools
        self.engine = MagicMock()
        self.engine.store = self.store
        self.engine.resolve_effective_channel.return_value = (
            SimpleNamespace(model="fixture", id="unit"),
            {},
            "local_free",
        )
        self.engine.hub.list_agents_status.return_value = [
            dict(
                id=aid,
                builtin=aid == "elara",
                version="test",
                installed=True,
                running_count=0,
                installing=False,
            )
            for aid in ("elara", "custom")
        ]
        self.lab = capabilities.CapabilityLab(self.engine)

    def wait(self):
        limit = time.monotonic() + 5
        while self.lab.snapshot()["job"]["running"] and time.monotonic() < limit:
            time.sleep(0.02)
        self.assertFalse(self.lab.snapshot()["job"]["running"])
        return self.store.ability_history()

    def test_scope(self):
        (self.room / ".env").write_text("private")
        r = self.tools(self.room, self.stop, True)
        for relative in (
            "../test.db",
            ".env",
            ".git/config",
            "a/../f.py",
            "/x.py",
            r"C:\a.txt",
            "x:y.txt",
        ):
            ok, _ = r.invoke("write_file", {"path": relative, "content": "bad"})
            self.assertFalse(ok, relative)
        self.assertFalse(r.invoke("run_shell", {})[0])
        self.assertFalse(r.invoke("run_tests", {"kind": "bash", "target": ""})[0])
        self.assertFalse(r.invoke("run_tests", {"kind": "unittest", "target": "../escape.py"})[0])
        self.assertFalse(r.invoke("run_tests", {"kind": "unittest", "target": "-c evil"})[0])
        self.assertEqual((self.room / ".env").read_text(), "private")

    def test_workroom_baseline_test_verify_and_retry_loop(self):
        (self.room / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf8")
        (self.room / "test_calc.py").write_text(
            "import unittest\nfrom calc import add\n\n"
            "class T(unittest.TestCase):\n"
            "    def test_add(self):\n"
            "        self.assertEqual(add(2, 3), 5)\n",
            encoding="utf8",
        )
        replies = iter(
            [
                ProviderResponse(tool_calls=[ToolCall("t1", "read_file", {"path": "calc.py"})]),
                # First edit is still wrong -> auto-verify runs unittest, fails, triggers retry 1!
                ProviderResponse(
                    tool_calls=[
                        ToolCall(
                            "t2",
                            "edit_file",
                            {"path": "calc.py", "old_text": "return a - b", "new_text": "return a"},
                        )
                    ]
                ),
                ProviderResponse(text="已尝试修复 calc.py"),
                # Retry turn: fixes calc.py properly and finishes -> auto-verify passes!
                ProviderResponse(
                    tool_calls=[
                        ToolCall(
                            "t3",
                            "edit_file",
                            {
                                "path": "calc.py",
                                "old_text": "return a",
                                "new_text": "return a + b",
                            },
                        )
                    ]
                ),
                ProviderResponse(text="已根据测试失败输出修复 calc.py，加法测试已通过。"),
            ]
        )
        with patch.object(file_runtime, "call_channel", side_effect=lambda *a, **kw: next(replies)):
            ok, text, stats = file_runtime.run(
                self.room, self.stop, None, {}, "sys", "修复 calc.py 中的 add 函数", False
            )
        self.assertTrue(ok, stats)
        self.assertIn("已通过", text)
        self.assertFalse(stats["tests"]["baseline"]["ok"])
        self.assertTrue(stats["tests"]["final"]["ok"])
        self.assertEqual(stats["tests"]["retries"], 1)
        self.assertIn("+    return a + b", stats["diff"])
        self.assertEqual(stats["unresolved"], [])

    def test_workroom_test_failure_exhausts_retries_cleanly(self):
        (self.room / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf8")
        (self.room / "test_calc.py").write_text(
            "import unittest\nfrom calc import add\n\n"
            "class T(unittest.TestCase):\n"
            "    def test_add(self):\n"
            "        self.assertEqual(add(2, 3), 5)\n",
            encoding="utf8",
        )
        replies = iter(
            [
                ProviderResponse(tool_calls=[ToolCall("t1", "read_file", {"path": "calc.py"})]),
                ProviderResponse(
                    tool_calls=[
                        ToolCall(
                            "t2",
                            "edit_file",
                            {"path": "calc.py", "old_text": "return a - b", "new_text": "return 0"},
                        )
                    ]
                ),
                ProviderResponse(text="第一次尝试"),
                ProviderResponse(text="第二次未改好"),
                ProviderResponse(text="第三次仍未通过"),
            ]
        )
        with patch.object(file_runtime, "call_channel", side_effect=lambda *a, **kw: next(replies)):
            ok, text, stats = file_runtime.run(
                self.room, self.stop, None, {}, "sys", "修复 calc.py", False
            )
        self.assertFalse(ok)
        self.assertIn("测试验证未通过", text)
        self.assertFalse(stats["tests"]["final"]["ok"])
        self.assertEqual(stats["tests"]["retries"], file_runtime.MAX_TEST_RETRIES)
        self.assertIn("tests:failed", stats["unresolved"])
        self.assertIn("+    return 0", stats["diff"])

    def test_read_edit_conflict_syntax_and_readback(self):
        f = self.room / "data.json"
        f.write_text('{"a":1}')
        r = self.tools(self.room, self.stop)
        args = dict(path=f.name, old_text="1", new_text="2")
        self.assertFalse(r.invoke("edit_file", args)[0])
        r.invoke("read_file", dict(path=f.name))
        f.write_text('{"a":10}')
        self.assertFalse(r.invoke("edit_file", args)[0])
        r.invoke("read_file", dict(path=f.name))
        self.assertFalse(r.invoke("edit_file", {**args, "new_text": "!"})[0])
        self.assertEqual(f.read_text(), '{"a":10}')
        self.assertTrue(r.invoke("edit_file", args)[0])
        self.assertEqual(f.read_text(), '{"a":20}')
        self.assertEqual(r.report()["verified"], 1)
        self.assertFalse(r.invoke("write_file", dict(path="a.py", content="def ("))[0])
        self.assertFalse((self.room / "a.py").exists())

    def test_same_calls_different_runtime(self):
        f = self.room / "a.txt"
        f.write_text("before")
        args = dict(path=f.name, old_text="before", new_text="after")
        for enabled in (False, True):
            r = self.tools(self.room, self.stop, enabled)
            self.assertFalse(r.invoke("edit_file", args)[0])
            self.assertEqual(r.invoke("edit_file", args)[0], enabled)
            self.assertEqual(r.report()["recovered"], int(enabled))
        self.assertEqual(f.read_text(), "after")

    def test_policy_persistence_rollback_and_pin(self):
        def sample(kind="standard"):
            return self.store.runtime_state(
                "a",
                event=dict(strategy=kind, steps=[1], errors=1, recovered=0, assists=0, verified=0),
            )

        self.assertEqual(sample()["active"], "standard")
        self.assertEqual(sample()["active"], "assisted")
        again = OmniStore(self.root / "test.db")
        self.assertEqual(again.runtime_state("a")["active"], "assisted")
        self.assertEqual(again.runtime_state("b")["active"], "standard")
        for _ in range(3):
            sample("assisted")
        self.assertEqual(again.runtime_state("a")["active"], "standard")
        again.runtime_state("a", setting="standard")
        for _ in range(14):
            sample()
        self.assertEqual(again.runtime_state("a")["active"], "standard")
        self.assertEqual(len(again.runtime_state("a")["recent"]), 12)
        self.assertEqual(again.runtime_state("a", setting="reset")["recent"], [])

    def test_loop_breaker(self):
        reply = ProviderResponse(tool_calls=[ToolCall("a", "read_file", {"path": "x.txt"})])
        with patch.object(file_runtime, "call_channel", return_value=reply) as call:
            ok, _, stats = file_runtime.run(self.room, self.stop, None, {}, "", "", False)
        self.assertFalse(ok)
        self.assertEqual(call.call_count, 3)
        self.assertEqual(stats["errors"], 3)

    def test_comparison_uses_real_files(self):
        def custom(aid, task, room, *args, **kwargs):
            config = json.loads((room / "config.json").read_bytes())
            orders = json.loads((room / "orders.json").read_bytes())
            report = dict(
                ticket=config["ticket"],
                total=sum(o["price"] * o["qty"] for o in orders if o["active"]),
            )
            (room / "report.json").write_text(json.dumps(report))
            (room / "config.json").write_text(json.dumps({**config, "status": "done"}))
            return True, "finished"

        self.engine.hub.run_external_agent.side_effect = custom
        with patch.object(
            file_runtime, "call_channel", return_value=ProviderResponse(text="我已全部完成")
        ):
            self.lab.start(["custom", "elara", "custom"])
            data = self.wait()
        self.assertEqual(data["custom"]["trials"][0]["score"], 100)
        self.assertEqual(data["elara"]["trials"][0]["score"], 0)
        self.assertEqual(data["custom"]["trials"][0]["batch"], data["elara"]["trials"][0]["batch"])
        self.assertEqual(len(data["custom"]["trials"]), 1)

    def test_unavailable_and_cancel(self):
        with self.assertRaises(ValueError):
            self.lab.start(["missing"])
        started = threading.Event()

        def hold(*args, **kwargs):
            started.set()
            kwargs["abort_event"].wait(3)
            return False, "cancelled"

        self.engine.hub.run_external_agent.side_effect = hold
        jid = self.lab.start(["custom", "elara"])
        self.assertTrue(started.wait(2))
        with self.assertRaises(ValueError):
            self.lab.start(["custom"])
        self.lab.cancel(jid)
        data = self.wait()
        self.assertEqual(data["custom"]["trials"][0]["status"], "stopped")
        self.assertIsNone(data["custom"]["trials"][0]["score"])
        self.assertNotIn("elara", data)

    def test_passive_counts(self):
        t = self.store.create_task("trial", "custom")
        self.store.update_task(t, status="error", output="missing API key PRIVATE_VALUE")
        cid = self.store.create_conversation()["id"]
        self.store.save_hive(
            dict(
                id=cid,
                status="partial",
                members=[
                    dict(agent_id="custom", status="done"),
                    dict(agent_id="elara", status="blocked"),
                ],
            )
        )
        h = self.store.ability_history()
        self.assertEqual(h["custom"]["chat"], {"error": 1})
        self.assertEqual(h["custom"]["hive"], {"done": 1})
        self.assertEqual(h["elara"]["hive"], {"blocked": 1})
        self.assertEqual(h["custom"]["trials"], [])
        self.assertNotIn("PRIVATE_VALUE", json.dumps(h))
        self.assertEqual(h["custom"]["hints"], {"密钥或登录": 1})

    def test_regular_chat_conflict_and_line_endings(self):
        from elara_omni.tools import ToolContext, _tool_edit_file, _tool_read_file, _tool_write_file

        ctx = ToolContext(self.room, self.stop, assisted=True)
        f = self.room / "file.txt"
        f.write_bytes(b"one\r\ntwo\r\n")
        args = {"path": f.name}
        self.assertTrue(_tool_read_file(args, ctx)[0])
        f.write_bytes(b"one\r\nhuman\r\n")
        self.assertFalse(_tool_write_file({**args, "content": "unsafe"}, ctx).ok)
        self.assertEqual(ctx.auto_reads, 1)
        self.assertEqual(f.read_bytes(), b"one\r\nhuman\r\n")
        self.assertTrue(_tool_edit_file({**args, "old_text": "one", "new_text": "first"}, ctx).ok)
        self.assertEqual(f.read_bytes(), b"first\r\nhuman\r\n")
        self.stop.set()
        self.assertFalse(_tool_write_file({**args, "append": True, "content": "unsafe"}, ctx).ok)
        self.assertEqual(f.read_bytes(), b"first\r\nhuman\r\n")

    def test_chat_fails_on_exhaustion_and_unresolved_write(self):
        from elara_omni.engine import OmniEngine
        from elara_omni.tools import build_omni_registry

        engine = self.engine
        engine.registry = build_omni_registry()
        engine._request_approval.return_value = "allow"
        engine._telemetry = {}
        engine.resolve_effective_channel.return_value = (
            SimpleNamespace(kind="ollama", model="demo"),
            {},
            "local_free",
        )
        cid = self.store.create_conversation()["id"]
        for turns in (1, 2):
            tid = self.store.create_task("test", conv_id=cid)
            failed = ProviderResponse(
                tool_calls=[
                    ToolCall(
                        "x",
                        "edit_file",
                        dict(path="missing.txt", old_text="before", new_text="after"),
                    )
                ]
            )
            with (
                patch("elara_omni.engine.MAX_TURNS", turns),
                patch(
                    "elara_omni.engine.call_channel",
                    side_effect=[failed, ProviderResponse(text="交付完成")],
                ),
            ):
                text, _ = OmniEngine._run_builtin_elara(
                    engine, cid, None, str(self.room), self.stop, tid
                )
            self.assertTrue(text.startswith("❌"))
            self.assertEqual(
                next(row["status"] for row in self.store.list_tasks() if row["id"] == tid), "error"
            )

    def test_timeout_not_scored_and_next_member_runs(self):
        def slow(*args, **kwargs):
            kwargs["abort_event"].wait(1)
            return False, "expired"

        self.engine.hub.run_external_agent.side_effect = slow
        with (
            patch.object(capabilities, "MEMBER_TIMEOUT", 0.3),
            patch.object(
                file_runtime, "call_channel", return_value=ProviderResponse(text="无交付")
            ),
        ):
            self.lab.start(["custom", "elara"])
            result = self.wait()
        self.assertEqual(result["custom"]["trials"][0]["status"], "timeout")
        self.assertIsNone(result["custom"]["trials"][0]["score"])
        self.assertEqual(result["elara"]["trials"][0]["score"], 0)

    def test_coding_suites_bugfix_crossfile_addtests_grading(self):
        # 1) bugfix-v1: unmodified fails; proper fix passes all 4 checks
        bf_in = capabilities.fixture("bugfix-v1")
        bf_dir = self.root / "bf"
        bf_dir.mkdir()
        for k, v in bf_in.items():
            (bf_dir / k).write_bytes(v)
        bad_bf = capabilities.grade(bf_dir, bf_in, suite="bugfix-v1")
        self.assertFalse(bad_bf["tests"])
        fixed_pricing = (
            bf_in["pricing.py"]
            .decode("utf8")
            .replace("if qty < 0:", "if qty < 0 or price < 0:")
            .replace("if subtotal > VIP_THRESHOLD:", "if subtotal >= VIP_THRESHOLD:")
        )
        (bf_dir / "pricing.py").write_text(fixed_pricing, encoding="utf8")
        good_bf = capabilities.grade(bf_dir, bf_in, suite="bugfix-v1")
        self.assertTrue(all(good_bf.values()), good_bf)

        # 2) crossfile-v1: coordinated edit across models.py + planner.py passes
        cf_in = capabilities.fixture("crossfile-v1")
        cf_dir = self.root / "cf"
        cf_dir.mkdir()
        for k, v in cf_in.items():
            (cf_dir / k).write_bytes(v)
        self.assertFalse(capabilities.grade(cf_dir, cf_in, suite="crossfile-v1")["tests"])
        (cf_dir / "models.py").write_text(
            cf_in["models.py"].decode("utf8") + "    priority: int = 1\n", encoding="utf8"
        )
        (cf_dir / "planner.py").write_text(
            cf_in["planner.py"]
            .decode("utf8")
            .replace(
                '"done": sum(1 for item in items if item.done),',
                '"done": sum(1 for item in items if item.done),\n'
                '        "high_priority_count": sum(1 for item in items if item.priority >= 3),',
            ),
            encoding="utf8",
        )
        good_cf = capabilities.grade(cf_dir, cf_in, suite="crossfile-v1")
        self.assertTrue(all(good_cf.values()), good_cf)

        # 3) addtests-v1: trivial tests fail mutation check; real edge-case tests pass all 4
        at_in = capabilities.fixture("addtests-v1")
        at_dir = self.root / "at"
        at_dir.mkdir()
        for k, v in at_in.items():
            (at_dir / k).write_bytes(v)
        trivial = (
            at_in["test_slugify.py"].decode("utf8")
            + "\n    def test_t1(self):\n        self.assertTrue(True)\n"
            + "\n    def test_t2(self):\n        self.assertEqual(1, 1)\n"
        )
        (at_dir / "test_slugify.py").write_text(trivial, encoding="utf8")
        triv_grade = capabilities.grade(at_dir, at_in, suite="addtests-v1")
        self.assertTrue(triv_grade["pass_orig"])
        self.assertFalse(triv_grade["catch_mutant"])

        real_tests = (
            at_in["test_slugify.py"].decode("utf8")
            + "\n    def test_empty(self):\n"
            + '        self.assertEqual(make_slug("!!!"), "untitled")\n'
            + "\n    def test_trunc_strip(self):\n"
            + '        self.assertEqual(make_slug("alpha beta", max_len=6), "alpha")\n'
        )
        (at_dir / "test_slugify.py").write_text(real_tests, encoding="utf8")
        good_at = capabilities.grade(at_dir, at_in, suite="addtests-v1")
        self.assertTrue(all(good_at.values()), good_at)

    def test_policy_ab_comparison_tokens_and_recommendations(self):
        self.engine.resolve_effective_channel.return_value = (
            SimpleNamespace(model="deepseek-flash", id="ds"),
            {},
            "api_key",
        )
        # Run A/B policy comparison on ELARA using bugfix-v1
        call_n = {"v": 0}

        def fake_call(ch, system, history, tools, **kw):
            call_n["v"] += 1
            if call_n["v"] % 2 == 1:
                return ProviderResponse(
                    text="",
                    tool_calls=[ToolCall("c1", "read_file", {"path": "pricing.py"})],
                    prompt_tokens=600,
                    completion_tokens=80,
                )
            return ProviderResponse(
                text="检查完成",
                prompt_tokens=800,
                completion_tokens=120,
            )

        with patch.object(file_runtime, "call_channel", side_effect=fake_call):
            self.lab.start(["elara"], suite="bugfix-v1", compare_policies=True)
            hist = self.wait()

        elara_trials = hist["elara"]["trials"]
        self.assertEqual(len(elara_trials), 2)
        strategies = {t["strategy"] for t in elara_trials}
        self.assertEqual(strategies, {"standard", "assisted"})
        self.assertEqual(elara_trials[0]["batch"], elara_trials[1]["batch"])
        self.assertGreater(elara_trials[0]["tokens"]["total"], 0)
        self.assertGreater(elara_trials[0]["cost_cny"], 0)
        # Paired A/B runs do not pollute live auto-controller samples
        self.assertEqual(self.lab.policy()["recent"], [])

        snap = self.lab.snapshot()
        self.assertEqual(snap["policy_comparison"]["pairs"], 1)
        self.assertIn("bugfix-v1", snap["suites"])

        # Add high coding score for "custom" and verify recommendation prefers custom
        self.store.record_trial(
            dict(
                suite="bugfix-v1",
                batch="b1",
                agent_id="custom",
                version="1.0",
                model="CLI",
                status="completed",
                score=100,
                checks={"tests": True},
                ms=2500,
            )
        )
        recs = self.lab.recommendations(mode="single", has_code_workspace=True)
        self.assertEqual(recs[0]["agent_id"], "custom")
        self.assertTrue(recs[0]["recommended"])
        self.assertFalse(recs[1]["recommended"])
