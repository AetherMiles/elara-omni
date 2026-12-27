"""DSH-Go-Inspired Multi-Agent ACP Hub, 1-Click Installer, Credential Store & Stdio ACP Runner.

Manages built-in ELARA Omni plus external Coding / ACP CLI Agents:
- ELARA Omni (built-in general + visual CUA + MCP tools + self-evolving)
- DSH (DeepSeek Harness: `@deepseek-ai/dsh`)
- WorkBuddy (Tencent CodeBuddy / WorkBuddy CLI: `@tencent-ai/codebuddy-code`)
- Qoder (Alibaba Qoder CLI: `@qoder-ai/qodercli` / `qoder` / `qodercn`)
- Claude Agent (`@anthropic-ai/claude-code`)
- Codex (`@openai/codex`)
- OpenCode (`opencode-ai`, native ACP)
- Gemini CLI (`@google/gemini-cli`)
- Qwen Code (`@qwen-code/qwen-code`)
- Custom ACP CLI Agents (`data/custom_agents.json`)

Every external Agent supports:
1. Official Account Login (browser OAuth / WeChat / Tencent / Qoder SSO via host terminal)
2. Official PAT / Dedicated API Key (`data/agent_credentials.json`, never logged or exposed)
3. Unified Model Channel API Key & Proxy injection ("Key 只填一次，能用它的 Agent 共用")
4. Selectable Transport: CLI Headless Print Mode (default) or Standard ACP JSON-RPC 2.0 over stdio
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import queue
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
AGENT_CREDENTIALS_FILE = DATA_DIR / "agent_credentials.json"
_VERSION_CACHE_LOCK = threading.Lock()
_VERSION_CACHE: dict[str, tuple[float, int, str]] = {}
_VERSION_CACHE_TTL_S = 120.0


def invalidate_version_cache(bin_path: str = "") -> None:
    with _VERSION_CACHE_LOCK:
        if bin_path:
            _VERSION_CACHE.pop(bin_path, None)
        else:
            _VERSION_CACHE.clear()


class AgentCredentialStore:
    """Per-agent PAT / official token, region & transport settings under git-ignored `data/`."""

    def __init__(self, path: Path = AGENT_CREDENTIALS_FILE) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {str(k): dict(v) for k, v in raw.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            pass
        return {}

    def _save(self, data: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def get(self, agent_id: str) -> dict[str, Any]:
        with self._lock:
            return dict(self._load().get(agent_id) or {})

    def public_get(self, agent_id: str) -> dict[str, Any]:
        rec = self.get(agent_id)
        tok = str(rec.get("pat_token") or "").strip()
        default_region = "internal" if agent_id == "workbuddy" else "global"
        region = str(rec.get("region") or default_region).strip() or default_region
        transport = str(rec.get("transport") or "cli").strip()
        if transport not in ("cli", "acp"):
            transport = "cli"
        return {
            "has_pat": bool(tok),
            "pat_masked": (
                f"{tok[:4]}...{tok[-4:]}" if len(tok) > 10 else ("••••" if tok else "")
            ),
            "region": region,
            "transport": transport,
            "model": str(rec.get("model") or "").strip(),
            "verified_auth": bool(rec.get("verified_auth", False)),
            "verified_label": str(rec.get("verified_label") or ""),
            "verified_at": float(rec.get("verified_at") or 0.0),
            "auth_expired": bool(rec.get("auth_expired", False)),
            "auth_expired_reason": str(rec.get("auth_expired_reason") or ""),
            "auth_expired_at": float(rec.get("auth_expired_at") or 0.0),
            "auth_file_mtime_at_fail": float(rec.get("auth_file_mtime_at_fail") or 0.0),
        }

    def record_verified_auth(self, agent_id: str, ok: bool, label: str = "") -> None:
        aid = agent_id.strip()
        if not aid:
            return
        with self._lock:
            data = self._load()
            rec = dict(data.get(aid) or {})
            rec["verified_auth"] = bool(ok)
            rec["verified_label"] = label.strip()[:80] if ok else ""
            rec["verified_at"] = time.time() if ok else 0.0
            if ok:
                rec["auth_expired"] = False
                rec["auth_expired_reason"] = ""
                rec["auth_expired_at"] = 0.0
                rec["auth_file_mtime_at_fail"] = 0.0
            data[aid] = rec
            self._save(data)

    def record_auth_expired(
        self, agent_id: str, reason: str, auth_file_mtime: float = 0.0
    ) -> None:
        aid = agent_id.strip()
        if not aid:
            return
        with self._lock:
            data = self._load()
            rec = dict(data.get(aid) or {})
            rec["verified_auth"] = False
            rec["auth_expired"] = True
            rec["auth_expired_reason"] = reason.strip()[:140]
            rec["auth_expired_at"] = time.time()
            rec["auth_file_mtime_at_fail"] = float(auth_file_mtime or 0.0)
            data[aid] = rec
            self._save(data)

    def clear_auth_expired(self, agent_id: str) -> None:
        aid = agent_id.strip()
        if not aid:
            return
        with self._lock:
            data = self._load()
            rec = dict(data.get(aid) or {})
            if not rec.get("auth_expired"):
                return
            rec["auth_expired"] = False
            rec["auth_expired_reason"] = ""
            rec["auth_expired_at"] = 0.0
            rec["auth_file_mtime_at_fail"] = 0.0
            data[aid] = rec
            self._save(data)

    def upsert(
        self,
        agent_id: str,
        *,
        pat_token: str | None = None,
        clear_pat: bool = False,
        region: str | None = None,
        transport: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        aid = agent_id.strip()
        if not aid:
            raise ValueError("缺少 agent_id")
        with self._lock:
            data = self._load()
            rec = dict(data.get(aid) or {})
            if clear_pat:
                rec["pat_token"] = ""
            elif pat_token is not None and pat_token.strip():
                rec["pat_token"] = pat_token.strip()
                rec["auth_expired"] = False
                rec["auth_expired_reason"] = ""
            if region is not None:
                reg = region.strip().lower()
                if reg in ("global", "cn", "internal", "external"):
                    rec["region"] = reg
            if transport is not None:
                tr = transport.strip().lower()
                if tr in ("cli", "acp"):
                    rec["transport"] = tr
            if model is not None:
                rec["model"] = model.strip()[:120]
            data[aid] = rec
            self._save(data)
        return self.public_get(aid)

    def env_vars_for(self, agent_id: str) -> dict[str, str]:
        """Return subprocess environment variables for the given agent (never logged)."""
        rec = self.get(agent_id)
        tok = str(rec.get("pat_token") or "").strip()
        region = str(rec.get("region") or "").strip().lower()
        env: dict[str, str] = {}
        if agent_id == "qoder":
            if tok:
                env["QODER_PERSONAL_ACCESS_TOKEN"] = tok
                if region == "cn":
                    env["QODERCN_PERSONAL_ACCESS_TOKEN"] = tok
        elif agent_id == "workbuddy":
            if tok:
                env["CODEBUDDY_API_KEY"] = tok
            if region == "internal" or (not region):
                env["CODEBUDDY_INTERNET_ENVIRONMENT"] = "internal"
        elif agent_id == "claude" and tok:
            env["ANTHROPIC_API_KEY"] = tok
        elif agent_id == "codex" and tok:
            env["OPENAI_API_KEY"] = tok
        elif agent_id == "gemini" and tok:
            env["GEMINI_API_KEY"] = tok
        elif agent_id == "qwen" and tok:
            env["DASHSCOPE_API_KEY"] = tok
        return env


_AGENT_AUTH_META: dict[str, dict[str, Any]] = {
    "elara": {
        "account_label": "用 DeepSeek 官方账号登录",
        "account_sub": "免 API Key 直连官方平台，优先消耗赠金",
        "key_kind": "openai_compat",
        "default_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-flash",
        "login_cmd": "",
        "pat_label": "",
        "pat_placeholder": "",
        "pat_hint": "",
        "regions": [],
    },
    "dsh": {
        "account_label": "用 DeepSeek 官方账号登录",
        "account_sub": "登录一次自动同步到 ~/.dsh 凭据库",
        "key_kind": "openai_compat",
        "default_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-flash",
        "login_cmd": "dsh",
        "pat_label": "",
        "pat_placeholder": "",
        "pat_hint": "",
        "regions": [],
    },
    "workbuddy": {
        "account_label": "用 WorkBuddy / 腾讯官方账号登录",
        "account_sub": "支持国内版微信 / 腾讯云 / 企业 SSO，或国际版 Google / GitHub 浏览器登录",
        "key_kind": "openai_compat",
        "default_url": "https://api.hunyuan.cloud.tencent.com/v1",
        "default_model": "hunyuan-turbos-latest",
        "login_cmd": "codebuddy",
        "pat_label": "WorkBuddy / CodeBuddy 永久 API Key（CODEBUDDY_API_KEY）",
        "pat_placeholder": "粘贴 CODEBUDDY_API_KEY（推荐，免反复 /login 过期）",
        "pat_hint": (
            "推荐：在腾讯云 WorkBuddy / CodeBuddy 控制台创建永久 API Key 粘贴于此，"
            "彻底避免浏览器会话 401 过期；支持国内版与国际版环境切换。"
        ),
        "pat_docs_url": "https://copilot.tencent.com/",
        "pat_docs_label": "前往腾讯 WorkBuddy 控制台获取 Key ↗",
        "regions": [
            {"value": "internal", "label": "国内版（微信 / 腾讯云）"},
            {"value": "global", "label": "国际版（Google / GitHub）"},
        ],
    },
    "qoder": {
        "account_label": "用 Qoder 官方账号登录",
        "account_sub": "打开浏览器 SSO 授权（支持 Qoder 国际版与 Qoder CN 中国区）",
        "key_kind": "openai_compat",
        "default_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen3-coder-plus",
        "login_cmd": "qodercli login",
        "pat_label": "Qoder 个人访问令牌 PAT（QODER_PERSONAL_ACCESS_TOKEN）",
        "pat_placeholder": "粘贴 Qoder 控制台 Integrations 生成的 PAT",
        "pat_hint": "适合无浏览器或手机远程触发；国际版与 Qoder CN 中国区可随时切换。",
        "pat_docs_url": "https://qoder.com/",
        "pat_docs_label": "前往 Qoder 控制台获取 PAT ↗",
        "regions": [
            {"value": "global", "label": "国际版（qoder.com）"},
            {"value": "cn", "label": "中国区（Qoder CN）"},
        ],
    },
    "claude": {
        "account_label": "用 Claude 账号登录",
        "account_sub": "打开终端/浏览器完成官方登录，之后所有对话可用",
        "key_kind": "anthropic",
        "default_url": "https://api.anthropic.com",
        "default_model": "claude-sonnet-4-20250514",
        "login_cmd": "claude",
        "pat_label": "",
        "pat_placeholder": "",
        "pat_hint": "",
        "regions": [],
    },
    "codex": {
        "account_label": "用 ChatGPT 账号登录",
        "account_sub": "用浏览器登录 ChatGPT / OpenAI 账号",
        "key_kind": "openai_compat",
        "default_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o",
        "login_cmd": "codex login",
        "pat_label": "",
        "pat_placeholder": "",
        "pat_hint": "",
        "regions": [],
    },
    "gemini": {
        "account_label": "用 Google 账号登录",
        "account_sub": "在终端启动浏览器完成 Google 账号授权",
        "key_kind": "openai_compat",
        "default_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-2.5-pro",
        "login_cmd": "gemini",
        "pat_label": "",
        "pat_placeholder": "",
        "pat_hint": "",
        "regions": [],
    },
    "opencode": {
        "account_label": "配置 OpenCode 账号",
        "account_sub": "在终端运行 opencode auth login 或填自定义 Key",
        "key_kind": "openai_compat",
        "default_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "login_cmd": "opencode auth login",
        "pat_label": "",
        "pat_placeholder": "",
        "pat_hint": "",
        "regions": [],
    },
    "qwen": {
        "account_label": "用通义千问账号登录",
        "account_sub": "在终端启动浏览器完成 Qwen OAuth 登录或填 API Key",
        "key_kind": "openai_compat",
        "default_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen3-coder-plus",
        "login_cmd": "qwen",
        "pat_label": "",
        "pat_placeholder": "",
        "pat_hint": "",
        "regions": [],
    },
}


def _file_nonempty(p: Path) -> bool:
    try:
        return p.is_file() and p.stat().st_size > 2
    except OSError:
        return False


def _dir_has_any_file(d: Path, names: tuple[str, ...]) -> bool:
    if not d.is_dir():
        return False
    return any(_file_nonempty(d / name) for name in names)


def _workbuddy_auth_file_mtime(home: Path | None = None) -> float:
    """Return latest mtime of CodeBuddy/WorkBuddy local auth session file (0.0 if absent)."""
    local_app = Path(os.environ.get("LOCALAPPDATA", "")) if os.environ.get("LOCALAPPDATA") else None
    candidates: list[Path] = []
    if local_app is not None:
        candidates.append(
            local_app
            / "CodeBuddyExtension"
            / "Data"
            / "Public"
            / "auth"
            / "Tencent-Cloud.coding-copilot.info"
        )
    h = home or Path.home()
    candidates.extend(
        [
            h / ".codebuddy" / "auth.json",
            h / ".workbuddy" / "auth.json",
        ]
    )
    best = 0.0
    for fp in candidates:
        try:
            if fp.is_file():
                best = max(best, fp.stat().st_mtime)
        except OSError:
            continue
    return best


def _workbuddy_auth_file_expired(home: Path | None = None, now: float | None = None) -> bool:
    """Inspect local WorkBuddy auth metadata timestamps (no secrets) for expiry."""
    ts_now = time.time() if now is None else float(now)
    local_app = Path(os.environ.get("LOCALAPPDATA", "")) if os.environ.get("LOCALAPPDATA") else None
    candidates: list[Path] = []
    if local_app is not None:
        candidates.append(
            local_app
            / "CodeBuddyExtension"
            / "Data"
            / "Public"
            / "auth"
            / "Tencent-Cloud.coding-copilot.info"
        )
    h = home or Path.home()
    candidates.extend([h / ".codebuddy" / "auth.json", h / ".workbuddy" / "auth.json"])
    for fp in candidates:
        try:
            if not fp.is_file() or fp.stat().st_size > 256 * 1024:
                continue
            obj = json.loads(fp.read_text(encoding="utf-8", errors="ignore"))
            if not isinstance(obj, dict):
                continue
            raw_auth = obj.get("auth")
            auth_obj: dict[str, Any] = raw_auth if isinstance(raw_auth, dict) else obj
            exp_raw = auth_obj.get("expiresAt") or auth_obj.get("expires_at")
            ref_raw = auth_obj.get("refreshExpiresAt") or auth_obj.get("refresh_expires_at")
            if isinstance(exp_raw, (int, float)) and exp_raw > 0:
                exp_s = float(exp_raw) / 1000.0 if exp_raw > 1e11 else float(exp_raw)
                ref_s = (
                    (float(ref_raw) / 1000.0 if ref_raw > 1e11 else float(ref_raw))
                    if isinstance(ref_raw, (int, float)) and ref_raw > 0
                    else 0.0
                )
                if exp_s < ts_now - 30.0 and (ref_s <= 0.0 or ref_s < ts_now - 30.0):
                    return True
        except (OSError, ValueError):
            continue
    return False


def detect_cli_auth_error(output: str) -> str:
    """Detect CLI authentication / 401 session-expiry errors even when CLI exits with code 0."""
    low = (output or "")[:6000].lower()
    if not low.strip():
        return ""
    patterns = (
        ("401 authentication required", "登录态已过期（HTTP 401），需重新 /login 授权"),
        ("please use /login", "登录态已过期，需在终端执行 /login 重新扫码登录"),
        ("please run /login", "尚未登录或会话已失效，需重新执行 /login"),
        ("auth_expired", "登录会话已过期，需重新登录"),
        ("request failed with status code 401", "认证被拒（HTTP 401），需重新登录"),
        ("not logged in", "当前 CLI 尚未登录"),
        ("please login", "当前 CLI 尚未登录"),
        ("authentication required", "认证已失效，需重新登录"),
        ("invalid api key", "API Key 无效或已过期"),
        ("account_sign_in_required", "需要登录官方账号"),
        ("unauthorized", "认证未通过（Unauthorized）"),
    )
    for needle, msg in patterns:
        if needle in low:
            return msg
    return ""


def _dir_has_glob_nonempty(d: Path, pattern: str) -> bool:
    if not d.is_dir():
        return False
    try:
        return any(p.is_file() and p.stat().st_size > 20 for p in d.glob(pattern))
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
    creds: AgentCredentialStore | None = None,
) -> dict[str, Any]:
    """Read-only check whether an agent has usable credentials (never returns secret values)."""
    home = Path.home()
    local_app = Path(os.environ.get("LOCALAPPDATA", "")) if os.environ.get("LOCALAPPDATA") else None
    meta = _AGENT_AUTH_META.get(
        agent_id,
        {
            "account_label": "在主机终端登录",
            "account_sub": "按该 CLI 提示完成本地认证",
            "key_kind": "openai_compat",
            "default_url": "https://api.openai.com/v1",
            "default_model": "gpt-4o",
            "login_cmd": agent_id,
            "pat_label": "",
            "pat_placeholder": "",
            "pat_hint": "",
            "regions": [],
        },
    )
    chs = channels or []
    cred_pub = creds.public_get(agent_id) if creds is not None else {
        "has_pat": False,
        "pat_masked": "",
        "region": "internal" if agent_id == "workbuddy" else "global",
        "transport": "cli",
    }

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
    elif agent_id == "workbuddy":
        if cred_pub["has_pat"] or bool(os.environ.get("CODEBUDDY_API_KEY", "").strip()):
            reg_txt = "国内版" if cred_pub["region"] == "internal" else "国际版"
            authenticated, method, label = True, "pat", f"已配官方 API Key（{reg_txt}）"
        elif (
            _dir_has_glob_nonempty(home / ".codebuddy" / "local_storage", "*.info")
            or _dir_has_glob_nonempty(home / ".workbuddy" / "local_storage", "*.info")
            or _json_has_key(home / ".codebuddy" / "settings.json", ("codebuddy", "account"))
            or _dir_has_any_file(
                home / ".codebuddy",
                ("auth.json", "credentials.json", "session.json", "models.json", "config.json"),
            )
            or _dir_has_any_file(
                home / ".workbuddy",
                ("auth.json", "credentials.json", "session.json", "models.json", "config.json"),
            )
            or (
                local_app is not None
                and _dir_has_any_file(
                    local_app / "CodeBuddyExtension",
                    ("auth.json", "credentials.json", "session.json", "token.json"),
                )
            )
        ):
            reg_txt = "国内版" if cred_pub["region"] == "internal" else "国际版"
            authenticated, method = True, "local_cli"
            label = f"已登录 WorkBuddy 官方账号（{reg_txt}）"
        elif has_ch_key(
            lambda c: c.id == "agent_workbuddy" or "hunyuan" in (c.base_url + c.model).lower()
        ):
            authenticated, method, label = True, "api_key", "已配自定义模型渠道"
    elif agent_id == "qoder":
        if (
            cred_pub["has_pat"]
            or bool(os.environ.get("QODER_PERSONAL_ACCESS_TOKEN", "").strip())
            or bool(os.environ.get("QODERCN_PERSONAL_ACCESS_TOKEN", "").strip())
        ):
            reg_txt = "中国区 CN" if cred_pub["region"] == "cn" else "国际版"
            authenticated, method, label = True, "pat", f"已配 Qoder PAT 令牌（{reg_txt}）"
        elif (
            _dir_has_any_file(
                home / ".qoder",
                (
                    "auth.json",
                    "credentials.json",
                    ".credentials.json",
                    "token.json",
                    "session.json",
                    "user.json",
                ),
            )
            or _dir_has_any_file(
                home / ".qoder-cn",
                (
                    "auth.json",
                    "credentials.json",
                    ".credentials.json",
                    "token.json",
                    "session.json",
                    "user.json",
                ),
            )
            or _dir_has_any_file(
                home / ".qodercn",
                (
                    "auth.json",
                    "credentials.json",
                    ".credentials.json",
                    "token.json",
                    "session.json",
                    "user.json",
                ),
            )
            or _json_has_key(
                home / ".qoder" / "settings.json",
                ("accessToken", "token", "refreshToken", "user", "account"),
            )
            or _json_has_key(
                home / ".qoder-cn" / "settings.json",
                ("accessToken", "token", "refreshToken", "user", "account"),
            )
        ):
            authenticated, method, label = True, "local_cli", "已登录 Qoder 官方账号"
        elif has_ch_key(lambda c: c.id == "agent_qoder"):
            authenticated, method, label = True, "api_key", "已配自定义渠道 Key"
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
        elif _file_nonempty(home / ".gemini" / "oauth_creds.json") or _json_has_key(
            home / ".gemini" / "google_accounts.json", ("active", "accounts")
        ):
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

    if not authenticated and cred_pub.get("verified_auth"):
        authenticated = True
        method = "local_cli"
        label = str(cred_pub.get("verified_label") or "本机 CLI 实测已登录")

    expired = False
    if authenticated and method == "local_cli":
        if cred_pub.get("auth_expired"):
            fail_mtime = float(cred_pub.get("auth_file_mtime_at_fail") or 0.0)
            cur_mtime = _workbuddy_auth_file_mtime(home) if agent_id == "workbuddy" else 0.0
            if agent_id == "workbuddy" and cur_mtime > fail_mtime + 1.0:
                if creds is not None:
                    creds.clear_auth_expired(agent_id)
            else:
                authenticated = False
                expired = True
                label = "登录已过期 · 点「认证」重新 /login（或填永久 API Key）"
        elif agent_id == "workbuddy" and _workbuddy_auth_file_expired(home):
            authenticated = False
            expired = True
            label = "本地登录票据已过期 · 点「认证」重新 /login 或填永久 API Key"

    return {
        "authenticated": authenticated,
        "expired": expired,
        "method": method,
        "label": label,
        "credentials": cred_pub,
        **meta,
    }


_WORKBUDDY_CLI_PRIORITY: tuple[str, ...] = (
    "hy4.1-flash",
    "hy4std",
    "deepseek-v4.1-flash",
    "deepseek-v4-pro",
    "kimi-k3.2-flash",
    "kimi-k3.1-pro",
    "glm-5.3-flash",
    "glm-5.4",
    "minimax-m4",
    "qwen4-max",
    "step-5",
    "mimo-v2.6-pro",
    "hy4.1-flash-paid",
    "minimax-m4-highspeed",
    "glm-5.3",
    "glm-5.2",
    "space-bunny",
    "minimax-m3.1-flash",
    "kimi-k3-1",
    "kimi-k2.8-preview",
)

def _m(
    mid: str,
    name: str,
    credits: str,
    ctx: int,
    desc: str,
    *,
    free: bool = False,
) -> dict[str, Any]:
    return {
        "id": mid,
        "name": name,
        "credits": credits,
        "free": free,
        "context_window": ctx,
        "desc": desc,
    }


_CURATED_AGENT_MODELS: dict[str, list[dict[str, Any]]] = {
    "workbuddy": [
        _m(
            "hy4.1-flash",
            "Hy4.1 Flash",
            "0x 限时免费",
            960000,
            "Tencent · 极速多模态（免积分）",
            free=True,
        ),
        _m("hy4std", "Hy4", "x0.29 积分", 960000, "Tencent · 旗舰智能体与多模态模型"),
        _m(
            "deepseek-v4.1-flash",
            "DeepSeek-V4.1-Flash",
            "x0.11 积分",
            1000000,
            "高性价比长上下文快思考",
        ),
        _m("deepseek-v4-pro", "DeepSeek-V4-Pro", "x0.51 积分", 1000000, "深度推理与复杂工程编码"),
        _m("kimi-k3.2-flash", "Kimi-K3.2-Flash", "x0.10 积分", 1000000, "超长文档与代码极速分析"),
        _m("glm-5.3-flash", "GLM-5.3-Flash", "x0.08 积分", 1000000, "轻量高频任务高性价比模型"),
        _m("glm-5.4", "GLM-5.4", "x0.69 积分", 1000000, "智谱旗舰编程与 Agent 模型"),
        _m("minimax-m4", "MiniMax-M4", "x0.35 积分", 1000000, "全能多轮推理与长上下文"),
        _m("qwen4-max", "Qwen4-Max", "x0.53 积分", 1000000, "通义旗舰通用与代码模型"),
        _m("step-5", "Step-5", "x0.33 积分", 1000000, "阶跃星辰多模态旗舰"),
        _m("mimo-v2.6-pro", "Xiaomi MiMo-V2.6-Pro", "x0.13 积分", 1000000, "小米高效推理编程模型"),
    ],
    "qoder": [
        _m("auto", "Qoder Auto（智能路由）", "按量积分", 256000, "自动匹配最合适代码模型"),
        _m("qwen3-coder-plus", "Qwen3 Coder Plus", "官方积分", 256000, "代码生成、重构与测试专精"),
        _m("claude-sonnet-4", "Claude Sonnet 4", "官方积分", 200000, "精准代码编辑与长上下文"),
        _m("deepseek-v4", "DeepSeek V4", "低积分消耗", 256000, "高性价比推理与中文工程"),
    ],
    "dsh": [
        _m("deepseek-flash", "V4.1 Flash", "官方余额/赠金", 1048576, "视觉 · 极速 · 长上下文"),
        _m("deepseek-v4-pro", "V4 Pro", "官方余额/赠金", 1048576, "深度思考 · 长上下文"),
        _m("deepseek-chat", "V3 Chat", "官方余额/API", 131072, "通用对话与编程"),
        _m("deepseek-reasoner", "R1 Reasoner", "官方余额/API", 131072, "深度链式推理"),
    ],
    "claude": [
        _m("sonnet", "Claude Sonnet（推荐）", "订阅/API", 200000, "Anthropic 日常编程主力"),
        _m("opus", "Claude Opus", "高配额消耗", 200000, "最强复杂架构与疑难排错"),
        _m("haiku", "Claude Haiku", "低配额消耗", 200000, "极速轻量问答与代码扫描"),
    ],
    "codex": [
        _m("gpt-5.3-codex", "GPT-5.3 Codex", "ChatGPT/API", 400000, "OpenAI 最新编程 Agent 模型"),
        _m("gpt-5.2-codex", "GPT-5.2 Codex", "ChatGPT/API", 400000, "稳定高速工程改码"),
        _m("o4-mini", "o4-mini", "低消耗推理", 200000, "快速轻量推理模型"),
    ],
    "opencode": [
        _m("deepseek/deepseek-chat", "DeepSeek Chat", "共享渠道", 131072, "ELARA 共享 Key"),
        _m("deepseek/deepseek-reasoner", "DeepSeek Reasoner", "共享渠道", 131072, "深度推理"),
        _m(
            "anthropic/claude-sonnet-4-20250514",
            "Claude Sonnet 4",
            "共享渠道",
            200000,
            "Anthropic 主力",
        ),
    ],
    "gemini": [
        _m("gemini-2.5-pro", "Gemini 2.5 Pro", "Google 配额", 1048576, "1M 上下文多模态与复杂工程"),
        _m(
            "gemini-2.5-flash",
            "Gemini 2.5 Flash",
            "免费/高配额",
            1048576,
            "超快响应日常协作",
            free=True,
        ),
    ],
    "qwen": [
        _m("qwen3-coder-plus", "Qwen3 Coder Plus", "通义配额", 262144, "通义千问开源代码专精"),
        _m("qwen3-max", "Qwen3 Max", "通义配额", 262144, "旗舰综合推理"),
    ],
}


def _load_workbuddy_local_catalog(
    home: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read real WorkBuddy model catalog, credit multipliers & today's log usage locally."""
    root = (home or Path.home()) / ".codebuddy"
    ls_dir = root / "local_storage"
    models: list[dict[str, Any]] = []
    promo_free_ids: set[str] = set()
    promo_note = ""

    if ls_dir.is_dir():
        candidates = sorted(
            ls_dir.glob("*.info"),
            key=lambda p: p.stat().st_mtime if p.is_file() else 0.0,
            reverse=True,
        )
        for fp in candidates:
            try:
                if fp.stat().st_size > 2_000_000:
                    continue
                raw = json.loads(fp.read_text(encoding="utf-8", errors="ignore"))
                rec = raw[0] if isinstance(raw, list) and raw and isinstance(raw[0], dict) else raw
                inner = rec.get("data") if isinstance(rec, dict) else None
                if not isinstance(inner, dict) or not isinstance(inner.get("models"), list):
                    continue
                for pr in inner.get("modelPromotions") or []:
                    if not isinstance(pr, dict) or not pr.get("enabled"):
                        continue
                    disc = pr.get("discount") or {}
                    if str(disc.get("discountedCredits") or "") == "0x" or disc.get("factor") == 0:
                        for mid in pr.get("modelIds") or []:
                            promo_free_ids.add(str(mid))
                        hov = pr.get("hover") or {}
                        if hov.get("textZh") and not promo_note:
                            promo_note = str(hov["textZh"])
                raw_models = [m for m in inner["models"] if isinstance(m, dict) and m.get("id")]
                # Keep chat/agent models (exclude pure image/video generation endpoints)
                prio_map = {mid: idx for idx, mid in enumerate(_WORKBUDDY_CLI_PRIORITY)}
                filtered: list[dict[str, Any]] = []
                for m in raw_models:
                    mid = str(m["id"])
                    if any(k in mid for k in ("image", "video", "kling")) or mid == "default":
                        continue
                    if mid == "hy4flash-free":
                        continue
                    cred_raw = str(m.get("credits") or "").strip()
                    is_free = (
                        mid in promo_free_ids
                        or "0.00" in cred_raw
                        or cred_raw.lower() in ("0x", "free")
                    )
                    if is_free:
                        cred_lbl = "0x 限时免费"
                    elif cred_raw:
                        c_norm = cred_raw.replace("credits", "").strip()
                        cred_lbl = f"{c_norm} 积分"
                    else:
                        cred_lbl = "标准积分"
                    desc = str(m.get("descriptionZh") or m.get("descriptionEn") or "").strip()
                    filtered.append(
                        {
                            "id": mid,
                            "name": str(m.get("name") or mid),
                            "credits": cred_lbl,
                            "free": is_free,
                            "context_window": int(m.get("maxInputTokens") or 200000),
                            "desc": desc[:96],
                            "_rank": prio_map.get(mid, 999),
                        }
                    )
                filtered.sort(key=lambda x: (x["_rank"], x["id"]))
                models = [{k: v for k, v in item.items() if k != "_rank"} for item in filtered[:22]]
                if models:
                    break
            except (OSError, ValueError):
                continue

    if not models:
        models = list(_CURATED_AGENT_MODELS["workbuddy"])

    # Summarize recent local session credit events from ~/.codebuddy/logs (read-only, zero secrets)
    sessions_today = 0
    credits_today = 0.0
    logs_root = root / "logs"
    if logs_root.is_dir():
        day_dirs = sorted(
            [d for d in logs_root.iterdir() if d.is_dir() and d.name[:4].isdigit()],
            reverse=True,
        )
        if day_dirs:
            import re as _re

            for lf in sorted(day_dirs[0].glob("*.log"))[:6]:
                try:
                    tail = lf.read_text(encoding="utf-8", errors="ignore")[-40_000:]
                    for m_cr in _re.finditer(r"Credit received:.*?credit=([\d.]+)", tail):
                        sessions_today += 1
                        credits_today += float(m_cr.group(1))
                except (OSError, ValueError):
                    continue

    free_cnt = sum(1 for m in models if m.get("free"))
    summary_parts = [f"共 {len(models)} 个可用模型"]
    if free_cnt:
        summary_parts.append(f"{free_cnt} 个 0x 免费")
    if sessions_today:
        summary_parts.append(f"近期记录 {sessions_today} 次调用消耗 {credits_today:g} 积分")
    quota = {
        "summary": " · ".join(summary_parts),
        "detail": (
            f"{promo_note + ' · ' if promo_note else ''}"
            "WorkBuddy CLI 本地接口暂不返回账户剩余总积分数字，已实时同步各模型消耗倍率"
            "（选 0x 模型免扣积分），点右侧可直达官网查看总余额。"
        ),
        "console_url": "https://copilot.tencent.com",
        "console_label": "查看 WorkBuddy 积分 ↗",
        "credits_used_recent": round(credits_today, 4),
        "sessions_recent": sessions_today,
    }
    return models, quota


