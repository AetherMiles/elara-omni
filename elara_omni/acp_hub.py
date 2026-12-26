"""DSH-Go-Inspired Multi-Agent ACP Hub, 1-Click Installer, Hive Coordinator & Idle Governor.

Manages built-in ELARA Omni plus external Coding / ACP CLI Agents:
- ELARA Omni (built-in general + visual CUA + self-evolving)
- DSH (DeepSeek Harness: `@deepseek-ai/dsh`)
- Claude Agent (`@anthropic-ai/claude-code`)
- Codex (`@openai/codex`)
- OpenCode (`opencode-ai`, native ACP)
- Gemini CLI (`@google/gemini-cli`)
- Qwen Code (`@qwen-code/qwen-code`)
- Custom ACP CLI Agents (`data/custom_agents.json`)

Every external Agent automatically inherits the unified Model Channel API Key & Proxy
("Key 只填一次，能用它的 Agent 共用").
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from elara_omni import VERSION
from elara_omni.config import DATA_DIR, ModelChannel, detect_windows_proxy

CUSTOM_AGENTS_FILE = DATA_DIR / "custom_agents.json"
_VERSION_CACHE_LOCK = threading.Lock()
_VERSION_CACHE: dict[str, tuple[float, int, str]] = {}
_VERSION_CACHE_TTL_S = 120.0


def invalidate_version_cache(bin_path: str = "") -> None:
    with _VERSION_CACHE_LOCK:
        if bin_path:
            _VERSION_CACHE.pop(bin_path, None)
        else:
            _VERSION_CACHE.clear()


_AGENT_AUTH_META: dict[str, dict[str, str]] = {
    "elara": {
        "account_label": "用 DeepSeek 官方账号登录",
        "account_sub": "免 API Key 直连官方平台，优先消耗赠金",
        "key_kind": "openai_compat",
        "default_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-flash",
        "login_cmd": "",
    },
    "dsh": {
        "account_label": "用 DeepSeek 官方账号登录",
        "account_sub": "登录一次自动同步到 ~/.dsh 凭据库",
        "key_kind": "openai_compat",
        "default_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-flash",
        "login_cmd": "dsh",
    },
    "claude": {
        "account_label": "用 Claude 账号登录",
        "account_sub": "打开终端/浏览器完成官方登录，之后所有对话可用",
        "key_kind": "anthropic",
        "default_url": "https://api.anthropic.com",
        "default_model": "claude-sonnet-4-20250514",
        "login_cmd": "claude",
    },
    "codex": {
        "account_label": "用 ChatGPT 账号登录",
        "account_sub": "用浏览器登录 ChatGPT / OpenAI 账号",
        "key_kind": "openai_compat",
        "default_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o",
        "login_cmd": "codex login",
    },
    "gemini": {
        "account_label": "用 Google 账号登录",
        "account_sub": "在终端启动浏览器完成 Google 账号授权",
        "key_kind": "openai_compat",
        "default_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-2.5-pro",
        "login_cmd": "gemini",
    },
    "opencode": {
        "account_label": "配置 OpenCode 账号",
        "account_sub": "在终端运行 opencode auth login 或填自定义 Key",
        "key_kind": "openai_compat",
        "default_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "login_cmd": "opencode auth login",
    },
    "qwen": {
        "account_label": "用通义千问账号登录",
        "account_sub": "在终端启动浏览器完成 Qwen OAuth 登录或填 API Key",
        "key_kind": "openai_compat",
        "default_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen3-coder-plus",
        "login_cmd": "qwen",
    },
}


def _file_nonempty(p: Path) -> bool:
    try:
        return p.is_file() and p.stat().st_size > 2
    except OSError:
        return False


def _json_has_key(p: Path, keys: tuple[str, ...]) -> bool:
    try:
        if not p.is_file() or p.stat().st_size > 256 * 1024:
            return False
        obj = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
        return isinstance(obj, dict) and any(bool(obj.get(k)) for k in keys)
    except (OSError, ValueError):
        return False


def probe_agent_auth(
    agent_id: str,
    *,
    channels: list[ModelChannel] | None = None,
    deepseek_signed_in: bool = False,
    billing_route: str = "",
) -> dict[str, Any]:
    """Read-only check whether an agent has usable credentials (never returns secret values)."""
    home = Path.home()
    meta = _AGENT_AUTH_META.get(
        agent_id,
        {
            "account_label": "在主机终端登录",
            "account_sub": "按该 CLI 提示完成本地认证",
            "key_kind": "openai_compat",
            "default_url": "https://api.openai.com/v1",
            "default_model": "gpt-4o",
            "login_cmd": agent_id,
        },
    )
    chs = channels or []

    def has_ch_key(predicate: Callable[[ModelChannel], bool]) -> bool:
        return any(bool(c.api_key.strip()) and predicate(c) for c in chs)

    authenticated = False
    method = "none"
    label = "还没登录"

    if agent_id == "elara":
        if billing_route == "local_free":
            authenticated, method, label = True, "local_free", "本地 Ollama 免费"
        elif deepseek_signed_in and billing_route != "api_key":
            authenticated, method, label = True, "oauth", "已登录 DeepSeek 账号"
        elif has_ch_key(lambda _c: True):
            authenticated, method, label = True, "api_key", "已配 API Key"
        elif deepseek_signed_in:
            authenticated, method, label = True, "oauth", "已登录 DeepSeek 账号"
    elif agent_id == "dsh":
        if deepseek_signed_in:
            authenticated, method, label = True, "oauth", "已登录 DeepSeek 账号"
        elif (
            has_ch_key(lambda c: "deepseek" in (c.base_url + c.model).lower())
            or bool(os.environ.get("DEEPSEEK_API_KEY", "").strip())
            or _file_nonempty(home / ".dsh" / ".credentials.yaml")
        ):
            authenticated, method, label = True, "api_key", "已配置 DSH 凭据"
    elif agent_id == "claude":
        if has_ch_key(lambda c: c.kind == "anthropic" or "anthropic" in c.base_url.lower()) or bool(
            os.environ.get("ANTHROPIC_API_KEY", "").strip()
        ):
            authenticated, method, label = True, "api_key", "已配 Anthropic Key"
        elif _file_nonempty(home / ".claude" / ".credentials.json") or _json_has_key(
            home / ".claude.json", ("oauthAccount", "primaryApiKey")
        ):
            authenticated, method, label = True, "local_cli", "已登录 Claude 账号"
    elif agent_id == "codex":
        if has_ch_key(lambda c: "openai" in c.base_url.lower()) or bool(
            os.environ.get("OPENAI_API_KEY", "").strip()
        ):
            authenticated, method, label = True, "api_key", "已配 OpenAI Key"
        elif _file_nonempty(home / ".codex" / "auth.json"):
            authenticated, method, label = True, "local_cli", "已登录 Codex 账号"
    elif agent_id == "gemini":
        if bool(os.environ.get("GEMINI_API_KEY", "").strip()) or has_ch_key(
            lambda c: "generativelanguage" in c.base_url.lower() or "gemini" in c.model.lower()
        ):
            authenticated, method, label = True, "api_key", "已配 Gemini Key"
        elif _file_nonempty(home / ".gemini" / "oauth_creds.json"):
            authenticated, method, label = True, "local_cli", "已登录 Google 账号"
    elif agent_id == "qwen":
        if bool(os.environ.get("DASHSCOPE_API_KEY", "").strip()) or has_ch_key(
            lambda c: "dashscope" in c.base_url.lower() or "qwen" in c.model.lower()
        ):
            authenticated, method, label = True, "api_key", "已配通义 Key"
        elif _file_nonempty(home / ".qwen" / "oauth_creds.json"):
            authenticated, method, label = True, "local_cli", "已登录 Qwen 账号"
    elif agent_id == "opencode":
        if has_ch_key(lambda _c: True) or _file_nonempty(
            home / ".local" / "share" / "opencode" / "auth.json"
        ):
            authenticated, method, label = True, "api_key", "已配置认证"
    else:
        if has_ch_key(lambda _c: True):
            authenticated, method, label = True, "api_key", "已配置共享渠道"

    return {
        "authenticated": authenticated,
        "method": method,
        "label": label,
        **meta,
    }


@dataclass
class AgentDescriptor:
    id: str
    name: str
    group: str  # "primary" | "more" | "custom"
    binary: str
    npm_package: str
    subtitle: str
    supports_acp: bool = True
    builtin: bool = False
    exec_template: list[str] | None = None


BUILTIN_AGENTS: list[AgentDescriptor] = [
    AgentDescriptor(
        id="elara",
        name="ELARA Omni",
        group="primary",
        binary="builtin",
        npm_package="",
        subtitle="自带全能大脑 · 视觉控电脑 · 联网搜索 · 技能进化",
        supports_acp=True,
        builtin=True,
    ),
    AgentDescriptor(
        id="dsh",
        name="DSH",
        group="primary",
        binary="dsh",
        npm_package="@deepseek-ai/dsh",
        subtitle="DeepSeek Harness 开源插件化引擎",
        supports_acp=True,
        exec_template=["dsh", "--profile", "headless", "{prompt}"],
    ),
    AgentDescriptor(
        id="claude",
        name="Claude Agent",
        group="primary",
        binary="claude",
        npm_package="@anthropic-ai/claude-code",
        subtitle="Anthropic 官方 Claude Code CLI",
        supports_acp=True,
        exec_template=["claude", "-p", "{prompt}"],
    ),
    AgentDescriptor(
        id="codex",
        name="Codex",
        group="primary",
        binary="codex",
        npm_package="@openai/codex",
        subtitle="OpenAI 官方 Codex 编程与系统 Agent",
        supports_acp=True,
        exec_template=["codex", "exec", "{prompt}"],
    ),
    AgentDescriptor(
        id="opencode",
        name="OpenCode",
        group="more",
        binary="opencode",
        npm_package="opencode-ai",
        subtitle="开源多模型终端 Coding Agent（原生 ACP）",
        supports_acp=True,
        exec_template=["opencode", "run", "{prompt}"],
    ),
    AgentDescriptor(
        id="gemini",
        name="Gemini CLI",
        group="more",
        binary="gemini",
        npm_package="@google/gemini-cli",
        subtitle="Google Gemini 开源命令行 Agent",
        supports_acp=True,
        exec_template=["gemini", "-p", "{prompt}"],
    ),
    AgentDescriptor(
        id="qwen",
        name="Qwen Code",
        group="more",
        binary="qwen",
        npm_package="@qwen-code/qwen-code",
        subtitle="通义千问开源代码 Agent",
        supports_acp=True,
        exec_template=["qwen", "-p", "{prompt}"],
    ),
]


def _find_binary(name: str) -> str:
    if name == "builtin":
        return "builtin"
    hit = shutil.which(name) or shutil.which(f"{name}.cmd") or shutil.which(f"{name}.exe")
    if hit:
        return hit
    # Check standard Windows npm global prefix even if current process PATH hasn't reloaded yet
    npm_dir = Path(os.environ.get("APPDATA", "")) / "npm"
    for ext in (".cmd", ".exe", ""):
        cand = npm_dir / f"{name}{ext}"
        if cand.exists():
            return str(cand)
    node_dir = Path(r"C:\Program Files\nodejs")
    if name in ("node", "npm", "npx"):
        cand = node_dir / (f"{name}.exe" if name == "node" else f"{name}.cmd")
        if cand.exists():
            return str(cand)
    return ""


def _build_cli_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Build subprocess env with freshly-installed Node.js & npm global bin always in PATH."""
    env = os.environ.copy()
    prefix_dirs = [
        r"C:\Program Files\nodejs",
        str(Path(os.environ.get("APPDATA", "")) / "npm"),
    ]
    cur_path = env.get("PATH", "")
    missing = [
        d for d in prefix_dirs if d and Path(d).exists() and d.lower() not in cur_path.lower()
    ]
    if missing:
        env["PATH"] = ";".join(missing) + ";" + cur_path
    proxy = detect_windows_proxy()
    if proxy:
        env.setdefault("HTTP_PROXY", proxy)
        env.setdefault("HTTPS_PROXY", proxy)
    if extra:
        env.update(extra)
    return env


