"""Tests for ConversationMemory, bounded context, long-term memory, and config persistence."""

from __future__ import annotations

from pathlib import Path

from core.config import ConfigManager
from core.conversation_memory import ConversationMemory
from database.db_manager import DatabaseManager


def test_bounded_conversation_context(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "mem.db")
    cfg = ConfigManager(db=db, env_path=tmp_path / ".env")
    cfg.set("context_message_limit", 4)
    memory = ConversationMemory(db=db, config=cfg)

    for i in range(6):
        memory.add_message("user", f"Question {i}")
        memory.add_message("assistant", f"Answer {i}")

    ctx = memory.get_context_for_ai()
    assert len(ctx) == 4
    assert ctx[0]["content"] == "Question 4"
    assert ctx[-1]["content"] == "Answer 5"


def test_long_term_memory_retrieval_and_deletion(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "mem.db")
    cfg = ConfigManager(db=db, env_path=tmp_path / ".env")
    memory = ConversationMemory(db=db, config=cfg)

    m1 = memory.save_memory("User prefers dark mode and concise answers.", category="preference")
    m2 = memory.save_memory("Working on the JARVIS Python project.", category="project")

    results = memory.search_memories("JARVIS")
    assert len(results) == 1
    assert results[0]["id"] == m2

    prompt_block = memory.format_memories_for_prompt()
    assert "dark mode" in prompt_block
    assert "JARVIS Python project" in prompt_block

    assert memory.delete_memory(m1) is True
    assert len(memory.get_memories()) == 1
    assert memory.clear_memories() == 1
    assert memory.get_memories() == []


def test_configuration_persists_across_restarts(tmp_path: Path) -> None:
    db_path = tmp_path / "settings_persist.db"
    env_path = tmp_path / ".env"

    cfg1 = ConfigManager(db=DatabaseManager(db_path), env_path=env_path, db_path=db_path)
    cfg1.set("speech_speed", 1.25)
    cfg1.set("accent_color", "#00FFC8")
    cfg1.set("wake_word_enabled", True)

    cfg2 = ConfigManager(db=DatabaseManager(db_path), env_path=env_path, db_path=db_path)
    assert cfg2.get("speech_speed") == 1.25
    assert cfg2.get("accent_color") == "#00FFC8"
    assert cfg2.get("wake_word_enabled") is True
