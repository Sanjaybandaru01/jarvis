"""Central JARVIS assistant orchestrator coordinating AI, voice, memory, and automation."""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from typing import Any

from automation.app_launcher import ActionResult, AppLauncher
from automation.browser_control import BrowserController
from automation.file_manager import SafeFileManager
from automation.pc_control import PCController
from automation.productivity_tools import ProductivityTools
from automation.reminders import ReminderManager
from automation.screenshot import ScreenshotManager
from automation.system_info import SystemInfoProvider
from core.ai_brain import AIBrain, AIBrainError
from core.command_handler import CommandHandler, PendingConfirmation
from core.config import ConfigManager
from core.conversation_memory import ConversationMemory
from core.event_manager import AssistantState, EventManager
from database.db_manager import DatabaseManager
from voice.audio_manager import AudioManager
from voice.speech_recognition import SpeechRecognizerEngine
from voice.text_to_speech import TextToSpeechEngine
from voice.wake_word import WakeWordListener

logger = logging.getLogger(__name__)


def sanitize_for_speech(text: str) -> str:
    """Clean URLs, markdown symbols, and source blocks so TTS sounds crisp and natural."""
    if not text:
        return ""
    lines = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.lower().startswith("source:"):
            continue
        line = re.sub(r"https?://\S+", "", line)
        line = re.sub(r"[*_`#>]+", "", line)
        line = re.sub(r"\s{2,}", " ", line).strip(" -•:")
        if line:
            lines.append(line)
    cleaned = ". ".join(lines)
    cleaned = re.sub(r"\.\.+", ".", cleaned)
    return cleaned.strip()


@dataclass
class AssistantTurnResult:
    """Outcome of processing a single user input turn."""

    user_text: str
    reply: str
    action_name: str = ""
    action_result: ActionResult | None = None
    pending_confirmation: PendingConfirmation | None = None
    error: str = ""