def _decode_output(raw: bytes) -> str:
    if not raw:
        return ""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gbk", errors="replace")


def _read_version(bin_path: str, *, force: bool = False) -> str:
    if not bin_path or bin_path == "builtin":
        return "0.3.0"
    try:
        mtime_ns = Path(bin_path).stat().st_mtime_ns
    except OSError:
        mtime_ns = 0
    now = time.monotonic()
    if not force:
        with _VERSION_CACHE_LOCK:
            cached = _VERSION_CACHE.get(bin_path)
            if cached and cached[1] == mtime_ns and (now - cached[0]) < _VERSION_CACHE_TTL_S:
                return cached[2]
    ver = ""
    try:
        proc = subprocess.run(
            [bin_path, "--version"],
            capture_output=True,
            timeout=4,
            check=False,
            env=_build_cli_env(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            txt = _decode_output(proc.stdout or proc.stderr).strip()
            lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
            ver = lines[0][:28] if lines else ""
    except Exception:  # noqa: BLE001
        ver = ""
    with _VERSION_CACHE_LOCK:
        _VERSION_CACHE[bin_path] = (now, mtime_ns, ver)
    return ver


class AcpAgentHub:
    """Unified Multi-Agent Hub, Custom ACP Registry, 1-Click Installer & Run Governor."""

    def __init__(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._active_runs: dict[str, dict[str, Any]] = {}
        self._install_jobs: dict[str, dict[str, Any]] = {}

    def _load_custom(self) -> list[AgentDescriptor]:
        if not CUSTOM_AGENTS_FILE.exists():
            return []
        try:
            raw = json.loads(CUSTOM_AGENTS_FILE.read_text(encoding="utf-8"))
            out: list[AgentDescriptor] = []
            for item in raw if isinstance(raw, list) else []:
                if isinstance(item, dict) and item.get("id") and item.get("binary"):
                    out.append(
                        AgentDescriptor(
                            id=str(item["id"]),
                            name=str(item.get("name") or item["id"]),
                            group="custom",
                            binary=str(item["binary"]),
                            npm_package=str(item.get("npm_package") or ""),
                            subtitle=str(item.get("subtitle") or "自定义 ACP / CLI Agent"),
                            supports_acp=True,
                            builtin=False,
                            exec_template=list(
                                item.get("exec_template") or [str(item["binary"]), "{prompt}"]
                            ),
                        )
                    )
            return out
        except (OSError, ValueError):
            return []

    def add_custom_agent(
        self, name: str, binary: str, args_template: str = "{prompt}", subtitle: str = ""
    ) -> AgentDescriptor:
        items = self._load_custom()
        aid = f"custom_{uuid.uuid4().hex[:6]}"
        tpl = [binary, *[a for a in args_template.split() if a]]
        desc = AgentDescriptor(
            id=aid,
            name=name.strip() or binary,
            group="custom",
            binary=binary.strip(),
            npm_package="",
            subtitle=subtitle.strip() or f"自定义 ACP/CLI：{binary}",
            supports_acp=True,
            builtin=False,
            exec_template=tpl,
        )
        items.append(desc)
        CUSTOM_AGENTS_FILE.write_text(
            json.dumps([asdict(x) for x in items], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return desc

    def all_descriptors(self) -> list[AgentDescriptor]:
        return [*BUILTIN_AGENTS, *self._load_custom()]

    def get_descriptor(self, agent_id: str) -> AgentDescriptor | None:
        return next((a for a in self.all_descriptors() if a.id == agent_id), None)

    def list_agents_status(
        self,
        *,
        force_refresh: bool = False,
        channels: list[ModelChannel] | None = None,
        deepseek_signed_in: bool = False,
        billing_route: str = "",
    ) -> list[dict[str, Any]]:
        descs = self.all_descriptors()
        with self._lock:
            active_copy = dict(self._active_runs)
            inst_copy = dict(self._install_jobs)

        paths = {d.id: _find_binary(d.binary) for d in descs}
        to_probe = [
            (d.id, paths[d.id])
            for d in descs
            if not d.builtin and paths[d.id]
        ]
        versions: dict[str, str] = {}
        if to_probe:
            if len(to_probe) == 1:
                aid, p = to_probe[0]
                versions[aid] = _read_version(p, force=force_refresh)
            else:
                with concurrent.futures.ThreadPoolExecutor(
                    max_workers=min(6, len(to_probe))
                ) as pool:
                    futs = {
                        pool.submit(_read_version, p, force=force_refresh): aid
                        for aid, p in to_probe
                    }
                    for fut, aid in futs.items():
                        versions[aid] = fut.result()

        out: list[dict[str, Any]] = []
        for desc in descs:
            path = paths[desc.id]
            installed = desc.builtin or bool(path)
            ver = VERSION if desc.builtin else versions.get(desc.id, "")
            running = [r for r in active_copy.values() if r.get("agent_id") == desc.id]
            inst = inst_copy.get(desc.id)
            out.append(
                {
                    "id": desc.id,
                    "name": desc.name,
                    "group": desc.group,
                    "binary": desc.binary,
                    "npm_package": desc.npm_package,
                    "subtitle": desc.subtitle,
                    "supports_acp": desc.supports_acp,
                    "builtin": desc.builtin,
                    "installed": installed,
                    "binary_path": path,
                    "version": ver,
                    "running_count": len(running),
                    "installing": bool(inst and inst.get("status") == "running"),
                    "install_log": (inst or {}).get("log", "")[-600:],
                    "auth": probe_agent_auth(
                        desc.id,
                        channels=channels,
                        deepseek_signed_in=deepseek_signed_in,
                        billing_route=billing_route,
                    ),
                }
            )
        return out

    def launch_auth_terminal(self, agent_id: str) -> tuple[bool, str]:
        """Launch an interactive host terminal window so the user can sign in once to a CLI."""
        desc = self.get_descriptor(agent_id)
        if desc is None or desc.builtin:
            return False, "该引擎无需终端登录，请使用 DeepSeek 账号或 API 中心。"
        bin_path = _find_binary(desc.binary)
        if not bin_path:
            return False, f"{desc.name} 尚未安装，请先安装后再登录。"
        login_cmds: dict[str, list[str]] = {
            "claude": [bin_path],
            "codex": [bin_path, "login"],
            "gemini": [bin_path],
            "dsh": [bin_path],
            "opencode": [bin_path, "auth", "login"],
            "qwen": [bin_path],
        }
        argv = login_cmds.get(agent_id, [bin_path])
        env = _build_cli_env()
        try:
            if os.name == "nt":
                # Open a visible interactive cmd/PowerShell window on host desktop
                cmdline = subprocess.list2cmdline(argv)
                subprocess.Popen(  # noqa: S603
                    ["cmd.exe", "/k", cmdline],
                    env=env,
                    creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                )
            else:
                term = (
                    shutil.which("x-terminal-emulator")
                    or shutil.which("gnome-terminal")
                    or shutil.which("xterm")
                )
                if not term:
                    return (
                        False,
                        f"当前环境未检测到图形终端，请在主机终端运行：{' '.join(argv)}",
                    )
                subprocess.Popen([term, "-e", *argv], env=env)  # noqa: S603
            return True, f"已在主机打开 {desc.name} 登录终端，完成登录后点击「刷新认证状态」。"
        except Exception as exc:  # noqa: BLE001
            return False, f"启动主机终端失败：{exc}"

    def active_runs_snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._active_runs.values())

    def register_run(self, run_id: str, agent_id: str, conv_id: str, title: str) -> None:
        with self._lock:
            self._active_runs[run_id] = {
                "run_id": run_id,
                "agent_id": agent_id,
                "conv_id": conv_id,
                "title": title[:48],
                "started_at": time.time(),
            }

    def finish_run(self, run_id: str) -> None:
        with self._lock:
            self._active_runs.pop(run_id, None)

    def start_install_agent(
        self, agent_id: str, on_done: Callable[[bool, str], None] | None = None
    ) -> tuple[bool, str]:
        desc = self.get_descriptor(agent_id)
        if desc is None or desc.builtin or not desc.npm_package:
            return False, "该引擎无需安装或未配置安装包名。"
        with self._lock:
            if self._install_jobs.get(agent_id, {}).get("status") == "running":
                return False, f"{desc.name} 正在安装中…"
            self._install_jobs[agent_id] = {
                "status": "running",
                "log": f"准备安装 {desc.name} ({desc.npm_package})…\n",
            }

        def _worker() -> None:
            logs: list[str] = [f"开始安装 {desc.name} ({desc.npm_package})…"]
            env = _build_cli_env()
            npm_bin = _find_binary("npm")
            if not npm_bin:
                logs.append("未检测到 Node.js / npm，正在通过 winget 安装 Node.js LTS…")
                self._set_inst_log(agent_id, "\n".join(logs))
                p_node = subprocess.run(
                    [
                        "winget",
                        "install",
                        "--id",
                        "OpenJS.NodeJS.LTS",
                        "--accept-package-agreements",
                        "--accept-source-agreements",
                        "--silent",
                    ],
                    capture_output=True,
                    timeout=300,
                    check=False,
                    env=env,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                logs.append(_decode_output(p_node.stdout or p_node.stderr)[-600:])
                env = _build_cli_env()
                npm_bin = _find_binary("npm")
                if not npm_bin:
                    logs.append(
                        "❌ Node.js 安装完成后未找到 npm，请重启主机或手动安装 Node.js 20+。"
                    )
                    self._finish_inst(agent_id, False, "\n".join(logs), on_done)
                    return

            logs.append(f"使用 npm ({npm_bin}) 全局安装 {desc.npm_package}…")
            self._set_inst_log(agent_id, "\n".join(logs))
            proc = subprocess.run(
                [npm_bin, "install", "-g", "--force", desc.npm_package],
                capture_output=True,
                timeout=300,
                check=False,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            logs.append(_decode_output(proc.stdout)[-800:])
            if proc.stderr:
                logs.append(_decode_output(proc.stderr)[-400:])
            ok = proc.returncode == 0
            invalidate_version_cache()
            logs.append(
                f"{'✅ 安装完成！' if ok else '❌ 安装失败（exit=' + str(proc.returncode) + '）'}"
            )
            self._finish_inst(agent_id, ok, "\n".join(logs), on_done)

        threading.Thread(target=_worker, daemon=True).start()
        return True, f"已启动 {desc.name} 后台安装任务。"

    def _set_inst_log(self, agent_id: str, text: str) -> None:
        with self._lock:
            if agent_id in self._install_jobs:
                self._install_jobs[agent_id]["log"] = text

    def _finish_inst(
        self,
        agent_id: str,
        ok: bool,
        log_text: str,
        on_done: Callable[[bool, str], None] | None,
    ) -> None:
        with self._lock:
            self._install_jobs[agent_id] = {"status": "done" if ok else "error", "log": log_text}
        if on_done:
            on_done(ok, log_text)

    def run_external_agent(
        self,
        agent_id: str,
        prompt: str,
        cwd: Path,
        channel: ModelChannel,
        *,
        on_chunk: Callable[[str], None],
        abort_event: threading.Event,
        extra_args: list[str] | None = None,
    ) -> tuple[bool, str]:
        """Execute an installed external CLI/ACP agent with shared Model Channel env injection."""
        desc = self.get_descriptor(agent_id)
        if desc is None or desc.builtin:
            return False, f"无效的外部 Agent：{agent_id}"
        bin_path = _find_binary(desc.binary)
        if not bin_path:
            return False, f"{desc.name} 尚未安装，请先在「Agent 中心」点击一键安装。"

        tpl = list(desc.exec_template or [desc.binary, "{prompt}"])
        cmd: list[str] = []
        for i, part in enumerate(tpl):
            if i == 0:
                cmd.append(bin_path)
            elif part == "{prompt}":
                if extra_args:
                    cmd.extend(extra_args)
                cmd.append(prompt)
            else:
                cmd.append(part.replace("{prompt}", prompt))
        env = _build_cli_env(channel.shared_env_vars())
        for key in (
            "GIT_DIR",
            "GIT_WORK_TREE",
            "GIT_COMMON_DIR",
            "GIT_INDEX_FILE",
            "GIT_OBJECT_DIRECTORY",
        ):
            env.pop(key, None)

        collected: list[str] = []
        try:
            proc = subprocess.Popen(  # noqa: S603
                cmd,
                cwd=str(cwd if cwd.exists() else Path.home()),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            assert proc.stdout is not None
            finished = threading.Event()

            def cancel_silent_process() -> None:
                # readline may block indefinitely when a CLI waits for interactive input.
                while not finished.wait(0.2):
                    if abort_event.is_set():
                        if proc.poll() is None:
                            proc.terminate()
                        return

            watcher = threading.Thread(target=cancel_silent_process, daemon=True)
            watcher.start()
            try:
                with proc.stdout:
                    for raw_line in proc.stdout:
                        if abort_event.is_set():
                            break
                        line = _decode_output(raw_line)
                        if line.lstrip().startswith(
                            ("[llm-deepseek-account]", "[deepseek-account]")
                        ):
                            continue
                        collected.append(line)
                        on_chunk(line)
                rc = proc.wait(timeout=10)
                if abort_event.is_set():
                    return False, "".join(collected) + "\n⏹ 已中止外部 Agent。"
                return rc == 0, "".join(collected).strip()
            finally:
                finished.set()
                watcher.join(timeout=1)
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
        except Exception as exc:  # noqa: BLE001
            return False, f"启动 {desc.name} 失败：{exc}"
