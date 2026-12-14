"""Text-to-Speech engine with Piper TTS primary support and pyttsx3 fallback.

Supports voice selection (including male/female options where available),
speaking speed, volume control, non-blocking playback, pause/resume,
and immediate cancellation.
"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from core.config import MODELS_DIR, ConfigManager
from voice.audio_manager import AudioManager, LevelCallback

logger = logging.getLogger(__name__)


@dataclass
class VoiceOption:
    """Represents an installed TTS voice (Piper ONNX or pyttsx3 SAPI5)."""

    id: str
    name: str
    engine: str  # "piper" or "pyttsx3"
    gender: str = "unknown"  # "male", "female", or "unknown"


def _infer_gender(label: str) -> str:
    lowered = label.lower()
    female_hints = ("zira", "hazel", "susan", "eva", "amy", "kristin", "alba", "jenny", "lessac", "female", "woman")
    male_hints = ("david", "mark", "george", "ryan", "alan", "joe", "danny", "bryce", "male", "man", "jarvis")
    if any(h in lowered for h in female_hints):
        return "female"
    if any(h in lowered for h in male_hints):
        return "male"
    return "unknown"


class TextToSpeechEngine:
    """Thread-safe TTS orchestrator supporting Piper TTS and pyttsx3 fallback."""

    def __init__(
        self,
        config: ConfigManager,
        audio_manager: AudioManager | None = None,
        level_callback: LevelCallback | None = None,
    ) -> None:
        self.config = config
        self.audio_manager = audio_manager or AudioManager()
        self.level_callback = level_callback

        self._speak_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._active_thread: threading.Thread | None = None
        self._piper_cache: dict[str, Any] = {}
        self._is_speaking = False

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking

    @property
    def is_paused(self) -> bool:
        return self._pause_event.is_set()

    # ------------------------------------------------------------------
    # Voice Discovery
    # ------------------------------------------------------------------
    def discover_piper_models(self) -> list[VoiceOption]:
        """Scan models/ recursively for Piper *.onnx models with *.onnx.json."""
        voices: list[VoiceOption] = []
        if not MODELS_DIR.exists():
            return voices

        for onnx_path in sorted(MODELS_DIR.rglob("*.onnx")):
            json_path = Path(str(onnx_path) + ".json")
            if json_path.exists():
                stem = onnx_path.stem
                voices.append(
                    VoiceOption(
                        id=str(onnx_path),
                        name=f"Piper: {stem}",
                        engine="piper",
                        gender=_infer_gender(stem),
                    )
                )
        return voices

    def discover_pyttsx3_voices(self) -> list[VoiceOption]:
        """Enumerate installed system SAPI5/pyttsx3 voices."""
        voices: list[VoiceOption] = []
        try:
            import pyttsx3

            try:
                import pythoncom

                pythoncom.CoInitialize()
            except Exception:
                pass

            engine = pyttsx3.init()
            for v in engine.getProperty("voices") or []:
                vid = str(getattr(v, "id", ""))
                vname = str(getattr(v, "name", vid))
                gender = _infer_gender(f"{vname} {getattr(v, 'gender', '')}")
                voices.append(
                    VoiceOption(
                        id=vid,
                        name=vname,
                        engine="pyttsx3",
                        gender=gender,
                    )
                )
            try:
                engine.stop()
            except Exception:
                pass
        except Exception as exc:
            logger.debug("pyttsx3 voice discovery failed: %s", exc)
        return voices

    def get_available_voices(self) -> list[VoiceOption]:
        """Return all discovered Piper and pyttsx3 voices."""
        return self.discover_piper_models() + self.discover_pyttsx3_voices()

    def get_engine_status(self) -> dict[str, Any]:
        """Describe current TTS availability and fallback status."""
        piper_installed = False
        try:
            import piper  # noqa: F401

            piper_installed = True
        except Exception:
            piper_installed = False

        piper_models = self.discover_piper_models()
        pyttsx3_voices = self.discover_pyttsx3_voices()
        preferred = str(self.config.get("tts_engine", "piper")).lower()

        active_engine = "none"
        if preferred == "piper" and piper_installed and piper_models:
            active_engine = "piper"
        elif pyttsx3_voices:
            active_engine = "pyttsx3"
        elif piper_installed and piper_models:
            active_engine = "piper"

        return {
            "preferred_engine": preferred,
            "active_engine": active_engine,
            "piper_installed": piper_installed,
            "piper_models_count": len(piper_models),
            "pyttsx3_voices_count": len(pyttsx3_voices),
        }

    # ------------------------------------------------------------------
    # Playback Control
    # ------------------------------------------------------------------
    def stop(self) -> None:
        """Immediately stop any active speech output."""
        self._pause_event.clear()
        self._stop_event.set()
        if self.level_callback:
            self.level_callback(0.0, "tts")

    def pause(self) -> None:
        """Pause active speech playback."""
        if self._is_speaking:
            self._pause_event.set()

    def resume(self) -> None:
        """Resume paused speech playback."""
        self._pause_event.clear()

    def toggle_pause(self) -> bool:
        """Toggle pause state and return new paused boolean."""
        if self._pause_event.is_set():
            self.resume()
            return False
        self.pause()
        return True

    def speak_async(
        self,
        text: str,
        on_start: Callable[[], None] | None = None,
        on_finish: Callable[[bool], None] | None = None,
    ) -> None:
        """Speak text on a background thread without blocking the GUI.

        Any currently playing speech is stopped cleanly first to prevent overlap.
        """
        clean = (text or "").strip()
        if not clean or self.config.get("muted", False) or not self.config.get("voice_output_enabled", True):
            if on_finish:
                on_finish(True)
            return

        # Cancel any prior speech before starting a new request
        self.stop()
        prev = self._active_thread
        if prev and prev.is_alive() and prev is not threading.current_thread():
            prev.join(timeout=1.0)

        def _worker() -> None:
            completed = self.speak_blocking(clean, on_start=on_start)
            if on_finish:
                on_finish(completed)

        thread = threading.Thread(target=_worker, name="JarvisTTSWorker", daemon=True)
        self._active_thread = thread
        thread.start()

    def speak_blocking(
        self,
        text: str,
        on_start: Callable[[], None] | None = None,
    ) -> bool:
        """Synthesize and play speech synchronously on the calling worker thread."""
        clean = (text or "").strip()
        if not clean:
            return True
        if self.config.get("muted", False) or not self.config.get("voice_output_enabled", True):
            return True

        with self._speak_lock:
            self._stop_event.clear()
            self._pause_event.clear()
            self._is_speaking = True
            if on_start:
                try:
                    on_start()
                except Exception:
                    pass

            try:
                preferred = str(self.config.get("tts_engine", "piper")).lower()
                if preferred == "piper":
                    if self._try_piper(clean):
                        return True
                    if self._stop_event.is_set():
                        return False
                    logger.info("Piper model unavailable; falling back to pyttsx3.")

                return self._try_pyttsx3(clean)
            finally:
                self._is_speaking = False
                self._pause_event.clear()
                if self.level_callback:
                    self.level_callback(0.0, "tts")

    # ------------------------------------------------------------------
    # Piper Synthesis
    # ------------------------------------------------------------------
    def _select_piper_model(self) -> Path | None:
        models = self.discover_piper_models()
        if not models:
            return None

        selected_id = str(self.config.get("tts_voice", "")).strip()
        for m in models:
            if m.id == selected_id:
                return Path(m.id)

        gender_pref = str(self.config.get("tts_gender_preference", "male")).lower()
        for m in models:
            if m.gender == gender_pref:
                return Path(m.id)

        return Path(models[0].id)

    def _try_piper(self, text: str) -> bool:
        model_path = self._select_piper_model()
        if model_path is None:
            return False

        try:
            from piper.voice import PiperVoice
        except Exception as exc:
            logger.debug("piper-tts package not available: %s", exc)
            return False

        try:
            key = str(model_path)
            if key not in self._piper_cache:
                self._piper_cache[key] = PiperVoice.load(key)
            if self._stop_event.is_set():
                return False
            voice = self._piper_cache[key]

            speed = max(0.5, min(2.0, float(self.config.get("speech_speed", 1.0))))
            length_scale = 1.0 / speed
            volume = float(self.config.get("voice_volume", 0.9))

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp_path = Path(tmp.name)

            try:
                try:
                    from piper.config import SynthesisConfig

                    syn_cfg = SynthesisConfig(length_scale=length_scale)
                    with wave.open(str(tmp_path), "wb") as wf:
                        voice.synthesize_wav(text, wf, syn_config=syn_cfg)
                except Exception:
                    with wave.open(str(tmp_path), "wb") as wf:
                        voice.synthesize_wav(text, wf)

                if self._stop_event.is_set():
                    return False

                return self.audio_manager.play_wav_with_amplitude(
                    tmp_path,
                    volume=volume,
                    level_callback=self.level_callback,
                    stop_event=self._stop_event,
                    pause_event=self._pause_event,
                    source_tag="tts",
                )
            finally:
                try:
                    if tmp_path.exists():
                        tmp_path.unlink()
                except OSError:
                    pass
        except Exception as exc:
            logger.warning("Piper TTS synthesis failed: %s", exc)
            return False

    # ------------------------------------------------------------------
    # pyttsx3 Fallback Synthesis
    # ------------------------------------------------------------------
    def _pick_pyttsx3_voice_id(self, engine: Any) -> str | None:
        voices = engine.getProperty("voices") or []
        if not voices:
            return None

        selected_id = str(self.config.get("tts_voice", "")).strip()
        for v in voices:
            if str(getattr(v, "id", "")) == selected_id:
                return selected_id

        gender_pref = str(self.config.get("tts_gender_preference", "male")).lower()
        for v in voices:
            vname = str(getattr(v, "name", ""))
            if _infer_gender(vname) == gender_pref:
                return str(getattr(v, "id", ""))

        return str(getattr(voices[0], "id", ""))

    def _try_pyttsx3(self, text: str) -> bool:
        try:
            import pyttsx3
        except Exception as exc:
            logger.error("pyttsx3 unavailable: %s", exc)
            return False

        try:
            try:
                import pythoncom

                pythoncom.CoInitialize()
            except Exception:
                pass

            engine = pyttsx3.init()
            voice_id = self._pick_pyttsx3_voice_id(engine)
            if voice_id:
                engine.setProperty("voice", voice_id)

            speed = max(0.5, min(2.0, float(self.config.get("speech_speed", 1.0))))
            base_rate = 175
            engine.setProperty("rate", int(base_rate * speed))
            volume = max(0.0, min(1.0, float(self.config.get("voice_volume", 0.9))))
            engine.setProperty("volume", volume)

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp_path = Path(tmp.name)

            try:
                engine.save_to_file(text, str(tmp_path))
                engine.runAndWait()
                try:
                    engine.stop()
                except Exception:
                    pass

                if self._stop_event.is_set():
                    return False

                if tmp_path.exists() and tmp_path.stat().st_size > 44:
                    return self.audio_manager.play_wav_with_amplitude(
                        tmp_path,
                        volume=volume,
                        level_callback=self.level_callback,
                        stop_event=self._stop_event,
                        pause_event=self._pause_event,
                        source_tag="tts",
                    )

                # Direct speech fallback if WAV export yielded empty file
                if not self._stop_event.is_set():
                    if self.level_callback:
                        self.level_callback(0.45, "tts")
                    engine.say(text)
                    engine.runAndWait()
                    return True
                return False
            finally:
                try:
                    if tmp_path.exists():
                        tmp_path.unlink()
                except OSError:
                    pass
        except Exception as exc:
            logger.error("pyttsx3 synthesis failed: %s", exc)
            return False
