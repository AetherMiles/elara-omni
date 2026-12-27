"""LAN High-Speed Android APK Download Relay & Controlled Host Self-Update."""

from __future__ import annotations

import hashlib
import html
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from elara_omni import VERSION
from elara_omni.config import DATA_DIR, PROJECT_ROOT, detect_windows_proxy, get_lan_ip
from elara_omni.providers import build_opener

APK_CACHE_DIR = DATA_DIR / "apk_cache"
APK_META_FILE = APK_CACHE_DIR / "latest_meta.json"
DEFAULT_OTA_MANIFEST = (
    "https://github.com/AetherMiles/elara-omni/releases/latest/download/latest.json"
)
OTA_MIRROR_PREFIXES: tuple[str, ...] = (
    "https://gh-proxy.com/",
    "https://hk.gh-proxy.com/",
    "https://v6.gh-proxy.com/",
)
_SYNC_LOCK = threading.Lock()


def version_tuple(ver: str) -> tuple[int, ...]:
    """Parse a semantic version string like 'v0.34.0' into a comparable integer tuple."""
    raw = str(ver or "").strip().lstrip("vV")
    parts: list[int] = []
    for chunk in raw.split("."):
        digits = ""
        for ch in chunk:
            if ch.isdigit():
                digits += ch
            else:
                break
        parts.append(int(digits) if digits else 0)
    return tuple(parts) if parts else (0,)


def is_cache_stale(cached_version: str, host_version: str = VERSION) -> bool:
    """Return True when cached APK is missing or older than the running host version."""
    if not str(cached_version or "").strip():
        return True
    return version_tuple(cached_version) < version_tuple(host_version)


def _mirror_candidates(url: str) -> list[str]:
    u = url.strip()
    if not u:
        return []
    out = [u]
    if u.startswith("https://github.com/"):
        for pref in OTA_MIRROR_PREFIXES:
            out.append(f"{pref}{u}")
    return out


def fetch_remote_manifest(manifest_url: str = "", *, proxy_url: str = "") -> dict[str, Any]:
    """Fetch remote OTA latest.json via configured proxy, falling back to domestic mirrors."""
    url = (manifest_url or DEFAULT_OTA_MANIFEST).strip()
    if not url.startswith(("http://", "https://")):
        return {}
    for cand in _mirror_candidates(url):
        use_proxy = proxy_url if cand == url else ""
        opener = build_opener(cand, proxy_url=use_proxy)
        req = urllib.request.Request(cand, headers={"User-Agent": f"ELARA-Omni/{VERSION}"})
        try:
            with opener.open(req, timeout=7.5) as resp:
                obj = json.loads(resp.read(128 * 1024).decode("utf-8", errors="replace"))
            if isinstance(obj, dict) and obj.get("version"):
                return obj
        except Exception:  # noqa: BLE001
            continue
    return {}


