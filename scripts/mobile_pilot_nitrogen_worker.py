"""Local RTX 5080 CUDA Inference Worker for NVIDIA MineDojo/NitroGen (500M Foundation Model).

Runs inside ComfyUI's CUDA PyTorch Python (`python_embeded`) and serves non-blocking
real-time gamepad trajectory chunks `(horizon, 2) j_left` + `(horizon, 21) buttons`
over a persistent localhost `TCP_NODELAY` binary socket to ELARA Mobile Pilot.

Key engineering traits:
- Works cleanly with `transformers >= 5.x` (`SiglipVisionModel` direct module layout)
  and requires zero `polars` installation or online weight downloads (instantiates
  `SiglipVisionConfig` from `ng.pt` tensor shapes directly in <0.1s!).
- Runs `bfloat16` CUDA autocast with configurable Euler flow-matching steps (`--steps`,
  default `8` for low-latency real-time control on RTX 5080).

Binary wire protocol (little-endian):
  Client -> Worker:
    4-byte uint32 cmd:
      0 = shutdown
      1 = predict: followed by 256 * 256 * 3 = 196,608 uint8 RGB bytes
      2 = reset observation buffer
  Worker -> Client:
    For cmd == 1:
      4-byte uint32 horizon (e.g. 16)
      4-byte uint32 n_buttons (e.g. 21)
      horizon * 2 * 4 bytes float32 j_left in [-1, 1]
      horizon * n_buttons * 4 bytes float32 buttons in [0, 1]
    For cmd == 2:
      4-byte uint32 1 (ack)
"""

from __future__ import annotations

import argparse
import math
import socket
import struct
import sys
import types
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np
import torch

_REPO_ROOT = Path(__file__).resolve().parent.parent
_NITROGEN_REPO = _REPO_ROOT / "data" / "models" / "nitrogen" / "repo"
if str(_NITROGEN_REPO) not in sys.path:
    sys.path.insert(0, str(_NITROGEN_REPO))

IMG_SIZE = 256
REQ_IMG_BYTES = IMG_SIZE * IMG_SIZE * 3


def _recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise EOFError("client closed")
        buf.extend(chunk)
    return bytes(buf)


