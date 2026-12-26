"""Bidirectional Phone <-> PC File Transfer Box & Non-Destructive Brain Sync."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elara_omni.config import DATA_DIR

if TYPE_CHECKING:
    from elara_omni.engine import OmniEngine

TRANSFER_DIR = DATA_DIR / "transfer_box"
MAX_TRANSFER_BYTES = 64 * 1024 * 1024
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._\-\u4e00-\u9fff ()（）\[\]]+")


def sanitize_filename(raw: str) -> str:
    name = Path(str(raw or "file.bin")).name.strip()
    name = _SAFE_NAME_RE.sub("_", name).strip("._ ")
    if not name:
        return "elara_file.bin"
    return name[:120]


class TransferHub:
    """Stores shared PC <-> Phone files safely inside DATA_DIR/transfer_box."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or TRANSFER_DIR
        self.index_file = self.root / "index.json"
        self._lock = threading.Lock()

    def _load(self) -> list[dict[str, Any]]:
        if not self.index_file.is_file():
            return []
        try:
            raw = json.loads(self.index_file.read_text(encoding="utf-8"))
            return raw if isinstance(raw, list) else []
        except (OSError, ValueError):
            return []

    def _save(self, items: list[dict[str, Any]]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.index_file.write_text(
            json.dumps(items[:80], ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def list_items(self) -> list[dict[str, Any]]:
        with self._lock:
            items = self._load()
            alive = [it for it in items if (self.root / str(it.get("stored") or "")).is_file()]
            if len(alive) != len(items):
                self._save(alive)
            return alive

    def save_bytes(
        self, filename: str, data: bytes, *, sender: str = "pc", note: str = ""
    ) -> dict[str, Any]:
        if not data:
            raise ValueError("文件内容为空")
        if len(data) > MAX_TRANSFER_BYTES:
            raise ValueError("单文件大小不能超过 64 MB")
        safe = sanitize_filename(filename)
        tid = f"tr_{uuid.uuid4().hex[:10]}"
        stored = f"{tid}_{safe}"
        self.root.mkdir(parents=True, exist_ok=True)
        dest = self.root / stored
        dest.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        item: dict[str, Any] = {
            "id": tid,
            "filename": safe,
            "stored": stored,
            "size_bytes": len(data),
            "sha256": digest,
            "sender": "phone" if sender == "phone" else "pc",
            "note": str(note or "")[:200],
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        with self._lock:
            items = self._load()
            items.insert(0, item)
            self._save(items)
        return item

    def get_file(self, tid: str) -> tuple[Path | None, dict[str, Any] | None]:
        with self._lock:
            item = next((it for it in self._load() if it.get("id") == tid), None)
        if not item:
            return None, None
        fp = self.root / str(item.get("stored") or "")
        if not fp.is_file():
            return None, None
        return fp, item

    def delete_item(self, tid: str) -> bool:
        with self._lock:
            items = self._load()
            target = next((it for it in items if it.get("id") == tid), None)
            if not target:
                return False
            fp = self.root / str(target.get("stored") or "")
            fp.unlink(missing_ok=True)
            self._save([it for it in items if it.get("id") != tid])
            return True


def merge_brain_payload(engine: OmniEngine, payload: dict[str, Any]) -> dict[str, Any]:
    """Non-destructively merge Phone and PC memory.md, skills & lessons."""
    pc_mem = engine.evolution.get_memory()
    ph_mem = str(payload.get("memory") or "")
    pc_lines = [ln.rstrip() for ln in pc_mem.splitlines() if ln.strip()]
    seen_lines = {ln.strip() for ln in pc_lines}
    added_mem = 0
    for ln in ph_mem.splitlines():
        clean = ln.strip()
        if clean and clean not in seen_lines:
            pc_lines.append(ln.rstrip())
            seen_lines.add(clean)
            added_mem += 1
    merged_mem = "\n".join(pc_lines)
    if added_mem > 0:
        engine.evolution.save_memory(merged_mem)

    existing_skills = engine.store.list_skills()
    skill_names = {str(s.get("name") or "").strip().lower() for s in existing_skills}
    added_skills = 0
    for sk in payload.get("skills") or []:
        if not isinstance(sk, dict):
            continue
        nm = str(sk.get("name") or "").strip()
        if nm and nm.lower() not in skill_names:
            engine.store.add_skill(
                nm,
                str(sk.get("description") or ""),
                str(sk.get("prompt_template") or ""),
            )
            skill_names.add(nm.lower())
            added_skills += 1

    existing_lessons = engine.evolution.list_lessons()
    lesson_texts = {str(ls.get("lesson") or "").strip() for ls in existing_lessons}
    added_lessons = 0
    for ls in payload.get("lessons") or []:
        if not isinstance(ls, dict):
            continue
        txt = str(ls.get("lesson") or "").strip()
        if txt and txt not in lesson_texts:
            engine.evolution.add_lesson(str(ls.get("goal") or "手机同步"), txt)
            lesson_texts.add(txt)
            added_lessons += 1

    existing_plans = engine.store.list_plans()
    plan_titles = {str(p.get("title") or "").strip().lower() for p in existing_plans}
    added_plans = 0
    for pl in payload.get("plans") or []:
        if not isinstance(pl, dict):
            continue
        t = str(pl.get("title") or "").strip()
        if t and t.lower() not in plan_titles:
            created = engine.store.add_plan(t, notes=str(pl.get("notes") or ""))
            if pl.get("status") == "done":
                engine.store.update_plan(str(created["id"]), status="done")
            plan_titles.add(t.lower())
            added_plans += 1

    return {
        "ok": True,
        "added_memories": added_mem,
        "added_skills": added_skills,
        "added_lessons": added_lessons,
        "added_plans": added_plans,
        "memory": engine.evolution.get_memory(),
        "skills": engine.store.list_skills(),
        "lessons": engine.evolution.list_lessons(),
        "plans": engine.store.list_plans(),
    }


TRANSFER_HUB = TransferHub()
