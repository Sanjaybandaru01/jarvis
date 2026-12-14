"""Allowlisted, validated command interpreter and dispatcher for JARVIS AI.

Handles wake-phrase stripping ('Hey Jarvis'), exact percentage volume and
brightness control, media playback, browser/app/window automation, file
management, weather, timers, finance/unit converters, reminders, shopping
lists, and routines, while requiring confirmation for consequential actions
and blocking arbitrary AI-generated shell execution.
"""

from __future__ import annotations

import ast
import logging
import operator
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from automation.app_launcher import ActionResult, AppLauncher
from automation.browser_control import BrowserController
from automation.file_manager import SafeFileManager
from automation.pc_control import PCController
from automation.productivity_tools import ProductivityTools
from automation.reminders import ReminderManager
from automation.screenshot import ScreenshotManager
from automation.system_info import SystemInfoProvider
from core.config import ConfigManager
from core.conversation_memory import ConversationMemory
from database.db_manager import DatabaseManager

logger = logging.getLogger(__name__)

_MATH_BIN_OPS: dict[type[ast.AST], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_MATH_UNARY_OPS: dict[type[ast.AST], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def safe_calculate(expression: str) -> float:
    """Safely evaluate a basic arithmetic expression using Python's AST."""
    cleaned = expression.strip().replace("^", "**").replace("×", "*").replace("÷", "/")
    if len(cleaned) > 120:
        raise ValueError("Expression is too long.")
    node = ast.parse(cleaned, mode="eval")

    def _eval(n: ast.AST) -> float:
        if isinstance(n, ast.Expression):
            return _eval(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _MATH_BIN_OPS:
            left = _eval(n.left)
            right = _eval(n.right)
            if isinstance(n.op, ast.Pow) and abs(right) > 100:
                raise ValueError("Exponent too large.")
            return _MATH_BIN_OPS[type(n.op)](left, right)
        if isinstance(n, ast.UnaryOp) and type(n.op) in _MATH_UNARY_OPS:
            return _MATH_UNARY_OPS[type(n.op)](_eval(n.operand))
        raise ValueError("Only basic arithmetic numbers and operators (+, -, *, /, %, **) are supported.")

    return _eval(node)


@dataclass
class PendingConfirmation:
    """Represents a consequential action awaiting explicit user approval."""

    action_type: str
    description: str
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class CommandResponse:
    """Result of attempting to handle a user message as a local command."""

    handled: bool
    reply: str = ""
    action_name: str = ""
    action_result: ActionResult | None = None
    pending_confirmation: PendingConfirmation | None = None


class CommandHandler:
    """Validates and dispatches allowlisted local commands."""

    def __init__(
        self,
        db: DatabaseManager,
        memory: ConversationMemory,
        app_launcher: AppLauncher | None = None,
        browser: BrowserController | None = None,
        system_info: SystemInfoProvider | None = None,
        file_manager: SafeFileManager | None = None,
        screenshot_manager: ScreenshotManager | None = None,
        reminder_manager: ReminderManager | None = None,
        pc_control: PCController | None = None,
        tools: ProductivityTools | None = None,
        config: ConfigManager | None = None,
    ) -> None:
        self.db = db
        self.memory = memory
        self.config = config or memory.config
        self.app_launcher = app_launcher or AppLauncher()
        self.browser = browser or BrowserController()
        self.system_info = system_info or SystemInfoProvider()
        self.file_manager = file_manager or SafeFileManager()
        self.screenshot_manager = screenshot_manager or ScreenshotManager()
        self.reminder_manager = reminder_manager or ReminderManager(db)
        self.pc_control = pc_control or PCController()
        self.tools = tools or ProductivityTools(file_manager=self.file_manager)

    @staticmethod
    def _strip_wake_prefix(raw_text: str) -> str:
        """Strip leading 'Hey Jarvis' / 'Jarvis' / 'Please' addressing."""
        cleaned = (raw_text or "").strip()
        wake_stripped = re.sub(
            r"^(?:(?:hey|hi|ok|okay)\s+)?jarvis[\s,:\-!]+",
            "",
            cleaned,
            count=1,
            flags=re.IGNORECASE,
        ).strip()
        if wake_stripped:
            cleaned = wake_stripped
        # Also strip trailing ', jarvis'
        cleaned = re.sub(r"[\s,]+jarvis$", "", cleaned, count=1, flags=re.IGNORECASE).strip()
        please_stripped = re.sub(r"^please[\s,]+", "", cleaned, count=1, flags=re.IGNORECASE).strip()
        return please_stripped or cleaned

    def handle(self, user_text: str, confirm_consequential: bool = True) -> CommandResponse:
        """Inspect user input and run an allowlisted command if matched."""
        raw = (user_text or "").strip()
        if not raw:
            return CommandResponse(handled=False)

        # Bare wake word only ("Hey Jarvis", "Jarvis")
        if re.fullmatch(
            r"(?:(?:hey|hi|ok|okay)\s+)?jarvis",
            raw.lower().strip().rstrip(".!?"),
        ):
            return CommandResponse(handled=True, action_name="wake_ack", reply="Yes, I'm listening.")

        text = self._strip_wake_prefix(raw)
        lowered = text.lower().strip().rstrip(".!?")

        # 0. Security guard: reject arbitrary AI-generated shell execution
        if re.match(r"^(?:run|execute)\s+(?:shell|bash|cmd|powershell|terminal)\b", lowered):
            return CommandResponse(
                handled=True,
                action_name="security_block",
                reply="For security, I cannot execute arbitrary shell commands. Say 'Open PowerShell' or 'Open Command Prompt' to open them directly.",
            )

        for handler_fn in (
            lambda: self._try_conversational_and_voice_settings(raw, text, lowered),
            lambda: self._try_pc_and_media_control(text, lowered, confirm_consequential),
            lambda: self._try_chained_command(text, lowered, confirm_consequential),
            lambda: self._try_productivity_and_system(text, lowered, confirm_consequential),
            lambda: self._try_files_apps_and_web(text, lowered, confirm_consequential),
        ):
            res = handler_fn()
            if res is not None:
                return res

        return CommandResponse(handled=False)

    # ------------------------------------------------------------------
    # 1. Conversational & Voice / Mode Settings
    # ------------------------------------------------------------------
    def _try_conversational_and_voice_settings(self, raw: str, text: str, lowered: str) -> CommandResponse | None:
        raw_low = raw.lower().strip().rstrip(".!?")

        if re.fullmatch(r"(?:jarvis\s+)?(?:shutdown|shut\s+down|deactivate)(?:\s+jarvis|\s+background|\s+mode)?", raw_low) or lowered in ("shutdown", "shut down", "deactivate"):
            return CommandResponse(
                handled=True,
                action_name="shutdown_background",
                reply="Shutting down background mode. Re-enable me manually when you need me.",
            )

        if lowered in ("stop listening", "go to sleep", "sleep mode"):
            return CommandResponse(
                handled=True,
                action_name="sleep_listening",
                reply="Going to sleep. Say Hey Jarvis whenever you need me.",
            )

        if lowered in ("wake up", "start listening", "listen"):
            return CommandResponse(
                handled=True,
                action_name="wake_listening",
                reply="I'm awake and listening.",
            )

        if lowered in ("stop", "stop speaking", "be quiet", "silence"):
            return CommandResponse(handled=True, action_name="stop_speaking", reply="Stopped.")

        if lowered in ("are you listening", "are you there", "jarvis are you listening"):
            return CommandResponse(handled=True, action_name="listening_check", reply="Yes, I am listening.")

        if lowered in ("good morning", "good afternoon", "good evening"):
            return CommandResponse(handled=True, action_name="greeting", reply=self.system_info.get_daily_greeting())

        if lowered in ("goodbye", "bye", "bye jarvis", "see you later"):
            return CommandResponse(handled=True, action_name="goodbye", reply="Goodbye. Call me anytime.")

        if lowered in ("who are you", "what is your name"):
            return CommandResponse(
                handled=True,
                action_name="identity",
                reply="I am JARVIS, your personal desktop AI assistant.",
            )

        if lowered == "what can you do":
            return CommandResponse(
                handled=True,
                action_name="capabilities",
                reply=(
                    "I can answer questions, open and close apps, control volume and brightness by exact percentage, "
                    "play and control YouTube or music, manage files and folders, check weather, set reminders and timers, "
                    "and assist with WhatsApp messages after your confirmation."
                ),
            )

        if lowered == "what is my name":
            mems = self.memory.search_memories("name", limit=5)
            for m in mems:
                match = re.search(r"(?:my name is|user(?:'s)? name is|called)\s+([A-Za-z0-9 _-]+)", m["content"], re.IGNORECASE)
                if match:
                    return CommandResponse(handled=True, action_name="user_name", reply=f"Your name is {match.group(1).strip()}.")
            return CommandResponse(
                handled=True,
                action_name="user_name",
                reply="I don't have your name saved yet. Say 'Remember that my name is ...' to save it.",
            )

        if lowered in ("repeat that", "say that again", "repeat"):
            msgs = self.memory.get_current_messages(limit=8)
            for m in reversed(msgs):
                if m.get("role") == "assistant" and m.get("content"):
                    return CommandResponse(handled=True, action_name="repeat", reply=m["content"])
            return CommandResponse(handled=True, action_name="repeat", reply="There is nothing recent to repeat.")

        if lowered in ("speak louder", "talk louder", "louder voice"):
            vol = min(1.0, round(float(self.config.get("voice_volume", 0.9)) + 0.15, 2))
            self.config.set("voice_volume", vol)
            return CommandResponse(handled=True, action_name="voice_volume", reply=f"Voice volume set to {int(vol * 100)}%.")

        if lowered in ("speak softer", "speak quieter", "lower your voice"):
            vol = max(0.1, round(float(self.config.get("voice_volume", 0.9)) - 0.15, 2))
            self.config.set("voice_volume", vol)
            return CommandResponse(handled=True, action_name="voice_volume", reply=f"Voice volume set to {int(vol * 100)}%.")

        if lowered in ("speak slower", "talk slower"):
            spd = max(0.5, round(float(self.config.get("speech_speed", 1.0)) - 0.15, 2))
            self.config.set("speech_speed", spd)
            return CommandResponse(handled=True, action_name="voice_speed", reply=f"Speaking speed set to {spd}x.")

        if lowered in ("speak faster", "talk faster"):
            spd = min(2.0, round(float(self.config.get("speech_speed", 1.0)) + 0.15, 2))
            self.config.set("speech_speed", spd)
            return CommandResponse(handled=True, action_name="voice_speed", reply=f"Speaking speed set to {spd}x.")

        if lowered in ("change your voice", "switch voice", "change voice"):
            cur = str(self.config.get("tts_gender_preference", "male")).lower()
            nxt = "female" if cur == "male" else "male"
            self.config.set("tts_gender_preference", nxt)
            self.config.set("tts_voice", "")
            return CommandResponse(handled=True, action_name="change_voice", reply=f"Switched to {nxt} voice.")

        if lowered in ("switch to text mode", "text mode"):
            self.config.set("voice_output_enabled", False)
            return CommandResponse(handled=True, action_name="text_mode", reply="Switched to text mode.")

        if lowered in ("switch to voice mode", "voice mode"):
            self.config.set("voice_output_enabled", True)
            self.config.set("muted", False)
            return CommandResponse(handled=True, action_name="voice_mode", reply="Switched to voice mode.")

        if lowered in ("turn off my microphone", "turn off microphone", "mute microphone"):
            self.config.set("muted", True)
            return CommandResponse(handled=True, action_name="mute_mic", reply="Microphone and voice output muted.")

        if lowered in ("tell me a joke", "joke"):
            return CommandResponse(handled=True, action_name="joke", reply=self.tools.random_joke())

        if lowered in ("tell me something interesting", "tell me a fun fact", "interesting fact"):
            return CommandResponse(handled=True, action_name="fact", reply=self.tools.random_fact())

        return None

    # ------------------------------------------------------------------
    # 2. Percentage Volume / Brightness, Media, Typing, Window & Power
    # ------------------------------------------------------------------
    def _try_pc_and_media_control(
        self, text: str, lowered: str, confirm_consequential: bool
    ) -> CommandResponse | None:
        # Exact Volume: "increase volume max", "set volume to 70%", "volume 45%", "increase volume by 20%"
        vol_exact = re.match(
            r"^(?:set|increase|decrease|raise|lower|turn|make|change)?\s*(?:music\s+|system\s+)?volume\s+(?:to\s+|at\s+)?(max|maximum|full|min|minimum|zero|\d{1,3})\s*%?$",
            lowered,
        )
        if vol_exact:
            token = vol_exact.group(1)
            pct = 100 if token in ("max", "maximum", "full") else (0 if token in ("min", "minimum", "zero") else int(token))
            res = self.pc_control.set_volume_percent(pct)
            return CommandResponse(handled=True, action_name="set_volume", reply=res.message, action_result=res)

        vol_delta_up = re.match(
            r"^(?:increase|raise|turn\s+up)\s+(?:the\s+)?(?:music\s+|system\s+)?volume(?:\s+by\s+(\d{1,3})\s*%?)?$",
            lowered,
        )
        if vol_delta_up or lowered in ("volume up", "louder"):
            amt = int(vol_delta_up.group(1)) if (vol_delta_up and vol_delta_up.group(1)) else 15
            res = self.pc_control.volume_up(amount=amt)
            return CommandResponse(handled=True, action_name="volume_up", reply=res.message, action_result=res)

        vol_delta_dn = re.match(
            r"^(?:decrease|lower|turn\s+down)\s+(?:the\s+)?(?:music\s+|system\s+)?volume(?:\s+by\s+(\d{1,3})\s*%?)?$",
            lowered,
        )
        if vol_delta_dn or lowered in ("volume down", "quieter"):
            amt = int(vol_delta_dn.group(1)) if (vol_delta_dn and vol_delta_dn.group(1)) else 15
            res = self.pc_control.volume_down(amount=amt)
            return CommandResponse(handled=True, action_name="volume_down", reply=res.message, action_result=res)

        if lowered in ("mute volume", "mute audio", "mute sound", "mute system"):
            res = self.pc_control.set_mute(True)
            return CommandResponse(handled=True, action_name="volume_mute", reply=res.message, action_result=res)
        if lowered in ("unmute volume", "unmute audio", "unmute sound", "unmute system"):
            res = self.pc_control.set_mute(False)
            return CommandResponse(handled=True, action_name="volume_unmute", reply=res.message, action_result=res)

        # Exact Brightness: "set brightness to 80%", "brightness max", "increase brightness by 20%"
        bri_exact = re.match(
            r"^(?:set|increase|decrease|raise|lower|turn|make|change)?\s*(?:screen\s+)?brightness\s+(?:to\s+|at\s+)?(max|maximum|full|min|minimum|zero|\d{1,3})\s*%?$",
            lowered,
        )
        if bri_exact:
            token = bri_exact.group(1)
            pct = 100 if token in ("max", "maximum", "full") else (0 if token in ("min", "minimum", "zero") else int(token))
            res = self.pc_control.set_brightness_percent(pct)
            return CommandResponse(handled=True, action_name="set_brightness", reply=res.message, action_result=res)

        bri_up = re.match(r"^(?:increase|raise|turn\s+up)\s+(?:the\s+)?brightness(?:\s+by\s+(\d{1,3})\s*%?)?$", lowered)
        if bri_up or lowered == "brightness up":
            amt = int(bri_up.group(1)) if (bri_up and bri_up.group(1)) else 15
            res = self.pc_control.adjust_brightness(amt)
            return CommandResponse(handled=True, action_name="brightness_up", reply=res.message, action_result=res)

        bri_dn = re.match(r"^(?:decrease|lower|turn\s+down)\s+(?:the\s+)?brightness(?:\s+by\s+(\d{1,3})\s*%?)?$", lowered)
        if bri_dn or lowered == "brightness down":
            amt = int(bri_dn.group(1)) if (bri_dn and bri_dn.group(1)) else 15
            res = self.pc_control.adjust_brightness(-amt)
            return CommandResponse(handled=True, action_name="brightness_down", reply=res.message, action_result=res)

        # YouTube & Music Playback
        yt_play = re.match(
            r"^(?:open\s+youtube\s+(?:and\s+)?)?play\s+(.+?)\s+(?:on|from|in)\s+youtube$",
            text,
            re.IGNORECASE,
        )
        if yt_play:
            yt_q = yt_play.group(1).strip()
            if yt_q.lower() in ("music", "song", "songs", "a song", "some music"):
                yt_q = "trending music"
            res = self.pc_control.play_youtube(yt_q)
            return CommandResponse(handled=True, action_name="play_youtube", reply=res.message, action_result=res)

        yt_play_direct = re.match(r"^open\s+youtube\s+(?:and\s+)?play\s+(.+)$", text, re.IGNORECASE)
        if yt_play_direct:
            res = self.pc_control.play_youtube(yt_play_direct.group(1).strip())
            return CommandResponse(handled=True, action_name="play_youtube", reply=res.message, action_result=res)

        if lowered in ("play relaxing music", "play motivational songs", "play my favourite playlist", "play my favorite playlist", "play a movie trailer"):
            query_map = {
                "play relaxing music": "relaxing instrumental music",
                "play motivational songs": "motivational workout songs",
                "play my favourite playlist": "top hits playlist",
                "play my favorite playlist": "top hits playlist",
                "play a movie trailer": "latest movie trailer",
            }
            res = self.pc_control.play_youtube(query_map[lowered])
            return CommandResponse(handled=True, action_name="play_youtube", reply=res.message, action_result=res)

        if lowered in (
            "play", "pause", "resume", "play video", "pause video", "resume video",
            "play music", "pause music", "resume music", "pause youtube", "play youtube",
        ):
            res = self.pc_control.media_play_pause()
            return CommandResponse(handled=True, action_name="media_play_pause", reply=res.message, action_result=res)

        if lowered in ("stop video", "stop playing", "stop music", "stop media", "stop youtube"):
            res = self.pc_control.media_stop()
            return CommandResponse(handled=True, action_name="media_stop", reply=res.message, action_result=res)

        if lowered in ("next video", "next track", "next song", "skip video", "skip track", "skip song", "skip this song"):
            res = self.pc_control.media_next()
            return CommandResponse(handled=True, action_name="media_next", reply=res.message, action_result=res)

        if lowered in ("previous video", "previous track", "previous song", "prev track", "play the previous song"):
            res = self.pc_control.media_previous()
            return CommandResponse(handled=True, action_name="media_previous", reply=res.message, action_result=res)

        # Power & Security Actions
        if lowered in ("lock my computer", "lock computer", "lock screen", "enable screen lock"):
            res = self.pc_control.lock_computer()
            return CommandResponse(handled=True, action_name="lock_computer", reply=res.message, action_result=res)

        if lowered in ("put my computer to sleep", "sleep computer", "sleep my computer"):
            if confirm_consequential:
                return CommandResponse(
                    handled=True,
                    action_name="sleep_computer",
                    reply="Please confirm to put your computer to sleep.",
                    pending_confirmation=PendingConfirmation(
                        action_type="sleep_computer",
                        description="Put computer to sleep",
                    ),
                )
            res = self.pc_control.put_to_sleep()
            return CommandResponse(handled=True, action_name="sleep_computer", reply=res.message, action_result=res)

        if lowered in ("cancel shutdown", "abort shutdown", "stop computer shutdown"):
            res = self.pc_control.cancel_shutdown()
            return CommandResponse(handled=True, action_name="cancel_shutdown", reply=res.message, action_result=res)

        sched_shut = re.match(
            r"^(?:shut\s*down|restart)\s+(?:my\s+)?computer(?:\s+(?:after|in)\s+(\d+)\s*(minute|minutes|min|mins|second|seconds|sec|secs|hour|hours))?$",
            lowered,
        )
        if sched_shut:
            is_restart = lowered.startswith("restart")
            secs = 10
            if sched_shut.group(1):
                amt = int(sched_shut.group(1))
                unit = sched_shut.group(2) or "seconds"
                secs = amt * 3600 if unit.startswith("hour") else (amt * 60 if unit.startswith("min") else amt)
            action_word = "restart" if is_restart else "shut down"
            if confirm_consequential:
                return CommandResponse(
                    handled=True,
                    action_name="power_action",
                    reply=f"Please confirm to {action_word} your computer.",
                    pending_confirmation=PendingConfirmation(
                        action_type="power_action",
                        description=f"{action_word.capitalize()} computer (delay {secs}s)",
                        payload={"delay_secs": secs, "restart": is_restart},
                    ),
                )
            res = self.pc_control.schedule_shutdown(delay_secs=secs, restart=is_restart)
            return CommandResponse(handled=True, action_name="power_action", reply=res.message, action_result=res)

        if lowered in ("record my screen", "start screen recording", "stop screen recording"):
            res = self.pc_control.record_screen()
            return CommandResponse(handled=True, action_name="record_screen", reply=res.message, action_result=res)

        # Typing
        type_match = re.match(r"^(?:type|write|dictate)\s+(.+)$", text, re.IGNORECASE)
        if type_match and "email" not in lowered and "post" not in lowered:
            res = self.pc_control.type_text(type_match.group(1).strip())
            return CommandResponse(handled=True, action_name="type_text", reply=res.message, action_result=res)

        # Scroll percentage / top / bottom
        scroll_pct = re.match(r"^scroll\s+(down|up)(?:\s+(\d{1,3})\s*%?)?$", lowered)
        if scroll_pct:
            direction = scroll_pct.group(1)
            if scroll_pct.group(2):
                res = self.pc_control.scroll_percent(direction, int(scroll_pct.group(2)))
            else:
                res = self.pc_control.scroll(-500 if direction == "down" else 500)
            return CommandResponse(handled=True, action_name="scroll", reply=res.message, action_result=res)

        if lowered in ("page down",):
            res = self.pc_control.scroll(-500)
            return CommandResponse(handled=True, action_name="scroll", reply=res.message, action_result=res)
        if lowered in ("page up",):
            res = self.pc_control.scroll(500)
            return CommandResponse(handled=True, action_name="scroll", reply=res.message, action_result=res)

        # Shortcuts
        shortcut_map: dict[str, tuple[tuple[str, ...], str]] = {
            "new tab": (("ctrl", "t"), "Opened a new tab."),
            "open a new browser tab": (("ctrl", "t"), "Opened a new tab."),
            "open new tab": (("ctrl", "t"), "Opened a new tab."),
            "close tab": (("ctrl", "w"), "Closed current tab."),
            "close this tab": (("ctrl", "w"), "Closed current tab."),
            "switch to the next tab": (("ctrl", "tab"), "Switched to next tab."),
            "next tab": (("ctrl", "tab"), "Switched to next tab."),
            "previous tab": (("ctrl", "shift", "tab"), "Switched to previous tab."),
            "bookmark this page": (("ctrl", "d"), "Opened bookmark prompt."),
            "refresh": (("ctrl", "r"), "Refreshing page."),
            "refresh page": (("ctrl", "r"), "Refreshing page."),
            "refresh this page": (("ctrl", "r"), "Refreshing page."),
            "reload page": (("ctrl", "r"), "Reloading page."),
            "go back": (("alt", "left"), "Going back."),
            "go forward": (("alt", "right"), "Going forward."),
            "minimize all windows": (("win", "m"), "Minimized all windows."),
            "restore all windows": (("win", "shift", "m"), "Restored windows."),
            "show my desktop": (("win", "d"), "Showing desktop."),
            "minimize window": (("win", "down"), "Minimized window."),
            "minimize": (("win", "down"), "Minimized window."),
            "maximize window": (("win", "up"), "Maximized window."),
            "maximize": (("win", "up"), "Maximized window."),
            "close the current window": (("alt", "f4"), "Closed current window."),
            "close current window": (("alt", "f4"), "Closed current window."),
            "close this window": (("alt", "f4"), "Closed active window."),
            "close window": (("alt", "f4"), "Closed active window."),
            "close active window": (("alt", "f4"), "Closed active window."),
            "close it": (("alt", "f4"), "Closed active window."),
            "close this": (("alt", "f4"), "Closed active window."),
            "switch to the next window": (("alt", "tab"), "Switched window."),
            "switch window": (("alt", "tab"), "Switched window."),
            "next window": (("alt", "tab"), "Switched window."),
            "copy": (("ctrl", "c"), "Copied."),
            "paste": (("ctrl", "v"), "Pasted."),
            "undo": (("ctrl", "z"), "Undid last action."),
            "save": (("ctrl", "s"), "Saved."),
            "select all": (("ctrl", "a"), "Selected all."),
        }
        if lowered in shortcut_map:
            keys, label = shortcut_map[lowered]
            res = self.pc_control.hotkey(*keys, label=label)
            return CommandResponse(handled=True, action_name="shortcut", reply=res.message, action_result=res)

        key_map: dict[str, tuple[str, str]] = {
            "press enter": ("enter", "Pressed Enter."),
            "hit enter": ("enter", "Pressed Enter."),
            "press space": ("space", "Pressed Space."),
            "press escape": ("esc", "Pressed Escape."),
            "fullscreen": ("f", "Toggled fullscreen."),
            "full screen": ("f", "Toggled fullscreen."),
            "exit fullscreen": ("f", "Toggled fullscreen."),
            "scroll to top": ("home", "Scrolled to top."),
            "scroll to bottom": ("end", "Scrolled to bottom."),
        }
        if lowered in key_map:
            k, label = key_map[lowered]
            res = self.pc_control.press_key(k, label=label)
            return CommandResponse(handled=True, action_name="press_key", reply=res.message, action_result=res)

        find_match = re.match(r"^(?:find|search\s+in\s+page)\s+(.+)$", text, re.IGNORECASE)
        if find_match and "file" not in lowered and "nearby" not in lowered and "duplicate" not in lowered and "latest" not in lowered:
            res = self.pc_control.find_in_page(find_match.group(1).strip())
            return CommandResponse(handled=True, action_name="find_in_page", reply=res.message, action_result=res)

        copy_clip = re.match(r"^copy\s+(?:a\s+)?message\s+to\s+clipboard[:\s]+(.+)$", text, re.IGNORECASE)
        if copy_clip:
            import pyperclip

            pyperclip.copy(copy_clip.group(1).strip())
            return CommandResponse(handled=True, action_name="clipboard_copy", reply="Copied message to clipboard.")

        return None

    # ------------------------------------------------------------------
    # 3. Chained Multi-Step Commands
    # ------------------------------------------------------------------
    def _try_chained_command(self, text: str, lowered: str, confirm_consequential: bool) -> CommandResponse | None:
        if "whatsapp" in lowered:
            return None

        if re.match(r"^open\s+google\s+and\s+(?:search\s+(?:for\s+)?|open\s+)youtube$", lowered):
            res = self.browser.open_website("youtube")
            return CommandResponse(handled=True, action_name="open_website", reply=res.message, action_result=res)

        app_and_type = re.match(
            r"^(?:open|launch|start)\s+(.+?)\s+(?:and|then)\s+(?:type|write|dictate)\s+(.+)$",
            text,
            re.IGNORECASE,
        )
        if app_and_type:
            app_name = app_and_type.group(1).strip()
            to_type = app_and_type.group(2).strip()
            if self.app_launcher.resolve_app(app_name) is not None:
                launch_res = self.app_launcher.launch(app_name)
                if not launch_res.success:
                    return CommandResponse(handled=True, action_name="launch_app", reply=launch_res.message, action_result=launch_res)
                time.sleep(0.9)
                type_res = self.pc_control.type_text(to_type)
                return CommandResponse(
                    handled=True,
                    action_name="chained_app_type",
                    reply=f"{launch_res.message} {type_res.message}",
                    action_result=type_res,
                )

        parts = re.split(r"\s+(?:and\s+then|then)\s+", text, maxsplit=1, flags=re.IGNORECASE)
        if len(parts) == 2:
            first_cmd, second_cmd = parts[0].strip(), parts[1].strip()
            r1 = self.handle(first_cmd, confirm_consequential=confirm_consequential)
            if r1.handled and r1.pending_confirmation is None:
                time.sleep(0.55)
                r2 = self.handle(second_cmd, confirm_consequential=confirm_consequential)
                if r2.handled:
                    return CommandResponse(
                        handled=True,
                        action_name=f"{r1.action_name}+{r2.action_name}",
                        reply=f"{r1.reply} {r2.reply}".strip(),
                        action_result=r2.action_result,
                        pending_confirmation=r2.pending_confirmation,
                    )
        return None

    # ------------------------------------------------------------------
    # 4. Time, Timers, Reminders, Weather, Diagnostics, Finance, Routines
    # ------------------------------------------------------------------
    def _try_productivity_and_system(
        self, text: str, lowered: str, confirm_consequential: bool
    ) -> CommandResponse | None:
        # Time & Date
        if re.fullmatch(r"(?:what(?:'s| is)?\s+(?:the\s+)?)?(?:current\s+)?time(?:\s+is\s+it)?(?:\s+now)?", lowered) or lowered in ("tell me the time", "time"):
            res = self.system_info.get_current_time()
            return CommandResponse(handled=True, action_name="get_time", reply=res.message, action_result=res)

        if re.fullmatch(r"(?:what(?:'s| is)?\s+)?(?:today'?s\s+|the\s+current\s+|the\s+)?date(?:\s+today|\s+is\s+it)?", lowered) or lowered in ("tell me the date", "date"):
            res = self.system_info.get_current_date()
            return CommandResponse(handled=True, action_name="get_date", reply=res.message, action_result=res)

        if lowered in ("what day is today", "what day is it", "what day is it today"):
            return CommandResponse(handled=True, action_name="get_day", reply=f"Today is {datetime.now().strftime('%A')}.")

        if lowered in ("what is tomorrow's date", "tomorrow's date", "what is the date tomorrow"):
            tmr = datetime.now() + timedelta(days=1)
            return CommandResponse(handled=True, action_name="get_tomorrow_date", reply=f"Tomorrow is {tmr.strftime('%A, %B %d, %Y')}.")

        # Timers, Alarms, Pomodoro & Study Sessions
        timer_match = re.match(
            r"^(?:set|start)\s+(?:a\s+)?(timer|pomodoro(?:\s+timer)?|study\s+session|focus\s+session)(?:\s+for\s+(\d+)\s*(second|seconds|sec|secs|minute|minutes|min|mins|hour|hours|hr|hrs))?$",
            lowered,
        )
        if timer_match:
            kind = timer_match.group(1)
            if timer_match.group(2):
                amt = int(timer_match.group(2))
                unit = timer_match.group(3) or "minutes"
                secs = amt * 3600 if unit.startswith(("hour", "hr")) else (amt * 60 if unit.startswith("min") else amt)
            elif "pomodoro" in kind:
                secs = 25 * 60
            elif "study" in kind or "focus" in kind:
                secs = 30 * 60
            else:
                secs = 10 * 60
            res = self.tools.start_timer(secs, label=kind.title())
            return CommandResponse(handled=True, action_name="start_timer", reply=res.message, action_result=res)

        study_min = re.match(r"^start\s+(?:a\s+)?(\d+)[- ]minute\s+(study|focus)\s+session$", lowered)
        if study_min:
            mins = int(study_min.group(1))
            res = self.tools.start_timer(mins * 60, label=f"{study_min.group(2).title()} session")
            return CommandResponse(handled=True, action_name="start_timer", reply=res.message, action_result=res)

        alarm_match = re.match(r"^set\s+(?:an\s+)?alarm\s+(?:for\s+)?(.+)$", text, re.IGNORECASE)
        if alarm_match:
            created = self.reminder_manager.create_reminder(title="Alarm", when_text=alarm_match.group(1).strip())
            return CommandResponse(
                handled=True,
                action_name="create_reminder",
                reply=f"Alarm set for {created['remind_at'].replace('T', ' ')[:16]}.",
            )

        rem_match = re.match(
            r"^(?:remind\s+me\s+to|set\s+(?:a\s+)?reminder\s+(?:to|for))\s+(.+?)\s+((?:in\s+\d+\s+\w+)|(?:at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?)|(?:tomorrow\b.*)|(?:every\s+.+))$",
            text,
            re.IGNORECASE,
        )
        if rem_match:
            title = rem_match.group(1).strip()
            when_str = rem_match.group(2).strip()
            when_clean = "in 2 hours" if when_str.lower().startswith("every") else when_str
            created = self.reminder_manager.create_reminder(title=title, when_text=when_clean)
            return CommandResponse(
                handled=True,
                action_name="create_reminder",
                reply=f"Reminder set: {created['title']}.",
                action_result=ActionResult(success=True, message="Reminder created.", data=created),
            )

        if lowered in ("what reminders do i have", "show my reminders", "list my reminders"):
            rems = self.reminder_manager.list_reminders(include_completed=False)
            if not rems:
                return CommandResponse(handled=True, action_name="list_reminders", reply="You have no active reminders.")
            summary = "; ".join(f"{r['title']}" for r in rems[:6])
            return CommandResponse(handled=True, action_name="list_reminders", reply=f"Active reminders: {summary}.")

        if lowered in ("cancel my reminder", "cancel reminder", "delete my reminder"):
            rems = self.reminder_manager.list_reminders(include_completed=False)
            if not rems:
                return CommandResponse(handled=True, action_name="cancel_reminder", reply="You have no active reminders to cancel.")
            self.reminder_manager.delete_reminder(int(rems[0]["id"]))
            return CommandResponse(handled=True, action_name="cancel_reminder", reply=f"Cancelled reminder: {rems[0]['title']}.")

        # Tasks & Shopping List
        shop_add = re.match(r"^add\s+(.+?)\s+to\s+(?:my\s+)?shopping\s+list$", text, re.IGNORECASE)
        if shop_add:
            item = shop_add.group(1).strip()
            self.db.add_task(title=f"[Shopping] {item}")
            return CommandResponse(handled=True, action_name="shopping_add", reply=f"Added {item} to your shopping list.")

        if lowered in ("track my shopping list", "show my shopping list", "what is on my shopping list"):
            items = [t["title"].removeprefix("[Shopping] ") for t in self.db.get_tasks(status="pending") if t["title"].startswith("[Shopping]")]
            if not items:
                return CommandResponse(handled=True, action_name="shopping_list", reply="Your shopping list is empty.")
            return CommandResponse(handled=True, action_name="shopping_list", reply="Shopping list: " + ", ".join(items))

        task_match = re.match(r"^(?:add\s+(?:a\s+)?(?:new\s+)?(?:task|to-do|todo)[:\s]+)(.+)$", text, re.IGNORECASE)
        if task_match:
            task_title = task_match.group(1).strip()
            self.db.add_task(title=task_title)
            return CommandResponse(handled=True, action_name="add_task", reply=f"Added task: {task_title}.")

        if lowered in ("show my daily tasks", "what tasks are pending", "show my tasks", "list tasks"):
            tasks = [t["title"] for t in self.db.get_tasks(status="pending") if not t["title"].startswith("[Shopping]")]
            if not tasks:
                return CommandResponse(handled=True, action_name="list_tasks", reply="You have no pending tasks.")
            return CommandResponse(handled=True, action_name="list_tasks", reply="Pending tasks: " + "; ".join(tasks[:8]))

        if lowered in ("mark this task as completed", "complete my latest task", "complete task"):
            tasks = self.db.get_tasks(status="pending")
            if not tasks:
                return CommandResponse(handled=True, action_name="complete_task", reply="No pending tasks to complete.")
            self.db.set_task_status(int(tasks[0]["id"]), "completed")
            return CommandResponse(handled=True, action_name="complete_task", reply=f"Completed task: {tasks[0]['title']}.")

        # System Monitoring & Network
        if lowered in ("what is my cpu usage", "cpu usage", "check cpu usage"):
            snap = self.system_info.get_snapshot()
            return CommandResponse(handled=True, action_name="cpu_usage", reply=f"CPU usage is {snap['cpu_percent']}%.")
        if lowered in ("what is my ram usage", "ram usage", "check ram usage", "memory usage"):
            snap = self.system_info.get_snapshot()
            return CommandResponse(handled=True, action_name="ram_usage", reply=f"RAM usage is {snap['ram_percent']}%, {snap['ram_used_gb']} of {snap['ram_total_gb']} GB used.")
        if lowered in ("how much storage is available", "storage available", "disk space", "check storage"):
            snap = self.system_info.get_snapshot()
            return CommandResponse(handled=True, action_name="disk_usage", reply=f"{snap['disk_free_gb']} GB of storage is free ({snap['disk_percent']}% used).")
        if lowered in ("system info", "system information", "show system info", "system status"):
            res = self.system_info.get_system_info_result()
            return CommandResponse(handled=True, action_name="system_info", reply=res.message, action_result=res)
        if re.search(r"\b(?:battery\s+(?:status|level|info|percentage|time)|check\s+my\s+battery|check\s+battery|show\s+battery)\b", lowered):
            res = self.system_info.get_battery_result()
            return CommandResponse(handled=True, action_name="battery_info", reply=res.message, action_result=res)
        if lowered in ("check my internet connection", "check internet", "internet status"):
            res = self.tools.check_internet()
            return CommandResponse(handled=True, action_name="check_internet", reply=res.message, action_result=res)
        if lowered in ("show running applications", "show background processes", "running apps"):
            res = self.tools.get_running_apps()
            return CommandResponse(handled=True, action_name="running_apps", reply=res.message, action_result=res)
        if lowered in ("show active network connections", "active connections"):
            res = self.tools.get_active_connections()
            return CommandResponse(handled=True, action_name="active_connections", reply=res.message, action_result=res)
        if "system temperature" in lowered or "cpu temperature" in lowered:
            res = self.tools.get_system_temperature()
            return CommandResponse(handled=True, action_name="system_temp", reply=res.message, action_result=res)

        # Windows Security / Wi-Fi / Bluetooth / DND / Temp cleanup
        if lowered in ("check windows security status", "check antivirus protection", "antivirus status", "security status"):
            import os

            if hasattr(os, "startfile"):
                os.startfile("windowsdefender:")  # type: ignore[attr-defined]
            return CommandResponse(handled=True, action_name="security_center", reply="Opening Windows Security.")
        if lowered in ("turn on wi-fi", "turn off wi-fi", "turn on wifi", "turn off wifi", "wifi settings"):
            import os

            if hasattr(os, "startfile"):
                os.startfile("ms-settings:network-wifi")  # type: ignore[attr-defined]
            return CommandResponse(handled=True, action_name="wifi_settings", reply="Opening Wi-Fi settings.")
        if lowered in ("turn on bluetooth", "turn off bluetooth", "bluetooth settings"):
            import os

            if hasattr(os, "startfile"):
                os.startfile("ms-settings:bluetooth")  # type: ignore[attr-defined]
            return CommandResponse(handled=True, action_name="bluetooth_settings", reply="Opening Bluetooth settings.")
        if lowered in ("enable do not disturb", "disable do not disturb", "do not disturb"):
            import os

            if hasattr(os, "startfile"):
                os.startfile("ms-settings:quiethours")  # type: ignore[attr-defined]
            return CommandResponse(handled=True, action_name="dnd_settings", reply="Opening Focus and Do Not Disturb settings.")
        if lowered in ("clear temporary files", "clean temp files"):
            if confirm_consequential:
                return CommandResponse(
                    handled=True,
                    action_name="clear_temp",
                    reply="Please confirm to delete temporary files.",
                    pending_confirmation=PendingConfirmation(
                        action_type="clear_temp",
                        description="Delete temporary files from system temp directory",
                    ),
                )
            res = self.tools.clear_temp_files()
            return CommandResponse(handled=True, action_name="clear_temp", reply=res.message, action_result=res)

        # Weather & Nearby Places
        wx_city = re.match(r"^(?:what\s+is\s+)?(?:today'?s\s+|tomorrow'?s\s+)?weather(?:\s+(?:in|for)\s+(.+))?$", lowered)
        if wx_city or lowered in ("will it rain today", "what is the temperature outside", "what is the humidity", "what is the weather forecast for the next seven days"):
            city = wx_city.group(1).strip() if (wx_city and wx_city.group(1)) else ""
            mode = "today"
            if "tomorrow" in lowered:
                mode = "tomorrow"
            elif "rain" in lowered:
                mode = "rain"
            elif "temperature" in lowered:
                mode = "temperature"
            elif "humidity" in lowered:
                mode = "humidity"
            elif "forecast" in lowered or "seven days" in lowered:
                mode = "forecast"
            res = self.tools.get_weather(city=city, mode=mode)
            return CommandResponse(handled=True, action_name="weather", reply=res.message, action_result=res)

        nearby_match = re.match(r"^(?:search\s+for|find)\s+nearby\s+(.+)$", text, re.IGNORECASE)
        if nearby_match:
            res = self.browser.search_nearby(nearby_match.group(1).strip())
            return CommandResponse(handled=True, action_name="nearby_search", reply=res.message, action_result=res)

        dir_match = re.match(r"^show\s+directions\s+to\s+(.+)$", text, re.IGNORECASE)
        if dir_match:
            res = self.browser.search_nearby(f"directions to {dir_match.group(1).strip()}")
            return CommandResponse(handled=True, action_name="directions", reply=res.message, action_result=res)

        # Finance, Percentage, EMI, Units & Currency
        pct_match = re.match(r"^(?:calculate\s+)?(\d+(?:\.\d+)?)\s*%\s*(?:of|discount\s+on)\s+(\d+(?:\.\d+)?)$", lowered)
        if pct_match:
            pct = float(pct_match.group(1))
            base = float(pct_match.group(2))
            if "discount" in lowered:
                final = base * (1.0 - pct / 100.0)
                return CommandResponse(handled=True, action_name="calculate", reply=f"{pct:g}% off {base:g} is {final:,.2f}.")
            return CommandResponse(handled=True, action_name="calculate", reply=f"{pct:g}% of {base:g} is {(base * pct / 100.0):,.2f}.")

        emi_match = re.match(
            r"^(?:calculate\s+)?emi\s+(?:for\s+)?(\d+(?:\.\d+)?)\s+(?:at\s+)?(\d+(?:\.\d+)?)\s*%?\s+(?:for\s+)?(\d+)\s*(months?|years?)?$",
            lowered,
        )
        if emi_match:
            p = float(emi_match.group(1))
            r = float(emi_match.group(2))
            n = int(emi_match.group(3))
            if emi_match.group(4) and emi_match.group(4).startswith("year"):
                n *= 12
            res = self.tools.calculate_emi(p, r, n)
            return CommandResponse(handled=True, action_name="calculate_emi", reply=res.message, action_result=res)

        conv_match = re.match(r"^convert\s+(\d+(?:\.\d+)?)\s+([a-zA-Z]+)\s+(?:to|in|into)\s+([a-zA-Z]+)$", lowered)
        if conv_match:
            amt = float(conv_match.group(1))
            u1, u2 = conv_match.group(2), conv_match.group(3)
            if len(u1) == 3 and len(u2) == 3 and u1.isalpha() and u2.isalpha() and u1 not in ("lbs", "kms", "cms"):
                res = self.tools.convert_currency(amt, u1, u2)
            else:
                res = self.tools.convert_units(amt, u1, u2)
            return CommandResponse(handled=True, action_name="convert", reply=res.message, action_result=res)

        # Routines & Memory Queries
        if lowered in ("start night mode", "night mode"):
            self.pc_control.set_brightness_percent(30)
            self.pc_control.set_volume_percent(30)
            return CommandResponse(handled=True, action_name="night_mode", reply="Night mode active. Brightness and volume set to 30%.")

        if lowered in ("open my development environment", "start my coding session", "start coding session"):
            self.app_launcher.launch("vscode")
            self.browser.open_website("github")
            return CommandResponse(handled=True, action_name="coding_routine", reply="Opening VS Code and GitHub for your coding session.")

        if lowered in ("start study mode", "start focus mode", "focus mode", "study mode"):
            res = self.tools.start_timer(25 * 60, label="Focus Session")
            return CommandResponse(handled=True, action_name="study_mode", reply=f"Study focus mode started. {res.message}")

        if lowered in ("start my daily routine", "daily routine"):
            greet = self.system_info.get_daily_greeting()
            wx = self.tools.get_weather()
            tasks = [t["title"] for t in self.db.get_tasks(status="pending")]
            task_msg = f"You have {len(tasks)} pending task(s)." if tasks else "You have no pending tasks."
            return CommandResponse(handled=True, action_name="daily_routine", reply=f"{greet} {wx.message} {task_msg}")

        if lowered == "what did i ask you yesterday":
            yday = (datetime.now() - timedelta(days=1)).date().isoformat()
            all_convs = self.db.list_conversations(limit=20)
            y_msgs: list[str] = []
            for c in all_convs:
                for m in self.db.get_messages(int(c["id"])):
                    if m["role"] == "user" and str(m["timestamp"]).startswith(yday):
                        y_msgs.append(m["content"])
            if not y_msgs:
                return CommandResponse(handled=True, action_name="history_yesterday", reply="I didn't find any saved questions from yesterday.")
            return CommandResponse(handled=True, action_name="history_yesterday", reply="Yesterday you asked: " + "; ".join(y_msgs[:5]))

        if lowered in ("what are my current projects", "what are my pending goals"):
            cat = "project" if "project" in lowered else None
            mems = self.memory.get_memories(category=cat, limit=10)
            if not mems:
                return CommandResponse(handled=True, action_name="memory_query", reply="No matching entries saved in memory yet.")
            return CommandResponse(handled=True, action_name="memory_query", reply="; ".join(m["content"] for m in mems[:5]))

        # Screenshot (always confirmation-gated)
        if re.fullmatch(r"(?:take|capture)\s+(?:a\s+)?screenshot", lowered) or lowered == "screenshot":
            if confirm_consequential:
                return CommandResponse(
                    handled=True,
                    action_name="screenshot",
                    reply="Please confirm to capture a screenshot.",
                    pending_confirmation=PendingConfirmation(
                        action_type="screenshot",
                        description="Capture a screenshot and save it to Pictures/JARVIS_Screenshots",
                    ),
                )
            res = self.screenshot_manager.take_screenshot(confirmed=True)
            return CommandResponse(handled=True, action_name="screenshot", reply=res.message, action_result=res)

        # Memories
        mem_match = re.match(r"^(?:remember\s+that|save\s+memory[:\s]+|remember\s+this[:\s]+|remember\s+)(.+)$", text, re.IGNORECASE)
        if mem_match and lowered != "remember this information":
            fact = mem_match.group(1).strip()
            self.memory.save_memory(fact, category="user_note", source="chat")
            return CommandResponse(handled=True, action_name="save_memory", reply="Saved to long-term memory.")

        if lowered in ("what do you remember", "show my memories", "list my memories", "list memories"):
            memories = self.memory.get_memories(limit=10)
            if not memories:
                return CommandResponse(handled=True, action_name="list_memories", reply="You don't have any saved memories yet.")
            return CommandResponse(handled=True, action_name="list_memories", reply="Saved memories: " + "; ".join(m["content"] for m in memories))

        # Calculator
        calc_match = re.match(r"^(?:calculate|compute|evaluate)\s+(.+)$", text, re.IGNORECASE)
        if calc_match:
            expr = calc_match.group(1).strip()
            try:
                val = safe_calculate(expr)
                formatted = int(val) if val.is_integer() else round(val, 6)
                return CommandResponse(handled=True, action_name="calculate", reply=f"{expr} equals {formatted}.")
            except Exception:
                return None

        return None

    # ------------------------------------------------------------------
    # 5. Files, Folders, Apps, Browser, Wikipedia, WhatsApp
    # ------------------------------------------------------------------
    def _try_files_apps_and_web(
        self, text: str, lowered: str, confirm_consequential: bool
    ) -> CommandResponse | None:
        # Wikipedia
        wiki_match = re.match(r"^(?:search\s+wikipedia\s+(?:for\s+)?|wikipedia\s+|wiki\s+)(.+)$", text, re.IGNORECASE)
        if wiki_match:
            res = self.browser.search_wikipedia(wiki_match.group(1).strip())
            return CommandResponse(handled=True, action_name="wikipedia_search", reply=res.message, action_result=res)

        # Amazon product search
        amz_match = re.match(r"^search\s+(?:for\s+)?(.+?)\s+on\s+amazon$", text, re.IGNORECASE)
        if amz_match:
            res = self.browser.search_amazon(amz_match.group(1).strip())
            return CommandResponse(handled=True, action_name="amazon_search", reply=res.message, action_result=res)

        # YouTube & Google search
        yt_search_match = re.match(
            r"^(?:open\s+youtube\s+(?:and\s+)?)?(?:search\s+(?:on\s+)?youtube\s+(?:for\s+)?|youtube\s+search\s+)(.+)$",
            text,
            re.IGNORECASE,
        )
        if yt_search_match:
            yt_q = yt_search_match.group(1).strip()
            yt_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(yt_q)}"
            res = self.browser.open_website(yt_url)
            return CommandResponse(handled=True, action_name="youtube_search", reply=f"Searching YouTube for {yt_q}.", action_result=res)

        yt_on_match = re.match(r"^(?:search|find|look\s+up)\s+(.+?)\s+(?:on|in)\s+youtube$", text, re.IGNORECASE)
        if yt_on_match:
            yt_q = yt_on_match.group(1).strip()
            yt_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(yt_q)}"
            res = self.browser.open_website(yt_url)
            return CommandResponse(handled=True, action_name="youtube_search", reply=f"Searching YouTube for {yt_q}.", action_result=res)

        google_open_search = re.match(r"^open\s+google\s+(?:and\s+)?search\s+(?:for\s+)?(.+)$", text, re.IGNORECASE)
        if google_open_search:
            q = google_open_search.group(1).strip()
            res = self.browser.open_google_search(q)
            return CommandResponse(handled=True, action_name="web_search", reply=f"Searching Google for {q}.", action_result=res)

        web_search_match = re.match(
            r"^(?:search\s+(?:the\s+)?(?:web|internet|online|google)\s+(?:for\s+)?|web\s+search\s+|look\s+up\s+|search\s+(?:for\s+)?|google\s+)(.+)$",
            text,
            re.IGNORECASE,
        )
        if web_search_match and "file" not in lowered:
            query = web_search_match.group(1).strip().rstrip(".!?")
            q_lower = query.lower()
            if q_lower in ("youtube", "google", "github", "wikipedia", "gmail", "linkedin", "chatgpt", "amazon", "netflix"):
                res = self.browser.open_website(q_lower)
                return CommandResponse(handled=True, action_name="open_website", reply=res.message, action_result=res)
            res = self.browser.search_web(query)
            return CommandResponse(handled=True, action_name="web_search", reply=res.message, action_result=res)

        # Advanced File Ops
        new_folder = re.match(r"^create\s+(?:a\s+)?new\s+folder(?:\s+(?:named|called)\s+(.+))?$", text, re.IGNORECASE)
        if new_folder:
            res = self.tools.create_folder(name=(new_folder.group(1) or "New Folder"))
            return CommandResponse(handled=True, action_name="create_folder", reply=res.message, action_result=res)

        new_file = re.match(r"^create\s+(?:a\s+)?new\s+text\s+file(?:\s+(?:named|called)\s+(.+))?$", text, re.IGNORECASE)
        if new_file:
            res = self.tools.create_text_file(name=(new_file.group(1) or ""))
            return CommandResponse(handled=True, action_name="create_file", reply=res.message, action_result=res)

        if lowered in ("find my latest downloaded file", "latest downloaded file", "open latest download"):
            res = self.tools.find_latest_download(open_it=("open" in lowered))
            return CommandResponse(handled=True, action_name="latest_download", reply=res.message, action_result=res)

        if lowered in ("show my recent files", "recent files"):
            res = self.tools.get_recent_files()
            return CommandResponse(handled=True, action_name="recent_files", reply=res.message, action_result=res)

        large_match = re.match(r"^show\s+files\s+larger\s+than\s+(\d+)\s*mb$", lowered)
        if large_match:
            res = self.tools.find_large_files(min_mb=float(large_match.group(1)))
            return CommandResponse(handled=True, action_name="large_files", reply=res.message, action_result=res)

        if lowered in ("organize my downloads folder", "organize downloads", "organize my downloads"):
            if confirm_consequential:
                return CommandResponse(
                    handled=True,
                    action_name="organize_downloads",
                    reply="Please confirm to organize files in Downloads into category subfolders.",
                    pending_confirmation=PendingConfirmation(
                        action_type="organize_downloads",
                        description="Organize Downloads folder files into category subfolders",
                    ),
                )
            res = self.tools.organize_downloads()
            return CommandResponse(handled=True, action_name="organize_downloads", reply=res.message, action_result=res)

        if lowered in ("empty the recycle bin", "empty recycle bin"):
            if confirm_consequential:
                return CommandResponse(
                    handled=True,
                    action_name="empty_recycle_bin",
                    reply="Please confirm to permanently empty the Recycle Bin.",
                    pending_confirmation=PendingConfirmation(
                        action_type="empty_recycle_bin",
                        description="Permanently empty the Windows Recycle Bin",
                    ),
                )
            res = self.tools.empty_recycle_bin()
            return CommandResponse(handled=True, action_name="empty_recycle_bin", reply=res.message, action_result=res)

        dup_match = re.match(r"^find\s+duplicate\s+files(?:\s+in\s+(.+))?$", lowered)
        if dup_match:
            res = self.tools.find_duplicates(dup_match.group(1) or "downloads")
            return CommandResponse(handled=True, action_name="find_duplicates", reply=res.message, action_result=res)

        zip_match = re.match(r"^(?:compress|zip)\s+(.+?)\s+(?:folder\s+)?(?:into\s+zip)?$", text, re.IGNORECASE)
        if zip_match:
            res = self.tools.compress_folder(zip_match.group(1).strip())
            return CommandResponse(handled=True, action_name="compress_folder", reply=res.message, action_result=res)

        backup_match = re.match(r"^(?:create\s+a\s+backup\s+of|back\s*up)\s+(.+)$", text, re.IGNORECASE)
        if backup_match:
            res = self.tools.backup_folder(backup_match.group(1).strip())
            return CommandResponse(handled=True, action_name="backup_folder", reply=res.message, action_result=res)

        extract_match = re.match(r"^extract\s+(?:this\s+)?(?:zip\s+)?(?:file\s+)?(.+)$", text, re.IGNORECASE)
        if extract_match and "zip" in lowered:
            res = self.tools.extract_zip(extract_match.group(1).strip())
            return CommandResponse(handled=True, action_name="extract_zip", reply=res.message, action_result=res)

        pdf_match = re.match(r"^read\s+(?:this\s+)?pdf\s+(.+)$", text, re.IGNORECASE)
        if pdf_match:
            res = self.tools.read_pdf(pdf_match.group(1).strip())
            return CommandResponse(handled=True, action_name="read_pdf", reply=res.message, action_result=res)

        # Standard Folder / File Management
        folder_open_match = re.match(
            r"^open\s+(?:the\s+|my\s+)?(desktop|documents|downloads|pictures|music|videos|home|jarvis|project|c drive|d drive)\s*(?:folder)?$",
            lowered,
        )
        if folder_open_match:
            target_f = "jarvis" if folder_open_match.group(1) == "project" else folder_open_match.group(1)
            res = self.file_manager.open_folder(target_f)
            return CommandResponse(handled=True, action_name="open_folder", reply=res.message, action_result=res)

        explicit_folder_match = re.match(
            r"^open\s+(?:the\s+|my\s+)?folder\s+(.+?)(?:\s+(?:from|in|on)\s+(?:the\s+|my\s+)?(.+))?$",
            text,
            re.IGNORECASE,
        )
        if explicit_folder_match:
            res = self.file_manager.open_folder(explicit_folder_match.group(1), root_hint=(explicit_folder_match.group(2) or ""))
            return CommandResponse(handled=True, action_name="open_folder", reply=res.message, action_result=res)

        named_folder_match = re.match(
            r"^(?:open\s+)?(?:the\s+|my\s+)?(.+?)\s+folder(?:\s+(?:from|in|on)\s+(?:the\s+|my\s+)?(.+))?$",
            text,
            re.IGNORECASE,
        )
        if named_folder_match and not lowered.startswith(("close ", "delete ", "list ", "show ", "organize ", "create ", "compress ", "back ")):
            res = self.file_manager.open_folder(named_folder_match.group(1), root_hint=(named_folder_match.group(2) or ""))
            return CommandResponse(handled=True, action_name="open_folder", reply=res.message, action_result=res)

        from_root_match = re.match(
            r"^(?:open\s+)?(?:the\s+|my\s+)?(.+?)\s+(?:from|in)\s+(?:the\s+|my\s+)?(desktop|downloads|documents|pictures|music|videos)$",
            text,
            re.IGNORECASE,
        )
        if from_root_match and not lowered.startswith(("close ", "delete ", "play ", "search ")):
            target_item = re.sub(r"^file\s+", "", from_root_match.group(1).strip(), flags=re.IGNORECASE)
            root_hint = from_root_match.group(2).strip()
            res = self.file_manager.open_folder(target_item, root_hint=root_hint)
            if not res.success:
                res = self.file_manager.open_file_smart(target_item, root_hint=root_hint)
                if not res.success and isinstance(res.data, dict) and res.data.get("requires_confirmation"):
                    return CommandResponse(
                        handled=True,
                        action_name="open_file",
                        reply=res.message,
                        pending_confirmation=PendingConfirmation(
                            action_type="open_executable",
                            description=f"Open executable or script file: {res.data['path']}",
                            payload={"path": res.data["path"]},
                        ),
                    )
            return CommandResponse(handled=True, action_name="open_folder", reply=res.message, action_result=res)

        list_files_match = re.match(r"^(?:list|show)\s+files\s+(?:in|inside|from)\s+(.+)$", text, re.IGNORECASE)
        if list_files_match:
            res = self.file_manager.list_files(list_files_match.group(1))
            return CommandResponse(handled=True, action_name="list_files", reply=res.message, action_result=res)

        search_files_match = re.match(
            r"^(?:search|find)\s+(?:for\s+)?files?\s+(?:named\s+|matching\s+)?(.+?)(?:\s+in\s+(.+))?$",
            text,
            re.IGNORECASE,
        )
        if search_files_match:
            res = self.file_manager.search_files(
                directory=(search_files_match.group(2) or "home"),
                query=search_files_match.group(1),
            )
            return CommandResponse(handled=True, action_name="search_files", reply=res.message, action_result=res)

        open_file_match = re.match(
            r"^(?:open\s+(?:the\s+|my\s+|a\s+)?file\s+|find\s+and\s+open\s+(?:file\s+)?|open\s+(?:the\s+|my\s+)?(.+?)\s+file$)(.+)?$",
            text,
            re.IGNORECASE,
        )
        if open_file_match:
            file_target = (open_file_match.group(2) or open_file_match.group(1) or "").strip()
            res = self.file_manager.open_file_smart(file_target, confirmed_executable=False)
            if not res.success and isinstance(res.data, dict) and res.data.get("requires_confirmation"):
                return CommandResponse(
                    handled=True,
                    action_name="open_file",
                    reply=res.message,
                    pending_confirmation=PendingConfirmation(
                        action_type="open_executable",
                        description=f"Open executable or script file: {res.data['path']}",
                        payload={"path": res.data["path"]},
                    ),
                )
            return CommandResponse(handled=True, action_name="open_file", reply=res.message, action_result=res)

        delete_file_match = re.match(r"^delete\s+(?:this\s+)?file\s+(.+)$", text, re.IGNORECASE)
        if delete_file_match:
            res = self.file_manager.delete_file(delete_file_match.group(1).strip(), confirmed=False)
            if isinstance(res.data, dict) and res.data.get("requires_confirmation"):
                return CommandResponse(
                    handled=True,
                    action_name="delete_file",
                    reply="Deleting a file is permanent. Please confirm if you want to proceed.",
                    pending_confirmation=PendingConfirmation(
                        action_type="delete_file",
                        description=f"Permanently delete file: {res.data['path']}",
                        payload={"path": res.data["path"]},
                    ),
                )
            return CommandResponse(handled=True, action_name="delete_file", reply=res.message, action_result=res)

        # Close all apps / specific app
        if lowered in ("close all applications", "close all apps"):
            if confirm_consequential:
                return CommandResponse(
                    handled=True,
                    action_name="close_all_apps",
                    reply="Please confirm to close all open desktop applications.",
                    pending_confirmation=PendingConfirmation(
                        action_type="close_all_apps",
                        description="Close all running user desktop applications",
                    ),
                )
            res = self.app_launcher.close_all_apps()
            return CommandResponse(handled=True, action_name="close_all_apps", reply=res.message, action_result=res)

        close_match = re.match(r"^(?:close|quit|exit)\s+(?:the\s+)?(.+)$", text, re.IGNORECASE)
        if close_match:
            target = close_match.group(1).strip().rstrip(".!?")
            if target.lower() in ("jarvis", "assistant", "yourself", "this app"):
                return CommandResponse(
                    handled=True,
                    action_name="minimize_or_exit",
                    reply="Use Exit JARVIS in the sidebar or tray menu to close completely.",
                )
            res = self.app_launcher.close(target)
            if res.success or self.app_launcher.resolve_app(target) is not None:
                return CommandResponse(handled=True, action_name="close_app", reply=res.message, action_result=res)

        # Contacts & WhatsApp
        contact_match = re.match(r"^(?:save|add)\s+contact\s+([A-Za-z0-9 _.-]+?)\s+(\+?\d[\d\s-]{6,})$", text, re.IGNORECASE)
        if contact_match:
            c_name = contact_match.group(1).strip()
            c_phone = re.sub(r"[\s-]", "", contact_match.group(2).strip())
            self.db.save_contact(c_name, c_phone)
            return CommandResponse(handled=True, action_name="save_contact", reply=f"Saved contact {c_name}.")

        wa_result = self._try_parse_whatsapp_command(text, lowered)
        if wa_result is not None:
            return wa_result

        # Open Website or Allowlisted App
        open_match = re.match(r"^(?:open|launch|start)\s+(.+)$", text, re.IGNORECASE)
        if open_match:
            target = open_match.group(1).strip().rstrip(".!?")
            target_lower = target.lower()

            if (
                target_lower in ("google", "youtube", "youtube music", "github", "wikipedia", "gmail", "linkedin", "chatgpt", "google drive", "drive", "netflix", "amazon", "google maps", "maps", "reddit", "groq")
                or target_lower.startswith(("http://", "https://"))
                or re.match(r"^[a-z0-9.-]+\.[a-z]{2,}(?:/.*)?$", target_lower)
            ):
                res = self.browser.open_website(target)
                return CommandResponse(handled=True, action_name="open_website", reply=res.message, action_result=res)

            if self.app_launcher.resolve_app(target) is not None:
                res = self.app_launcher.launch(target)
                return CommandResponse(handled=True, action_name="launch_app", reply=res.message, action_result=res)

            if target_lower.startswith("website "):
                res = self.browser.open_website(target[8:].strip())
                return CommandResponse(handled=True, action_name="open_website", reply=res.message, action_result=res)

            if self.file_manager.resolve_folder(target) is not None:
                res = self.file_manager.open_folder(target)
                return CommandResponse(handled=True, action_name="open_folder", reply=res.message, action_result=res)

        return None

    def _try_parse_whatsapp_command(self, text: str, lowered: str) -> CommandResponse | None:
        """Parse flexible WhatsApp chat opening and messaging commands."""
        open_chat_match = re.match(r"^open\s+(.+?)\s+(?:chat|chart|conversation)\s+(?:in|on)\s+whatsapp$", text, re.IGNORECASE)
        if open_chat_match:
            recipient = open_chat_match.group(1).strip()
            contact = self.db.find_contact(recipient)
            phone = contact["phone"] if contact else ""
            res = self.app_launcher.open_whatsapp_compose(recipient=recipient, message="", phone=phone, auto_send=False)
            return CommandResponse(handled=True, action_name="open_whatsapp_chat", reply=res.message, action_result=res)

        has_whatsapp = "whatsapp" in lowered
        raw_msg = ""
        raw_recipient = ""
        matched = False

        m1 = re.match(r"^(?:open\s+whatsapp\s*(?:and\s+)?)?send\s+(?:a\s+)?(?:whatsapp\s+)?(?:message\s+)?(.+?)\s+to\s+(.+?)(?:\s+on\s+whatsapp)?$", text, re.IGNORECASE)
        m2 = re.match(r"^(?:open\s+whatsapp\s*(?:and\s+)?)?send\s+(?:a\s+)?(?:whatsapp\s+)?message\s+to\s+(.+?)(?:\s+on\s+whatsapp)?$", text, re.IGNORECASE)
        m3 = re.match(r"^open\s+whatsapp\s*(?:and\s+)?send\s+(?:a\s+)?(?:message\s+)?(.+)$", text, re.IGNORECASE)
        m4 = re.match(r"^(?:open\s+whatsapp\s*(?:and\s+)?)?(?:message|text)\s+(.+?)\s+(?:saying|with|:)\s+(.+?)(?:\s+on\s+whatsapp)?$", text, re.IGNORECASE)
        m5 = re.match(r"^send\s+(?:a\s+)?whatsapp\s+to\s+(.+?)\s+(?:saying|:)\s+(.+)$", text, re.IGNORECASE)
        m6 = re.match(r"^(.+?)\s+message\s+to\s+(.+?)(?:\s+on\s+whatsapp)?$", text, re.IGNORECASE)

        if m2:
            raw_recipient = m2.group(1).strip()
            matched = has_whatsapp or bool(self.db.find_contact(raw_recipient))
        elif m1:
            raw_msg = m1.group(1).strip().strip("'\"")
            raw_recipient = m1.group(2).strip()
            matched = has_whatsapp or bool(re.search(r"\d{7,}", raw_recipient)) or bool(self.db.find_contact(raw_recipient))
        elif m3:
            raw_msg = m3.group(1).strip().strip("'\"")
            matched = True
        elif m4:
            raw_recipient = m4.group(1).strip()
            raw_msg = m4.group(2).strip().strip("'\"")
            matched = has_whatsapp or bool(self.db.find_contact(raw_recipient))
        elif m5:
            raw_recipient = m5.group(1).strip()
            raw_msg = m5.group(2).strip().strip("'\"")
            matched = True
        elif m6:
            raw_msg = m6.group(1).strip().strip("'\"")
            raw_recipient = m6.group(2).strip()
            matched = True

        if not matched:
            return None

        raw_msg = re.sub(r"\s+message$", "", raw_msg, flags=re.IGNORECASE).strip()
        if raw_msg.lower() == "message":
            raw_msg = ""

        phone = ""
        if raw_recipient and re.fullmatch(r"\+?[\d\s-]{7,}", raw_recipient):
            phone = re.sub(r"[\s-]", "", raw_recipient)
        elif raw_recipient:
            contact = self.db.find_contact(raw_recipient)
            if contact:
                phone = contact["phone"]

        if "open whatsapp" in lowered:
            self.app_launcher.launch("whatsapp")

        target_label = f"{raw_recipient} ({phone})" if (raw_recipient and phone) else (raw_recipient or "selected contact")
        msg_preview = f": \"{raw_msg}\"" if raw_msg else ""
        return CommandResponse(
            handled=True,
            action_name="send_whatsapp",
            reply=f"Ready to message {target_label}{msg_preview} on WhatsApp. Say yes to confirm or no to cancel.",
            pending_confirmation=PendingConfirmation(
                action_type="send_whatsapp",
                description=f"Send WhatsApp message to {target_label}{msg_preview}",
                payload={
                    "recipient": raw_recipient,
                    "phone": phone,
                    "message": raw_msg,
                    "auto_send": bool(raw_msg),
                    "save_contact": False,
                },
            ),
        )

    def execute_confirmed_action(self, pending: PendingConfirmation) -> ActionResult:
        """Execute a previously paused consequential action after explicit confirmation."""
        if pending.action_type == "screenshot":
            return self.screenshot_manager.take_screenshot(confirmed=True)
        if pending.action_type == "delete_file":
            return self.file_manager.delete_file(pending.payload["path"], confirmed=True)
        if pending.action_type == "open_executable":
            return self.file_manager.open_file(pending.payload["path"], confirmed_executable=True)
        if pending.action_type == "sleep_computer":
            return self.pc_control.put_to_sleep()
        if pending.action_type == "power_action":
            return self.pc_control.schedule_shutdown(
                delay_secs=int(pending.payload.get("delay_secs", 0)),
                restart=bool(pending.payload.get("restart", False)),
            )
        if pending.action_type == "close_all_apps":
            return self.app_launcher.close_all_apps()
        if pending.action_type == "organize_downloads":
            return self.tools.organize_downloads()
        if pending.action_type == "empty_recycle_bin":
            return self.tools.empty_recycle_bin()
        if pending.action_type == "clear_temp":
            return self.tools.clear_temp_files()
        if pending.action_type == "send_whatsapp":
            recipient = str(pending.payload.get("recipient", "")).strip()
            phone = str(pending.payload.get("phone", "")).strip()
            message = str(pending.payload.get("message", "")).strip()
            auto_send = bool(pending.payload.get("auto_send", False))
            if phone and pending.payload.get("save_contact") and recipient:
                try:
                    self.db.save_contact(recipient, phone)
                except Exception:
                    pass
            return self.app_launcher.open_whatsapp_compose(
                recipient=recipient,
                message=message,
                phone=phone,
                auto_send=auto_send,
            )
        return ActionResult(success=False, message=f"Unsupported confirmation action: {pending.action_type}")
