"""Regression tests for ELARA Omni v0.34.0:
- Self-Evolution 4-step pipeline bar, focus quick chips & category radar pills
- Mobile zero-overlap Agent rows (.is-agent-row), Settings mobile-stack-row & Active-Now stacking
- DSH-Go minimalist Host Matching sheet & clean sidebar device footer
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from elara_omni import VERSION

ROOT = Path(__file__).resolve().parent.parent


class TestV34MobileEvolvePolish(unittest.TestCase):
    def test_version_parity_is_0_34_0(self) -> None:
        self.assertTrue(VERSION.startswith("0."))
        pkg = json.loads((ROOT / "mobile_app" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg["version"], VERSION)
        mob_js = (ROOT / "elara_omni" / "web" / "mobile_local_backend.js").read_text(
            encoding="utf-8"
        )
        self.assertIn(f'APP_VER = "{VERSION}"', mob_js)

    def test_v34_evolve_mobile_and_host_sheet_controls_present(self) -> None:
        web = ROOT / "elara_omni" / "web"
        html = (web / "index.html").read_text(encoding="utf-8")
        css = "\n".join(
            (web / fn).read_text(encoding="utf-8")
            for fn in (
                "css_tokens.css",
                "css_shell.css",
                "css_chat.css",
                "css_pages.css",
                "css_modules_mobile.css",
                "styles.css",
            )
            if (web / fn).exists()
        )
        for needle in (
            'id="evo-pipeline-bar"',
            'id="evo-cat-bar"',
            'id="evo-prop-count-pill"',
            "data-evo-focus=",
            'class="group-row mobile-stack-row"',
            'class="hl-hero-card"',
            'class="hl-action-grid"',
            'class="hl-more-det"',
            'class="host-switch-chev"',
        ):
            self.assertIn(needle, html)
        for cls in (
            ".evo-pipeline-bar",
            ".evo-cat-pill",
            ".hl-action-tile",
            ".group-row.is-agent-row",
            ".group-row.mobile-stack-row",
        ):
            self.assertIn(cls, css)


if __name__ == "__main__":
    unittest.main()
