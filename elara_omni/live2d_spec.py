"""Standardized 13-Layer Live2D Asset Contract (`elara-l2d-pack/1.0`), QA Validator,
Zero-Dependency PSD Layer Extractor, Alpha Halo Decontamination & Workstation Pipeline Inspector.

Designed to unify:
1. Manual / Photoshop / External AI layered PNG `.zip` & `.psd` imports;
2. Local RTX workstation self-production via ComfyUI (`Anima v1.1` ->
   `shitagaki-lab/see-through` (`ComfyUI-See-through`) or `Qwen-Image-Layered FP8`);
3. Direct zero-SDK WebGL2 v3 rigging (metric-space FK, hardware stencil clipping masks,
   4x4 Cubic Bezier FFD, and 2-stage coupled S-curve pendulum physics).
"""

from __future__ import annotations

import datetime
import io
import json
import struct
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

SPEC_SCHEMA_VERSION = "elara-l2d-pack/1.0"
RECOMMENDED_CANVAS = (1024, 1365)  # 3:4 vertical portrait

# Canonical 13-Layer Live2D Specification (exact back-to-front draw order).
# Every alias list covers: canonical 01..13 names, Chinese names,
# `shitagaki-lab/see-through` 19-24 layer names, and Japanese Cubism PSD names.
CANONICAL_LAYER_SPEC: tuple[dict[str, Any], ...] = (
    {
        "id": "hair_back",
        "order": 1,
        "filename": "01_hair_back.png",
        "name": "后发与披肩长发",
        "required": True,
        "z_depth": -0.38,
        "bone_id": "hair_back",
        "clip_mask": "",
        "physics_chain": "hair_back",
        "mesh_grid": [14, 18],
        "tip": "人物背后的披肩长发/马尾（完整补全被脖子遮挡的轮廓，驱动反向视差与双节摆锤）",
        "aliases": (
            "01_hair_back",
            "hair_back",
            "back_hair",
            "back hair",
            "backhair",
            "rear_hair",
            "long_hair",
            "twintail",
            "ponytail",
            "tail",
            "wings",
            "wing",
            "后发",
            "長髪",
            "长发",
            "马尾",
            "後ろ髪",
            "うしろがみ",
        ),
    },
    {
        "id": "body_clothes",
        "order": 2,
        "filename": "02_body_clothes.png",
        "name": "身体与服装裙摆",
        "required": True,
        "z_depth": -0.05,
        "bone_id": "chest",
        "clip_mask": "",
        "physics_chain": "skirt",
        "mesh_grid": [16, 20],
        "tip": "躯干、衣服与裙摆下装（不含头颈；若有独立手臂层则不含双臂）",
        "aliases": (
            "02_body_clothes",
            "body_clothes",
            "body",
            "torso",
            "clothes",
            "clothing",
            "outfit",
            "dress",
            "coat",
            "jacket",
            "shirt",
            "skirt",
            "legs",
            "lower_body",
            "upper_body",
            "topwear",
            "bottomwear",
            "legwear",
            "footwear",
            "neckwear",
            "shoe",
            "shoes",
            "身体",
            "躯干",
            "服装",
            "衣服",
            "裙摆",
            "体",
            "服",
            "胴体",
        ),
    },
    {
        "id": "arm_left",
        "order": 3,
        "filename": "03_arm_left.png",
        "name": "左臂（含袖子/道具）",
        "required": False,
        "z_depth": 0.04,
        "bone_id": "arm_L",
        "clip_mask": "",
        "physics_chain": "arm_L",
        "mesh_grid": [10, 14],
        "tip": "画布左侧手臂与衣袖，肩关节处画圆角延伸防摆动漏缝",
        "aliases": (
            "03_arm_left",
            "arm_left",
            "arm_l",
            "left_arm",
            "l_arm",
            "hand_left",
            "left_hand",
            "handwear-l",
            "glove-l",
            "左臂",
            "左手",
            "左腕",
        ),
    },
    {
        "id": "arm_right",
        "order": 4,
        "filename": "04_arm_right.png",
        "name": "右臂（含法杖/手持物）",
        "required": False,
        "z_depth": 0.05,
        "bone_id": "arm_R",
        "clip_mask": "",
        "physics_chain": "arm_R",
        "mesh_grid": [10, 14],
        "tip": "画布右侧手臂与法杖/道具，肩关节处画圆角延伸防摆动漏缝",
        "aliases": (
            "04_arm_right",
            "arm_right",
            "arm_r",
            "right_arm",
            "r_arm",
            "hand_right",
            "right_hand",
            "handwear-r",
            "handwear",
            "glove-r",
            "glove",
            "objects",
            "object",
            "staff",
            "weapon",
            "右臂",
            "右手",
            "法杖",
            "右腕",
        ),
    },
    {
        "id": "neck",
        "order": 5,
        "filename": "05_neck.png",
        "name": "颈部防脱节层",
        "required": True,
        "z_depth": 0.12,
        "bone_id": "neck",
        "clip_mask": "",
        "physics_chain": "",
        "mesh_grid": [8, 8],
        "tip": "颈部与锁骨阴影，必须向上延伸进下巴内侧防转头断颈",
        "aliases": ("05_neck", "neck", "collar_shadow", "颈部", "脖子", "首"),
    },
    {
        "id": "head_face",
        "order": 6,
        "filename": "06_head_face.png",
        "name": "脸部底图与双耳",
        "required": True,
        "z_depth": 0.22,
        "bone_id": "head",
        "clip_mask": "",
        "physics_chain": "",
        "mesh_grid": [18, 18],
        "tip": "干净脸型、额头、双耳与腮红（拆五官时不含眼珠和嘴，眼窝可留干净底色）",
        "aliases": (
            "06_head_face",
            "head_face",
            "face",
            "head",
            "skin_face",
            "ears",
            "ear",
            "ears-l",
            "ears-r",
            "nose",
            "cheek",
            "blush",
            "脸部",
            "脸",
            "头部",
            "面部",
            "顔",
            "輪郭",
        ),
    },
    {
        "id": "eyes_sclera",
        "order": 7,
        "filename": "07_eyes_sclera.png",
        "name": "眼白层（硬件遮罩底）",
        "required": False,
        "z_depth": 0.25,
        "bone_id": "head",
        "clip_mask": "",
        "physics_chain": "",
        "mesh_grid": [12, 10],
        "tip": "左右眼白底图；WebGL2 自动启用硬件模板遮罩，确保瞳孔大幅滑动绝不出框",
        "aliases": (
            "07_eyes_sclera",
            "eyes_sclera",
            "sclera",
            "eye_white",
            "eyewhite",
            "eyewhite-l",
            "eyewhite-r",
            "white_eye",
            "sclera_l",
            "sclera_r",
            "眼白",
            "白目",
        ),
    },
    {
        "id": "eyes_iris",
        "order": 8,
        "filename": "08_eyes_iris.png",
        "name": "瞳孔与高光（遮罩裁剪）",
        "required": False,
        "z_depth": 0.27,
        "bone_id": "head",
        "clip_mask": "eyes_sclera",
        "physics_chain": "",
        "mesh_grid": [12, 10],
        "tip": "左右眼珠与眼神光；自动绑定 07 眼白硬件遮罩，实现大幅灵活视线追踪",
        "aliases": (
            "08_eyes_iris",
            "eyes_iris",
            "irides",
            "irides-l",
            "irides-r",
            "iris",
            "pupil",
            "eye_iris",
            "eye_ball",
            "eyeball",
            "iris_l",
            "iris_r",
            "eye_highlight",
            "eyes",
            "瞳孔",
            "眼珠",
            "眼睛",
            "黒目",
            "瞳",
            "ハイライト",
        ),
    },
    {
        "id": "eyes_lid",
        "order": 9,
        "filename": "09_eyes_lid.png",
        "name": "眼睑与睫毛",
        "required": False,
        "z_depth": 0.29,
        "bone_id": "head",
        "clip_mask": "",
        "physics_chain": "",
        "mesh_grid": [14, 10],
        "tip": "上下眼睑、眼线与睫毛，驱动自然闭眼、Wink 与开心笑眼弯曲",
        "aliases": (
            "09_eyes_lid",
            "eyes_lid",
            "eyelid",
            "eyelash",
            "lashes",
            "lash",
            "lid",
            "upper_lid",
            "lower_lid",
            "眼睑",
            "睫毛",
            "眼皮",
            "まつげ",
            "まぶた",
            "二重",
        ),
    },
    {
        "id": "mouth",
        "order": 10,
        "filename": "10_mouth.png",
        "name": "嘴巴与口型层",
        "required": True,
        "z_depth": 0.28,
        "bone_id": "head",
        "clip_mask": "",
        "physics_chain": "",
        "mesh_grid": [12, 10],
        "tip": "独立嘴巴（推荐微微笑/微张），驱动 60fps 语音对口型与 A/I/U/E/O 元音变形",
        "aliases": ("10_mouth", "mouth", "lips", "lip", "oral", "嘴巴", "嘴", "口型", "口"),
    },
    {
        "id": "brows",
        "order": 11,
        "filename": "11_brows.png",
        "name": "眉毛层",
        "required": False,
        "z_depth": 0.31,
        "bone_id": "head",
        "clip_mask": "",
        "physics_chain": "",
        "mesh_grid": [12, 8],
        "tip": "左右眉毛，随表情、惊讶、专注与眼神自动上下微调",
        "aliases": (
            "11_brows",
            "brows",
            "brow",
            "eyebrow",
            "eyebrows",
            "brow_l",
            "brow_r",
            "眉毛",
            "眉",
            "まゆ",
        ),
    },
    {
        "id": "hair_side",
        "order": 12,
        "filename": "12_hair_side.png",
        "name": "两侧鬓发与发饰",
        "required": False,
        "z_depth": 0.35,
        "bone_id": "hair_L",
        "clip_mask": "",
        "physics_chain": "hair_side",
        "mesh_grid": [14, 16],
        "tip": "脸颊两侧垂发、辫子与头饰，转头时产生前后立体视差与双节飘动",
        "aliases": (
            "12_hair_side",
            "hair_side",
            "side_hair",
            "sidehair",
            "hair_l",
            "hair_r",
            "hair_left",
            "hair_right",
            "hair_ornament",
            "headwear",
            "earwear",
            "eyewear",
            "glasses",
            "accessory",
            "ribbon",
            "earring",
            "侧发",
            "鬓发",
            "发饰",
            "横髪",
            "もみあげ",
        ),
    },
    {
        "id": "hair_front",
        "order": 13,
        "filename": "13_hair_front.png",
        "name": "额前刘海与呆毛",
        "required": True,
        "z_depth": 0.44,
        "bone_id": "head",
        "clip_mask": "",
        "physics_chain": "hair_front",
        "mesh_grid": [16, 12],
        "tip": "最顶层额前刘海与呆毛，转头时相对脸部产生真实前移视差与微风轻晃",
        "aliases": (
            "13_hair_front",
            "hair_front",
            "front_hair",
            "front hair",
            "fronthair",
            "bangs",
            "bang",
            "ahoge",
            "forehead_hair",
            "刘海",
            "前发",
            "呆毛",
            "前髪",
            "まえがみ",
            "アホ毛",
        ),
    },
)

