"""Allowlisted PC, percentage volume/brightness, media, typing, and power controls.

Uses Windows Core Audio (pycaw), screen_brightness_control, Windows Virtual Keys,
and PyAutoGUI strictly for validated user commands. Never executes arbitrary AI shell
commands.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import subprocess
import time
import urllib.parse
import webbrowser

import pyautogui
import pyperclip
import requests

from automation.app_launcher import ActionResult

logger = logging.getLogger(__name__)

# Windows Virtual Key codes
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3
KEYEVENTF_KEYUP = 0x0002

pyautogui.FAILSAFE = False


def _tap_vk(vk_code: int, repeat: int = 1) -> None:
    """Send a Windows Virtual Key press/release using user32.keybd_event."""
    if os.name != "nt":
        return
    user32 = ctypes.windll.user32
    for _ in range(max(1, repeat)):
        user32.keybd_event(vk_code, 0, 0, 0)
        time.sleep(0.02)
        user32.keybd_event(vk_code, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.02)


class PCController:
    """Executes allowlisted percentage volume/brightness, media, typing, window, and power controls."""

    # ------------------------------------------------------------------
    # Exact Percentage Volume Control (pycaw with VK fallback)
    # ------------------------------------------------------------------
    @staticmethod
    def _get_endpoint_volume():
        try:
            import pythoncom

            pythoncom.CoInitialize()
        except Exception:
            pass
        from pycaw.pycaw import AudioUtilities

        speakers = AudioUtilities.GetSpeakers()
        if hasattr(speakers, "EndpointVolume") and speakers.EndpointVolume is not None:
            return speakers.EndpointVolume
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import IAudioEndpointVolume

        interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return interface.QueryInterface(IAudioEndpointVolume)

    def get_volume_percent(self) -> int | None:
        try:
            vol = self._get_endpoint_volume()
            return int(round(float(vol.GetMasterVolumeLevelScalar()) * 100))
        except Exception as exc:
            logger.debug("pycaw get_volume failed: %s", exc)
            return None

    def set_volume_percent(self, percent: int) -> ActionResult:
        clamped = max(0, min(100, int(percent)))
        try:
            vol = self._get_endpoint_volume()
            vol.SetMute(0, None)
            vol.SetMasterVolumeLevelScalar(clamped / 100.0, None)
            if clamped == 100:
                return ActionResult(success=True, message="Volume set to maximum.")
            if clamped == 0:
                return ActionResult(success=True, message="Volume set to zero.")
            return ActionResult(success=True, message=f"Volume set to {clamped}%.")
        except Exception as exc:
            logger.warning("pycaw set_volume_percent fallback (%s)", exc)
            # Approximate via VK steps if pycaw unavailable
            if clamped >= 90:
                _tap_vk(VK_VOLUME_UP, repeat=25)
                return ActionResult(success=True, message="Volume increased to high.")
            if clamped <= 10:
                _tap_vk(VK_VOLUME_DOWN, repeat=25)
                return ActionResult(success=True, message="Volume lowered to minimum.")
            return ActionResult(success=False, message=f"Could not set exact volume: {exc}")

    def adjust_volume(self, delta_percent: int) -> ActionResult:
        current = self.get_volume_percent()
        if current is not None:
            target = max(0, min(100, current + delta_percent))
            return self.set_volume_percent(target)
        steps = max(1, abs(delta_percent) // 2)
        _tap_vk(VK_VOLUME_UP if delta_percent > 0 else VK_VOLUME_DOWN, repeat=steps)
        return ActionResult(
            success=True,
            message="Volume increased." if delta_percent > 0 else "Volume decreased.",
        )

    def volume_up(self, amount: int = 15) -> ActionResult:
        return self.adjust_volume(abs(amount))

    def volume_down(self, amount: int = 15) -> ActionResult:
        return self.adjust_volume(-abs(amount))

    def set_mute(self, mute: bool) -> ActionResult:
        try:
            vol = self._get_endpoint_volume()
            vol.SetMute(1 if mute else 0, None)
            return ActionResult(success=True, message="Audio muted." if mute else "Audio unmuted.")
        except Exception:
            _tap_vk(VK_VOLUME_MUTE, repeat=1)
            return ActionResult(success=True, message="Toggled audio mute.")

    def volume_mute(self) -> ActionResult:
        return self.set_mute(True)

    # ------------------------------------------------------------------
    # Exact Percentage Brightness Control
    # ------------------------------------------------------------------
    def set_brightness_percent(self, percent: int) -> ActionResult:
        clamped = max(0, min(100, int(percent)))
        try:
            import screen_brightness_control as sbc

            sbc.set_brightness(clamped)
            return ActionResult(success=True, message=f"Brightness set to {clamped}%.")
        except Exception as exc:
            logger.warning("Brightness control unavailable: %s", exc)
            return ActionResult(
                success=False,
                message="Display brightness control is not supported by this monitor.",
            )

    def adjust_brightness(self, delta_percent: int) -> ActionResult:
        try:
            import screen_brightness_control as sbc

            current_vals = sbc.get_brightness()
            current = int(current_vals[0]) if isinstance(current_vals, list) and current_vals else int(current_vals)
            target = max(0, min(100, current + delta_percent))
            sbc.set_brightness(target)
            return ActionResult(success=True, message=f"Brightness set to {target}%.")
        except Exception as exc:
            logger.warning("Brightness adjust unavailable: %s", exc)
            return ActionResult(
                success=False,
                message="Display brightness control is not supported by this monitor.",
            )

    # ------------------------------------------------------------------
    # Media Playback Controls
    # ------------------------------------------------------------------
    def media_play_pause(self) -> ActionResult:
        _tap_vk(VK_MEDIA_PLAY_PAUSE, repeat=1)
        return ActionResult(success=True, message="Toggled playback.")

    def media_stop(self) -> ActionResult:
        _tap_vk(VK_MEDIA_STOP, repeat=1)
        return ActionResult(success=True, message="Stopped media playback.")

    def media_next(self) -> ActionResult:
        _tap_vk(VK_MEDIA_NEXT_TRACK, repeat=1)
        return ActionResult(success=True, message="Skipped to next track.")

    def media_previous(self) -> ActionResult:
        _tap_vk(VK_MEDIA_PREV_TRACK, repeat=1)
        return ActionResult(success=True, message="Returned to previous track.")

    # ------------------------------------------------------------------
    # Power & Screen Security Actions
    # ------------------------------------------------------------------
    @staticmethod
    def lock_computer() -> ActionResult:
        if os.name != "nt":
            return ActionResult(success=False, message="Screen lock is only supported on Windows.")
        ctypes.windll.user32.LockWorkStation()
        return ActionResult(success=True, message="Locking your computer.")

    @staticmethod
    def put_to_sleep() -> ActionResult:
        if os.name != "nt":
            return ActionResult(success=False, message="Sleep is only supported on Windows.")
        ctypes.windll.PowrProf.SetSuspendState(0, 1, 0)
        return ActionResult(success=True, message="Putting computer to sleep.")

    @staticmethod
    def schedule_shutdown(delay_secs: int = 0, restart: bool = False) -> ActionResult:
        if os.name != "nt":
            return ActionResult(success=False, message="System power commands are only supported on Windows.")
        flag = "/r" if restart else "/s"
        secs = max(0, int(delay_secs))
        subprocess.run(["shutdown.exe", flag, "/t", str(secs)], check=False)
        action = "restart" if restart else "shut down"
        if secs >= 60:
            mins = round(secs / 60)
            return ActionResult(success=True, message=f"Computer will {action} in {mins} minute(s).")
        return ActionResult(success=True, message=f"Computer will {action} shortly.")

    @staticmethod
    def cancel_shutdown() -> ActionResult:
        if os.name != "nt":
            return ActionResult(success=False, message="Only supported on Windows.")
        proc = subprocess.run(["shutdown.exe", "/a"], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            return ActionResult(success=True, message="Scheduled shutdown cancelled.")
        return ActionResult(success=True, message="No active system shutdown was scheduled.")

    @staticmethod
    def record_screen() -> ActionResult:
        try:
            pyautogui.hotkey("win", "alt", "r")
            return ActionResult(success=True, message="Toggled Windows screen recording.")
        except Exception as exc:
            return ActionResult(success=False, message=f"Could not start screen recording: {exc}")

    # ------------------------------------------------------------------
    # Typing & Editing in Active Application
    # ------------------------------------------------------------------
    def type_text(self, text: str, press_enter: bool = False) -> ActionResult:
        """Type text into the currently focused window via clipboard paste for reliability."""
        clean = (text or "").strip()
        if not clean:
            return ActionResult(success=False, message="Nothing to type.")
        try:
            pyperclip.copy(clean)
            pyautogui.hotkey("ctrl", "v")
            if press_enter:
                time.sleep(0.08)
                pyautogui.press("enter")
            return ActionResult(success=True, message="Typed your text.")
        except Exception as exc:
            logger.warning("Clipboard paste failed (%s), falling back to keystrokes.", exc)
            try:
                pyautogui.write(clean, interval=0.015)
                if press_enter:
                    pyautogui.press("enter")
                return ActionResult(success=True, message="Typed your text.")
            except Exception as inner_exc:
                return ActionResult(success=False, message=f"Could not type text: {inner_exc}")

    # ------------------------------------------------------------------
    # Allowlisted Browser, Scroll & Window Shortcuts
    # ------------------------------------------------------------------
    def press_key(self, key: str, label: str = "") -> ActionResult:
        pyautogui.press(key)
        return ActionResult(success=True, message=label or f"Pressed {key}.")

    def hotkey(self, *keys: str, label: str = "") -> ActionResult:
        pyautogui.hotkey(*keys)
        return ActionResult(success=True, message=label or "Done.")

    def scroll(self, clicks: int) -> ActionResult:
        pyautogui.scroll(clicks)
        direction = "up" if clicks > 0 else "down"
        return ActionResult(success=True, message=f"Scrolled {direction}.")

    def scroll_percent(self, direction: str, percent: int) -> ActionResult:
        clamped = max(10, min(100, int(percent)))
        clicks = int((clamped / 10.0) * 140)
        if direction == "down":
            clicks = -clicks
        pyautogui.scroll(clicks)
        return ActionResult(success=True, message=f"Scrolled {direction} {clamped}%.")

    def find_in_page(self, query: str) -> ActionResult:
        clean = (query or "").strip()
        if not clean:
            return ActionResult(success=False, message="Specify text to find.")
        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.15)
        return self.type_text(clean, press_enter=True)

    # ------------------------------------------------------------------
    # Direct YouTube Video Search & Play
    # ------------------------------------------------------------------
    def play_youtube(self, query: str) -> ActionResult:
        """Resolve the top YouTube video for query and open it directly to play."""
        clean = (query or "").strip()
        if not clean:
            webbrowser.open("https://www.youtube.com")
            return ActionResult(success=True, message="Opening YouTube.")

        encoded = urllib.parse.quote_plus(clean)
        search_url = f"https://www.youtube.com/results?search_query={encoded}"
        video_url = ""

        try:
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
            resp = requests.get(search_url, headers=headers, timeout=6.0)
            if resp.ok:
                ids = re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', resp.text)
                if ids:
                    video_url = f"https://www.youtube.com/watch?v={ids[0]}"
        except Exception as exc:
            logger.debug("Direct YouTube lookup fallback triggered: %s", exc)

        target_url = video_url or search_url
        webbrowser.open(target_url)
        if video_url:
            return ActionResult(
                success=True,
                message=f"Playing {clean} on YouTube.",
                data={"url": video_url},
            )
        return ActionResult(
            success=True,
            message=f"Searching YouTube for {clean}.",
            data={"url": search_url},
        )
