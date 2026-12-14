"""Main futuristic desktop window orchestrating all JARVIS UI panels and worker threads."""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QColor, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.assistant import AssistantTurnResult, JarvisAssistant
from core.command_handler import PendingConfirmation
from core.event_manager import AssistantState
from ui.automation_widget import AutomationWidget, RemindersProductivityWidget
from ui.chat_widget import ChatWidget
from ui.dashboard import DashboardWidget, VoiceAssistantWidget
from ui.history_widget import HistoryWidget
from ui.settings_widget import SettingsWidget
from ui.styles import build_stylesheet
from ui.widgets import GlassCard, SectionHeader, TelemetryGauge

logger = logging.getLogger(__name__)


class _EventBridge(QObject):
    """Safely marshals background EventManager callbacks onto the Qt main thread."""

    state_changed = Signal(object, str)
    audio_level = Signal(float, str)
    reminder_due = Signal(dict)
    wake_word_triggered = Signal(str)
    wake_word_error = Signal(str)


class QueryWorker(QThread := __import__("PySide6.QtCore", fromlist=["QThread"]).QThread):
    """Processes user text/command input on a background QThread."""

    completed = Signal(object)

    def __init__(
        self,
        assistant: JarvisAssistant,
        text: str,
        cancel_event: threading.Event,
    ) -> None:
        super().__init__()
        self.assistant = assistant
        self.text = text
        self.cancel_event = cancel_event

    def run(self) -> None:
        result = self.assistant.process_user_message(self.text, cancel_event=self.cancel_event)
        self.completed.emit(result)


class VoiceListenWorker(QThread):
    """Captures and transcribes one microphone utterance off the GUI thread."""

    recognized = Signal(object)

    def __init__(self, assistant: JarvisAssistant, cancel_event: threading.Event) -> None:
        super().__init__()
        self.assistant = assistant
        self.cancel_event = cancel_event

    def run(self) -> None:
        res = self.assistant.speech_engine.listen_once(
            timeout=6.0,
            phrase_time_limit=15.0,
            cancel_event=self.cancel_event,
        )
        self.recognized.emit(res)


class SpeakWorker(QThread):
    """Speaks a response on a background thread without blocking the GUI."""

    finished_speaking = Signal(bool)

    def __init__(self, assistant: JarvisAssistant, text: str) -> None:
        super().__init__()
        self.assistant = assistant
        self.text = text

    def run(self) -> None:
        completed = self.assistant.speak_response(self.text)
        self.finished_speaking.emit(completed)