def discover_agent_models_and_quota(
    agent_id: str,
    creds: AgentCredentialStore | None = None,
    *,
    home: Path | None = None,
) -> dict[str, Any]:
    """Return selectable models, active selected model, and quota/credits info for an engine."""
    cred_pub = creds.public_get(agent_id) if creds is not None else {}
    saved_model = str(cred_pub.get("model") or "").strip()

    if agent_id == "workbuddy":
        models, quota = _load_workbuddy_local_catalog(home=home)
        default_id = models[0]["id"] if models else "hy4.1-flash"
        return {
            "models": models,
            "selected_model": saved_model or default_id,
            "quota": quota,
        }

    curated = list(_CURATED_AGENT_MODELS.get(agent_id) or [])
    default_id = curated[0]["id"] if curated else ""
    quota_map: dict[str, dict[str, Any]] = {
        "qoder": {
            "summary": f"Qoder 官方积分制 · {len(curated)} 个常用模型",
            "detail": (
                "Qoder CLI 积分余额在 Qoder 官网账户页查看；"
                "选择模型后每次对话自动注入 --model。"
            ),
            "console_url": "https://qoder.com",
            "console_label": "查看 Qoder 积分 ↗",
        },
        "claude": {
            "summary": "Claude Pro/Max 订阅或 Anthropic API 计费",
            "detail": "可在下方切换 Sonnet / Opus / Haiku，执行时自动注入 --model。",
            "console_url": "https://console.anthropic.com",
            "console_label": "查看 Anthropic 额度 ↗",
        },
        "codex": {
            "summary": "ChatGPT 订阅额度或 OpenAI API 计费",
            "detail": "支持切换 GPT-5.3 Codex / GPT-5.2 Codex / o4-mini，执行时自动注入 -m。",
            "console_url": "https://platform.openai.com/usage",
            "console_label": "查看 OpenAI 额度 ↗",
        },
        "gemini": {
            "summary": "Google AI Studio / Gemini CLI 配额",
            "detail": "支持切换 Gemini 2.5 Pro / Flash。",
            "console_url": "https://aistudio.google.com",
            "console_label": "查看 Gemini 配额 ↗",
        },
        "qwen": {
            "summary": "通义千问 OAuth / DashScope 配额",
            "detail": "支持切换 Qwen3 Coder Plus / Qwen3 Max。",
            "console_url": "https://bailian.console.aliyun.com",
            "console_label": "查看百炼额度 ↗",
        },
        "opencode": {
            "summary": "复用 ELARA 共享渠道或 OpenCode 本地认证",
            "detail": "可在下方切换 provider/model。",
            "console_url": "",
            "console_label": "",
        },
        "dsh": {
            "summary": "复用 DeepSeek 官方账号余额 / 赠金",
            "detail": "与 ELARA 共用 DeepSeek 实时余额。",
            "console_url": "https://platform.deepseek.com",
            "console_label": "DeepSeek 平台 ↗",
        },
    }
    return {
        "models": curated,
        "selected_model": saved_model or default_id,
        "quota": quota_map.get(
            agent_id,
            {
                "summary": "按该引擎自身配置计费",
                "detail": "",
                "console_url": "",
                "console_label": "",
            },
        ),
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
    binary_aliases: tuple[str, ...] = ()
    transport: str = "cli_headless"  # "builtin_react_mcp" | "cli_headless" | "cli_headless+acp"
    transport_label: str = "CLI 无头子进程"
    acp_args: tuple[str, ...] = ()
    install_hint: str = ""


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
        transport="builtin_react_mcp",
        transport_label="内置 ReAct + MCP 工具",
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
        transport="cli_headless",
        transport_label="CLI 无头 · 官方 OAuth + 桥接",
    ),
    AgentDescriptor(
        id="workbuddy",
        name="WorkBuddy",
        group="primary",
        binary="codebuddy",
        binary_aliases=("codebuddy-code", "cbc", "workbuddy"),
        npm_package="@tencent-ai/codebuddy-code",
        subtitle="腾讯 WorkBuddy / CodeBuddy CLI（官方账号 · API Key · ACP/MCP）",
        supports_acp=True,
        exec_template=["codebuddy", "-p", "--output-format", "text", "{prompt}"],
        transport="cli_headless+acp",
        transport_label="CLI 无头 · 支持 ACP & MCP",
        acp_args=("--acp",),
        install_hint=(
            "npm i -g @tencent-ai/codebuddy-code 或 "
            "irm https://copilot.tencent.com/cli/install.ps1 | iex"
        ),
    ),
    AgentDescriptor(
        id="qoder",
        name="Qoder",
        group="primary",
        binary="qodercli",
        binary_aliases=("qoder", "qodercn"),
        npm_package="@qoder-ai/qodercli",
        subtitle="阿里 Qoder CLI（官方账号 · PAT 令牌 · ACP/MCP）",
        supports_acp=True,
        exec_template=["qodercli", "-p", "{prompt}", "--output-format", "text"],
        transport="cli_headless+acp",
        transport_label="CLI 无头 · 支持 ACP & MCP",
        acp_args=("--acp",),
        install_hint="npm i -g @qoder-ai/qodercli 或 irm https://qoder.com/install.ps1 | iex",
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
        transport="cli_headless",
        transport_label="CLI 无头 · OAuth / API Key",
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
        transport="cli_headless",
        transport_label="CLI 无头 · OAuth / API Key",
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
        transport="cli_headless+acp",
        transport_label="CLI 无头 · 支持 ACP & MCP",
        acp_args=("acp",),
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
        transport="cli_headless",
        transport_label="CLI 无头 · Google OAuth / Key",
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
        transport="cli_headless",
        transport_label="CLI 无头 · 通义 OAuth / Key",
    ),
]


