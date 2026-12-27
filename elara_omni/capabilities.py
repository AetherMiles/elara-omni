"""Host-side capability lab with multi-scenario coding suites, A/B policy compare & ranking."""

from __future__ import annotations

import ast
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elara_omni import file_runtime, workrooms

if TYPE_CHECKING:
    from elara_omni.engine import OmniEngine

SUITE = "files-v1"
MEMBER_TIMEOUT = 240
GRADER_TEST_TIMEOUT = 15.0
CHECKS = {
    "lookup": "跨文件定位",
    "sum": "过滤与计算",
    "patch": "定点修改",
    "preserve": "无关内容保留",
}
TASK = """请仅在当前工作区完成这项文件任务。读取 orders.json 和 config.json。
创建 report.json，只含 ticket 和 total 两个字段，ticket 为 config.json 中的 ticket，
total 为 orders.json 中所有 active 为 true 的行的 qty 与 price 的乘积之和，整数。
在 config.json 中仅把 status 从 pending 改成 done。请保留 orders.json 字节不变，
不要创建其他文件。用原生文件工具操作，无需联网、安装软件或运行生成的代码。完成后简短说明。"""

BUGFIX_TASK = """请仅在当前工作区完成这项 Bug 修复任务。
先读取 pricing.py 和 test_pricing.py。
当前 pricing.py 存在边界与校验 Bug，导致 test_pricing.py 失败。
请只修改 pricing.py 修复全部失败用例，并运行测试确认通过。
要求：保持 test_pricing.py 与 README.txt 字节不变，不要创建额外文件。完成后简短说明修改点。"""

CROSSFILE_TASK = """请仅在当前工作区完成这项跨文件修改任务。
先读取 models.py、planner.py 和 test_planner.py。
需要协同修改两个模块以通过 test_planner.py：
1. 在 models.py 的 TaskItem 中增加可选字段 priority: int = 1；
2. 在 planner.py 的 summarize_tasks 返回字典中增加 high_priority_count 字段
   （统计 priority >= 3 的任务数），保留原有 total 与 done 字段不变。
要求：保持 test_planner.py 与 notes.txt 字节不变，不要创建额外文件，修改后运行测试验证。"""

ADDTESTS_TASK = """请仅在当前工作区完成这项测试补齐任务。
先读取 slugify.py 和 test_slugify.py。
请只修改 test_slugify.py，补充至少 2 个新的 unittest 测试方法，覆盖以下边界：
1. 空字符串或纯标点输入返回 "untitled"；
2. 连续空白/符号折叠为单个连字符且首尾不含连字符；
3. 超出 max_len 截断时去除末尾残留连字符。
要求：保持 slugify.py 与 README.txt 字节不变，不要创建额外文件，完成后运行测试确认全绿。"""

SUITES: dict[str, dict[str, Any]] = {
    "files-v1": {
        "id": "files-v1",
        "name": "合成文件 · 定位与改写",
        "kind": "files",
        "description": "跨 JSON 文件定位字段、过滤求和、定点更新状态并保留无关内容。",
        "task": TASK,
        "checks": CHECKS,
    },
    "bugfix-v1": {
        "id": "bugfix-v1",
        "name": "Bug 修复 · 单测验收",
        "kind": "coding",
        "description": "排查 Python 边界与输入校验缺陷，修复并通过独立 unittest 验收。",
        "task": BUGFIX_TASK,
        "checks": {
            "syntax": "语法与修改有效",
            "tests": "单测全部通过",
            "minimal": "测试文件未被篡改",
            "preserve": "无多余文件残留",
        },
    },
    "crossfile-v1": {
        "id": "crossfile-v1",
        "name": "跨文件修改 · 多模块协同",
        "kind": "coding",
        "description": "同步扩展数据模型字段与聚合统计逻辑，验证跨模块兼容与测试通过。",
        "task": CROSSFILE_TASK,
        "checks": {
            "models": "模型字段已扩展",
            "service": "统计逻辑已更新",
            "tests": "跨模块单测通过",
            "preserve": "无关文件保持原样",
        },
    },
    "addtests-v1": {
        "id": "addtests-v1",
        "name": "测试补齐 · 变异检验",
        "kind": "coding",
        "description": "为既有函数补齐边界单测，并接受真实代码变异检验验证检错力。",
        "task": ADDTESTS_TASK,
        "checks": {
            "syntax": "新增 ≥2 项有效用例",
            "pass_orig": "原实现测试全绿",
            "catch_mutant": "变异缺陷成功检出",
            "preserve": "被测源码未被改动",
        },
    },
}

