"""Conversation and long-term memory manager for JARVIS AI."""

from __future__ import annotations

import logging
from typing import Any

from core.config import ConfigManager
from database.db_manager import DatabaseManager

logger = logging.getLogger(__name__)


class ConversationMemory:
    """Manages bounded conversation context and explicit long-term memories."""

    def __init__(self, db: DatabaseManager, config: ConfigManager) -> None:
        self.db = db
        self.config = config
        self.current_conversation_id: int | None = None
        self._ephemeral_messages: list[dict[str, str]] = []

    def ensure_conversation(self) -> int:
        """Return the active conversation ID, resuming the latest or creating one."""
        if self.current_conversation_id is not None:
            if self.db.get_conversation(self.current_conversation_id) is not None:
                return self.current_conversation_id

        existing = self.db.list_conversations(limit=1)
        if existing:
            self.current_conversation_id = int(existing[0]["id"])
            return self.current_conversation_id

        self.current_conversation_id = self.db.create_conversation("New Conversation")
        return self.current_conversation_id

    def start_new_conversation(self, title: str = "New Conversation") -> int:
        """Create and switch to a new conversation."""
        self._ephemeral_messages.clear()
        self.current_conversation_id = self.db.create_conversation(title)
        return self.current_conversation_id

    def load_conversation(self, conversation_id: int) -> list[dict[str, Any]]:
        """Switch to an existing conversation and return its messages."""
        conv = self.db.get_conversation(conversation_id)
        if conv is None:
            raise ValueError(f"Conversation {conversation_id} does not exist.")
        self.current_conversation_id = conversation_id
        self._ephemeral_messages.clear()
        return self.db.get_messages(conversation_id)

    def add_message(self, role: str, content: str) -> int | None:
        """Store a message in the current conversation (or ephemeral buffer if disabled)."""
        clean = content.strip()
        if not clean:
            return None

        if not self.config.get("auto_save_history", True):
            self._ephemeral_messages.append({"role": role, "content": clean})
            return None

        conv_id = self.ensure_conversation()
        existing = self.db.get_messages(conv_id, limit=1)
        msg_id = self.db.add_message(conv_id, role, clean)

        # Auto-generate a concise title from the first user prompt
        if not existing and role == "user":
            snippet = clean.splitlines()[0][:48].strip()
            if len(clean) > 48:
                snippet = snippet.rstrip() + "..."
            self.db.update_conversation_title(conv_id, snippet or "New Conversation")

        return msg_id

    def get_current_messages(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Return messages for the active conversation."""
        if not self.config.get("auto_save_history", True):
            msgs = list(self._ephemeral_messages)
            return msgs[-limit:] if limit and limit > 0 else msgs

        conv_id = self.ensure_conversation()
        return self.db.get_messages(conv_id, limit=limit)

    def get_context_for_ai(self, limit: int | None = None) -> list[dict[str, str]]:
        """Return bounded message history formatted for the Groq chat completions API."""
        max_msgs = limit if limit is not None else int(self.config.get("context_message_limit", 16))
        rows = self.get_current_messages(limit=max_msgs)
        return [
            {"role": row["role"], "content": row["content"]}
            for row in rows
            if row.get("role") in ("user", "assistant") and row.get("content")
        ]

    def clear_current_conversation(self) -> int:
        """Delete the current conversation and start a fresh one."""
        self._ephemeral_messages.clear()
        if self.current_conversation_id is not None:
            self.db.delete_conversation(self.current_conversation_id)
            self.current_conversation_id = None
        return self.start_new_conversation("New Conversation")

    # ------------------------------------------------------------------
    # History Queries
    # ------------------------------------------------------------------
    def list_conversations(self, search_query: str = "", limit: int = 100) -> list[dict[str, Any]]:
        """List stored conversations."""
        return self.db.list_conversations(limit=limit, search_query=search_query)

    def delete_conversation(self, conversation_id: int) -> bool:
        """Delete a specific conversation."""
        deleted = self.db.delete_conversation(conversation_id)
        if deleted and self.current_conversation_id == conversation_id:
            self.current_conversation_id = None
        return deleted

    def clear_all_conversations(self) -> int:
        """Delete all saved conversations."""
        self._ephemeral_messages.clear()
        count = self.db.clear_conversations()
        self.current_conversation_id = None
        return count

    def search_history(self, query: str, limit: int = 50) -> list[dict[str, Any]]:
        """Search message history."""
        return self.db.search_messages(query, limit=limit)

    # ------------------------------------------------------------------
    # Explicit Long-Term Memories
    # ------------------------------------------------------------------
    def save_memory(self, content: str, category: str = "general", source: str = "user") -> int:
        """Save an explicit long-term memory entry."""
        return self.db.add_memory(content=content, category=category, source=source)

    def get_memories(self, category: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """List saved long-term memories."""
        return self.db.get_memories(category=category, limit=limit)

    def search_memories(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Search long-term memories."""
        return self.db.search_memories(query, limit=limit)

    def delete_memory(self, memory_id: int) -> bool:
        """Delete a single long-term memory."""
        return self.db.delete_memory(memory_id)

    def clear_memories(self) -> int:
        """Delete all long-term memories."""
        return self.db.clear_memories()

    def format_memories_for_prompt(self, limit: int = 15) -> str:
        """Format recent user-saved memories into a concise system-prompt block."""
        memories = self.db.get_memories(limit=limit)
        if not memories:
            return ""
        lines = [f"- [{m['category']}] {m['content']}" for m in memories]
        return "User-saved long-term memories (use when relevant):\n" + "\n".join(lines)
