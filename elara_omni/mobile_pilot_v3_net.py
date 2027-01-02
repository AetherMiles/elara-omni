"""V3 Pure-Vision Pretrained Spatial-ACT PyTorch Architecture.

Shared by both `scripts/train_mobile_pilot.py` and `scripts/mobile_pilot_gpu_worker.py`.
Eliminates Causal Confusion completely (`ZERO action_history` input!) and leverages
ImageNet-pretrained `MobileNetV3-Small` spatial feature maps `(576, 3, 6)` alongside a
temporal motion-difference branch and a dedicated minimap/turn-sign look-ahead branch.
"""

from __future__ import annotations

import torch  # type: ignore[import-not-found]
from torch import nn  # type: ignore[import-not-found]

V3_ROAD_HI_W = 192
V3_ROAD_HI_H = 96
V3_MOTION_W = 96
V3_MOTION_H = 48
V3_MAP_W = 48
V3_MAP_H = 24
V3_CHUNK_STEPS = 6
V3_LEAD_STEPS = 1
V3_TIME_STEP_MS = 43.0  # Synchronized 1:1 with ~23Hz recorded frame spacing


class PretrainedSpatialActNet(nn.Module):
    """Pure-vision dual-resolution + minimap + motion-diff ACT policy (zero history)."""

    def __init__(self, n_actions: int = 8, *, pretrained: bool = True) -> None:
        super().__init__()
        import torchvision.models as tv_models  # type: ignore[import-not-found]

        self.n_actions = n_actions
        weights = tv_models.MobileNet_V3_Small_Weights.DEFAULT if pretrained else None
        backbone = tv_models.mobilenet_v3_small(weights=weights)
        self.backbone = backbone.features  # (B, 3, 96, 192) -> (B, 576, 3, 6)
        self.road_proj = nn.Conv2d(576, 48, kernel_size=1)  # -> (B, 48, 3, 6) = 864

        # Motion-difference + CoordConv branch: (B, 8, 48, 96) -> (B, 16, 3, 6) = 288
        self.mot_conv1 = nn.Conv2d(8, 16, 3, stride=2, padding=1)
        self.mot_conv2 = nn.Conv2d(16, 24, 3, stride=2, padding=1)
        self.mot_conv3 = nn.Conv2d(24, 24, 3, stride=2, padding=1)
        self.mot_conv4 = nn.Conv2d(24, 16, 3, stride=2, padding=1)

        # Minimap + turn-sign branch: (B, 6, 24, 48) -> (B, 16, 3, 6) = 288
        self.map_conv1 = nn.Conv2d(6, 16, 3, stride=2, padding=1)
        self.map_conv2 = nn.Conv2d(16, 24, 3, stride=2, padding=1)
        self.map_conv3 = nn.Conv2d(24, 16, 3, stride=2, padding=1)

        flat_dim = 48 * 3 * 6 + 16 * 3 * 6 + 16 * 3 * 6  # 1440
        self.norm = nn.LayerNorm(flat_dim)
        self.fc1 = nn.Linear(flat_dim, 256)
        self.drop1 = nn.Dropout(0.35)
        self.fc2 = nn.Linear(256, 128)
        self.drop2 = nn.Dropout(0.20)
        self.fc3 = nn.Linear(128, V3_CHUNK_STEPS * n_actions)

        self.register_buffer(
            "img_mean", torch.tensor([0.485, 0.456, 0.406], dtype=torch.float32).view(1, 3, 1, 1)
        )
        self.register_buffer(
            "img_std", torch.tensor([0.229, 0.224, 0.225], dtype=torch.float32).view(1, 3, 1, 1)
        )

    def set_early_backbone_frozen(self, frozen: bool) -> None:
        """Freeze early low-level edge layers (0..5) during warmup epochs."""
        for idx, child in enumerate(self.backbone.children()):
            if idx <= 5:
                for p in child.parameters():
                    p.requires_grad = not frozen

    def forward(
        self, road_hi: torch.Tensor, motion_8: torch.Tensor, map_6: torch.Tensor
    ) -> torch.Tensor:
        mean_t: torch.Tensor = self.img_mean  # type: ignore[assignment]
        std_t: torch.Tensor = self.img_std  # type: ignore[assignment]
        x_norm = (road_hi - mean_t) / std_t
        xr = torch.relu(self.road_proj(self.backbone(x_norm)))

        xm_mot = torch.relu(self.mot_conv1(motion_8))
        xm_mot = torch.relu(self.mot_conv2(xm_mot))
        xm_mot = torch.relu(self.mot_conv3(xm_mot))
        xm_mot = torch.relu(self.mot_conv4(xm_mot))

        xm_map = torch.relu(self.map_conv1(map_6))
        xm_map = torch.relu(self.map_conv2(xm_map))
        xm_map = torch.relu(self.map_conv3(xm_map))

        feat = self.norm(torch.cat([xr.flatten(1), xm_mot.flatten(1), xm_map.flatten(1)], dim=1))
        h = self.drop1(torch.relu(self.fc1(feat)))
        h = self.drop2(torch.relu(self.fc2(h)))
        return self.fc3(h).view(-1, V3_CHUNK_STEPS, self.n_actions)
