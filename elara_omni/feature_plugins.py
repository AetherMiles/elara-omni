"""Full-stack FeaturePlugin discovery & registry for ELARA Omni's extensible microkernel.

Drop a self-contained feature folder under `elara_omni/modules/<id>/plugin.py` (or
user-side `data/feature_plugins/<id>/plugin.py`) exposing `PLUGIN = FeaturePlugin(...)`
to automatically wire:
  1. Backend API routes onto `OmniRouter` (with automatic duplicate-route protection)
  2. Sandboxed static frontend files under `/modules/<plugin_id>/<file>`
  3. Optional LLM agent tools onto `ToolRegistry`
  4. Dynamic frontend module metadata via `GET /api/modules`
"""

from __future__ import annotations

import importlib
import importlib.util
import mimetypes
import os
import pkgutil
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from elara_omni.config import DATA_DIR
from elara_omni.router import OmniRouter, RequestContext

BUILTIN_MODULES_DIR = Path(__file__).resolve().parent / "modules"
USER_FEATURE_PLUGINS_DIR = DATA_DIR / "feature_plugins"


@dataclass(frozen=True)
class FeaturePlugin:
    """Declarative full-stack feature module specification."""

    id: str
    name: str
    description: str = ""
    version: str = "1.0.0"
    view_id: str = ""
    nav_group: str = "more"  # "main" | "more" | "hidden"
    nav_label: str = ""
    icon_svg: str = ""
    builtin_html: bool = False  # True if HTML <section> is pre-baked in index.html
    static_dir: Path | None = None
    web_scripts: tuple[str, ...] = ()
    web_styles: tuple[str, ...] = ()
    register_routes: Callable[[OmniRouter, Any], None] | None = None
    register_tools: Callable[[Any], None] | None = None
    source: str = "builtin"  # "builtin" | "user"
    can_toggle: bool = True
    enabled: bool = True


