"""Stage 4 Plugin: UI-TARS / OmniParser Precision GUI Grounding Bridge.

Provides `gui_ground_element` to locate exact screen coordinates `(x, y)` of a UI control
by natural-language description:
- When `OMNIPARSER_URL` or `UI_TARS_URL` is configured, sends a HiDPI screenshot directly
  to the local OmniParser / UI-TARS vision grounding endpoint.
- Otherwise uses fast native Windows UIA element scanning + token similarity ranking as a
  zero-dependency offline fallback.
"""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Any

from elara_omni.desktop_cua import capture_screen_frame


def register_tools(registry: Any) -> None:
    from elara_omni.tools import ToolSpec

    def _ground_element(args: dict[str, Any], ctx: Any) -> tuple[bool, str]:
        if not getattr(ctx, "allow_computer_control", True):
            return False, "电脑视觉操控已在设置中关闭。"
        query = str(args.get("target") or "").strip()
        if not query:
            return False, "请描述要定位的按钮、输入框或控件名称。"

        frame = capture_screen_frame(max_width=1600)
        if isinstance(getattr(ctx, "state", None), dict):
            ctx.state["last_elements"] = frame.elements

        # Optional local OmniParser / UI-TARS HTTP endpoint
        remote = (os.environ.get("OMNIPARSER_URL") or os.environ.get("UI_TARS_URL") or "").strip()
        if remote and frame.jpeg_b64:
            try:
                req = urllib.request.Request(
                    remote,
                    data=json.dumps(
                        {
                            "query": query,
                            "image_b64": frame.jpeg_b64,
                            "screen_w": frame.screen_w,
                            "screen_h": frame.screen_h,
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=8.0) as resp:  # noqa: S310
                    obj = json.loads(resp.read().decode("utf-8", "ignore"))
                if isinstance(obj, dict) and "x" in obj and "y" in obj:
                    return (
                        True,
                        f"[OmniParser/UI-TARS] 已定位「{query}」@ ({obj['x']}, {obj['y']})"
                        f"（窗口：{frame.window_title}）",
                    )
            except Exception:  # noqa: BLE001
                pass

        # Fast offline UIA fuzzy ranker
        q_low = query.lower()
        q_tokens = [t for t in q_low.replace("按钮", "").replace("输入框", "").split() if t]
        scored = []
        for el in frame.elements:
            hay = f"{el.name} {el.control_type}".lower()
            score = 0
            if q_low in hay:
                score += 10
            for t in q_tokens:
                if t in hay:
                    score += 3
            if score > 0:
                scored.append((score, el))
        scored.sort(key=lambda x: x[0], reverse=True)
        if scored:
            lines = [
                f"- [{el.index}] {el.control_type} '{el.name}' @ ({el.x}, {el.y})"
                for _, el in scored[:6]
            ]
            return (
                True,
                f"当前前台窗口「{frame.window_title}」({frame.screen_w}×{frame.screen_h}) "
                f"命中控件：\n" + "\n".join(lines),
            )
        sample = "\n".join(
            f"- [{el.index}] {el.control_type} '{el.name}' @ ({el.x}, {el.y})"
            for el in frame.elements[:12]
        )
        return (
            True,
            f"未直接按名称命中「{query}」。前台窗口「{frame.window_title}」可见控件参考：\n"
            f"{sample or '（无 UIA 控件，可结合 capture_screen 视觉点击）'}",
        )

    registry.register(
        ToolSpec(
            "gui_ground_element",
            "[UI-TARS/OmniParser 桥接] 按自然语言精准定位屏幕上按钮/输入框的 (x, y) 像素坐标。",
            {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "要定位的按钮或控件描述"}
                },
                "required": ["target"],
            },
            "safe",
            _ground_element,
        )
    )
