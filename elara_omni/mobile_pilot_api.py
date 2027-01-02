"""REST API service & background training job manager for ELARA Omni Mobile Pilot."""

from __future__ import annotations

import base64
import ctypes
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from PIL import Image

from elara_omni.config import PROJECT_ROOT
from elara_omni.mobile_pilot import (
    MODELS_DIR,
    RECORDINGS_DIR,
    check_pyav_decoders,
    detect_scrcpy_runtime,
    list_adb_devices,
    load_profile,
)
from elara_omni.mobile_pilot_brain import FastBrainController, nitrogen_status

CONSOLE_SCRIPT = PROJECT_ROOT / "scripts" / "mobile_pilot_console.py"
TRAIN_SCRIPT = PROJECT_ROOT / "scripts" / "train_mobile_pilot.py"
PROGRESS_FILE = MODELS_DIR / "train_progress.json"

_TRAIN_LOCK = threading.Lock()
_ACTIVE_TRAIN_PROC: subprocess.Popen[bytes] | None = None


def find_gpu_training_python() -> str:
    """Prefer local RTX CUDA PyTorch runtime (ComfyUI python_embeded) when available."""
    env_py = (os.environ.get("MOBILE_PILOT_TRAIN_PYTHON") or "").strip()
    if env_py and Path(env_py).is_file():
        return env_py
    comfy_py = Path(r"D:\AI_Studio\ComfyUI\python_embeded\python.exe")
    if comfy_py.is_file():
        return str(comfy_py)
    return sys.executable


