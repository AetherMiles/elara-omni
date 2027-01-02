"""Mobile Pilot — Reference Full-Stack FeaturePlugin for ELARA Omni.

Demonstrates how any heavy optional capability (60fps Android NVDEC cockpit,
RTX 5080 training, NVIDIA NitroGen 500M inference) lives in a self-contained
drop-in module without polluting `elara_omni/server.py`.
"""

from __future__ import annotations

from typing import Any

from elara_omni.feature_plugins import FeaturePlugin
from elara_omni.mobile_pilot_api import (
    cancel_training_job,
    capture_phone_snapshot_b64,
    delete_recording,
    get_mobile_pilot_status,
    get_training_progress,
    launch_cockpit,
    start_training_job,
)
from elara_omni.router import OmniRouter, RequestContext


def register_mobile_pilot_routes(router: OmniRouter, _engine: Any) -> None:
    """Register all 7 `/api/mobile-pilot/*` endpoints under owner `mobile_pilot`."""

    @router.get("/api/mobile-pilot/status", owner="mobile_pilot")
    def _status(ctx: RequestContext) -> None:
        ctx.send_json(get_mobile_pilot_status())

    @router.get("/api/mobile-pilot/progress", owner="mobile_pilot")
    def _progress(ctx: RequestContext) -> None:
        ctx.send_json({"ok": True, "training": get_training_progress()})

    @router.post("/api/mobile-pilot/launch-console", owner="mobile_pilot")
    def _launch(ctx: RequestContext) -> None:
        body = ctx.read_json()
        res = launch_cockpit(
            serial=str(body.get("serial") or ""),
            max_fps=int(body.get("max_fps") or 60),
            max_size=int(body.get("max_size") or 960),
            auto_connect=bool(body.get("auto_connect", True)),
        )
        ctx.send_json(res, status=200 if res.get("ok") else 400)

    @router.post("/api/mobile-pilot/train", owner="mobile_pilot")
    def _train(ctx: RequestContext) -> None:
        body = ctx.read_json()
        raw_sess = body.get("sessions")
        sess_list = [str(x) for x in raw_sess] if isinstance(raw_sess, list) else None
        res = start_training_job(
            epochs=int(body.get("epochs") or 18),
            batch_size=int(body.get("batch_size") or 64),
            lr=float(body.get("lr") or 1.5e-3),
            sessions=sess_list,
        )
        ctx.send_json(res, status=200 if res.get("ok") else 400)

    @router.post("/api/mobile-pilot/train/cancel", owner="mobile_pilot")
    def _train_cancel(ctx: RequestContext) -> None:
        ctx.send_json(cancel_training_job())

    @router.post("/api/mobile-pilot/recordings/delete", owner="mobile_pilot")
    def _rec_delete(ctx: RequestContext) -> None:
        body = ctx.read_json()
        res = delete_recording(str(body.get("name") or ""))
        ctx.send_json(res, status=200 if res.get("ok") else 400)

    @router.post("/api/mobile-pilot/snapshot", owner="mobile_pilot")
    def _snapshot(ctx: RequestContext) -> None:
        body = ctx.read_json()
        res = capture_phone_snapshot_b64(str(body.get("serial") or ""))
        ctx.send_json(res, status=200 if res.get("ok") else 400)


PLUGIN = FeaturePlugin(
    id="mobile_pilot",
    name="手机快脑驾驶 · Mobile Pilot",
    description="60fps USB scrcpy v5.2 硬解 + 10 指独立触控 + RTX 5080 V3/NitroGen 500M 驾驶实验台",
    version="3.0.0",
    view_id="pilot",
    nav_group="more",
    nav_label="手机快脑驾驶",
    builtin_html=True,
    register_routes=register_mobile_pilot_routes,
)
