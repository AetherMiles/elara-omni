"""Dedicated Hive Multi-Agent Collaboration HTTP routes registered on OmniRouter."""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import Any

from elara_omni import workrooms
from elara_omni.router import OmniRouter, RequestContext


def register_hive_routes(router: OmniRouter, engine: Any) -> None:
    """Register all 11 `/api/hive/*` endpoints declaratively."""

    @router.get("/api/hive/recipes", owner="hive")
    def _list_recipes(ctx: RequestContext) -> None:
        ctx.send_json(
            {
                "recipes": engine.store.hive_recipes(),
                "lessons": engine.evolution.list_lessons(),
            }
        )

    @router.post("/api/hive/recipes", owner="hive")
    def _save_recipe(ctx: RequestContext) -> None:
        body = ctx.read_json()
        try:
            saved_recipe = engine.store.save_recipe(
                str(body.get("id") or ""),
                str(body.get("name") or ""),
                str(body.get("method") or ""),
            )
            ctx.send_json({"recipe": saved_recipe})
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=400)

    @router.delete("/api/hive/recipes/{rid}", owner="hive")
    def _delete_recipe(ctx: RequestContext) -> None:
        engine.store.delete_recipe(ctx.params["rid"])
        ctx.send_json({"ok": True})

    @router.get("/api/hive/dashboard", owner="hive")
    def _dashboard(ctx: RequestContext) -> None:
        from elara_omni.hive import ROLES

        data = engine.store.hive_dashboard(ctx.query_one("id"), ctx.query_one("revision"))
        active_runs = engine.hub.active_runs_snapshot()
        hive_ids = set(engine.store.running_hive_ids())
        data["roles"] = ROLES
        data["active"] = [a["agent_id"] for a in active_runs]
        data["active_runs"] = [
            {**r, "is_hive": r.get("conv_id") in hive_ids} for r in active_runs
        ]
        data["running_hive_count"] = len(hive_ids)
        data["checked_at"] = datetime.datetime.now().strftime("%H:%M:%S")
        data["recommendations"] = engine.lab.recommendations(
            mode=ctx.query_one("mode", "divide"),
            has_code_workspace=ctx.query_one("has_source", "0") in ("1", "true"),
        )
        h_ids = [
            str(h.get("handoff_id") or "")
            for h in (data.get("devhub_handoffs") or [])
            if h.get("handoff_id")
        ]
        try:
            from plugins.devhub_bridge import query_handoff_approvals

            data["devhub_approvals"] = query_handoff_approvals(h_ids) if h_ids else []
        except Exception:  # noqa: BLE001
            data["devhub_approvals"] = []
        ctx.send_json(data)

    @router.get("/api/hive/merge-preview", owner="hive")
    def _merge_preview(ctx: RequestContext) -> None:
        cid = ctx.query_one("id").strip()
        raw_idx = ctx.query_one("member").strip()
        try:
            idx = int(raw_idx)
            mission = engine.store.get_hive_mission(cid)
            if not mission:
                raise ValueError("协作记录不存在")
            members = mission.get("members") or []
            if not 0 <= idx < len(members):
                raise ValueError("子任务编号无效")
            member = members[idx]
            source_raw = str(mission.get("source") or "").strip()
            room_raw = str(member.get("room") or "").strip()
            if not source_raw:
                raise ValueError("本次协作未导入项目目录，不支持直接合入")
            if not room_raw:
                raise ValueError("该子任务没有独立工位目录")
            root = workrooms.DATA_DIR / "workrooms" / cid
            before = workrooms.load_baseline(root)
            if before is None:
                raise ValueError("该历史协作未记录基线清单，无法安全校验合入")
            preview = workrooms.preview_merge(Path(room_raw), Path(source_raw), before)
            preview["mission_id"] = cid
            preview["member_index"] = idx
            preview["member"] = {
                "name": member.get("name", ""),
                "role": member.get("role", ""),
                "status": member.get("status", ""),
                "tests": (member.get("runtime") or {}).get("tests"),
                "merged": member.get("merged"),
                "inherited": member.get("inherited") or [],
            }
            ctx.send_json(preview)
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=400)

    @router.get("/api/hive/project-presets", owner="hive")
    def _project_presets(ctx: RequestContext) -> None:
        from elara_omni.config import PROJECT_ROOT, resolve_devhub_root

        candidates: list[tuple[str, str]] = [
            ("Developer Hub", str(resolve_devhub_root())),
            ("ELARA Omni", str(PROJECT_ROOT)),
            ("默认工作区", engine.settings.get().default_workspace),
        ]
        for recent_src in engine.store.recent_hive_sources():
            candidates.append((Path(recent_src).name or recent_src, recent_src))
        presets: list[dict[str, str]] = []
        seen_paths: set[str] = set()
        for lbl, raw_p in candidates:
            try:
                valid = str(workrooms.project(raw_p))
            except ValueError:
                continue
            if valid not in seen_paths:
                seen_paths.add(valid)
                presets.append({"label": lbl, "path": valid})
        ctx.send_json({"presets": presets[:10]})

    @router.get("/api/hive/workrooms", owner="hive")
    def _workrooms_stats(ctx: RequestContext) -> None:
        active_ids = engine.store.running_hive_ids()
        ctx.send_json(workrooms.workroom_storage_stats(active_ids))

    @router.post("/api/hive/merge", owner="hive")
    def _apply_merge(ctx: RequestContext) -> None:
        body = ctx.read_json()
        cid = str(body.get("id") or "").strip()
        raw_member = body.get("member")
        files = body.get("files")
        try:
            if body.get("confirmed") is not True:
                raise ValueError("合入原项目前需要显式确认差异（confirmed=true）")
            if type(raw_member) is not int:
                raise ValueError("子任务编号必须为整数")
            mission = engine.store.get_hive_mission(cid)
            if not mission:
                raise ValueError("协作记录不存在")
            members = mission.get("members") or []
            if not 0 <= raw_member < len(members):
                raise ValueError("子任务编号无效")
            member = members[raw_member]
            source_raw = str(mission.get("source") or "").strip()
            room_raw = str(member.get("room") or "").strip()
            if not source_raw or not room_raw:
                raise ValueError("该子任务未关联源项目目录或工位")
            root = workrooms.DATA_DIR / "workrooms" / cid
            before = workrooms.load_baseline(root)
            if before is None:
                raise ValueError("缺少任务基线清单，禁止无基线合入")
            res = workrooms.apply_merge(
                Path(room_raw),
                Path(source_raw),
                before,
                files=files if isinstance(files, list) else None,
                backup_root=root,
            )
            engine.store.record_hive_merge(
                cid, raw_member, res["applied"], backup_id=str(res.get("backup_id") or "")
            )
            ctx.send_json(res)
        except workrooms.MergeConflictError as exc:
            ctx.send_json({"error": str(exc), "conflicts": exc.conflicts}, status=409)
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=400)

    @router.post("/api/hive/merge/undo", owner="hive")
    def _undo_merge(ctx: RequestContext) -> None:
        body = ctx.read_json()
        cid = str(body.get("id") or "").strip()
        raw_member = body.get("member")
        try:
            if body.get("confirmed") is not True:
                raise ValueError("撤回合入前需要显式确认（confirmed=true）")
            if type(raw_member) is not int:
                raise ValueError("子任务编号必须为整数")
            mission = engine.store.get_hive_mission(cid)
            if not mission:
                raise ValueError("协作记录不存在")
            members = mission.get("members") or []
            if not 0 <= raw_member < len(members):
                raise ValueError("子任务编号无效")
            member = members[raw_member]
            merged = member.get("merged") or {}
            backup_id = str(merged.get("backup_id") or "")
            if not backup_id:
                raise ValueError("该次合入未保存备份，无法一键撤回")
            if merged.get("undone_at"):
                raise ValueError("该次合入已撤回")
            source_raw = str(mission.get("source") or "").strip()
            root = workrooms.DATA_DIR / "workrooms" / cid
            res = workrooms.undo_merge(root, backup_id, Path(source_raw))
            engine.store.record_hive_merge_undo(cid, raw_member)
            ctx.send_json(res)
        except workrooms.MergeConflictError as exc:
            ctx.send_json({"error": str(exc), "conflicts": exc.conflicts}, status=409)
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=400)

    @router.post("/api/hive/workrooms/cleanup", owner="hive")
    def _cleanup_workrooms(ctx: RequestContext) -> None:
        body = ctx.read_json()
        try:
            if body.get("confirmed") is not True:
                raise ValueError("清理旧工位目录需要显式确认（confirmed=true）")
            keep_recent = max(0, min(20, int(body.get("keep_recent", 3))))
            active_ids = engine.store.running_hive_ids()
            res = workrooms.cleanup_workrooms(active_ids, keep_recent=keep_recent)
            res["stats"] = workrooms.workroom_storage_stats(active_ids, keep_recent=keep_recent)
            ctx.send_json(res)
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=400)

    @router.post("/api/hive/run", owner="hive")
    def _run_hive(ctx: RequestContext) -> None:
        body = ctx.read_json()
        goal = str(body.get("goal") or "").strip()
        try:
            conv = engine.run_hive_async(
                goal,
                body.get("agent_ids", ["elara"]),
                workspace=str(body.get("workspace") or ""),
                mode=str(body.get("mode") or "divide"),
                roles=body.get("roles"),
                dual=body.get("dual") is True,
                source=str(body.get("source") or ""),
                recipe_id=str(body.get("recipe_id") or ""),
                file_tools=body.get("file_tools") is True,
            )
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=400)
            return
        ctx.send_json({"conversation": conv})