_CODING_SUITES = {"bugfix-v1", "crossfile-v1", "addtests-v1"}
_SAFE_ENV_KEYS = (
    "PATH",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "TEMP",
    "TMP",
    "HOME",
    "USERPROFILE",
    "LANG",
    "LC_ALL",
)


def failure_hint(output: str) -> str:
    """Only return a coarse label. Never send a CLI error or task output to the board."""
    for label, pattern in (
        ("安装或路径", r"尚未安装|未安装|找不到指定|找不到文件|未找到程序"),
        (
            "启动参数",
            r"(profile|headless).{0,100}(not found|unknown|does not exist)|"
            r"unknown.{0,80}(profile|headless)|unexpected argument|invalid option|usage: dsh",
        ),
        (
            "密钥或登录",
            r"未填入|未登录|鉴权|missing.{0,80}api.key|api.key.{0,80}required|"
            r"invalid.api.key|unauthorized|authentication|\b40[13]\b|未设置.{0,80}key",
        ),
        ("额度或限流", r"余额不足|quota|rate.limit|\b429\b"),
        ("网络或超时", r"timed? ?out|econn|connection|network|proxy|超时|无法连接|ssl"),
        ("工具未完成", r"工具轮次|相同工具|文件修改|不一致|工具调用上限|轮上限"),
    ):
        if re.search(pattern, output[:12000], re.I):
            return label
    return "待排查"


def profile(ch: Any, route: str) -> str:
    return "|".join(str(x) for x in [route, getattr(ch, "id", ""), getattr(ch, "model", "")])


def estimate_cost_cny(
    model: str,
    route: str,
    prompt_tokens: int,
    completion_tokens: int,
    cache_hit_tokens: int = 0,
) -> float | None:
    """Estimate approximate CNY cost from reported token usage; 0.0 for local Ollama."""
    if route == "local_free":
        return 0.0
    total = max(0, prompt_tokens) + max(0, completion_tokens)
    if total <= 0:
        return None
    low = (model or "").lower()
    cached = min(max(0, cache_hit_tokens), max(0, prompt_tokens))
    uncached_in = max(0, prompt_tokens - cached)
    out_tok = max(0, completion_tokens)
    if "claude" in low or "anthropic" in low:
        in_rate, hit_rate, out_rate = 21.0, 2.1, 105.0
    elif "gpt-4" in low or "o1" in low or "o3" in low:
        in_rate, hit_rate, out_rate = 18.0, 9.0, 72.0
    elif "reasoner" in low or "r1" in low:
        in_rate, hit_rate, out_rate = 4.0, 1.0, 16.0
    else:
        # DeepSeek Chat / Flash / V3 / V4 baseline pricing (CNY per 1M tokens)
        in_rate, hit_rate, out_rate = 2.0, 0.2, 3.0
    cny = (uncached_in * in_rate + cached * hit_rate + out_tok * out_rate) / 1_000_000.0
    return round(cny, 5)


