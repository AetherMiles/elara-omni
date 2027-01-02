"""Unit tests for ELARA Mobile Pilot (scrcpy v5.2 wire protocol, multi-touch & recorder)."""

from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

from elara_omni.mobile_pilot import (
    ALL_PAD_ACTION_ORDER,
    AMOTION_EVENT_ACTION_DOWN,
    AMOTION_EVENT_ACTION_MOVE,
    AMOTION_EVENT_ACTION_UP,
    CTRL_BACK_OR_SCREEN_ON,
    CTRL_INJECT_KEYCODE,
    CTRL_INJECT_TOUCH_EVENT,
    CTRL_SET_DISPLAY_POWER,
    RACING_ACTION_ORDER,
    SC_PACKET_FLAG_CONFIG,
    SC_PACKET_FLAG_KEY_FRAME,
    ConfigPacketMerger,
    DemonstrationRecorder,
    MultiTouchController,
    RacingPadProfile,
    ScrcpyPilotSession,
    default_qq_speed_profile,
    encode_back_or_screen_on,
    encode_display_power,
    encode_keycode_event,
    encode_touch_event,
    float_to_u16fp,
    match_touch_points_to_actions,
    parse_primary_touch_device,
    parse_video_header,
    rotate_touch_norm,
)
from elara_omni.mobile_pilot_brain import (
    MAP_H,
    MAP_W,
    NITROGEN_BUTTON_NAMES,
    POLICY_IMG_H,
    POLICY_IMG_W,
    POLICY_STACK_FRAMES,
    ROAD_H,
    ROAD_W,
    V2_CHUNK_STEPS,
    V2_HIST_STEPS,
    V2_STACK_FRAMES,
    V3_ROAD_HI_H,
    V3_ROAD_HI_W,
    CompactConvPolicy,
    FastBrainController,
    NitrogenPolicyClient,
    SpatialActPolicy,
    V3CudaPolicyClient,
    VisualPerceptionTracker,
    map_nitrogen_gamepad_to_racing,
    preprocess_v3_crops,
)
from elara_omni.tools import ToolRegistry


