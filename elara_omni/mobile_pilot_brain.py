"""60Hz Fast-Brain Vision Perception, Assist/Cruise Controller & Compact Neural Policy.

Designed to run directly on decoded 60fps RGB frames from `ScrcpyPilotSession`:
- Pure-vision perception (~1-2ms on CPU):
  - Calibrated button glow detector for `mini_boost` and `nitro` ready states.
  - Adaptive road-surface lane boundary & look-ahead curvature estimator.
  - Stuck/wall-grind motion detector triggering safe `reset` recovery.
- 4 live modes (instant zero-lag switching, human keys always override AI):
  1. `manual`: pure human keyboard/mouse driving.
  2. `assist`: human steers & drifts; 60Hz AI fires `mini_boost` / `nitro` on glow.
  3. `vision_auto`: zero-training visual lane-following + curve drift + boost + reset.
  4. `policy_auto`: RTX-trained 4-frame ConvNet (`.npz` BLAS <3ms or `.onnx` ORT)
     with live DAgger human-correction override & 3x-weighted recording tags.

Notice: Restricted to single-player practice, offline time-trial research, and
personal robotics experimentation.
"""

from __future__ import annotations

import json
import math
import os
import socket
import struct
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from elara_omni.config import PROJECT_ROOT
from elara_omni.mobile_pilot import (
    MODELS_DIR,
    RACING_ACTION_ORDER,
    MultiTouchController,
    RacingPadProfile,
)

POLICY_IMG_W = 64
POLICY_IMG_H = 36
POLICY_STACK_FRAMES = 4

# V2/V3 Spatial-ACT Dual-Branch Geometry (calibrated from real QQ Speed gameplay frames)
ROAD_CROP_BOX: tuple[float, float, float, float] = (0.04, 0.20, 0.96, 0.80)
# Covers both minimap (0.26..0.44) and overhead turn-arrow signs (0.45..0.70)
MAP_CROP_BOX: tuple[float, float, float, float] = (0.24, 0.00, 0.72, 0.32)
ROAD_W = 96
ROAD_H = 48
MAP_W = 48
MAP_H = 24
V2_STACK_FRAMES = 4
V2_HIST_STEPS = 4
V2_CHUNK_STEPS = 6
V2_LEAD_STEPS = 1  # +1 frame (~43ms) look-ahead lead compensates USB/render latency

# V3 Pretrained Pure-Vision Spatial-ACT Constants (Zero Causal Confusion + 43ms Sync)
V3_ROAD_HI_W = 192
V3_ROAD_HI_H = 96
V3_TIME_STEP_SEC = 0.043  # Strict 1:1 match with ~23Hz training recording cadence
GPU_WORKER_SCRIPT = PROJECT_ROOT / "scripts" / "mobile_pilot_gpu_worker.py"

# NVIDIA MineDojo/NitroGen 500M Pretrained Generalist Game Foundation Model
NITROGEN_DIR = PROJECT_ROOT / "data" / "models" / "nitrogen"
NITROGEN_CKPT_PATH = NITROGEN_DIR / "ng.pt"
NITROGEN_WORKER_SCRIPT = PROJECT_ROOT / "scripts" / "mobile_pilot_nitrogen_worker.py"
NITROGEN_IMG_SIZE = 256
NITROGEN_STEP_SEC = 0.033  # ~30Hz action-chunk playback step
# Exact 21 button order from MineDojo/NitroGen `nitrogen/shared.py`
NITROGEN_BUTTON_NAMES: tuple[str, ...] = (
    "BACK",
    "DPAD_DOWN",
    "DPAD_LEFT",
    "DPAD_RIGHT",
    "DPAD_UP",
    "EAST",
    "GUIDE",
    "LEFT_SHOULDER",
    "LEFT_THUMB",
    "LEFT_TRIGGER",
    "NORTH",
    "RIGHT_BOTTOM",
    "RIGHT_LEFT",
    "RIGHT_RIGHT",
    "RIGHT_SHOULDER",
    "RIGHT_THUMB",
    "RIGHT_TRIGGER",
    "RIGHT_UP",
    "SOUTH",
    "START",
    "WEST",
)

BRAIN_MODES: tuple[tuple[str, str], ...] = (
    ("manual", "🎮 手动试驾"),
    ("assist", "✨ 辅助连喷（自动小喷/氮气）"),
    ("vision_auto", "🧭 视觉自动巡航（零训练）"),
    ("policy_auto", "🤖 V3 预训练纯视觉ACT（RTX CUDA）"),
    ("nitrogen_auto", "🚀 NitroGen 500M 预训练基座（RTX CUDA）"),
)


@dataclass
class VisualPerception:
    """Per-frame real-time visual telemetry extracted in ~1-2ms."""

    mini_boost_score: float = 0.0
    mini_boost_ready: bool = False
    nitro_score: float = 0.0
    nitro_ready: bool = False
    nitro2_score: float = 0.0
    nitro2_ready: bool = False
    ecu_score: float = 0.0
    ecu_ready: bool = False
    steering_error: float = 0.0  # [-1.0..+1.0], >0 means track center is to the right
    curve_ahead: float = 0.0  # [-1.0..+1.0], look-ahead turn curvature
    road_confidence: float = 0.0
    motion_score: float = 0.0
    stuck_seconds: float = 0.0
    # Normalized overlay coordinates for live debug HUD
    near_y: float = 0.50
    near_left: float = 0.28
    near_right: float = 0.72
    near_center: float = 0.50
    far_y: float = 0.39
    far_left: float = 0.33
    far_right: float = 0.67
    far_center: float = 0.50
    perception_ms: float = 0.0


@dataclass
class BrainDecision:
    """Action decision emitted by the 60Hz fast brain for one frame."""

    mode: str
    desired_actions: dict[str, bool] = field(default_factory=dict)
    probs: dict[str, float] = field(default_factory=dict)
    human_override: bool = False
    inference_ms: float = 0.0
    note: str = ""
    vision: VisualPerception = field(default_factory=VisualPerception)


def _sample_button_glow(
    rgb: np.ndarray,
    nx: float,
    ny: float,
    radius_ratio: float = 0.026,
    *,
    cyan_boost: bool = False,
) -> float:
    """Estimate normalized button glow score [0..1] combining brightness & vividness."""
    h, w = rgb.shape[:2]
    cx = int(round(max(0.0, min(1.0, nx)) * (w - 1)))
    cy = int(round(max(0.0, min(1.0, ny)) * (h - 1)))
    rad = max(6, int(round(min(w, h) * radius_ratio)))
    x0, x1 = max(0, cx - rad), min(w, cx + rad + 1)
    y0, y1 = max(0, cy - rad), min(h, cy + rad + 1)
    patch = rgb[y0:y1, x0:x1].astype(np.float32)
    if patch.size == 0:
        return 0.0
    cmax = np.max(patch, axis=2)
    cmin = np.min(patch, axis=2)
    sat = (cmax - cmin) / np.maximum(cmax, 1.0)
    val = cmax / 255.0
    # Active racing boost/nitro buttons exhibit vivid bright pixels (warm orange/gold/cyan)
    vivid_mask = (val > 0.52) & (sat > 0.32)
    if cyan_boost:
        # Real QQ Speed mini-boost glows vivid electric cyan-blue flame when ready
        r_ch, g_ch, b_ch = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
        cyan_mask = (b_ch > 175.0) & (g_ch > 120.0) & ((b_ch - r_ch) > 55.0)
        vivid_mask = vivid_mask | cyan_mask
    vivid_ratio = float(np.mean(vivid_mask))
    p85_val = float(np.percentile(val, 85))
    p85_sat = float(np.percentile(sat, 85))
    score = 0.55 * vivid_ratio + 0.25 * (p85_val * p85_sat) + 0.20 * max(0.0, p85_val - 0.45)
    return max(0.0, min(1.0, score))