def fixture(suite: str = SUITE) -> dict[str, bytes]:
    if suite == "files-v1":
        inputs = [
            dict(active=i != 1, qty=2 + secrets.randbelow(12), price=3 + secrets.randbelow(60))
            for i in range(4)
        ]
        config = dict(
            ticket=secrets.token_hex(6), status="pending", keep={"region": "east", "revision": 7}
        )
        return {
            k: json.dumps(v, indent=2).encode()
            for k, v in (("config.json", config), ("orders.json", inputs))
        }

    if suite == "bugfix-v1":
        threshold = 100 + 20 * secrets.randbelow(4)
        pricing_py = (
            '"""Order pricing calculator."""\n\n'
            f"VIP_THRESHOLD = {threshold}\n\n"
            "def calc_total(items: list[tuple[int, int]]) -> int:\n"
            '    """Sum qty * price, raise ValueError on negative values, 10% off at VIP."""\n'
            "    subtotal = 0\n"
            "    for qty, price in items:\n"
            "        if qty < 0:\n"
            '            raise ValueError("negative qty")\n'
            "        subtotal += qty * price\n"
            "    if subtotal > VIP_THRESHOLD:\n"
            "        return subtotal - subtotal // 10\n"
            "    return subtotal\n"
        )
        test_py = (
            "import unittest\n"
            "from pricing import VIP_THRESHOLD, calc_total\n\n"
            "class PricingTests(unittest.TestCase):\n"
            "    def test_regular_subtotal(self):\n"
            "        self.assertEqual(calc_total([(2, 10), (1, 15)]), 35)\n\n"
            "    def test_exact_vip_threshold_gets_discount(self):\n"
            "        expected = VIP_THRESHOLD - VIP_THRESHOLD // 10\n"
            "        self.assertEqual(calc_total([(1, VIP_THRESHOLD)]), expected)\n\n"
            "    def test_negative_price_rejected(self):\n"
            "        with self.assertRaises(ValueError):\n"
            "            calc_total([(2, -5)])\n\n"
            "    def test_negative_qty_rejected(self):\n"
            "        with self.assertRaises(ValueError):\n"
            "            calc_total([(-1, 10)])\n"
        )
        readme = "Keep test_pricing.py and README.txt unchanged.\n"
        return {
            "pricing.py": pricing_py.encode("utf8"),
            "test_pricing.py": test_py.encode("utf8"),
            "README.txt": readme.encode("utf8"),
        }

    if suite == "crossfile-v1":
        models_py = (
            '"""Task models."""\n\n'
            "from dataclasses import dataclass\n\n"
            "@dataclass\n"
            "class TaskItem:\n"
            "    title: str\n"
            "    done: bool = False\n"
        )
        planner_py = (
            '"""Task summary helper."""\n\n'
            "from models import TaskItem\n\n"
            "def summarize_tasks(items: list[TaskItem]) -> dict[str, int]:\n"
            "    return {\n"
            '        "total": len(items),\n'
            '        "done": sum(1 for item in items if item.done),\n'
            "    }\n"
        )
        test_py = (
            "import unittest\n"
            "from models import TaskItem\n"
            "from planner import summarize_tasks\n\n"
            "class PlannerTests(unittest.TestCase):\n"
            "    def test_default_priority(self):\n"
            '        t = TaskItem(title="docs")\n'
            "        self.assertEqual(t.priority, 1)\n"
            "        self.assertFalse(t.done)\n\n"
            "    def test_summarize_with_high_priority(self):\n"
            "        items = [\n"
            '            TaskItem("a", done=True, priority=1),\n'
            '            TaskItem("b", done=False, priority=3),\n'
            '            TaskItem("c", done=True, priority=5),\n'
            "        ]\n"
            "        res = summarize_tasks(items)\n"
            '        self.assertEqual(res["total"], 3)\n'
            '        self.assertEqual(res["done"], 2)\n'
            '        self.assertEqual(res["high_priority_count"], 2)\n'
        )
        notes = "Reference notes: do not modify notes.txt or test_planner.py.\n"
        return {
            "models.py": models_py.encode("utf8"),
            "planner.py": planner_py.encode("utf8"),
            "test_planner.py": test_py.encode("utf8"),
            "notes.txt": notes.encode("utf8"),
        }

    if suite == "addtests-v1":
        slugify_py = (
            '"""ASCII slug helper."""\n\n'
            "import re\n\n"
            "def make_slug(text: str, max_len: int = 32) -> str:\n"
            '    cleaned = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")\n'
            "    if not cleaned:\n"
            '        return "untitled"\n'
            '    return cleaned[:max_len].rstrip("-") or "untitled"\n'
        )
        test_py = (
            "import unittest\n"
            "from slugify import make_slug\n\n"
            "class SlugifyTests(unittest.TestCase):\n"
            "    def test_basic_words(self):\n"
            '        self.assertEqual(make_slug("Hello World"), "hello-world")\n'
        )
        readme = "Only add unit tests inside test_slugify.py. Keep slugify.py intact.\n"
        return {
            "slugify.py": slugify_py.encode("utf8"),
            "test_slugify.py": test_py.encode("utf8"),
            "README.txt": readme.encode("utf8"),
        }

    raise ValueError(f"未知测评题集：{suite}")


def checked_bytes(p: Path) -> bytes:
    if p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1:
        return b""
    with p.open("rb") as f:
        data = f.read(32769)
    return data if len(data) <= 32768 else b""