SPEC_BY_ID: dict[str, dict[str, Any]] = {s["id"]: s for s in CANONICAL_LAYER_SPEC}
REQUIRED_SLOT_IDS: tuple[str, ...] = tuple(s["id"] for s in CANONICAL_LAYER_SPEC if s["required"])


def match_canonical_slot(name: str) -> str:
    """Match any filename/layer name (01..13, CN, JP, See-Through, Cubism) to a canonical slot."""
    raw = Path(name.replace("\\", "/")).stem.strip().lower()
    if not raw:
        return ""
    # Check exact numeric prefix 01_..13_ first
    for s in CANONICAL_LAYER_SPEC:
        pref = f"{int(s['order']):02d}_"
        if raw.startswith(pref):
            return str(s["id"])
    # Strip leading digits/separators for clean alias matching
    cleaned = raw.lstrip("0123456789_- .")
    # Pass 1: exact match against id or alias
    for s in CANONICAL_LAYER_SPEC:
        if cleaned == s["id"] or raw == s["id"]:
            return str(s["id"])
        for al in s["aliases"]:
            if cleaned == al or raw == al:
                return str(s["id"])
    # Pass 2: specific compound substring match (ordered longest alias first to avoid collisions)
    candidates: list[tuple[int, str]] = []
    for s in CANONICAL_LAYER_SPEC:
        for al in s["aliases"]:
            if len(al) >= 2 and (al in raw or al in cleaned):
                candidates.append((len(al), str(s["id"])))
    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]
    return ""


