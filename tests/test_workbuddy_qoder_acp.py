"""Unit tests for WorkBuddy, Qoder multi-mode auth, credential store & ACP stdio protocol."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from elara_omni.acp_hub import (
    BUILTIN_AGENTS,
    AcpAgentHub,
    AgentCredentialStore,
    probe_agent_auth,
    run_acp_stdio_command,
)


class WorkBuddyQoderAcpTests(unittest.TestCase):
    def test_builtin_descriptors_include_workbuddy_and_qoder(self) -> None:
        by_id = {a.id: a for a in BUILTIN_AGENTS}
        self.assertIn("workbuddy", by_id)
        self.assertIn("qoder", by_id)

        wb = by_id["workbuddy"]
        self.assertEqual(wb.npm_package, "@tencent-ai/codebuddy-code")
        self.assertEqual(wb.acp_args, ("--acp",))
        self.assertIn("workbuddy", wb.binary_aliases)
        self.assertEqual(wb.transport, "cli_headless+acp")

        qd = by_id["qoder"]
        self.assertEqual(qd.npm_package, "@qoder-ai/qodercli")
        self.assertEqual(qd.acp_args, ("--acp",))
        self.assertIn("qoder", qd.binary_aliases)
        self.assertIn("qodercn", qd.binary_aliases)
        self.assertEqual(qd.transport, "cli_headless+acp")

    def test_credential_store_masking_env_injection_and_auth_probe(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            creds = AgentCredentialStore(Path(td) / "agent_credentials.json")

            # WorkBuddy: save API Key + CN internal region + ACP transport
            pub_wb = creds.upsert(
                "workbuddy",
                pat_token="cb_secret_token_987654",
                region="internal",
                transport="acp",
            )
            self.assertTrue(pub_wb["has_pat"])
            self.assertNotIn("987654", pub_wb["pat_masked"])
            self.assertEqual(pub_wb["region"], "internal")
            self.assertEqual(pub_wb["transport"], "acp")

            wb_env = creds.env_vars_for("workbuddy")
            self.assertEqual(wb_env.get("CODEBUDDY_API_KEY"), "cb_secret_token_987654")
            self.assertEqual(wb_env.get("CODEBUDDY_INTERNET_ENVIRONMENT"), "internal")

            # Qoder: save PAT + CN region -> populates both QODER and QODERCN PAT vars
            pub_qd = creds.upsert(
                "qoder",
                pat_token="qdr_pat_abcdef123456",
                region="cn",
                transport="cli",
            )
            self.assertTrue(pub_qd["has_pat"])
            self.assertEqual(pub_qd["region"], "cn")
            qd_env = creds.env_vars_for("qoder")
            self.assertEqual(qd_env.get("QODER_PERSONAL_ACCESS_TOKEN"), "qdr_pat_abcdef123456")
            self.assertEqual(qd_env.get("QODERCN_PERSONAL_ACCESS_TOKEN"), "qdr_pat_abcdef123456")

            # Auth probe detects saved PAT without leaking raw token
            wb_auth = probe_agent_auth("workbuddy", creds=creds)
            self.assertTrue(wb_auth["authenticated"])
            self.assertEqual(wb_auth["method"], "pat")
            self.assertIn("国内版", wb_auth["label"])

            qd_auth = probe_agent_auth("qoder", creds=creds)
            self.assertTrue(qd_auth["authenticated"])
            self.assertEqual(qd_auth["method"], "pat")
            self.assertIn("中国区", qd_auth["label"])

            # Hub status reflects active ACP transport label for WorkBuddy
            hub = AcpAgentHub(creds_path=Path(td) / "agent_credentials.json")
            status_map = {a["id"]: a for a in hub.list_agents_status()}
            self.assertEqual(status_map["workbuddy"]["transport"], "acp_stdio")
            self.assertIn("ACP", status_map["workbuddy"]["transport_label"])
            self.assertTrue(status_map["qoder"]["acp_capable"])

            # Clear Qoder PAT
            cleared = creds.upsert("qoder", clear_pat=True)
            self.assertFalse(cleared["has_pat"])
            self.assertEqual(creds.env_vars_for("qoder"), {})

    def test_real_acp_jsonrpc_stdio_streaming_and_fallback(self) -> None:
        mock_acp_script = """
