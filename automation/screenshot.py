"""Confirmed screenshot capture module for JARVIS AI."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from PIL import ImageGrab

from automation.app_launcher import ActionResult

logger = logging.getLogger(__name__)


class ScreenshotManager:
    """Captures desktop screenshots after explicit user confirmation."""

    def __init__(self, output_dir: str | Path | None = None) -> None:
        default_dir = Path.home() / "Pictures" / "JARVIS_Screenshots"
        self.output_dir = Path(output_dir) if output_dir else default_dir

    def take_screenshot(self, confirmed: bool = False) -> ActionResult:
        """Capture and save a screenshot if confirmed."""
        if not confirmed:
            return ActionResult(
                success=False,
                message="Taking a screenshot requires your confirmation.",
                data={"requires_confirmation": True},
            )

        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            filename = f"jarvis_screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
            target_path = self.output_dir / filename
            image = ImageGrab.grab(all_screens=True)
            image.save(target_path, format="PNG")
            logger.info("Saved screenshot to %s", target_path)
            return ActionResult(
                success=True,
                message=f"Screenshot captured and saved to {target_path}.",
                data={"path": str(target_path)},
            )
        except Exception as exc:
            logger.error("Screenshot failed: %s", exc)
            return ActionResult(success=False, message=f"Screenshot failed: {exc}")
