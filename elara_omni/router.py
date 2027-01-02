"""Zero-dependency declarative HTTP micro-router for ELARA Omni.

Replaces hand-written `if/elif path ==` chains in `server.py` with:
- Parameterized route templates (e.g. `/api/bots/{bot_id}`)
- Startup duplicate-route collision detection (prevents route shadowing bugs!)
- Declarative per-route auth policy (`auth_required=True` by default)
- Introspectable route table for `/api/modules` and architecture tests
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

_PARAM_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)(?::(path))?\}")


@dataclass
class RequestContext:
    """Typed request/response wrapper handed to modular route handlers."""

    handler: Any
    engine: Any
    port: int
    method: str
    path: str
    query: dict[str, list[str]]
    params: dict[str, str]

    @property
    def client_ip(self) -> str:
        return str(self.handler.client_address[0] or "")

    def query_one(self, key: str, default: str = "") -> str:
        return (self.query.get(key) or [default])[0]

    def read_json(self, max_bytes: int = 12_000_000) -> dict[str, Any]:
        result: dict[str, Any] = self.handler._read_json(max_bytes=max_bytes)
        return result

    def send_json(self, data: Any, status: int = 200) -> None:
        self.handler._send_json(data, status=status)

    def send_bytes(
        self,
        body: bytes,
        ctype: str,
        status: int = 200,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.handler._send_bytes(body, ctype, status=status, extra_headers=extra_headers)


RouteHandler = Callable[[RequestContext], None]


@dataclass(frozen=True)
class CompiledRoute:
    method: str
    pattern: str
    canonical: str
    regex: re.Pattern[str]
    handler: RouteHandler
    auth_required: bool = True
    owner: str = "core"


def _compile_pattern(pattern: str) -> tuple[str, re.Pattern[str]]:
    if not pattern.startswith("/"):
        raise ValueError(f"Route pattern must start with '/': {pattern!r}")
    canonical = _PARAM_RE.sub(lambda m: "{:path}" if m.group(2) else "{}", pattern)
    parts: list[str] = ["^"]
    pos = 0
    for match in _PARAM_RE.finditer(pattern):
        parts.append(re.escape(pattern[pos : match.start()]))
        name = match.group(1)
        kind = match.group(2)
        parts.append(f"(?P<{name}>.+)" if kind == "path" else f"(?P<{name}>[^/]+)")
        pos = match.end()
    parts.append(re.escape(pattern[pos:]))
    parts.append("$")
    return canonical, re.compile("".join(parts))


class OmniRouter:
    """Declarative route registry with strict duplicate-route collision checks."""

    def __init__(self) -> None:
        self._routes: dict[str, list[CompiledRoute]] = {
            "GET": [],
            "POST": [],
            "PUT": [],
            "DELETE": [],
        }
        self._seen: set[tuple[str, str]] = set()
        self._owner_active_checker: Callable[[str], bool] | None = None

    def set_owner_active_checker(self, checker: Callable[[str], bool] | None) -> None:
        """Register an optional runtime guard returning False when an optional module is off."""
        self._owner_active_checker = checker

    def add(
        self,
        method: str,
        pattern: str,
        handler: RouteHandler,
        *,
        auth_required: bool = True,
        owner: str = "core",
    ) -> None:
        m = method.upper()
        if m not in self._routes:
            raise ValueError(f"Unsupported HTTP method: {method!r}")
        canonical, regex = _compile_pattern(pattern)
        key = (m, canonical)
        if key in self._seen:
            raise ValueError(f"Duplicate route conflict: {m} {pattern} (owner={owner})")
        self._seen.add(key)
        self._routes[m].append(
            CompiledRoute(
                method=m,
                pattern=pattern,
                canonical=canonical,
                regex=regex,
                handler=handler,
                auth_required=auth_required,
                owner=owner,
            )
        )

    def get(
        self, pattern: str, *, auth_required: bool = True, owner: str = "core"
    ) -> Callable[[RouteHandler], RouteHandler]:
        def _dec(fn: RouteHandler) -> RouteHandler:
            self.add("GET", pattern, fn, auth_required=auth_required, owner=owner)
            return fn

        return _dec

    def post(
        self, pattern: str, *, auth_required: bool = True, owner: str = "core"
    ) -> Callable[[RouteHandler], RouteHandler]:
        def _dec(fn: RouteHandler) -> RouteHandler:
            self.add("POST", pattern, fn, auth_required=auth_required, owner=owner)
            return fn

        return _dec

    def delete(
        self, pattern: str, *, auth_required: bool = True, owner: str = "core"
    ) -> Callable[[RouteHandler], RouteHandler]:
        def _dec(fn: RouteHandler) -> RouteHandler:
            self.add("DELETE", pattern, fn, auth_required=auth_required, owner=owner)
            return fn

        return _dec

    def match(self, method: str, path: str) -> tuple[CompiledRoute, dict[str, str]] | None:
        for route in self._routes.get(method.upper(), ()):
            m = route.regex.match(path)
            if m is not None:
                return route, m.groupdict()
        return None

    def dispatch(
        self,
        method: str,
        path: str,
        parsed: Any,
        qs: dict[str, list[str]],
        handler: Any,
        engine: Any,
        port: int,
    ) -> bool:
        """Match & execute a registered route. Returns True if handled."""
        hit = self.match(method, path)
        if hit is None:
            return False
        route, params = hit
        if route.auth_required and not handler._check_auth(parsed):
            handler._send_json({"error": "需要主机配对码（X-Elara-Token）"}, status=401)
            return True
        if self._owner_active_checker is not None and not self._owner_active_checker(route.owner):
            handler._send_json(
                {
                    "ok": False,
                    "disabled": True,
                    "module": route.owner,
                    "error": f"模块「{route.owner}」已在功能模块中心停用，请先重新开启。",
                },
                status=503,
            )
            return True
        ctx = RequestContext(
            handler=handler,
            engine=engine,
            port=port,
            method=method.upper(),
            path=path,
            query=qs,
            params=params,
        )
        route.handler(ctx)
        return True

    def routes_summary(self, owner: str | None = None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for routes in self._routes.values():
            for r in routes:
                if owner is not None and r.owner != owner:
                    continue
                out.append(
                    {
                        "method": r.method,
                        "pattern": r.pattern,
                        "auth_required": r.auth_required,
                        "owner": r.owner,
                    }
                )
        return out