def _scan_road_band(
    rgb: np.ndarray,
    y_start: float,
    y_end: float,
    x_min: float,
    x_max: float,
    road_ref_rgb: np.ndarray,
    color_tol: float,
) -> tuple[float, float, float, float]:
    """Locate widest contiguous road segment in a horizontal strip ahead of the car."""
    h, w = rgb.shape[:2]
    ys = max(0, min(h - 1, int(round(y_start * h))))
    ye = max(ys + 1, min(h, int(round(y_end * h))))
    xs = max(0, min(w - 2, int(round(x_min * w))))
    xe = max(xs + 4, min(w, int(round(x_max * w))))

    # Downsample horizontally by 4x for sub-millisecond scanning
    band = rgb[ys:ye:2, xs:xe:4].astype(np.float32)
    if band.size == 0:
        return 0.30, 0.70, 0.50, 0.0

    # Road pixels resemble reference asphalt color & avoid ultra-saturated neon borders
    diff = np.mean(np.abs(band - road_ref_rgb[None, None, :]), axis=2)
    cmax = np.max(band, axis=2)
    cmin = np.min(band, axis=2)
    sat = (cmax - cmin) / np.maximum(cmax, 1.0)
    road_mask = (diff <= color_tol) & (sat < 0.55)
    col_ratio = np.mean(road_mask, axis=0)  # shape (ncols,)
    is_road = col_ratio >= 0.42

    ncols = int(len(is_road))
    best_len = 0
    best_s = 0
    best_e = ncols - 1
    cur_s = -1
    for i in range(ncols):
        if is_road[i]:
            if cur_s == -1:
                cur_s = i
        else:
            if cur_s != -1:
                seg_len = i - cur_s
                if seg_len > best_len:
                    best_len, best_s, best_e = seg_len, cur_s, i - 1
                cur_s = -1
    if cur_s != -1:
        seg_len = ncols - cur_s
        if seg_len > best_len:
            best_len, best_s, best_e = seg_len, cur_s, ncols - 1

    conf = float(best_len) / max(1.0, float(ncols))
    if best_len < max(3, int(ncols * 0.12)):
        return 0.30, 0.70, 0.50, round(conf, 3)

    span = x_max - x_min
    left_nx = x_min + (best_s / max(1, ncols - 1)) * span
    right_nx = x_min + (best_e / max(1, ncols - 1)) * span
    center_nx = 0.5 * (left_nx + right_nx)
    return left_nx, right_nx, center_nx, min(1.0, conf * 1.4)


class VisualPerceptionTracker:
    """Stateful 60Hz pure-vision tracker for buttons, road center, curve, and stuck state."""

    def __init__(self) -> None:
        self._prev_road_gray: np.ndarray | None = None
        self._stuck_since: float | None = None
        self._ema_steer = 0.0
        self._ema_curve = 0.0
        self._mini_baseline = 0.12
        self._nitro_baseline = 0.12
        self._nitro2_baseline = 0.12
        self._ecu_baseline = 0.12

    def reset(self) -> None:
        self._prev_road_gray = None
        self._stuck_since = None
        self._ema_steer = 0.0
        self._ema_curve = 0.0

    def analyze(
        self,
        rgb: np.ndarray,
        profile: RacingPadProfile,
        *,
        now: float | None = None,
    ) -> VisualPerception:
        t0 = time.perf_counter_ns()
        ts = time.monotonic() if now is None else now
        h, w = rgb.shape[:2]

        # 1. Button glow scores using user's calibrated button positions
        mb_slot = profile.buttons.get("mini_boost")
        ni_slot = profile.buttons.get("nitro")
        ni2_slot = profile.buttons.get("nitro2")
        ecu_slot = profile.buttons.get("ecu")
        mb_score = (
            _sample_button_glow(rgb, mb_slot.nx, mb_slot.ny, cyan_boost=True) if mb_slot else 0.0
        )
        ni_score = _sample_button_glow(rgb, ni_slot.nx, ni_slot.ny) if ni_slot else 0.0
        ni2_score = _sample_button_glow(rgb, ni2_slot.nx, ni2_slot.ny) if ni2_slot else 0.0
        ecu_score = _sample_button_glow(rgb, ecu_slot.nx, ecu_slot.ny) if ecu_slot else 0.0

        # Track slow lower baseline so glow spikes stand out cleanly across tracks
        if mb_score < self._mini_baseline + 0.08:
            self._mini_baseline = 0.96 * self._mini_baseline + 0.04 * mb_score
        if ni_score < self._nitro_baseline + 0.08:
            self._nitro_baseline = 0.96 * self._nitro_baseline + 0.04 * ni_score
        if ni2_score < self._nitro2_baseline + 0.08:
            self._nitro2_baseline = 0.96 * self._nitro2_baseline + 0.04 * ni2_score
        if ecu_score < self._ecu_baseline + 0.08:
            self._ecu_baseline = 0.96 * self._ecu_baseline + 0.04 * ecu_score

        mb_ready = mb_score >= max(0.28, self._mini_baseline + 0.14)
        ni_ready = ni_score >= max(0.32, self._nitro_baseline + 0.16)
        ni2_ready = ni2_score >= max(0.32, self._nitro2_baseline + 0.16)
        ecu_ready = ecu_score >= max(0.34, self._ecu_baseline + 0.16)

        # 2. Sample asphalt reference color directly ahead of the car hood
        ry0, ry1 = int(h * 0.50), int(h * 0.56)
        rx0, rx1 = int(w * 0.44), int(w * 0.56)
        ref_patch = rgb[ry0:ry1:2, rx0:rx1:2].astype(np.float32)
        if ref_patch.size > 0:
            road_ref = np.median(ref_patch.reshape(-1, 3), axis=0)
            road_std = float(np.mean(np.std(ref_patch.reshape(-1, 3), axis=0)))
            color_tol = max(28.0, min(58.0, 26.0 + road_std * 1.35))
        else:
            road_ref = np.array([75.0, 82.0, 96.0], dtype=np.float32)
            color_tol = 40.0

        # Near & far look-ahead road scans
        n_left, n_right, n_center, n_conf = _scan_road_band(
            rgb, 0.46, 0.55, 0.20, 0.80, road_ref, color_tol
        )
        f_left, f_right, f_center, f_conf = _scan_road_band(
            rgb, 0.35, 0.44, 0.22, 0.78, road_ref, color_tol * 1.12
        )

        raw_steer = max(-1.0, min(1.0, (n_center - 0.50) * 2.8))
        raw_curve = max(-1.0, min(1.0, (f_center - n_center) * 4.2))
        if self._prev_road_gray is None:
            self._ema_steer = raw_steer
            self._ema_curve = raw_curve
        else:
            alpha = 0.42 if n_conf > 0.25 else 0.18
            self._ema_steer = alpha * raw_steer + (1.0 - alpha) * self._ema_steer
            self._ema_curve = 0.35 * raw_curve + 0.65 * self._ema_curve

        # 3. Road motion / stuck detection (track pixel delta in middle strip)
        strip = rgb[int(h * 0.36) : int(h * 0.58) : 4, int(w * 0.28) : int(w * 0.72) : 4]
        gray = np.mean(strip, axis=2).astype(np.float32)
        motion = 10.0
        if self._prev_road_gray is not None and self._prev_road_gray.shape == gray.shape:
            motion = float(np.mean(np.abs(gray - self._prev_road_gray)))
        self._prev_road_gray = gray

        if motion < 1.35:
            if self._stuck_since is None:
                self._stuck_since = ts
            stuck_sec = max(0.0, ts - self._stuck_since)
        else:
            self._stuck_since = None
            stuck_sec = 0.0

        dt_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
        return VisualPerception(
            mini_boost_score=round(mb_score, 3),
            mini_boost_ready=mb_ready,
            nitro_score=round(ni_score, 3),
            nitro_ready=ni_ready,
            nitro2_score=round(ni2_score, 3),
            nitro2_ready=ni2_ready,
            ecu_score=round(ecu_score, 3),
            ecu_ready=ecu_ready,
            steering_error=round(self._ema_steer, 3),
            curve_ahead=round(self._ema_curve, 3),
            road_confidence=round(0.6 * n_conf + 0.4 * f_conf, 3),
            motion_score=round(motion, 2),
            stuck_seconds=round(stuck_sec, 2),
            near_y=0.505,
            near_left=round(n_left, 4),
            near_right=round(n_right, 4),
            near_center=round(n_center, 4),
            far_y=0.395,
            far_left=round(f_left, 4),
            far_right=round(f_right, 4),
            far_center=round(f_center, 4),
            perception_ms=round(dt_ms, 2),
        )


# ---------------------------------------------------------------------------
# Compact 4-Frame ConvNet Runtime (Pure NumPy BLAS < 3ms + Optional ONNX)
# ---------------------------------------------------------------------------


