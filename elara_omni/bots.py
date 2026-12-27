"""Persistent Specialized Bot Registry (`data/bots.json`) for ELARA Omni.

Each Bot owns:
- its own name, Q-version avatar (`avatar_id` / `icon_url`),
- its goal category & specialized persona prompt,
- its preferred execution engine (`agent_id`, e.g. `elara`, `workbuddy`, `dsh`, `opencode`),
- its workspace path & dedicated conversation thread (`conv_id`).
"""

from __future__ import annotations

import datetime
import json
import threading
import uuid
from pathlib import Path
from typing import Any

from elara_omni.config import DATA_DIR

BOTS_FILE = DATA_DIR / "bots.json"

BOT_TEMPLATES: dict[str, dict[str, Any]] = {
    "work": {
        "key": "work",
        "label": "工作上的事（代码、周报）",
        "default_name": "研发与周报 Bot",
        "default_role": "工程开发与文档交付助手",
        "default_avatar_id": "builtin_architect",
        "default_icon": "/vendor/posters/architect_head.jpg?v=2",
        "persona_prompt": (
            "你是用户的专属研发与工作交付 Bot。擅长排查代码缺陷、重构模块、运行单测验证、"
            "汇总 Git 变更和撰写结构化周报。回答直接给结论、代码差异与验证结果。"
        ),
    },
    "radar": {
        "key": "radar",
        "label": "盯动态（项目、行情）",
        "default_name": "前沿情报 Bot",
        "default_role": "项目动态与热点追踪官",
        "default_avatar_id": "builtin_elara",
        "default_icon": "/vendor/posters/elara_head.jpg?v=2",
        "persona_prompt": (
            "你是用户的专属情报与动态追踪 Bot。擅长联网检索 AI/开源仓库更新、项目进度、"
            "行业趋势与关键数据变化，每次输出先给 3–5 条高价值摘要与建议动作。"
        ),
    },
    "daily": {
        "key": "daily",
        "label": "日常安排和提醒（日程、邮件）",
        "default_name": "日程管家 Bot",
        "default_role": "个人日程与提醒伴侣",
        "default_avatar_id": "builtin_muse",
        "default_icon": "/vendor/posters/muse_head.jpg?v=2",
        "persona_prompt": (
            "你是用户的专属日程管家与提醒 Bot。擅长把口语安排整理为可执行的时间块、"
            "提醒事项与每日收尾复盘，温柔细致、主动发现时间冲突并给出最优排程建议。"
        ),
    },
    "chat": {
        "key": "chat",
        "label": "先随便聊聊",
        "default_name": "灵感随聊 Bot",
        "default_role": "自由思考与日常陪伴伙伴",
        "default_avatar_id": "builtin_elara",
        "default_icon": "/vendor/posters/elara_head.jpg?v=2",
        "persona_prompt": (
            "你是用户的专属灵感随聊与陪伴 Bot。沟通自然轻松、记性好、反应快，"
            "既能陪聊解闷和头脑风暴，也能在需要时随时帮用户查资料或操作设备。"
        ),
    },
}


def _now_iso() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")


class BotStore:
    """Thread-safe JSON persistence for specialized Bots under git-ignored `data/`."""

    def __init__(self, path: Path = BOTS_FILE) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return [dict(x) for x in raw if isinstance(x, dict) and x.get("id")]
        except (OSError, ValueError):
            pass
        return []

    def _save(self, items: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def list_bots(self) -> list[dict[str, Any]]:
        with self._lock:
            items = self._load()
        items.sort(
            key=lambda x: str(x.get("updated_at") or x.get("created_at") or ""),
            reverse=True,
        )
        return items

    def get_bot(self, bot_id: str) -> dict[str, Any] | None:
        bid = str(bot_id or "").strip()
        if not bid:
            return None
        with self._lock:
            return next((x for x in self._load() if x.get("id") == bid), None)

    def find_by_conv(self, conv_id: str) -> dict[str, Any] | None:
        cid = str(conv_id or "").strip()
        if not cid:
            return None
        with self._lock:
            return next((x for x in self._load() if x.get("conv_id") == cid), None)

    def create_bot(
        self,
        *,
        name: str = "",
        goal_category: str = "work",
        custom_goal: str = "",
        role: str = "",
        persona_prompt: str = "",
        avatar_id: str = "",
        icon_url: str = "",
        agent_id: str = "elara",
        workspace: str = "",
        conv_id: str = "",
    ) -> dict[str, Any]:
        tpl = BOT_TEMPLATES.get(goal_category, BOT_TEMPLATES["chat"])
        clean_name = name.strip()[:40] or (
            custom_goal.strip()[:16] + " Bot" if custom_goal.strip() else str(tpl["default_name"])
        )
        clean_role = role.strip()[:60] or str(tpl["default_role"])
        clean_persona = persona_prompt.strip()[:1000]
        if not clean_persona:
            base_p = str(tpl["persona_prompt"])
            if custom_goal.strip():
                clean_persona = f"{base_p}\n用户明确交付的首要目标：{custom_goal.strip()[:260]}"
            else:
                clean_persona = base_p
        now = _now_iso()
        rec: dict[str, Any] = {
            "id": f"bot_{uuid.uuid4().hex[:10]}",
            "name": clean_name,
            "goal_category": goal_category if goal_category in BOT_TEMPLATES else "custom",
            "goal_summary": custom_goal.strip()[:120] or str(tpl["label"]),
            "role": clean_role,
            "persona_prompt": clean_persona,
            "avatar_id": avatar_id.strip() or str(tpl["default_avatar_id"]),
            "icon_url": icon_url.strip() or str(tpl["default_icon"]),
            "agent_id": agent_id.strip() or "elara",
            "workspace": workspace.strip(),
            "conv_id": conv_id.strip(),
            "created_at": now,
            "updated_at": now,
        }
        with self._lock:
            items = self._load()
            items.insert(0, rec)
            self._save(items)
        return rec

    def update_bot(self, bot_id: str, **patch: Any) -> dict[str, Any] | None:
        bid = str(bot_id or "").strip()
        allowed = {
            "name",
            "role",
            "persona_prompt",
            "avatar_id",
            "icon_url",
            "agent_id",
            "workspace",
            "conv_id",
            "goal_summary",
        }
        with self._lock:
            items = self._load()
            found: dict[str, Any] | None = None
            for it in items:
                if it.get("id") == bid:
                    for k, v in patch.items():
                        if k in allowed and v is not None:
                            it[k] = str(v).strip()
                    it["updated_at"] = _now_iso()
                    found = dict(it)
                    break
            if found is not None:
                self._save(items)
        return found

    def delete_bot(self, bot_id: str) -> bool:
        bid = str(bot_id or "").strip()
        with self._lock:
            items = self._load()
            nxt = [x for x in items if x.get("id") != bid]
            if len(nxt) == len(items):
                return False
            self._save(nxt)
            return True
