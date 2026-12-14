"""Tests for voice subsystems (wake-word parsing, TTS control, and STT mocking)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import speech_recognition as sr

from core.config import ConfigManager
from database.db_manager import DatabaseManager
from voice.audio_manager import AudioManager, ensure_activation_sound
from voice.speech_recognition import SpeechRecognizerEngine
from voice.text_to_speech import TextToSpeechEngine
from voice.wake_word import extract_wake_command


def test_wake_phrase_extraction() -> None:
    assert extract_wake_command("Hey Jarvis") == (True, "")
    assert extract_wake_command("hey jarvis, what time is it?") == (True, "what time is it?")
    assert extract_wake_command("Okay Jarvis open notepad") == (True, "open notepad")
    assert extract_wake_command("Hey Siri") == (False, "")
    assert extract_wake_command("Hey Ira") == (False, "")
    assert extract_wake_command("Hello computer") == (False, "")


def test_speech_sanitization_removes_urls_and_markdown() -> None:
    from core.assistant import sanitize_for_speech

    raw = "**Here are results:**\nSource: https://www.google.com\nOpening https://youtube.com now."
    cleaned = sanitize_for_speech(raw)
    assert "http" not in cleaned
    assert "**" not in cleaned
    assert "Source" not in cleaned


def test_activation_sound_generation(tmp_path: Path) -> None:
    wav_path = ensure_activation_sound(tmp_path / "activation.wav")
    assert wav_path.exists()
    assert wav_path.stat().st_size > 100


def test_tts_stop_and_muted_behavior(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "voice.db")
    cfg = ConfigManager(db=db, env_path=tmp_path / ".env")
    cfg.set("muted", True)

    tts = TextToSpeechEngine(config=cfg, audio_manager=AudioManager())
    assert tts.speak_blocking("Should be skipped when muted") is True

    tts.stop()
    assert tts.is_speaking is False


def test_speech_recognizer_mocked_google_backend(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "stt.db")
    cfg = ConfigManager(db=db, env_path=tmp_path / ".env")
    engine = SpeechRecognizerEngine(config=cfg)

    dummy_audio = sr.AudioData(b"\x00\x01" * 800, 16000, 2)
    engine.recognizer.recognize_google = MagicMock(return_value="  open google  ")
    res = engine.transcribe_audio(dummy_audio, backend="google")
    assert res.success is True
    assert res.text == "open google"
    assert res.backend == "google"


def test_openwakeword_local_model_ready() -> None:
    from voice.wake_word import WakeWordListener

    assert WakeWordListener._has_local_openwakeword_model() is True
