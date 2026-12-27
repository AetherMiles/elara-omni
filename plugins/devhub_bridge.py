"""Strictly read-only hot-plug plugin giving ELARA Omni context from Developer Hub.

Opens the local Developer Hub SQLite database ONLY in URI read-only mode
(`mode=ro` + `PRAGMA query_only = ON`). Never writes to the database, never
reads credentials/sessions/tokens, and never returns deleted/invalidated memories.
"""

from __future__ import annotations

import contextlib
import os
import re
import sqlite3
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

_HANDOFF_ID_RE = re.compile(r"^[0-9a-f]{24}$")
_APR_STATUS_LABELS: dict[str, str] = {
    "pending": "待审阅",
    "approved": "已批准",
    "applied": "已写入正式库",
    "rejected": "已拒绝",
    "expired": "已过期",
}


def resolve_devhub_db_path() -> Path | None:
    """Locate Developer Hub SQLite database via HUB_DATA_DIR or sibling repo."""
    env_dir = os.environ.get("HUB_DATA_DIR", "").strip()
    if env_dir:
        candidate = Path(env_dir).expanduser().resolve() / "db.sqlite3"
        return candidate if candidate.is_file() else None
    try:
        from elara_omni.config import resolve_devhub_root

        root = resolve_devhub_root()
    except Exception:  # noqa: BLE001
        root = None
    if root is not None:
        candidate = root / "storage" / "db.sqlite3"
        if candidate.is_file():
            return candidate
    return None


@contextlib.contextmanager
def _connect_readonly(db_path: Path) -> Iterator[sqlite3.Connection]:
    encoded = quote(db_path.as_posix(), safe="/:")
    uri = f"file:{encoded}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=1.5)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        yield conn
    finally:
        conn.close()


def _format_apr_code(raw_number: Any) -> str:
    txt = str(raw_number or "").strip()
    if txt.upper().startswith("APR-"):
        return txt
    try:
        return f"APR-{int(txt):03d}"
    except (TypeError, ValueError):
        return txt or "APR-???"


def _format_uuid(raw_id: Any) -> str:
    txt = str(raw_id or "").strip()
    try:
        return str(uuid.UUID(txt))
    except ValueError:
        return txt


def query_handoff_approvals(
    handoff_ids: list[str], db_path: Path | None = None
) -> list[dict[str, Any]]:
    """Read-only lookup of Developer Hub APR-xxx candidates created from Omni handoff IDs."""
    clean_ids = [h.strip().lower() for h in handoff_ids if _HANDOFF_ID_RE.fullmatch(str(h).strip())]
    if not clean_ids:
        return []
    target = db_path or resolve_devhub_db_path()
    if target is None or not target.is_file():
        return []
    try:
        with _connect_readonly(target) as conn:
            if not _table_exists(conn, "model_api_typedcandidate"):
                return []
            cols = {
                str(r[1])
                for r in conn.execute("PRAGMA table_info(model_api_typedcandidate)").fetchall()
            }
            if "idempotency_key" not in cols:
                return []
            clauses = " OR ".join("idempotency_key LIKE ?" for _ in clean_ids)
            params = [f"omni:{hid}:%" for hid in clean_ids]
            upd_col = "updated_at" if "updated_at" in cols else "created_at"
            rows = conn.execute(
                f"SELECT id, number, candidate_kind, status, title, idempotency_key, "
                f"created_at, {upd_col} AS updated_at "
                f"FROM model_api_typedcandidate WHERE {clauses} "
                f"ORDER BY created_at DESC LIMIT 20",
                params,
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                ik = str(r["idempotency_key"] or "")
                parts = ik.split(":")
                hid = parts[1] if len(parts) >= 2 else ""
                cid = _format_uuid(r["id"])
                st = str(r["status"] or "pending")
                out.append(
                    {
                        "id": cid,
                        "handoff_id": hid,
                        "code": _format_apr_code(r["number"]),
                        "status": st,
                        "status_label": _APR_STATUS_LABELS.get(st, st),
                        "candidate_kind": str(r["candidate_kind"] or ""),
                        "title": str(r["title"] or ""),
                        "detail_path": f"/ai/approvals/{cid}/" if cid else "/ai/approvals/",
                        "created_at": str(r["created_at"] or ""),
                        "updated_at": str(r["updated_at"] or ""),
                    }
                )
            return out
    except Exception:  # noqa: BLE001
        return []


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1", (table,)
    ).fetchone()
    return row is not None


