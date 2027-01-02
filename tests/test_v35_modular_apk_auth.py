"""Regression tests for ELARA Omni v0.35.0:
- APK cache staleness detection, semantic version comparison & old APK cache pruning
- WorkBuddy local auth metadata timestamp expiry check & permanent API Key console link
- Modularized frontend (auth_models/host_link/cortex_ui) & backend (pairing/stt_audio)
- 390px mobile chat topbar polish + chat auth expiry warning banner + standalone backend parity
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from elara_omni import VERSION
from elara_omni.acp_hub import _AGENT_AUTH_META, _workbuddy_auth_file_expired
from elara_omni.apk_relay import ApkRelay, is_cache_stale, version_tuple
from elara_omni.pairing import create_devhub_handoff, get_devhub_handoff, get_short_pin
from elara_omni.stt_audio import _decode_audio_to_f32_16k

ROOT = Path(__file__).resolve().parent.parent


class TestV35ModularApkAuth(unittest.TestCase):
    def test_version_parity_is_0_35_0(self) -> None:
        self.assertTrue(VERSION.startswith("0."))
        pkg = json.loads((ROOT / "mobile_app" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg["version"], VERSION)
        mob_js = (ROOT / "elara_omni" / "web" / "mobile_local_backend.js").read_text(
            encoding="utf-8"
        )
        self.assertIn(f'APP_VER = "{VERSION}"', mob_js)
        self.assertIn("running_hive_count", mob_js)
        self.assertIn("/api/agents/verify-auth", mob_js)

    def test_apk_relay_staleness_and_prune_old_caches(self) -> None:
        self.assertEqual(version_tuple("v0.35.0"), (0, 35, 0))
        self.assertTrue(is_cache_stale("0.24.0", "0.35.0"))
        self.assertTrue(is_cache_stale("", "0.35.0"))
        self.assertFalse(is_cache_stale("0.35.0", "0.35.0"))
        self.assertFalse(is_cache_stale("0.36.0", "0.35.0"))

        with tempfile.TemporaryDirectory() as td:
            cdir = Path(td)
            relay = ApkRelay(cache_dir=cdir)
            for idx, v in enumerate(("0.20.0", "0.21.0", "0.22.0", "0.24.0")):
                fp = cdir / f"ELARA-Omni-v{v}.apk"
                fp.write_bytes(b"PK\x03\x04" + b"0" * 2048)
                ts = time.time() - (100 - idx * 10)
                os.utime(fp, (ts, ts))
            (cdir / "latest_meta.json").write_text(
                json.dumps({"version": "0.24.0", "filename": "ELARA-Omni-v0.24.0.apk"}),
                encoding="utf-8",
            )
            info = relay.cached_info()
            self.assertTrue(info["cached"])
            self.assertTrue(info["stale"])
            self.assertEqual(info["host_version"], VERSION)
            self.assertEqual(info["cache_count"], 4)

            removed = relay.prune_old_caches(keep=2, protect_filename="ELARA-Omni-v0.24.0.apk")
            self.assertEqual(removed, 2)
            remaining = sorted(p.name for p in cdir.glob("*.apk"))
            self.assertEqual(remaining, ["ELARA-Omni-v0.22.0.apk", "ELARA-Omni-v0.24.0.apk"])

    def test_workbuddy_local_auth_metadata_expiry_detection(self) -> None:
        wb_meta = _AGENT_AUTH_META["workbuddy"]
        self.assertTrue(str(wb_meta.get("pat_docs_url") or "").startswith("https://"))
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            cb = home / ".codebuddy"
            cb.mkdir(parents=True, exist_ok=True)
            past_ms = int((time.time() - 3600) * 1000)
            (cb / "auth.json").write_text(
                json.dumps({"auth": {"expiresAt": past_ms, "refreshExpiresAt": past_ms}}),
                encoding="utf-8",
            )
            self.assertTrue(_workbuddy_auth_file_expired(home=home))

            future_ms = int((time.time() + 36000) * 1000)
            (cb / "auth.json").write_text(
                json.dumps({"auth": {"expiresAt": future_ms}}),
                encoding="utf-8",
            )
            self.assertFalse(_workbuddy_auth_file_expired(home=home))

    def test_extracted_backend_and_frontend_modules_present(self) -> None:
        hid, _ = create_devhub_handoff({"kind": "memory", "title": "t", "content": "body"})
        self.assertIsNotNone(get_devhub_handoff(hid))
        pin, ttl = get_short_pin()
        self.assertEqual(len(pin), 6)
        self.assertGreater(ttl, 0)
        self.assertTrue(callable(_decode_audio_to_f32_16k))

        web = ROOT / "elara_omni" / "web"
        for fname in ("auth_models.js", "host_link.js", "cortex_ui.js"):
            self.assertTrue((web / fname).is_file(), f"missing extracted module {fname}")
        html = (web / "index.html").read_text(encoding="utf-8")
        for needle in (
            'src="/auth_models.js',
            'src="/host_link.js',
            'src="/cortex_ui.js',
            'id="chat-auth-warn-bar"',
            'id="auth-pat-doc-link"',
        ):
            self.assertIn(needle, html)
        st_css = (web / "station.css").read_text(encoding="utf-8")
        self.assertIn("#view-chat #st-route{display:none}", st_css)
        self.assertIn(".chat-auth-warn-bar", st_css)


if __name__ == "__main__":
    unittest.main()