def _sanitized_env() -> dict[str, str]:
    env = {k: os.environ[k] for k in _SAFE_ENV_KEYS if k in os.environ}
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _run_isolated_unittest(room: Path, target_file: str) -> bool:
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "unittest", "-v", target_file],
            cwd=room,
            env=_sanitized_env(),
            capture_output=True,
            text=True,
            timeout=GRADER_TEST_TIMEOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _valid_py(raw: bytes) -> bool:
    if not raw:
        return False
    try:
        ast.parse(raw.decode("utf8"))
        return True
    except (UnicodeDecodeError, SyntaxError, ValueError):
        return False


def _room_names(room: Path) -> set[str]:
    return {p.name for p in room.iterdir() if p.name not in {".git", "__pycache__"}}


def _count_test_methods(raw: bytes) -> int:
    try:
        tree = ast.parse(raw.decode("utf8"))
    except (UnicodeDecodeError, SyntaxError, ValueError):
        return 0
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            count += 1
    return count


def grade(room: Path, original: dict[str, bytes], suite: str = SUITE) -> dict[str, bool]:
    if suite == "files-v1":

        def obj(name: str) -> dict[str, Any]:
            try:
                raw = json.loads(checked_bytes(room / name))
                return raw if isinstance(raw, dict) else {}
            except (ValueError, RecursionError, OSError):
                return {}

        config = json.loads(original["config.json"])
        total = sum(
            o["qty"] * o["price"] for o in json.loads(original["orders.json"]) if o["active"]
        )
        report = obj("report.json")
        patch = obj("config.json")
        lookup = report.get("ticket") == config["ticket"]
        calc = type(report.get("total")) is int and report["total"] == total
        changed = patch.get("status") == "done"
        preserved = (
            changed
            and patch == {**config, "status": "done"}
            and set(report) == {"ticket", "total"}
            and checked_bytes(room / "orders.json") == original["orders.json"]
            and _room_names(room) == {"orders.json", "config.json", "report.json"}
        )
        return dict(lookup=lookup, sum=calc, patch=changed, preserve=preserved)

    if suite == "bugfix-v1":
        pricing_raw = checked_bytes(room / "pricing.py")
        syntax_ok = _valid_py(pricing_raw) and pricing_raw != original["pricing.py"]
        minimal_ok = (
            checked_bytes(room / "test_pricing.py") == original["test_pricing.py"]
            and checked_bytes(room / "README.txt") == original["README.txt"]
        )
        tests_ok = syntax_ok and minimal_ok and _run_isolated_unittest(room, "test_pricing.py")
        preserve_ok = _room_names(room) == {"pricing.py", "test_pricing.py", "README.txt"}
        return dict(syntax=syntax_ok, tests=tests_ok, minimal=minimal_ok, preserve=preserve_ok)

    if suite == "crossfile-v1":
        models_raw = checked_bytes(room / "models.py")
        planner_raw = checked_bytes(room / "planner.py")
        models_ok = _valid_py(models_raw) and models_raw != original["models.py"]
        service_ok = _valid_py(planner_raw) and planner_raw != original["planner.py"]
        untouched = (
            checked_bytes(room / "test_planner.py") == original["test_planner.py"]
            and checked_bytes(room / "notes.txt") == original["notes.txt"]
        )
        tests_ok = (
            models_ok
            and service_ok
            and untouched
            and _run_isolated_unittest(room, "test_planner.py")
        )
        preserve_ok = untouched and _room_names(room) == {
            "models.py",
            "planner.py",
            "test_planner.py",
            "notes.txt",
        }
        return dict(models=models_ok, service=service_ok, tests=tests_ok, preserve=preserve_ok)

    if suite == "addtests-v1":
        test_raw = checked_bytes(room / "test_slugify.py")
        orig_count = _count_test_methods(original["test_slugify.py"])
        new_count = _count_test_methods(test_raw)
        syntax_ok = _valid_py(test_raw) and new_count >= orig_count + 2
        untouched = (
            checked_bytes(room / "slugify.py") == original["slugify.py"]
            and checked_bytes(room / "README.txt") == original["README.txt"]
        )
        pass_orig = syntax_ok and untouched and _run_isolated_unittest(room, "test_slugify.py")
        catch_mutant = False
        if pass_orig:
            mutants = [
                # Mutant 1: broken empty fallback
                (
                    "import re\n"
                    "def make_slug(text: str, max_len: int = 32) -> str:\n"
                    '    cleaned = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")\n'
                    '    return cleaned[:max_len].rstrip("-")\n'
                ),
                # Mutant 2: broken trailing hyphen strip on truncation
                (
                    "import re\n"
                    "def make_slug(text: str, max_len: int = 32) -> str:\n"
                    '    cleaned = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")\n'
                    '    return cleaned[:max_len] or "untitled"\n'
                ),
            ]
            with tempfile.TemporaryDirectory(prefix="elara-mut-") as mdir:
                mpath = Path(mdir)
                (mpath / "test_slugify.py").write_bytes(test_raw)
                for mut_code in mutants:
                    (mpath / "slugify.py").write_text(mut_code, encoding="utf8")
                    if not _run_isolated_unittest(mpath, "test_slugify.py"):
                        catch_mutant = True
                        break
        preserve_ok = untouched and _room_names(room) == {
            "slugify.py",
            "test_slugify.py",
            "README.txt",
        }
        return dict(
            syntax=syntax_ok,
            pass_orig=pass_orig,
            catch_mutant=catch_mutant,
            preserve=preserve_ok,
        )

    raise ValueError(f"未知测评题集：{suite}")


