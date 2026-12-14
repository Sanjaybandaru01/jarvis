"""Interactive AI Chat display with clickable links and inline action confirmation."""

from __future__ import annotations

import html
import re
from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.command_handler import PendingConfirmation

URL_REGEX = re.compile(r"(https?://[^\s<>\"']+)")


def _format_rich_text(raw_text: str) -> str:
    """Escape HTML and convert URLs and newlines into clickable rich text."""
    escaped = html.escape(raw_text)
    linked = URL_REGEX.sub(
        r'<a href="\1" style="color: #38BDF8; text-decoration: underline;">\1</a>',
        escaped,
    )
    return linked.replace("\n", "<br>")


class MessageBubble(QFrame):
    """Single styled message card in the chat stream."""

    def __init__(
        self,
        role: str,
        content: str,
        timestamp: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        is_user = role == "user"
        self.setFrameShape(QFrame.Shape.StyledPanel)
        if is_user:
            self.setStyleSheet(
                """
                QFrame {
                    background-color: rgba(0, 120, 190, 62);
                    border: 1px solid rgba(0, 229, 255, 130);
                    border-radius: 12px;
                }
                """
            )
        else:
            self.setStyleSheet(
                """
                QFrame {
                    background-color: rgba(11, 22, 44, 225);
                    border: 1px solid rgba(56, 189, 248, 85);
                    border-radius: 12px;
                }
                """
            )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        header = QHBoxLayout()
        sender_lbl = QLabel("YOU" if is_user else "J.A.R.V.I.S")
        sender_lbl.setStyleSheet(
            f"color: {'#7CE8FF' if is_user else '#00E5FF'}; font-weight: 700; font-size: 11px; letter-spacing: 1.5px; border: none; background: transparent;"
        )
        header.addWidget(sender_lbl)
        header.addStretch()

        display_ts = timestamp[:19].replace("T", " ") if timestamp else datetime.now().strftime("%H:%M:%S")
        ts_lbl = QLabel(display_ts)
        ts_lbl.setStyleSheet("color: #6B8CAE; font-size: 10px; border: none; background: transparent;")
        header.addWidget(ts_lbl)
        layout.addLayout(header)

        body_lbl = QLabel(_format_rich_text(content))
        body_lbl.setWordWrap(True)
        body_lbl.setTextFormat(Qt.TextFormat.RichText)
        body_lbl.setOpenExternalLinks(True)
        body_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        body_lbl.setStyleSheet("color: #EAF6FF; border: none; background: transparent;")
        layout.addWidget(body_lbl)


class ConfirmationBanner(QFrame):
    """Inline approval banner for consequential automation actions."""

    approved = Signal(object)
    cancelled = Signal(object)

    def __init__(self, pending: PendingConfirmation, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.pending = pending
        self.setStyleSheet(
            """
            QFrame {
                background-color: rgba(58, 36, 12, 210);
                border: 1px solid rgba(255, 183, 77, 190);
                border-radius: 12px;
            }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        title = QLabel("ACTION CONFIRMATION REQUIRED")
        title.setStyleSheet("color: #FFB74D; font-weight: 700; font-size: 11px; letter-spacing: 1.5px; border: none; background: transparent;")
        layout.addWidget(title)

        desc = QLabel(pending.description)
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #FFF3E0; border: none; background: transparent;")
        layout.addWidget(desc)

        self._wa_phone_input: QLineEdit | None = None
        self._wa_msg_input: QLineEdit | None = None
        self._wa_save_chk: QCheckBox | None = None
        if pending.action_type == "send_whatsapp":
            msg_row = QHBoxLayout()
            msg_lbl = QLabel("Message:")
            msg_lbl.setStyleSheet("color: #FFE0B2; border: none; background: transparent;")
            self._wa_msg_input = QLineEdit(str(pending.payload.get("message", "")))
            self._wa_msg_input.setPlaceholderText("Enter WhatsApp message...")
            msg_row.addWidget(msg_lbl)
            msg_row.addWidget(self._wa_msg_input, stretch=1)
            layout.addLayout(msg_row)

            phone_row = QHBoxLayout()
            phone_lbl = QLabel("Phone (with country code):")
            phone_lbl.setStyleSheet("color: #FFE0B2; border: none; background: transparent;")
            self._wa_phone_input = QLineEdit(str(pending.payload.get("phone", "")))
            self._wa_phone_input.setPlaceholderText("e.g. +919876543210 (leave blank to pick contact in WhatsApp)")
            phone_row.addWidget(phone_lbl)
            phone_row.addWidget(self._wa_phone_input, stretch=1)
            layout.addLayout(phone_row)

            self._wa_save_chk = QCheckBox(f"Save phone number for '{pending.payload.get('recipient') or 'contact'}'")
            self._wa_save_chk.setChecked(True)
            layout.addWidget(self._wa_save_chk)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.cancel_btn = QPushButton("Cancel Action")
        self.cancel_btn.setObjectName("DangerButton")
        self.confirm_btn = QPushButton("Confirm & Execute")
        self.confirm_btn.setObjectName("PrimaryButton")
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.confirm_btn)
        layout.addLayout(btn_row)

        self.confirm_btn.clicked.connect(self._on_confirm)
        self.cancel_btn.clicked.connect(self._on_cancel)

    def _on_confirm(self) -> None:
        if self._wa_msg_input is not None:
            msg_val = self._wa_msg_input.text().strip()
            self.pending.payload["message"] = msg_val
            self._wa_msg_input.setEnabled(False)
        if self._wa_phone_input is not None:
            phone = self._wa_phone_input.text().strip()
            self.pending.payload["phone"] = phone
            self.pending.payload["auto_send"] = bool(phone and self.pending.payload.get("message"))
            self.pending.payload["save_contact"] = bool(
                self._wa_save_chk and self._wa_save_chk.isChecked() and phone
            )
            self._wa_phone_input.setEnabled(False)
        self.confirm_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.approved.emit(self.pending)

    def _on_cancel(self) -> None:
        self.confirm_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.cancelled.emit(self.pending)


class ChatWidget(QWidget):
    """Scrollable futuristic conversation panel."""

    confirmation_approved = Signal(object)
    confirmation_cancelled = Signal(object)
    new_chat_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(10)

        # Header bar
        top_bar = QHBoxLayout()
        title = QLabel("AI CONVERSATION STREAM")
        title.setObjectName("SectionTitle")
        top_bar.addWidget(title)
        top_bar.addStretch()

        self.new_chat_btn = QPushButton("+ New Conversation")
        self.new_chat_btn.clicked.connect(self.new_chat_requested.emit)
        top_bar.addWidget(self.new_chat_btn)
        root.addLayout(top_bar)

        # Scrollable messages area
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)

        self.container = QWidget()
        self.messages_layout = QVBoxLayout(self.container)
        self.messages_layout.setContentsMargins(6, 6, 6, 6)
        self.messages_layout.setSpacing(10)
        self.messages_layout.addStretch()

        self.scroll_area.setWidget(self.container)
        root.addWidget(self.scroll_area, stretch=1)

    def clear_messages(self) -> None:
        """Remove all rendered message cards from the chat stream."""
        while self.messages_layout.count() > 1:
            item = self.messages_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def load_messages(self, messages: list[dict[str, Any]]) -> None:
        """Replace chat contents with historical messages."""
        self.clear_messages()
        for msg in messages:
            role = msg.get("role", "assistant")
            if role in ("user", "assistant"):
                self.append_message(role, msg.get("content", ""), msg.get("timestamp", ""))
        self.scroll_to_bottom()

    def append_message(self, role: str, content: str, timestamp: str = "") -> None:
        """Append a single message card and scroll into view."""
        bubble = MessageBubble(role=role, content=content, timestamp=timestamp)
        idx = max(0, self.messages_layout.count() - 1)
        self.messages_layout.insertWidget(idx, bubble)
        self.scroll_to_bottom()

    def append_confirmation(self, pending: PendingConfirmation) -> None:
        """Insert an interactive confirmation banner into the chat stream."""
        banner = ConfirmationBanner(pending)
        banner.approved.connect(self.confirmation_approved.emit)
        banner.cancelled.connect(self.confirmation_cancelled.emit)
        idx = max(0, self.messages_layout.count() - 1)
        self.messages_layout.insertWidget(idx, banner)
        self.scroll_to_bottom()

    def scroll_to_bottom(self) -> None:
        QTimer.singleShot(
            30,
            lambda: self.scroll_area.verticalScrollBar().setValue(
                self.scroll_area.verticalScrollBar().maximum()
            ),
        )