class TestScrcpyV52Protocol(unittest.TestCase):
    """Verify exact byte-level conformance to Genymobile/scrcpy v5.2 C sources."""

    def test_inject_touch_event_32_bytes_exact(self) -> None:
        pkt = encode_touch_event(
            action=AMOTION_EVENT_ACTION_DOWN,
            pointer_id=102,
            x=850,
            y=348,
            screen_width=960,
            screen_height=432,
            pressure=1.0,
            action_button=0,
            buttons=0,
        )
        self.assertEqual(len(pkt), 32)
        msg_type, action, pid, x, y, w, h, pressure, act_btn, btns = struct.unpack(
            ">BBQiiHHHII", pkt
        )
        self.assertEqual(msg_type, CTRL_INJECT_TOUCH_EVENT)
        self.assertEqual(action, AMOTION_EVENT_ACTION_DOWN)
        self.assertEqual(pid, 102)
        self.assertEqual((x, y, w, h), (850, 348, 960, 432))
        self.assertEqual(pressure, 0xFFFF)
        self.assertEqual((act_btn, btns), (0, 0))

        up_pkt = encode_touch_event(
            action=AMOTION_EVENT_ACTION_UP,
            pointer_id=102,
            x=850,
            y=348,
            screen_width=960,
            screen_height=432,
            pressure=1.0,
        )
        self.assertEqual(len(up_pkt), 32)
        # UP must force pressure = 0
        self.assertEqual(struct.unpack(">H", up_pkt[22:24])[0], 0)

    def test_keycode_and_power_messages(self) -> None:
        key_pkt = encode_keycode_event(action=0, keycode=4, repeat=0, metastate=0)
        self.assertEqual(len(key_pkt), 14)
        self.assertEqual(struct.unpack(">BBIII", key_pkt), (CTRL_INJECT_KEYCODE, 0, 4, 0, 0))

        back_pkt = encode_back_or_screen_on(0)
        self.assertEqual(back_pkt, bytes([CTRL_BACK_OR_SCREEN_ON, 0]))

        pwr_pkt = encode_display_power(True)
        self.assertEqual(pwr_pkt, bytes([CTRL_SET_DISPLAY_POWER, 1]))
        self.assertEqual(float_to_u16fp(0.5), 0x8000)

    def test_parse_v52_session_and_media_headers(self) -> None:
        # Session packet: MSB=1, client_resized=1, 960x432
        session_raw = bytes([0x80, 0x00, 0x00, 0x01]) + struct.pack(">II", 960, 432)
        sh = parse_video_header(session_raw)
        self.assertTrue(sh.is_session)
        self.assertTrue(sh.client_resized)
        self.assertEqual((sh.width, sh.height), (960, 432))

        # Config packet: bit 62 set
        cfg_raw = struct.pack(">QI", SC_PACKET_FLAG_CONFIG, 42)
        ch = parse_video_header(cfg_raw)
        self.assertFalse(ch.is_session)
        self.assertTrue(ch.is_config)
        self.assertFalse(ch.is_keyframe)
        self.assertEqual(ch.pts_us, 0)
        self.assertEqual(ch.packet_size, 42)

        # Keyframe packet: bit 61 set + PTS=16667us
        kf_raw = struct.pack(">QI", SC_PACKET_FLAG_KEY_FRAME | 16667, 12345)
        kh = parse_video_header(kf_raw)
        self.assertFalse(kh.is_session)
        self.assertFalse(kh.is_config)
        self.assertTrue(kh.is_keyframe)
        self.assertEqual(kh.pts_us, 16667)
        self.assertEqual(kh.packet_size, 12345)

    def test_config_packet_merger(self) -> None:
        merger = ConfigPacketMerger()
        self.assertIsNone(merger.merge(b"SPS_PPS", is_config=True, is_keyframe=False))
        # First keyframe gets SPS/PPS prepended
        self.assertEqual(
            merger.merge(b"IDR1", is_config=False, is_keyframe=True),
            b"SPS_PPSIDR1",
        )
        # Regular P-frame passes through untouched
        self.assertEqual(
            merger.merge(b"PFRAME", is_config=False, is_keyframe=False),
            b"PFRAME",
        )
        # Subsequent keyframe gets SPS/PPS prepended again
        self.assertEqual(
            merger.merge(b"IDR2", is_config=False, is_keyframe=True),
            b"SPS_PPSIDR2",
        )
        merger.reset()
        self.assertEqual(merger.merge(b"RAW", is_config=False, is_keyframe=True), b"RAW")


