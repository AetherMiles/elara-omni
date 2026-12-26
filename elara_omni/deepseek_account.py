"""Official DeepSeek Account OAuth PKCE Login, Profile, Balance & Live Model Catalog.

Follows the official DeepSeek Harness (`@deepseek-ai/dsh-deepseek-account`) protocol:
- Browser PKCE login via `https://platform.deepseek.com/auth-api/v0/dsh/auth_init` & `auth_exchange`
- Local callback at `http://127.0.0.1:<port>/oauth/callback`
- Profile (`GET /auth-api/v0/users/current`) & Wallet Balance (`GET /api/v0/users/get_user_summary`)
- API Key Balance (`GET https://api.deepseek.com/user/balance`)
- Live Model Discovery (`GET https://api.deepseek.com/models`) for both OAuth token & API Key

All credentials are stored strictly under git-ignored `data/deepseek_account.json`.
"""

from __future__ import annotations

import base64
import concurrent.futures
import hashlib
import hmac
import json
import platform
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from pathlib import Path
from typing import Any

from elara_omni import VERSION
from elara_omni.config import DATA_DIR, detect_windows_proxy

ACCOUNT_FILE = DATA_DIR / "deepseek_account.json"
PLATFORM_ORIGIN = "https://platform.deepseek.com"
API_ORIGIN = "https://api.deepseek.com"
ACCOUNT_TOKEN_HEADER = "x-dsh-auth-token"
TOP_UP_URL = "https://platform.deepseek.com/top_up"
USAGE_URL = "https://platform.deepseek.com/usage"

DEFAULT_DEEPSEEK_MODELS: list[dict[str, Any]] = [
    {
        "id": "deepseek-flash",
        "name": "V4.1 Flash",
        "raw_name": "DeepSeek Flash",
        "context_window": 1_048_576,
        "supports_vision": True,
        "supports_thinking": True,
        "badge": "视觉 · 极速",
    },
    {
        "id": "deepseek-chat",
        "name": "V3 Chat",
        "raw_name": "DeepSeek Chat",
        "context_window": 131_072,
        "supports_vision": False,
        "supports_thinking": False,
        "badge": "通用对话",
    },
    {
        "id": "deepseek-reasoner",
        "name": "R1 Reasoner",
        "raw_name": "DeepSeek Reasoner",
        "context_window": 131_072,
        "supports_vision": False,
        "supports_thinking": True,
        "badge": "深度推理",
    },
]


def short_model_name(raw: str) -> str:
    """Format model IDs cleanly like DSH Go (e.g. `deepseek-v4.1-flash` -> `V4.1 Flash`)."""
    txt = str(raw or "").strip()
    if not txt:
        return "Model"
    if "/" in txt:
        vendor, rest = txt.split("/", 1)
        if rest.lower().startswith(vendor.lower()):
            txt = rest
    low = txt.lower()
    if low.startswith("deepseek"):
        txt = txt[8:].lstrip("-_ ")
    if not txt:
        return raw
    parts = [p for p in txt.replace("_", "-").split("-") if p]
    return " ".join(p.upper() if len(p) == 1 else (p[0].upper() + p[1:]) for p in parts)


def _opener(proxy_url: str = "") -> urllib.request.OpenerDirector:
    chosen = proxy_url.strip() or detect_windows_proxy()
    if chosen:
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": chosen, "https": chosen})
        )
    return urllib.request.build_opener()


def _client_headers() -> dict[str, str]:
    sys_map = {"Windows": "desktop-win", "Darwin": "desktop-mac", "Linux": "desktop-linux"}
    return {
        "x-client-platform": sys_map.get(platform.system(), "web"),
        "x-client-version": "0.3.0",
        "User-Agent": f"ELARA-Omni/{VERSION}",
    }


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _platform_envelope(raw: bytes) -> dict[str, Any]:
    obj = json.loads(raw.decode("utf-8", "ignore"))
    if not isinstance(obj, dict) or obj.get("code") != 0:
        raise RuntimeError(f"平台返回异常：{obj.get('msg') or obj.get('code')}")
    data = obj.get("data") or {}
    if not isinstance(data, dict) or int(data.get("biz_code", -1)) != 0:
        raise RuntimeError(f"平台业务错误：code={data.get('biz_code')}")
    biz = data.get("biz_data")
    return biz if isinstance(biz, dict) else {"value": biz}


