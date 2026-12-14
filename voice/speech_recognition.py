"""Speech recognition engine supporting Google STT and optional offline Vosk.

Automatically uses PyAudio when installed, or a sounddevice-backed AudioSource
fallback if PyAudio is missing on the host system, while emitting live
microphone amplitude levels for the GUI visualizer.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np
import speech_recognition as sr

from core.config import MODELS_DIR, ConfigManager
from voice.audio_manager import LevelCallback

logger = logging.getLogger(__name__)


@dataclass
class RecognitionResult:
    """Structured result from speech recognition."""

    success: bool
    text: str = ""
    backend: str = "google"
    error: str = ""


class _SoundDeviceStream:
    """File-like PCM stream backed by sounddevice for SpeechRecognition."""

    def __init__(self, device_index: int | None, sample_rate: int, chunk_size: int, level_cb: LevelCallback | None) -> None:
        import sounddevice as sd

        self._queue: queue.Queue[bytes] = queue.Queue()
        self._level_cb = level_cb
        self._closed = False

        def _callback(indata: Any, frames: int, time_info: Any, status: Any) -> None:
            if self._closed:
                return
            arr = np.asarray(indata, dtype=np.int16)
            pcm = arr.tobytes()
            self._queue.put(pcm)
            if self._level_cb is not None and len(arr):
                norm = float(np.sqrt(np.mean(np.square(arr.astype(np.float32) / 32768.0))))
                self._level_cb(min(1.0, norm * 6.0), "mic")

        self._stream = sd.InputStream(
            samplerate=sample_rate,
            blocksize=chunk_size,
            device=device_index,
            channels=1,
            dtype="int16",
            callback=_callback,
        )
        self._stream.start()

    def read(self, size: int) -> bytes:
        if self._closed:
            return b""
        buf = bytearray()
        while len(buf) < size:
            try:
                chunk = self._queue.get(timeout=1.5)
                buf.extend(chunk)
            except queue.Empty:
                break
        return bytes(buf)

    def close(self) -> None:
        self._closed = True
        try:
            self._stream.stop()
            self._stream.close()
        except Exception:
            pass
        if self._level_cb is not None:
            self._level_cb(0.0, "mic")


class SoundDeviceMicrophone(sr.AudioSource):
    """SpeechRecognition AudioSource implementation powered by sounddevice."""

    def __init__(
        self,
        device_index: int | None = None,
        sample_rate: int = 16000,
        chunk_size: int = 1024,
        level_callback: LevelCallback | None = None,
    ) -> None:
        self.device_index = device_index
        self.SAMPLE_RATE = sample_rate
        self.SAMPLE_WIDTH = 2
        self.CHUNK = chunk_size
        self.level_callback = level_callback
        self.stream: _SoundDeviceStream | None = None

    def __enter__(self) -> SoundDeviceMicrophone:
        self.stream = _SoundDeviceStream(
            device_index=self.device_index,
            sample_rate=self.SAMPLE_RATE,
            chunk_size=self.CHUNK,
            level_cb=self.level_callback,
        )
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if self.stream is not None:
            self.stream.close()
            self.stream = None


class SpeechRecognizerEngine:
    """Captures microphone audio and transcribes via Google or Vosk."""

    def __init__(
        self,
        config: ConfigManager,
        level_callback: LevelCallback | None = None,
    ) -> None:
        self.config = config
        self.level_callback = level_callback
        self.recognizer = sr.Recognizer()
        self.recognizer.energy_threshold = 240
        self.recognizer.dynamic_energy_threshold = True
        self.recognizer.dynamic_energy_adjustment_damping = 0.18
        self.recognizer.pause_threshold = 0.75
        self.recognizer.non_speaking_duration = 0.45
        self.recognizer.phrase_threshold = 0.2
        self._vosk_model: Any = None
        self._vosk_model_path: str = ""

    @staticmethod
    def find_vosk_model_dir() -> Path | None:
        """Locate an extracted Vosk model directory under models/."""
        if not MODELS_DIR.exists():
            return None
        for child in MODELS_DIR.iterdir():
            if child.is_dir() and "vosk" in child.name.lower():
                return child
        # Also detect generic Vosk layout (am/final.mdl or conf/model.conf)
        for child in MODELS_DIR.iterdir():
            if child.is_dir() and ((child / "conf").exists() or (child / "am").exists()):
                return child
        return None

    def _get_vosk_model(self) -> Any:
        model_dir = self.find_vosk_model_dir()
        if model_dir is None:
            raise RuntimeError(
                "No Vosk offline model found in models/. Download one (e.g. vosk-model-small-en-us-0.15) "
                "or switch Speech Recognition backend to 'google'."
            )
        if self._vosk_model is None or self._vosk_model_path != str(model_dir):
            import vosk

            vosk.SetLogLevel(-1)
            self._vosk_model = vosk.Model(str(model_dir))
            self._vosk_model_path = str(model_dir)
        return self._vosk_model

    def _open_audio_source(self, device_index: int | None) -> sr.AudioSource:
        """Prefer sounddevice with live amplitude callback; fall back to PyAudio Microphone."""
        try:
            import sounddevice  # noqa: F401

            return SoundDeviceMicrophone(
                device_index=device_index,
                sample_rate=16000,
                chunk_size=1024,
                level_callback=self.level_callback,
            )
        except Exception:
            return sr.Microphone(device_index=device_index)

    def listen_once(
        self,
        timeout: float = 6.5,
        phrase_time_limit: float = 15.0,
        cancel_event: threading.Event | None = None,
        calibrate_duration: float = 0.0,
    ) -> RecognitionResult:
        """Listen for a single spoken command and transcribe it."""
        if cancel_event and cancel_event.is_set():
            return RecognitionResult(success=False, error="Cancelled.")

        device_index = self.config.get("mic_device_index", None)
        backend = str(self.config.get("stt_backend", "google")).lower()

        try:
            source = self._open_audio_source(device_index)
            with source as mic:
                if calibrate_duration > 0:
                    self.recognizer.adjust_for_ambient_noise(mic, duration=calibrate_duration)
                if cancel_event and cancel_event.is_set():
                    return RecognitionResult(success=False, error="Cancelled.")
                audio = self.recognizer.listen(
                    mic,
                    timeout=timeout,
                    phrase_time_limit=phrase_time_limit,
                )
        except sr.WaitTimeoutError:
            return RecognitionResult(
                success=False,
                backend=backend,
                error="No speech detected before timeout.",
            )
        except OSError as exc:
            logger.error("Microphone hardware error: %s", exc)
            return RecognitionResult(
                success=False,
                backend=backend,
                error=f"Microphone unavailable or disconnected: {exc}",
            )
        except Exception as exc:
            logger.error("Audio capture error: %s", exc)
            return RecognitionResult(
                success=False,
                backend=backend,
                error=f"Could not capture microphone audio: {exc}",
            )
        finally:
            if self.level_callback:
                self.level_callback(0.0, "mic")

        if cancel_event and cancel_event.is_set():
            return RecognitionResult(success=False, error="Cancelled.")

        return self.transcribe_audio(audio, backend=backend)

    def transcribe_audio(self, audio: sr.AudioData, backend: str = "google") -> RecognitionResult:
        """Transcribe captured AudioData using the configured backend."""
        if backend == "vosk":
            try:
                import vosk

                model = self._get_vosk_model()
                rec = vosk.KaldiRecognizer(model, 16000)
                pcm = audio.get_raw_data(convert_rate=16000, convert_width=2)
                rec.AcceptWaveform(pcm)
                payload = json.loads(rec.FinalResult() or "{}")
                text = str(payload.get("text", "")).strip()
                if not text:
                    return RecognitionResult(
                        success=False,
                        backend="vosk",
                        error="Could not understand audio.",
                    )
                return RecognitionResult(success=True, text=text, backend="vosk")
            except Exception as exc:
                logger.warning("Vosk transcription failed (%s), falling back to Google STT.", exc)
                backend = "google"

        try:
            text = self.recognizer.recognize_google(audio)
            return RecognitionResult(success=True, text=text.strip(), backend="google")
        except sr.UnknownValueError:
            return RecognitionResult(
                success=False,
                backend="google",
                error="I could not understand what was said.",
            )
        except sr.RequestError as exc:
            return RecognitionResult(
                success=False,
                backend="google",
                error=f"Speech recognition service error: {exc}",
            )
        except Exception as exc:
            return RecognitionResult(
                success=False,
                backend="google",
                error=f"Speech recognition failed: {exc}",
            )
