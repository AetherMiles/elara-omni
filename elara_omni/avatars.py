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
import re
import shutil
import uuid
import zipfile
from pathlib import Path
from typing import Any

from elara_omni.config import DATA_DIR, resolve_devhub_root

AVATARS_DIR = DATA_DIR / "avatars"
ACTIVE_FILE = DATA_DIR / "active_avatar.json"
WEB_ICON = Path(__file__).resolve().parent / "web" / "elara-icon.png"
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
        model_3d_b64: str = "",
        live2d_zip_b64: str = "",
        tags: list[str] | None = None,
        make_active: bool = True,
    ) -> dict[str, Any]:
        clean_name = name.strip()
        if not 1 <= len(clean_name) <= 60:
            raise ValueError("请填写数字人名称（1–60 字）。")
        aid = f"av_{uuid.uuid4().hex[:10]}"
        if portrait_b64.strip():
            raw_b64 = portrait_b64.strip()
            ext = ".jpg" if "image/jpeg" in raw_b64[:40] else ".png"
            if raw_b64.startswith("data:") and "," in raw_b64:
                raw_b64 = raw_b64.split(",", 1)[1].strip()
            raw_bytes = base64.b64decode(raw_b64, validate=False)
            if len(raw_bytes) > 12 * 1024 * 1024:
                raise ValueError("数字人形象图片不能超过 12 MB。")
            (self.avatars_dir / f"{aid}{ext}").write_bytes(raw_bytes)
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
        if make_active:
            _write_active_id(aid)
        return next(x for x in self.list_avatars() if x["id"] == aid)

    def delete_avatar(self, avatar_id: str) -> None:
        if not re.fullmatch(r"av_[0-9a-f]{10}", avatar_id):
            raise ValueError("内置与 Developer Hub 托管数字人请在对应来源页管理。")
        for ext in (".json", ".png", ".jpg", ".glb"):
            p = self.avatars_dir / f"{avatar_id}{ext}"
            if p.is_file():
                p.unlink()
        l2d_dir = self.avatars_dir / f"{avatar_id}_live2d"
        if l2d_dir.is_dir():
            shutil.rmtree(l2d_dir, ignore_errors=True)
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
