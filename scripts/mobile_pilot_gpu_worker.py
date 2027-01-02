"""Local RTX 5080 CUDA Inference Worker for V3 Pretrained Spatial-ACT Policy.

Runs inside ComfyUI's CUDA PyTorch Python (`python_embeded`) and serves ultra-low-latency
(~2-3ms) pure-vision inference over a persistent localhost TCP_NODELAY binary socket so the
PySide6 desktop cockpit needs zero PyTorch/CUDA dependencies in `.venv_desktop`.

Wire protocol per request (little-endian float32):
  Client -> Worker:
    4-byte uint32 command (`1` = infer, `0` = shutdown)
    If command == 1:
      road_hi  : 3 * 96 * 192 * 4 = 221,184 bytes
      motion_8 : 8 * 48 * 96  * 4 = 147,456 bytes
      map_6    : 6 * 24 * 48  * 4 =  27,648 bytes
  Worker -> Client:
    probs    : 6 * n_actions * 4 bytes (float32 in [0, 1])
"""

from __future__ import annotations

import argparse
import socket
import struct
import sys
from pathlib import Path

import numpy as np
import torch

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from elara_omni.mobile_pilot_v3_net import (  # noqa: E402
    V3_MAP_H,
    V3_MAP_W,
    V3_MOTION_H,
    V3_MOTION_W,
    V3_ROAD_HI_H,
    V3_ROAD_HI_W,
    PretrainedSpatialActNet,
)

ROAD_BYTES = 3 * V3_ROAD_HI_H * V3_ROAD_HI_W * 4
MOTION_BYTES = 8 * V3_MOTION_H * V3_MOTION_W * 4
MAP_BYTES = 6 * V3_MAP_H * V3_MAP_W * 4
TOTAL_REQ_BYTES = ROAD_BYTES + MOTION_BYTES + MAP_BYTES


def _recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise EOFError("client closed")
        buf.extend(chunk)
    return bytes(buf)


def main() -> int:
    parser = argparse.ArgumentParser(description="ELARA Mobile Pilot V3 RTX CUDA Inference Worker")
    parser.add_argument("--model", required=True, help="Path to policy_latest_v3.pt")
    args = parser.parse_args()

    ckpt = torch.load(args.model, map_location="cpu", weights_only=False)
    n_actions = int(ckpt.get("n_actions", 8))
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    dev_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU"

    model = PretrainedSpatialActNet(n_actions=n_actions, pretrained=False)
    model.load_state_dict(ckpt["state_dict"])
    model.to(device).eval()

    # Warm up CUDA kernels before accepting requests so frame 1 is instant
    with torch.inference_mode():
        z_r = torch.zeros((1, 3, V3_ROAD_HI_H, V3_ROAD_HI_W), device=device)
        z_m = torch.zeros((1, 8, V3_MOTION_H, V3_MOTION_W), device=device)
        z_p = torch.zeros((1, 6, V3_MAP_H, V3_MAP_W), device=device)
        for _ in range(3):
            model(z_r, z_m, z_p)
        if device.type == "cuda":
            torch.cuda.synchronize()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    port = int(srv.getsockname()[1])
    srv.listen(2)
    print(f"READY port={port} device={dev_name} n_actions={n_actions}", flush=True)

    try:
        while True:
            conn, _ = srv.accept()
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            try:
                with torch.inference_mode():
                    while True:
                        cmd_raw = _recv_exact(conn, 4)
                        cmd = struct.unpack("<I", cmd_raw)[0]
                        if cmd == 0:
                            return 0
                        payload = _recv_exact(conn, TOTAL_REQ_BYTES)
                        mv = memoryview(payload)
                        r_np = np.frombuffer(mv[:ROAD_BYTES], dtype=np.float32).reshape(
                            1, 3, V3_ROAD_HI_H, V3_ROAD_HI_W
                        )
                        m_end = ROAD_BYTES + MOTION_BYTES
                        m_np = np.frombuffer(mv[ROAD_BYTES:m_end], dtype=np.float32).reshape(
                            1, 8, V3_MOTION_H, V3_MOTION_W
                        )
                        p_np = np.frombuffer(mv[m_end:], dtype=np.float32).reshape(
                            1, 6, V3_MAP_H, V3_MAP_W
                        )
                        tr = torch.from_numpy(r_np.copy()).to(device, non_blocking=True)
                        tm = torch.from_numpy(m_np.copy()).to(device, non_blocking=True)
                        tp = torch.from_numpy(p_np.copy()).to(device, non_blocking=True)
                        logits = model(tr, tm, tp)
                        probs = torch.sigmoid(logits).cpu().numpy().astype(np.float32)
                        conn.sendall(probs.tobytes())
            except EOFError:
                pass
            finally:
                conn.close()
    finally:
        srv.close()


if __name__ == "__main__":
    raise SystemExit(main())
