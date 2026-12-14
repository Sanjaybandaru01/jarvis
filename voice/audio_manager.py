"""Audio device discovery, activation sound synthesis, and level-tracked WAV playback."""

from __future__ import annotations

import logging
import math
import struct
import threading
import wave
from pathlib import Path
from typing import Any, Callable

import numpy as np

from core.config import ASSETS_DIR

logger = logging.getLogger(__name__)

LevelCallback = Callable[[float, str], None]


def ensure_activation_sound(target_path: Path | None = None) -> Path:
    """Create a subtle futuristic activation chime WAV if it does not exist."""
    sound_path = target_path or (ASSETS_DIR / "sounds" / "activation.wav")
    sound_path.parent.mkdir(parents=True, exist_ok=True)
    if sound_path.exists():
        return sound_path

    sample_rate = 22050
    duration = 0.16
    num_samples = int(sample_rate * duration)

    with wave.open(str(sound_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(num_samples):
            t = i / sample_rate
            # Crisp two-tone sci-fi chime (660 Hz -> 990 Hz)
            freq = 660.0 if t < 0.06 else 990.0
            env = math.sin(math.pi * min(1.0, t / duration)) * math.exp(-4.0 * t)
            sample = 0.35 * env * (
                0.75 * math.sin(2.0 * math.pi * freq * t)
                + 0.25 * math.sin(2.0 * math.pi * (freq * 1.5) * t)
            )
            pcm = max(-32767, min(32767, int(sample * 32767)))
            frames.extend(struct.pack("<h", pcm))
        wf.writeframes(bytes(frames))

    return sound_path


class AudioManager:
    """Manages audio device enumeration, chimes, and amplitude-tracked playback."""

    def __init__(self) -> None:
        self._activation_wav = ensure_activation_sound()

    @staticmethod
    def has_pyaudio() -> bool:
        try:
            import pyaudio  # noqa: F401
            return True
        except Exception:
            return False

    @staticmethod
    def has_sounddevice() -> bool:
        try:
            import sounddevice  # noqa: F401
            return True
        except Exception:
            return False

    def list_microphones(self) -> list[dict[str, Any]]:
        """Return available input microphone devices [{index, name}]."""
        devices: list[dict[str, Any]] = []
        if self.has_sounddevice():
            try:
                import sounddevice as sd

                for idx, dev in enumerate(sd.query_devices()):
                    if int(dev.get("max_input_channels", 0)) > 0:
                        devices.append({"index": idx, "name": str(dev.get("name", f"Mic {idx}"))})
                if devices:
                    return devices
            except Exception as exc:
                logger.debug("sounddevice microphone query failed: %s", exc)

        if self.has_pyaudio():
            try:
                import speech_recognition as sr

                for idx, name in enumerate(sr.Microphone.list_microphone_names()):
                    devices.append({"index": idx, "name": name})
            except Exception as exc:
                logger.debug("PyAudio microphone query failed: %s", exc)

        return devices

    def play_activation_sound(self, volume: float = 0.6) -> None:
        """Play the subtle JARVIS wake/activation chime asynchronously."""
        try:
            if self.has_sounddevice():
                import sounddevice as sd

                with wave.open(str(self._activation_wav), "rb") as wf:
                    sr_rate = wf.getframerate()
                    raw = wf.readframes(wf.getnframes())
                audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                audio *= max(0.0, min(1.0, volume))
                sd.play(audio, samplerate=sr_rate, blocking=False)
                return
        except Exception as exc:
            logger.debug("sounddevice activation sound failed: %s", exc)

        try:
            import winsound

            winsound.PlaySound(
                str(self._activation_wav),
                winsound.SND_FILENAME | winsound.SND_ASYNC,
            )
        except Exception as exc:
            logger.debug("winsound activation sound failed: %s", exc)

    def play_wav_with_amplitude(
        self,
        wav_path: str | Path,
        volume: float = 0.9,
        level_callback: LevelCallback | None = None,
        stop_event: threading.Event | None = None,
        pause_event: threading.Event | None = None,
        source_tag: str = "tts",
    ) -> bool:
        """Stream a WAV file while emitting normalized RMS audio levels (0.0..1.0).

        Returns True if playback finished naturally, False if stopped early.
        """
        path = Path(wav_path)
        if not path.exists():
            return False

        vol = max(0.0, min(1.0, float(volume)))

        if self.has_sounddevice():
            try:
                import sounddevice as sd

                with wave.open(str(path), "rb") as wf:
                    channels = wf.getnchannels()
                    sampwidth = wf.getsampwidth()
                    framerate = wf.getframerate()
                    raw_bytes = wf.readframes(wf.getnframes())

                if sampwidth != 2:
                    raise ValueError(f"Unsupported sample width {sampwidth} for streaming")

                samples = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
                if channels > 1:
                    samples = samples.reshape(-1, channels)
                else:
                    samples = samples.reshape(-1, 1)

                chunk_frames = max(256, int(framerate * 0.035))  # ~35ms chunks
                total_frames = len(samples)
                pos = 0

                with sd.OutputStream(
                    samplerate=framerate, channels=channels, dtype="float32"
                ) as stream:
                    while pos < total_frames:
                        if stop_event and stop_event.is_set():
                            stream.abort()
                            if level_callback:
                                level_callback(0.0, source_tag)
                            return False

                        if pause_event and pause_event.is_set():
                            if level_callback:
                                level_callback(0.0, source_tag)
                            if stop_event and stop_event.wait(0.05):
                                return False
                            continue

                        end = min(total_frames, pos + chunk_frames)
                        chunk = samples[pos:end] * vol
                        rms = float(np.sqrt(np.mean(np.square(chunk)))) if len(chunk) else 0.0
                        norm_level = min(1.0, rms * 4.2)
                        if level_callback:
                            level_callback(norm_level, source_tag)

                        stream.write(chunk)
                        pos = end

                if level_callback:
                    level_callback(0.0, source_tag)
                return True
            except Exception as exc:
                logger.warning("sounddevice WAV playback fallback triggered: %s", exc)

        # Fallback: winsound (synchronous with chunked polling not possible, so check stop before)
        try:
            import winsound

            if stop_event and stop_event.is_set():
                return False
            if level_callback:
                level_callback(0.45, source_tag)
            winsound.PlaySound(str(path), winsound.SND_FILENAME)
            if level_callback:
                level_callback(0.0, source_tag)
            return True
        except Exception as exc:
            logger.error("WAV playback failed completely: %s", exc)
            if level_callback:
                level_callback(0.0, source_tag)
            return False
