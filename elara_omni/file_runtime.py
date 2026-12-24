"""Bounded file tools exclusively for opted-in ELARA workrooms and synthetic evaluations."""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import json
import os
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from elara_omni import workrooms
from elara_omni.providers import call_channel

MAX_TURNS = 8
MAX_BYTES = 256 * 1024


def schema(name: str, description: str, **fields: str) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": {k: {"type": v} for k, v in fields.items()},
            "required": list(fields),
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
]


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify(path: Path, content: str) -> None:
    if path.suffix.lower() == ".json":
        json.loads(content)
    if path.suffix.lower() == ".py":
        ast.parse(content)


class RoomTools:
    def __init__(self, room: Path, stop: threading.Event, assisted: bool = False):
        self.root = room.resolve(strict=True)
        self.stop = stop
        self.assisted = assisted
        self.seen: dict[Path, str] = {}
        self.inventory = set(workrooms.manifest(self.root))
        self.written: dict[Path, str] = {}
        self.unresolved: set[str] = set()
        self.errors = 0
        self.recovered = 0
        self.assists = 0
        self.log: list[dict[str, Any]] = []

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
        finally:
            tmp.unlink(missing_ok=True)
        return "写入并回读一致" + ("，语法有效" if path.suffix.lower() in (".json", ".py") else "")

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
        return {
            "strategy": "assisted" if self.assisted else "standard",
            "errors": self.errors,
            "recovered": self.recovered,
            "assists": self.assists,
            "verified": len(self.written),
            "steps": list(self.log),
        }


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
    history: list[dict[str, Any]] = [{"role": "user", "content": task}]
    failed: dict[str, int] = {}
    for _ in range(MAX_TURNS):
        if stop.is_set():
            return False, "已停止", tools.report()
        response = call_channel(ch, system, history, TOOLS, extra_headers=headers)
        if stop.is_set():
            return False, "已停止", tools.report()
        if response.error:
            return False, "模型调用失败，请核对通道和额度", tools.report()
        if not response.tool_calls:
            if any(digest(tools.snapshot(p)) != h for p, h in tools.written.items()):
                return False, "最终文件与回读结果不符", tools.report()
            if any(k.startswith(("edit_file:", "write_file:")) for k in tools.unresolved):
                return False, "仍有未完成的文件修改", tools.report()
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
    return False, "已到 8 轮上限，结果未确认", tools.report()
