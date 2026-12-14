"""Reminders, tasks, notes, and background reminder scheduling for JARVIS AI."""

from __future__ import annotations

import logging
import re
import threading
from datetime import datetime, timedelta
from typing import Any

from core.event_manager import EventManager
from database.db_manager import DatabaseManager

logger = logging.getLogger(__name__)


def parse_reminder_time(text: str, now: datetime | None = None) -> datetime:
    """Parse natural-language or ISO reminder time expressions."""
    base = now or datetime.now().astimezone()
    cleaned = (text or "").strip()
    if not cleaned:
        return base + timedelta(minutes=5)

    # ISO-8601 attempt
    try:
        parsed = datetime.fromisoformat(cleaned)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=base.tzinfo)
        return parsed
    except ValueError:
        pass

    lowered = cleaned.lower()

    # Relative time: "in 10 minutes", "in 2 hours", "in 30 seconds", "in 1 day"
    rel_match = re.search(
        r"in\s+(\d+)\s*(second|seconds|sec|secs|minute|minutes|min|mins|hour|hours|hr|hrs|day|days)\b",
        lowered,
    )
    if rel_match:
        amount = int(rel_match.group(1))
        unit = rel_match.group(2)
        if unit.startswith("sec"):
            return base + timedelta(seconds=amount)
        if unit.startswith("min"):
            return base + timedelta(minutes=amount)
        if unit.startswith(("hour", "hr")):
            return base + timedelta(hours=amount)
        if unit.startswith("day"):
            return base + timedelta(days=amount)

    # Clock time: "at 5:30 pm", "5 pm", "17:45", optionally "tomorrow"
    tomorrow = "tomorrow" in lowered
    time_match = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", lowered)
    if time_match:
        hour = int(time_match.group(1))
        minute = int(time_match.group(2) or 0)
        meridiem = time_match.group(3)
        if meridiem == "pm" and hour < 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            candidate = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if tomorrow:
                candidate += timedelta(days=1)
            elif candidate <= base:
                candidate += timedelta(days=1)
            return candidate

    # Default fallback: 5 minutes from now
    return base + timedelta(minutes=5)


class ReminderManager:
    """Manages SQLite-backed reminders and runs a lightweight background scheduler."""

    def __init__(
        self,
        db: DatabaseManager,
        events: EventManager | None = None,
        poll_interval: float = 5.0,
    ) -> None:
        self.db = db
        self.events = events
        self.poll_interval = poll_interval
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Start background reminder checking."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="JarvisReminderScheduler", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        """Stop background reminder checking."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.check_due_reminders()
            except Exception as exc:
                logger.exception("Error checking due reminders: %s", exc)
            self._stop_event.wait(self.poll_interval)

    def check_due_reminders(self) -> list[dict[str, Any]]:
        """Check for due reminders, mark them notified, and emit events."""
        now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
        due = self.db.get_due_reminders(now_iso=now_iso)
        for reminder in due:
            self.db.mark_reminder_notified(int(reminder["id"]))
            if self.events:
                self.events.emit("reminder_due", reminder)
        return due

    def create_reminder(self, title: str, when_text: str, notes: str = "") -> dict[str, Any]:
        """Create and persist a new reminder."""
        remind_dt = parse_reminder_time(when_text)
        remind_iso = remind_dt.isoformat(timespec="seconds")
        reminder_id = self.db.add_reminder(title=title, remind_at=remind_iso, notes=notes)
        return {
            "id": reminder_id,
            "title": title.strip(),
            "remind_at": remind_iso,
            "notes": notes.strip(),
        }

    def list_reminders(self, include_completed: bool = True) -> list[dict[str, Any]]:
        return self.db.get_reminders(include_completed=include_completed)

    def complete_reminder(self, reminder_id: int, completed: bool = True) -> bool:
        return self.db.complete_reminder(reminder_id, completed=completed)

    def delete_reminder(self, reminder_id: int) -> bool:
        return self.db.delete_reminder(reminder_id)