class TestMultiTouchAndRecorder(unittest.TestCase):
    """Verify concurrent multi-finger combos, panic release, and training dataset export."""

    def test_concurrent_three_finger_cww_combo_and_panic_release(self) -> None:
        sent: list[bytes] = []
        prof = default_qq_speed_profile()
        prof.jitter_px = 0
        ctrl = MultiTouchController(
            send_bytes_fn=sent.append,
            get_screen_size_fn=lambda: (960, 432),
            profile=prof,
        )

        # Hold right + drift + nitro simultaneously (3 independent finger pointer_ids)
        self.assertTrue(ctrl.set_action("right", True))
        self.assertFalse(ctrl.set_action("right", True))  # idempotent
        self.assertTrue(ctrl.set_action("drift", True))
        self.assertTrue(ctrl.set_action("nitro", True))
        self.assertEqual(len(sent), 3)

        expected_mask = (
            (1 << RACING_ACTION_ORDER.index("right"))
            | (1 << RACING_ACTION_ORDER.index("drift"))
            | (1 << RACING_ACTION_ORDER.index("nitro"))
        )
        self.assertEqual(ctrl.action_bitmask(), expected_mask)
        self.assertEqual(set(ctrl.active_action_names()), {"right", "drift", "nitro"})

        # Verify distinct pointer IDs were transmitted
        pids = [struct.unpack(">BBQiiHHHII", p)[2] for p in sent]
        self.assertEqual(len(set(pids)), 3)

        # Mouse pass-through move test
        self.assertTrue(ctrl.touch_down(90, 100, 100))
        self.assertTrue(ctrl.touch_move(90, 150, 120))
        move_action = struct.unpack(">BBQiiHHHII", sent[-1])[1]
        self.assertEqual(move_action, AMOTION_EVENT_ACTION_MOVE)

        # Panic release lifts all 4 active fingers cleanly (3 racing + 1 mouse)
        released = ctrl.release_all()
        self.assertEqual(released, 4)
        self.assertEqual(ctrl.action_bitmask(), 0)
        self.assertEqual(ctrl.active_action_names(), [])

    def test_profile_serialization_and_resolution_scaling(self) -> None:
        prof = default_qq_speed_profile()
        restored = RacingPadProfile.from_dict(prof.to_dict())
        self.assertEqual(restored.profile_id, "qq_speed_landscape")
        self.assertEqual(set(restored.buttons.keys()), set(ALL_PAD_ACTION_ORDER))
        px_low = restored.pixel_pos("drift", 960, 432)
        px_hi = restored.pixel_pos("drift", 2400, 1080)
        self.assertGreater(px_hi[0], px_low[0])
        self.assertGreater(px_hi[1], px_low[1])

    def test_demonstration_recorder_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rec = DemonstrationRecorder(
                root_dir=Path(tmp), target_size=(128, 72), max_fps=1000.0
            )
            out_dir = rec.start(label="unit_test_lap")
            frame = np.zeros((144, 256, 3), dtype=np.uint8)
            frame[:, :, 1] = 180
            self.assertTrue(
                rec.push(frame, bitmask=0b000110, active_actions=["right", "drift"], pts_us=1000)
            )
            summary = rec.stop()
            self.assertEqual(summary["frames"], 1)
            self.assertEqual(summary["dropped"], 0)
            lines = (out_dir / "actions.jsonl").read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            row = json.loads(lines[0])
            self.assertEqual(row["mask"], 0b000110)
            self.assertEqual(row["vec"], [0, 1, 1, 0, 0, 0, 0, 0])
            self.assertTrue((out_dir / row["file"]).is_file())
            meta = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["frames"], 1)

    def test_elara_plugin_registers_mobile_pilot_tools(self) -> None:
        reg = ToolRegistry()
        loaded = reg.load_plugins()
        self.assertIn("mobile_pilot_bridge", loaded)
        for name in (
            "mobile_pilot_status",
            "mobile_pilot_launch_console",
            "mobile_pilot_train_policy",
            "mobile_pilot_snapshot",
            "mobile_pilot_tap",
        ):
            self.assertIn(name, reg._tools)


