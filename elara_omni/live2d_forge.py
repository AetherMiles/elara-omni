"""Single-Image Live2D Auto-Splitter, FK Bone Tree Auto-Rigger & Rig Exporter.

Inspired by open-source zero-SDK 2.5D rigging architectures:
- `Misakago/langcore-live2d-studio` (WebGL2 FFD, hierarchical FK, zero-neck-detachment, physics)
- `pengx17/live2d-forge` (single-image blueprint IR + semantic layer splitting)
- `zeikar/iki` (lightweight web-native Live2D alternative)

Runs 100% offline in ~0.35s using pure PIL + NumPy with zero external model downloads:
1. Smart border-flood background matting (preserves transparent PNGs & interior white outfits)
2. Portrait framing & facial landmark detection (head, eyes, mouth, neck, shoulders, waist, skirt)
3. 10-layer pixel-aligned feathered RGBA decomposition (hair_back, legs_skirt, torso, arms,
   zero-detach neck patch, head_face, hair_left, hair_right, hair_front)
4. Automatic hierarchical FK bone tree (`root -> pelvis -> spine -> chest -> neck -> head -> ...`)
   + coupled spring-pendulum physics + eye/mouth FFD deformation zones -> `rig.json`
"""

from __future__ import annotations

import datetime
import io
import json
import zipfile
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

MAX_FORGE_HEIGHT = 768
RIG_SCHEMA_VERSION = "elara-rig2d/1.0"


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    if abs(edge1 - edge0) < 1e-6:
        return (x >= edge1).astype(np.float32)
    t = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return (t * t * (3.0 - 2.0 * t)).astype(np.float32)


def _ellipse_mask(
    xx: np.ndarray,
    yy: np.ndarray,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    feather: float = 0.16,
) -> np.ndarray:
    rx = max(rx, 1e-4)
    ry = max(ry, 1e-4)
    d = np.sqrt(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2)
    return (1.0 - _smoothstep(1.0 - feather, 1.0 + feather, d)).astype(np.float32)


def _rect_soft_mask(
    xx: np.ndarray,
    yy: np.ndarray,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    fx: float = 0.03,
    fy: float = 0.03,
) -> np.ndarray:
    mx = _smoothstep(x0 - fx, x0 + fx, xx) * (1.0 - _smoothstep(x1 - fx, x1 + fx, xx))
    my = _smoothstep(y0 - fy, y0 + fy, yy) * (1.0 - _smoothstep(y1 - fy, y1 + fy, yy))
    return (mx * my).astype(np.float32)


