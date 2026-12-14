"""Configuration and secure logging management for JARVIS AI."""

from __future__ import annotations

import logging
import os
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from dotenv import dotenv_values, load_dotenv, set_key

from database.db_manager import DatabaseManager

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "database" / "jarvis.db"
DEFAULT_ENV_PATH = BASE_DIR / ".env"
DEFAULT_LOG_DIR = BASE_DIR / "logs"
MODELS_DIR = BASE_DIR / "models"
ASSETS_DIR = BASE_DIR / "assets"

DEFAULT_SYSTEM_PROMPT = (
    "You are a concise, intelligent personal AI desktop assistant. Answer clearly and "
    "directly in 1 to 2 short sentences unless detailed explanation is explicitly asked. "
    "Do not include raw URLs, markdown formatting, or unnecessary filler details. Never "
    "claim to have opened an app, closed a window, searched the web, or performed any "
    "action unless that action actually executed."
)

AVAILABLE_GROQ_MODELS = [
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "qwen/qwen3-32b",
    "gemma2-9b-it",
]

DEFAULT_SETTINGS: dict[str, Any] = {
    # AI Settings
    "groq_model": "openai/gpt-oss-20b",
    "temperature": 0.7,
    "max_tokens": 1024,
    "system_prompt": DEFAULT_SYSTEM_PROMPT,
    "context_message_limit": 16,
    "request_timeout": 45.0,
    # Voice Settings
    "stt_backend": "google",
    "mic_device_index": None,
    "tts_engine": "piper",
    "tts_voice": "",
    "tts_gender_preference": "male",
    "speech_speed": 1.0,
    "voice_volume": 0.9,
    "voice_output_enabled": True,
    "wake_word_enabled": False,
    "wake_phrase": "hey jarvis",
    "continuous_mode": True,
    "run_in_background": True,
    "autostart_on_login": False,
    # Appearance
    "theme": "jarvis_dark",
    "accent_color": "#00E5FF",
    "animations_enabled": True,
    "visualizer_intensity": 1.0,
    "font_size": 13,
    # Privacy & Security
    "confirm_consequential_actions": True,
    "auto_save_history": True,
    "muted": False,
}


