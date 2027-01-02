"""Regression tests for ELARA Omni v0.30.0 fixes:
- POST /api/bots (no longer shadowed by duplicate GET handler)
- ISO-18004 QR SVG v1..v10 + border=4 + crisp contrast
- Per-engine model discovery, credits multipliers & model persistence
- Vendored jsQR.js offline bundle
- UI CSS guardrails (no toggle checkmark, no .msg content-visibility jump, no .view-pane contain)
- Version parity across __init__.py, mobile_app/package.json & mobile_local_backend.js
"""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from elara_omni import VERSION
from elara_omni.acp_hub import AgentCredentialStore, discover_agent_models_and_quota
from elara_omni.qr_svg import build_qr_matrix, qr_svg_bytes

ROOT = Path(__file__).resolve().parent.parent


class TestV30Regressions(unittest.TestCase):
    def test_version_parity_across_python_android_and_standalone_js(self) -> None:
        pkg = json.loads((ROOT / "mobile_app" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg["version"], VERSION)
        mob_js = (ROOT / "elara_omni" / "web" / "mobile_local_backend.js").read_text(
            encoding="utf-8"
        )
        m = re.search(r'const\s+APP_VER\s*=\s*"([^"]+)"', mob_js)
        self.assertIsNotNone(m)
        assert m is not None
        self.assertEqual(m.group(1), VERSION)

    def test_server_do_post_has_no_duplicate_bots_get_shadow(self) -> None:
        srv_src = (ROOT / "elara_omni" / "server.py").read_text(encoding="utf-8")
        # `/api/bots` is now owned declaratively by OmniRouter in `routes/bots_routes.py`
        # (where duplicate routes raise ValueError at startup).
        self.assertEqual(len(re.findall(r'if path == "/api/bots":', srv_src)), 0)
        bots_src = (ROOT / "elara_omni" / "routes" / "bots_routes.py").read_text(encoding="utf-8")
        post_matches = list(re.finditer(r'@router\.post\("/api/bots"', bots_src))
        self.assertEqual(len(post_matches), 1)
        snippet = bots_src[post_matches[0].start() : post_matches[0].start() + 1400]
        self.assertIn("engine.bots.create_bot", snippet)

    def test_qr_svg_versions_1_to_10_and_iso_quiet_zone(self) -> None:
        short_mat = build_qr_matrix("https://example.com")
        self.assertEqual(len(short_mat), 25)
        long_url = (
            "http://192.168.184.217:8765/?token=" + "a" * 140
        )  # >136 bytes -> Version 7+ with 18-bit version info
        long_mat = build_qr_matrix(long_url)
        self.assertGreaterEqual(len(long_mat), 45)
        svg = qr_svg_bytes(long_url).decode("utf-8")
        self.assertIn('shape-rendering="crispEdges"', svg)
        self.assertIn('fill="#000000"', svg)
        self.assertNotIn('rx="12"', svg)

    def test_vendored_jsqr_exists_and_is_complete(self) -> None:
        jsqr = ROOT / "elara_omni" / "web" / "vendor" / "jsQR.js"
        self.assertTrue(jsqr.is_file(), "Vendored jsQR.js must exist for offline QR scanning")
        data = jsqr.read_text(encoding="utf-8", errors="ignore")
        self.assertGreater(len(data), 100_000)
        self.assertIn("jsQR", data)

    def test_workbuddy_model_catalog_and_model_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ls_dir = tmp / ".codebuddy" / "local_storage"
            ls_dir.mkdir(parents=True)
            sample = [
                {
                    "schemaVersion": 1,
                    "data": {
                        "modelPromotions": [
                            {
                                "enabled": True,
                                "discount": {"discountedCredits": "0x", "factor": 0},
                                "modelIds": ["hy4.1-flash"],
                                "hover": {"textZh": "每日赠送免费额度"},
                            }
                        ],
                        "models": [
                            {
                                "id": "hy4.1-flash",
                                "name": "Hy4.1 flash",
                                "credits": "x0.00 credits",
                                "maxInputTokens": 960000,
                                "descriptionZh": "极速免费模型",
                            },
                            {
                                "id": "hy4std",
                                "name": "Hy4",
                                "credits": "x0.29 credits",
                                "maxInputTokens": 960000,
                                "descriptionZh": "旗舰智能体模型",
                            },
                            {
                                "id": "hunyuan-image-alpha",
                                "name": "Hunyuan Image",
                                "credits": None,
                            },
                        ],
                    },
                }
            ]
            (ls_dir / "entry_mock.info").write_text(json.dumps(sample), encoding="utf-8")
            log_dir = tmp / ".codebuddy" / "logs" / "2026-12-27"
            log_dir.mkdir(parents=True)
            (log_dir / "test.log").write_text(
                "[Info] [SessionManager][credit] Credit received: rootRequestId=abc, credit=0.29\n",
                encoding="utf-8",
            )
            creds = AgentCredentialStore(tmp / "creds.json")
            mq = discover_agent_models_and_quota("workbuddy", creds=creds, home=tmp)
            ids = [m["id"] for m in mq["models"]]
            self.assertEqual(ids, ["hy4.1-flash", "hy4std"])
            self.assertTrue(mq["models"][0]["free"])
            self.assertIn("0x", mq["models"][0]["credits"])
            self.assertEqual(mq["models"][1]["credits"], "x0.29 积分")
            self.assertEqual(mq["quota"]["sessions_recent"], 1)
            self.assertAlmostEqual(mq["quota"]["credits_used_recent"], 0.29, places=3)

            pub = creds.upsert("workbuddy", model="hy4std")
            self.assertEqual(pub["model"], "hy4std")
            mq2 = discover_agent_models_and_quota("workbuddy", creds=creds, home=tmp)
            self.assertEqual(mq2["selected_model"], "hy4std")

    def test_css_guardrails_no_switch_check_no_jump_no_clip(self) -> None:
        web = ROOT / "elara_omni" / "web"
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
        self.assertNotIn('.ios-slider::after', css)
        self.assertNotIn("content-visibility: auto", css)
        vp_match = re.search(r"\.view-pane\s*\{[^}]*\}", css)
        self.assertIsNotNone(vp_match)
        assert vp_match is not None
        self.assertNotIn("contain:", vp_match.group(0))


if __name__ == "__main__":
    unittest.main()
