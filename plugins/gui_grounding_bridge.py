"""Stage 4 Plugin: UI-TARS / Qwen2.5-VL / OmniParser Precision GUI Grounding Bridge.

3-tier grounding pipeline for locating exact HiDPI screen coordinates `(x, y)` of any UI element
(including non-UIA apps such as WeChat, Jianying, Photoshop, games, and HTML5 Canvas):
1. Local OmniParser / UI-TARS HTTP endpoint (`OMNIPARSER_URL` / `UI_TARS_URL`, or local :8001).
2. Local Ollama Vision Grounding (`OLLAMA_GROUNDING_MODEL` or auto-detected `ui-tars` /
   `qwen2.5vl` / `qwen3-vl` / `minicpm-v` / `llama3.2-vision` on `127.0.0.1:11434`).
3. Fast native Windows UIA element scanning + token similarity ranking offline fallback.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from typing import Any

from elara_omni.desktop_cua import capture_screen_frame

OLLAMA_ORIGIN = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
VISION_GROUNDING_HINTS = (
    "ui-tars",
    "uitars",
    "qwen2.5vl",
    "qwen2.5-vl",
    "qwen3-vl",
    "minicpm-v",
    "llama3.2-vision",
    "llava",
)


def _detect_ollama_vision_model() -> str:
    pinned = (os.environ.get("OLLAMA_GROUNDING_MODEL") or "").strip()
    if pinned:
        return pinned
    try:
        req = urllib.request.Request(f"{OLLAMA_ORIGIN}/api/tags")
        with urllib.request.urlopen(req, timeout=1.5) as resp:  # noqa: S310
            data = json.loads(resp.read().decode("utf-8", "ignore"))
        models = [str(m.get("name") or "") for m in (data.get("models") or [])]
        for hint in VISION_GROUNDING_HINTS:
            for name in models:
                if hint in name.lower():
                    return name
    except Exception:  # noqa: BLE001
        pass
    return ""


def _parse_xy_from_text(text: str, screen_w: int, screen_h: int) -> tuple[int, int] | None:
    """Parse either JSON `{x, y}` or normalized `[0..1000]` coordinate pair from VLM output."""
    try:
        m_json = re.search(r"\{[^{}]*\"x\"[^{}]*\"y\"[^{}]*\}", text)
        if m_json:
            obj = json.loads(m_json.group(0))
            rx, ry = float(obj["x"]), float(obj["y"])
            if 0 <= rx <= 1.0 and 0 <= ry <= 1.0:
                return int(rx * screen_w), int(ry * screen_h)
            if 0 <= rx <= 1000 and 0 <= ry <= 1000 and (screen_w > 1000 or screen_h > 1000):
                return int(rx * screen_w / 1000.0), int(ry * screen_h / 1000.0)
            return int(rx), int(ry)
    except Exception:  # noqa: BLE001
        pass

    m_pair = re.search(r"\(\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*\)", text)
    if m_pair:
        rx, ry = float(m_pair.group(1)), float(m_pair.group(2))
        if 0 <= rx <= 1.0 and 0 <= ry <= 1.0:
            return int(rx * screen_w), int(ry * screen_h)
        if rx <= 1000 and ry <= 1000 and (screen_w > 1000 or screen_h > 1000):
            return int(rx * screen_w / 1000.0), int(ry * screen_h / 1000.0)
        return int(rx), int(ry)
    return None


def _ground_via_ollama_vision(
    model: str, query: str, jpeg_b64: str, screen_w: int, screen_h: int
) -> tuple[int, int] | None:
    prompt = (
        f"Locate the UI element '{query}' on this desktop screenshot. "
        'Reply ONLY with JSON {"x": <0-1000>, "y": <0-1000>} where (0,0) is top-left '
        "and (1000,1000) is bottom-right."
    )
    payload = {
        "model": model,
        "stream": False,
        "messages": [{"role": "user", "content": prompt, "images": [jpeg_b64]}],
        "options": {"temperature": 0.0, "num_predict": 64},
    }
    try:
        req = urllib.request.Request(
            f"{OLLAMA_ORIGIN}/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=22.0) as resp:  # noqa: S310
            obj = json.loads(resp.read().decode("utf-8", "ignore"))
        content = str((obj.get("message") or {}).get("content") or "")
        return _parse_xy_from_text(content, screen_w, screen_h)
    except Exception:  # noqa: BLE001
        return None


def register_tools(registry: Any) -> None:
    from elara_omni.tools import ToolSpec

    def _ground_status(_args: dict[str, Any], _ctx: Any) -> tuple[bool, str]:
        remote = (os.environ.get("OMNIPARSER_URL") or os.environ.get("UI_TARS_URL") or "").strip()
        ollama_v = _detect_ollama_vision_model()
        remote_lbl = remote or "未配置（可设 UI_TARS_URL / OMNIPARSER_URL）"
        ollama_lbl = ollama_v or "未检测到（推荐 ollama pull qwen2.5vl:7b）"
        lines = [
            f"- Tier 1 (OmniParser / UI-TARS HTTP): {remote_lbl}",
            f"- Tier 2 (本地 Ollama 视觉定位模型): {ollama_lbl}",
            "- Tier 3 (Windows 原生 UIA 控件树 + 模糊匹配): 已就绪",
        ]
        return True, "GUI 精准定位后端状态：\n" + "\n".join(lines)

    def _ground_element(args: dict[str, Any], ctx: Any) -> tuple[bool, str]:
        if not getattr(ctx, "allow_computer_control", True):
            return False, "电脑视觉操控已在设置中关闭。"
        query = str(args.get("target") or "").strip()
        if not query:
            return False, "请描述要定位的按钮、输入框或控件名称。"

        frame = capture_screen_frame(max_width=1600)
        if isinstance(getattr(ctx, "state", None), dict):
            ctx.state["last_elements"] = frame.elements

        # Tier 1: Local OmniParser / UI-TARS HTTP endpoint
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

        # Tier 2: Fast native Windows UIA fuzzy ranker (0ms, exact for standard Windows controls)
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
        if scored and scored[0][0] >= 10:
            lines = [
                f"- [{el.index}] {el.control_type} '{el.name}' @ ({el.x}, {el.y})"
                for _, el in scored[:6]
            ]
            return (
                True,
                f"[Windows UIA 精准命中] 前台窗口「{frame.window_title}」"
                f"({frame.screen_w}×{frame.screen_h})：\n" + "\n".join(lines),
            )

        # Tier 3: Local Ollama Vision Grounding for Canvas / WeChat / PS / Jianying / Games!
        ollama_v = _detect_ollama_vision_model()
        if ollama_v and frame.jpeg_b64:
            pt = _ground_via_ollama_vision(
                ollama_v, query, frame.jpeg_b64, frame.screen_w, frame.screen_h
            )
            if pt is not None:
                return (
                    True,
                    f"[本地视觉定位 {ollama_v}] 已定位「{query}」@ ({pt[0]}, {pt[1]})"
                    f"（窗口：{frame.window_title}，分辨率 {frame.screen_w}×{frame.screen_h}）",
                )

        if scored:
            lines = [
                f"- [{el.index}] {el.control_type} '{el.name}' @ ({el.x}, {el.y})"
                for _, el in scored[:6]
            ]
            return (
                True,
                f"当前前台窗口「{frame.window_title}」({frame.screen_w}×{frame.screen_h}) "
                f"近似控件：\n" + "\n".join(lines),
            )

        sample = "\n".join(
            f"- [{el.index}] {el.control_type} '{el.name}' @ ({el.x}, {el.y})"
            for el in frame.elements[:12]
        )
        fallback_hint = "（无 UIA 控件；建议本地 ollama pull qwen2.5vl:7b 或结合 capture_screen）"
        return (
            True,
            f"未直接按名称命中「{query}」。前台窗口「{frame.window_title}」可见控件参考：\n"
            f"{sample or fallback_hint}",
        )

    registry.register(
        ToolSpec(
            "gui_ground_element",
            "[UI-TARS/Qwen2.5-VL/OmniParser 3 级定位] 按自然语言精准定位屏幕按钮/输入框坐标。",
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
    registry.register(
        ToolSpec(
            "gui_ground_status",
            "查看 GUI 视觉定位后端就绪状态（OmniParser / UI-TARS / 本地 Ollama 视觉 / UIA）。",
            {"type": "object", "properties": {}},
            "safe",
            _ground_status,
        )
    )
