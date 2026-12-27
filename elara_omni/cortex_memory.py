"""ELARA Cortex — 4-Layer Global Memory Compression & Deep Personal Understanding Engine.

Architecture inspired by Letta/MemGPT (Core Profile), Mem0 (ADD/UPDATE/SUPERSEDE consolidation),
Graphiti (temporal validity), and Cognee (cross-session distillation):
  L1: Core User Profile (`data/cortex_profile.json`) — compact (~500 chars) living understanding
      of user's identity, preferences, active projects, tech stack, style, and hard boundaries.
  L2: Typed Temporal Facts (`data/cortex_facts.json`) — deduplicated structured facts with
      automatic conflict superseding & secret redaction guard.
  L3: Auto + Manual Global Conversation Compactor — distills raw multi-session chat history +
      memory.md into dense L1/L2 knowledge, compressing token footprint by ~70–85%.
  L4: Omni <-> Developer Hub Bidirectional Memory Federation — reads verified Developer Hub
      active MemoryEntry items and formats distilled memories for Hub APR approval handoff.
"""

from __future__ import annotations

import datetime
import json
import re
import threading
import uuid
from pathlib import Path
from typing import Any

from elara_omni.config import DATA_DIR

PROFILE_FILE = DATA_DIR / "cortex_profile.json"
FACTS_FILE = DATA_DIR / "cortex_facts.json"

SECRET_TOKENS = (
    "sk-",
    "password",
    "密码",
    "token",
    "secret",
    "密钥",
    "验证码",
    "银行卡",
    "bearer ",
)
VALID_CATEGORIES = ("identity", "preference", "project", "routine", "boundary", "skill")

DEFAULT_PROFILE: dict[str, Any] = {
    "identity": "",
    "preferences": "",
    "active_projects": "",
    "tech_stack": "",
    "communication_style": "简洁直接、先给结论、审美克制高级",
    "boundaries": "不泄露密钥或隐私、重要改动先确认",
    "summary": "",
    "auto_compress": True,
    "compress_every_turns": 12,
    "turns_since_compress": 0,
    "version": 1,
    "last_compressed_at": "",
    "last_stats": {
        "before_chars": 0,
        "after_chars": 0,
        "ratio_pct": 0,
        "added": 0,
        "superseded": 0,
        "source_convs": 0,
    },
}


def _now_iso() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")


def _contains_secret(text: str) -> bool:
    low = (text or "").lower()
    return any(tok in low for tok in SECRET_TOKENS)


def _keywords(text: str) -> set[str]:
    toks: set[str] = {t.lower() for t in re.findall(r"[A-Za-z0-9_.\-]{2,}", text or "")}
    for seg in re.findall(r"[\u4e00-\u9fff]{2,}", text or ""):
        for i in range(len(seg) - 1):
            toks.add(seg[i : i + 2])
    return toks


def _extract_json_block(raw: str) -> dict[str, Any] | None:
    s = (raw or "").strip()
    if not s:
        return None
    m = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", s)
    cand = m.group(1) if m else s
    start = cand.find("{")
    end = cand.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(cand[start : end + 1])
        return obj if isinstance(obj, dict) else None
    except ValueError:
        return None