class ApkRelay:
    """Caches latest Android APK locally on PC so phones download over LAN with zero VPN."""

    def __init__(self, cache_dir: Path | None = None) -> None:
        self.cache_dir = cache_dir or APK_CACHE_DIR
        self.meta_file = self.cache_dir / "latest_meta.json"

    def _apk_files(self) -> list[Path]:
        if not self.cache_dir.is_dir():
            return []
        files = [p for p in self.cache_dir.glob("*.apk") if p.is_file()]
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return files

    def prune_old_caches(self, keep: int = 2, *, protect_filename: str = "") -> int:
        """Delete stale older cached APK files beyond `keep`, protecting the active one."""
        keep_n = max(1, int(keep))
        files = self._apk_files()
        kept: list[Path] = []
        removed = 0
        for p in files:
            if protect_filename and p.name == protect_filename:
                kept.append(p)
        for p in files:
            if p in kept:
                continue
            if len(kept) < keep_n:
                kept.append(p)
            else:
                try:
                    p.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    continue
        return removed

    def cached_info(self) -> dict[str, Any]:
        apk_count = len(self._apk_files())
        if not self.meta_file.is_file():
            return {
                "cached": False,
                "host_version": VERSION,
                "stale": True,
                "cache_count": apk_count,
            }
        try:
            meta = json.loads(self.meta_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {
                "cached": False,
                "host_version": VERSION,
                "stale": True,
                "cache_count": apk_count,
            }
        if not isinstance(meta, dict):
            return {
                "cached": False,
                "host_version": VERSION,
                "stale": True,
                "cache_count": apk_count,
            }
        fname = str(meta.get("filename") or "")
        fpath = self.cache_dir / fname if fname else None
        if not fpath or not fpath.is_file() or fpath.stat().st_size < 1024:
            return {
                "cached": False,
                "host_version": VERSION,
                "stale": True,
                "cache_count": apk_count,
            }
        ver = str(meta.get("version") or "")
        return {
            "cached": True,
            "version": ver,
            "host_version": VERSION,
            "stale": is_cache_stale(ver, VERSION),
            "cache_count": apk_count,
            "filename": fname,
            "path": str(fpath),
            "size_bytes": int(fpath.stat().st_size),
            "sha256": str(meta.get("sha256") or ""),
            "notes": str(meta.get("notes") or ""),
            "apk_url": str(meta.get("apk_url") or ""),
            "updated_at": str(meta.get("updated_at") or ""),
        }

    def cached_apk_path(self) -> tuple[Path | None, str]:
        info = self.cached_info()
        if not info.get("cached"):
            return None, ""
        return Path(str(info["path"])), str(info["filename"])

    def sync_latest(
        self, manifest_url: str = "", *, proxy_url: str = "", force: bool = False
    ) -> dict[str, Any]:
        """Fetch latest release manifest and cache the APK locally on PC via host proxy."""
        with _SYNC_LOCK:
            remote = fetch_remote_manifest(manifest_url, proxy_url=proxy_url)
            apk_url = str(remote.get("apk_url") or "").strip()
            ver = str(remote.get("version") or "").strip()
            notes = str(remote.get("notes") or "").strip()
            if not apk_url or not ver or not apk_url.startswith(("http://", "https://")):
                existing = self.cached_info()
                if existing.get("cached"):
                    return {
                        "ok": True,
                        "from_cache": True,
                        "message": f"远程清单暂不可达，沿用已缓存的 v{existing['version']} APK。",
                        **existing,
                    }
                return {
                    "ok": False,
                    "error": "暂未获取到最新 APK 清单（如刚发版，请等 GitHub 构建完成）。",
                }

            existing = self.cached_info()
            if not force and existing.get("cached") and existing.get("version") == ver:
                return {
                    "ok": True,
                    "from_cache": True,
                    "message": f"本机已缓存最新版 ELARA Omni v{ver} APK。",
                    **existing,
                }

            self.cache_dir.mkdir(parents=True, exist_ok=True)
            safe_ver = "".join(c for c in ver if c.isalnum() or c in ".-_") or "latest"
            fname = f"ELARA-Omni-v{safe_ver}.apk"
            target = self.cache_dir / fname
            part = self.cache_dir / f"{fname}.part"

            last_err = ""
            downloaded = False
            for dl_url in _mirror_candidates(apk_url):
                opener = build_opener(dl_url, proxy_url=proxy_url if dl_url == apk_url else "")
                req = urllib.request.Request(
                    dl_url, headers={"User-Agent": f"ELARA-Omni/{VERSION}"}
                )
                hasher = hashlib.sha256()
                total = 0
                head_magic = b""
                try:
                    with opener.open(req, timeout=50.0) as resp, part.open("wb") as fout:
                        while True:
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            if len(head_magic) < 4:
                                head_magic += chunk[: 4 - len(head_magic)]
                            fout.write(chunk)
                            hasher.update(chunk)
                            total += len(chunk)
                    if total < 10240 or not head_magic.startswith(b"PK"):
                        part.unlink(missing_ok=True)
                        last_err = "下载到的文件不是有效 APK 安装包"
                        continue
                    downloaded = True
                    break
                except Exception as exc:  # noqa: BLE001
                    part.unlink(missing_ok=True)
                    last_err = f"{type(exc).__name__} · {exc}"
                    continue

            if not downloaded:
                return {"ok": False, "error": f"拉取最新 APK 失败：{last_err or '网络不可达'}"}

            part.replace(target)
            meta = {
                "version": ver,
                "filename": fname,
                "size_bytes": total,
                "sha256": hasher.hexdigest(),
                "notes": notes,
                "apk_url": apk_url,
                "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            self.meta_file.write_text(
                json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            pruned = self.prune_old_caches(keep=2, protect_filename=fname)
            mb = total / 1048576
            prune_note = f"（已清理 {pruned} 个旧版缓存）" if pruned else ""
            return {
                "ok": True,
                "from_cache": False,
                "cached": True,
                "host_version": VERSION,
                "stale": is_cache_stale(ver, VERSION),
                "pruned_count": pruned,
                "path": str(target),
                "message": (
                    f"已缓存最新安装包 v{ver}（{mb:.1f} MB）{prune_note}，手机扫码即可高速安装。"
                ),
                **meta,
            }


def render_apk_download_page(lan_url: str, cached: dict[str, Any]) -> bytes:
    """Render a clean mobile-browser landing page for 1-tap LAN APK download & install."""
    ver = str(cached.get("version") or VERSION)
    size_mb = (
        f"{int(cached['size_bytes']) / 1048576:.1f} MB"
        if cached.get("cached") and cached.get("size_bytes")
        else "实时经由电脑代理加速拉取"
    )
    default_notes = (
        "内置独立手机助手 + 无障碍自主操控手机 + 离线扫码配对 + 局域网免输发现 + Edge-to-Edge 全屏"
    )
    notes = str(cached.get("notes") or default_notes)
    gh_url = str(
        cached.get("apk_url")
        or f"https://github.com/AetherMiles/elara-omni/releases/tag/v{ver}"
    )
    esc_ver = html.escape(ver)
    esc_size = html.escape(size_mb)
    esc_notes = html.escape(notes)
    esc_lan = html.escape(lan_url)
    esc_gh = html.escape(gh_url)
    page = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover" />
  <meta name="theme-color" content="#EBF1FE" />
  <title>下载安装 ELARA Omni Android App</title>
  <style>
    *{{box-sizing:border-box}}
    body{{
      margin:0;min-height:100dvh;padding:24px 16px 36px;color:#181C26;
      font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;
      background:radial-gradient(80% 50% at 88% 5%,rgba(122,166,255,.26),transparent 70%),
        linear-gradient(180deg,#EBF1FE,#F6F7FC);
      display:flex;align-items:center;justify-content:center;
    }}
    .card{{
      width:100%;max-width:440px;background:rgba(255,255,255,.95);
      border-radius:26px;padding:24px 20px;text-align:center;
      border:0.5px solid rgba(15,23,42,.08);
      box-shadow:0 18px 46px -18px rgba(24,39,75,.2);
    }}
    .av{{
      width:76px;height:76px;border-radius:22px;object-fit:cover;
      box-shadow:0 10px 24px rgba(72,95,199,.25);margin-bottom:10px;
    }}
    h1{{margin:0;font-size:22px;letter-spacing:-.02em;}}
    .badge{{
      display:inline-block;margin:8px 0 4px;padding:4px 12px;border-radius:999px;
      background:#E6ECFE;color:#2E4296;font-size:12.5px;font-weight:700;
    }}
    .meta{{font-size:13px;color:#647087;margin-bottom:14px;}}
    .notes{{
      text-align:left;background:#F3F6FD;border-radius:16px;padding:12px 14px;
      font-size:13px;line-height:1.65;color:#394357;margin-bottom:16px;
      white-space:pre-wrap;
    }}
    .btn{{
      display:block;width:100%;padding:14px 16px;border-radius:16px;
      text-decoration:none;font-size:15.5px;font-weight:700;margin-top:10px;
    }}
    .btn-main{{
      background:linear-gradient(135deg,#485FC7,#5E74D4);color:#fff;
      box-shadow:0 10px 24px -10px rgba(72,95,199,.6);
    }}
    .btn-soft{{background:#E6ECFE;color:#2E4296;font-size:14px;padding:11px 14px;}}
    .tip{{font-size:12px;color:#788091;margin-top:14px;line-height:1.55;}}
  </style>
</head>
<body>
  <div class="card">
    <img class="av" src="/elara-icon.png" alt="ELARA" />
    <h1>ELARA Omni App</h1>
    <div class="badge">Android 最新版 v{esc_ver}</div>
    <div class="meta">局域网高速直下（免手机代理）· {esc_size}</div>
    <div class="notes">{esc_notes}</div>
    <a id="btn-dl-apk" class="btn btn-main" href="/download/latest.apk">⬇ 立即下载安装最新 APK</a>
    <a class="btn btn-soft" href="{esc_lan}">🌐 先用手机浏览器打开网页工作台</a>
    <a class="btn btn-soft" href="{esc_gh}" target="_blank" rel="noopener">
      GitHub Releases 备用下载 ↗
    </a>
    <div id="dl-tip" class="tip">
      下载完成后点击通知栏安装包即可直接覆盖升级旧版（保留数据）。
      如在微信内打开，请点右上角「在浏览器中打开」。
    </div>
  </div>
  <script>
    (function(){{
      var btn = document.getElementById('btn-dl-apk');
      var tip = document.getElementById('dl-tip');
      window.__elaraApkProgress = function(pct, msg){{
        if (tip && msg) tip.textContent = msg;
        if (btn && pct >= 0 && pct < 100) btn.textContent = '⬇ 下载中 ' + pct + '%…';
        if (btn && pct >= 100) btn.textContent = '✓ 已下载，正在调起安装…';
        if (btn && pct < 0) btn.textContent = '⬇ 重新下载安装最新 APK';
      }};
      if (btn && window.ElaraSystemBars && window.ElaraSystemBars.downloadAndInstallApk) {{
        btn.addEventListener('click', function(e){{
          e.preventDefault();
          var full = location.origin + '/download/latest.apk';
          btn.textContent = '⬇ 正在启动下载…';
          window.ElaraSystemBars.downloadAndInstallApk(full);
        }});
      }}
    }})();
  </script>
</body>
</html>"""
    return page.encode("utf-8")


def _git_env(proxy_url: str = "") -> dict[str, str]:
    env = dict(os.environ)
    px = proxy_url.strip() or detect_windows_proxy()
    if px:
        env.setdefault("HTTP_PROXY", px)
        env.setdefault("HTTPS_PROXY", px)
    return env


def _run_git(
    args: list[str], cwd: Path, *, proxy_url: str = "", timeout_s: float = 20.0
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        env=_git_env(proxy_url),
        check=False,
    )


def check_host_update(repo_root: Path | None = None, *, proxy_url: str = "") -> dict[str, Any]:
    """Read-only git fetch + comparison against origin/main for host self-update."""
    root = repo_root or PROJECT_ROOT
    if not (root / ".git").exists():
        return {"ok": False, "error": "当前主机目录不是 Git 仓库，无法自动检查代码更新。"}
    try:
        fetch = _run_git(["fetch", "origin", "main", "--quiet"], root, proxy_url=proxy_url)
        cur = _run_git(["rev-parse", "--short", "HEAD"], root).stdout.strip()
        rem = _run_git(["rev-parse", "--short", "origin/main"], root).stdout.strip()
        dirty = bool(_run_git(["status", "--porcelain"], root).stdout.strip())
        log = _run_git(["log", "--oneline", "HEAD..origin/main", "-n", "8"], root).stdout.strip()
        commits = [line.strip() for line in log.splitlines() if line.strip()]
        err_msg = "" if fetch.returncode == 0 else (fetch.stderr.strip()[:200] or "拉取远端失败")
        return {
            "ok": fetch.returncode == 0,
            "current_version": VERSION,
            "current_commit": cur or "unknown",
            "remote_commit": rem or cur or "unknown",
            "behind_count": len(commits),
            "has_update": len(commits) > 0,
            "dirty": dirty,
            "commits": commits,
            "error": err_msg,
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"检查主机更新失败：{exc}"}


def apply_host_update(
    repo_root: Path | None = None, *, confirmed: bool = False, proxy_url: str = ""
) -> dict[str, Any]:
    """Perform safe fast-forward git pull on the host repository after explicit confirmation."""
    if not confirmed:
        raise ValueError("更新本机主机代码需要显式确认（confirmed=true）")
    root = repo_root or PROJECT_ROOT
    if not (root / ".git").exists():
        return {"ok": False, "error": "当前主机目录不是 Git 仓库。"}
    dirty = bool(_run_git(["status", "--porcelain"], root).stdout.strip())
    if dirty:
        return {
            "ok": False,
            "error": "检测到本机仓库存在未提交修改，为防覆盖已中止自动更新，请先手动处理。",
        }
    old_c = _run_git(["rev-parse", "--short", "HEAD"], root).stdout.strip()
    pull = _run_git(
        ["pull", "--ff-only", "origin", "main"], root, proxy_url=proxy_url, timeout_s=45
    )
    new_c = _run_git(["rev-parse", "--short", "HEAD"], root).stdout.strip()
    if pull.returncode != 0:
        return {
            "ok": False,
            "old_commit": old_c,
            "new_commit": new_c,
            "error": (pull.stderr.strip() or pull.stdout.strip() or "git pull 失败")[:300],
        }
    return {
        "ok": True,
        "old_commit": old_c,
        "new_commit": new_c,
        "updated": old_c != new_c,
        "output": (pull.stdout.strip() or "已更新至最新版本")[:400],
        "restart_recommended": old_c != new_c,
    }


def list_local_lan_ips() -> list[str]:
    """Return all non-loopback, non-TUN LAN IPv4 addresses on this host."""
    out: list[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0])
            if ip.startswith(("127.", "169.254.", "198.18.", "198.19.")):
                continue
            if ip not in out:
                out.append(ip)
    except OSError:
        pass
    primary = get_lan_ip()
    if primary and primary not in out:
        out.insert(0, primary)
    return out


def diagnose_lan_connectivity(http_port: int = 8765, udp_port: int = 8769) -> dict[str, Any]:
    """Diagnose Windows Firewall, Public Wi-Fi profile & TUN adapter blockers for LAN phones."""
    lan_ip = get_lan_ip()
    all_ips = list_local_lan_ips()
    issues: list[str] = []
    firewall_allowed = True
    public_wifi = False
    clash_tun = False
    third_party_firewall = ""

    if os.name == "nt":
        cf = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        # 0. Detect third-party security firewalls (e.g. Huorong / Lenovo Anti-Virus / 360)
        try:
            ps_fw = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    (
                        "Get-CimInstance -Namespace root/SecurityCenter2 "
                        "-ClassName FirewallProduct -ErrorAction SilentlyContinue "
                        "| Select-Object -ExpandProperty displayName"
                    ),
                ],
                capture_output=True,
                text=True,
                errors="ignore",
                timeout=3.5,
                check=False,
                creationflags=cf,
            )
            fw_names = [
                ln.strip()
                for ln in (ps_fw.stdout or "").splitlines()
                if ln.strip() and "windows" not in ln.lower()
            ]
            if fw_names:
                third_party_firewall = ", ".join(fw_names[:2])
        except Exception:  # noqa: BLE001
            pass

        # 1. Check if ELARA explicit TCP rule or current python.exe is allowed inbound
        try:
            r_elara = subprocess.run(
                [
                    "netsh",
                    "advfirewall",
                    "firewall",
                    "show",
                    "rule",
                    f"name=ELARA Omni TCP {http_port} (LAN)",
                ],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
                creationflags=cf,
            )
            has_elara_rule = r_elara.returncode == 0 and "Allow" in (r_elara.stdout or "")
        except Exception:  # noqa: BLE001
            has_elara_rule = False

        has_py_rule = False
        if not has_elara_rule:
            try:
                cur_py = str(Path(sys.executable).resolve()).lower()
                r_py = subprocess.run(
                    [
                        "netsh",
                        "advfirewall",
                        "firewall",
                        "show",
                        "rule",
                        "name=all",
                        "dir=in",
                        "verbose",
                    ],
                    capture_output=True,
                    text=True,
                    errors="ignore",
                    timeout=4.0,
                    check=False,
                    creationflags=cf,
                )
                txt_low = (r_py.stdout or "").lower()
                port_needle = f"localport:                            {http_port}"
                if cur_py in txt_low or port_needle in txt_low:
                    has_py_rule = True
            except Exception:  # noqa: BLE001
                has_py_rule = False

        firewall_allowed = has_elara_rule or has_py_rule

        # 2. Check if active Wi-Fi/hotspot profile is Public or Clash Meta TUN is active
        try:
            ps = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    (
                        "Get-NetConnectionProfile | "
                        "Select-Object Name,InterfaceAlias,NetworkCategory "
                        "| ConvertTo-Json -Compress"
                    ),
                ],
                capture_output=True,
                text=True,
                errors="ignore",
                timeout=4.0,
                check=False,
                creationflags=cf,
            )
            raw_ps = (ps.stdout or "").strip()
            if raw_ps:
                parsed = json.loads(raw_ps)
                profiles = parsed if isinstance(parsed, list) else [parsed]
                for prof in profiles:
                    alias = str(prof.get("InterfaceAlias") or "")
                    cat = str(prof.get("NetworkCategory") or "")
                    if "meta" in alias.lower() or "clash" in alias.lower():
                        clash_tun = True
                    elif cat.lower() == "public" and alias:
                        public_wifi = True
        except Exception:  # noqa: BLE001
            pass

        if not firewall_allowed:
            issues.append(
                f"Windows 防火墙尚未放行 ELARA 入站端口（TCP {http_port} / UDP {udp_port}），"
                "同一 Wi-Fi 或热点下的手机访问会被系统静默拦截。"
            )
        if public_wifi and not firewall_allowed:
            issues.append(
                "当前 Wi-Fi / 热点被识别为「公用网络 (Public)」，默认拦截全部局域网入站连接。"
            )
        if third_party_firewall:
            issues.append(
                f"检测到第三方安全防火墙「{third_party_firewall}」，它会接管并拦截手机到电脑 "
                f"TCP {http_port} 的入站访问。请在该安全软件的「网络防护 / IP 协议控制」中放行 "
                f"TCP {http_port}（或放行 python.exe）；若手机开了自身热点，也请先关闭手机 VPN，"
                "或直接使用下方「🔌 USB 一键直连」零拦截打通。"
            )
        if clash_tun:
            issues.append(
                "检测到系统代理 TUN 虚拟网卡，如热点直连偶发超时，请在代理设置中"
                "开启「允许局域网连接 / 绕过局域网段」。"
            )

    fix_script = str((PROJECT_ROOT / "scripts" / "fix_lan_firewall.ps1").resolve())
    return {
        "ok": len([x for x in issues if "防火墙" in x]) == 0,
        "platform": os.name,
        "lan_ip": lan_ip,
        "lan_urls": [f"http://{ip}:{http_port}" for ip in all_ips],
        "http_port": http_port,
        "udp_port": udp_port,
        "firewall_allowed": firewall_allowed,
        "third_party_firewall": third_party_firewall,
        "public_wifi": public_wifi,
        "clash_tun": clash_tun,
        "issues": issues
        or [
            "局域网端口已放行；若使用手机个人热点偶尔连不上，重启一次手机热点或切一次飞行模式通常即可恢复。"
        ],
        "fix_script": fix_script,
    }


def launch_firewall_fixer(http_port: int = 8765, udp_port: int = 8769) -> tuple[bool, str]:
    """Invoke Windows UAC-elevated script to allow ELARA Omni LAN TCP/UDP ports."""
    if os.name != "nt":
        return False, "当前非 Windows 系统，请在防火墙放行 TCP 8765 与 UDP 8769。"
    script = (PROJECT_ROOT / "scripts" / "fix_lan_firewall.ps1").resolve()
    if not script.is_file():
        return False, f"未找到放行脚本：{script}"
    py_exe = str(Path(sys.executable).resolve())
    arg_str = (
        f"-NoProfile -ExecutionPolicy Bypass -File \"{script}\" "
        f"-HttpPort {int(http_port)} -UdpPort {int(udp_port)} -PythonPath \"{py_exe}\""
    )
    try:
        subprocess.Popen(  # noqa: S603
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                f"Start-Process powershell.exe -Verb RunAs -ArgumentList '{arg_str}'",
            ],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return (
            True,
            "已弹出 Windows 管理员授权提示，请点击「是」放行 TCP 8765 / UDP 8769，"
            "随后点「重新检测」。",
        )
    except Exception as exc:  # noqa: BLE001
        return False, f"启动防火墙放行脚本失败：{exc}"


def run_adb_reverse(http_port: int = 8765) -> tuple[bool, str]:
    """Bind USB-connected Android phone `127.0.0.1:<port>` directly to PC host via adb reverse."""
    import shutil

    adb = shutil.which("adb")
    if not adb:
        return (
            False,
            "未检测到 adb 命令。请先安装 Android Platform-Tools，或改用同一 Wi-Fi / 热点扫码直连。",
        )
    cf = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        dev = subprocess.run(  # noqa: S603
            [adb, "devices"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
            creationflags=cf,
        )
        lines = [
            ln.strip()
            for ln in (dev.stdout or "").splitlines()[1:]
            if ln.strip() and "\tdevice" in ln
        ]
        if not lines:
            return (
                False,
                "未检测到已授权 USB 调试的手机。请插上数据线并在手机弹窗中点击「允许 USB 调试」。",
            )
        rev = subprocess.run(  # noqa: S603
            [adb, "reverse", f"tcp:{int(http_port)}", f"tcp:{int(http_port)}"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
            creationflags=cf,
        )
        if rev.returncode != 0:
            err = (rev.stderr or rev.stdout or "").strip()[:160]
            return False, f"adb reverse 失败：{err}"
        return (
            True,
            f"✓ USB 零延迟直连已打通！在手机端填 http://127.0.0.1:{int(http_port)} "
            "即可绕过所有 Wi-Fi / 热点防火墙稳定连接电脑。",
        )
    except Exception as exc:  # noqa: BLE001
        return False, f"执行 adb reverse 异常：{exc}"


APK_RELAY = ApkRelay()