def refine_layer_alpha(im: Image.Image) -> Image.Image:
    """Decontaminate semi-transparent alpha halos (inspired by `seethrough-live2d-pipeline`)."""
    rgba = im.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8).copy()
    alpha = arr[:, :, 3]
    # Remove near-invisible dust noise (< 6/255) that creates stray bounding boxes or muddy halos
    dust = alpha < 6
    if np.any(dust):
        arr[dust] = 0
    # Suppress bright white/grey matte fringes on semi-transparent border pixels (alpha 6..72)
    rgb = arr[:, :, :3].astype(np.float32)
    sat = rgb.max(axis=2) - rgb.min(axis=2)
    lum = rgb.mean(axis=2)
    fringe = (alpha >= 6) & (alpha < 72) & (sat < 14.0) & (lum > 228.0)
    if np.any(fringe):
        arr[fringe, 3] = (alpha[fringe].astype(np.float32) * 0.35).astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA")


def validate_layer_pack(
    matched_images: dict[str, Image.Image],
    *,
    original_sizes: dict[str, tuple[int, int]] | None = None,
    unmatched_names: list[str] | None = None,
) -> dict[str, Any]:
    """Run standardized QA audit on a 13-layer character pack before/after rigging."""
    present = set(matched_images.keys())
    missing_req = [
        {"id": sid, "filename": SPEC_BY_ID[sid]["filename"], "name": SPEC_BY_ID[sid]["name"]}
        for sid in REQUIRED_SLOT_IDS
        if sid not in present
    ]
    warnings: list[str] = []
    sizes = set((original_sizes or {}).values())
    canvas_consistent = len(sizes) <= 1
    if not canvas_consistent:
        warnings.append(
            f"检测到 {len(sizes)} 种不同画布尺寸，系统已自动按首层对齐缩放；"
            "建议导出时取消勾选“裁切图层”以保持像素 1:1 严丝合缝。"
        )
    if missing_req:
        miss_txt = "、".join(m["filename"] for m in missing_req)
        warnings.append(f"缺少必选核心层（{miss_txt}），转头或口型联动将降级。")
    has_eye_clip = ("eyes_sclera" in present) and ("eyes_iris" in present)
    if "eyes_iris" in present and "eyes_sclera" not in present:
        warnings.append(
            "已上传瞳孔但缺少 07_eyes_sclera.png（眼白层），无法启用硬件模板防出框遮罩。"
        )
    if unmatched_names:
        sample = "、".join(unmatched_names[:4])
        warnings.append(f"跳过 {len(unmatched_names)} 个未识别图层名（{sample}）。")

    # Compute quality score & mobility grade
    req_ratio = (len(REQUIRED_SLOT_IDS) - len(missing_req)) / max(1, len(REQUIRED_SLOT_IDS))
    opt_count = sum(1 for sid in present if not SPEC_BY_ID[sid]["required"])
    score = int(round(req_ratio * 65 + min(7, opt_count) * 4 + (7 if canvas_consistent else 0)))
    score = max(0, min(100, score))
    if score >= 90 and not missing_req and has_eye_clip:
        grade = "S"
        mobility_label = "极致可动 · 硬件遮罩 + 完整 52D 物理"
    elif score >= 75 and not missing_req:
        grade = "A"
        mobility_label = "高可动 · 核心 6 层齐全 + 双节物理"
    elif len(present) >= 2:
        grade = "B"
        mobility_label = "基础多图层 · 建议补齐必选层"
    else:
        grade = "C"
        mobility_label = "单图层/不完整"

    return {
        "schema": SPEC_SCHEMA_VERSION,
        "score": score,
        "grade": grade,
        "mobility_label": mobility_label,
        "matched_count": len(present),
        "total_slots": len(CANONICAL_LAYER_SPEC),
        "missing_required": missing_req,
        "has_eye_clip_mask": has_eye_clip,
        "canvas_consistent": canvas_consistent,
        "warnings": warnings,
        "ready_for_extreme_mobility": (len(missing_req) == 0 and has_eye_clip),
    }