def preprocess_policy_frame(rgb: np.ndarray) -> np.ndarray:
    """Resize RGB frame to (3, 36, 64) float32 in [0, 1] for legacy V1 stacking."""
    img = Image.fromarray(rgb)
    if img.size != (POLICY_IMG_W, POLICY_IMG_H):
        img = img.resize((POLICY_IMG_W, POLICY_IMG_H), Image.Resampling.BILINEAR)
    arr = np.asarray(img, dtype=np.float32) * (1.0 / 255.0)
    return np.transpose(arr, (2, 0, 1))


def make_coord_grid(height: int = ROAD_H, width: int = ROAD_W) -> np.ndarray:
    """Build explicit CoordConv (2, H, W) x/y spatial channels in [-1, +1]."""
    xs = np.linspace(-1.0, 1.0, width, dtype=np.float32)
    ys = np.linspace(-1.0, 1.0, height, dtype=np.float32)
    gx = np.broadcast_to(xs[None, :], (height, width)).copy()
    gy = np.broadcast_to(ys[:, None], (height, width)).copy()
    return np.stack([gx, gy], axis=0)


_ROAD_COORD_GRID = make_coord_grid(ROAD_H, ROAD_W)


def preprocess_v2_crops(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Extract V2 road `(3, 48, 96)` and minimap/turn-sign `(3, 24, 48)` crops."""
    h, w = rgb.shape[:2]
    rx0, ry0, rx1, ry1 = ROAD_CROP_BOX
    mx0, my0, mx1, my1 = MAP_CROP_BOX
    road_sub = rgb[
        max(0, int(round(ry0 * h))) : min(h, int(round(ry1 * h))),
        max(0, int(round(rx0 * w))) : min(w, int(round(rx1 * w))),
    ]
    map_sub = rgb[
        max(0, int(round(my0 * h))) : min(h, int(round(my1 * h))),
        max(0, int(round(mx0 * w))) : min(w, int(round(mx1 * w))),
    ]
    r_im = Image.fromarray(road_sub).resize((ROAD_W, ROAD_H), Image.Resampling.BILINEAR)
    m_im = Image.fromarray(map_sub).resize((MAP_W, MAP_H), Image.Resampling.BILINEAR)
    r_arr = np.transpose(np.asarray(r_im, dtype=np.float32) * (1.0 / 255.0), (2, 0, 1))
    m_arr = np.transpose(np.asarray(m_im, dtype=np.float32) * (1.0 / 255.0), (2, 0, 1))
    return r_arr, m_arr


def _conv2d_3x3_s2_p1_relu(x: np.ndarray, weight: np.ndarray, bias: np.ndarray) -> np.ndarray:
    """Exact 2D conv (k=3, stride=2, pad=1) + ReLU via vectorized im2col BLAS."""
    # x: (C_in, H, W), weight: (C_out, C_in, 3, 3), bias: (C_out,)
    c_in, h, w = x.shape
    padded = np.pad(x, ((0, 0), (1, 1), (1, 1)), mode="constant")
    out_h = (h + 1) // 2
    out_w = (w + 1) // 2
    # Gather 3x3 patches at stride 2: shape (C_in, 3, 3, out_h, out_w)
    cols = np.empty((c_in, 3, 3, out_h, out_w), dtype=np.float32)
    for ky in range(3):
        ys = slice(ky, ky + out_h * 2, 2)
        for kx in range(3):
            xs = slice(kx, kx + out_w * 2, 2)
            cols[:, ky, kx, :, :] = padded[:, ys, xs]
    col_mat = cols.reshape(c_in * 9, out_h * out_w)
    w_mat = weight.reshape(weight.shape[0], c_in * 9)
    out = (w_mat @ col_mat) + bias[:, None]
    np.maximum(out, 0.0, out=out)
    return out.reshape(weight.shape[0], out_h, out_w)


class CompactConvPolicy:
    """Zero-dependency NumPy BLAS runtime matching train_mobile_pilot.py bit-for-bit."""

    def __init__(self, weights: dict[str, np.ndarray], meta: dict[str, Any]) -> None:
        self.w = {k: np.asarray(v, dtype=np.float32) for k, v in weights.items()}
        self.meta = meta
        self.backend = "numpy_blas"
        self.thresholds = [
            float(x) for x in (meta.get("thresholds") or [0.52] * len(RACING_ACTION_ORDER))
        ]

    @classmethod
    def load(cls, npz_path: Path) -> CompactConvPolicy:
        data = np.load(npz_path)
        weights = {k: data[k] for k in data.files}
        meta_path = npz_path.with_suffix(".json")
        meta: dict[str, Any] = {}
        if meta_path.is_file():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        return cls(weights=weights, meta=meta)

    def predict_probs(self, stacked_chw: np.ndarray) -> np.ndarray:
        """Forward pass on stacked (12, 36, 64) float32 -> (6,) action probabilities."""
        x = _conv2d_3x3_s2_p1_relu(stacked_chw, self.w["conv1.weight"], self.w["conv1.bias"])
        x = _conv2d_3x3_s2_p1_relu(x, self.w["conv2.weight"], self.w["conv2.bias"])
        x = _conv2d_3x3_s2_p1_relu(x, self.w["conv3.weight"], self.w["conv3.bias"])
        avg_pool = np.mean(x, axis=(1, 2))
        max_pool = np.max(x, axis=(1, 2))
        feat = np.concatenate([avg_pool, max_pool], axis=0)
        h1 = self.w["fc1.weight"] @ feat + self.w["fc1.bias"]
        np.maximum(h1, 0.0, out=h1)
        logits = self.w["fc2.weight"] @ h1 + self.w["fc2.bias"]
        clipped = np.clip(logits, -30.0, 30.0)
        return 1.0 / (1.0 + np.exp(-clipped))


class OnnxPolicyRuntime:
    """Optional ONNXRuntime policy wrapper when a `.onnx` export is available."""

    def __init__(self, onnx_path: Path) -> None:
        import onnxruntime as ort

        self._sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
        self._input_name = self._sess.get_inputs()[0].name
        self.backend = "onnxruntime"
        meta_path = onnx_path.with_suffix(".json")
        self.meta: dict[str, Any] = {}
        if meta_path.is_file():
            self.meta = json.loads(meta_path.read_text(encoding="utf-8"))
        self.thresholds = [
            float(x) for x in (self.meta.get("thresholds") or [0.52] * len(RACING_ACTION_ORDER))
        ]

    def predict_probs(self, stacked_chw: np.ndarray) -> np.ndarray:
        inp = stacked_chw[None, :, :, :].astype(np.float32)
        logits = np.asarray(self._sess.run(None, {self._input_name: inp})[0][0], dtype=np.float32)
        clipped = np.clip(logits, -30.0, 30.0)
        return 1.0 / (1.0 + np.exp(-clipped))


class SpatialActPolicy:
    """V2 Dual-Branch CoordConv + Minimap + History + ACT Chunking NumPy BLAS Runtime.

    Preserves full left-to-right spatial geometry (no GlobalAvgPool!), incorporates
    high-res minimap + turn-sign crop and recent action history, and predicts a
    6-step future trajectory chunk `(K=6, 8)` in ~1.2-2.5ms on CPU.
    """

    def __init__(self, weights: dict[str, np.ndarray], meta: dict[str, Any]) -> None:
        self.w = {k: np.asarray(v, dtype=np.float32) for k, v in weights.items()}
        self.meta = meta
        self.backend = "v2_spatial_act_blas"
        self.chunk_steps = int(meta.get("chunk_steps") or V2_CHUNK_STEPS)
        self.hist_steps = int(meta.get("hist_steps") or V2_HIST_STEPS)
        self.n_actions = int(meta.get("n_actions") or len(RACING_ACTION_ORDER))
        self.thresholds = [
            float(x) for x in (meta.get("thresholds") or [0.50] * self.n_actions)
        ]

    @classmethod
    def load(cls, npz_path: Path, meta: dict[str, Any] | None = None) -> SpatialActPolicy:
        data = np.load(npz_path)
        weights = {k: data[k] for k in data.files}
        if meta is None:
            meta_path = npz_path.with_suffix(".json")
            meta = (
                json.loads(meta_path.read_text(encoding="utf-8"))
                if meta_path.is_file()
                else {}
            )
        return cls(weights=weights, meta=meta)

    def predict_chunk_probs(
        self,
        road_14ch: np.ndarray,
        map_6ch: np.ndarray,
        hist_vec: np.ndarray,
    ) -> np.ndarray:
        """Forward pass -> `(chunk_steps, n_actions)` future action probabilities."""
        xr = _conv2d_3x3_s2_p1_relu(
            road_14ch, self.w["road_conv1.weight"], self.w["road_conv1.bias"]
        )
        xr = _conv2d_3x3_s2_p1_relu(xr, self.w["road_conv2.weight"], self.w["road_conv2.bias"])
        xr = _conv2d_3x3_s2_p1_relu(xr, self.w["road_conv3.weight"], self.w["road_conv3.bias"])
        xr = _conv2d_3x3_s2_p1_relu(xr, self.w["road_conv4.weight"], self.w["road_conv4.bias"])

        xm = _conv2d_3x3_s2_p1_relu(map_6ch, self.w["map_conv1.weight"], self.w["map_conv1.bias"])
        xm = _conv2d_3x3_s2_p1_relu(xm, self.w["map_conv2.weight"], self.w["map_conv2.bias"])
        xm = _conv2d_3x3_s2_p1_relu(xm, self.w["map_conv3.weight"], self.w["map_conv3.bias"])

        feat = np.concatenate(
            [xr.reshape(-1), xm.reshape(-1), hist_vec.astype(np.float32).reshape(-1)], axis=0
        )
        h1 = self.w["fc1.weight"] @ feat + self.w["fc1.bias"]
        np.maximum(h1, 0.0, out=h1)
        h2 = self.w["fc2.weight"] @ h1 + self.w["fc2.bias"]
        np.maximum(h2, 0.0, out=h2)
        logits = self.w["fc3.weight"] @ h2 + self.w["fc3.bias"]
        clipped = np.clip(logits, -30.0, 30.0)
        probs = 1.0 / (1.0 + np.exp(-clipped))
        return probs.reshape(self.chunk_steps, self.n_actions)


def preprocess_v3_crops(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Extract V3 high-res road `(3, 96, 192)`, motion `(3, 48, 96)`, and map `(3, 24, 48)`."""
    h, w = rgb.shape[:2]
    rx0, ry0, rx1, ry1 = ROAD_CROP_BOX
    mx0, my0, mx1, my1 = MAP_CROP_BOX
    road_sub = rgb[
        max(0, int(round(ry0 * h))) : min(h, int(round(ry1 * h))),
        max(0, int(round(rx0 * w))) : min(w, int(round(rx1 * w))),
    ]
    map_sub = rgb[
        max(0, int(round(my0 * h))) : min(h, int(round(my1 * h))),
        max(0, int(round(mx0 * w))) : min(w, int(round(mx1 * w))),
    ]
    r_hi = Image.fromarray(road_sub).resize((V3_ROAD_HI_W, V3_ROAD_HI_H), Image.Resampling.BILINEAR)
    r_lo = r_hi.resize((ROAD_W, ROAD_H), Image.Resampling.BILINEAR)
    m_im = Image.fromarray(map_sub).resize((MAP_W, MAP_H), Image.Resampling.BILINEAR)
    r_hi_arr = np.transpose(np.asarray(r_hi, dtype=np.float32) * (1.0 / 255.0), (2, 0, 1))
    r_lo_arr = np.transpose(np.asarray(r_lo, dtype=np.float32) * (1.0 / 255.0), (2, 0, 1))
    m_arr = np.transpose(np.asarray(m_im, dtype=np.float32) * (1.0 / 255.0), (2, 0, 1))
    return r_hi_arr, r_lo_arr, m_arr


class V3CudaPolicyClient:
    """Lazy-started local RTX 5080 CUDA inference client for V3 Pretrained Spatial-ACT."""

    def __init__(self, pt_path: Path, meta: dict[str, Any]) -> None:
        self.pt_path = pt_path
        self.meta = meta
        self.backend = "v3_rtx_cuda_mobilenetv3"
        self.chunk_steps = int(meta.get("chunk_steps") or V2_CHUNK_STEPS)
        self.n_actions = int(meta.get("n_actions") or len(RACING_ACTION_ORDER))
        self.thresholds = [
            float(x) for x in (meta.get("thresholds") or [0.46] * self.n_actions)
        ]
        self._proc: subprocess.Popen[str] | None = None
        self._sock: socket.socket | None = None
        self._device_label = str(meta.get("device") or "RTX CUDA")

    @staticmethod
    def _gpu_python() -> str:
        env_py = (os.environ.get("MOBILE_PILOT_TRAIN_PYTHON") or "").strip()
        if env_py and Path(env_py).is_file():
            return env_py
        comfy_py = Path(r"D:\AI_Studio\ComfyUI\python_embeded\python.exe")
        if comfy_py.is_file():
            return str(comfy_py)
        return sys.executable

    def _ensure_connected(self) -> socket.socket:
        if self._sock is not None and self._proc is not None and self._proc.poll() is None:
            return self._sock
        self.close()
        env = dict(os.environ)
        for key in ("__PYVENV_LAUNCHER__", "PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
            env.pop(key, None)
        env["PYTHONUTF8"] = "1"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            [self._gpu_python(), str(GPU_WORKER_SCRIPT), "--model", str(self.pt_path)],
            cwd=str(PROJECT_ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=flags,
        )
        assert proc.stdout is not None
        port = 0
        last_line = ""
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    break
                time.sleep(0.05)
                continue
            last_line = line.strip()
            if last_line.startswith("READY "):
                for tok in last_line.split():
                    if tok.startswith("port="):
                        port = int(tok.split("=", 1)[1])
                break
        if port <= 0:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass
            raise RuntimeError(f"RTX CUDA 推理服务启动失败: {last_line or 'timeout'}")

        sock = socket.create_connection(("127.0.0.1", port), timeout=5.0)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._proc = proc
        self._sock = sock
        return sock

    def predict_chunk_probs(
        self, road_hi: np.ndarray, motion_8: np.ndarray, map_6: np.ndarray
    ) -> np.ndarray:
        sock = self._ensure_connected()
        req = (
            struct.pack("<I", 1)
            + np.ascontiguousarray(road_hi, dtype=np.float32).tobytes()
            + np.ascontiguousarray(motion_8, dtype=np.float32).tobytes()
            + np.ascontiguousarray(map_6, dtype=np.float32).tobytes()
        )
        sock.sendall(req)
        want = self.chunk_steps * self.n_actions * 4
        buf = bytearray()
        while len(buf) < want:
            chunk = sock.recv(want - len(buf))
            if not chunk:
                raise ConnectionError("RTX CUDA worker closed unexpectedly")
            buf.extend(chunk)
        return np.frombuffer(buf, dtype=np.float32).reshape(self.chunk_steps, self.n_actions).copy()

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.sendall(struct.pack("<I", 0))
            except Exception:  # noqa: BLE001
                pass
            try:
                self._sock.close()
            except Exception:  # noqa: BLE001
                pass
            self._sock = None
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=2.0)
            except Exception:  # noqa: BLE001
                try:
                    self._proc.kill()
                except Exception:  # noqa: BLE001
                    pass
            self._proc = None


def nitrogen_status() -> dict[str, Any]:
    """Return local availability of NVIDIA MineDojo/NitroGen 500M checkpoint (`ng.pt`)."""
    exists = NITROGEN_CKPT_PATH.is_file()
    size_bytes = NITROGEN_CKPT_PATH.stat().st_size if exists else 0
    size_mb = round(size_bytes / (1024 * 1024), 1)
    # Complete ng.pt is ~1.97 GB decimal (~1,974,000,000 bytes / ~1,883 MiB)
    ready = exists and size_bytes >= 1_950_000_000
    return {
        "ready": ready,
        "downloading": exists and not ready,
        "ckpt_path": str(NITROGEN_CKPT_PATH),
        "size_mb": size_mb,
        "expected_mb": 1883.0,
    }


def map_nitrogen_gamepad_to_racing(
    j_left_xy: np.ndarray,
    buttons_vec: np.ndarray,
    *,
    steer_threshold: float = 0.20,
    drift_steer_threshold: float = 0.55,
) -> tuple[dict[str, bool], dict[str, float]]:
    """Map NitroGen gamepad output `(j_left_xy, buttons_21)` to QQ Speed 8-action pad.

    Console racing conventions learned across NitroGen's 40,000h dataset:
    - Left stick X / D-Pad Left-Right -> `left` / `right`
    - Handbrake/Drift buttons (`EAST`, `WEST`, `LEFT_SHOULDER`, `RIGHT_SHOULDER`,
      `LEFT_TRIGGER`) during active turns OR sharp full-lock steering -> `drift`
    - Boost buttons (`NORTH`, `WEST`, `SOUTH`) -> soft hint for `mini_boost` / `nitro`
      (further OR-fused with 60Hz deterministic visual glow detector when `hybrid_boost` is on).
    """
    jx = float(j_left_xy[0]) if len(j_left_xy) >= 1 else 0.0
    jy = float(j_left_xy[1]) if len(j_left_xy) >= 2 else 0.0
    btn: dict[str, float] = {}
    for idx, name in enumerate(NITROGEN_BUTTON_NAMES):
        btn[name] = float(buttons_vec[idx]) if idx < len(buttons_vec) else 0.0

    left_score = max(0.0, -jx, btn.get("DPAD_LEFT", 0.0))
    right_score = max(0.0, jx, btn.get("DPAD_RIGHT", 0.0))
    left_on = left_score >= steer_threshold and left_score >= right_score
    right_on = right_score >= steer_threshold and right_score > left_score

    # Console racing drift/handbrake: B(EAST) / X(WEST) / RB / LB / LT while steering
    drift_btn = max(
        btn.get("EAST", 0.0),
        btn.get("RIGHT_SHOULDER", 0.0),
        btn.get("LEFT_SHOULDER", 0.0),
        btn.get("LEFT_TRIGGER", 0.0),
    )
    turning = left_on or right_on
    drift_on = turning and (
        drift_btn >= 0.48 or max(left_score, right_score) >= drift_steer_threshold
    )
    brake_on = (not turning) and (btn.get("LEFT_TRIGGER", 0.0) >= 0.65 or jy <= -0.65)
    mini_on = (not drift_on) and (btn.get("WEST", 0.0) >= 0.55)
    nitro_on = (not drift_on) and (btn.get("NORTH", 0.0) >= 0.55)

    desired: dict[str, bool] = {
        "left": left_on,
        "right": right_on,
        "drift": drift_on,
        "brake": brake_on,
        "mini_boost": mini_on,
        "nitro": nitro_on,
        "nitro2": False,
        "ecu": False,
    }
    probs: dict[str, float] = {
        "left": round(min(1.0, left_score), 3),
        "right": round(min(1.0, right_score), 3),
        "drift": round(min(1.0, max(drift_btn, max(left_score, right_score) * 0.7)), 3),
        "brake": round(min(1.0, btn.get("LEFT_TRIGGER", 0.0)), 3),
        "mini_boost": round(min(1.0, btn.get("WEST", 0.0)), 3),
        "nitro": round(min(1.0, btn.get("NORTH", 0.0)), 3),
        "nitro2": 0.0,
        "ecu": 0.0,
    }
    return desired, probs


class NitrogenPolicyClient:
    """Non-blocking background RTX 5080 CUDA client for NVIDIA MineDojo/NitroGen (500M).

    Because NitroGen outputs a 16-step future trajectory chunk (~500ms at 30Hz),
    inference runs asynchronously in a dedicated thread so the 60fps Qt video loop
    and 60Hz boost-fusion / human override NEVER stall.
    """

    def __init__(self, ckpt_path: Path | None = None, *, steps: int = 8) -> None:
        self.ckpt_path = ckpt_path or NITROGEN_CKPT_PATH
        self.steps = max(4, min(16, int(steps)))
        self._proc: subprocess.Popen[str] | None = None
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()
        self._frame_event = threading.Event()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._pending_rgb256: bytes | None = None
        self._latest_j_left: np.ndarray | None = None
        self._latest_buttons: np.ndarray | None = None
        self._latest_chunk_ts = 0.0
        # Rolling 3-chunk history for temporal ensembling (smooths stochastic DiT samples)
        self._chunk_hist: deque[tuple[np.ndarray, np.ndarray, float]] = deque(maxlen=3)
        self._last_inf_ms = 0.0
        self._loading = False
        self._ready = False
        self._last_error = ""

    @property
    def ready(self) -> bool:
        return self._ready

    @property
    def loading(self) -> bool:
        return self._loading

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def last_inf_ms(self) -> float:
        return self._last_inf_ms

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        if not self.ckpt_path.is_file() or self.ckpt_path.stat().st_size < 1_950_000_000:
            self._last_error = "NitroGen 权重 ng.pt 尚未下载完成"
            return
        self._stop_event.clear()
        self._loading = True
        self._last_error = ""
        self._thread = threading.Thread(
            target=self._worker_loop, name="nitrogen-cuda-client", daemon=True
        )
        self._thread.start()

    def submit_frame(self, rgb: np.ndarray) -> None:
        """Push latest RGB frame (16:9 HUD-trimmed -> 256x256) without blocking 60fps UI."""
        if not self._ready and not self._loading:
            self.start()
        if not self._ready:
            return
        h, w = rgb.shape[:2]
        # Trim ultra-wide mobile 20:9 side HUD clusters (leaderboard + touch pads) to native ~16:9
        if h > 0 and (w / float(h)) > 1.85:
            x0, x1 = int(round(w * 0.12)), int(round(w * 0.88))
            view = rgb[:, x0:x1]
        else:
            view = rgb
        im = Image.fromarray(view).resize(
            (NITROGEN_IMG_SIZE, NITROGEN_IMG_SIZE), Image.Resampling.BILINEAR
        )
        raw = np.ascontiguousarray(np.asarray(im, dtype=np.uint8)).tobytes()
        with self._lock:
            self._pending_rgb256 = raw
        self._frame_event.set()

    def latest_step(self, now: float) -> tuple[np.ndarray, np.ndarray, float] | None:
        """Return temporally-ensembled `(j_left_xy, buttons_vec, inf_ms)` across recent chunks."""
        with self._lock:
            if not self._chunk_hist:
                return None
            jl_sum = np.zeros(2, dtype=np.float32)
            bt_sum: np.ndarray | None = None
            w_tot = 0.0
            for age_rank, (jl, bt, c_ts) in enumerate(reversed(list(self._chunk_hist))):
                horizon = int(jl.shape[0])
                age = max(0.0, now - c_ts)
                idx = min(horizon - 1, int(age / NITROGEN_STEP_SEC))
                w_c = math.exp(-0.55 * age_rank)
                jl_sum += w_c * jl[idx]
                bt_sum = (w_c * bt[idx]) if bt_sum is None else (bt_sum + w_c * bt[idx])
                w_tot += w_c
            assert bt_sum is not None
            inv = 1.0 / max(1e-6, w_tot)
            return (jl_sum * inv), (bt_sum * inv), self._last_inf_ms

    def reset_buffer(self) -> None:
        with self._lock:
            self._latest_j_left = None
            self._latest_buttons = None
            self._latest_chunk_ts = 0.0
            self._chunk_hist.clear()

    def _spawn_worker(self) -> socket.socket:
        env = dict(os.environ)
        for key in ("__PYVENV_LAUNCHER__", "PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
            env.pop(key, None)
        env["PYTHONUTF8"] = "1"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        py_bin = V3CudaPolicyClient._gpu_python()
        proc = subprocess.Popen(
            [
                py_bin,
                str(NITROGEN_WORKER_SCRIPT),
                "--ckpt",
                str(self.ckpt_path),
                "--steps",
                str(self.steps),
            ],
            cwd=str(PROJECT_ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=flags,
        )
        assert proc.stdout is not None
        port = 0
        last_line = ""
        deadline = time.monotonic() + 90.0
        while time.monotonic() < deadline and not self._stop_event.is_set():
            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    break
                time.sleep(0.05)
                continue
            last_line = line.strip()
            if last_line.startswith("READY "):
                for tok in last_line.split():
                    if tok.startswith("port="):
                        port = int(tok.split("=", 1)[1])
                break
        if port <= 0:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass
            raise RuntimeError(f"NitroGen CUDA 服务启动失败: {last_line or 'timeout'}")
        sock = socket.create_connection(("127.0.0.1", port), timeout=10.0)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._proc = proc
        self._sock = sock
        return sock

    @staticmethod
    def _recv_exact(sock: socket.socket, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("NitroGen worker closed")
            buf.extend(chunk)
        return bytes(buf)

    def _worker_loop(self) -> None:
        try:
            sock = self._spawn_worker()
            self._ready = True
            self._loading = False
            while not self._stop_event.is_set():
                if not self._frame_event.wait(timeout=0.15):
                    continue
                self._frame_event.clear()
                with self._lock:
                    raw = self._pending_rgb256
                    self._pending_rgb256 = None
                if raw is None:
                    continue
                t0 = time.perf_counter_ns()
                sock.sendall(struct.pack("<I", 1) + raw)
                horizon, n_btn = struct.unpack("<II", self._recv_exact(sock, 8))
                jl_bytes = self._recv_exact(sock, horizon * 2 * 4)
                bt_bytes = self._recv_exact(sock, horizon * n_btn * 4)
                j_left = np.frombuffer(jl_bytes, dtype=np.float32).reshape(horizon, 2).copy()
                btns = np.frombuffer(bt_bytes, dtype=np.float32).reshape(horizon, n_btn).copy()
                dt_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
                with self._lock:
                    now_ts = time.monotonic()
                    self._latest_j_left = j_left
                    self._latest_buttons = btns
                    self._latest_chunk_ts = now_ts
                    self._chunk_hist.append((j_left, btns, now_ts))
                    self._last_inf_ms = dt_ms
        except Exception as exc:  # noqa: BLE001
            self._last_error = str(exc)
        finally:
            self._ready = False
            self._loading = False

    def close(self) -> None:
        self._stop_event.set()
        self._frame_event.set()
        if self._sock is not None:
            try:
                self._sock.sendall(struct.pack("<I", 0))
            except Exception:  # noqa: BLE001
                pass
            try:
                self._sock.close()
            except Exception:  # noqa: BLE001
                pass
            self._sock = None
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=2.0)
            except Exception:  # noqa: BLE001
                try:
                    self._proc.kill()
                except Exception:  # noqa: BLE001
                    pass
            self._proc = None
        self._ready = False
        self._loading = False


def load_latest_policy(
    models_dir: Path | None = None,
) -> V3CudaPolicyClient | SpatialActPolicy | CompactConvPolicy | OnnxPolicyRuntime | None:
    """Load newest trained driving policy (prefers V3 RTX CUDA, then V2 BLAS, then V1)."""
    folder = models_dir or MODELS_DIR
    v3_pt = folder / "policy_latest_v3.pt"
    onnx_path = folder / "policy_latest.onnx"
    npz_path = folder / "policy_latest.npz"
    meta_path = folder / "policy_latest.json"
    meta: dict[str, Any] = {}
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            meta = {}
    if v3_pt.is_file() and str(meta.get("schema") or "").startswith("elara-mobile-pilot-policy/3"):
        return V3CudaPolicyClient(v3_pt, meta=meta)
    if npz_path.is_file():
        try:
            with np.load(npz_path) as probe:
                is_v2 = "road_conv1.weight" in probe.files
            if is_v2:
                return SpatialActPolicy.load(npz_path, meta=meta)
            if onnx_path.is_file():
                try:
                    return OnnxPolicyRuntime(onnx_path)
                except Exception:  # noqa: BLE001
                    pass
            return CompactConvPolicy.load(npz_path)
        except Exception:  # noqa: BLE001
            pass
    if v3_pt.is_file():
        return V3CudaPolicyClient(v3_pt, meta=meta)
    if onnx_path.is_file():
        try:
            return OnnxPolicyRuntime(onnx_path)
        except Exception:  # noqa: BLE001
            pass
    return None


# ---------------------------------------------------------------------------
# 60Hz Multi-Mode Fast Brain Controller (Manual / Assist / Vision / Policy)
# ---------------------------------------------------------------------------


class FastBrainController:
    """Real-time 60Hz driving controller with instant human override & DAgger tagging."""

    def __init__(self, models_dir: Path | None = None) -> None:
        self.mode: str = "manual"
        self.models_dir = models_dir or MODELS_DIR
        self.perception = VisualPerceptionTracker()
        self.policy: (
            V3CudaPolicyClient | SpatialActPolicy | CompactConvPolicy | OnnxPolicyRuntime | None
        ) = load_latest_policy(self.models_dir)
        self.nitrogen: NitrogenPolicyClient = NitrogenPolicyClient()
        self.hybrid_boost: bool = True  # Fuse decoupled high-res ROI boost/nitro/ECU assist
        self._frame_stack: deque[np.ndarray] = deque(maxlen=POLICY_STACK_FRAMES)
        self._v2_road_stack: deque[np.ndarray] = deque(maxlen=V2_STACK_FRAMES)
        self._v2_map_stack: deque[np.ndarray] = deque(maxlen=V2_STACK_FRAMES)
        self._action_hist: deque[np.ndarray] = deque(maxlen=V2_HIST_STEPS)
        self._chunk_queue: deque[np.ndarray] = deque(maxlen=V2_CHUNK_STEPS)
        # Strict 43ms cadence sync (prevents 60Hz vs 23Hz 2.6x timebase distortion!)
        self._last_neural_ts = 0.0
        self._cached_probs_vec: np.ndarray | None = None
        self._last_inf_ms = 0.0
        self._prev_drift_active = False
        self._human_held: set[str] = set()
        self._ai_held: set[str] = set()

        # Cooldowns & pulse state for crisp human-like boost/steering actuation
        self._mini_boost_until = 0.0
        self._mini_boost_cooldown = 0.0
        self._nitro_until = 0.0
        self._nitro_cooldown = 0.0
        self._nitro_slot_active = "nitro"
        self._ecu_until = 0.0
        self._ecu_cooldown = 0.0
        self._reset_until = 0.0
        self._reset_cooldown = 0.0
        self._drift_until = 0.0
        self._drift_dir = ""
        self._prev_policy_state: dict[str, bool] = {a: False for a in RACING_ACTION_ORDER}
        self._last_decision = BrainDecision(mode="manual")

    def _clear_temporal_buffers(self) -> None:
        self._frame_stack.clear()
        self._v2_road_stack.clear()
        self._v2_map_stack.clear()
        self._action_hist.clear()
        self._chunk_queue.clear()
        self._last_neural_ts = 0.0
        self._cached_probs_vec = None
        self._last_inf_ms = 0.0
        self._prev_drift_active = False
        self._prev_policy_state = {a: False for a in RACING_ACTION_ORDER}

    def close(self) -> None:
        if isinstance(self.policy, V3CudaPolicyClient):
            self.policy.close()
        self.nitrogen.close()

    def reload_policy(self) -> bool:
        self.close()
        self.policy = load_latest_policy(self.models_dir)
        self._clear_temporal_buffers()
        return self.policy is not None

    def policy_summary(self) -> dict[str, Any]:
        if self.policy is None:
            return {"loaded": False, "backend": "", "meta": {}}
        return {
            "loaded": True,
            "backend": self.policy.backend,
            "meta": self.policy.meta,
        }

    def set_mode(self, mode: str, touch: MultiTouchController | None = None) -> str:
        valid = {m for m, _ in BRAIN_MODES}
        target = mode if mode in valid else "manual"
        if target != self.mode:
            self.mode = target
            self.perception.reset()
            self._clear_temporal_buffers()
            self.nitrogen.reset_buffer()
            if target == "nitrogen_auto":
                self.nitrogen.start()
            if touch is not None:
                self._release_ai_actions(touch)
        return self.mode

    def set_human_action(
        self, action: str, pressed: bool, touch: MultiTouchController | None = None
    ) -> None:
        """Record human keyboard input; always takes 0ms priority over AI."""
        if pressed:
            self._human_held.add(action)
        else:
            self._human_held.discard(action)
        if touch is not None:
            touch.set_action(action, pressed)

    def clear_all_inputs(self, touch: MultiTouchController | None = None) -> None:
        self._human_held.clear()
        self._ai_held.clear()
        if touch is not None:
            touch.release_all()

    def current_record_source(self, phone_touch_active: bool = False) -> str:
        """Tag recorded frames for DAgger: human overrides during AI mode get 3x weight."""
        # If policy_auto has no loaded model, treat driving as normal human demonstration
        if self.mode == "manual" or (self.mode == "policy_auto" and self.policy is None):
            return "human"
        if self._human_held or phone_touch_active:
            return "human_correction"
        return f"ai_{self.mode}"

    def _release_ai_actions(self, touch: MultiTouchController) -> None:
        for act in list(self._ai_held):
            if act not in self._human_held:
                touch.set_action(act, False)
        self._ai_held.clear()

    def _apply_ai_actions(
        self, desired: dict[str, bool], touch: MultiTouchController | None
    ) -> None:
        if touch is None:
            return
        # Never override keys actively held by the human driver
        for act, want in desired.items():
            if act in self._human_held:
                continue
            if want:
                touch.set_action(act, True)
                self._ai_held.add(act)
            elif act in self._ai_held:
                touch.set_action(act, False)
                self._ai_held.discard(act)
        # Release any stale AI action not listed in desired
        for act in list(self._ai_held):
            if act not in desired and act not in self._human_held:
                touch.set_action(act, False)
                self._ai_held.discard(act)

    def step(
        self,
        rgb: np.ndarray,
        profile: RacingPadProfile,
        touch: MultiTouchController | None = None,
        *,
        now: float | None = None,
    ) -> BrainDecision:
        """Run one 60Hz perception + decision + actuation cycle (<3ms)."""
        ts = time.monotonic() if now is None else now
        vis = self.perception.analyze(rgb, profile, now=ts)

        if self.mode == "manual":
            dec = BrainDecision(mode="manual", vision=vis, note="手动试驾")
            self._last_decision = dec
            return dec

        if self.mode == "assist":
            desired = self._step_assist(vis, ts)
            self._apply_ai_actions(desired, touch)
            dec = BrainDecision(
                mode="assist",
                desired_actions=desired,
                human_override=bool(self._human_held),
                inference_ms=vis.perception_ms,
                note="自动小喷/氮气辅助中",
                vision=vis,
            )
            self._last_decision = dec
            return dec

        if self.mode == "vision_auto":
            desired, note = self._step_vision_auto(vis, ts)
            self._apply_ai_actions(desired, touch)
            dec = BrainDecision(
                mode="vision_auto",
                desired_actions=desired,
                human_override=bool(self._human_held),
                inference_ms=vis.perception_ms,
                note=note,
                vision=vis,
            )
            self._last_decision = dec
            return dec

        if self.mode == "nitrogen_auto":
            dec = self._step_nitrogen_auto(rgb, vis, ts, touch)
            self._last_decision = dec
            return dec

        # policy_auto (RTX-trained V3/V2/V1 + DAgger human override)
        dec = self._step_policy_auto(rgb, vis, ts, touch)
        self._last_decision = dec
        return dec

    def _step_nitrogen_auto(
        self,
        rgb: np.ndarray,
        vis: VisualPerception,
        ts: float,
        touch: MultiTouchController | None,
    ) -> BrainDecision:
        self.nitrogen.submit_frame(rgb)
        if self.nitrogen.last_error:
            if touch is not None:
                self._release_ai_actions(touch)
            return BrainDecision(
                mode="nitrogen_auto",
                human_override=bool(self._human_held),
                note=f"NitroGen: {self.nitrogen.last_error[:32]}",
                vision=vis,
            )
        sample = self.nitrogen.latest_step(ts)
        if sample is None:
            note = (
                "NitroGen 500M 正在加载至 RTX 5080…"
                if self.nitrogen.loading
                else "NitroGen 首帧推理预热中…"
            )
            return BrainDecision(
                mode="nitrogen_auto",
                human_override=bool(self._human_held),
                note=note,
                vision=vis,
            )

        j_left_xy, btn_vec, inf_ms = sample
        desired, probs = map_nitrogen_gamepad_to_racing(j_left_xy, btn_vec)

        if self.hybrid_boost:
            assist_boost = self._step_assist(vis, ts)
            drift_just_released = self._prev_drift_active and not desired.get("drift", False)
            if drift_just_released and vis.mini_boost_score >= 0.22:
                self._mini_boost_until = max(self._mini_boost_until, ts + 0.085)
                assist_boost["mini_boost"] = True
            for b_key in ("mini_boost", "nitro", "nitro2", "ecu"):
                if assist_boost.get(b_key):
                    desired[b_key] = True

        self._prev_drift_active = bool(desired.get("drift", False))
        if vis.stuck_seconds >= 2.8 and ts >= self._reset_cooldown:
            self._reset_until = ts + 0.11
            self._reset_cooldown = ts + 5.0
        desired["reset"] = ts < self._reset_until

        human_override = bool(self._human_held)
        self._apply_ai_actions(desired, touch)
        note = (
            "DAgger 人工纠偏接管中"
            if human_override
            else f"NitroGen500M 摇杆X={float(j_left_xy[0]):+.2f} ({inf_ms:.0f}ms)"
        )
        return BrainDecision(
            mode="nitrogen_auto",
            desired_actions=desired,
            probs=probs,
            human_override=human_override,
            inference_ms=round(inf_ms, 2),
            note=note,
            vision=vis,
        )

    def _step_assist(self, vis: VisualPerception, ts: float) -> dict[str, bool]:
        desired: dict[str, bool] = {}
        # Trigger crisp 75ms tap on mini_boost glow
        if vis.mini_boost_ready and ts >= self._mini_boost_cooldown:
            self._mini_boost_until = ts + 0.075
            self._mini_boost_cooldown = ts + 0.34
        desired["mini_boost"] = ts < self._mini_boost_until

        # Trigger nitro on glow (supports both N2O slot 1 and slot 2)
        if (
            (vis.nitro_ready or vis.nitro2_ready)
            and "drift" not in self._human_held
            and ts >= self._nitro_cooldown
            and abs(vis.steering_error) < 0.45
        ):
            self._nitro_slot_active = "nitro" if vis.nitro_ready else "nitro2"
            self._nitro_until = ts + 0.075
            self._nitro_cooldown = ts + 1.8
        desired["nitro"] = (ts < self._nitro_until) and self._nitro_slot_active == "nitro"
        desired["nitro2"] = (ts < self._nitro_until) and self._nitro_slot_active == "nitro2"

        # Trigger ECU skill on glow during straights / exits
        if (
            vis.ecu_ready
            and "drift" not in self._human_held
            and ts >= self._ecu_cooldown
            and abs(vis.steering_error) < 0.40
        ):
            self._ecu_until = ts + 0.085
            self._ecu_cooldown = ts + 4.0
        desired["ecu"] = ts < self._ecu_until
        return desired

    def _step_vision_auto(self, vis: VisualPerception, ts: float) -> tuple[dict[str, bool], str]:
        desired: dict[str, bool] = {a: False for a in RACING_ACTION_ORDER}
        desired["reset"] = False
        note = "直道巡航"

        # 1. Stuck recovery watchdog (>2.6s static -> pulse reset once)
        if vis.stuck_seconds >= 2.6 and ts >= self._reset_cooldown:
            self._reset_until = ts + 0.11
            self._reset_cooldown = ts + 5.0
            self._drift_until = 0.0
        if ts < self._reset_until:
            desired["reset"] = True
            return desired, "检测到卡墙，自动复位"

        # 2. Sharp curve drift initiation + hold
        err = vis.steering_error
        curve = vis.curve_ahead
        if ts < self._drift_until and self._drift_dir:
            desired[self._drift_dir] = True
            desired["drift"] = True
            note = f"视觉漂移过弯 ({'右' if self._drift_dir == 'right' else '左'})"
        else:
            self._drift_dir = ""
            if vis.road_confidence >= 0.22 and abs(curve) >= 0.58 and abs(err) >= 0.25:
                self._drift_dir = "right" if curve > 0 else "left"
                self._drift_until = ts + 0.24
                desired[self._drift_dir] = True
                desired["drift"] = True
                note = "大弯起漂"
            elif abs(err) >= 0.14:
                # Smooth PWM pulse steering so the car avoids oscillating left/right
                duty = min(1.0, (abs(err) - 0.10) / 0.45)
                phase = (ts * 12.0) % 1.0  # 12Hz PWM cycle
                if phase < duty:
                    desired["right" if err > 0 else "left"] = True
                note = f"视觉纠偏 ({'右' if err > 0 else '左'} {err:+.2f})"

        # 3. Auto mini_boost, dual nitro, and ECU
        assist_part = self._step_assist(vis, ts)
        if assist_part.get("mini_boost"):
            desired["mini_boost"] = True
            note = "视觉自动小喷"
        if assist_part.get("nitro") and not desired["drift"]:
            desired["nitro"] = True
            note = "视觉自动氮气1"
        if assist_part.get("nitro2") and not desired["drift"]:
            desired["nitro2"] = True
            note = "视觉自动氮气2"
        if assist_part.get("ecu") and not desired["drift"]:
            desired["ecu"] = True
            note = "视觉自动 ECU"

        return desired, note

    def _step_policy_auto(
        self,
        rgb: np.ndarray,
        vis: VisualPerception,
        ts: float,
        touch: MultiTouchController | None,
    ) -> BrainDecision:
        if self.policy is None:
            if touch is not None:
                self._release_ai_actions(touch)
            return BrainDecision(
                mode="policy_auto",
                human_override=bool(self._human_held),
                note="尚未训练模型：请先录 3-5 圈数据再点「⚡ RTX 5080 训练」",
                vision=vis,
            )

        # Strict 43ms time-step synchronization (1:1 match with ~23Hz training cadence)
        due_for_neural = (
            self._cached_probs_vec is None
            or (ts - self._last_neural_ts) >= (V3_TIME_STEP_SEC - 0.002)
        )
        if due_for_neural:
            t0 = time.perf_counter_ns()
            if isinstance(self.policy, V3CudaPolicyClient):
                r_hi, r_lo, m_chw = preprocess_v3_crops(rgb)
                if not self._v2_road_stack:
                    for _ in range(V2_STACK_FRAMES):
                        self._v2_road_stack.append(r_lo)
                        self._v2_map_stack.append(m_chw)
                else:
                    self._v2_road_stack.append(r_lo)
                    self._v2_map_stack.append(m_chw)
                roads = list(self._v2_road_stack)
                maps = list(self._v2_map_stack)
                diff1 = roads[-1] - roads[-2]
                diff2 = roads[-1] - roads[-3]
                motion_8 = np.concatenate([diff1, diff2, _ROAD_COORD_GRID], axis=0)
                map_6 = np.concatenate([maps[-3], maps[-1]], axis=0)

                chunk = self.policy.predict_chunk_probs(r_hi, motion_8, map_6)
                self._chunk_queue.append(chunk)
                n_act = self.policy.n_actions
                num = np.zeros(n_act, dtype=np.float32)
                den = 0.0
                for age, prev_chunk in enumerate(reversed(list(self._chunk_queue))):
                    if age < prev_chunk.shape[0]:
                        w_t = math.exp(-0.50 * age)
                        num += w_t * prev_chunk[age]
                        den += w_t
                probs_vec = num / max(1e-6, den)
            elif isinstance(self.policy, SpatialActPolicy):
                r_chw, m_chw = preprocess_v2_crops(rgb)
                if not self._v2_road_stack:
                    for _ in range(V2_STACK_FRAMES):
                        self._v2_road_stack.append(r_chw)
                        self._v2_map_stack.append(m_chw)
                else:
                    self._v2_road_stack.append(r_chw)
                    self._v2_map_stack.append(m_chw)

                road_14 = np.concatenate(list(self._v2_road_stack) + [_ROAD_COORD_GRID], axis=0)
                maps = list(self._v2_map_stack)
                map_6 = np.concatenate([maps[max(0, len(maps) - 3)], maps[-1]], axis=0)

                n_act = self.policy.n_actions
                if not self._action_hist:
                    for _ in range(self.policy.hist_steps):
                        self._action_hist.append(np.zeros(n_act, dtype=np.float32))
                hist_vec = np.concatenate(list(self._action_hist), axis=0)

                chunk = self.policy.predict_chunk_probs(road_14, map_6, hist_vec)
                self._chunk_queue.append(chunk)
                num = np.zeros(n_act, dtype=np.float32)
                den = 0.0
                for age, prev_chunk in enumerate(reversed(list(self._chunk_queue))):
                    if age < prev_chunk.shape[0]:
                        w_t = math.exp(-0.45 * age)
                        num += w_t * prev_chunk[age]
                        den += w_t
                probs_vec = num / max(1e-6, den)
            else:
                f_chw = preprocess_policy_frame(rgb)
                if not self._frame_stack:
                    for _ in range(POLICY_STACK_FRAMES):
                        self._frame_stack.append(f_chw)
                else:
                    self._frame_stack.append(f_chw)
                stacked = np.concatenate(list(self._frame_stack), axis=0)
                probs_vec = self.policy.predict_probs(stacked)
            self._last_inf_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
            self._cached_probs_vec = probs_vec
            self._last_neural_ts = ts
        else:
            assert self._cached_probs_vec is not None
            probs_vec = self._cached_probs_vec
        inf_ms = self._last_inf_ms

        probs: dict[str, float] = {}
        desired: dict[str, bool] = {}
        n_out = int(probs_vec.shape[0])
        for idx, act in enumerate(RACING_ACTION_ORDER):
            p = float(probs_vec[idx]) if idx < n_out else 0.0
            probs[act] = round(p, 3)
            th_on = self.policy.thresholds[idx] if idx < len(self.policy.thresholds) else 0.50
            th_off = max(0.20, th_on - 0.14)
            prev = self._prev_policy_state.get(act, False)
            state = (p >= th_off) if prev else (p >= th_on)
            self._prev_policy_state[act] = state
            desired[act] = state

        # Mutual-exclusion safety: never hold left & right simultaneously
        if desired.get("left") and desired.get("right"):
            if probs["left"] >= probs["right"]:
                desired["right"] = False
            else:
                desired["left"] = False

        # Decoupled high-res ROI Boost Fusion (OR-fuses crisp mini_boost/nitro/nitro2/ecu)
        if self.hybrid_boost:
            assist_boost = self._step_assist(vis, ts)
            # Instant mini-boost follow-up right as drift releases
            drift_just_released = self._prev_drift_active and not desired.get("drift", False)
            if drift_just_released and vis.mini_boost_score >= 0.22:
                self._mini_boost_until = max(self._mini_boost_until, ts + 0.085)
                assist_boost["mini_boost"] = True
            for b_key in ("mini_boost", "nitro", "nitro2", "ecu"):
                if assist_boost.get(b_key):
                    desired[b_key] = True

        self._prev_drift_active = bool(desired.get("drift", False))

        # Safety stuck-watchdog remains active in policy mode too
        if vis.stuck_seconds >= 2.8 and ts >= self._reset_cooldown:
            self._reset_until = ts + 0.11
            self._reset_cooldown = ts + 5.0
        desired["reset"] = ts < self._reset_until

        human_override = bool(self._human_held)
        self._apply_ai_actions(desired, touch)

        # Record realized action into history buffer for next ACT chunk prediction
        realized = np.zeros(len(RACING_ACTION_ORDER), dtype=np.float32)
        for idx, act in enumerate(RACING_ACTION_ORDER):
            if act in self._human_held or (not human_override and desired.get(act, False)):
                realized[idx] = 1.0
        self._action_hist.append(realized)

        if isinstance(self.policy, V3CudaPolicyClient):
            tag = "V3预训练纯视觉ACT(CUDA)"
        elif isinstance(self.policy, SpatialActPolicy):
            tag = "V2空间ACT+融合连喷"
        else:
            tag = self.policy.backend
        note = (
            "DAgger 人工纠偏接管中（3× 权重录制）"
            if human_override
            else f"{tag} ({inf_ms:.2f}ms)"
        )
        return BrainDecision(
            mode="policy_auto",
            desired_actions=desired,
            probs=probs,
            human_override=human_override,
            inference_ms=round(inf_ms, 2),
            note=note,
            vision=vis,
        )

    @property
    def last_decision(self) -> BrainDecision:
        return self._last_decision


def format_brain_status_badge(decision: BrainDecision) -> str:
    """Format compact single-line live status string that fits cleanly without clipping."""
    v = decision.vision
    mb = "🔥小喷" if v.mini_boost_ready else f"小喷{v.mini_boost_score:.2f}"
    n_on = v.nitro_ready or v.nitro2_ready
    ni = "⚡氮气" if n_on else f"氮气{max(v.nitro_score, v.nitro2_score):.2f}"
    ec = " 🟢ECU" if v.ecu_ready else ""
    err = f"偏{v.steering_error:+.2f} 弯{v.curve_ahead:+.2f}"
    if decision.mode == "manual":
        return f"视觉 {v.perception_ms:.1f}ms · {mb} · {ni}{ec} · {err}"
    ov = " [人工]" if decision.human_override else ""
    inf = f"{decision.inference_ms:.1f}ms" if not math.isnan(decision.inference_ms) else "--"
    short_note = decision.note[:26]
    return f"{decision.mode}{ov} {inf} · {short_note} · {mb} · {ni}{ec}"
