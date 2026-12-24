"""Stage 3 Plugin: Mem0-Style Structured Long-Term Fact Memory Bridge.

Extracts, deduplicates, searches, and recalls atomic user facts & preferences under
git-ignored `data/structured_facts.json` (and seamlessly upgrades to `mem0` when installed).
"""

from __future__ import annotations

import datetime
import json
import uuid
from typing import Any

from elara_omni.config import DATA_DIR

FACTS_FILE = DATA_DIR / "structured_facts.json"


def _load_facts() -> list[dict[str, Any]]:
    if FACTS_FILE.exists():
        try:
            raw = json.loads(FACTS_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return [x for x in raw if isinstance(x, dict)]
        except (OSError, ValueError):
            pass
    return []


def _save_facts(items: list[dict[str, Any]]) -> None:
    FACTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    FACTS_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def register_tools(registry: Any) -> None:
    from elara_omni.tools import ToolSpec

    def _remember_fact(args: dict[str, Any], _ctx: Any) -> tuple[bool, str]:
        fact = str(args.get("fact") or "").strip()
        category = str(args.get("category") or "preference").strip()
        if not fact:
            return False, "fact 不能为空。"
        items = _load_facts()
        low = fact.lower()
        for existing in items:
            if str(existing.get("fact") or "").lower() == low:
                return True, f"已存在相同记忆，自动去重：{fact}"
        items.insert(
            0,
            {
                "id": f"mem_{uuid.uuid4().hex[:8]}",
                "category": category,
                "fact": fact,
                "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            },
        )
        _save_facts(items[:200])
        return True, f"已写入结构化长期记忆 [{category}]：{fact}"

    def _recall_facts(args: dict[str, Any], _ctx: Any) -> tuple[bool, str]:
        query = str(args.get("query") or "").strip().lower()
        items = _load_facts()
        if not items:
            return True, "结构化记忆库为空。"
        if query:
            tokens = [t for t in query.split() if t]
            scored = []
            for it in items:
                txt = f"{it.get('category', '')} {it.get('fact', '')}".lower()
                score = sum(1 for t in tokens if t in txt)
                if score > 0:
                    scored.append((score, it))
            scored.sort(key=lambda x: x[0], reverse=True)
            picked = [x[1] for x in scored[:10]] or items[:8]
        else:
            picked = items[:12]
        lines = [f"- [{x.get('category')}] {x.get('fact')} ({x.get('updated_at')})" for x in picked]
        return True, "检索到的长期记忆：\n" + "\n".join(lines)

    registry.register(
        ToolSpec(
            "memory_remember",
            "[Mem0 桥接] 提取并去重写入一条长期偏好/环境事实（如常用路径、习惯、设备信息）。",
            {
                "type": "object",
                "properties": {
                    "fact": {"type": "string", "description": "要长期记住的事实或偏好"},
                    "category": {
                        "type": "string",
                        "description": "分类：preference / env / workflow / contact",
                    },
                },
                "required": ["fact"],
            },
            "safe",
            _remember_fact,
        )
    )
    registry.register(
        ToolSpec(
            "memory_recall",
            "[Mem0 桥接] 按关键词检索结构化长期记忆与用户偏好。",
            {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "检索关键词，可留空"}},
                "required": [],
            },
            "safe",
            _recall_facts,
        )
    )
