"""Ultra-low-latency Android Mobile Pilot via native scrcpy v5.2 protocol.

Architecture (Zero-injection visual + human-like multi-touch operation):
- Video path: scrcpy-server v5.2 H.264 stream over USB ADB forward -> PyAV NVDEC
  (`h264_cuvid` on RTX GPU with automatic low-latency CPU `h264` fallback) ->
  lock-free freshest-frame numpy RGB buffer (60/120fps, ~15-35ms I/O).
- Control path: dedicated TCP_NODELAY control socket speaking exact scrcpy v5.2
  32-byte `INJECT_TOUCH_EVENT` packets with independent `pointer_id` per virtual
  button (up to 10 simultaneous fingers: e.g. Left/Right + Drift + Mini-Boost +
  Nitro concurrently without pointer conflict).
- Dataset recorder: synchronized `(frame_256x144, 6-channel action bitmask, pts)`
  background writer ready for RTX 5080 Behavior Cloning / DAgger training.

Notice: Intended strictly for single-player practice, offline time-trial research,
and legitimate device automation. Never use automated driving in ranked/PvP
online matches where game Terms of Service prohibit automation.
"""

from __future__ import annotations

import json
import os
import queue
import random
import re
import secrets
import shutil
import socket
import struct
import subprocess
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from elara_omni.config import DATA_DIR

MOBILE_PILOT_DIR = DATA_DIR / "mobile_pilot"
PROFILES_DIR = MOBILE_PILOT_DIR / "profiles"
RECORDINGS_DIR = MOBILE_PILOT_DIR / "recordings"
SNAPSHOTS_DIR = MOBILE_PILOT_DIR / "snapshots"
BUNDLED_SCRCPY_DIR = DATA_DIR / "tools" / "scrcpy"

# scrcpy v5.2 control message types (from app/src/control_msg.h)
CTRL_INJECT_KEYCODE = 0
CTRL_INJECT_TEXT = 1
CTRL_INJECT_TOUCH_EVENT = 2
CTRL_INJECT_SCROLL_EVENT = 3
CTRL_BACK_OR_SCREEN_ON = 4
CTRL_SET_DISPLAY_POWER = 10

# Android MotionEvent actions (android/input.h)
AMOTION_EVENT_ACTION_DOWN = 0
AMOTION_EVENT_ACTION_UP = 1
AMOTION_EVENT_ACTION_MOVE = 2

# Android KeyEvent actions
AKEY_EVENT_ACTION_DOWN = 0
AKEY_EVENT_ACTION_UP = 1

# scrcpy v5.2 demuxer packet flags (app/src/demuxer.c)
SC_PACKET_HEADER_SIZE = 12
SC_PACKET_MAX_SIZE = 64 * 1024 * 1024
SC_PACKET_FLAG_CONFIG = 1 << 62
SC_PACKET_FLAG_KEY_FRAME = 1 << 61
SC_PACKET_PTS_MASK = SC_PACKET_FLAG_KEY_FRAME - 1

SC_CODEC_ID_H264 = 0x68323634  # b"h264"
SC_CODEC_ID_H265 = 0x68323635  # b"h265"
SC_CODEC_ID_AV1 = 0x00617631

SC_DEVICE_NAME_LENGTH = 64
SC_DEVICE_SERVER_PATH = "/data/local/tmp/scrcpy-server.jar"

# Fixed action order for 8-channel racing bitmask & imitation learning labels
RACING_ACTION_ORDER: tuple[str, ...] = (
    "left",
    "right",
    "drift",
    "brake",
    "mini_boost",
    "nitro",
    "nitro2",
    "ecu",
)
# Full HUD pad slots including safety recovery button (9 fingers total <= 10-finger limit)
ALL_PAD_ACTION_ORDER: tuple[str, ...] = RACING_ACTION_ORDER + ("reset",)
MODELS_DIR = MOBILE_PILOT_DIR / "models"


@dataclass
class ScrcpyRuntime:
    """Discovered local adb / scrcpy-server / scrcpy binary paths."""

    adb_path: str
    scrcpy_server_path: str
    scrcpy_exe_path: str
    scrcpy_version: str
    ready: bool
    detail: str = ""


@dataclass
class AdbDevice:
    """Connected Android device metadata from `adb devices -l`."""

    serial: str
    state: str
    model: str = ""
    product: str = ""
    device: str = ""
    transport_id: str = ""

    @property
    def ready(self) -> bool:
        return self.state == "device"

    def hint(self) -> str:
        if self.state == "device":
            return "已授权，可直接低延迟连接"
        if self.state == "unauthorized":
            return "请在手机屏幕上勾选【始终允许使用这台计算机进行调试】并点确定"
        if self.state == "offline":
            return "设备离线，请重新插拔数据线或重启 USB 调试"
        return f"当前状态：{self.state}"


@dataclass
class TouchButtonSlot:
    """Normalized touch button bound to a dedicated Android finger pointer_id."""

    name: str
    label: str
    nx: float  # 0.0..1.0 horizontal ratio on landscape/portrait video frame
    ny: float  # 0.0..1.0 vertical ratio
    pointer_id: int
    keys: list[str] = field(default_factory=list)


@dataclass
class RacingPadProfile:
    """Editable button layout profile normalized across any phone screen size."""

    profile_id: str
    title: str
    jitter_px: int = 2
    buttons: dict[str, TouchButtonSlot] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "title": self.title,
            "jitter_px": self.jitter_px,
            "buttons": {k: asdict(v) for k, v in self.buttons.items()},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RacingPadProfile:
        raw_btns = data.get("buttons") or {}
        buttons: dict[str, TouchButtonSlot] = {}
        for name, item in raw_btns.items():
            if not isinstance(item, dict):
                continue
            buttons[name] = TouchButtonSlot(
                name=str(item.get("name") or name),
                label=str(item.get("label") or name),
                nx=max(0.0, min(1.0, float(item.get("nx", 0.5)))),
                ny=max(0.0, min(1.0, float(item.get("ny", 0.5)))),
                pointer_id=int(item.get("pointer_id", 100 + len(buttons))),
                keys=[str(k) for k in (item.get("keys") or [])],
            )
        return cls(
            profile_id=str(data.get("profile_id") or "qq_speed_landscape"),
            title=str(data.get("title") or "QQ 飞车横屏默认布局"),
            jitter_px=max(0, min(12, int(data.get("jitter_px", 2)))),
            buttons=buttons,
        )

    def pixel_pos(self, action_name: str, width: int, height: int) -> tuple[int, int]:
        slot = self.buttons[action_name]
        x = int(round(slot.nx * max(1, width - 1)))
        y = int(round(slot.ny * max(1, height - 1)))
        return max(0, min(width - 1, x)), max(0, min(height - 1, y))


