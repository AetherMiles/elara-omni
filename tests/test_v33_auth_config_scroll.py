"""Regression tests for ELARA Omni v0.33.0:
- WorkBuddy 401 session-expiry detection (even when CLI exits with code 0) + auto-heal on re-login
- Unified 'active now' engine/model/billing banner + streamlined Agent & Model sheets
- Full-area scrollable left sidebar (.sb-scroll-body) & right inspector scroll guarantees
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from elara_omni import VERSION
from elara_omni.acp_hub import AgentCredentialStore, detect_cli_auth_error, probe_agent_auth

ROOT = Path(__file__).resolve().parent.parent


class TestV33AuthConfigScroll(unittest.TestCase):
    def test_detect_cli_auth_error_catches_workbuddy_401_exit0_output(self) -> None:
        sample = (
            "401 Authentication required. Please use /login command to sign in to your account "
            "(auth-type:cli-external-link,token-type:Bearer,token-length:1659) "
            "(proxy: http://127.0.0.1:7690 -> https://copilot.tencent.com)"
        )
        err = detect_cli_auth_error(sample)
        self.assertTrue(err)
        self.assertIn("401", err)
        self.assertEqual(detect_cli_auth_error("正常"), "")

    def test_credential_store_tracks_auth_expiry_and_clears_on_pat_or_verify(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = AgentCredentialStore(Path(td) / "creds.json")
            store.record_auth_expired("workbuddy", "HTTP 401 过期", auth_file_mtime=9_999_999_999.0)
            pub = store.public_get("workbuddy")
            self.assertTrue(pub["auth_expired"])
            self.assertFalse(pub["verified_auth"])

            # probe_agent_auth must report expired (not fake authenticated) while mtime hasn't grown
            auth = probe_agent_auth("workbuddy", creds=store)
            self.assertFalse(auth["authenticated"])

            # Saving an official PAT immediately clears expired flag
            store.upsert("workbuddy", pat_token="cb_live_test_token_1234567890")
            pub2 = store.public_get("workbuddy")
            self.assertFalse(pub2["auth_expired"])
            auth2 = probe_agent_auth("workbuddy", creds=store)
            self.assertTrue(auth2["authenticated"])

    def test_v33_ui_sidebar_scroll_and_unified_active_now_cards(self) -> None:
        self.assertTrue(VERSION.startswith("0."))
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
            'id="sb-scroll-body"',
            'id="hub-active-now"',
            'id="agents-active-now"',
            'id="insp-row-engine"',
            'id="insp-billing-sub"',
            'id="sheet-agents-quick"',
            'class="agent-adv-details"',
        ):
            self.assertIn(needle, html)
        for cls in (".sb-scroll-body", ".active-now-card", ".sheet-engine-strip"):
            self.assertIn(cls, css)


if __name__ == "__main__":
    unittest.main()
