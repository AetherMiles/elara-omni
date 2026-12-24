"""Official DeepSeek Harness (DSH) Deep Bridge, Scheduled Automation & DeepSeek Chat Importer.

Bridges official `deepseek-ai/deepseek-harness` (`@deepseek-ai/dsh`) capabilities into ELARA Omni:
1. DSH Daemon Manager: doctor check, clean reinstall, start/stop local `dsh web` with shared keys.
2. Scheduled Tasks (`data/schedules.json`): interval or daily HH:MM recurring agent runs.
3. DeepSeek Chat Export Importer: imports official DeepSeek `conversations.json` / `.zip` exports.
"""

from __future__ import annotations

import datetime
import io
import json
import socket
import subprocess
import threading
import time
import uuid
import zipfile
from collections.abc import Callable
from typing import Any

from elara_omni.acp_hub import _build_cli_env, _find_binary, _read_version
from elara_omni.config import DATA_DIR, ModelChannel

SCHEDULES_FILE = DATA_DIR / "schedules.json"


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.6):
            return True
    except OSError:
        return False


class DshDeepBridge:
    """Manages official DSH daemon bridge, recurring schedules, and DeepSeek chat import."""

    def __init__(
        self,
        *,
        on_trigger_schedule: Callable[[dict[str, Any]], None],
        dsh_port: int = 8766,
    ) -> None:
        self._on_trigger = on_trigger_schedule
        self.dsh_port = dsh_port
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._schedules: list[dict[str, Any]] = self._load_schedules()
        self._stop_ev = threading.Event()
        threading.Thread(
            target=self._schedule_loop, name="elara-dsh-scheduler", daemon=True
        ).start()

    # ── 1. Official DSH Daemon Bridge ──

    def dsh_status(self) -> dict[str, Any]:
        bin_path = _find_binary("dsh")
        ver = _read_version(bin_path) if bin_path else ""
        healthy = bool(bin_path and ver)
        running = _port_open(self.dsh_port)
        return {
            "binary_path": bin_path,
            "version": ver,
            "installed": bool(bin_path),
            "healthy": healthy,
            "daemon_running": running,
            "daemon_url": f"http://127.0.0.1:{self.dsh_port}",
            "schedule_count": len(self._schedules),
            "active_schedule_count": sum(1 for s in self._schedules if s.get("enabled")),
        }

    def start_dsh_daemon(
        self, channel: ModelChannel, *, patch_path: str = ""
    ) -> tuple[bool, str]:
        st = self.dsh_status()
        if st["daemon_running"]:
            return True, f"官方 DSH 服务已在运行：{st['daemon_url']}"
        if not st["healthy"]:
            return False, "官方 DSH CLI 尚未完整安装，请先在 Agent 页点击 DSH「安装/重装」。"

        env = _build_cli_env(channel.shared_env_vars())
        cmd = [st["binary_path"], "--profile", "web"]
        if patch_path:
            cmd.extend(["--patch", patch_path])
        cmd.extend(["--port", str(self.dsh_port), "--no-open"])
        try:
            self._proc = subprocess.Popen(
                cmd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for _ in range(18):
                if _port_open(self.dsh_port):
                    return True, f"官方 DSH 服务已启动：{st['daemon_url']}"
                time.sleep(0.3)
            return True, f"官方 DSH 正在启动（端口 {self.dsh_port}），稍候可打开。"
        except Exception as exc:  # noqa: BLE001
            return False, f"启动官方 DSH 失败：{exc}"

    def stop_dsh_daemon(self) -> tuple[bool, str]:
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=3)
            except Exception:  # noqa: BLE001
                try:
                    self._proc.kill()
                except Exception:  # noqa: BLE001
                    pass
            self._proc = None
            return True, "已停止官方 DSH 本地服务。"
        return True, "官方 DSH 本地服务当前未由 ELARA 启动。"

    # ── 2. Recurring Schedules (DSH packages/schedule parity) ──

    def _load_schedules(self) -> list[dict[str, Any]]:
        if SCHEDULES_FILE.exists():
            try:
                raw = json.loads(SCHEDULES_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    return [x for x in raw if isinstance(x, dict)]
            except (OSError, ValueError):
                pass
        return []

    def _save_schedules(self) -> None:
        SCHEDULES_FILE.parent.mkdir(parents=True, exist_ok=True)
        SCHEDULES_FILE.write_text(
            json.dumps(self._schedules, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def list_schedules(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(x) for x in self._schedules]

    def add_schedule(
        self,
        *,
        name: str,
        prompt: str,
        kind: str = "daily",
        time_hhmm: str = "09:00",
        interval_minutes: int = 60,
        agent_id: str = "elara",
    ) -> dict[str, Any]:
        item = {
            "id": f"sch_{uuid.uuid4().hex[:8]}",
            "name": name.strip() or prompt.strip()[:18] or "定时任务",
            "prompt": prompt.strip(),
            "kind": kind if kind in ("daily", "interval") else "daily",
            "time_hhmm": time_hhmm.strip() or "09:00",
            "interval_minutes": max(5, min(1440, int(interval_minutes or 60))),
            "agent_id": agent_id or "elara",
            "enabled": True,
            "last_run_at": "",
            "last_run_ts": 0.0,
            "run_count": 0,
        }
        with self._lock:
            self._schedules.insert(0, item)
            self._save_schedules()
        return item

    def toggle_schedule(self, sched_id: str, enabled: bool) -> list[dict[str, Any]]:
        with self._lock:
            for item in self._schedules:
                if item.get("id") == sched_id:
                    item["enabled"] = bool(enabled)
            self._save_schedules()
            return [dict(x) for x in self._schedules]

    def delete_schedule(self, sched_id: str) -> list[dict[str, Any]]:
        with self._lock:
            self._schedules = [x for x in self._schedules if x.get("id") != sched_id]
            self._save_schedules()
            return [dict(x) for x in self._schedules]

    def trigger_now(self, sched_id: str) -> bool:
        target: dict[str, Any] | None = None
        with self._lock:
            for item in self._schedules:
                if item.get("id") == sched_id:
                    item["last_run_ts"] = time.time()
                    item["last_run_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
                    item["run_count"] = int(item.get("run_count") or 0) + 1
                    target = dict(item)
                    break
            if target:
                self._save_schedules()
        if target:
            self._on_trigger(target)
            return True
        return False

    def _schedule_loop(self) -> None:
        while not self._stop_ev.wait(20.0):
            now_dt = datetime.datetime.now()
            now_ts = time.time()
            hhmm = now_dt.strftime("%H:%M")
            today = now_dt.strftime("%Y-%m-%d")
            due: list[dict[str, Any]] = []
            with self._lock:
                changed = False
                for item in self._schedules:
                    if not item.get("enabled") or not item.get("prompt"):
                        continue
                    last_ts = float(item.get("last_run_ts") or 0.0)
                    last_at = str(item.get("last_run_at") or "")
                    should_run = False
                    if item.get("kind") == "daily":
                        if item.get("time_hhmm") == hhmm and not last_at.startswith(today):
                            should_run = True
                    else:
                        iv_sec = max(300, int(item.get("interval_minutes") or 60) * 60)
                        if last_ts == 0.0 or (now_ts - last_ts) >= iv_sec:
                            should_run = True
                    if should_run:
                        item["last_run_ts"] = now_ts
                        item["last_run_at"] = now_dt.strftime("%Y-%m-%d %H:%M")
                        item["run_count"] = int(item.get("run_count") or 0) + 1
                        due.append(dict(item))
                        changed = True
                if changed:
                    self._save_schedules()
            for task in due:
                try:
                    self._on_trigger(task)
                except Exception:  # noqa: BLE001
                    pass

    # ── 3. Official DeepSeek Chat Export Importer (deepseek-chat-import parity) ──

    @staticmethod
    def parse_deepseek_export(raw_bytes: bytes, filename: str = "") -> list[dict[str, Any]]:
        """Parse official DeepSeek Chat export `.json` or `.zip` into normalized conversations."""
        payload_text = ""
        if filename.lower().endswith(".zip") or raw_bytes[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
                cand = next(
                    (
                        n
                        for n in zf.namelist()
                        if n.lower().endswith("conversations.json") or n.lower().endswith(".json")
                    ),
                    "",
                )
                if not cand:
                    raise ValueError("ZIP 压缩包中未找到 DeepSeek 导出的 JSON 文件。")
                payload_text = zf.read(cand).decode("utf-8", "replace")
        else:
            payload_text = raw_bytes.decode("utf-8", "replace")

        data = json.loads(payload_text)
        items = data if isinstance(data, list) else (data.get("conversations") or [data])
        imported: list[dict[str, Any]] = []
        for conv in items:
            if not isinstance(conv, dict):
                continue
            title = str(conv.get("title") or "DeepSeek 导入对话").strip()[:48]
            msgs: list[tuple[str, str]] = []
            # Format A: official DeepSeek `mapping` tree
            mapping = conv.get("mapping")
            if isinstance(mapping, dict):
                for node in mapping.values():
                    if not isinstance(node, dict):
                        continue
                    m = node.get("message")
                    if not isinstance(m, dict):
                        continue
                    frags = m.get("fragments") or []
                    if isinstance(frags, list) and frags:
                        for f in frags:
                            if not isinstance(f, dict):
                                continue
                            ftype = str(f.get("type") or "").upper()
                            txt = str(f.get("content") or "").strip()
                            if not txt:
                                continue
                            if ftype == "REQUEST":
                                msgs.append(("user", txt))
                            elif ftype in ("RESPONSE", "ANSWER"):
                                msgs.append(("assistant", txt))
                    else:
                        role = str(m.get("role") or "").lower()
                        txt = str(m.get("content") or "").strip()
                        if role in ("user", "assistant") and txt:
                            msgs.append((role, txt))
            # Format B: plain `messages` array
            elif isinstance(conv.get("messages"), list):
                for m in conv["messages"]:
                    if not isinstance(m, dict):
                        continue
                    role = str(m.get("role") or "").lower()
                    txt = str(m.get("content") or "").strip()
                    if role in ("user", "assistant") and txt:
                        msgs.append((role, txt))
            if msgs:
                imported.append({"title": title, "messages": msgs[:60]})
        return imported