class TestFastBrainVisionAndPolicy(unittest.TestCase):
    """Verify 60Hz pure-vision perception, assist/cruise modes, and DAgger policy override."""

    @staticmethod
    def _make_road_frame(
        road_center_nx: float = 0.50,
        *,
        mini_boost_glow: bool = False,
        nitro_glow: bool = False,
    ) -> np.ndarray:
        h, w = 440, 960
        # Bright saturated blue-orange guardrails outside the road
        rgb = np.full((h, w, 3), (35, 130, 235), dtype=np.uint8)
        cx = int(round(road_center_nx * w))
        half_w = int(0.18 * w)
        x0, x1 = max(0, cx - half_w), min(w, cx + half_w)
        # Neutral gray asphalt corridor
        rgb[int(h * 0.30) : int(h * 0.65), x0:x1] = (76, 82, 92)
        # Road reference patch ahead of car hood matches asphalt
        rgb[int(h * 0.50) : int(h * 0.58), int(w * 0.43) : int(w * 0.57)] = (76, 82, 92)

        prof = default_qq_speed_profile()
        if mini_boost_glow:
            mx, my = prof.pixel_pos("mini_boost", w, h)
            rgb[my - 18 : my + 18, mx - 18 : mx + 18] = (255, 175, 25)
        if nitro_glow:
            nx, ny = prof.pixel_pos("nitro", w, h)
            rgb[ny - 18 : ny + 18, nx - 18 : nx + 18] = (255, 110, 15)
        return rgb

    def test_vision_detects_right_offset_boost_glow_and_stuck_reset(self) -> None:
        prof = default_qq_speed_profile()
        tracker = VisualPerceptionTracker()
        # Road shifted clearly right -> positive steering error
        frame = self._make_road_frame(0.64, mini_boost_glow=True, nitro_glow=True)
        vis = tracker.analyze(frame, prof, now=1.0)
        self.assertGreater(vis.steering_error, 0.15)
        self.assertTrue(vis.mini_boost_ready)
        self.assertTrue(vis.nitro_ready)

        # Repeated identical static frame triggers stuck recovery after 2.6s
        sent: list[bytes] = []
        ctrl = MultiTouchController(
            send_bytes_fn=sent.append,
            get_screen_size_fn=lambda: (960, 440),
            profile=prof,
        )
        brain = FastBrainController(models_dir=Path(tempfile.gettempdir()) / "no_models_here")
        brain.set_mode("vision_auto", ctrl)
        brain.step(frame, prof, ctrl, now=10.0)
        brain.step(frame, prof, ctrl, now=10.1)
        dec = brain.step(frame, prof, ctrl, now=13.0)
        self.assertTrue(dec.desired_actions.get("reset"))

    def test_assist_mode_fires_mini_boost_and_dagger_human_override(self) -> None:
        prof = default_qq_speed_profile()
        prof.jitter_px = 0
        sent: list[bytes] = []
        ctrl = MultiTouchController(
            send_bytes_fn=sent.append,
            get_screen_size_fn=lambda: (960, 440),
            profile=prof,
        )
        with tempfile.TemporaryDirectory() as tmp:
            # Synthesize deterministic CompactConvPolicy weights predicting right=high, left=low
            rng = np.random.default_rng(7)
            weights = {
                "conv1.weight": rng.normal(0, 0.05, (24, 3 * POLICY_STACK_FRAMES, 3, 3)).astype(
                    np.float32
                ),
                "conv1.bias": np.zeros(24, dtype=np.float32),
                "conv2.weight": rng.normal(0, 0.05, (48, 24, 3, 3)).astype(np.float32),
                "conv2.bias": np.zeros(48, dtype=np.float32),
                "conv3.weight": rng.normal(0, 0.05, (64, 48, 3, 3)).astype(np.float32),
                "conv3.bias": np.zeros(64, dtype=np.float32),
                "fc1.weight": rng.normal(0, 0.05, (64, 128)).astype(np.float32),
                "fc1.bias": np.zeros(64, dtype=np.float32),
                "fc2.weight": np.zeros((len(RACING_ACTION_ORDER), 64), dtype=np.float32),
                "fc2.bias": np.array(
                    [2.0, 4.0, -3.0, -3.0, -3.0, -3.0, -3.0, -3.0], dtype=np.float32
                ),
            }
            npz_path = Path(tmp) / "policy_latest.npz"
            np.savez(npz_path, **weights)
            pol = CompactConvPolicy.load(npz_path)
            probs = pol.predict_probs(
                np.zeros((3 * POLICY_STACK_FRAMES, POLICY_IMG_H, POLICY_IMG_W), dtype=np.float32)
            )
            self.assertEqual(probs.shape, (len(RACING_ACTION_ORDER),))
            self.assertGreater(float(probs[1]), 0.95)

            brain = FastBrainController(models_dir=Path(tmp))
            brain.set_mode("policy_auto", ctrl)
            frame = self._make_road_frame(0.50)
            dec = brain.step(frame, prof, ctrl, now=20.0)
            # Mutual exclusion: right beats left even though both logits > 0
            self.assertTrue(dec.desired_actions["right"])
            self.assertFalse(dec.desired_actions["left"])
            self.assertEqual(brain.current_record_source(), "ai_policy_auto")

            # Human presses left to correct AI -> 0ms override & DAgger tag
            brain.set_human_action("left", True, ctrl)
            self.assertEqual(brain.current_record_source(), "human_correction")
            dec2 = brain.step(frame, prof, ctrl, now=20.02)
            self.assertTrue(dec2.human_override)
            self.assertIn("left", ctrl.active_action_names())
            brain.clear_all_inputs(ctrl)
            self.assertEqual(ctrl.active_action_names(), [])

    def test_phone_touch_device_selection_rotation_and_ecu_nitro2_matching(self) -> None:
        sample_pl = (
            "add device 3: /dev/input/event8\n"
            '  name:     "Xiaomi_Touch_Input_0"\n'
            "  ABS (0003): ABS_MT_POSITION_X : value 0, min 0, max 119999\n"
            "              ABS_MT_POSITION_Y : value 0, min 0, max 260799\n"
            "  input props:\n    INPUT_PROP_DIRECT\n"
            "add device 5: /dev/input/event6\n"
            '  name:     "Xiaomi_Touch_Input_1"\n'
            "  ABS (0003): ABS_MT_POSITION_X : value 0, min 0, max 97599\n"
            "              ABS_MT_POSITION_Y : value 0, min 0, max 59599\n"
            "  input props:\n    INPUT_PROP_DIRECT\n"
        )
        # Must select main front display (event8) over smaller rear display (event6)
        self.assertEqual(
            parse_primary_touch_device(sample_pl), ("/dev/input/event8", 119999, 260799)
        )
        # ROTATION_90 maps raw (rx=0.2, ry=0.8) -> landscape (nx=0.8, ny=0.8)
        nx, ny = rotate_touch_norm(0.2, 0.8, rotation=1)
        self.assertAlmostEqual(nx, 0.8, places=4)
        self.assertAlmostEqual(ny, 0.8, places=4)
        # Match real thumb points on nitro2 & ecu buttons
        prof = default_qq_speed_profile()
        hits = match_touch_points_to_actions(
            [(prof.buttons["nitro2"].nx, prof.buttons["nitro2"].ny),
             (prof.buttons["ecu"].nx, prof.buttons["ecu"].ny)],
            prof,
        )
        self.assertEqual(hits, {"nitro2", "ecu"})

    def test_mobile_pilot_api_and_omni_ui_wiring(self) -> None:
        from elara_omni.config import PROJECT_ROOT
        from elara_omni.mobile_pilot_api import (
            build_clean_subprocess_env,
            get_mobile_pilot_status,
            is_pid_alive,
        )

        env = build_clean_subprocess_env()
        self.assertEqual(env.get("PYTHONUTF8"), "1")
        self.assertNotIn("__PYVENV_LAUNCHER__", env)
        self.assertFalse(is_pid_alive(0))

        st = get_mobile_pilot_status()
        self.assertTrue(st["ok"])
        self.assertIn("training", st)
        self.assertIn("policy", st)
        self.assertIn("recordings", st)

        html = (PROJECT_ROOT / "elara_omni" / "web" / "index.html").read_text(encoding="utf-8")
        srv = (PROJECT_ROOT / "elara_omni" / "server.py").read_text(encoding="utf-8")
        plugin_src = (
            PROJECT_ROOT / "elara_omni" / "modules" / "mobile_pilot" / "plugin.py"
        ).read_text(encoding="utf-8")
        self.assertIn('id="view-pilot"', html)
        self.assertIn('id="mp-prog-fill"', html)
        self.assertIn("/mobile_pilot_ui.js", srv)
        self.assertIn("/api/mobile-pilot/progress", plugin_src)
        self.assertNotIn("/api/mobile-pilot/progress", srv)

    def test_v2_spatial_act_chunk_policy_and_hybrid_boost_fusion(self) -> None:
        n_act = len(RACING_ACTION_ORDER)
        rng = np.random.default_rng(19)
        flat_dim = 32 * 3 * 6 + 16 * 3 * 6 + V2_HIST_STEPS * n_act
        weights = {
            "road_conv1.weight": rng.normal(0, 0.03, (24, 3 * V2_STACK_FRAMES + 2, 3, 3)).astype(
                np.float32
            ),
            "road_conv1.bias": np.zeros(24, dtype=np.float32),
            "road_conv2.weight": rng.normal(0, 0.03, (36, 24, 3, 3)).astype(np.float32),
            "road_conv2.bias": np.zeros(36, dtype=np.float32),
            "road_conv3.weight": rng.normal(0, 0.03, (48, 36, 3, 3)).astype(np.float32),
            "road_conv3.bias": np.zeros(48, dtype=np.float32),
            "road_conv4.weight": rng.normal(0, 0.03, (32, 48, 3, 3)).astype(np.float32),
            "road_conv4.bias": np.zeros(32, dtype=np.float32),
            "map_conv1.weight": rng.normal(0, 0.03, (16, 6, 3, 3)).astype(np.float32),
            "map_conv1.bias": np.zeros(16, dtype=np.float32),
            "map_conv2.weight": rng.normal(0, 0.03, (24, 16, 3, 3)).astype(np.float32),
            "map_conv2.bias": np.zeros(24, dtype=np.float32),
            "map_conv3.weight": rng.normal(0, 0.03, (16, 24, 3, 3)).astype(np.float32),
            "map_conv3.bias": np.zeros(16, dtype=np.float32),
            "fc1.weight": rng.normal(0, 0.02, (192, flat_dim)).astype(np.float32),
            "fc1.bias": np.zeros(192, dtype=np.float32),
            "fc2.weight": rng.normal(0, 0.02, (96, 192)).astype(np.float32),
            "fc2.bias": np.zeros(96, dtype=np.float32),
            "fc3.weight": np.zeros((V2_CHUNK_STEPS * n_act, 96), dtype=np.float32),
            # Predict left=high, drift=high across all 6 chunk steps
            "fc3.bias": np.tile(
                np.array([3.5, -3.5, 3.0, -3.5, -3.5, -3.5, -3.5, -3.5], dtype=np.float32),
                V2_CHUNK_STEPS,
            ),
        }
        with tempfile.TemporaryDirectory() as tmp:
            npz_path = Path(tmp) / "policy_latest.npz"
            np.savez(npz_path, **weights)
            pol = SpatialActPolicy.load(npz_path)
            chunk = pol.predict_chunk_probs(
                np.zeros((3 * V2_STACK_FRAMES + 2, ROAD_H, ROAD_W), dtype=np.float32),
                np.zeros((6, MAP_H, MAP_W), dtype=np.float32),
                np.zeros((V2_HIST_STEPS * n_act,), dtype=np.float32),
            )
            self.assertEqual(chunk.shape, (V2_CHUNK_STEPS, n_act))
            self.assertGreater(float(chunk[0, 0]), 0.90)
            self.assertGreater(float(chunk[0, 2]), 0.90)

            prof = default_qq_speed_profile()
            prof.jitter_px = 0
            sent: list[bytes] = []
            ctrl = MultiTouchController(
                send_bytes_fn=sent.append,
                get_screen_size_fn=lambda: (960, 440),
                profile=prof,
            )
            brain = FastBrainController(models_dir=Path(tmp))
            self.assertIsInstance(brain.policy, SpatialActPolicy)
            brain.set_mode("policy_auto", ctrl)
            # Frame with glowing electric-cyan mini_boost -> hybrid_boost fuses mini_boost!
            frame = self._make_road_frame(0.50, mini_boost_glow=True)
            dec = brain.step(frame, prof, ctrl, now=30.0)
            self.assertTrue(dec.desired_actions["left"])
            self.assertTrue(dec.desired_actions["drift"])
            self.assertTrue(dec.desired_actions["mini_boost"])
            self.assertIn("V2空间ACT", dec.note)

    def test_v3_control_size_lock_crops_and_43ms_cadence_sync(self) -> None:
        # 1. Control screen size must stay locked to scrcpy session header even if video differs
        sess = ScrcpyPilotSession()
        sess.control_width, sess.control_height = 960, 440
        sess.video_width, sess.video_height = 440, 960  # simulated stale portrait frame
        self.assertEqual(sess.control_screen_size(), (960, 440))

        # 2. V3 crop shapes and value ranges
        frame = self._make_road_frame(0.50, mini_boost_glow=True)
        r_hi, r_lo, m_chw = preprocess_v3_crops(frame)
        self.assertEqual(r_hi.shape, (3, V3_ROAD_HI_H, V3_ROAD_HI_W))
        self.assertEqual(r_lo.shape, (3, ROAD_H, ROAD_W))
        self.assertEqual(m_chw.shape, (3, MAP_H, MAP_W))
        self.assertGreaterEqual(float(r_hi.min()), 0.0)
        self.assertLessEqual(float(r_hi.max()), 1.0)

        # 3. Strict 43ms neural cadence sync & V3 pure-vision client path
        class _DummyV3Client(V3CudaPolicyClient):
            def __init__(self) -> None:
                super().__init__(Path("dummy_v3.pt"), meta={"thresholds": [0.46] * 8})
                self.calls = 0

            def predict_chunk_probs(
                self, road_hi: np.ndarray, motion_8: np.ndarray, map_6: np.ndarray
            ) -> np.ndarray:
                self.calls += 1
                self.assert_shapes = (road_hi.shape, motion_8.shape, map_6.shape)
                out = np.full((V2_CHUNK_STEPS, len(RACING_ACTION_ORDER)), 0.05, dtype=np.float32)
                out[:, 1] = 0.92  # right
                out[:, 2] = 0.88  # drift
                return out

            def close(self) -> None:
                pass

        prof = default_qq_speed_profile()
        prof.jitter_px = 0
        sent: list[bytes] = []
        ctrl = MultiTouchController(
            send_bytes_fn=sent.append,
            get_screen_size_fn=lambda: (960, 440),
            profile=prof,
        )
        dummy = _DummyV3Client()
        brain = FastBrainController(models_dir=Path(tempfile.gettempdir()) / "no_models_v3")
        brain.policy = dummy
        brain.set_mode("policy_auto", ctrl)

        # Frame 1 at t=100.000 -> runs neural inference (call #1)
        d1 = brain.step(frame, prof, ctrl, now=100.000)
        self.assertEqual(dummy.calls, 1)
        self.assertEqual(
            dummy.assert_shapes,
            ((3, V3_ROAD_HI_H, V3_ROAD_HI_W), (8, ROAD_H, ROAD_W), (6, MAP_H, MAP_W)),
        )
        self.assertTrue(d1.desired_actions["right"])
        self.assertTrue(d1.desired_actions["drift"])
        self.assertIn("V3预训练纯视觉ACT", d1.note)

        # Frame 2 at t=100.016 (+16ms) -> MUST reuse cached neural probs (still 1 call!)
        d2 = brain.step(frame, prof, ctrl, now=100.016)
        self.assertEqual(dummy.calls, 1)
        self.assertTrue(d2.desired_actions["right"])

        # Frame 3 at t=100.044 (+44ms) -> triggers call #2 cleanly at ~23Hz cadence
        brain.step(frame, prof, ctrl, now=100.044)
        self.assertEqual(dummy.calls, 2)
        brain.close()

    def test_nitrogen_gamepad_mapping_and_async_controller_fusion(self) -> None:
        # Left stick sharp left + EAST (drift) -> left + drift
        btns = np.zeros(len(NITROGEN_BUTTON_NAMES), dtype=np.float32)
        btns[NITROGEN_BUTTON_NAMES.index("EAST")] = 0.85
        desired, probs = map_nitrogen_gamepad_to_racing(
            np.array([-0.75, 0.0], dtype=np.float32), btns
        )
        self.assertTrue(desired["left"])
        self.assertFalse(desired["right"])
        self.assertTrue(desired["drift"])
        self.assertGreaterEqual(probs["left"], 0.7)

        # Mock NitrogenPolicyClient inside FastBrainController with hybrid_boost fusion
        class _DummyNitro(NitrogenPolicyClient):
            def start(self) -> None:
                self._ready = True

            def submit_frame(self, _rgb: np.ndarray) -> None:
                pass

            def latest_step(self, _now: float) -> tuple[np.ndarray, np.ndarray, float]:
                b = np.zeros(len(NITROGEN_BUTTON_NAMES), dtype=np.float32)
                return np.array([0.65, 0.0], dtype=np.float32), b, 28.5

            def close(self) -> None:
                pass

        prof = default_qq_speed_profile()
        prof.jitter_px = 0
        sent: list[bytes] = []
        ctrl = MultiTouchController(
            send_bytes_fn=sent.append,
            get_screen_size_fn=lambda: (960, 440),
            profile=prof,
        )
        brain = FastBrainController(models_dir=Path(tempfile.gettempdir()) / "no_models_ng")
        brain.nitrogen = _DummyNitro()
        brain.set_mode("nitrogen_auto", ctrl)
        frame = self._make_road_frame(0.50, mini_boost_glow=True)
        dec = brain.step(frame, prof, ctrl, now=50.0)
        self.assertEqual(dec.mode, "nitrogen_auto")
        self.assertTrue(dec.desired_actions["right"])
        self.assertTrue(dec.desired_actions["drift"])
        self.assertTrue(dec.desired_actions["mini_boost"])
        self.assertIn("NitroGen500M", dec.note)
        brain.close()


if __name__ == "__main__":
    unittest.main()