def fetch_api_key_balance(api_key: str, proxy_url: str = "") -> dict[str, Any]:
    """Fetch official DeepSeek API Key balance via `GET https://api.deepseek.com/user/balance`."""
    key = api_key.strip()
    if not key:
        return {"status": "no_key", "available": False}
    req = urllib.request.Request(
        f"{API_ORIGIN}/user/balance",
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
    )
    try:
        with _opener(proxy_url).open(req, timeout=10) as resp:
            obj = json.loads(resp.read().decode("utf-8", "ignore"))
        infos = obj.get("balance_infos") or []
        if not infos:
            return {"status": "unavailable", "available": False}
        chosen = next((i for i in infos if i.get("currency") == "CNY"), infos[0])
        currency = str(chosen.get("currency") or "CNY")
        return {
            "status": "ok",
            "source": "api_key",
            "currency": currency,
            "symbol": "$" if currency == "USD" else "¥",
            "total": float(chosen.get("total_balance") or 0),
            "topped_up": float(chosen.get("topped_up_balance") or 0),
            "granted": float(chosen.get("granted_balance") or 0),
            "available": bool(obj.get("is_available", True)),
        }
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return {"status": "invalid_key", "available": False}
        return {"status": "unavailable", "available": False, "error": f"HTTP {exc.code}"}
    except Exception as exc:  # noqa: BLE001
        return {"status": "unavailable", "available": False, "error": str(exc)[:120]}


def fetch_deepseek_models(
    *, api_key: str = "", account_token: str = "", proxy_url: str = ""
) -> list[dict[str, Any]]:
    """Fetch live model list from `GET https://api.deepseek.com/models` with clean fallback."""
    headers = {"Accept": "application/json", **_client_headers()}
    if account_token.strip():
        headers[ACCOUNT_TOKEN_HEADER] = account_token.strip()
    elif api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    else:
        return list(DEFAULT_DEEPSEEK_MODELS)

    req = urllib.request.Request(f"{API_ORIGIN}/models", headers=headers)
    try:
        with _opener(proxy_url).open(req, timeout=10) as resp:
            obj = json.loads(resp.read().decode("utf-8", "ignore"))
        raw_list = obj.get("data") or []
        if not isinstance(raw_list, list) or not raw_list:
            return list(DEFAULT_DEEPSEEK_MODELS)
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or "").strip()
            if not mid or mid in seen:
                continue
            seen.add(mid)
            mods = item.get("input_modalities") or []
            low = mid.lower()
            vis = "image" in mods or "flash" in low or "vl" in low
            think = "reasoner" in low or "flash" in low or "r1" in low or "v4" in low
            ctx_w = int(item.get("context_window") or (1_048_576 if "flash" in low else 131_072))
            raw_n = str(item.get("name") or mid)
            out.append(
                {
                    "id": mid,
                    "name": short_model_name(raw_n),
                    "raw_name": raw_n,
                    "context_window": ctx_w,
                    "supports_vision": vis,
                    "supports_thinking": think,
                    "badge": (
                        "视觉 · 思考"
                        if (vis and think)
                        else ("视觉" if vis else ("深度思考" if think else "通用"))
                    ),
                }
            )
        return out or list(DEFAULT_DEEPSEEK_MODELS)
    except Exception:  # noqa: BLE001
        return list(DEFAULT_DEEPSEEK_MODELS)


