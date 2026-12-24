"""Phase 3: Skydive Full-Duplex Screen Watch, Edge-TTS Streaming Audio & Double-Esc Kill-Switch.

Inspired by OpenAI Skydive / Freefall / MiniSkydive:
- Continuous background screen watcher caches fresh JPEG frames + foreground window state
  (~1.2s interval when active) so voice queries immediately see the desktop with zero lag.
- Automatically blanks/pauses live screen capture on sensitive windows (password managers,
  banking/payment, UAC).
- Global `Esc + Esc` double-tap physical kill-switch immediately halts all running agents.
- Natural neural Chinese TTS (`zh-CN-XiaoyiNeural` / `zh-CN-XiaoxiaoNeural`) via `edge-tts`
  with disk cache + Windows proxy support, served to both Desktop & Phone browsers/APK.
"""

from __future__ import annotations

import asyncio
import base64
import ctypes
import hashlib
import re
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

from elara_omni.config import DATA_DIR, detect_windows_proxy
from elara_omni.desktop_cua import (
    ScreenFrame,
    capture_screen_frame,
    check_window_safe,
    focus_window,
    list_windows,
    run_gui_action,
)

TTS_CACHE_DIR = DATA_DIR / "tts_cache"

SKYDIVE_VOICES: dict[str, tuple[str, str]] = {
    "xiaoyi": ("zh-CN-XiaoyiNeural", "🎵 晓伊（灵动甜美）"),
    "xiaoxiao": ("zh-CN-XiaoxiaoNeural", "🌸 晓晓（温柔自然）"),
    "xiaobei": ("zh-CN-liaoning-XiaobeiNeural", "✨ 晓北（活泼亲切）"),
    "yunxi": ("zh-CN-YunxiNeural", "🎙 云希（清亮男声）"),
}

_EMOJI_RE = re.compile(
    "[\U0001f300-\U0001f9ff\U0001fa00-\U0001faff\u2600-\u27bf\ufe0f]+",
    flags=re.UNICODE,
)


def clean_tts_text(text: str, *, max_chars: int = 180) -> str:
    s = re.sub(r"https?://\S+", "", text)
    s = re.sub(r"```[\s\S]*?```", " 代码已输出 ", s)
    s = re.sub(r"`[^`]*`", "", s)
    s = re.sub(r"[*_#>~\[\]()]+", " ", s)
    s = _EMOJI_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > max_chars:
        cut = s[:max_chars]
        for sep in ("。", "！", "？", "!", "?", "，", ","):
            idx = cut.rfind(sep)
            if idx >= 20:
                cut = cut[: idx + 1]
                break
        s = cut
    return s


def synthesize_tts_mp3(text: str, voice_key: str = "xiaoyi") -> bytes:
    """Synthesize natural neural MP3 audio via edge-tts (cached on disk, proxy-aware)."""
    cleaned = clean_tts_text(text)
    if not cleaned:
        return b""
    voice_id = SKYDIVE_VOICES.get(voice_key, SKYDIVE_VOICES["xiaoyi"])[0]
    TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(f"{voice_id}:{cleaned}".encode()).hexdigest()[:16]
    mp3_path = TTS_CACHE_DIR / f"{key}.mp3"
    if mp3_path.exists() and mp3_path.stat().st_size > 256:
        return mp3_path.read_bytes()

    try:
        import edge_tts

        tmp = mp3_path.with_suffix(".tmp.mp3")
        proxy_url = detect_windows_proxy()

        async def _run(use_proxy: str) -> None:
            kwargs: dict[str, Any] = {
                "voice": voice_id,
                "rate": "+4%",
                "pitch": "+0Hz",
                "connect_timeout": 3,
                "receive_timeout": 6,
            }
            if use_proxy:
                kwargs["proxy"] = use_proxy
            comm = edge_tts.Communicate(cleaned, **kwargs)
            await comm.save(str(tmp))

        attempts = [proxy_url, ""] if proxy_url else [""]
        for p_opt in attempts:
            try:
                asyncio.run(asyncio.wait_for(_run(p_opt), timeout=6.0))
                if tmp.exists() and tmp.stat().st_size > 256:
                    tmp.replace(mp3_path)
                    return mp3_path.read_bytes()
            except Exception:  # noqa: BLE001
                tmp.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        pass
    return b""


