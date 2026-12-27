"""Regression tests for ELARA Omni v0.31.0 UX & Trustworthiness Audit fixes:
- External CLI reasoning / `dsh: reasoning:` separation from final Chinese answer
- Low-sample confidence labeling & Bayesian shrinkage in CapabilityLab recommend_members
- Model/Hive sheet explicit close & sticky footer, Skydive 1024x640 top dock, Bot stepper
"""

from __future__ import annotations

import unittest
from pathlib import Path

from elara_omni.capabilities import recommend_members
from elara_omni.engine import OmniEngine

ROOT = Path(__file__).resolve().parent.parent


class TestV31UxAudit(unittest.TestCase):
    def test_split_external_reasoning_separates_dsh_reasoning_and_think_tags(self) -> None:
        raw = (
            "Could try using pwsh to inspect.\n\n"
            "dsh: reasoning:\n"
            "No approval channel available, so let me reply in Chinese.\n\n"
            "已完成检查，当前系统状态一切正常，所有依赖均已就绪。"
        )
        ans, reason = OmniEngine.split_external_reasoning_and_answer(raw)
        self.assertIn("已完成检查", ans)
        self.assertNotIn("dsh: reasoning", ans)
        self.assertNotIn("Could try using pwsh", ans)
        self.assertIn("No approval channel", reason)

        raw_think = "<think>internal english chain of thought</think>\n最终中文答复在这里。"
        ans2, reason2 = OmniEngine.split_external_reasoning_and_answer(raw_think)
        self.assertEqual(ans2, "最终中文答复在这里。")
        self.assertEqual(reason2, "internal english chain of thought")

    def test_recommend_members_marks_low_sample_and_shrinks_1_of_1_score(self) -> None:
        agents = [
            {"id": "elara", "name": "ELARA Omni", "builtin": True, "installed": True},
            {"id": "workbuddy", "name": "WorkBuddy", "builtin": False, "installed": True},
        ]
        history = {
            "workbuddy": {"chat": {"done": 1, "error": 0}, "hive": {}, "trials": []},
            "elara": {"chat": {}, "hive": {}, "trials": []},
        }
        recs = recommend_members(agents, history)
        wb = next(r for r in recs if r["agent_id"] == "workbuddy")
        self.assertEqual(wb["confidence"], "low")
        self.assertIn("低样本", wb["confidence_label"])
        self.assertEqual(wb["basis_type"], "history_only")
        self.assertLess(wb["rank_score"], 65.0)
        self.assertIn("低样本", wb["reason"])

        el = next(r for r in recs if r["agent_id"] == "elara")
        self.assertEqual(el["confidence"], "none")
        self.assertEqual(el["confidence_label"], "待实测")

    def test_v31_ui_controls_present_in_html_and_styles(self) -> None:
        html = (ROOT / "elara_omni" / "web" / "index.html").read_text(encoding="utf-8")
        for needle in (
            'id="btn-model-sheet-close"',
            'id="btn-hive-sheet-close"',
            'id="btn-hive-sheet-cancel"',
            'id="hv-preflight-card"',
            'id="sky-sticky-dock"',
            'id="sky-st-share"',
            'id="sky-st-listen"',
            'id="sky-st-ctrl"',
            "工作区内修改（写前确认）",
        ):
            self.assertIn(needle, html)


if __name__ == "__main__":
    unittest.main()