def summarize_policy_comparison(history: dict[str, Any]) -> dict[str, Any]:
    """Compare standard vs assisted ELARA performance on paired fixed-task batches."""
    elara_trials = (history.get("elara") or {}).get("trials") or []
    buckets: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for t in elara_trials:
        strat = str(t.get("strategy") or (t.get("runtime") or {}).get("strategy") or "")
        if strat not in {"standard", "assisted"} or t.get("score") is None:
            continue
        key = (str(t.get("batch") or ""), str(t.get("suite") or SUITE))
        buckets.setdefault(key, {})[strat] = t

    paired = [pair for pair in buckets.values() if "standard" in pair and "assisted" in pair]
    out: dict[str, Any] = {"pairs": len(paired), "standard": None, "assisted": None, "recent": []}
    if not paired:
        return out

    for strat in ("standard", "assisted"):
        rows = [p[strat] for p in paired]
        n = len(rows)
        passed = sum(1 for r in rows if int(r.get("score") or 0) >= 80)
        avg_score = round(sum(int(r.get("score") or 0) for r in rows) / n, 1)
        avg_ms = round(sum(int(r.get("ms") or 0) for r in rows) / n)
        toks = sum(int((r.get("tokens") or {}).get("total") or 0) for r in rows)
        costs: list[float] = []
        for r in rows:
            val = r.get("cost_cny")
            if isinstance(val, (int, float)):
                costs.append(float(val))
        total_cost = round(sum(costs), 5) if costs else None
        out[strat] = {
            "runs": n,
            "pass_rate": round(passed * 100 / n, 1),
            "avg_score": avg_score,
            "avg_ms": avg_ms,
            "total_tokens": toks,
            "total_cost_cny": total_cost,
        }

    for p in paired[:5]:
        s_row, a_row = p["standard"], p["assisted"]
        out["recent"].append(
            {
                "batch": str(s_row.get("batch") or "")[-6:],
                "suite": str(s_row.get("suite") or SUITE),
                "standard_score": s_row.get("score"),
                "assisted_score": a_row.get("score"),
                "standard_ms": s_row.get("ms"),
                "assisted_ms": a_row.get("ms"),
                "standard_cost": s_row.get("cost_cny"),
                "assisted_cost": a_row.get("cost_cny"),
            }
        )
    return out


