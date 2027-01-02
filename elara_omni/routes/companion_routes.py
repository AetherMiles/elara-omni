"""Dedicated Companion Planner, Cortex Memory, Evolution, Skills, Lessons & Schedules routes."""

from __future__ import annotations

import datetime
import json
import time
from typing import Any

from elara_omni.router import OmniRouter, RequestContext


def register_companion_routes(router: OmniRouter, engine: Any) -> None:
    """Register companion planner, Cortex memory, evolution, skills, and schedule routes."""

    @router.get("/api/plans/export.ics", owner="companion")
    def _export_ics(ctx: RequestContext) -> None:
        lines = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//ELARA Omni//Smart Planner//ZH",
            "CALSCALE:GREGORIAN",
        ]
        now_stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
        for pl in engine.store.list_plans():
            if pl.get("status") == "done":
                continue
            meta_p: dict[str, Any] = {}
            try:
                rn = str(pl.get("notes") or "")
                if rn.startswith("{"):
                    meta_p = json.loads(rn)
            except ValueError:
                pass
            dd = str(meta_p.get("due_date") or "").strip()
            if not dd:
                continue
            dt_t = str(meta_p.get("due_time") or "").strip()
            dur_m = max(15, int(meta_p.get("duration_min") or 45))
            summary = str(pl.get("title") or "日程").replace("\n", " ").replace(";", " ")
            lines.extend(["BEGIN:VEVENT", f"UID:{pl['id']}@elara.omni", f"DTSTAMP:{now_stamp}"])
            if dt_t and ":" in dt_t:
                try:
                    st_dt = datetime.datetime.strptime(f"{dd} {dt_t}", "%Y-%m-%d %H:%M")
                    en_dt = st_dt + datetime.timedelta(minutes=dur_m)
                    lines.append(f"DTSTART:{st_dt.strftime('%Y%m%dT%H%M00')}")
                    lines.append(f"DTEND:{en_dt.strftime('%Y%m%dT%H%M00')}")
                except ValueError:
                    lines.append(f"DTSTART;VALUE=DATE:{dd.replace('-', '')}")
            else:
                lines.append(f"DTSTART;VALUE=DATE:{dd.replace('-', '')}")
            rep = str(meta_p.get("repeat") or "none")
            if rep == "daily":
                lines.append("RRULE:FREQ=DAILY")
            elif rep == "weekdays":
                lines.append("RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR")
            elif rep == "weekly":
                lines.append("RRULE:FREQ=WEEKLY")
            lines.extend(
                [
                    f"SUMMARY:{summary}",
                    "BEGIN:VALARM",
                    "TRIGGER:-PT10M",
                    "ACTION:DISPLAY",
                    f"DESCRIPTION:{summary}",
                    "END:VALARM",
                    "END:VEVENT",
                ]
            )
        lines.append("END:VCALENDAR")
        ctx.send_bytes(
            "\r\n".join(lines).encode("utf-8"),
            "text/calendar; charset=utf-8",
            extra_headers={"Content-Disposition": 'attachment; filename="elara-schedule.ics"'},
        )

    @router.post("/api/plans", owner="companion")
    def _add_plan(ctx: RequestContext) -> None:
        body = ctx.read_json()
        plan = engine.store.add_plan(
            str(body.get("title") or ""),
            conv_id=str(body.get("conv_id") or ""),
            notes=str(body.get("notes") or ""),
        )
        ctx.send_json({"plan": plan, "plans": engine.store.list_plans()})

    @router.post("/api/plans/status", owner="companion")
    def _plan_status(ctx: RequestContext) -> None:
        body = ctx.read_json()
        engine.store.update_plan(str(body.get("id") or ""), str(body.get("status") or "done"))
        ctx.send_json({"plans": engine.store.list_plans()})

    @router.post("/api/plans/update", owner="companion")
    def _plan_update(ctx: RequestContext) -> None:
        body = ctx.read_json()
        engine.store.update_plan(
            str(body.get("id") or ""),
            status=str(body["status"]) if "status" in body else None,
            title=str(body["title"]) if "title" in body else None,
            notes=str(body["notes"]) if "notes" in body else None,
        )
        ctx.send_json({"ok": True, "plans": engine.store.list_plans()})

    @router.post("/api/plans/shutdown", owner="companion")
    def _plan_shutdown(ctx: RequestContext) -> None:
        body = ctx.read_json()
        reflection = str(body.get("reflection") or "").strip()
        if reflection:
            cur_mem = engine.evolution.get_memory()
            stamp = time.strftime("%Y-%m-%d")
            engine.evolution.save_memory(f"{cur_mem.rstrip()}\n- [{stamp} 每日收尾] {reflection}")
        rolled = 0
        if body.get("roll_unfinished"):
            tom = time.strftime("%Y-%m-%d", time.localtime(time.time() + 86400))
            for pl in engine.store.list_plans():
                if pl.get("status") == "done":
                    continue
                raw_n = str(pl.get("notes") or "")
                if not raw_n.startswith("{"):
                    continue
                try:
                    meta = json.loads(raw_n)
                except ValueError:
                    continue
                if meta.get("kind", "task") == "task" and meta.get("bucket") in (
                    "today",
                    "evening",
                ):
                    meta["bucket"] = "upcoming"
                    meta["due_date"] = tom
                    meta["date_label"] = "明天"
                    engine.store.update_plan(
                        str(pl["id"]), notes=json.dumps(meta, ensure_ascii=False)
                    )
                    rolled += 1
        ctx.send_json({"ok": True, "rolled": rolled, "plans": engine.store.list_plans()})

    @router.delete("/api/plans/{pid}", owner="companion")
    def _delete_plan(ctx: RequestContext) -> None:
        engine.store.delete_plan(ctx.params["pid"])
        ctx.send_json({"plans": engine.store.list_plans()})

    @router.get("/api/cortex/memory", owner="companion")
    def _cortex_memory(ctx: RequestContext) -> None:
        try:
            from plugins.devhub_bridge import fetch_active_memory_items

            dm = fetch_active_memory_items(limit=12)
        except Exception:  # noqa: BLE001
            dm = []
        ctx.send_json(engine.cortex.snapshot(devhub_memories=dm))

    @router.post("/api/cortex/compress", owner="companion")
    def _cortex_compress(ctx: RequestContext) -> None:
        body = ctx.read_json()
        try:
            from plugins.devhub_bridge import fetch_active_memory_items

            dm = fetch_active_memory_items(limit=12)
        except Exception:  # noqa: BLE001
            dm = []
        res_cx = engine.cortex.compress_global_memory(
            engine,
            conv_limit=max(2, min(25, int(body.get("conv_limit") or 10))),
            trigger="manual",
            devhub_memories=dm,
        )
        ctx.send_json(res_cx, status=200 if res_cx.get("ok") else 409)

    @router.post("/api/cortex/profile", owner="companion")
    def _cortex_profile(ctx: RequestContext) -> None:
        prof = engine.cortex.save_profile(ctx.read_json())
        ctx.send_json({"ok": True, "profile": prof})

    @router.post("/api/cortex/facts", owner="companion")
    def _cortex_add_fact(ctx: RequestContext) -> None:
        body = ctx.read_json()
        rec, status_f = engine.cortex.upsert_fact(
            str(body.get("content") or ""),
            category=str(body.get("category") or "preference"),
            source="manual",
        )
        if rec is None:
            ctx.send_json({"ok": False, "error": "内容过短或包含敏感密钥，已拦截"}, status=400)
            return
        ctx.send_json(
            {"ok": True, "status": status_f, "fact": rec, "facts": engine.cortex.list_facts()}
        )

    @router.delete("/api/cortex/facts/{fid}", owner="companion")
    def _cortex_delete_fact(ctx: RequestContext) -> None:
        ok_d = engine.cortex.delete_fact(ctx.params["fid"])
        ctx.send_json({"ok": ok_d, "facts": engine.cortex.list_facts()})

    @router.get("/api/evolution", owner="companion")
    def _evolution_get(ctx: RequestContext) -> None:
        ctx.send_json(
            {
                "stats": engine.evolution.stats(),
                "skills": engine.store.list_skills(),
                "lessons": engine.evolution.list_lessons(),
                "traces": engine.evolution.list_traces(limit=20),
                "memory": engine.evolution.get_memory(),
            }
        )

    @router.post("/api/evolution/reflect", owner="companion")
    def _evolution_reflect(ctx: RequestContext) -> None:
        body = ctx.read_json()
        item = engine.evolution.add_lesson(
            str(body.get("goal") or ""), str(body.get("feedback") or "")
        )
        ctx.send_json(
            {
                "lesson": item,
                "lessons": engine.evolution.list_lessons(),
                "evolution": engine.evolution.stats(),
            }
        )

    @router.post("/api/evolution/memory-apply", owner="companion")
    def _evolution_memory_apply(ctx: RequestContext) -> None:
        body = ctx.read_json()
        try:
            saved = engine.evolution.apply_memory_candidate(
                str(body.get("fact") or ""),
                mode=str(body.get("mode") or "add"),
                replaces=str(body.get("replaces") or ""),
            )
            ctx.send_json({"ok": True, "memory": saved, "evolution": engine.evolution.stats()})
        except ValueError as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    @router.post("/api/evolution/crystallize", owner="companion")
    def _evolution_crystallize(ctx: RequestContext) -> None:
        body = ctx.read_json()
        sk = engine.evolution.crystallize_skill(
            name=str(body.get("name") or ""),
            goal=str(body.get("goal") or ""),
            steps=list(body.get("steps") or []),
            description=str(body.get("description") or ""),
        )
        ctx.send_json(
            {
                "skill": sk,
                "skills": engine.store.list_skills(),
                "evolution": engine.evolution.stats(),
            }
        )

    @router.post("/api/memory", owner="companion")
    def _save_memory(ctx: RequestContext) -> None:
        body = ctx.read_json()
        ctx.send_json({"memory": engine.evolution.save_memory(str(body.get("content") or ""))})

    @router.post("/api/skills", owner="companion")
    def _add_skill(ctx: RequestContext) -> None:
        body = ctx.read_json()
        sk = engine.store.add_skill(
            str(body.get("name") or ""),
            str(body.get("description") or ""),
            str(body.get("prompt_template") or ""),
        )
        ctx.send_json(
            {
                "skill": sk,
                "skills": engine.store.list_skills(),
                "evolution": engine.store.evolution_stats(),
            }
        )

    @router.delete("/api/skills/{sid}", owner="companion")
    def _delete_skill(ctx: RequestContext) -> None:
        engine.store.delete_skill(ctx.params["sid"])
        ctx.send_json({"skills": engine.store.list_skills()})

    @router.delete("/api/lessons/{lid}", owner="companion")
    def _delete_lesson(ctx: RequestContext) -> None:
        engine.evolution.delete_lesson(ctx.params["lid"])
        ctx.send_json(
            {"lessons": engine.evolution.list_lessons(), "evolution": engine.evolution.stats()}
        )

    @router.post("/api/schedules", owner="companion")
    def _add_schedule(ctx: RequestContext) -> None:
        body = ctx.read_json()
        item = engine.dsh_bridge.add_schedule(
            name=str(body.get("name") or ""),
            prompt=str(body.get("prompt") or ""),
            kind=str(body.get("kind") or "daily"),
            time_hhmm=str(body.get("time_hhmm") or "09:00"),
            interval_minutes=int(body.get("interval_minutes") or 60),
            agent_id=str(body.get("agent_id") or "elara"),
        )
        ctx.send_json({"schedule": item, "schedules": engine.dsh_bridge.list_schedules()})

    @router.post("/api/schedules/toggle", owner="companion")
    def _toggle_schedule(ctx: RequestContext) -> None:
        body = ctx.read_json()
        lst = engine.dsh_bridge.toggle_schedule(
            str(body.get("id") or ""), bool(body.get("enabled", True))
        )
        ctx.send_json({"schedules": lst})

    @router.post("/api/schedules/run", owner="companion")
    def _run_schedule(ctx: RequestContext) -> None:
        body = ctx.read_json()
        ran = engine.dsh_bridge.trigger_now(str(body.get("id") or ""))
        ctx.send_json({"ok": ran, "schedules": engine.dsh_bridge.list_schedules()})

    @router.delete("/api/schedules/{sid}", owner="companion")
    def _delete_schedule(ctx: RequestContext) -> None:
        lst = engine.dsh_bridge.delete_schedule(ctx.params["sid"])
        ctx.send_json({"schedules": lst})
