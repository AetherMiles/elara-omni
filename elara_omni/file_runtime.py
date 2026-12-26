"""Bounded file & test-verified editing tools for opted-in ELARA workrooms and evaluations."""

from __future__ import annotations

import ast
import dataclasses
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from elara_omni import workrooms
from elara_omni.providers import call_channel

MAX_TURNS = 10
MAX_BYTES = 256 * 1024
MAX_TEST_RUNS = 6
MAX_TEST_RETRIES = 2
TEST_TIMEOUT_S = 30.0
_SAFE_TEST_TARGET_RE = re.compile(r"^[A-Za-z0-9_./\\-]{1,160}$")
_SAFE_MODULE_RE = re.compile(r"^[A-Za-z0-9_.]{1,120}$")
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


def schema(
    name: str, description: str, *, required: list[str] | None = None, **fields: str
) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": {k: {"type": v} for k, v in fields.items()},
            "required": list(fields) if required is None else required,
            "additionalProperties": False,
        },
    }


TOOLS = [
    schema("list_dir", "列出工位内可用文件的相对路径。"),
    schema("search_text", "按字面搜索工位内文本，返回匹配的文件与行号。", query="string"),
    schema("read_file", "读取工位内 UTF-8 文件。改已有文件前先读取。", path="string"),
    schema(
        "edit_file",
        "对已读取文件做单处精确替换，写入后自动校验。",
        path="string",
        old_text="string",
        new_text="string",
    ),
    schema(
        "write_file", "创建 UTF-8 文件或覆盖已完整读取的文件。", path="string", content="string"
    ),
    schema(
        "run_tests",
        "在独立工位运行已有测试（auto/unittest/pytest/node_test/node_check）验证修改。",
        required=[],
        kind="string",
        target="string",
    ),
]


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify(path: Path, content: str) -> None:
    if path.suffix.lower() == ".json":
        json.loads(content)
    if path.suffix.lower() == ".py":
        ast.parse(content)


def detect_test_suite(root: Path, inventory: set[str]) -> tuple[str, str] | None:
    """Detect runnable test suite inside an isolated workroom without touching host repos."""
    py_tests = [
        rel
        for rel in sorted(inventory)
        if rel.endswith(".py")
        and (
            Path(rel).name.startswith("test_")
            or Path(rel).name.endswith("_test.py")
            or rel.startswith("tests/")
        )
    ]
    if py_tests:
        return ("unittest", "")
    js_tests = [
        rel
        for rel in sorted(inventory)
        if rel.endswith((".test.js", ".spec.js", ".test.mjs"))
    ]
    if js_tests and shutil.which("node"):
        return ("node_test", "")
    return None


def _summarize_test_output(ok: bool, output: str, exit_code: int) -> str:
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    for ln in reversed(lines):
        if any(tok in ln for tok in ("Ran ", "passed", "failed", "FAILED", "OK", "pass ", "fail ")):
            return ln[:160]
    return ("测试通过" if ok else f"测试失败 (exit={exit_code})")


def _sanitized_env() -> dict[str, str]:
    env = {k: os.environ[k] for k in _SAFE_ENV_KEYS if k in os.environ}
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


