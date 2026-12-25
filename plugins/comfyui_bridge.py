"""Optional hot-plug plugin bridging local ComfyUI (8188) & Developer Hub (8000).

ELARA Omni itself is completely general-purpose and decoupled from any single project;
this plugin simply gives it optional superpowers to inspect ComfyUI render queues and E: models.
"""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any


def _resolve_models_dir() -> Path:
    configured = os.environ.get("HUB_AI_MODELS_DIR", "").strip()
    if configured:
        return Path(configured).expanduser()
    for candidate in (Path(r"E:\AI_Models"), Path.home() / "AI_Models"):
        if candidate.exists():
            return candidate
    return Path.home() / "AI_Models"


def register_tools(registry: Any) -> None:
    from elara_omni.tools import ToolSpec

    def _comfyui_queue(args: dict[str, Any], _ctx: Any) -> tuple[bool, str]:
        del args
        comfy_url = (
            os.environ.get("HUB_STUDIO_COMFYUI_URL", "").strip().rstrip("/")
            or "http://127.0.0.1:8188"
        )
        try:
            with urllib.request.urlopen(f"{comfy_url}/queue", timeout=2.0) as r:
                q = json.loads(r.read().decode("utf-8", "ignore"))
            return (
                True,
                f"ComfyUI ({comfy_url}) 在线 · 运行中 {len(q.get('queue_running') or [])}，"
                f"排队 {len(q.get('queue_pending') or [])}。",
            )
        except Exception as exc:  # noqa: BLE001
            return False, f"ComfyUI 当前未运行：{exc}"

    def _list_models(args: dict[str, Any], _ctx: Any) -> tuple[bool, str]:
        sub = str(args.get("subdir") or "").strip()
        root = _resolve_models_dir().resolve()
        target = (root / sub).resolve() if sub else root
        if target != root and root not in target.parents:
            return False, "禁止访问模型根目录之外的路径。"
        if not target.exists():
            return False, f"目录不存在：{target}"
        rows = [f"{'[DIR] ' if c.is_dir() else ''}{c.name}" for c in sorted(target.iterdir())[:40]]
        return True, f"模型库 {target}：\n" + "\n".join(rows)

    registry.register(
        ToolSpec(
            "comfyui_queue",
            "[插件] 查看本机或内网 ComfyUI 生图/视频队列状态。",
            {"type": "object", "properties": {}, "required": []},
            "safe",
            _comfyui_queue,
        )
    )
    registry.register(
        ToolSpec(
            "list_ai_models",
            "[插件] 浏览本机模型库（HUB_AI_MODELS_DIR）下的模型文件夹。",
            {"type": "object", "properties": {"subdir": {"type": "string"}}, "required": []},
            "safe",
            _list_models,
        )
    )
