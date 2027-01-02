"""Unified configuration, Model Channels (Key entered once, shared by all Agents) & Settings.

All private runtime data & API keys live strictly under git-ignored `data/`.
"""

from __future__ import annotations

import datetime
import functools
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
_CUSTOM_DATA_DIR = os.environ.get("ELARA_OMNI_DATA_DIR", "").strip()
DATA_DIR = (
    Path(_CUSTOM_DATA_DIR).expanduser().resolve() if _CUSTOM_DATA_DIR else (PROJECT_ROOT / "data")
)
CHANNELS_FILE = DATA_DIR / "model_channels.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
MEMORY_FILE = DATA_DIR / "memory.md"
PLUGINS_DIR = PROJECT_ROOT / "plugins"
USER_PLUGINS_DIR = DATA_DIR / "plugins"
SKILLS_FILE = DATA_DIR / "skills.json"
LESSONS_FILE = DATA_DIR / "lessons.json"
MCP_CONFIG_FILE = DATA_DIR / "mcp_servers.json"


def resolve_devhub_root() -> Path:
    """Resolve the sibling Developer Hub checkout without hardcoding a Windows drive letter."""
    for env_key in ("ELARA_DEVHUB_ROOT", "HUB_ROOT"):
        raw = (os.environ.get(env_key) or "").strip()
        if raw:
            return Path(raw).expanduser()
    sibling = PROJECT_ROOT.parent / "developer-hub"
    if sibling.exists():
        return sibling
    legacy = Path(r"D:\projects\developer-hub")
    return legacy if legacy.exists() else sibling