def _find_binary(name: str) -> str:
    if name == "builtin":
        return "builtin"
    hit = shutil.which(name) or shutil.which(f"{name}.cmd") or shutil.which(f"{name}.exe")
    if hit:
        return hit
    home = Path.home()
    local_app = Path(os.environ.get("LOCALAPPDATA", "")) if os.environ.get("LOCALAPPDATA") else None
    search_dirs: list[Path] = [
        Path(os.environ.get("APPDATA", "")) / "npm",
        home / ".local" / "bin",
        home / ".qoder" / "bin",
        home / ".codebuddy" / "bin",
    ]
    if local_app is not None:
        search_dirs.extend(
            [
                local_app / "Programs" / "qoder",
                local_app / "qoder",
                local_app / "CodeBuddy",
                local_app / "WorkBuddy" / "resources" / "cli",
            ]
        )
    for directory in search_dirs:
        if not directory.exists():
            continue
        for ext in (".cmd", ".exe", ""):
            cand = directory / f"{name}{ext}"
            if cand.is_file():
                return str(cand)
    node_dir = Path(r"C:\Program Files\nodejs")
    if name in ("node", "npm", "npx"):
        cand = node_dir / (f"{name}.exe" if name == "node" else f"{name}.cmd")
        if cand.exists():
            return str(cand)
    return ""