def default_qq_speed_profile() -> RacingPadProfile:
    """Default 6-finger landscape layout for QQ Speed Mobile (calibratable by click)."""
    return RacingPadProfile(
        profile_id="qq_speed_landscape",
        title="QQ 飞车手游 · 横屏六指布局（支持点选屏幕一键校准）",
        jitter_px=2,
        buttons={
            "left": TouchButtonSlot(
                name="left",
                label="左转",
                nx=0.085,
                ny=0.785,
                pointer_id=100,
                keys=["A", "Left"],
            ),
            "right": TouchButtonSlot(
                name="right",
                label="右转",
                nx=0.215,
                ny=0.785,
                pointer_id=101,
                keys=["D", "Right"],
            ),
            "drift": TouchButtonSlot(
                name="drift",
                label="漂移",
                nx=0.885,
                ny=0.805,
                pointer_id=102,
                keys=["Shift", "J"],
            ),
            "brake": TouchButtonSlot(
                name="brake",
                label="刹车",
                nx=0.765,
                ny=0.845,
                pointer_id=103,
                keys=["S", "Down"],
            ),
            "mini_boost": TouchButtonSlot(
                name="mini_boost",
                label="小喷",
                nx=0.800,
                ny=0.610,
                pointer_id=104,
                keys=["K", "W", "Up"],
            ),
            "nitro": TouchButtonSlot(
                name="nitro",
                label="氮气1",
                nx=0.860,
                ny=0.390,
                pointer_id=105,
                keys=["Space", "L"],
            ),
            "nitro2": TouchButtonSlot(
                name="nitro2",
                label="氮气2",
                nx=0.760,
                ny=0.388,
                pointer_id=107,
                keys=["Q", "U"],
            ),
            "ecu": TouchButtonSlot(
                name="ecu",
                label="ECU",
                nx=0.692,
                ny=0.392,
                pointer_id=108,
                keys=["E", "I"],
            ),
            "reset": TouchButtonSlot(
                name="reset",
                label="复位",
                nx=0.115,
                ny=0.440,
                pointer_id=106,
                keys=["R"],
            ),
        },
    )


def load_profile(profile_id: str = "qq_speed_landscape") -> RacingPadProfile:
    """Load saved racing button layout profile (auto-backfills newly added slots)."""
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", profile_id).strip("_") or "qq_speed_landscape"
    path = PROFILES_DIR / f"{safe_id}.json"
    default_prof = default_qq_speed_profile()
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("buttons"):
                prof = RacingPadProfile.from_dict(data)
                for key, slot in default_prof.buttons.items():
                    if key not in prof.buttons:
                        prof.buttons[key] = slot
                return prof
        except Exception:  # noqa: BLE001
            pass
    return default_prof


