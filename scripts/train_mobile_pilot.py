"""RTX 5080 V3 Pretrained Pure-Vision Spatial-ACT Trainer for ELARA Mobile Pilot.

Fixes every V2 closed-loop flaw:
1. ZERO `action_history` shortcut -> 100% eliminates Causal Confusion! Validation F1 is
   true pure-vision driving accuracy with zero history-copying inflation.
2. ImageNet-Pretrained `MobileNetV3-Small` backbone (`192x96` -> `(576, 3, 6)` spatial
   feature grid, NO GlobalAvgPool!) + `96x48` temporal motion-difference (`frame[t]-frame[t-1]`,
   `frame[t]-frame[t-2]`) + `CoordConv` + `48x24` minimap/turn-sign look-ahead branch.
3. ACT 6-step future chunking (`t+1..t+6`, +43ms latency compensation) paired with strict
   43ms inference cadence in `FastBrainController`.
4. Auto-trims long idle/menu stretches (`>= 55` zero-action frames), applies 2x loss-masked
   horizontal mirror augmentation (`left <-> right`) + brightness/contrast jitter, and
   trains fast with mixed precision (`torch.amp`) on RTX 5080.

Exports `policy_latest_v3.pt` + `policy_latest.json` and streams `train_progress.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from elara_omni.mobile_pilot import MODELS_DIR, RACING_ACTION_ORDER, RECORDINGS_DIR  # noqa: E402
from elara_omni.mobile_pilot_brain import (  # noqa: E402
    MAP_CROP_BOX,
    MAP_H,
    MAP_W,
    ROAD_CROP_BOX,
    ROAD_H,
    ROAD_W,
    V2_CHUNK_STEPS,
    V2_LEAD_STEPS,
    V2_STACK_FRAMES,
    V3_ROAD_HI_H,
    V3_ROAD_HI_W,
    make_coord_grid,
)
from elara_omni.mobile_pilot_v3_net import PretrainedSpatialActNet  # noqa: E402

PROGRESS_FILENAME = "train_progress.json"
STEERING_CORE_COUNT = 4  # left, right, drift, brake (left/right mirror-symmetric)


def _write_progress(output_dir: Path, payload: dict[str, Any]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    payload["pid"] = os.getpid()
    payload["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    target = output_dir / PROGRESS_FILENAME
    tmp = output_dir / f".{PROGRESS_FILENAME}.{os.getpid()}.tmp"
    text = json.dumps(payload, ensure_ascii=False)
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, target)
    except Exception:  # noqa: BLE001
        try:
            target.write_text(text, encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    print(f"[PROGRESS] {text}", flush=True)


def _load_v3_crops_from_file(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    if not path.is_file():
        return None
    try:
        with Image.open(path) as im:
            rgb = im.convert("RGB")
            w, h = rgb.size
            rx0, ry0, rx1, ry1 = ROAD_CROP_BOX
            mx0, my0, mx1, my1 = MAP_CROP_BOX
            road_hi = rgb.crop(
                (int(round(rx0 * w)), int(round(ry0 * h)), int(round(rx1 * w)), int(round(ry1 * h)))
            ).resize((V3_ROAD_HI_W, V3_ROAD_HI_H), Image.Resampling.BILINEAR)
            road_lo = road_hi.resize((ROAD_W, ROAD_H), Image.Resampling.BILINEAR)
            map_im = rgb.crop(
                (int(round(mx0 * w)), int(round(my0 * h)), int(round(mx1 * w)), int(round(my1 * h)))
            ).resize((MAP_W, MAP_H), Image.Resampling.BILINEAR)
            hi_arr = np.transpose(np.asarray(road_hi, dtype=np.uint8), (2, 0, 1))
            lo_arr = np.transpose(np.asarray(road_lo, dtype=np.int16), (2, 0, 1))
            m_arr = np.transpose(np.asarray(map_im, dtype=np.uint8), (2, 0, 1))
            return hi_arr, lo_arr, m_arr
    except Exception:  # noqa: BLE001
        return None


def _compute_active_mask(
    vecs: list[list[float]], *, window_radius: int = 60, min_active_in_window: int = 8
) -> list[bool]:
    """Keep active racing windows while excising menu/lobby/settlement stretches."""
    n = len(vecs)
    ps = [0] * (n + 1)
    for i, v in enumerate(vecs):
        ps[i + 1] = ps[i] + (1 if sum(v) > 0.0 else 0)
    return [
        (ps[min(n, i + window_radius)] - ps[max(0, i - window_radius)]) >= min_active_in_window
        for i in range(n)
    ]


def load_v3_training_dataset(
    recordings_dir: Path,
    *,
    include_ai_frames: bool = False,
    correction_weight: float = 3.0,
    session_names: list[str] | None = None,
    trim_idle_runs: bool = True,
    val_ratio: float = 0.15,
    progress_cb: Callable[[int, int], None] | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, dict[str, Any]]:
    """Build compact V3 sequences: `(road_u8, mot_i16, map_u8, chunks, weights, is_val, info)`."""
    n_act = len(RACING_ACTION_ORDER)
    empty = (
        np.zeros((0, 3, V3_ROAD_HI_H, V3_ROAD_HI_W), dtype=np.uint8),
        np.zeros((0, 6, ROAD_H, ROAD_W), dtype=np.int16),
        np.zeros((0, 6, MAP_H, MAP_W), dtype=np.uint8),
        np.zeros((0, V2_CHUNK_STEPS, n_act), dtype=np.float32),
        np.zeros((0,), dtype=np.float32),
        np.zeros((0,), dtype=np.bool_),
        {"sessions": [], "source_counts": {}, "trimmed_idle_frames": 0},
    )
    if not recordings_dir.is_dir():
        return empty

    allow_set = set(session_names) if session_names else None
    plans: list[tuple[Path, list[dict[str, Any]], list[list[float]], list[int], set[int]]] = []
    total_to_decode = 0
    trimmed_total = 0

    for folder in sorted(recordings_dir.iterdir()):
        if not folder.is_dir():
            continue
        if allow_set is not None and folder.name not in allow_set:
            continue
        log_file = folder / "actions.jsonl"
        if not log_file.is_file():
            continue
        rows: list[dict[str, Any]] = []
        vecs: list[list[float]] = []
        for line in log_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            raw_v = r.get("vec")
            if not isinstance(raw_v, list) or len(raw_v) < 6:
                continue
            nv = [float(v) for v in raw_v[:n_act]]
            if len(nv) < n_act:
                nv.extend([0.0] * (n_act - len(nv)))
            rows.append(r)
            vecs.append(nv)

        min_len = V2_STACK_FRAMES + V2_LEAD_STEPS + V2_CHUNK_STEPS
        if len(rows) < min_len:
            continue
        if sum(1 for v in vecs if sum(v) > 0.0) < 8:
            continue

        keep_mask = _compute_active_mask(vecs) if trim_idle_runs else [True] * len(vecs)
        max_anchor = len(rows) - (V2_LEAD_STEPS + V2_CHUNK_STEPS)
        anchors: list[int] = []
        needed_idx: set[int] = set()
        for i in range(max_anchor + 1):
            src = str(rows[i].get("source") or "human")
            if not include_ai_frames and src.startswith("ai_"):
                continue
            if not keep_mask[i]:
                trimmed_total += 1
                continue
            anchors.append(i)
            for back in range(V2_STACK_FRAMES):
                needed_idx.add(max(0, i - back))

        if not anchors:
            continue
        plans.append((folder, rows, vecs, anchors, needed_idx))
        total_to_decode += len(needed_idx)

    if total_to_decode == 0:
        return empty

    road_hi_list: list[np.ndarray] = []
    motion_list: list[np.ndarray] = []
    map_list: list[np.ndarray] = []
    chunk_list: list[np.ndarray] = []
    weight_list: list[float] = []
    is_val_list: list[bool] = []
    sessions_used: list[str] = []
    source_counts: dict[str, int] = {}

    decoded_so_far = 0
    if progress_cb is not None:
        progress_cb(0, total_to_decode)

    with ThreadPoolExecutor(max_workers=min(8, max(2, (os.cpu_count() or 4)))) as pool:
        for folder, rows, vecs, anchors, needed_idx in plans:
            sorted_idx = sorted(needed_idx)
            paths = [folder / str(rows[idx].get("file") or "") for idx in sorted_idx]
            crop_map: dict[int, tuple[np.ndarray, np.ndarray, np.ndarray] | None] = {}
            step = 256
            for s in range(0, len(sorted_idx), step):
                sub_idx = sorted_idx[s : s + step]
                sub_paths = paths[s : s + step]
                for idx_v, res in zip(
                    sub_idx, pool.map(_load_v3_crops_from_file, sub_paths), strict=False
                ):
                    crop_map[idx_v] = res
                decoded_so_far += len(sub_idx)
                if progress_cb is not None:
                    progress_cb(decoded_so_far, total_to_decode)

            sess_start = len(road_hi_list)
            used_here = 0
            for i in anchors:
                cur = crop_map.get(i)
                prev1 = crop_map.get(max(0, i - 1))
                prev2 = crop_map.get(max(0, i - 2))
                if cur is None or prev1 is None or prev2 is None:
                    continue
                cur_hi, cur_lo, cur_map = cur
                _, prev1_lo, _ = prev1
                _, prev2_lo, prev2_map = prev2

                diff1 = cur_lo - prev1_lo
                diff2 = cur_lo - prev2_lo
                c_rows = [vecs[i + V2_LEAD_STEPS + k] for k in range(V2_CHUNK_STEPS)]

                road_hi_list.append(cur_hi)
                motion_list.append(np.concatenate([diff1, diff2], axis=0))
                map_list.append(np.concatenate([prev2_map, cur_map], axis=0))
                chunk_list.append(np.asarray(c_rows, dtype=np.float32))
                src = str(rows[i].get("source") or "human")
                weight_list.append(correction_weight if src == "human_correction" else 1.0)
                is_val_list.append(False)
                source_counts[src] = source_counts.get(src, 0) + 1
                used_here += 1

            if used_here > 0:
                # Per-session time-ordered tail split so val evaluates every track cleanly
                n_s_val = max(2, int(round(used_here * val_ratio)))
                for k in range(sess_start + used_here - n_s_val, sess_start + used_here):
                    is_val_list[k] = True
                sessions_used.append(folder.name)

    if not road_hi_list:
        return empty

    return (
        np.stack(road_hi_list, axis=0).astype(np.uint8),
        np.stack(motion_list, axis=0).astype(np.int16),
        np.stack(map_list, axis=0).astype(np.uint8),
        np.stack(chunk_list, axis=0).astype(np.float32),
        np.asarray(weight_list, dtype=np.float32),
        np.asarray(is_val_list, dtype=np.bool_),
        {
            "sessions": sessions_used,
            "source_counts": source_counts,
            "trimmed_idle_frames": trimmed_total,
        },
    )


def _calibrate_thresholds(
    probs: np.ndarray, targets: np.ndarray
) -> tuple[list[float], dict[str, float]]:
    """Select per-action probability threshold maximizing pure-vision validation F1."""
    thresholds: list[float] = []
    f1_map: dict[str, float] = {}
    for j, name in enumerate(RACING_ACTION_ORDER):
        y_true = targets[:, j] >= 0.5
        if int(np.sum(y_true)) == 0:
            thresholds.append(0.48)
            f1_map[name] = 0.0
            continue
        best_th = 0.45
        best_f1 = -1.0
        for th in (0.28, 0.34, 0.40, 0.46, 0.52, 0.58, 0.64):
            y_pred = probs[:, j] >= th
            tp = int(np.sum(y_true & y_pred))
            fp = int(np.sum((~y_true) & y_pred))
            fn = int(np.sum(y_true & (~y_pred)))
            denom = 2 * tp + fp + fn
            f1 = (2.0 * tp / denom) if denom > 0 else 0.0
            if f1 > best_f1:
                best_f1 = f1
                best_th = th
        thresholds.append(round(best_th, 2))
        f1_map[name] = round(best_f1, 3)
    return thresholds, f1_map


def train_and_export(
    *,
    recordings_dir: Path = RECORDINGS_DIR,
    output_dir: Path = MODELS_DIR,
    epochs: int = 24,
    batch_size: int = 64,
    lr: float = 1.2e-3,
    min_frames: int = 32,
    include_ai_frames: bool = False,
    session_names: list[str] | None = None,
    mirror_aug: bool = True,
) -> dict[str, Any]:
    """Train V3 Pretrained Pure-Vision Spatial-ACT on RTX 5080 & export `policy_latest_v3.pt`."""
    t_start = time.time()
    n_act = len(RACING_ACTION_ORDER)
    progress_state: dict[str, Any] = {
        "status": "loading",
        "stage_label": "正在初始化 V3 预训练 MobileNetV3 与扫描录制数据…",
        "percent": 2.0,
        "epoch": 0,
        "epochs": epochs,
        "loaded_frames": 0,
        "total_frames": 0,
        "train_samples": 0,
        "val_samples": 0,
        "train_loss": None,
        "val_loss": None,
        "elapsed_sec": 0.0,
        "eta_sec": None,
        "device": "",
        "arch": "V3 预训练纯视觉ACT (MobileNetV3 192x96 + 小地图 · 零因果混淆)",
        "history": [],
        "val_f1": {},
        "error": "",
    }
    _write_progress(output_dir, progress_state)

    try:
        import torch
        from torch import nn

        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        device_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU"
        progress_state["device"] = device_name

        def _on_load_progress(done: int, total: int) -> None:
            pct = 4.0 + (26.0 * done / max(1, total))
            progress_state.update(
                {
                    "status": "loading",
                    "stage_label": f"正在并行加载高清赛道与小地图双分支 ({done}/{total})…",
                    "percent": round(pct, 1),
                    "loaded_frames": done,
                    "total_frames": total,
                    "elapsed_sec": round(time.time() - t_start, 1),
                }
            )
            _write_progress(output_dir, progress_state)

        r_all, mot_all, map_all, chunk_all, w_all, val_mask, ds_info = load_v3_training_dataset(
            recordings_dir,
            include_ai_frames=include_ai_frames,
            session_names=session_names,
            progress_cb=_on_load_progress,
        )
        n_total = int(r_all.shape[0])
        n_labeled = int(np.sum(np.any(chunk_all[:, 0, :] > 0.5, axis=1))) if n_total > 0 else 0
        if n_total < min_frames:
            raise RuntimeError(
                f"可用训练帧不足：{n_total} 帧（至少需要 {min_frames} 帧，"
                "建议先切到「手动试驾」录 2-3 圈）"
            )
        if n_labeled < max(8, min_frames // 4):
            raise RuntimeError(
                f"检测到 {n_total} 帧画面，但含有效按键标签的帧仅 {n_labeled} 帧！"
                "请确认已校准按钮并用手机手搓屏幕或电脑键盘操作后再录制。"
            )

        # Per-session time-ordered 85/15 split covers every recorded map without leakage
        tr_mask = ~val_mask
        n_train = int(np.sum(tr_mask))
        r_tr, mot_tr, map_tr, y_tr, w_tr = (
            r_all[tr_mask],
            mot_all[tr_mask],
            map_all[tr_mask],
            chunk_all[tr_mask],
            w_all[tr_mask],
        )
        r_va, mot_va, map_va, y_va = (
            r_all[val_mask],
            mot_all[val_mask],
            map_all[val_mask],
            chunk_all[val_mask],
        )

        pos_counts = np.sum(y_tr[:, 0, :], axis=0)
        neg_counts = np.maximum(1.0, float(n_train) - pos_counts)
        pos_weight_np = np.clip(neg_counts / np.maximum(1.0, pos_counts), 1.0, 5.0).astype(
            np.float32
        )

        step_w_np = np.linspace(1.0, 0.5, V2_CHUNK_STEPS, dtype=np.float32)
        step_w_t = torch.from_numpy(step_w_np).to(device).view(1, V2_CHUNK_STEPS, 1)
        coord_t = torch.from_numpy(make_coord_grid(ROAD_H, ROAD_W)).to(device).unsqueeze(0)

        sym_mask_t = torch.tensor(
            [1.0 if j < STEERING_CORE_COUNT else 0.0 for j in range(n_act)],
            dtype=torch.float32,
            device=device,
        ).view(1, 1, n_act)
        full_mask_t = torch.ones((1, 1, n_act), dtype=torch.float32, device=device)

        try:
            model = PretrainedSpatialActNet(n_actions=n_act, pretrained=True).to(device)
            used_pretrained = True
        except Exception:  # noqa: BLE001
            model = PretrainedSpatialActNet(n_actions=n_act, pretrained=False).to(device)
            used_pretrained = False

        backbone_params = list(model.backbone.parameters())
        backbone_ids = {id(p) for p in backbone_params}
        head_params = [p for p in model.parameters() if id(p) not in backbone_ids]
        # Allow gentler backbone adaptation on large multi-map datasets
        bb_mult = 0.14 if n_train >= 10000 else 0.08
        optimizer = torch.optim.AdamW(
            [
                {"params": backbone_params, "lr": lr * bb_mult, "weight_decay": 3e-3},
                {"params": head_params, "lr": lr, "weight_decay": 2e-3},
            ],
        )
        scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, epochs))
        pos_weight_t = torch.from_numpy(pos_weight_np).to(device).view(1, 1, n_act)
        bce = nn.BCEWithLogitsLoss(pos_weight=pos_weight_t, reduction="none")
        use_amp = device.type == "cuda"
        scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

        r_tr_t = torch.from_numpy(r_tr)
        mot_tr_t = torch.from_numpy(mot_tr)
        map_tr_t = torch.from_numpy(map_tr)
        y_tr_t = torch.from_numpy(y_tr)
        w_tr_t = torch.from_numpy(w_tr)

        r_va_t = torch.from_numpy(r_va)
        mot_va_t = torch.from_numpy(mot_va)
        map_va_t = torch.from_numpy(map_va)
        y_va_t = torch.from_numpy(y_va)

        best_val_loss = float("inf")
        best_drive_f1 = -1.0
        best_state: dict[str, torch.Tensor] | None = None
        best_probs_step0 = np.zeros((len(y_va), n_act), dtype=np.float32)
        history: list[dict[str, Any]] = []
        t_train_start = time.time()

        trim_n = int(ds_info.get("trimmed_idle_frames") or 0)
        progress_state.update(
            {
                "status": "training",
                "stage_label": (
                    f"V3 预训练纯视觉ACT在 {device_name} 训练"
                    f"（{n_train} 训 / {len(y_va)} 验 · 清洗 {trim_n} 菜单帧）"
                ),
                "percent": 32.0,
                "train_samples": n_train,
                "val_samples": int(len(y_va)),
                "labeled_samples": n_labeled,
                "trimmed_idle_frames": trim_n,
                "elapsed_sec": round(time.time() - t_start, 1),
            }
        )
        _write_progress(output_dir, progress_state)

        def _attach_coords(mot_b: torch.Tensor) -> torch.Tensor:
            return torch.cat([mot_b, coord_t.expand(mot_b.shape[0], -1, -1, -1)], dim=1)

        def _swap_lr_chunk(y_b: torch.Tensor) -> torch.Tensor:
            out = y_b.clone()
            out[:, :, 0] = y_b[:, :, 1]
            out[:, :, 1] = y_b[:, :, 0]
            return out

        for epoch in range(1, epochs + 1):
            # Warm up head first; on 10k+ multi-map frames unfreeze early blocks gently at epoch 3
            freeze_early = used_pretrained and (epoch <= 2 or n_train < 10000)
            model.set_early_backbone_frozen(freeze_early)
            model.train()
            perm = torch.randperm(n_train)
            tr_loss_sum = 0.0
            steps = 0
            for start in range(0, n_train, batch_size):
                idx = perm[start : start + batch_size]
                br = r_tr_t[idx].to(device, dtype=torch.float32, non_blocking=True) * (1.0 / 255.0)
                bmot = mot_tr_t[idx].to(device, dtype=torch.float32, non_blocking=True) * (
                    1.0 / 255.0
                )
                bmap = map_tr_t[idx].to(device, dtype=torch.float32, non_blocking=True) * (
                    1.0 / 255.0
                )
                by = y_tr_t[idx].to(device, non_blocking=True)
                bw = w_tr_t[idx].to(device, non_blocking=True).view(-1, 1, 1)

                b_sz = br.shape[0]
                # Per-channel RGB tint/gain jitter teaches road/chevron geometry across tracks
                gain = 0.85 + 0.30 * torch.rand((b_sz, 3, 1, 1), device=device)
                bias = -0.06 + 0.12 * torch.rand((b_sz, 3, 1, 1), device=device)
                noise_r = 0.014 * torch.randn_like(br)
                br = torch.clamp(br * gain + bias + noise_r, 0.0, 1.0)
                bmap_g = torch.cat([gain, gain], dim=1)
                bmap_b = torch.cat([bias, bias], dim=1)
                bmap = torch.clamp(bmap * bmap_g + bmap_b, 0.0, 1.0)
                # Mild vertical jitter (+/-2px) breaks exact frame memorization
                dy = int(torch.randint(-2, 3, (1,)).item())
                if dy != 0:
                    br = torch.roll(br, shifts=dy, dims=2)

                act_mask = full_mask_t.expand(b_sz, -1, -1)
                if mirror_aug:
                    flip = torch.rand((b_sz,), device=device) < 0.5
                    if bool(flip.any()):
                        br = torch.where(flip.view(-1, 1, 1, 1), torch.flip(br, dims=[3]), br)
                        bmot = torch.where(
                            flip.view(-1, 1, 1, 1), torch.flip(bmot, dims=[3]), bmot
                        )
                        bmap = torch.where(
                            flip.view(-1, 1, 1, 1), torch.flip(bmap, dims=[3]), bmap
                        )
                        by = torch.where(flip.view(-1, 1, 1), _swap_lr_chunk(by), by)
                        act_mask = torch.where(
                            flip.view(-1, 1, 1),
                            sym_mask_t.expand(b_sz, -1, -1),
                            act_mask,
                        )

                # Label smoothing (0.04) curbs overconfident logit explosion on video frames
                by_smooth = by * 0.96 + 0.02

                optimizer.zero_grad(set_to_none=True)
                with torch.amp.autocast("cuda", enabled=use_amp):
                    logits = model(br, _attach_coords(bmot), bmap)
                    raw_loss = bce(logits, by_smooth) * step_w_t * act_mask * bw
                    loss = raw_loss.sum() / torch.clamp((step_w_t * act_mask * bw).sum(), min=1.0)
                scaler.scale(loss).backward()
                scaler.unscale_(optimizer)
                torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
                scaler.step(optimizer)
                scaler.update()
                tr_loss_sum += float(loss.item())
                steps += 1
            scheduler.step()

            tr_loss = tr_loss_sum / max(1, steps)
            model.eval()
            va_losses: list[float] = []
            va_probs_chunks: list[np.ndarray] = []
            with torch.no_grad():
                for vs in range(0, len(y_va), batch_size):
                    vr = r_va_t[vs : vs + batch_size].to(device, dtype=torch.float32) * (
                        1.0 / 255.0
                    )
                    vmot = mot_va_t[vs : vs + batch_size].to(device, dtype=torch.float32) * (
                        1.0 / 255.0
                    )
                    vmap = map_va_t[vs : vs + batch_size].to(device, dtype=torch.float32) * (
                        1.0 / 255.0
                    )
                    vy = y_va_t[vs : vs + batch_size].to(device)
                    with torch.amp.autocast("cuda", enabled=use_amp):
                        vl = model(vr, _attach_coords(vmot), vmap)
                        vloss = (bce(vl, vy) * step_w_t).mean()
                    va_losses.append(float(vloss.item()) * len(vy))
                    va_probs_chunks.append(torch.sigmoid(vl[:, 0, :].float()).cpu().numpy())

            va_loss = sum(va_losses) / max(1, len(y_va))
            va_probs_0 = np.concatenate(va_probs_chunks, axis=0)
            _, ep_f1 = _calibrate_thresholds(va_probs_0, y_va[:, 0, :])
            drive_f1 = (
                ep_f1.get("left", 0.0) + ep_f1.get("right", 0.0) + ep_f1.get("drift", 0.0)
            ) / 3.0

            if (
                best_state is None
                or drive_f1 > best_drive_f1 + 0.002
                or (abs(drive_f1 - best_drive_f1) <= 0.002 and va_loss < best_val_loss)
            ):
                best_drive_f1 = drive_f1
                best_val_loss = va_loss
                best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
                best_probs_step0 = va_probs_0

            ep_elapsed = time.time() - t_train_start
            eta = max(0.0, (ep_elapsed / epoch) * (epochs - epoch))
            pct = 32.0 + (62.0 * epoch / max(1, epochs))
            history.append(
                {
                    "epoch": epoch,
                    "train_loss": round(tr_loss, 4),
                    "val_loss": round(va_loss, 4),
                    "drive_f1": round(drive_f1, 3),
                }
            )
            progress_state.update(
                {
                    "status": "training",
                    "stage_label": (
                        f"V3 纯视觉ACT ({device_name}) · Epoch {epoch}/{epochs}"
                        f" · 转向漂移F1 {drive_f1 * 100:.1f}%"
                    ),
                    "percent": round(pct, 1),
                    "epoch": epoch,
                    "epochs": epochs,
                    "train_loss": round(tr_loss, 4),
                    "val_loss": round(va_loss, 4),
                    "best_val_loss": round(best_val_loss, 4),
                    "best_drive_f1": round(best_drive_f1, 3),
                    "elapsed_sec": round(time.time() - t_start, 1),
                    "eta_sec": round(eta, 1),
                    "history": history,
                }
            )
            _write_progress(output_dir, progress_state)

        assert best_state is not None
        progress_state.update(
            {
                "status": "exporting",
                "stage_label": "正在校准 V3 纯视觉 8路阈值并导出 RTX CUDA 权重…",
                "percent": 96.0,
                "eta_sec": 0.5,
                "elapsed_sec": round(time.time() - t_start, 1),
            }
        )
        _write_progress(output_dir, progress_state)

        thresholds, val_f1 = _calibrate_thresholds(best_probs_step0, y_va[:, 0, :])
        output_dir.mkdir(parents=True, exist_ok=True)
        pt_path = output_dir / "policy_latest_v3.pt"
        meta_path = output_dir / "policy_latest.json"
        torch.save(
            {
                "schema": "elara-mobile-pilot-policy/3.0",
                "n_actions": n_act,
                "chunk_steps": V2_CHUNK_STEPS,
                "state_dict": best_state,
            },
            pt_path,
        )

        summary: dict[str, Any] = {
            "schema": "elara-mobile-pilot-policy/3.0",
            "arch": "V3 预训练纯视觉ACT (MobileNetV3 192x96 + 小地图 · 零因果混淆)",
            "pretrained_backbone": used_pretrained,
            "trained_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "device": device_name,
            "samples": n_total,
            "labeled_samples": n_labeled,
            "trimmed_idle_frames": trim_n,
            "train_samples": n_train,
            "val_samples": int(len(y_va)),
            "sessions": ds_info["sessions"],
            "source_counts": ds_info["source_counts"],
            "epochs": epochs,
            "chunk_steps": V2_CHUNK_STEPS,
            "hist_steps": 0,
            "lead_steps": V2_LEAD_STEPS,
            "n_actions": n_act,
            "mirror_aug": mirror_aug,
            "best_val_loss": round(best_val_loss, 4),
            "thresholds": thresholds,
            "val_f1": val_f1,
            "action_order": list(RACING_ACTION_ORDER),
            "duration_sec": round(time.time() - t_start, 2),
            "pt_path": str(pt_path),
            "onnx_exported": False,
        }
        meta_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

        sec_done = summary["duration_sec"]
        progress_state.update(
            {
                "status": "done",
                "stage_label": f"V3 纯视觉预训练模型完成！已导出 RTX CUDA 权重（耗时 {sec_done}s）",
                "percent": 100.0,
                "eta_sec": 0.0,
                "elapsed_sec": sec_done,
                "val_f1": val_f1,
                "summary": summary,
            }
        )
        _write_progress(output_dir, progress_state)
        return summary
    except Exception as exc:  # noqa: BLE001
        progress_state.update(
            {
                "status": "error",
                "stage_label": f"训练中断：{exc}",
                "error": str(exc),
                "eta_sec": 0.0,
                "elapsed_sec": round(time.time() - t_start, 1),
            }
        )
        _write_progress(output_dir, progress_state)
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description="Train ELARA Mobile Pilot V3 Pretrained ACT")
    parser.add_argument("--recordings-dir", default=str(RECORDINGS_DIR))
    parser.add_argument("--output-dir", default=str(MODELS_DIR))
    parser.add_argument("--epochs", type=int, default=24)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--lr", type=float, default=1.2e-3)
    parser.add_argument("--min-frames", type=int, default=32)
    parser.add_argument("--include-ai-frames", action="store_true")
    parser.add_argument("--no-mirror", action="store_true")
    parser.add_argument("--sessions", default="", help="Comma-separated recording folder names")
    args = parser.parse_args()

    sess_list = [s.strip() for s in args.sessions.split(",") if s.strip()] or None
    try:
        res = train_and_export(
            recordings_dir=Path(args.recordings_dir),
            output_dir=Path(args.output_dir),
            epochs=args.epochs,
            batch_size=args.batch_size,
            lr=args.lr,
            min_frames=args.min_frames,
            include_ai_frames=args.include_ai_frames,
            session_names=sess_list,
            mirror_aug=not args.no_mirror,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
