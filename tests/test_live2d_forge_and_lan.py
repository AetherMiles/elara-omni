"""Unit tests for Single-Image Live2D Forge, Close-up Head Icons, LAN Doctor & Multi-Mirror OTA."""

from __future__ import annotations

import base64
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

from elara_omni.apk_relay import OTA_MIRROR_PREFIXES, _mirror_candidates, diagnose_lan_connectivity
from elara_omni.avatars import AvatarHub
from elara_omni.live2d_forge import (
    export_rig2d_zip,
    forge_rig2d_from_image,
    make_headshot_icon,
    update_rig2d_config,
)


def _make_sample_character_png() -> bytes:
    """Create a synthetic full-body standing anime character on a soft studio gradient."""
    w, h = 420, 560
    im = Image.new("RGB", (w, h), (235, 241, 252))
    draw = ImageDraw.Draw(im)
    # Soft gradient backdrop
    for y in range(h):
        c = int(232 + (y / h) * 18)
        draw.line([(0, y), (w, y)], fill=(c - 8, c - 2, min(255, c + 6)))
    # Hair back
    draw.ellipse([140, 42, 280, 230], fill=(54, 62, 108))
    # Head / face
    draw.ellipse([162, 54, 258, 154], fill=(252, 224, 206))
    # Eyes & mouth
    draw.ellipse([182, 95, 198, 112], fill=(72, 92, 186))
    draw.ellipse([222, 95, 238, 112], fill=(72, 92, 186))
    draw.line([(202, 130), (218, 130)], fill=(198, 112, 118), width=3)
    # Torso & coat
    draw.rectangle([152, 158, 268, 320], fill=(246, 248, 252))
    # Arms
    draw.rectangle([118, 165, 152, 310], fill=(214, 224, 242))
    draw.rectangle([268, 165, 302, 310], fill=(214, 224, 242))
    # Skirt & legs
    draw.polygon([(152, 320), (268, 320), (294, 435), (126, 435)], fill=(68, 86, 146))
    draw.rectangle([172, 435, 198, 535], fill=(82, 92, 116))
    draw.rectangle([222, 435, 248, 535], fill=(82, 92, 116))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class Live2DForgeAndLanTests(unittest.TestCase):
    def test_single_image_forge_splits_10_layers_builds_fk_bones_and_exports_zip(self) -> None:
        raw = _make_sample_character_png()
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td) / "rig"
            rig = forge_rig2d_from_image(raw, rdir, framing="auto")
            self.assertEqual(rig["schema"], "elara-rig2d/1.0")
            self.assertEqual(len(rig["layers"]), 10)
            self.assertGreaterEqual(len(rig["bones"]), 12)
            self.assertTrue((rdir / "rig.json").is_file())
            self.assertTrue((rdir / "character.png").is_file())
            self.assertTrue((rdir / "icon.jpg").is_file())

            # Every layer PNG must exist and share exact canvas dimensions
            for ly in rig["layers"]:
                lp = rdir / ly["file"]
                self.assertTrue(lp.is_file(), f"Missing layer {ly['file']}")
                with Image.open(lp) as lim:
                    self.assertEqual(lim.size, (rig["width"], rig["height"]))
                    self.assertEqual(lim.mode, "RGBA")

            # Verify bone editing & layer visibility persistence
            updated = update_rig2d_config(
                rdir,
                bones=[{"id": "head", "pivot": [0.51, 0.24], "stiffness": 24.5}],
                layer_visibility={"hair_front": False},
                params={"ParamAngleX": 12.5},
            )
            head_b = next(b for b in updated["bones"] if b["id"] == "head")
            self.assertEqual(head_b["pivot"], [0.51, 0.24])
            hf = next(ly for ly in updated["layers"] if ly["id"] == "hair_front")
            self.assertFalse(hf["visible"])
            self.assertEqual(updated["params"]["ParamAngleX"], 12.5)

            # Verify export zip integrity
            zbytes = export_rig2d_zip(rdir)
            self.assertTrue(zbytes.startswith(b"PK"))
            with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
                names = set(zf.namelist())
                self.assertIn("rig.json", names)
                self.assertIn("character.png", names)
                self.assertIn("layers/head_face.png", names)
                self.assertIn("layers/hair_front.png", names)

    def test_headshot_icon_is_crisp_384_square_and_avatar_hub_auto_forge(self) -> None:
        raw = _make_sample_character_png()
        ico_bytes = make_headshot_icon(Image.open(io.BytesIO(raw)))
        with Image.open(io.BytesIO(ico_bytes)) as ico:
            self.assertEqual(ico.size, (384, 384))
            self.assertEqual(ico.mode, "RGB")

        with tempfile.TemporaryDirectory() as td:
            hub = AvatarHub(avatars_dir=Path(td))
            b64 = "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
            created = hub.create_avatar(
                name="琉璃测试",
                portrait_b64=b64,
                auto_forge_rig2d=True,
                make_active=False,
            )
            self.assertTrue(created["has_rig2d"])
            self.assertEqual(created["rig2d_layers_count"], 10)
            self.assertIn("/icon", created["icon_url"])

            # Path traversal guard on rig2d asset reader
            bad_bytes, _ = hub.read_rig2d_asset(created["id"], "../rig.json")
            self.assertEqual(bad_bytes, b"")
            good_bytes, mime = hub.read_rig2d_asset(created["id"], "rig.json")
            self.assertGreater(len(good_bytes), 200)
            self.assertIn("application/json", mime)

            # Builtin icon endpoint resolves crisp headshot
            b_ico, b_mime = hub.read_icon("builtin_elara")
            self.assertGreater(len(b_ico), 2000)
            self.assertEqual(b_mime, "image/jpeg")

    def test_ota_mirror_candidates_and_lan_diagnostics(self) -> None:
        gh_url = "https://github.com/AetherMiles/elara-omni/releases/latest/download/latest.json"
        cands = _mirror_candidates(gh_url)
        self.assertEqual(cands[0], gh_url)
        self.assertTrue(any(c.startswith("https://gh-proxy.com/") for c in cands))
        self.assertFalse(any("ghfast.top" in c for c in OTA_MIRROR_PREFIXES))

        diag = diagnose_lan_connectivity(http_port=8765, udp_port=8769)
        self.assertEqual(diag["http_port"], 8765)
        self.assertTrue(bool(diag["lan_ip"]))
        self.assertIsInstance(diag["issues"], list)
        self.assertIsInstance(diag["firewall_allowed"], bool)


if __name__ == "__main__":
    unittest.main()
