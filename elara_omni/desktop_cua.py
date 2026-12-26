"""Standalone Windows Computer Control & Visual Set-of-Mark (SoM) CUA Primitives.

Zero forced project assumptions: controls any installed Windows app, browser, window,
clipboard, mouse, keyboard, and captures 64-bit safe screenshots for multimodal models.
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import io
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_SENSITIVE_WINDOW_KEYWORDS = (
    "用户帐户控制",
    "user account control",
    "windows 安全",
    "windows security",
    "1password",
    "bitwarden",
    "keepass",
    "支付宝",
    "微信支付",
    "网上银行",
    "网银",
    "收银台",
    "密码管理",
)

_VK_MAP: dict[str, int] = {
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "tab": 0x09,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "home": 0x24,
    "end": 0x23,
    "f5": 0x74,
}

APP_ALIASES: dict[str, str] = {
    "edge": "msedge",
    "edge浏览器": "msedge",
    "微软浏览器": "msedge",
    "microsoft edge": "msedge",
    "浏览器": "msedge",
    "chrome": "chrome",
    "谷歌浏览器": "chrome",
    "firefox": "firefox",
    "火狐": "firefox",
    "微信": "WeChat",
    "wechat": "WeChat",
    "qq": "QQ",
    "vscode": "code",
    "记事本": "notepad",
    "计算器": "calc",
    "画图": "mspaint",
    "资源管理器": "explorer",
    "任务管理器": "taskmgr",
    "终端": "wt",
    "设置": "ms-settings:",
    "系统设置": "ms-settings:",
    "word": "WINWORD",
    "excel": "EXCEL",
    "ppt": "POWERPNT",
    "wps": "wps",
    "todesk": "ToDesk",
    "剪映": "JianyingPro",
    "夸克网盘": "QuarkCloudDrive",
}


@dataclass
class UiElem:
    index: int
    name: str
    control_type: str
    x: int
    y: int


@dataclass
class ScreenFrame:
    screen_w: int
    screen_h: int
    window_title: str
    elements: list[UiElem] = field(default_factory=list)
    open_windows: list[str] = field(default_factory=list)
    jpeg_b64: str = ""
    elapsed_ms: int = 0


def check_kill_switch(abort_event: threading.Event | None = None) -> str:
    if abort_event is not None and abort_event.is_set():
        return "任务已被手动急停"
    if sys.platform == "win32":
        try:
            u32 = ctypes.windll.user32
            if u32.GetAsyncKeyState(0x1B) & 0x8000:
                return "检测到 Esc 物理急停键"
            pt = wt.POINT()
            if u32.GetCursorPos(ctypes.byref(pt)) and pt.x <= 6 and pt.y <= 6:
                return "鼠标甩到屏幕左上角触发急停"
        except Exception:  # noqa: BLE001
            pass
    return ""


_IGNORED_WINDOW_KEYWORDS = (
    "program manager",
    "taskmask",
    "shiwjta",
    "default ime",
    "msctfime",
    "windows input experience",
    "nvidia geforce overlay",
)


def _clean_window_title(raw: str) -> str:
    """Repair UTF-16LE-packed ASCII mojibake (e.g. ShiwjTaskMask) and filter overlay junk."""
    t = str(raw or "").strip()
    if not t:
        return ""
    # Detect ASCII string mistakenly copied as raw bytes into a UTF-16LE buffer
    if len(t) >= 3:
        raw_bytes = t.encode("utf-16-le", errors="ignore").rstrip(b"\x00")
        if raw_bytes and all(32 <= b <= 126 for b in raw_bytes):
            cjk_count = sum(1 for ch in t if 0x3400 <= ord(ch) <= 0x9FFF)
            decoded = raw_bytes.decode("ascii", errors="ignore").strip()
            if cjk_count >= max(2, len(t) // 2) and re.search(r"[A-Za-z]{4,}", decoded):
                t = decoded
    low = t.lower()
    if any(k in low for k in _IGNORED_WINDOW_KEYWORDS):
        return ""
    return t


def _is_cloaked_window(hwnd: int) -> bool:
    """Detect UWP suspended/background cloaked windows via DwmGetWindowAttribute."""
    if sys.platform != "win32":
        return False
    try:
        dwmapi = ctypes.windll.dwmapi
        cloaked = wt.DWORD(0)
        hr = dwmapi.DwmGetWindowAttribute(
            wt.HWND(hwnd), wt.DWORD(14), ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return hr == 0 and bool(cloaked.value)
    except Exception:  # noqa: BLE001
        return False


def get_foreground_title() -> str:
    if sys.platform != "win32":
        return ""
    try:
        u32 = ctypes.windll.user32
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return ""
        buf = ctypes.create_unicode_buffer(256)
        u32.GetWindowTextW(hwnd, buf, 256)
        return _clean_window_title(buf.value)
    except Exception:  # noqa: BLE001
        return ""


def check_window_safe(title: str = "") -> tuple[bool, str]:
    t = (title or get_foreground_title()).strip()
    low = t.lower()
    for kw in _SENSITIVE_WINDOW_KEYWORDS:
        if kw in low:
            return False, f"安全围栏拦截敏感窗口「{t}」（命中：{kw}）。"
    return True, t


def list_windows(limit: int = 24) -> list[dict[str, Any]]:
    if sys.platform != "win32":
        return []
    u32 = ctypes.windll.user32
    fg = int(u32.GetForegroundWindow())
    out: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    cb_t = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def _cb(hwnd: int, _lp: int) -> bool:
        if len(out) >= limit:
            return False
        if not u32.IsWindowVisible(hwnd):
            return True
        ex_style = int(u32.GetWindowLongW(hwnd, -20))
        if ex_style & 0x00000080:  # WS_EX_TOOLWINDOW (floating/overlay helper)
            return True
        if _is_cloaked_window(int(hwnd)):
            return True
        ln = u32.GetWindowTextLengthW(hwnd)
        if ln <= 0:
            return True
        buf = ctypes.create_unicode_buffer(min(ln + 1, 256))
        u32.GetWindowTextW(hwnd, buf, len(buf))
        title = _clean_window_title(buf.value)
        if not title:
            return True
        r = wt.RECT()
        if not u32.GetWindowRect(hwnd, ctypes.byref(r)):
            return True
        w, h = r.right - r.left, r.bottom - r.top
        if w < 40 or h < 30:
            return True
        key = title[:80].lower()
        if key in seen_titles:
            return True
        seen_titles.add(key)
        out.append(
            {
                "hwnd": int(hwnd),
                "title": title[:80],
                "x": int(r.left),
                "y": int(r.top),
                "w": int(w),
                "h": int(h),
                "foreground": int(hwnd) == fg,
            }
        )
        return True

    try:
        u32.EnumWindows(cb_t(_cb), 0)
    except Exception:  # noqa: BLE001
        pass
    return out


def focus_window(title_query: str) -> tuple[bool, str]:
    q = title_query.strip().lower()
    if not q:
        return False, "缺少窗口标题关键词。"
    wins = list_windows(40)
    hit = next((w for w in wins if q in w["title"].lower()), None)
    if hit is None:
        return False, f"未找到包含「{title_query}」的窗口。"
    if sys.platform == "win32":
        u32 = ctypes.windll.user32
        hwnd = hit["hwnd"]
        if u32.IsIconic(hwnd):
            u32.ShowWindow(hwnd, 9)
        u32.keybd_event(0x12, 0, 0, 0)
        u32.keybd_event(0x12, 0, 0x0002, 0)
        u32.SetForegroundWindow(hwnd)
        time.sleep(0.15)
    return True, f"已切到前台窗口「{hit['title']}」"


def find_windows_app(name: str) -> str:
    raw = name.strip().strip('"').strip("'")
    if not raw:
        return ""
    exe = raw if raw.lower().endswith(".exe") else f"{raw}.exe"
    hit = shutil.which(raw) or shutil.which(exe)
    if hit:
        return hit
    if sys.platform == "win32":
        import winreg

        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for sub in (
                rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}",
                rf"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\{exe}",
            ):
                try:
                    with winreg.OpenKey(root, sub) as k:
                        val, _ = winreg.QueryValueEx(k, "")
                        v = str(val or "").strip().strip('"')
                        if v and Path(v).exists():
                            return v
                except OSError:
                    continue
        low = raw.lower()
        for sdir in (
            Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
            Path(os.environ.get("ProgramData", r"C:\ProgramData"))
            / r"Microsoft\Windows\Start Menu\Programs",
            Path.home() / "Desktop",
        ):
            if not sdir.exists():
                continue
            try:
                for lnk in sdir.rglob("*.lnk"):
                    if low in lnk.stem.lower():
                        return str(lnk)
            except OSError:
                continue
    return ""


def open_app_or_url(target: str, *, url_arg: str = "", cwd: Path | None = None) -> tuple[bool, str]:
    raw = target.strip()
    if not raw:
        return False, "target 不能为空。"
    mapped = APP_ALIASES.get(raw.lower(), raw)
    if mapped.startswith(("http://", "https://")):
        webbrowser.open(mapped)
        return True, f"已在浏览器打开：{mapped}"
    if mapped.startswith("ms-settings:") and sys.platform == "win32":
        os.startfile(mapped)  # noqa: S606
        return True, f"已打开系统设置（{mapped}）"
    p = Path(mapped).expanduser()
    if not p.is_absolute() and cwd is not None:
        p = cwd / p
    if p.exists():
        if sys.platform == "win32":
            os.startfile(str(p))  # noqa: S606
            return True, f"已打开路径：{p}"
        opener = shutil.which("xdg-open") or shutil.which("open")
        if opener:
            subprocess.Popen([opener, str(p)])  # noqa: S603
            return True, f"已打开路径：{p}"
        return False, f"路径存在（{p}），但当前系统未安装 xdg-open。"
    resolved = find_windows_app(mapped) or find_windows_app(raw)
    if resolved:
        if resolved.lower().endswith(".exe"):
            subprocess.Popen([resolved, url_arg] if url_arg else [resolved])  # noqa: S603
        elif sys.platform == "win32":
            os.startfile(resolved)  # noqa: S606
        return True, f"已启动「{raw}」（{resolved}）"
    if sys.platform == "win32":
        safe = mapped.replace("'", "''")
        ps = f"Start-Process -FilePath '{safe}'"
        if url_arg:
            ps += f" -ArgumentList '{url_arg.replace(chr(39), chr(39) * 2)}'"
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            return True, f"已启动「{raw}」"
        return False, f"未找到软件「{raw}」，可用 run_shell 查找安装路径或 winget 安装。"
    return (
        False,
        f"当前非 Windows 平台，未找到可执行路径「{raw}」；可用 run_shell 检查。",
    )


def _capture_uia_elements(max_elements: int = 40) -> tuple[str, list[UiElem], list[str]]:
    title = get_foreground_title() or "桌面"
    els: list[UiElem] = []
    open_wins = [w["title"][:36] for w in list_windows(12)]
    try:
        import uiautomation as uia

        sw = int(ctypes.windll.user32.GetSystemMetrics(0)) if sys.platform == "win32" else 1920
        sh = int(ctypes.windll.user32.GetSystemMetrics(1)) if sys.platform == "win32" else 1080
        with uia.UIAutomationInitializerInThread():
            fg = uia.GetForegroundControl()
            if fg is not None:
                title = (fg.Name or title).strip()[:80]
                want = {
                    "ButtonControl",
                    "EditControl",
                    "MenuItemControl",
                    "TabItemControl",
                    "HyperlinkControl",
                    "ComboBoxControl",
                    "CheckBoxControl",
                    "ListItemControl",
                }
                stack: list[tuple[Any, int]] = [(fg, 0)]
                visited = 0
                while stack and len(els) < max_elements and visited < 240:
                    ctrl, depth = stack.pop(0)
                    visited += 1
                    ct = ctrl.ControlTypeName or ""
                    if ct in want:
                        rc = ctrl.BoundingRectangle
                        if rc and rc.width() >= 8 and rc.height() >= 8:
                            cx = int((rc.left + rc.right) / 2)
                            cy = int((rc.top + rc.bottom) / 2)
                            if 0 <= cx <= sw and 0 <= cy <= sh:
                                nm = (ctrl.Name or "").strip()[:36]
                                if nm or ct == "EditControl":
                                    els.append(
                                        UiElem(
                                            len(els) + 1,
                                            nm or "输入框",
                                            ct.replace("Control", ""),
                                            cx,
                                            cy,
                                        )
                                    )
                    if depth < 4:
                        try:
                            for ch in ctrl.GetChildren()[:22]:
                                stack.append((ch, depth + 1))
                        except Exception:  # noqa: BLE001
                            pass
    except Exception:  # noqa: BLE001
        pass
    return title, els, open_wins


if sys.platform == "win32":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass


def capture_screen_frame(*, max_width: int = 1600) -> ScreenFrame:
    """Capture full physical HiDPI screen JPEG via PIL.ImageGrab (fast) with DPI-aware fallback."""
    t0 = time.monotonic()
    sw = int(ctypes.windll.user32.GetSystemMetrics(0)) if sys.platform == "win32" else 1920
    sh = int(ctypes.windll.user32.GetSystemMetrics(1)) if sys.platform == "win32" else 1080
    title, els, open_wins = _capture_uia_elements(40)
    jpeg_b64 = ""
    if sys.platform == "win32":
        try:
            from PIL import Image, ImageGrab

            img = ImageGrab.grab(all_screens=False)
            sw, sh = img.size
            if sw > max_width:
                nh = max(1, int(sh * (max_width / float(sw))))
                img = img.resize((max_width, nh), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="JPEG", quality=84, optimize=True)
            jpeg_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception:  # noqa: BLE001
            ps = (
                "Add-Type -TypeDefinition 'using System.Runtime.InteropServices; "
                "public class Dpi { [DllImport(\"user32.dll\")] "
                "public static extern bool SetProcessDPIAware(); }'; "
                "[Dpi]::SetProcessDPIAware() | Out-Null; "
                "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
                "$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
                "$bmp = New-Object System.Drawing.Bitmap($b.Width, $b.Height); "
                "$g = [System.Drawing.Graphics]::FromImage($bmp); "
                "$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size); "
                f"$nw = [Math]::Min({max_width}, $b.Width); "
                "$nh = [int]($b.Height * ($nw / [double]$b.Width)); "
                "$dst = New-Object System.Drawing.Bitmap($nw, $nh); "
                "$gd = [System.Drawing.Graphics]::FromImage($dst); "
                "$gd.DrawImage($bmp, 0, 0, $nw, $nh); "
                "$ms = New-Object System.IO.MemoryStream; "
                "$dst.Save($ms, [System.Drawing.Imaging.ImageFormat]::Jpeg); "
                "[Convert]::ToBase64String($ms.ToArray())"
            )
            try:
                proc = subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                    capture_output=True,
                    text=True,
                    timeout=6,
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if proc.returncode == 0 and len(proc.stdout.strip()) > 1000:
                    jpeg_b64 = proc.stdout.strip()
            except Exception:  # noqa: BLE001
                pass
    return ScreenFrame(
        screen_w=sw,
        screen_h=sh,
        window_title=title,
        elements=els,
        open_windows=open_wins,
        jpeg_b64=jpeg_b64,
        elapsed_ms=int((time.monotonic() - t0) * 1000),
    )


def _hotkey(keys_str: str) -> None:
    if sys.platform != "win32":
        return
    u32 = ctypes.windll.user32
    vks: list[int] = []
    for p in (k.strip().lower() for k in keys_str.split("+") if k.strip()):
        if p in _VK_MAP:
            vks.append(_VK_MAP[p])
        elif len(p) == 1 and p.isalnum():
            vks.append(ord(p.upper()))
    for vk in vks:
        u32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.02)
    for vk in reversed(vks):
        u32.keybd_event(vk, 0, 0x0002, 0)
        time.sleep(0.02)


def run_gui_action(
    args: dict[str, Any],
    *,
    last_elements: list[UiElem],
    abort_event: threading.Event | None = None,
) -> tuple[bool, str]:
    safe, info = check_window_safe()
    if not safe:
        return False, info
    killed = check_kill_switch(abort_event)
    if killed:
        return False, killed

    act = str(args.get("action") or "").strip().lower()
    reason = str(args.get("reason") or act)
    x, y = int(args.get("x") or 0), int(args.get("y") or 0)
    el_idx = int(args.get("element_index") or 0)
    if el_idx > 0 and (x <= 0 or y <= 0):
        for el in last_elements:
            if el.index == el_idx:
                x, y = el.x, el.y
                break

    if sys.platform != "win32":
        return True, f"[mock] {reason}"
    u32 = ctypes.windll.user32
    if act in ("click", "double_click", "right_click"):
        u32.SetCursorPos(x, y)
        time.sleep(0.05)
        dn, up = (0x0008, 0x0010) if act == "right_click" else (0x0002, 0x0004)
        u32.mouse_event(dn, 0, 0, 0, 0)
        time.sleep(0.03)
        u32.mouse_event(up, 0, 0, 0, 0)
        if act == "double_click":
            time.sleep(0.06)
            u32.mouse_event(dn, 0, 0, 0, 0)
            time.sleep(0.03)
            u32.mouse_event(up, 0, 0, 0, 0)
        return True, f"已完成 {act} @ ({x},{y})：{reason}"
    if act == "mouse_move":
        u32.SetCursorPos(x, y)
        return True, f"已移动鼠标至 ({x},{y})"
    if act == "drag":
        x2, y2 = int(args.get("x2") or 0), int(args.get("y2") or 0)
        u32.SetCursorPos(x, y)
        time.sleep(0.04)
        u32.mouse_event(0x0002, 0, 0, 0, 0)
        try:
            for i in range(1, 16):
                if check_kill_switch(abort_event):
                    return False, "拖拽被急停"
                u32.SetCursorPos(int(x + (x2 - x) * i / 15), int(y + (y2 - y) * i / 15))
                time.sleep(0.02)
        finally:
            u32.mouse_event(0x0004, 0, 0, 0, 0)
        return True, f"已从 ({x},{y}) 拖拽至 ({x2},{y2})"
    if act == "type_text":
        txt = str(args.get("text") or "")
        subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "$in=[Console]::In.ReadToEnd(); Set-Clipboard -Value $in",
            ],
            input=txt,
            text=True,
            encoding="utf-8",
            timeout=4,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        time.sleep(0.05)
        _hotkey("ctrl+v")
        if args.get("press_enter"):
            time.sleep(0.05)
            _hotkey("enter")
        return True, f"已输入文本（{len(txt)} 字）"
    if act == "hotkey":
        keys = str(args.get("keys") or "")
        if "ctrl+alt+del" in keys.lower().replace(" ", ""):
            return False, "禁止敏感快捷键"
        _hotkey(keys)
        return True, f"已发送快捷键 {keys}"
    if act == "scroll":
        u32.mouse_event(0x0800, 0, 0, int(args.get("delta") or -3) * 120, 0)
        return True, f"已滚动页面（{args.get('delta', -3)}）"
    if act == "wait":
        time.sleep(max(0.1, min(3.0, float(args.get("seconds") or 0.5))))
        return True, "等待完成"
    return False, f"不支持的 GUI 动作：{act}"