def query_workspace_snapshot(db_path: Path | None = None) -> dict[str, Any]:
    """Return structured read-only counters for the ELARA Omni UI status strip."""
    target = db_path or resolve_devhub_db_path()
    empty: dict[str, Any] = {
        "available": False,
        "active_projects": 0,
        "total_projects": 0,
        "active_memories": 0,
        "knowledge_topics": 0,
        "pending_approvals": 0,
        "studio_runs": 0,
    }
    if target is None or not target.is_file():
        return empty
    try:
        with _connect_readonly(target) as conn:
            snap = dict(empty, available=True)
            if _table_exists(conn, "projects_project"):
                snap["active_projects"] = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM projects_project WHERE status='active'"
                    ).fetchone()[0]
                )
                snap["total_projects"] = int(
                    conn.execute("SELECT COUNT(*) FROM projects_project").fetchone()[0]
                )
            if _table_exists(conn, "projects_memoryentry"):
                snap["active_memories"] = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM projects_memoryentry WHERE status='active'"
                    ).fetchone()[0]
                )
            if _table_exists(conn, "knowledge_knowledgetopic"):
                snap["knowledge_topics"] = int(
                    conn.execute("SELECT COUNT(*) FROM knowledge_knowledgetopic").fetchone()[0]
                )
            if _table_exists(conn, "model_api_typedcandidate"):
                snap["pending_approvals"] = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM model_api_typedcandidate WHERE status='pending'"
                    ).fetchone()[0]
                )
            if _table_exists(conn, "automation_pipelinerun"):
                snap["studio_runs"] = int(
                    conn.execute("SELECT COUNT(*) FROM automation_pipelinerun").fetchone()[0]
                )
            return snap
    except Exception:  # noqa: BLE001
        return empty


def query_workspace_summary(db_path: Path | None = None) -> tuple[bool, str]:
    target = db_path or resolve_devhub_db_path()
    if target is None or not target.is_file():
        return (
            False,
            "未检测到本机 Developer Hub 数据库（可设置环境变量 HUB_DATA_DIR 指向数据目录）。",
        )
    try:
        with _connect_readonly(target) as conn:
            lines: list[str] = ["Developer Hub 工作台只读概览："]
            if _table_exists(conn, "projects_project"):
                active_cnt = conn.execute(
                    "SELECT COUNT(*) FROM projects_project WHERE status='active'"
                ).fetchone()[0]
                total_cnt = conn.execute("SELECT COUNT(*) FROM projects_project").fetchone()[0]
                rows = conn.execute(
                    "SELECT name, status FROM projects_project ORDER BY updated_at DESC LIMIT 5"
                ).fetchall()
                proj_list = "、".join(f"{r['name']}({r['status']})" for r in rows) or "暂无"
                lines.append(f"- 项目：共 {total_cnt} 个（进行中 {active_cnt}），近期：{proj_list}")
            if _table_exists(conn, "projects_memoryentry"):
                mem_cnt = conn.execute(
                    "SELECT COUNT(*) FROM projects_memoryentry WHERE status='active'"
                ).fetchone()[0]
                lines.append(f"- 可维护有效记忆：{mem_cnt} 条")
            if _table_exists(conn, "knowledge_knowledgetopic"):
                k_cnt = conn.execute("SELECT COUNT(*) FROM knowledge_knowledgetopic").fetchone()[0]
                lines.append(f"- 全局知识主题：{k_cnt} 条")
            if _table_exists(conn, "model_api_typedcandidate"):
                pend_cnt = conn.execute(
                    "SELECT COUNT(*) FROM model_api_typedcandidate WHERE status='pending'"
                ).fetchone()[0]
                pend_rows = conn.execute(
                    "SELECT number, candidate_kind, title FROM model_api_typedcandidate "
                    "WHERE status='pending' ORDER BY created_at DESC LIMIT 4"
                ).fetchall()
                pend_desc = (
                    "；".join(
                        f"{_format_apr_code(r['number'])}[{r['candidate_kind']}] "
                        f"{str(r['title'])[:32]}"
                        for r in pend_rows
                    )
                    if pend_rows
                    else "无待审项"
                )
                lines.append(f"- APR 审批队列：待审 {pend_cnt} 条（{pend_desc}）")
            if _table_exists(conn, "automation_pipelinerun"):
                runs = conn.execute(
                    "SELECT number, title, state, dry_run FROM automation_pipelinerun "
                    "ORDER BY updated_at DESC LIMIT 3"
                ).fetchall()
                run_desc = (
                    "；".join(
                        f"{r['number']} {str(r['title'])[:28]} [{r['state']}]" for r in runs
                    )
                    if runs
                    else "暂无"
                )
                lines.append(f"- 媒体工坊近期任务：{run_desc}")
            return True, "\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        return False, f"只读查询 Developer Hub 失败：{exc}"


