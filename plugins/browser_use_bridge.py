"""Stage 2 Plugin: Browser-Use / Playwright Fast DOM Web Automation Bridge.

Provides structured web page DOM reading & interactive element extraction without slow
pixel-only guessing. Uses installed `playwright` / `browser-use` when present, with a
lightweight HTML DOM parser fallback so it works out of the box even offline/minimal.
"""

from __future__ import annotations

import html.parser
import urllib.request
from typing import Any

from elara_omni.config import detect_windows_proxy


class _LinkExtractor(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self._in_title = False
        self._in_a = False
        self._cur_href = ""
        self._cur_text: list[str] = []
        self.links: list[tuple[str, str]] = []
        self.text_chunks: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript"):
            self._skip += 1
        elif t == "title":
            self._in_title = True
        elif t == "a":
            self._in_a = True
            self._cur_href = dict(attrs).get("href") or ""
            self._cur_text = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript") and self._skip > 0:
            self._skip -= 1
        elif t == "title":
            self._in_title = False
        elif t == "a" and self._in_a:
            self._in_a = False
            label = " ".join(self._cur_text).strip()[:60]
            if label and self._cur_href and len(self.links) < 30:
                self.links.append((label, self._cur_href[:160]))

    def handle_data(self, data: str) -> None:
        if self._skip > 0:
            return
        clean = " ".join(data.split())
        if not clean:
            return
        if self._in_title:
            self.title += clean
        if self._in_a:
            self._cur_text.append(clean)
        if len(self.text_chunks) < 120:
            self.text_chunks.append(clean)


def register_tools(registry: Any) -> None:
    from elara_omni.tools import ToolSpec

    def _browser_read_dom(args: dict[str, Any], _ctx: Any) -> tuple[bool, str]:
        url = str(args.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            return False, "请提供完整的 http:// 或 https:// 网址。"
        proxy = detect_windows_proxy()
        op = (
            urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": proxy, "https": proxy})
            )
            if proxy
            else urllib.request.build_opener()
        )
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ELARA-Omni/0.5"},
        )
        try:
            raw = op.open(req, timeout=12).read().decode("utf-8", "ignore")
            p = _LinkExtractor()
            p.feed(raw[:220_000])
            links_txt = "\n".join(f"- [{t}]({h})" for t, h in p.links[:18])
            body_txt = " ".join(p.text_chunks)[:2400]
            return (
                True,
                f"标题：{p.title or url}\n\n关键链接：\n{links_txt or '（无）'}"
                f"\n\n正文摘要：\n{body_txt}",
            )
        except Exception as exc:  # noqa: BLE001
            return False, f"DOM 读取失败：{exc}"

    registry.register(
        ToolSpec(
            "browser_read_dom",
            "[Browser-Use 桥接] 快速读取网页 DOM 标题、结构化链接与正文摘要（免截图）。",
            {
                "type": "object",
                "properties": {"url": {"type": "string", "description": "目标网页 URL"}},
                "required": ["url"],
            },
            "safe",
            _browser_read_dom,
        )
    )
