"""Core ELARA Omni Engine: General-Purpose Brain + External ACP Runner + Hive + SSE Event Bus."""

from __future__ import annotations

import concurrent.futures
import dataclasses
import json
import queue
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from elara_omni.acp_hub import AcpAgentHub
from elara_omni.config import ChannelStore, ModelChannel, SettingsStore
from elara_omni.evolution import EvolutionEngine
from elara_omni.providers import call_channel
from elara_omni.skydive import SkydiveController
from elara_omni.store import OmniStore
from elara_omni.tools import (
    McpManager,
    ToolContext,
    ToolOutcome,
    build_omni_registry,
    classify_shell_risk,
)

MAX_TURNS = 12


class EventBus:
    """In-memory pub/sub broadcasting live SSE events to Desktop & Mobile clients."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: dict[str, list[queue.Queue[dict[str, Any]]]] = {}

    def subscribe(self, channel_key: str) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=256)
        with self._lock:
            self._subs.setdefault(channel_key, []).append(q)
        return q

    def unsubscribe(self, channel_key: str, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            lst = self._subs.get(channel_key)
            if lst and q in lst:
                lst.remove(q)

    def publish(self, channel_key: str, event: dict[str, Any]) -> None:
        with self._lock:
            targets = list(self._subs.get(channel_key, [])) + list(self._subs.get("__global__", []))
        for q in targets:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass


class OmniEngine:
    """Unified Host Runtime orchestrating ELARA Built-in, External ACP Agents, and Hive."""

    def __init__(self) -> None:
        self.channels = ChannelStore()
        self.settings = SettingsStore()
        self.store = OmniStore()
        self.evolution = EvolutionEngine()
        self.registry = build_omni_registry()
        self.mcp = McpManager()
        self.hub = AcpAgentHub()
        self.bus = EventBus()

        self._lock = threading.Lock()
        self._aborts: dict[str, threading.Event] = {}
        self._pending_approvals: dict[str, dict[str, Any]] = {}
        self._session_auto: set[str] = set()
        self._tool_states: dict[str, dict[str, Any]] = {}
        self.skydive = SkydiveController(on_emergency_stop=self.emergency_stop_all)

    def emergency_stop_all(self, reason: str = "用户触发急停") -> None:
        with self._lock:
            conv_ids = list(self._aborts.keys())
            for ev in self._aborts.values():
                ev.set()
            for item in list(self._pending_approvals.values()):
                item["decision"] = "deny"
                item["event"].set()
        for cid in conv_ids:
            self.store.update_conversation(cid, status="idle")
        self.bus.publish("__global__", {"type": "emergency_stop", "reason": reason})

    def _build_general_system_prompt(
        self, workspace: str, ch: ModelChannel, *, user_goal: str = ""
    ) -> str:
        ws_note = ""
        if workspace:
            wp = Path(workspace)
            for fname in ("ELARA.md", "AGENTS.md"):
                cand = wp / fname
                if cand.exists() and cand.is_file():
                    raw_r = cand.read_text(encoding="utf-8", errors="ignore")[:1000]
                    ws_note = f"\n[当前工作区规范 {fname}]\n{raw_r}"
                    break
        mem_txt = self.evolution.get_memory().strip()
        mem_note = f"\n[用户长期记忆]\n{mem_txt[:800]}" if mem_txt else ""
        lessons = self.evolution.relevant_lessons(user_goal or "全局", limit=5)
        lesson_note = (
            "\n[过往纠偏避坑经验（务必遵守）]\n" + "\n".join(f"- {ls}" for ls in lessons)
            if lessons
            else ""
        )
        vision_hint = (
            "支持视觉识图：如已附带实时屏幕画面直接观察回答或行动，否则需要时调 capture_screen。"
            if ch.supports_vision
            else "当前为纯文本通道：优先使用命令行/API/软件启动器。"
        )
        return (
            "你是 ELARA Omni，全能个人 AI 助手与电脑管家，运行在用户的 Windows 主机上。\n"
            "你不局限于任何单一项目：日常问答、知识科普、写作分析、联网检索、电脑管控、软件安装、"
            "文件处理与编程开发都同等擅长。\n"
            f"当前默认工作区：{workspace or Path.home()}。\n"
            f"{vision_hint}\n"
            "行为原则：\n"
            "1. 普通问答/聊天直接用自然流畅的中文回答，不需要强行调用工具。\n"
            "2. 需要查实时信息、新闻、最新版本或下载链接时，直接调用 web_search / fetch_url。\n"
            "3. 打开软件直接调用 open_app_or_url（支持 Edge/Chrome/微信/ToDesk 等），"
            "绝不推脱让用户手点开始菜单。\n"
            "4. 安装或管理软件：先查目录 + winget search/show + web_search 核验官方包，"
            "再用 winget install --location 安装并核验结果。\n"
            "5. 多条只读查询可同轮并发调用工具；回答简洁有条理，先给关键结论与验证结果。"
            f"{lesson_note}{mem_note}{ws_note}"
        )

    def list_pending_approvals(self, conv_id: str = "") -> list[dict[str, Any]]:
        with self._lock:
            out: list[dict[str, Any]] = []
            for aid, item in self._pending_approvals.items():
                if conv_id and item["conv_id"] != conv_id:
                    continue
                out.append(
                    {
                        "approval_id": aid,
                        "conv_id": item["conv_id"],
                        "tool_name": item["tool_name"],
                        "reason": item["reason"],
                        "preview": item["preview"],
                    }
                )
            return out

    def resolve_approval(self, approval_id: str, decision: str) -> bool:
        with self._lock:
            item = self._pending_approvals.get(approval_id)
            if not item:
                return False
            item["decision"] = decision
            if decision == "allow_all":
                self._session_auto.add(item["conv_id"])
            item["event"].set()
            return True

    def stop_conversation(self, conv_id: str) -> None:
        with self._lock:
            ev = self._aborts.get(conv_id)
            if ev:
                ev.set()
            for item in list(self._pending_approvals.values()):
                if item["conv_id"] == conv_id:
                    item["decision"] = "deny"
                    item["event"].set()
        self.store.update_conversation(conv_id, status="idle")
        self.bus.publish(conv_id, {"type": "status", "conv_id": conv_id, "status": "idle"})

    def send_message_async(
        self,
        conv_id: str,
        user_text: str,
        *,
        agent_id: str | None = None,
        channel_id: str | None = None,
        attach_screen: bool = False,
    ) -> dict[str, Any]:
        conv = self.store.get_conversation(conv_id)
        if not conv:
            raise ValueError(f"对话不存在：{conv_id}")
        s = self.settings.get()
        chosen_agent = agent_id or conv.get("agent_id") or s.default_agent or "elara"
        if conv.get("title") in ("新对话", "") and user_text.strip():
            self.store.update_conversation(
                conv_id, title=user_text.strip()[:32], agent_id=chosen_agent
            )
        elif chosen_agent != conv.get("agent_id"):
            self.store.update_conversation(conv_id, agent_id=chosen_agent)

        user_msg = self.store.add_message(conv_id, "user", user_text.strip())
        self.store.update_conversation(conv_id, status="running", unread=0)
        self.bus.publish(conv_id, {"type": "user_message", "conv_id": conv_id, "message": user_msg})
        self.bus.publish(conv_id, {"type": "status", "conv_id": conv_id, "status": "running"})

        abort_ev = threading.Event()
        with self._lock:
            self._aborts[conv_id] = abort_ev

        ch = (
            next((c for c in self.channels.list_channels() if c.id == channel_id), None)
            if channel_id
            else None
        ) or self.channels.get_active()
        workspace = conv.get("workspace") or s.default_workspace

        threading.Thread(
            target=self._run_conversation_worker,
            args=(conv_id, user_text.strip(), chosen_agent, ch, workspace, abort_ev, attach_screen),
            daemon=True,
        ).start()
        return user_msg

    def _run_conversation_worker(
        self,
        conv_id: str,
        user_text: str,
        agent_id: str,
        ch: ModelChannel,
        workspace: str,
        abort_ev: threading.Event,
        attach_screen: bool = False,
    ) -> None:
        t_start = time.monotonic()
        run_id = f"run_{uuid.uuid4().hex[:8]}"
        task_id = self.store.create_task(
            f"[{agent_id}] {user_text[:40]}", agent_id=agent_id, conv_id=conv_id
        )
        self.hub.register_run(run_id, agent_id, conv_id, user_text)
        steps_log: list[dict[str, Any]] = []
        final_text = ""

        try:
            if agent_id != "elara":
                # Dispatch to external ACP / CLI Coding Agent with shared Model Channel Key!
                self.bus.publish(
                    conv_id,
                    {
                        "type": "step_start",
                        "conv_id": conv_id,
                        "badge": f"● Running Agent [{agent_id}]",
                    },
                )
                buf: list[str] = []

                def _on_chunk(chunk: str) -> None:
                    buf.append(chunk)
                    self.bus.publish(
                        conv_id, {"type": "text_delta", "conv_id": conv_id, "delta": chunk}
                    )

                ok, out = self.hub.run_external_agent(
                    agent_id,
                    user_text,
                    Path(workspace),
                    ch,
                    on_chunk=_on_chunk,
                    abort_event=abort_ev,
                )
                final_text = out or ("执行完成。" if ok else "外部 Agent 执行失败。")
                steps_log.append(
                    {
                        "tool": agent_id,
                        "badge": f"● Agent [{agent_id}]",
                        "ok": ok,
                        "summary": final_text[:240],
                    }
                )
                self.store.update_task(task_id, status="done" if ok else "error", output=final_text)
            else:
                final_text, steps_log = self._run_builtin_elara(
                    conv_id,
                    ch,
                    workspace,
                    abort_ev,
                    task_id,
                    user_goal=user_text,
                    attach_screen=attach_screen,
                )

            asst_msg = self.store.add_message(
                conv_id,
                "assistant",
                final_text or "（已完成）",
                steps=steps_log,
                meta={"agent_id": agent_id, "model": ch.model, "goal": user_text[:200]},
            )
            self.evolution.record_trace(
                conv_id=conv_id,
                agent_id=agent_id,
                goal=user_text,
                steps=steps_log,
                ok=not final_text.startswith("❌"),
                elapsed_ms=int((time.monotonic() - t_start) * 1000),
            )
            self.store.update_conversation(conv_id, status="idle", unread=1)
            self.bus.publish(
                conv_id,
                {
                    "type": "done",
                    "conv_id": conv_id,
                    "message": asst_msg,
                    "status": "idle",
                },
            )
        except Exception as exc:  # noqa: BLE001
            err_txt = f"执行异常：{exc}"
            self.store.update_task(task_id, status="error", output=err_txt)
            self.store.add_message(conv_id, "assistant", err_txt, steps=steps_log)
            self.store.update_conversation(conv_id, status="idle")
            self.bus.publish(conv_id, {"type": "error", "conv_id": conv_id, "text": err_txt})
        finally:
            self.hub.finish_run(run_id)
            with self._lock:
                self._aborts.pop(conv_id, None)

    def _request_approval(self, conv_id: str, tool_name: str, reason: str, preview: str) -> str:
        s = self.settings.get()
        if s.permission_mode == "auto_safe" or conv_id in self._session_auto:
            return "allow"
        if s.permission_mode == "read_only":
            return "deny"
        aid = f"ap_{uuid.uuid4().hex[:8]}"
        ev = threading.Event()
        with self._lock:
            self._pending_approvals[aid] = {
                "conv_id": conv_id,
                "tool_name": tool_name,
                "reason": reason,
                "preview": preview,
                "event": ev,
                "decision": "deny",
            }
        self.store.update_conversation(conv_id, status="pending_approval")
        self.bus.publish(
            conv_id,
            {
                "type": "approval_needed",
                "conv_id": conv_id,
                "approval_id": aid,
                "tool_name": tool_name,
                "reason": reason,
                "preview": preview[:400],
            },
        )
        ev.wait(timeout=300.0)
        with self._lock:
            item = self._pending_approvals.pop(aid, None)
        decision = str((item or {}).get("decision") or "deny")
        self.store.update_conversation(conv_id, status="running")
        self.bus.publish(
            conv_id,
            {
                "type": "approval_resolved",
                "conv_id": conv_id,
                "approval_id": aid,
                "decision": decision,
            },
        )
        return decision

    @staticmethod
    def _badge(tool_name: str, args: dict[str, Any]) -> str:
        if tool_name == "web_search":
            return f"● Explored search ({str(args.get('query') or '')[:68]})"
        if tool_name == "run_shell":
            return f"● Ran ({str(args.get('command') or '')[:74]})"
        if tool_name == "open_app_or_url":
            return f"● Launched ({str(args.get('target') or '')[:60]})"
        if tool_name == "capture_screen":
            return "● Captured Desktop"
        if tool_name in ("read_file", "edit_file", "write_file"):
            return f"● {tool_name} ({str(args.get('path') or '')[:68]})"
        return f"● {tool_name}"

    def _run_builtin_elara(
        self,
        conv_id: str,
        ch: ModelChannel,
        workspace: str,
        abort_ev: threading.Event,
        task_id: str,
        *,
        user_goal: str = "",
        attach_screen: bool = False,
    ) -> tuple[str, list[dict[str, Any]]]:
        if ch.kind != "ollama" and not ch.api_key.strip():
            msg = (
                f"当前模型渠道「{ch.name}」尚未填入 API Key。请前往「Agent → 模型渠道」填写 Key，"
                "或切换到「本地 Ollama」体验。"
            )
            self.store.update_task(task_id, status="error", output=msg)
            return msg, []

        raw_msgs = self.store.list_messages(conv_id, limit=24)
        history: list[dict[str, Any]] = [
            {"role": m["role"], "content": m["content"]}
            for m in raw_msgs
            if m["role"] in ("user", "assistant")
        ]
        s = self.settings.get()
        state = self._tool_states.setdefault(conv_id, {})
        if (
            attach_screen
            and s.computer_control_enabled
            and history
            and history[-1]["role"] == "user"
        ):
            b64, fr = self.skydive.latest_b64()
            if fr is not None:
                state["last_elements"] = fr.elements
                el_hint = "\n".join(
                    f"  [{el.index}] {el.control_type} '{el.name}' @ ({el.x},{el.y})"
                    for el in fr.elements[:24]
                )
                history[-1]["content"] = (
                    f"{history[-1]['content']}\n\n"
                    f"[Skydive 实时画面上下文 · 前台窗口：{fr.window_title} · "
                    f"分辨率 {fr.screen_w}x{fr.screen_h}]\n{el_hint}"
                )
                if b64 and ch.supports_vision:
                    history[-1]["images"] = [b64]
        sys_prompt = self._build_general_system_prompt(workspace, ch, user_goal=user_goal)
        schemas = self.registry.schemas()
        ctx = ToolContext(
            cwd=Path(workspace) if workspace and Path(workspace).exists() else Path.home(),
            abort_event=abort_ev,
            state=state,
            allow_computer_control=s.computer_control_enabled,
            allow_web_search=s.web_search_enabled,
        )

        steps_log: list[dict[str, Any]] = []
        final_text = ""

        for _turn in range(1, MAX_TURNS + 1):
            if abort_ev.is_set():
                self.store.update_task(task_id, status="stopped", output=final_text)
                return final_text + "\n⏹ 已停止。", steps_log

            resp = call_channel(
                ch,
                sys_prompt,
                history,
                schemas,
                on_text_delta=lambda d: self.bus.publish(
                    conv_id, {"type": "text_delta", "conv_id": conv_id, "delta": d}
                ),
            )
            if resp.error:
                self.store.update_task(task_id, status="error", output=resp.error)
                return f"❌ {resp.error}", steps_log
            if resp.text:
                final_text = resp.text

            amsg: dict[str, Any] = {"role": "assistant", "content": resp.text}
            if resp.tool_calls:
                amsg["tool_calls"] = [dataclasses.asdict(tc) for tc in resp.tool_calls]
            history.append(amsg)

            if not resp.tool_calls:
                self.store.update_task(task_id, status="done", output=final_text)
                return final_text, steps_log

            def _exec_one(tc: Any) -> dict[str, Any]:
                spec = self.registry.get(tc.name)
                badge = self._badge(tc.name, tc.arguments)
                if spec is None:
                    return {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": f"未知工具：{tc.name}",
                    }
                need_confirm = spec.risk == "confirm"
                reason = f"执行 {tc.name}"
                if tc.name == "run_shell":
                    rk, rsn = classify_shell_risk(str(tc.arguments.get("command") or ""))
                    if rk == "blocked":
                        steps_log.append(
                            {"tool": tc.name, "badge": badge, "ok": False, "summary": rsn}
                        )
                        return {"role": "tool", "tool_call_id": tc.id, "content": rsn}
                    need_confirm = rk == "confirm"
                    reason = rsn

                if need_confirm:
                    prev = json.dumps(tc.arguments, ensure_ascii=False)[:320]
                    dec = self._request_approval(conv_id, tc.name, reason, prev)
                    if dec not in ("allow", "allow_all"):
                        deny_t = "用户拒绝执行该操作。"
                        steps_log.append(
                            {"tool": tc.name, "badge": badge, "ok": False, "summary": deny_t}
                        )
                        return {"role": "tool", "tool_call_id": tc.id, "content": deny_t}

                self.bus.publish(
                    conv_id, {"type": "step_start", "conv_id": conv_id, "badge": badge}
                )
                t0 = time.monotonic()
                raw_out = spec.handler(tc.arguments, ctx)
                out = (
                    raw_out
                    if isinstance(raw_out, ToolOutcome)
                    else ToolOutcome(bool(raw_out[0]), str(raw_out[1]))
                )
                ms = int((time.monotonic() - t0) * 1000)
                if out.artifact_path:
                    art = self.store.record_artifact(conv_id, out.artifact_path)
                    self.bus.publish(
                        conv_id, {"type": "artifact", "conv_id": conv_id, "artifact": art}
                    )
                step_rec = {
                    "tool": tc.name,
                    "badge": badge,
                    "ok": out.ok,
                    "ms": ms,
                    "summary": out.text[:360],
                }
                steps_log.append(step_rec)
                self.bus.publish(
                    conv_id, {"type": "step_done", "conv_id": conv_id, "step": step_rec}
                )
                msg_e: dict[str, Any] = {"role": "tool", "tool_call_id": tc.id, "content": out.text}
                if out.images:
                    msg_e["images"] = out.images
                return msg_e

            def _is_safe(name: str) -> bool:
                sp = self.registry.get(name)
                return sp is not None and sp.risk == "safe"

            all_safe = len(resp.tool_calls) > 1 and all(_is_safe(tc.name) for tc in resp.tool_calls)
            if all_safe:
                with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                    for fut in [pool.submit(_exec_one, tc) for tc in resp.tool_calls]:
                        history.append(fut.result())
            else:
                for tc in resp.tool_calls:
                    if abort_ev.is_set():
                        break
                    history.append(_exec_one(tc))

        self.store.update_task(task_id, status="done", output=final_text)
        return final_text, steps_log

    # ── Hive (蜂巢) Multi-Agent Collaborative Execution ──

    def run_hive_async(
        self, goal: str, agent_ids: list[str], workspace: str = ""
    ) -> dict[str, Any]:
        """Spawn a multi-agent Hive mission in parallel and stream into a dedicated conversation."""
        picked = [a for a in agent_ids if a] or ["elara"]
        conv = self.store.create_conversation(
            title=f"🐝 蜂巢：{goal[:24]}",
            agent_id="elara",
            workspace=workspace or self.settings.get().default_workspace,
        )
        cid = conv["id"]
        self.store.add_message(cid, "user", f"[蜂巢协同任务 · 成员：{', '.join(picked)}]\n{goal}")
        self.store.update_conversation(cid, status="running")

        def _worker() -> None:
            ch = self.channels.get_active()
            ws = Path(conv.get("workspace") or Path.home())
            abort_ev = threading.Event()
            results: list[tuple[str, str]] = []

            def _run_member(aid: str, idx: int) -> tuple[str, str]:
                desc = self.hub.get_descriptor(aid)
                name = desc.name if desc else aid
                self.bus.publish(
                    cid,
                    {"type": "step_start", "conv_id": cid, "badge": f"🐝 [{name}] 开始协作处理…"},
                )
                if aid != "elara" and desc and not desc.builtin:
                    ok, out = self.hub.run_external_agent(
                        aid, goal, ws, ch, on_chunk=lambda _c: None, abort_event=abort_ev
                    )
                    return name, (out if ok else f"（未就绪/失败：{out[:140]}）")
                roles = ("架构与方案专家", "实操执行与风险核查员", "总结与体验优化师")
                role = roles[idx % len(roles)]
                res = call_channel(
                    ch,
                    f"你是 ELARA 蜂巢成员「{role}」，请从你的视角简洁高效地给出核心方案或结论。",
                    [{"role": "user", "content": goal}],
                    [],
                )
                return f"ELARA·{role}", (res.text or res.error)

            with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(picked))) as pool:
                futs = [pool.submit(_run_member, aid, i) for i, aid in enumerate(picked)]
                for f in futs:
                    results.append(f.result())

            combined = "\n\n".join(f"### 🐝 {nm}\n{txt}" for nm, txt in results)
            self.store.add_message(
                cid,
                "assistant",
                combined,
                steps=[
                    {
                        "tool": "hive",
                        "badge": f"🐝 蜂巢 {len(results)} 成员完成",
                        "ok": True,
                        "summary": "",
                    }
                ],
            )
            self.store.update_conversation(cid, status="idle", unread=1)
            self.bus.publish(cid, {"type": "done", "conv_id": cid, "status": "idle"})

        threading.Thread(target=_worker, daemon=True).start()
        return conv