def build_clean_subprocess_env() -> dict[str, str]:
    """Build UTF-8 clean env free of venv-launcher overrides that stall embedded Python."""
    env = dict(os.environ)
    for key in ("__PYVENV_LAUNCHER__", "PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
        env.pop(key, None)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def is_pid_alive(pid: int) -> bool:
    """Return True if an OS process with `pid` is still running."""
    if pid <= 0:
        return False
    if os.name == "nt":
        process_query_limited = 0x1000
        still_active = 259
        handle = ctypes.windll.kernel32.OpenProcess(process_query_limited, False, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong(0)
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and int(code.value) == still_active
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _kill_pid(pid: int) -> bool:
    if pid <= 0 or not is_pid_alive(pid):
        return False
    if os.name == "nt":
        proc = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            timeout=6,
            check=False,
        )
        return proc.returncode == 0
    try:
        os.kill(pid, 15)
        return True
    except OSError:
        return False


def get_training_progress() -> dict[str, Any]:
    """Read atomic `train_progress.json` and cross-check live PID state."""
    default: dict[str, Any] = {
        "status": "idle",
        "stage_label": "待命中 · 录制单人计时赛后即可一键 RTX 5080 训练",
        "percent": 0.0,
        "epoch": 0,
        "epochs": 18,
        "loaded_frames": 0,
        "total_frames": 0,
        "train_samples": 0,
        "val_samples": 0,
        "train_loss": None,
        "val_loss": None,
        "elapsed_sec": 0.0,
        "eta_sec": None,
        "device": "",
        "pid": 0,
        "history": [],
        "val_f1": {},
        "error": "",
        "updated_at": "",
        "running": False,
    }
    if not PROGRESS_FILE.is_file():
        return default
    try:
        raw = json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return default
        data = {**default, **raw}
    except Exception:  # noqa: BLE001
        return default

    status = str(data.get("status") or "idle")
    pid = int(data.get("pid") or 0)
    active_statuses = {"loading", "training", "exporting"}
    if status in active_statuses:
        alive = is_pid_alive(pid)
        if not alive:
            # Handle brief startup window before child PID writes progress
            with _TRAIN_LOCK:
                if _ACTIVE_TRAIN_PROC is not None and _ACTIVE_TRAIN_PROC.poll() is None:
                    alive = True
        if alive:
            data["running"] = True
        else:
            data["running"] = False
            data["status"] = "interrupted"
            data["stage_label"] = "上次训练进程已结束，可重新发起训练"
    else:
        data["running"] = False
    return data


def _dir_size_mb(folder: Path) -> float:
    total = 0
    try:
        for p in folder.rglob("*"):
            if p.is_file():
                total += p.stat().st_size
    except Exception:  # noqa: BLE001
        pass
    return round(total / (1024 * 1024), 2)


def list_detailed_recordings(limit: int = 30) -> list[dict[str, Any]]:
    """List recordings with accurate frame count, labeled human count, and disk size."""
    if not RECORDINGS_DIR.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for folder in sorted(RECORDINGS_DIR.iterdir(), key=lambda p: p.name, reverse=True):
        if not folder.is_dir():
            continue
        meta_path = folder / "meta.json"
        meta: dict[str, Any] = {}
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                meta = {}
        frames = int(meta.get("frames") or 0)
        labeled = meta.get("labeled_frames")
        human_frames = frames
        if labeled is None:
            # Scan actions.jsonl once for older recordings lacking labeled_frames metadata
            log_file = folder / "actions.jsonl"
            lbl_cnt = 0
            hum_cnt = 0
            row_cnt = 0
            if log_file.is_file():
                for line in log_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if not line.strip():
                        continue
                    row_cnt += 1
                    try:
                        obj = json.loads(line)
                    except Exception:  # noqa: BLE001
                        continue
                    src = str(obj.get("source") or "human")
                    if not src.startswith("ai_"):
                        hum_cnt += 1
                    if int(obj.get("mask") or 0) != 0:
                        lbl_cnt += 1
            frames = frames or row_cnt
            labeled = lbl_cnt
            human_frames = hum_cnt
        dur_sec = float(meta.get("duration_sec") or 0.0)
        if dur_sec <= 0.0 and frames > 0:
            dur_sec = round(frames * 0.044, 1)
        items.append(
            {
                "name": folder.name,
                "label": str(meta.get("label") or "practice"),
                "created_at": str(meta.get("created_at") or ""),
                "frames": frames,
                "human_frames": int(human_frames),
                "labeled_frames": int(labeled or 0),
                "dropped": int(meta.get("dropped") or 0),
                "duration_sec": dur_sec,
                "size_mb": _dir_size_mb(folder),
                "usable": int(labeled or 0) >= 8 and int(human_frames) >= 16,
            }
        )
        if len(items) >= limit:
            break
    return items


def get_mobile_pilot_status() -> dict[str, Any]:
    """Return full Mobile Pilot state for ELARA Omni Web UI."""
    rt = detect_scrcpy_runtime()
    dec = check_pyav_decoders()
    devs = list_adb_devices(rt)
    prof = load_profile()
    recs = list_detailed_recordings(limit=25)
    pol = FastBrainController().policy_summary()
    prog = get_training_progress()

    total_frames = sum(r["frames"] for r in recs)
    total_labeled = sum(r["labeled_frames"] for r in recs)
    return {
        "ok": True,
        "runtime": {
            "ready": rt.ready,
            "scrcpy_version": rt.scrcpy_version,
            "detail": rt.detail,
            "gpu_train_python": find_gpu_training_python(),
        },
        "decoders": dec,
        "devices": [
            {
                "serial": d.serial,
                "state": d.state,
                "model": d.model,
                "ready": d.ready,
                "hint": d.hint(),
            }
            for d in devs
        ],
        "profile": prof.to_dict(),
        "policy": pol,
        "nitrogen": nitrogen_status(),
        "training": prog,
        "recordings": recs,
        "recordings_summary": {
            "count": len(recs),
            "total_frames": total_frames,
            "total_labeled_frames": total_labeled,
        },
    }


def start_training_job(
    *,
    epochs: int = 24,
    batch_size: int = 64,
    lr: float = 1.2e-3,
    sessions: list[str] | None = None,
) -> dict[str, Any]:
    """Start detached RTX 5080 training job writing atomic `train_progress.json`."""
    global _ACTIVE_TRAIN_PROC

    if not TRAIN_SCRIPT.is_file():
        return {"ok": False, "error": f"未找到训练脚本：{TRAIN_SCRIPT}"}

    cur = get_training_progress()
    if cur.get("running"):
        return {
            "ok": True,
            "already_running": True,
            "message": "已有 RTX 5080 训练任务正在运行",
            "training": cur,
        }

    ep = max(2, min(80, int(epochs)))
    bs = max(16, min(256, int(batch_size)))
    lr_f = max(1e-5, min(5e-2, float(lr)))
    py_bin = find_gpu_training_python()
    cmd = [
        py_bin,
        str(TRAIN_SCRIPT),
        "--epochs",
        str(ep),
        "--batch-size",
        str(bs),
        "--lr",
        str(lr_f),
    ]
    if sessions:
        safe = [s.strip() for s in sessions if s and s.strip()]
        if safe:
            cmd.extend(["--sessions", ",".join(safe)])

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    log_path = MODELS_DIR / "train_last.log"

    # Seed initial progress file immediately so first poll sees running state
    seed = {
        "status": "loading",
        "stage_label": "正在启动 RTX 5080 训练进程…",
        "percent": 1.0,
        "epoch": 0,
        "epochs": ep,
        "loaded_frames": 0,
        "total_frames": 0,
        "elapsed_sec": 0.0,
        "eta_sec": None,
        "history": [],
        "val_f1": {},
        "error": "",
        "pid": 0,
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

    with _TRAIN_LOCK:
        log_fh = log_path.open("wb")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        proc = subprocess.Popen(
            cmd,
            cwd=str(PROJECT_ROOT),
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            env=build_clean_subprocess_env(),
            creationflags=flags,
        )
        _ACTIVE_TRAIN_PROC = proc
        seed["pid"] = int(proc.pid)
        PROGRESS_FILE.write_text(json.dumps(seed, ensure_ascii=False), encoding="utf-8")

    return {
        "ok": True,
        "already_running": False,
        "pid": int(proc.pid),
        "message": f"已启动 RTX 5080 训练（{ep} 轮，PID {proc.pid}）",
        "training": {**seed, "running": True},
    }


def cancel_training_job() -> dict[str, Any]:
    """Terminate active training process and update progress JSON."""
    global _ACTIVE_TRAIN_PROC
    cur = get_training_progress()
    pid = int(cur.get("pid") or 0)
    killed = False
    with _TRAIN_LOCK:
        if _ACTIVE_TRAIN_PROC is not None and _ACTIVE_TRAIN_PROC.poll() is None:
            pid = int(_ACTIVE_TRAIN_PROC.pid)
            _ACTIVE_TRAIN_PROC = None
        if pid > 0:
            killed = _kill_pid(pid)

    cur.update(
        {
            "status": "cancelled",
            "stage_label": "训练已手动停止",
            "running": False,
            "eta_sec": 0.0,
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
    )
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    PROGRESS_FILE.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "killed": killed, "training": cur}


def launch_cockpit(
    *, serial: str = "", max_fps: int = 60, max_size: int = 960, auto_connect: bool = True
) -> dict[str, Any]:
    """Launch the native PySide6 60fps Android driving cockpit detached on desktop."""
    if not CONSOLE_SCRIPT.is_file():
        return {"ok": False, "error": f"未找到控制台脚本：{CONSOLE_SCRIPT}"}
    cmd = [
        sys.executable,
        str(CONSOLE_SCRIPT),
        "--max-fps",
        str(max(30, min(120, int(max_fps)))),
        "--max-size",
        str(max(480, min(1920, int(max_size)))),
    ]
    if serial.strip():
        cmd.extend(["--serial", serial.strip()])
    if auto_connect:
        cmd.append("--auto-connect")
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )
    proc = subprocess.Popen(
        cmd, cwd=str(PROJECT_ROOT), stdin=subprocess.DEVNULL, creationflags=flags
    )
    return {
        "ok": True,
        "pid": int(proc.pid),
        "message": "已拉起 60fps NVDEC 手机快脑驾驶舱（请在任务栏查看 Python 窗口）",
    }


def delete_recording(name: str) -> dict[str, Any]:
    """Safely remove a recorded dataset directory inside RECORDINGS_DIR."""
    clean = Path(name.strip()).name
    if not clean or clean in (".", "..") or "/" in name or "\\" in name:
        return {"ok": False, "error": "无效的数据集目录名"}
    target = (RECORDINGS_DIR / clean).resolve()
    root = RECORDINGS_DIR.resolve()
    if root not in target.parents or not target.is_dir():
        return {"ok": False, "error": f"未找到录制目录：{clean}"}
    shutil.rmtree(target)
    return {"ok": True, "deleted": clean}


def capture_phone_snapshot_b64(serial: str = "") -> dict[str, Any]:
    """Capture live phone screenshot via ADB and return compressed JPEG data URL."""
    rt = detect_scrcpy_runtime()
    if not rt.ready:
        return {"ok": False, "error": rt.detail}
    devs = list_adb_devices(rt)
    target_serial = serial.strip()
    if not target_serial:
        ready = [d for d in devs if d.ready]
        if not ready:
            hint = devs[0].hint() if devs else "未检测到已连接 Android USB 设备"
            return {"ok": False, "error": hint}
        target_serial = ready[0].serial

    proc = subprocess.run(
        [rt.adb_path, "-s", target_serial, "exec-out", "screencap", "-p"],
        capture_output=True,
        timeout=10,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.startswith(b"\x89PNG"):
        return {"ok": False, "error": "抓屏失败（请确认手机已解锁并授权 USB 调试）"}
    with Image.open(io.BytesIO(proc.stdout)) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        if max(w, h) > 960:
            scale = 960.0 / float(max(w, h))
            new_sz = (max(1, int(w * scale)), max(1, int(h * scale)))
            rgb = rgb.resize(new_sz, Image.Resampling.BILINEAR)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=82)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        out_w, out_h = rgb.size
    return {
        "ok": True,
        "serial": target_serial,
        "width": out_w,
        "height": out_h,
        "data_url": f"data:image/jpeg;base64,{b64}",
    }
