"""Lightweight thread-safe event bus and assistant state definitions."""

from __future__ import annotations

import logging
import threading
from collections import defaultdict
from enum import Enum
from typing import Any, Callable

logger = logging.getLogger(__name__)


class AssistantState(str, Enum):
    """Canonical states displayed across the JARVIS interface."""

    ONLINE = "SYSTEM ONLINE"
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    PROCESSING = "PROCESSING"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"
    ERROR = "ERROR"


Callback = Callable[..., None]


class EventManager:
    """Thread-safe publish/subscribe event hub for JARVIS subsystems."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: dict[str, list[Callback]] = defaultdict(list)
        self._state: AssistantState = AssistantState.ONLINE
        self._state_detail: str = "All subsystems initialized"

    @property
    def state(self) -> AssistantState:
        """Current assistant state."""
        with self._lock:
            return self._state

    @property
    def state_detail(self) -> str:
        """Detail message for the current state."""
        with self._lock:
            return self._state_detail

    def subscribe(self, event_name: str, callback: Callback) -> None:
        """Subscribe a callback to a named event."""
        with self._lock:
            if callback not in self._subscribers[event_name]:
                self._subscribers[event_name].append(callback)

    def unsubscribe(self, event_name: str, callback: Callback) -> None:
        """Remove a callback subscription."""
        with self._lock:
            listeners = self._subscribers.get(event_name)
            if listeners and callback in listeners:
                listeners.remove(callback)

    def emit(self, event_name: str, *args: Any, **kwargs: Any) -> None:
        """Notify all subscribers for an event."""
        with self._lock:
            listeners = list(self._subscribers.get(event_name, []))
        for callback in listeners:
            try:
                callback(*args, **kwargs)
            except Exception as exc:
                logger.exception("Error in event listener for '%s': %s", event_name, exc)

    def set_state(self, state: AssistantState, detail: str = "") -> None:
        """Update the global assistant state and notify subscribers."""
        with self._lock:
            self._state = state
            self._state_detail = detail
        self.emit("state_changed", state, detail)