def _infer_siglip_vision_config(state_dict: dict[str, torch.Tensor]) -> Any:
    """Derive exact `SiglipVisionConfig` directly from `ng.pt` checkpoint tensor shapes."""
    from transformers import SiglipVisionConfig

    patch_w = state_dict["vision_encoder.embeddings.patch_embedding.weight"]
    hidden_size = int(patch_w.shape[0])
    patch_size = int(patch_w.shape[2])
    pos_w = state_dict["vision_encoder.embeddings.position_embedding.weight"]
    n_patches = int(pos_w.shape[0])
    grid = int(round(math.sqrt(n_patches)))
    image_size = grid * patch_size

    layer_indices = []
    prefix = "vision_encoder.encoder.layers."
    for key in state_dict:
        if key.startswith(prefix):
            rest = key[len(prefix) :].split(".", 1)[0]
            if rest.isdigit():
                layer_indices.append(int(rest))
    num_layers = (max(layer_indices) + 1) if layer_indices else 12

    fc1_key = "vision_encoder.encoder.layers.0.mlp.fc1.weight"
    intermediate_size = int(state_dict[fc1_key].shape[0]) if fc1_key in state_dict else 3072
    num_heads = max(1, hidden_size // 64)
    return SiglipVisionConfig(
        hidden_size=hidden_size,
        intermediate_size=intermediate_size,
        num_hidden_layers=num_layers,
        num_attention_heads=num_heads,
        num_channels=3,
        image_size=image_size,
        patch_size=patch_size,
    )


def _load_nitrogen_offline(ckpt_path: str, steps_override: int) -> tuple[Any, Any, Any, int, int]:
    """Load `ng.pt` 100% offline with `transformers 5.x` compatibility."""
    if "polars" not in sys.modules:
        sys.modules["polars"] = types.SimpleNamespace()

    import nitrogen.flow_matching_transformer.nitrogen as ng_mod
    from nitrogen.cfg import CkptConfig
    from nitrogen.flow_matching_transformer.nitrogen import NitroGen
    from nitrogen.mm_tokenizers import NitrogenTokenizer
    from transformers import SiglipVisionModel

    checkpoint = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    state_dict: dict[str, torch.Tensor] = checkpoint["model"]
    ckpt_config = CkptConfig.model_validate(checkpoint["ckpt_config"])
    model_cfg = ckpt_config.model_cfg
    tok_cfg = ckpt_config.tokenizer_cfg
    tok_cfg.training = False
    # Disable external parquet lookup during inference (use unconditional game_id=0)
    has_game_emb = "game_embedding.weight" in state_dict
    n_games = int(state_dict["game_embedding.weight"].shape[0]) if has_game_emb else 0
    tok_cfg.game_mapping_cfg = None

    vision_cfg = _infer_siglip_vision_config(state_dict)
    img_size = int(vision_cfg.image_size)

    def _offline_from_pretrained(_name: str, *_a: Any, **_kw: Any) -> Any:
        vm = SiglipVisionModel(vision_cfg)
        return types.SimpleNamespace(vision_model=vm)

    orig_from_pretrained = ng_mod.SiglipVisionModel.from_pretrained
    ng_mod.SiglipVisionModel.from_pretrained = _offline_from_pretrained
    try:
        tokenizer = NitrogenTokenizer(tok_cfg)
        game_mapping = (
            {None: 0, **{f"g_{i}": i for i in range(1, n_games)}} if has_game_emb else None
        )
        model = NitroGen(config=model_cfg, game_mapping=game_mapping)
    finally:
        ng_mod.SiglipVisionModel.from_pretrained = orig_from_pretrained

    if steps_override > 0:
        model.num_inference_timesteps = int(steps_override)

    model.load_state_dict(state_dict, strict=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.eval().to(device)
    tokenizer.eval()

    horizon = int(model_cfg.action_horizon or tok_cfg.action_horizon or 16)
    action_dim = int(model_cfg.action_dim or 25)
    n_buttons = max(1, action_dim - 4)
    return model, tokenizer, ckpt_config, horizon, n_buttons, img_size, device


def _unpack_raw_actions(
    action_tensor: torch.Tensor, *, old_layout: bool
) -> tuple[np.ndarray, np.ndarray]:
    """Extract continuous `j_left` in `[-1, 1]` and raw `buttons` probabilities in `[0, 1]`."""
    act = action_tensor.float()
    if old_layout:
        j_left = act[:, :, :2]
        buttons = act[:, :, 4:]
    else:
        buttons = act[:, :, :-4]
        j_left = act[:, :, -4:-2]
    j_left = torch.clamp(j_left * 2.0 - 1.0, -1.0, 1.0).squeeze(0).cpu().numpy().astype(np.float32)
    buttons_p = torch.clamp(buttons, 0.0, 1.0).squeeze(0).cpu().numpy().astype(np.float32)
    return j_left, buttons_p


def _predict_chunk(
    model: Any,
    tokenizer: Any,
    obs_buf: deque[torch.Tensor],
    max_buf: int,
    old_layout: bool,
    device: torch.device,
) -> tuple[np.ndarray, np.ndarray]:
    pixel_values = torch.cat(list(obs_buf), dim=0)  # (avail, 3, H, W)
    avail = len(obs_buf)
    frames = torch.zeros(
        (max_buf, *pixel_values.shape[1:]), dtype=pixel_values.dtype, device=device
    )
    frames[-avail:] = pixel_values
    dropped = torch.zeros((max_buf,), dtype=torch.bool, device=device)
    dropped[: max_buf - avail] = True

    tok_data = tokenizer.encode({"frames": frames, "dropped_frames": dropped, "game": None})
    for k, v in list(tok_data.items()):
        if isinstance(v, torch.Tensor):
            tok_data[k] = v.unsqueeze(0).to(device)
        elif isinstance(v, np.ndarray):
            tok_data[k] = torch.tensor(v, device=device).unsqueeze(0)
        else:
            tok_data[k] = [v]

    use_bf16 = device.type == "cuda"
    with torch.inference_mode():
        with torch.autocast(device_type=device.type, dtype=torch.bfloat16, enabled=use_bf16):
            out = model.get_action(tok_data, old_layout=old_layout)
    return _unpack_raw_actions(out["action_tensor"], old_layout=old_layout)


def main() -> int:
    parser = argparse.ArgumentParser(description="ELARA Mobile Pilot NitroGen 500M CUDA Worker")
    parser.add_argument("--ckpt", required=True, help="Path to ng.pt checkpoint")
    parser.add_argument(
        "--steps", type=int, default=8, help="Flow-matching Euler denoising steps (default 8)"
    )
    args = parser.parse_args()

    model, tokenizer, ckpt_config, horizon, n_buttons, img_size, device = _load_nitrogen_offline(
        args.ckpt, args.steps
    )
    max_buf = int(ckpt_config.modality_cfg.frame_per_sample or 1)
    old_layout = bool(ckpt_config.tokenizer_cfg.old_layout)
    dev_name = torch.cuda.get_device_name(0) if device.type == "cuda" else "CPU"

    obs_buf: deque[torch.Tensor] = deque(maxlen=max_buf)

    # Warm up CUDA kernels before opening socket so first live frame is fast
    dummy = torch.zeros((1, 3, img_size, img_size), dtype=torch.float32, device=device)
    obs_buf.append(dummy)
    for _ in range(2):
        _predict_chunk(model, tokenizer, obs_buf, max_buf, old_layout, device)
    if device.type == "cuda":
        torch.cuda.synchronize()
    obs_buf.clear()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    port = int(srv.getsockname()[1])
    srv.listen(2)
    print(
        f"READY port={port} device={dev_name} horizon={horizon} "
        f"n_buttons={n_buttons} img_size={img_size} steps={model.num_inference_timesteps}",
        flush=True,
    )

    try:
        while True:
            conn, _ = srv.accept()
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            try:
                while True:
                    cmd = struct.unpack("<I", _recv_exact(conn, 4))[0]
                    if cmd == 0:
                        return 0
                    if cmd == 2:
                        obs_buf.clear()
                        conn.sendall(struct.pack("<I", 1))
                        continue
                    raw = _recv_exact(conn, REQ_IMG_BYTES)
                    arr = np.frombuffer(raw, dtype=np.uint8).reshape(IMG_SIZE, IMG_SIZE, 3).copy()
                    # Official SigLIP normalization: (rgb / 255 - 0.5) / 0.5 == rgb * (2/255) - 1
                    t_img = (
                        torch.from_numpy(arr)
                        .to(device=device, dtype=torch.float32)
                        .permute(2, 0, 1)
                        .unsqueeze(0)
                    )
                    t_img = t_img * (2.0 / 255.0) - 1.0
                    if img_size != IMG_SIZE:
                        t_img = torch.nn.functional.interpolate(
                            t_img, size=(img_size, img_size), mode="bilinear", align_corners=False
                        )
                    obs_buf.append(t_img)
                    j_left, btns = _predict_chunk(
                        model, tokenizer, obs_buf, max_buf, old_layout, device
                    )
                    hdr = struct.pack("<II", int(j_left.shape[0]), int(btns.shape[1]))
                    conn.sendall(hdr + j_left.tobytes() + btns.tobytes())
            except EOFError:
                pass
            finally:
                conn.close()
    finally:
        srv.close()


if __name__ == "__main__":
    raise SystemExit(main())
