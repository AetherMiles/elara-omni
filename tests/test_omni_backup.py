"""Unit tests for ELARA Omni offline backup, verify, restore & prune utility."""

from __future__ import annotations

import contextlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from elara_omni.config import PROJECT_ROOT
from elara_omni.store import OmniStore

SCRIPTS_DIR = str(PROJECT_ROOT / "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import backup_omni  # noqa: E402


class TestOmniBackup(unittest.TestCase):
    def _seed_data_dir(self, root: Path) -> None:
        root.mkdir(parents=True, exist_ok=True)
        store = OmniStore(root / "elara_omni.sqlite3")
        store.create_conversation(title="备份验证会话", agent_id="elara", workspace=str(root))
        (root / "bots.json").write_text('[{"id": "b1", "name": "TestBot"}]', encoding="utf-8")
        (root / "memory.md").write_text("# Memory\n- Prefers concise answers\n", encoding="utf-8")
        (root / "settings.json").write_text('{"theme": "mist_blue"}', encoding="utf-8")
        (root / "deepseek_account.json").write_text('{"token": "SECRET"}', encoding="utf-8")
        (root / "avatars").mkdir()
        (root / "avatars" / "av_1.json").write_text('{"id": "av_1"}', encoding="utf-8")
        (root / "mobile_pilot" / "profiles").mkdir(parents=True)
        (root / "mobile_pilot" / "profiles" / "qq_speed.json").write_text(
            '{"profile_id": "qq_speed"}', encoding="utf-8"
        )
        # Large/ephemeral caches that MUST be excluded from backups
        (root / "apk_cache").mkdir()
        (root / "apk_cache" / "big.apk").write_bytes(b"PK" + b"0" * 1024)
        (root / "tts_cache").mkdir()
        (root / "tts_cache" / "voice.mp3").write_bytes(b"ID3")
        (root / "mobile_pilot" / "recordings").mkdir(parents=True)
        (root / "mobile_pilot" / "recordings" / "rec.bin").write_bytes(b"REC")

    def test_create_verify_restore_excludes_caches_and_secrets_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            data_dir = base / "data"
            self._seed_data_dir(data_dir)
            snap = base / "snap_1"
            restored = base / "restored"

            manifest = backup_omni.create_omni_backup(data_dir, snap)
            paths = {rec["path"] for rec in manifest["files"]}
            self.assertIn("elara_omni.sqlite3", paths)
            self.assertIn("bots.json", paths)
            self.assertIn("memory.md", paths)
            self.assertIn("avatars/av_1.json", paths)
            self.assertIn("mobile_pilot/profiles/qq_speed.json", paths)
            # Secrets & ephemeral caches MUST NOT leak into default backup
            self.assertNotIn("deepseek_account.json", paths)
            self.assertFalse(any(p.startswith(("apk_cache/", "tts_cache/")) for p in paths))
            self.assertFalse(any("recordings/" in p for p in paths))

            verified = backup_omni.validate_omni_backup(snap)
            self.assertEqual(len(verified["files"]), len(manifest["files"]))

            backup_omni.restore_omni_backup(snap, restored)
            self.assertEqual((restored / "bots.json").read_text(encoding="utf-8"),
                             (data_dir / "bots.json").read_text(encoding="utf-8"))
            with contextlib.closing(sqlite3.connect(restored / "elara_omni.sqlite3")) as conn:
                cnt = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
                self.assertEqual(cnt, 1)

            # Tampering MUST fail verification
            (snap / "memory.md").write_text("TAMPERED", encoding="utf-8")
            with self.assertRaises(ValueError):
                backup_omni.validate_omni_backup(snap)

            # Existing destination MUST be refused
            with self.assertRaises(FileExistsError):
                backup_omni.restore_omni_backup(snap, restored)

    def test_include_secrets_and_prune_keep_last(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            data_dir = base / "data"
            self._seed_data_dir(data_dir)
            bk_root = base / "backups"
            bk_root.mkdir()
            for idx in range(3):
                snap = bk_root / f"snap_{idx}"
                mf = backup_omni.create_omni_backup(data_dir, snap, include_secrets=True)
                self.assertTrue(mf["include_secrets"])
                self.assertIn("deepseek_account.json", {r["path"] for r in mf["files"]})
                # Give deterministic distinct timestamps
                mf_file = snap / "manifest.json"
                raw = json.loads(mf_file.read_text(encoding="utf-8"))
                raw["created_at"] = f"2027-01-0{idx + 1}T00:00:00+00:00"
                mf_file.write_text(json.dumps(raw), encoding="utf-8")

            pruned = backup_omni.prune_omni_backups(bk_root, keep_last=2)
            self.assertEqual(len(pruned["kept"]), 2)
            self.assertEqual(pruned["removed"], ["snap_0"])
            self.assertFalse((bk_root / "snap_0").exists())

            listed = backup_omni.list_omni_backups(bk_root)
            self.assertEqual(len(listed), 2)
            self.assertEqual(listed[0]["name"], "snap_2")
            self.assertGreater(listed[0]["file_count"], 0)

            nxt = backup_omni.next_backup_destination(bk_root, prefix="omni")
            self.assertFalse(nxt.exists())
            self.assertEqual(nxt.parent, bk_root)

    def test_backup_routes_and_settings_ui_present(self) -> None:
        from elara_omni.router import OmniRouter
        from elara_omni.routes.system_host_routes import register_system_host_routes

        router = OmniRouter()
        register_system_host_routes(router, engine=object())
        for method, path in (
            ("GET", "/api/backup/status"),
            ("POST", "/api/backup/create"),
            ("POST", "/api/backup/prune"),
        ):
            self.assertIsNotNone(router.match(method, path), f"missing route {method} {path}")

        web = PROJECT_ROOT / "elara_omni" / "web"
        html = (web / "index.html").read_text(encoding="utf-8")
        settings_js = (web / "settings_view.js").read_text(encoding="utf-8")
        mob_js = (web / "mobile_local_backend.js").read_text(encoding="utf-8")
        self.assertIn('id="set-backup-card"', html)
        self.assertIn('id="btn-backup-now"', html)
        self.assertIn("/api/backup/create", settings_js)
        self.assertIn("/api/backup/prune", settings_js)
        self.assertIn("/api/backup/status", mob_js)


if __name__ == "__main__":
    unittest.main()
