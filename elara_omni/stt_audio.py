"""Offline & cloud-fallback speech-to-text decoding for ELARA Omni."""

from __future__ import annotations

import base64
import io
import json
import secrets
import shutil
import subprocess
import tempfile
import threading
import urllib.request
import wave
from pathlib import Path
from typing import Any

_STT_LOCK = threading.Lock()
_STT_MODEL: Any = None


def _find_ffmpeg_bin() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for pat in (
        Path.home() / "AppData/Local/Microsoft/WinGet/Packages",
        Path("C:/ffmpeg/bin"),
    ):
        if pat.is_dir():
            for cand in pat.rglob("ffmpeg.exe"):
                return str(cand)
    return ""


def _decode_audio_to_f32_16k(raw: bytes, tmp_path: Path) -> Any:
    """Decode WAV/WebM/Opus/MP3/M4A into 16kHz mono float32 numpy array (bypasses PyAV 19 bug)."""
    import numpy as np

    # Fast path 1: standard uncompressed PCM WAV decoded in pure Python (~1 ms)
    if len(raw) >= 44 and raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        try:
            with wave.open(io.BytesIO(raw), "rb") as wf:
                if wf.getcomptype() == "NONE" and wf.getsampwidth() == 2:
                    nch = max(1, wf.getnchannels())
                    sr = max(1, wf.getframerate())
                    frames = wf.readframes(wf.getnframes())
                    arr = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
                    if nch > 1:
                        arr = arr.reshape(-1, nch).mean(axis=1)
                    if sr != 16000 and arr.size > 1:
                        new_len = max(1, int(round(arr.size * 16000.0 / sr)))
                        x_old = np.linspace(0.0, 1.0, arr.size, dtype=np.float32)
                        x_new = np.linspace(0.0, 1.0, new_len, dtype=np.float32)
                        arr = np.interp(x_new, x_old, arr).astype(np.float32)
                    if arr.size >= 800:
                        return arr
        except Exception:  # noqa: BLE001
            pass

    # Universal path 2: FFmpeg -> 16kHz mono f32le PCM pipe (handles WebM/Opus/M4A/MP3/OGG)
    ff = _find_ffmpeg_bin()
    if ff:
        proc = subprocess.run(  # noqa: S603
            [
                ff,
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(tmp_path),
                "-ar",
                "16000",
                "-ac",
                "1",
                "-f",
                "f32le",
                "pipe:1",
            ],
            capture_output=True,
            timeout=20,
            check=False,
        )
        if proc.returncode == 0 and len(proc.stdout) >= 1600:
            return np.frombuffer(proc.stdout, dtype=np.float32).copy()

    # Fallback path 3: PyAV without deprecated metadata_errors kwarg
    import av

    with av.open(str(tmp_path), mode="r") as container:
        resampler = av.audio.resampler.AudioResampler(format="fltp", layout="mono", rate=16000)
        chunks: list[Any] = []
        for frame in container.decode(audio=0):
            for out_f in resampler.resample(frame):
                chunks.append(out_f.to_ndarray().reshape(-1))
        if chunks:
            return np.concatenate(chunks).astype(np.float32)
    raise RuntimeError("音频格式无法解码，请检查麦克风录音格式")


def _transcribe_audio_offline(audio_b64: str, ext: str = "wav") -> tuple[bool, str]:
    """Transcribe voice recording offline via cached faster-whisper (+ cloud fallback)."""
    try:
        raw = base64.b64decode(audio_b64)
    except ValueError:
        return False, "音频解码失败"
    if len(raw) < 400:
        return False, "录音太短，请说话后再发送"

    with tempfile.NamedTemporaryFile(suffix=f".{ext}", delete=False) as tf:
        tf.write(raw)
        tmp_path = Path(tf.name)

    try:
        # Tier 1: Local cached faster-whisper with PyAV-free 16kHz float32 decode (~0.8s offline!)
        try:
            from faster_whisper import WhisperModel

            audio_np = _decode_audio_to_f32_16k(raw, tmp_path)
            global _STT_MODEL
            with _STT_LOCK:
                if _STT_MODEL is None:
                    try:
                        _STT_MODEL = WhisperModel(
                            "base", device="cpu", compute_type="int8", local_files_only=True
                        )
                    except Exception:  # noqa: BLE001
                        _STT_MODEL = WhisperModel("base", device="cpu", compute_type="int8")
                model = _STT_MODEL
            segs, _ = model.transcribe(
                audio_np,
                language="zh",
                vad_filter=True,
                initial_prompt="以下是普通话简体中文语音指令，如打开软件、艾拉拉、切歌、查询。",
            )
            text = "".join(s.text for s in segs).strip()
            if not text:
                segs2, _ = model.transcribe(
                    audio_np,
                    language="zh",
                    vad_filter=False,
                    initial_prompt="以下是普通话简体中文语音指令。",
                )
                text = "".join(s.text for s in segs2).strip()
            if text:
                return True, text
            return False, "未识别到清晰语音，请靠近麦克风重试"
        except Exception as local_exc:  # noqa: BLE001
            last_err = f"{type(local_exc).__name__}: {local_exc}"

        # Tier 2: Cloud Whisper/SenseVoice fallback via any configured SiliconFlow/OpenAI/Groq key
        try:
            from elara_omni.config import ChannelStore

            chs = ChannelStore().list_channels()
            stt_ch = next(
                (
                    c
                    for c in chs
                    if c.api_key.strip()
                    and any(
                        h in (c.base_url or "").lower()
                        for h in ("siliconflow", "openai.com", "groq.com")
                    )
                ),
                None,
            )
            if stt_ch is not None:
                boundary = f"----ElaraStt{secrets.token_hex(6)}"
                base_low = stt_ch.base_url.lower()
                mdl = (
                    "FunAudioLLM/SenseVoiceSmall"
                    if "siliconflow" in base_low
                    else ("whisper-large-v3-turbo" if "groq" in base_low else "whisper-1")
                )
                parts = [
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="model"\r\n\r\n{mdl}\r\n',
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="language"\r\n\r\nzh\r\n',
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="file"; filename="voice.{ext}"\r\n'
                    f"Content-Type: audio/{ext}\r\n\r\n",
                ]
                payload = (
                    "".join(parts).encode()
                    + raw
                    + f"\r\n--{boundary}--\r\n".encode()
                )
                req = urllib.request.Request(
                    f"{stt_ch.base_url.rstrip('/')}/audio/transcriptions",
                    data=payload,
                    headers={
                        "Authorization": f"Bearer {stt_ch.api_key.strip()}",
                        "Content-Type": f"multipart/form-data; boundary={boundary}",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
                    out_j = json.loads(resp.read().decode("utf-8", "ignore"))
                if out_j.get("text"):
                    return True, str(out_j["text"]).strip()
        except Exception:  # noqa: BLE001
            pass

        return False, f"离线语音转文字暂不可用（{last_err}）"
    finally:
        tmp_path.unlink(missing_ok=True)
