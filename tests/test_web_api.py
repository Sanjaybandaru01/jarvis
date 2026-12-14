"""Tests for Vercel web assets, desktop download ZIP hygiene, and serverless APIs."""

from __future__ import annotations

import http.server
import json
import threading
import tomllib
import urllib.error
import urllib.request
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
    assert (BASE_DIR / "api" / "index.py").is_file()
    assert (BASE_DIR / "api" / "search.py").is_file()
    assert (BASE_DIR / "pyproject.toml").is_file()

    pyproject = tomllib.loads((BASE_DIR / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["tool"]["vercel"]["entrypoint"] == "api.index:handler"
    assert pyproject["project"]["dependencies"] == []

    html = (BASE_DIR / "public" / "index.html").read_text(encoding="utf-8")
    assert "JARVIS_AI_Desktop.zip" in html
    assert "enable-jarvis-btn" in html
    vercel_cfg = json.loads((BASE_DIR / "vercel.json").read_text(encoding="utf-8"))
    assert vercel_cfg["version"] == 2


def test_unified_entrypoint_preserves_all_api_and_static_routes(monkeypatch) -> None:
    import api.index as api_index

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-20b")

    class QuietHandler(api_index.handler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health") as resp:
            assert resp.status == 200
            health_unset = json.loads(resp.read().decode("utf-8"))
            assert health_unset == {
                "status": "online",
                "groq_configured": False,
                "default_model": "openai/gpt-oss-20b",
            }

        monkeypatch.setenv("GROQ_API_KEY", "gsk_test_value_123")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health") as resp:
            health_set = json.loads(resp.read().decode("utf-8"))
            assert health_set["groq_configured"] is True

        monkeypatch.delenv("GROQ_API_KEY", raising=False)
        req_opt = urllib.request.Request(f"http://127.0.0.1:{port}/api/chat", method="OPTIONS")
        with urllib.request.urlopen(req_opt) as resp:
            assert resp.status == 204
            assert resp.headers.get("Access-Control-Allow-Origin") == "*"

        req_post = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/chat",
            data=json.dumps({"messages": [{"role": "user", "content": "hi"}]}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req_post)
            raise AssertionError("Expected 401 when GROQ_API_KEY is unset")
        except urllib.error.HTTPError as exc:
            assert exc.code == 401
            err_body = json.loads(exc.read().decode("utf-8"))
            assert "GROQ_API_KEY" in err_body["error"]

        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/chat")
            raise AssertionError("Expected 405 for GET /api/chat")
        except urllib.error.HTTPError as exc:
            assert exc.code == 405

        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/search")
            raise AssertionError("Expected 400 when 'q' is missing")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
            assert "JARVIS_AI_Desktop.zip" in html

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/downloads/JARVIS_AI_Desktop.zip") as resp:
            assert resp.status == 200
            assert "attachment" in (resp.headers.get("Content-Disposition") or "")
            assert len(resp.read()) > 1000
    finally:
        server.shutdown()
        server.server_close()
