"""Safe file management operations for JARVIS AI.

Validates paths, avoids arbitrary shell execution, and requires explicit user
confirmation before modifying, deleting, or launching executable files.
"""

from __future__ import annotations

import logging
import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from automation.app_launcher import ActionResult

logger = logging.getLogger(__name__)

EXECUTABLE_EXTENSIONS = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".msi", ".scr"}


STOPWORDS = {"it", "this", "that", "them", "they", "me", "my", "the", "a", "an", "folder", "file"}


class SafeFileManager:
    """Provides controlled directory listing, file search, and file opening."""

    @staticmethod
    def get_known_folders() -> dict[str, Path]:
        """Return common user folders."""
        home = Path.home()
        candidates = {
            "home": home,
            "desktop": home / "Desktop",
            "documents": home / "Documents",
            "downloads": home / "Downloads",
            "pictures": home / "Pictures",
            "music": home / "Music",
            "videos": home / "Videos",
            "jarvis": Path(__file__).resolve().parent.parent,
            "c drive": Path("C:/"),
            "d drive": Path("D:/"),
        }
        return {k: v for k, v in candidates.items() if v.exists()}

    def resolve_folder(self, target: str, root_hint: str = "") -> Path | None:
        """Resolve a known folder alias, filesystem path, or fuzzy subfolder inside user dirs."""
        cleaned = (target or "").strip().strip('"').strip("'")
        if not cleaned:
            return Path.home()
        known = self.get_known_folders()
        lowered = cleaned.lower()
        if lowered in known:
            return known[lowered]
        if lowered in STOPWORDS or len(lowered) < 2:
            return None

        candidate = Path(cleaned).expanduser()
        if candidate.exists() and candidate.is_dir():
            return candidate.resolve()

        search_roots: list[Path] = []
        hint_lower = (root_hint or "").strip().lower()
        if hint_lower and hint_lower in known:
            search_roots.append(known[hint_lower])
        else:
            for root_key in ("desktop", "documents", "downloads", "pictures"):
                if root_key in known:
                    search_roots.append(known[root_key])

        for root_dir in search_roots:
            try:
                # Prefer exact/prefix match at level 1 first
                for item in root_dir.iterdir():
                    if item.is_dir() and item.name.lower() == lowered:
                        return item.resolve()
                for item in root_dir.iterdir():
                    if item.is_dir() and lowered in item.name.lower():
                        return item.resolve()
                # Recursive depth-2 fallback inside the hinted root
                for root, dirs, _files in os.walk(root_dir):
                    depth = len(Path(root).relative_to(root_dir).parts)
                    if depth >= 2:
                        dirs[:] = []
                    dirs[:] = [
                        d for d in dirs
                        if not d.startswith(".") and d.lower() not in ("node_modules", "__pycache__", ".venv", "venv")
                    ]
                    for dname in dirs:
                        if lowered in dname.lower():
                            return (Path(root) / dname).resolve()
            except OSError:
                continue
        return None

    def open_folder(self, target: str, root_hint: str = "") -> ActionResult:
        """Open a validated directory in File Explorer."""
        folder = self.resolve_folder(target, root_hint=root_hint)
        if folder is None:
            return ActionResult(
                success=False,
                message=f"Could not find folder '{target}'.",
            )
        try:
            if hasattr(os, "startfile"):
                os.startfile(str(folder))  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["explorer", str(folder)])
            logger.info("Opened folder: %s", folder)
            return ActionResult(
                success=True,
                message=f"Opening {folder.name} folder.",
                data={"path": str(folder)},
            )
        except OSError as exc:
            return ActionResult(success=False, message=f"Unable to open folder: {exc}")

    def open_file_smart(
        self,
        query: str,
        root_hint: str = "",
        confirmed_executable: bool = False,
    ) -> ActionResult:
        """Open a file by exact path or fuzzy filename match across user folders."""
        cleaned = (query or "").strip().strip('"').strip("'")
        if not cleaned or cleaned.lower() in STOPWORDS or len(cleaned) < 2:
            return ActionResult(success=False, message="Please specify a valid file name to open.")

        direct = Path(cleaned).expanduser()
        if direct.exists() and direct.is_file():
            return self.open_file(str(direct), confirmed_executable=confirmed_executable)

        known = self.get_known_folders()
        q_lower = cleaned.lower()
        search_roots: list[Path] = []
        hint_lower = (root_hint or "").strip().lower()
        if hint_lower and hint_lower in known:
            search_roots.append(known[hint_lower])
        else:
            for root_key in ("desktop", "downloads", "documents", "pictures", "music", "videos"):
                if root_key in known:
                    search_roots.append(known[root_key])

        for root_dir in search_roots:
            try:
                for root, dirs, files in os.walk(root_dir):
                    depth = len(Path(root).relative_to(root_dir).parts)
                    if depth >= 3:
                        dirs[:] = []
                    dirs[:] = [
                        d for d in dirs
                        if not d.startswith(".") and d.lower() not in ("node_modules", "__pycache__", ".venv", "venv")
                    ]
                    for fname in files:
                        if q_lower in fname.lower():
                            match_path = Path(root) / fname
                            return self.open_file(str(match_path), confirmed_executable=confirmed_executable)
            except OSError:
                continue

        return ActionResult(success=False, message=f"Could not find a file matching '{cleaned}'.")

    def list_files(self, directory: str, limit: int = 100) -> ActionResult:
        """List files and subdirectories in a validated directory."""
        folder = self.resolve_folder(directory)
        if folder is None:
            return ActionResult(success=False, message=f"Directory '{directory}' not found.")

        entries: list[dict[str, Any]] = []
        try:
            for item in sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
                try:
                    stat = item.stat()
                    entries.append(
                        {
                            "name": item.name,
                            "path": str(item),
                            "is_dir": item.is_dir(),
                            "size_bytes": 0 if item.is_dir() else stat.st_size,
                            "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                        }
                    )
                except OSError:
                    continue
                if len(entries) >= limit:
                    break
        except PermissionError:
            return ActionResult(success=False, message=f"Permission denied reading '{folder}'.")

        preview_lines = [f"Contents of {folder} ({len(entries)} items shown):"]
        for entry in entries[:15]:
            tag = "[DIR]" if entry["is_dir"] else "[FILE]"
            preview_lines.append(f"  {tag} {entry['name']}")
        if len(entries) > 15:
            preview_lines.append(f"  ... and {len(entries) - 15} more items.")

        return ActionResult(
            success=True,
            message="\n".join(preview_lines),
            data={"directory": str(folder), "entries": entries},
        )

    def search_files(self, directory: str, query: str, max_results: int = 40) -> ActionResult:
        """Search for files matching a substring or glob pattern inside a folder."""
        folder = self.resolve_folder(directory)
        if folder is None:
            return ActionResult(success=False, message=f"Directory '{directory}' not found.")

        pattern = (query or "").strip().lower()
        if not pattern:
            return ActionResult(success=False, message="Search pattern cannot be empty.")

        matches: list[dict[str, Any]] = []
        try:
            for root, dirs, files in os.walk(folder):
                # Skip noisy hidden/venv directories for fast responsive search
                dirs[:] = [
                    d for d in dirs
                    if not d.startswith(".") and d.lower() not in ("node_modules", "__pycache__", ".venv", "venv")
                ]
                for fname in files:
                    if pattern in fname.lower():
                        full_path = Path(root) / fname
                        try:
                            stat = full_path.stat()
                            matches.append(
                                {
                                    "name": fname,
                                    "path": str(full_path),
                                    "is_dir": False,
                                    "size_bytes": stat.st_size,
                                    "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                                }
                            )
                        except OSError:
                            continue
                        if len(matches) >= max_results:
                            break
                if len(matches) >= max_results:
                    break
        except PermissionError:
            return ActionResult(success=False, message=f"Permission denied searching '{folder}'.")

        if not matches:
            return ActionResult(
                success=True,
                message=f"No files matching '{query}' were found in {folder}.",
                data={"directory": str(folder), "entries": []},
            )

        lines = [f"Found {len(matches)} file(s) matching '{query}' in {folder}:"]
        for m in matches[:10]:
            lines.append(f"  - {m['path']}")
        return ActionResult(
            success=True,
            message="\n".join(lines),
            data={"directory": str(folder), "entries": matches},
        )

    def open_file(self, file_path: str, confirmed_executable: bool = False) -> ActionResult:
        """Open a file with its default OS application."""
        candidate = Path((file_path or "").strip().strip('"').strip("'")).expanduser()
        if not candidate.exists() or not candidate.is_file():
            return ActionResult(success=False, message=f"File '{file_path}' does not exist.")

        if candidate.suffix.lower() in EXECUTABLE_EXTENSIONS and not confirmed_executable:
            return ActionResult(
                success=False,
                message=f"Opening executable/script '{candidate.name}' requires explicit confirmation.",
                data={"requires_confirmation": True, "path": str(candidate)},
            )

        try:
            if hasattr(os, "startfile"):
                os.startfile(str(candidate))  # type: ignore[attr-defined]
            else:
                return ActionResult(success=False, message="Default file opener is unavailable on this OS.")
            logger.info("Opened file with default application: %s", candidate)
            return ActionResult(
                success=True,
                message=f"Opened '{candidate.name}'.",
                data={"path": str(candidate)},
            )
        except OSError as exc:
            return ActionResult(success=False, message=f"Failed to open '{candidate.name}': {exc}")

    def delete_file(self, file_path: str, confirmed: bool = False) -> ActionResult:
        """Delete a file only after explicit confirmation."""
        candidate = Path((file_path or "").strip().strip('"').strip("'")).expanduser()
        if not candidate.exists() or not candidate.is_file():
            return ActionResult(success=False, message=f"File '{file_path}' does not exist.")
        if not confirmed:
            return ActionResult(
                success=False,
                message=f"Deleting '{candidate.name}' requires user confirmation.",
                data={"requires_confirmation": True, "path": str(candidate)},
            )
        try:
            candidate.unlink()
            logger.info("Deleted file after confirmation: %s", candidate)
            return ActionResult(
                success=True,
                message=f"Deleted '{candidate.name}'.",
                data={"path": str(candidate)},
            )
        except OSError as exc:
            return ActionResult(success=False, message=f"Could not delete '{candidate.name}': {exc}")