class CortexMemory:
    """4-layer personal memory store with auto & manual global conversation compression."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._dir = data_dir or DATA_DIR
        self._dir.mkdir(parents=True, exist_ok=True)
        self._profile_path = self._dir / "cortex_profile.json"
        self._facts_path = self._dir / "cortex_facts.json"
        self._lock = threading.Lock()
        self._compressing = False

    def get_profile(self) -> dict[str, Any]:
        with self._lock:
            out = dict(DEFAULT_PROFILE)
            if self._profile_path.is_file():
                try:
                    raw = json.loads(self._profile_path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        out.update(raw)
                except (OSError, ValueError):
                    pass
            return out

    def save_profile(self, patch: dict[str, Any]) -> dict[str, Any]:
        cur = self.get_profile()
        str_fields = (
            "identity",
            "preferences",
            "active_projects",
            "tech_stack",
            "communication_style",
            "boundaries",
            "summary",
        )
        for k in str_fields:
            if k in patch and patch[k] is not None:
                val = str(patch[k]).strip()[:400]
                if not _contains_secret(val):
                    cur[k] = val
        if "auto_compress" in patch:
            cur["auto_compress"] = bool(patch["auto_compress"])
        if "compress_every_turns" in patch:
            try:
                cur["compress_every_turns"] = max(4, min(60, int(patch["compress_every_turns"])))
            except (TypeError, ValueError):
                pass
        if "turns_since_compress" in patch:
            cur["turns_since_compress"] = max(0, int(patch["turns_since_compress"]))
        if "last_compressed_at" in patch:
            cur["last_compressed_at"] = str(patch["last_compressed_at"])
        if "last_stats" in patch and isinstance(patch["last_stats"], dict):
            cur["last_stats"] = patch["last_stats"]
        cur["version"] = int(cur.get("version") or 1) + (
            1 if any(k in patch for k in str_fields) else 0
        )
        with self._lock:
            tmp = self._profile_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self._profile_path)
        return cur

    def list_facts(self, *, include_superseded: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            if not self._facts_path.is_file():
                return []
            try:
                raw = json.loads(self._facts_path.read_text(encoding="utf-8"))
                items = [x for x in raw if isinstance(x, dict)] if isinstance(raw, list) else []
            except (OSError, ValueError):
                return []
        if include_superseded:
            return items
        return [x for x in items if x.get("status", "active") == "active"]

    def _write_facts(self, items: list[dict[str, Any]]) -> None:
        with self._lock:
            tmp = self._facts_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(items[:160], ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self._facts_path)

    def upsert_fact(
        self,
        content: str,
        *,
        category: str = "preference",
        source: str = "manual",
        confidence: float = 0.9,
    ) -> tuple[dict[str, Any] | None, str]:
        """Mem0 + Graphiti style upsert: deduplicate exact hits & supersede conflicting facts."""
        clean = content.strip().lstrip("-•* ").strip()[:220]
        if len(clean) < 4 or _contains_secret(clean):
            return None, "skipped"
        cat = category if category in VALID_CATEGORIES else "preference"
        all_items = self.list_facts(include_superseded=True)
        low = clean.lower()
        for it in all_items:
            if it.get("status", "active") != "active":
                continue
            ex = str(it.get("content") or "").strip().lower()
            if ex == low or (len(ex) >= 8 and (low in ex or ex in low)):
                it["updated_at"] = _now_iso()
                self._write_facts(all_items)
                return it, "duplicate"

        new_kws = _keywords(clean)
        superseded_id = ""
        if new_kws:
            for it in all_items:
                if it.get("status", "active") != "active" or it.get("category") != cat:
                    continue
                overlap = len(new_kws & _keywords(str(it.get("content") or "")))
                if overlap >= 5:
                    it["status"] = "superseded"
                    it["updated_at"] = _now_iso()
                    superseded_id = str(it.get("id") or "")
                    break

        rec = {
            "id": f"cf_{uuid.uuid4().hex[:8]}",
            "category": cat,
            "content": clean,
            "status": "active",
            "supersedes": superseded_id,
            "source": source[:40],
            "confidence": round(max(0.1, min(1.0, float(confidence))), 2),
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
        }
        all_items.insert(0, rec)
        self._write_facts(all_items)
        return rec, ("superseded" if superseded_id else "added")

    def delete_fact(self, fact_id: str) -> bool:
        items = self.list_facts(include_superseded=True)
        nxt = [x for x in items if x.get("id") != fact_id]
        if len(nxt) == len(items):
            return False
        self._write_facts(nxt)
        return True

    def build_prompt_context(
        self, *, devhub_memories: list[dict[str, Any]] | None = None
    ) -> str:
        """Render compact L1 Profile + L2 facts + L4 DevHub memories for system prompt."""
        prof = self.get_profile()
        lines: list[str] = []
        field_labels = (
            ("identity", "身份背景"),
            ("active_projects", "当前重点项目"),
            ("tech_stack", "技术栈与设备"),
            ("preferences", "偏好与审美"),
            ("communication_style", "沟通风格"),
            ("boundaries", "明确忌讳"),
            ("summary", "综合理解"),
        )
        for key, lbl in field_labels:
            val = str(prof.get(key) or "").strip()
            if val:
                lines.append(f"- {lbl}：{val}")
        facts = self.list_facts()[:10]
        if facts:
            lines.append("已沉淀结构化记忆：")
            for f in facts:
                lines.append(f"  · [{f.get('category', 'preference')}] {f.get('content', '')}")
        if devhub_memories:
            lines.append("Developer Hub 已审批正式记忆：")
            for dm in devhub_memories[:6]:
                snippet = str(dm.get("content") or "").strip().replace("\n", " ")[:120]
                lines.append(f"  · [{dm.get('scope', 'global')}] {dm.get('key', '')}: {snippet}")
        if not lines:
            return ""
        return "\n[ELARA Cortex 全局深度理解画像]\n" + "\n".join(lines)[:1600]

    def _heuristic_distill(
        self, raw_user_lines: list[str], existing_mem_lines: list[str]
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        """Offline zero-LLM deterministic extractor & deduplicator fallback."""
        facts_found: list[tuple[str, str]] = []
        seen_low: set[str] = set()
        for ln in [*existing_mem_lines, *raw_user_lines]:
            clean = ln.strip().lstrip("-•* ").strip()
            if len(clean) < 6 or len(clean) > 140 or _contains_secret(clean):
                continue
            low = clean.lower()
            if low in seen_low:
                continue
            cat = ""
            pref_kws = ("喜欢", "偏好", "习惯", "风格", "不要太", "简洁", "优雅", "极简")
            proj_kws = ("项目", "仓库", "Developer Hub", "ELARA", "Android", "数字人")
            if any(k in clean for k in pref_kws):
                cat = "preference"
            elif any(k in clean for k in ("不要", "禁止", "别再", "不要改")):
                cat = "boundary"
            elif any(k in clean for k in proj_kws):
                cat = "project"
            elif any(k in clean for k in ("每天", "每周", "晚上", "上课", "提醒")):
                cat = "routine"
            elif ln in existing_mem_lines:
                cat = "preference"
            if cat:
                seen_low.add(low)
                facts_found.append((cat, clean))
            if len(facts_found) >= 18:
                break
        return {}, facts_found

    def compress_global_memory(
        self,
        engine: Any,
        *,
        conv_limit: int = 10,
        trigger: str = "manual",
        devhub_memories: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Distill recent conversations + memory.md + DevHub memories into compact L1/L2 cortex."""
        if self._compressing:
            return {"ok": False, "error": "后台记忆压缩正在进行中，请稍候。"}
        self._compressing = True
        try:
            convs = engine.store.list_conversations(limit=conv_limit)
            raw_turns: list[str] = []
            user_only: list[str] = []
            before_chars = 0
            used_convs = 0
            for c in convs:
                msgs = engine.store.list_messages(c["id"], limit=16)
                if not msgs:
                    continue
                used_convs += 1
                for m in msgs:
                    txt = str(m.get("content") or "").strip()
                    if not txt or _contains_secret(txt):
                        continue
                    before_chars += len(txt)
                    role = "用户" if m.get("role") == "user" else "助手"
                    clipped = txt.replace("\n", " ")[:240]
                    raw_turns.append(f"{role}: {clipped}")
                    if m.get("role") == "user":
                        user_only.append(clipped)

            mem_md = engine.evolution.get_memory()
            before_chars += len(mem_md)
            existing_mem_lines = [
                ln.lstrip("-•* ").strip()
                for ln in mem_md.splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]

            prof = self.get_profile()
            profile_patch: dict[str, Any] = {}
            extracted_facts: list[tuple[str, str]] = []
            used_llm = False

            # Try LLM-powered deep personal understanding distillation first (if channel has auth)
            try:
                from elara_omni.providers import call_channel

                ch_raw = engine.channels.get_active()
                eff_ch, eff_hdrs, _ = engine.resolve_effective_channel(ch_raw)
                has_auth = eff_ch.kind == "ollama" or bool(eff_ch.api_key.strip()) or bool(eff_hdrs)
                if has_auth and (raw_turns or existing_mem_lines):
                    prof_keys = (
                        "identity",
                        "preferences",
                        "active_projects",
                        "tech_stack",
                        "communication_style",
                        "boundaries",
                        "summary",
                    )
                    prof_json = json.dumps(
                        {k: prof.get(k, "") for k in prof_keys}, ensure_ascii=False
                    )
                    digest_input = (
                        f"[当前已有核心画像]\n{prof_json}\n\n"
                        "[现有 memory.md]\n" + "\n".join(existing_mem_lines[:24]) + "\n\n"
                        f"[近期跨会话对话摘录（共 {used_convs} 个对话）]\n"
                        + "\n".join(raw_turns[-45:])
                    )[:8500]
                    sys_p = (
                        "你是 ELARA Cortex 全局记忆压缩引擎（Letta Profile + Mem0 去重）。"
                        "请阅读近期跨会话对话与已有记忆，提炼长期有效的个人画像与去重原子事实。"
                        "严禁包含任何 API Key、密码、Token、临时报错堆栈或一次性闲聊。"
                        "请严格只输出 JSON（不要多余解释）：\n"
                        '{"profile":{"identity":"一句话身份/领域","preferences":"审美与偏好",'
                        '"active_projects":"近期核心项目与目标","tech_stack":"系统/设备/技术栈",'
                        '"communication_style":"偏好的回答风格","boundaries":"明确忌讳与红线",'
                        '"summary":"2句话总结怎样才能真正懂 TA 并配合好 TA"},'
                        '"facts":[{"category":"identity|preference|project|routine|boundary|skill",'
                        '"content":"精炼原子事实（12-60字）"}]}'
                    )
                    resp = call_channel(
                        eff_ch,
                        sys_p,
                        [{"role": "user", "content": digest_input}],
                        [],
                        extra_headers=eff_hdrs,
                        thinking_effort="off",
                    )
                    parsed = _extract_json_block(resp.text) if not resp.error else None
                    if parsed:
                        used_llm = True
                        if isinstance(parsed.get("profile"), dict):
                            profile_patch = parsed["profile"]
                        for it in (parsed.get("facts") or [])[:16]:
                            if isinstance(it, dict) and it.get("content"):
                                extracted_facts.append(
                                    (str(it.get("category") or "preference"), str(it["content"]))
                                )
            except Exception:  # noqa: BLE001
                pass

            if not used_llm:
                profile_patch, extracted_facts = self._heuristic_distill(
                    user_only, existing_mem_lines
                )

            added = 0
            superseded = 0
            for cat, content in extracted_facts:
                _, act = self.upsert_fact(
                    content,
                    category=cat,
                    source=f"compress:{trigger}",
                    confidence=0.92 if used_llm else 0.72,
                )
                if act == "added":
                    added += 1
                elif act == "superseded":
                    superseded += 1

            # Compact memory.md cleanly from deduplicated active facts (removing duplicates/bloat)
            active_facts = self.list_facts()
            compact_lines = ["# ELARA 长期记忆（已由 Cortex 全局压缩去重，可随时编辑）"]
            for f in active_facts[:32]:
                compact_lines.append(f"- [{f['category']}] {f['content']}")
            if len(compact_lines) > 1:
                compacted_md = "\n".join(compact_lines)
                engine.evolution.save_memory(compacted_md)
            else:
                compacted_md = mem_md

            after_chars = len(compacted_md) + sum(
                len(str(profile_patch.get(k) or prof.get(k) or ""))
                for k in (
                    "identity",
                    "preferences",
                    "active_projects",
                    "tech_stack",
                    "communication_style",
                    "boundaries",
                    "summary",
                )
            )
            ratio = (
                max(0, min(99, round((1.0 - after_chars / before_chars) * 100)))
                if before_chars > 0
                else 0
            )
            stats = {
                "before_chars": before_chars,
                "after_chars": after_chars,
                "ratio_pct": ratio,
                "added": added,
                "superseded": superseded,
                "source_convs": used_convs,
                "used_llm": used_llm,
                "trigger": trigger,
            }
            profile_patch["turns_since_compress"] = 0
            profile_patch["last_compressed_at"] = _now_iso()
            profile_patch["last_stats"] = stats
            updated_prof = self.save_profile(profile_patch)
            snap = self.snapshot(devhub_memories=devhub_memories)
            return {
                "ok": True,
                "profile": updated_prof,
                "facts": snap["facts"],
                "devhub_memories": devhub_memories or [],
                "memory_md": engine.evolution.get_memory(),
                "stats": stats,
                "snapshot": snap,
            }
        finally:
            self._compressing = False

    def note_completed_turn(self, engine: Any) -> None:
        """Auto-trigger background global memory distillation every N turns when enabled."""
        prof = self.get_profile()
        nxt = int(prof.get("turns_since_compress") or 0) + 1
        every = max(4, int(prof.get("compress_every_turns") or 12))
        self.save_profile({"turns_since_compress": nxt})
        if prof.get("auto_compress", True) and nxt >= every and not self._compressing:
            threading.Thread(
                target=self.compress_global_memory,
                args=(engine,),
                kwargs={"trigger": "auto"},
                name="elara-cortex-auto-compress",
                daemon=True,
            ).start()

    def snapshot(self, *, devhub_memories: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        all_f = self.list_facts(include_superseded=True)
        active = [x for x in all_f if x.get("status", "active") == "active"]
        sup = [x for x in all_f if x.get("status") == "superseded"]
        return {
            "profile": self.get_profile(),
            "facts": active,
            "active_count": len(active),
            "superseded_count": len(sup),
            "devhub_memories": devhub_memories or [],
            "prompt_preview": self.build_prompt_context(devhub_memories=devhub_memories),
            "compressing": self._compressing,
        }
