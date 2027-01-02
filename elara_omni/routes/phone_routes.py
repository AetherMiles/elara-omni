"""Dedicated Android Phone Bridge HTTP routes registered declaratively on OmniRouter."""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

from elara_omni.phone_bridge import PHONE_BRIDGE
from elara_omni.router import OmniRouter, RequestContext


def register_phone_routes(router: OmniRouter, _engine: Any) -> None:
    """Register `/api/phone/*` endpoints cleanly out of `server.py`."""

    @router.get("/api/phone/status", owner="phone_bridge")
    def _phone_status(ctx: RequestContext) -> None:
        ctx.send_json(PHONE_BRIDGE.status())

    @router.get("/api/phone/poll", owner="phone_bridge")
    def _phone_poll(ctx: RequestContext) -> None:
        ctx.send_json({"command": PHONE_BRIDGE.poll_command()})

    @router.get("/api/phone/screen.jpg", owner="phone_bridge")
    def _phone_screen(ctx: RequestContext) -> None:
        raw_jpg = PHONE_BRIDGE.latest_screen_jpeg()
        if not raw_jpg:
            ctx.send_bytes(b"", "image/jpeg", status=HTTPStatus.NO_CONTENT)
            return
        ctx.send_bytes(raw_jpg, "image/jpeg")

    @router.post("/api/phone/heartbeat", owner="phone_bridge")
    def _phone_heartbeat(ctx: RequestContext) -> None:
        ctx.send_json(PHONE_BRIDGE.heartbeat(ctx.read_json()))

    @router.post("/api/phone/result", owner="phone_bridge")
    def _phone_result(ctx: RequestContext) -> None:
        body = ctx.read_json()
        cid_cmd = str(body.get("id") or "")
        raw_res = body.get("result")
        res_obj: dict[str, Any] = raw_res if isinstance(raw_res, dict) else {}
        ctx.send_json({"ok": PHONE_BRIDGE.complete_command(cid_cmd, res_obj)})

    @router.post("/api/phone/config", owner="phone_bridge")
    def _phone_config(ctx: RequestContext) -> None:
        body = ctx.read_json()
        en = body.get("enabled")
        perms = body.get("permissions")
        ctx.send_json(
            PHONE_BRIDGE.update_config(
                enabled=bool(en) if en is not None else None,
                permissions=perms if isinstance(perms, dict) else None,
            )
        )

    @router.post("/api/phone/action", owner="phone_bridge")
    def _phone_action(ctx: RequestContext) -> None:
        body = ctx.read_json()
        act = str(body.get("action") or "").strip()
        ctx.send_json(PHONE_BRIDGE.execute(act, body))

    @router.post("/api/phone/stop", owner="phone_bridge")
    def _phone_stop(ctx: RequestContext) -> None:
        ctx.send_json(PHONE_BRIDGE.emergency_stop())