def _find_binary_for_desc(desc: Any, *, region: str = "") -> str:
    if getattr(desc, "builtin", False):
        return "builtin"
    aliases = tuple(getattr(desc, "binary_aliases", ()) or ())
    names = [str(desc.binary), *aliases]
    if getattr(desc, "id", "") == "qoder" and region == "cn" and "qodercn" in names:
        names = ["qodercn", *[n for n in names if n != "qodercn"]]
    for nm in names:
        found = _find_binary(nm)
        if found:
            return found
    return ""


def _build_cli_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Build subprocess env with freshly-installed Node.js, npm & native CLI bins in PATH."""
    env = os.environ.copy()
    home = Path.home()
    prefix_dirs = [
        r"C:\Program Files\nodejs",
        str(Path(os.environ.get("APPDATA", "")) / "npm"),
        str(home / ".local" / "bin"),
        str(home / ".qoder" / "bin"),
        str(home / ".codebuddy" / "bin"),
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


def _extract_acp_update_text(params: dict[str, Any]) -> str:
    """Extract incremental assistant text from standard ACP `session/update` notifications."""
    upd = params.get("update")
    if isinstance(upd, dict):
        kind = str(upd.get("sessionUpdate") or upd.get("type") or "")
        if kind and "thought" in kind.lower():
            return ""
        content = upd.get("content")
        if isinstance(content, dict) and content.get("type") == "text":
            return str(content.get("text") or "")
        if isinstance(content, list):
            parts = [
                str(b.get("text") or "")
                for b in content
                if isinstance(b, dict) and b.get("type") == "text"
            ]
            return "".join(parts)
        if isinstance(upd.get("text"), str):
            return str(upd["text"])
        if isinstance(upd.get("delta"), str):
            return str(upd["delta"])
    if isinstance(params.get("delta"), str):
        return str(params["delta"])
    if isinstance(params.get("text"), str):
        return str(params["text"])
    return ""


def _extract_acp_result_text(result: Any) -> str:
    if isinstance(result, str):
        return result
    if not isinstance(result, dict):
        return ""
    for key in ("text", "output", "response", "message"):
        val = result.get(key)
        if isinstance(val, str) and val.strip():
            return val
    content = result.get("content")
    if isinstance(content, list):
        parts = [
            str(b.get("text") or "")
            for b in content
            if isinstance(b, dict) and b.get("type") == "text"
        ]
        return "".join(parts)
    return ""


def run_acp_stdio_command(
    cmd: list[str],
    prompt: str,
    cwd: Path,
    env: dict[str, str],
    *,
    on_chunk: Callable[[str], None],
    abort_event: threading.Event,
    handshake_timeout_s: float = 12.0,
    prompt_timeout_s: float = 240.0,
) -> tuple[bool, str, bool]:
    """Run one turn over standard ACP (Agent Client Protocol) JSON-RPC 2.0 stdio.

    Returns `(ok, text, handshake_ok)`:
    - If `handshake_ok` is False, caller may cleanly fall back to CLI headless mode.
    """
    proc = subprocess.Popen(  # noqa: S603
        cmd,
        cwd=str(cwd if cwd.exists() else Path.home()),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert proc.stdin is not None and proc.stdout is not None
    lines_q: queue.Queue[str | None] = queue.Queue()

    def _reader() -> None:
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                lines_q.put(_decode_output(raw))
        finally:
            lines_q.put(None)

    reader_t = threading.Thread(target=_reader, daemon=True)
    reader_t.start()

    def _send(msg: dict[str, Any]) -> None:
        assert proc.stdin is not None
        payload = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
        proc.stdin.write(payload)
        proc.stdin.flush()

    collected: list[str] = []
    handshake_ok = False
    session_id = ""

    def _wait_response(target_id: int, timeout_s: float) -> tuple[bool, Any, str]:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if abort_event.is_set():
                return False, None, "⏹ 已中止 ACP 会话。"
            rem = min(0.25, max(0.05, deadline - time.monotonic()))
            try:
                line = lines_q.get(timeout=rem)
            except queue.Empty:
                if proc.poll() is not None:
                    return False, None, f"ACP 进程提前退出 (code={proc.returncode})"
                continue
            if line is None:
                return False, None, "ACP 标准输出已关闭"
            txt = line.strip()
            if not txt.startswith("{"):
                continue
            try:
                obj = json.loads(txt)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            if obj.get("method") == "session/update":
                delta = _extract_acp_update_text(obj.get("params") or {})
                if delta:
                    collected.append(delta)
                    on_chunk(delta)
                continue
            if obj.get("id") == target_id:
                if "error" in obj and obj["error"]:
                    err_obj = obj["error"]
                    msg = (
                        str(err_obj.get("message") or err_obj)
                        if isinstance(err_obj, dict)
                        else str(err_obj)
                    )
                    return False, None, f"ACP 错误：{msg}"
                return True, obj.get("result"), ""
        return False, None, "ACP 响应超时"

    try:
        _send(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": 1,
                    "clientInfo": {"name": "elara-omni", "version": VERSION},
                    "clientCapabilities": {},
                },
            }
        )
        ok_init, _, err_init = _wait_response(1, handshake_timeout_s)
        if not ok_init:
            return False, err_init, False

        _send(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session/new",
                "params": {"cwd": str(cwd), "mcpServers": []},
            }
        )
        ok_sess, res_sess, err_sess = _wait_response(2, handshake_timeout_s)
        if not ok_sess:
            return False, err_sess, False
        if isinstance(res_sess, dict):
            session_id = str(res_sess.get("sessionId") or res_sess.get("session_id") or "")
        handshake_ok = True

        _send(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "session/prompt",
                "params": {
                    "sessionId": session_id,
                    "prompt": [{"type": "text", "text": prompt}],
                },
            }
        )
        ok_prompt, res_prompt, err_prompt = _wait_response(3, prompt_timeout_s)
        if abort_event.is_set() and session_id:
            try:
                _send(
                    {
                        "jsonrpc": "2.0",
                        "method": "session/cancel",
                        "params": {"sessionId": session_id},
                    }
                )
            except OSError:
                pass
            return False, "".join(collected) + "\n⏹ 已中止 ACP Agent。", True
        if not ok_prompt:
            return False, "".join(collected) or err_prompt, True
        final_extra = _extract_acp_result_text(res_prompt)
        if final_extra and not collected:
            collected.append(final_extra)
            on_chunk(final_extra)
        return True, "".join(collected).strip(), True
    except OSError as exc:
        return False, f"ACP 管道通信失败：{exc}", handshake_ok
    finally:
        for stream in (proc.stdin, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
        reader_t.join(timeout=2)
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass


class AcpAgentHub:
    """Unified Multi-Agent Hub, Custom ACP Registry, Credential Store & 1-Click Installer."""

    def __init__(self, creds_path: Path = AGENT_CREDENTIALS_FILE) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.creds = AgentCredentialStore(creds_path)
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
                    acp_raw = item.get("acp_args")
                    acp_tuple = (
                        tuple(str(x) for x in acp_raw)
                        if isinstance(acp_raw, list) and acp_raw
                        else ()
                    )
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
                            transport="cli_headless+acp" if acp_tuple else "cli_headless",
                            transport_label=(
                                "CLI 无头 · 支持 ACP" if acp_tuple else "自定义 CLI 子进程"
                            ),
                            acp_args=acp_tuple,
                        )
                    )
            return out
        except (OSError, ValueError):
            return []

    def add_custom_agent(
        self,
        name: str,
        binary: str,
        args_template: str = "{prompt}",
        subtitle: str = "",
        acp_flag: str = "",
    ) -> AgentDescriptor:
        items = self._load_custom()
        aid = f"custom_{uuid.uuid4().hex[:6]}"
        tpl = [binary, *[a for a in args_template.split() if a]]
        acp_tuple = tuple(a for a in acp_flag.split() if a)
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
            transport="cli_headless+acp" if acp_tuple else "cli_headless",
            transport_label="CLI 无头 · 支持 ACP" if acp_tuple else "自定义 CLI 子进程",
            acp_args=acp_tuple,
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

        paths = {
            d.id: _find_binary_for_desc(d, region=self.creds.public_get(d.id)["region"])
            for d in descs
        }
        to_probe = [(d.id, paths[d.id]) for d in descs if not d.builtin and paths[d.id]]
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
            cred_pub = self.creds.public_get(desc.id)
            active_transport = (
                "acp_stdio"
                if (desc.acp_args and cred_pub["transport"] == "acp")
                else desc.transport
            )
            mq = (
                {"models": [], "selected_model": "", "quota": {}}
                if desc.builtin
                else discover_agent_models_and_quota(desc.id, creds=self.creds)
            )
            out.append(
                {
                    "id": desc.id,
                    "name": desc.name,
                    "group": desc.group,
                    "binary": desc.binary,
                    "npm_package": desc.npm_package,
                    "subtitle": desc.subtitle,
                    "supports_acp": desc.supports_acp,
                    "acp_capable": bool(desc.acp_args),
                    "transport": active_transport,
                    "transport_label": (
                        "标准 ACP (JSON-RPC)"
                        if active_transport == "acp_stdio"
                        else desc.transport_label
                    ),
                    "install_hint": desc.install_hint,
                    "builtin": desc.builtin,
                    "installed": installed,
                    "binary_path": path,
                    "version": ver,
                    "running_count": len(running),
                    "installing": bool(inst and inst.get("status") == "running"),
                    "install_log": (inst or {}).get("log", "")[-600:],
                    "models": mq["models"],
                    "selected_model": mq["selected_model"],
                    "quota": mq["quota"],
                    "auth": probe_agent_auth(
                        desc.id,
                        channels=channels,
                        deepseek_signed_in=deepseek_signed_in,
                        billing_route=billing_route,
                        creds=self.creds,
                    ),
                }
            )
        return out

    def launch_auth_terminal(self, agent_id: str) -> tuple[bool, str]:
        """Launch an interactive host terminal window so the user can sign in once to a CLI."""
        desc = self.get_descriptor(agent_id)
        if desc is None or desc.builtin:
            return False, "该引擎无需终端登录，请使用 DeepSeek 账号或 API 中心。"
        cred_pub = self.creds.public_get(agent_id)
        bin_path = _find_binary_for_desc(desc, region=cred_pub["region"])
        if not bin_path:
            return False, f"{desc.name} 尚未安装，请先安装后再登录。"
        login_cmds: dict[str, list[str]] = {
            "claude": [bin_path],
            "codex": [bin_path, "login"],
            "gemini": [bin_path],
            "dsh": [bin_path],
            "opencode": [bin_path, "auth", "login"],
            "qwen": [bin_path],
            "workbuddy": [bin_path],
            "qoder": (
                [bin_path, "--config-dir", str(Path.home() / ".qoder-cn"), "login"]
                if cred_pub["region"] == "cn"
                else [bin_path, "login"]
            ),
        }
        argv = login_cmds.get(agent_id, [bin_path])
        env = _build_cli_env(self.creds.env_vars_for(agent_id))
        try:
            if os.name == "nt":
                cmdline = subprocess.list2cmdline(argv)
                if agent_id == "workbuddy":
                    banner = (
                        "echo. && echo [ELARA Omni] 已打开 WorkBuddy 终端：请在提示符中输入 "
                        "/login 并回车扫码重新登录，完成后回网页点「刷新状态」即可。 && echo. && "
                    )
                    cmdline = banner + cmdline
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

    def verify_agent_auth_live(self, agent_id: str) -> tuple[bool, str]:
        """Run a real, read-only CLI probe on this host to verify live authentication."""
        desc = self.get_descriptor(agent_id)
        if desc is None:
            return False, f"未找到引擎：{agent_id}"
        if desc.builtin:
            return True, "ELARA Omni 内置引擎已就绪。"
        cred_pub = self.creds.public_get(agent_id)
        bin_path = _find_binary_for_desc(desc, region=cred_pub["region"])
        if not bin_path:
            return False, f"{desc.name} CLI 尚未安装。"

        env = _build_cli_env(self.creds.env_vars_for(agent_id))
        for clash_k in ("OPENAI_BASE_URL", "ANTHROPIC_BASE_URL", "DEEPSEEK_API_KEY"):
            env.pop(clash_k, None)
        cf = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        try:
            if agent_id == "workbuddy":
                proc = subprocess.run(  # noqa: S603
                    [bin_path, "-p", "--output-format", "text", "只回复两个字：正常"],
                    capture_output=True,
                    timeout=20,
                    check=False,
                    env=env,
                    creationflags=cf,
                )
                out = _decode_output(proc.stdout or proc.stderr).strip()
                auth_err = detect_cli_auth_error(out)
                ok = proc.returncode == 0 and bool(out) and not auth_err
                reg_txt = "国内版" if cred_pub["region"] == "internal" else "国际版"
                lbl = f"实测已登录 WorkBuddy（{reg_txt}）"
                if ok:
                    self.creds.record_verified_auth(agent_id, True, lbl)
                elif auth_err:
                    self.creds.record_auth_expired(
                        agent_id, auth_err, _workbuddy_auth_file_mtime()
                    )
                else:
                    self.creds.record_verified_auth(agent_id, False, "")
                return (
                    ok,
                    f"✓ WorkBuddy CLI 实测连通正常（返回：{out[:40]}）"
                    if ok
                    else (
                        "WorkBuddy 登录态已过期（HTTP 401）：点「打开终端登录」后输入 /login "
                        "回车重新扫码；若想免反复过期，可在控制台申请 CODEBUDDY_API_KEY "
                        "粘贴到「官方 API Key」栏。"
                        if auth_err
                        else (
                            f"WorkBuddy CLI 尚未完成登录"
                            f"（{out[:120] or f'exit={proc.returncode}'}）"
                        )
                    ),
                )

            if agent_id == "qoder":
                cmd = [bin_path]
                if cred_pub["region"] == "cn":
                    cmd.extend(["--config-dir", str(Path.home() / ".qoder-cn")])
                cmd.append("status")
                proc = subprocess.run(  # noqa: S603
                    cmd, capture_output=True, timeout=10, check=False, env=env, creationflags=cf
                )
                out = _decode_output(proc.stdout or proc.stderr).strip()
                low = out.lower()
                ok = (
                    proc.returncode == 0
                    and "not logged in" not in low
                    and "未登录" not in out
                    and ("account:" in low or "logged in" in low or "@" in out)
                )
                reg_txt = "中国区 CN" if cred_pub["region"] == "cn" else "国际版"
                lbl = f"实测已登录 Qoder（{reg_txt}）"
                self.creds.record_verified_auth(agent_id, ok, lbl)
                return (
                    ok,
                    f"✓ Qoder CLI 实测已登录（{reg_txt}）"
                    if ok
                    else (
                        "Qoder CLI 尚未登录（请在主机终端运行 qodercli login；"
                        f"当前输出：{out[:100]}）"
                    ),
                )

            if agent_id == "claude":
                proc = subprocess.run(  # noqa: S603
                    [bin_path, "auth", "status"],
                    capture_output=True,
                    timeout=10,
                    check=False,
                    env=env,
                    creationflags=cf,
                )
                out = _decode_output(proc.stdout or proc.stderr).strip()
                ok = False
                try:
                    j = json.loads(out)
                    ok = bool(j.get("loggedIn"))
                except ValueError:
                    ok = proc.returncode == 0 and '"loggedIn": true' in out.lower()
                self.creds.record_verified_auth(agent_id, ok, "实测已登录 Claude 账号")
                return (
                    ok,
                    "✓ Claude Code 实测已登录"
                    if ok
                    else "Claude Code 尚未登录（请点「打开终端」运行 claude 完成授权或填 API Key）",
                )

            if agent_id == "codex":
                proc = subprocess.run(  # noqa: S603
                    [bin_path, "login", "status"],
                    capture_output=True,
                    timeout=10,
                    check=False,
                    env=env,
                    creationflags=cf,
                )
                out = _decode_output(proc.stdout or proc.stderr).strip()
                low = out.lower()
                ok = proc.returncode == 0 and "not logged in" not in low and bool(out)
                self.creds.record_verified_auth(agent_id, ok, "实测已登录 Codex 账号")
                return (
                    ok,
                    f"✓ Codex CLI 实测已登录（{out[:60]}）"
                    if ok
                    else f"Codex CLI 尚未登录（请点「打开终端」运行 codex login；{out[:80]}）",
                )

            # Fallback for gemini / qwen / opencode / dsh / custom
            auth_info = probe_agent_auth(agent_id, creds=self.creds)
            if auth_info.get("authenticated"):
                return True, f"✓ {desc.name} 凭据已就绪（{auth_info.get('label', '')}）"
            return (
                False,
                f"{desc.name} 尚未检测到本机 CLI 凭据，请点「打开终端」登录后再试。",
            )
        except subprocess.TimeoutExpired:
            return False, f"探测 {desc.name} 登录状态超时（可能正在等待交互登录）。"
        except Exception as exc:  # noqa: BLE001
            return False, f"探测 {desc.name} 失败：{exc}"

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
        """Execute an external CLI/ACP agent with shared channel & per-agent credential env."""
        desc = self.get_descriptor(agent_id)
        if desc is None or desc.builtin:
            return False, f"无效的外部 Agent：{agent_id}"
        cred_pub = self.creds.public_get(agent_id)
        bin_path = _find_binary_for_desc(desc, region=cred_pub["region"])
        if not bin_path:
            return False, f"{desc.name} 尚未安装，请先在「Agent 中心」点击一键安装。"

        # Only inject generic channel env vars when the agent relies on shared/custom API Key
        # (never hijack official CLI OAuth accounts like WorkBuddy / Qoder / Claude / Codex!)
        auth_info = probe_agent_auth(agent_id, channels=[channel], creds=self.creds)
        merged_extra: dict[str, str] = {}
        if agent_id in ("dsh", "opencode") or auth_info["method"] == "api_key":
            merged_extra.update(channel.shared_env_vars())
        merged_extra.update(self.creds.env_vars_for(agent_id))
        env = _build_cli_env(merged_extra)
        if auth_info["method"] in ("local_cli", "pat") and agent_id in (
            "workbuddy",
            "qoder",
            "claude",
            "codex",
            "gemini",
            "qwen",
        ):
            for clash_k in (
                "OPENAI_BASE_URL",
                "ANTHROPIC_BASE_URL",
                "DEEPSEEK_API_KEY",
            ):
                env.pop(clash_k, None)
        for key in (
            "GIT_DIR",
            "GIT_WORK_TREE",
            "GIT_COMMON_DIR",
            "GIT_INDEX_FILE",
            "GIT_OBJECT_DIRECTORY",
        ):
            env.pop(key, None)

        # Optional Standard ACP (Agent Client Protocol) JSON-RPC 2.0 over stdio transport
        acp_args = tuple(getattr(desc, "acp_args", ()) or ())
        if acp_args and cred_pub["transport"] == "acp" and not extra_args:
            ok_acp, text_acp, handshake_ok = run_acp_stdio_command(
                [bin_path, *acp_args],
                prompt,
                cwd,
                env,
                on_chunk=on_chunk,
                abort_event=abort_event,
            )
            if handshake_ok:
                return ok_acp, text_acp

        tpl = list(desc.exec_template or [desc.binary, "{prompt}"])
        sel_model = str(cred_pub.get("model") or "").strip()
        model_args: list[str] = []
        has_explicit_model = any(
            x in ("--model", "-m") for x in (extra_args or [])
        )
        if sel_model and not has_explicit_model and sel_model.lower() != "auto":
            if agent_id in ("workbuddy", "qoder", "claude"):
                model_args = ["--model", sel_model]
            elif agent_id in ("codex", "opencode", "gemini", "qwen"):
                model_args = ["-m", sel_model]
        cmd: list[str] = []
        for i, part in enumerate(tpl):
            if i == 0:
                cmd.append(bin_path)
                if agent_id == "qoder" and cred_pub["region"] == "cn":
                    cmd.extend(["--config-dir", str(Path.home() / ".qoder-cn")])
                if model_args and agent_id in ("workbuddy", "qoder", "claude", "gemini", "qwen"):
                    cmd.extend(model_args)
            elif part == "{prompt}":
                if model_args and agent_id in ("codex", "opencode"):
                    cmd.extend(model_args)
                if extra_args:
                    cmd.extend(extra_args)
                cmd.append(prompt)
            else:
                cmd.append(part.replace("{prompt}", prompt))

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
                full_out = "".join(collected).strip()
                if abort_event.is_set():
                    return False, full_out + "\n⏹ 已中止外部 Agent。"
                auth_err = detect_cli_auth_error(full_out)
                if auth_err:
                    self.creds.record_auth_expired(
                        agent_id,
                        auth_err,
                        _workbuddy_auth_file_mtime() if agent_id == "workbuddy" else 0.0,
                    )
                    return False, full_out
                if rc == 0 and full_out and agent_id == "workbuddy":
                    self.creds.clear_auth_expired(agent_id)
                return rc == 0, full_out
            finally:
                finished.set()
                watcher.join(timeout=1)
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
        except Exception as exc:  # noqa: BLE001
            return False, f"启动 {desc.name} 失败：{exc}"
