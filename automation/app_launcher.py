"""Allowlisted application launcher, graceful window closer, and WhatsApp helper for JARVIS AI.

Only explicitly approved applications can be opened or closed, and shell
execution is never used.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import shutil
import subprocess
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psutil

logger = logging.getLogger(__name__)

WM_CLOSE = 0x0010


@dataclass
class ActionResult:
    """Standardized result returned by automation modules."""

    success: bool
    message: str
    data: Any = None


@dataclass(frozen=True)
class AppSpec:
    """Definition of an allowlisted desktop application."""

    canonical_name: str
    display_name: str
    aliases: tuple[str, ...]
    executables: tuple[str, ...]
    process_names: tuple[str, ...] = ()
    known_paths: tuple[str, ...] = ()
    uri_fallback: str = ""
    uwp_aumid: str = ""


ALLOWED_APPS: tuple[AppSpec, ...] = (
    AppSpec(
        canonical_name="notepad",
        display_name="Notepad",
        aliases=("notepad", "text editor", "note pad"),
        executables=("notepad.exe",),
        process_names=("notepad.exe",),
    ),
    AppSpec(
        canonical_name="calculator",
        display_name="Calculator",
        aliases=("calculator", "calc"),
        executables=("calc.exe",),
        process_names=("calculatorapp.exe", "calculator.exe", "calc.exe", "win32calc.exe"),
    ),
    AppSpec(
        canonical_name="chrome",
        display_name="Google Chrome",
        aliases=("chrome", "google chrome"),
        executables=("chrome.exe",),
        process_names=("chrome.exe",),
        known_paths=(
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        ),
    ),
    AppSpec(
        canonical_name="edge",
        display_name="Microsoft Edge",
        aliases=("edge", "microsoft edge", "msedge"),
        executables=("msedge.exe",),
        process_names=("msedge.exe",),
        known_paths=(
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ),
    ),
    AppSpec(
        canonical_name="firefox",
        display_name="Mozilla Firefox",
        aliases=("firefox", "mozilla firefox"),
        executables=("firefox.exe",),
        process_names=("firefox.exe",),
        known_paths=(
            r"C:\Program Files\Mozilla Firefox\firefox.exe",
            r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
        ),
    ),
    AppSpec(
        canonical_name="whatsapp",
        display_name="WhatsApp",
        aliases=("whatsapp", "whats app", "whatsapp desktop"),
        executables=("WhatsApp.exe",),
        process_names=("whatsapp.exe", "whatsapp.root.exe"),
        known_paths=(
            str(Path.home() / "AppData" / "Local" / "WhatsApp" / "WhatsApp.exe"),
        ),
        uri_fallback="whatsapp:",
        uwp_aumid="5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
    ),
    AppSpec(
        canonical_name="spotify",
        display_name="Spotify",
        aliases=("spotify",),
        executables=("Spotify.exe",),
        process_names=("spotify.exe",),
        known_paths=(
            str(Path.home() / "AppData" / "Roaming" / "Spotify" / "Spotify.exe"),
        ),
        uri_fallback="spotify:",
    ),
    AppSpec(
        canonical_name="discord",
        display_name="Discord",
        aliases=("discord",),
        executables=("Discord.exe",),
        process_names=("discord.exe",),
    ),
    AppSpec(
        canonical_name="telegram",
        display_name="Telegram",
        aliases=("telegram", "telegram desktop"),
        executables=("Telegram.exe",),
        process_names=("telegram.exe",),
        known_paths=(
            str(Path.home() / "AppData" / "Roaming" / "Telegram Desktop" / "Telegram.exe"),
        ),
        uri_fallback="tg:",
    ),
    AppSpec(
        canonical_name="vlc",
        display_name="VLC Media Player",
        aliases=("vlc", "vlc media player", "vlc player"),
        executables=("vlc.exe",),
        process_names=("vlc.exe",),
        known_paths=(
            r"C:\Program Files\VideoLAN\VLC\vlc.exe",
            r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe",
        ),
    ),
    AppSpec(
        canonical_name="word",
        display_name="Microsoft Word",
        aliases=("word", "microsoft word", "ms word"),
        executables=("WINWORD.EXE",),
        process_names=("winword.exe",),
        known_paths=(
            r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE",
            r"C:\Program Files (x86)\Microsoft Office\root\Office16\WINWORD.EXE",
        ),
    ),
    AppSpec(
        canonical_name="excel",
        display_name="Microsoft Excel",
        aliases=("excel", "microsoft excel", "ms excel"),
        executables=("EXCEL.EXE",),
        process_names=("excel.exe",),
        known_paths=(
            r"C:\Program Files\Microsoft Office\root\Office16\EXCEL.EXE",
            r"C:\Program Files (x86)\Microsoft Office\root\Office16\EXCEL.EXE",
        ),
    ),
    AppSpec(
        canonical_name="powerpoint",
        display_name="Microsoft PowerPoint",
        aliases=("powerpoint", "microsoft powerpoint", "ms powerpoint", "ppt"),
        executables=("POWERPNT.EXE",),
        process_names=("powerpnt.exe",),
        known_paths=(
            r"C:\Program Files\Microsoft Office\root\Office16\POWERPNT.EXE",
            r"C:\Program Files (x86)\Microsoft Office\root\Office16\POWERPNT.EXE",
        ),
    ),
    AppSpec(
        canonical_name="antigravity",
        display_name="Antigravity",
        aliases=("antigravity", "anti gravity"),
        executables=("Antigravity.exe",),
        process_names=("antigravity.exe",),
        uwp_aumid="electron.app.Antigravity",
    ),
    AppSpec(
        canonical_name="cmd",
        display_name="Command Prompt",
        aliases=("command prompt", "cmd"),
        executables=("cmd.exe",),
        process_names=("cmd.exe",),
    ),
    AppSpec(
        canonical_name="powershell",
        display_name="PowerShell",
        aliases=("powershell", "windows powershell"),
        executables=("powershell.exe",),
        process_names=("powershell.exe",),
    ),
    AppSpec(
        canonical_name="terminal",
        display_name="Windows Terminal",
        aliases=("windows terminal", "terminal"),
        executables=("wt.exe",),
        process_names=("windowsterminal.exe",),
        uwp_aumid="Microsoft.WindowsTerminal_8wekyb3d8bbwe!App",
    ),
    AppSpec(
        canonical_name="control_panel",
        display_name="Control Panel",
        aliases=("control panel",),
        executables=("control.exe",),
        process_names=("control.exe",),
    ),
    AppSpec(
        canonical_name="device_manager",
        display_name="Device Manager",
        aliases=("device manager",),
        executables=(),
        process_names=("mmc.exe",),
        uri_fallback="devmgmt.msc",
    ),
    AppSpec(
        canonical_name="explorer",
        display_name="File Explorer",
        aliases=(
            "explorer",
            "file explorer",
            "file manager",
            "this file manager",
            "folder",
            "this folder",
            "files",
            "my computer",
        ),
        executables=("explorer.exe",),
        process_names=("explorer.exe",),
    ),
    AppSpec(
        canonical_name="paint",
        display_name="Paint",
        aliases=("paint", "mspaint"),
        executables=("mspaint.exe",),
        process_names=("mspaint.exe",),
    ),
    AppSpec(
        canonical_name="task_manager",
        display_name="Task Manager",
        aliases=("task manager", "taskmgr"),
        executables=("taskmgr.exe",),
        process_names=("taskmgr.exe",),
    ),
    AppSpec(
        canonical_name="vscode",
        display_name="Visual Studio Code",
        aliases=("vscode", "vs code", "visual studio code", "code"),
        executables=("Code.exe", "code.cmd"),
        process_names=("code.exe",),
        known_paths=(
            str(Path.home() / "AppData" / "Local" / "Programs" / "Microsoft VS Code" / "Code.exe"),
            r"C:\Program Files\Microsoft VS Code\Code.exe",
        ),
    ),
    AppSpec(
        canonical_name="settings",
        display_name="Windows Settings",
        aliases=("windows settings", "system settings", "pc settings"),
        executables=(),
        process_names=("systemsettings.exe",),
        uri_fallback="ms-settings:",
    ),
)

BROWSER_PROCESS_NAMES = ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe")
BROWSER_CLOSE_ALIASES = {
    "google",
    "youtube",
    "gmail",
    "wikipedia",
    "github",
    "reddit",
    "browser",
    "web browser",
    "internet",
    "tab",
}


class AppLauncher:
    """Validates, launches, and gracefully closes allowlisted desktop applications."""

    def __init__(self) -> None:
        self._alias_map: dict[str, AppSpec] = {}
        for spec in ALLOWED_APPS:
            self._alias_map[spec.canonical_name.lower()] = spec
            for alias in spec.aliases:
                self._alias_map[alias.lower()] = spec

    def list_supported_apps(self) -> list[dict[str, str]]:
        """Return display names and canonical keys of supported apps."""
        return [
            {"key": spec.canonical_name, "name": spec.display_name}
            for spec in ALLOWED_APPS
        ]

    def resolve_app(self, app_query: str) -> AppSpec | None:
        """Resolve a user-provided application name against the allowlist."""
        cleaned = (app_query or "").strip().lower()
        if cleaned in self._alias_map:
            return self._alias_map[cleaned]
        for alias, spec in self._alias_map.items():
            if alias in cleaned:
                return spec
        return None

    def _find_executable(self, spec: AppSpec) -> str | None:
        for exe in spec.executables:
            found = shutil.which(exe)
            if found:
                return found
        for raw_path in spec.known_paths:
            expanded = os.path.expandvars(raw_path)
            if Path(expanded).is_file():
                return expanded
        return None

    def launch(self, app_query: str) -> ActionResult:
        """Launch an allowlisted application without invoking a shell."""
        spec = self.resolve_app(app_query)
        if spec is None:
            supported = ", ".join(s.display_name for s in ALLOWED_APPS)
            return ActionResult(
                success=False,
                message=(
                    f"'{app_query}' is not in the approved application allowlist. "
                    f"Supported apps: {supported}."
                ),
            )

        exe_path = self._find_executable(spec)
        try:
            if exe_path:
                subprocess.Popen(
                    [exe_path],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                logger.info("Launched allowlisted app '%s' via '%s'", spec.display_name, exe_path)
                return ActionResult(
                    success=True,
                    message=f"Opening {spec.display_name}.",
                    data={"app": spec.canonical_name, "path": exe_path},
                )

            if spec.uwp_aumid and os.name == "nt":
                subprocess.Popen(
                    ["explorer.exe", f"shell:AppsFolder\\{spec.uwp_aumid}"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                logger.info("Launched allowlisted UWP app '%s'", spec.display_name)
                return ActionResult(
                    success=True,
                    message=f"Opening {spec.display_name}.",
                    data={"app": spec.canonical_name, "uwp_aumid": spec.uwp_aumid},
                )

            if spec.uri_fallback and hasattr(os, "startfile"):
                os.startfile(spec.uri_fallback)  # type: ignore[attr-defined]
                logger.info("Opened allowlisted URI app '%s'", spec.display_name)
                return ActionResult(
                    success=True,
                    message=f"Opening {spec.display_name}.",
                    data={"app": spec.canonical_name, "uri": spec.uri_fallback},
                )

            return ActionResult(
                success=False,
                message=f"{spec.display_name} does not appear to be installed on this system.",
            )
        except OSError as exc:
            logger.error("Failed to launch '%s': %s", spec.display_name, exc)
            return ActionResult(
                success=False,
                message=f"Could not open {spec.display_name}: {exc}",
            )

    @staticmethod
    def _post_wm_close_to_pids(target_pids: set[int], explorer_only_folders: bool = False) -> int:
        """Send graceful WM_CLOSE to visible top-level windows belonging to target_pids."""
        if os.name != "nt" or not target_pids:
            return 0
        user32 = ctypes.windll.user32
        closed_windows = 0

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _enum_cb(hwnd: int, _lparam: int) -> bool:
            nonlocal closed_windows
            if not user32.IsWindowVisible(hwnd):
                return True
            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value not in target_pids:
                return True
            if explorer_only_folders:
                cls_buf = ctypes.create_unicode_buffer(128)
                user32.GetClassNameW(hwnd, cls_buf, 128)
                if cls_buf.value not in ("CabinetWClass", "ExploreWClass"):
                    return True
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            closed_windows += 1
            return True

        user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
        return closed_windows

    def close(self, app_query: str) -> ActionResult:
        """Gracefully close an allowlisted application or browser."""
        cleaned = (app_query or "").strip().lower()
        if not cleaned:
            return ActionResult(success=False, message="Please specify which application to close.")

        is_browser_alias = cleaned in BROWSER_CLOSE_ALIASES or re.match(
            r"^[a-z0-9.-]+\.[a-z]{2,}$", cleaned
        )
        spec = self.resolve_app(cleaned)

        if spec is None and not is_browser_alias:
            return ActionResult(
                success=False,
                message=f"'{app_query}' is not in the approved application allowlist for closing.",
            )

        if is_browser_alias and spec is None:
            target_proc_names = set(BROWSER_PROCESS_NAMES)
            display_name = "web browser"
            is_explorer = False
        else:
            assert spec is not None
            target_proc_names = {p.lower() for p in spec.process_names}
            display_name = spec.display_name
            is_explorer = spec.canonical_name == "explorer"

        matching_procs: list[psutil.Process] = []
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                pname = (proc.info.get("name") or "").lower()
                if pname in target_proc_names or (
                    spec and spec.canonical_name == "whatsapp" and "whatsapp" in pname
                ):
                    matching_procs.append(proc)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        if not matching_procs:
            return ActionResult(
                success=True,
                message=f"{display_name} is not currently running.",
                data={"app": cleaned, "closed": 0},
            )

        target_pids = {p.pid for p in matching_procs}
        wm_sent = self._post_wm_close_to_pids(target_pids, explorer_only_folders=is_explorer)

        if is_explorer:
            if wm_sent > 0:
                return ActionResult(
                    success=True,
                    message=f"Closed {wm_sent} File Explorer window(s).",
                    data={"closed": wm_sent},
                )
            return ActionResult(
                success=True,
                message="No open File Explorer folder windows were found.",
                data={"closed": 0},
            )

        # Wait briefly for WM_CLOSE to close the processes cleanly
        if wm_sent > 0:
            time.sleep(0.55)

        terminated = 0
        for proc in matching_procs:
            try:
                if proc.is_running():
                    proc.terminate()
                    terminated += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        logger.info("Closed '%s' (wm_close=%d, terminated=%d)", display_name, wm_sent, terminated)
        return ActionResult(
            success=True,
            message=f"Closing {display_name}.",
            data={"app": display_name, "wm_closed": wm_sent, "terminated": terminated},
        )

    def close_all_user_apps(self) -> ActionResult:
        """Gracefully close all running allowlisted user desktop applications (excluding JARVIS & shell)."""
        skip_canonicals = {"explorer", "cmd", "powershell", "terminal", "settings", "control_panel", "device_manager", "task_manager"}
        closed_names: list[str] = []
        for spec in ALLOWED_APPS:
            if spec.canonical_name in skip_canonicals:
                continue
            res = self.close(spec.canonical_name)
            data = res.data or {}
            if (data.get("wm_closed", 0) or data.get("terminated", 0)):
                closed_names.append(spec.display_name)
        if not closed_names:
            return ActionResult(success=True, message="No running user applications needed closing.")
        return ActionResult(
            success=True,
            message=f"Closed: {', '.join(closed_names)}.",
            data={"closed": closed_names},
        )

    @staticmethod
    def open_whatsapp_compose(
        recipient: str,
        message: str,
        phone: str = "",
        auto_send: bool = False,
    ) -> ActionResult:
        """Open WhatsApp with a drafted message (and optionally send after confirmation)."""
        clean_msg = (message or "").strip()
        clean_phone = re.sub(r"[^\d+]", "", (phone or "").strip())
        encoded_msg = urllib.parse.quote(clean_msg)

        if clean_phone:
            digits = clean_phone.lstrip("+")
            uri = f"whatsapp://send?phone={digits}&text={encoded_msg}"
        else:
            uri = f"whatsapp://send?text={encoded_msg}"

        try:
            if hasattr(os, "startfile"):
                os.startfile(uri)  # type: ignore[attr-defined]
            else:
                return ActionResult(success=False, message="WhatsApp URI launching is only supported on Windows here.")

            if clean_phone and auto_send:
                time.sleep(2.4)
                try:
                    import pyautogui

                    pyautogui.press("enter")
                    return ActionResult(
                        success=True,
                        message=f"Sent WhatsApp message to {recipient} ({clean_phone}): '{clean_msg}'.",
                        data={"recipient": recipient, "phone": clean_phone, "message": clean_msg},
                    )
                except Exception as exc:
                    return ActionResult(
                        success=True,
                        message=(
                            f"Opened WhatsApp chat for {recipient} ({clean_phone}) with your message pre-filled, "
                            f"but automatic Enter press failed ({exc}). Please press Enter in WhatsApp."
                        ),
                    )

            if clean_phone:
                return ActionResult(
                    success=True,
                    message=f"Opened WhatsApp chat for {recipient} ({clean_phone}).",
                )

            # No phone number saved yet: search recipient inside WhatsApp Desktop via Ctrl+F
            if recipient and recipient.lower() not in ("contact", "selected contact"):
                try:
                    import pyautogui
                    import pyperclip

                    subprocess.Popen(
                        ["explorer.exe", "shell:AppsFolder\\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    time.sleep(1.5)
                    pyautogui.hotkey("ctrl", "f")
                    time.sleep(0.35)
                    pyautogui.hotkey("ctrl", "a")
                    pyperclip.copy(recipient)
                    pyautogui.hotkey("ctrl", "v")
                    time.sleep(0.9)
                    pyautogui.press("down")
                    time.sleep(0.15)
                    pyautogui.press("enter")
                    time.sleep(0.45)

                    if clean_msg:
                        pyperclip.copy(clean_msg)
                        pyautogui.hotkey("ctrl", "v")
                        if auto_send:
                            time.sleep(0.2)
                            pyautogui.press("enter")
                            return ActionResult(
                                success=True,
                                message=f"Sent '{clean_msg}' to {recipient} on WhatsApp.",
                            )
                        return ActionResult(
                            success=True,
                            message=f"Opened {recipient}'s WhatsApp chat with '{clean_msg}' ready.",
                        )
                    return ActionResult(
                        success=True,
                        message=f"Opened {recipient}'s chat in WhatsApp.",
                    )
                except Exception as exc:
                    logger.warning("WhatsApp Desktop search fallback failed: %s", exc)

            return ActionResult(
                success=True,
                message=f"Opened WhatsApp with your message ready for {recipient}.",
            )
        except OSError as exc:
            logger.error("Failed to open WhatsApp compose URI: %s", exc)
            return ActionResult(
                success=False,
                message=f"Could not open WhatsApp: {exc}",
            )
