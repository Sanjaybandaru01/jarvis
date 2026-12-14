"""SQLite persistence layer for JARVIS AI.

Manages conversations, messages, long-term memories, reminders, settings,
to-do tasks, and personal notes with thread-safe access and proper schema
initialization.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

logger = logging.getLogger(__name__)


def utc_now_iso() -> str:
    """Return the current local/UTC-aware ISO-8601 timestamp string."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


class DatabaseError(RuntimeError):
    """Raised when a database operation fails."""


class DatabaseManager:
    """Thread-safe SQLite database manager for JARVIS AI."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.initialize()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """Yield a configured SQLite connection under an exclusive reentrant lock."""
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            try:
                conn.execute("PRAGMA foreign_keys = ON;")
                conn.execute("PRAGMA journal_mode = WAL;")
                yield conn
                conn.commit()
            except sqlite3.Error as exc:
                conn.rollback()
                logger.exception("SQLite error during transaction: %s", exc)
                raise DatabaseError(f"Database operation failed: {exc}") from exc
            finally:
                conn.close()

    def initialize(self) -> None:
        """Create required database tables and indexes if they do not exist."""
        with self._connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id INTEGER NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
                    content TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_messages_conversation
                    ON messages(conversation_id, id);

                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL DEFAULT 'general',
                    content TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'user',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    remind_at TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    is_completed INTEGER NOT NULL DEFAULT 0,
                    notified INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_reminders_due
                    ON reminders(is_completed, notified, remind_at);

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    priority TEXT NOT NULL DEFAULT 'normal',
                    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'completed')),
                    due_date TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS contacts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    # ------------------------------------------------------------------
    # Conversations & Messages
    # ------------------------------------------------------------------
    def create_conversation(self, title: str = "New Conversation") -> int:
        """Create a new conversation and return its ID."""
        now = utc_now_iso()
        clean_title = (title or "New Conversation").strip()[:120]
        with self._connection() as conn:
            cur = conn.execute(
                "INSERT INTO conversations (title, created_at, updated_at) VALUES (?, ?, ?)",
                (clean_title, now, now),
            )
            return int(cur.lastrowid)

    def get_conversation(self, conversation_id: int) -> dict[str, Any] | None:
        """Return a single conversation record or None."""
        with self._connection() as conn:
            row = conn.execute(
                "SELECT id, title, created_at, updated_at FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            return dict(row) if row else None

    def list_conversations(self, limit: int = 100, search_query: str = "") -> list[dict[str, Any]]:
        """List conversations ordered by most recently updated, optionally filtered."""
        with self._connection() as conn:
            if search_query.strip():
                pattern = f"%{search_query.strip()}%"
                rows = conn.execute(
                    """
                    SELECT DISTINCT c.id, c.title, c.created_at, c.updated_at,
                           (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
                    FROM conversations c
                    LEFT JOIN messages m ON m.conversation_id = c.id
                    WHERE c.title LIKE ? OR m.content LIKE ?
                    ORDER BY c.updated_at DESC, c.id DESC
                    LIMIT ?
                    """,
                    (pattern, pattern, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT c.id, c.title, c.created_at, c.updated_at,
                           (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
                    FROM conversations c
                    ORDER BY c.updated_at DESC, c.id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    def update_conversation_title(self, conversation_id: int, title: str) -> None:
        """Update conversation title and updated_at timestamp."""
        clean_title = (title or "Untitled Conversation").strip()[:120]
        with self._connection() as conn:
            conn.execute(
                "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                (clean_title, utc_now_iso(), conversation_id),
            )

    def delete_conversation(self, conversation_id: int) -> bool:
        """Delete a conversation and its messages. Returns True if deleted."""
        with self._connection() as conn:
            cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
            return cur.rowcount > 0

    def clear_conversations(self) -> int:
        """Delete all conversations and messages. Returns count deleted."""
        with self._connection() as conn:
            cur = conn.execute("DELETE FROM conversations")
            return cur.rowcount

    def add_message(self, conversation_id: int, role: str, content: str) -> int:
        """Append a message to a conversation and update its timestamp."""
        now = utc_now_iso()
        with self._connection() as conn:
            cur = conn.execute(
                "INSERT INTO messages (conversation_id, role, content, timestamp) VALUES (?, ?, ?, ?)",
                (conversation_id, role, content, now),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (now, conversation_id),
            )
            return int(cur.lastrowid)

    def get_messages(self, conversation_id: int, limit: int | None = None) -> list[dict[str, Any]]:
        """Retrieve messages for a conversation in chronological order."""
        with self._connection() as conn:
            if limit is not None and limit > 0:
                rows = conn.execute(
                    """
                    SELECT id, conversation_id, role, content, timestamp
                    FROM (
                        SELECT id, conversation_id, role, content, timestamp
                        FROM messages
                        WHERE conversation_id = ?
                        ORDER BY id DESC
                        LIMIT ?
                    ) sub
                    ORDER BY id ASC
                    """,
                    (conversation_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, conversation_id, role, content, timestamp
                    FROM messages
                    WHERE conversation_id = ?
                    ORDER BY id ASC
                    """,
                    (conversation_id,),
                ).fetchall()
            return [dict(r) for r in rows]

    def search_messages(self, query: str, limit: int = 50) -> list[dict[str, Any]]:
        """Search across all stored messages."""
        clean = query.strip()
        if not clean:
            return []
        pattern = f"%{clean}%"
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT m.id, m.conversation_id, c.title AS conversation_title,
                       m.role, m.content, m.timestamp
                FROM messages m
                JOIN conversations c ON c.id = m.conversation_id
                WHERE m.content LIKE ?
                ORDER BY m.id DESC
                LIMIT ?
                """,
                (pattern, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Long-Term Memories
    # ------------------------------------------------------------------
    def add_memory(self, content: str, category: str = "general", source: str = "user") -> int:
        """Save an explicit long-term memory entry."""
        clean_content = content.strip()
        if not clean_content:
            raise ValueError("Memory content cannot be empty.")
        with self._connection() as conn:
            cur = conn.execute(
                "INSERT INTO memories (category, content, source, created_at) VALUES (?, ?, ?, ?)",
                (category.strip() or "general", clean_content, source.strip() or "user", utc_now_iso()),
            )
            return int(cur.lastrowid)

    def get_memories(self, category: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """List saved long-term memories."""
        with self._connection() as conn:
            if category:
                rows = conn.execute(
                    """
                    SELECT id, category, content, source, created_at
                    FROM memories
                    WHERE category = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (category, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, category, content, source, created_at
                    FROM memories
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    def search_memories(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Search saved memories by keyword."""
        clean = query.strip()
        if not clean:
            return self.get_memories(limit=limit)
        pattern = f"%{clean}%"
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT id, category, content, source, created_at
                FROM memories
                WHERE content LIKE ? OR category LIKE ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (pattern, pattern, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_memory(self, memory_id: int) -> bool:
        """Delete a single memory by ID."""
        with self._connection() as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return cur.rowcount > 0

    def clear_memories(self) -> int:
        """Delete all saved long-term memories."""
        with self._connection() as conn:
            cur = conn.execute("DELETE FROM memories")
            return cur.rowcount

    # ------------------------------------------------------------------
    # Reminders
    # ------------------------------------------------------------------
    def add_reminder(self, title: str, remind_at: str, notes: str = "") -> int:
        """Create a new reminder."""
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Reminder title cannot be empty.")
        with self._connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO reminders (title, remind_at, notes, is_completed, notified, created_at)
                VALUES (?, ?, ?, 0, 0, ?)
                """,
                (clean_title, remind_at, notes.strip(), utc_now_iso()),
            )
            return int(cur.lastrowid)

    def get_reminders(self, include_completed: bool = True) -> list[dict[str, Any]]:
        """Return reminders sorted by remind_at ascending."""
        with self._connection() as conn:
            if include_completed:
                rows = conn.execute(
                    """
                    SELECT id, title, remind_at, notes, is_completed, notified, created_at
                    FROM reminders
                    ORDER BY is_completed ASC, remind_at ASC
                    """
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, title, remind_at, notes, is_completed, notified, created_at
                    FROM reminders
                    WHERE is_completed = 0
                    ORDER BY remind_at ASC
                    """
                ).fetchall()
            return [dict(r) for r in rows]

    def get_due_reminders(self, now_iso: str | None = None) -> list[dict[str, Any]]:
        """Return uncompleted, unnotified reminders whose remind_at <= now_iso."""
        check_time = now_iso or utc_now_iso()
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT id, title, remind_at, notes, is_completed, notified, created_at
                FROM reminders
                WHERE is_completed = 0 AND notified = 0 AND remind_at <= ?
                ORDER BY remind_at ASC
                """,
                (check_time,),
            ).fetchall()
            return [dict(r) for r in rows]

    def mark_reminder_notified(self, reminder_id: int) -> None:
        """Mark a reminder as notified."""
        with self._connection() as conn:
            conn.execute("UPDATE reminders SET notified = 1 WHERE id = ?", (reminder_id,))

    def complete_reminder(self, reminder_id: int, completed: bool = True) -> bool:
        """Toggle reminder completion state."""
        with self._connection() as conn:
            cur = conn.execute(
                "UPDATE reminders SET is_completed = ? WHERE id = ?",
                (1 if completed else 0, reminder_id),
            )
            return cur.rowcount > 0

    def delete_reminder(self, reminder_id: int) -> bool:
        """Delete a reminder."""
        with self._connection() as conn:
            cur = conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Tasks (To-Do List)
    # ------------------------------------------------------------------
    def add_task(
        self,
        title: str,
        description: str = "",
        priority: str = "normal",
        due_date: str = "",
    ) -> int:
        """Create a to-do task."""
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Task title cannot be empty.")
        with self._connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO tasks (title, description, priority, status, due_date, created_at)
                VALUES (?, ?, ?, 'pending', ?, ?)
                """,
                (clean_title, description.strip(), priority.strip() or "normal", due_date.strip(), utc_now_iso()),
            )
            return int(cur.lastrowid)

    def get_tasks(self, status: str | None = None) -> list[dict[str, Any]]:
        """List tasks, optionally filtered by status ('pending' or 'completed')."""
        with self._connection() as conn:
            if status in ("pending", "completed"):
                rows = conn.execute(
                    """
                    SELECT id, title, description, priority, status, due_date, created_at
                    FROM tasks
                    WHERE status = ?
                    ORDER BY id DESC
                    """,
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, title, description, priority, status, due_date, created_at
                    FROM tasks
                    ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, id DESC
                    """
                ).fetchall()
            return [dict(r) for r in rows]

    def set_task_status(self, task_id: int, status: str) -> bool:
        """Update task status ('pending' or 'completed')."""
        if status not in ("pending", "completed"):
            raise ValueError("Task status must be 'pending' or 'completed'.")
        with self._connection() as conn:
            cur = conn.execute("UPDATE tasks SET status = ? WHERE id = ?", (status, task_id))
            return cur.rowcount > 0

    def delete_task(self, task_id: int) -> bool:
        """Delete a task."""
        with self._connection() as conn:
            cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Notes
    # ------------------------------------------------------------------
    def add_note(self, title: str, content: str = "") -> int:
        """Create a personal note."""
        now = utc_now_iso()
        clean_title = (title or "Untitled Note").strip()
        with self._connection() as conn:
            cur = conn.execute(
                "INSERT INTO notes (title, content, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (clean_title, content, now, now),
            )
            return int(cur.lastrowid)

    def update_note(self, note_id: int, title: str, content: str) -> bool:
        """Update an existing note."""
        with self._connection() as conn:
            cur = conn.execute(
                "UPDATE notes SET title = ?, content = ?, updated_at = ? WHERE id = ?",
                ((title or "Untitled Note").strip(), content, utc_now_iso(), note_id),
            )
            return cur.rowcount > 0

    def get_notes(self) -> list[dict[str, Any]]:
        """List all notes ordered by updated_at descending."""
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT id, title, content, created_at, updated_at FROM notes ORDER BY updated_at DESC, id DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_note(self, note_id: int) -> bool:
        """Delete a note."""
        with self._connection() as conn:
            cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Contacts
    # ------------------------------------------------------------------
    def save_contact(self, name: str, phone: str) -> int:
        """Save or update a contact's phone number by name."""
        clean_name = (name or "").strip()
        clean_phone = (phone or "").strip()
        if not clean_name or not clean_phone:
            raise ValueError("Contact name and phone number are required.")
        with self._connection() as conn:
            existing = conn.execute(
                "SELECT id FROM contacts WHERE LOWER(name) = LOWER(?)",
                (clean_name,),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE contacts SET phone = ? WHERE id = ?",
                    (clean_phone, int(existing["id"])),
                )
                return int(existing["id"])
            cur = conn.execute(
                "INSERT INTO contacts (name, phone, created_at) VALUES (?, ?, ?)",
                (clean_name, clean_phone, utc_now_iso()),
            )
            return int(cur.lastrowid)

    def find_contact(self, name: str) -> dict[str, Any] | None:
        """Find a contact by exact or partial case-insensitive name."""
        clean = (name or "").strip()
        if not clean:
            return None
        with self._connection() as conn:
            row = conn.execute(
                "SELECT id, name, phone, created_at FROM contacts WHERE LOWER(name) = LOWER(?)",
                (clean,),
            ).fetchone()
            if row:
                return dict(row)
            row = conn.execute(
                "SELECT id, name, phone, created_at FROM contacts WHERE LOWER(name) LIKE LOWER(?) LIMIT 1",
                (f"%{clean}%",),
            ).fetchone()
            return dict(row) if row else None

    def list_contacts(self) -> list[dict[str, Any]]:
        """List all saved contacts."""
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT id, name, phone, created_at FROM contacts ORDER BY name ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_contact(self, contact_id: int) -> bool:
        """Delete a saved contact."""
        with self._connection() as conn:
            cur = conn.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    def set_setting(self, key: str, value: Any) -> None:
        """Persist a setting value as JSON."""
        serialized = json.dumps(value)
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, serialized, utc_now_iso()),
            )

    def get_setting(self, key: str, default: Any = None) -> Any:
        """Retrieve a setting value, deserializing from JSON."""
        with self._connection() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            if row is None:
                return default
            try:
                return json.loads(row["value"])
            except json.JSONDecodeError:
                return row["value"]

    def get_all_settings(self) -> dict[str, Any]:
        """Return all stored settings as a dictionary."""
        with self._connection() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
            result: dict[str, Any] = {}
            for row in rows:
                try:
                    result[row["key"]] = json.loads(row["value"])
                except json.JSONDecodeError:
                    result[row["key"]] = row["value"]
            return result
