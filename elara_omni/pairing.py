"""LAN mobile pairing (6-digit PIN, 1-click PC approval) & Developer Hub handoff tickets."""

from __future__ import annotations

import re
import secrets
import threading
import time
from typing import Any

_HANDOFF_LOCK = threading.Lock()
_HANDOFF_STORE: dict[str, dict[str, Any]] = {}
_HANDOFF_TTL_SECONDS = 600.0
_HANDOFF_MAX_ITEMS = 32
_HANDOFF_ID_RE = re.compile(r"^[0-9a-f]{24}$")


def _prune_handoffs_locked(now: float) -> None:
    expired = [
        k
        for k, v in _HANDOFF_STORE.items()
        if now - float(v.get("created_ts", 0)) > _HANDOFF_TTL_SECONDS
    ]
    for k in expired:
        _HANDOFF_STORE.pop(k, None)
    while len(_HANDOFF_STORE) > _HANDOFF_MAX_ITEMS:
        oldest = min(_HANDOFF_STORE, key=lambda k: float(_HANDOFF_STORE[k].get("created_ts", 0)))
        _HANDOFF_STORE.pop(oldest, None)


def create_devhub_handoff(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Create a short-lived capability-token handoff record for Developer Hub APR review."""
    kind = str(payload.get("kind") or "knowledge_topic").strip()
    if kind not in ("memory", "knowledge_topic"):
        kind = "knowledge_topic"
    title = str(payload.get("title") or "").strip()[:160]
    key = str(payload.get("key") or "").strip()[:80]
    content = str(payload.get("content") or "").strip()[:24000]
    source_ref = str(payload.get("source_ref") or "elara-omni").strip()[:120]
    diff_summary = str(payload.get("diff_summary") or "").strip()[:1200]
    if not content:
        raise ValueError("交接正文不能为空。")
    if not title:
        title = key or content.splitlines()[0][:80]
    hid = secrets.token_hex(12)
    now = time.time()
    item = {
        "handoff_id": hid,
        "kind": kind,
        "title": title,
        "key": key,
        "content": content,
        "source_ref": source_ref,
        "diff_summary": diff_summary,
        "created_ts": now,
    }
    with _HANDOFF_LOCK:
        _prune_handoffs_locked(now)
        _HANDOFF_STORE[hid] = item
    return hid, item


def get_devhub_handoff(handoff_id: str) -> dict[str, Any] | None:
    if not _HANDOFF_ID_RE.fullmatch(handoff_id):
        return None
    now = time.time()
    with _HANDOFF_LOCK:
        _prune_handoffs_locked(now)
        item = _HANDOFF_STORE.get(handoff_id)
        if item is None:
            return None
        return {k: v for k, v in item.items() if k != "created_ts"}


_PAIR_LOCK = threading.Lock()
_PAIR_PIN_CODE: str = ""
_PAIR_PIN_EXPIRES: float = 0.0
_PAIR_REQUESTS: dict[str, dict[str, Any]] = {}
_PAIR_FAILS: dict[str, list[float]] = {}
_PAIR_PIN_TTL_S = 600.0
_PAIR_REQ_TTL_S = 120.0


def get_short_pin(*, rotate: bool = False) -> tuple[str, int]:
    """Return a rotating 6-digit numeric pairing PIN and remaining seconds."""
    global _PAIR_PIN_CODE, _PAIR_PIN_EXPIRES
    now = time.time()
    with _PAIR_LOCK:
        if rotate or not _PAIR_PIN_CODE or now >= _PAIR_PIN_EXPIRES:
            _PAIR_PIN_CODE = f"{secrets.randbelow(1_000_000):06d}"
            _PAIR_PIN_EXPIRES = now + _PAIR_PIN_TTL_S
        return _PAIR_PIN_CODE, max(1, int(_PAIR_PIN_EXPIRES - now))


def exchange_pairing_code(
    raw_code: str, full_token: str, client_ip: str
) -> tuple[int, dict[str, Any]]:
    """Exchange either the 6-digit rotating PIN or full pairing token with rate limiting."""
    now = time.time()
    code = "".join(ch for ch in raw_code.strip() if ch not in (" ", "-"))
    if not code:
        return 400, {"ok": False, "error": "请输入 6 位数字配对码"}
    with _PAIR_LOCK:
        fails = [t for t in _PAIR_FAILS.get(client_ip, []) if now - t < 60.0]
        _PAIR_FAILS[client_ip] = fails
        if len(fails) >= 5:
            return 429, {"ok": False, "error": "输错次数过多，请 60 秒后重试或点上方一键请求放行"}
    pin, _ = get_short_pin()
    matched = secrets.compare_digest(code, pin) or (
        bool(full_token) and secrets.compare_digest(raw_code.strip(), full_token)
    )
    if matched:
        with _PAIR_LOCK:
            _PAIR_FAILS.pop(client_ip, None)
        return 200, {"ok": True, "token": full_token}
    with _PAIR_LOCK:
        _PAIR_FAILS.setdefault(client_ip, []).append(now)
    return 401, {"ok": False, "error": "配对码不正确或已过期，请核对电脑端 6 位数字码"}


def create_pair_request(client_ip: str, device: str) -> dict[str, Any]:
    """Create a short-lived LAN pairing request awaiting 1-click approval on PC."""
    now = time.time()
    rid = secrets.token_hex(12)
    label = (device or "手机端").strip()[:48]
    with _PAIR_LOCK:
        for k in [k for k, v in _PAIR_REQUESTS.items() if now > float(v["expires_at"])]:
            _PAIR_REQUESTS.pop(k, None)
        if len(_PAIR_REQUESTS) >= 12:
            oldest = min(_PAIR_REQUESTS, key=lambda k: float(_PAIR_REQUESTS[k]["created_at"]))
            _PAIR_REQUESTS.pop(oldest, None)
        _PAIR_REQUESTS[rid] = {
            "rid": rid,
            "client_ip": client_ip,
            "device": label,
            "status": "pending",
            "token": "",
            "created_at": now,
            "expires_at": now + _PAIR_REQ_TTL_S,
        }
    return {"ok": True, "rid": rid, "expires_in": int(_PAIR_REQ_TTL_S)}


def poll_pair_request(rid: str) -> dict[str, Any]:
    """Poll status of a pairing request; redeems token at most once upon PC approval."""
    now = time.time()
    with _PAIR_LOCK:
        item = _PAIR_REQUESTS.get(rid)
        if not item or now > float(item["expires_at"]):
            _PAIR_REQUESTS.pop(rid, None)
            return {"status": "expired"}
        st = str(item["status"])
        if st == "approved":
            tok = str(item["token"])
            _PAIR_REQUESTS.pop(rid, None)
            return {"status": "approved", "token": tok}
        if st == "denied":
            _PAIR_REQUESTS.pop(rid, None)
            return {"status": "denied"}
        return {"status": "pending"}


def list_pending_pair_requests() -> list[dict[str, Any]]:
    now = time.time()
    with _PAIR_LOCK:
        out: list[dict[str, Any]] = []
        for k in list(_PAIR_REQUESTS):
            v = _PAIR_REQUESTS[k]
            if now > float(v["expires_at"]):
                _PAIR_REQUESTS.pop(k, None)
                continue
            if v["status"] == "pending":
                out.append(
                    {
                        "rid": v["rid"],
                        "client_ip": v["client_ip"],
                        "device": v["device"],
                        "expires_in": max(1, int(float(v["expires_at"]) - now)),
                    }
                )
        return out


def decide_pair_request(rid: str, decision: str, full_token: str) -> bool:
    with _PAIR_LOCK:
        item = _PAIR_REQUESTS.get(rid)
        if not item or item["status"] != "pending":
            return False
        if decision == "approve":
            item["status"] = "approved"
            item["token"] = full_token
        else:
            item["status"] = "denied"
        return True