class RoomTools:
    def __init__(self, room: Path, stop: threading.Event, assisted: bool = False):
        self.root = room.resolve(strict=True)
        self.stop = stop
        self.assisted = assisted
        self.seen: dict[Path, str] = {}
        self.originals: dict[Path, bytes] = {}
        self.inventory = set(workrooms.manifest(self.root))
        self.written: dict[Path, str] = {}
        self.unresolved: set[str] = set()
        self.errors = 0
        self.recovered = 0
        self.assists = 0
        self.log: list[dict[str, Any]] = []
        self.baseline_test: dict[str, Any] | None = None
        self.last_test: dict[str, Any] | None = None
        self.test_runs: list[dict[str, Any]] = []
        self.test_retries = 0
        self.needs_retest = False
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.cache_hit_tokens = 0
        self.model_calls = 0

    @property
    def has_tests(self) -> bool:
        return detect_test_suite(self.root, self.inventory) is not None

    def path(self, relative: str) -> Path:
        parts = relative.replace("\\", "/").split("/")
        if (
            not relative
            or len(relative) > 250
            or any(
                not p
                or p.startswith(".")
                or ":" in p
                or p != p.strip(" .")
                or p.lower() in workrooms.SKIP
                or Path(p).is_reserved()
                for p in parts
            )
        ):
            raise ValueError("仅允许工位内普通相对路径")
        path = self.root.joinpath(*parts)
        if not path.resolve().is_relative_to(self.root) or path.is_symlink():
            raise ValueError("路径越界")
        if path.exists() and (
            not path.is_file()
            or path.stat().st_nlink != 1
            or path.relative_to(self.root).as_posix() not in self.inventory
        ):
            raise ValueError("文件不可用")
        if path.suffix.lower()[1:] not in workrooms.EXT - {"png", "jpg", "webp"}:
            raise ValueError("仅支持文本文件")
        return path

    def snapshot(self, path: Path) -> bytes:
        if not path.exists():
            raise ValueError("未找到文件")
        with path.open("rb") as f:
            data = f.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES or b"\x00" in data:
            raise ValueError("仅处理 256 KB 内的文本文件")
        return data

    def commit(self, path: Path, content: str, before: bytes | None) -> str:
        data = content.encode("utf8")
        if len(data) > MAX_BYTES or b"\x00" in data:
            raise ValueError("输出不是有效的小型文本")
        verify(path, content)
        if path not in self.originals:
            self.originals[path] = before if before is not None else b""
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
        try:
            tmp.write_bytes(data)
            if self.stop.is_set():
                raise ValueError("任务已停止")
            if before is None:
                os.link(tmp, path)
            else:
                if self.snapshot(path) != before:
                    raise ValueError("文件已变化，请重新读取")
                tmp.chmod(path.stat().st_mode)
                os.replace(tmp, path)
            self.inventory.add(path.relative_to(self.root).as_posix())
            if self.snapshot(path) != data:
                raise ValueError("写后回读不一致")
            self.seen[path] = self.written[path] = digest(data)
            if self.has_tests:
                self.needs_retest = True
        finally:
            tmp.unlink(missing_ok=True)
        return "写入并回读一致" + ("，语法有效" if path.suffix.lower() in (".json", ".py") else "")

    def _build_test_command(self, kind: str, target: str) -> tuple[str, list[str]]:
        chosen = (kind or "auto").strip().lower()
        clean_target = (target or "").strip()
        if chosen == "auto":
            detected = detect_test_suite(self.root, self.inventory)
            if detected is None:
                raise ValueError("工位内未检测到可自动运行的测试文件")
            chosen, default_target = detected
            if not clean_target:
                clean_target = default_target

        if chosen not in {"unittest", "pytest", "node_test", "node_check"}:
            raise ValueError("仅允许运行 auto/unittest/pytest/node_test/node_check")

        resolved_target = ""
        if clean_target:
            if not _SAFE_TEST_TARGET_RE.fullmatch(clean_target) or clean_target.startswith("-"):
                raise ValueError("测试目标路径或模块名不合法")
            if "/" in clean_target or "\\" in clean_target or clean_target.endswith((".py", ".js")):
                resolved_target = self.path(clean_target).relative_to(self.root).as_posix()
            elif chosen in {"unittest", "pytest"} and _SAFE_MODULE_RE.fullmatch(clean_target):
                resolved_target = clean_target
            else:
                raise ValueError("测试目标必须为工位内文件或合法模块名")

        if chosen == "unittest":
            if resolved_target:
                if resolved_target.endswith(".py"):
                    return chosen, [sys.executable, "-m", "unittest", "-v", resolved_target]
                return chosen, [sys.executable, "-m", "unittest", "-v", resolved_target]
            start_dir = "tests" if (self.root / "tests").is_dir() else "."
            return chosen, [sys.executable, "-m", "unittest", "discover", "-s", start_dir, "-v"]

        if chosen == "pytest":
            cmd = [sys.executable, "-m", "pytest", "-q"]
            if resolved_target:
                cmd.append(resolved_target)
            return chosen, cmd

        node_bin = shutil.which("node")
        if not node_bin:
            raise ValueError("本机未安装 Node.js，无法执行 JS 测试")
        if chosen == "node_check":
            if not resolved_target or not resolved_target.endswith(".js"):
                raise ValueError("node_check 需要指定工位内的 .js 文件")
            return chosen, [node_bin, "--check", resolved_target]
        cmd = [node_bin, "--test"]
        if resolved_target:
            cmd.append(resolved_target)
        return chosen, cmd

    def execute_tests(self, kind: str = "auto", target: str = "") -> dict[str, Any]:
        if self.stop.is_set():
            raise ValueError("任务已停止")
        if len(self.test_runs) >= MAX_TEST_RUNS:
            raise ValueError(f"已达单工位 {MAX_TEST_RUNS} 次测试运行上限")
        resolved_kind, argv = self._build_test_command(kind, target)
        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                argv,
                cwd=self.root,
                env=_sanitized_env(),
                capture_output=True,
                text=True,
                timeout=TEST_TIMEOUT_S,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            ok = proc.returncode == 0
            exit_code = int(proc.returncode)
        except subprocess.TimeoutExpired as exc:
            raw_out = exc.stdout or ""
            tail_txt = (
                raw_out.decode("utf-8", errors="replace")
                if isinstance(raw_out, bytes)
                else str(raw_out)
            )
            combined = f"测试超时（>{int(TEST_TIMEOUT_S)}s）：{tail_txt}"
            ok = False
            exit_code = -1
        duration_ms = int((time.monotonic() - t0) * 1000)
        rec = {
            "kind": resolved_kind,
            "command": " ".join(argv[1:] if argv and argv[0] == sys.executable else argv),
            "ok": ok,
            "exit_code": exit_code,
            "duration_ms": duration_ms,
            "summary": _summarize_test_output(ok, combined, exit_code),
            "output_tail": combined[-2400:],
        }
        self.test_runs.append(rec)
        self.last_test = rec
        self.needs_retest = False
        return rec

    def unified_diff(self, max_chars: int = 8000) -> str:
        chunks: list[str] = []
        total = 0
        for p in sorted(self.written):
            rel = p.relative_to(self.root).as_posix()
            before_txt = self.originals.get(p, b"").decode("utf8", errors="replace")
            try:
                after_txt = self.snapshot(p).decode("utf8", errors="replace")
            except (OSError, ValueError):
                continue
            lines = list(
                difflib.unified_diff(
                    before_txt.splitlines(keepends=True),
                    after_txt.splitlines(keepends=True),
                    fromfile=f"a/{rel}",
                    tofile=f"b/{rel}",
                    n=2,
                )
            )
            if not lines:
                continue
            block = "".join(lines)
            if total + len(block) > max_chars:
                remain = max(0, max_chars - total)
                if remain > 64:
                    chunks.append(block[:remain] + "\n... (diff truncated)")
                break
            chunks.append(block)
            total += len(block)
        return "".join(chunks).strip()

    def action(self, name: str, args: dict[str, Any]) -> str:
        if self.stop.is_set():
            raise ValueError("任务已停止")
        if name == "list_dir":
            return "\n".join(sorted(self.inventory))[:6000] or "目录为空"
        if name == "search_text":
            query = args["query"]
            if not query:
                raise ValueError("检索词不能为空")
            matches = []
            for rel in sorted(self.inventory):
                if self.stop.is_set():
                    break
                try:
                    lines = self.snapshot(self.path(rel)).decode("utf8").splitlines()
                except (OSError, ValueError):
                    continue
                for n, line in enumerate(lines, 1):
                    if query in line:
                        matches.append(f"{rel}:{n} {line[:180]}")
                        if len(matches) >= 25:
                            return "\n".join(matches)
            return "\n".join(matches) or "无匹配"
        if name == "run_tests":
            rec = self.execute_tests(str(args.get("kind") or "auto"), str(args.get("target") or ""))
            status_lbl = "通过" if rec["ok"] else f"失败 (exit={rec['exit_code']})"
            body = f"测试{status_lbl} · {rec['summary']} ({rec['duration_ms']}ms)"
            if rec["output_tail"]:
                body += "\n" + rec["output_tail"]
            return body
        if name not in {"read_file", "edit_file", "write_file"}:
            raise ValueError("工具未授权")
        path = self.path(args["path"])
        data = self.snapshot(path) if path.exists() else None
        if name == "read_file":
            if data is None:
                raise ValueError("文件不存在")
            body = data.decode("utf8")
            if len(body) > 18000:
                raise ValueError("文件较长，请改用 search_text 定位；不能覆盖未完整读取的文件")
            if path not in self.originals:
                self.originals[path] = data
            self.seen[path] = digest(data)
            return body
        if data is not None and self.seen.get(path) != digest(data):
            raise ValueError("文件未读或已变化，请重新读取")
        if name == "edit_file":
            old = args["old_text"]
            raw = data.decode("utf8") if data is not None else ""
            if not old or raw.count(old) != 1:
                raise ValueError("原文必须唯一匹配")
            return self.commit(path, raw.replace(old, args["new_text"], 1), data)
        return self.commit(path, args["content"], data)

    def invoke(self, name: str, args: dict[str, Any]) -> tuple[bool, str]:
        rel = args.get("path", "") if isinstance(args, dict) else ""
        rel = rel if isinstance(rel, str) else ""
        key = name + ":" + rel
        try:
            if not isinstance(args, dict) or not all(isinstance(v, str) for v in args.values()):
                raise ValueError("工具参数必须为文本")
            text = self.action(name, args)
            cleared = {key}
            if name in ("write_file", "edit_file"):
                cleared.update({"write_file:" + rel, "edit_file:" + rel})
            if self.unresolved.intersection(cleared):
                self.unresolved.difference_update(cleared)
                self.recovered += 1
            ok = True
        except (ValueError, KeyError, OSError, SyntaxError, RecursionError) as exc:
            ok = False
            self.errors += 1
            self.unresolved.add(key)
            text = "操作失败：" + (
                str(exc)[:180] if isinstance(exc, (SyntaxError, ValueError)) else type(exc).__name__
            )
            if self.assisted and rel and name in ("write_file", "edit_file", "read_file"):
                # Reuse the same permission boundary, without a new model request.
                try:
                    path = self.path(rel)
                    if path.exists() and path.stat().st_size <= 4096:
                        text += "\n自动复读当前版本：\n" + self.action("read_file", {"path": rel})
                        self.assists += 1
                    elif not path.exists():
                        text += "\n目录候选：\n" + self.action("list_dir", {})[:800]
                        self.assists += 1
                except (OSError, ValueError):
                    pass
        self.log.append({"tool": name[:48], "ok": ok})
        return ok, text

    def report(self) -> dict[str, Any]:
        rep: dict[str, Any] = {
            "strategy": "assisted" if self.assisted else "standard",
            "errors": self.errors,
            "recovered": self.recovered,
            "assists": self.assists,
            "verified": len(self.written),
            "steps": list(self.log),
            "unresolved": sorted(self.unresolved),
            "tokens": {
                "prompt": self.prompt_tokens,
                "completion": self.completion_tokens,
                "cache_hit": self.cache_hit_tokens,
                "total": self.prompt_tokens + self.completion_tokens,
                "calls": self.model_calls,
            },
        }
        diff_txt = self.unified_diff()
        if diff_txt:
            rep["diff"] = diff_txt
        if self.baseline_test or self.last_test or self.test_runs:
            rep["tests"] = {
                "baseline": (
                    {
                        "ok": self.baseline_test["ok"],
                        "summary": self.baseline_test["summary"],
                        "command": self.baseline_test["command"],
                    }
                    if self.baseline_test
                    else None
                ),
                "final": (
                    {
                        "ok": self.last_test["ok"],
                        "summary": self.last_test["summary"],
                        "command": self.last_test["command"],
                        "output_tail": self.last_test["output_tail"][-1200:],
                    }
                    if self.last_test
                    else None
                ),
                "runs": len(self.test_runs),
                "retries": self.test_retries,
            }
        return rep


