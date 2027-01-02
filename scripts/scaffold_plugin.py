"""Scaffold a new zero-core-edit full-stack FeaturePlugin for ELARA Omni.

Usage:
    python scripts/scaffold_plugin.py prompt_lab --title "提示词工坊"
    python scripts/scaffold_plugin.py prompt_lab --title "提示词工坊" --dry-run
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")


def build_plugin_files(plugin_id: str, title: str) -> dict[Path, str]:
    if not _ID_RE.fullmatch(plugin_id):
        raise ValueError("plugin_id 须为 2-32 位小写字母/数字/下划线且以字母开头")
    slug = plugin_id.replace("_", "-")
    base = Path("elara_omni/modules") / plugin_id
    test_file = Path("tests") / f"test_plugin_{plugin_id}.py"

    init_py = f'"""Full-stack FeaturePlugin: {title}."""\n'

    plugin_py = f'''"""Auto-discovered full-stack FeaturePlugin `{plugin_id}` for ELARA Omni."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from elara_omni.feature_plugins import FeaturePlugin
from elara_omni.router import OmniRouter, RequestContext

_WEB_DIR = Path(__file__).resolve().parent / "web"


def register_routes(router: OmniRouter, _engine: Any) -> None:
    @router.get("/api/modules/{slug}/status", owner="{plugin_id}")
    def _status(ctx: RequestContext) -> None:
        ctx.send_json({{"ok": True, "plugin": "{plugin_id}", "title": "{title}"}})


PLUGIN = FeaturePlugin(
    id="{plugin_id}",
    name="{title}",
    description="可插拔全栈模块：{title}",
    version="0.1.0",
    view_id="{slug}",
    nav_group="more",
    nav_label="{title}",
    builtin_html=False,
    static_dir=_WEB_DIR,
    web_scripts=("panel.js",),
    web_styles=("panel.css",),
    register_routes=register_routes,
)
'''

    panel_js = f'''// Self-contained frontend panel for ELARA Omni plugin `{plugin_id}`.
window.ElaraModuleFactories = window.ElaraModuleFactories || {{}};
window.ElaraModuleFactories["{plugin_id}"] = function ({{ api, esc, root, moduleMeta }}) {{
  async function show() {{
    if (!root) return;
    const data = await api("/api/modules/{slug}/status");
    root.innerHTML = [
      `<h1 class="page-title">${{esc(moduleMeta?.name || "{title}")}}</h1>`,
      `<p class="page-subtitle">由 <code>modules/{plugin_id}/</code> 自动热插拔加载。</p>`,
      `<div class="group-card pad"><div class="row-title">运行状态</div>`,
      `<div class="row-sub">${{esc(JSON.stringify(data))}}</div></div>`,
    ].join("");
  }}
  return {{ show, pause() {{}} }};
}};
'''

    panel_css = f"/* Scoped styles for ELARA Omni plugin `{plugin_id}` */\n"

    test_py = f'''"""Unit tests for full-stack FeaturePlugin `{plugin_id}`."""

from __future__ import annotations

import unittest

from elara_omni.feature_plugins import FeatureRegistry
from elara_omni.router import OmniRouter


class TestPlugin{plugin_id.title().replace("_", "")}(unittest.TestCase):
    def test_plugin_discovers_and_mounts_routes(self) -> None:
        reg = FeatureRegistry()
        reg.discover()
        plugin = reg.get("{plugin_id}")
        self.assertIsNotNone(plugin)
        router = OmniRouter()
        reg.mount_routes(router, engine=None)
        self.assertIsNotNone(router.match("GET", "/api/modules/{slug}/status"))


if __name__ == "__main__":
    unittest.main()
'''

    return {
        base / "__init__.py": init_py,
        base / "plugin.py": plugin_py,
        base / "web" / "panel.js": panel_js,
        base / "web" / "panel.css": panel_css,
        test_file: test_py,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plugin_id", help="Snake-case plugin id (e.g. prompt_lab)")
    parser.add_argument("--title", default="", help="Chinese/display title")
    parser.add_argument("--dry-run", action="store_true", help="Preview generated files only")
    args = parser.parse_args()

    title = args.title.strip() or args.plugin_id.replace("_", " ").title()
    files = build_plugin_files(args.plugin_id, title)
    if args.dry_run:
        for rel in files:
            print(f"[DRY-RUN] would create: {rel.as_posix()}")
        return 0

    for rel in files:
        if (ROOT / rel).exists():
            raise SystemExit(f"目标文件已存在，已安全中止：{rel.as_posix()}")
    for rel, content in files.items():
        target = ROOT / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        print(f"[CREATED] {rel.as_posix()}")
    print("完成！无需修改 server.py / index.html / app.js，重启 ELARA Omni 即自动挂载。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
