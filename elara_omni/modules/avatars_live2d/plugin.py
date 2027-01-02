"""Avatars, 3D VRM/GLB & Live2D WebGL2/See-Through FeaturePlugin for ELARA Omni."""

from __future__ import annotations

import urllib.parse
from typing import Any

from elara_omni.feature_plugins import FeaturePlugin
from elara_omni.router import OmniRouter, RequestContext


def register_avatars_live2d_routes(router: OmniRouter, engine: Any) -> None:
    """Register all `/api/avatars/*` and `/api/live2d/*` routes declaratively."""

    @router.get("/api/live2d/spec", owner="avatars_live2d")
    def _live2d_spec_get(ctx: RequestContext) -> None:
        ctx.send_json(
            engine.avatars.get_live2d_spec_and_pipeline(
                comfyui_url=engine.settings.get().comfyui_url
            )
        )

    @router.post("/api/live2d/spec", owner="avatars_live2d")
    def _live2d_spec_post(ctx: RequestContext) -> None:
        ctx.send_json(
            engine.avatars.get_live2d_spec_and_pipeline(
                comfyui_url=engine.settings.get().comfyui_url
            )
        )

    @router.get("/api/live2d/template.zip", owner="avatars_live2d")
    def _live2d_tpl_get(ctx: RequestContext) -> None:
        tpl_bytes = engine.avatars.build_live2d_template_zip()
        ctx.send_bytes(
            tpl_bytes,
            "application/zip",
            extra_headers={
                "Content-Disposition": 'attachment; filename="elara-live2d-13layer-template.zip"',
                "Cache-Control": "no-store",
            },
        )

    @router.post("/api/live2d/template.zip", owner="avatars_live2d")
    def _live2d_tpl_post(ctx: RequestContext) -> None:
        tpl_bytes = engine.avatars.build_live2d_template_zip()
        ctx.send_bytes(
            tpl_bytes,
            "application/zip",
            extra_headers={
                "Content-Disposition": 'attachment; filename="elara-live2d-13layer-template.zip"',
                "Cache-Control": "no-store",
            },
        )

    @router.get("/api/avatars", owner="avatars_live2d")
    def _list_avatars(ctx: RequestContext) -> None:
        ctx.send_json(
            {
                "avatars": engine.avatars.list_avatars(),
                "active_avatar": engine.avatars.get_active(),
            }
        )

    @router.post("/api/avatars", owner="avatars_live2d")
    def _create_avatar(ctx: RequestContext) -> None:
        body_av = ctx.read_json(max_bytes=90_000_000)
        try:
            av = engine.avatars.create_avatar(
                name=str(body_av.get("name") or ""),
                role=str(body_av.get("role") or "全能个人伴侣"),
                persona_prompt=str(body_av.get("persona_prompt") or ""),
                voice_id=str(body_av.get("voice_id") or "xiaoyi"),
                driver_mode=str(body_av.get("driver_mode") or "live_2d"),
                model_3d_ref=str(body_av.get("model_3d_ref") or ""),
                live_endpoint=str(body_av.get("live_endpoint") or ""),
                portrait_b64=str(body_av.get("portrait_b64") or ""),
                icon_b64=str(body_av.get("icon_b64") or ""),
                model_3d_b64=str(body_av.get("model_3d_b64") or ""),
                live2d_zip_b64=str(body_av.get("live2d_zip_b64") or ""),
                auto_forge_rig2d=bool(body_av.get("auto_forge_rig2d", False)),
                tags=(
                    list(body_av.get("tags") or [])
                    if isinstance(body_av.get("tags"), list)
                    else []
                ),
                make_active=bool(body_av.get("make_active", True)),
            )
            ctx.send_json(
                {
                    "ok": True,
                    "avatar": av,
                    "avatars": engine.avatars.list_avatars(),
                    "active_avatar": engine.avatars.get_active(),
                }
            )
        except (ValueError, OSError) as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    @router.post("/api/avatars/activate", owner="avatars_live2d")
    def _activate_avatar(ctx: RequestContext) -> None:
        body_act = ctx.read_json()
        try:
            av = engine.avatars.set_active(str(body_act.get("id") or ""))
            ctx.send_json(
                {
                    "ok": True,
                    "active_avatar": av,
                    "avatars": engine.avatars.list_avatars(),
                }
            )
        except ValueError as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=404)

    @router.get("/api/avatars/{aid}/live2d/{rel_path:path}", owner="avatars_live2d")
    def _live2d_asset(ctx: RequestContext) -> None:
        aid = ctx.params["aid"]
        rel_l2d = urllib.parse.unquote(ctx.params["rel_path"])
        raw_l2d, mime_l2d = engine.avatars.read_live2d_asset(aid, rel_l2d)
        if not raw_l2d:
            ctx.send_json({"error": "Live2D 资源不存在"}, status=404)
            return
        ctx.send_bytes(
            raw_l2d,
            mime_l2d,
            extra_headers={
                "Cache-Control": "private, max-age=600",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.get("/api/avatars/{aid}/auto-decompose", owner="avatars_live2d")
    def _get_decompose_job(ctx: RequestContext) -> None:
        aid = ctx.params["aid"]
        try:
            job = engine.avatars.get_decompose_job(aid)
            payload_j: dict[str, Any] = {"ok": True, "job": job}
            if job.get("status") == "done":
                payload_j["avatars"] = engine.avatars.list_avatars()
                payload_j["active_avatar"] = engine.avatars.get_active()
            ctx.send_json(payload_j)
        except ValueError as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    @router.post("/api/avatars/{aid}/auto-decompose", owner="avatars_live2d")
    def _start_decompose_job(ctx: RequestContext) -> None:
        aid = ctx.params["aid"]
        body_ad = ctx.read_json()
        try:
            st_code, payload_ad = engine.avatars.start_seethrough_decompose(
                aid,
                comfyui_url=engine.settings.get().comfyui_url,
                resolution=int(body_ad.get("resolution") or 1280),
                steps=int(body_ad.get("steps") or 28),
            )
            ctx.send_json(payload_ad, status=st_code)
        except (ValueError, OSError) as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    @router.get("/api/avatars/{aid}/icon", owner="avatars_live2d")
    def _get_icon(ctx: RequestContext) -> None:
        raw_ico, mime_ico = engine.avatars.read_icon(ctx.params["aid"])
        if not raw_ico:
            ctx.send_json({"error": "头像图标不存在"}, status=404)
            return
        ctx.send_bytes(
            raw_ico,
            mime_ico,
            extra_headers={
                "Cache-Control": "private, max-age=600",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.post("/api/avatars/{aid}/icon", owner="avatars_live2d")
    def _set_icon(ctx: RequestContext) -> None:
        body_ic = ctx.read_json(max_bytes=16_000_000)
        try:
            av = engine.avatars.set_custom_icon(
                ctx.params["aid"], str(body_ic.get("icon_b64") or "")
            )
            ctx.send_json(
                {
                    "ok": True,
                    "avatar": av,
                    "avatars": engine.avatars.list_avatars(),
                    "active_avatar": engine.avatars.get_active(),
                }
            )
        except (ValueError, OSError) as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    @router.post("/api/avatars/{aid}/generate-q-icon", owner="avatars_live2d")
    def _gen_q_icon(ctx: RequestContext) -> None:
        body_gq = ctx.read_json()
        try:
            av = engine.avatars.generate_q_icon_via_comfyui(
                ctx.params["aid"],
                comfyui_url=engine.settings.get().comfyui_url,
                style_hint=str(body_gq.get("style_hint") or ""),
            )
            ctx.send_json(
                {
                    "ok": True,
                    "avatar": av,
                    "avatars": engine.avatars.list_avatars(),
                    "active_avatar": engine.avatars.get_active(),
                }
            )
        except (ValueError, OSError) as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    @router.post("/api/avatars/{aid}/forge-rig2d", owner="avatars_live2d")
    def _forge_rig2d(ctx: RequestContext) -> None:
        aid = ctx.params["aid"]
        body_fg = ctx.read_json(max_bytes=20_000_000)
        try:
            rig = engine.avatars.forge_rig2d(
                aid,
                framing=str(body_fg.get("framing") or "auto"),
                portrait_b64=str(body_fg.get("portrait_b64") or ""),
            )
            all_av = engine.avatars.list_avatars()
            cur_av = next((x for x in all_av if x["id"] == aid), None)
            ctx.send_json(
                {
                    "ok": True,
                    "rig": rig,
                    "avatar": cur_av,
                    "avatars": all_av,
                    "active_avatar": engine.avatars.get_active(),
                }
            )
        except (ValueError, OSError) as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    # Specific export.zip route MUST be registered before the wildcard `{rel_path:path}` route.
    @router.get("/api/avatars/{aid}/rig2d/export.zip", owner="avatars_live2d")
    def _export_rig2d(ctx: RequestContext) -> None:
        aid = ctx.params["aid"]
        try:
            zblob = engine.avatars.export_rig2d(aid)
            ctx.send_bytes(
                zblob,
                "application/zip",
                extra_headers={
                    "Content-Disposition": f'attachment; filename="{aid}-live2d-rig.zip"',
                    "Cache-Control": "no-store",
                },
            )
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=404)

    @router.get("/api/avatars/{aid}/rig2d/{rel_path:path}", owner="avatars_live2d")
    def _read_rig2d_asset(ctx: RequestContext) -> None:
        raw_rg, mime_rg = engine.avatars.read_rig2d_asset(
            ctx.params["aid"], ctx.params["rel_path"]
        )
        if not raw_rg:
            ctx.send_json({"error": "自制 Live2D 骨骼资源不存在"}, status=404)
            return
        ctx.send_bytes(
            raw_rg,
            mime_rg,
            extra_headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.post("/api/avatars/{aid}/rig2d/layer", owner="avatars_live2d")
    def _upload_rig2d_layer(ctx: RequestContext) -> None:
        body_ly = ctx.read_json(max_bytes=24_000_000)
        try:
            rig = engine.avatars.upload_rig2d_layer(
                ctx.params["aid"],
                str(body_ly.get("slot_id") or "").strip(),
                str(body_ly.get("png_b64") or ""),
            )
            ctx.send_json(
                {
                    "ok": True,
                    "rig": rig,
                    "avatars": engine.avatars.list_avatars(),
                    "active_avatar": engine.avatars.get_active(),
                }
            )
        except (ValueError, OSError) as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    @router.post("/api/avatars/{aid}/rig2d/import-layers", owner="avatars_live2d")
    def _import_rig2d_layers(ctx: RequestContext) -> None:
        body_iz = ctx.read_json(max_bytes=120_000_000)
        try:
            raw_b64 = str(body_iz.get("file_b64") or body_iz.get("zip_b64") or "")
            fname = str(body_iz.get("filename") or "")
            rig = engine.avatars.import_rig2d_layers_zip(ctx.params["aid"], raw_b64, filename=fname)
            ctx.send_json(
                {
                    "ok": True,
                    "rig": rig,
                    "qa_report": rig.get("qa_report"),
                    "avatars": engine.avatars.list_avatars(),
                    "active_avatar": engine.avatars.get_active(),
                }
            )
        except (ValueError, OSError) as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    @router.post("/api/avatars/{aid}/rig2d", owner="avatars_live2d")
    def _update_rig2d(ctx: RequestContext) -> None:
        body_up = ctx.read_json()
        try:
            rig = engine.avatars.update_rig2d(
                ctx.params["aid"],
                bones=(
                    body_up.get("bones") if isinstance(body_up.get("bones"), list) else None
                ),
                layer_visibility=(
                    body_up.get("layer_visibility")
                    if isinstance(body_up.get("layer_visibility"), dict)
                    else None
                ),
                params=(
                    body_up.get("params") if isinstance(body_up.get("params"), dict) else None
                ),
                render_mode=(
                    str(body_up["render_mode"])
                    if "render_mode" in body_up and body_up["render_mode"]
                    else None
                ),
            )
            ctx.send_json(
                {
                    "ok": True,
                    "rig": rig,
                    "avatars": engine.avatars.list_avatars(),
                    "active_avatar": engine.avatars.get_active(),
                }
            )
        except ValueError as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    @router.get("/api/avatars/{aid}/model3d", owner="avatars_live2d")
    def _get_model3d(ctx: RequestContext) -> None:
        raw_glb = engine.avatars.read_model_3d(ctx.params["aid"])
        if not raw_glb:
            ctx.send_json({"error": "3D 全身模型暂不可用"}, status=404)
            return
        ctx.send_bytes(
            raw_glb,
            "model/gltf-binary",
            extra_headers={
                "Cache-Control": "private, max-age=600",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.get("/api/avatars/{aid}/portrait", owner="avatars_live2d")
    def _get_portrait(ctx: RequestContext) -> None:
        raw_img, mime_img = engine.avatars.read_portrait(ctx.params["aid"])
        if not raw_img:
            ctx.send_json({"error": "形象图片不存在"}, status=404)
            return
        ctx.send_bytes(
            raw_img,
            mime_img,
            extra_headers={
                "Cache-Control": "no-cache",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.delete("/api/avatars/{aid}", owner="avatars_live2d")
    def _delete_avatar(ctx: RequestContext) -> None:
        try:
            engine.avatars.delete_avatar(ctx.params["aid"])
            ctx.send_json(
                {
                    "ok": True,
                    "avatars": engine.avatars.list_avatars(),
                    "active_avatar": engine.avatars.get_active(),
                }
            )
        except ValueError as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)


PLUGIN = FeaturePlugin(
    id="avatars_live2d",
    name="数字人资产与 Live2D 工坊",
    description="3D 全身模型 + Cubism 4 + 自研 WebGL2 v3 13 层拆层与 FK 绑骨、See-Through 流水线",
    version="3.0.0",
    view_id="avatars",
    nav_group="more",
    nav_label="数字人资产",
    builtin_html=True,
    register_routes=register_avatars_live2d_routes,
)
