"""Optional hot-plug plugin bridging local ComfyUI (8188) & Developer Hub (8000).

ELARA Omni itself is completely general-purpose and decoupled from any single project;
this plugin simply gives it optional superpowers to inspect ComfyUI render queues and E: models.
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Any


def register_tools(registry: Any) -> None:
    from elara_omni.tools import ToolSpec

    def _comfyui_queue(args: dict[str, Any], _ctx: Any) -> tuple[bool, str]:
        del args
        try:
            with urllib.request.urlopen("http://127.0.0.1:8188/queue", timeout=2.0) as r:
                q = json.loads(r.read().decode("utf-8", "ignore"))
            return (
                True,
                f"ComfyUI (8188) 在线 · 运行中 {len(q.get('queue_running') or [])}，"
                f"排队 {len(q.get('queue_pending') or [])}。",
            )
        except Exception as exc:  # noqa: BLE001
            return False, f"ComfyUI 当前未运行：{exc}"

    def _list_models(args: dict[str, Any], _ctx: Any) -> tuple[bool, str]:
        sub = str(args.get("subdir") or "").strip()
        root = Path(r"E:\AI_Models")
        target = root / sub if sub else root
        if not target.exists():
            return False, f"目录不存在：{target}"
        rows = [f"{'[DIR] ' if c.is_dir() else ''}{c.name}" for c in sorted(target.iterdir())[:40]]
        return True, f"模型库 {target}：\n" + "\n".join(rows)

    registry.register(
        ToolSpec(
            "comfyui_queue",
            "[插件] 查看本机 ComfyUI (8188) 生图/视频队列状态。",
            {"type": "object", "properties": {}, "required": []},
            "safe",
            _comfyui_queue,
        )
    )
    registry.register(
        ToolSpec(
            "list_ai_models",
            "[插件] 浏览本机 E:\\AI_Models 模型文件夹。",
            {"type": "object", "properties": {"subdir": {"type": "string"}}, "required": []},
            "safe",
            _list_models,
        )
    )
