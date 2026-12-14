"""Offline wake-word detection strictly for "Hey Jarvis".

Uses openWakeWord ONNX ('hey_jarvis_v0.1.onnx') as primary offline detector,
falling back to Vosk constrained grammar ('hey jarvis') or energy-gated VAD.
Releases the microphone completely whenever paused, muted, or disabled.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

from core.config import ConfigManager
from voice.audio_manager import AudioManager
from voice.speech_recognition import SpeechRecognizerEngine

logger = logging.getLogger(__name__)

WAKE_PHRASE_REGEX = re.compile(
    r"\b(?:(?:hey|hi|ok|okay)\s+)?jarvis\b[,:\s]*(.*)",
    re.IGNORECASE,
)

JARVIS_GRAMMAR_PHRASES = [
    "hey jarvis",
    "hi jarvis",
    "ok jarvis",
    "okay jarvis",
    "jarvis",
    "[unk]",
]

JARVIS_MULTIWORD_TRIGGERS = {
    "hey jarvis",
    "hi jarvis",
    "ok jarvis",
    "okay jarvis",
}


def extract_wake_command(transcript: str) -> tuple[bool, str]:
    """Check if transcript contains 'Hey Jarvis' (or 'Jarvis') and extract trailing command."""
    cleaned = (transcript or "").strip()
    if not cleaned:
        return False, ""
    match = WAKE_PHRASE_REGEX.search(cleaned)
    if not match:
        return False, ""
    trailing = (match.group(1) or "").strip()
    return True, trailing


class WakeWordListener:
    """Background wake-word detector for 'Hey Jarvis'."""

    def __init__(
        self,
        config: ConfigManager,
        speech_engine: SpeechRecognizerEngine,
        audio_manager: AudioManager,
        on_wake: Callable[[str], None],
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self.speech_engine = speech_engine
        self.audio_manager = audio_manager
        self.on_wake = on_wake
        self.on_error = on_error

        self._stop_event = threading.Event()
        self._paused = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Start wake-word listening if enabled in settings."""
        if not self.config.get("wake_word_enabled", True):
            return
        if self.is_running:
            self._paused.clear()
            return

        self._stop_event.clear()
        self._paused.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="JarvisWakeWord", daemon=True
        )
        self._thread.start()
        logger.info("Wake-word listener started ('Hey Jarvis').")

    def stop(self) -> None:
        """Stop wake-word listening and release microphone."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        logger.info("Wake-word listener stopped.")

    def pause(self) -> None:
        """Temporarily pause wake-word checks while assistant is actively listening/speaking."""
        self._paused.set()

    def resume(self) -> None:
        """Resume wake-word checks after interaction completes."""
        self._paused.clear()

    def _trigger_wake(self, trailing_cmd: str = "") -> None:
        """Pause stream, play crisp chime, wait briefly so chime does not clip STT, then notify."""
        self._paused.set()
        self.audio_manager.play_activation_sound(
            volume=float(self.config.get("voice_volume", 0.9)) * 0.65
        )
        time.sleep(0.22)
        self.on_wake(trailing_cmd)

    def _run_loop(self) -> None:
        """Use openWakeWord ONNX for 'Hey Jarvis', falling back to Vosk grammar or VAD."""
        if self._try_openwakeword_loop():
            return

        if self._try_vosk_wake_loop():
            return

        while not self._stop_event.is_set():
            if (
                self._paused.is_set()
                or self.config.get("muted", False)
                or not self.config.get("wake_word_enabled", True)
            ):
                self._stop_event.wait(0.25)
                continue

            if not self._wait_for_voice_activity(timeout=0.8):
                continue

            if self._stop_event.is_set() or self._paused.is_set():
                continue

            result = self.speech_engine.listen_once(
                timeout=3.5,
                phrase_time_limit=4.5,
                cancel_event=self._stop_event,
                calibrate_duration=0.0,
            )
            if not result.success:
                if "unavailable" in result.error.lower():
                    if self.on_error:
                        self.on_error(result.error)
                    self._stop_event.wait(3.0)
                continue

            matched, trailing_cmd = extract_wake_command(result.text)
            if matched:
                logger.info("Wake phrase detected via fallback STT: %s", result.text)
                self._trigger_wake(trailing_cmd)

    def _try_vosk_wake_loop(self) -> bool:
        """Offline real-time Vosk constrained-grammar wake-word listener for 'Hey Jarvis'."""
        model_dir = self.speech_engine.find_vosk_model_dir()
        if model_dir is None:
            return False

        try:
            import sounddevice as sd
            import vosk
        except Exception:
            return False

        try:
            model = self.speech_engine._get_vosk_model()
            rec = vosk.KaldiRecognizer(model, 16000, json.dumps(JARVIS_GRAMMAR_PHRASES))
        except Exception as exc:
            logger.warning("Vosk wake-word init failed (%s); falling back.", exc)
            return False

        chunk = 1600  # 100ms at 16kHz
        last_trigger_ts = 0.0
        logger.info("Vosk offline wake-word listener ready ('Hey Jarvis').")

        while not self._stop_event.is_set():
            if (
                self._paused.is_set()
                or self.config.get("muted", False)
                or not self.config.get("wake_word_enabled", True)
            ):
                self._stop_event.wait(0.2)
                continue

            device_index = self.config.get("mic_device_index", None)
            try:
                with sd.InputStream(
                    samplerate=16000,
                    channels=1,
                    dtype="int16",
                    blocksize=chunk,
                    device=device_index,
                ) as stream:
                    rec.Reset()
                    while not self._stop_event.is_set():
                        if (
                            self._paused.is_set()
                            or self.config.get("muted", False)
                            or not self.config.get("wake_word_enabled", True)
                        ):
                            break

                        data, _ = stream.read(chunk)
                        pcm_bytes = data.tobytes()
                        now = time.monotonic()

                        triggered_phrase = ""
                        if rec.AcceptWaveform(pcm_bytes):
                            res_text = str(json.loads(rec.Result() or "{}").get("text", "")).strip().lower()
                            for phrase in JARVIS_MULTIWORD_TRIGGERS:
                                if phrase in res_text:
                                    triggered_phrase = phrase
                                    break
                            if not triggered_phrase and res_text == "jarvis":
                                triggered_phrase = "jarvis"
                        else:
                            partial = str(json.loads(rec.PartialResult() or "{}").get("partial", "")).strip().lower()
                            for phrase in JARVIS_MULTIWORD_TRIGGERS:
                                if phrase in partial:
                                    triggered_phrase = phrase
                                    break

                        if triggered_phrase and (now - last_trigger_ts) > 1.8:
                            last_trigger_ts = now
                            rec.Reset()
                            logger.info("Vosk wake-word triggered: '%s'", triggered_phrase)
                            break
                    else:
                        continue

                if triggered_phrase and not self._stop_event.is_set() and not self._paused.is_set():
                    self._trigger_wake("")
            except Exception as exc:
                logger.warning("Vosk wake-word stream notice: %s", exc)
                if self.on_error:
                    self.on_error(str(exc))
                self._stop_event.wait(2.0)

        return True

    def _wait_for_voice_activity(self, timeout: float = 0.8, rms_threshold: float = 0.008) -> bool:
        """Check local microphone RMS energy without making any network calls."""
        try:
            import sounddevice as sd
        except Exception:
            return not self._stop_event.wait(0.2)

        device_index = self.config.get("mic_device_index", None)
        sample_rate = 16000
        frames = int(sample_rate * min(0.3, timeout))
        try:
            recording = sd.rec(
                frames,
                samplerate=sample_rate,
                channels=1,
                dtype="int16",
                device=device_index,
            )
            sd.wait()
            arr = recording.astype(np.float32) / 32768.0
            rms = float(np.sqrt(np.mean(np.square(arr)))) if len(arr) else 0.0
            return rms >= rms_threshold
        except Exception as exc:
            logger.debug("Wake-word VAD check failed: %s", exc)
            self._stop_event.wait(1.0)
            return False

    @staticmethod
    def _has_local_openwakeword_model() -> bool:
        """Verify hey_jarvis ONNX model files exist locally on disk."""
        try:
            import openwakeword

            res_dir = Path(openwakeword.__file__).resolve().parent / "resources" / "models"
            return (res_dir / "hey_jarvis_v0.1.onnx").is_file()
        except Exception:
            return False

    def _try_openwakeword_loop(self) -> bool:
        """Use local openWakeWord ONNX inference for 'Hey Jarvis'."""
        if not self._has_local_openwakeword_model():
            return False

        try:
            from openwakeword.model import Model as OWWModel
            import sounddevice as sd
        except Exception:
            return False

        try:
            model = OWWModel(
                wakeword_models=["hey_jarvis"],
                inference_framework="onnx",
                vad_threshold=0.25,
            )
        except Exception as exc:
            logger.debug("openWakeWord init failed (%s); falling back.", exc)
            return False

        chunk = 1280  # 80ms at 16kHz
        last_trigger_ts = 0.0
        logger.info("openWakeWord ONNX 'hey_jarvis' listener ready.")

        while not self._stop_event.is_set():
            if (
                self._paused.is_set()
                or self.config.get("muted", False)
                or not self.config.get("wake_word_enabled", True)
            ):
                self._stop_event.wait(0.2)
                continue

            device_index = self.config.get("mic_device_index", None)
            try:
                with sd.InputStream(
                    samplerate=16000,
                    channels=1,
                    dtype="int16",
                    blocksize=chunk,
                    device=device_index,
                ) as stream:
                    while not self._stop_event.is_set():
                        if (
                            self._paused.is_set()
                            or self.config.get("muted", False)
                            or not self.config.get("wake_word_enabled", True)
                        ):
                            break

                        data, _ = stream.read(chunk)
                        pcm = data.reshape(-1)
                        prediction = model.predict(pcm)
                        score = float(max(prediction.values())) if prediction else 0.0
                        now = time.monotonic()
                        if score >= 0.45 and (now - last_trigger_ts) > 1.8:
                            last_trigger_ts = now
                            model.reset()
                            logger.info("openWakeWord triggered 'hey_jarvis' (score=%.2f)", score)
                            break
                    else:
                        continue

                if not self._stop_event.is_set() and not self._paused.is_set():
                    self._trigger_wake("")
            except Exception as exc:
                logger.warning("openWakeWord stream notice: %s", exc)
                if self.on_error:
                    self.on_error(str(exc))
                self._stop_event.wait(2.0)

        return True
