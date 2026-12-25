"""General-Purpose Omni ToolRegistry + Hot-Plug Python Plugins + Native MCP Stdio Client."""

from __future__ import annotations

import difflib
import hashlib
import html as html_lib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from elara_omni.config import MCP_CONFIG_FILE, PLUGINS_DIR, USER_PLUGINS_DIR
from elara_omni.desktop_cua import (
    UiElem,
    capture_screen_frame,
    focus_window,
    list_windows,
    open_app_or_url,
    run_gui_action,
)
from elara_omni.providers import build_opener

_HARD_BLOCKED_SHELL = (
    "format ",
    "diskpart",
    "rm -rf /",
    "rm -fr /",
    "mkfs.",
    "dd if=",
    "chmod -r 777 /",
    ":(){ :|:& };:",
    "del /f /s /q c:\\",
    "rmdir /s /q c:\\",
    "reg delete",
    "shutdown",
    "reboot",
    "bcdedit",
    "clear-disk",
)

_SAFE_SHELL_PREFIXES = (
    "get-",
    "dir",
    "ls",
    "pwd",
    "echo ",
    "whoami",
    "hostname",
    "uname",
    "uptime",
    "df ",
    "free",
    "which ",
    "systeminfo",
    "nvidia-smi",
    "tasklist",
    "where",
    "test-path",
    "select-string",
    "git status",
    "git log",
    "git diff",
    "git branch",
    "python --version",
    "uv --version",
    "node --version",
    "npm --version",
    "ollama list",
    "ollama ps",
    "ipconfig",
    "netstat",
    "winget search",
    "winget show",
    "winget list",
    "winget --version",
)

_MUTATING_SHELL_TOKENS = (
    ">",
    ">>",
    "remove-item",
    "rm ",
    "del ",
    "move-item",
    "mv ",
    "set-content",
    "out-file",
    "stop-process",
    "taskkill",
    "git push",
    "git reset",
    "git clean",
    "pip install",
    "npm install",
    "winget install",
    "winget upgrade",
    "winget uninstall",
)


@dataclass
class ToolOutcome:
    ok: bool
    text: str
    images: list[str] = field(default_factory=list)
    artifact_path: str = ""


@dataclass
class ToolContext:
    cwd: Path
    abort_event: threading.Event
    state: dict[str, Any] = field(default_factory=dict)
    allow_computer_control: bool = True
    allow_web_search: bool = True
    seen_files: dict[Path, str] = field(default_factory=dict)
    read_windows: dict[Path, tuple[int, int]] = field(default_factory=dict)
    assisted: bool = False
    auto_reads: int = 0


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    risk: str  # "safe" | "confirm"
    handler: Callable[[dict[str, Any], ToolContext], tuple[bool, str] | ToolOutcome]


def classify_shell_risk(cmd: str) -> tuple[str, str]:
    low = cmd.strip().lower()
    for bad in _HARD_BLOCKED_SHELL:
        if bad in low:
            return "blocked", f"安全护栏拦截高危命令：{bad}"
    for mut in _MUTATING_SHELL_TOKENS:
        if mut in low:
            return "confirm", f"命令含变更操作（{mut.strip()}）"
    first = re.split(r"[|;&]", low, maxsplit=1)[0].strip()
    if any(first.startswith(p) for p in _SAFE_SHELL_PREFIXES):
        return "safe", "只读查询命令"
    shell_label = "PowerShell" if sys.platform == "win32" else "Shell"
    return "confirm", f"执行 {shell_label} 命令"