def fetch_active_memory_items(
    limit: int = 10, db_path: Path | None = None
) -> list[dict[str, Any]]:
    """Return structured read-only active Developer Hub memories for Cortex L4 federation."""
    target = db_path or resolve_devhub_db_path()
    if target is None or not target.is_file():
        return []
    lim = max(1, min(20, int(limit or 10)))
    try:
        with _connect_readonly(target) as conn:
            if not _table_exists(conn, "projects_memoryentry"):
                return []
            rows = conn.execute(
                "SELECT number, scope, key, content, updated_at FROM projects_memoryentry "
                "WHERE status='active' ORDER BY updated_at DESC LIMIT ?",
                (lim,),
            ).fetchall()
            return [
                {
                    "number": str(r["number"] or ""),
                    "scope": str(r["scope"] or "global"),
                    "key": str(r["key"] or ""),
                    "content": str(r["content"] or "").strip()[:260],
                    "updated_at": str(r["updated_at"] or ""),
                }
                for r in rows
            ]
    except Exception:  # noqa: BLE001
        return []


def query_active_memories(
    keyword: str = "", limit: int = 8, db_path: Path | None = None
) -> tuple[bool, str]:
    target = db_path or resolve_devhub_db_path()
    if target is None or not target.is_file():
        return False, "未检测到本机 Developer Hub 数据库（可设置 HUB_DATA_DIR）。"
    lim = max(1, min(20, int(limit or 8)))
    kw = keyword.strip()
    try:
        with _connect_readonly(target) as conn:
            if not _table_exists(conn, "projects_memoryentry"):
                return False, "当前库不包含可维护记忆表。"
            if kw:
                pat = f"%{kw}%"
                rows = conn.execute(
                    "SELECT number, scope, key, content FROM projects_memoryentry "
                    "WHERE status='active' AND (key LIKE ? OR content LIKE ?) "
                    "ORDER BY updated_at DESC LIMIT ?",
                    (pat, pat, lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT number, scope, key, content FROM projects_memoryentry "
                    "WHERE status='active' ORDER BY updated_at DESC LIMIT ?",
                    (lim,),
                ).fetchall()
            if not rows:
                return True, f"未匹配到有效记忆（关键词：{kw or '全部'}）。"
            out = [f"Developer Hub 有效记忆（匹配 {len(rows)} 条）："]
            for r in rows:
                snippet = str(r["content"] or "").strip().replace("\n", " ")[:140]
                out.append(f"- {r['number']} [{r['scope']}] {r['key']}: {snippet}")
            return True, "\n".join(out)
    except Exception as exc:  # noqa: BLE001
        return False, f"只读检索记忆失败：{exc}"


def query_knowledge_and_projects(
    keyword: str = "", limit: int = 8, db_path: Path | None = None
) -> tuple[bool, str]:
    target = db_path or resolve_devhub_db_path()
    if target is None or not target.is_file():
        return False, "未检测到本机 Developer Hub 数据库（可设置 HUB_DATA_DIR）。"
    lim = max(1, min(20, int(limit or 8)))
    kw = keyword.strip()
    try:
        with _connect_readonly(target) as conn:
            hits: list[str] = []
            if _table_exists(conn, "projects_project"):
                if kw:
                    pat = f"%{kw}%"
                    prows = conn.execute(
                        "SELECT name, status, summary FROM projects_project "
                        "WHERE name LIKE ? OR summary LIKE ? ORDER BY updated_at DESC LIMIT ?",
                        (pat, pat, lim),
                    ).fetchall()
                else:
                    prows = conn.execute(
                        "SELECT name, status, summary FROM projects_project "
                        "ORDER BY updated_at DESC LIMIT ?",
                        (min(lim, 5),),
                    ).fetchall()
                for r in prows:
                    sm = str(r["summary"] or "").strip().replace("\n", " ")[:100]
                    hits.append(f"[项目·{r['status']}] {r['name']}: {sm}")
            if _table_exists(conn, "knowledge_knowledgetopic"):
                if kw:
                    pat = f"%{kw}%"
                    krows = conn.execute(
                        "SELECT title, content FROM knowledge_knowledgetopic "
                        "WHERE title LIKE ? OR content LIKE ? ORDER BY updated_at DESC LIMIT ?",
                        (pat, pat, lim),
                    ).fetchall()
                else:
                    krows = conn.execute(
                        "SELECT title, content FROM knowledge_knowledgetopic "
                        "ORDER BY updated_at DESC LIMIT ?",
                        (min(lim, 5),),
                    ).fetchall()
                for r in krows:
                    body = str(r["content"] or "").strip().replace("\n", " ")[:110]
                    hits.append(f"[知识] {r['title']}: {body}")
            if not hits:
                return True, f"未在 Developer Hub 项目与知识库中命中「{kw or '全部'}」。"
            return True, "Developer Hub 只读检索结果：\n" + "\n".join(f"- {h}" for h in hits[:lim])
    except Exception as exc:  # noqa: BLE001
        return False, f"只读检索项目/知识失败：{exc}"


def register_tools(registry: Any) -> None:
    from elara_omni.tools import ToolSpec

    registry.register(
        ToolSpec(
            "devhub_workspace_summary",
            "[插件·只读] 查询 Developer Hub 项目、有效记忆、待审 APR 与媒体工坊近期任务概览。",
            {"type": "object", "properties": {}, "required": []},
            "safe",
            lambda _args, _ctx: query_workspace_summary(),
        )
    )
    registry.register(
        ToolSpec(
            "devhub_search_memories",
            "[插件·只读] 按关键词检索 Developer Hub 的有效可维护记忆（自动排除失效与已删除项）。",
            {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "可选关键词，留空返近期有效记忆"},
                    "limit": {"type": "integer", "description": "返回条数上限（1-20）"},
                },
                "required": [],
            },
            "safe",
            lambda args, _ctx: query_active_memories(
                str(args.get("keyword") or ""), int(args.get("limit") or 8)
            ),
        )
    )
    registry.register(
        ToolSpec(
            "devhub_search_knowledge",
            "[插件·只读] 按关键词检索 Developer Hub 中的项目与全局知识主题。",
            {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "可选检索关键词"},
                    "limit": {"type": "integer", "description": "返回条数上限（1-20）"},
                },
                "required": [],
            },
            "safe",
            lambda args, _ctx: query_knowledge_and_projects(
                str(args.get("keyword") or ""), int(args.get("limit") or 8)
            ),
        )
    )
