"""ELARA Mobile Pilot — Native PySide6 60fps Low-Latency Android Driving Cockpit.

Features:
- Hardware NVDEC (`h264_cuvid`) 60fps live phone display with zero stale-frame queueing.
- Independent 10-finger scrcpy v5.2 touch control (`A/D/Shift/J/S/K/W/Space/L/R`).
- 4 live Fast-Brain modes: Manual / Assist Auto-Boost / Vision Auto-Cruise / RTX Policy (DAgger).
- Live Vision HUD overlay (road edges, steering guidance vector, boost glow & AI/Human fingers).
- 1-click RTX 5080 training launcher + hot-reload of trained driving policy (`<3ms` inference).
- Direct mouse pass-through click/drag + 1-click button HUD calibration + latency probe.
- Esc / window-blur automatic panic release (drops AI to manual + lifts all fingers).

Usage:
    python scripts/mobile_pilot_console.py           # Launch native 60fps cockpit
    python scripts/mobile_pilot_console.py --probe   # Print runtime/device diagnostics JSON
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from elara_omni.mobile_pilot import (  # noqa: E402
    ALL_PAD_ACTION_ORDER,
    RacingPadProfile,
    ScrcpyPilotSession,
    check_pyav_decoders,
    detect_scrcpy_runtime,
    list_adb_devices,
    list_recordings,
    load_profile,
    save_profile,
)
from elara_omni.mobile_pilot_api import (  # noqa: E402
    build_clean_subprocess_env,
    find_gpu_training_python,
    get_training_progress,
)
from elara_omni.mobile_pilot_brain import (  # noqa: E402
    BRAIN_MODES,
    MAP_CROP_BOX,
    BrainDecision,
    FastBrainController,
    format_brain_status_badge,
)

TRAIN_SCRIPT = Path(_REPO_ROOT) / "scripts" / "train_mobile_pilot.py"


def run_probe() -> dict[str, Any]:
    """Return structured JSON diagnostics without opening a GUI window."""
    rt = detect_scrcpy_runtime()
    devices = list_adb_devices(rt)
    decoders = check_pyav_decoders()
    profile = load_profile()
    recordings = list_recordings(limit=5)
    brain = FastBrainController()
    return {
        "runtime": {
            "ready": rt.ready,
            "scrcpy_version": rt.scrcpy_version,
            "adb_path": rt.adb_path,
            "scrcpy_server_path": rt.scrcpy_server_path,
            "detail": rt.detail,
        },
        "decoders": decoders,
        "gpu_train_python": find_gpu_training_python(),
        "policy": brain.policy_summary(),
        "devices": [
            {
                "serial": d.serial,
                "state": d.state,
                "model": d.model,
                "ready": d.ready,
                "hint": d.hint(),
            }
            for d in devices
        ],
        "profile": profile.to_dict(),
        "recordings_count": len(recordings),
        "recent_recordings": recordings,
    }


def _launch_gui(
    initial_serial: str, max_size: int, max_fps: int, bit_rate: int, auto_connect: bool = False
) -> int:
    from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
    from PySide6.QtGui import (
        QColor,
        QFont,
        QImage,
        QKeyEvent,
        QMouseEvent,
        QPainter,
        QPen,
    )
    from PySide6.QtWidgets import (
        QApplication,
        QComboBox,
        QHBoxLayout,
        QLabel,
        QMainWindow,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    qt_key_to_action: dict[int, str] = {
        int(Qt.Key.Key_A): "left",
        int(Qt.Key.Key_Left): "left",
        int(Qt.Key.Key_D): "right",
        int(Qt.Key.Key_Right): "right",
        int(Qt.Key.Key_Shift): "drift",
        int(Qt.Key.Key_J): "drift",
        int(Qt.Key.Key_S): "brake",
        int(Qt.Key.Key_Down): "brake",
        int(Qt.Key.Key_K): "mini_boost",
        int(Qt.Key.Key_W): "mini_boost",
        int(Qt.Key.Key_Up): "mini_boost",
        int(Qt.Key.Key_Space): "nitro",
        int(Qt.Key.Key_L): "nitro",
        int(Qt.Key.Key_Q): "nitro2",
        int(Qt.Key.Key_U): "nitro2",
        int(Qt.Key.Key_E): "ecu",
        int(Qt.Key.Key_I): "ecu",
        int(Qt.Key.Key_R): "reset",
    }

    class PhoneCanvasWidget(QWidget):
        """60fps RGB canvas with Vision HUD, AI/Human finger indicators, and calibration."""

        calibrated = Signal(str, float, float)
        panic_requested = Signal()

        def __init__(self, brain: FastBrainController, parent: QWidget | None = None) -> None:
            super().__init__(parent)
            self.setMinimumSize(780, 420)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.setMouseTracking(True)
            self.brain = brain
            self._image: QImage | None = None
            self._frame_rect = QRectF()
            self._frame_w = 0
            self._frame_h = 0
            self.profile: RacingPadProfile = load_profile()
            self.active_actions: set[str] = set()
            self.phone_touch_points: list[tuple[float, float]] = []
            self.decision: BrainDecision | None = None
            self.calibrate_action: str = ""
            self.show_hud: bool = True
            self.show_vision_hud: bool = True
            self.session: ScrcpyPilotSession | None = None
            self._mouse_down = False
            self._mouse_pointer_id = 90

        def set_frame(
            self,
            rgb: Any,
            width: int,
            height: int,
            active_actions: list[str],
            decision: BrainDecision | None = None,
            phone_touch_points: list[tuple[float, float]] | None = None,
        ) -> None:
            self._frame_w = width
            self._frame_h = height
            self.active_actions = set(active_actions)
            self.decision = decision
            self.phone_touch_points = list(phone_touch_points or [])
            contig = np.ascontiguousarray(rgb, dtype=np.uint8)
            qimg = QImage(contig.data, width, height, width * 3, QImage.Format.Format_RGB888)
            self._image = qimg.copy()
            self.update()

        def clear_frame(self) -> None:
            self._image = None
            self._frame_w = 0
            self._frame_h = 0
            self.active_actions.clear()
            self.decision = None
            self.update()

        def _widget_to_norm(self, pos: QPointF) -> tuple[float, float] | None:
            if self._frame_rect.width() <= 1 or self._frame_rect.height() <= 1:
                return None
            if not self._frame_rect.contains(pos):
                return None
            nx = (pos.x() - self._frame_rect.left()) / self._frame_rect.width()
            ny = (pos.y() - self._frame_rect.top()) / self._frame_rect.height()
            return max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny))

        def paintEvent(self, _event: Any) -> None:  # noqa: N802
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.fillRect(self.rect(), QColor("#0d1117"))

            if self._image is None or self._frame_w <= 0 or self._frame_h <= 0:
                p.setPen(QColor("#8b949e"))
                p.setFont(QFont("Microsoft YaHei UI", 13))
                msg = (
                    "请用 USB 数据线连接已开启【USB 调试】的 Android 手机，\n"
                    "然后点击左上角「连接手机 (60fps NVDEC)」。\n\n"
                    "键位：A/D 左右 · Shift/J 漂移 · S 刹车 · "
                    "K/W 小喷 · Space/L 氮气 · R 复位 · Esc 急停"
                )
                p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, msg)
                return

            vw, vh = float(self.width()), float(self.height())
            scale = min(vw / self._frame_w, vh / self._frame_h)
            dw = self._frame_w * scale
            dh = self._frame_h * scale
            ox = (vw - dw) * 0.5
            oy = (vh - dh) * 0.5
            self._frame_rect = QRectF(ox, oy, dw, dh)
            p.drawImage(self._frame_rect, self._image)

            # 1. Real-time Vision Perception HUD overlay (road scan bands + steering vector)
            if self.show_vision_hud and self.decision is not None:
                v = self.decision.vision
                ny = oy + v.near_y * dh
                fy = oy + v.far_y * dh
                # Near road edge line (cyan)
                p.setPen(QPen(QColor(34, 211, 238, 215), 2.5))
                p.drawLine(QPointF(ox + v.near_left * dw, ny), QPointF(ox + v.near_right * dw, ny))
                # Far look-ahead edge line (amber)
                p.setPen(QPen(QColor(251, 191, 36, 200), 2.0))
                p.drawLine(QPointF(ox + v.far_left * dw, fy), QPointF(ox + v.far_right * dw, fy))
                # Guidance centerline vector from car hood -> near center -> far center
                p.setPen(QPen(QColor(52, 211, 153, 235), 2.4))
                car_pt = QPointF(ox + 0.50 * dw, oy + 0.62 * dh)
                near_pt = QPointF(ox + v.near_center * dw, ny)
                far_pt = QPointF(ox + v.far_center * dw, fy)
                p.drawLine(car_pt, near_pt)
                p.drawLine(near_pt, far_pt)

                # V2 Minimap + Turn-Sign crop frame indicator (soft violet dashed rect)
                mx0, my0, mx1, my1 = MAP_CROP_BOX
                map_rect = QRectF(
                    ox + mx0 * dw, oy + my0 * dh, (mx1 - mx0) * dw, (my1 - my0) * dh
                )
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(167, 139, 250, 155), 1.4, Qt.PenStyle.DashLine))
                p.drawRect(map_rect)

                # Compact live perception pill (auto-elided left-aligned so text never clips)
                pill_w = min(dw - 20.0, 560.0)
                pill = QRectF(ox + 10, oy + 10, pill_w, 26)
                pill_bg = (
                    QColor(139, 92, 246, 205)
                    if self.decision.mode != "manual"
                    else QColor(15, 23, 42, 185)
                )
                p.setBrush(pill_bg)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(pill, 7, 7)
                p.setPen(QColor("#f8fafc"))
                pill_font = QFont("Microsoft YaHei UI", 8, QFont.Weight.Bold)
                p.setFont(pill_font)
                badge_txt = format_brain_status_badge(self.decision)
                elided = p.fontMetrics().elidedText(
                    badge_txt, Qt.TextElideMode.ElideRight, int(pill_w - 16)
                )
                p.drawText(
                    pill.adjusted(8, 0, -8, 0),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    elided,
                )

            # Draw live physical phone thumb touch rings (bright orange)
            for tx, ty in self.phone_touch_points:
                tcx = ox + tx * dw
                tcy = oy + ty * dh
                p.setBrush(QColor(249, 115, 22, 120))
                p.setPen(QPen(QColor(253, 186, 116, 255), 2.4))
                p.drawEllipse(QPointF(tcx, tcy), 14.0, 14.0)

            if not self.show_hud:
                return

            # 2. Draw 7-finger HUD markers (green = human held, violet = AI held)
            font = QFont("Microsoft YaHei UI", 9, QFont.Weight.Bold)
            p.setFont(font)
            radius = max(17.0, min(28.0, min(dw, dh) * 0.052))
            ai_held = self.decision.desired_actions if self.decision else {}
            for name in ALL_PAD_ACTION_ORDER:
                slot = self.profile.buttons.get(name)
                if slot is None:
                    continue
                cx = ox + slot.nx * dw
                cy = oy + slot.ny * dh
                pressed = name in self.active_actions
                by_ai = bool(ai_held.get(name)) and self.brain.mode != "manual"
                calibrating = self.calibrate_action == name
                if calibrating:
                    fill = QColor(245, 158, 11, 140)
                    border = QColor(251, 191, 36, 245)
                elif pressed and by_ai and not (self.decision and self.decision.human_override):
                    fill = QColor(139, 92, 246, 185)
                    border = QColor(196, 181, 253, 255)
                elif pressed:
                    fill = QColor(16, 185, 129, 175)
                    border = QColor(110, 231, 183, 255)
                else:
                    fill = QColor(15, 23, 42, 115)
                    border = QColor(148, 163, 184, 195)
                p.setBrush(fill)
                p.setPen(QPen(border, 2.2 if (pressed or calibrating) else 1.4))
                p.drawEllipse(QPointF(cx, cy), radius, radius)

                key_hint = "/".join(slot.keys[:2])
                p.setPen(QColor("#ffffff"))
                label_rect = QRectF(cx - radius * 1.4, cy - radius, radius * 2.8, radius * 2.0)
                p.drawText(
                    label_rect,
                    Qt.AlignmentFlag.AlignCenter,
                    f"{slot.label}\n{key_hint}",
                )

            if self.calibrate_action:
                slot = self.profile.buttons.get(self.calibrate_action)
                banner = QRectF(ox + 12, oy + 44, min(dw - 24, 480), 34)
                p.setBrush(QColor(217, 119, 6, 225))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(banner, 8, 8)
                p.setPen(QColor("#ffffff"))
                title = slot.label if slot else self.calibrate_action
                p.drawText(
                    banner,
                    Qt.AlignmentFlag.AlignCenter,
                    f"🎯 校准模式：请直接点击手机画面上的「{title}」按钮中心",
                )

        def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
            self.setFocus()
            norm = self._widget_to_norm(event.position())
            if norm is None:
                return
            nx, ny = norm
            if self.calibrate_action:
                slot = self.profile.buttons.get(self.calibrate_action)
                if slot is not None:
                    slot.nx = round(nx, 4)
                    slot.ny = round(ny, 4)
                    self.calibrated.emit(self.calibrate_action, slot.nx, slot.ny)
                self.update()
                return
            if self.session is not None and self.session.connected:
                w, h = self.session.control_screen_size()
                self._mouse_down = True
                self.session.touch.touch_down(self._mouse_pointer_id, int(nx * w), int(ny * h))

        def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
            if not self._mouse_down or self.session is None or not self.session.connected:
                return
            norm = self._widget_to_norm(event.position())
            if norm is None:
                return
            w, h = self.session.control_screen_size()
            mx, my = int(norm[0] * w), int(norm[1] * h)
            self.session.touch.touch_move(self._mouse_pointer_id, mx, my)

        def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
            if not self._mouse_down:
                return
            self._mouse_down = False
            if self.session is not None and self.session.connected:
                norm = self._widget_to_norm(event.position())
                if norm is not None:
                    w, h = self.session.control_screen_size()
                    self.session.touch.touch_up(
                        self._mouse_pointer_id, int(norm[0] * w), int(norm[1] * h)
                    )
                else:
                    self.session.touch.touch_up(self._mouse_pointer_id)

        def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
            if event.isAutoRepeat():
                return
            if event.key() == int(Qt.Key.Key_Escape):
                self.panic_requested.emit()
                return
            action = qt_key_to_action.get(event.key())
            if action and self.session is not None and self.session.connected:
                self.brain.set_human_action(action, True, self.session.touch)
                event.accept()
                return
            super().keyPressEvent(event)

        def keyReleaseEvent(self, event: QKeyEvent) -> None:  # noqa: N802
            if event.isAutoRepeat():
                return
            action = qt_key_to_action.get(event.key())
            if action and self.session is not None and self.session.connected:
                self.brain.set_human_action(action, False, self.session.touch)
                event.accept()
                return
            super().keyReleaseEvent(event)

        def focusOutEvent(self, event: Any) -> None:  # noqa: N802
            if self.session is not None and self.session.connected:
                self.brain.clear_all_inputs(self.session.touch)
            super().focusOutEvent(event)

    class MobilePilotWindow(QMainWindow):
        latency_done = Signal(dict)
        train_log = Signal(str)
        train_done = Signal(bool, str)

        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle("ELARA Mobile Pilot · 60fps NVDEC 视觉快脑与多指控制台")
            self.resize(1160, 720)
            self.session: ScrcpyPilotSession | None = None
            self._last_seq = -1
            self._last_rtt_text = "-- ms"
            self._last_prog_poll = 0.0
            self._last_prog_running = False
            self.profile = load_profile()
            self.brain = FastBrainController()

            root = QWidget()
            self.setCentralWidget(root)
            layout = QVBoxLayout(root)
            layout.setContentsMargins(10, 8, 10, 8)
            layout.setSpacing(6)

            # Row 1: Device connection & Fast-Brain mode switch
            row1 = QHBoxLayout()
            self.dev_combo = QComboBox()
            self.dev_combo.setMinimumWidth(220)
            row1.addWidget(self.dev_combo)

            self.btn_refresh = QPushButton("🔄 刷新设备")
            self.btn_refresh.clicked.connect(self.refresh_devices)
            row1.addWidget(self.btn_refresh)

            self.btn_connect = QPushButton("🔌 连接手机 (60fps)")
            self.btn_connect.clicked.connect(self.toggle_connect)
            row1.addWidget(self.btn_connect)

            self.mode_combo = QComboBox()
            for mode_id, mode_label in BRAIN_MODES:
                self.mode_combo.addItem(mode_label, mode_id)
            self.mode_combo.currentIndexChanged.connect(self._on_mode_change)
            row1.addWidget(self.mode_combo)

            self.btn_vision_hud = QPushButton("👁 视觉 HUD: 开")
            self.btn_vision_hud.clicked.connect(self._toggle_vision_hud)
            row1.addWidget(self.btn_vision_hud)

            self.btn_hybrid_boost = QPushButton("⚡ 融合连喷: 开")
            self.btn_hybrid_boost.clicked.connect(self._toggle_hybrid_boost)
            row1.addWidget(self.btn_hybrid_boost)

            self.btn_panic = QPushButton("🛑 Esc 急停全松")
            self.btn_panic.clicked.connect(self.panic_release)
            row1.addWidget(self.btn_panic)
            layout.addLayout(row1)

            # Row 2: Calibration, recording, RTX 5080 training, latency probe
            row2 = QHBoxLayout()
            self.cal_combo = QComboBox()
            self.cal_combo.addItem("🎯 校准键位：关闭", "")
            for act in ALL_PAD_ACTION_ORDER:
                slot = self.profile.buttons.get(act)
                lbl = slot.label if slot else act
                self.cal_combo.addItem(f"🎯 点选校准：{lbl}", act)
            self.cal_combo.currentIndexChanged.connect(self._on_calibrate_change)
            row2.addWidget(self.cal_combo)

            self.btn_save_prof = QPushButton("💾 保存布局")
            self.btn_save_prof.clicked.connect(self._save_profile)
            row2.addWidget(self.btn_save_prof)

            self.btn_record = QPushButton("⏺ 录制训练数据")
            self.btn_record.clicked.connect(self.toggle_record)
            row2.addWidget(self.btn_record)

            self.btn_train = QPushButton("⚡ RTX 5080 训练模型")
            self.btn_train.clicked.connect(self.run_rtx_training)
            row2.addWidget(self.btn_train)

            self.btn_latency = QPushButton("⏱ 实测延迟")
            self.btn_latency.clicked.connect(self.run_latency_probe)
            row2.addWidget(self.btn_latency)

            self.btn_test_tap = QPushButton("👆 测试触控")
            self.btn_test_tap.clicked.connect(self.test_touch_link)
            row2.addWidget(self.btn_test_tap)
            layout.addLayout(row2)

            # Prevent toolbar controls from stealing Space/WASD/Arrow keys from the canvas
            for widget in (
                self.btn_refresh,
                self.btn_connect,
                self.btn_vision_hud,
                self.btn_hybrid_boost,
                self.btn_panic,
                self.btn_save_prof,
                self.btn_record,
                self.btn_train,
                self.btn_latency,
                self.btn_test_tap,
            ):
                widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)

            # Canvas
            self.canvas = PhoneCanvasWidget(self.brain)
            self.canvas.profile = self.profile
            self.canvas.calibrated.connect(self._on_calibrated)
            self.canvas.panic_requested.connect(self.panic_release)
            layout.addWidget(self.canvas, stretch=1)

            # Live RTX 5080 Training Progress Strip (synced with ELARA Omni Web UI)
            prog_row = QHBoxLayout()
            self.train_bar = QProgressBar()
            self.train_bar.setRange(0, 100)
            self.train_bar.setValue(0)
            self.train_bar.setFixedHeight(16)
            self.train_bar.setTextVisible(True)
            self.train_bar.setFormat("%p%")
            self.train_bar.setStyleSheet(
                "QProgressBar { background:#1e293b; border:1px solid #334155; "
                "border-radius:6px; text-align:center; color:#f8fafc; font-size:11px; }"
                "QProgressBar::chunk { background:#6366f1; border-radius:5px; }"
            )
            self.train_bar.hide()
            self.lbl_train_prog = QLabel("")
            self.lbl_train_prog.setStyleSheet("color:#a5b4fc; font-size:11.5px;")
            self.lbl_train_prog.hide()
            prog_row.addWidget(self.train_bar, stretch=1)
            prog_row.addWidget(self.lbl_train_prog, stretch=2)
            layout.addLayout(prog_row)

            # Bottom telemetry + compliance banner
            self.lbl_stats = QLabel("未连接 · 就绪")
            self.lbl_stats.setStyleSheet(
                "color:#e2e8f0; background:#161b22; padding:6px 10px; "
                "border-radius:6px; font-size:12px;"
            )
            layout.addWidget(self.lbl_stats)

            pol_info = self.brain.policy_summary()
            pol_hint = (
                f"已加载神经网络模型 ({pol_info['backend']})"
                if pol_info["loaded"]
                else "未检测到已训练模型（录 3-5 圈后点「⚡ RTX 5080 训练模型」即可启用）"
            )
            self.lbl_notice = QLabel(
                f"安全提示：仅限单人训练场/离线计时赛实验；AI 模式下按任意方向键立即人工接管。"
                f"当前：{pol_hint}"
            )
            self.lbl_notice.setStyleSheet("color:#94a3b8; font-size:11px; padding:0 4px;")
            layout.addWidget(self.lbl_notice)

            self.latency_done.connect(self._on_latency_done)
            self.train_log.connect(self._on_train_log)
            self.train_done.connect(self._on_train_done)
            self.refresh_devices()

            self._timer = QTimer(self)
            self._timer.setInterval(16)  # ~60Hz UI + Fast-Brain cycle
            self._timer.timeout.connect(self._poll_frame)
            self._timer.start()

            if initial_serial:
                idx = self.dev_combo.findData(initial_serial)
                if idx >= 0:
                    self.dev_combo.setCurrentIndex(idx)
            if auto_connect and self.dev_combo.currentData():
                QTimer.singleShot(250, self.toggle_connect)

        def refresh_devices(self) -> None:
            self.dev_combo.clear()
            devs = list_adb_devices()
            if not devs:
                self.dev_combo.addItem("（未检测到 USB Android 设备）", "")
                return
            for d in devs:
                tag = d.model or d.serial
                state_lbl = "就绪" if d.ready else d.state
                self.dev_combo.addItem(f"{tag} [{d.serial}] · {state_lbl}", d.serial)

        def toggle_connect(self) -> None:
            if self.session is not None and self.session.connected:
                self._disconnect()
                return
            serial = str(self.dev_combo.currentData() or "")
            try:
                sess = ScrcpyPilotSession(
                    serial=serial,
                    max_size=max_size,
                    max_fps=max_fps,
                    bit_rate=bit_rate,
                    profile=self.profile,
                )
                sess.record_source_fn = self.brain.current_record_source
                sess.start()
                self.session = sess
                self.canvas.session = sess
                self._last_seq = -1
                self.btn_connect.setText("⏹ 断开连接")
                self.canvas.setFocus()
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "连接手机失败", str(exc))

        def _disconnect(self) -> None:
            if self.session is not None:
                self.brain.set_mode("manual", self.session.touch)
                self.brain.clear_all_inputs(self.session.touch)
                self.session.stop()
                self.session = None
            self.mode_combo.setCurrentIndex(0)
            self.canvas.session = None
            self.canvas.clear_frame()
            self.btn_connect.setText("🔌 连接手机 (60fps)")
            self.btn_record.setText("⏺ 录制训练数据")
            self.lbl_stats.setText("已断开连接")

        def _on_mode_change(self) -> None:
            mode = str(self.mode_combo.currentData() or "manual")
            touch = self.session.touch if self.session is not None else None
            self.brain.set_mode(mode, touch)
            if mode == "policy_auto" and not self.brain.policy_summary()["loaded"]:
                self.lbl_notice.setText(
                    "提示：尚未训练神经网络模型；请先点「⏺ 录制训练数据」跑 3-5 圈，"
                    "再点「⚡ RTX 5080 训练模型」。"
                )
            elif mode == "nitrogen_auto":
                self.lbl_notice.setText(
                    "🚀 已启用 NVIDIA NitroGen 500M 预训练基座"
                    "（RTX 5080 CUDA 异步推理 + 60Hz 自动连喷融合，按任意方向键立即人工接管）"
                )
            else:
                mode_txt = self.mode_combo.currentText()
                self.lbl_notice.setText(
                    f"已切换模式：{mode_txt}（按任意方向键立即人工接管，按 Esc 急停回手动）"
                )
            self.canvas.setFocus()

        def _toggle_vision_hud(self) -> None:
            self.canvas.show_vision_hud = not self.canvas.show_vision_hud
            self.btn_vision_hud.setText(
                "👁 视觉 HUD: 开" if self.canvas.show_vision_hud else "👁 视觉 HUD: 关"
            )
            self.canvas.update()

        def _toggle_hybrid_boost(self) -> None:
            self.brain.hybrid_boost = not self.brain.hybrid_boost
            self.btn_hybrid_boost.setText(
                "⚡ 融合连喷: 开" if self.brain.hybrid_boost else "⚡ 融合连喷: 关"
            )
            st_lbl = (
                "已开启（神经网络控方向漂移 + 原图精准自动连喷）"
                if self.brain.hybrid_boost
                else "已关闭（纯神经网络输出全部动作）"
            )
            self.lbl_notice.setText(f"融合连喷：{st_lbl}")

        def _on_calibrate_change(self) -> None:
            self.canvas.calibrate_action = str(self.cal_combo.currentData() or "")
            self.canvas.update()

        def _on_calibrated(self, act: str, nx: float, ny: float) -> None:
            slot = self.profile.buttons.get(act)
            lbl = slot.label if slot else act
            self.lbl_notice.setText(
                f"已校准「{lbl}」至 ({nx:.3f}, {ny:.3f}) — 点「💾 保存布局」持久化。"
            )
            self.cal_combo.setCurrentIndex(0)

        def _save_profile(self) -> None:
            path = save_profile(self.profile)
            self.lbl_notice.setText(f"已保存 9 键布局到 {path}")

        def toggle_record(self) -> None:
            if self.session is None or not self.session.connected:
                QMessageBox.information(self, "提示", "请先连接手机后再开始录制。")
                return
            if self.session.recorder.active:
                summary = self.session.recorder.stop()
                self.btn_record.setText("⏺ 录制训练数据")
                n_fr = summary["frames"]
                n_lbl = summary["labeled_frames"]
                n_drop = summary["dropped"]
                self.lbl_notice.setText(
                    f"录制完成：共 {n_fr} 帧（含有效按键 {n_lbl} 帧，丢帧 {n_drop}）"
                    f"→ {summary['dir']}"
                )
            else:
                out_dir = self.session.recorder.start(
                    label="qq_speed_practice", profile_id=self.profile.profile_id
                )
                self.btn_record.setText("⏹ 停止录制")
                pt_ok = bool(self.session.phone_touch and self.session.phone_touch.active)
                src_hint = "支持直接手搓手机屏幕 + 电脑键盘双录制" if pt_ok else "电脑键盘录制中"
                self.lbl_notice.setText(f"⏺ 30Hz 录制中（{src_hint}）→ {out_dir}")
                self.canvas.setFocus()

        def run_rtx_training(self) -> None:
            if self.session is not None and self.session.recorder.active:
                QMessageBox.information(self, "提示", "请先停止当前录制，再启动 RTX 5080 训练。")
                return
            self.btn_train.setEnabled(False)
            self.btn_train.setText("⚡ RTX 5080 训练中...")
            self.train_bar.show()
            self.train_bar.setValue(2)
            self.lbl_train_prog.show()
            self.lbl_train_prog.setText("正在启动 RTX 5080 并行数据加载…")
            py_bin = find_gpu_training_python()
            self.lbl_notice.setText(f"正在调用 RTX 5080 CUDA 训练模仿学习模型（{py_bin}）...")

            def _worker() -> None:
                try:
                    proc = subprocess.Popen(
                        [py_bin, str(TRAIN_SCRIPT), "--epochs", "24"],
                        cwd=_REPO_ROOT,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        env=build_clean_subprocess_env(),
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    last_line = ""
                    assert proc.stdout is not None
                    for raw in proc.stdout:
                        line = raw.strip()
                        if line:
                            last_line = line
                            if line.startswith("[PROGRESS]") or line.startswith("[EPOCH"):
                                self.train_log.emit(line)
                    rc = proc.wait(timeout=600)
                    self.train_done.emit(rc == 0, last_line)
                except Exception as exc:  # noqa: BLE001
                    self.train_done.emit(False, str(exc))

            threading.Thread(target=_worker, daemon=True).start()

        def _apply_progress_ui(self, prog: dict[str, Any]) -> None:
            running = bool(prog.get("running"))
            status = str(prog.get("status") or "idle")
            pct = int(round(max(0.0, min(100.0, float(prog.get("percent") or 0.0)))))
            if running or status in ("done", "error"):
                self.train_bar.show()
                self.train_bar.setValue(pct)
                self.lbl_train_prog.show()
                stage = str(prog.get("stage_label") or "")
                va_loss = prog.get("val_loss")
                eta = prog.get("eta_sec")
                extra = []
                if va_loss is not None:
                    extra.append(f"ValLoss {float(va_loss):.4f}")
                if running and eta is not None:
                    extra.append(f"ETA {int(round(float(eta)))}s")
                suffix = f" ({' · '.join(extra)})" if extra else ""
                self.lbl_train_prog.setText(f"{stage}{suffix}")
            self.btn_train.setEnabled(not running)
            self.btn_train.setText(f"⚡ 训练中 {pct}%" if running else "⚡ RTX 5080 训练模型")
            if self._last_prog_running and not running and status == "done":
                self.brain.reload_policy()
            self._last_prog_running = running

        def _on_train_log(self, line: str) -> None:
            if line.startswith("[PROGRESS]"):
                try:
                    prog = json.loads(line[len("[PROGRESS]") :].strip())
                    prog["running"] = prog.get("status") in ("loading", "training", "exporting")
                    self._apply_progress_ui(prog)
                    return
                except Exception:  # noqa: BLE001
                    pass
            self.lbl_notice.setText(f"RTX 5080 训练进度：{line}")

        def _on_train_done(self, ok: bool, detail: str) -> None:
            self.btn_train.setEnabled(True)
            self.btn_train.setText("⚡ RTX 5080 训练模型")
            if ok:
                loaded = self.brain.reload_policy()
                info = self.brain.policy_summary()
                f1 = (info.get("meta") or {}).get("val_f1") or {}
                self.lbl_notice.setText(
                    f"训练完成并已热加载模型（loaded={loaded}，val_f1={f1}）"
                    "— 切到「🤖 神经网络自动驾驶」即可测试！"
                )
            else:
                self.lbl_notice.setText(f"训练未完成：{detail}")
                QMessageBox.warning(self, "RTX 5080 训练提示", detail or "训练未完成")

        def run_latency_probe(self) -> None:
            if self.session is None or not self.session.connected:
                QMessageBox.information(self, "提示", "请先连接手机后再实测端到端延迟。")
                return
            self.btn_latency.setEnabled(False)
            self.lbl_notice.setText("正在发送测试触控并监测画面首帧变化...")
            sess = self.session

            def _worker() -> None:
                res = sess.measure_touch_to_frame_latency(tap_nx=0.5, tap_ny=0.5)
                self.latency_done.emit(res)

            threading.Thread(target=_worker, daemon=True).start()

        def _on_latency_done(self, res: dict[str, Any]) -> None:
            self.btn_latency.setEnabled(True)
            if res.get("ok"):
                self._last_rtt_text = f"{res['roundtrip_ms']} ms"
                dec_name = res.get("decoder")
                tx_ms = res["touch_tx_ms"]
                dec_ms = res["decode_ms"]
                self.lbl_notice.setText(
                    f"实测端到端（触控发送→手机渲染→USB→{dec_name}解码）= "
                    f"{res['roundtrip_ms']} ms（触控发包 {tx_ms} ms / 解码 {dec_ms} ms）"
                )
            else:
                self.lbl_notice.setText(f"延迟探测未触发明显像素变化：{res.get('error')}")

        def panic_release(self) -> None:
            touch = self.session.touch if self.session is not None else None
            self.brain.set_mode("manual", touch)
            self.brain.clear_all_inputs(touch)
            self.mode_combo.setCurrentIndex(0)
            self.lbl_notice.setText("🛑 已紧急切回手动模式并松开全部虚拟手指。")

        def _poll_frame(self) -> None:
            now_m = time.monotonic()
            if now_m - self._last_prog_poll >= 0.6:
                self._last_prog_poll = now_m
                self._apply_progress_ui(get_training_progress())
            if self.session is None:
                return
            pkt = self.session.latest_frame()
            st = self.session.telemetry()
            decision: BrainDecision | None = None
            if pkt is not None and pkt.seq != self._last_seq:
                self._last_seq = pkt.seq
                decision = self.brain.step(pkt.rgb, self.profile, self.session.touch)
                self.canvas.set_frame(
                    pkt.rgb,
                    pkt.width,
                    pkt.height,
                    st["active_actions"],
                    decision,
                    phone_touch_points=st.get("phone_touch_points") or [],
                )
            acts = ",".join(st["active_actions"]) or "无"
            pt_lbl = " · 👆手机直录就绪" if st.get("phone_touch_active") else ""
            rec_str = (
                f" · ⏺ 录制 {st['recorded_frames']} 帧(含按键 {st.get('labeled_frames', 0)})"
                if st["recording"]
                else ""
            )
            err_str = f" · ⚠ {st['last_error']}" if st["last_error"] else ""
            self.lbl_stats.setText(
                f"{st['device_name'] or st['serial']} ({st['width']}×{st['height']}) · "
                f"解码: {st['decoder'] or '-'} · FPS: {st['fps']} · "
                f"解码: {st['decode_ms_avg']}ms (P95 {st['decode_ms_p95']}ms) · "
                f"触控TX: {st['touch_tx_ms_avg']}ms · 端到端: {self._last_rtt_text} · "
                f"按下: [{acts}]{pt_lbl}{rec_str}{err_str}"
            )

        def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
            if not self.canvas.hasFocus():
                self.canvas.keyPressEvent(event)
                return
            super().keyPressEvent(event)

        def keyReleaseEvent(self, event: QKeyEvent) -> None:  # noqa: N802
            if not self.canvas.hasFocus():
                self.canvas.keyReleaseEvent(event)
                return
            super().keyReleaseEvent(event)

        def test_touch_link(self) -> None:
            if self.session is None or not self.session.connected:
                QMessageBox.information(self, "提示", "请先连接手机。")
                return
            cw, ch = self.session.control_screen_size()
            ok = self.session.touch.tap(cw // 2, ch // 2, hold_ms=45, pointer_id=97)
            tx = round(self.session.touch.avg_tx_ms(), 3)
            self.lbl_notice.setText(
                f"👆 触控发包{'成功' if ok else '失败'}：目标 ({cw // 2}, {ch // 2}) / "
                f"会话锁死尺寸 {cw}×{ch} / 发包耗时 {tx}ms"
            )
            self.canvas.setFocus()

        def closeEvent(self, event: Any) -> None:  # noqa: N802
            self.brain.close()
            self._disconnect()
            super().closeEvent(event)

    app = QApplication(sys.argv)
    app.setStyleSheet(
        "QMainWindow, QWidget { background-color:#0f172a; color:#f1f5f9; }"
        "QPushButton { background:#1e293b; border:1px solid #334155; "
        "border-radius:6px; padding:6px 10px; }"
        "QPushButton:hover { background:#334155; }"
        "QComboBox { background:#1e293b; border:1px solid #334155; "
        "border-radius:6px; padding:5px 8px; }"
    )
    win = MobilePilotWindow()
    win.show()
    return int(app.exec())


def main() -> int:
    parser = argparse.ArgumentParser(description="ELARA Mobile Pilot 60fps Android Cockpit")
    parser.add_argument("--probe", action="store_true", help="Print JSON diagnostics and exit")
    parser.add_argument("--serial", default="", help="Target ADB device serial")
    parser.add_argument("--max-size", type=int, default=960, help="Max video edge in pixels")
    parser.add_argument("--max-fps", type=int, default=60, help="Target scrcpy stream FPS")
    parser.add_argument("--bit-rate", type=int, default=6_000_000, help="H.264 video bit rate")
    parser.add_argument(
        "--auto-connect", action="store_true", help="Auto-connect to the selected device on startup"
    )
    args = parser.parse_args()

    if args.probe:
        print(json.dumps(run_probe(), ensure_ascii=False, indent=2))
        return 0
    return _launch_gui(
        args.serial, args.max_size, args.max_fps, args.bit_rate, auto_connect=args.auto_connect
    )


if __name__ == "__main__":
    raise SystemExit(main())
