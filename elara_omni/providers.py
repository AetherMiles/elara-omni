"""Unified Multi-Protocol Streaming & Vision Provider Client for ELARA Omni."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from elara_omni.config import ModelChannel, detect_windows_proxy


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class ProviderResponse:
    text: str = ""
    reasoning_text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = "stop"
    elapsed_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cache_hit_tokens: int = 0
    error: str = ""


def is_local_url(url: str) -> bool:
    low = url.lower()
    return any(h in low for h in ("127.0.0.1", "localhost", "[::1]"))


def build_opener(url: str, proxy_url: str = "") -> urllib.request.OpenerDirector:
    if is_local_url(url):
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    chosen = proxy_url.strip() or detect_windows_proxy()
    if chosen:
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": chosen, "https": chosen})
        )
    return urllib.request.build_opener()


def _safe_json(raw: str) -> dict[str, Any]:
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict):
            return obj
    except ValueError:
        pass
    return {}


def _openai_messages(
    system_prompt: str, messages: list[dict[str, Any]], *, allow_vision: bool
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for msg in messages:
        role = msg.get("role")
        imgs = [str(x) for x in (msg.get("images") or []) if x] if allow_vision else []
        if role == "user":
            txt = str(msg.get("content") or "")
            if imgs:
                parts: list[dict[str, Any]] = [{"type": "text", "text": txt}]
                for b64 in imgs[:4]:
                    parts.append(
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"},
                        }
                    )
                out.append({"role": "user", "content": parts})
            else:
                out.append({"role": "user", "content": txt})
        elif role == "assistant":
            entry: dict[str, Any] = {"role": "assistant", "content": str(msg.get("content") or "")}
            tcs = msg.get("tool_calls") or []
            if tcs:
                entry["tool_calls"] = [
                    {
                        "id": str(tc["id"]),
                        "type": "function",
                        "function": {
                            "name": str(tc["name"]),
                            "arguments": json.dumps(tc.get("arguments") or {}, ensure_ascii=False),
                        },
                    }
                    for tc in tcs
                ]
            out.append(entry)
        elif role == "tool":
            out.append(
                {
                    "role": "tool",
                    "tool_call_id": str(msg.get("tool_call_id") or ""),
                    "content": str(msg.get("content") or ""),
                }
            )
            if imgs:
                img_parts: list[dict[str, Any]] = [
                    {"type": "text", "text": "上一步工具返回的高清视觉截图（含红框编号与网格）："}
                ]
                for b64 in imgs[:2]:
                    img_parts.append(
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"},
                        }
                    )
                out.append({"role": "user", "content": img_parts})
    return out


def _ollama_messages(
    system_prompt: str, messages: list[dict[str, Any]], *, allow_vision: bool
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for msg in messages:
        role = msg.get("role")
        imgs = [str(x) for x in (msg.get("images") or []) if x] if allow_vision else []
        if role == "user":
            e: dict[str, Any] = {"role": "user", "content": str(msg.get("content") or "")}
            if imgs:
                e["images"] = imgs[:4]
            out.append(e)
        elif role == "assistant":
            ae: dict[str, Any] = {"role": "assistant", "content": str(msg.get("content") or "")}
            tcs = msg.get("tool_calls") or []
            if tcs:
                ae["tool_calls"] = [
                    {"function": {"name": str(tc["name"]), "arguments": tc.get("arguments") or {}}}
                    for tc in tcs
                ]
            out.append(ae)
        elif role == "tool":
            out.append({"role": "tool", "content": str(msg.get("content") or "")})
            if imgs:
                out.append({"role": "user", "content": "工具视觉截图：", "images": imgs[:2]})
    return out


def _anthropic_messages(
    messages: list[dict[str, Any]], *, allow_vision: bool
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for msg in messages:
        role = msg.get("role")
        imgs = [str(x) for x in (msg.get("images") or []) if x] if allow_vision else []
        if role == "user":
            txt = str(msg.get("content") or "")
            if imgs:
                u_blocks: list[dict[str, Any]] = [{"type": "text", "text": txt}]
                for b64 in imgs[:4]:
                    u_blocks.append(
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": "image/jpeg", "data": b64},
                        }
                    )
                out.append({"role": "user", "content": u_blocks})
            else:
                out.append({"role": "user", "content": txt})
        elif role == "assistant":
            blocks: list[dict[str, Any]] = []
            txt = str(msg.get("content") or "")
            if txt:
                blocks.append({"type": "text", "text": txt})
            for tc in msg.get("tool_calls") or []:
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": str(tc["id"]),
                        "name": str(tc["name"]),
                        "input": tc.get("arguments") or {},
                    }
                )
            if blocks:
                out.append({"role": "assistant", "content": blocks})
        elif role == "tool":
            tc_content: Any = str(msg.get("content") or "")
            if imgs:
                tb: list[dict[str, Any]] = [{"type": "text", "text": str(tc_content)}]
                for b64 in imgs[:2]:
                    tb.append(
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": "image/jpeg", "data": b64},
                        }
                    )
                tc_content = tb
            block = {
                "type": "tool_result",
                "tool_use_id": str(msg.get("tool_call_id") or ""),
                "content": tc_content,
            }
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list):
                out[-1]["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
    return out


def _openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["parameters"],
            },
        }
        for t in tools
    ]


def call_channel(
    ch: ModelChannel,
    system_prompt: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    *,
    on_text_delta: Callable[[str], None] | None = None,
    on_reasoning_delta: Callable[[str], None] | None = None,
    extra_headers: dict[str, str] | None = None,
    thinking_effort: str = "high",
) -> ProviderResponse:
    """Unified streaming + tool-calling invocation with 1 automatic retry on transient failure."""
    streamed = False

    def _wrapped_delta(tok: str) -> None:
        nonlocal streamed
        streamed = True
        if on_text_delta:
            on_text_delta(tok)

    res = _call_channel_once(
        ch,
        system_prompt,
        messages,
        tools,
        on_text_delta=_wrapped_delta,
        on_reasoning_delta=on_reasoning_delta,
        extra_headers=extra_headers,
        thinking_effort=thinking_effort,
    )
    if (
        res.error
        and not streamed
        and any(
            k in res.error
            for k in (
                "HTTP 429",
                "HTTP 502",
                "HTTP 503",
                "HTTP 504",
                "RemoteDisconnected",
                "timed out",
            )
        )
    ):
        time.sleep(0.8)
        res = _call_channel_once(
            ch,
            system_prompt,
            messages,
            tools,
            on_text_delta=_wrapped_delta,
            on_reasoning_delta=on_reasoning_delta,
            extra_headers=extra_headers,
            thinking_effort=thinking_effort,
        )
    return res


def _call_channel_once(
    ch: ModelChannel,
    system_prompt: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    *,
    on_text_delta: Callable[[str], None] | None = None,
    on_reasoning_delta: Callable[[str], None] | None = None,
    extra_headers: dict[str, str] | None = None,
    thinking_effort: str = "high",
) -> ProviderResponse:
    """Unified streaming + tool-calling invocation across OpenAI/DeepSeek, Claude, and Ollama."""
    t0 = time.monotonic()
    tool_list = tools or []
    x_hdrs = dict(extra_headers or {})
    use_ds_account = bool(
        x_hdrs.get("x-dsh-auth-token") and "deepseek.com" in (ch.base_url or "").lower()
    )

    if ch.kind == "anthropic" or use_ds_account:
        base = (
            "https://api.deepseek.com/anthropic"
            if use_ds_account
            else ch.base_url.rstrip("/")
        )
        url = base if base.endswith("/v1/messages") else f"{base}/v1/messages"
        payload: dict[str, Any] = {
            "model": ch.model,
            "max_tokens": 4096,
            "system": system_prompt,
            "messages": _anthropic_messages(messages, allow_vision=ch.supports_vision),
            "stream": True,
        }
        if use_ds_account:
            payload["thinking"] = {
                "type": "disabled" if thinking_effort == "off" else "enabled"
            }
        if tool_list:
            payload["tools"] = [
                {
                    "name": t["name"],
                    "description": t["description"],
                    "input_schema": t["parameters"],
                }
                for t in tool_list
            ]
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
            **x_hdrs,
        }
        if ch.api_key and not use_ds_account:
            headers["x-api-key"] = ch.api_key
        req = urllib.request.Request(
            url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers
        )
        full_text = ""
        full_reason = ""
        p_tok = 0
        c_tok = 0
        hit_tok = 0
        tc_acc: dict[int, dict[str, str]] = {}
        try:
            with build_opener(url, ch.proxy_url).open(req, timeout=ch.timeout_s) as resp:
                for raw in resp:
                    ln = raw.decode("utf-8", "ignore").strip()
                    if not ln.startswith("data:"):
                        continue
                    ds = ln[5:].strip()
                    if not ds or ds == "[DONE]":
                        continue
                    try:
                        ev = json.loads(ds)
                    except ValueError:
                        continue
                    et = ev.get("type")
                    if et == "message_start":
                        u = (ev.get("message") or {}).get("usage") or {}
                        non_cached = int(u.get("input_tokens") or 0)
                        cache_read = int(u.get("cache_read_input_tokens") or 0)
                        cache_create = int(u.get("cache_creation_input_tokens") or 0)
                        total_in = non_cached + cache_read + cache_create
                        if total_in > 0:
                            p_tok = total_in
                        if cache_read > 0:
                            hit_tok = min(cache_read, p_tok) if p_tok else cache_read
                    elif et == "message_delta":
                        u = ev.get("usage") or {}
                        c_tok = int(u.get("output_tokens") or c_tok)
                        if "cache_read_input_tokens" in u and not hit_tok:
                            cr = int(u.get("cache_read_input_tokens") or 0)
                            hit_tok = min(cr, p_tok) if p_tok else cr
                    elif et == "content_block_start":
                        cb = ev.get("content_block") or {}
                        if cb.get("type") == "tool_use":
                            tc_acc[int(ev.get("index", 0))] = {
                                "id": str(cb.get("id") or f"tc_{uuid.uuid4().hex[:8]}"),
                                "name": str(cb.get("name") or ""),
                                "args": "",
                            }
                    elif et == "content_block_delta":
                        idx = int(ev.get("index", 0))
                        dl = ev.get("delta") or {}
                        if dl.get("type") == "text_delta":
                            tok = str(dl.get("text") or "")
                            if tok:
                                full_text += tok
                                if on_text_delta:
                                    on_text_delta(tok)
                        elif dl.get("type") == "thinking_delta":
                            rt = str(dl.get("thinking") or "")
                            if rt:
                                full_reason += rt
                                if on_reasoning_delta:
                                    on_reasoning_delta(rt)
                        elif dl.get("type") == "input_json_delta" and idx in tc_acc:
                            tc_acc[idx]["args"] += str(dl.get("partial_json") or "")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "ignore")[:260]
            return ProviderResponse(
                error=f"HTTP {exc.code}: {body or exc.reason}",
                elapsed_ms=int((time.monotonic() - t0) * 1000),
            )
        except Exception as exc:  # noqa: BLE001
            return ProviderResponse(
                error=f"接口调用失败：{exc}", elapsed_ms=int((time.monotonic() - t0) * 1000)
            )
        tcs = [
            ToolCall(id=s["id"], name=s["name"], arguments=_safe_json(s["args"]))
            for _, s in sorted(tc_acc.items())
            if s["name"]
        ]
        return ProviderResponse(
            text=full_text,
            reasoning_text=full_reason,
            tool_calls=tcs,
            elapsed_ms=int((time.monotonic() - t0) * 1000),
            prompt_tokens=p_tok,
            completion_tokens=c_tok or max(1, len(full_text) // 2),
            cache_hit_tokens=hit_tok,
        )

    if ch.kind == "ollama":
        url = f"{ch.base_url.rstrip('/') or 'http://127.0.0.1:11434'}/api/chat"
        payload = {
            "model": ch.model or "qwen2.5:14b",
            "stream": True,
            "think": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.25, "num_predict": 1536},
            "messages": _ollama_messages(system_prompt, messages, allow_vision=ch.supports_vision),
        }
        if tool_list:
            payload["tools"] = _openai_tools(tool_list)
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        full_text = ""
        p_tok_o = 0
        c_tok_o = 0
        tcs_ollama: list[ToolCall] = []
        try:
            with build_opener(url).open(req, timeout=ch.timeout_s) as resp:
                for raw in resp:
                    if not raw:
                        continue
                    ev = json.loads(raw.decode("utf-8", "ignore"))
                    msg = ev.get("message") or {}
                    tok = str(msg.get("content") or "")
                    if tok:
                        full_text += tok
                        if on_text_delta:
                            on_text_delta(tok)
                    for tc in msg.get("tool_calls") or []:
                        fn = tc.get("function") or {}
                        a = fn.get("arguments")
                        args_d = (
                            _safe_json(a)
                            if isinstance(a, str)
                            else (a if isinstance(a, dict) else {})
                        )
                        if fn.get("name"):
                            tcs_ollama.append(
                                ToolCall(
                                    id=f"tc_{uuid.uuid4().hex[:8]}",
                                    name=str(fn["name"]),
                                    arguments=args_d,
                                )
                            )
                    if ev.get("done"):
                        p_tok_o = int(ev.get("prompt_eval_count") or 0)
                        c_tok_o = int(ev.get("eval_count") or 0)
                        break
        except Exception as exc:  # noqa: BLE001
            return ProviderResponse(
                error=f"本地 Ollama 调用失败：{exc}", elapsed_ms=int((time.monotonic() - t0) * 1000)
            )
        return ProviderResponse(
            text=full_text,
            tool_calls=tcs_ollama,
            elapsed_ms=int((time.monotonic() - t0) * 1000),
            prompt_tokens=p_tok_o,
            completion_tokens=c_tok_o or max(1, len(full_text) // 2),
        )

    # OpenAI-compatible (DeepSeek Flash / Chat / GPT-4o / OpenRouter / Custom Relays)
    base = ch.base_url.rstrip("/")
    url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    payload = {
        "model": ch.model,
        "messages": _openai_messages(system_prompt, messages, allow_vision=ch.supports_vision),
        "temperature": 0.25,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if tool_list:
        payload["tools"] = _openai_tools(tool_list)
        payload["tool_choice"] = "auto"
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream", **x_hdrs}
    if ch.api_key:
        headers["Authorization"] = f"Bearer {ch.api_key}"
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers
    )
    full_text = ""
    full_reason = ""
    p_tok = 0
    c_tok = 0
    hit_tok = 0
    tc_acc = {}
    try:
        with build_opener(url, ch.proxy_url).open(req, timeout=ch.timeout_s) as resp:
            ctype = str(resp.headers.get("Content-Type") or "").lower()
            if "application/json" in ctype and "event-stream" not in ctype:
                raw_j = json.loads(resp.read().decode("utf-8", "ignore"))
                usage = raw_j.get("usage") or {}
                p_tok = int(usage.get("prompt_tokens") or 0)
                c_tok = int(usage.get("completion_tokens") or 0)
                det = usage.get("prompt_tokens_details") or {}
                raw_hit = usage.get("prompt_cache_hit_tokens")
                if raw_hit is None and isinstance(det, dict):
                    raw_hit = det.get("cached_tokens")
                hit_tok = min(int(raw_hit or 0), p_tok) if p_tok else 0
                msg = ((raw_j.get("choices") or [{}])[0]).get("message") or {}
                txt = str(msg.get("content") or "")
                if txt and on_text_delta:
                    on_text_delta(txt)
                tcs_j = [
                    ToolCall(
                        id=str(tc.get("id") or f"tc_{uuid.uuid4().hex[:8]}"),
                        name=str((tc.get("function") or {}).get("name") or ""),
                        arguments=_safe_json(
                            str((tc.get("function") or {}).get("arguments") or "{}")
                        ),
                    )
                    for tc in (msg.get("tool_calls") or [])
                ]
                return ProviderResponse(
                    text=txt,
                    tool_calls=tcs_j,
                    elapsed_ms=int((time.monotonic() - t0) * 1000),
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    cache_hit_tokens=hit_tok,
                )
            for raw in resp:
                ln = raw.decode("utf-8", "ignore").strip()
                if not ln.startswith("data:"):
                    continue
                ds = ln[5:].strip()
                if ds == "[DONE]":
                    break
                try:
                    ev = json.loads(ds)
                except ValueError:
                    continue
                if isinstance(ev.get("usage"), dict):
                    u = ev["usage"]
                    p_tok = int(u.get("prompt_tokens") or p_tok)
                    c_tok = int(u.get("completion_tokens") or c_tok)
                    det = u.get("prompt_tokens_details") or {}
                    raw_hit = u.get("prompt_cache_hit_tokens")
                    if raw_hit is None and isinstance(det, dict):
                        raw_hit = det.get("cached_tokens")
                    if raw_hit is not None:
                        hit_tok = min(int(raw_hit or 0), p_tok) if p_tok else int(raw_hit or 0)
                delta = ((ev.get("choices") or [{}])[0]).get("delta") or {}
                r_tok = delta.get("reasoning_content")
                if isinstance(r_tok, str) and r_tok:
                    full_reason += r_tok
                    if on_reasoning_delta:
                        on_reasoning_delta(r_tok)
                d_tok = delta.get("content")
                if isinstance(d_tok, str) and d_tok:
                    full_text += d_tok
                    if on_text_delta:
                        on_text_delta(d_tok)
                for td in delta.get("tool_calls") or []:
                    idx = int(td.get("index", 0))
                    slot = tc_acc.setdefault(idx, {"id": "", "name": "", "args": ""})
                    if td.get("id"):
                        slot["id"] = str(td["id"])
                    fn = td.get("function") or {}
                    if fn.get("name"):
                        slot["name"] += str(fn["name"])
                    if fn.get("arguments"):
                        slot["args"] += str(fn["arguments"])
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "ignore")[:260]
        return ProviderResponse(
            error=f"HTTP {exc.code}: {body or exc.reason}",
            elapsed_ms=int((time.monotonic() - t0) * 1000),
        )
    except Exception as exc:  # noqa: BLE001
        return ProviderResponse(
            error=f"接口调用失败：{exc}", elapsed_ms=int((time.monotonic() - t0) * 1000)
        )

    tcs_out = [
        ToolCall(
            id=s["id"] or f"tc_{uuid.uuid4().hex[:8]}",
            name=s["name"],
            arguments=_safe_json(s["args"]),
        )
        for _, s in sorted(tc_acc.items())
        if s["name"]
    ]
    return ProviderResponse(
        text=full_text,
        reasoning_text=full_reason,
        tool_calls=tcs_out,
        elapsed_ms=int((time.monotonic() - t0) * 1000),
        prompt_tokens=p_tok,
        completion_tokens=c_tok or max(1, len(full_text) // 2),
        cache_hit_tokens=hit_tok,
    )


def normalize_channel_for_auth(
    ch: ModelChannel, *, has_oauth: bool
) -> ModelChannel:
    """Prevent HTTP 404 when API Key route targets OAuth-only `deepseek-flash`."""
    import dataclasses

    base = (ch.base_url or "").lower()
    mdl = (ch.model or "").strip().lower()
    if not has_oauth and "api.deepseek.com" in base and mdl == "deepseek-flash":
        return dataclasses.replace(ch, model="deepseek-chat", supports_vision=False)
    return ch


def fetch_channel_models(
    ch: ModelChannel, *, extra_headers: dict[str, str] | None = None
) -> tuple[bool, list[str], str]:
    """Auto-discover available model IDs from OpenAI-compat, Anthropic, or Ollama endpoints."""
    base = (ch.base_url or "").strip().rstrip("/")
    if not base:
        return False, [], "请先填写 Base URL。"
    opener = build_opener(base, ch.proxy_url)
    try:
        if ch.kind == "ollama":
            req = urllib.request.Request(f"{base}/api/tags", method="GET")
            with opener.open(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8", "ignore"))
            models = [str(m.get("name") or "") for m in (data.get("models") or []) if m.get("name")]
            return True, models[:60], f"已拉取 {len(models)} 个本地 Ollama 模型"

        headers: dict[str, str] = {"Accept": "application/json"}
        if extra_headers:
            headers.update(extra_headers)
        elif ch.kind == "anthropic" and ch.api_key.strip():
            headers["x-api-key"] = ch.api_key.strip()
            headers["anthropic-version"] = "2023-06-01"
        elif ch.api_key.strip():
            headers["Authorization"] = f"Bearer {ch.api_key.strip()}"

        url = f"{base}/models" if base.endswith(("/v1", "/v4")) else f"{base}/v1/models"
        if "api.deepseek.com" in base and not base.endswith("/v1"):
            url = f"{base}/models"
        req = urllib.request.Request(url, headers=headers, method="GET")
        with opener.open(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
        raw_list = (
            data.get("data")
            if isinstance(data, dict)
            else (data if isinstance(data, list) else [])
        )
        models = sorted(
            {
                str(item.get("id") or "")
                for item in (raw_list or [])
                if isinstance(item, dict) and item.get("id")
            }
        )
        return True, models[:80], f"已发现 {len(models)} 个可用模型"
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "ignore")[:180]
        return False, [], f"拉取失败 HTTP {exc.code}: {body or exc.reason}"
    except Exception as exc:  # noqa: BLE001
        return False, [], f"无法拉取模型列表：{exc}"


def test_channel(
    ch: ModelChannel, *, extra_headers: dict[str, str] | None = None
) -> tuple[bool, str]:
    eff_ch = normalize_channel_for_auth(ch, has_oauth=bool(extra_headers))
    if eff_ch.kind != "ollama" and not eff_ch.api_key.strip() and not (extra_headers or {}):
        return False, "请先登录 DeepSeek 账号或填入 API Key 再测试连接。"
    res = call_channel(
        eff_ch,
        "Reply OK only.",
        [{"role": "user", "content": "ping"}],
        [],
        extra_headers=extra_headers,
        thinking_effort="off",
    )
    if res.error:
        return False, res.error
    mapped = (
        f"（已自动映射 {ch.model} → {eff_ch.model}）" if eff_ch.model != ch.model else ""
    )
    return True, f"连接成功 · {res.elapsed_ms} ms{mapped}（{(res.text or 'OK').strip()[:24]}）"