def run_platform_shell(
    cmd: str,
    cwd: Path,
    *,
    timeout_s: int = 25,
) -> subprocess.CompletedProcess[str]:
    """Run a shell command cross-platform (PowerShell on Windows, bash/sh on POSIX)."""
    if sys.platform == "win32":
        argv = [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            f"[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); {cmd}",
        ]
    else:
        bash_bin = shutil.which("bash") or "/bin/sh"
        argv = [bash_bin, "-lc" if bash_bin.endswith("bash") else "-c", cmd]
    return subprocess.run(
        argv,
        cwd=str(cwd if cwd.exists() else Path.home()),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _resolve(raw: str, cwd: Path) -> Path:
    p = Path(raw.strip().strip('"').strip("'")).expanduser()
    return p if p.is_absolute() else (cwd / p)


def _strip_html(raw: str) -> str:
    txt = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", raw)
    txt = re.sub(r"(?s)<[^>]+>", " ", txt)
    return re.sub(r"\s+", " ", html_lib.unescape(txt)).strip()


def _clip(text: str, limit: int = 3400) -> str:
    if len(text) <= limit:
        return text
    h = limit // 2
    return f"{text[:h]}\n…（截断 {len(text) - limit} 字）…\n{text[-h:]}"


# ───────────────────────── Core Omni Tools ─────────────────────────


def _tool_run_shell(args: dict[str, Any], ctx: ToolContext) -> tuple[bool, str]:
    cmd = str(args.get("command") or "").strip()
    if not cmd:
        return False, "command 不能为空。"
    rk, rsn = classify_shell_risk(cmd)
    if rk == "blocked":
        return False, rsn
    cwd = _resolve(str(args.get("cwd") or ""), ctx.cwd) if args.get("cwd") else ctx.cwd
    if not cwd.exists():
        cwd = ctx.cwd
    def_t = 180 if ("winget install" in cmd.lower() or "npm install" in cmd.lower()) else 25
    timeout_s = max(2, min(240, int(args.get("timeout_s") or def_t)))
    try:
        proc = run_platform_shell(cmd, cwd, timeout_s=timeout_s)
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        parts = [f"exit_code={proc.returncode}"]
        if out:
            parts.append(f"STDOUT:\n{_clip(out)}")
        if err:
            parts.append(f"STDERR:\n{_clip(err, 1200)}")
        return proc.returncode == 0, "\n".join(parts)
    except subprocess.TimeoutExpired:
        return False, f"命令执行超时（>{timeout_s}s）"
    except Exception as exc:  # noqa: BLE001
        return False, f"执行失败：{exc}"


def _tool_web_search(args: dict[str, Any], ctx: ToolContext) -> tuple[bool, str]:
    if not ctx.allow_web_search:
        return False, "设置中已关闭联网搜索。"
    query = str(args.get("query") or "").strip()
    if not query:
        return False, "query 不能为空。"
    max_res = max(2, min(8, int(args.get("max_results") or 5)))
    encoded = urllib.parse.quote_plus(query)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    hits: list[tuple[str, str, str]] = []
    try:
        url = f"https://www.bing.com/search?q={encoded}&count={max_res + 2}"
        with build_opener(url).open(urllib.request.Request(url, headers=headers), timeout=8.0) as r:
            page = r.read().decode("utf-8", "ignore")
        for blk in re.findall(r'(?is)<li class="b_algo"[^>]*>(.*?)</li>', page):
            ml = re.search(r'(?is)<h2[^>]*>.*?<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', blk)
            if not ml:
                continue
            href = html_lib.unescape(ml.group(1))
            title = _strip_html(ml.group(2))
            ms = re.search(r"(?is)<p[^>]*>(.*?)</p>", blk)
            snip = _strip_html(ms.group(1)) if ms else ""
            if title and href.startswith("http"):
                hits.append((title[:90], href, snip[:180]))
            if len(hits) >= max_res:
                break
    except Exception:  # noqa: BLE001
        pass
    if not hits:
        try:
            url = f"https://html.duckduckgo.com/html/?q={encoded}"
            with build_opener(url).open(
                urllib.request.Request(url, headers=headers), timeout=8.0
            ) as r:
                page = r.read().decode("utf-8", "ignore")
            for m in re.finditer(
                r'(?is)<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', page
            ):
                hits.append((_strip_html(m.group(2))[:90], html_lib.unescape(m.group(1)), ""))
                if len(hits) >= max_res:
                    break
        except Exception as exc:  # noqa: BLE001
            return False, f"联网搜索失败：{exc}"
    if not hits:
        return False, f"未检索到与「{query}」相关的结果。"
    lines = [f"联网搜索「{query}」（{len(hits)} 条）："]
    for i, (t, u, s) in enumerate(hits, 1):
        lines.append(f"{i}. {t}\n   URL: {u}" + (f"\n   摘要: {s}" if s else ""))
    return True, "\n".join(lines)


def _tool_fetch_url(args: dict[str, Any], ctx: ToolContext) -> tuple[bool, str]:
    if not ctx.allow_web_search:
        return False, "设置中已关闭联网搜索。"
    url = str(args.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        return False, "仅支持 http/https 链接。"
    limit = max(400, min(6000, int(args.get("max_chars") or 3000)))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 Chrome/131.0"})
        with build_opener(url).open(req, timeout=10.0) as r:
            raw = r.read(250_000).decode("utf-8", "ignore")
        return True, f"网页正文（{url}）：\n{_strip_html(raw)[:limit]}"
    except Exception as exc:  # noqa: BLE001
        return False, f"抓取失败：{exc}"


def _tool_read_file(args: dict[str, Any], ctx: ToolContext) -> tuple[bool, str]:
    p = _resolve(str(args.get("path") or ""), ctx.cwd)
    if not p.exists() or not p.is_file():
        return False, f"文件不存在：{p}"
    data = p.read_bytes()
    ctx.seen_files[p.resolve()] = hashlib.sha256(data).hexdigest()
    lines = data.decode("utf8", errors="replace").splitlines()
    s = max(1, int(args.get("start_line") or 1))
    e = min(len(lines), int(args.get("end_line") or (s + 139)))
    ctx.read_windows[p.resolve()] = (s, e)
    body = "\n".join(f"{i}: {lines[i - 1]}" for i in range(s, e + 1))
    return True, f"文件 {p}（共 {len(lines)} 行，{s}-{e}）：\n{_clip(body)}"


def _file_conflict(p: Path, ctx: ToolContext, reason: str) -> ToolOutcome:
    # Never expand the path scope of a regular chat's previous read.
    if (
        ctx.assisted
        and p.resolve() in ctx.read_windows
        and p.is_file()
        and p.stat().st_size <= 4096
        and not ctx.abort_event.is_set()
    ):
        start, end = ctx.read_windows[p.resolve()]
        ok, result = _tool_read_file({"path": str(p), "start_line": start, "end_line": end}, ctx)
        if ok:
            ctx.auto_reads += 1
            reason += "\n重新读取的文件片段：\n" + result
    return ToolOutcome(False, reason)


def _checked_write(
    p: Path, ctx: ToolContext, before: bytes | None, after: bytes, success: str
) -> ToolOutcome:
    key = p.resolve()
    if key in ctx.seen_files and (
        before is None or hashlib.sha256(before).hexdigest() != ctx.seen_files[key]
    ):
        return _file_conflict(p, ctx, "上次读取后文件已变化，本次没有写入。")
    if ctx.abort_event.is_set():
        return ToolOutcome(False, "已停止")
    if before is None:
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("xb") as stream:
            stream.write(after)
    else:
        with p.open("r+b") as stream:
            if stream.read() != before:
                return _file_conflict(p, ctx, "提交前文件变化，请重新读取")
            if after.startswith(before):
                stream.write(after[len(before) :])
            else:
                stream.seek(0)
                stream.write(after)
            stream.truncate()
    if p.read_bytes() != after:
        return ToolOutcome(False, "写后回读不一致，请核对文件")
    ctx.seen_files[key] = hashlib.sha256(after).hexdigest()
    return ToolOutcome(True, success + "（回读一致）", artifact_path=str(p))


def _tool_write_file(args: dict[str, Any], ctx: ToolContext) -> ToolOutcome:
    p = _resolve(str(args.get("path") or ""), ctx.cwd)
    content = str(args.get("content") or "")
    before = p.read_bytes() if p.exists() else None
    append = bool(args.get("append")) and before is not None
    prefix = (before or b"") if append else b""
    data = content.replace("\r\n", "\n").replace("\n", os.linesep).encode("utf8")
    return _checked_write(
        p, ctx, before, prefix + data, f"已{'追加' if append else '写入'} {len(content)} 字到 {p}"
    )


def _tool_edit_file(args: dict[str, Any], ctx: ToolContext) -> ToolOutcome:
    p = _resolve(str(args.get("path") or ""), ctx.cwd)
    old_t = str(args.get("old_text") or "")
    new_t = str(args.get("new_text") or "")
    if not p.exists() or not old_t:
        return ToolOutcome(False, f"文件不存在或 old_text 为空：{p}")
    before = p.read_bytes()
    try:
        raw = before.decode("utf8")
    except UnicodeError:
        return ToolOutcome(False, "文件不是 UTF-8，请先确认编码")
    newline = "\r\n" if "\r\n" in raw else "\n"
    old_t = old_t.replace("\r\n", "\n").replace("\n", newline)
    new_t = new_t.replace("\r\n", "\n").replace("\n", newline)
    cnt = raw.count(old_t)
    if cnt == 0:
        return _file_conflict(p, ctx, f"未在 {p} 中找到精确匹配的 old_text。")
    if cnt > 1 and not args.get("replace_all"):
        return ToolOutcome(False, f"匹配到 {cnt} 处，请增加上下文或传 replace_all=true。")
    updated = raw.replace(old_t, new_t) if args.get("replace_all") else raw.replace(old_t, new_t, 1)
    diff = "\n".join(
        list(
            difflib.unified_diff(
                raw.splitlines(),
                updated.splitlines(),
                fromfile=f"a/{p.name}",
                tofile=f"b/{p.name}",
                n=2,
                lineterm="",
            )
        )[:28]
    )
    return _checked_write(p, ctx, before, updated.encode("utf8"), f"已修改 {p}：\n{diff}")


def _tool_list_dir(args: dict[str, Any], ctx: ToolContext) -> tuple[bool, str]:
    p = _resolve(str(args.get("path") or "."), ctx.cwd)
    pat = str(args.get("pattern") or "*").strip() or "*"
    if not p.exists() or not p.is_dir():
        return False, f"目录不存在：{p}"
    rows = [
        f"{c.name} ({'[DIR]' if c.is_dir() else f'{c.stat().st_size:,} B'})"
        for c in sorted(p.glob(pat))[:80]
    ]
    return True, f"目录 {p}（{len(rows)} 项）：\n" + "\n".join(rows)


def _tool_open_app(args: dict[str, Any], ctx: ToolContext) -> tuple[bool, str]:
    if not ctx.allow_computer_control:
        return False, "设置中已关闭电脑操控能力。"
    return open_app_or_url(
        str(args.get("target") or ""), url_arg=str(args.get("url") or ""), cwd=ctx.cwd
    )


def _tool_list_windows(args: dict[str, Any], ctx: ToolContext) -> tuple[bool, str]:
    del args, ctx
    wins = list_windows(20)
    lines = [
        f"{i}. {w['title']}{' [前台]' if w['foreground'] else ''} ({w['w']}x{w['h']})"
        for i, w in enumerate(wins, 1)
    ]
    return True, "当前可见窗口：\n" + ("\n".join(lines) or "无")


def _tool_focus_window(args: dict[str, Any], ctx: ToolContext) -> tuple[bool, str]:
    if not ctx.allow_computer_control:
        return False, "设置中已关闭电脑操控能力。"
    return focus_window(str(args.get("title_query") or ""))


def _tool_capture_screen(args: dict[str, Any], ctx: ToolContext) -> ToolOutcome:
    del args
    if not ctx.allow_computer_control:
        return ToolOutcome(False, "设置中已关闭电脑操控能力。")
    frame = capture_screen_frame()
    ctx.state["last_elements"] = frame.elements
    lines = [
        f"屏幕 {frame.screen_w}x{frame.screen_h} ({frame.elapsed_ms}ms) 前台：{frame.window_title}",
        f"可见窗口：{', '.join(frame.open_windows[:8]) or '无'}",
        f"可交互控件（{len(frame.elements)} 个）：",
    ]
    for el in frame.elements[:36]:
        lines.append(f"  [{el.index}] {el.control_type} '{el.name}' @ ({el.x},{el.y})")
    return ToolOutcome(True, "\n".join(lines), images=[frame.jpeg_b64] if frame.jpeg_b64 else [])


def _tool_gui_action(args: dict[str, Any], ctx: ToolContext) -> ToolOutcome:
    if not ctx.allow_computer_control:
        return ToolOutcome(False, "设置中已关闭电脑操控能力。")
    els: list[UiElem] = list(ctx.state.get("last_elements") or [])
    ok, msg = run_gui_action(args, last_elements=els, abort_event=ctx.abort_event)
    imgs: list[str] = []
    if ok and args.get("verify_after"):
        frame = capture_screen_frame()
        ctx.state["last_elements"] = frame.elements
        if frame.jpeg_b64:
            imgs.append(frame.jpeg_b64)
            msg += f"\n[已截屏复核：{frame.window_title}]"
    return ToolOutcome(ok, msg, images=imgs)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self.loaded_plugins: list[str] = []

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def remove_prefix(self, prefix: str) -> None:
        for k in [n for n in self._tools if n.startswith(prefix)]:
            del self._tools[k]

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def list_specs(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def schemas(self) -> list[dict[str, Any]]:
        return [
            {"name": t.name, "description": t.description, "parameters": t.parameters}
            for t in self._tools.values()
        ]

    def load_plugins(self) -> list[str]:
        loaded: list[str] = []
        for folder in (PLUGINS_DIR, USER_PLUGINS_DIR):
            if not folder.exists():
                continue
            for pyf in sorted(folder.glob("*.py")):
                if pyf.name.startswith("_"):
                    continue
                try:
                    sp = importlib.util.spec_from_file_location(f"omni_plug_{pyf.stem}", pyf)
                    if sp and sp.loader:
                        mod = importlib.util.module_from_spec(sp)
                        sp.loader.exec_module(mod)
                        fn = getattr(mod, "register_tools", None)
                        if callable(fn):
                            fn(self)
                            loaded.append(pyf.stem)
                except Exception:  # noqa: BLE001
                    continue
        self.loaded_plugins = loaded
        return loaded


def build_omni_registry() -> ToolRegistry:
    reg = ToolRegistry()
    shell_desc = (
        "执行 Windows PowerShell 命令（查系统/软件/winget 安装与升级/开发测试/脚本运行）。"
        if sys.platform == "win32"
        else "执行本机 Bash / Shell 命令（查系统、git/开发测试、脚本运行；严禁破坏性命令）。"
    )
    reg.register(
        ToolSpec(
            "run_shell",
            shell_desc,
            {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "cwd": {"type": "string"},
                    "timeout_s": {"type": "integer"},
                },
                "required": ["command"],
            },
            "confirm",
            _tool_run_shell,
        )
    )
    reg.register(
        ToolSpec(
            "web_search",
            "联网实时搜索信息（查新闻、百科、官方下载源、最新版本号、文档、问题解决方案）。",
            {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "max_results": {"type": "integer"},
                },
                "required": ["query"],
            },
            "safe",
            _tool_web_search,
        )
    )
    reg.register(
        ToolSpec(
            "fetch_url",
            "读取指定网页的正文文本内容。",
            {
                "type": "object",
                "properties": {"url": {"type": "string"}, "max_chars": {"type": "integer"}},
                "required": ["url"],
            },
            "safe",
            _tool_fetch_url,
        )
    )
    reg.register(
        ToolSpec(
            "open_app_or_url",
            "智能启动任意已安装 Windows 软件（Edge/Chrome/微信/ToDesk/VSCode 等）、网址或目录。",
            {
                "type": "object",
                "properties": {"target": {"type": "string"}, "url": {"type": "string"}},
                "required": ["target"],
            },
            "safe",
            _tool_open_app,
        )
    )
    reg.register(
        ToolSpec(
            "read_file",
            "读取本机文本文件指定行范围。",
            {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "start_line": {"type": "integer"},
                    "end_line": {"type": "integer"},
                },
                "required": ["path"],
            },
            "safe",
            _tool_read_file,
        )
    )
    reg.register(
        ToolSpec(
            "edit_file",
            "精准局部替换文件内容并返回 unified diff。",
            {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                    "replace_all": {"type": "boolean"},
                },
                "required": ["path", "old_text", "new_text"],
            },
            "confirm",
            _tool_edit_file,
        )
    )
    reg.register(
        ToolSpec(
            "write_file",
            "创建、覆盖或追加本地文件。",
            {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                    "append": {"type": "boolean"},
                },
                "required": ["path", "content"],
            },
            "confirm",
            _tool_write_file,
        )
    )
    reg.register(
        ToolSpec(
            "list_dir",
            "列出目录内容。",
            {
                "type": "object",
                "properties": {"path": {"type": "string"}, "pattern": {"type": "string"}},
                "required": [],
            },
            "safe",
            _tool_list_dir,
        )
    )
    reg.register(
        ToolSpec(
            "list_windows",
            "列出当前 Windows 可见窗口标题与尺寸。",
            {"type": "object", "properties": {}, "required": []},
            "safe",
            _tool_list_windows,
        )
    )
    reg.register(
        ToolSpec(
            "focus_window",
            "按标题将指定软件窗口切到前台。",
            {
                "type": "object",
                "properties": {"title_query": {"type": "string"}},
                "required": ["title_query"],
            },
            "safe",
            _tool_focus_window,
        )
    )
    reg.register(
        ToolSpec(
            "capture_screen",
            "截取当前桌面高清画面并提取前台可交互控件坐标（视觉 CUA）。",
            {"type": "object", "properties": {}, "required": []},
            "safe",
            _tool_capture_screen,
        )
    )
    reg.register(
        ToolSpec(
            "gui_action",
            "执行键鼠桌面操控（click/double_click/right_click/mouse_move/drag/type_text/hotkey/scroll/wait）。",
            {
                "type": "object",
                "properties": {
                    "action": {"type": "string"},
                    "reason": {"type": "string"},
                    "element_index": {"type": "integer"},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "x2": {"type": "integer"},
                    "y2": {"type": "integer"},
                    "text": {"type": "string"},
                    "keys": {"type": "string"},
                    "delta": {"type": "integer"},
                    "press_enter": {"type": "boolean"},
                    "verify_after": {"type": "boolean"},
                },
                "required": ["action", "reason"],
            },
            "confirm",
            _tool_gui_action,
        )
    )
    reg.load_plugins()
    return reg


# ───────────────────────── Lightweight MCP Manager ─────────────────────────


class McpManager:
    """Manage external MCP Stdio servers defined in `data/mcp_servers.json`."""

    def __init__(self, path: Path = MCP_CONFIG_FILE) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            sample = {
                "servers": [
                    {
                        "name": "playwright",
                        "command": "npx",
                        "args": ["-y", "@playwright/mcp@latest"],
                        "enabled": False,
                        "description": "Playwright 浏览器自动化 MCP",
                    }
                ]
            }
            self.path.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")

    def list_servers(self) -> list[dict[str, Any]]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return list(raw.get("servers") or [])
        except (OSError, ValueError):
            return []
