"""Host <-> Android Phone Self-Control Bridge with 5-Permission Guardrails & Emergency Stop."""

from __future__ import annotations

import base64
import json
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any

from elara_omni.config import DATA_DIR

PHONE_CONFIG_FILE = DATA_DIR / "phone_control.json"
_DEFAULT_PERMS: dict[str, bool] = {
    "tap": True,
    "swipe": True,
    "text": True,
    "apps": True,
    "screenshot": True,
}
_HIGH_RISK_WORDS = (
    "支付密码",
    "确认付款",
    "立即支付",
    "转账确认",
    "银行卡密码",
    "恢复出厂",
    "格式化手机",
    "抹掉所有内容",
    "确认卸载",
)


class PhoneControlBridge:
    """Bidirectional command queue connecting ELARA Omni Agent with Android AccessibilityService."""

    def __init__(self, config_path: Path | None = None) -> None:
        self._config_path = config_path or PHONE_CONFIG_FILE
        self._lock = threading.Lock()
        self._enabled: bool = False
        self._permissions: dict[str, bool] = dict(_DEFAULT_PERMS)
        self._load_config()

        self._device_name: str = ""
        self._accessibility_enabled: bool = False
        self._screen_w: int = 0
        self._screen_h: int = 0
        self._android_sdk: int = 0
        self._foreground_package: str = ""
        self._background_service: bool = False
        self._last_seen: float = 0.0
        self._last_screen_bytes: bytes = b""
        self._last_nodes: list[dict[str, Any]] = []
        self._stop_until: float = 0.0

        self._queue: deque[dict[str, Any]] = deque()
        self._pending: dict[str, dict[str, Any]] = {}

    def _load_config(self) -> None:
        try:
            if self._config_path.is_file():
                raw = json.loads(self._config_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._enabled = bool(raw.get("enabled", False))
                    perms = raw.get("permissions")
                    if isinstance(perms, dict):
                        for k in _DEFAULT_PERMS:
                            if k in perms:
                                self._permissions[k] = bool(perms[k])
        except (OSError, ValueError):
            pass

    def _save_config(self) -> None:
        try:
            self._config_path.parent.mkdir(parents=True, exist_ok=True)
            self._config_path.write_text(
                json.dumps(
                    {"enabled": self._enabled, "permissions": self._permissions},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except OSError:
            pass

    def is_connected(self) -> bool:
        with self._lock:
            return (time.time() - self._last_seen) < 32.0

    def heartbeat(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._last_seen = time.time()
            if "device_name" in payload:
                self._device_name = str(payload.get("device_name") or "")[:80]
            if "accessibility_enabled" in payload:
                self._accessibility_enabled = bool(payload.get("accessibility_enabled"))
            if "background_service" in payload:
                self._background_service = bool(payload.get("background_service"))
            if "screen_w" in payload:
                self._screen_w = int(payload.get("screen_w") or 0)
            if "screen_h" in payload:
                self._screen_h = int(payload.get("screen_h") or 0)
            if "android_sdk" in payload:
                self._android_sdk = int(payload.get("android_sdk") or 0)
            if "foreground_package" in payload:
                self._foreground_package = str(payload.get("foreground_package") or "")[:120]
        return self.status()

    def update_config(
        self, *, enabled: bool | None = None, permissions: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        with self._lock:
            if enabled is not None:
                self._enabled = bool(enabled)
            if isinstance(permissions, dict):
                for k in _DEFAULT_PERMS:
                    if k in permissions:
                        self._permissions[k] = bool(permissions[k])
            self._save_config()
        return self.status()

    def status(self) -> dict[str, Any]:
        with self._lock:
            connected = (time.time() - self._last_seen) < 32.0
            return {
                "connected": connected,
                "enabled": self._enabled,
                "accessibility_enabled": self._accessibility_enabled if connected else False,
                "background_service": self._background_service if connected else False,
                "device_name": self._device_name if connected else "",
                "screen_w": self._screen_w,
                "screen_h": self._screen_h,
                "android_sdk": self._android_sdk,
                "foreground_package": self._foreground_package if connected else "",
                "permissions": dict(self._permissions),
                "has_screen": bool(self._last_screen_bytes),
                "nodes_count": len(self._last_nodes),
            }

    def latest_screen_jpeg(self) -> bytes:
        with self._lock:
            return self._last_screen_bytes

    def poll_command(self) -> dict[str, Any] | None:
        with self._lock:
            self._last_seen = time.time()
            if not self._queue:
                return None
            return self._queue.popleft()

    def complete_command(self, cmd_id: str, result: dict[str, Any]) -> bool:
        with self._lock:
            b64 = str(result.get("jpeg_b64") or "")
            if b64:
                try:
                    self._last_screen_bytes = base64.b64decode(b64)
                except ValueError:
                    pass
            if isinstance(result.get("nodes"), list):
                self._last_nodes = result["nodes"][:120]
            if result.get("package"):
                self._foreground_package = str(result.get("package") or "")[:120]
            if result.get("screen_w"):
                self._screen_w = int(result.get("screen_w") or 0)
            if result.get("screen_h"):
                self._screen_h = int(result.get("screen_h") or 0)
            slot = self._pending.get(cmd_id)
            if slot is None:
                return False
            slot["result"] = result
            slot["event"].set()
            return True

    def emergency_stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop_until = time.time() + 2.5
            self._queue.clear()
            for slot in list(self._pending.values()):
                slot["result"] = {"ok": False, "message": "已紧急停止手机操控"}
                slot["event"].set()
            self._pending.clear()
        return {"ok": True, "message": "已紧急中止全部手机操控指令"}

    def _permission_for_action(self, action: str, params: dict[str, Any]) -> str:
        if action in ("tap", "long_press", "global_key", "media_control"):
            return "tap"
        if action == "swipe":
            return "swipe"
        if action == "input_text":
            return "text"
        if action in ("list_apps", "launch_app"):
            return "apps"
        if action == "screenshot" or (action == "ui_tree" and params.get("with_screenshot")):
            return "screenshot"
        return ""

    def execute(
        self, action: str, params: dict[str, Any] | None = None, *, timeout_s: float = 12.0
    ) -> dict[str, Any]:
        payload = dict(params or {})
        payload["action"] = action

        with self._lock:
            if time.time() < self._stop_until:
                return {"ok": False, "message": "刚刚触发了手机操控急停，请确认后再继续。"}
            connected = (time.time() - self._last_seen) < 32.0
            enabled = self._enabled
            a11y = self._accessibility_enabled
            perms = dict(self._permissions)

        if not connected:
            return {
                "ok": False,
                "message": "当前没有在线的 Android 手机端。"
                "请确认手机与电脑同 Wi-Fi，并在手机端完成一次配对且开启无障碍服务"
                "（开启后即使 App 退到后台也能自动保持连接）。",
            }
        if not enabled and action not in ("list_apps",):
            return {
                "ok": False,
                "message": "手机操控开关未开启。"
                "请在手机端「设置 → 能力 → 手机操控」或 Skydive「操控手机」中开启。",
            }

        perm_key = self._permission_for_action(action, payload)
        if perm_key and not perms.get(perm_key, False):
            return {
                "ok": False,
                "message": f"已在手机操控权限中关闭 `{perm_key}`，无法执行 `{action}`。",
            }

        need_a11y = action in (
            "ui_tree",
            "screenshot",
            "tap",
            "long_press",
            "swipe",
            "input_text",
            "global_key",
        )
        if need_a11y and not a11y:
            return {
                "ok": False,
                "message": "手机无障碍服务尚未授权。"
                "请在手机端点击「去系统开启无障碍」启用 ELARA Omni 手机操控。",
            }

        risk_blob = f"{payload.get('text', '')} {payload.get('reason', '')}"
        for kw in _HIGH_RISK_WORDS:
            if kw in risk_blob:
                return {
                    "ok": False,
                    "message": f"安全护栏已拦截敏感手机操作（命中 `{kw}`），请由本人手动完成。",
                }

        cmd_id = f"ph_{uuid.uuid4().hex[:10]}"
        ev = threading.Event()
        cmd = {"id": cmd_id, "action": action, "params": payload}
        with self._lock:
            self._pending[cmd_id] = {"event": ev, "result": None}
            self._queue.append(cmd)

        finished = ev.wait(timeout=max(2.0, timeout_s))
        with self._lock:
            slot = self._pending.pop(cmd_id, None)
        if not finished or not slot or not isinstance(slot.get("result"), dict):
            return {
                "ok": False,
                "message": f"等待手机执行 `{action}` 超时，请确认手机 App 在前台或后台保活。",
            }
        return dict(slot["result"])


PHONE_BRIDGE = PhoneControlBridge()
