"""Complete persistent Settings page (AI, Voice, Appearance, Privacy)."""

from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.assistant import JarvisAssistant
from core.config import AVAILABLE_GROQ_MODELS, set_windows_autostart
from ui.widgets import GlassCard, SectionHeader


class ConnectionTestWorker(QThread):
    """Runs Groq API connection test off the GUI thread."""

    finished_test = Signal(bool, str, list)

    def __init__(self, assistant: JarvisAssistant, api_key: str, model: str) -> None:
        super().__init__()
        self.assistant = assistant
        self.api_key = api_key
        self.model = model

    def run(self) -> None:
        ok, msg = self.assistant.ai_brain.test_connection(
            api_key=self.api_key or None,
            model=self.model or None,
        )
        models = self.assistant.ai_brain.list_available_models(api_key=self.api_key or None) if ok else []
        self.finished_test.emit(ok, msg, models)


class SettingsWidget(QWidget):
    """Comprehensive persistent settings UI for JARVIS AI."""

    settings_applied = Signal()
    history_cleared = Signal()

    def __init__(self, assistant: JarvisAssistant, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.assistant = assistant
        self._test_worker: ConnectionTestWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(10)

        root.addWidget(
            SectionHeader(
                "System Configuration & Preferences",
                "All preferences persist locally in SQLite; API keys remain in .env and are never logged.",
            )
        )

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_ai_tab(), "AI Settings")
        self.tabs.addTab(self._build_voice_tab(), "Voice Settings")
        self.tabs.addTab(self._build_appearance_tab(), "Appearance")
        self.tabs.addTab(self._build_privacy_tab(), "Privacy & Security")
        root.addWidget(self.tabs, stretch=1)

        footer = QHBoxLayout()
        self.save_status_lbl = QLabel("")
        self.save_status_lbl.setObjectName("MutedLabel")
        footer.addWidget(self.save_status_lbl, stretch=1)

        reset_btn = QPushButton("Reset Defaults")
        reset_btn.clicked.connect(self._reset_defaults)
        footer.addWidget(reset_btn)

        save_btn = QPushButton("Save & Apply Settings")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self.save_settings)
        footer.addWidget(save_btn)
        root.addLayout(footer)

        self.load_from_config()

    # ------------------------------------------------------------------
    # Tab 1: AI Settings
    # ------------------------------------------------------------------
    def _build_ai_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        card = GlassCard()
        form = QFormLayout(card)
        form.setContentsMargins(14, 14, 14, 14)
        form.setSpacing(10)

        # API Key input with show/hide + test
        key_row = QHBoxLayout()
        self.api_key_input = QLineEdit()
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_input.setPlaceholderText("gsk_... (stored securely in .env)")
        key_row.addWidget(self.api_key_input, stretch=1)

        self.toggle_key_btn = QPushButton("Show")
        self.toggle_key_btn.setCheckable(True)
        self.toggle_key_btn.toggled.connect(
            lambda checked: self.api_key_input.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        key_row.addWidget(self.toggle_key_btn)

        self.test_conn_btn = QPushButton("Test Connection")
        self.test_conn_btn.setObjectName("PrimaryButton")
        self.test_conn_btn.clicked.connect(self._test_groq_connection)
        key_row.addWidget(self.test_conn_btn)
        form.addRow("Groq API Key:", key_row)

        self.conn_status_lbl = QLabel("Not tested yet.")
        self.conn_status_lbl.setObjectName("MutedLabel")
        self.conn_status_lbl.setWordWrap(True)
        form.addRow("Connection Status:", self.conn_status_lbl)

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.addItems(AVAILABLE_GROQ_MODELS)
        form.addRow("Groq Model:", self.model_combo)

        self.temp_spin = QDoubleSpinBox()
        self.temp_spin.setRange(0.0, 2.0)
        self.temp_spin.setSingleStep(0.1)
        form.addRow("Temperature:", self.temp_spin)

        self.max_tokens_spin = QSpinBox()
        self.max_tokens_spin.setRange(64, 8192)
        self.max_tokens_spin.setSingleStep(128)
        form.addRow("Max Response Tokens:", self.max_tokens_spin)

        self.context_limit_spin = QSpinBox()
        self.context_limit_spin.setRange(2, 50)
        form.addRow("Context Window Messages:", self.context_limit_spin)

        self.system_prompt_edit = QTextEdit()
        self.system_prompt_edit.setMaximumHeight(110)
        form.addRow("System Prompt:", self.system_prompt_edit)

        layout.addWidget(card)
        layout.addStretch()
        return tab

    # ------------------------------------------------------------------
    # Tab 2: Voice Settings
    # ------------------------------------------------------------------
    def _build_voice_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        card = GlassCard()
        form = QFormLayout(card)
        form.setContentsMargins(14, 14, 14, 14)
        form.setSpacing(10)

        self.stt_backend_combo = QComboBox()
        self.stt_backend_combo.addItem("Google Speech Recognition (Online)", "google")
        self.stt_backend_combo.addItem("Vosk Speech Recognition (Offline)", "vosk")
        form.addRow("Recognition Backend:", self.stt_backend_combo)

        mic_row = QHBoxLayout()
        self.mic_combo = QComboBox()
        mic_row.addWidget(self.mic_combo, stretch=1)
        refresh_dev_btn = QPushButton("Refresh")
        refresh_dev_btn.clicked.connect(self._populate_audio_devices)
        mic_row.addWidget(refresh_dev_btn)
        form.addRow("Microphone Device:", mic_row)

        self.tts_engine_combo = QComboBox()
        self.tts_engine_combo.addItem("Piper TTS (Preferred Offline)", "piper")
        self.tts_engine_combo.addItem("pyttsx3 (Windows SAPI5 Fallback)", "pyttsx3")
        form.addRow("Voice Engine:", self.tts_engine_combo)

        self.tts_status_lbl = QLabel("")
        self.tts_status_lbl.setObjectName("MutedLabel")
        self.tts_status_lbl.setWordWrap(True)
        form.addRow("Engine Status:", self.tts_status_lbl)

        self.gender_combo = QComboBox()
        self.gender_combo.addItem("Male (Preferred)", "male")
        self.gender_combo.addItem("Female (Preferred)", "female")
        form.addRow("Voice Preference:", self.gender_combo)

        self.voice_combo = QComboBox()
        form.addRow("Installed Voice:", self.voice_combo)

        # Speed slider (50 .. 200 -> 0.5x .. 2.0x)
        speed_row = QHBoxLayout()
        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setRange(50, 200)
        self.speed_lbl = QLabel("1.00x")
        self.speed_slider.valueChanged.connect(lambda v: self.speed_lbl.setText(f"{v / 100.0:.2f}x"))
        speed_row.addWidget(self.speed_slider, stretch=1)
        speed_row.addWidget(self.speed_lbl)
        form.addRow("Speech Speed:", speed_row)

        # Volume slider (0 .. 100)
        vol_row = QHBoxLayout()
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_lbl = QLabel("90%")
        self.volume_slider.valueChanged.connect(lambda v: self.volume_lbl.setText(f"{v}%"))
        vol_row.addWidget(self.volume_slider, stretch=1)
        vol_row.addWidget(self.volume_lbl)
        form.addRow("Voice Volume:", vol_row)

        self.voice_output_chk = QCheckBox("Automatically speak AI responses aloud")
        form.addRow("", self.voice_output_chk)

        self.wake_word_chk = QCheckBox('Enable Wake-Word Detection ("Hey Jarvis")')
        form.addRow("", self.wake_word_chk)

        self.continuous_chk = QCheckBox("Continuous Conversation Mode (listen again after speaking)")
        form.addRow("", self.continuous_chk)

        self.background_chk = QCheckBox("Keep running in background (System Tray) when window is closed")
        form.addRow("", self.background_chk)

        self.autostart_chk = QCheckBox("Start JARVIS automatically in background on Windows login")
        form.addRow("", self.autostart_chk)

        test_voice_btn = QPushButton("Test Voice Output")
        test_voice_btn.setObjectName("PrimaryButton")
        test_voice_btn.clicked.connect(self._test_voice_output)
        form.addRow("", test_voice_btn)

        layout.addWidget(card)
        layout.addStretch()
        return tab

    # ------------------------------------------------------------------
    # Tab 3: Appearance
    # ------------------------------------------------------------------
    def _build_appearance_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        card = GlassCard()
        form = QFormLayout(card)
        form.setContentsMargins(14, 14, 14, 14)
        form.setSpacing(10)

        self.theme_combo = QComboBox()
        self.theme_combo.addItem("JARVIS Deep Navy (Dark)", "jarvis_dark")
        form.addRow("Theme:", self.theme_combo)

        self.accent_combo = QComboBox()
        self.accent_combo.addItem("Electric Cyan (#00E5FF)", "#00E5FF")
        self.accent_combo.addItem("Arc Blue (#38BDF8)", "#38BDF8")
        self.accent_combo.addItem("Neon Mint (#00FFC8)", "#00FFC8")
        self.accent_combo.addItem("Stark Amber (#FFB74D)", "#FFB74D")
        form.addRow("Accent Color:", self.accent_combo)

        self.anim_chk = QCheckBox("Enable 60fps HUD & Audio Visualizer Animations")
        form.addRow("", self.anim_chk)

        int_row = QHBoxLayout()
        self.intensity_slider = QSlider(Qt.Orientation.Horizontal)
        self.intensity_slider.setRange(30, 200)
        self.intensity_lbl = QLabel("1.00x")
        self.intensity_slider.valueChanged.connect(lambda v: self.intensity_lbl.setText(f"{v / 100.0:.2f}x"))
        int_row.addWidget(self.intensity_slider, stretch=1)
        int_row.addWidget(self.intensity_lbl)
        form.addRow("Visualizer Intensity:", int_row)

        self.font_size_spin = QSpinBox()
        self.font_size_spin.setRange(10, 18)
        form.addRow("Font Size (px):", self.font_size_spin)

        layout.addWidget(card)
        layout.addStretch()
        return tab

    # ------------------------------------------------------------------
    # Tab 4: Privacy & Security
    # ------------------------------------------------------------------
    def _build_privacy_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        card = GlassCard()
        form = QFormLayout(card)
        form.setContentsMargins(14, 14, 14, 14)
        form.setSpacing(10)

        self.privacy_mic_lbl = QLabel("")
        form.addRow("Microphone Status:", self.privacy_mic_lbl)

        self.privacy_key_lbl = QLabel("")
        form.addRow("API Key Privacy:", self.privacy_key_lbl)

        self.privacy_db_lbl = QLabel(str(self.assistant.db.db_path))
        self.privacy_db_lbl.setWordWrap(True)
        form.addRow("Local Database:", self.privacy_db_lbl)

        self.confirm_actions_chk = QCheckBox("Require explicit confirmation before consequential actions (screenshots, deleting files, executables)")
        form.addRow("", self.confirm_actions_chk)

        self.auto_save_chk = QCheckBox("Save conversation history locally in SQLite")
        form.addRow("", self.auto_save_chk)

        btn_row = QHBoxLayout()
        clear_conv_btn = QPushButton("Clear All Conversations")
        clear_conv_btn.setObjectName("DangerButton")
        clear_conv_btn.clicked.connect(self._clear_conversations)
        btn_row.addWidget(clear_conv_btn)

        clear_mem_btn = QPushButton("Clear All Memories")
        clear_mem_btn.setObjectName("DangerButton")
        clear_mem_btn.clicked.connect(self._clear_memories)
        btn_row.addWidget(clear_mem_btn)
        form.addRow("Data Management:", btn_row)

        layout.addWidget(card)
        layout.addStretch()
        return tab

    # ------------------------------------------------------------------
    # Populate & Save
    # ------------------------------------------------------------------
    def _populate_audio_devices(self) -> None:
        current_mic = self.assistant.config.get("mic_device_index", None)
        self.mic_combo.clear()
        self.mic_combo.addItem("System Default Microphone", None)
        for dev in self.assistant.audio_manager.list_microphones():
            self.mic_combo.addItem(f"[{dev['index']}] {dev['name']}", dev["index"])
        idx = self.mic_combo.findData(current_mic)
        self.mic_combo.setCurrentIndex(max(0, idx))

        # Populate TTS voices
        current_voice = self.assistant.config.get("tts_voice", "")
        self.voice_combo.clear()
        self.voice_combo.addItem("Auto-select by Engine & Gender", "")
        for voice in self.assistant.tts_engine.get_available_voices():
            self.voice_combo.addItem(f"[{voice.engine}] {voice.name} ({voice.gender})", voice.id)
        v_idx = self.voice_combo.findData(current_voice)
        self.voice_combo.setCurrentIndex(max(0, v_idx))

        status = self.assistant.tts_engine.get_engine_status()
        vosk_dir = self.assistant.speech_engine.find_vosk_model_dir()
        vosk_text = f"Vosk model found ({vosk_dir.name})" if vosk_dir else "No Vosk model in models/ (Google STT active)"
        self.tts_status_lbl.setText(
            f"Active TTS: {status['active_engine']} | Piper models: {status['piper_models_count']} | "
            f"SAPI5 voices: {status['pyttsx3_voices_count']} | {vosk_text}"
        )

    def load_from_config(self) -> None:
        cfg = self.assistant.config
        self.api_key_input.setText(cfg.get_groq_api_key())
        self.model_combo.setCurrentText(str(cfg.get("groq_model", "openai/gpt-oss-20b")))
        self.temp_spin.setValue(float(cfg.get("temperature", 0.7)))
        self.max_tokens_spin.setValue(int(cfg.get("max_tokens", 1024)))
        self.context_limit_spin.setValue(int(cfg.get("context_message_limit", 16)))
        self.system_prompt_edit.setPlainText(str(cfg.get("system_prompt", "")))

        self._populate_audio_devices()
        self.stt_backend_combo.setCurrentIndex(
            max(0, self.stt_backend_combo.findData(cfg.get("stt_backend", "google")))
        )
        self.tts_engine_combo.setCurrentIndex(
            max(0, self.tts_engine_combo.findData(cfg.get("tts_engine", "piper")))
        )
        self.gender_combo.setCurrentIndex(
            max(0, self.gender_combo.findData(cfg.get("tts_gender_preference", "male")))
        )
        self.speed_slider.setValue(int(round(float(cfg.get("speech_speed", 1.0)) * 100)))
        self.volume_slider.setValue(int(round(float(cfg.get("voice_volume", 0.9)) * 100)))
        self.voice_output_chk.setChecked(bool(cfg.get("voice_output_enabled", True)))
        self.wake_word_chk.setChecked(bool(cfg.get("wake_word_enabled", False)))
        self.continuous_chk.setChecked(bool(cfg.get("continuous_mode", True)))
        self.background_chk.setChecked(bool(cfg.get("run_in_background", True)))
        self.autostart_chk.setChecked(bool(cfg.get("autostart_on_login", False)))

        self.accent_combo.setCurrentIndex(
            max(0, self.accent_combo.findData(cfg.get("accent_color", "#00E5FF")))
        )
        self.anim_chk.setChecked(bool(cfg.get("animations_enabled", True)))
        self.intensity_slider.setValue(int(round(float(cfg.get("visualizer_intensity", 1.0)) * 100)))
        self.font_size_spin.setValue(int(cfg.get("font_size", 13)))

        self.confirm_actions_chk.setChecked(bool(cfg.get("confirm_consequential_actions", True)))
        self.auto_save_chk.setChecked(bool(cfg.get("auto_save_history", True)))
        self.refresh_privacy_summary()

    def refresh_privacy_summary(self) -> None:
        cfg = self.assistant.config
        wake_on = bool(cfg.get("wake_word_enabled", False))
        muted = bool(cfg.get("muted", False))
        mic_text = "Muted" if muted else ("Background Wake-Word Active ('Hey Jarvis')" if wake_on else "On-Demand Only (No background access)")
        self.privacy_mic_lbl.setText(mic_text)
        self.privacy_key_lbl.setText(f"Configured: {cfg.get_masked_api_key()} (stored in .env only)")

    def save_settings(self) -> None:
        cfg = self.assistant.config
        api_key = self.api_key_input.text().strip()
        cfg.set_groq_api_key(api_key, persist_env=True)
        self.assistant.ai_brain.invalidate_client()

        updates = {
            "groq_model": self.model_combo.currentText().strip() or "openai/gpt-oss-20b",
            "temperature": round(self.temp_spin.value(), 2),
            "max_tokens": int(self.max_tokens_spin.value()),
            "context_message_limit": int(self.context_limit_spin.value()),
            "system_prompt": self.system_prompt_edit.toPlainText().strip(),
            "stt_backend": self.stt_backend_combo.currentData(),
            "mic_device_index": self.mic_combo.currentData(),
            "tts_engine": self.tts_engine_combo.currentData(),
            "tts_gender_preference": self.gender_combo.currentData(),
            "tts_voice": self.voice_combo.currentData() or "",
            "speech_speed": round(self.speed_slider.value() / 100.0, 2),
            "voice_volume": round(self.volume_slider.value() / 100.0, 2),
            "voice_output_enabled": self.voice_output_chk.isChecked(),
            "wake_word_enabled": self.wake_word_chk.isChecked(),
            "continuous_mode": self.continuous_chk.isChecked(),
            "run_in_background": self.background_chk.isChecked(),
            "autostart_on_login": self.autostart_chk.isChecked(),
            "theme": self.theme_combo.currentData(),
            "accent_color": self.accent_combo.currentData(),
            "animations_enabled": self.anim_chk.isChecked(),
            "visualizer_intensity": round(self.intensity_slider.value() / 100.0, 2),
            "font_size": int(self.font_size_spin.value()),
            "confirm_consequential_actions": self.confirm_actions_chk.isChecked(),
            "auto_save_history": self.auto_save_chk.isChecked(),
        }
        cfg.update_many(updates)
        self.assistant.set_wake_word_enabled(bool(updates["wake_word_enabled"]))
        set_windows_autostart(bool(updates["autostart_on_login"]), background=True)
        self.refresh_privacy_summary()
        self.save_status_lbl.setText("Settings saved and applied.")
        self.settings_applied.emit()

    def _reset_defaults(self) -> None:
        self.assistant.config.reset_defaults()
        self.load_from_config()
        self.save_status_lbl.setText("Restored default settings.")
        self.settings_applied.emit()

    def _test_groq_connection(self) -> None:
        self.test_conn_btn.setEnabled(False)
        self.conn_status_lbl.setText("Testing Groq API connection...")
        self._test_worker = ConnectionTestWorker(
            self.assistant,
            self.api_key_input.text().strip(),
            self.model_combo.currentText().strip(),
        )
        self._test_worker.finished_test.connect(self._on_test_finished)
        self._test_worker.start()

    def _on_test_finished(self, ok: bool, message: str, models: list[str]) -> None:
        self.test_conn_btn.setEnabled(True)
        color = "#00FFC8" if ok else "#FF5370"
        self.conn_status_lbl.setStyleSheet(f"color: {color};")
        self.conn_status_lbl.setText(message)
        if models:
            current = self.model_combo.currentText()
            self.model_combo.clear()
            self.model_combo.addItems(models)
            self.model_combo.setCurrentText(current)

    def _test_voice_output(self) -> None:
        # Apply temporary voice slider settings immediately before testing
        self.assistant.config.update_many(
            {
                "tts_engine": self.tts_engine_combo.currentData(),
                "tts_gender_preference": self.gender_combo.currentData(),
                "tts_voice": self.voice_combo.currentData() or "",
                "speech_speed": round(self.speed_slider.value() / 100.0, 2),
                "voice_volume": round(self.volume_slider.value() / 100.0, 2),
                "voice_output_enabled": True,
                "muted": False,
            }
        )
        self.assistant.tts_engine.speak_async(
            "All JARVIS voice systems are calibrated and operational."
        )

    def _clear_conversations(self) -> None:
        if (
            QMessageBox.question(
                self,
                "Clear Conversations",
                "Delete all saved conversations from local SQLite?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.assistant.memory.clear_all_conversations()
            self.assistant.memory.ensure_conversation()
            self.history_cleared.emit()

    def _clear_memories(self) -> None:
        if (
            QMessageBox.question(
                self,
                "Clear Memories",
                "Delete all saved long-term memories from local SQLite?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.assistant.memory.clear_memories()
            self.history_cleared.emit()
