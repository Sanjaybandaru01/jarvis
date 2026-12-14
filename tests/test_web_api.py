"""Tests for Vercel web assets, desktop download ZIP hygiene, and serverless APIs."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from core.config import BASE_DIR


def test_desktop_download_zip_has_no_secrets_and_has_installer() -> None:
    zip_path = BASE_DIR / "public" / "downloads" / "JARVIS_AI_Desktop.zip"
    assert zip_path.is_file()

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())

    assert "JARVIS_AI/jarvis_desktop.py" in names
    assert "JARVIS_AI/requirements-desktop.txt" in names
    assert "JARVIS_AI/install_and_run.bat" in names
    assert "JARVIS_AI/run_jarvis.bat" in names
    assert "JARVIS_AI/.env.example" in names
    # Root main.py must not exist (it collides with Vercel Python entrypoint auto-detection)
    assert not (BASE_DIR / "main.py").exists()
    assert (BASE_DIR / "jarvis_desktop.py").is_file()
    # Never ship live .env secrets or SQLite DB inside public downloads
    assert "JARVIS_AI/.env" not in names
    assert not any(n.endswith(".db") for n in names)


def test_vercel_config_and_public_files_exist() -> None:
    assert (BASE_DIR / "vercel.json").is_file()
    assert (BASE_DIR / "public" / "index.html").is_file()
    assert (BASE_DIR / "public" / "app.js").is_file()
    assert (BASE_DIR / "public" / "styles.css").is_file()
    assert (BASE_DIR / "public" / "manifest.json").is_file()
    assert (BASE_DIR / "api" / "chat.py").is_file()
    assert (BASE_DIR / "api" / "health.py").is_file()
    assert (BASE_DIR / "api" / "search.py").is_file()

    html = (BASE_DIR / "public" / "index.html").read_text(encoding="utf-8")
    assert "JARVIS_AI_Desktop.zip" in html
    assert "enable-jarvis-btn" in html
    vercel_cfg = json.loads((BASE_DIR / "vercel.json").read_text(encoding="utf-8"))
    assert vercel_cfg["version"] == 2
