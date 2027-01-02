"""SQLite persistence for Conversations, Process Steps, Artifacts, Tasks, Plans & Evolution."""

from __future__ import annotations

import contextlib
import datetime
import io
import json
import sqlite3
import threading
import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from elara_omni.config import DATA_DIR, LESSONS_FILE, SKILLS_FILE

DB_PATH = DATA_DIR / "elara_omni.sqlite3"


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


class OmniStore:
    """Thread-safe SQLite store backing DSH-Go-style conversations, tasks, plans & skills."""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()
        self._ensure_skills()

    @contextlib.contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        c = sqlite3.connect(str(self.db_path), timeout=15.0)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA busy_timeout=15000")
        try:
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def _init_db(self) -> None:
        with self._lock, self._conn() as c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS agent_trials (
                    agent_id TEXT NOT NULL, created_at TEXT NOT NULL, report TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS trials_by_agent ON agent_trials(agent_id);
                CREATE TABLE IF NOT EXISTS runtime_state (
                    profile TEXT PRIMARY KEY, state TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hive_recipes (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, method TEXT NOT NULL,
                    version INTEGER NOT NULL, origin TEXT NOT NULL, score INTEGER,
                    uses INTEGER NOT NULL DEFAULT 0, passed INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL, UNIQUE(name, version)
                );
                CREATE TABLE IF NOT EXISTS hive_runs (
                    conv_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    snapshot TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    agent_id TEXT NOT NULL DEFAULT 'elara',
                    workspace TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'idle',
                    unread INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    conv_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL DEFAULT '',
                    steps_json TEXT NOT NULL DEFAULT '[]',
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS artifacts (
                    id TEXT PRIMARY KEY,
                    conv_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    path TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'file',
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS plans (
                    id TEXT PRIMARY KEY,
                    conv_id TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'todo',
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS background_tasks (
                    id TEXT PRIMARY KEY,
                    conv_id TEXT NOT NULL DEFAULT '',
                    agent_id TEXT NOT NULL DEFAULT 'elara',
                    title TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'running',
                    output TEXT NOT NULL DEFAULT '',
                    started_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conv_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_convs_updated ON conversations(updated_at DESC);
                """
            )

    # ── Conversations ──

    def create_conversation(
        self, title: str = "新对话", agent_id: str = "elara", workspace: str = ""
    ) -> dict[str, Any]:
        cid = f"c_{uuid.uuid4().hex[:10]}"
        now = _now()
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO conversations"
                "(id,title,agent_id,workspace,status,unread,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (cid, title[:60], agent_id, workspace, "idle", 0, now, now),
            )
        return self.get_conversation(cid) or {}

    def get_conversation(self, conv_id: str) -> dict[str, Any] | None:
        with self._lock, self._conn() as c:
            row = c.execute("SELECT * FROM conversations WHERE id=?", (conv_id,)).fetchone()
            return dict(row) if row else None

    def list_conversations(
        self, *, status: str = "all", agent_id: str = "", query: str = "", limit: int = 60
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM conversations WHERE 1=1"
        params: list[Any] = []
        if status == "running":
            sql += " AND status='running'"
        elif status == "pending_approval":
            sql += " AND status='pending_approval'"
        elif status == "unread":
            sql += " AND unread=1"
        if agent_id:
            sql += " AND agent_id=?"
            params.append(agent_id)
        if query.strip():
            sql += " AND title LIKE ?"
            params.append(f"%{query.strip()}%")
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)
        with self._lock, self._conn() as c:
            return [dict(r) for r in c.execute(sql, params).fetchall()]

    def update_conversation(
        self,
        conv_id: str,
        *,
        title: str | None = None,
        agent_id: str | None = None,
        workspace: str | None = None,
        status: str | None = None,
        unread: int | None = None,
    ) -> None:
        fields: list[str] = ["updated_at=?"]
        vals: list[Any] = [_now()]
        if title is not None:
            fields.append("title=?")
            vals.append(title[:60])
        if agent_id is not None:
            fields.append("agent_id=?")
            vals.append(agent_id)
        if workspace is not None:
            fields.append("workspace=?")
            vals.append(workspace)
        if status is not None:
            fields.append("status=?")
            vals.append(status)
        if unread is not None:
            fields.append("unread=?")
            vals.append(int(unread))
        vals.append(conv_id)
        with self._lock, self._conn() as c:
            c.execute(f"UPDATE conversations SET {', '.join(fields)} WHERE id=?", vals)

    def record_trial(self, data: dict[str, Any]) -> None:
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO agent_trials(agent_id,created_at,report) VALUES(?,?,?)",
                (data["agent_id"], _now(), json.dumps(data, ensure_ascii=False)),
            )
            c.execute(
                """DELETE FROM agent_trials WHERE agent_id=? AND rowid NOT IN
              (SELECT rowid FROM agent_trials WHERE agent_id=? ORDER BY rowid DESC LIMIT 40)""",
                (data["agent_id"], data["agent_id"]),
            )

    def ability_history(self) -> dict[str, Any]:
        from elara_omni.capabilities import failure_hint

        result: dict[str, Any] = {}

        def agent(aid: str) -> dict[str, Any]:
            return result.setdefault(aid, dict(chat={}, hive={}, trials=[], hints={}))

        with self._lock, self._conn() as c:
            for r in c.execute("""SELECT agent_id,status,
                    CASE WHEN status='error' THEN substr(output,1,12000) END AS detail
                    FROM background_tasks ORDER BY rowid DESC LIMIT 300"""):
                record = agent(r["agent_id"])
                counts = record["chat"]
                counts[r["status"]] = counts.get(r["status"], 0) + 1
                if r["status"] == "error":
                    hint = failure_hint(r["detail"] or "")
                    record["hints"][hint] = record["hints"].get(hint, 0) + 1
            for row in c.execute("""SELECT json_extract(m.value,'$.agent_id') AS aid,
                    json_extract(m.value,'$.status') AS state, count(*) AS n
                    FROM (SELECT snapshot FROM hive_runs ORDER BY rowid DESC LIMIT 100) h,
                    json_each(h.snapshot,'$.members') m GROUP BY aid,state"""):
                agent(row["aid"])["hive"][row["state"]] = row["n"]
            for r in c.execute("SELECT * FROM agent_trials ORDER BY rowid DESC"):
                trials = agent(r["agent_id"])["trials"]
                if len(trials) < 24:
                    trials.append({**json.loads(r["report"]), "date": r["created_at"]})
        return result

    def runtime_state(
        self, key: str, *, setting: str = "", event: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Advance a bounded controller only on observed tool failures, per model and route."""
        with self._lock, self._conn() as c:
            if setting or event:
                c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT state FROM runtime_state WHERE profile=?", (key,)).fetchone()
            state = json.loads(row["state"]) if row else {}
            if setting:
                if setting not in {"auto", "standard", "assisted", "reset"}:
                    raise ValueError("未知策略")
                if setting == "reset":
                    state = {}
                else:
                    state["mode"] = setting
            mode = state.setdefault("mode", "auto")
            state.setdefault("enabled", False)
            state.setdefault("recent", [])
            state.setdefault("changes", [])
            if event and event.get("steps"):
                sample = {
                    k: event[k] for k in ("strategy", "errors", "recovered", "assists", "verified")
                }
                sample["at"] = _now()
                state["recent"] = (state["recent"] + [sample])[-12:]
                if mode == "auto" and (event["strategy"] == "assisted") == state["enabled"]:
                    window = (state.get("window", []) + [sample])[-6:]
                    errors = sum(1 for i in window if i["errors"])
                    unresolved = sum(1 for i in window if i["errors"] > i["recovered"])
                    why = ""
                    if not state["enabled"] and unresolved >= 2:
                        why = "近期两次任务有未纠正的工具错误，开启辅助复读"
                    elif (
                        state["enabled"] and errors >= 3 and not any(i["recovered"] for i in window)
                    ):
                        why = "三次出错均未恢复，退回标准执行"
                    elif state["enabled"] and len(window) == 6 and not errors:
                        why = "连续六次无错误，恢复标准执行"
                    if why:
                        state["enabled"] = not state["enabled"]
                        state["changes"] = ([{"at": _now(), "reason": why}] + state["changes"])[:8]
                        window = []
                    state["window"] = window
            state["active"] = (
                ("assisted" if state["enabled"] else "standard") if mode == "auto" else mode
            )
            if setting or event:
                c.execute(
                    "INSERT OR REPLACE INTO runtime_state(profile,state) VALUES(?,?)",
                    (key, json.dumps(state, ensure_ascii=False)),
                )
        return state

    def hive_recipes(self) -> list[dict[str, Any]]:
        with self._lock, self._conn() as c:
            return [
                dict(r)
                for r in c.execute("""SELECT * FROM hive_recipes ORDER BY rowid DESC LIMIT 100""")
            ]

    def save_recipe(self, cid: str, name: str, method: str) -> dict[str, Any]:
        name = name.strip()
        method = method.strip()
        if not name or len(name) > 40 or not method or len(method) > 1200:
            raise ValueError("请填写 1 至 40 字的技能名及 1 至 1200 字的步骤")
        with self._lock, self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT snapshot FROM hive_runs WHERE conv_id=?", (cid,)).fetchone()
            if not row:
                raise ValueError("协作记录不存在")
            mission = json.loads(row["snapshot"])
            if mission["status"] not in ("done", "partial"):
                raise ValueError("请先完成任务并检查交付")
            last = c.execute(
                "SELECT * FROM hive_recipes WHERE name=? ORDER BY version DESC LIMIT 1", (name,)
            ).fetchone()
            if last and last["method"] == method:
                return dict(last)
            version = last["version"] + 1 if last else 1
            rid = uuid.uuid4().hex
            c.execute(
                """INSERT INTO hive_recipes(id,name,method,version,origin,score,created_at)
                VALUES(?,?,?,?,?,?,?)""",
                (rid, name, method, version, cid, mission.get("audit", {}).get("score"), _now()),
            )
            return dict(c.execute("SELECT * FROM hive_recipes WHERE id=?", (rid,)).fetchone())

    def delete_recipe(self, rid: str) -> None:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM hive_recipes WHERE id=?", (rid,))

    def get_recipe(self, rid: str) -> dict[str, Any]:
        with self._lock, self._conn() as c:
            row = c.execute("SELECT * FROM hive_recipes WHERE id=?", (rid,)).fetchone()
            if not row:
                raise ValueError("技能已删除，请重新选择")
            return dict(row)

    def record_recipe(self, rid: str, passed: bool) -> None:
        with self._lock, self._conn() as c:
            c.execute(
                "UPDATE hive_recipes SET uses=uses+1, passed=passed+? WHERE id=?",
                (int(passed), rid),
            )

    def save_hive(self, mission: dict[str, Any]) -> None:
        """Persist only state transitions. A deleted conversation must stay deleted."""
        with self._lock, self._conn() as c:
            cid = mission["id"]
            c.execute(
                """INSERT INTO hive_runs (conv_id, status, snapshot)
                   SELECT id, ?, ? FROM conversations WHERE id=?
                   ON CONFLICT(conv_id) DO UPDATE SET
                   status=excluded.status, snapshot=excluded.snapshot, revision=revision+1""",
                (mission["status"], json.dumps(mission, ensure_ascii=False), cid),
            )
            c.execute(
                "UPDATE conversations SET status=?, unread=?, updated_at=? WHERE id=?",
                (
                    "running" if mission["status"] == "running" else "idle",
                    int(mission["status"] != "running"),
                    _now(),
                    cid,
                ),
            )

    def attach_hive_handoff(
        self, conv_id: str, handoff_id: str, title: str, kind: str
    ) -> dict[str, Any] | None:
        """Persist a DevHub APR handoff ticket on a Hive mission for approval status tracking."""
        if not conv_id or not handoff_id:
            return None
        with self._lock, self._conn() as c:
            row = c.execute(
                "SELECT snapshot FROM hive_runs WHERE conv_id=?", (conv_id,)
            ).fetchone()
            if not row:
                return None
            mission = json.loads(row["snapshot"])
            existing = list(mission.get("devhub_handoffs") or [])
            if not any(h.get("handoff_id") == handoff_id for h in existing):
                existing.insert(
                    0,
                    {
                        "handoff_id": handoff_id,
                        "title": title[:160],
                        "kind": kind,
                        "sent_at": _now(),
                    },
                )
            mission["devhub_handoffs"] = existing[:8]
            c.execute(
                "UPDATE hive_runs SET snapshot=?, revision=revision+1 WHERE conv_id=?",
                (json.dumps(mission, ensure_ascii=False), conv_id),
            )
            return mission

    def get_hive_mission(self, conv_id: str) -> dict[str, Any] | None:
        if not conv_id:
            return None
        with self._lock, self._conn() as c:
            row = c.execute(
                "SELECT snapshot FROM hive_runs WHERE conv_id=?", (conv_id,)
            ).fetchone()
            return json.loads(row["snapshot"]) if row else None

    def record_hive_merge(
        self,
        conv_id: str,
        member_idx: int,
        applied: list[dict[str, Any]],
        *,
        backup_id: str = "",
    ) -> dict[str, Any] | None:
        """Persist confirmed workroom-to-source merge receipt & backup ID on a Hive member."""
        if not conv_id:
            return None
        with self._lock, self._conn() as c:
            row = c.execute(
                "SELECT snapshot FROM hive_runs WHERE conv_id=?", (conv_id,)
            ).fetchone()
            if not row:
                return None
            mission = json.loads(row["snapshot"])
            members = mission.get("members") or []
            if not 0 <= member_idx < len(members):
                return None
            members[member_idx]["merged"] = {
                "at": _now(),
                "count": sum(1 for a in applied if not a.get("skipped")),
                "backup_id": backup_id,
                "undone_at": "",
                "files": [
                    {"path": str(a.get("path") or ""), "op": str(a.get("op") or "")}
                    for a in applied[:100]
                ],
            }
            c.execute(
                "UPDATE hive_runs SET snapshot=?, revision=revision+1 WHERE conv_id=?",
                (json.dumps(mission, ensure_ascii=False), conv_id),
            )
            return mission

    def record_hive_merge_undo(self, conv_id: str, member_idx: int) -> dict[str, Any] | None:
        if not conv_id:
            return None
        with self._lock, self._conn() as c:
            row = c.execute(
                "SELECT snapshot FROM hive_runs WHERE conv_id=?", (conv_id,)
            ).fetchone()
            if not row:
                return None
            mission = json.loads(row["snapshot"])
            members = mission.get("members") or []
            if not 0 <= member_idx < len(members):
                return None
            merged = members[member_idx].get("merged")
            if isinstance(merged, dict):
                merged["undone_at"] = _now()
            c.execute(
                "UPDATE hive_runs SET snapshot=?, revision=revision+1 WHERE conv_id=?",
                (json.dumps(mission, ensure_ascii=False), conv_id),
            )
            return mission

    def recent_hive_sources(self, limit: int = 6) -> list[str]:
        """Return distinct recently imported Hive project source paths."""
        seen: list[str] = []
        with self._lock, self._conn() as c:
            for r in c.execute(
                "SELECT json_extract(snapshot,'$.source') AS src "
                "FROM hive_runs ORDER BY rowid DESC LIMIT 40"
            ):
                val = str(r["src"] or "").strip()
                if val and val not in seen:
                    seen.append(val)
                    if len(seen) >= limit:
                        break
        return seen

    def running_hive_ids(self) -> set[str]:
        with self._lock, self._conn() as c:
            return {
                str(r["conv_id"])
                for r in c.execute("SELECT conv_id FROM hive_runs WHERE status='running'")
            }

    def hive_dashboard(self, selected: str = "", revision: str = "") -> dict[str, Any]:
        with self._lock, self._conn() as c:
            recent = [
                dict(row)
                for row in c.execute(
                    """SELECT conv_id AS id, title, h.status, created_at FROM hive_runs h
                   JOIN conversations ON conversations.id=h.conv_id
                   ORDER BY h.status='running' DESC, h.rowid DESC LIMIT 30"""
                )
            ]
            if not selected and recent:
                selected = recent[0]["id"]
            row = c.execute(
                "SELECT revision, snapshot FROM hive_runs WHERE conv_id=?", (selected,)
            ).fetchone()
            key = f"{selected}:{row['revision']}" if row else ""
            snap = json.loads(row["snapshot"]) if row else None
            result: dict[str, Any] = {
                "recent": recent,
                "revision": key,
                "selected_id": selected,
                "devhub_handoffs": list((snap or {}).get("devhub_handoffs") or []),
            }
            if not row or revision != key:
                result["mission"] = snap
            return result

    def recover_hives(self) -> None:
        """Only invoked by the host after binding its listening socket. Never replay prompts."""
        with self._lock, self._conn() as c:
            for row in c.execute(
                "SELECT snapshot FROM hive_runs WHERE status='running'"
            ).fetchall():
                mission = json.loads(row["snapshot"])
                mission.update(
                    phase="finished",
                    status="interrupted",
                    note="主机重启，未完成的成员可单独重新派活。",
                )
                for member in mission["members"]:
                    if member["status"] in ("queued", "running"):
                        member["status"] = "interrupted"
                c.execute(
                    "UPDATE hive_runs SET status='interrupted', snapshot=?, "
                    "revision=revision+1 WHERE conv_id=?",
                    (json.dumps(mission, ensure_ascii=False), mission["id"]),
                )
                c.execute(
                    "UPDATE conversations SET status='idle', unread=1 WHERE id=?", (mission["id"],)
                )

    def delete_conversation(self, conv_id: str) -> None:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM hive_runs WHERE conv_id=?", (conv_id,))
            c.execute("DELETE FROM messages WHERE conv_id=?", (conv_id,))
            c.execute("DELETE FROM artifacts WHERE conv_id=?", (conv_id,))
            c.execute("DELETE FROM conversations WHERE id=?", (conv_id,))

    # ── Messages ──

    def add_message(
        self,
        conv_id: str,
        role: str,
        content: str,
        *,
        steps: list[dict[str, Any]] | None = None,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        mid = f"m_{uuid.uuid4().hex[:10]}"
        now = _now()
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO messages(id,conv_id,role,content,steps_json,meta_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (
                    mid,
                    conv_id,
                    role,
                    content,
                    json.dumps(steps or [], ensure_ascii=False),
                    json.dumps(meta or {}, ensure_ascii=False),
                    now,
                ),
            )
            c.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now, conv_id))
        return {
            "id": mid,
            "conv_id": conv_id,
            "role": role,
            "content": content,
            "steps": steps or [],
            "meta": meta or {},
            "created_at": now,
        }

    def list_messages(self, conv_id: str, limit: int = 80) -> list[dict[str, Any]]:
        with self._lock, self._conn() as c:
            rows = c.execute(
                "SELECT * FROM messages WHERE conv_id=? ORDER BY created_at ASC LIMIT ?",
                (conv_id, limit),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            d["steps"] = json.loads(d.pop("steps_json") or "[]")
            d["meta"] = json.loads(d.pop("meta_json") or "{}")
            out.append(d)
        return out

    # ── Artifacts ──

    def record_artifact(self, conv_id: str, path: str, kind: str = "file") -> dict[str, Any]:
        p = Path(path)
        size = p.stat().st_size if p.exists() and p.is_file() else 0
        aid = f"a_{uuid.uuid4().hex[:10]}"
        now = _now()
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO artifacts(id,conv_id,name,path,kind,size_bytes,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (aid, conv_id, p.name or path, str(p), kind, size, now),
            )
        return {
            "id": aid,
            "conv_id": conv_id,
            "name": p.name or path,
            "path": str(p),
            "kind": kind,
            "size_bytes": size,
            "created_at": now,
        }

    def list_artifacts(self, conv_id: str = "", limit: int = 60) -> list[dict[str, Any]]:
        with self._lock, self._conn() as c:
            if conv_id:
                rows = c.execute(
                    "SELECT * FROM artifacts WHERE conv_id=? ORDER BY created_at DESC LIMIT ?",
                    (conv_id, limit),
                ).fetchall()
            else:
                rows = c.execute(
                    "SELECT * FROM artifacts ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
        return [dict(r) for r in rows]

    # ── Plans & Goals ──

    def add_plan(self, title: str, conv_id: str = "", notes: str = "") -> dict[str, Any]:
        pid = f"p_{uuid.uuid4().hex[:8]}"
        now = _now()
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO plans(id,conv_id,title,status,notes,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (pid, conv_id, title.strip()[:120], "todo", notes.strip(), now, now),
            )
        return {"id": pid, "conv_id": conv_id, "title": title, "status": "todo", "notes": notes}

    def list_plans(self) -> list[dict[str, Any]]:
        with self._lock, self._conn() as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM plans ORDER BY updated_at DESC LIMIT 80"
                ).fetchall()
            ]

    def update_plan(
        self,
        plan_id: str,
        status: str | None = None,
        *,
        title: str | None = None,
        notes: str | None = None,
    ) -> None:
        sets: list[str] = ["updated_at=?"]
        vals: list[Any] = [_now()]
        if status is not None:
            sets.append("status=?")
            vals.append(status)
        if title is not None:
            sets.append("title=?")
            vals.append(title.strip()[:240])
        if notes is not None:
            sets.append("notes=?")
            vals.append(notes.strip())
        vals.append(plan_id)
        with self._lock, self._conn() as c:
            c.execute(f"UPDATE plans SET {', '.join(sets)} WHERE id=?", vals)

    def delete_plan(self, plan_id: str) -> None:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM plans WHERE id=?", (plan_id,))

    # ── Background Tasks ──

    def create_task(self, title: str, agent_id: str = "elara", conv_id: str = "") -> str:
        tid = f"t_{uuid.uuid4().hex[:8]}"
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO background_tasks(id,conv_id,agent_id,title,status,output,started_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (tid, conv_id, agent_id, title[:80], "running", "", _now()),
            )
        return tid

    def update_task(
        self, task_id: str, *, status: str | None = None, output: str | None = None
    ) -> None:
        fields: list[str] = []
        vals: list[Any] = []
        if status is not None:
            fields.append("status=?")
            vals.append(status)
            if status in ("done", "error", "stopped"):
                fields.append("ended_at=?")
                vals.append(_now())
        if output is not None:
            fields.append("output=?")
            vals.append(output[-12000:])
        if not fields:
            return
        vals.append(task_id)
        with self._lock, self._conn() as c:
            c.execute(f"UPDATE background_tasks SET {', '.join(fields)} WHERE id=?", vals)

    def list_tasks(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock, self._conn() as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM background_tasks ORDER BY started_at DESC LIMIT ?", (limit,)
                ).fetchall()
            ]

    # ── Export Conversation ZIP ──

    def export_conversation_zip(self, conv_id: str) -> bytes:
        conv = self.get_conversation(conv_id) or {"id": conv_id, "title": "unknown"}
        msgs = self.list_messages(conv_id, limit=500)
        arts = self.list_artifacts(conv_id, limit=200)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "conversation.json",
                json.dumps(
                    {"conversation": conv, "messages": msgs, "artifacts": arts},
                    ensure_ascii=False,
                    indent=2,
                ),
            )
            md_lines = [f"# {conv.get('title', conv_id)}\n"]
            for m in msgs:
                md_lines.append(f"## {m['role']} ({m['created_at']})\n\n{m['content']}\n")
            zf.writestr("transcript.md", "\n".join(md_lines))
        return buf.getvalue()

    # ── Self-Evolution Skills & Lessons ──

    def _ensure_skills(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if not SKILLS_FILE.exists():
            starter = [
                {
                    "id": "sk_winget_install",
                    "name": "官方源静默安装 Windows 软件",
                    "description": "自动查目录 + winget show 验源 + 指定路径安装并核验。",
                    "prompt_template": "帮我用官方源把 {app} 安装到 {path}，完成后核验版本与进程。",
                    "xp": 50,
                    "level": 1,
                    "uses": 1,
                    "created_at": _now(),
                },
                {
                    "id": "sk_screen_audit",
                    "name": "视觉看屏诊断与桌面协助",
                    "description": "截取高清 Set-of-Mark 画面分析当前界面并按需操控。",
                    "prompt_template": "调用 capture_screen 看一下当前屏幕并告诉我下一步操作。",
                    "xp": 40,
                    "level": 1,
                    "uses": 1,
                    "created_at": _now(),
                },
                {
                    "id": "sk_sys_health",
                    "name": "本机显卡、端口与 AI 服务巡检",
                    "description": "并发巡检 RTX 显卡显存、Ollama、ComfyUI 与开发服务状态。",
                    "prompt_template": "巡检显卡显存占用、已启动 AI 服务和关键端口状态并汇报。",
                    "xp": 35,
                    "level": 1,
                    "uses": 1,
                    "created_at": _now(),
                },
            ]
            SKILLS_FILE.write_text(
                json.dumps(starter, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        if not LESSONS_FILE.exists():
            LESSONS_FILE.write_text("[]", encoding="utf-8")

    def list_skills(self) -> list[dict[str, Any]]:
        self._ensure_skills()
        try:
            raw = json.loads(SKILLS_FILE.read_text(encoding="utf-8"))
            return raw if isinstance(raw, list) else []
        except (OSError, ValueError):
            return []

    def add_skill(self, name: str, description: str, prompt_template: str) -> dict[str, Any]:
        skills = self.list_skills()
        sk = {
            "id": f"sk_{uuid.uuid4().hex[:8]}",
            "name": name.strip()[:48],
            "description": description.strip()[:160],
            "prompt_template": prompt_template.strip(),
            "xp": 40,
            "level": 1,
            "uses": 1,
            "created_at": _now(),
        }
        skills.insert(0, sk)
        SKILLS_FILE.write_text(json.dumps(skills, ensure_ascii=False, indent=2), encoding="utf-8")
        return sk

    def delete_skill(self, skill_id: str) -> None:
        skills = [s for s in self.list_skills() if s.get("id") != skill_id]
        SKILLS_FILE.write_text(json.dumps(skills, ensure_ascii=False, indent=2), encoding="utf-8")

    def evolution_stats(self) -> dict[str, Any]:
        skills = self.list_skills()
        try:
            lessons = json.loads(LESSONS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            lessons = []
        xp = sum(int(s.get("xp") or 0) for s in skills) + len(lessons) * 15
        lv = max(1, 1 + xp // 100)
        ranks = ("探索者", "全能协作者", "蜂巢指挥官", "自主进化体", "ELARA Omni")
        return {
            "level": lv,
            "rank": ranks[min(len(ranks) - 1, (lv - 1) // 2)],
            "xp": xp,
            "skill_count": len(skills),
            "lesson_count": len(lessons),
        }
