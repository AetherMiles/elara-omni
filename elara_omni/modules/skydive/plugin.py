"""Skydive Desktop Visual Watch & Control FeaturePlugin for ELARA Omni."""

from __future__ import annotations

from typing import Any

from elara_omni.feature_plugins import FeaturePlugin
from elara_omni.router import OmniRouter, RequestContext


def register_skydive_routes(router: OmniRouter, engine: Any) -> None:
    """Register all 7 `/api/skydive/*` endpoints under owner `skydive`."""

    @router.get("/api/skydive/status", owner="skydive")
    def _status(ctx: RequestContext) -> None:
        ctx.send_json(engine.skydive.status())

    @router.get("/api/skydive/screen.jpg", owner="skydive")
    def _screen(ctx: RequestContext) -> None:
        jpg = engine.skydive.latest_jpeg_bytes()
        if not jpg:
            ctx.send_json({"error": "当前窗口受隐私围栏保护或无法截屏"}, status=204)
            return
        ctx.send_bytes(jpg, "image/jpeg", extra_headers={"Cache-Control": "no-store"})

    @router.post("/api/skydive/watch", owner="skydive")
    def _watch(ctx: RequestContext) -> None:
        body = ctx.read_json()
        ctx.send_json(engine.skydive.set_watching(bool(body.get("enabled", True))))

    @router.post("/api/skydive/interval", owner="skydive")
    def _interval(ctx: RequestContext) -> None:
        body = ctx.read_json()
        ctx.send_json(engine.skydive.set_interval(float(body.get("interval_s") or 1.2)))

    @router.post("/api/skydive/focus", owner="skydive")
    def _focus(ctx: RequestContext) -> None:
        body = ctx.read_json()
        f_ok, f_msg = engine.skydive.focus_app_window(str(body.get("title") or ""))
        ctx.send_json({"ok": f_ok, "message": f_msg, "skydive": engine.skydive.status()})

    @router.post("/api/skydive/click", owner="skydive")
    def _click(ctx: RequestContext) -> None:
        body = ctx.read_json()
        c_ok, c_msg = engine.skydive.click_target(
            int(body.get("x") or 0),
            int(body.get("y") or 0),
            str(body.get("action") or "click"),
        )
        ctx.send_json({"ok": c_ok, "message": c_msg, "skydive": engine.skydive.status()})

    @router.post("/api/skydive/interrupt", owner="skydive")
    def _interrupt(ctx: RequestContext) -> None:
        body = ctx.read_json()
        engine.emergency_stop_all(str(body.get("reason") or "Skydive 语音打断急停"))
        ctx.send_json({"ok": True})


PLUGIN = FeaturePlugin(
    id="skydive",
    name="Skydive 视觉控屏",
    description="实时看屏、隐私围栏、语音打断急停与键鼠可视化操控台",
    version="2.0.0",
    view_id="skydive",
    nav_group="more",
    nav_label="Skydive 控屏",
    builtin_html=True,
    register_routes=register_skydive_routes,
)