def run(
    room: Path,
    stop: threading.Event,
    ch: Any,
    headers: dict[str, str],
    system: str,
    task: str,
    assisted: bool,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[bool, str, dict[str, Any]]:
    tools = RoomTools(room, stop, assisted)
    initial_task = task
    if tools.has_tests:
        try:
            base = tools.execute_tests("auto")
            tools.baseline_test = base
            tools.log.append({"tool": "run_tests:baseline", "ok": base["ok"]})
            base_lbl = "通过" if base["ok"] else f"失败 (exit={base['exit_code']})"
            initial_task = (
                f"{task}\n\n[工位测试基线 · {base_lbl} · {base['command']}]\n"
                f"{base['summary']}\n"
                + (base["output_tail"][-800:] if not base["ok"] else "")
                + "\n修改代码后请调用 run_tests 验证通过再结束。"
            )
            if progress:
                progress(tools.report())
        except ValueError:
            pass

    history: list[dict[str, Any]] = [{"role": "user", "content": initial_task}]
    failed: dict[str, int] = {}
    for turn_idx in range(MAX_TURNS):
        if stop.is_set():
            return False, "已停止", tools.report()
        response = call_channel(ch, system, history, TOOLS, extra_headers=headers)
        tools.model_calls += 1
        tools.prompt_tokens += int(getattr(response, "prompt_tokens", 0) or 0)
        tools.completion_tokens += int(getattr(response, "completion_tokens", 0) or 0)
        tools.cache_hit_tokens += int(getattr(response, "cache_hit_tokens", 0) or 0)
        if stop.is_set():
            return False, "已停止", tools.report()
        if response.error:
            return False, "模型调用失败，请核对通道和额度", tools.report()
        if not response.tool_calls:
            if any(digest(tools.snapshot(p)) != h for p, h in tools.written.items()):
                return False, "最终文件与回读结果不符", tools.report()
            if any(k.startswith(("edit_file:", "write_file:")) for k in tools.unresolved):
                return False, "仍有未完成的文件修改", tools.report()

            if tools.written and tools.has_tests:
                if tools.needs_retest or tools.last_test is None:
                    try:
                        rec = tools.execute_tests("auto")
                        tools.log.append({"tool": "run_tests:verify", "ok": rec["ok"]})
                    except ValueError as exc:
                        tools.unresolved.add("tests:unavailable")
                        return False, f"自动验证测试受阻：{exc}", tools.report()
                if tools.last_test and not tools.last_test["ok"]:
                    if tools.test_retries < MAX_TEST_RETRIES and turn_idx + 1 < MAX_TURNS:
                        tools.test_retries += 1
                        history.append({"role": "assistant", "content": response.text})
                        retry_hdr = (
                            f"自动测试验证未通过（第 {tools.test_retries}/"
                            f"{MAX_TEST_RETRIES} 次重试）。"
                        )
                        history.append(
                            {
                                "role": "user",
                                "content": (
                                    f"{retry_hdr}命令：{tools.last_test['command']}\n"
                                    f"失败输出：\n{tools.last_test['output_tail'][-1600:]}\n"
                                    "请根据错误修复工位代码并重新运行 run_tests 验证。"
                                ),
                            }
                        )
                        if progress:
                            progress(tools.report())
                        continue
                    tools.unresolved.add("tests:failed")
                    rep = tools.report()
                    fail_msg = (
                        (response.text.strip() + "\n\n" if response.text.strip() else "")
                        + f"【测试验证未通过】已重试 {tools.test_retries} 次仍失败："
                        f"{tools.last_test['summary']}\n"
                        f"未解决问题：{tools.last_test['output_tail'][-900:]}"
                    )
                    return False, fail_msg, rep
            return bool(response.text.strip()), response.text, tools.report()

        history.append(
            {
                "role": "assistant",
                "content": response.text,
                "tool_calls": [dataclasses.asdict(c) for c in response.tool_calls],
            }
        )
        for tc in response.tool_calls:
            if stop.is_set():
                return False, "已停止", tools.report()
            if len(tools.log) >= 24:
                return False, "已到 24 次工具调用上限", tools.report()
            ok, out = tools.invoke(tc.name, tc.arguments)
            if not ok:
                key = json.dumps([tc.name, tc.arguments], sort_keys=True)
                failed[key] = failed.get(key, 0) + 1
                if failed[key] >= 3:
                    return False, "相同工具操作累计失败，已熔断", tools.report()
            history.append({"role": "tool", "tool_call_id": tc.id, "content": out})
        if progress:
            progress(tools.report())
    return False, f"已到 {MAX_TURNS} 轮上限，结果未确认", tools.report()