class ApiKeyRedactionFilter(logging.Filter):
    """Logging filter that redacts Groq API keys from log records."""

    _GSK_PATTERN = re.compile(r"gsk_[A-Za-z0-9_-]{8,}")

    def __init__(self, key_provider: Any = None) -> None:
        super().__init__()
        self._key_provider = key_provider

    def _redact(self, text: str) -> str:
        sanitized = self._GSK_PATTERN.sub("[REDACTED_GROQ_KEY]", text)
        if self._key_provider is not None:
            current_key = self._key_provider()
            if current_key and len(current_key) >= 8 and current_key in sanitized:
                sanitized = sanitized.replace(current_key, "[REDACTED_GROQ_KEY]")
        return sanitized

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._redact(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    self._redact(a) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: self._redact(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


def mask_api_key(api_key: str | None) -> str:
    """Return a safely masked representation of an API key."""
    if not api_key:
        return "Not configured"
    cleaned = api_key.strip()
    if len(cleaned) <= 8:
        return "*" * len(cleaned)
    return f"{cleaned[:4]}...{cleaned[-4:]}"


class ConfigManager:
    """Manages environment variables, persistent SQLite settings, and logging."""

    def __init__(
        self,
        db: DatabaseManager | None = None,
        env_path: str | Path = DEFAULT_ENV_PATH,
        db_path: str | Path = DEFAULT_DB_PATH,
    ) -> None:
        self.env_path = Path(env_path)
        self.db = db or DatabaseManager(db_path)
        self._settings: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self._load_env()
        self._load_db_settings()

    def _load_env(self) -> None:
        if self.env_path.exists():
            load_dotenv(dotenv_path=self.env_path, override=False)
            env_vals = dotenv_values(self.env_path)
            env_model = env_vals.get("GROQ_MODEL")
            if env_model and not self.db.get_setting("groq_model"):
                self._settings["groq_model"] = env_model.strip()

        os_model = os.getenv("GROQ_MODEL")
        if os_model and not self.db.get_setting("groq_model"):
            self._settings["groq_model"] = os_model.strip()

    def _load_db_settings(self) -> None:
        stored = self.db.get_all_settings()
        for key, value in stored.items():
            if key == "groq_api_key":
                # Never store or load API keys from the SQLite settings table.
                continue
            self._settings[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        """Get a configuration value."""
        return self._settings.get(key, DEFAULT_SETTINGS.get(key, default))

    def set(self, key: str, value: Any) -> None:
        """Update a setting and persist it to SQLite."""
        if key == "groq_api_key":
            raise ValueError("Use set_groq_api_key() to update the API key.")
        self._settings[key] = value
        self.db.set_setting(key, value)

    def update_many(self, values: dict[str, Any]) -> None:
        """Persist multiple settings at once."""
        for key, value in values.items():
            if key == "groq_api_key":
                continue
            self._settings[key] = value
            self.db.set_setting(key, value)

    def get_all(self) -> dict[str, Any]:
        """Return a copy of all non-secret configuration settings."""
        return dict(self._settings)

    def reset_defaults(self) -> None:
        """Reset all non-secret settings to factory defaults."""
        self.update_many(DEFAULT_SETTINGS)

    def get_groq_api_key(self) -> str:
        """Retrieve GROQ_API_KEY from environment or .env without exposing it."""
        env_key = os.getenv("GROQ_API_KEY", "").strip()
        if env_key and env_key != "your_groq_api_key":
            return env_key
        if self.env_path.exists():
            vals = dotenv_values(self.env_path)
            file_key = (vals.get("GROQ_API_KEY") or "").strip()
            if file_key and file_key != "your_groq_api_key":
                os.environ["GROQ_API_KEY"] = file_key
                return file_key
        return ""

    def set_groq_api_key(self, api_key: str, persist_env: bool = True) -> None:
        """Update GROQ_API_KEY in the current process and optionally in .env."""
        clean = api_key.strip()
        if clean:
            os.environ["GROQ_API_KEY"] = clean
        else:
            os.environ.pop("GROQ_API_KEY", None)

        if persist_env:
            if not self.env_path.exists():
                self.env_path.write_text("", encoding="utf-8")
            set_key(str(self.env_path), "GROQ_API_KEY", clean)
            set_key(str(self.env_path), "GROQ_MODEL", str(self.get("groq_model")))

    def get_masked_api_key(self) -> str:
        """Return a masked version of the configured Groq API key."""
        return mask_api_key(self.get_groq_api_key())

    def setup_logging(self, level: int = logging.INFO) -> Path:
        """Configure rotating file + console logging with API key redaction."""
        DEFAULT_LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_file = DEFAULT_LOG_DIR / "jarvis.log"

        root_logger = logging.getLogger()
        root_logger.setLevel(level)

        redactor = ApiKeyRedactionFilter(key_provider=self.get_groq_api_key)
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

        # Avoid duplicate handlers if called more than once
        if not root_logger.handlers:
            file_handler = RotatingFileHandler(
                log_file, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
            )
            file_handler.setFormatter(formatter)
            file_handler.addFilter(redactor)

            stream_handler = logging.StreamHandler()
            stream_handler.setFormatter(formatter)
            stream_handler.addFilter(redactor)

            root_logger.addHandler(file_handler)
            root_logger.addHandler(stream_handler)
        else:
            for handler in root_logger.handlers:
                handler.addFilter(redactor)

        return log_file


def set_windows_autostart(enabled: bool, background: bool = True) -> tuple[bool, str]:
    """Register or remove JARVIS AI from Windows current-user Startup (HKCU Run)."""
    if os.name != "nt":
        return False, "Windows Startup registration is only available on Windows."
    try:
        import winreg

        run_key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        app_name = "JARVIS_AI"
        pythonw = BASE_DIR / ".venv" / "Scripts" / "pythonw.exe"
        python_exe = pythonw if pythonw.exists() else (BASE_DIR / ".venv" / "Scripts" / "python.exe")
        entry_py = BASE_DIR / "jarvis_desktop.py"
        bg_flag = " --background" if background else ""
        command = f'"{python_exe}" "{entry_py}"{bg_flag}'

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key_path, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, command)
                return True, "JARVIS enabled for automatic Windows startup."
            try:
                winreg.DeleteValue(key, app_name)
            except FileNotFoundError:
                pass
            return True, "JARVIS removed from Windows startup."
    except Exception as exc:
        logging.getLogger(__name__).warning("Autostart update failed: %s", exc)
        return False, f"Could not update Windows startup setting: {exc}"
