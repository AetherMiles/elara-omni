"""ELARA Omni Slow-Brain Bridge for Android Mobile Pilot (scrcpy v5.2 + NVDEC).

Exposes safe outer-loop Android device diagnostics, screen snapshot, menu tap, and
native 60fps driving cockpit launcher to ELARA Omni's ToolRegistry.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from typing import Any

from elara_omni.config import PROJECT_ROOT
from elara_omni.mobile_pilot import (
    SNAPSHOTS_DIR,
    check_pyav_decoders,
    detect_scrcpy_runtime,
    list_adb_devices,
    list_recordings,
    load_profile,
)
from elara_omni.mobile_pilot_brain import FastBrainController

CONSOLE_SCRIPT = PROJECT_ROOT / "scripts" / "mobile_pilot_console.py"
TRAIN_SCRIPT = PROJECT_ROOT / "scripts" / "train_mobile_pilot.py"


def _pick_ready_serial(requested: str = "") -> tuple[str, str]:
    rt = detect_scrcpy_runtime()
    if not rt.ready:
        return "", rt.detail
    devs = list_adb_devices(rt)
    if requested:
        for d in devs:
            if d.serial == requested:
                return (d.serial, "") if d.ready else ("", f"设备 {d.serial} 未就绪：{d.hint()}")
        return "", f"未找到指定序列号设备：{requested}"
    ready = [d for d in devs if d.ready]
    if ready:
        return ready[0].serial, ""
    if devs:
        return "", f"检测到设备 {devs[0].serial}，但{devs[0].hint()}"
    return "", "未检测到已连接的 Android USB 设备（请开启开发者选项 → USB 调试后重插数据线）"


def register_tools(registry: Any) -> None:
    from elara_omni.tools import ToolSpec

    def _status(_args: dict[str, Any], _ctx: Any) -> tuple[bool, str]:
        rt = detect_scrcpy_runtime()
        dec = check_pyav_decoders()
        devs = list_adb_devices(rt)
        prof = load_profile()
        recs = list_recordings(limit=5)
        pol = FastBrainController().policy_summary()
        rt_lbl = "已就绪" if rt.ready else "未就绪"
        dec_list = ", ".join(dec.get("decoders") or [])
        pref_dec = dec.get("preferred") or "未检测到"
        pol_lbl = (
            f"已加载（{pol['backend']} · 样本 {(pol.get('meta') or {}).get('samples', 0)} 帧）"
            if pol["loaded"]
            else "未训练（录 3-5 圈后可一键在 RTX 5080 训练）"
        )
        lines = [
            f"- scrcpy / adb 运行时：{rt_lbl}（scrcpy {rt.scrcpy_version}）",
            f"- GPU 硬解器：{pref_dec}（可用：{dec_list}）",
            f"- 键位方案：{prof.title}（{len(prof.buttons)} 指独立通道）",
            f"- 模仿学习模型：{pol_lbl}",
            f"- 已录制训练数据集：{len(recs)} 组",
        ]
        if devs:
            lines.append("- 已连接 Android 设备：")
            for d in devs:
                lines.append(f"  - {d.model or d.serial} ({d.serial}) [{d.state}] — {d.hint()}")
        else:
            lines.append("- 已连接 Android 设备：暂无（插上 USB 数据线并开启 USB 调试即可识别）")
        return True, "ELARA Mobile Pilot（方案 A · scrcpy v5.2）状态：\n" + "\n".join(lines)

    def _launch_console(args: dict[str, Any], _ctx: Any) -> tuple[bool, str]:
        if not CONSOLE_SCRIPT.is_file():
            return False, f"未找到控制台脚本：{CONSOLE_SCRIPT}"
        serial = str(args.get("serial") or "").strip()
        max_fps = max(30, min(120, int(args.get("max_fps") or 60)))
        max_size = max(480, min(1920, int(args.get("max_size") or 960)))
        cmd = [
            sys.executable,
            str(CONSOLE_SCRIPT),
            "--max-fps",
            str(max_fps),
            "--max-size",
            str(max_size),
        ]
        if serial:
            cmd.extend(["--serial", serial])
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        subprocess.Popen(cmd, cwd=str(PROJECT_ROOT), creationflags=flags)
        return (
            True,
            "已启动原生 PySide6 60fps 低延迟试驾控制台（支持 6 指并发按键、"
            "点选校准、实测延迟与 30Hz 训练数据录制；仅限单人训练场/离线实验）。",
        )

    def _snapshot(args: dict[str, Any], _ctx: Any) -> tuple[bool, str]:
        serial, err = _pick_ready_serial(str(args.get("serial") or "").strip())
        if err:
            return False, err
        rt = detect_scrcpy_runtime()
        SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
        out_path = SNAPSHOTS_DIR / f"phone_{time.strftime('%Y%m%d_%H%M%S')}.png"
        proc = subprocess.run(
            [rt.adb_path, "-s", serial, "exec-out", "screencap", "-p"],
            capture_output=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.startswith(b"\x89PNG"):
            return False, f"抓取手机画面失败: {proc.stderr.decode('utf-8', 'ignore').strip()}"
        out_path.write_bytes(proc.stdout)
        return True, json.dumps(
            {"ok": True, "serial": serial, "path": str(out_path), "bytes": len(proc.stdout)},
            ensure_ascii=False,
        )

    def _menu_tap(args: dict[str, Any], _ctx: Any) -> tuple[bool, str]:
        serial, err = _pick_ready_serial(str(args.get("serial") or "").strip())
        if err:
            return False, err
        rt = detect_scrcpy_runtime()
        if args.get("keycode"):
            code = str(args["keycode"]).strip()
            proc = subprocess.run(
                [rt.adb_path, "-s", serial, "shell", "input", "keyevent", code],
                capture_output=True,
                text=True,
                timeout=6,
                check=False,
            )
            return proc.returncode == 0, f"已向 {serial} 发送按键 {code}"
        x = int(args.get("x") or 0)
        y = int(args.get("y") or 0)
        proc = subprocess.run(
            [rt.adb_path, "-s", serial, "shell", "input", "tap", str(x), str(y)],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        return proc.returncode == 0, f"已向 {serial} 发送慢脑菜单点击 ({x}, {y})"

    registry.register(
        ToolSpec(
            name="mobile_pilot_status",
            description=(
                "检查 Android USB scrcpy v5.2 运行时、GPU 硬解、已连接手机与录制状态。"
            ),
            parameters={"type": "object", "properties": {}},
            risk="read",
            handler=_status,
        )
    )
    registry.register(
        ToolSpec(
            name="mobile_pilot_launch_console",
            description=(
                "启动原生 PySide6 60fps 低延迟 Android 试驾与录制控制台"
                "（NVDEC 硬解 + 6 指独立触控 + 校准 + 延迟实测；仅限单人训练场）。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "serial": {"type": "string", "description": "可选目标 ADB 设备序列号"},
                    "max_fps": {"type": "integer", "description": "目标帧率（默认 60）"},
                    "max_size": {"type": "integer", "description": "视频最长边像素（默认 960）"},
                },
            },
            risk="write",
            handler=_launch_console,
        )
    )
    registry.register(
        ToolSpec(
            name="mobile_pilot_snapshot",
            description="抓取已连接 Android 手机当前画面 PNG，用于慢脑界面识别与菜单状态查看。",
            parameters={
                "type": "object",
                "properties": {
                    "serial": {"type": "string", "description": "可选目标 ADB 设备序列号"},
                },
            },
            risk="read",
            handler=_snapshot,
        )
    )
    def _train_policy(args: dict[str, Any], _ctx: Any) -> tuple[bool, str]:
        if not TRAIN_SCRIPT.is_file():
            return False, f"未找到训练脚本：{TRAIN_SCRIPT}"
        epochs = max(1, min(80, int(args.get("epochs") or 18)))
        comfy_py = (
            PROJECT_ROOT.parent.parent / "AI_Studio" / "ComfyUI" / "python_embeded" / "python.exe"
        )
        py_bin = str(comfy_py) if comfy_py.is_file() else sys.executable
        proc = subprocess.run(
            [py_bin, str(TRAIN_SCRIPT), "--epochs", str(epochs)],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        if proc.returncode != 0:
            return False, (proc.stderr or proc.stdout or "训练失败").strip()[-600:]
        return True, (proc.stdout or "训练完成").strip()[-1000:]

    registry.register(
        ToolSpec(
            name="mobile_pilot_train_policy",
            description=(
                "使用本机 RTX 5080 CUDA 对已录制的单人练习赛道数据训练 4 帧模仿学习策略并导出模型。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "epochs": {"type": "integer", "description": "训练轮数（默认 18）"},
                },
            },
            risk="write",
            handler=_train_policy,
        )
    )
    registry.register(
        ToolSpec(
            name="mobile_pilot_tap",
            description=(
                "发送单次慢脑菜单点击 (x, y) 或按键 keyevent（实时驾驶请用 60fps 控制台）。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "serial": {"type": "string", "description": "可选目标 ADB 设备序列号"},
                    "x": {"type": "integer", "description": "点击 X 像素坐标"},
                    "y": {"type": "integer", "description": "点击 Y 像素坐标"},
                    "keycode": {
                        "type": "string",
                        "description": "可选 Android keycode 如 KEYCODE_BACK",
                    },
                },
            },
            risk="write",
            handler=_menu_tap,
        )
    )
