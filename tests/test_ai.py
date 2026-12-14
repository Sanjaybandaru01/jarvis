"""Tests for Groq AIBrain (mocked — consumes zero API quota)."""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import groq
import httpx
import pytest

from core.ai_brain import AIBrain, AIBrainError
from core.config import ApiKeyRedactionFilter, ConfigManager
from database.db_manager import DatabaseManager


def _make_config(tmp_path: Path, api_key: str = "gsk_test_1234567890abcdef") -> ConfigManager:
    db = DatabaseManager(tmp_path / "ai_test.db")
    env_file = tmp_path / ".env"
    env_file.write_text(f"GROQ_API_KEY={api_key}\nGROQ_MODEL=openai/gpt-oss-20b\n", encoding="utf-8")
    cfg = ConfigManager(db=db, env_path=env_file)
    if api_key:
        cfg.set_groq_api_key(api_key, persist_env=False)
    else:
        cfg.set_groq_api_key("", persist_env=False)
    return cfg


def test_missing_api_key_raises_friendly_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    cfg = _make_config(tmp_path, api_key="")
    brain = AIBrain(cfg)
    with pytest.raises(AIBrainError, match="not configured"):
        brain.generate_response([{"role": "user", "content": "Hello"}])


def test_successful_ai_response_processing(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)

    class FakeCompletions:
        def create(self, **kwargs):
            return SimpleNamespace(
                model=kwargs["model"],
                choices=[SimpleNamespace(message=SimpleNamespace(content="All systems operational."))],
                usage=SimpleNamespace(prompt_tokens=12, completion_tokens=5, total_tokens=17),
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    brain = AIBrain(cfg, client_factory=lambda key, timeout: fake_client)

    payload = brain.build_messages(
        history=[{"role": "user", "content": "Status?"}],
        memories_context="- [preference] Be concise",
    )
    assert payload[0]["role"] == "system"
    assert "Be concise" in payload[0]["content"]

    resp = brain.generate_response(payload)
    assert resp.text == "All systems operational."
    assert resp.model == "openai/gpt-oss-20b"
    assert resp.total_tokens == 17


def test_invalid_api_key_error_handling(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    http_resp = httpx.Response(401, request=req)

    class FailingCompletions:
        def create(self, **kwargs):
            raise groq.AuthenticationError("Invalid API Key", response=http_resp, body=None)

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=FailingCompletions()))
    brain = AIBrain(cfg, client_factory=lambda key, timeout: fake_client)

    ok, msg = brain.test_connection()
    assert ok is False
    assert "Authentication failed" in msg


def test_rate_limit_retries_then_succeeds(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    http_resp = httpx.Response(429, request=req)
    calls = {"count": 0}

    class FlakyCompletions:
        def create(self, **kwargs):
            calls["count"] += 1
            if calls["count"] < 2:
                raise groq.RateLimitError("Rate limited", response=http_resp, body=None)
            return SimpleNamespace(
                model="openai/gpt-oss-20b",
                choices=[SimpleNamespace(message=SimpleNamespace(content="Recovered after retry."))],
                usage=SimpleNamespace(prompt_tokens=5, completion_tokens=4, total_tokens=9),
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=FlakyCompletions()))
    brain = AIBrain(cfg, client_factory=lambda key, timeout: fake_client)

    resp = brain.generate_response([{"role": "user", "content": "Hi"}], max_attempts=3)
    assert calls["count"] == 2
    assert resp.text == "Recovered after retry."


def test_api_key_redaction_filter() -> None:
    secret = "gsk_supersecretkey987654321"
    redactor = ApiKeyRedactionFilter(key_provider=lambda: secret)
    record = logging.LogRecord(
        name="jarvis.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=f"Attempted call with key {secret}",
        args=(),
        exc_info=None,
    )
    redactor.filter(record)
    assert secret not in record.msg
    assert "[REDACTED_GROQ_KEY]" in record.msg