class SkydiveController:
    """Continuous screen watcher + Esc+Esc emergency stop + live frame cache."""

    def __init__(self, on_emergency_stop: Callable[[str], None]) -> None:
        self._on_emergency_stop = on_emergency_stop
        self._lock = threading.Lock()
        self._watching = False
        self._last_frame: ScreenFrame | None = None
        self._last_jpeg_bytes: bytes = b""
        self._last_capture_ts: float = 0.0
        self._blocked_reason: str = ""
        self._interval_s: float = 1.2
        self._stop_flag = threading.Event()

        threading.Thread(target=self._watch_loop, name="elara-skydive-screen", daemon=True).start()
        threading.Thread(
            target=self._double_esc_loop, name="elara-skydive-esc", daemon=True
        ).start()

    def set_watching(self, enabled: bool) -> dict[str, Any]:
        with self._lock:
            self._watching = bool(enabled)
        if enabled:
            self.capture_now(force=True)
        return self.status()

    def set_interval(self, interval_s: float) -> dict[str, Any]:
        with self._lock:
            self._interval_s = max(0.5, min(5.0, float(interval_s or 1.2)))
        return self.status()

    def focus_app_window(self, title: str) -> tuple[bool, str]:
        ok, msg = focus_window(title)
        if ok:
            self.capture_now(force=True)
        return ok, msg

    def click_target(self, x: int, y: int, action: str = "click") -> tuple[bool, str]:
        act = action if action in ("click", "double_click", "right_click") else "click"
        ok, msg = run_gui_action(
            {"action": act, "x": int(x), "y": int(y), "reason": "Skydive 远程指点操作"},
            last_elements=[],
        )
        if ok:
            time.sleep(0.18)
            self.capture_now(force=True)
        return ok, msg

    def status(self) -> dict[str, Any]:
        wins = [w["title"] for w in list_windows(12)]
        with self._lock:
            fr = self._last_frame
            return {
                "watching": self._watching,
                "interval_s": self._interval_s,
                "has_frame": bool(self._last_jpeg_bytes),
                "window_title": fr.window_title if fr else "",
                "screen_w": fr.screen_w if fr else 0,
                "screen_h": fr.screen_h if fr else 0,
                "element_count": len(fr.elements) if fr else 0,
                "open_windows": wins,
                "captured_at": round(self._last_capture_ts, 2),
                "blocked_reason": self._blocked_reason,
                "voices": {k: v[1] for k, v in SKYDIVE_VOICES.items()},
            }

    def capture_now(self, *, force: bool = False) -> ScreenFrame | None:
        with self._lock:
            min_gap = max(0.35, self._interval_s * 0.7)
            if not force and self._last_frame and (time.time() - self._last_capture_ts) < min_gap:
                return self._last_frame
        safe, info = check_window_safe()
        if not safe:
            with self._lock:
                self._blocked_reason = info
                self._last_jpeg_bytes = b""
            return None
        fr = capture_screen_frame(max_width=1440)
        raw_jpg = base64.b64decode(fr.jpeg_b64) if fr.jpeg_b64 else b""
        with self._lock:
            self._blocked_reason = ""
            self._last_frame = fr
            self._last_jpeg_bytes = raw_jpg
            self._last_capture_ts = time.time()
        return fr

    def latest_jpeg_bytes(self) -> bytes:
        with self._lock:
            data = self._last_jpeg_bytes
            age = time.time() - self._last_capture_ts
        if not data or age > 2.0:
            self.capture_now(force=True)
            with self._lock:
                data = self._last_jpeg_bytes
        return data

    def latest_b64(self) -> tuple[str, ScreenFrame | None]:
        fr = self.capture_now(force=False)
        if fr is None:
            return "", None
        return fr.jpeg_b64, fr

    def _watch_loop(self) -> None:
        while not self._stop_flag.is_set():
            with self._lock:
                active = self._watching
                iv = self._interval_s
            if active:
                try:
                    self.capture_now(force=True)
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(iv)
            else:
                time.sleep(0.35)

    def _double_esc_loop(self) -> None:
        """Detect physical `Esc + Esc` within 0.45s to instantly halt all desktop automation."""
        if sys.platform != "win32":
            return
        u32 = ctypes.windll.user32
        was_down = False
        last_tap = 0.0
        while not self._stop_flag.is_set():
            try:
                is_down = bool(u32.GetAsyncKeyState(0x1B) & 0x8000)
                if is_down and not was_down:
                    now = time.monotonic()
                    if 0.05 < (now - last_tap) <= 0.45:
                        last_tap = 0.0
                        self._on_emergency_stop("检测到物理双击 Esc+Esc 急停")
                    else:
                        last_tap = now
                was_down = is_down
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.025)

    def shutdown(self) -> None:
        self._stop_flag.set()
