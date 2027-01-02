"""Self-Evolution Open-Source Scout, Workroom Trial & Controlled Merge FeaturePlugin."""

from __future__ import annotations

from typing import Any

from elara_omni import workrooms
from elara_omni.feature_plugins import FeaturePlugin
from elara_omni.router import OmniRouter, RequestContext


def register_self_evolve_routes(router: OmniRouter, engine: Any) -> None:
    """Register all 7 `/api/self-evolve/*` endpoints under owner `self_evolve`."""

    @router.get("/api/self-evolve/catalog", owner="self_evolve")
    def _catalog(ctx: RequestContext) -> None:
        from elara_omni.self_evolve import CURATED_REPOS, search_trending_repos

        q = ctx.query_one("q").strip()
        repos = (
            search_trending_repos(q)
            if q
            else [
                {
                    "repo": c["repo"],
                    "stars": 0,
                    "language": "",
                    "category": c["category"],
                    "description": c["summary"],
                    "url": f"https://github.com/{c['repo']}",
                }
                for c in CURATED_REPOS
            ]
        )
        ctx.send_json({"repos": repos, "proposals": engine.self_evolve.list_proposals()})

    @router.get("/api/self-evolve/preview", owner="self_evolve")
    def _preview(ctx: RequestContext) -> None:
        pid = ctx.query_one("id").strip()
        try:
            ctx.send_json(engine.self_evolve.preview_merge(pid))
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=400)

    @router.post("/api/self-evolve/scout", owner="self_evolve")
    def _scout(ctx: RequestContext) -> None:
        body = ctx.read_json()
        repo = str(body.get("repo") or "").strip()
        target = str(body.get("target") or "elara-omni").strip()
        focus = str(body.get("focus") or "").strip()
        try:
            prop = engine.self_evolve.scout_and_propose(repo, target=target, focus=focus)
            ctx.send_json({"ok": True, "proposal": prop})
        except ValueError as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    @router.post("/api/self-evolve/trial", owner="self_evolve")
    def _trial(ctx: RequestContext) -> None:
        body = ctx.read_json()
        pid = str(body.get("id") or "").strip()
        try:
            prop = engine.self_evolve.start_workroom_trial(pid)
            ctx.send_json({"ok": True, "proposal": prop})
        except ValueError as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    @router.post("/api/self-evolve/merge", owner="self_evolve")
    def _merge(ctx: RequestContext) -> None:
        body = ctx.read_json()
        pid = str(body.get("id") or "").strip()
        files = body.get("files")
        try:
            res = engine.self_evolve.apply_merge(
                pid,
                confirmed=body.get("confirmed") is True,
                files=files if isinstance(files, list) else None,
            )
            ctx.send_json(res)
        except workrooms.MergeConflictError as exc:
            ctx.send_json({"error": str(exc), "conflicts": exc.conflicts}, status=409)
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=400)

    @router.post("/api/self-evolve/undo", owner="self_evolve")
    def _undo(ctx: RequestContext) -> None:
        body = ctx.read_json()
        pid = str(body.get("id") or "").strip()
        try:
            res = engine.self_evolve.undo_merge(pid, confirmed=body.get("confirmed") is True)
            ctx.send_json(res)
        except workrooms.MergeConflictError as exc:
            ctx.send_json({"error": str(exc), "conflicts": exc.conflicts}, status=409)
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=400)

    @router.delete("/api/self-evolve/proposals/{pid}", owner="self_evolve")
    def _delete_proposal(ctx: RequestContext) -> None:
        engine.self_evolve.delete_proposal(ctx.params["pid"])
        ctx.send_json({"ok": True})


PLUGIN = FeaturePlugin(
    id="self_evolve",
    name="自主进化 · 开源精华引擎",
    description="GitHub 灵感侦察 → 代码升级提案 → 隔离工位试改与单测 → 审阅 Diff 合入与撤回",
    version="2.0.0",
    view_id="evolve",
    nav_group="more",
    nav_label="自主进化",
    builtin_html=True,
    register_routes=register_self_evolve_routes,
)
