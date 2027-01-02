"""Regression tests for ELARA Omni v0.32.0 Deep Interactive Audit fixes:
- P0: Running count alignment, Hive empty-goal required guard, high-sample preference over n=1,
      and 1024x640 full-width stacked right-inspector permission block
- P1: Bot dup-name prevention/warning + folder check, Goal preview sheet, and unified 1M context
- P2: Fresh-entry scroll reset vs back-restore, busy-agent task jump, eval record provenance
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from elara_omni import VERSION
from elara_omni.acp_hub import discover_agent_models_and_quota
from elara_omni.capabilities import recommend_members

ROOT = Path(__file__).resolve().parent.parent


class TestV32DeepAudit(unittest.TestCase):
    def test_high_sample_agent_outranks_n1_low_sample_in_recommendations(self) -> None:
        agents = [
            {"id": "elara", "name": "ELARA Omni", "builtin": True, "installed": True},
            {"id": "workbuddy", "name": "WorkBuddy", "builtin": False, "installed": True},
        ]
        history = {
            "elara": {"chat": {"done": 36, "error": 5}, "hive": {}, "trials": []},
            "workbuddy": {"chat": {"done": 1, "error": 0}, "hive": {}, "trials": []},
        }
        recs = recommend_members(agents, history, mode="divide")
        # ELARA (n=41, medium history confidence) must rank strictly ahead of WorkBuddy (n=1, low)
        self.assertEqual(recs[0]["agent_id"], "elara")
        self.assertIn(recs[0]["confidence"], ("high", "medium"))
        self.assertIn("n=41", recs[0]["confidence_label"])
        self.assertTrue(recs[0]["recommended"])
        wb = next(r for r in recs if r["agent_id"] == "workbuddy")
        self.assertEqual(wb["confidence"], "low")
        self.assertIn("低样本", wb["confidence_label"])
        self.assertLess(wb["rank_score"], 58.0)

    def test_dsh_curated_models_do_not_duplicate_context_window_text(self) -> None:
        info = discover_agent_models_and_quota("dsh", None)
        models = info.get("models") or []
        self.assertTrue(models)
        for m in models:
            self.assertNotIn("1M 上下文", str(m.get("desc", "")))
            self.assertNotIn("1.05M", str(m.get("desc", "")))

    def test_version_parity_is_consistent(self) -> None:
        pkg = json.loads((ROOT / "mobile_app" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg["version"], VERSION)
        mob_js = (ROOT / "elara_omni" / "web" / "mobile_local_backend.js").read_text(
            encoding="utf-8"
        )
        self.assertIn(f'APP_VER = "{VERSION}"', mob_js)

    def test_v32_ui_controls_present_in_html_and_css(self) -> None:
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
            'id="st-live-sub"',
            'id="hv-goal-hint"',
            'id="insp-perm-scope-tag"',
            'id="insp-perm-explain"',
            'id="goal-preview-sheet"',
            'id="gp-title"',
            'id="gp-deadline"',
            'id="gp-milestones"',
            'id="gp-metric"',
            'id="btn-gp-save"',
            "0% · 0 / 1M",
        ):
            self.assertIn(needle, html)
        for cls in (
            ".group-row.is-stacked",
            ".insp-perm-explain",
            ".hv-goal-hint",
            ".btn-run-disabled",
            ".bot-ws-row",
            ".busy-jump-btn",
        ):
            self.assertIn(cls, css)


if __name__ == "__main__":
    unittest.main()
