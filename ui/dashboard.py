"""Dashboard and Voice Assistant HUD views for JARVIS AI."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.event_manager import AssistantState
from ui.voice_visualizer import JarvisVisualizerWidget
from ui.widgets import GlassCard


class DashboardWidget(QWidget):
    """Main JARVIS command center dashboard with centered HUD visualizer."""

    quick_command = Signal(str)
    orb_clicked = Signal()
    jarvis_enabled_toggled = Signal(bool)
    minimize_to_tray_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(12)

        # Greeting + Enable JARVIS background switch + status pill row
        top_card = GlassCard()
        top_layout = QHBoxLayout(top_card)
        top_layout.setContentsMargins(16, 12, 16, 12)
        top_layout.setSpacing(10)

        text_col = QVBoxLayout()
        self.greeting_label = QLabel("Good day. JARVIS systems are online.")
        self.greeting_label.setStyleSheet("font-size: 16px; font-weight: 700; color: #F0FAFF; background: transparent;")
        self.model_info_label = QLabel("Model: openai/gpt-oss-20b  |  Voice: Standby")
        self.model_info_label.setObjectName("MutedLabel")
        text_col.addWidget(self.greeting_label)
        text_col.addWidget(self.model_info_label)
        top_layout.addLayout(text_col, stretch=1)

        self.enable_jarvis_btn = QPushButton("Enable JARVIS: OFF")
        self.enable_jarvis_btn.setCheckable(True)
        self.enable_jarvis_btn.toggled.connect(self._on_enable_toggled)
        top_layout.addWidget(self.enable_jarvis_btn)

        self.bg_btn = QPushButton("Hide to Background")
        self.bg_btn.clicked.connect(self.minimize_to_tray_requested.emit)
        top_layout.addWidget(self.bg_btn)

        self.state_pill = QLabel("SYSTEM ONLINE")
        self.state_pill.setObjectName("StatePill")
        top_layout.addWidget(self.state_pill)
        root.addWidget(top_card)

        # Center animated JARVIS visualizer
        vis_card = GlassCard(highlighted=True)
        vis_layout = QVBoxLayout(vis_card)
        vis_layout.setContentsMargins(12, 10, 12, 10)
        self.visualizer = JarvisVisualizerWidget()
        self.visualizer.setMinimumSize(300, 300)
        self.visualizer.clicked.connect(self.orb_clicked.emit)
        vis_layout.addWidget(self.visualizer, stretch=1)

        hint_lbl = QLabel("Click the JARVIS core orb to start/stop voice listening, or type below.")
        hint_lbl.setObjectName("MutedLabel")
        hint_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        vis_layout.addWidget(hint_lbl)
        root.addWidget(vis_card, stretch=1)

        # Latest exchange preview
        exchange_card = GlassCard()
        ex_layout = QVBoxLayout(exchange_card)
        ex_layout.setContentsMargins(14, 10, 14, 10)
        ex_layout.setSpacing(4)

        self.last_user_label = QLabel("You: Ready for your command.")
        self.last_user_label.setWordWrap(True)
        self.last_user_label.setStyleSheet("color: #88D8FF; font-weight: 600; background: transparent;")

        self.last_reply_label = QLabel("JARVIS: Awaiting instructions.")
        self.last_reply_label.setWordWrap(True)
        self.last_reply_label.setStyleSheet("color: #EAF6FF; background: transparent;")

        ex_layout.addWidget(self.last_user_label)
        ex_layout.addWidget(self.last_reply_label)
        root.addWidget(exchange_card)

        # Quick action chips
        chips_layout = QHBoxLayout()
        chips_layout.setSpacing(8)
        quick_prompts = [
            ("Time", "What time is it?"),
            ("System Info", "Show system info"),
            ("Open Google", "Open Google"),
            ("Wiki AI", "Search Wikipedia for Artificial Intelligence"),
            ("Screenshot", "Take a screenshot"),
        ]
        for label, prompt in quick_prompts:
            btn = QPushButton(label)
            btn.clicked.connect(lambda checked=False, p=prompt: self.quick_command.emit(p))
            chips_layout.addWidget(btn)
        root.addLayout(chips_layout)

    def _on_enable_toggled(self, checked: bool) -> None:
        self.set_enable_button_visual(checked)
        self.jarvis_enabled_toggled.emit(checked)

    def set_enable_button_visual(self, enabled: bool) -> None:
        self.enable_jarvis_btn.blockSignals(True)
        self.enable_jarvis_btn.setChecked(enabled)
        self.enable_jarvis_btn.setText("JARVIS Enabled: ON" if enabled else "Enable JARVIS: OFF")
        self.enable_jarvis_btn.setObjectName("PrimaryButton" if enabled else "")
        self.enable_jarvis_btn.style().unpolish(self.enable_jarvis_btn)
        self.enable_jarvis_btn.style().polish(self.enable_jarvis_btn)
        self.enable_jarvis_btn.blockSignals(False)

    def update_state(self, state: AssistantState, detail: str = "") -> None:
        self.state_pill.setText(state.value)
        self.visualizer.set_state(state, detail)

    def set_last_exchange(self, user_text: str, reply_text: str) -> None:
        if user_text:
            self.last_user_label.setText(f"You: {user_text}")
        if reply_text:
            preview = reply_text if len(reply_text) <= 280 else reply_text[:277] + "..."
            self.last_reply_label.setText(f"JARVIS: {preview}")


class VoiceAssistantWidget(QWidget):
    """Dedicated Voice Assistant HUD view with wake-word and continuous controls."""

    listen_requested = Signal()
    stop_speaking_requested = Signal()
    wake_word_toggled = Signal(bool)
    continuous_toggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(12)

        # Top Voice Controls Card
        ctrl_card = GlassCard()
        ctrl_layout = QHBoxLayout(ctrl_card)
        ctrl_layout.setContentsMargins(16, 12, 16, 12)

        title = QLabel("VOICE COMMAND INTERFACE")
        title.setObjectName("SectionTitle")
        ctrl_layout.addWidget(title)
        ctrl_layout.addStretch()

        self.wake_word_chk = QCheckBox('Wake Phrase ("Hey Jarvis")')
        self.wake_word_chk.toggled.connect(self.wake_word_toggled.emit)
        ctrl_layout.addWidget(self.wake_word_chk)

        self.continuous_chk = QCheckBox("Continuous Conversation")
        self.continuous_chk.toggled.connect(self.continuous_toggled.emit)
        ctrl_layout.addWidget(self.continuous_chk)
        root.addWidget(ctrl_card)

        # Large Visualizer
        vis_card = GlassCard(highlighted=True)
        vis_layout = QVBoxLayout(vis_card)
        vis_layout.setContentsMargins(14, 14, 14, 14)
        self.visualizer = JarvisVisualizerWidget()
        self.visualizer.setMinimumSize(330, 330)
        self.visualizer.clicked.connect(self.listen_requested.emit)
        vis_layout.addWidget(self.visualizer, stretch=1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.listen_btn = QPushButton("Start Listening")
        self.listen_btn.setObjectName("PrimaryButton")
        self.listen_btn.clicked.connect(self.listen_requested.emit)
        self.stop_btn = QPushButton("Stop Speaking")
        self.stop_btn.setObjectName("DangerButton")
        self.stop_btn.clicked.connect(self.stop_speaking_requested.emit)
        btn_row.addWidget(self.listen_btn)
        btn_row.addWidget(self.stop_btn)
        btn_row.addStretch()
        vis_layout.addLayout(btn_row)
        root.addWidget(vis_card, stretch=1)

        # Live Voice Transcript Box
        transcript_card = GlassCard()
        t_layout = QVBoxLayout(transcript_card)
        t_layout.setContentsMargins(16, 12, 16, 12)
        t_layout.setSpacing(6)

        self.heard_label = QLabel("Recognized Speech: (Press Start Listening or say 'Hey Jarvis')")
        self.heard_label.setWordWrap(True)
        self.heard_label.setStyleSheet("color: #7CE8FF; font-weight: 600; background: transparent;")

        self.spoken_label = QLabel("JARVIS Response: Standing by.")
        self.spoken_label.setWordWrap(True)
        self.spoken_label.setStyleSheet("color: #EAF6FF; background: transparent;")

        t_layout.addWidget(self.heard_label)
        t_layout.addWidget(self.spoken_label)
        root.addWidget(transcript_card)

    def _on_enable_toggled(self, checked: bool) -> None:
        self.set_enable_button_visual(checked)
        self.jarvis_enabled_toggled.emit(checked)

    def set_enable_button_visual(self, enabled: bool) -> None:
        self.enable_jarvis_btn.blockSignals(True)
        self.enable_jarvis_btn.setChecked(enabled)
        self.enable_jarvis_btn.setText("JARVIS Enabled: ON" if enabled else "Enable JARVIS: OFF")
        self.enable_jarvis_btn.setObjectName("PrimaryButton" if enabled else "")
        self.enable_jarvis_btn.style().unpolish(self.enable_jarvis_btn)
        self.enable_jarvis_btn.style().polish(self.enable_jarvis_btn)
        self.enable_jarvis_btn.blockSignals(False)

    def update_state(self, state: AssistantState, detail: str = "") -> None:
        self.visualizer.set_state(state, detail)

    def set_transcript(self, recognized: str, response: str = "") -> None:
        if recognized:
            self.heard_label.setText(f"Recognized Speech: {recognized}")
        if response:
            self.spoken_label.setText(f"JARVIS Response: {response}")
