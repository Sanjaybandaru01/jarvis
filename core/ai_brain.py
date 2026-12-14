"""Groq AI brain integration for JARVIS AI.

Uses the official Groq Python SDK with configurable model selection,
retry logic for transient failures, explicit cancellation support,
and secure error handling.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

import groq
from groq import Groq

from core.config import AVAILABLE_GROQ_MODELS, ConfigManager

logger = logging.getLogger(__name__)


class AIBrainError(RuntimeError):
    """User-friendly error raised when Groq AI requests fail."""


@dataclass
class AIResponse:
    """Structured response returned by AIBrain."""

    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class AIBrain:
    """Wrapper around the official Groq Python SDK."""

    def __init__(self, config: ConfigManager, client_factory: Any = None) -> None:
        self.config = config
        self._client_factory = client_factory or (
            lambda api_key, timeout: Groq(api_key=api_key, timeout=timeout, max_retries=0)
        )
        self._cached_client: Any = None
        self._cached_key: str = ""
        self._cached_timeout: float = 0.0
        self._lock = threading.Lock()

    def _get_client(self, api_key: str | None = None, timeout: float | None = None) -> Any:
        key = (api_key if api_key is not None else self.config.get_groq_api_key()).strip()
        if not key:
            raise AIBrainError(
                "Groq API key is not configured. Please add GROQ_API_KEY in .env or Settings -> AI Settings."
            )
        effective_timeout = float(
            timeout if timeout is not None else self.config.get("request_timeout", 45.0)
        )

        with self._lock:
            if (
                self._cached_client is None
                or self._cached_key != key
                or self._cached_timeout != effective_timeout
            ):
                self._cached_client = self._client_factory(key, effective_timeout)
                self._cached_key = key
                self._cached_timeout = effective_timeout
            return self._cached_client

    def invalidate_client(self) -> None:
        """Reset cached Groq client (e.g., when API key changes)."""
        with self._lock:
            self._cached_client = None
            self._cached_key = ""

    def build_messages(
        self,
        history: list[dict[str, str]],
        user_prompt: str | None = None,
        memories_context: str = "",
        extra_context: str = "",
    ) -> list[dict[str, str]]:
        """Assemble bounded messages payload with system prompt and optional memories."""
        system_prompt = str(self.config.get("system_prompt", "")).strip()
        parts = [system_prompt] if system_prompt else []
        if memories_context.strip():
            parts.append(memories_context.strip())
        if extra_context.strip():
            parts.append(extra_context.strip())

        messages: list[dict[str, str]] = []
        if parts:
            messages.append({"role": "system", "content": "\n\n".join(parts)})

        limit = int(self.config.get("context_message_limit", 16))
        bounded = history[-limit:] if limit > 0 else history
        for msg in bounded:
            role = msg.get("role", "")
            content = msg.get("content", "")
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})

        if user_prompt:
            # Avoid duplicating if caller already appended user_prompt to history
            if not messages or messages[-1].get("role") != "user" or messages[-1].get("content") != user_prompt:
                messages.append({"role": "user", "content": user_prompt})

        return messages

    def generate_response(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        cancel_event: threading.Event | None = None,
        max_attempts: int = 3,
    ) -> AIResponse:
        """Send a chat completion request to Groq with transient retries."""
        client = self._get_client()
        chosen_model = (model or str(self.config.get("groq_model", "openai/gpt-oss-20b"))).strip()
        chosen_temp = float(
            temperature if temperature is not None else self.config.get("temperature", 0.7)
        )
        chosen_max_tokens = int(
            max_tokens if max_tokens is not None else self.config.get("max_tokens", 1024)
        )

        last_error: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            if cancel_event and cancel_event.is_set():
                raise AIBrainError("Request cancelled by user.")

            try:
                completion = client.chat.completions.create(
                    model=chosen_model,
                    messages=messages,
                    temperature=chosen_temp,
                    max_tokens=chosen_max_tokens,
                )
                if cancel_event and cancel_event.is_set():
                    raise AIBrainError("Request cancelled by user.")

                choice = completion.choices[0] if getattr(completion, "choices", None) else None
                text = (choice.message.content or "").strip() if choice and choice.message else ""
                if not text:
                    text = "I received an empty response from the language model. Please try rephrasing."

                usage = getattr(completion, "usage", None)
                return AIResponse(
                    text=text,
                    model=getattr(completion, "model", chosen_model) or chosen_model,
                    prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
                    completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
                    total_tokens=int(getattr(usage, "total_tokens", 0) or 0),
                )

            except groq.AuthenticationError as exc:
                logger.warning("Groq authentication error: %s", exc)
                raise AIBrainError(
                    "Invalid Groq API key. Please verify your GROQ_API_KEY in Settings -> AI Settings."
                ) from exc

            except groq.NotFoundError as exc:
                logger.warning("Groq model unavailable (%s): %s", chosen_model, exc)
                raise AIBrainError(
                    f"The selected model '{chosen_model}' is unavailable for your Groq account. "
                    "Please choose another model in Settings -> AI Settings."
                ) from exc

            except groq.BadRequestError as exc:
                msg = str(exc)
                logger.warning("Groq bad request (%s): %s", chosen_model, msg)
                if "model" in msg.lower():
                    raise AIBrainError(
                        f"Model '{chosen_model}' could not be used: {msg}"
                    ) from exc
                raise AIBrainError(f"Groq rejected the request: {msg}") from exc

            except (groq.RateLimitError, groq.APITimeoutError, groq.APIConnectionError, groq.InternalServerError) as exc:
                last_error = exc
                logger.warning(
                    "Transient Groq error on attempt %d/%d (%s): %s",
                    attempt,
                    max_attempts,
                    type(exc).__name__,
                    exc,
                )
                if attempt < max_attempts:
                    backoff = 0.8 * (2 ** (attempt - 1))
                    if cancel_event:
                        if cancel_event.wait(backoff):
                            raise AIBrainError("Request cancelled by user.") from exc
                    else:
                        time.sleep(backoff)
                    continue

            except AIBrainError:
                raise

            except Exception as exc:
                logger.exception("Unexpected error communicating with Groq: %s", exc)
                raise AIBrainError(f"Unexpected AI error: {exc}") from exc

        if isinstance(last_error, groq.RateLimitError):
            raise AIBrainError(
                "Groq API rate limit exceeded. Please wait a moment and try again."
            ) from last_error
        if isinstance(last_error, (groq.APITimeoutError, groq.APIConnectionError)):
            raise AIBrainError(
                "Unable to reach Groq servers. Please check your internet connection and try again."
            ) from last_error
        raise AIBrainError(f"Groq service temporarily unavailable: {last_error}")

    def test_connection(
        self,
        api_key: str | None = None,
        model: str | None = None,
    ) -> tuple[bool, str]:
        """Verify that the Groq API key and selected model are functional."""
        try:
            client = self._get_client(api_key=api_key, timeout=15.0)
            chosen_model = (model or str(self.config.get("groq_model", "openai/gpt-oss-20b"))).strip()
            completion = client.chat.completions.create(
                model=chosen_model,
                messages=[{"role": "user", "content": "Reply with OK."}],
                max_tokens=64,
                temperature=0.0,
            )
            reply = (
                completion.choices[0].message.content.strip()
                if getattr(completion, "choices", None)
                else "OK"
            )
            return True, f"Connected successfully to '{chosen_model}' (response: {reply})."
        except AIBrainError as exc:
            return False, str(exc)
        except groq.AuthenticationError:
            return False, "Authentication failed: invalid Groq API key."
        except groq.NotFoundError:
            return False, f"Model '{model or self.config.get('groq_model')}' was not found or is not accessible to your account."
        except groq.RateLimitError:
            return False, "API key is valid, but rate limit was reached during test."
        except (groq.APIConnectionError, groq.APITimeoutError):
            return False, "Connection failed or timed out while contacting Groq."
        except Exception as exc:
            return False, f"Connection test failed: {exc}"

    def list_available_models(self, api_key: str | None = None) -> list[str]:
        """Fetch available model IDs from Groq, falling back to curated defaults."""
        try:
            client = self._get_client(api_key=api_key, timeout=10.0)
            models_resp = client.models.list()
            ids = sorted(
                m.id for m in getattr(models_resp, "data", []) if getattr(m, "id", None)
            )
            return ids or list(AVAILABLE_GROQ_MODELS)
        except Exception as exc:
            logger.debug("Could not fetch Groq model list, using defaults: %s", exc)
            return list(AVAILABLE_GROQ_MODELS)
