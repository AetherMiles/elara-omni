"""Single-Image Seamless LBS Rigging + True Multi-Layer Live2D Studio Engine.

Architecture inspired by `Misakago/langcore-live2d-studio`, `pengx17/live2d-forge`,
and `zeikar/iki`:
- **Mode A (`single_mesh`, default for 1 flat illustration)**:
  Extracts clean matted foreground `character.png` (up to 1024px tall) and builds an
  automatic 12-bone hierarchical FK skeleton (`rig.json`). The WebGL2 renderer deforms
  the single continuous image via smooth Linear Blend Skinning (LBS) + 2.5D head dome
  + eye/mouth FFD with ZERO ghost seams or sliced accessories!
- **Mode B (`multi_layer`, when importing real AI/Photoshop transparent PNG layers)**:
  Supports uploading individual transparent PNG layers per semantic slot OR importing a
  `.zip` layer pack (`01_hair_back.png` .. `13_hair_front.png`). Automatically aligns all
  layers and switches WebGL2 into true depth-sorted multi-layer Live2D (moving iris,
  blinking eyelid, lip-sync mouth, zero-neck-detachment, and coupled pendulum hair physics).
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

MAX_FORGE_HEIGHT = 1024
RIG_SCHEMA_VERSION = "elara-rig2d/2.0"

# Canonical Live2D multi-layer slots (back-to-front draw order)
LAYER_SLOTS: tuple[dict[str, Any], ...] = (
    {
        "id": "hair_back",
        "order": 1,
        "name": "后发与长发披肩",
        "filename": "01_hair_back.png",
        "z_depth": -0.36,
        "bone_id": "hair_back",
        "required": True,
        "tip": "人物背后的长发/双马尾，头部转动时做反向视差与摆锤物理",
        "aliases": ("hair_back", "back_hair", "backhair", "后发", "长发", "马尾"),
    },
    {
        "id": "body_clothes",
        "order": 2,
        "name": "身体与服装",
        "filename": "02_body_clothes.png",
        "z_depth": -0.04,
        "bone_id": "chest",
        "required": True,
        "tip": "躯干、上衣与下装/裙摆（不含头颈；有独立手臂层时可不含双臂）",
        "aliases": (
            "body_clothes",
            "body",
            "torso",
            "clothes",
            "skirt",
            "legs",
            "身体",
            "躯干",
            "服装",
            "裙摆",
        ),
    },
    {
        "id": "arm_left",
        "order": 3,
        "name": "左臂（含手持物）",
        "filename": "03_arm_left.png",
        "z_depth": 0.04,
        "bone_id": "arm_L",
        "required": False,
        "tip": "可选独立左臂/袖子，带肩部圆角延伸防转动漏缝",
        "aliases": ("arm_left", "arm_l", "left_arm", "左臂", "左手"),
    },
    {
        "id": "arm_right",
        "order": 4,
        "name": "右臂（含手持物）",
        "filename": "04_arm_right.png",
        "z_depth": 0.04,
        "bone_id": "arm_R",
        "required": False,
        "tip": "可选独立右臂/法杖/道具，带肩部圆角延伸防转动漏缝",
        "aliases": ("arm_right", "arm_r", "right_arm", "右臂", "右手"),
    },
    {
        "id": "neck",
        "order": 5,
        "name": "颈部防脱节层",
        "filename": "05_neck.png",
        "z_depth": 0.12,
        "bone_id": "neck",
        "required": True,
        "tip": "颈部与锁骨阴影，向上延伸进下巴内侧防止转头断颈",
        "aliases": ("neck", "颈部", "脖子"),
    },
    {
        "id": "head_face",
        "order": 6,
        "name": "脸部底图与双耳",
        "filename": "06_head_face.png",
        "z_depth": 0.22,
        "bone_id": "head",
        "required": True,
        "tip": "干净脸型、额头、双耳与腮红（如拆五官则不含眼珠和嘴）",
        "aliases": ("head_face", "face", "head", "脸", "头部", "面部"),
    },
    {
        "id": "eyes_sclera",
        "order": 7,
        "name": "眼白层",
        "filename": "07_eyes_sclera.png",
        "z_depth": 0.25,
        "bone_id": "head",
        "required": False,
        "tip": "左右眼白底色，供瞳孔在其上方自由跟随视线滑动",
        "aliases": ("eyes_sclera", "sclera", "eye_white", "眼白"),
    },
    {
        "id": "eyes_iris",
        "order": 8,
        "name": "瞳孔与高光",
        "filename": "08_eyes_iris.png",
        "z_depth": 0.27,
        "bone_id": "head",
        "required": False,
        "tip": "左右眼珠与眼神光，自动随鼠标/视线参数实时移动",
        "aliases": ("eyes_iris", "iris", "pupil", "eyes", "瞳孔", "眼珠", "眼睛"),
    },
    {
        "id": "eyes_lid",
        "order": 9,
        "name": "眼睑与睫毛",
        "filename": "09_eyes_lid.png",
        "z_depth": 0.29,
        "bone_id": "head",
        "required": False,
        "tip": "上下睫毛与双眼皮线，眨眼参数控制其平滑闭合",
        "aliases": ("eyes_lid", "eyelid", "lash", "lashes", "眼睑", "睫毛"),
    },
    {
        "id": "mouth",
        "order": 10,
        "name": "口腔与嘴唇",
        "filename": "10_mouth.png",
        "z_depth": 0.28,
        "bone_id": "head",
        "required": False,
        "tip": "嘴唇与口腔，直接受 60FPS 语音口型参数驱动张合",
        "aliases": ("mouth", "lips", "lip", "嘴", "口腔"),
    },
    {
        "id": "brows",
        "order": 11,
        "name": "眉毛",
        "filename": "11_brows.png",
        "z_depth": 0.31,
        "bone_id": "head",
        "required": False,
        "tip": "左右眉毛，随开心/惊讶/专注表情上下微动",
        "aliases": ("brows", "brow", "eyebrow", "eyebrows", "眉毛", "眉"),
    },
    {
        "id": "hair_side",
        "order": 12,
        "name": "两侧鬓发",
        "filename": "12_hair_side.png",
        "z_depth": 0.36,
        "bone_id": "hair_L",
        "required": True,
        "tip": "脸颊两侧垂发/鬓角，挂接耦合摆锤物理随转头自然飘动",
        "aliases": ("hair_side", "side_hair", "hair_left", "hair_right", "侧发", "鬓发"),
    },
    {
        "id": "hair_front",
        "order": 13,
        "name": "前发刘海与呆毛",
        "filename": "13_hair_front.png",
        "z_depth": 0.43,
        "bone_id": "hair_front",
        "required": True,
        "tip": "最顶层刘海与头饰/呆毛，带正向 2.5D 景深视差与果冻物理",
        "aliases": ("hair_front", "front_hair", "bangs", "ahoge", "刘海", "前发", "呆毛"),
    },
)

SLOT_BY_ID: dict[str, dict[str, Any]] = {s["id"]: s for s in LAYER_SLOTS}


def match_slot_from_filename(filename: str) -> str:
    """Match an uploaded PNG filename (English or Chinese) to a canonical Live2D layer slot."""
    stem = Path(filename).stem.lower().replace("-", "_").replace(" ", "_")
    # Strip leading numeric prefix like 01_ or 13_
    parts = stem.split("_", 1)
    cleaned = parts[1] if (len(parts) == 2 and parts[0].isdigit()) else stem
    for slot in LAYER_SLOTS:
        if cleaned == slot["id"] or stem == slot["id"]:
            return str(slot["id"])
    for slot in LAYER_SLOTS:
        for alias in slot["aliases"]:
            if alias in cleaned or alias in stem:
                return str(slot["id"])
    return ""


def extract_foreground_rgba(im: Image.Image) -> tuple[Image.Image, dict[str, float]]:
    """Extract clean foreground RGBA & normalized bbox (handles pure white & subtle grey frames)."""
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
        sw = min(256, w)
        sh = max(64, int(round(h * (sw / float(w)))))
        small_rgb = np.asarray(
            rgba.convert("RGB").resize((sw, sh), Image.Resampling.BILINEAR), dtype=np.float32
        )
        margin = max(2, sw // 28)
        left_strip = np.median(small_rgb[:, :margin, :], axis=1)
        right_strip = np.median(small_rgb[:, sw - margin :, :], axis=1)
        row_bg = 0.5 * (left_strip + right_strip)
        corner_bg = np.median(
            np.stack(
                [
                    small_rgb[0, 0],
                    small_rgb[0, -1],
                    small_rgb[-1, 0],
                    small_rgb[-1, -1],
                ],
                axis=0,
            ),
            axis=0,
        )

        diff_row = np.linalg.norm(small_rgb - row_bg[:, None, :], axis=2)
        diff_corner = np.linalg.norm(small_rgb - corner_bg[None, None, :], axis=2)
        diff = np.minimum(diff_row, diff_corner)
        # Also detect near-neutral light grey letterbox/frame bars touching border
        sat = small_rgb.max(axis=2) - small_rgb.min(axis=2)
        lum = small_rgb.mean(axis=2)
        border_vals = np.concatenate([diff[0, :], diff[-1, :], diff[:, 0], diff[:, -1]])
        tol = float(np.clip(np.percentile(border_vals, 85) * 1.45 + 16.0, 22.0, 50.0))
        neutral_light = (sat < 14.0) & (lum > 218.0)
        bg_cand = (diff <= tol) | (neutral_light & (diff <= tol * 1.65))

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
                    if bg_cand[ny, nx] or float(np.linalg.norm(small_rgb[ny, nx] - ref_col)) < 10.5:
                        if float(diff[ny, nx]) < tol * 1.7:
                            visited[ny, nx] = True
                            q.append((ny, nx))

        fg_ratio = 1.0 - float(np.mean(visited))
        if 0.08 <= fg_ratio <= 0.96:
            fg_small = ((~visited).astype(np.uint8)) * 255
            fg_img = Image.fromarray(fg_small, mode="L").filter(
                ImageFilter.GaussianBlur(radius=1.0)
            )
            fg_full = np.asarray(
                fg_img.resize((w, h), Image.Resampling.BICUBIC), dtype=np.float32
            )
            new_alpha = np.clip((fg_full - 46.0) * (255.0 / 182.0), 0.0, 255.0).astype(np.uint8)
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
    """Generate a crisp 384x384 tight head-only square JPEG (never full-body/waist) for UI icons."""
    rgb = im.convert("RGB")
    w, h = rgb.size
    # If already a near-square portrait/chibi icon, preserve centered square framing cleanly
    if 0.85 <= (w / max(1.0, float(h))) <= 1.18:
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        crop = rgb.crop((left, top, left + side, top + side)).resize(
            (384, 384), Image.Resampling.LANCZOS
        )
        buf = io.BytesIO()
        crop.save(buf, format="JPEG", quality=92, optimize=True)
        return buf.getvalue()

    fg_im, fg_bbox = extract_foreground_rgba(im)
    if bbox is None:
        bbox = fg_bbox
    bx0, by0, bx1, by1 = bbox["x0"], bbox["y0"], bbox["x1"], bbox["y1"]
    bh = max(0.25, by1 - by0)
    bw = max(0.20, bx1 - bx0)

    # Locate true head horizontal center from ONLY the top 20% foreground band
    # (prevents wide flowing hair or a held staff from shifting crop off the face!)
    fg_arr = np.asarray(fg_im, dtype=np.uint8)
    fh, fw = fg_arr.shape[:2]
    hy0 = max(0, int(by0 * fh))
    hy1 = min(fh, max(hy0 + 6, int((by0 + bh * 0.20) * fh)))
    _, hxs = np.where(fg_arr[hy0:hy1, :, 3] > 40)
    if len(hxs) >= 16:
        head_cx_norm = float(np.median(hxs)) / float(fw)
    else:
        head_cx_norm = (bx0 + bx1) * 0.5
    cx = int(round(head_cx_norm * w))

    # Full-body vertical illustrations (h/w >= 1.15 or tall bbox) get a tight head-only crop!
    is_full = (h / max(1.0, float(w)) >= 1.15) or ((bh * h) / max(1.0, bw * w) > 1.25)
    frac = 0.20 if is_full else 0.42
    side = int(round(min(w * 0.68, max(w * 0.24, (bh * h) * frac))))
    top = max(0, int(round(by0 * h - side * 0.06)))
    left = max(0, min(w - side, cx - side // 2))
    bottom = min(h, top + side)
    if bottom - top < side:
        top = max(0, bottom - side)
    crop = rgb.crop((left, top, min(w, left + side), bottom)).resize(
        (384, 384), Image.Resampling.LANCZOS
    )
    buf = io.BytesIO()
    crop.save(buf, format="JPEG", quality=92, optimize=True)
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
    mode = framing if framing in ("full", "upper") else ("full" if aspect >= 1.32 else "upper")

    if mode == "full":
        head_h = bh * 0.165
        chin_y = y0 + head_h
        face_cy = y0 + head_h * 0.54
        eye_y = y0 + head_h * 0.52
        mouth_y = y0 + head_h * 0.77
        neck_y = chin_y + bh * 0.018
        shoulder_y = y0 + bh * 0.22
        chest_y = y0 + bh * 0.31
        waist_y = y0 + bh * 0.45
        hip_y = y0 + bh * 0.54
        skirt_tip_y = y0 + bh * 0.72
        root_y = min(0.98, y0 + bh * 0.96)
    else:
        head_h = bh * 0.35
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

    hy0 = max(0, int(y0 * h))
    hy1 = min(h, max(hy0 + 4, int(chin_y * h)))
    _, hxs = np.where(fg[hy0:hy1, :])
    if len(hxs) > 20:
        face_cx = float(np.median(hxs)) / float(w)
        head_w = max(0.09, min(0.28, float(np.percentile(hxs, 88) - np.percentile(hxs, 12)) / w))
    else:
        face_cx = 0.5 * (x0 + x1)
        head_w = min(0.24, bw * 0.38)

    sy0 = max(0, int((shoulder_y - 0.02) * h))
    sy1 = min(h, max(sy0 + 4, int((shoulder_y + 0.04) * h)))
    _, sxs = np.where(fg[sy0:sy1, :])
    if len(sxs) > 20:
        sh_left = float(np.percentile(sxs, 16)) / float(w)
        sh_right = float(np.percentile(sxs, 84)) / float(w)
        shoulder_half = max(head_w * 0.52, min(0.26, 0.5 * (sh_right - sh_left) * 0.68))
    else:
        shoulder_half = min(0.22, bw * 0.30)

    face_rx = max(0.050, min(0.16, head_w * 0.40))
    face_ry = max(0.042, head_h * 0.46)
    eye_dx = face_rx * 0.42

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
            "angle_limit": 6.0,
            "influence": 0.22,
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
            "angle_limit": 8.0,
            "influence": 0.18,
        },
        {
            "id": "skirt_center",
            "name": "裙摆物理 Skirt",
            "parent": "pelvis",
            "pivot": [cx, waist_y],
            "tip": [cx, skirt_y],
            "layer": "body_clothes",
            "physics": True,
            "stiffness": 18.0,
            "damping": 4.4,
            "angle_limit": 10.0,
            "influence": 0.24,
        },
        {
            "id": "chest",
            "name": "胸腔呼吸 Chest",
            "parent": "pelvis",
            "pivot": [cx, chest_y],
            "tip": [cx, sh_y],
            "layer": "body_clothes",
            "physics": False,
            "stiffness": 0.0,
            "damping": 0.0,
            "angle_limit": 10.0,
            "influence": 0.18,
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
            "angle_limit": 14.0,
            "influence": 0.09,
        },
        {
            "id": "head",
            "name": "头部 Head",
            "parent": "neck",
            "pivot": [cx, neck_y],
            "tip": [cx, round(cy - fry * 0.72, 4)],
            "layer": "head_face",
            "physics": False,
            "stiffness": 0.0,
            "damping": 0.0,
            "angle_limit": 22.0,
            "influence": 0.16,
        },
        {
            "id": "hair_front",
            "name": "刘海果冻 HairFront",
            "parent": "head",
            "pivot": [cx, round(y0 + fry * 0.24, 4)],
            "tip": [cx, round(cy - fry * 0.05, 4)],
            "layer": "hair_front",
            "physics": True,
            "stiffness": 28.0,
            "damping": 5.4,
            "angle_limit": 14.0,
            "influence": 0.11,
        },
        {
            "id": "hair_L",
            "name": "左侧发摆锤 HairL",
            "parent": "head",
            "pivot": [round(cx - frx * 1.05, 4), round(cy - fry * 0.12, 4)],
            "tip": [round(cx - frx * 1.32, 4), round(chin_y + fry * 1.25, 4)],
            "layer": "hair_side",
            "physics": True,
            "stiffness": 18.0,
            "damping": 3.8,
            "angle_limit": 18.0,
            "influence": 0.13,
        },
        {
            "id": "hair_R",
            "name": "右侧发摆锤 HairR",
            "parent": "head",
            "pivot": [round(cx + frx * 1.05, 4), round(cy - fry * 0.12, 4)],
            "tip": [round(cx + frx * 1.32, 4), round(chin_y + fry * 1.25, 4)],
            "layer": "hair_side",
            "physics": True,
            "stiffness": 18.0,
            "damping": 3.8,
            "angle_limit": 18.0,
            "influence": 0.13,
        },
        {
            "id": "hair_back",
            "name": "后发摆锤 HairBack",
            "parent": "head",
            "pivot": [cx, round(cy, 4)],
            "tip": [cx, round(min(0.84, chin_y + fry * 1.9), 4)],
            "layer": "hair_back",
            "physics": True,
            "stiffness": 14.0,
            "damping": 3.5,
            "angle_limit": 16.0,
            "influence": 0.16,
        },
        {
            "id": "arm_L",
            "name": "左臂 FK ArmL",
            "parent": "chest",
            "pivot": [round(cx - sh_hw * 0.90, 4), round(sh_y + 0.01, 4)],
            "tip": [round(cx - sh_hw * 1.28, 4), round(waist_y + 0.06, 4)],
            "layer": "arm_left",
            "physics": True,
            "stiffness": 22.0,
            "damping": 5.0,
            "angle_limit": 14.0,
            "influence": 0.14,
        },
        {
            "id": "arm_R",
            "name": "右臂 FK ArmR",
            "parent": "chest",
            "pivot": [round(cx + sh_hw * 0.90, 4), round(sh_y + 0.01, 4)],
            "tip": [round(cx + sh_hw * 1.28, 4), round(waist_y + 0.06, 4)],
            "layer": "arm_right",
            "physics": True,
            "stiffness": 22.0,
            "damping": 5.0,
            "angle_limit": 14.0,
            "influence": 0.14,
        },
    ]


def _default_layer_entries() -> list[dict[str, Any]]:
    return [
        {
            "id": s["id"],
            "order": s["order"],
            "name": s["name"],
            "filename": s["filename"],
            "file": "",
            "z_depth": s["z_depth"],
            "bone_id": s["bone_id"],
            "required": s["required"],
            "tip": s["tip"],
            "uploaded": False,
            "visible": True,
            "mesh_grid": [16, 16] if s["id"] == "head_face" else [12, 12],
        }
        for s in LAYER_SLOTS
    ]


def _default_params_and_expressions() -> tuple[dict[str, float], dict[str, dict[str, Any]]]:
    params = {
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
    }
    expressions = {
        "default": {
            "label": "默认",
            "ParamEyeLOpen": 1.0,
            "ParamEyeROpen": 1.0,
            "ParamMouthOpenY": 0.0,
            "ParamMouthForm": 0.2,
        },
        "happy": {
            "label": "开心",
            "ParamEyeLOpen": 0.74,
            "ParamEyeROpen": 0.74,
            "ParamMouthOpenY": 0.36,
            "ParamMouthForm": 1.0,
        },
        "shy": {
            "label": "害羞",
            "ParamAngleZ": 8.0,
            "ParamAngleY": -5.0,
            "ParamEyeBallX": -0.35,
            "ParamMouthForm": 0.55,
        },
        "surprised": {
            "label": "惊讶",
            "ParamEyeLOpen": 1.22,
            "ParamEyeROpen": 1.22,
            "ParamMouthOpenY": 0.62,
            "ParamMouthForm": -0.15,
        },
        "focus": {
            "label": "专注",
            "ParamAngleY": 4.0,
            "ParamEyeLOpen": 0.88,
            "ParamEyeROpen": 0.88,
            "ParamMouthForm": 0.0,
        },
    }
    return params, expressions


def _write_rig_json(out_dir: Path, rig: dict[str, Any]) -> None:
    tmp = out_dir / "rig.json.tmp"
    tmp.write_text(json.dumps(rig, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(out_dir / "rig.json")


def forge_rig2d_from_image(
    img_bytes: bytes,
    out_dir: Path,
    *,
    framing: str = "auto",
) -> dict[str, Any]:
    """Create a seamless single-mesh LBS FK rig from 1 portrait (zero ghosting/seams!)."""
    im = Image.open(io.BytesIO(img_bytes))
    fg_im, bbox = extract_foreground_rgba(im)
    w, h = fg_im.size
    rgba_arr = np.asarray(fg_im, dtype=np.uint8)
    lm = estimate_landmarks(rgba_arr, bbox, framing=framing)

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "layers").mkdir(parents=True, exist_ok=True)

    fg_im.save(out_dir / "character.png", format="PNG", optimize=True)
    (out_dir / "icon.jpg").write_bytes(make_headshot_icon(im, bbox))

    # Only preserve genuinely user-uploaded v2.0 PNGs (never stale v1.0 heuristic ovals)
    prev_uploaded_ids: set[str] = set()
    old_rig_path = out_dir / "rig.json"
    if old_rig_path.is_file():
        try:
            old_rig = json.loads(old_rig_path.read_text(encoding="utf-8"))
            if old_rig.get("schema") == RIG_SCHEMA_VERSION:
                for oly in old_rig.get("layers") or []:
                    if oly.get("uploaded") and oly.get("id"):
                        prev_uploaded_ids.add(str(oly["id"]))
        except (OSError, ValueError):
            pass

    layers_dir = out_dir / "layers"
    if layers_dir.is_dir():
        for png in layers_dir.glob("*.png"):
            if png.stem not in prev_uploaded_ids:
                try:
                    png.unlink()
                except OSError:
                    pass

    layers_meta = _default_layer_entries()
    uploaded_count = 0
    for ly in layers_meta:
        lid = str(ly["id"])
        cand = layers_dir / f"{lid}.png"
        if lid in prev_uploaded_ids and cand.is_file():
            ly["file"] = f"layers/{lid}.png"
            ly["uploaded"] = True
            uploaded_count += 1

    params, expressions = _default_params_and_expressions()
    rig: dict[str, Any] = {
        "schema": RIG_SCHEMA_VERSION,
        "render_mode": "multi_layer" if uploaded_count >= 2 else "single_mesh",
        "generated_at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
        "width": w,
        "height": h,
        "base_image": "character.png",
        "framing": lm["framing"],
        "landmarks": lm,
        "bones": build_fk_bone_tree(lm),
        "layers": layers_meta,
        "uploaded_layers_count": uploaded_count,
        "params": params,
        "expressions": expressions,
    }
    _write_rig_json(out_dir, rig)
    return rig


def _normalize_layer_png(raw_bytes: bytes, target_size: tuple[int, int]) -> Image.Image:
    im = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
    if im.size != target_size:
        im = im.resize(target_size, Image.Resampling.LANCZOS)
    return im


def _recomposite_character_from_layers(rig_dir: Path, rig: dict[str, Any]) -> None:
    w, h = int(rig["width"]), int(rig["height"])
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for ly in rig.get("layers") or []:
        if ly.get("uploaded") and ly.get("file"):
            fp = rig_dir / str(ly["file"])
            if fp.is_file():
                with Image.open(fp) as lim:
                    canvas.alpha_composite(lim.convert("RGBA"))
    canvas.save(rig_dir / "character.png", format="PNG", optimize=True)
    # Also refresh icon if foreground exists
    arr = np.asarray(canvas, dtype=np.uint8)
    ys, xs = np.where(arr[:, :, 3] > 32)
    if len(xs) >= 64:
        bbox = {
            "x0": float(xs.min()) / float(w),
            "y0": float(ys.min()) / float(h),
            "x1": float(xs.max()) / float(w),
            "y1": float(ys.max()) / float(h),
            "w": float(w),
            "h": float(h),
        }
        (rig_dir / "icon.jpg").write_bytes(make_headshot_icon(canvas, bbox))


def replace_rig2d_layer(
    rig_dir: Path, slot_id: str, png_bytes: bytes
) -> dict[str, Any]:
    """Upload/replace a single transparent PNG into a semantic Live2D layer slot."""
    if slot_id not in SLOT_BY_ID:
        raise ValueError(f"不支持的图层槽位：{slot_id}")
    rig_path = rig_dir / "rig.json"
    if not rig_path.is_file():
        # Initialize rig directly from the uploaded layer size
        im0 = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
        forge_rig2d_from_image(png_bytes, rig_dir)
        del im0
    rig = json.loads(rig_path.read_text(encoding="utf-8"))
    target_size = (int(rig["width"]), int(rig["height"]))
    layers_dir = rig_dir / "layers"
    layers_dir.mkdir(parents=True, exist_ok=True)

    norm_im = _normalize_layer_png(png_bytes, target_size)
    rel = f"layers/{slot_id}.png"
    norm_im.save(rig_dir / rel, format="PNG", optimize=True)

    uploaded_count = 0
    for ly in rig.get("layers") or []:
        if ly["id"] == slot_id:
            ly["file"] = rel
            ly["uploaded"] = True
            ly["visible"] = True
        if ly.get("uploaded"):
            uploaded_count += 1

    rig["uploaded_layers_count"] = uploaded_count
    rig["render_mode"] = "multi_layer" if uploaded_count >= 2 else "single_mesh"
    rig["updated_at"] = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
    if uploaded_count >= 2:
        _recomposite_character_from_layers(rig_dir, rig)
    _write_rig_json(rig_dir, rig)
    return rig


def import_multilayer_zip(rig_dir: Path, zip_bytes: bytes) -> dict[str, Any]:
    """Import a ZIP of named transparent PNG layers into true multi-layer Live2D mode."""
    if len(zip_bytes) > 64 * 1024 * 1024:
        raise ValueError("多图层压缩包不能超过 64 MB。")
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise ValueError("请上传包含透明 PNG 图层的 .zip 压缩包。") from exc

    matched_files: dict[str, bytes] = {}
    with zf:
        for info in zf.infolist()[:120]:
            if info.is_dir():
                continue
            rel = info.filename.replace("\\", "/")
            if rel.startswith("__MACOSX/") or not rel.lower().endswith(".png"):
                continue
            slot_id = match_slot_from_filename(rel)
            if slot_id and slot_id not in matched_files:
                matched_files[slot_id] = zf.read(info)

    if not matched_files:
        expected = ", ".join(s["filename"] for s in LAYER_SLOTS[:6])
        raise ValueError(f"压缩包中未匹配到标准图层命名（示例：{expected}）。")

    # Determine unified canvas size from first uploaded layer (capped at MAX_FORGE_HEIGHT)
    first_bytes = next(iter(matched_files.values()))
    im0 = Image.open(io.BytesIO(first_bytes)).convert("RGBA")
    w, h = im0.size
    if h > MAX_FORGE_HEIGHT:
        sc = MAX_FORGE_HEIGHT / float(h)
        w = max(64, int(round(w * sc)))
        h = MAX_FORGE_HEIGHT

    rig_dir.mkdir(parents=True, exist_ok=True)
    layers_dir = rig_dir / "layers"
    layers_dir.mkdir(parents=True, exist_ok=True)

    # Composite all matched layers to compute true anatomy landmarks & FK bones
    comp = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    layers_meta = _default_layer_entries()
    for ly in layers_meta:
        lid = str(ly["id"])
        if lid in matched_files:
            norm = _normalize_layer_png(matched_files[lid], (w, h))
            rel = f"layers/{lid}.png"
            norm.save(rig_dir / rel, format="PNG", optimize=True)
            comp.alpha_composite(norm)
            ly["file"] = rel
            ly["uploaded"] = True
            ly["visible"] = True

    comp.save(rig_dir / "character.png", format="PNG", optimize=True)
    rgba_arr = np.asarray(comp, dtype=np.uint8)
    ys, xs = np.where(rgba_arr[:, :, 3] > 32)
    if len(xs) >= 64:
        bbox = {
            "x0": round(float(xs.min()) / float(w), 4),
            "y0": round(float(ys.min()) / float(h), 4),
            "x1": round(float(xs.max()) / float(w), 4),
            "y1": round(float(ys.max()) / float(h), 4),
            "w": float(w),
            "h": float(h),
        }
    else:
        bbox = {"x0": 0.15, "y0": 0.05, "x1": 0.85, "y1": 0.95, "w": float(w), "h": float(h)}

    (rig_dir / "icon.jpg").write_bytes(make_headshot_icon(comp, bbox))
    lm = estimate_landmarks(rgba_arr, bbox, framing="auto")
    params, expressions = _default_params_and_expressions()
    rig: dict[str, Any] = {
        "schema": RIG_SCHEMA_VERSION,
        "render_mode": "multi_layer",
        "generated_at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
        "width": w,
        "height": h,
        "base_image": "character.png",
        "framing": lm["framing"],
        "landmarks": lm,
        "bones": build_fk_bone_tree(lm),
        "layers": layers_meta,
        "uploaded_layers_count": len(matched_files),
        "matched_slots": sorted(matched_files.keys()),
        "params": params,
        "expressions": expressions,
    }
    _write_rig_json(rig_dir, rig)
    return rig


def update_rig2d_config(
    rig_dir: Path,
    *,
    bones: list[dict[str, Any]] | None = None,
    layer_visibility: dict[str, bool] | None = None,
    params: dict[str, float] | None = None,
    render_mode: str | None = None,
) -> dict[str, Any]:
    """Persist user edits to FK bone pivots/tips, physics, layer toggles, or base params."""
    rig_path = rig_dir / "rig.json"
    if not rig_path.is_file():
        raise ValueError("尚未生成 Live2D 骨骼工程，请先进入工坊初始化。")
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
    if render_mode in ("single_mesh", "multi_layer"):
        rig["render_mode"] = render_mode
    rig["updated_at"] = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
    _write_rig_json(rig_dir, rig)
    return rig


def export_rig2d_zip(rig_dir: Path) -> bytes:
    """Package `rig.json`, clean foreground `character.png`, and uploaded PNG layers into a zip."""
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
