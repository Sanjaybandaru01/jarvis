"""Application entry point for JARVIS AI Personal Assistant."""

from __future__ import annotations

import ctypes
import logging
import os
import sys

from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from core.assistant import JarvisAssistant
from core.config import DEFAULT_DB_PATH, DEFAULT_ENV_PATH, ConfigManager, set_windows_autostart
from database.db_manager import DatabaseManager
from ui.main_window import JarvisMainWindow

INSTANCE_SERVER_NAME = "JARVIS_AI_SINGLE_INSTANCE_V1"
MUTEX_NAME = "Local\\JARVIS_AI_SINGLE_INSTANCE_MUTEX_V1"
ERROR_ALREADY_EXISTS = 183


def _acquire_os_mutex() -> object | None:
    """Acquire a Windows kernel mutex to prevent duplicate background instances."""
    if os.name != "nt":
        return object()
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, True, MUTEX_NAME)
    if not handle:
        return object()
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return handle


def _notify_existing_instance() -> bool:
    """Ask an already-running JARVIS instance to show its window."""
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_SERVER_NAME)
    if sock.waitForConnected(400):
        sock.write(b"SHOW\n")
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return True
    return False


def main() -> int:
    """Initialize configuration, database, assistant core, and PySide6 GUI."""
    start_hidden = "--background" in sys.argv[1:]
    mutex_handle = _acquire_os_mutex()
    app = QApplication(sys.argv)
    app.setApplicationName("JARVIS AI")
    app.setOrganizationName("JARVIS")

    if mutex_handle is None:
        if not start_hidden:
            _notify_existing_instance()
        return 0

    db = DatabaseManager(DEFAULT_DB_PATH)
    config = ConfigManager(db=db, env_path=DEFAULT_ENV_PATH, db_path=DEFAULT_DB_PATH)
    config.setup_logging(level=logging.INFO)

    # Only update Windows Startup registration if explicitly enabled by user
    if config.get("autostart_on_login", False):
        set_windows_autostart(True, background=True)

    logger = logging.getLogger(__name__)
    logger.info("Starting JARVIS AI Personal Assistant (background=%s)...", start_hidden)

    assistant = JarvisAssistant(config=config, db=db)
    window = JarvisMainWindow(assistant=assistant)

    QLocalServer.removeServer(INSTANCE_SERVER_NAME)
    instance_server = QLocalServer(window)
    instance_server.listen(INSTANCE_SERVER_NAME)

    def _on_second_launch() -> None:
        conn = instance_server.nextPendingConnection()
        if conn is not None:
            conn.waitForReadyRead(100)
            conn.close()
            conn.deleteLater()
        window._restore_from_tray()

    instance_server.newConnection.connect(_on_second_launch)

    if start_hidden and window.tray_icon is not None and window.tray_icon.isVisible():
        window.hide()
    else:
        window.show()
        window._restore_from_tray()

    try:
        rc = app.exec()
    finally:
        instance_server.close()
        if os.name == "nt" and isinstance(mutex_handle, int):
            ctypes.windll.kernel32.ReleaseMutex(mutex_handle)
            ctypes.windll.kernel32.CloseHandle(mutex_handle)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