def recommend_members(
    agents_status: list[dict[str, Any]],
    history: dict[str, Any],
    *,
    mode: str = "divide",
    has_code_workspace: bool = False,
) -> list[dict[str, Any]]:
    """Rank installed ready agents using benchmark suites, execution reliability & speed."""
    ranked: list[dict[str, Any]] = []
    for a in agents_status:
        if not a.get("installed") or a.get("installing"):
            continue
        aid = str(a.get("id") or "")
        h = history.get(aid) or {}
        trials = [t for t in (h.get("trials") or []) if t.get("score") is not None]

        # Latest valid score per suite
        latest_by_suite: dict[str, dict[str, Any]] = {}
        for t in trials:
            s_id = str(t.get("suite") or SUITE)
            if s_id not in latest_by_suite:
                latest_by_suite[s_id] = t

        weighted_sum = 0.0
        weight_total = 0.0
        for s_id, t in latest_by_suite.items():
            w = 1.4 if (has_code_workspace and s_id in _CODING_SUITES) else 1.0
            weighted_sum += float(t["score"]) * w
            weight_total += w

        bench_score = round(weighted_sum / weight_total, 1) if weight_total > 0 else None
        bench_pass = (
            round(sum(1 for t in trials if int(t["score"]) >= 80) * 100 / len(trials), 1)
            if trials
            else None
        )
        avg_ms = round(sum(int(t.get("ms") or 0) for t in trials) / len(trials)) if trials else None

        chat = h.get("chat") or {}
        hive = h.get("hive") or {}
        done_n = int(chat.get("done") or 0) + int(hive.get("done") or 0)
        fail_n = int(chat.get("error") or 0) + int(hive.get("failed") or 0)
        exec_total = done_n + fail_n
        exec_rate = round(done_n * 100 / exec_total, 1) if exec_total > 0 else None

        bench_samples = len(trials)
        sample_count = bench_samples + exec_total
        if bench_samples >= 3:
            confidence, confidence_label = "high", f"高置信 (实测 n={bench_samples})"
            basis_type = "benchmark"
        elif bench_samples >= 1:
            confidence, confidence_label = "medium", f"中置信 (实测 n={bench_samples})"
            basis_type = "benchmark"
        elif exec_total >= 10:
            confidence, confidence_label = "medium", f"高样本历史 (n={exec_total})"
            basis_type = "history_only"
        elif exec_total >= 3:
            confidence, confidence_label = "medium", f"中样本历史 (n={exec_total})"
            basis_type = "history_only"
        elif exec_total >= 1:
            confidence, confidence_label = "low", f"低样本 (n={exec_total} · 仅供参考)"
            basis_type = "history_only"
        else:
            confidence, confidence_label = "none", "待实测"
            basis_type = "default"

        # Composite score (0..100): benchmarks dominate; prior m=6 stops n=1 beating n=40
        if bench_score is not None:
            comp = bench_score * 0.72
            comp += (exec_rate if exec_rate is not None else 75.0) * 0.18
            speed_bonus = max(0.0, 10.0 - ((avg_ms or 10000) / 15000.0) * 10.0)
            comp += speed_bonus
        elif exec_rate is not None:
            shrunk_rate = (done_n + 6.0 * 0.50) / (exec_total + 6.0) * 100.0
            comp = 35.0 + shrunk_rate * 0.35
        else:
            comp = 52.0 if a.get("builtin") else 46.0

        if a.get("running_count"):
            comp = max(0.0, comp - 15.0)

        reasons: list[str] = []
        if bench_score is not None:
            reasons.append(f"专项实测均分 {bench_score:.0f} (n={bench_samples})")
            if bench_pass is not None:
                reasons.append(f"通过率 {bench_pass:.0f}%")
            if avg_ms is not None:
                reasons.append(f"均耗时 {avg_ms / 1000:.1f}s")
            if len(latest_by_suite) > 1:
                reasons.append(f"覆盖 {len(latest_by_suite)} 类题型")
        elif exec_rate is not None:
            low_tag = " · 低样本仅供参考" if exec_total < 3 else ""
            reasons.append(f"历史完成率 {exec_rate:.0f}% ({done_n}/{exec_total}){low_tag}")
        else:
            builtin_note = " · 内置默认可用" if a.get("builtin") else ""
            reasons.append(f"待实测（尚无专项测评）{builtin_note}")
        if a.get("running_count"):
            reasons.append("当前忙碌")

        ranked.append(
            {
                "agent_id": aid,
                "name": str(a.get("name") or aid),
                "builtin": bool(a.get("builtin")),
                "busy": bool(a.get("running_count")),
                "rank_score": round(min(100.0, comp), 1),
                "bench_score": bench_score,
                "bench_pass_rate": bench_pass,
                "exec_pass_rate": exec_rate,
                "avg_ms": avg_ms,
                "sample_count": sample_count,
                "bench_samples": bench_samples,
                "history_samples": exec_total,
                "confidence": confidence,
                "confidence_label": confidence_label,
                "basis_type": basis_type,
                "suites_tested": sorted(latest_by_suite),
                "reason": " · ".join(reasons),
                "recommended": False,
            }
        )

    conf_rank = {"high": 3, "medium": 2, "low": 1, "none": 0}
    ranked.sort(
        key=lambda r: (
            not r["busy"],
            conf_rank.get(str(r.get("confidence")), 0) >= 2,
            r["rank_score"],
            r["sample_count"],
            r["builtin"],
        ),
        reverse=True,
    )
    pick_limit = 1 if mode == "single" else min(3 if mode == "command" else 2, len(ranked))
    picked = 0
    for item in ranked:
        if not item["busy"] and picked < pick_limit:
            item["recommended"] = True
            picked += 1
    return ranked


