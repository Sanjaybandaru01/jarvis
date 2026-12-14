"""Tests for allowlisted command interpretation, security guards, and automation."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from automation.app_launcher import ActionResult, AppLauncher
from core.command_handler import CommandHandler, safe_calculate
from core.config import ConfigManager
from core.conversation_memory import ConversationMemory
from database.db_manager import DatabaseManager


def _make_handler(tmp_path: Path) -> CommandHandler:
    db = DatabaseManager(tmp_path / "cmd_test.db")
    cfg = ConfigManager(db=db, env_path=tmp_path / ".env")
    mem = ConversationMemory(db=db, config=cfg)
    return CommandHandler(db=db, memory=mem)


def test_date_and_time_commands(tmp_path: Path) -> None:
    handler = _make_handler(tmp_path)
    t_res = handler.handle("What time is it?")
    assert t_res.handled is True
    assert "current time is" in t_res.reply.lower()

    d_res = handler.handle("What is today's date?")
    assert d_res.handled is True
    assert "today is" in d_res.reply.lower()


def test_arbitrary_shell_commands_are_blocked(tmp_path: Path) -> None:
    handler = _make_handler(tmp_path)
    res = handler.handle("run powershell Get-Process")
    assert res.handled is True
    assert res.action_name == "security_block"
    assert "cannot execute arbitrary shell" in res.reply.lower()


def test_app_launch_allowlist_validation() -> None:
    launcher = AppLauncher()
    assert launcher.resolve_app("notepad") is not None
    assert launcher.resolve_app("calculator") is not None
    assert launcher.resolve_app("totally_unknown_hacker_tool") is None

    res = launcher.launch("totally_unknown_hacker_tool")
    assert res.success is False
    assert "allowlist" in res.message.lower()


def test_consequential_actions_require_confirmation(tmp_path: Path) -> None:
    handler = _make_handler(tmp_path)

    shot_res = handler.handle("Take a screenshot", confirm_consequential=True)
    assert shot_res.handled is True
    assert shot_res.pending_confirmation is not None
    assert shot_res.pending_confirmation.action_type == "screenshot"

    secret_file = tmp_path / "sample.txt"
    secret_file.write_text("important", encoding="utf-8")
    del_res = handler.handle(f"delete file {secret_file}", confirm_consequential=True)
    assert del_res.handled is True
    assert del_res.pending_confirmation is not None
    assert del_res.pending_confirmation.action_type == "delete_file"
    # File must NOT have been deleted before confirmation
    assert secret_file.exists()

    exec_res = handler.execute_confirmed_action(del_res.pending_confirmation)
    assert exec_res.success is True
    assert not secret_file.exists()


def test_safe_calculator_and_commands(tmp_path: Path) -> None:
    assert safe_calculate("(12 + 8) * 3 / 2") == 30.0
    handler = _make_handler(tmp_path)
    res = handler.handle("calculate 15 * 4 + 2")
    assert res.handled is True
    assert "62" in res.reply


def test_natural_question_passes_through_to_ai(tmp_path: Path) -> None:
    handler = _make_handler(tmp_path)
    res = handler.handle("Explain artificial intelligence in simple terms.")
    assert res.handled is False


def test_web_search_and_app_dispatch_with_mocks(tmp_path: Path) -> None:
    handler = _make_handler(tmp_path)
    handler.browser.search_web = MagicMock(
        return_value=ActionResult(success=True, message="Web search results for 'python'")
    )
    handler.app_launcher.launch = MagicMock(
        return_value=ActionResult(success=True, message="Opened Notepad.")
    )

    search_res = handler.handle("search the web for python")
    assert search_res.handled is True
    assert search_res.action_name == "web_search"

    app_res = handler.handle("open notepad")
    assert app_res.handled is True
    assert app_res.action_name == "launch_app"
    assert app_res.reply == "Opened Notepad."


def test_close_app_and_browser_commands(tmp_path: Path) -> None:
    handler = _make_handler(tmp_path)
    handler.app_launcher.close = MagicMock(
        return_value=ActionResult(success=True, message="Closed web browser.")
    )
    close_res = handler.handle("close google")
    assert close_res.handled is True
    assert close_res.action_name == "close_app"
    handler.app_launcher.close.assert_called_once_with("google")


def test_whatsapp_open_and_send_requires_confirmation(tmp_path: Path) -> None:
    handler = _make_handler(tmp_path)
    handler.db.save_contact("John", "+919876543210")
    handler.app_launcher.launch = MagicMock(
        return_value=ActionResult(success=True, message="Opened WhatsApp.")
    )
    handler.app_launcher.open_whatsapp_compose = MagicMock(
        return_value=ActionResult(success=True, message="Sent WhatsApp message to John (+919876543210): 'hi'.")
    )

    res = handler.handle("open whatsapp and send hi message to John")
    assert res.handled is True
    assert res.action_name == "send_whatsapp"
    assert res.pending_confirmation is not None
    assert res.pending_confirmation.payload["phone"] == "+919876543210"
    assert res.pending_confirmation.payload["message"] == "hi"
    handler.app_launcher.launch.assert_called_once_with("whatsapp")
    # Must NOT send before confirmation!
    handler.app_launcher.open_whatsapp_compose.assert_not_called()

    confirmed = handler.execute_confirmed_action(res.pending_confirmation)
    assert confirmed.success is True
    handler.app_launcher.open_whatsapp_compose.assert_called_once()


def test_real_voice_prefix_and_whatsapp_variants(tmp_path: Path) -> None:
    handler = _make_handler(tmp_path)
    handler.app_launcher.close = MagicMock(
        return_value=ActionResult(success=True, message="Closed web browser.")
    )
    handler.browser.open_website = MagicMock(
        return_value=ActionResult(success=True, message="Opened https://www.google.com in your browser.")
    )
    handler.app_launcher.launch = MagicMock(
        return_value=ActionResult(success=True, message="Opened WhatsApp.")
    )

    # Exact phrases from user logs
    r1 = handler.handle("Jarvis close Google")
    assert r1.handled is True and r1.action_name == "close_app"

    r2 = handler.handle("hey Jarvis open Google")
    assert r2.handled is True and r2.action_name == "open_website"

    r3 = handler.handle("Jarvis open WhatsApp and send message to Ganesh CS")
    assert r3.handled is True and r3.action_name == "send_whatsapp"
    assert r3.pending_confirmation is not None
    assert r3.pending_confirmation.payload["recipient"] == "Ganesh CS"

    r4 = handler.handle("Jarvis open WhatsApp and send Hi message to Ganesh CSM")
    assert r4.handled is True and r4.action_name == "send_whatsapp"
    assert r4.pending_confirmation is not None
    assert r4.pending_confirmation.payload["recipient"] == "Ganesh CSM"
    assert r4.pending_confirmation.payload["message"] == "Hi"

    r5 = handler.handle("Jarvis open WhatsApp send hi")
    assert r5.handled is True and r5.action_name == "send_whatsapp"
    assert r5.pending_confirmation is not None
    assert r5.pending_confirmation.payload["message"] == "hi"

    r6 = handler.handle("Jarvis shutdown")
    assert r6.handled is True and r6.action_name == "shutdown_background"

    r7 = handler.handle("Jarvis stop")
    assert r7.handled is True and r7.action_name == "stop_speaking"

    r8 = handler.handle("Hey Jarvis, search for youtube")
    assert r8.handled is True and r8.action_name == "open_website"

    r9 = handler.handle("Hey Jarvis search python tutorials on youtube")
    assert r9.handled is True and r9.action_name == "youtube_search"

    r10 = handler.handle("Jarvis shutdown")
    assert r10.handled is True and r10.action_name == "shutdown_background"

    r11 = handler.handle("Hey Jarvis, open google and search for youtube")
    assert r11.handled is True and r11.action_name == "open_website"

    handler.pc_control.volume_up = MagicMock(return_value=ActionResult(success=True, message="Volume increased."))
    handler.pc_control.set_volume_percent = MagicMock(return_value=ActionResult(success=True, message="Volume set to 70%."))
    handler.pc_control.set_brightness_percent = MagicMock(return_value=ActionResult(success=True, message="Brightness set to 80%."))
    handler.pc_control.media_play_pause = MagicMock(return_value=ActionResult(success=True, message="Toggled playback."))

    r12 = handler.handle("Hey Jarvis, volume up")
    assert r12.handled is True and r12.action_name == "volume_up"

    r12b = handler.handle("Hey Jarvis, set volume to 70%")
    assert r12b.handled is True and r12b.action_name == "set_volume"
    handler.pc_control.set_volume_percent.assert_called_with(70)

    r12c = handler.handle("increase volume max")
    assert r12c.handled is True and r12c.action_name == "set_volume"
    handler.pc_control.set_volume_percent.assert_called_with(100)

    r12d = handler.handle("set brightness to 80%")
    assert r12d.handled is True and r12d.action_name == "set_brightness"
    handler.pc_control.set_brightness_percent.assert_called_with(80)

    r13 = handler.handle("Hey Jarvis, pause video")
    assert r13.handled is True and r13.action_name == "media_play_pause"

    # Legacy wake words must NOT be stripped or matched as wake acks
    assert handler.handle("hey Siri").handled is False


def test_logged_user_phrases_all_execute_locally(tmp_path: Path) -> None:
    handler = _make_handler(tmp_path)
    handler.app_launcher.close = MagicMock(return_value=ActionResult(success=True, message="Closing File Explorer."))
    handler.app_launcher.open_whatsapp_compose = MagicMock(
        return_value=ActionResult(success=True, message="Opened Ganesh CSM's chat in WhatsApp.")
    )
    handler.pc_control.play_youtube = MagicMock(
        return_value=ActionResult(success=True, message="Playing trending music on YouTube.")
    )
    handler.file_manager.open_folder = MagicMock(
        return_value=ActionResult(success=True, message="Opening Sandhya folder.")
    )

    # Bare wake word should NOT go to Groq
    wake_res = handler.handle("hey Jarvis")
    assert wake_res.handled is True and wake_res.action_name == "wake_ack"

    # Close file manager / folder
    c1 = handler.handle("hey Jarvis close this file manager")
    assert c1.handled is True and c1.action_name == "close_app"
    c2 = handler.handle("hey Jarvis close this folder")
    assert c2.handled is True and c2.action_name == "close_app"

    # Play music from YouTube
    yt = handler.handle("hey Jarvis play music from YouTube")
    assert yt.handled is True and yt.action_name == "play_youtube"
    handler.pc_control.play_youtube.assert_called_once_with("trending music")

    # Open Sandhya folder from desktop (with and without 'open')
    f1 = handler.handle("open Sandhya folder from desktop")
    assert f1.handled is True and f1.action_name == "open_folder"
    handler.file_manager.open_folder.assert_called_with("Sandhya", root_hint="desktop")
    f2 = handler.handle("Sandhya folder from desktop")
    assert f2.handled is True and f2.action_name == "open_folder"

    # Stopword 'open it' must NOT fuzzy-match random folders
    assert handler.file_manager.resolve_folder("it") is None

    # WhatsApp open chat (even if STT hears 'chart') & direct 'hello message to Ganesh CSM'
    w1 = handler.handle("hey Jarvis open Ganesh CSM chart in WhatsApp")
    assert w1.handled is True and w1.action_name == "open_whatsapp_chat"
    w2 = handler.handle("hello message to Ganesh CSM")
    assert w2.handled is True and w2.action_name == "send_whatsapp"
    assert w2.pending_confirmation is not None
    assert w2.pending_confirmation.payload["recipient"] == "Ganesh CSM"
    assert w2.pending_confirmation.payload["message"] == "hello"


def test_extended_commands_finance_units_shopping_and_power(tmp_path: Path) -> None:
    handler = _make_handler(tmp_path)

    # Shopping list
    s1 = handler.handle("add milk to my shopping list")
    assert s1.handled is True and s1.action_name == "shopping_add"
    s2 = handler.handle("show my shopping list")
    assert s2.handled is True and "milk" in s2.reply.lower()

    # Percentage, EMI, Units
    p1 = handler.handle("calculate 20% of 500")
    assert p1.handled is True and "100" in p1.reply
    e1 = handler.handle("calculate EMI for 100000 at 10% for 12 months")
    assert e1.handled is True and "EMI" in e1.reply
    u1 = handler.handle("convert 10 km to miles")
    assert u1.handled is True and "6.21" in u1.reply

    # Consequential power command requires confirmation
    pwr = handler.handle("shut down my computer after 30 minutes", confirm_consequential=True)
    assert pwr.handled is True and pwr.pending_confirmation is not None
    assert pwr.pending_confirmation.action_type == "power_action"

    # Voice settings adjustments
    v1 = handler.handle("speak slower")
    assert v1.handled is True and handler.config.get("speech_speed") == 0.85
    v2 = handler.handle("switch to text mode")
    assert v2.handled is True and handler.config.get("voice_output_enabled") is False
    v3 = handler.handle("switch to voice mode")
    assert v3.handled is True and handler.config.get("voice_output_enabled") is True

