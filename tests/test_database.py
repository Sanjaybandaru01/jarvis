"""Tests for SQLite DatabaseManager initialization and CRUD operations."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from database.db_manager import DatabaseManager


def test_database_initialization_creates_tables(tmp_path: Path) -> None:
    db_file = tmp_path / "test_jarvis.db"
    db = DatabaseManager(db_file)
    assert db_file.exists()

    with db._connection() as conn:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }

    expected = {"conversations", "messages", "memories", "reminders", "settings", "tasks", "notes"}
    assert expected.issubset(tables)


def test_conversations_and_messages_crud(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "jarvis.db")
    conv_id = db.create_conversation("Morning Briefing")
    db.add_message(conv_id, "user", "Hello Jarvis")
    db.add_message(conv_id, "assistant", "Good morning! How can I assist?")

    msgs = db.get_messages(conv_id)
    assert len(msgs) == 2
    assert msgs[0]["role"] == "user"
    assert msgs[1]["content"] == "Good morning! How can I assist?"

    hits = db.search_messages("Briefing")
    assert hits == []
    hits2 = db.search_messages("assist")
    assert len(hits2) == 1
    assert hits2[0]["conversation_id"] == conv_id

    assert db.delete_conversation(conv_id) is True
    assert db.get_conversation(conv_id) is None


def test_reminders_and_tasks_crud(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "jarvis.db")
    past_time = (datetime.now().astimezone() - timedelta(minutes=2)).isoformat(timespec="seconds")
    future_time = (datetime.now().astimezone() + timedelta(hours=2)).isoformat(timespec="seconds")

    due_id = db.add_reminder("Stand up", past_time)
    later_id = db.add_reminder("Evening review", future_time)

    due = db.get_due_reminders()
    assert [r["id"] for r in due] == [due_id]

    db.mark_reminder_notified(due_id)
    assert db.get_due_reminders() == []

    assert db.complete_reminder(due_id, True) is True
    assert db.delete_reminder(later_id) is True

    task_id = db.add_task("Review PR", priority="high")
    tasks = db.get_tasks(status="pending")
    assert len(tasks) == 1 and tasks[0]["id"] == task_id
    assert db.set_task_status(task_id, "completed") is True
    assert len(db.get_tasks(status="completed")) == 1


def test_settings_persistence(tmp_path: Path) -> None:
    db_path = tmp_path / "jarvis.db"
    db1 = DatabaseManager(db_path)
    db1.set_setting("groq_model", "llama-3.3-70b-versatile")
    db1.set_setting("voice_volume", 0.75)

    db2 = DatabaseManager(db_path)
    assert db2.get_setting("groq_model") == "llama-3.3-70b-versatile"
    assert db2.get_setting("voice_volume") == 0.75


def test_contacts_crud(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "contacts.db")
    cid = db.save_contact("Mom", "+919876543210")
    found = db.find_contact("mom")
    assert found is not None
    assert found["id"] == cid
    assert found["phone"] == "+919876543210"
    assert len(db.list_contacts()) == 1
    assert db.delete_contact(cid) is True
    assert db.find_contact("Mom") is None
