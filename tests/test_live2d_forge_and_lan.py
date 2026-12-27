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
    LAYER_SLOTS,
    export_rig2d_zip,
    forge_rig2d_from_image,
    import_multilayer_zip,
    make_headshot_icon,
    match_slot_from_filename,
    replace_rig2d_layer,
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


def _make_transparent_layer_png(
    color: tuple[int, int, int, int], box: tuple[int, int, int, int]
) -> bytes:
    im = Image.new("RGBA", (320, 420), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    draw.ellipse(box, fill=color)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class Live2DForgeAndLanTests(unittest.TestCase):
    def test_single_image_forge_builds_seamless_lbs_mesh_fk_bones_and_exports_zip(self) -> None:
        raw = _make_sample_character_png()
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td) / "rig"
            rig = forge_rig2d_from_image(raw, rdir, framing="auto")
            self.assertEqual(rig["schema"], "elara-rig2d/2.0")
            self.assertEqual(rig["render_mode"], "single_mesh")
            self.assertEqual(rig["base_image"], "character.png")
            self.assertEqual(len(rig["layers"]), len(LAYER_SLOTS))
            self.assertEqual(rig["uploaded_layers_count"], 0)
            self.assertGreaterEqual(len(rig["bones"]), 12)
            self.assertTrue((rdir / "rig.json").is_file())
            self.assertTrue((rdir / "character.png").is_file())
            self.assertTrue((rdir / "icon.jpg").is_file())

            with Image.open(rdir / "character.png") as cim:
                self.assertEqual(cim.size, (rig["width"], rig["height"]))
                self.assertEqual(cim.mode, "RGBA")

            # Verify bone editing, layer visibility & mode persistence
            updated = update_rig2d_config(
                rdir,
                bones=[{"id": "head", "pivot": [0.51, 0.24], "stiffness": 24.5}],
                layer_visibility={"hair_front": False},
                params={"ParamAngleX": 12.5},
                render_mode="single_mesh",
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
                self.assertIn("icon.jpg", names)

    def test_multilayer_slot_matching_per_slot_upload_and_zip_import(self) -> None:
        # Both canonical EN filenames and Chinese aliases match accurately
        self.assertEqual(match_slot_from_filename("01_hair_back.png"), "hair_back")
        self.assertEqual(match_slot_from_filename("layers/后发.png"), "hair_back")
        self.assertEqual(match_slot_from_filename("08_eyes_iris.png"), "eyes_iris")
        self.assertEqual(match_slot_from_filename("瞳孔.png"), "eyes_iris")
        self.assertEqual(match_slot_from_filename("刘海.png"), "hair_front")
        self.assertEqual(match_slot_from_filename("10_mouth.png"), "mouth")

        hair_b = _make_transparent_layer_png((65, 75, 130, 255), (80, 30, 240, 240))
        body_b = _make_transparent_layer_png((235, 240, 250, 255), (90, 140, 230, 380))
        face_b = _make_transparent_layer_png((252, 224, 206, 255), (110, 40, 210, 145))
        iris_b = _make_transparent_layer_png((55, 85, 210, 255), (135, 78, 185, 102))

        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td) / "rig_multi"
            # Step 1: Per-slot upload upgrades from single_mesh -> multi_layer once >=2 layers exist
            r1 = replace_rig2d_layer(rdir, "hair_back", hair_b)
            self.assertEqual(r1["uploaded_layers_count"], 1)
            self.assertEqual(r1["render_mode"], "single_mesh")

            r2 = replace_rig2d_layer(rdir, "head_face", face_b)
            self.assertEqual(r2["uploaded_layers_count"], 2)
            self.assertEqual(r2["render_mode"], "multi_layer")
            self.assertTrue((rdir / "layers" / "hair_back.png").is_file())
            self.assertTrue((rdir / "layers" / "head_face.png").is_file())

            # Step 2: Bulk multi-layer .zip import aligns all layers & builds FK bones
            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w") as zf:
                zf.writestr("01_hair_back.png", hair_b)
                zf.writestr("02_body_clothes.png", body_b)
                zf.writestr("脸部.png", face_b)
                zf.writestr("瞳孔.png", iris_b)
            rdir2 = Path(td) / "rig_zip"
            rz = import_multilayer_zip(rdir2, zbuf.getvalue())
            self.assertEqual(rz["render_mode"], "multi_layer")
            self.assertEqual(rz["uploaded_layers_count"], 4)
            self.assertIn("eyes_iris", rz["matched_slots"])
            self.assertTrue((rdir2 / "character.png").is_file())
            self.assertTrue((rdir2 / "layers" / "eyes_iris.png").is_file())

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
            self.assertEqual(created["rig2d_mode"], "single_mesh")
            self.assertEqual(created["rig2d_layers_count"], len(LAYER_SLOTS))
            self.assertIn("/icon", created["icon_url"])

            # Upload 2 layers through AvatarHub service API -> transitions to multi_layer
            face_b64 = "data:image/png;base64," + base64.b64encode(
                _make_transparent_layer_png((252, 224, 206, 255), (110, 40, 210, 145))
            ).decode("ascii")
            body_b64 = "data:image/png;base64," + base64.b64encode(
                _make_transparent_layer_png((235, 240, 250, 255), (90, 140, 230, 380))
            ).decode("ascii")
            hub.upload_rig2d_layer(created["id"], "head_face", face_b64)
            rig_after = hub.upload_rig2d_layer(created["id"], "body_clothes", body_b64)
            self.assertEqual(rig_after["render_mode"], "multi_layer")
            self.assertEqual(rig_after["uploaded_layers_count"], 2)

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

            # Dedicated Q-version icon upload replaces icon for any avatar (with cache-buster ?v=)
            q_bytes = _make_transparent_layer_png((120, 140, 240, 255), (40, 40, 280, 280))
            q_b64 = "data:image/png;base64," + base64.b64encode(q_bytes).decode("ascii")
            updated_av = hub.set_custom_icon(created["id"], q_b64)
            self.assertIn("/icon?v=", updated_av["icon_url"])
            new_ico, new_mime = hub.read_icon(created["id"])
            self.assertEqual(new_mime, "image/jpeg")
            with Image.open(io.BytesIO(new_ico)) as nim:
                self.assertEqual(nim.size, (384, 384))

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