def _decode_packbits(data: bytes, expected_len: int) -> bytes:
    out = bytearray()
    i = 0
    n = len(data)
    while i < n and len(out) < expected_len:
        hdr = struct.unpack_from("b", data, i)[0]
        i += 1
        if 0 <= hdr <= 127:
            cnt = hdr + 1
            out.extend(data[i : i + cnt])
            i += cnt
        elif -127 <= hdr <= -1:
            cnt = 1 - hdr
            if i < n:
                out.extend(bytes([data[i]]) * cnt)
                i += 1
    if len(out) < expected_len:
        out.extend(b"\x00" * (expected_len - len(out)))
    return bytes(out[:expected_len])


def extract_psd_layers(psd_bytes: bytes) -> tuple[tuple[int, int], list[tuple[str, Image.Image]]]:
    """Extract aligned RGBA layers from a standard 8-bit RGB/RGBA Adobe PSD file.

    Uses `psd_tools` if installed; otherwise falls back to a zero-dependency pure-Python
    Adobe PSD binary parser (supports Raw & PackBits RLE channels, Unicode layer names,
    and full canvas alignment).
    """
    if len(psd_bytes) < 26 or psd_bytes[:4] != b"8BPS":
        raise ValueError("不是有效的 Adobe .psd 文件（缺少 8BPS 文件头）。")

    # Fast path 1: optional psd_tools if user installed it
    try:
        from psd_tools import PSDImage  # type: ignore[import-not-found]

        psd = PSDImage.open(io.BytesIO(psd_bytes))
        canvas_w, canvas_h = int(psd.width), int(psd.height)
        extracted: list[tuple[str, Image.Image]] = []

        def _walk(group: Any) -> None:
            for layer in group:
                if layer.is_group():
                    _walk(layer)
                    continue
                if not layer.is_visible():
                    continue
                comp = layer.composite()
                if comp is None:
                    continue
                full = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
                full.alpha_composite(comp.convert("RGBA"), dest=(int(layer.left), int(layer.top)))
                extracted.append((str(layer.name or "layer"), full))

        _walk(psd)
        if extracted:
            return (canvas_w, canvas_h), extracted
    except ImportError:
        pass

    # Path 2: Pure-Python zero-dependency 8-bit RGB/RGBA PSD Layer & Mask parser
    version = struct.unpack_from(">H", psd_bytes, 4)[0]
    if version != 1:
        raise ValueError("暂不支持 PSB 大文档格式，请在软件中另存为标准 8-bit .psd 或打包 .zip。")
    canvas_h, canvas_w, depth, color_mode = struct.unpack_from(">IIHH", psd_bytes, 14)
    if depth != 8 or color_mode != 3:
        raise ValueError("请导出 8-bit RGB 颜色模式的 .psd 文件（或导出 PNG 打包 .zip）。")
    if canvas_w <= 0 or canvas_h <= 0 or canvas_w > 8192 or canvas_h > 8192:
        raise ValueError("PSD 画布尺寸超出支持范围（1–8192 px）。")

    pos = 26
    # Color Mode Data section
    cm_len = struct.unpack_from(">I", psd_bytes, pos)[0]
    pos += 4 + cm_len
    # Image Resources section
    ir_len = struct.unpack_from(">I", psd_bytes, pos)[0]
    pos += 4 + ir_len
    # Layer and Mask Information section
    lm_len = struct.unpack_from(">I", psd_bytes, pos)[0]
    pos += 4
    if lm_len < 8:
        raise ValueError("该 PSD 文件不含独立图层（可能已合并图层），请保留图层后重新导出。")
    layer_info_len = struct.unpack_from(">I", psd_bytes, pos)[0]
    pos += 4
    if layer_info_len < 4:
        raise ValueError("PSD 图层信息为空。")

    raw_count = struct.unpack_from(">h", psd_bytes, pos)[0]
    pos += 2
    layer_count = abs(raw_count)
    if layer_count <= 0 or layer_count > 300:
        raise ValueError(f"PSD 图层数量异常（{layer_count}）。")

    records: list[dict[str, Any]] = []
    for _ in range(layer_count):
        top, left, bottom, right, num_ch = struct.unpack_from(">iiiiH", psd_bytes, pos)
        pos += 18
        channels: list[tuple[int, int]] = []
        for _ in range(num_ch):
            ch_id, ch_len = struct.unpack_from(">hI", psd_bytes, pos)
            pos += 6
            channels.append((ch_id, ch_len))
        # Blend mode signature (4) + key (4) + opacity (1) + clip (1) + flags (1) + filler (1)
        opacity = psd_bytes[pos + 8]
        flags = psd_bytes[pos + 10]
        visible = not bool(flags & 0x02)
        pos += 12
        extra_len = struct.unpack_from(">I", psd_bytes, pos)[0]
        pos += 4
        extra_end = pos + extra_len
        # Skip mask data + blending ranges
        mask_len = struct.unpack_from(">I", psd_bytes, pos)[0]
        pos += 4 + mask_len
        br_len = struct.unpack_from(">I", psd_bytes, pos)[0]
        pos += 4 + br_len
        # Pascal layer name (padded to multiple of 4)
        name_len = psd_bytes[pos]
        name_raw = psd_bytes[pos + 1 : pos + 1 + name_len]
        try:
            lname = name_raw.decode("utf-8")
        except UnicodeDecodeError:
            lname = name_raw.decode("gb18030", errors="replace")
        pos += ((name_len + 1 + 3) // 4) * 4

        # Check Additional Layer Information blocks for UTF-16BE `luni` Unicode name!
        while pos + 12 <= extra_end:
            sig = psd_bytes[pos : pos + 4]
            if sig not in (b"8BIM", b"8B64"):
                break
            key = psd_bytes[pos + 4 : pos + 8]
            blk_len = struct.unpack_from(">I", psd_bytes, pos + 8)[0]
            pos += 12
            if key == b"luni" and blk_len >= 4 and pos + blk_len <= extra_end:
                u_chars = struct.unpack_from(">I", psd_bytes, pos)[0]
                u_bytes = psd_bytes[pos + 4 : pos + 4 + u_chars * 2]
                decoded_u = u_bytes.decode("utf-16-be", errors="ignore").rstrip("\x00").strip()
                if decoded_u:
                    lname = decoded_u
            pos += (blk_len + 1) & ~1
        pos = extra_end
        records.append(
            {
                "name": lname,
                "top": top,
                "left": left,
                "bottom": bottom,
                "right": right,
                "channels": channels,
                "opacity": opacity,
                "visible": visible,
            }
        )

    out_layers: list[tuple[str, Image.Image]] = []
    for rec in records:
        lw = max(0, rec["right"] - rec["left"])
        lh = max(0, rec["bottom"] - rec["top"])
        ch_planes: dict[int, bytes] = {}
        for ch_id, ch_len in rec["channels"]:
            ch_end = pos + ch_len
            if lw > 0 and lh > 0 and ch_len >= 2 and ch_end <= len(psd_bytes):
                comp = struct.unpack_from(">H", psd_bytes, pos)[0]
                if ch_id in (-1, 0, 1, 2):
                    if comp == 0:
                        plane = psd_bytes[pos + 2 : pos + 2 + lw * lh]
                        if len(plane) < lw * lh:
                            plane = plane + b"\x00" * (lw * lh - len(plane))
                        ch_planes[ch_id] = plane
                    elif comp == 1:
                        row_counts = struct.unpack_from(f">{lh}H", psd_bytes, pos + 2)
                        rpos = pos + 2 + lh * 2
                        rows = bytearray()
                        for rc in row_counts:
                            rows.extend(_decode_packbits(psd_bytes[rpos : rpos + rc], lw))
                            rpos += rc
                        ch_planes[ch_id] = bytes(rows)
            pos = ch_end

        if not rec["visible"] or lw <= 0 or lh <= 0:
            continue
        if not ({0, 1, 2} <= set(ch_planes.keys())):
            continue
        r_arr = np.frombuffer(ch_planes[0], dtype=np.uint8).reshape(lh, lw)
        g_arr = np.frombuffer(ch_planes[1], dtype=np.uint8).reshape(lh, lw)
        b_arr = np.frombuffer(ch_planes[2], dtype=np.uint8).reshape(lh, lw)
        if -1 in ch_planes:
            a_arr = np.frombuffer(ch_planes[-1], dtype=np.uint8).reshape(lh, lw)
        else:
            a_arr = np.full((lh, lw), 255, dtype=np.uint8)
        if rec["opacity"] < 255:
            a_arr = ((a_arr.astype(np.float32) * (rec["opacity"] / 255.0)).clip(0, 255)).astype(
                np.uint8
            )
        rgba_patch = np.stack([r_arr, g_arr, b_arr, a_arr], axis=2)
        patch_im = Image.fromarray(rgba_patch, mode="RGBA")
        full = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        # Clamp paste coordinates cleanly onto canvas
        src_x0 = max(0, -rec["left"])
        src_y0 = max(0, -rec["top"])
        dst_x0 = max(0, rec["left"])
        dst_y0 = max(0, rec["top"])
        copy_w = min(lw - src_x0, canvas_w - dst_x0)
        copy_h = min(lh - src_y0, canvas_h - dst_y0)
        if copy_w > 0 and copy_h > 0:
            cropped = patch_im.crop((src_x0, src_y0, src_x0 + copy_w, src_y0 + copy_h))
            full.alpha_composite(cropped, dest=(dst_x0, dst_y0))
            out_layers.append((rec["name"], full))

    if not out_layers:
        raise ValueError(
            "未从该 PSD 中读取到可见的 8-bit RGB 像素图层，请检查图层可见性或导出 PNG 打包 .zip。"
        )
    return (canvas_w, canvas_h), out_layers


def build_standard_template_zip() -> bytes:
    """Build downloadable `elara-live2d-13layer-template.zip` with alignment guides & manifest."""
    w, h = RECOMMENDED_CANVAS
    buf = io.BytesIO()
    readme_lines = [
        "# ELARA Omni 标准化 13 层 Live2D 角色资产包规范（elara-l2d-pack/1.0）",
        "",
        "## 核心铁律（满足这 3 条即可实现极致可动、零畸变、硬件遮罩不穿帮）",
        f"1. **统一画布不裁切**：全部 PNG 必须保持相同尺寸（推荐 {w}×{h}，3:4 竖版透明 RGBA），"
        "导出时务必取消勾选“裁切图层”。",
        "2. **遮挡区域补全**：颈部向上延伸进下巴、后发补全被脖子遮住的轮廓、"
        "眼白补全被瞳孔遮住的底色、肩部画圆角。",
        "3. **直接拖入工坊**：打包为 `.zip` 或分层 `.psd` 拖入「导入 .zip / .psd」，"
        "系统会自动质检、去白边、映射 13 槽位并绑定 FK 骨骼 + 4×4 贝塞尔 FFD + 双节摆锤！",
        "",
        "## 13 层标准清单（支持编号英文名、中文名、See-Through 与日文 Cubism 命名）",
        "",
        "| 顺序 | 文件名 | 必选 | 说明 |",
        "| :---: | --- | :---: | --- |",
    ]
    for s in CANONICAL_LAYER_SPEC:
        req = "必选" if s["required"] else "选配"
        readme_lines.append(f"| {s['order']:02d} | `{s['filename']}` | {req} | {s['tip']} |")

    manifest = {
        "schema": SPEC_SCHEMA_VERSION,
        "generated_at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
        "recommended_canvas": {"width": w, "height": h, "aspect": "3:4"},
        "slots": [
            {
                "order": s["order"],
                "id": s["id"],
                "filename": s["filename"],
                "name": s["name"],
                "required": s["required"],
                "clip_mask": s["clip_mask"],
                "tip": s["tip"],
            }
            for s in CANONICAL_LAYER_SPEC
        ],
    }

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.writestr("README_规范与AI拆层指南.md", "\n".join(readme_lines))
        # Provide subtle transparent silhouette alignment guide PNGs (low-alpha guide lines only)
        guide = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(guide)
        # Head ellipse, shoulders, waist guides at very faint cyan
        d.ellipse(
            [int(w * 0.36), int(h * 0.06), int(w * 0.64), int(h * 0.25)],
            outline=(99, 102, 241, 70),
            width=2,
        )
        d.line([(int(w * 0.50), 0), (int(w * 0.50), h)], fill=(99, 102, 241, 40), width=1)
        d.rectangle(
            [int(w * 0.30), int(h * 0.26), int(w * 0.70), int(h * 0.94)],
            outline=(99, 102, 241, 55),
            width=2,
        )
        g_buf = io.BytesIO()
        guide.save(g_buf, format="PNG", optimize=True)
        zf.writestr("_alignment_guide_1024x1365.png", g_buf.getvalue())
    return buf.getvalue()


def _find_local_comfy_dirs() -> tuple[Path | None, Path | None]:
    app_dir: Path | None = None
    models_dir: Path | None = None
    for cand in (
        Path(r"D:\AI_Studio\ComfyUI\ComfyUI"),
        Path(r"D:\AI_Studio\ComfyUI"),
        Path(r"E:\ComfyUI\ComfyUI"),
        Path(r"E:\ComfyUI"),
        Path(r"D:\ComfyUI"),
    ):
        if cand.is_dir() and (cand / "custom_nodes").is_dir():
            app_dir = cand
            break
    for mcand in (
        Path(r"E:\AI_Models\ComfyUI"),
        (app_dir / "models") if app_dir else Path("__none__"),
    ):
        if mcand.is_dir():
            models_dir = mcand
            break
    return app_dir, models_dir


def inspect_workstation_pipeline(comfyui_url: str = "http://127.0.0.1:8188") -> dict[str, Any]:
    """Inspect real local workstation readiness for full self-produced Live2D character assets."""
    app_dir, models_dir = _find_local_comfy_dirs()
    diff_files: set[str] = set()
    vae_files: set[str] = set()
    custom_nodes: set[str] = set()

    if models_dir:
        for sub in ("diffusion_models", "unet", "checkpoints"):
            d = models_dir / sub
            if d.is_dir():
                for f in d.iterdir():
                    if f.is_file():
                        diff_files.add(f.name.lower())
        vd = models_dir / "vae"
        if vd.is_dir():
            for f in vd.iterdir():
                if f.is_file():
                    vae_files.add(f.name.lower())
    if app_dir and (app_dir / "custom_nodes").is_dir():
        for nd in (app_dir / "custom_nodes").iterdir():
            if nd.is_dir():
                custom_nodes.add(nd.name.lower())

    # Quick non-blocking ComfyUI online probe (1.5s) + SeeThrough weights & node check
    comfy_online = False
    seethrough_node_loaded = False
    has_seethrough_node = any("see-through" in n or "seethrough" in n for n in custom_nodes)
    has_qwen_layered_model = any("qwen_image_layered" in f for f in diff_files)
    has_anima = "anima-aesthetic-v1.1.safetensors" in diff_files
    has_krea2 = any("krea2" in f for f in diff_files)

    seethrough_models_found: list[str] = []
    st_bases: list[Path] = []
    if models_dir:
        st_bases.append(models_dir / "SeeThrough")
    if app_dir:
        st_bases.append(app_dir / "models" / "SeeThrough")
    for base in st_bases:
        if not base.is_dir():
            continue
        for d1 in sorted(base.iterdir()):
            if not d1.is_dir():
                continue
            if (d1 / "model_index.json").is_file() and d1.name not in seethrough_models_found:
                seethrough_models_found.append(d1.name)
                continue
            for d2 in sorted(d1.iterdir()):
                if d2.is_dir() and (d2 / "model_index.json").is_file():
                    rel = f"{d1.name}/{d2.name}"
                    if rel not in seethrough_models_found:
                        seethrough_models_found.append(rel)

    st_low = " ".join(seethrough_models_found).lower()
    seethrough_layerdiff_ready = "layerdiff" in st_low
    seethrough_depth_ready = "marigold" in st_low
    has_seethrough_weights = seethrough_layerdiff_ready and seethrough_depth_ready

    try:
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with op.open(f"{comfyui_url.rstrip('/')}/queue", timeout=1.5) as r:
            if r.status == 200:
                comfy_online = True
        if comfy_online and has_seethrough_node:
            with op.open(
                f"{comfyui_url.rstrip('/')}/object_info/SeeThrough_GenerateLayers", timeout=1.5
            ) as r2:
                if r2.status == 200:
                    obj2 = json.loads(r2.read().decode("utf-8", errors="ignore"))
                    seethrough_node_loaded = "SeeThrough_GenerateLayers" in obj2
    except Exception:  # noqa: BLE001
        pass

    decompose_ready = (has_seethrough_node and has_seethrough_weights) or has_qwen_layered_model
    active_decomposer = (
        "see_through"
        if has_seethrough_node
        else ("qwen_image_layered" if has_qwen_layered_model else "none")
    )

    if has_seethrough_node and has_seethrough_weights:
        if comfy_online and seethrough_node_loaded:
            decomp_detail = (
                "ComfyUI-See-through 插件与双权重已就绪，"
                "点「⚡ 工作站自动拆层」一键生成 24 层透明 Live2D"
            )
        elif comfy_online:
            decomp_detail = (
                "插件与权重已就绪，请重启一次 ComfyUI 窗口加载 SeeThrough 节点，"
                "随后即可一键自动拆层"
            )
        else:
            decomp_detail = (
                "插件与权重已就绪（E:\\AI_Models\\ComfyUI\\SeeThrough），"
                "启动 ComfyUI (8188) 后即可一键自动拆层"
            )
    elif has_seethrough_node:
        missing_w = []
        if not seethrough_layerdiff_ready:
            missing_w.append("seethroughv0.0.2_layerdiff3d")
        if not seethrough_depth_ready:
            missing_w.append("seethroughv0.0.1_marigold")
        decomp_detail = (
            f"已安装 ComfyUI-See-through 节点，权重待就绪：{', '.join(missing_w)}"
            "（目标目录 E:\\AI_Models\\ComfyUI\\SeeThrough）"
        )
    elif has_qwen_layered_model:
        decomp_detail = "本机已就绪 Qwen-Image-Layered FP8 自动拆层模型"
    else:
        decomp_detail = (
            "推荐安装 jtydhr88/ComfyUI-See-through（二次元 24 层补全，16GB 显存直跑）"
            "或下载 qwen_image_layered_fp8mixed.safetensors；"
            "安装前可先用外部 AI 拆好 .zip/.psd 导入"
        )

    stages = [
        {
            "id": "portrait_gen",
            "title": "1. 高精二次元立绘自产",
            "ready": has_anima or has_krea2,
            "engine": "Anima Aesthetic v1.1 / Krea 2 Raw" if has_anima else "待下载底模",
            "detail": (
                "本机 RTX 工作站已就绪 Anima v1.1 与 Krea 2，可直接出 3:4 角色标准立绘"
                if has_anima
                else "需在 E:\\AI_Models\\ComfyUI 放置 Anima v1.1 或 Krea 2"
            ),
        },
        {
            "id": "ai_decompose",
            "title": "2. AI 语义拆层与遮挡补全（核心）",
            "ready": decompose_ready,
            "engine": (
                "ComfyUI-See-through (24层二次元补全)"
                if has_seethrough_node
                else (
                    "Qwen-Image-Layered FP8 (RGBA拆层)"
                    if has_qwen_layered_model
                    else "待安装 ComfyUI-See-through 或 Qwen-Image-Layered FP8"
                )
            ),
            "detail": decomp_detail,
        },
        {
            "id": "standardize_qa",
            "title": "3. 13 层标准化对齐 + 去白边 + Q 版头像",
            "ready": True,
            "engine": "elara-l2d-pack/1.0 (内置全自动)",
            "detail": (
                "自动识别中/英/日/See-Through/Cubism 命名、合并左右眼子层、去透明毛边并输出 QA 评分"
            ),
        },
        {
            "id": "webgl2_rig",
            "title": "4. 极致可动 WebGL2 v3 引擎",
            "ready": True,
            "engine": "等比度量空间 + 硬件模板眼白遮罩 + 4×4 贝塞尔 FFD + 双节摆锤",
            "detail": "零畸变转头、瞳孔防出框、摸头/Wink/点头互动、60fps 语音对口型",
        },
    ]

    return {
        "schema": SPEC_SCHEMA_VERSION,
        "comfyui_url": comfyui_url,
        "comfyui_online": comfy_online,
        "comfyui_app_dir": str(app_dir) if app_dir else "",
        "comfyui_models_dir": str(models_dir) if models_dir else "",
        "decompose_ready": decompose_ready,
        "active_decomposer": active_decomposer,
        "has_seethrough_node": has_seethrough_node,
        "has_seethrough_weights": has_seethrough_weights,
        "seethrough_layerdiff_ready": seethrough_layerdiff_ready,
        "seethrough_depth_ready": seethrough_depth_ready,
        "seethrough_node_loaded": seethrough_node_loaded,
        "seethrough_models_found": seethrough_models_found,
        "has_qwen_layered_model": has_qwen_layered_model,
        "stages": stages,
        "install_hints": {
            "see_through_repo": "https://github.com/jtydhr88/ComfyUI-See-through",
            "qwen_layered_hf": "https://hf-mirror.com/Comfy-Org/Qwen-Image-Layered_ComfyUI",
            "qwen_layered_files": [
                "diffusion_models/qwen_image_layered_fp8mixed.safetensors",
                "vae/qwen_image_layered_vae.safetensors",
                "text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors",
            ],
        },
    }
