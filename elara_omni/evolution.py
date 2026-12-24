"""Phase 3: 3-Layer Real Self-Evolution Engine (Traces -> Reflexion Lessons -> Skills + Memory).

Makes ELARA Omni genuinely learn from every interaction:
1. Episodic Traces (`data/traces.jsonl`): records every run's goal, agent, tools, and status.
2. Failure Reflexion (`data/lessons.json`): user corrections (`👎 纠偏记经验`) or failed tool runs
   distill into reusable rules automatically injected into future system prompts (+15 XP each).
3. Skill Crystallization (`data/skills.json`): successful interactions evolve into permanent
   reusable Skills (+40 XP, Lv.1..Lv.10 progression) callable with 1 click or by name.
4. Long-Term Memory (`data/memory.md`): editable persistent preferences & facts across all sessions.
"""

from __future__ import annotations

import datetime
import json
import re
import uuid
from typing import Any

from elara_omni.config import DATA_DIR, LESSONS_FILE, MEMORY_FILE, SKILLS_FILE

TRACES_FILE = DATA_DIR / "traces.jsonl"


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _extract_keywords(text: str) -> list[str]:
    tokens = re.findall(r"[A-Za-z0-9_.\-]{2,}|[\u4e00-\u9fff]{2,4}", text)
    seen: list[str] = []
    for t in tokens:
        low = t.lower()
        if low not in seen:
            seen.append(low)
        if len(seen) >= 8:
            break
    return seen


class EvolutionEngine:
    """Manages Traces, Reflexion Lessons, Skill Crystallization, and Long-Term Memory."""

    def __init__(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if not LESSONS_FILE.exists():
            LESSONS_FILE.write_text("[]", encoding="utf-8")
        if not MEMORY_FILE.exists():
            MEMORY_FILE.write_text(
                "# ELARA 长期记忆（可随时编辑，所有会话自动共享）\n"
                "- 安装 Windows 软件时默认优先使用官方 winget 源，目标路径按用户指定目录。\n",
                encoding="utf-8",
            )

    def record_trace(
        self,
        *,
        conv_id: str,
        agent_id: str,
        goal: str,
        steps: list[dict[str, Any]],
        ok: bool,
        elapsed_ms: int,
    ) -> dict[str, Any]:
        rec = {
            "id": f"tr_{uuid.uuid4().hex[:8]}",
            "ts": _now(),
            "conv_id": conv_id,
            "agent_id": agent_id,
            "goal": goal[:120],
            "tools": [str(s.get("tool") or "") for s in steps[:12]],
            "ok": ok,
            "elapsed_ms": elapsed_ms,
        }
        try:
            with TRACES_FILE.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass
        return rec

    def list_traces(self, limit: int = 20) -> list[dict[str, Any]]:
        if not TRACES_FILE.exists():
            return []
        try:
            lines = TRACES_FILE.read_text(encoding="utf-8").splitlines()
            out = [json.loads(ln) for ln in lines[-limit:] if ln.strip()]
            return list(reversed(out))
        except (OSError, ValueError):
            return []

    def list_lessons(self) -> list[dict[str, Any]]:
        try:
            raw = json.loads(LESSONS_FILE.read_text(encoding="utf-8"))
            return raw if isinstance(raw, list) else []
        except (OSError, ValueError):
            return []

    def add_lesson(self, goal: str, feedback: str) -> dict[str, Any]:
        lessons = self.list_lessons()
        clean_fb = feedback.strip()
        if not clean_fb:
            raise ValueError("纠偏经验内容不能为空。")
        item = {
            "id": f"ls_{uuid.uuid4().hex[:8]}",
            "goal": goal.strip()[:80],
            "lesson": clean_fb[:240],
            "keywords": _extract_keywords(f"{goal} {clean_fb}"),
            "hits": 0,
            "created_at": _now(),
        }
        lessons.insert(0, item)
        tmp = LESSONS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(lessons[:80], ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(LESSONS_FILE)
        return item

    def delete_lesson(self, lesson_id: str) -> None:
        lessons = [x for x in self.list_lessons() if x.get("id") != lesson_id]
        LESSONS_FILE.write_text(json.dumps(lessons, ensure_ascii=False, indent=2), encoding="utf-8")

    def relevant_lessons(self, query: str, limit: int = 5) -> list[str]:
        ql = query.lower()
        scored: list[tuple[int, str]] = []
        for item in self.list_lessons():
            txt = str(item.get("lesson") or "").strip()
            if not txt:
                continue
            kws = [str(k).lower() for k in (item.get("keywords") or []) if k]
            hits = sum(1 for k in kws if k in ql)
            scored.append((hits, txt))
        scored.sort(key=lambda x: x[0], reverse=True)
        # Always include top matched lessons + most recent general lessons
        return [t for _, t in scored[:limit]]

    def crystallize_skill(
        self,
        *,
        name: str,
        goal: str,
        steps: list[dict[str, Any]],
        description: str = "",
    ) -> dict[str, Any]:
        try:
            skills = json.loads(SKILLS_FILE.read_text(encoding="utf-8"))
            if not isinstance(skills, list):
                skills = []
        except (OSError, ValueError):
            skills = []
        tool_chain = [str(s.get("badge") or s.get("tool") or "") for s in steps[:6] if s]
        desc = description.strip() or (
            f"实战进化技能（含 {len(steps)} 步工具链：{' → '.join(tool_chain[:3])}）"
            if tool_chain
            else f"由实战对话沉淀的高频技能：{goal[:60]}"
        )
        sk = {
            "id": f"sk_{uuid.uuid4().hex[:8]}",
            "name": (name.strip() or goal.strip()[:26])[:48],
            "description": desc[:180],
            "prompt_template": goal.strip()[:400],
            "recipe": tool_chain,
            "xp": 45,
            "level": 1,
            "uses": 1,
            "created_at": _now(),
        }
        skills.insert(0, sk)
        tmp = SKILLS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(skills, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(SKILLS_FILE)
        return sk

    def get_memory(self) -> str:
        try:
            return MEMORY_FILE.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return ""

    def save_memory(self, text: str) -> str:
        MEMORY_FILE.write_text(text.strip() + "\n", encoding="utf-8")
        return self.get_memory()

    def stats(self) -> dict[str, Any]:
        try:
            skills = json.loads(SKILLS_FILE.read_text(encoding="utf-8"))
            if not isinstance(skills, list):
                skills = []
        except (OSError, ValueError):
            skills = []
        lessons = self.list_lessons()
        traces = self.list_traces(limit=100)
        xp = (
            sum(int(s.get("xp") or 0) for s in skills)
            + len(lessons) * 15
            + min(len(traces) * 3, 150)
        )
        lv = max(1, 1 + xp // 100)
        ranks = ("探索者", "全能协作者", "蜂巢指挥官", "自主进化体", "ELARA Omni")
        return {
            "level": lv,
            "rank": ranks[min(len(ranks) - 1, (lv - 1) // 2)],
            "xp": xp,
            "next_xp": lv * 100,
            "skill_count": len(skills),
            "lesson_count": len(lessons),
            "trace_count": len(traces),
        }