@functools.lru_cache(maxsize=1)
def get_build_info() -> dict[str, Any]:
    """Read running Git commit & startup timestamp once at host boot."""
    commit = "unknown"
    dirty = False
    git_bin = shutil.which("git")
    if git_bin:
        try:
            proc = subprocess.run(
                [git_bin, "rev-parse", "--short", "HEAD"],
                cwd=PROJECT_ROOT,
                capture_output=True,
                text=True,
                timeout=2.0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0 and proc.stdout.strip():
                commit = proc.stdout.strip()[:12]
            st = subprocess.run(
                [git_bin, "status", "--porcelain"],
                cwd=PROJECT_ROOT,
                capture_output=True,
                text=True,
                timeout=2.0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if st.returncode == 0:
                dirty = bool(st.stdout.strip())
        except Exception:  # noqa: BLE001
            pass
    return {
        "commit": commit,
        "dirty": dirty,
        "started_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


DESKTOP_PROVIDERS_FILE = (
    resolve_devhub_root() / "storage" / "desktop_profile" / "agent_providers.json"
)

CHANNEL_PRESETS: dict[str, dict[str, str]] = {
    "universal_relay": {
        "name": "通用 OpenAI 兼容 / 中转站（全引擎共享）",
        "kind": "openai_compat",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
    "deepseek_chat": {
        "name": "DeepSeek 官方 API Key（V3 Chat）",
        "kind": "openai_compat",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    "deepseek_reasoner": {
        "name": "DeepSeek 官方 API Key（R1 推理）",
        "kind": "openai_compat",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-reasoner",
    },
    "deepseek_flash": {
        "name": "DeepSeek 官方账号额度（V4.1 Flash）",
        "kind": "openai_compat",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-flash",
    },
    "siliconflow": {
        "name": "硅基流动 SiliconFlow（国内直连）",
        "kind": "openai_compat",
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "deepseek-ai/DeepSeek-V3",
    },
    "openrouter": {
        "name": "OpenRouter（全模型聚合通用）",
        "kind": "openai_compat",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "anthropic/claude-sonnet-4",
    },
    "dashscope_qwen": {
        "name": "通义千问 DashScope（阿里云）",
        "kind": "openai_compat",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-max",
    },
    "moonshot_kimi": {
        "name": "月之暗面 Kimi（Moonshot）",
        "kind": "openai_compat",
        "base_url": "https://api.moonshot.cn/v1",
        "model": "moonshot-v1-auto",
    },
    "zhipu_glm": {
        "name": "智谱 GLM（BigModel）",
        "kind": "openai_compat",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4-plus",
    },
    "tencent_hunyuan": {
        "name": "腾讯混元 Hunyuan（OpenAI 兼容）",
        "kind": "openai_compat",
        "base_url": "https://api.hunyuan.cloud.tencent.com/v1",
        "model": "hunyuan-turbos-latest",
    },
    "claude": {
        "name": "Anthropic Claude 原生",
        "kind": "anthropic",
        "base_url": "https://api.anthropic.com",
        "model": "claude-sonnet-4-20250514",
    },
    "ollama": {
        "name": "本地 Ollama（离线免费 ¥0）",
        "kind": "ollama",
        "base_url": "http://127.0.0.1:11434",
        "model": "qwen2.5:14b",
    },
}


def infer_vision_support(kind: str, model: str) -> bool:
    low = f"{kind} {model}".lower()
    if kind == "anthropic":
        return True
    return any(
        tok in low
        for tok in (
            "flash",
            "vl",
            "vision",
            "gpt-4o",
            "gpt-5",
            "claude",
            "gemini",
            "llava",
            "ui-tars",
            "qwen3-vl",
            "qwen2.5-vl",
        )
    )


def detect_windows_proxy() -> str:
    env_p = (
        os.environ.get("HTTPS_PROXY")
        or os.environ.get("https_proxy")
        or os.environ.get("HTTP_PROXY")
        or os.environ.get("http_proxy")
        or ""
    ).strip()
    if env_p:
        return env_p if "://" in env_p else f"http://{env_p}"
    if sys.platform != "win32":
        return ""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        ) as key:
            enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
            if not enabled:
                return ""
            server, _ = winreg.QueryValueEx(key, "ProxyServer")
            raw = str(server or "").strip()
            if "=" in raw:
                parts = dict(p.split("=", 1) for p in raw.split(";") if "=" in p)
                raw = parts.get("https") or parts.get("http") or ""
            raw = raw.strip()
            return raw if (not raw or "://" in raw) else f"http://{raw}"
    except Exception:  # noqa: BLE001
        return ""


def get_lan_ip() -> str:
    """Return real Wi-Fi/Ethernet LAN IPv4, skipping Clash/TUN (198.18.x.x) & loopback."""
    try:
        ips = [
            str(info[4][0])
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        ]
        for prefix in ("192.168.", "10.", "172."):
            for ip in ips:
                if ip.startswith(prefix) and not ip.startswith("172.17."):
                    return ip
        for ip in ips:
            if not ip.startswith(("127.", "169.254.", "198.18.", "198.19.")):
                return ip
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return str(s.getsockname()[0])
    except OSError:
        return "127.0.0.1"


@dataclass
class ModelChannel:
    id: str
    name: str
    kind: str  # "openai_compat" | "anthropic" | "ollama"
    base_url: str
    model: str
    api_key: str = ""
    proxy_url: str = ""
    supports_vision: bool = True
    timeout_s: float = 90.0

    def public_dict(self) -> dict[str, Any]:
        """Safe serialization for UI (masks secret key while indicating configured status)."""
        d = asdict(self)
        k = self.api_key.strip()
        d["has_key"] = bool(k) or self.kind == "ollama"
        d["api_key_masked"] = f"{k[:4]}...{k[-4:]}" if len(k) > 10 else ("••••" if k else "")
        d["api_key"] = ""
        return d

    def shared_env_vars(self) -> dict[str, str]:
        """Export env vars so DSH, Claude, Codex, OpenCode & Gemini share ONE Universal Key."""
        env: dict[str, str] = {}
        key = self.api_key.strip()
        base = self.base_url.rstrip("/")
        eff_model = self.model.strip()
        if "api.deepseek.com" in base.lower() and eff_model.lower() == "deepseek-flash" and key:
            # DeepSeek API Key exposes deepseek-chat / deepseek-reasoner (flash is OAuth-only)
            eff_model = "deepseek-chat"
        if self.kind == "anthropic" and key:
            env["ANTHROPIC_API_KEY"] = key
            if base and "api.anthropic.com" not in base:
                env["ANTHROPIC_BASE_URL"] = base
            if eff_model:
                env["ANTHROPIC_MODEL"] = eff_model
        elif self.kind == "openai_compat" and key:
            env["OPENAI_API_KEY"] = key
            env["OPENAI_BASE_URL"] = base
            if eff_model:
                env["OPENAI_MODEL"] = eff_model
            if "deepseek" in base.lower() or "deepseek" in eff_model.lower():
                env["DEEPSEEK_API_KEY"] = key
                env["DEEPSEEK_BASE_URL"] = base
                env["DEEPSEEK_MODEL"] = eff_model
                # DeepSeek also exposes Anthropic-compatible endpoint for Claude Code / DSH!
                env["ANTHROPIC_API_KEY"] = key
                env["ANTHROPIC_BASE_URL"] = "https://api.deepseek.com/anthropic"
                env["ANTHROPIC_MODEL"] = eff_model
        proxy = self.proxy_url.strip() or detect_windows_proxy()
        if proxy:
            env["HTTP_PROXY"] = proxy
            env["HTTPS_PROXY"] = proxy
        return env


class ChannelStore:
    """Unified Model Channel Store — Key entered once, shared by every Agent."""

    def __init__(self, path: Path = CHANNELS_FILE) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data = self._load()

    def _default_state(self) -> dict[str, Any]:
        ds_key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
        cl_key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
        oa_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
        # Import existing Desktop ELARA keys seamlessly if user already configured them!
        legacy = resolve_devhub_root() / "storage" / "desktop_profile" / "agent_providers.json"
        if legacy.exists():
            try:
                old = json.loads(legacy.read_text(encoding="utf-8"))
                for p in old.get("profiles") or []:
                    k = str(p.get("api_key") or "").strip()
                    if not k:
                        continue
                    if "deepseek" in str(p.get("base_url") or "").lower() and not ds_key:
                        ds_key = k
                    elif p.get("kind") == "anthropic" and not cl_key:
                        cl_key = k
                    elif p.get("kind") == "openai_compat" and not oa_key:
                        oa_key = k
            except (OSError, ValueError):
                pass

        channels = [
            asdict(
                ModelChannel(
                    id="deepseek_flash",
                    name="DeepSeek Flash（视觉 + 极速全能）",
                    kind="openai_compat",
                    base_url="https://api.deepseek.com/v1",
                    model="deepseek-flash",
                    api_key=ds_key,
                    supports_vision=True,
                )
            ),
            asdict(
                ModelChannel(
                    id="claude_sonnet",
                    name="Anthropic Claude",
                    kind="anthropic",
                    base_url="https://api.anthropic.com",
                    model="claude-sonnet-4-20250514",
                    api_key=cl_key,
                    supports_vision=True,
                )
            ),
            asdict(
                ModelChannel(
                    id="openai_compat",
                    name="OpenAI / 通用兼容中转",
                    kind="openai_compat",
                    base_url="https://api.openai.com/v1",
                    model="gpt-4o",
                    api_key=oa_key,
                    supports_vision=True,
                )
            ),
            asdict(
                ModelChannel(
                    id="local_ollama",
                    name="本地 Ollama（离线兜底）",
                    kind="ollama",
                    base_url="http://127.0.0.1:11434",
                    model="qwen2.5:14b",
                    supports_vision=False,
                )
            ),
        ]
        active = "deepseek_flash" if ds_key else ("claude_sonnet" if cl_key else "local_ollama")
        return {"active_id": active, "channels": channels}

    def _load(self) -> dict[str, Any]:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("channels"), list):
                    return raw
            except (OSError, ValueError):
                pass
        data = self._default_state()
        self._save(data)
        return data

    def _save(self, data: dict[str, Any]) -> None:
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def list_channels(self) -> list[ModelChannel]:
        self._data = self._load()
        out: list[ModelChannel] = []
        for item in self._data.get("channels") or []:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "openai_compat")
            model = str(item.get("model") or "")
            out.append(
                ModelChannel(
                    id=str(item.get("id") or f"ch_{uuid.uuid4().hex[:6]}"),
                    name=str(item.get("name") or "未命名渠道"),
                    kind=kind,
                    base_url=str(item.get("base_url") or ""),
                    model=model,
                    api_key=str(item.get("api_key") or ""),
                    proxy_url=str(item.get("proxy_url") or ""),
                    supports_vision=bool(
                        item["supports_vision"]
                        if "supports_vision" in item
                        else infer_vision_support(kind, model)
                    ),
                    timeout_s=float(item.get("timeout_s") or 90.0),
                )
            )
        return out

    def get_active(self) -> ModelChannel:
        chs = self.list_channels()
        aid = str(self._data.get("active_id") or "")
        for c in chs:
            if c.id == aid:
                return c
        return chs[0]

    def set_active(self, channel_id: str) -> None:
        self._data = self._load()
        self._data["active_id"] = channel_id
        self._save(self._data)
        self.sync_external_consumers()

    def upsert(self, payload: dict[str, Any], *, make_active: bool = True) -> ModelChannel:
        self._data = self._load()
        cid = str(payload.get("id") or f"ch_{uuid.uuid4().hex[:6]}").strip()
        existing_key = ""
        for item in self._data.get("channels") or []:
            if str(item.get("id")) == cid:
                existing_key = str(item.get("api_key") or "")
                break
        new_key = str(payload.get("api_key") or "").strip()
        kind = str(payload.get("kind") or "openai_compat").strip()
        model = str(payload.get("model") or "").strip()
        ch = ModelChannel(
            id=cid,
            name=str(payload.get("name") or "自定义渠道").strip(),
            kind=kind,
            base_url=str(payload.get("base_url") or "").strip(),
            model=model,
            api_key=new_key if new_key else existing_key,
            proxy_url=str(payload.get("proxy_url") or "").strip(),
            supports_vision=bool(
                payload["supports_vision"]
                if "supports_vision" in payload
                else infer_vision_support(kind, model)
            ),
        )
        items: list[dict[str, Any]] = list(self._data.get("channels") or [])
        replaced = False
        for i, item in enumerate(items):
            if str(item.get("id")) == cid:
                items[i] = asdict(ch)
                replaced = True
                break
        if not replaced:
            items.append(asdict(ch))
        self._data["channels"] = items
        if make_active:
            self._data["active_id"] = cid
        self._save(self._data)
        self.sync_external_consumers()
        return ch

    def sync_external_consumers(self) -> list[dict[str, Any]]:
        """Mirror unified API keys & active channel to Desktop 3D ELARA and report sync targets."""
        chs = self.list_channels()
        active = self.get_active()
        desktop_synced = False
        desktop_path = DESKTOP_PROVIDERS_FILE
        if desktop_path.parent.exists():
            try:
                existing: dict[str, Any] = {}
                if desktop_path.exists():
                    raw = json.loads(desktop_path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        existing = raw
                profiles = [
                    {
                        "id": c.id,
                        "name": c.name,
                        "kind": c.kind,
                        "base_url": c.base_url,
                        "model": c.model,
                        "api_key": c.api_key,
                        "proxy_url": c.proxy_url,
                        "supports_vision": c.supports_vision,
                    }
                    for c in chs
                ]
                existing["active_id"] = active.id
                existing["profiles"] = profiles
                tmp = desktop_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
                tmp.replace(desktop_path)
                desktop_synced = True
            except (OSError, ValueError):
                desktop_synced = False
        has_any_key = any(bool(c.api_key.strip()) for c in chs)
        return [
            {"id": "elara_omni", "name": "ELARA Omni 核心引擎", "ok": True, "detail": active.model},
            {
                "id": "desktop_pet",
                "name": "桌面 3D 艾拉拉 & Alt+Space",
                "ok": desktop_synced,
                "detail": "已自动镜像同步" if desktop_synced else "独立运行模式",
            },
            {
                "id": "dsh_acp",
                "name": "官方 DSH & 外部 Coding Agent",
                "ok": True,
                "detail": "环境变量自动注入" if has_any_key else "可登录官方账号或填 Key",
            },
        ]

    def sync_status(self) -> list[dict[str, Any]]:
        chs = self.list_channels()
        active = self.get_active()
        desktop_path = DESKTOP_PROVIDERS_FILE
        return [
            {"id": "elara_omni", "name": "ELARA Omni 核心引擎", "ok": True, "detail": active.model},
            {
                "id": "desktop_pet",
                "name": "桌面 3D 艾拉拉 & Alt+Space",
                "ok": desktop_path.exists(),
                "detail": "已联动共享密钥" if desktop_path.exists() else "未检测到本地配置",
            },
            {
                "id": "dsh_acp",
                "name": "官方 DSH & 外部 Coding Agent",
                "ok": True,
                "detail": "运行时自动注入 API Key 与代理",
            },
            {
                "id": "ollama",
                "name": "本地离线 Ollama 兜底",
                "ok": any(c.kind == "ollama" for c in chs),
                "detail": "断网可用",
            },
        ]

    def delete(self, channel_id: str) -> bool:
        self._data = self._load()
        items = [c for c in (self._data.get("channels") or []) if str(c.get("id")) != channel_id]
        if not items:
            return False
        self._data["channels"] = items
        if self._data.get("active_id") == channel_id:
            self._data["active_id"] = str(items[0].get("id") or "")
        self._save(self._data)
        return True


@dataclass
class HostSettings:
    default_agent: str = "elara"  # "elara" | "dsh" | "claude" | "codex" | "opencode" | ...
    billing_route: str = "deepseek_account"  # "deepseek_account" | "api_key" | "local_free"
    default_start_mode: str = "follow_last"  # "follow_last" | "elara"
    permission_mode: str = "confirm_writes"  # "confirm_writes" | "auto_safe" | "read_only"
    thinking_effort: str = "high"  # "off" | "low" | "medium" | "high"
    plan_mode: bool = False
    agent_preset: str = "standard"  # "standard" | "coding" | "cua_fast" | "research"
    theme: str = "mist_blue"  # "mist_blue" (雾蓝) | "midnight" (极夜)
    start_page: str = "auto"  # "auto" (手机直进聊天/电脑工作台) | "chat" | "home"
    voice_sound_feedback: bool = True  # ChatGPT-style acoustic chimes on voice start/send/cancel
    companion_name: str = "艾拉拉"  # Customizable Dot/Muse companion name
    user_callname: str = ""  # Optional user nickname
    companion_style: str = "dot_warm"  # "dot_warm" | "muse_coach" | "crisp_pro"
    font_size: int = 15
    collapse_process_on_done: bool = True
    pet_enabled: bool = True
    pet_name: str = "艾拉拉 3D"
    web_search_enabled: bool = True
    computer_control_enabled: bool = True
    idle_reclaim_minutes: int = 10
    max_concurrent_agents: int = 2
    max_tool_steps: int = 24
    default_workspace: str = str(Path.home())
    comfyui_url: str = "http://127.0.0.1:8188"
    devhub_url: str = field(
        default_factory=lambda: (
            (os.environ.get("ELARA_DEVHUB_URL") or "").strip().rstrip("/")
            or "http://127.0.0.1:8000"
        )
    )
    pairing_token: str = field(default_factory=lambda: secrets.token_urlsafe(12))
    disabled_modules: list[str] = field(default_factory=list)
    ota_manifest_url: str = (
        "https://github.com/AetherMiles/elara-omni/releases/latest/download/latest.json"
    )


class SettingsStore:
    def __init__(self, path: Path = SETTINGS_FILE) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._settings = self._load()

    def _load(self) -> HostSettings:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    valid = {k: v for k, v in raw.items() if k in HostSettings.__dataclass_fields__}
                    if "max_tool_steps" in valid:
                        try:
                            valid["max_tool_steps"] = max(4, min(200, int(valid["max_tool_steps"])))
                        except (TypeError, ValueError):
                            valid["max_tool_steps"] = 24
                    if "disabled_modules" in valid:
                        raw_dm = valid["disabled_modules"]
                        valid["disabled_modules"] = (
                            sorted({str(x).strip() for x in raw_dm if str(x).strip()})
                            if isinstance(raw_dm, list)
                            else []
                        )
                    settings_obj = HostSettings(**valid)
                    env_devhub = (os.environ.get("ELARA_DEVHUB_URL") or "").strip().rstrip("/")
                    if env_devhub and settings_obj.devhub_url == "http://127.0.0.1:8000":
                        settings_obj.devhub_url = env_devhub
                    return settings_obj
            except (OSError, ValueError, TypeError):
                pass
        s = HostSettings()
        self.save(s)
        return s

    def get(self) -> HostSettings:
        self._settings = self._load()
        return self._settings

    def save(self, s: HostSettings) -> None:
        self._settings = s
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(asdict(s), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def update(self, patch: dict[str, Any]) -> HostSettings:
        cur = asdict(self.get())
        for k, v in patch.items():
            if k in HostSettings.__dataclass_fields__ and k != "pairing_token":
                if k == "max_tool_steps":
                    try:
                        cur[k] = max(4, min(200, int(v)))
                    except (TypeError, ValueError):
                        cur[k] = 24
                elif k == "disabled_modules":
                    cur[k] = (
                        sorted({str(x).strip() for x in v if str(x).strip()})
                        if isinstance(v, list)
                        else []
                    )
                else:
                    cur[k] = v
        if patch.get("rotate_token"):
            cur["pairing_token"] = secrets.token_urlsafe(12)
        updated = HostSettings(**cur)
        self.save(updated)
        return updated
