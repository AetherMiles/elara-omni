"""Digital Human Asset Manager for ELARA Omni + Bidirectional Developer Hub Sync.

Combines:
1. Built-in ready-to-use Digital Humans (`艾拉拉` & `小慕`),
2. Custom Digital Humans created directly in ELARA Omni (`data/avatars/`),
3. Owner's Developer Hub Digital Humans (`HUB_DATA_DIR/studio_avatars/<owner_id>/`),
so avatars created in Developer Hub AI Image Studio appear immediately in ELARA Omni
Chat, Live Voice Call, and Live Video Call!
"""

from __future__ import annotations

import base64
import datetime
import io
import json
import os
import random
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path
from typing import Any

from elara_omni.config import DATA_DIR, resolve_devhub_root
from elara_omni.live2d_forge import (
    export_rig2d_zip,
    forge_rig2d_from_image,
    import_multilayer_archive,
    import_seethrough_layers_json,
    make_headshot_icon,
    replace_rig2d_layer,
    update_rig2d_config,
)
from elara_omni.live2d_spec import (
    CANONICAL_LAYER_SPEC,
    SPEC_SCHEMA_VERSION,
    build_standard_template_zip,
    inspect_workstation_pipeline,
)

AVATARS_DIR = DATA_DIR / "avatars"
ACTIVE_FILE = DATA_DIR / "active_avatar.json"
WEB_ICON = Path(__file__).resolve().parent / "web" / "elara-icon.png"
_DECOMPOSE_LOCK = threading.Lock()
_DECOMPOSE_JOBS: dict[str, dict[str, Any]] = {}
DEFAULT_LIVE2D_MODEL_URL = "/vendor/live2d/hiyori/Hiyori.model3.json"
_LIVE2D_ALLOWED_EXTS = {
    ".json",
    ".moc3",
    ".moc",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".wav",
    ".mp3",
    ".txt",
}
MAX_LIVE2D_ZIP_BYTES = 64 * 1024 * 1024

BUILTIN_AVATARS: list[dict[str, Any]] = [
    {
        "id": "builtin_elara",
        "name": "艾拉拉",
        "role": "全能个人伴侣",
        "persona_prompt": (
            "你是用户的专属全能个人智能体「艾拉拉」，温暖灵动、记性极好，擅长日常陪伴、日程规划、"
            "电脑与手机操控、多模态识图看视频和工程开发。"
        ),
        "voice_id": "xiaoyi",
        "voice_label": "晓伊 · 灵动女声",
        "voice_rate": "+0%",
        "driver_mode": "live_2d",
        "model_3d_ref": "elara.glb",
        "has_model_3d": True,
        "model_3d_url": "/api/avatars/builtin_elara/model3d",
        "has_live2d": True,
        "live2d_model_url": DEFAULT_LIVE2D_MODEL_URL,
        "live_endpoint": "",
        "source": "builtin",
        "tags": ["默认", "Live2D", "全身3D"],
        "portrait_url": "/vendor/posters/elara.jpg",
        "icon_url": "/vendor/posters/elara_head.jpg?v=2",
    },
    {
        "id": "builtin_muse",
        "name": "小慕 · 成长教练",
        "role": "目标与学习伴侣",
        "persona_prompt": (
            "你是温暖而有条理的个人成长教练「小慕」，擅长把模糊目标拆解为可执行时间块、"
            "用苏格拉底式提问启发思考并陪伴每日收尾复盘。"
        ),
        "voice_id": "xiaoxiao",
        "voice_label": "晓晓 · 知性女声",
        "voice_rate": "+0%",
        "driver_mode": "live_2d",
        "model_3d_ref": "",
        "has_model_3d": False,
        "has_live2d": True,
        "live2d_model_url": DEFAULT_LIVE2D_MODEL_URL,
        "live_endpoint": "",
        "source": "builtin",
        "tags": ["规划", "学习", "温柔"],
        "portrait_url": "/vendor/posters/muse.jpg",
        "icon_url": "/vendor/posters/muse_head.jpg?v=2",
    },
    {
        "id": "builtin_architect",
        "name": "星穹 · 研发架构师",
        "role": "全栈与 AI 工程专家",
        "persona_prompt": (
            "你是严谨高效的系统架构师「星穹」，回答直击根因、优先基于代码与测试给出可验证方案，"
            "绝不空谈废话。"
        ),
        "voice_id": "yunxi",
        "voice_label": "云希 · 清爽男声",
        "voice_rate": "+5%",
        "driver_mode": "vrm_3d",
        "model_3d_ref": "elara.glb",
        "has_model_3d": True,
        "model_3d_url": "/api/avatars/builtin_architect/model3d",
        "has_live2d": False,
        "live2d_model_url": "",
        "live_endpoint": "",
        "source": "builtin",
        "tags": ["编程", "架构", "高效"],
        "portrait_url": "/vendor/posters/architect.jpg",
        "icon_url": "/vendor/posters/architect_head.jpg?v=2",
    },
]

VOICE_LABELS = {
    "xiaoyi": "晓伊 · 灵动女声",
    "xiaoxiao": "晓晓 · 温暖女声",
    "yunxi": "云希 · 清爽男声",
    "yunyang": "云扬 · 沉稳男声",
    "yunjian": "云健 · 活力男声",
}


def _now_iso() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")


def _hub_avatars_dirs() -> list[Path]:
    env_dir = os.environ.get("HUB_DATA_DIR", "").strip()
    roots: list[Path] = []
    if env_dir:
        roots.append(Path(env_dir) / "studio_avatars")
    hub_root = resolve_devhub_root()
    if hub_root is not None:
        roots.append(hub_root / "storage" / "studio_avatars")
        roots.append(hub_root / "data" / "studio_avatars")
    found: list[Path] = []
    seen: set[str] = set()
    for r in roots:
        if not r.is_dir():
            continue
        for sub in sorted(r.iterdir()):
            if sub.is_dir():
                key = str(sub.resolve())
                if key not in seen:
                    seen.add(key)
                    found.append(sub)
    return found