def save_profile(profile: RacingPadProfile) -> Path:
    """Persist calibrated racing button layout profile to data/mobile_pilot/profiles."""
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", profile.profile_id).strip("_") or "qq_speed_landscape"
    path = PROFILES_DIR / f"{safe_id}.json"
    path.write_text(
        json.dumps(profile.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path


def detect_scrcpy_runtime() -> ScrcpyRuntime:
    """Locate adb, scrcpy-server, and scrcpy executable (bundled first, then PATH)."""
    candidates: list[Path] = []
    env_dir = (os.environ.get("SCRCPY_DIR") or "").strip()
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.append(BUNDLED_SCRCPY_DIR)

    adb_path = ""
    server_path = ""
    exe_path = ""

    for folder in candidates:
        if not folder.is_dir():
            continue
        if not adb_path:
            for name in ("adb.exe", "adb"):
                cand = folder / name
                if cand.is_file():
                    adb_path = str(cand)
                    break
        if not server_path:
            for name in ("scrcpy-server", "scrcpy-server.jar"):
                cand = folder / name
                if cand.is_file():
                    server_path = str(cand)
                    break
        if not exe_path:
            for name in ("scrcpy.exe", "scrcpy"):
                cand = folder / name
                if cand.is_file():
                    exe_path = str(cand)
                    break

    if not adb_path:
        adb_path = shutil.which("adb") or ""
    if not exe_path:
        exe_path = shutil.which("scrcpy") or ""
    if not server_path and exe_path:
        sibling = Path(exe_path).parent / "scrcpy-server"
        if sibling.is_file():
            server_path = str(sibling)

    version = "5.2"
    if exe_path:
        try:
            proc = subprocess.run(
                [exe_path, "--version"],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            m = re.search(r"scrcpy\s+([0-9]+(?:\.[0-9]+)+)", proc.stdout or "")
            if m:
                version = m.group(1)
        except Exception:  # noqa: BLE001
            pass

    ready = bool(adb_path and server_path)
    detail = (
        f"scrcpy {version} 与 adb 已就绪"
        if ready
        else "缺少 adb 或 scrcpy-server（请放至 data/tools/scrcpy/ 或配置 SCRCPY_DIR）"
    )
    return ScrcpyRuntime(
        adb_path=adb_path,
        scrcpy_server_path=server_path,
        scrcpy_exe_path=exe_path,
        scrcpy_version=version,
        ready=ready,
        detail=detail,
    )


def list_adb_devices(runtime: ScrcpyRuntime | None = None) -> list[AdbDevice]:
    """Enumerate connected Android devices via `adb devices -l`."""
    rt = runtime or detect_scrcpy_runtime()
    if not rt.adb_path:
        return []
    try:
        proc = subprocess.run(
            [rt.adb_path, "devices", "-l"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except Exception:  # noqa: BLE001
        return []

    devices: list[AdbDevice] = []
    for raw_line in (proc.stdout or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("List of devices") or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        kv: dict[str, str] = {}
        for token in parts[2:]:
            if ":" in token:
                k, v = token.split(":", 1)
                kv[k] = v
        devices.append(
            AdbDevice(
                serial=serial,
                state=state,
                model=kv.get("model", ""),
                product=kv.get("product", ""),
                device=kv.get("device", ""),
                transport_id=kv.get("transport_id", ""),
            )
        )
    return devices


# ---------------------------------------------------------------------------
# Exact scrcpy v5.2 binary wire protocol encoders & parsers
# Verified against Genymobile/scrcpy v5.2 app/src/control_msg.c & demuxer.c
# ---------------------------------------------------------------------------


def float_to_u16fp(value: float) -> int:
    """Convert normalized [0.0, 1.0] float to scrcpy u16 fixed-point (0..0xFFFF)."""
    clamped = max(0.0, min(1.0, float(value)))
    if clamped >= 1.0:
        return 0xFFFF
    return int(round(clamped * 0x10000)) & 0xFFFF


def encode_touch_event(
    action: int,
    pointer_id: int,
    x: int,
    y: int,
    screen_width: int,
    screen_height: int,
    pressure: float = 1.0,
    action_button: int = 0,
    buttons: int = 0,
) -> bytes:
    """Serialize scrcpy v5.2 `CONTROL_MSG_TYPE_INJECT_TOUCH_EVENT` (32 bytes)."""
    pressure_u16 = 0 if action == AMOTION_EVENT_ACTION_UP else float_to_u16fp(pressure)
    return struct.pack(
        ">BBQiiHHHII",
        CTRL_INJECT_TOUCH_EVENT,
        action & 0xFF,
        pointer_id & 0xFFFFFFFFFFFFFFFF,
        int(x),
        int(y),
        screen_width & 0xFFFF,
        screen_height & 0xFFFF,
        pressure_u16,
        action_button & 0xFFFFFFFF,
        buttons & 0xFFFFFFFF,
    )


def encode_keycode_event(
    action: int,
    keycode: int,
    repeat: int = 0,
    metastate: int = 0,
) -> bytes:
    """Serialize scrcpy v5.2 `CONTROL_MSG_TYPE_INJECT_KEYCODE` (14 bytes)."""
    return struct.pack(
        ">BBIII",
        CTRL_INJECT_KEYCODE,
        action & 0xFF,
        keycode & 0xFFFFFFFF,
        repeat & 0xFFFFFFFF,
        metastate & 0xFFFFFFFF,
    )


def encode_back_or_screen_on(action: int = AKEY_EVENT_ACTION_DOWN) -> bytes:
    """Serialize scrcpy v5.2 `CONTROL_MSG_TYPE_BACK_OR_SCREEN_ON` (2 bytes)."""
    return struct.pack(">BB", CTRL_BACK_OR_SCREEN_ON, action & 0xFF)


def encode_display_power(on: bool) -> bytes:
    """Serialize scrcpy v5.2 `CONTROL_MSG_TYPE_SET_DISPLAY_POWER` (2 bytes)."""
    return struct.pack(">BB", CTRL_SET_DISPLAY_POWER, 1 if on else 0)


@dataclass(frozen=True)
class VideoHeader:
    """Parsed 12-byte scrcpy v5.2 video stream packet header."""

    is_session: bool
    width: int = 0
    height: int = 0
    client_resized: bool = False
    pts_us: int = 0
    is_config: bool = False
    is_keyframe: bool = False
    packet_size: int = 0


def parse_video_header(header: bytes) -> VideoHeader:
    """Parse 12-byte scrcpy v5.2 video header (session packet or media packet)."""
    if len(header) != SC_PACKET_HEADER_SIZE:
        raise ValueError(f"Expected 12-byte header, got {len(header)}")
    if header[0] & 0x80:
        width, height = struct.unpack(">II", header[4:12])
        return VideoHeader(
            is_session=True,
            width=int(width),
            height=int(height),
            client_resized=bool(header[3] & 0x01),
        )
    pts_flags, packet_size = struct.unpack(">QI", header)
    is_config = bool(pts_flags & SC_PACKET_FLAG_CONFIG)
    is_keyframe = bool(pts_flags & SC_PACKET_FLAG_KEY_FRAME)
    pts_us = 0 if is_config else int(pts_flags & SC_PACKET_PTS_MASK)
    return VideoHeader(
        is_session=False,
        pts_us=pts_us,
        is_config=is_config,
        is_keyframe=is_keyframe,
        packet_size=int(packet_size),
    )


class ConfigPacketMerger:
    """Prepend cached SPS/PPS config payload to keyframes (matches scrcpy demuxer.c)."""

    def __init__(self) -> None:
        self._config: bytes | None = None
        self._has_merged_initial = False

    def reset(self) -> None:
        self._config = None
        self._has_merged_initial = False

    def merge(self, payload: bytes, *, is_config: bool, is_keyframe: bool) -> bytes | None:
        if is_config:
            self._config = payload
            self._has_merged_initial = False
            return None
        if self._config is not None and (is_keyframe or not self._has_merged_initial):
            self._has_merged_initial = True
            return self._config + payload
        return payload


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    chunks: list[bytes] = []
    remaining = n
    while remaining > 0:
        data = sock.recv(remaining)
        if not data:
            raise ConnectionError("scrcpy socket closed by peer")
        chunks.append(data)
        remaining -= len(data)
    return b"".join(chunks)


def _pick_free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def check_pyav_decoders() -> dict[str, Any]:
    """Inspect PyAV H.264 hardware/CPU decoder availability."""
    result: dict[str, Any] = {"available": False, "preferred": "", "decoders": []}
    try:
        import av

        found: list[str] = []
        for name in ("h264_cuvid", "hevc_cuvid", "h264", "hevc"):
            try:
                av.Codec(name, "r")
                found.append(name)
            except Exception:  # noqa: BLE001
                continue
        result["available"] = bool(found)
        result["decoders"] = found
        result["preferred"] = "h264_cuvid" if "h264_cuvid" in found else (found[0] if found else "")
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
    return result


# ---------------------------------------------------------------------------
# Multi-Touch State Controller & Action Bitmask Manager
# ---------------------------------------------------------------------------


class MultiTouchController:
    """Thread-safe 10-finger independent touch injector over a scrcpy control socket."""

    def __init__(
        self,
        send_bytes_fn: Any,
        get_screen_size_fn: Any,
        profile: RacingPadProfile | None = None,
    ) -> None:
        self._send_bytes = send_bytes_fn
        self._get_screen_size = get_screen_size_fn
        self.profile = profile or default_qq_speed_profile()
        self._lock = threading.Lock()
        # pointer_id -> (x, y) currently pressed
        self._active_pointers: dict[int, tuple[int, int]] = {}
        # action_name -> bool
        self._active_actions: dict[str, bool] = {}
        self._tx_ms: deque[float] = deque(maxlen=120)

    def _transmit(self, payload: bytes) -> float:
        t0 = time.perf_counter_ns()
        self._send_bytes(payload)
        dt_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
        self._tx_ms.append(dt_ms)
        return dt_ms

    def avg_tx_ms(self) -> float:
        with self._lock:
            if not self._tx_ms:
                return 0.0
            return sum(self._tx_ms) / len(self._tx_ms)

    def active_action_names(self) -> list[str]:
        with self._lock:
            return [name for name, on in self._active_actions.items() if on]

    def action_bitmask(self, extra_actions: set[str] | None = None) -> int:
        with self._lock:
            mask = 0
            for idx, name in enumerate(RACING_ACTION_ORDER):
                if self._active_actions.get(name, False) or (
                    extra_actions is not None and name in extra_actions
                ):
                    mask |= 1 << idx
            return mask

    def touch_down(self, pointer_id: int, x: int, y: int) -> bool:
        w, h = self._get_screen_size()
        if w <= 0 or h <= 0:
            return False
        cx = max(0, min(w - 1, int(x)))
        cy = max(0, min(h - 1, int(y)))
        with self._lock:
            pkt = encode_touch_event(
                AMOTION_EVENT_ACTION_DOWN, pointer_id, cx, cy, w, h, pressure=1.0
            )
            self._transmit(pkt)
            self._active_pointers[pointer_id] = (cx, cy)
        return True

    def touch_move(self, pointer_id: int, x: int, y: int) -> bool:
        w, h = self._get_screen_size()
        if w <= 0 or h <= 0:
            return False
        cx = max(0, min(w - 1, int(x)))
        cy = max(0, min(h - 1, int(y)))
        with self._lock:
            if pointer_id not in self._active_pointers:
                return False
            pkt = encode_touch_event(
                AMOTION_EVENT_ACTION_MOVE, pointer_id, cx, cy, w, h, pressure=1.0
            )
            self._transmit(pkt)
            self._active_pointers[pointer_id] = (cx, cy)
        return True

    def touch_up(self, pointer_id: int, x: int | None = None, y: int | None = None) -> bool:
        w, h = self._get_screen_size()
        if w <= 0 or h <= 0:
            return False
        with self._lock:
            prev = self._active_pointers.pop(pointer_id, None)
            if prev is None and (x is None or y is None):
                return False
            ux = prev[0] if x is None and prev is not None else int(x or 0)
            uy = prev[1] if y is None and prev is not None else int(y or 0)
            ux = max(0, min(w - 1, ux))
            uy = max(0, min(h - 1, uy))
            pkt = encode_touch_event(
                AMOTION_EVENT_ACTION_UP, pointer_id, ux, uy, w, h, pressure=0.0
            )
            self._transmit(pkt)
        return True

    def tap(self, x: int, y: int, hold_ms: int = 35, pointer_id: int = 99) -> bool:
        """Perform a single human-like tap at frame pixel coordinates `(x, y)`."""
        if not self.touch_down(pointer_id, x, y):
            return False
        time.sleep(max(0.01, hold_ms / 1000.0))
        return self.touch_up(pointer_id, x, y)

    def set_action(self, action_name: str, pressed: bool) -> bool:
        """Press or release a named racing button on its dedicated finger channel."""
        slot = self.profile.buttons.get(action_name)
        if slot is None:
            return False
        w, h = self._get_screen_size()
        if w <= 0 or h <= 0:
            return False
        with self._lock:
            cur = self._active_actions.get(action_name, False)
            if cur == pressed:
                return False
            if pressed:
                bx, by = self.profile.pixel_pos(action_name, w, h)
                jitter = self.profile.jitter_px
                if jitter > 0:
                    bx = max(0, min(w - 1, bx + random.randint(-jitter, jitter)))
                    by = max(0, min(h - 1, by + random.randint(-jitter, jitter)))
                pkt = encode_touch_event(
                    AMOTION_EVENT_ACTION_DOWN, slot.pointer_id, bx, by, w, h, pressure=1.0
                )
                self._transmit(pkt)
                self._active_pointers[slot.pointer_id] = (bx, by)
                self._active_actions[action_name] = True
            else:
                prev = self._active_pointers.pop(slot.pointer_id, None)
                ux, uy = prev if prev is not None else self.profile.pixel_pos(action_name, w, h)
                pkt = encode_touch_event(
                    AMOTION_EVENT_ACTION_UP, slot.pointer_id, ux, uy, w, h, pressure=0.0
                )
                self._transmit(pkt)
                self._active_actions[action_name] = False
        return True

    def release_all(self) -> int:
        """Emergency panic release: lift every currently held finger immediately."""
        w, h = self._get_screen_size()
        released = 0
        with self._lock:
            items = list(self._active_pointers.items())
            self._active_pointers.clear()
            for name in list(self._active_actions.keys()):
                self._active_actions[name] = False
            if w > 0 and h > 0:
                for pid, (ux, uy) in items:
                    try:
                        pkt = encode_touch_event(
                            AMOTION_EVENT_ACTION_UP, pid, ux, uy, w, h, pressure=0.0
                        )
                        self._transmit(pkt)
                        released += 1
                    except Exception:  # noqa: BLE001
                        pass
        return released


# ---------------------------------------------------------------------------
# Synchronized Frame + Action Dataset Recorder (for RTX 5080 Imitation Learning)
# ---------------------------------------------------------------------------


class DemonstrationRecorder:
    """Async frame + 6-channel action recorder for Behavior Cloning / DAgger."""

    def __init__(
        self,
        root_dir: Path | None = None,
        *,
        target_size: tuple[int, int] = (256, 144),
        max_fps: float = 30.0,
        jpeg_quality: int = 85,
    ) -> None:
        self._root_dir = root_dir or RECORDINGS_DIR
        self.target_size = target_size
        self.min_interval_ns = int(1_000_000_000 / max(1.0, max_fps))
        self.jpeg_quality = jpeg_quality
        self._queue: queue.Queue[
            tuple[int, np.ndarray, int, list[str], int, str] | None
        ] = queue.Queue(maxsize=120)
        self._thread: threading.Thread | None = None
        self._running = False
        self._last_capture_ns = 0
        self.session_dir: Path | None = None
        self.frame_count = 0
        self.labeled_frame_count = 0
        self.dropped_count = 0
        self._started_at = 0.0

    @property
    def active(self) -> bool:
        return self._running

    def start(self, *, label: str = "practice", profile_id: str = "qq_speed_landscape") -> Path:
        if self._running and self.session_dir is not None:
            return self.session_dir
        stamp = time.strftime("%Y%m%d_%H%M%S")
        safe_lbl = re.sub(r"[^a-zA-Z0-9_-]", "_", label).strip("_") or "practice"
        self.session_dir = self._root_dir / f"{stamp}_{safe_lbl}"
        (self.session_dir / "frames").mkdir(parents=True, exist_ok=True)
        meta = {
            "schema": "elara-mobile-pilot-demo/1.0",
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "label": safe_lbl,
            "profile_id": profile_id,
            "target_size": list(self.target_size),
            "action_order": list(RACING_ACTION_ORDER),
        }
        (self.session_dir / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self.frame_count = 0
        self.labeled_frame_count = 0
        self.dropped_count = 0
        self._last_capture_ns = 0
        self._started_at = time.time()
        self._running = True
        self._thread = threading.Thread(
            target=self._writer_loop, name="mobile-pilot-recorder", daemon=True
        )
        self._thread.start()
        return self.session_dir

    def push(
        self,
        frame_rgb: np.ndarray,
        *,
        bitmask: int,
        active_actions: list[str],
        pts_us: int = 0,
        source: str = "human",
    ) -> bool:
        if not self._running:
            return False
        now_ns = time.perf_counter_ns()
        if self._last_capture_ns and (now_ns - self._last_capture_ns) < self.min_interval_ns:
            return False
        self._last_capture_ns = now_ns
        try:
            item = (now_ns, frame_rgb.copy(), bitmask, list(active_actions), pts_us, source)
            self._queue.put_nowait(item)
            return True
        except queue.Full:
            self.dropped_count += 1
            return False

    def _writer_loop(self) -> None:
        assert self.session_dir is not None
        frames_dir = self.session_dir / "frames"
        log_path = self.session_dir / "actions.jsonl"
        with log_path.open("a", encoding="utf-8") as fh:
            while True:
                item = self._queue.get()
                if item is None:
                    break
                ts_ns, rgb, bitmask, active_actions, pts_us, source = item
                idx = self.frame_count
                fname = f"f_{idx:06d}.jpg"
                img = Image.fromarray(rgb)
                if img.size != self.target_size:
                    img = img.resize(self.target_size, Image.Resampling.BILINEAR)
                img.save(frames_dir / fname, format="JPEG", quality=self.jpeg_quality)
                vec = [
                    1 if (bitmask & (1 << i)) else 0
                    for i in range(len(RACING_ACTION_ORDER))
                ]
                rec = {
                    "idx": idx,
                    "ts_ns": ts_ns,
                    "pts_us": pts_us,
                    "file": f"frames/{fname}",
                    "mask": bitmask,
                    "vec": vec,
                    "actions": active_actions,
                    "source": source,
                }
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                self.frame_count += 1
                if bitmask != 0:
                    self.labeled_frame_count += 1

    def stop(self) -> dict[str, Any]:
        if not self._running:
            return {
                "frames": self.frame_count,
                "labeled_frames": self.labeled_frame_count,
                "dropped": self.dropped_count,
                "dir": "",
            }
        self._running = False
        self._queue.put(None)
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        summary = {
            "frames": self.frame_count,
            "labeled_frames": self.labeled_frame_count,
            "dropped": self.dropped_count,
            "duration_sec": round(max(0.0, time.time() - self._started_at), 2),
            "dir": str(self.session_dir or ""),
        }
        if self.session_dir is not None and (self.session_dir / "meta.json").is_file():
            try:
                meta = json.loads((self.session_dir / "meta.json").read_text(encoding="utf-8"))
                meta.update(summary)
                (self.session_dir / "meta.json").write_text(
                    json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            except Exception:  # noqa: BLE001
                pass
        return summary


# ---------------------------------------------------------------------------
# Zero-Root Hardware Touchscreen Reader (`adb shell getevent -l`)
# Allows natural thumb driving directly on phone while recording AI datasets!
# ---------------------------------------------------------------------------


def rotate_touch_norm(rx: float, ry: float, rotation: int) -> tuple[float, float]:
    """Map raw portrait touchscreen [0..1]x[0..1] to display normalized coords."""
    r = rotation % 4
    if r == 1:  # ROTATION_90 (CCW landscape, charging port right)
        nx, ny = ry, 1.0 - rx
    elif r == 2:  # ROTATION_180
        nx, ny = 1.0 - rx, 1.0 - ry
    elif r == 3:  # ROTATION_270 (CW landscape, charging port left)
        nx, ny = 1.0 - ry, rx
    else:  # ROTATION_0 (portrait)
        nx, ny = rx, ry
    return max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny))


def parse_primary_touch_device(getevent_pl_output: str) -> tuple[str, int, int] | None:
    """Pick the primary display touchscreen `(dev_path, max_x, max_y)` from `getevent -pl`."""
    blocks = re.split(r"(?=add device \d+:)", getevent_pl_output or "")
    best: tuple[int, str, int, int] | None = None
    for block in blocks:
        m_dev = re.search(r"add device \d+:\s*(\S+)", block)
        if not m_dev:
            continue
        if "INPUT_PROP_DIRECT" not in block or "ABS_MT_POSITION_X" not in block:
            continue
        mx = re.search(r"ABS_MT_POSITION_X\s*:.*?max\s+(\d+)", block)
        my = re.search(r"ABS_MT_POSITION_Y\s*:.*?max\s+(\d+)", block)
        if not mx or not my:
            continue
        max_x, max_y = int(mx.group(1)), int(my.group(1))
        area = max_x * max_y
        if area <= 0:
            continue
        if best is None or area > best[0]:
            best = (area, m_dev.group(1), max_x, max_y)
    if best is None:
        return None
    return best[1], best[2], best[3]


def match_touch_points_to_actions(
    points: list[tuple[float, float]],
    profile: RacingPadProfile,
    *,
    hit_radius: float = 0.095,
) -> set[str]:
    """Map normalized finger positions `(nx, ny)` to calibrated button actions."""
    matched: set[str] = set()
    for px, py in points:
        best_name = ""
        best_dist = hit_radius
        for name, slot in profile.buttons.items():
            # Slightly widen vertical distance weight since landscape aspect ~2.2:1
            dx = px - slot.nx
            dy = (py - slot.ny) * 0.52
            dist = (dx * dx + dy * dy) ** 0.5
            if dist <= best_dist:
                best_dist = dist
                best_name = name
        if best_name:
            matched.add(best_name)
    return matched


class PhoneTouchReader:
    """Background 120Hz hardware multi-touch listener via `adb shell getevent -l`."""

    def __init__(self, adb_path: str, serial: str, profile: RacingPadProfile) -> None:
        self._adb_path = adb_path
        self._serial = serial
        self.profile = profile
        self.device_path = ""
        self.max_x = 1
        self.max_y = 1
        self.rotation = 0
        self.active = False

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._proc: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        # MT Protocol B slot -> (tracking_id, raw_x, raw_y)
        self._cur_slot = 0
        self._slots: dict[int, list[int]] = {}
        self._committed_points: list[tuple[float, float]] = []

    def refresh_rotation(self, is_landscape_hint: bool) -> int:
        """Query display 0 rotation from Android (`0/1/2/3`), falling back safely."""
        rot = 1 if is_landscape_hint else 0
        try:
            proc = subprocess.run(
                [self._adb_path, "-s", self._serial, "shell", "dumpsys", "window", "displays"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            txt = proc.stdout or ""
            m = re.search(r"mCurrentRotation=ROTATION_(\d+)", txt)
            if m:
                deg = int(m.group(1))
                rot = (deg // 90) % 4
            else:
                m2 = re.search(r"mCurrentOrientation=(\d)", txt)
                if m2:
                    rot = int(m2.group(1)) % 4
        except Exception:  # noqa: BLE001
            pass
        if is_landscape_hint and rot in (0, 2):
            rot = 1
        elif not is_landscape_hint and rot in (1, 3):
            rot = 0
        self.rotation = rot
        return rot

    def start_async(self, is_landscape_hint: bool = False) -> None:
        """Start hardware touchscreen discovery & getevent reader without blocking UI."""
        threading.Thread(
            target=self.start,
            args=(is_landscape_hint,),
            name="phone-touch-init",
            daemon=True,
        ).start()

    def refresh_rotation_async(self, is_landscape_hint: bool) -> None:
        """Update display rotation asynchronously so video decoding never stalls."""
        # Immediately apply sensible orientation hint before dumpsys finishes
        if is_landscape_hint and self.rotation in (0, 2):
            self.rotation = 1
        elif not is_landscape_hint and self.rotation in (1, 3):
            self.rotation = 0
        threading.Thread(
            target=self.refresh_rotation,
            args=(is_landscape_hint,),
            name="phone-touch-rot",
            daemon=True,
        ).start()

    def start(self, is_landscape_hint: bool = False) -> bool:
        if self.active:
            return True
        try:
            proc = subprocess.run(
                [self._adb_path, "-s", self._serial, "shell", "getevent", "-pl"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except Exception:  # noqa: BLE001
            return False
        parsed = parse_primary_touch_device(proc.stdout or "")
        if parsed is None:
            return False
        self.device_path, self.max_x, self.max_y = parsed
        self.refresh_rotation(is_landscape_hint)
        self._stop.clear()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._proc = subprocess.Popen(
                [self._adb_path, "-s", self._serial, "shell", "getevent", "-l", self.device_path],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
                creationflags=flags,
            )
        except Exception:  # noqa: BLE001
            return False
        self.active = True
        self._thread = threading.Thread(
            target=self._read_loop, name="phone-touch-getevent", daemon=True
        )
        self._thread.start()
        return True

    def _read_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            self.active = False
            return
        for raw_line in proc.stdout:
            if self._stop.is_set():
                break
            parts = raw_line.strip().split()
            if len(parts) < 3:
                continue
            ev_type, ev_code, ev_val = parts[0], parts[1], parts[2]
            try:
                val = int(ev_val, 16)
            except ValueError:
                continue

            if ev_type == "EV_ABS":
                if ev_code == "ABS_MT_SLOT":
                    self._cur_slot = val
                elif ev_code == "ABS_MT_TRACKING_ID":
                    if val == 0xFFFFFFFF:
                        self._slots.pop(self._cur_slot, None)
                    else:
                        slot = self._slots.setdefault(self._cur_slot, [val, 0, 0])
                        slot[0] = val
                elif ev_code == "ABS_MT_POSITION_X":
                    slot = self._slots.setdefault(self._cur_slot, [1, 0, 0])
                    slot[1] = val
                elif ev_code == "ABS_MT_POSITION_Y":
                    slot = self._slots.setdefault(self._cur_slot, [1, 0, 0])
                    slot[2] = val
            elif ev_type == "EV_SYN" and ev_code == "SYN_REPORT":
                pts: list[tuple[float, float]] = []
                rot = self.rotation
                mx = float(max(1, self.max_x))
                my = float(max(1, self.max_y))
                for _sid, (_tid, rx_i, ry_i) in list(self._slots.items()):
                    pts.append(rotate_touch_norm(rx_i / mx, ry_i / my, rot))
                with self._lock:
                    self._committed_points = pts
        self.active = False

    def active_points(self) -> list[tuple[float, float]]:
        with self._lock:
            return list(self._committed_points)

    def active_actions(self) -> set[str]:
        pts = self.active_points()
        if not pts:
            return set()
        return match_touch_points_to_actions(pts, self.profile)

    def stop(self) -> None:
        self._stop.set()
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=1.5)
            except Exception:  # noqa: BLE001
                try:
                    self._proc.kill()
                except Exception:  # noqa: BLE001
                    pass
            self._proc = None
        with self._lock:
            self._committed_points = []
        self._slots.clear()
        self.active = False


# ---------------------------------------------------------------------------
# Live scrcpy v5.2 Session (60fps Hardware NVDEC + TCP_NODELAY Multi-Touch)
# ---------------------------------------------------------------------------


@dataclass
class FramePacket:
    """Latest decoded RGB frame + exact timing telemetry."""

    rgb: np.ndarray
    width: int
    height: int
    seq: int
    pts_us: int
    recv_ns: int
    decode_ms: float


class ScrcpyPilotSession:
    """Live USB scrcpy v5.2 video+touch session with NVDEC decode and latency probe."""

    def __init__(
        self,
        *,
        serial: str = "",
        max_size: int = 960,
        max_fps: int = 60,
        bit_rate: int = 6_000_000,
        prefer_nvdec: bool = True,
        profile: RacingPadProfile | None = None,
        runtime: ScrcpyRuntime | None = None,
    ) -> None:
        self.runtime = runtime or detect_scrcpy_runtime()
        self.serial = serial
        self.max_size = max_size
        self.max_fps = max_fps
        self.bit_rate = bit_rate
        self.prefer_nvdec = prefer_nvdec

        self.device_name = ""
        self.video_width = 0
        self.video_height = 0
        # Dedicated session-header dimensions required verbatim by scrcpy Controller.java
        self.control_width = 0
        self.control_height = 0
        self.decoder_name = ""
        self.connected = False
        self.last_error = ""
        self.server_log_tail = ""

        self._local_port = 0
        self._scid = ""
        self._server_proc: subprocess.Popen[bytes] | None = None
        self._video_sock: socket.socket | None = None
        self._ctrl_sock: socket.socket | None = None
        self._ctrl_send_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._decode_thread: threading.Thread | None = None

        self._frame_lock = threading.Lock()
        self._latest_frame: FramePacket | None = None
        self._frame_seq = 0
        self._frame_times_ns: deque[int] = deque(maxlen=120)
        self._decode_ms_hist: deque[float] = deque(maxlen=120)

        self.touch = MultiTouchController(
            send_bytes_fn=self._send_control_bytes,
            get_screen_size_fn=self.control_screen_size,
            profile=profile or load_profile(),
        )
        self.phone_touch: PhoneTouchReader | None = None
        self.recorder = DemonstrationRecorder()
        self.record_source_fn: Any = None

    def screen_size(self) -> tuple[int, int]:
        return self.video_width, self.video_height

    def control_screen_size(self) -> tuple[int, int]:
        """Exact session-header size expected by scrcpy-server PositionMapper."""
        if self.control_width > 0 and self.control_height > 0:
            return self.control_width, self.control_height
        return self.video_width, self.video_height

    def _send_control_bytes(self, payload: bytes) -> None:
        sock = self._ctrl_sock
        if sock is None:
            raise ConnectionError("Control socket is not connected")
        with self._ctrl_send_lock:
            sock.sendall(payload)

    def _adb(self, *args: str, timeout: float = 10.0) -> subprocess.CompletedProcess[str]:
        cmd = [self.runtime.adb_path]
        if self.serial:
            cmd.extend(["-s", self.serial])
        cmd.extend(args)
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    def start(self) -> None:
        if self.connected:
            return
        if not self.runtime.ready:
            raise RuntimeError(self.runtime.detail)

        devices = list_adb_devices(self.runtime)
        ready_devs = [d for d in devices if d.ready]
        if not self.serial:
            if not ready_devs:
                if devices:
                    raise RuntimeError(f"检测到设备 {devices[0].serial}，但{devices[0].hint()}")
                raise RuntimeError("未检测到已连接 Android 设备（请用数据线连接并开启 USB 调试）")
            self.serial = ready_devs[0].serial

        # 1. Push scrcpy-server
        push = self._adb("push", self.runtime.scrcpy_server_path, SC_DEVICE_SERVER_PATH, timeout=20)
        if push.returncode != 0:
            raise RuntimeError(f"adb push scrcpy-server 失败: {push.stderr or push.stdout}")

        # 2. Setup adb forward tunnel
        self._scid = f"{secrets.randbelow(0x7FFFFFFF):08x}"
        self._local_port = _pick_free_local_port()
        fwd = self._adb(
            "forward",
            f"tcp:{self._local_port}",
            f"localabstract:scrcpy_{self._scid}",
            timeout=8,
        )
        if fwd.returncode != 0:
            raise RuntimeError(f"adb forward 失败: {fwd.stderr or fwd.stdout}")

        # 3. Launch scrcpy-server v5.2 on device
        server_cmd = [
            self.runtime.adb_path,
            "-s",
            self.serial,
            "shell",
            f"CLASSPATH={SC_DEVICE_SERVER_PATH}",
            "app_process",
            "/",
            "com.genymobile.scrcpy.Server",
            self.runtime.scrcpy_version,
            f"scid={self._scid}",
            "log_level=warn",
            "audio=false",
            "video_codec=h264",
            f"max_size={self.max_size}",
            f"max_fps={self.max_fps}",
            f"video_bit_rate={self.bit_rate}",
            "tunnel_forward=true",
            "control=true",
            "stay_awake=true",
            "clipboard_autosync=false",
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._server_proc = subprocess.Popen(
            server_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
        )

        try:
            # 4. Connect video socket (retry until dummy byte arrives)
            video_sock = self._connect_with_dummy_byte(self._local_port, attempts=60, delay=0.1)
            ctrl_sock = socket.create_connection(("127.0.0.1", self._local_port), timeout=5.0)
            ctrl_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

            # Remove adb forward now that both sockets are established
            self._adb("forward", "--remove", f"tcp:{self._local_port}", timeout=5)

            # 5. Read 64-byte device name + 4-byte codec id + initial 12-byte session header
            video_sock.settimeout(8.0)
            raw_name = _recv_exact(video_sock, SC_DEVICE_NAME_LENGTH)
            self.device_name = raw_name.split(b"\x00", 1)[0].decode("utf-8", "ignore").strip()
            codec_id = struct.unpack(">I", _recv_exact(video_sock, 4))[0]
            if codec_id != SC_CODEC_ID_H264:
                raise RuntimeError(f"非预期的视频编码 ID: 0x{codec_id:08x}（期望 h264）")

            init_hdr = parse_video_header(_recv_exact(video_sock, SC_PACKET_HEADER_SIZE))
            if not init_hdr.is_session or init_hdr.width <= 0 or init_hdr.height <= 0:
                raise RuntimeError(f"无效的 scrcpy 会话头: {init_hdr}")
            self.video_width = init_hdr.width
            self.video_height = init_hdr.height
            self.control_width = init_hdr.width
            self.control_height = init_hdr.height
            video_sock.settimeout(2.0)

            self._video_sock = video_sock
            self._ctrl_sock = ctrl_sock
            self._stop_event.clear()
            self.connected = True
            self.last_error = ""

            # Drain scrcpy-server stdout/stderr so pipes never block on Windows
            if self._server_proc is not None:
                for pipe in (self._server_proc.stdout, self._server_proc.stderr):
                    if pipe is not None:
                        threading.Thread(
                            target=self._drain_server_pipe,
                            args=(pipe,),
                            name="scrcpy-srv-log",
                            daemon=True,
                        ).start()

            self._decode_thread = threading.Thread(
                target=self._video_loop, name="scrcpy-video-decode", daemon=True
            )
            self._decode_thread.start()

            # Non-blocking hardware touchscreen reader so connect never freezes UI
            reader = PhoneTouchReader(self.runtime.adb_path, self.serial, self.touch.profile)
            self.phone_touch = reader
            reader.start_async(is_landscape_hint=self.control_width > self.control_height)
        except Exception:
            self.stop()
            raise

    def _drain_server_pipe(self, pipe: Any) -> None:
        try:
            for raw in pipe:
                line = raw.decode("utf-8", "ignore").strip()
                if line:
                    self.server_log_tail = line[-240:]
        except Exception:  # noqa: BLE001
            pass

    def _connect_with_dummy_byte(
        self, port: int, *, attempts: int = 60, delay: float = 0.1
    ) -> socket.socket:
        last_err: Exception | None = None
        for _ in range(attempts):
            if self._server_proc is not None and self._server_proc.poll() is not None:
                err_out = ""
                if self._server_proc.stderr is not None:
                    err_out = self._server_proc.stderr.read().decode("utf-8", "ignore").strip()
                raise RuntimeError(f"手机端 scrcpy-server 提前退出: {err_out or 'unknown'}")
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(0.6)
            try:
                sock.connect(("127.0.0.1", port))
                dummy = sock.recv(1)
                if len(dummy) == 1:
                    return sock
                sock.close()
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                sock.close()
            time.sleep(delay)
        raise RuntimeError(f"连接 scrcpy-server 超时（端口 {port}）: {last_err}")

    def _create_decoder(self) -> tuple[Any, str]:
        import av

        order = ["h264_cuvid", "h264"] if self.prefer_nvdec else ["h264"]
        last_exc: Exception | None = None
        for name in order:
            try:
                ctx = av.CodecContext.create(name, "r")
                if name == "h264":
                    ctx.thread_type = "SLICE"
                ctx.open()
                return ctx, name
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
        raise RuntimeError(f"无法初始化 PyAV H.264 解码器: {last_exc}")

    def _video_loop(self) -> None:
        import av

        merger = ConfigPacketMerger()
        codec_ctx, self.decoder_name = self._create_decoder()
        sock = self._video_sock
        assert sock is not None

        while not self._stop_event.is_set():
            try:
                raw_hdr = _recv_exact(sock, SC_PACKET_HEADER_SIZE)
            except TimeoutError:
                continue
            except Exception as exc:  # noqa: BLE001
                if not self._stop_event.is_set():
                    self.last_error = f"视频流中断: {exc}"
                break

            hdr = parse_video_header(raw_hdr)
            if hdr.is_session:
                if hdr.width > 0 and hdr.height > 0:
                    # Release any active virtual fingers before orientation/size changes
                    try:
                        self.touch.release_all()
                    except Exception:  # noqa: BLE001
                        pass
                    self.control_width = hdr.width
                    self.control_height = hdr.height
                    self.video_width = hdr.width
                    self.video_height = hdr.height
                    merger.reset()
                    codec_ctx, self.decoder_name = self._create_decoder()
                    if self.phone_touch is not None:
                        self.phone_touch.refresh_rotation_async(
                            self.control_width > self.control_height
                        )
                continue

            if hdr.packet_size <= 0 or hdr.packet_size > SC_PACKET_MAX_SIZE:
                self.last_error = f"异常包长度: {hdr.packet_size}"
                break

            try:
                payload = _recv_exact(sock, hdr.packet_size)
            except Exception as exc:  # noqa: BLE001
                if not self._stop_event.is_set():
                    self.last_error = f"读取帧数据中断: {exc}"
                break

            recv_ns = time.perf_counter_ns()
            merged = merger.merge(payload, is_config=hdr.is_config, is_keyframe=hdr.is_keyframe)
            if merged is None:
                continue

            t_dec0 = time.perf_counter_ns()
            try:
                pkt = av.Packet(merged)
                frames = codec_ctx.decode(pkt)
            except Exception:
                # If NVDEC rejects an unusual mobile H.264 profile, fall back seamlessly to CPU
                if self.decoder_name == "h264_cuvid":
                    self.prefer_nvdec = False
                    codec_ctx, self.decoder_name = self._create_decoder()
                    try:
                        frames = codec_ctx.decode(av.Packet(merged))
                    except Exception:
                        continue
                else:
                    continue

            if not frames:
                continue
            # Keep only the newest decoded frame to guarantee zero stale-frame queueing
            frame = frames[-1]
            rgb = frame.to_ndarray(format="rgb24")
            dec_ms = (time.perf_counter_ns() - t_dec0) / 1_000_000.0
            now_ns = time.perf_counter_ns()

            with self._frame_lock:
                self._frame_seq += 1
                self.video_height, self.video_width = int(rgb.shape[0]), int(rgb.shape[1])
                self._latest_frame = FramePacket(
                    rgb=rgb,
                    width=self.video_width,
                    height=self.video_height,
                    seq=self._frame_seq,
                    pts_us=hdr.pts_us,
                    recv_ns=recv_ns,
                    decode_ms=dec_ms,
                )
                self._frame_times_ns.append(now_ns)
                self._decode_ms_hist.append(dec_ms)

            if self.recorder.active:
                phone_acts = self.phone_touch.active_actions() if self.phone_touch else set()
                merged_acts = sorted(set(self.touch.active_action_names()) | phone_acts)
                merged_mask = self.touch.action_bitmask(extra_actions=phone_acts)
                src_tag = "human"
                if callable(self.record_source_fn):
                    try:
                        src_tag = str(self.record_source_fn(bool(phone_acts)) or "human")
                    except TypeError:
                        try:
                            src_tag = str(self.record_source_fn() or "human")
                        except Exception:  # noqa: BLE001
                            src_tag = "human"
                    except Exception:  # noqa: BLE001
                        src_tag = "human"
                self.recorder.push(
                    rgb,
                    bitmask=merged_mask,
                    active_actions=merged_acts,
                    pts_us=hdr.pts_us,
                    source=src_tag,
                )

        self.connected = False

    def latest_frame(self) -> FramePacket | None:
        with self._frame_lock:
            return self._latest_frame

    def telemetry(self) -> dict[str, Any]:
        with self._frame_lock:
            times = list(self._frame_times_ns)
            decs = list(self._decode_ms_hist)
            latest = self._latest_frame
        fps = 0.0
        if len(times) >= 2:
            span_s = (times[-1] - times[0]) / 1_000_000_000.0
            if span_s > 0.05:
                fps = (len(times) - 1) / span_s
        dec_avg = (sum(decs) / len(decs)) if decs else 0.0
        dec_p95 = sorted(decs)[int(len(decs) * 0.95)] if decs else 0.0
        age_ms = (
            (time.perf_counter_ns() - latest.recv_ns) / 1_000_000.0 if latest is not None else 0.0
        )
        phone_pts = self.phone_touch.active_points() if self.phone_touch else []
        phone_acts = sorted(self.phone_touch.active_actions()) if self.phone_touch else []
        merged_acts = sorted(set(self.touch.active_action_names()) | set(phone_acts))
        return {
            "connected": self.connected,
            "serial": self.serial,
            "device_name": self.device_name,
            "width": self.video_width,
            "height": self.video_height,
            "decoder": self.decoder_name,
            "fps": round(fps, 1),
            "decode_ms_avg": round(dec_avg, 2),
            "decode_ms_p95": round(dec_p95, 2),
            "touch_tx_ms_avg": round(self.touch.avg_tx_ms(), 3),
            "frame_age_ms": round(age_ms, 1),
            "active_actions": merged_acts,
            "phone_touch_active": bool(self.phone_touch and self.phone_touch.active),
            "phone_touch_points": phone_pts,
            "phone_touch_actions": phone_acts,
            "recording": self.recorder.active,
            "recorded_frames": self.recorder.frame_count,
            "labeled_frames": self.recorder.labeled_frame_count,
            "last_error": self.last_error,
        }

    def measure_touch_to_frame_latency(
        self,
        *,
        tap_nx: float = 0.5,
        tap_ny: float = 0.5,
        timeout_ms: int = 450,
        delta_threshold: float = 2.2,
    ) -> dict[str, Any]:
        """Measure true closed-loop latency: touch TX -> phone render -> USB -> NVDEC frame.

        Tip: Run on a responsive UI (e.g. phone screen with button feedback or touch ripple).
        """
        base = self.latest_frame()
        if base is None:
            return {"ok": False, "error": "尚未收到视频帧"}
        w, h = base.width, base.height
        x = int(round(max(0.05, min(0.95, tap_nx)) * (w - 1)))
        y = int(round(max(0.05, min(0.95, tap_ny)) * (h - 1)))
        # Watch a 120x120 ROI around the tap plus full-frame coarse diff
        x0, x1 = max(0, x - 60), min(w, x + 60)
        y0, y1 = max(0, y - 60), min(h, y + 60)
        ref_roi = base.rgb[y0:y1, x0:x1].astype(np.int16)
        ref_full = base.rgb[::8, ::8].astype(np.int16)
        start_seq = base.seq

        t0_ns = time.perf_counter_ns()
        self.touch.touch_down(98, x, y)
        detected_ms: float | None = None
        peak_delta = 0.0
        try:
            deadline = t0_ns + timeout_ms * 1_000_000
            last_seq = start_seq
            while time.perf_counter_ns() < deadline:
                cur = self.latest_frame()
                if cur is not None and cur.seq > last_seq and cur.width == w and cur.height == h:
                    last_seq = cur.seq
                    cur_roi = cur.rgb[y0:y1, x0:x1].astype(np.int16)
                    roi_diff = float(np.mean(np.abs(cur_roi - ref_roi)))
                    cur_full = cur.rgb[::8, ::8].astype(np.int16)
                    full_diff = float(np.mean(np.abs(cur_full - ref_full)))
                    peak_delta = max(peak_delta, roi_diff, full_diff)
                    if roi_diff >= delta_threshold or full_diff >= delta_threshold:
                        detected_ms = (time.perf_counter_ns() - t0_ns) / 1_000_000.0
                        break
                time.sleep(0.002)
        finally:
            self.touch.touch_up(98, x, y)

        if detected_ms is None:
            return {
                "ok": False,
                "error": "未检测到点击引起的画面变化（请确保点击点有按钮反馈或已开启显示点按操作）",
                "peak_delta": round(peak_delta, 2),
                "touch_tx_ms": round(self.touch.avg_tx_ms(), 3),
                "decode_ms": self.telemetry()["decode_ms_avg"],
            }
        return {
            "ok": True,
            "roundtrip_ms": round(detected_ms, 1),
            "touch_tx_ms": round(self.touch.avg_tx_ms(), 3),
            "decode_ms": self.telemetry()["decode_ms_avg"],
            "peak_delta": round(peak_delta, 2),
            "decoder": self.decoder_name,
        }

    def stop(self) -> None:
        self._stop_event.set()
        if self.phone_touch is not None:
            self.phone_touch.stop()
            self.phone_touch = None
        if self.recorder.active:
            self.recorder.stop()
        try:
            self.touch.release_all()
        except Exception:  # noqa: BLE001
            pass
        for sock_attr in ("_ctrl_sock", "_video_sock"):
            s = getattr(self, sock_attr)
            if s is not None:
                try:
                    s.close()
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, sock_attr, None)
        if self._decode_thread is not None and self._decode_thread.is_alive():
            self._decode_thread.join(timeout=2.0)
        if self._server_proc is not None:
            try:
                self._server_proc.terminate()
                self._server_proc.wait(timeout=2.0)
            except Exception:  # noqa: BLE001
                try:
                    self._server_proc.kill()
                except Exception:  # noqa: BLE001
                    pass
            self._server_proc = None
        if self._local_port and self.serial:
            try:
                self._adb("forward", "--remove", f"tcp:{self._local_port}", timeout=3)
            except Exception:  # noqa: BLE001
                pass
        self.connected = False


def list_recordings(limit: int = 20) -> list[dict[str, Any]]:
    """Return recent recorded driving datasets for Behavior Cloning / DAgger."""
    if not RECORDINGS_DIR.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for folder in sorted(RECORDINGS_DIR.iterdir(), key=lambda p: p.name, reverse=True):
        if not folder.is_dir():
            continue
        meta_file = folder / "meta.json"
        if not meta_file.is_file():
            continue
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            meta["dir"] = str(folder)
            out.append(meta)
        except Exception:  # noqa: BLE001
            continue
        if len(out) >= limit:
            break
    return out