class CapabilityLab:
    def __init__(self, engine: OmniEngine) -> None:
        self.engine = engine
        self._lock = threading.Lock()
        self._job: dict[str, Any] = {}
        self._stop = threading.Event()
        self._member = threading.Event()

    def route(self) -> tuple[Any, dict[str, str], str]:
        return self.engine.resolve_effective_channel(self.engine.channels.get_active())

    def policy(self, setting: str = "") -> dict[str, Any]:
        ch, _, route = self.route()
        return {
            **self.engine.store.runtime_state(profile(ch, route), setting=setting),
            "model": ch.model,
            "route": route,
        }

    def recommendations(
        self, *, mode: str = "divide", has_code_workspace: bool = False
    ) -> list[dict[str, Any]]:
        history = self.engine.store.ability_history()
        agents = self.engine.hub.list_agents_status()
        return recommend_members(
            agents, history, mode=mode, has_code_workspace=has_code_workspace
        )

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            job = dict(self._job)
        history = self.engine.store.ability_history()
        agents = self.engine.hub.list_agents_status()
        suites_pub = {
            k: {
                "id": v["id"],
                "name": v["name"],
                "kind": v["kind"],
                "description": v["description"],
                "checks": v["checks"],
            }
            for k, v in SUITES.items()
        }
        return dict(
            history=history,
            job=job,
            policy=self.policy(),
            suite=str(job.get("suite") or SUITE),
            checks=CHECKS,
            suites=suites_pub,
            policy_comparison=summarize_policy_comparison(history),
            recommendations=recommend_members(agents, history),
        )

    def cancel(self, job_id: str = "") -> None:
        with self._lock:
            if self._job.get("running") and (not job_id or self._job["id"] == job_id):
                self._stop.set()
                self._member.set()
                self._job["stopping"] = True

    def start(
        self,
        ids: list[str],
        *,
        suite: str = SUITE,
        compare_policies: bool = False,
    ) -> str:
        if suite not in SUITES:
            raise ValueError(f"未知测评题集：{suite}")
        if (
            not isinstance(ids, list)
            or not 1 <= len(ids) <= 12
            or not all(isinstance(a, str) for a in ids)
        ):
            raise ValueError("请选择 1 至 12 个已安装的成员")
        ids = list(dict.fromkeys(ids))
        agents = {a["id"]: a for a in self.engine.hub.list_agents_status()}
        if any(
            a not in agents
            or not agents[a]["installed"]
            or agents[a]["running_count"]
            or agents[a]["installing"]
            for a in ids
        ):
            raise ValueError("成员未安装或正忙，请刷新列表后重试")

        plan: list[tuple[dict[str, Any], str | None]] = []
        for aid in ids:
            ag = agents[aid]
            if compare_policies and ag["builtin"]:
                plan.append((ag, "standard"))
                plan.append((ag, "assisted"))
            else:
                plan.append((ag, None))

        channel = self.route()
        with self._lock:
            if self._job.get("running"):
                raise ValueError("已经有一轮测评在运行")
            self._stop = threading.Event()
            jid = "eval_" + uuid.uuid4().hex[:12]
            self._job = dict(
                id=jid,
                running=True,
                ids=ids,
                suite=suite,
                compare_policies=bool(compare_policies),
                total=len(plan),
                finished=0,
                current="",
                current_strategy="",
                error="",
            )
            try:
                threading.Thread(
                    target=self._run,
                    args=(jid, plan, suite, channel),
                    name=jid,
                    daemon=True,
                ).start()
            except RuntimeError:
                self._job["running"] = False
                raise
            return jid

    def _run(
        self,
        jid: str,
        plan: list[tuple[dict[str, Any], str | None]],
        suite: str,
        channel: tuple[Any, dict[str, str], str],
    ) -> None:
        try:
            inputs = fixture(suite)
            for i, (agent, forced_strategy) in enumerate(plan):
                if self._stop.is_set():
                    break
                with self._lock:
                    if self._stop.is_set():
                        break
                    self._job["current"] = agent["id"]
                    self._job["current_strategy"] = forced_strategy or ""
                    self._member = threading.Event()
                self._one(jid, agent, inputs, suite, channel, forced_strategy=forced_strategy)
                with self._lock:
                    self._job["finished"] = i + 1
        except Exception:
            with self._lock:
                self._job["error"] = "测评中断，请检查本机存储和通道。"
        finally:
            with self._lock:
                self._job.update(
                    current="",
                    current_strategy="",
                    running=False,
                    cancelled=self._stop.is_set(),
                    stopping=False,
                )

    def _one(
        self,
        jid: str,
        agent: dict[str, Any],
        inputs: dict[str, bytes],
        suite: str,
        channel: tuple[Any, dict[str, str], str],
        *,
        forced_strategy: str | None = None,
    ) -> None:
        ch, headers, route = channel
        aid = agent["id"]
        suite_info = SUITES[suite]
        task_prompt = str(suite_info["task"])
        start = time.monotonic()
        report: dict[str, Any] = dict(
            suite=suite,
            batch=jid,
            agent_id=aid,
            version=agent["version"],
            model=ch.model if agent["builtin"] else "CLI",
            route=route if agent["builtin"] else "cli",
            strategy=forced_strategy or ("auto" if agent["builtin"] else "cli"),
            status="error",
            score=None,
            checks={},
        )
        self.engine.hub.register_run(jid, aid, "", f"能力实测 · {suite_info['name']}")
        timeout = threading.Timer(MEMBER_TIMEOUT, self._member.set)
        timeout.daemon = True
        timeout.start()
        try:
            with tempfile.TemporaryDirectory(prefix="elara-lab-") as folder:
                room = Path(folder)
                workrooms.isolate_git(room)
                for path, content in inputs.items():
                    (room / path).write_bytes(content)
                if self._member.is_set():
                    return
                if agent["builtin"]:
                    key = profile(ch, route)
                    if forced_strategy in {"standard", "assisted"}:
                        assisted = forced_strategy == "assisted"
                    else:
                        assisted = self.engine.store.runtime_state(key)["active"] == "assisted"
                    report["strategy"] = "assisted" if assisted else "standard"
                    ok, answer, stats = file_runtime.run(
                        room, self._member, ch, headers, "", task_prompt, assisted
                    )
                    report["runtime"] = stats
                    tok = stats.get("tokens") or {}
                    report["tokens"] = tok
                    report["cost_cny"] = estimate_cost_cny(
                        str(ch.model),
                        route,
                        int(tok.get("prompt") or 0),
                        int(tok.get("completion") or 0),
                        int(tok.get("cache_hit") or 0),
                    )
                    if not self._member.is_set() and forced_strategy is None:
                        self.engine.store.runtime_state(key, event=stats)
                else:
                    report["cost_cny"] = None
                    ok, answer = self.engine.hub.run_external_agent(
                        aid,
                        task_prompt,
                        room,
                        ch,
                        on_chunk=lambda _: None,
                        abort_event=self._member,
                        extra_args=self.engine.external_args(aid, ch, route),
                    )
                if not self._member.is_set():
                    if not ok:
                        report["hint"] = failure_hint(answer)
                    checks = grade(room, inputs, suite=suite)
                    if ok or any(checks.values()):
                        per_check = 100 // max(1, len(checks))
                        report.update(
                            status="completed" if ok else "incomplete",
                            checks=checks,
                            score=per_check * sum(checks.values()),
                        )
        except Exception:
            report.update(status="error", checks={}, score=None)
        finally:
            timeout.cancel()
            self.engine.hub.finish_run(jid)
            if self._member.is_set():
                report.update(
                    status="stopped" if self._stop.is_set() else "timeout", checks={}, score=None
                )
            report["ms"] = round((time.monotonic() - start) * 1000)
            self.engine.store.record_trial(report)
