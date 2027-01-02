"""Dedicated Agents, Channels, DeepSeek Account, Models & DSH Bridge HTTP routes."""

from __future__ import annotations

import base64
import datetime
from dataclasses import asdict
from typing import Any

from elara_omni.config import ModelChannel
from elara_omni.providers import fetch_channel_models, test_channel
from elara_omni.router import OmniRouter, RequestContext


def register_agents_channels_routes(router: OmniRouter, engine: Any) -> None:
    """Register agents, channels, DeepSeek account, models, and DSH bridge endpoints."""

    @router.get("/api/agents/capabilities", owner="agents")
    def _capabilities(ctx: RequestContext) -> None:
        ctx.send_json(engine.lab.snapshot())

    @router.get("/api/agents", owner="agents")
    def _list_agents(ctx: RequestContext) -> None:
        force_a = ctx.query_one("refresh", "0") in ("1", "true", "yes")
        hive_ids = set(engine.store.running_hive_ids())
        runs = [
            {**r, "is_hive": r.get("conv_id") in hive_ids}
            for r in engine.hub.active_runs_snapshot()
        ]
        ctx.send_json(
            {
                "agents": engine.list_agents_status(force_refresh=force_a),
                "active_runs": runs,
                "running_hive_count": len(hive_ids),
                "checked_at": datetime.datetime.now().strftime("%H:%M:%S"),
            }
        )

    @router.post("/api/agents/install", owner="agents")
    def _install_agent(ctx: RequestContext) -> None:
        body = ctx.read_json()
        inst_ok, inst_msg = engine.hub.start_install_agent(str(body.get("agent_id") or ""))
        ctx.send_json({"ok": inst_ok, "message": inst_msg})

    @router.post("/api/agents/verify-auth", owner="agents")
    def _verify_auth(ctx: RequestContext) -> None:
        body = ctx.read_json()
        ok_v, msg_v = engine.hub.verify_agent_auth_live(str(body.get("agent_id") or "").strip())
        ctx.send_json(
            {
                "ok": ok_v,
                "message": msg_v,
                "agents": engine.list_agents_status(force_refresh=True),
            }
        )

    @router.post("/api/agents/auth-terminal", owner="agents")
    def _auth_terminal(ctx: RequestContext) -> None:
        body = ctx.read_json()
        auth_ok, auth_msg = engine.hub.launch_auth_terminal(
            str(body.get("agent_id") or "").strip()
        )
        ctx.send_json(
            {"ok": auth_ok, "message": auth_msg, "agents": engine.list_agents_status()},
            status=200 if auth_ok else 400,
        )

    @router.post("/api/agents/credentials", owner="agents")
    def _upsert_creds(ctx: RequestContext) -> None:
        body = ctx.read_json()
        aid = str(body.get("agent_id") or "").strip()
        if not aid:
            ctx.send_json({"ok": False, "error": "缺少 agent_id"}, status=400)
            return
        try:
            pub = engine.hub.creds.upsert(
                aid,
                pat_token=(
                    str(body["pat_token"])
                    if "pat_token" in body and body["pat_token"] is not None
                    else None
                ),
                clear_pat=bool(body.get("clear_pat", False)),
                region=(
                    str(body["region"])
                    if "region" in body and body["region"] is not None
                    else None
                ),
                transport=(
                    str(body["transport"])
                    if "transport" in body and body["transport"] is not None
                    else None
                ),
                model=(
                    str(body["model"])
                    if "model" in body and body["model"] is not None
                    else None
                ),
            )
            ctx.send_json(
                {"ok": True, "credentials": pub, "agents": engine.list_agents_status()}
            )
        except ValueError as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    @router.post("/api/agents/auth-key", owner="agents")
    def _auth_key(ctx: RequestContext) -> None:
        body = ctx.read_json()
        aid = str(body.get("agent_id") or "").strip()
        api_key = str(body.get("api_key") or "").strip()
        base_url = str(body.get("base_url") or "").strip()
        model = str(body.get("model") or "").strip()
        kind = str(body.get("kind") or "openai_compat").strip()
        if not aid or not api_key:
            ctx.send_json({"ok": False, "error": "请填写 API Key"}, status=400)
            return
        desc = engine.hub.get_descriptor(aid)
        ch_name = f"{desc.name if desc else aid} 专用渠道"
        valid_kind = kind if kind in ("openai_compat", "anthropic", "ollama") else "openai_compat"
        ch = engine.channels.upsert(
            {
                "id": f"agent_{aid}",
                "name": ch_name,
                "kind": valid_kind,
                "base_url": base_url,
                "model": model,
                "api_key": api_key,
                "supports_vision": aid in ("elara", "claude", "codex", "gemini"),
            },
            make_active=bool(body.get("make_active", False)),
        )
        ctx.send_json(
            {
                "ok": True,
                "channel": ch.public_dict(),
                "channels": [c.public_dict() for c in engine.channels.list_channels()],
                "agents": engine.list_agents_status(),
            }
        )

    @router.post("/api/agents/custom", owner="agents")
    def _add_custom_agent(ctx: RequestContext) -> None:
        body = ctx.read_json()
        desc = engine.hub.add_custom_agent(
            name=str(body.get("name") or ""),
            binary=str(body.get("binary") or ""),
            args_template=str(body.get("args_template") or "{prompt}"),
            subtitle=str(body.get("subtitle") or ""),
            acp_flag=str(body.get("acp_flag") or ""),
        )
        ctx.send_json({"agent": asdict(desc), "agents": engine.list_agents_status()})

    @router.post("/api/agents/evaluate", owner="agents")
    def _eval_start(ctx: RequestContext) -> None:
        body = ctx.read_json()
        try:
            if body.get("confirmed") is not True:
                raise ValueError("请确认运行合成任务，可能消耗模型额度")
            suite = str(body.get("suite") or "files-v1").strip() or "files-v1"
            compare_policies = body.get("compare_policies") is True
            ctx.send_json(
                {
                    "id": engine.lab.start(
                        body.get("agent_ids", []),
                        suite=suite,
                        compare_policies=compare_policies,
                    )
                }
            )
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=400)

    @router.post("/api/agents/evaluate/stop", owner="agents")
    def _eval_stop(ctx: RequestContext) -> None:
        body = ctx.read_json()
        try:
            jid = str(body.get("id") or "")
            if not jid:
                raise ValueError("缺少任务编号")
            engine.lab.cancel(jid)
            ctx.send_json({"ok": True})
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=400)

    @router.post("/api/agents/policy", owner="agents")
    def _eval_policy(ctx: RequestContext) -> None:
        body = ctx.read_json()
        try:
            ctx.send_json({"policy": engine.lab.policy(str(body.get("mode") or ""))})
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=400)

    @router.get("/api/account", owner="agents")
    def _account_get(ctx: RequestContext) -> None:
        force_r = ctx.query_one("refresh", "0") in ("1", "true", "yes")
        ctx.send_json(engine.account_snapshot(force=force_r))

    @router.post("/api/account/sign-in", owner="agents")
    def _account_sign_in(ctx: RequestContext) -> None:
        body = ctx.read_json()
        cb_origin = f"http://127.0.0.1:{ctx.port}"
        res = engine.account.start_sign_in(
            cb_origin, open_browser=bool(body.get("open_browser", True))
        )
        ctx.send_json(res, status=200 if res.get("ok") else 400)

    @router.post("/api/account/sign-out", owner="agents")
    def _account_sign_out(ctx: RequestContext) -> None:
        engine.account.sign_out()
        ctx.send_json({"ok": True, "account": engine.account_snapshot(force=True)})

    @router.post("/api/models/select", owner="agents")
    def _select_model(ctx: RequestContext) -> None:
        body = ctx.read_json()
        ch_id = str(body.get("channel_id") or "").strip()
        model_id = str(body.get("model") or "").strip()
        effort = str(body.get("thinking_effort") or "").strip()
        if effort in ("off", "low", "medium", "high"):
            engine.settings.update({"thinking_effort": effort})
        if ch_id:
            engine.channels.set_active(ch_id)
        if model_id:
            cur = engine.channels.get_active()
            engine.channels.upsert(
                {
                    "id": cur.id,
                    "name": cur.name,
                    "kind": cur.kind,
                    "base_url": cur.base_url,
                    "model": model_id,
                    "proxy_url": cur.proxy_url,
                },
                make_active=True,
            )
        ctx.send_json(
            {
                "active_channel_id": engine.channels.get_active().id,
                "channels": [c.public_dict() for c in engine.channels.list_channels()],
                "settings": asdict(engine.settings.get()),
            }
        )

    @router.post("/api/channels", owner="agents")
    def _upsert_channel(ctx: RequestContext) -> None:
        body = ctx.read_json()
        ch = engine.channels.upsert(body, make_active=bool(body.get("make_active", True)))
        ctx.send_json(
            {
                "channel": ch.public_dict(),
                "channels": [c.public_dict() for c in engine.channels.list_channels()],
                "active_channel_id": engine.channels.get_active().id,
            }
        )

    @router.post("/api/channels/activate", owner="agents")
    def _activate_channel(ctx: RequestContext) -> None:
        body = ctx.read_json()
        engine.channels.set_active(str(body.get("id") or ""))
        ctx.send_json({"active_channel_id": engine.channels.get_active().id})

    @router.post("/api/channels/sync", owner="agents")
    def _sync_channels(ctx: RequestContext) -> None:
        targets = engine.channels.sync_external_consumers()
        engine.account.sync_to_dsh_credentials(
            api_keys=engine.channels.get_active().shared_env_vars()
        )
        ctx.send_json({"ok": True, "api_sync": targets})

    @router.post("/api/channels/fetch-models", owner="agents")
    def _fetch_channel_models(ctx: RequestContext) -> None:
        body = ctx.read_json()
        cid = str(body.get("id") or "").strip()
        existing = (
            next((c for c in engine.channels.list_channels() if c.id == cid), None) if cid else None
        )
        probe_ch = ModelChannel(
            id=cid or "probe",
            name=str(body.get("name") or (existing.name if existing else "probe")),
            kind=str(body.get("kind") or (existing.kind if existing else "openai_compat")),
            base_url=str(body.get("base_url") or (existing.base_url if existing else "")).strip(),
            model=str(body.get("model") or (existing.model if existing else "")),
            api_key=str(body.get("api_key") or (existing.api_key if existing else "")).strip(),
            proxy_url=str(
                body.get("proxy_url") or (existing.proxy_url if existing else "")
            ).strip(),
        )
        extra_h = (
            engine.extra_headers_for_channel(probe_ch)
            if (not probe_ch.api_key and existing is not None)
            else {}
        )
        ok_m, models_list, msg_m = fetch_channel_models(probe_ch, extra_headers=extra_h)
        ctx.send_json(
            {"ok": ok_m, "models": models_list, "message": msg_m},
            status=200 if ok_m else 400,
        )

    @router.post("/api/channels/test", owner="agents")
    def _test_channel(ctx: RequestContext) -> None:
        body = ctx.read_json()
        cid = str(body.get("id") or "")
        found_ch = next((c for c in engine.channels.list_channels() if c.id == cid), None)
        if found_ch is None:
            ctx.send_json({"ok": False, "message": "未找到渠道"}, status=404)
            return
        test_ok, test_msg = test_channel(
            found_ch, extra_headers=engine.extra_headers_for_channel(found_ch)
        )
        ctx.send_json({"ok": test_ok, "message": test_msg})

    @router.delete("/api/channels/{cid}", owner="agents")
    def _delete_channel(ctx: RequestContext) -> None:
        engine.channels.delete(ctx.params["cid"])
        ctx.send_json({"channels": [c.public_dict() for c in engine.channels.list_channels()]})

    @router.get("/api/dsh/status", owner="agents")
    def _dsh_status(ctx: RequestContext) -> None:
        ctx.send_json(
            {
                "dsh_bridge": engine.dsh_bridge.dsh_status(),
                "schedules": engine.dsh_bridge.list_schedules(),
            }
        )

    @router.post("/api/dsh/start", owner="agents")
    def _dsh_start(ctx: RequestContext) -> None:
        ch_cur = engine.channels.get_active()
        engine.account.sync_to_dsh_credentials(api_keys=ch_cur.shared_env_vars())
        p_str = (
            str(engine.account.dsh_account_patch_path(ch_cur.model))
            if (engine.account.is_signed_in() and not ch_cur.api_key.strip())
            else ""
        )
        dsh_ok, dsh_msg = engine.dsh_bridge.start_dsh_daemon(ch_cur, patch_path=p_str)
        ctx.send_json(
            {"ok": dsh_ok, "message": dsh_msg, "dsh_bridge": engine.dsh_bridge.dsh_status()}
        )

    @router.post("/api/dsh/stop", owner="agents")
    def _dsh_stop(ctx: RequestContext) -> None:
        dsh_ok, dsh_msg = engine.dsh_bridge.stop_dsh_daemon()
        ctx.send_json(
            {"ok": dsh_ok, "message": dsh_msg, "dsh_bridge": engine.dsh_bridge.dsh_status()}
        )

    @router.post("/api/dsh/import-chat", owner="agents")
    def _dsh_import_chat(ctx: RequestContext) -> None:
        body = ctx.read_json()
        b64 = str(body.get("content_b64") or "")
        raw_txt = str(body.get("content_text") or "")
        fname = str(body.get("filename") or "conversations.json")
        try:
            raw_b = base64.b64decode(b64) if b64 else raw_txt.encode("utf-8")
            res_imp = engine.import_deepseek_history(raw_b, fname)
            ctx.send_json({"ok": True, **res_imp})
        except Exception as exc:  # noqa: BLE001
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)