class JarvisAssistant:
    """High-level facade connecting all JARVIS subsystems."""

    def __init__(
        self,
        config: ConfigManager | None = None,
        db: DatabaseManager | None = None,
        events: EventManager | None = None,
        ai_brain: AIBrain | None = None,
    ) -> None:
        self.db = db or (config.db if config else DatabaseManager("database/jarvis.db"))
        self.config = config or ConfigManager(db=self.db)
        self.events = events or EventManager()

        self.memory = ConversationMemory(db=self.db, config=self.config)
        self.ai_brain = ai_brain or AIBrain(config=self.config)

        # Automation subsystems
        self.app_launcher = AppLauncher()
        self.browser = BrowserController()
        self.system_info = SystemInfoProvider()
        self.file_manager = SafeFileManager()
        self.pc_control = PCController()
        self.productivity_tools = ProductivityTools(file_manager=self.file_manager, events=self.events)
        self.screenshot_manager = ScreenshotManager()
        self.reminder_manager = ReminderManager(db=self.db, events=self.events)

        self.command_handler = CommandHandler(
            db=self.db,
            memory=self.memory,
            app_launcher=self.app_launcher,
            browser=self.browser,
            system_info=self.system_info,
            file_manager=self.file_manager,
            screenshot_manager=self.screenshot_manager,
            reminder_manager=self.reminder_manager,
            pc_control=self.pc_control,
            tools=self.productivity_tools,
            config=self.config,
        )

        # Voice subsystems
        self.audio_manager = AudioManager()
        self.speech_engine = SpeechRecognizerEngine(
            config=self.config,
            level_callback=self._on_audio_level,
        )
        self.tts_engine = TextToSpeechEngine(
            config=self.config,
            audio_manager=self.audio_manager,
            level_callback=self._on_audio_level,
        )
        self.wake_word_listener = WakeWordListener(
            config=self.config,
            speech_engine=self.speech_engine,
            audio_manager=self.audio_manager,
            on_wake=self._handle_wake_event,
            on_error=self._handle_wake_error,
        )

        self._active_cancel_event = threading.Event()
        self._pending_confirmation: PendingConfirmation | None = None

    def start_background_services(self) -> None:
        """Start background reminder scheduler and wake-word listener (if manually enabled)."""
        self.memory.ensure_conversation()
        self.reminder_manager.start()
        if self.config.get("wake_word_enabled", False):
            self.wake_word_listener.start()
        self.events.set_state(AssistantState.ONLINE, "Systems ready")

    def shutdown(self) -> None:
        """Gracefully stop all background services and audio playback."""
        self.cancel_active_request()
        self.wake_word_listener.stop()
        self.reminder_manager.stop()
        self.tts_engine.stop()

    def _on_audio_level(self, level: float, source: str) -> None:
        self.events.emit("audio_level", level, source)

    def _handle_wake_event(self, trailing_command: str) -> None:
        self.events.emit("wake_word_triggered", trailing_command)

    def _handle_wake_error(self, message: str) -> None:
        self.events.emit("wake_word_error", message)

    def cancel_active_request(self) -> None:
        """Cancel any in-flight AI/voice request and stop TTS playback."""
        self._active_cancel_event.set()
        self.tts_engine.stop()

    # ------------------------------------------------------------------
    # Text / Command Processing
    # ------------------------------------------------------------------
    def process_user_message(
        self,
        user_text: str,
        cancel_event: threading.Event | None = None,
    ) -> AssistantTurnResult:
        """Process a user text/voice transcript through command routing or Groq AI."""
        clean = (user_text or "").strip()
        if not clean:
            return AssistantTurnResult(user_text="", reply="", error="Empty message.")

        effective_cancel = cancel_event or threading.Event()
        self._active_cancel_event = effective_cancel

        self.memory.add_message("user", clean)
        self.events.set_state(AssistantState.PROCESSING, "Analyzing request")

        # 0. Voice approval/cancellation when a consequential action is awaiting confirmation
        if self._pending_confirmation is not None:
            stripped = self.command_handler._strip_wake_prefix(clean)
            low_clean = stripped.lower().strip().rstrip(".!?")
            if low_clean in ("yes", "confirm", "send", "send it", "proceed", "ok", "okay", "do it", "approve"):
                pending = self._pending_confirmation
                self._pending_confirmation = None
                return self.execute_confirmed_action(pending)
            if low_clean in ("no", "cancel", "stop", "abort", "never mind", "dont", "don't"):
                desc = self._pending_confirmation.description
                self._pending_confirmation = None
                cancel_msg = f"Cancelled: {desc}."
                self.memory.add_message("assistant", cancel_msg)
                return AssistantTurnResult(user_text=clean, reply=cancel_msg, action_name="confirmation_cancelled")

        # 1. Check allowlisted local command handler first
        confirm_required = bool(self.config.get("confirm_consequential_actions", True))
        cmd_res = self.command_handler.handle(clean, confirm_consequential=confirm_required)
        if cmd_res.handled:
            if cmd_res.action_name:
                self.events.emit("automation_action", cmd_res.action_name, cmd_res.reply)

            self._pending_confirmation = cmd_res.pending_confirmation
            # Store assistant reply unless waiting for confirmation
            if cmd_res.pending_confirmation is None:
                self.memory.add_message("assistant", cmd_res.reply)
            return AssistantTurnResult(
                user_text=clean,
                reply=cmd_res.reply,
                action_name=cmd_res.action_name,
                action_result=cmd_res.action_result,
                pending_confirmation=cmd_res.pending_confirmation,
            )

        # 2. Otherwise query Groq AI Brain with bounded context + saved memories
        self.events.set_state(AssistantState.THINKING, "Consulting Groq AI")
        try:
            history = self.memory.get_context_for_ai()
            memories_block = self.memory.format_memories_for_prompt(limit=15)
            payload = self.ai_brain.build_messages(
                history=history,
                user_prompt=clean,
                memories_context=memories_block,
            )
            ai_reply = self.ai_brain.generate_response(
                messages=payload,
                cancel_event=effective_cancel,
            )
            self.memory.add_message("assistant", ai_reply.text)
            return AssistantTurnResult(user_text=clean, reply=ai_reply.text)
        except AIBrainError as exc:
            err_msg = str(exc)
            self.events.set_state(AssistantState.ERROR, err_msg)
            return AssistantTurnResult(user_text=clean, reply=err_msg, error=err_msg)
        except Exception as exc:
            err_msg = f"Unexpected assistant error: {exc}"
            logger.exception(err_msg)
            self.events.set_state(AssistantState.ERROR, err_msg)
            return AssistantTurnResult(user_text=clean, reply=err_msg, error=err_msg)

    def execute_confirmed_action(self, pending: PendingConfirmation) -> AssistantTurnResult:
        """Run a consequential action after user approval and record the outcome."""
        self._pending_confirmation = None
        res = self.command_handler.execute_confirmed_action(pending)
        self.memory.add_message("assistant", res.message)
        return AssistantTurnResult(
            user_text=pending.description,
            reply=res.message,
            action_name=pending.action_type,
            action_result=res,
        )

    # ------------------------------------------------------------------
    # Voice / Playback Controls
    # ------------------------------------------------------------------
    def speak_response(self, text: str) -> bool:
        """Speak text synchronously on a worker thread while updating state."""
        spoken_text = sanitize_for_speech(text)
        if not spoken_text or self.config.get("muted", False) or not self.config.get("voice_output_enabled", True):
            self.events.set_state(AssistantState.IDLE, "Ready")
            return True

        self.wake_word_listener.pause()
        self.events.set_state(AssistantState.SPEAKING, "Speaking response")
        try:
            completed = self.tts_engine.speak_blocking(spoken_text)
            return completed
        finally:
            self.events.set_state(AssistantState.IDLE, "Ready")
            if self.config.get("wake_word_enabled", False):
                self.wake_word_listener.resume()

    def stop_speaking(self) -> None:
        """Stop TTS playback immediately."""
        self.tts_engine.stop()
        self.events.set_state(AssistantState.IDLE, "Speech stopped")
        if self.config.get("wake_word_enabled", False):
            self.wake_word_listener.resume()

    def set_wake_word_enabled(self, enabled: bool) -> None:
        """Enable or disable 'Hey Jarvis' wake-word detection."""
        self.config.set("wake_word_enabled", bool(enabled))
        if enabled:
            self.wake_word_listener.start()
        else:
            self.wake_word_listener.stop()
