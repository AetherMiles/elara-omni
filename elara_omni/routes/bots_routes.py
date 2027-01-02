"""Dedicated Bots HTTP routes registered declaratively on OmniRouter."""

from __future__ import annotations

from typing import Any

from elara_omni.router import OmniRouter, RequestContext


def register_bots_routes(router: OmniRouter, engine: Any) -> None:
    """Register `/api/bots` CRUD endpoints with zero route-shadowing risk."""

    @router.get("/api/bots", owner="bots")
    def _list_bots(ctx: RequestContext) -> None:
        ctx.send_json({"bots": engine.bots.list_bots()})

    @router.post("/api/bots", owner="bots")
    def _create_bot(ctx: RequestContext) -> None:
        body = ctx.read_json()
        s_cur = engine.settings.get()
        bot_agent = str(body.get("agent_id") or s_cur.default_agent or "elara").strip()
        bot_ws = str(body.get("workspace") or s_cur.default_workspace).strip()
        goal_cat = str(body.get("goal_category") or "work").strip()
        custom_goal = str(body.get("custom_goal") or "").strip()
        av_id = str(body.get("avatar_id") or "").strip()
        ico_url = str(body.get("icon_url") or "").strip()
        if av_id and not ico_url:
            av_match = next((a for a in engine.avatars.list_avatars() if a["id"] == av_id), None)
            if av_match:
                ico_url = str(av_match.get("icon_url") or "")
        conv = engine.store.create_conversation(
            title=str(body.get("name") or custom_goal[:24] or "专属 Bot"),
            agent_id=bot_agent,
            workspace=bot_ws,
        )
        bot = engine.bots.create_bot(
            name=str(body.get("name") or ""),
            goal_category=goal_cat,
            custom_goal=custom_goal,
            role=str(body.get("role") or ""),
            persona_prompt=str(body.get("persona_prompt") or ""),
            avatar_id=av_id,
            icon_url=ico_url,
            agent_id=bot_agent,
            workspace=bot_ws,
            conv_id=str(conv["id"]),
        )
        engine.store.update_conversation(str(conv["id"]), title=str(bot["name"]))
        greeting = (
            f"Hi！我是你的专属 **{bot['name']}**（{bot['role']}）。\n\n"
            f"已就绪目标方向：**{bot['goal_summary']}**，"
            f"当前由 `{bot['agent_id']}` 引擎驱动。"
            "现在直接告诉我你的第一项任务吧！"
        )
        engine.store.add_message(
            str(conv["id"]),
            "assistant",
            greeting,
            meta={"bot_id": bot["id"], "agent_id": bot_agent},
        )
        ctx.send_json(
            {
                "ok": True,
                "bot": bot,
                "bots": engine.bots.list_bots(),
                "conversation": engine.store.get_conversation(str(conv["id"])),
            }
        )

    @router.post("/api/bots/{bot_id}", owner="bots")
    def _update_bot(ctx: RequestContext) -> None:
        bid = ctx.params["bot_id"]
        body = ctx.read_json()
        upd = engine.bots.update_bot(bid, **body)
        if upd is None:
            ctx.send_json({"ok": False, "error": "未找到该 Bot"}, status=404)
            return
        if upd.get("conv_id") and upd.get("name"):
            engine.store.update_conversation(
                str(upd["conv_id"]),
                title=str(upd["name"]),
                agent_id=str(upd.get("agent_id") or "elara"),
            )
        ctx.send_json({"ok": True, "bot": upd, "bots": engine.bots.list_bots()})

    @router.delete("/api/bots/{bot_id}", owner="bots")
    def _delete_bot(ctx: RequestContext) -> None:
        bid = ctx.params["bot_id"]
        ok_del = engine.bots.delete_bot(bid)
        ctx.send_json({"ok": ok_del, "bots": engine.bots.list_bots()})
