"""Conversation History and Long-Term Memory management view for JARVIS AI."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.conversation_memory import ConversationMemory
from ui.widgets import GlassCard, SectionHeader


class HistoryWidget(QWidget):
    """Browse/search/delete conversation history and manage long-term memories."""

    conversation_selected = Signal(int)
    data_changed = Signal()

    def __init__(self, memory: ConversationMemory, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.memory = memory

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(10)

        root.addWidget(
            SectionHeader(
                "Memory & Conversation Archive",
                "Search past conversations or inspect, add, and delete explicit long-term memories.",
            )
        )

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_conversations_tab(), "Conversation History")
        self.tabs.addTab(self._build_memories_tab(), "Long-Term Memory")
        root.addWidget(self.tabs, stretch=1)

        self.refresh()

    # ------------------------------------------------------------------
    # Tab 1: Conversations
    # ------------------------------------------------------------------
    def _build_conversations_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        search_row = QHBoxLayout()
        self.conv_search_input = QLineEdit()
        self.conv_search_input.setPlaceholderText("Search conversation titles or message content...")
        self.conv_search_input.textChanged.connect(self.refresh_conversations)
        search_row.addWidget(self.conv_search_input, stretch=1)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh_conversations)
        search_row.addWidget(refresh_btn)

        clear_all_btn = QPushButton("Clear All History")
        clear_all_btn.setObjectName("DangerButton")
        clear_all_btn.clicked.connect(self._clear_all_conversations)
        search_row.addWidget(clear_all_btn)
        layout.addLayout(search_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_card = GlassCard()
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(8, 8, 8, 8)
        self.conv_list = QListWidget()
        self.conv_list.currentItemChanged.connect(self._on_conv_selected)
        left_layout.addWidget(self.conv_list)

        btn_row = QHBoxLayout()
        self.load_conv_btn = QPushButton("Open in Chat")
        self.load_conv_btn.setObjectName("PrimaryButton")
        self.load_conv_btn.clicked.connect(self._open_selected_conversation)
        self.del_conv_btn = QPushButton("Delete Selected")
        self.del_conv_btn.setObjectName("DangerButton")
        self.del_conv_btn.clicked.connect(self._delete_selected_conversation)
        btn_row.addWidget(self.load_conv_btn)
        btn_row.addWidget(self.del_conv_btn)
        left_layout.addLayout(btn_row)

        right_card = GlassCard()
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(10, 10, 10, 10)
        right_layout.addWidget(QLabel("Transcript Preview"))
        self.conv_preview = QTextEdit()
        self.conv_preview.setReadOnly(True)
        right_layout.addWidget(self.conv_preview)

        splitter.addWidget(left_card)
        splitter.addWidget(right_card)
        splitter.setSizes([340, 460])
        layout.addWidget(splitter, stretch=1)
        return tab

    # ------------------------------------------------------------------
    # Tab 2: Long-Term Memories
    # ------------------------------------------------------------------
    def _build_memories_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        # Add memory bar
        add_card = GlassCard()
        add_layout = QHBoxLayout(add_card)
        add_layout.setContentsMargins(10, 10, 10, 10)

        self.mem_category_combo = QComboBox()
        self.mem_category_combo.addItems(["general", "preference", "project", "personal", "reminder_note"])
        add_layout.addWidget(self.mem_category_combo)

        self.mem_content_input = QLineEdit()
        self.mem_content_input.setPlaceholderText("Add an explicit memory (e.g., 'I prefer concise Python examples')...")
        self.mem_content_input.returnPressed.connect(self._add_memory)
        add_layout.addWidget(self.mem_content_input, stretch=1)

        add_btn = QPushButton("Save Memory")
        add_btn.setObjectName("PrimaryButton")
        add_btn.clicked.connect(self._add_memory)
        add_layout.addWidget(add_btn)
        layout.addWidget(add_card)

        # Filter + actions
        filter_row = QHBoxLayout()
        self.mem_search_input = QLineEdit()
        self.mem_search_input.setPlaceholderText("Search saved memories...")
        self.mem_search_input.textChanged.connect(self.refresh_memories)
        filter_row.addWidget(self.mem_search_input, stretch=1)

        del_mem_btn = QPushButton("Delete Selected")
        del_mem_btn.setObjectName("DangerButton")
        del_mem_btn.clicked.connect(self._delete_selected_memory)
        filter_row.addWidget(del_mem_btn)

        clear_mem_btn = QPushButton("Clear All Memories")
        clear_mem_btn.setObjectName("DangerButton")
        clear_mem_btn.clicked.connect(self._clear_all_memories)
        filter_row.addWidget(clear_mem_btn)
        layout.addLayout(filter_row)

        self.mem_list = QListWidget()
        layout.addWidget(self.mem_list, stretch=1)
        return tab

    # ------------------------------------------------------------------
    # Refresh & Actions
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        self.refresh_conversations()
        self.refresh_memories()

    def refresh_conversations(self) -> None:
        query = self.conv_search_input.text().strip()
        convs = self.memory.list_conversations(search_query=query, limit=150)
        self.conv_list.clear()
        for conv in convs:
            updated = str(conv.get("updated_at", ""))[:16].replace("T", " ")
            count = conv.get("message_count", 0)
            label = f"{conv['title']}\n{updated}  •  {count} message(s)"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, int(conv["id"]))
            self.conv_list.addItem(item)
        if not convs:
            self.conv_preview.setPlainText("No conversations match your filter.")

    def _on_conv_selected(self, current: QListWidgetItem | None, _prev: QListWidgetItem | None) -> None:
        if current is None:
            return
        conv_id = current.data(Qt.ItemDataRole.UserRole)
        msgs = self.memory.db.get_messages(int(conv_id))
        if not msgs:
            self.conv_preview.setPlainText("(Empty conversation)")
            return
        lines = []
        for m in msgs:
            speaker = "YOU" if m["role"] == "user" else "JARVIS"
            ts = str(m["timestamp"])[:19].replace("T", " ")
            lines.append(f"[{ts}] {speaker}:\n{m['content']}\n")
        self.conv_preview.setPlainText("\n".join(lines))

    def _open_selected_conversation(self) -> None:
        item = self.conv_list.currentItem()
        if item is None:
            return
        conv_id = int(item.data(Qt.ItemDataRole.UserRole))
        self.conversation_selected.emit(conv_id)

    def _delete_selected_conversation(self) -> None:
        item = self.conv_list.currentItem()
        if item is None:
            return
        conv_id = int(item.data(Qt.ItemDataRole.UserRole))
        self.memory.delete_conversation(conv_id)
        self.refresh_conversations()
        self.data_changed.emit()

    def _clear_all_conversations(self) -> None:
        reply = QMessageBox.question(
            self,
            "Clear Conversation History",
            "Permanently delete ALL saved conversations?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.memory.clear_all_conversations()
            self.memory.ensure_conversation()
            self.refresh_conversations()
            self.data_changed.emit()

    def refresh_memories(self) -> None:
        query = self.mem_search_input.text().strip()
        rows = self.memory.search_memories(query, limit=100) if query else self.memory.get_memories(limit=100)
        self.mem_list.clear()
        for mem in rows:
            ts = str(mem.get("created_at", ""))[:10]
            item = QListWidgetItem(f"[{mem['category']}] {mem['content']}  ({ts})")
            item.setData(Qt.ItemDataRole.UserRole, int(mem["id"]))
            self.mem_list.addItem(item)

    def _add_memory(self) -> None:
        text = self.mem_content_input.text().strip()
        if not text:
            return
        cat = self.mem_category_combo.currentText()
        self.memory.save_memory(text, category=cat, source="manual")
        self.mem_content_input.clear()
        self.refresh_memories()

    def _delete_selected_memory(self) -> None:
        item = self.mem_list.currentItem()
        if item is None:
            return
        mem_id = int(item.data(Qt.ItemDataRole.UserRole))
        self.memory.delete_memory(mem_id)
        self.refresh_memories()

    def _clear_all_memories(self) -> None:
        reply = QMessageBox.question(
            self,
            "Clear Long-Term Memories",
            "Permanently delete ALL saved long-term memories?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.memory.clear_memories()
            self.refresh_memories()