class DeepSeekAccountManager:
    """Manages official DeepSeek Browser OAuth login, profile, balance & model cache."""

    def __init__(self, path: Path = ACCOUNT_FILE) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._data: dict[str, Any] = self._load()
        self._pending: dict[str, Any] | None = None
        saved_prof = self._data.get("cached_profile")
        saved_bal = self._data.get("cached_balance")
        self._profile_cache: dict[str, Any] | None = (
            saved_prof if isinstance(saved_prof, dict) else None
        )
        self._balance_cache: dict[str, Any] | None = (
            saved_bal if isinstance(saved_bal, dict) else None
        )
        self._models_cache: list[dict[str, Any]] | None = None
        self._cache_ts: float = 0.0
        self._refreshing: bool = False

    def _load(self) -> dict[str, Any]:
        if self.path.exists():
            try:
                obj = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(obj, dict):
                    return obj
            except (OSError, ValueError):
                pass
        return {"device_id": str(uuid.uuid4()), "token": "", "issuer": PLATFORM_ORIGIN}

    def _save(self) -> None:
        self.path.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")

    def get_token(self) -> str:
        with self._lock:
            return str(self._data.get("token") or "").strip()

    def is_signed_in(self) -> bool:
        return bool(self.get_token())

    def inference_headers(self) -> dict[str, str]:
        tok = self.get_token()
        if not tok:
            return {}
        return {**_client_headers(), ACCOUNT_TOKEN_HEADER: tok}

    def start_sign_in(
        self, callback_origin: str, *, open_browser: bool = True, proxy_url: str = ""
    ) -> dict[str, Any]:
        """Initiate official DeepSeek OAuth PKCE browser login."""
        verifier = _b64url(secrets.token_bytes(32))
        state = _b64url(secrets.token_bytes(32))
        challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
        origin = callback_origin.rstrip("/")
        redirect_uri = f"{origin}/oauth/callback"

        payload = {
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
            "redirect_uri": redirect_uri,
            "locale": "zh_CN",
            "login_source": "web",
        }
        req = urllib.request.Request(
            f"{PLATFORM_ORIGIN}/auth-api/v0/dsh/auth_init",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", **_client_headers()},
            method="POST",
        )
        try:
            with _opener(proxy_url).open(req, timeout=15) as resp:
                biz = _platform_envelope(resp.read())
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"发起 DeepSeek 登录失败：{exc}"}

        auth_url = str(biz.get("authorize_url") or "")
        auth_id = str(biz.get("authorize_id") or "")
        expires_in = int(biz.get("expires_in") or 300)
        if not auth_url.startswith(PLATFORM_ORIGIN):
            return {"ok": False, "error": "平台返回了非预期的授权地址。"}

        with self._lock:
            self._pending = {
                "verifier": verifier,
                "state": state,
                "redirect_uri": redirect_uri,
                "authorize_id": auth_id,
                "authorize_url": auth_url,
                "expires_at": time.time() + min(expires_in, 600),
                "phase": "waiting_browser",
            }
        if open_browser:
            try:
                webbrowser.open(auth_url)
            except Exception:  # noqa: BLE001
                pass
        return {"ok": True, "authorize_url": auth_url, "expires_in": expires_in}

    def handle_oauth_callback(self, code: str, state: str, proxy_url: str = "") -> tuple[int, str]:
        """Complete PKCE code exchange when browser returns to `/oauth/callback`."""
        with self._lock:
            pend = dict(self._pending or {})
        if not pend or time.time() > float(pend.get("expires_at") or 0):
            return 400, "登录请求已过期，请返回 ELARA Omni 重新发起登录。"
        if not code or not hmac.compare_digest(str(state or ""), str(pend.get("state") or "")):
            return 400, "状态校验失败（state mismatch），请重新登录。"

        device_id = str(self._data.get("device_id") or uuid.uuid4())
        payload = {
            "code": code,
            "code_verifier": pend["verifier"],
            "redirect_uri": pend["redirect_uri"],
            "device_id": device_id,
            "device_model": f"{platform.system().lower()}-{platform.machine().lower()}",
            "os_version": f"{platform.system()} {platform.release()}",
        }
        req = urllib.request.Request(
            f"{PLATFORM_ORIGIN}/auth-api/v0/dsh/auth_exchange",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", **_client_headers()},
            method="POST",
        )
        try:
            with _opener(proxy_url).open(req, timeout=15) as resp:
                biz = _platform_envelope(resp.read())
            token = str(biz.get("token") or "").strip()
            if not token:
                raise RuntimeError("未返回有效令牌")
            user = biz.get("user") if isinstance(biz.get("user"), dict) else None
            with self._lock:
                self._data["device_id"] = device_id
                self._data["token"] = token
                self._data["issuer"] = PLATFORM_ORIGIN
                if user:
                    self._profile_cache = self._parse_profile(user)
                self._pending = None
                self._cache_ts = 0.0
                self._save()
            self.sync_to_dsh_credentials()
            comp = str(biz.get("authorized_url") or "")
            if comp.startswith(PLATFORM_ORIGIN):
                sep = "&" if "?" in comp else "?"
                return 302, f"{comp}{sep}login_source=web"
            return 200, "DeepSeek 账号登录成功！请关闭此页面返回 ELARA Omni。"
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                self._pending = None
            return 200, f"DeepSeek 登录交换失败：{exc}"

    def sync_to_dsh_credentials(self, *, api_keys: dict[str, str] | None = None) -> bool:
        """Write OAuth grant & shared API keys into official `~/.dsh/.credentials.yaml`."""
        dsh_home = Path.home() / ".dsh"
        cred_file = dsh_home / ".credentials.yaml"
        tok = self.get_token()
        dev_id = str(self._data.get("device_id") or uuid.uuid4())
        refs = {k: v for k, v in (api_keys or {}).items() if v and v.strip()}
        if not tok and not refs:
            return False
        try:
            dsh_home.mkdir(parents=True, exist_ok=True)
            lines = ["version: 1"]
            if refs:
                lines.append("refs:")
                for k, v in refs.items():
                    safe_v = v.replace("\\", "\\\\").replace('"', '\\"')
                    lines.append(f'  {k}: "{safe_v}"')
            if tok:
                safe_t = tok.replace("\\", "\\\\").replace('"', '\\"')
                lines.extend(
                    [
                        "records:",
                        "  deepseek-account-platform/default:",
                        "    kind: grant",
                        "    payload:",
                        "      version: 1",
                        f'      token: "{safe_t}"',
                        f'      issuer: "{PLATFORM_ORIGIN}"',
                        "  deepseek-account-platform/device:",
                        "    kind: grant",
                        "    payload:",
                        f'      id: "{dev_id}"',
                    ]
                )
            tmp = cred_file.with_suffix(".yaml.tmp")
            tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
            tmp.replace(cred_file)
            return True
        except OSError:
            return False

    def dsh_account_patch_path(self, model: str = "deepseek-flash") -> Path:
        """Return a small DSH Cordis patch file enabling account auth & route."""
        patch_file = DATA_DIR / "dsh_account_patch.yml"
        patch_file.parent.mkdir(parents=True, exist_ok=True)
        m = model.strip() or "deepseek-flash"
        patch_file.write_text(
            "- id: credentials\n"
            "  disabled: false\n"
            "- id: authorization\n"
            "  disabled: false\n"
            "- id: deepseek-account\n"
            "  disabled: false\n"
            "- id: agent-default-model\n"
            "  config:\n"
            "    provider: deepseek-account\n"
            f"    model: {m}\n",
            encoding="utf-8",
        )
        return patch_file

    def sign_out(self, proxy_url: str = "") -> None:
        tok = self.get_token()
        with self._lock:
            self._data["token"] = ""
            self._data.pop("cached_profile", None)
            self._data.pop("cached_balance", None)
            self._pending = None
            self._profile_cache = None
            self._balance_cache = None
            self._models_cache = None
            self._cache_ts = 0.0
            self._save()
        if tok:
            try:
                req = urllib.request.Request(
                    f"{PLATFORM_ORIGIN}/auth-api/v0/users/logout",
                    headers={**_client_headers(), ACCOUNT_TOKEN_HEADER: tok},
                    method="POST",
                )
                _opener(proxy_url).open(req, timeout=6).read()
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    def _parse_profile(raw: dict[str, Any]) -> dict[str, Any]:
        idp = raw.get("id_profile") or {}
        name = (idp.get("name") or "").strip() if isinstance(idp, dict) else ""
        avatar = (idp.get("picture") or "").strip() if isinstance(idp, dict) else ""
        contact = str(raw.get("mobile") or raw.get("mobile_number") or raw.get("email") or "")
        return {
            "id": str(raw.get("id") or ""),
            "name": name or contact or "DeepSeek 用户",
            "contact": contact,
            "avatar_url": avatar,
        }

    def _fetch_account_profile(self, token: str, proxy_url: str = "") -> dict[str, Any] | None:
        req = urllib.request.Request(
            f"{PLATFORM_ORIGIN}/auth-api/v0/users/current",
            headers={**_client_headers(), ACCOUNT_TOKEN_HEADER: token},
        )
        try:
            with _opener(proxy_url).open(req, timeout=10) as resp:
                biz = _platform_envelope(resp.read())
            return self._parse_profile(biz)
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                self.sign_out()
            return None
        except Exception:  # noqa: BLE001
            return None

    def _fetch_account_balance(self, token: str, proxy_url: str = "") -> dict[str, Any] | None:
        req = urllib.request.Request(
            f"{PLATFORM_ORIGIN}/api/v0/users/get_user_summary",
            headers={**_client_headers(), ACCOUNT_TOKEN_HEADER: token},
        )
        try:
            with _opener(proxy_url).open(req, timeout=10) as resp:
                biz = _platform_envelope(resp.read())
            normal = biz.get("normal_wallets") or []
            bonus = biz.get("bonus_wallets") or []
            all_w = [*normal, *bonus]
            if not all_w:
                return None
            cur = "CNY" if any(w.get("currency") == "CNY" for w in all_w) else str(
                all_w[0].get("currency") or "CNY"
            )
            recharge = sum(
                float(w.get("balance") or 0) for w in normal if w.get("currency") == cur
            )
            granted = sum(
                float(w.get("balance") or 0) for w in bonus if w.get("currency") == cur
            )
            return {
                "status": "ok",
                "source": "deepseek_account",
                "currency": cur,
                "symbol": "$" if cur == "USD" else "¥",
                "total": round(recharge + granted, 2),
                "topped_up": round(recharge, 2),
                "granted": round(granted, 2),
                "available": (recharge + granted) > 0,
            }
        except Exception:  # noqa: BLE001
            return None

    def _refresh_sync(self, tok: str, api_key: str, proxy_url: str) -> None:
        prof: dict[str, Any] | None = None
        bal: dict[str, Any] | None = None
        models: list[dict[str, Any]] = list(DEFAULT_DEEPSEEK_MODELS)
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                f_prof = (
                    pool.submit(self._fetch_account_profile, tok, proxy_url) if tok else None
                )
                f_bal = (
                    pool.submit(self._fetch_account_balance, tok, proxy_url)
                    if tok
                    else (
                        pool.submit(fetch_api_key_balance, api_key, proxy_url)
                        if api_key.strip()
                        else None
                    )
                )
                f_models = pool.submit(
                    fetch_deepseek_models,
                    api_key=api_key,
                    account_token=tok,
                    proxy_url=proxy_url,
                )
                prof = f_prof.result() if f_prof else None
                bal = f_bal.result() if f_bal else None
                if bal is None and tok and api_key.strip():
                    bal = fetch_api_key_balance(api_key, proxy_url)
                models = f_models.result()
        finally:
            now = time.time()
            with self._lock:
                dirty = False
                if prof is not None:
                    self._profile_cache = prof
                    if self._data.get("cached_profile") != prof:
                        self._data["cached_profile"] = prof
                        dirty = True
                if bal is not None:
                    self._balance_cache = bal
                    if self._data.get("cached_balance") != bal:
                        self._data["cached_balance"] = bal
                        dirty = True
                elif not tok and not api_key.strip():
                    self._balance_cache = {"status": "no_key", "available": False}
                self._models_cache = models
                self._cache_ts = now
                self._refreshing = False
                if dirty:
                    try:
                        self._save()
                    except OSError:
                        pass

    def snapshot(
        self,
        *,
        api_key: str = "",
        force: bool = False,
        proxy_url: str = "",
        non_blocking: bool = False,
    ) -> dict[str, Any]:
        """Return safe account + balance + live model catalog snapshot (cached 45s)."""
        now = time.time()
        tok = self.get_token()
        need_refresh = force or (now - self._cache_ts > 45.0) or self._models_cache is None

        if need_refresh:
            if non_blocking and not force:
                start_bg = False
                with self._lock:
                    if not self._refreshing:
                        self._refreshing = True
                        start_bg = True
                if start_bg:
                    threading.Thread(
                        target=self._refresh_sync,
                        args=(tok, api_key, proxy_url),
                        name="elara-account-refresh",
                        daemon=True,
                    ).start()
            else:
                self._refresh_sync(tok, api_key, proxy_url)

        with self._lock:
            pend = self._pending
            pending_view = (
                {"phase": pend["phase"], "authorize_url": pend["authorize_url"]}
                if pend and time.time() < float(pend.get("expires_at") or 0)
                else None
            )
            return {
                "signed_in": bool(tok),
                "auth_mode": "oauth" if tok else ("api_key" if api_key.strip() else "none"),
                "profile": self._profile_cache,
                "balance": self._balance_cache or {"status": "unknown", "available": False},
                "models": list(self._models_cache or DEFAULT_DEEPSEEK_MODELS),
                "pending": pending_view,
                "refreshing": self._refreshing,
                "links": {"top_up_url": TOP_UP_URL, "usage_url": USAGE_URL},
            }