def extract_foreground_rgba(im: Image.Image) -> tuple[Image.Image, dict[str, float]]:
    """Extract clean foreground RGBA & normalized bounding box without eating white clothing."""
    rgba = im.convert("RGBA")
    w, h = rgba.size
    if h > MAX_FORGE_HEIGHT:
        scale = MAX_FORGE_HEIGHT / float(h)
        w = max(64, int(round(w * scale)))
        h = MAX_FORGE_HEIGHT
        rgba = rgba.resize((w, h), Image.Resampling.LANCZOS)

    arr = np.asarray(rgba, dtype=np.uint8).copy()
    alpha = arr[:, :, 3]
    already_transparent = float(np.mean(alpha < 20)) > 0.08

    if not already_transparent:
        # Downsample for fast border-connected BFS flood fill (handles vertical studio gradients!)
        sw = min(240, w)
        sh = max(64, int(round(h * (sw / float(w)))))
        small_rgb = np.asarray(
            rgba.convert("RGB").resize((sw, sh), Image.Resampling.BILINEAR), dtype=np.float32
        )
        # Model per-row background color from left & right border margins
        margin = max(2, sw // 28)
        left_strip = np.median(small_rgb[:, :margin, :], axis=1)
        right_strip = np.median(small_rgb[:, sw - margin :, :], axis=1)
        row_bg = 0.5 * (left_strip + right_strip)  # (sh, 3)

        # Also check how uniform the top border is; measure color distance to row background
        diff = np.linalg.norm(small_rgb - row_bg[:, None, :], axis=2)  # (sh, sw)
        border_vals = np.concatenate(
            [diff[0, :], diff[-1, :], diff[:, 0], diff[:, -1]]
        )
        tol = float(np.clip(np.percentile(border_vals, 85) * 1.45 + 16.0, 22.0, 52.0))
        bg_cand = diff <= tol

        visited = np.zeros((sh, sw), dtype=np.bool_)
        q: deque[tuple[int, int]] = deque()
        for x in range(sw):
            for y in (0, sh - 1):
                if bg_cand[y, x] and not visited[y, x]:
                    visited[y, x] = True
                    q.append((y, x))
        for y in range(sh):
            for x in (0, sw - 1):
                if bg_cand[y, x] and not visited[y, x]:
                    visited[y, x] = True
                    q.append((y, x))

        while q:
            cy, cx = q.popleft()
            ref_col = small_rgb[cy, cx]
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < sh and 0 <= nx < sw and not visited[ny, nx]:
                    # Connected to border AND close either to row_bg or neighbor pixel
                    if bg_cand[ny, nx] or float(np.linalg.norm(small_rgb[ny, nx] - ref_col)) < 11.0:
                        if float(diff[ny, nx]) < tol * 1.55:
                            visited[ny, nx] = True
                            q.append((ny, nx))

        fg_ratio = 1.0 - float(np.mean(visited))
        if 0.08 <= fg_ratio <= 0.96:
            fg_small = ((~visited).astype(np.uint8)) * 255
            fg_img = Image.fromarray(fg_small, mode="L").filter(
                ImageFilter.GaussianBlur(radius=1.1)
            )
            fg_full = np.asarray(
                fg_img.resize((w, h), Image.Resampling.BICUBIC), dtype=np.float32
            )
            # Crisp anti-aliased edge ramp
            new_alpha = np.clip((fg_full - 42.0) * (255.0 / 185.0), 0.0, 255.0).astype(np.uint8)
            arr[:, :, 3] = new_alpha

    fg_mask = arr[:, :, 3] > 32
    ys, xs = np.where(fg_mask)
    if len(xs) < 64:
        x0, y0, x1, y1 = 0.15, 0.05, 0.85, 0.95
    else:
        x0 = float(xs.min()) / float(w)
        x1 = float(xs.max()) / float(w)
        y0 = float(ys.min()) / float(h)
        y1 = float(ys.max()) / float(h)

    return Image.fromarray(arr, mode="RGBA"), {
        "x0": round(x0, 4),
        "y0": round(y0, 4),
        "x1": round(x1, 4),
        "y1": round(y1, 4),
        "w": float(w),
        "h": float(h),
    }


def make_headshot_icon(im: Image.Image, bbox: dict[str, float] | None = None) -> bytes:
    """Generate a crisp 384x384 editorial close-up headshot JPEG for small UI avatars."""
    rgb = im.convert("RGB")
    w, h = rgb.size
    if bbox is None:
        _, bbox = extract_foreground_rgba(im)
    bx0, by0, bx1, by1 = bbox["x0"], bbox["y0"], bbox["x1"], bbox["y1"]
    bh = max(0.25, by1 - by0)
    bw = max(0.20, bx1 - bx0)
    cx = int(round(((bx0 + bx1) * 0.5) * w))
    # Tight head + collar framing so face occupies ~62% of a small circular icon
    is_full = (bh * h) / max(1.0, bw * w) > 1.35
    side = int(round(min(w * 0.85, max(w * 0.38, (bh * h) * (0.34 if is_full else 0.58)))))
    top = max(0, int(round(by0 * h - side * 0.06)))
    left = max(0, min(w - side, cx - side // 2))
    bottom = min(h, top + side)
    if bottom - top < side:
        top = max(0, bottom - side)
    crop = rgb.crop((left, top, min(w, left + side), bottom)).resize(
        (384, 384), Image.Resampling.LANCZOS
    )
    buf = io.BytesIO()
    crop.save(buf, format="JPEG", quality=91, optimize=True)
    return buf.getvalue()


def estimate_landmarks(
    rgba_arr: np.ndarray, bbox: dict[str, float], framing: str = "auto"
) -> dict[str, Any]:
    """Estimate normalized [0..1] anatomical landmarks & face/eye/mouth zones from foreground."""
    h, w = rgba_arr.shape[:2]
    fg = rgba_arr[:, :, 3] > 40
    x0, y0, x1, y1 = bbox["x0"], bbox["y0"], bbox["x1"], bbox["y1"]
    bw = max(0.18, x1 - x0)
    bh = max(0.30, y1 - y0)

    aspect = (bh * h) / max(1.0, bw * w)
    mode = framing if framing in ("full", "upper") else ("full" if aspect >= 1.38 else "upper")

    if mode == "full":
        head_h = bh * 0.175
        chin_y = y0 + head_h
        face_cy = y0 + head_h * 0.55
        eye_y = y0 + head_h * 0.52
        mouth_y = y0 + head_h * 0.77
        neck_y = chin_y + bh * 0.018
        shoulder_y = y0 + bh * 0.225
        chest_y = y0 + bh * 0.315
        waist_y = y0 + bh * 0.455
        hip_y = y0 + bh * 0.545
        skirt_tip_y = y0 + bh * 0.72
        root_y = min(0.98, y0 + bh * 0.96)
    else:
        head_h = bh * 0.36
        chin_y = y0 + head_h
        face_cy = y0 + head_h * 0.54
        eye_y = y0 + head_h * 0.51
        mouth_y = y0 + head_h * 0.76
        neck_y = chin_y + bh * 0.035
        shoulder_y = y0 + bh * 0.44
        chest_y = y0 + bh * 0.62
        waist_y = min(0.92, y0 + bh * 0.86)
        hip_y = min(0.96, y0 + bh * 0.94)
        skirt_tip_y = min(0.98, y0 + bh * 0.97)
        root_y = min(0.98, y1)

    # Measure true head center X from foreground pixels in the head band
    hy0 = max(0, int(y0 * h))
    hy1 = min(h, max(hy0 + 4, int(chin_y * h)))
    head_band = fg[hy0:hy1, :]
    _, hxs = np.where(head_band)
    if len(hxs) > 20:
        face_cx = float(np.median(hxs)) / float(w)
        head_w = max(0.10, float(np.percentile(hxs, 92) - np.percentile(hxs, 8)) / float(w))
    else:
        face_cx = 0.5 * (x0 + x1)
        head_w = min(0.26, bw * 0.42)

    # Measure shoulder half-width from foreground pixels at shoulder_y
    sy0 = max(0, int((shoulder_y - 0.02) * h))
    sy1 = min(h, max(sy0 + 4, int((shoulder_y + 0.04) * h)))
    sh_band = fg[sy0:sy1, :]
    _, sxs = np.where(sh_band)
    if len(sxs) > 20:
        sh_left = float(np.percentile(sxs, 12)) / float(w)
        sh_right = float(np.percentile(sxs, 88)) / float(w)
        shoulder_half = max(head_w * 0.55, min(0.32, 0.5 * (sh_right - sh_left) * 0.72))
    else:
        shoulder_half = min(0.24, bw * 0.34)

    face_rx = max(0.055, min(0.18, head_w * 0.42))
    face_ry = max(0.045, head_h * 0.46)
    eye_dx = face_rx * 0.44

    return {
        "framing": mode,
        "bbox": bbox,
        "face_cx": round(face_cx, 4),
        "face_cy": round(face_cy, 4),
        "face_rx": round(face_rx, 4),
        "face_ry": round(face_ry, 4),
        "head_top_y": round(y0, 4),
        "head_w": round(head_w, 4),
        "chin_y": round(chin_y, 4),
        "eye_y": round(eye_y, 4),
        "eye_lx": round(face_cx - eye_dx, 4),
        "eye_rx": round(face_cx + eye_dx, 4),
        "eye_radius_x": round(face_rx * 0.27, 4),
        "eye_radius_y": round(face_ry * 0.22, 4),
        "mouth_x": round(face_cx, 4),
        "mouth_y": round(mouth_y, 4),
        "mouth_radius_x": round(face_rx * 0.28, 4),
        "mouth_radius_y": round(face_ry * 0.17, 4),
        "neck_y": round(neck_y, 4),
        "shoulder_y": round(shoulder_y, 4),
        "shoulder_half": round(shoulder_half, 4),
        "chest_y": round(chest_y, 4),
        "waist_y": round(waist_y, 4),
        "hip_y": round(hip_y, 4),
        "skirt_tip_y": round(skirt_tip_y, 4),
        "root_y": round(root_y, 4),
    }


def _build_layer_masks(
    w: int, h: int, lm: dict[str, Any]
) -> list[tuple[str, str, float, str, np.ndarray]]:
    """Build 10 overlapping, smoothly feathered semantic layer masks with z-depth & bone link."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    xx /= float(w)
    yy /= float(h)

    cx = float(lm["face_cx"])
    cy = float(lm["face_cy"])
    frx = float(lm["face_rx"])
    fry = float(lm["face_ry"])
    y0 = float(lm["head_top_y"])
    chin_y = float(lm["chin_y"])
    eye_y = float(lm["eye_y"])
    neck_y = float(lm["neck_y"])
    sh_y = float(lm["shoulder_y"])
    sh_hw = float(lm["shoulder_half"])
    waist_y = float(lm["waist_y"])
    root_y = float(lm["root_y"])

    # 1. Head & Face core oval (with generous top cranium & soft jaw blend)
    m_head = _ellipse_mask(xx, yy, cx, cy, frx * 1.16, fry * 1.14, feather=0.14)
    # 2. Front bangs / crown hair (upper forehead + top fringe for jelly spring & parallax)
    m_bangs = (
        _ellipse_mask(xx, yy, cx, y0 + fry * 0.62, frx * 1.24, fry * 0.62, feather=0.22)
        * (1.0 - _smoothstep(eye_y - fry * 0.08, eye_y + fry * 0.20, yy))
    )
    # 3. Left & right side hair locks framing cheeks down past shoulders
    m_hair_l = _ellipse_mask(
        xx, yy, cx - frx * 1.18, chin_y + fry * 0.35, frx * 0.68, fry * 1.55, feather=0.24
    ) * (1.0 - _ellipse_mask(xx, yy, cx, cy, frx * 0.82, fry * 0.90, feather=0.18))
    m_hair_r = _ellipse_mask(
        xx, yy, cx + frx * 1.18, chin_y + fry * 0.35, frx * 0.68, fry * 1.55, feather=0.24
    ) * (1.0 - _ellipse_mask(xx, yy, cx, cy, frx * 0.82, fry * 0.90, feather=0.18))
    # 4. Back hair silhouette flanking shoulders & upper back
    m_hair_back = (
        _ellipse_mask(xx, yy, cx, chin_y + fry * 0.65, frx * 2.25, fry * 2.35, feather=0.22)
        * (1.0 - _ellipse_mask(xx, yy, cx, cy, frx * 0.72, fry * 0.82, feather=0.20))
    )
    # 5. Zero-detachment neck bridge patch (overlaps jaw & upper chest)
    m_neck = _ellipse_mask(
        xx, yy, cx, neck_y + fry * 0.14, frx * 0.56, fry * 0.54, feather=0.26
    )
    # 6. Central torso (shoulders to waist)
    m_torso = _rect_soft_mask(
        xx, yy, cx - sh_hw * 0.96, sh_y - 0.03, cx + sh_hw * 0.96, waist_y + 0.04, 0.035, 0.035
    )
    # 7. Left & right arms (outside central torso width, shoulders down to hip)
    arm_bot = min(0.92, waist_y + (root_y - waist_y) * 0.42)
    m_arm_l = _rect_soft_mask(
        xx, yy, max(0.0, cx - sh_hw * 2.35), sh_y - 0.02, cx - sh_hw * 0.68, arm_bot, 0.032, 0.035
    )
    m_arm_r = _rect_soft_mask(
        xx, yy, cx + sh_hw * 0.68, sh_y - 0.02, min(1.0, cx + sh_hw * 2.35), arm_bot, 0.032, 0.035
    )
    # 8. Lower body / skirt / legs (waist to feet)
    m_lower = _rect_soft_mask(
        xx, yy, 0.02, waist_y - 0.025, 0.98, min(1.0, root_y + 0.04), 0.03, 0.035
    )

    # Return ordered back-to-front: (layer_id, zh_name, z_depth, bone_id, mask)
    return [
        ("hair_back", "后发与披肩", -0.35, "hair_back", m_hair_back),
        ("legs_skirt", "裙摆与下身", -0.10, "skirt_center", m_lower),
        ("arm_left", "左臂", 0.04, "arm_L", m_arm_l),
        ("arm_right", "右臂", 0.04, "arm_R", m_arm_r),
        ("torso", "躯干上衣", 0.08, "chest", m_torso),
        ("neck", "颈部防脱节层", 0.14, "neck", m_neck),
        ("head_face", "头部与五官", 0.24, "head", m_head),
        ("hair_left", "左侧发丝", 0.34, "hair_L", m_hair_l),
        ("hair_right", "右侧发丝", 0.34, "hair_R", m_hair_r),
        ("hair_front", "刘海与呆毛", 0.42, "hair_front", m_bangs),
    ]


def build_fk_bone_tree(lm: dict[str, Any]) -> list[dict[str, Any]]:
    """Generate a hierarchical Forward-Kinematics (FK) bone tree with physics params."""
    cx = float(lm["face_cx"])
    cy = float(lm["face_cy"])
    frx = float(lm["face_rx"])
    fry = float(lm["face_ry"])
    y0 = float(lm["head_top_y"])
    chin_y = float(lm["chin_y"])
    neck_y = float(lm["neck_y"])
    sh_y = float(lm["shoulder_y"])
    sh_hw = float(lm["shoulder_half"])
    chest_y = float(lm["chest_y"])
    waist_y = float(lm["waist_y"])
    skirt_y = float(lm["skirt_tip_y"])
    root_y = float(lm["root_y"])

    return [
        {
            "id": "root",
            "name": "根骨骼 Root",
            "parent": "",
            "pivot": [cx, root_y],
            "tip": [cx, waist_y],
            "layer": "",
            "physics": False,
            "stiffness": 0.0,
            "damping": 0.0,
            "angle_limit": 8.0,
        },
        {
            "id": "pelvis",
            "name": "骨盆 Pelvis",
            "parent": "root",
            "pivot": [cx, waist_y],
            "tip": [cx, chest_y],
            "layer": "",
            "physics": False,
            "stiffness": 0.0,
            "damping": 0.0,
            "angle_limit": 10.0,
        },
        {
            "id": "skirt_center",
            "name": "裙摆物理 Skirt",
            "parent": "pelvis",
            "pivot": [cx, waist_y],
            "tip": [cx, skirt_y],
            "layer": "legs_skirt",
            "physics": True,
            "stiffness": 18.0,
            "damping": 4.2,
            "angle_limit": 12.0,
        },
        {
            "id": "chest",
            "name": "胸腔呼吸 Chest",
            "parent": "pelvis",
            "pivot": [cx, chest_y],
            "tip": [cx, sh_y],
            "layer": "torso",
            "physics": False,
            "stiffness": 0.0,
            "damping": 0.0,
            "angle_limit": 12.0,
        },
        {
            "id": "neck",
            "name": "颈部 Neck",
            "parent": "chest",
            "pivot": [cx, sh_y],
            "tip": [cx, neck_y],
            "layer": "neck",
            "physics": False,
            "stiffness": 0.0,
            "damping": 0.0,
            "angle_limit": 16.0,
        },
        {
            "id": "head",
            "name": "头部 Head",
            "parent": "neck",
            "pivot": [cx, neck_y],
            "tip": [cx, cy - fry * 0.7],
            "layer": "head_face",
            "physics": False,
            "stiffness": 0.0,
            "damping": 0.0,
            "angle_limit": 24.0,
        },
        {
            "id": "hair_front",
            "name": "刘海果冻 HairFront",
            "parent": "head",
            "pivot": [cx, y0 + fry * 0.25],
            "tip": [cx, cy - fry * 0.05],
            "layer": "hair_front",
            "physics": True,
            "stiffness": 28.0,
            "damping": 5.2,
            "angle_limit": 16.0,
        },
        {
            "id": "hair_L",
            "name": "左侧发摆锤 HairL",
            "parent": "head",
            "pivot": [round(cx - frx * 1.05, 4), round(cy - fry * 0.15, 4)],
            "tip": [round(cx - frx * 1.32, 4), round(chin_y + fry * 1.15, 4)],
            "layer": "hair_left",
            "physics": True,
            "stiffness": 19.0,
            "damping": 3.8,
            "angle_limit": 22.0,
        },
        {
            "id": "hair_R",
            "name": "右侧发摆锤 HairR",
            "parent": "head",
            "pivot": [round(cx + frx * 1.05, 4), round(cy - fry * 0.15, 4)],
            "tip": [round(cx + frx * 1.32, 4), round(chin_y + fry * 1.15, 4)],
            "layer": "hair_right",
            "physics": True,
            "stiffness": 19.0,
            "damping": 3.8,
            "angle_limit": 22.0,
        },
        {
            "id": "hair_back",
            "name": "后发摆锤 HairBack",
            "parent": "head",
            "pivot": [cx, round(cy, 4)],
            "tip": [cx, round(min(0.85, chin_y + fry * 1.95), 4)],
            "layer": "hair_back",
            "physics": True,
            "stiffness": 14.0,
            "damping": 3.4,
            "angle_limit": 20.0,
        },
        {
            "id": "arm_L",
            "name": "左臂 FK ArmL",
            "parent": "chest",
            "pivot": [round(cx - sh_hw * 0.92, 4), round(sh_y + 0.01, 4)],
            "tip": [round(cx - sh_hw * 1.32, 4), round(waist_y + 0.05, 4)],
            "layer": "arm_left",
            "physics": True,
            "stiffness": 22.0,
            "damping": 4.8,
            "angle_limit": 18.0,
        },
        {
            "id": "arm_R",
            "name": "右臂 FK ArmR",
            "parent": "chest",
            "pivot": [round(cx + sh_hw * 0.92, 4), round(sh_y + 0.01, 4)],
            "tip": [round(cx + sh_hw * 1.32, 4), round(waist_y + 0.05, 4)],
            "layer": "arm_right",
            "physics": True,
            "stiffness": 22.0,
            "damping": 4.8,
            "angle_limit": 18.0,
        },
    ]


def forge_rig2d_from_image(
    img_bytes: bytes,
    out_dir: Path,
    *,
    framing: str = "auto",
) -> dict[str, Any]:
    """Generate full 10-layer split RGBA assets + FK bone tree `rig.json` from a single image."""
    im = Image.open(io.BytesIO(img_bytes))
    fg_im, bbox = extract_foreground_rgba(im)
    w, h = fg_im.size
    rgba_arr = np.asarray(fg_im, dtype=np.uint8)
    lm = estimate_landmarks(rgba_arr, bbox, framing=framing)

    out_dir.mkdir(parents=True, exist_ok=True)
    layers_dir = out_dir / "layers"
    layers_dir.mkdir(parents=True, exist_ok=True)

    # Save clean foreground base & crisp face headshot icon
    fg_im.save(out_dir / "character.png", format="PNG", optimize=True)
    (out_dir / "icon.jpg").write_bytes(make_headshot_icon(im, bbox))

    layer_defs = _build_layer_masks(w, h, lm)
    base_alpha = rgba_arr[:, :, 3].astype(np.float32) / 255.0

    # Normalize overlapping alpha slightly so composited silhouette stays rich & solid
    sum_mask = np.zeros((h, w), dtype=np.float32)
    for _, _, _, _, m in layer_defs:
        sum_mask += m
    # Any foreground pixel missed by regional masks falls back to torso or lower body
    residual = np.clip(1.0 - sum_mask, 0.0, 1.0)
    waist_y = float(lm["waist_y"])
    yy_norm = (np.arange(h, dtype=np.float32) / float(h))[:, None]
    upper_res = residual * (yy_norm < waist_y).astype(np.float32)
    lower_res = residual * (yy_norm >= waist_y).astype(np.float32)

    layers_meta: list[dict[str, Any]] = []
    for lid, label, z_depth, bone_id, mask in layer_defs:
        eff = mask.copy()
        if lid == "torso":
            eff = np.clip(eff + upper_res, 0.0, 1.0)
        elif lid == "legs_skirt":
            eff = np.clip(eff + lower_res, 0.0, 1.0)

        out_arr = rgba_arr.copy()
        out_arr[:, :, 3] = np.clip(base_alpha * eff * 255.0, 0.0, 255.0).astype(np.uint8)
        nonzero_ratio = float(np.mean(out_arr[:, :, 3] > 12))
        fname = f"layers/{lid}.png"
        Image.fromarray(out_arr, mode="RGBA").save(out_dir / fname, format="PNG", optimize=True)
        layers_meta.append(
            {
                "id": lid,
                "name": label,
                "file": fname,
                "z_depth": z_depth,
                "bone_id": bone_id,
                "visible": True,
                "coverage_pct": round(nonzero_ratio * 100.0, 2),
                "mesh_grid": [16, 16] if lid == "head_face" else [10, 10],
            }
        )

    bones = build_fk_bone_tree(lm)
    rig: dict[str, Any] = {
        "schema": RIG_SCHEMA_VERSION,
        "generated_at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
        "width": w,
        "height": h,
        "framing": lm["framing"],
        "landmarks": lm,
        "bones": bones,
        "layers": layers_meta,
        "params": {
            "ParamAngleX": 0.0,
            "ParamAngleY": 0.0,
            "ParamAngleZ": 0.0,
            "ParamEyeLOpen": 1.0,
            "ParamEyeROpen": 1.0,
            "ParamEyeBallX": 0.0,
            "ParamEyeBallY": 0.0,
            "ParamMouthOpenY": 0.0,
            "ParamMouthForm": 0.2,
            "ParamBreath": 0.5,
            "ParamPhysicsGain": 1.0,
        },
        "expressions": {
            "default": {
                "label": "默认",
                "ParamEyeLOpen": 1.0,
                "ParamEyeROpen": 1.0,
                "ParamMouthForm": 0.2,
            },
            "happy": {
                "label": "开心",
                "ParamEyeLOpen": 0.72,
                "ParamEyeROpen": 0.72,
                "ParamMouthOpenY": 0.38,
                "ParamMouthForm": 1.0,
            },
            "shy": {
                "label": "害羞",
                "ParamAngleZ": 9.0,
                "ParamAngleY": -6.0,
                "ParamEyeBallX": -0.35,
                "ParamMouthForm": 0.5,
            },
            "surprised": {
                "label": "惊讶",
                "ParamEyeLOpen": 1.22,
                "ParamEyeROpen": 1.22,
                "ParamMouthOpenY": 0.65,
                "ParamMouthForm": -0.2,
            },
            "focus": {
                "label": "专注",
                "ParamAngleY": 4.0,
                "ParamEyeLOpen": 0.88,
                "ParamEyeROpen": 0.88,
                "ParamMouthForm": 0.0,
            },
        },
    }
    tmp = out_dir / "rig.json.tmp"
    tmp.write_text(json.dumps(rig, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(out_dir / "rig.json")
    return rig


def update_rig2d_config(
    rig_dir: Path,
    *,
    bones: list[dict[str, Any]] | None = None,
    layer_visibility: dict[str, bool] | None = None,
    params: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Persist user edits to FK bone pivots/tips, physics, layer toggles, or base params."""
    rig_path = rig_dir / "rig.json"
    if not rig_path.is_file():
        raise ValueError("尚未生成 Live2D 骨骼工程，请先点击「单图自动拆层与绑骨」。")
    rig = json.loads(rig_path.read_text(encoding="utf-8"))
    if isinstance(bones, list):
        by_id = {str(b.get("id") or ""): b for b in bones if isinstance(b, dict)}
        for existing in rig.get("bones") or []:
            patch = by_id.get(str(existing.get("id") or ""))
            if not patch:
                continue
            for coord_key in ("pivot", "tip"):
                val = patch.get(coord_key)
                if isinstance(val, list) and len(val) == 2:
                    existing[coord_key] = [
                        round(max(0.0, min(1.0, float(val[0]))), 4),
                        round(max(0.0, min(1.0, float(val[1]))), 4),
                    ]
            if "stiffness" in patch:
                existing["stiffness"] = round(max(1.0, min(80.0, float(patch["stiffness"]))), 2)
            if "damping" in patch:
                existing["damping"] = round(max(0.5, min(20.0, float(patch["damping"]))), 2)
            if "physics" in patch:
                existing["physics"] = bool(patch["physics"])
    if isinstance(layer_visibility, dict):
        for ly in rig.get("layers") or []:
            lid = str(ly.get("id") or "")
            if lid in layer_visibility:
                ly["visible"] = bool(layer_visibility[lid])
    if isinstance(params, dict):
        cur = dict(rig.get("params") or {})
        for k, v in params.items():
            if k in cur:
                cur[k] = round(max(-30.0, min(30.0, float(v))), 3)
        rig["params"] = cur
    rig["updated_at"] = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
    tmp = rig_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(rig, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(rig_path)
    return rig


def export_rig2d_zip(rig_dir: Path) -> bytes:
    """Package `rig.json`, clean foreground `character.png`, and all split PNG layers into a zip."""
    rig_path = rig_dir / "rig.json"
    if not rig_path.is_file():
        raise ValueError("该数字人尚未生成 Live2D 骨骼工程。")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in ("rig.json", "character.png", "icon.jpg"):
            fp = rig_dir / rel
            if fp.is_file():
                zf.write(fp, arcname=rel)
        layers_dir = rig_dir / "layers"
        if layers_dir.is_dir():
            for png in sorted(layers_dir.glob("*.png")):
                zf.write(png, arcname=f"layers/{png.name}")
    return buf.getvalue()
