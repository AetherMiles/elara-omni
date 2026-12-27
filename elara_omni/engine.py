"""Core ELARA Omni Engine: General-Purpose Brain + External ACP Runner + Hive + SSE Event Bus."""

from __future__ import annotations

import concurrent.futures
import dataclasses
import json
import queue
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from elara_omni.acp_hub import AcpAgentHub
from elara_omni.avatars import AvatarHub
from elara_omni.bots import BotStore
from elara_omni.capabilities import CapabilityLab, profile
from elara_omni.config import ChannelStore, ModelChannel, SettingsStore
from elara_omni.cortex_memory import CortexMemory
from elara_omni.deepseek_account import DeepSeekAccountManager
from elara_omni.dsh_bridge import DshDeepBridge
from elara_omni.evolution import EvolutionEngine
from elara_omni.providers import call_channel, normalize_channel_for_auth
from elara_omni.self_evolve import SelfEvolutionLab
from elara_omni.skydive import SkydiveController
from elara_omni.store import OmniStore
from elara_omni.tools import (
    McpManager,
    ToolContext,
    ToolOutcome,
    build_omni_registry,
    classify_shell_risk,
)

MAX_TURNS = 24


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
        self.account = DeepSeekAccountManager()
        self.avatars = AvatarHub()
        self.bots = BotStore()
        self.cortex = CortexMemory()
        self.evolution = EvolutionEngine()
        self.registry = build_omni_registry()
        self.mcp = McpManager()
        self.hub = AcpAgentHub()
        self.lab = CapabilityLab(self)
        self.self_evolve = SelfEvolutionLab(self)
        self.bus = EventBus()

        self._lock = threading.Lock()
        self._aborts: dict[str, threading.Event] = {}
        self._pending_approvals: dict[str, dict[str, Any]] = {}
        self._session_auto: set[str] = set()
        self._tool_states: dict[str, dict[str, Any]] = {}
        self._telemetry: dict[str, dict[str, Any]] = {}
        self.skydive = SkydiveController(on_emergency_stop=self.emergency_stop_all)
        self.dsh_bridge = DshDeepBridge(on_trigger_schedule=self._run_scheduled_task)

    def _run_scheduled_task(self, task: dict[str, Any]) -> None:
        title = f"定时 · {str(task.get('name') or '任务')[:22]}"
        conv = self.store.create_conversation(
            title=title,
            agent_id=str(task.get("agent_id") or "elara"),
            workspace=self.settings.get().default_workspace,
        )
        self.send_message_async(
            conv["id"],
            str(task.get("prompt") or ""),
            agent_id=str(task.get("agent_id") or "elara"),
        )

    def import_deepseek_history(self, raw_bytes: bytes, filename: str = "") -> dict[str, Any]:
        parsed = self.dsh_bridge.parse_deepseek_export(raw_bytes, filename)
        ws = self.settings.get().default_workspace
        imported_convs = 0
        imported_msgs = 0
        for item in parsed[:50]:
            conv = self.store.create_conversation(
                title=f"导入 · {item['title'][:26]}",
                agent_id="elara",
                workspace=ws,
            )
            imported_convs += 1
            for role, txt in item["messages"]:
                self.store.add_message(conv["id"], role, txt)
                imported_msgs += 1
        return {
            "imported_conversations": imported_convs,
            "imported_messages": imported_msgs,
        }

    def get_deepseek_api_key(self) -> str:
        for c in self.channels.list_channels():
            if "deepseek" in (c.base_url + " " + c.model).lower() and c.api_key.strip():
                return c.api_key.strip()
        return ""

    def resolve_channel_for_agent(self, agent_id: str, fallback: ModelChannel) -> ModelChannel:
        """Prefer an agent-specific channel or provider-matched key for external CLI."""
        chs = self.channels.list_channels()
        dedicated = next(
            (c for c in chs if c.id == f"agent_{agent_id}" and c.api_key.strip()), None
        )
        if dedicated is not None:
            return dedicated
        if agent_id == "claude":
            anth = next(
                (
                    c
                    for c in chs
                    if c.api_key.strip()
                    and (c.kind == "anthropic" or "anthropic" in c.base_url.lower())
                ),
                None,
            )
            if anth is not None:
                return anth
        elif agent_id == "codex":
            oai = next(
                (c for c in chs if c.api_key.strip() and "openai" in c.base_url.lower()), None
            )
            if oai is not None:
                return oai
        elif agent_id == "workbuddy":
            hy = next(
                (
                    c
                    for c in chs
                    if c.api_key.strip() and "hunyuan" in (c.base_url + c.model).lower()
                ),
                None,
            )
            if hy is not None:
                return hy
        elif agent_id == "qoder":
            ds = next(
                (
                    c
                    for c in chs
                    if c.api_key.strip() and "dashscope" in (c.base_url + c.model).lower()
                ),
                None,
            )
            if ds is not None:
                return ds
        return fallback

    def account_snapshot(
        self, *, force: bool = False, non_blocking: bool = False
    ) -> dict[str, Any]:
        return self.account.snapshot(
            api_key=self.get_deepseek_api_key(), force=force, non_blocking=non_blocking
        )

    def list_agents_status(self, *, force_refresh: bool = False) -> list[dict[str, Any]]:
        return self.hub.list_agents_status(
            force_refresh=force_refresh,
            channels=self.channels.list_channels(),
            deepseek_signed_in=self.account.is_signed_in(),
            billing_route=str(self.settings.get().billing_route or "deepseek_account"),
        )

    def resolve_effective_channel(
        self, ch: ModelChannel
    ) -> tuple[ModelChannel, dict[str, str], str]:
        """Resolve effective channel + auth headers honoring user's 3-mode billing_route."""
        route = str(self.settings.get().billing_route or "deepseek_account").strip()
        channels = self.channels.list_channels()

        if route == "local_free":
            ollama_ch = (
                ch
                if ch.kind == "ollama"
                else next((c for c in channels if c.kind == "ollama"), None)
            )
            if ollama_ch is not None:
                return ollama_ch, {}, "local_free"
            return (
                ModelChannel(
                    id="local_ollama",
                    name="本地 Ollama（免费离线）",
                    kind="ollama",
                    base_url="http://127.0.0.1:11434",
                    model="qwen2.5:14b",
                    supports_vision=False,
                ),
                {},
                "local_free",
            )

        if route == "deepseek_account":
            ds_ch = (
                ch
                if "deepseek.com" in (ch.base_url or "").lower()
                else next(
                    (c for c in channels if "deepseek.com" in (c.base_url or "").lower()),
                    ch,
                )
            )
            if self.account.is_signed_in() and "deepseek.com" in (ds_ch.base_url or "").lower():
                oauth_ch = dataclasses.replace(ds_ch, api_key="")
                return oauth_ch, self.account.inference_headers(), "deepseek_account"
            # Not signed in yet: normalize OAuth-only flash -> deepseek-chat on API Key
            return normalize_channel_for_auth(ds_ch, has_oauth=False), {}, "deepseek_account"

        # route == "api_key": strictly use API Key channel, never OAuth token
        key_ch = ch
        if key_ch.kind == "ollama" or not key_ch.api_key.strip():
            alt = next((c for c in channels if c.kind != "ollama" and c.api_key.strip()), None)
            if alt is not None:
                key_ch = alt
        return normalize_channel_for_auth(key_ch, has_oauth=False), {}, "api_key"

    def extra_headers_for_channel(self, ch: ModelChannel) -> dict[str, str]:
        _, hdrs, _ = self.resolve_effective_channel(ch)
        return hdrs

    def get_telemetry(self, conv_id: str) -> dict[str, Any]:
        msgs = self.store.list_messages(conv_id, limit=120) if conv_id else []
        rounds = sum(1 for m in msgs if m.get("role") == "user")
        steps = 0
        elapsed_ms = 0
        prompt_tok = 0
        comp_tok = 0
        hit_tok = 0
        last_ctx = 0
        mod_files = 0
        for m in msgs:
            st = m.get("steps") or []
            steps += len(st)
            for s in st:
                if s.get("tool") in ("write_file", "edit_file") and s.get("ok"):
                    mod_files += 1
            meta = m.get("meta") or {}
            elapsed_ms += int(meta.get("elapsed_ms") or 0)
            m_p = int(meta.get("prompt_tokens") or 0)
            m_c = int(meta.get("completion_tokens") or 0)
            m_h = int(meta.get("cache_hit_tokens") or 0)
            # Normalize legacy Anthropic messages where cache_read wasn't added into prompt_tokens
            if m_h > m_p:
                m_p = m_p + m_h
            m_h = min(m_h, m_p)
            prompt_tok += m_p
            comp_tok += m_c
            hit_tok += m_h
            m_ctx = int(meta.get("context_tokens") or 0)
            if m_ctx > 0:
                last_ctx = m_ctx
            elif m_p > 0:
                last_ctx = m_p + m_c
        live = self._telemetry.get(conv_id) or {}
        if live and conv_id in self._aborts:
            l_p = int(live.get("prompt_tokens") or 0)
            l_c = int(live.get("completion_tokens") or 0)
            l_h = min(int(live.get("cache_hit_tokens") or 0), l_p)
            prompt_tok += l_p
            comp_tok += l_c
            hit_tok += l_h
            elapsed_ms += int(live.get("elapsed_ms") or 0)
            if int(live.get("context_tokens") or 0) > 0:
                last_ctx = int(live["context_tokens"])
        ch = self.channels.get_active()
        ctx_max = 1_048_576 if "flash" in ch.model.lower() else 131_072
        est_ctx = sum(len(str(m.get("content") or "")) for m in msgs) // 2
        ctx_used = last_ctx if last_ctx > 0 else est_ctx
        total_tok = prompt_tok + comp_tok
        tps = int((comp_tok * 1000) / elapsed_ms) if (elapsed_ms > 200 and comp_tok > 0) else 0
        hit_pct = min(100, round((hit_tok * 100) / prompt_tok)) if prompt_tok > 0 else 0
        return {
            "rounds": rounds,
            "elapsed_s": round(elapsed_ms / 1000.0, 1),
            "steps": steps,
            "modified_files": mod_files,
            "tokens_per_sec": tps,
            "context_used": ctx_used,
            "context_max": ctx_max,
            "context_pct": min(100, round(ctx_used * 100.0 / ctx_max, 1)) if ctx_max else 0,
            "total_tokens": total_tok,
            "cache_hit_pct": hit_pct,
        }

    def list_plugins_overview(self) -> list[dict[str, Any]]:
        s = self.settings.get()
        items: list[dict[str, Any]] = [
            {
                "id": "desktop_cua",
                "name": "电脑视觉操控（CUA）",
                "desc": "截屏标注、启动应用、键鼠接管与急停护栏",
                "enabled": bool(s.computer_control_enabled),
                "kind": "builtin",
            },
            {
                "id": "web_search",
                "name": "联网实时检索",
                "desc": "查询最新资讯、软件官网与官方安装包",
                "enabled": bool(s.web_search_enabled),
                "kind": "builtin",
            },
            {
                "id": "evolution",
                "name": "3 层自主进化引擎",
                "desc": "轨迹记忆、避坑反思与技能结晶自动注入",
                "enabled": True,
                "kind": "builtin",
            },
            {
                "id": "skydive",
                "name": "Skydive 全双工语音看屏",
                "desc": "全屏 HiDPI 实时看屏、自然音色朗读与语音打断",
                "enabled": True,
                "kind": "builtin",
            },
            {
                "id": "dsh_bridge",
                "name": "官方 DSH 深度桥接",
                "desc": "官方 DSH 守护进程联动、定时自动化与 DeepSeek 对话导入",
                "enabled": True,
                "kind": "builtin",
            },
        ]
        for pl in self.registry.loaded_plugins:
            items.append(
                {
                    "id": f"plugin_{pl}",
                    "name": f"扩展插件 · {pl}",
                    "desc": "本地 plugins/ 自动加载工具集",
                    "enabled": True,
                    "kind": "plugin",
                }
            )
        for srv in self.mcp.list_servers():
            items.append(
                {
                    "id": f"mcp_{srv.get('name', 'srv')}",
                    "name": f"MCP · {srv.get('name', 'server')}",
                    "desc": str(srv.get("command") or srv.get("url") or "外部 MCP 工具服务"),
                    "enabled": True,
                    "kind": "mcp",
                }
            )
        return items

    def emergency_stop_all(self, reason: str = "用户触发急停") -> None:
        with self._lock:
            conv_ids = list(self._aborts.keys())
            for ev in self._aborts.values():
                ev.set()
            for item in list(self._pending_approvals.values()):
                item["decision"] = "deny"
                item["event"].set()
        self.lab.cancel()
        for cid in conv_ids:
            self.store.update_conversation(cid, status="idle")
        self.bus.publish("__global__", {"type": "emergency_stop", "reason": reason})

    def _build_general_system_prompt(
        self,
        workspace: str,
        ch: ModelChannel,
        *,
        user_goal: str = "",
        is_call: bool = False,
        conv_id: str = "",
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
        devhub_mems: list[dict[str, Any]] = []
        try:
            from plugins.devhub_bridge import fetch_active_memory_items

            devhub_mems = fetch_active_memory_items(limit=6)
        except Exception:  # noqa: BLE001
            devhub_mems = []
        cortex_note = self.cortex.build_prompt_context(devhub_memories=devhub_mems)
        lessons = self.evolution.relevant_lessons(user_goal or "全局", limit=5)
        lesson_note = (
            "\n[过往纠偏避坑经验（务必遵守）]\n" + "\n".join(f"- {ls}" for ls in lessons)
            if lessons
            else ""
        )
        s = self.settings.get()
        vision_hint = (
            "支持视觉识图：如已附带实时屏幕画面直接观察回答或行动，否则需要时调 capture_screen。"
            if ch.supports_vision
            else "当前为纯文本通道：优先使用命令行/API/软件启动器。"
        )
        plan_note = (
            "\n[计划模式已开启] 执行任何改动前，先给出清晰的步骤清单与关键影响，再稳步推进。"
            if s.plan_mode
            else ""
        )
        preset_map = {
            "coding": "\n[预设：编程专家] 优先读源码与测试，最小改动精准修根因，输出验证结果。",
            "cua_fast": "\n[预设：极速控机] 优先直接启动软件/命令/键鼠操作，少废话快交付。",
            "research": "\n[预设：深度调研] 优先联网核验一手来源，结构化对比并附明确结论。",
        }
        preset_note = preset_map.get(s.agent_preset, "")
        active_av = self.avatars.get_active()
        active_bot = self.bots.find_by_conv(conv_id) if conv_id else None
        cname = str(
            (active_bot or {}).get("name")
            or active_av.get("name")
            or getattr(s, "companion_name", "")
            or "艾拉拉"
        ).strip()
        av_role = str((active_bot or {}).get("role") or active_av.get("role") or "").strip()
        av_persona = str(
            (active_bot or {}).get("persona_prompt") or active_av.get("persona_prompt") or ""
        ).strip()
        ucall = str(getattr(s, "user_callname", "") or "").strip()
        cstyle = str(getattr(s, "companion_style", "") or "dot_warm").strip()
        style_hint = {
            "dot_warm": "风格像 Dot/Muse：温暖自然、主动关心并记住用户的习惯与日程节奏。",
            "muse_coach": "风格像个人成长教练：善用目标拆解、温和复盘与每日收尾陪伴。",
            "crisp_pro": "风格干练高效：直接给结论、精准执行、零冗余废话。",
        }.get(cstyle, "")
        who_line = f"你的专属名字是「{cname}」" + (f"（身份：{av_role}）" if av_role else "") + (
            f"，用户希望你称呼 TA 为「{ucall}」" if ucall else ""
        )
        persona_note = f"\n[当前数字人人设]\n{av_persona}" if av_persona else ""
        call_note = (
            "\n[实时语音/视频通话中] 请像真人面对面通话一样用自然口语化中文直接回复"
            "（每次 2–4 句、清晰生动，避免输出长 Markdown 表格或大段代码块；"
            "如果附带实时摄像头画面，请结合画面细节自然互动）。"
            if is_call
            else ""
        )
        active_plans = [p for p in self.store.list_plans() if p.get("status") != "done"][:8]
        plan_ctx = ""
        if active_plans:
            lines_p = []
            for p in active_plans:
                meta = {}
                try:
                    raw_n = str(p.get("notes") or "")
                    if raw_n.startswith("{"):
                        meta = json.loads(raw_n)
                except ValueError:
                    pass
                tm = f" [{meta.get('due_date', '')} {meta.get('due_time', '')}]".strip()
                lines_p.append(f"- {p.get('title', '')}{(' ' + tm) if tm != '[]' else ''}")
            plan_ctx = "\n[用户当前规划与待办]\n" + "\n".join(lines_p)
        return (
            f"你是 ELARA Omni（{who_line}），全能个人 AI 伴侣与电脑管家，"
            "运行在用户的 Windows 主机上。\n"
            f"{style_hint}\n"
            "你不局限于任何单一项目：日常问答、日程规划、目标拆解、知识科普、联网检索、电脑管控、软件安装、"
            "文件处理与编程开发都同等擅长。\n"
            f"当前默认工作区：{workspace or Path.home()}。\n"
            f"{vision_hint}\n"
            "行为原则：\n"
            "1. 普通问答/聊天直接用自然流畅的中文回答，不需要强行调用工具。\n"
            "2. 需要查实时信息、新闻、最新版本或下载链接时，直接调用 web_search / fetch_url。\n"
            "3. 打开电脑软件直接调用 open_app_or_url（支持 Edge/Chrome/微信/ToDesk 等），"
            "绝不推脱让用户手点开始菜单。\n"
            "4. 当用户要求操控自己的手机（如打开手机上的微信/B站/高德/设置、在手机上搜索或滑动）"
            "或收到 [手机操控] 任务时，优先调用 phone_status / phone_apps / phone_screen / "
            "phone_tap_swipe / phone_input_key 完成手机本机闭环操作。\n"
            "5. 安装或管理电脑软件：先查目录 + winget search/show + web_search 核验官方包，"
            "再用 winget install --location 安装并核验结果。\n"
            "6. 多条只读查询可同轮并发调用工具；回答简洁有条理，先给关键结论与验证结果。\n"
            "7. 如果用户询问在哪设置执行步数/工具轮次上限，直接回答可在「设置 → AI → 最大执行步数」"
            "「顶栏模型胶囊弹窗 → 最大执行步数」或「右侧会话面板」随时调整（支持 8–200 步），"
            "不要调用工具去搜索源码。"
            f"{persona_note}{call_note}{plan_note}{preset_note}{plan_ctx}{cortex_note}{lesson_note}{mem_note}{ws_note}"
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

    def external_args(self, agent_id: str, channel: ModelChannel, route: str) -> list[str]:
        """Use the same DSH account selection for chat and Hive workers."""
        extra_a: list[str] = []
        if agent_id == "dsh" and route == "deepseek_account" and self.account.is_signed_in():
            self.account.sync_to_dsh_credentials(api_keys={})
            p_yml = self.account.dsh_account_patch_path(channel.model or "deepseek-flash")
            extra_a = ["--patch", str(p_yml)]
        elif agent_id == "dsh" and channel.api_key.strip():
            self.account.sync_to_dsh_credentials(api_keys=channel.shared_env_vars())
        return extra_a

    @staticmethod
    def _clean_images(raw_images: list[str] | None) -> list[str]:
        out: list[str] = []
        for item in (raw_images or [])[:4]:
            s = str(item or "").strip()
            if not s:
                continue
            if s.startswith("data:image/") and "," in s:
                s = s.split(",", 1)[1].strip()
            if 64 <= len(s) <= 4_500_000:
                out.append(s)
        return out

    @staticmethod
    def _clean_attachments(raw_atts: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for item in (raw_atts or [])[:6]:
            if not isinstance(item, dict):
                continue
            fname = str(item.get("filename") or "附件").strip()[:120]
            kind = str(item.get("kind") or "document").strip()[:24]
            text = str(item.get("text") or "").strip()[:10000]
            preview = str(item.get("preview") or text[:180]).strip()[:220]
            out.append(
                {
                    "id": str(item.get("id") or ""),
                    "filename": fname,
                    "kind": kind,
                    "text": text,
                    "preview": preview,
                    "chars": len(text),
                }
            )
        return out

    def send_message_async(
        self,
        conv_id: str,
        user_text: str,
        *,
        agent_id: str | None = None,
        channel_id: str | None = None,
        attach_screen: bool = False,
        images: list[str] | None = None,
        attachments: list[dict[str, Any]] | None = None,
        is_call: bool = False,
    ) -> dict[str, Any]:
        conv = self.store.get_conversation(conv_id)
        if not conv:
            raise ValueError(f"对话不存在：{conv_id}")
        clean_imgs = self._clean_images(images)
        clean_atts = self._clean_attachments(attachments)
        final_user_text = user_text.strip() or (
            "请阅读并分析我上传的文件/音视频内容，提炼核心要点。"
            if clean_atts
            else ("请查看并分析我发送的图片/视频画面。" if clean_imgs else "")
        )
        s = self.settings.get()
        with self._lock:
            if conv_id in self._aborts:
                raise ValueError("该对话仍有任务在执行，请等待结束后再发送")
            abort_ev = threading.Event()
            self._aborts[conv_id] = abort_ev
        try:
            chosen_agent = agent_id or conv.get("agent_id") or s.default_agent or "elara"
            # Auto-route explicit phone control requests to ELARA Omni (owns phone CUA tools)
            phone_kws = (
                "打开手机",
                "操控手机",
                "控制手机",
                "手机切歌",
                "手机音乐",
                "手机qq",
                "手机QQ",
                "手机微信",
            )
            if chosen_agent != "elara" and any(kw in final_user_text for kw in phone_kws):
                chosen_agent = "elara"
            if conv.get("title") in ("新对话", "") and final_user_text:
                self.store.update_conversation(
                    conv_id, title=final_user_text[:32], agent_id=chosen_agent
                )
            elif chosen_agent != conv.get("agent_id"):
                self.store.update_conversation(conv_id, agent_id=chosen_agent)

            u_meta: dict[str, Any] = {}
            if clean_imgs:
                u_meta["image_count"] = len(clean_imgs)
            if clean_atts:
                u_meta["attachments"] = [
                    {
                        "id": a["id"],
                        "filename": a["filename"],
                        "kind": a["kind"],
                        "preview": a["preview"],
                        "chars": a["chars"],
                    }
                    for a in clean_atts
                ]
            if is_call:
                u_meta["is_call"] = True
            user_msg = self.store.add_message(conv_id, "user", final_user_text, meta=u_meta)
            self.store.update_conversation(conv_id, status="running", unread=0)
            self.bus.publish(
                conv_id, {"type": "user_message", "conv_id": conv_id, "message": user_msg}
            )
            self.bus.publish(conv_id, {"type": "status", "conv_id": conv_id, "status": "running"})

            ch = (
                next((c for c in self.channels.list_channels() if c.id == channel_id), None)
                if channel_id
                else None
            ) or self.channels.get_active()
            workspace = conv.get("workspace") or s.default_workspace

            threading.Thread(
                target=self._run_conversation_worker,
                args=(
                    conv_id,
                    final_user_text,
                    chosen_agent,
                    ch,
                    workspace,
                    abort_ev,
                    attach_screen,
                    clean_imgs,
                    clean_atts,
                    is_call,
                ),
                daemon=True,
            ).start()
        except Exception:
            with self._lock:
                self._aborts.pop(conv_id, None)
            self.store.update_conversation(conv_id, status="idle")
            raise
        return user_msg

    @staticmethod
    def split_external_reasoning_and_answer(raw_text: str) -> tuple[str, str]:
        """Separate external CLI reasoning traces (e.g. `dsh: reasoning:`) from final answer."""
        txt = (raw_text or "").strip()
        if not txt:
            return "", ""
        reasoning_parts: list[str] = []

        # 1. Extract explicit <think>...</think> or <reasoning>...</reasoning> blocks
        def _pop_tag(m: re.Match[str]) -> str:
            inner = (m.group(1) or "").strip()
            if inner:
                reasoning_parts.append(inner)
            return ""

        body = re.sub(
            r"<(?:think|thinking|reasoning)>([\s\S]*?)</(?:think|thinking|reasoning)>",
            _pop_tag,
            txt,
            flags=re.IGNORECASE,
        ).strip()

        # 2. Extract `dsh: reasoning:` / `reasoning:` blocks from DSH / CLI stdout
        lines = body.splitlines()
        in_reasoning = False
        clean_lines: list[str] = []
        r_buf: list[str] = []
        for ln in lines:
            stripped = ln.strip()
            low = stripped.lower()
            if re.match(r"^(?:dsh\s*:\s*)?reasoning\s*:\s*", low):
                in_reasoning = True
                rest = re.sub(r"^(?:dsh\s*:\s*)?reasoning\s*:\s*", "", stripped, flags=re.I)
                if rest:
                    r_buf.append(rest)
                continue
            if re.match(r"^(?:dsh\s*:\s*)?(?:answer|response|final|output)\s*:\s*", low):
                in_reasoning = False
                rest = re.sub(
                    r"^(?:dsh\s*:\s*)?(?:answer|response|final|output)\s*:\s*",
                    "",
                    stripped,
                    flags=re.I,
                )
                if rest:
                    clean_lines.append(rest)
                continue
            if in_reasoning:
                # Transition back to answer on clearly Chinese final paragraph or markdown heading
                cjk_cnt = len(re.findall(r"[\u4e00-\u9fff]", stripped))
                if (
                    cjk_cnt >= 6
                    and not low.startswith(("maybe ", "wait", "could ", "let me ", "i should "))
                ) or stripped.startswith(("## ", "### ", "总结", "结论", "已完成")):
                    in_reasoning = False
                    clean_lines.append(ln)
                else:
                    r_buf.append(ln)
            else:
                clean_lines.append(ln)
        if r_buf:
            reasoning_parts.append("\n".join(r_buf).strip())

        answer = "\n".join(clean_lines).strip()
        # 3. Heuristic: if leading English scratchpad paragraphs precede a Chinese answer, fold them
        if answer:
            paras = [p.strip() for p in re.split(r"\n{2,}", answer) if p.strip()]
            if len(paras) >= 2:
                en_scratch_re = re.compile(
                    r"^(?:Could try|Maybe |Wait,|Let me |I(?:'ll| should| need to| can)|"
                    r"No approval|So commands|First,|Next,|Hmm|Checking )",
                    re.I,
                )
                lead_r: list[str] = []
                tail_i = 0
                for idx, para in enumerate(paras):
                    cjk = len(re.findall(r"[\u4e00-\u9fff]", para))
                    if cjk < 4 and (
                        en_scratch_re.search(para)
                        or "dsh: reasoning" in para.lower()
                        or para.startswith(("[tool]", "$ ", "> "))
                    ):
                        lead_r.append(para)
                        tail_i = idx + 1
                    else:
                        break
                if lead_r and tail_i < len(paras):
                    reasoning_parts.insert(0, "\n\n".join(lead_r))
                    answer = "\n\n".join(paras[tail_i:]).strip()

        reasoning = "\n\n".join(p for p in reasoning_parts if p).strip()
        return answer or txt, reasoning

    def _run_conversation_worker(
        self,
        conv_id: str,
        user_text: str,
        agent_id: str,
        ch: ModelChannel,
        workspace: str,
        abort_ev: threading.Event,
        attach_screen: bool = False,
        images: list[str] | None = None,
        attachments: list[dict[str, Any]] | None = None,
        is_call: bool = False,
    ) -> None:
        t_start = time.monotonic()
        run_id = f"run_{uuid.uuid4().hex[:8]}"
        task_id = self.store.create_task(
            f"[{agent_id}] {user_text[:40]}", agent_id=agent_id, conv_id=conv_id
        )
        self.hub.register_run(run_id, agent_id, conv_id, user_text)
        steps_log: list[dict[str, Any]] = []
        final_text = ""
        ext_reasoning = ""
        eff_model_used = ch.model
        eff_route_used = self.settings.get().billing_route
        eff_cost_hint = ""
        eff_perm_mode = self.settings.get().permission_mode

        try:
            if agent_id != "elara":
                # Dispatch to external ACP / CLI Coding Agent with shared Model Channel Key!
                self.bus.publish(
                    conv_id,
                    {
                        "type": "step_start",
                        "conv_id": conv_id,
                        "badge": f"● 调用外部引擎 [{agent_id}]",
                    },
                )
                buf: list[str] = []
                stream_in_reasoning = False

                def _on_chunk(chunk: str) -> None:
                    nonlocal stream_in_reasoning
                    buf.append(chunk)
                    st = chunk.strip().lower()
                    if re.match(r"^(?:dsh\s*:\s*)?reasoning\s*:", st):
                        stream_in_reasoning = True
                    elif stream_in_reasoning and len(re.findall(r"[\u4e00-\u9fff]", chunk)) >= 6:
                        stream_in_reasoning = False
                    ev_kind = "reasoning_delta" if stream_in_reasoning else "text_delta"
                    self.bus.publish(
                        conv_id, {"type": ev_kind, "conv_id": conv_id, "delta": chunk}
                    )

                eff_ch, _eff_hdrs, eff_route = self.resolve_effective_channel(ch)
                agent_ch = self.resolve_channel_for_agent(agent_id, eff_ch)
                extra_a = self.external_args(agent_id, agent_ch, eff_route)
                cred_m = self.hub.creds.public_get(agent_id).get("model") or ""
                eff_model_used = cred_m or agent_ch.model
                eff_route_used = f"{agent_id}_cli"
                mq_info = self.hub.list_agents_status()
                ag_match = next((x for x in mq_info if x.get("id") == agent_id), None)
                if ag_match:
                    m_match = next(
                        (
                            m
                            for m in (ag_match.get("models") or [])
                            if m.get("id") == eff_model_used
                        ),
                        None,
                    )
                    if m_match and m_match.get("credits"):
                        eff_cost_hint = str(m_match["credits"])
                ok, out = self.hub.run_external_agent(
                    agent_id,
                    user_text,
                    Path(workspace),
                    agent_ch,
                    on_chunk=_on_chunk,
                    abort_event=abort_ev,
                    extra_args=extra_a,
                )
                raw_out = out or ("执行完成。" if ok else "外部 Agent 执行失败。")
                final_text, ext_reasoning = self.split_external_reasoning_and_answer(raw_out)
                steps_log.append(
                    {
                        "tool": agent_id,
                        "badge": f"● 外部引擎 [{agent_id}] · {eff_model_used}",
                        "ok": ok,
                        "summary": final_text[:240],
                    }
                )
                self.store.update_task(
                    task_id,
                    status="stopped" if abort_ev.is_set() else "done" if ok else "error",
                    output=final_text,
                )
            else:
                eff_ch_el, _h_el, eff_route_used = self.resolve_effective_channel(ch)
                eff_model_used = eff_ch_el.model
                eff_cost_hint = (
                    "本地 ¥0"
                    if eff_route_used == "local_free"
                    else (
                        "DeepSeek 官方账号额度"
                        if eff_route_used == "deepseek_account"
                        else "自定义 API Key"
                    )
                )
                final_text, steps_log = self._run_builtin_elara(
                    conv_id,
                    ch,
                    workspace,
                    abort_ev,
                    task_id,
                    user_goal=user_text,
                    attach_screen=attach_screen,
                    images=images,
                    attachments=attachments,
                    is_call=is_call,
                )

            run_meta = self._telemetry.get(conv_id) or {}
            merged_reasoning = (
                ext_reasoning or str(run_meta.get("reasoning") or "")
            ).strip()[:6000]
            mem_cands = (
                self.evolution.extract_memory_candidates(user_text, final_text)
                if not abort_ev.is_set() and not final_text.startswith("❌")
                else []
            )
            asst_msg = self.store.add_message(
                conv_id,
                "assistant",
                final_text or "（已完成）",
                steps=steps_log,
                meta={
                    "agent_id": agent_id,
                    "model": eff_model_used,
                    "route": eff_route_used,
                    "cost_hint": eff_cost_hint,
                    "permission_mode": eff_perm_mode,
                    "goal": user_text[:200],
                    "reasoning": merged_reasoning,
                    "elapsed_ms": int((time.monotonic() - t_start) * 1000),
                    "prompt_tokens": int(run_meta.get("prompt_tokens") or 0),
                    "completion_tokens": int(run_meta.get("completion_tokens") or 0),
                    "cache_hit_tokens": int(run_meta.get("cache_hit_tokens") or 0),
                    "context_tokens": int(run_meta.get("context_tokens") or 0),
                    "memory_candidates": mem_cands,
                },
            )
            if conv_id in self._telemetry:
                self._telemetry[conv_id]["reasoning"] = ""
            turn_ok = not abort_ev.is_set() and (
                ok if agent_id != "elara" else not final_text.startswith("❌")
            )
            self.evolution.record_trace(
                conv_id=conv_id,
                agent_id=agent_id,
                goal=user_text,
                steps=steps_log,
                ok=turn_ok,
                elapsed_ms=int((time.monotonic() - t_start) * 1000),
            )
            if turn_ok:
                self.cortex.note_completed_turn(self)
            self.store.update_conversation(conv_id, status="idle", unread=1)
            t_state = self._tool_states.get(conv_id) or {}
            if t_state.pop("plans_dirty", False):
                self.bus.publish(
                    conv_id,
                    {
                        "type": "plans_updated",
                        "conv_id": conv_id,
                        "plans": self.store.list_plans(),
                    },
                )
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
        images: list[str] | None = None,
        attachments: list[dict[str, Any]] | None = None,
        is_call: bool = False,
    ) -> tuple[str, list[dict[str, Any]]]:
        ch, extra_hdrs, eff_route = self.resolve_effective_channel(ch)
        if ch.kind != "ollama" and not ch.api_key.strip() and not extra_hdrs:
            if eff_route == "deepseek_account":
                msg = (
                    "当前处于「DeepSeek 官方账号额度」模式但尚未登录。"
                    "请点击「统一 API 与模型中心 → 一键登录 DeepSeek 账号」，"
                    "或切换到「API Key 通道」/「本地免费 Ollama」。"
                )
            else:
                msg = (
                    f"当前模型渠道「{ch.name}」尚未填入 API Key。请前往「统一 API 与模型中心」"
                    "填入 API Key，或切换为「DeepSeek 官方账号额度」/「本地免费 Ollama」。"
                )
            self.store.update_task(task_id, status="error", output=msg)
            return "❌ " + msg, []

        raw_msgs = self.store.list_messages(conv_id, limit=24)
        history: list[dict[str, Any]] = [
            {"role": m["role"], "content": m["content"]}
            for m in raw_msgs
            if m["role"] in ("user", "assistant")
        ]
        s = self.settings.get()
        state = self._tool_states.setdefault(conv_id, {})
        state["store"] = self.store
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
        if attachments and history and history[-1]["role"] == "user":
            att_blocks: list[str] = []
            budget = 14_000
            for a in attachments[:6]:
                body_t = str(a.get("text") or "").strip()
                if not body_t:
                    continue
                chunk = body_t[: min(len(body_t), budget)]
                budget = max(0, budget - len(chunk))
                att_blocks.append(f"[上传附件：{a['filename']} ({a['kind']})]\n{chunk}")
                if budget <= 0:
                    break
            if att_blocks:
                history[-1]["content"] = f"{history[-1]['content']}\n\n" + "\n\n".join(att_blocks)
        if images and history and history[-1]["role"] == "user":
            existing_imgs = list(history[-1].get("images") or [])
            history[-1]["images"] = (existing_imgs + list(images))[:4]
            if not ch.supports_vision:
                ch = dataclasses.replace(ch, supports_vision=True)
        sys_prompt = self._build_general_system_prompt(
            workspace, ch, user_goal=user_goal, is_call=is_call, conv_id=conv_id
        )
        schemas = self.registry.schemas()
        policy_key = profile(ch, eff_route)
        ctx = ToolContext(
            assisted=self.store.runtime_state(policy_key)["active"] == "assisted",
            cwd=Path(workspace) if workspace and Path(workspace).exists() else Path.home(),
            abort_event=abort_ev,
            state=state,
            allow_computer_control=s.computer_control_enabled,
            allow_web_search=s.web_search_enabled,
        )

        steps_log: list[dict[str, Any]] = []
        final_text = ""
        tot_p, tot_c, tot_hit, tot_ms, last_ctx = 0, 0, 0, 0, 0
        file_events: list[tuple[str, str, bool]] = []
        recent_sigs: list[str] = []
        cfg_steps = getattr(s, "max_tool_steps", None)
        if MAX_TURNS != 24:
            max_turns = max(1, int(MAX_TURNS))
        elif cfg_steps is not None:
            try:
                max_turns = max(4, min(200, int(cfg_steps)))
            except (TypeError, ValueError):
                max_turns = MAX_TURNS
        else:
            max_turns = MAX_TURNS

        def finish_files() -> bool:
            if not file_events or abort_ev.is_set():
                return True
            failed = set()
            recovered = 0
            for tool, path, ok in file_events:
                event = ("read" if tool == "read_file" else "change", path)
                if not ok:
                    failed.add(event)
                elif event in failed:
                    failed.remove(event)
                    recovered += 1
            self.store.runtime_state(
                policy_key,
                event={
                    "strategy": "assisted" if ctx.assisted else "standard",
                    "steps": True,
                    "errors": len(failed) + recovered,
                    "recovered": recovered,
                    "assists": ctx.auto_reads,
                    "verified": len({p for t, p, ok in file_events if ok and t != "read_file"}),
                },
            )
            return not any(kind == "change" for kind, _ in failed)

        for turn_idx in range(1, max_turns + 1):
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
                on_reasoning_delta=lambda r: self.bus.publish(
                    conv_id, {"type": "reasoning_delta", "conv_id": conv_id, "delta": r}
                ),
                extra_headers=extra_hdrs,
                thinking_effort=s.thinking_effort,
            )
            if resp.reasoning_text:
                self._telemetry.setdefault(conv_id, {})["reasoning"] = (
                    str(self._telemetry.get(conv_id, {}).get("reasoning") or "")
                    + resp.reasoning_text
                )[:4000]
            tot_p += resp.prompt_tokens
            tot_c += resp.completion_tokens
            tot_hit += min(resp.cache_hit_tokens, resp.prompt_tokens)
            tot_ms += resp.elapsed_ms
            if resp.prompt_tokens > 0:
                last_ctx = resp.prompt_tokens + resp.completion_tokens
            self._telemetry[conv_id] = {
                "prompt_tokens": tot_p,
                "completion_tokens": tot_c,
                "cache_hit_tokens": tot_hit,
                "context_tokens": last_ctx,
                "elapsed_ms": tot_ms,
                "reasoning": str(self._telemetry.get(conv_id, {}).get("reasoning") or ""),
            }
            if resp.error:
                finish_files()
                self.store.update_task(task_id, status="error", output=resp.error)
                return f"❌ {resp.error}", steps_log
            if resp.text:
                final_text = resp.text

            amsg: dict[str, Any] = {"role": "assistant", "content": resp.text}
            if resp.tool_calls:
                amsg["tool_calls"] = [dataclasses.asdict(tc) for tc in resp.tool_calls]
            history.append(amsg)

            if abort_ev.is_set():
                self.store.update_task(task_id, status="stopped", output=final_text)
                return final_text + "\n已停止", steps_log
            if not resp.tool_calls:
                if not finish_files():
                    warning = "❌ 仍有未成功的文件操作，请核查执行记录。"
                    self.store.update_task(task_id, status="error", output=warning)
                    return warning + "\n" + final_text, steps_log
                if not resp.text.strip():
                    self.store.update_task(task_id, status="error", output="缺少最终答复")
                    return "❌ 缺少最终答复，请检查模型与工具结果", steps_log
                self.store.update_task(task_id, status="done", output=final_text)
                return final_text, steps_log

            near_limit = max_turns >= 4 and turn_idx == max_turns - 1

            def _exec_one(tc: Any, *, is_near_limit: bool = near_limit) -> dict[str, Any]:
                spec = self.registry.get(tc.name)
                badge = self._badge(tc.name, tc.arguments)
                if spec is None:
                    return {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": f"未知工具：{tc.name}",
                    }
                sig = f"{tc.name}:{json.dumps(tc.arguments, ensure_ascii=False, sort_keys=True)}"
                recent_sigs.append(sig)
                if len(recent_sigs) >= 3 and recent_sigs[-1] == recent_sigs[-2] == recent_sigs[-3]:
                    dup_msg = (
                        "检测到你连续 3 次重复调用相同工具与参数。"
                        "请立即停止重复尝试，改换其他方式或直接基于已有信息向用户作答。"
                    )
                    steps_log.append(
                        {"tool": tc.name, "badge": badge, "ok": False, "summary": dup_msg}
                    )
                    return {"role": "tool", "tool_call_id": tc.id, "content": dup_msg}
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
                if tc.name in {"read_file", "edit_file", "write_file"}:
                    file_events.append((tc.name, str(tc.arguments.get("path", "")), out.ok))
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
                if is_near_limit:
                    msg_e["content"] = (
                        f"{out.text}\n\n[系统提示：即将达到本轮步数上限（{max_turns} 步），"
                        "下一步请直接汇总已完成的结果与剩余建议，停止继续调用工具。]"
                    )
                return msg_e

            def _is_safe(name: str) -> bool:
                sp = self.registry.get(name)
                return (
                    sp is not None
                    and sp.risk == "safe"
                    and name in {"list_dir", "read_file", "web_search", "fetch_url"}
                )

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

        finish_files()
        msg = (
            "已停止"
            if abort_ev.is_set()
            else f"已达当前执行步数上限（{max_turns} 步），请核对未完成步骤；"
            "可在「设置 → AI → 最大执行步数」或点击下方「调高步数并继续」调整。"
        )
        self.store.update_task(
            task_id, status="stopped" if abort_ev.is_set() else "error", output=msg
        )
        return "❌ " + msg, steps_log

    # ── Hive (蜂巢) Multi-Agent Collaborative Execution ──

    def run_hive_async(
        self,
        goal: str,
        agent_ids: list[str],
        workspace: str = "",
        mode: str = "divide",
        roles: dict[str, str] | None = None,
        dual: bool = False,
        source: str = "",
        recipe_id: str = "",
        file_tools: bool = False,
    ) -> dict[str, Any]:
        from elara_omni.hive import start_mission

        return start_mission(
            self, goal, agent_ids, workspace, mode, roles, dual, source, recipe_id, file_tools
        )