import json, sys

def emit(obj):
    print(json.dumps(obj), flush=True)

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    mid = req.get("id")
    m = req.get("method")
    if m == "initialize":
        emit({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": 1}})
    elif m == "session/new":
        emit({"jsonrpc": "2.0", "id": mid, "result": {"sessionId": "sess-42"}})
    elif m == "session/prompt":
        for chunk in ("你好，", "ACP 就绪！"):
            emit({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": chunk},
                    }
                },
            })
        emit({"jsonrpc": "2.0", "id": mid, "result": {"stopReason": "end_turn"}})
        break
"""
        with tempfile.TemporaryDirectory() as td:
            script_path = Path(td) / "mock_acp.py"
            script_path.write_text(mock_acp_script, encoding="utf-8")
            chunks: list[str] = []
            ok, text, handshake_ok = run_acp_stdio_command(
                [sys.executable, str(script_path)],
                "hello acp",
                Path(td),
                os.environ.copy(),
                on_chunk=chunks.append,
                abort_event=threading.Event(),
                handshake_timeout_s=8.0,
                prompt_timeout_s=15.0,
            )
            self.assertTrue(ok)
            self.assertTrue(handshake_ok)
            self.assertEqual(chunks, ["你好，", "ACP 就绪！"])
            self.assertEqual(text, "你好，ACP 就绪！")

            # Non-ACP process exiting early must report handshake_ok=False so CLI fallback works
            fail_ok, _, fail_hs = run_acp_stdio_command(
                [sys.executable, "-c", "import sys; sys.exit(2)"],
                "hello",
                Path(td),
                os.environ.copy(),
                on_chunk=lambda _s: None,
                abort_event=threading.Event(),
                handshake_timeout_s=5.0,
            )
            self.assertFalse(fail_ok)
            self.assertFalse(fail_hs)

    def test_qoder_unauthenticated_when_no_files_or_env(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            creds = AgentCredentialStore(Path(td) / "agent_credentials.json")
            with (
                mock.patch.dict(os.environ, {}, clear=True),
                mock.patch("pathlib.Path.home", return_value=Path(td)),
            ):
                auth = probe_agent_auth("qoder", creds=creds)
                self.assertFalse(auth["authenticated"])
                self.assertEqual(auth["method"], "none")
                wb_auth = probe_agent_auth("workbuddy", creds=creds)
                self.assertFalse(wb_auth["authenticated"])

    def test_workbuddy_codebuddy_local_storage_and_verified_auth_probe(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            ls_dir = home / ".codebuddy" / "local_storage"
            ls_dir.mkdir(parents=True)
            (ls_dir / "entry_session.info").write_text(
                '{"account":"tencent_user_ok","token":"redacted_session_blob"}',
                encoding="utf-8",
            )
            creds = AgentCredentialStore(home / "agent_credentials.json")
            with (
                mock.patch.dict(os.environ, {}, clear=True),
                mock.patch("pathlib.Path.home", return_value=home),
            ):
                wb_auth = probe_agent_auth("workbuddy", creds=creds)
                self.assertTrue(wb_auth["authenticated"])
                self.assertEqual(wb_auth["method"], "local_cli")
                self.assertIn("WorkBuddy", wb_auth["label"])

            # Verified auth cache fallback works even without local files
            home2 = Path(td) / "empty_home"
            home2.mkdir()
            creds2 = AgentCredentialStore(home2 / "agent_credentials.json")
            creds2.record_verified_auth("codex", True, "实测已登录 Codex 账号")
            with (
                mock.patch.dict(os.environ, {}, clear=True),
                mock.patch("pathlib.Path.home", return_value=home2),
            ):
                cx_auth = probe_agent_auth("codex", creds=creds2)
                self.assertTrue(cx_auth["authenticated"])
                self.assertEqual(cx_auth["label"], "实测已登录 Codex 账号")


if __name__ == "__main__":
    unittest.main()
