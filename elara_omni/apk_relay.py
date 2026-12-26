"""LAN High-Speed Android APK Download Relay & Controlled Host Self-Update."""

from __future__ import annotations

import hashlib
import html
import json
import os
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from elara_omni import VERSION
from elara_omni.config import DATA_DIR, PROJECT_ROOT, detect_windows_proxy
from elara_omni.providers import build_opener

APK_CACHE_DIR = DATA_DIR / "apk_cache"
APK_META_FILE = APK_CACHE_DIR / "latest_meta.json"
DEFAULT_OTA_MANIFEST = (
    "https://github.com/AetherMiles/elara-omni/releases/latest/download/latest.json"
)
_SYNC_LOCK = threading.Lock()


def fetch_remote_manifest(manifest_url: str = "", *, proxy_url: str = "") -> dict[str, Any]:
    """Fetch remote OTA latest.json using the host's configured/system proxy."""
    url = (manifest_url or DEFAULT_OTA_MANIFEST).strip()
    if not url.startswith(("http://", "https://")):
        return {}
    opener = build_opener(url, proxy_url=proxy_url)
    req = urllib.request.Request(url, headers={"User-Agent": f"ELARA-Omni/{VERSION}"})
    try:
        with opener.open(req, timeout=8.0) as resp:
            obj = json.loads(resp.read(128 * 1024).decode("utf-8", errors="replace"))
        return obj if isinstance(obj, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


class ApkRelay:
    """Caches latest Android APK locally on PC so phones download over LAN with zero VPN."""

    def __init__(self, cache_dir: Path | None = None) -> None:
        self.cache_dir = cache_dir or APK_CACHE_DIR
        self.meta_file = self.cache_dir / "latest_meta.json"

    def cached_info(self) -> dict[str, Any]:
        if not self.meta_file.is_file():
            return {"cached": False}
        try:
            meta = json.loads(self.meta_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"cached": False}
        if not isinstance(meta, dict):
            return {"cached": False}
        fname = str(meta.get("filename") or "")
        fpath = self.cache_dir / fname if fname else None
        if not fpath or not fpath.is_file() or fpath.stat().st_size < 1024:
            return {"cached": False}
        return {
            "cached": True,
            "version": str(meta.get("version") or ""),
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

            opener = build_opener(apk_url, proxy_url=proxy_url)
            req = urllib.request.Request(apk_url, headers={"User-Agent": f"ELARA-Omni/{VERSION}"})
            hasher = hashlib.sha256()
            total = 0
            try:
                with opener.open(req, timeout=60.0) as resp, part.open("wb") as fout:
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        fout.write(chunk)
                        hasher.update(chunk)
                        total += len(chunk)
                if total < 10240:
                    part.unlink(missing_ok=True)
                    return {"ok": False, "error": "下载到的 APK 文件异常过小，已中止缓存。"}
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
                mb = total / 1048576
                return {
                    "ok": True,
                    "from_cache": False,
                    "cached": True,
                    "path": str(target),
                    "message": f"已缓存最新安装包 v{ver}（{mb:.1f} MB），手机扫码即可高速安装。",
                    **meta,
                }
            except Exception as exc:  # noqa: BLE001
                part.unlink(missing_ok=True)
                return {"ok": False, "error": f"拉取最新 APK 失败：{type(exc).__name__} · {exc}"}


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


APK_RELAY = ApkRelay()