def _read_active_id() -> str:
    try:
        if ACTIVE_FILE.is_file():
            obj = json.loads(ACTIVE_FILE.read_text(encoding="utf-8"))
            return str(obj.get("active_id") or "").strip()
    except (OSError, ValueError):
        pass
    return ""


def _write_active_id(avatar_id: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = ACTIVE_FILE.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps({"active_id": avatar_id, "updated_at": _now_iso()}, ensure_ascii=False),
        encoding="utf-8",
    )
    tmp.replace(ACTIVE_FILE)


class AvatarHub:
    """Unified Digital Human Asset Registry across ELARA Omni & Developer Hub."""

    def __init__(self, avatars_dir: Path | None = None) -> None:
        self.avatars_dir = avatars_dir or AVATARS_DIR
        self.avatars_dir.mkdir(parents=True, exist_ok=True)

    def _load_omni_custom(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not self.avatars_dir.is_dir():
            return out
        for jp in sorted(self.avatars_dir.glob("*.json")):
            try:
                raw = json.loads(jp.read_text(encoding="utf-8"))
                aid = str(raw.get("id") or jp.stem)
                voice_id = str(raw.get("voice_id") or "xiaoyi")
                has_img = (self.avatars_dir / f"{aid}.png").is_file() or (
                    self.avatars_dir / f"{aid}.jpg"
                ).is_file()
                has_glb = (self.avatars_dir / f"{aid}.glb").is_file()
                l2d_rel = str(raw.get("live2d_entry") or "").strip().lstrip("/")
                has_l2d = bool(
                    l2d_rel and (self.avatars_dir / f"{aid}_live2d" / l2d_rel).is_file()
                )
                out.append(
                    {
                        "id": aid,
                        "name": str(raw.get("name") or "数字人"),
                        "role": str(raw.get("role") or "个人伴侣"),
                        "persona_prompt": str(raw.get("persona_prompt") or ""),
                        "voice_id": voice_id,
                        "voice_label": VOICE_LABELS.get(voice_id, voice_id),
                        "voice_rate": str(raw.get("voice_rate") or "+0%"),
                        "driver_mode": str(raw.get("driver_mode") or "live_2d"),
                        "model_3d_ref": str(raw.get("model_3d_ref") or ""),
                        "has_model_3d": has_glb,
                        "model_3d_url": f"/api/avatars/{aid}/model3d",
                        "has_live2d": has_l2d,
                        "live2d_model_url": (
                            f"/api/avatars/{aid}/live2d/{l2d_rel}" if has_l2d else ""
                        ),
                        "live_endpoint": str(raw.get("live_endpoint") or ""),
                        "source": "omni",
                        "tags": list(raw.get("tags") or []),
                        "portrait_url": f"/api/avatars/{aid}/portrait"
                        if has_img
                        else "/vendor/posters/elara.jpg",
                        "icon_url": f"/api/avatars/{aid}/icon"
                        if has_img
                        else "/vendor/posters/elara_head.jpg",
                        "updated_at": str(raw.get("updated_at") or ""),
                    }
                )
            except (OSError, ValueError):
                continue
        return out

    def _load_devhub_avatars(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for owner_dir in _hub_avatars_dirs():
            for jp in sorted(owner_dir.glob("*.json")):
                try:
                    raw = json.loads(jp.read_text(encoding="utf-8"))
                    hid = str(raw.get("id") or jp.stem)
                    aid = f"hub_{hid}"
                    voice_id = str(raw.get("voice_id") or "xiaoyi")
                    out.append(
                        {
                            "id": aid,
                            "hub_id": hid,
                            "name": str(raw.get("name") or "DevHub 数字人"),
                            "role": str(raw.get("role") or "数字人资产"),
                            "persona_prompt": str(raw.get("persona_prompt") or ""),
                            "voice_id": voice_id,
                            "voice_label": VOICE_LABELS.get(voice_id, voice_id),
                            "voice_rate": str(raw.get("voice_rate") or "+0%"),
                            "driver_mode": str(raw.get("driver_mode") or "live_2d"),
                            "model_3d_ref": str(raw.get("model_3d_ref") or ""),
                            "has_model_3d": (owner_dir / f"{hid}.glb").is_file(),
                            "model_3d_url": f"/api/avatars/{aid}/model3d",
                            "live_endpoint": str(raw.get("live_endpoint") or ""),
                            "source": "devhub",
                            "tags": ["DevHub", *list(raw.get("tags") or [])][:6],
                            "portrait_url": f"/api/avatars/{aid}/portrait",
                            "icon_url": f"/api/avatars/{aid}/icon",
                            "updated_at": str(raw.get("updated_at") or ""),
                            "_hub_portrait_path": str(owner_dir / f"{hid}.png"),
                            "_hub_active": bool(raw.get("active", False)),
                        }
                    )
                except (OSError, ValueError):
                    continue
        return out

    def list_avatars(self) -> list[dict[str, Any]]:
        active_id = _read_active_id()
        hub_items = self._load_devhub_avatars()
        omni_items = self._load_omni_custom()
        all_items: list[dict[str, Any]] = []
        for item in [*hub_items, *omni_items, *BUILTIN_AVATARS]:
            clean = {k: v for k, v in item.items() if not k.startswith("_")}
            clean["active"] = False
            aid_s = str(clean.get("id") or "")
            cached_ico = self.avatars_dir / f"{aid_s}_icon.jpg"
            if cached_ico.is_file():
                try:
                    mtime = int(cached_ico.stat().st_mtime)
                except OSError:
                    mtime = 2
                clean["icon_url"] = f"/api/avatars/{aid_s}/icon?v={mtime}"
            rig_info = self._rig2d_summary(aid_s)
            clean["has_rig2d"] = rig_info["has_rig2d"]
            clean["rig2d_url"] = rig_info["rig2d_url"]
            clean["rig2d_mode"] = rig_info["render_mode"]
            clean["rig2d_layers_count"] = rig_info["layers_count"]
            clean["rig2d_uploaded_count"] = rig_info["uploaded_count"]
            clean["rig2d_bones_count"] = rig_info["bones_count"]
            all_items.append(clean)
        if not active_id:
            hub_def = next((x["id"] for x in hub_items if x.get("_hub_active")), "")
            active_id = hub_def or "builtin_elara"
        matched = False
        for it in all_items:
            if it["id"] == active_id:
                it["active"] = True
                matched = True
                break
        if not matched and all_items:
            all_items[0]["active"] = True
        return all_items

    def get_active(self) -> dict[str, Any]:
        items = self.list_avatars()
        return next((x for x in items if x.get("active")), items[0])

    def set_active(self, avatar_id: str) -> dict[str, Any]:
        items = self.list_avatars()
        found = next((x for x in items if x["id"] == avatar_id), None)
        if found is None:
            raise ValueError("未找到指定的数字人资产。")
        _write_active_id(avatar_id)
        return self.get_active()

    def _extract_live2d_zip(self, aid: str, zip_bytes: bytes) -> str:
        """Safely extract a Live2D Cubism .zip bundle (zip-slip guarded) and return .model3.json."""
        if len(zip_bytes) > MAX_LIVE2D_ZIP_BYTES:
            raise ValueError("Live2D 模型压缩包不能超过 64 MB。")
        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
        except zipfile.BadZipFile as exc:
            raise ValueError("请上传有效的 Live2D .zip 模型压缩包。") from exc
        dest = (self.avatars_dir / f"{aid}_live2d").resolve()
        dest.mkdir(parents=True, exist_ok=True)
        model_entry = ""
        total_out = 0
        try:
            with zf:
                for info in zf.infolist()[:250]:
                    if info.is_dir():
                        continue
                    rel = info.filename.replace("\\", "/").lstrip("/")
                    if not rel or rel.startswith("__MACOSX/") or ".." in rel.split("/"):
                        continue
                    ext = Path(rel).suffix.lower()
                    if ext not in _LIVE2D_ALLOWED_EXTS:
                        continue
                    total_out += info.file_size
                    if total_out > 96 * 1024 * 1024:
                        raise ValueError("Live2D 模型解压后体积不能超过 96 MB。")
                    target = (dest / rel).resolve()
                    if not str(target).startswith(str(dest) + os.sep):
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zf.read(info))
                    if rel.lower().endswith(".model3.json") and not model_entry:
                        model_entry = rel
            if not model_entry:
                raise ValueError("压缩包内未找到 Cubism 4 配置文件（*.model3.json）。")
            return model_entry
        except Exception:
            shutil.rmtree(dest, ignore_errors=True)
            raise

    def create_avatar(
        self,
        *,
        name: str,
        role: str = "全能个人伴侣",
        persona_prompt: str = "",
        voice_id: str = "xiaoyi",
        driver_mode: str = "live_2d",
        model_3d_ref: str = "",
        live_endpoint: str = "",
        portrait_b64: str = "",
        icon_b64: str = "",
        model_3d_b64: str = "",
        live2d_zip_b64: str = "",
        auto_forge_rig2d: bool = False,
        tags: list[str] | None = None,
        make_active: bool = True,
    ) -> dict[str, Any]:
        clean_name = name.strip()
        if not 1 <= len(clean_name) <= 60:
            raise ValueError("请填写数字人名称（1–60 字）。")
        aid = f"av_{uuid.uuid4().hex[:10]}"
        portrait_bytes = b""
        if portrait_b64.strip():
            raw_b64 = portrait_b64.strip()
            ext = ".jpg" if "image/jpeg" in raw_b64[:40] else ".png"
            if raw_b64.startswith("data:") and "," in raw_b64:
                raw_b64 = raw_b64.split(",", 1)[1].strip()
            raw_bytes = base64.b64decode(raw_b64, validate=False)
            if len(raw_bytes) > 12 * 1024 * 1024:
                raise ValueError("数字人形象图片不能超过 12 MB。")
            (self.avatars_dir / f"{aid}{ext}").write_bytes(raw_bytes)
            portrait_bytes = raw_bytes
            if not icon_b64.strip():
                try:
                    from PIL import Image

                    (self.avatars_dir / f"{aid}_icon.jpg").write_bytes(
                        make_headshot_icon(Image.open(io.BytesIO(raw_bytes)))
                    )
                except Exception:  # noqa: BLE001
                    pass
        if icon_b64.strip():
            self._save_icon_bytes(aid, icon_b64)
        has_glb = False
        if model_3d_b64.strip():
            mb64 = model_3d_b64.strip()
            if mb64.startswith("data:") and "," in mb64:
                mb64 = mb64.split(",", 1)[1].strip()
            mbytes = base64.b64decode(mb64, validate=False)
            if len(mbytes) > 48 * 1024 * 1024:
                raise ValueError("3D 全身模型不能超过 48 MB。")
            if len(mbytes) < 12 or mbytes[:4] != b"glTF":
                raise ValueError("仅支持标准二进制 .glb / .vrm 3D 模型文件。")
            (self.avatars_dir / f"{aid}.glb").write_bytes(mbytes)
            has_glb = True
        live2d_entry = ""
        if live2d_zip_b64.strip():
            zb64 = live2d_zip_b64.strip()
            if zb64.startswith("data:") and "," in zb64:
                zb64 = zb64.split(",", 1)[1].strip()
            zbytes = base64.b64decode(zb64, validate=False)
            live2d_entry = self._extract_live2d_zip(aid, zbytes)
        v_id = voice_id if voice_id in VOICE_LABELS else "xiaoyi"
        d_mode = (
            "live_2d"
            if live2d_entry
            else (
                "vrm_3d"
                if has_glb and driver_mode == "live_2d"
                else (
                    driver_mode
                    if driver_mode in ("live_2d", "vrm_3d", "livetalking")
                    else "live_2d"
                )
            )
        )
        rec = {
            "id": aid,
            "name": clean_name,
            "role": role.strip()[:60] or "全能个人伴侣",
            "persona_prompt": persona_prompt.strip()[:800],
            "voice_id": v_id,
            "voice_rate": "+0%",
            "driver_mode": d_mode,
            "model_3d_ref": (
                model_3d_ref.strip()[:120] or ("custom_fullbody.glb" if has_glb else "")
            ),
            "has_model_3d": has_glb,
            "live2d_entry": live2d_entry,
            "live_endpoint": live_endpoint.strip()[:240],
            "tags": [str(t).strip()[:20] for t in (tags or []) if str(t).strip()][:6],
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
        }
        tmp = self.avatars_dir / f"{aid}.json.tmp"
        tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.avatars_dir / f"{aid}.json")
        if auto_forge_rig2d and portrait_bytes:
            try:
                forge_rig2d_from_image(portrait_bytes, self._rig2d_dir(aid))
            except Exception:  # noqa: BLE001
                pass
        if make_active:
            _write_active_id(aid)
        return next(x for x in self.list_avatars() if x["id"] == aid)

    def _safe_avatar_id(self, avatar_id: str) -> str:
        clean = re.sub(r"[^a-zA-Z0-9_-]", "", str(avatar_id or "").strip())
        if not clean or len(clean) > 64:
            raise ValueError("无效的数字人编号。")
        return clean

    def _rig2d_dir(self, avatar_id: str) -> Path:
        return (self.avatars_dir / f"{self._safe_avatar_id(avatar_id)}_rig2d").resolve()

    def _rig2d_summary(self, avatar_id: str) -> dict[str, Any]:
        try:
            rdir = self._rig2d_dir(avatar_id)
            rp = rdir / "rig.json"
            if rp.is_file():
                obj = json.loads(rp.read_text(encoding="utf-8"))
                return {
                    "has_rig2d": True,
                    "rig2d_url": f"/api/avatars/{avatar_id}/rig2d/rig.json",
                    "render_mode": str(obj.get("render_mode") or "single_mesh"),
                    "layers_count": len(obj.get("layers") or []),
                    "uploaded_count": int(obj.get("uploaded_layers_count") or 0),
                    "bones_count": len(obj.get("bones") or []),
                }
        except Exception:  # noqa: BLE001
            pass
        return {
            "has_rig2d": False,
            "rig2d_url": "",
            "render_mode": "single_mesh",
            "layers_count": 0,
            "uploaded_count": 0,
            "bones_count": 0,
        }

    def forge_rig2d(
        self, avatar_id: str, *, framing: str = "auto", portrait_b64: str = ""
    ) -> dict[str, Any]:
        """Auto-split a single portrait into 10 RGBA layers + FK bone tree for any avatar."""
        safe_id = self._safe_avatar_id(avatar_id)
        if portrait_b64.strip():
            raw_b64 = portrait_b64.strip()
            if raw_b64.startswith("data:") and "," in raw_b64:
                raw_b64 = raw_b64.split(",", 1)[1].strip()
            img_bytes = base64.b64decode(raw_b64, validate=False)
        else:
            img_bytes, _ = self.read_portrait(safe_id)
        if not img_bytes:
            raise ValueError("该数字人没有可用立绘图片，无法自动拆层与绑骨。")
        rdir = self._rig2d_dir(safe_id)
        rig = forge_rig2d_from_image(img_bytes, rdir, framing=framing)
        return rig

    def update_rig2d(
        self,
        avatar_id: str,
        *,
        bones: list[dict[str, Any]] | None = None,
        layer_visibility: dict[str, bool] | None = None,
        params: dict[str, float] | None = None,
        render_mode: str | None = None,
    ) -> dict[str, Any]:
        rdir = self._rig2d_dir(avatar_id)
        return update_rig2d_config(
            rdir,
            bones=bones,
            layer_visibility=layer_visibility,
            params=params,
            render_mode=render_mode,
        )

    def upload_rig2d_layer(self, avatar_id: str, slot_id: str, png_b64: str) -> dict[str, Any]:
        raw = png_b64.strip()
        if raw.startswith("data:") and "," in raw:
            raw = raw.split(",", 1)[1].strip()
        png_bytes = base64.b64decode(raw, validate=False)
        if len(png_bytes) > 16 * 1024 * 1024:
            raise ValueError("单张透明图层不能超过 16 MB。")
        return replace_rig2d_layer(self._rig2d_dir(avatar_id), slot_id, png_bytes)

    def import_rig2d_layers_zip(
        self, avatar_id: str, zip_b64: str, *, filename: str = ""
    ) -> dict[str, Any]:
        raw = zip_b64.strip()
        if raw.startswith("data:") and "," in raw:
            raw = raw.split(",", 1)[1].strip()
        raw_bytes = base64.b64decode(raw, validate=False)
        return import_multilayer_archive(self._rig2d_dir(avatar_id), raw_bytes, filename=filename)

    def get_live2d_spec_and_pipeline(
        self, comfyui_url: str = "http://127.0.0.1:8188"
    ) -> dict[str, Any]:
        return {
            "schema": SPEC_SCHEMA_VERSION,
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
            "pipeline": inspect_workstation_pipeline(comfyui_url=comfyui_url),
        }

    def build_live2d_template_zip(self) -> bytes:
        return build_standard_template_zip()

    def get_decompose_job(self, avatar_id: str) -> dict[str, Any]:
        safe_id = self._safe_avatar_id(avatar_id)
        with _DECOMPOSE_LOCK:
            job = dict(_DECOMPOSE_JOBS.get(safe_id) or {})
        if not job:
            return {"status": "idle", "progress": 0, "message": "未运行拆层任务"}
        return job

    def start_seethrough_decompose(
        self,
        avatar_id: str,
        *,
        comfyui_url: str = "http://127.0.0.1:8188",
        resolution: int = 1280,
        steps: int = 28,
    ) -> tuple[int, dict[str, Any]]:
        """Run end-to-end local ComfyUI-See-through 24-layer AI decomposition asynchronously."""
        safe_id = self._safe_avatar_id(avatar_id)
        pipe = inspect_workstation_pipeline(comfyui_url=comfyui_url)
        if not pipe.get("has_seethrough_node"):
            return (
                503,
                {
                    "ok": False,
                    "needs_setup": True,
                    "error": (
                        "本机尚未安装 ComfyUI-See-through 插件。"
                        "请先安装插件，或先用外部 AI 拆好 .zip / .psd 导入。"
                    ),
                    "pipeline": pipe,
                },
            )
        if not pipe.get("has_seethrough_weights"):
            return (
                503,
                {
                    "ok": False,
                    "needs_setup": True,
                    "error": (
                        "ComfyUI-See-through 插件已安装，但模型权重尚未就绪"
                        "（需在 E:\\AI_Models\\ComfyUI\\SeeThrough 下就绪 "
                        "seethroughv0.0.2_layerdiff3d 与 seethroughv0.0.1_marigold）。"
                    ),
                    "pipeline": pipe,
                },
            )
        if not pipe.get("comfyui_online"):
            return (
                503,
                {
                    "ok": False,
                    "needs_setup": False,
                    "error": (
                        "本机 ComfyUI（127.0.0.1:8188）未启动或未响应，"
                        "请启动 ComfyUI 窗口后点击一键拆层。"
                    ),
                    "pipeline": pipe,
                },
            )
        if not pipe.get("seethrough_node_loaded"):
            return (
                503,
                {
                    "ok": False,
                    "needs_setup": False,
                    "error": (
                        "ComfyUI-See-through 插件与权重均已就绪！请重启一次 ComfyUI 窗口"
                        "以加载新安装的 SeeThrough 节点，随后即可一键自动拆 24 层。"
                    ),
                    "pipeline": pipe,
                },
            )

        with _DECOMPOSE_LOCK:
            cur = _DECOMPOSE_JOBS.get(safe_id)
            if cur and cur.get("status") == "running":
                return 200, {"ok": True, "job": dict(cur), "pipeline": pipe}
            job_rec: dict[str, Any] = {
                "job_id": uuid.uuid4().hex[:10],
                "avatar_id": safe_id,
                "status": "running",
                "progress": 8,
                "message": "正在上传立绘至本机 ComfyUI-See-through…",
                "started_at": _now_iso(),
                "error": "",
            }
            _DECOMPOSE_JOBS[safe_id] = job_rec

        raw_portrait, _ = self.read_portrait(safe_id)
        if not raw_portrait:
            with _DECOMPOSE_LOCK:
                _DECOMPOSE_JOBS[safe_id].update(
                    status="error", progress=0, error="该数字人缺少可用立绘图片。"
                )
            return 400, {"ok": False, "error": "该数字人缺少可用立绘图片。"}

        comfy_app_dir = Path(str(pipe.get("comfyui_app_dir") or r"D:\AI_Studio\ComfyUI\ComfyUI"))
        comfy_out_dir = comfy_app_dir / "output"
        models_found = list(pipe.get("seethrough_models_found") or [])
        ld_model = next(
            (m for m in models_found if "layerdiff" in m.lower()),
            "layerdifforg/seethroughv0.0.2_layerdiff3d",
        )
        dm_model = next(
            (m for m in models_found if "marigold" in m.lower()),
            "layerdifforg/seethroughv0.0.1_marigold",
        )

        def _set_job(**patch: Any) -> None:
            with _DECOMPOSE_LOCK:
                if safe_id in _DECOMPOSE_JOBS:
                    _DECOMPOSE_JOBS[safe_id].update(patch)

        def _worker() -> None:
            try:
                from PIL import Image

                im_buf = io.BytesIO()
                Image.open(io.BytesIO(raw_portrait)).convert("RGBA").save(im_buf, format="PNG")
                png_bytes = im_buf.getvalue()

                base = comfyui_url.rstrip("/")
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                boundary = f"----ElaraSeeThrough{uuid.uuid4().hex[:10]}"
                fname = f"st_in_{safe_id}_{int(time.time())}.png"
                body = (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="image"; filename="{fname}"\r\n'
                    f"Content-Type: image/png\r\n\r\n"
                ).encode() + png_bytes + f"\r\n--{boundary}--\r\n".encode()
                up_req = urllib.request.Request(
                    f"{base}/upload/image",
                    data=body,
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                )
                up_res = json.loads(opener.open(up_req, timeout=25).read().decode("utf-8"))
                uploaded_name = str(up_res.get("name") or fname)

                prefix = f"elara_st_{safe_id}_{uuid.uuid4().hex[:6]}"
                seed = random.SystemRandom().randint(1000, 99999999)
                res_clamped = max(768, min(1536, int(resolution)))
                steps_clamped = max(16, min(40, int(steps)))
                graph = {
                    "load_img": {"class_type": "LoadImage", "inputs": {"image": uploaded_name}},
                    "load_ld": {
                        "class_type": "SeeThrough_LoadLayerDiffModel",
                        "inputs": {
                            "model": ld_model,
                            "vae_ckpt": "",
                            "unet_ckpt": "",
                            "quant_mode": "none",
                            "cache_tag_embeds": True,
                            "group_offload": True,
                            "auto_download": False,
                        },
                    },
                    "load_dm": {
                        "class_type": "SeeThrough_LoadDepthModel",
                        "inputs": {
                            "model": dm_model,
                            "quant_mode": "none",
                            "cache_tag_embeds": True,
                            "group_offload": True,
                            "auto_download": False,
                        },
                    },
                    "gen_layers": {
                        "class_type": "SeeThrough_GenerateLayers",
                        "inputs": {
                            "image": ["load_img", 0],
                            "layerdiff_model": ["load_ld", 0],
                            "seed": seed,
                            "resolution": res_clamped,
                            "num_inference_steps": steps_clamped,
                        },
                    },
                    "gen_depth": {
                        "class_type": "SeeThrough_GenerateDepth",
                        "inputs": {
                            "layers": ["gen_layers", 0],
                            "depth_model": ["load_dm", 0],
                            "seed": seed,
                            "resolution_depth": 768,
                        },
                    },
                    "post": {
                        "class_type": "SeeThrough_PostProcess",
                        "inputs": {
                            "layers_depth": ["gen_depth", 0],
                            "tblr_split": True,
                            "use_lama": False,
                        },
                    },
                    "save": {
                        "class_type": "SeeThrough_SavePSD",
                        "inputs": {
                            "parts": ["post", 0],
                            "filename_prefix": prefix,
                        },
                    },
                }
                _set_job(
                    progress=24,
                    message="已提交 See-Through 24 层补全任务到 RTX 显卡（约需 60–150 秒）…",
                )
                p_req = urllib.request.Request(
                    f"{base}/prompt",
                    data=json.dumps({"prompt": graph}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                pid = str(
                    json.loads(opener.open(p_req, timeout=25).read().decode("utf-8"))["prompt_id"]
                )
                t0 = time.monotonic()
                while time.monotonic() - t0 < 480.0:
                    elapsed = time.monotonic() - t0
                    pct = min(84, 24 + int(elapsed * 0.42))
                    _set_job(
                        progress=pct,
                        message=(
                            f"RTX 显卡正在生成 24 层透明补全与深度排序… 已耗时 {int(elapsed)}s"
                        ),
                    )
                    hist = json.loads(
                        opener.open(f"{base}/history/{pid}", timeout=20).read().decode("utf-8")
                    )
                    if pid in hist:
                        st_obj = hist[pid].get("status") or {}
                        if st_obj.get("status_str") == "error":
                            msgs = st_obj.get("messages") or []
                            raise RuntimeError(f"ComfyUI See-Through 执行报错：{str(msgs)[:240]}")
                        break
                    time.sleep(2.0)
                else:
                    raise TimeoutError(
                        "See-Through 拆层超时（超过 8 分钟），请查看 ComfyUI 控制台。"
                    )

                _set_job(progress=90, message="正在对齐 13 标准槽位、去透明毛边并自动绑骨…")
                info_matches = sorted(
                    comfy_out_dir.glob(f"{prefix}_*_layers.json"),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                if not info_matches:
                    raise FileNotFoundError(
                        f"未在 {comfy_out_dir} 中找到 {prefix}_*_layers.json 输出清单。"
                    )
                rig = import_seethrough_layers_json(self._rig2d_dir(safe_id), info_matches[0])
                qa = rig.get("qa_report") or {}
                _set_job(
                    status="done",
                    progress=100,
                    message=(
                        f"✨ 已自动拆出 {rig.get('raw_seethrough_layers', 0)} 个原始部件，"
                        f"映射 {rig.get('uploaded_layers_count', 0)}/13 标准层"
                        f"（质检 {qa.get('grade', 'A')} 级）！"
                    ),
                    rig=rig,
                    qa_report=qa,
                    finished_at=_now_iso(),
                )
            except Exception as exc:  # noqa: BLE001
                _set_job(
                    status="error",
                    progress=0,
                    error=str(exc),
                    message=f"自动拆层失败：{exc}",
                    finished_at=_now_iso(),
                )

        threading.Thread(
            target=_worker, name=f"seethrough-{safe_id}", daemon=True
        ).start()
        return 202, {"ok": True, "job": self.get_decompose_job(safe_id), "pipeline": pipe}

    def export_rig2d(self, avatar_id: str) -> bytes:
        return export_rig2d_zip(self._rig2d_dir(avatar_id))

    def read_rig2d_asset(self, avatar_id: str, rel_path: str) -> tuple[bytes, str]:
        try:
            root = self._rig2d_dir(avatar_id)
        except ValueError:
            return b"", "application/octet-stream"
        clean = rel_path.replace("\\", "/").lstrip("/")
        if not clean or ".." in clean.split("/"):
            return b"", "application/octet-stream"
        fp = (root / clean).resolve()
        if not str(fp).startswith(str(root) + os.sep) or not fp.is_file():
            return b"", "application/octet-stream"
        suf = fp.suffix.lower()
        if suf == ".json":
            return fp.read_bytes(), "application/json; charset=utf-8"
        if suf == ".png":
            return fp.read_bytes(), "image/png"
        if suf in (".jpg", ".jpeg"):
            return fp.read_bytes(), "image/jpeg"
        return b"", "application/octet-stream"

    def _save_icon_bytes(self, avatar_id: str, icon_b64: str) -> Path:
        safe_id = self._safe_avatar_id(avatar_id)
        raw = icon_b64.strip()
        if raw.startswith("data:") and "," in raw:
            raw = raw.split(",", 1)[1].strip()
        raw_bytes = base64.b64decode(raw, validate=False)
        if len(raw_bytes) > 12 * 1024 * 1024:
            raise ValueError("Q 版头像图片不能超过 12 MB。")
        from PIL import Image

        jpg = make_headshot_icon(Image.open(io.BytesIO(raw_bytes)))
        out_p = self.avatars_dir / f"{safe_id}_icon.jpg"
        out_p.write_bytes(jpg)
        return out_p

    def set_custom_icon(self, avatar_id: str, icon_b64: str) -> dict[str, Any]:
        """Upload/replace a dedicated Q-version avatar icon for any built-in or custom avatar."""
        safe_id = self._safe_avatar_id(avatar_id)
        if not icon_b64.strip():
            raise ValueError("请先选择一张 Q 版头像图片。")
        self._save_icon_bytes(safe_id, icon_b64)
        all_av = self.list_avatars()
        found = next((x for x in all_av if x["id"] == safe_id), None)
        if found is None:
            raise ValueError("未找到指定的数字人资产。")
        return found

    def generate_q_icon_via_comfyui(
        self,
        avatar_id: str,
        *,
        comfyui_url: str = "http://127.0.0.1:8188",
        style_hint: str = "",
    ) -> dict[str, Any]:
        """Generate a cute 1:1 Q-version chibi headshot icon via local ComfyUI Anima img2img."""
        safe_id = self._safe_avatar_id(avatar_id)
        all_av = self.list_avatars()
        target = next((x for x in all_av if x["id"] == safe_id), None)
        if target is None:
            raise ValueError("未找到指定的数字人资产。")

        raw_portrait, _ = self.read_portrait(safe_id)
        if not raw_portrait:
            raise ValueError("该数字人没有参考立绘，请先上传立绘或直接上传 Q 版头像。")

        from PIL import Image

        head_jpg = make_headshot_icon(Image.open(io.BytesIO(raw_portrait)))
        head_768_buf = io.BytesIO()
        Image.open(io.BytesIO(head_jpg)).convert("RGB").resize(
            (768, 768), Image.Resampling.LANCZOS
        ).save(head_768_buf, format="PNG")
        head_png_bytes = head_768_buf.getvalue()

        base = comfyui_url.rstrip("/")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            u_info = json.loads(
                opener.open(f"{base}/object_info/UNETLoader", timeout=5).read().decode("utf-8")
            )
            unets = list(
                (((u_info.get("UNETLoader") or {}).get("input") or {}).get("required") or {}).get(
                    "unet_name", [[]]
                )[0]
            )
        except Exception as exc:  # noqa: BLE001
            raise ValueError(
                "本机 ComfyUI 未启动（默认 127.0.0.1:8188），"
                "你也可以直接点「换 Q 版头像」上传图片。"
            ) from exc

        if "anima-aesthetic-v1.1.safetensors" not in unets:
            raise ValueError(
                "本机 ComfyUI 未检测到 anima-aesthetic-v1.1 模型，请直接点「换 Q 版头像」上传图片。"
            )

        # Multipart upload tight head crop as img2img reference
        boundary = f"----ElaraQIcon{uuid.uuid4().hex[:10]}"
        fname = f"qref_{safe_id}_{int(time.time())}.png"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="image"; filename="{fname}"\r\n'
            f"Content-Type: image/png\r\n\r\n"
        ).encode() + head_png_bytes + f"\r\n--{boundary}--\r\n".encode()
        up_req = urllib.request.Request(
            f"{base}/upload/image",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        up_res = json.loads(opener.open(up_req, timeout=20).read().decode("utf-8"))
        uploaded_name = str(up_res.get("name") or fname)

        extra = f", {style_hint.strip()}" if style_hint.strip() else ""
        prompt = (
            "masterpiece, best quality, anime chibi icon, super cute Q-version headshot portrait, "
            "close-up face only filling frame, adorable big sparkling expressive eyes, soft blush, "
            "clean soft pastel studio background, crisp cel shading, modern game avatar icon, "
            f"keep exact hair color hair ornament and eye color of reference{extra}"
        )
        neg = (
            "full body, upper body, torso, waist, legs, arms, hands, staff, weapon, text, "
            "watermark, circular frame, ring border, lowres, worst quality, realistic, 3d render"
        )
        seed = random.SystemRandom().randint(10000, 99999999)
        graph = {
            "1": {
                "class_type": "UNETLoader",
                "inputs": {
                    "unet_name": "anima-aesthetic-v1.1.safetensors",
                    "weight_dtype": "default",
                },
            },
            "2": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["3", 0], "text": prompt}},
            "3": {
                "class_type": "CLIPLoader",
                "inputs": {
                    "clip_name": "qwen_3_06b_base.safetensors",
                    "type": "stable_diffusion",
                },
            },
            "4": {"class_type": "VAELoader", "inputs": {"vae_name": "qwen_image_vae.safetensors"}},
            "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["3", 0], "text": neg}},
            "load": {"class_type": "LoadImage", "inputs": {"image": uploaded_name}},
            "6": {"class_type": "VAEEncode", "inputs": {"pixels": ["load", 0], "vae": ["4", 0]}},
            "7": {
                "class_type": "KSampler",
                "inputs": {
                    "seed": seed,
                    "steps": 24,
                    "cfg": 4.0,
                    "sampler_name": "er_sde",
                    "scheduler": "simple",
                    "denoise": 0.68,
                    "model": ["1", 0],
                    "positive": ["2", 0],
                    "negative": ["5", 0],
                    "latent_image": ["6", 0],
                },
            },
            "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["4", 0]}},
            "9": {
                "class_type": "SaveImage",
                "inputs": {"images": ["8", 0], "filename_prefix": f"elara_qicon_{safe_id}"},
            },
        }
        p_req = urllib.request.Request(
            f"{base}/prompt",
            data=json.dumps({"prompt": graph}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        pid = str(json.loads(opener.open(p_req, timeout=20).read().decode("utf-8"))["prompt_id"])
        t0 = time.monotonic()
        while time.monotonic() - t0 < 90.0:
            hist = json.loads(
                opener.open(f"{base}/history/{pid}", timeout=20).read().decode("utf-8")
            )
            if pid in hist:
                for nd in (hist[pid].get("outputs") or {}).values():
                    for im_meta in nd.get("images") or []:
                        q = urllib.parse.urlencode(
                            {
                                "filename": im_meta["filename"],
                                "subfolder": im_meta.get("subfolder", ""),
                                "type": im_meta.get("type", "output"),
                            }
                        )
                        out_raw = opener.open(f"{base}/view?{q}", timeout=20).read()
                        out_buf = io.BytesIO()
                        Image.open(io.BytesIO(out_raw)).convert("RGB").resize(
                            (384, 384), Image.Resampling.LANCZOS
                        ).save(out_buf, format="JPEG", quality=93, optimize=True)
                        (self.avatars_dir / f"{safe_id}_icon.jpg").write_bytes(out_buf.getvalue())
                        fresh = next(x for x in self.list_avatars() if x["id"] == safe_id)
                        return fresh
            time.sleep(0.7)
        raise ValueError("生成 Q 版头像超时，请确认本机 ComfyUI 队列状态。")

    def read_icon(self, avatar_id: str) -> tuple[bytes, str]:
        """Return a crisp Q-version / head-only square icon (never full-body) for UI slots."""
        safe_id = self._safe_avatar_id(avatar_id)
        cached_icon = self.avatars_dir / f"{safe_id}_icon.jpg"
        if cached_icon.is_file():
            return cached_icon.read_bytes(), "image/jpeg"
        posters_dir = Path(__file__).resolve().parent / "web" / "vendor" / "posters"
        builtin_map = {
            "builtin_elara": posters_dir / "elara_head.jpg",
            "builtin_muse": posters_dir / "muse_head.jpg",
            "builtin_architect": posters_dir / "architect_head.jpg",
        }
        if safe_id in builtin_map and builtin_map[safe_id].is_file():
            return builtin_map[safe_id].read_bytes(), "image/jpeg"
        rig_icon = self.avatars_dir / f"{safe_id}_rig2d" / "icon.jpg"
        if rig_icon.is_file():
            return rig_icon.read_bytes(), "image/jpeg"
        raw, _ = self.read_portrait(safe_id)
        if raw:
            try:
                from PIL import Image

                jpg = make_headshot_icon(Image.open(io.BytesIO(raw)))
                cached_icon.write_bytes(jpg)
                return jpg, "image/jpeg"
            except Exception:  # noqa: BLE001
                pass
        if (posters_dir / "elara_head.jpg").is_file():
            return (posters_dir / "elara_head.jpg").read_bytes(), "image/jpeg"
        return b"", "image/jpeg"

    def delete_avatar(self, avatar_id: str) -> None:
        if not re.fullmatch(r"av_[0-9a-f]{10}", avatar_id):
            raise ValueError("内置与 Developer Hub 托管数字人请在对应来源页管理。")
        for ext in (".json", ".png", ".jpg", ".glb", "_icon.jpg"):
            p = self.avatars_dir / f"{avatar_id}{ext}"
            if p.is_file():
                p.unlink()
        for suf in ("_live2d", "_rig2d"):
            d = self.avatars_dir / f"{avatar_id}{suf}"
            if d.is_dir():
                shutil.rmtree(d, ignore_errors=True)
        if _read_active_id() == avatar_id:
            _write_active_id("builtin_elara")

    def read_live2d_asset(self, avatar_id: str, rel_path: str) -> tuple[bytes, str]:
        if not re.fullmatch(r"av_[0-9a-f]{10}", avatar_id):
            return b"", "application/octet-stream"
        clean = rel_path.replace("\\", "/").lstrip("/")
        if not clean or ".." in clean.split("/"):
            return b"", "application/octet-stream"
        root = (self.avatars_dir / f"{avatar_id}_live2d").resolve()
        fp = (root / clean).resolve()
        if not str(fp).startswith(str(root) + os.sep) or not fp.is_file():
            return b"", "application/octet-stream"
        suf = fp.suffix.lower()
        if suf == ".json":
            mime = "application/json; charset=utf-8"
        elif suf == ".png":
            mime = "image/png"
        elif suf in (".jpg", ".jpeg"):
            mime = "image/jpeg"
        elif suf == ".webp":
            mime = "image/webp"
        else:
            mime = "application/octet-stream"
        return fp.read_bytes(), mime

    def read_model_3d(self, avatar_id: str) -> bytes:
        if avatar_id.startswith("hub_"):
            hid = avatar_id[4:]
            for d in _hub_avatars_dirs():
                fp = d / f"{hid}.glb"
                if fp.is_file():
                    return fp.read_bytes()
        own = self.avatars_dir / f"{avatar_id}.glb"
        if own.is_file():
            return own.read_bytes()
        hub_root = resolve_devhub_root()
        if hub_root is not None:
            default_glb = hub_root / "apps" / "web" / "static" / "elara.glb"
            if default_glb.is_file():
                return default_glb.read_bytes()
        return b""

    def read_portrait(self, avatar_id: str) -> tuple[bytes, str]:
        posters_dir = Path(__file__).resolve().parent / "web" / "vendor" / "posters"
        builtin_map = {
            "builtin_elara": posters_dir / "elara.jpg",
            "builtin_muse": posters_dir / "muse.jpg",
            "builtin_architect": posters_dir / "architect.jpg",
        }
        if avatar_id in builtin_map and builtin_map[avatar_id].is_file():
            return builtin_map[avatar_id].read_bytes(), "image/jpeg"
        if avatar_id.startswith("hub_"):
            hid = avatar_id[4:]
            for d in _hub_avatars_dirs():
                fp = d / f"{hid}.png"
                if fp.is_file():
                    return fp.read_bytes(), "image/png"
        for ext, mime in ((".png", "image/png"), (".jpg", "image/jpeg")):
            fp = self.avatars_dir / f"{avatar_id}{ext}"
            if fp.is_file():
                return fp.read_bytes(), mime
        if WEB_ICON.is_file():
            return WEB_ICON.read_bytes(), "image/png"
        return b"", "image/png"