class JarvisMainWindow(QMainWindow):
    """Primary JARVIS AI futuristic desktop interface."""

    def __init__(self, assistant: JarvisAssistant) -> None:
        super().__init__()
        self.assistant = assistant
        self._query_worker: QueryWorker | None = None
        self._listen_worker: VoiceListenWorker | None = None
        self._speak_worker: SpeakWorker | None = None
        self._listen_cancel = threading.Event()
        self._query_cancel = threading.Event()
        self._is_listening = False
        self._listening_from_voice_flow = False
        self._force_quit = False
        self._tray_notified = False

        self.setWindowTitle("J.A.R.V.I.S — Personal AI Assistant")
        self.resize(1380, 860)
        self.setMinimumSize(1080, 700)

        self._app_icon = self._build_tray_icon()
        self.setWindowIcon(self._app_icon)

        self._bridge = _EventBridge(self)
        self._connect_events()
        self._build_ui()
        self._setup_tray()
        self._apply_appearance_settings()
        self._start_timers()

        self.assistant.start_background_services()
        self._load_active_conversation()
        self._refresh_recent_conversations()
        self._update_mic_status_label()
        self._update_model_banner()

        # Keyboard shortcut: Esc stops speaking
        esc_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        esc_shortcut.activated.connect(self._on_stop_speaking)

    # ------------------------------------------------------------------
    # Event Bridge Setup
    # ------------------------------------------------------------------
    def _connect_events(self) -> None:
        ev = self.assistant.events
        ev.subscribe("state_changed", lambda s, d="": self._bridge.state_changed.emit(s, d))
        ev.subscribe("audio_level", lambda lvl, src: self._bridge.audio_level.emit(lvl, src))
        ev.subscribe("reminder_due", lambda rem: self._bridge.reminder_due.emit(rem))
        ev.subscribe("wake_word_triggered", lambda cmd: self._bridge.wake_word_triggered.emit(cmd))
        ev.subscribe("wake_word_error", lambda msg: self._bridge.wake_word_error.emit(msg))

        self._bridge.state_changed.connect(self._on_state_changed)
        self._bridge.audio_level.connect(self._on_audio_level)
        self._bridge.reminder_due.connect(self._on_reminder_due)
        self._bridge.wake_word_triggered.connect(self._on_wake_word_triggered)
        self._bridge.wake_word_error.connect(self._on_wake_word_error)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)

        # Top 3-column body: Sidebar | Center Stack | Right Telemetry Panel
        body = QHBoxLayout()
        body.setSpacing(10)

        body.addWidget(self._build_sidebar())

        self.stack = QStackedWidget()
        self.dashboard_page = DashboardWidget()
        self.chat_page = ChatWidget()
        self.voice_page = VoiceAssistantWidget()
        self.history_page = HistoryWidget(self.assistant.memory)
        self.automation_page = AutomationWidget(self.assistant)
        self.reminders_page = RemindersProductivityWidget(self.assistant)
        self.settings_page = SettingsWidget(self.assistant)
        self.about_page = self._build_about_page()

        self.stack.addWidget(self.dashboard_page)   # 0
        self.stack.addWidget(self.chat_page)        # 1
        self.stack.addWidget(self.voice_page)       # 2
        self.stack.addWidget(self.history_page)     # 3
        self.stack.addWidget(self.automation_page)  # 4
        self.stack.addWidget(self.reminders_page)   # 5
        self.stack.addWidget(self.settings_page)    # 6
        self.stack.addWidget(self.about_page)       # 7
        body.addWidget(self.stack, stretch=1)

        body.addWidget(self._build_right_panel())
        outer.addLayout(body, stretch=1)

        outer.addWidget(self._build_bottom_bar())

        # Wire child page signals
        self.dashboard_page.quick_command.connect(lambda cmd: self._submit_text(cmd, speak=True))
        self.dashboard_page.orb_clicked.connect(self._on_orb_clicked)
        self.dashboard_page.jarvis_enabled_toggled.connect(self._on_wake_toggle_from_voice_page)
        self.dashboard_page.minimize_to_tray_requested.connect(self.close)
        self.dashboard_page.greeting_label.setText(self.assistant.system_info.get_daily_greeting())

        self.chat_page.new_chat_requested.connect(self._on_new_conversation)
        self.chat_page.confirmation_approved.connect(self._on_confirm_approved)
        self.chat_page.confirmation_cancelled.connect(self._on_confirm_cancelled)

        self.voice_page.listen_requested.connect(self._on_mic_clicked)
        self.voice_page.stop_speaking_requested.connect(self._on_stop_speaking)
        wake_initial = bool(self.assistant.config.get("wake_word_enabled", False))
        self.voice_page.wake_word_chk.setChecked(wake_initial)
        self.dashboard_page.set_enable_button_visual(wake_initial)
        self.sidebar_enable_btn.blockSignals(True)
        self.sidebar_enable_btn.setChecked(wake_initial)
        self.sidebar_enable_btn.setText("JARVIS Enabled: ON" if wake_initial else "Enable JARVIS: OFF")
        self.sidebar_enable_btn.blockSignals(False)
        self.voice_page.continuous_chk.setChecked(bool(self.assistant.config.get("continuous_mode", True)))
        self.voice_page.wake_word_toggled.connect(self._on_wake_toggle_from_voice_page)
        self.voice_page.continuous_toggled.connect(
            lambda checked: self.assistant.config.set("continuous_mode", bool(checked))
        )

        self.history_page.conversation_selected.connect(self._open_conversation_by_id)
        self.history_page.data_changed.connect(self._refresh_recent_conversations)

        self.settings_page.settings_applied.connect(self._on_settings_applied)
        self.settings_page.history_cleared.connect(self._on_history_cleared_from_settings)

        self._switch_page(0)

    def _build_sidebar(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("SidebarPanel")
        panel.setFixedWidth(226)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 16, 14, 14)
        layout.setSpacing(6)

        brand = QLabel("J.A.R.V.I.S")
        brand.setObjectName("BrandTitle")
        brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(brand)

        sub = QLabel("PERSONAL AI SYSTEM")
        sub.setObjectName("MutedLabel")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(sub)

        layout.addSpacing(14)

        nav_items = [
            "Dashboard",
            "AI Chat",
            "Voice Assistant",
            "Conversation History",
            "Computer Automation",
            "Reminders",
            "Settings",
            "About",
        ]
        self._nav_buttons: list[QPushButton] = []
        for idx, label in enumerate(nav_items):
            btn = QPushButton(label)
            btn.setObjectName("NavButton")
            btn.clicked.connect(lambda checked=False, i=idx: self._switch_page(i))
            layout.addWidget(btn)
            self._nav_buttons.append(btn)

        layout.addStretch()

        self.sidebar_enable_btn = QPushButton("Enable JARVIS: OFF")
        self.sidebar_enable_btn.setCheckable(True)
        self.sidebar_enable_btn.toggled.connect(self._on_wake_toggle_from_voice_page)
        layout.addWidget(self.sidebar_enable_btn)

        self.sidebar_status_lbl = QLabel("STATUS: ONLINE")
        self.sidebar_status_lbl.setObjectName("StatePill")
        self.sidebar_status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.sidebar_status_lbl)

        self.exit_app_btn = QPushButton("Exit JARVIS")
        self.exit_app_btn.setObjectName("DangerButton")
        self.exit_app_btn.clicked.connect(self._quit_application)
        layout.addWidget(self.exit_app_btn)
        return panel

    @staticmethod
    def _build_tray_icon() -> QIcon:
        pixmap = QPixmap(64, 64)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor("#050A14"))
        painter.setPen(QPen(QColor("#00E5FF"), 4))
        painter.drawEllipse(6, 6, 52, 52)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#38BDF8"), 2.5))
        painter.drawEllipse(16, 16, 32, 32)
        painter.setBrush(QColor("#00E5FF"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(26, 26, 12, 12)
        painter.end()
        return QIcon(pixmap)

    def _setup_tray(self) -> None:
        self.tray_icon: QSystemTrayIcon | None = None
        self.tray_wake_action: QAction | None = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return

        tray = QSystemTrayIcon(self._app_icon, self)
        tray.setToolTip("J.A.R.V.I.S AI — Say 'Hey Jarvis' anytime")
        menu = QMenu(self)

        open_act = QAction("Open JARVIS", self)
        open_act.triggered.connect(self._restore_from_tray)
        menu.addAction(open_act)

        listen_act = QAction("Listen Now", self)
        listen_act.triggered.connect(self._start_listening)
        menu.addAction(listen_act)

        wake_act = QAction("Enable JARVIS ('Hey Jarvis' Background)", self)
        wake_act.setCheckable(True)
        wake_act.setChecked(bool(self.assistant.config.get("wake_word_enabled", False)))
        wake_act.toggled.connect(self._on_wake_toggle_from_voice_page)
        menu.addAction(wake_act)
        self.tray_wake_action = wake_act

        menu.addSeparator()
        exit_act = QAction("Exit JARVIS", self)
        exit_act.triggered.connect(self._quit_application)
        menu.addAction(exit_act)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self.tray_icon = tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self.setWindowState((self.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive)
        self.showNormal()
        self.raise_()
        self.activateWindow()
        try:
            import ctypes
            import os

            if os.name == "nt":
                hwnd = int(self.winId())
                ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                ctypes.windll.user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    def _quit_application(self) -> None:
        self._force_quit = True
        self.close()

    def _build_right_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("RightPanel")
        panel.setFixedWidth(275)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        # Date & Time Card
        clock_card = GlassCard()
        clock_layout = QVBoxLayout(clock_card)
        clock_layout.setContentsMargins(12, 10, 12, 10)
        clock_layout.setSpacing(2)
        self.time_label = QLabel("00:00:00")
        self.time_label.setObjectName("ClockLabel")
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.date_label = QLabel("")
        self.date_label.setObjectName("MutedLabel")
        self.date_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        clock_layout.addWidget(self.time_label)
        clock_layout.addWidget(self.date_label)
        layout.addWidget(clock_card)

        # CPU & RAM Circular Gauges
        gauge_card = GlassCard()
        gauge_layout = QHBoxLayout(gauge_card)
        gauge_layout.setContentsMargins(8, 8, 8, 8)
        self.cpu_gauge = TelemetryGauge("CPU")
        self.ram_gauge = TelemetryGauge("RAM")
        gauge_layout.addWidget(self.cpu_gauge)
        gauge_layout.addWidget(self.ram_gauge)
        layout.addWidget(gauge_card)

        # Assistant & Mic Status Card
        status_card = GlassCard()
        st_layout = QVBoxLayout(status_card)
        st_layout.setContentsMargins(12, 10, 12, 10)
        st_layout.setSpacing(6)

        st_title = QLabel("SYSTEM TELEMETRY")
        st_title.setObjectName("SectionTitle")
        st_layout.addWidget(st_title)

        self.right_state_lbl = QLabel("State: SYSTEM ONLINE")
        self.right_state_lbl.setWordWrap(True)
        self.mic_status_lbl = QLabel("Microphone: Standby")
        self.mic_status_lbl.setObjectName("MutedLabel")
        self.mic_status_lbl.setWordWrap(True)
        self.voice_engine_lbl = QLabel("Voice Engine: Checking...")
        self.voice_engine_lbl.setObjectName("MutedLabel")
        self.voice_engine_lbl.setWordWrap(True)

        st_layout.addWidget(self.right_state_lbl)
        st_layout.addWidget(self.mic_status_lbl)
        st_layout.addWidget(self.voice_engine_lbl)
        layout.addWidget(status_card)

        # Recent Conversations
        recent_title = QLabel("RECENT SESSIONS")
        recent_title.setObjectName("SectionTitle")
        layout.addWidget(recent_title)

        self.recent_conv_list = QListWidget()
        self.recent_conv_list.itemClicked.connect(self._on_recent_clicked)
        layout.addWidget(self.recent_conv_list, stretch=1)
        return panel

    def _build_bottom_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("BottomBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        self.text_input = QLineEdit()
        self.text_input.setPlaceholderText("Ask JARVIS anything or issue an approved command...")
        self.text_input.returnPressed.connect(self._on_send_clicked)
        layout.addWidget(self.text_input, stretch=1)

        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("PrimaryButton")
        self.send_btn.clicked.connect(self._on_send_clicked)
        layout.addWidget(self.send_btn)

        self.mic_btn = QPushButton("Listen")
        self.mic_btn.setObjectName("PrimaryButton")
        self.mic_btn.clicked.connect(self._on_mic_clicked)
        layout.addWidget(self.mic_btn)

        self.pause_tts_btn = QPushButton("Pause")
        self.pause_tts_btn.setEnabled(False)
        self.pause_tts_btn.clicked.connect(self._on_pause_speaking)
        layout.addWidget(self.pause_tts_btn)

        self.stop_tts_btn = QPushButton("Stop Speaking")
        self.stop_tts_btn.setObjectName("DangerButton")
        self.stop_tts_btn.setEnabled(False)
        self.stop_tts_btn.clicked.connect(self._on_stop_speaking)
        layout.addWidget(self.stop_tts_btn)

        self.mute_btn = QPushButton("Mute")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setChecked(bool(self.assistant.config.get("muted", False)))
        self.mute_btn.toggled.connect(self._on_mute_toggled)
        layout.addWidget(self.mute_btn)

        self.clear_btn = QPushButton("Clear Chat")
        self.clear_btn.clicked.connect(self._on_clear_conversation)
        layout.addWidget(self.clear_btn)
        return bar

    def _build_about_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        layout.addWidget(
            SectionHeader(
                "About J.A.R.V.I.S AI",
                "Modular voice-enabled personal desktop assistant powered by Groq, Piper/pyttsx3, SQLite, and PySide6.",
            )
        )

        card = GlassCard()
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 16, 16, 16)
        info = QTextEdit()
        info.setReadOnly(True)
        info.setPlainText(
            "J.A.R.V.I.S AI Personal Assistant\n"
            "=================================\n\n"
            "• AI Brain: Groq Python SDK (configurable model; default openai/gpt-oss-20b)\n"
            "• Voice Recognition: SpeechRecognition (Google STT & optional offline Vosk)\n"
            "• Wake Phrase: 'Hey Jarvis' (energy-gated local detection; disabled unless enabled)\n"
            "• Voice Synthesis: Piper TTS (preferred offline ONNX) with pyttsx3 SAPI5 fallback\n"
            "• GUI & Visualizer: PySide6 custom 60fps audio-reactive circular HUD\n"
            "• Persistence: Local SQLite database (conversations, memories, reminders, tasks, notes, settings)\n"
            "• Security & Privacy:\n"
            "   - GROQ_API_KEY is read from .env and redacted from logs.\n"
            "   - Arbitrary AI shell command execution is blocked.\n"
            "   - Only allowlisted apps and validated actions run.\n"
            "   - Consequential actions (screenshots, deleting files, executables) require confirmation.\n"
            "   - Press ESC or 'Stop Speaking' at any time to halt voice output immediately.\n"
        )
        c_layout.addWidget(info)
        layout.addWidget(card, stretch=1)
        return page

    # ------------------------------------------------------------------
    # Timers & Telemetry
    # ------------------------------------------------------------------
    def _start_timers(self) -> None:
        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start()
        self._update_clock()

        self._telemetry_timer = QTimer(self)
        self._telemetry_timer.setInterval(1800)
        self._telemetry_timer.timeout.connect(self._update_telemetry)
        self._telemetry_timer.start()
        self._update_telemetry()

    def _update_clock(self) -> None:
        now = datetime.now()
        self.time_label.setText(now.strftime("%I:%M:%S %p").lstrip("0"))
        self.date_label.setText(now.strftime("%A, %b %d, %Y"))

    def _update_telemetry(self) -> None:
        snap = self.assistant.system_info.get_snapshot()
        self.cpu_gauge.set_value(snap["cpu_percent"])
        self.ram_gauge.set_value(snap["ram_percent"])

    # ------------------------------------------------------------------
    # Navigation & Appearance
    # ------------------------------------------------------------------
    def _switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for idx, btn in enumerate(self._nav_buttons):
            btn.setProperty("active", idx == index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        if index == 3:
            self.history_page.refresh()
        elif index == 4:
            self.automation_page.refresh_diagnostics()
        elif index == 5:
            self.reminders_page.refresh_all()
        elif index == 6:
            self.settings_page.refresh_privacy_summary()

    def _apply_appearance_settings(self) -> None:
        cfg = self.assistant.config
        accent = str(cfg.get("accent_color", "#00E5FF"))
        font_size = int(cfg.get("font_size", 13))
        anim = bool(cfg.get("animations_enabled", True))
        intensity = float(cfg.get("visualizer_intensity", 1.0))

        self.setStyleSheet(build_stylesheet(accent_color=accent, font_size=font_size))
        for vis in (self.dashboard_page.visualizer, self.voice_page.visualizer):
            vis.set_accent_color(accent)
            vis.set_animations_enabled(anim)
            vis.set_intensity(intensity)
        self.cpu_gauge.set_accent_color(accent)
        self.ram_gauge.set_accent_color(accent)

    # ------------------------------------------------------------------
    # Conversation & State Updates
    # ------------------------------------------------------------------
    def _load_active_conversation(self) -> None:
        msgs = self.assistant.memory.get_current_messages()
        self.chat_page.load_messages(msgs)

    def _refresh_recent_conversations(self) -> None:
        convs = self.assistant.memory.list_conversations(limit=12)
        self.recent_conv_list.clear()
        for c in convs:
            item = QListWidgetItem(c["title"])
            item.setData(Qt.ItemDataRole.UserRole, int(c["id"]))
            self.recent_conv_list.addItem(item)

    def _on_recent_clicked(self, item: QListWidgetItem) -> None:
        conv_id = int(item.data(Qt.ItemDataRole.UserRole))
        self._open_conversation_by_id(conv_id)

    def _open_conversation_by_id(self, conv_id: int) -> None:
        msgs = self.assistant.memory.load_conversation(conv_id)
        self.chat_page.load_messages(msgs)
        self._switch_page(1)

    def _on_new_conversation(self) -> None:
        self.assistant.memory.start_new_conversation("New Conversation")
        self.chat_page.clear_messages()
        self._refresh_recent_conversations()

    def _on_clear_conversation(self) -> None:
        self.assistant.memory.clear_current_conversation()
        self.chat_page.clear_messages()
        self.dashboard_page.set_last_exchange("Cleared.", "Started a fresh conversation.")
        self._refresh_recent_conversations()

    def _update_mic_status_label(self) -> None:
        cfg = self.assistant.config
        muted = bool(cfg.get("muted", False))
        wake = bool(cfg.get("wake_word_enabled", False))
        backend = str(cfg.get("stt_backend", "google")).upper()
        if muted:
            self.mic_status_lbl.setText("Microphone / Output: MUTED")
            self.mute_btn.setText("Unmute")
        else:
            wake_str = "Wake: 'Hey Jarvis' ON" if wake else "Wake: OFF"
            self.mic_status_lbl.setText(f"Mic ({backend}): Ready  |  {wake_str}")
            self.mute_btn.setText("Mute")

        tts_status = self.assistant.tts_engine.get_engine_status()
        self.voice_engine_lbl.setText(
            f"Voice Engine: {tts_status['active_engine']} "
            f"(Piper models: {tts_status['piper_models_count']})"
        )

    def _update_model_banner(self) -> None:
        model = self.assistant.config.get("groq_model", "openai/gpt-oss-20b")
        tts_status = self.assistant.tts_engine.get_engine_status()
        self.dashboard_page.model_info_label.setText(
            f"Model: {model}  |  Voice: {tts_status['active_engine']}  |  STT: {self.assistant.config.get('stt_backend', 'google')}"
        )

    def _on_state_changed(self, state: AssistantState, detail: str) -> None:
        self.dashboard_page.update_state(state, detail)
        self.voice_page.update_state(state, detail)
        self.right_state_lbl.setText(f"State: {state.value}" + (f" ({detail})" if detail else ""))
        self.sidebar_status_lbl.setText(state.value)

        is_speaking = state == AssistantState.SPEAKING
        self.stop_tts_btn.setEnabled(is_speaking)
        self.pause_tts_btn.setEnabled(is_speaking)
        if not is_speaking:
            self.pause_tts_btn.setText("Pause")

    def _on_audio_level(self, level: float, source: str) -> None:
        self.dashboard_page.visualizer.set_audio_level(level)
        self.voice_page.visualizer.set_audio_level(level)

    # ------------------------------------------------------------------
    # Input & AI/Voice Execution Flow
    # ------------------------------------------------------------------
    def _on_send_clicked(self) -> None:
        text = self.text_input.text().strip()
        if not text:
            return
        self.text_input.clear()
        self._listening_from_voice_flow = False
        self._submit_text(text, speak=True)

    def _submit_text(self, text: str, speak: bool = True) -> None:
        if self._query_worker and self._query_worker.isRunning():
            if self.assistant.config.get("wake_word_enabled", False):
                self.assistant.wake_word_listener.resume()
            return

        # Stop any ongoing speech cleanly before starting a new turn
        self.assistant.stop_speaking()

        self.chat_page.append_message("user", text)
        self.dashboard_page.set_last_exchange(text, "Processing...")
        self.voice_page.set_transcript(text, "Thinking...")
        self.send_btn.setEnabled(False)

        self._query_cancel = threading.Event()
        self._query_worker = QueryWorker(self.assistant, text, self._query_cancel)
        self._query_worker.completed.connect(
            lambda res, should_speak=speak: self._on_query_completed(res, should_speak)
        )
        self._query_worker.start()

    def _on_query_completed(self, result: AssistantTurnResult, speak: bool) -> None:
        self.send_btn.setEnabled(True)
        self.chat_page.append_message("assistant", result.reply)
        self.dashboard_page.set_last_exchange(result.user_text, result.reply)
        self.voice_page.set_transcript(result.user_text, result.reply)
        self._refresh_recent_conversations()

        if result.action_name == "shutdown_background":
            self._listening_from_voice_flow = False
            self._on_wake_toggle_from_voice_page(False)
            self.assistant.events.set_state(AssistantState.IDLE, "Background disabled (manual enable required)")

        if result.action_name == "sleep_listening":
            self._listening_from_voice_flow = False
            self.assistant.events.set_state(AssistantState.IDLE, "Standby — Say 'Hey Jarvis'")

        if result.action_name == "wake_listening":
            self._on_wake_toggle_from_voice_page(True)
            self._listening_from_voice_flow = True

        if result.action_name in ("change_voice", "voice_volume", "voice_speed", "text_mode", "voice_mode", "mute_mic"):
            self._update_mic_status_label()
            self._update_model_banner()
            self.mute_btn.setChecked(bool(self.assistant.config.get("muted", False)))

        if result.action_name == "stop_speaking":
            self._on_stop_speaking()
            return

        if result.pending_confirmation is not None:
            self.chat_page.append_confirmation(result.pending_confirmation)
            if self.isHidden() or self.isMinimized():
                self._restore_from_tray()
            # Switch to chat so user immediately sees the confirmation prompt
            if self.stack.currentIndex() != 1:
                self._switch_page(1)

        if result.action_name in ("create_reminder", "add_task"):
            self.reminders_page.refresh_all()

        if speak and result.reply:
            self._speak_text(result.reply)
        elif not result.error:
            self.assistant.events.set_state(AssistantState.IDLE, "Ready")

    def _speak_text(self, text: str) -> None:
        if self._speak_worker and self._speak_worker.isRunning():
            self.assistant.tts_engine.stop()
            self._speak_worker.wait(1000)

        self._speak_worker = SpeakWorker(self.assistant, text)
        self._speak_worker.finished_speaking.connect(self._on_speaking_finished)
        self._speak_worker.start()

    def _on_speaking_finished(self, completed: bool) -> None:
        self.stop_tts_btn.setEnabled(False)
        self.pause_tts_btn.setEnabled(False)
        self.pause_tts_btn.setText("Pause")

        # Continuous conversation mode: automatically listen again if natural speech finished
        if (
            completed
            and self._listening_from_voice_flow
            and self.assistant.config.get("continuous_mode", True)
            and not self.assistant.config.get("muted", False)
        ):
            QTimer.singleShot(250, self._start_listening)

    # ------------------------------------------------------------------
    # Microphone & Wake Word
    # ------------------------------------------------------------------
    def _on_orb_clicked(self) -> None:
        if self.assistant.tts_engine.is_speaking:
            self._on_stop_speaking()
        else:
            self._on_mic_clicked()

    def _on_mic_clicked(self) -> None:
        if self._is_listening:
            self._stop_listening()
        else:
            self._start_listening()

    def _start_listening(self) -> None:
        if self._is_listening:
            return
        if self.assistant.config.get("muted", False):
            self.assistant.events.set_state(AssistantState.IDLE, "Unmute to use microphone")
            return

        self.assistant.stop_speaking()
        self.assistant.wake_word_listener.pause()

        self._is_listening = True
        self._listening_from_voice_flow = True
        self._listen_cancel = threading.Event()
        self.mic_btn.setText("Stop Mic")
        self.voice_page.listen_btn.setText("Stop Listening")
        self.assistant.events.set_state(AssistantState.LISTENING, "Listening for speech...")

        self._listen_worker = VoiceListenWorker(self.assistant, self._listen_cancel)
        self._listen_worker.recognized.connect(self._on_speech_recognized)
        self._listen_worker.start()

    def _stop_listening(self) -> None:
        self._listen_cancel.set()
        self._is_listening = False
        self._listening_from_voice_flow = False
        self.mic_btn.setText("Listen")
        self.voice_page.listen_btn.setText("Start Listening")
        self.assistant.events.set_state(AssistantState.IDLE, "Listening cancelled")
        if self.assistant.config.get("wake_word_enabled", False):
            self.assistant.wake_word_listener.resume()

    def _on_speech_recognized(self, rec: Any) -> None:
        self._is_listening = False
        self.mic_btn.setText("Listen")
        self.voice_page.listen_btn.setText("Start Listening")

        if rec.success and rec.text:
            self.voice_page.set_transcript(rec.text, "Processing...")
            self._submit_text(rec.text, speak=True)
        else:
            self._listening_from_voice_flow = False
            self.assistant.events.set_state(AssistantState.IDLE, rec.error or "No speech heard")
            self.voice_page.set_transcript(f"({rec.error})", "Ready.")
            if self.assistant.config.get("wake_word_enabled", False):
                self.assistant.wake_word_listener.resume()

    def _on_wake_word_triggered(self, trailing_command: str) -> None:
        if trailing_command:
            self._listening_from_voice_flow = True
            self._submit_text(trailing_command, speak=True)
        else:
            self._start_listening()

    def _on_wake_word_error(self, message: str) -> None:
        self.voice_page.set_transcript(f"Wake-word notice: {message}")

    def _on_wake_toggle_from_voice_page(self, enabled: bool) -> None:
        self.assistant.set_wake_word_enabled(enabled)
        self.dashboard_page.set_enable_button_visual(enabled)
        self.sidebar_enable_btn.blockSignals(True)
        self.sidebar_enable_btn.setChecked(enabled)
        self.sidebar_enable_btn.setText("JARVIS Enabled: ON" if enabled else "Enable JARVIS: OFF")
        self.sidebar_enable_btn.setObjectName("PrimaryButton" if enabled else "")
        self.sidebar_enable_btn.style().unpolish(self.sidebar_enable_btn)
        self.sidebar_enable_btn.style().polish(self.sidebar_enable_btn)
        self.sidebar_enable_btn.blockSignals(False)
        self.voice_page.wake_word_chk.blockSignals(True)
        self.voice_page.wake_word_chk.setChecked(enabled)
        self.voice_page.wake_word_chk.blockSignals(False)
        self.settings_page.wake_word_chk.setChecked(enabled)
        if self.tray_wake_action is not None:
            self.tray_wake_action.blockSignals(True)
            self.tray_wake_action.setChecked(enabled)
            self.tray_wake_action.blockSignals(False)
        self._update_mic_status_label()

    # ------------------------------------------------------------------
    # Playback & Confirmation Handlers
    # ------------------------------------------------------------------
    def _on_stop_speaking(self) -> None:
        self._listening_from_voice_flow = False
        self.assistant.stop_speaking()

    def _on_pause_speaking(self) -> None:
        paused = self.assistant.tts_engine.toggle_pause()
        self.pause_tts_btn.setText("Resume" if paused else "Pause")

    def _on_mute_toggled(self, muted: bool) -> None:
        self.assistant.config.set("muted", bool(muted))
        if muted:
            self.assistant.stop_speaking()
            if self._is_listening:
                self._stop_listening()
        self._update_mic_status_label()

    def _on_confirm_approved(self, pending: PendingConfirmation) -> None:
        result = self.assistant.execute_confirmed_action(pending)
        self.chat_page.append_message("assistant", result.reply)
        self.dashboard_page.set_last_exchange(pending.description, result.reply)
        self._speak_text(result.reply)

    def _on_confirm_cancelled(self, pending: PendingConfirmation) -> None:
        msg = f"Cancelled action: {pending.description}"
        self.assistant.memory.add_message("assistant", msg)
        self.chat_page.append_message("assistant", msg)

    def _on_reminder_due(self, reminder: dict[str, Any]) -> None:
        title = reminder.get("title", "Reminder")
        self.reminders_page.refresh_reminders()
        msg = f"Reminder alert: {title}"
        self.chat_page.append_message("assistant", msg)
        self._speak_text(msg)
        QMessageBox.information(self, "JARVIS Reminder", msg)

    def _on_settings_applied(self) -> None:
        self._apply_appearance_settings()
        self._update_mic_status_label()
        self._update_model_banner()
        wake_on = bool(self.assistant.config.get("wake_word_enabled", False))
        self.dashboard_page.set_enable_button_visual(wake_on)
        self.sidebar_enable_btn.blockSignals(True)
        self.sidebar_enable_btn.setChecked(wake_on)
        self.sidebar_enable_btn.setText("JARVIS Enabled: ON" if wake_on else "Enable JARVIS: OFF")
        self.sidebar_enable_btn.blockSignals(False)
        self.voice_page.wake_word_chk.setChecked(wake_on)
        if self.tray_wake_action is not None:
            self.tray_wake_action.blockSignals(True)
            self.tray_wake_action.setChecked(wake_on)
            self.tray_wake_action.blockSignals(False)
        self.voice_page.continuous_chk.setChecked(bool(self.assistant.config.get("continuous_mode", True)))

    def _on_history_cleared_from_settings(self) -> None:
        self._load_active_conversation()
        self._refresh_recent_conversations()
        self.history_page.refresh()

    # ------------------------------------------------------------------
    # Clean Shutdown / Background Tray Behavior
    # ------------------------------------------------------------------
    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if (
            not self._force_quit
            and self.assistant.config.get("run_in_background", True)
            and self.tray_icon is not None
            and self.tray_icon.isVisible()
        ):
            event.ignore()
            self.hide()
            if not self._tray_notified:
                self._tray_notified = True
                self.tray_icon.showMessage(
                    "J.A.R.V.I.S Running in Background",
                    "Say 'Hey Jarvis' anytime, or right-click the tray icon -> Exit JARVIS to close.",
                    QSystemTrayIcon.MessageIcon.Information,
                    3500,
                )
            return

        self._listen_cancel.set()
        self._query_cancel.set()
        self.assistant.shutdown()
        for worker in (self._query_worker, self._listen_worker, self._speak_worker):
            if worker and worker.isRunning():
                worker.wait(1200)
        if self.tray_icon is not None:
            self.tray_icon.hide()
        event.accept()
        QApplication.quit()