class FeatureRegistry:
    """Discovers, validates, and wires all built-in and user full-stack feature plugins."""

    def __init__(self) -> None:
        self._plugins: dict[str, FeaturePlugin] = {}

    def register(self, plugin: FeaturePlugin) -> None:
        if not plugin.enabled:
            return
        if plugin.id in self._plugins:
            raise ValueError(f"Duplicate FeaturePlugin id: {plugin.id!r}")
        self._plugins[plugin.id] = plugin

    def discover(self) -> list[FeaturePlugin]:
        # 1. Built-in pluggable modules under `elara_omni/modules/<id>/plugin.py`
        if BUILTIN_MODULES_DIR.is_dir():
            pkgs = sorted(
                pkgutil.iter_modules([str(BUILTIN_MODULES_DIR)]),
                key=lambda m: m.name,
            )
            for info in pkgs:
                if info.name.startswith("_"):
                    continue
                mod_name = f"elara_omni.modules.{info.name}.plugin"
                try:
                    mod = importlib.import_module(mod_name)
                except ModuleNotFoundError as exc:
                    if exc.name == mod_name:
                        continue
                    raise
                spec = getattr(mod, "PLUGIN", None)
                if (
                    isinstance(spec, FeaturePlugin)
                    and spec.enabled
                    and spec.id not in self._plugins
                ):
                    self.register(spec)

        # 2. Optional user drop-in modules under `data/feature_plugins/<id>/plugin.py`
        if USER_FEATURE_PLUGINS_DIR.is_dir():
            for folder in sorted(USER_FEATURE_PLUGINS_DIR.iterdir(), key=lambda p: p.name):
                pfile = folder / "plugin.py"
                if not folder.is_dir() or folder.name.startswith("_") or not pfile.is_file():
                    continue
                try:
                    m_spec = importlib.util.spec_from_file_location(
                        f"elara_user_feature_{folder.name}", pfile
                    )
                    if m_spec is None or m_spec.loader is None:
                        continue
                    mod = importlib.util.module_from_spec(m_spec)
                    m_spec.loader.exec_module(mod)
                    plugin = getattr(mod, "PLUGIN", None)
                    if (
                        isinstance(plugin, FeaturePlugin)
                        and plugin.enabled
                        and plugin.id not in self._plugins
                    ):
                        self.register(replace(plugin, source="user"))
                except Exception:  # noqa: BLE001
                    continue
        return list(self._plugins.values())

    def mount_routes(self, router: OmniRouter, engine: Any) -> None:
        for plugin in self._plugins.values():
            if plugin.register_routes is not None:
                plugin.register_routes(router, engine)

        def _disabled_set() -> set[str]:
            if engine is None or not hasattr(engine, "settings"):
                return set()
            return set(engine.settings.get().disabled_modules or ())

        @router.get("/api/modules", auth_required=True, owner="feature_registry")
        def _list_modules(ctx: RequestContext) -> None:
            ctx.send_json({"ok": True, "modules": self.manifest_list(router, _disabled_set())})

        @router.post("/api/modules/toggle", auth_required=True, owner="feature_registry")
        def _toggle_module(ctx: RequestContext) -> None:
            body = ctx.read_json()
            pid = str(body.get("id") or "").strip()
            plugin = self._plugins.get(pid)
            if plugin is None:
                ctx.send_json({"ok": False, "error": f"未找到模块: {pid}"}, status=404)
                return
            if not plugin.can_toggle:
                ctx.send_json({"ok": False, "error": "该核心模块不允许关闭"}, status=400)
                return
            want_active = bool(body.get("enabled", True))
            cur_disabled = _disabled_set()
            if want_active:
                cur_disabled.discard(pid)
            else:
                cur_disabled.add(pid)
            if engine is not None and hasattr(engine, "settings"):
                engine.settings.update({"disabled_modules": sorted(cur_disabled)})
            ctx.send_json(
                {
                    "ok": True,
                    "id": pid,
                    "active": want_active,
                    "modules": self.manifest_list(router, cur_disabled),
                }
            )

    def mount_tools(self, tool_registry: Any) -> None:
        for plugin in self._plugins.values():
            if plugin.register_tools is not None:
                plugin.register_tools(tool_registry)

    def serve_static(self, path: str) -> tuple[bytes, str] | None:
        """Safely read `/modules/<plugin_id>/<relpath>` strictly jailed inside `static_dir`."""
        prefix = "/modules/"
        if not path.startswith(prefix):
            return None
        rest = path[len(prefix) :].lstrip("/")
        if "/" not in rest or ".." in rest or "\\" in rest:
            return None
        pid, rel = rest.split("/", 1)
        plugin = self._plugins.get(pid)
        if plugin is None or plugin.static_dir is None or not rel:
            return None
        root = plugin.static_dir.resolve()
        target = (root / rel).resolve()
        if not str(target).startswith(str(root) + os.sep) or not target.is_file():
            return None
        ctype, _ = mimetypes.guess_type(str(target))
        if ctype and ctype.startswith("image/"):
            final_ct = ctype
        else:
            final_ct = f"{ctype or 'application/octet-stream'}; charset=utf-8"
        return target.read_bytes(), final_ct

    def get(self, plugin_id: str) -> FeaturePlugin | None:
        return self._plugins.get(plugin_id)

    def list_plugins(self) -> list[FeaturePlugin]:
        return list(self._plugins.values())

    def manifest_list(
        self,
        router: OmniRouter | None = None,
        disabled_ids: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        disabled = disabled_ids or set()
        out: list[dict[str, Any]] = []
        for p in self._plugins.values():
            scripts = [f"/modules/{p.id}/{s.lstrip('/')}" for s in p.web_scripts]
            styles = [f"/modules/{p.id}/{s.lstrip('/')}" for s in p.web_styles]
            route_count = len(router.routes_summary(owner=p.id)) if router is not None else 0
            out.append(
                {
                    "id": p.id,
                    "name": p.name,
                    "description": p.description,
                    "version": p.version,
                    "view_id": p.view_id or p.id,
                    "nav_group": p.nav_group,
                    "nav_label": p.nav_label or p.name,
                    "icon_svg": p.icon_svg,
                    "builtin_html": p.builtin_html,
                    "source": p.source,
                    "can_toggle": p.can_toggle,
                    "active": p.id not in disabled,
                    "web_scripts": scripts,
                    "web_styles": styles,
                    "route_count": route_count,
                }
            )
        return out
