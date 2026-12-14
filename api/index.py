"""Unified Vercel Python entrypoint preserving /api/chat, /api/health, and /api/search."""

from __future__ import annotations

import json
import mimetypes
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from api import chat as chat_api
from api import health as health_api
from api import search as search_api

_PUBLIC_DIR = (_ROOT / "public").resolve()
_API_ROUTES: dict[str, type[BaseHTTPRequestHandler]] = {
    "/api/chat": chat_api.handler,
    "/api/health": health_api.handler,
    "/api/search": search_api.handler,
}

_EXTRA_MIME_TYPES = {
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".zip": "application/zip",
}


class handler(BaseHTTPRequestHandler):  # noqa: N801
    """Single Vercel Python entrypoint dispatching all JARVIS API routes cleanly."""

    def _normalized_path(self) -> str:
        raw_path = urllib.parse.urlparse(self.path).path or "/"
        if raw_path != "/":
            raw_path = raw_path.rstrip("/") or "/"
        return raw_path

    def _send_json(self, status_code: int, payload: dict) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _dispatch_api(self, route_cls: type[BaseHTTPRequestHandler], method_name: str, path: str) -> None:
        delegate = route_cls.__new__(route_cls)
        delegate.__dict__.update(self.__dict__)
        delegate.log_message = self.log_message
        method = getattr(delegate, method_name, None)
        if method is None:
            self._send_json(405, {"error": f"Method {self.command} is not allowed on {path}."})
            return
        method()
        self.close_connection = delegate.close_connection

    def _serve_static(self, path: str, head_only: bool = False) -> bool:
        rel = "index.html" if path == "/" else path.lstrip("/")
        try:
            target = (_PUBLIC_DIR / rel).resolve()
        except Exception:
            return False

        if not target.is_relative_to(_PUBLIC_DIR) or not target.is_file():
            return False

        ext = target.suffix.lower()
        content_type = _EXTRA_MIME_TYPES.get(ext) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        data = b"" if head_only else target.read_bytes()
        size = target.stat().st_size if head_only else len(data)

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        if path.startswith("/downloads/"):
            self.send_header("Content-Disposition", f'attachment; filename="{target.name}"')
        self.end_headers()
        if not head_only:
            self.wfile.write(data)
        return True

    def do_OPTIONS(self) -> None:  # noqa: N802
        path = self._normalized_path()
        route_cls = _API_ROUTES.get(path)
        if route_cls is not None and hasattr(route_cls, "do_OPTIONS"):
            self._dispatch_api(route_cls, "do_OPTIONS", path)
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Groq-Key")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        path = self._normalized_path()
        if path == "/api":
            self._send_json(200, {"status": "online", "endpoints": sorted(_API_ROUTES.keys())})
            return
        route_cls = _API_ROUTES.get(path)
        if route_cls is not None:
            self._dispatch_api(route_cls, "do_GET", path)
            return
        if path.startswith("/api/"):
            self._send_json(404, {"error": f"Unknown API endpoint: {path}"})
            return
        if self._serve_static(path, head_only=False):
            return
        self._send_json(404, {"error": f"Not found: {path}"})

    def do_HEAD(self) -> None:  # noqa: N802
        path = self._normalized_path()
        if path == "/api" or path in _API_ROUTES or path.startswith("/api/"):
            self.send_response(200 if (path == "/api" or path in _API_ROUTES) else 404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            return
        if self._serve_static(path, head_only=True):
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        path = self._normalized_path()
        route_cls = _API_ROUTES.get(path)
        if route_cls is not None:
            self._dispatch_api(route_cls, "do_POST", path)
            return
        if path.startswith("/api/"):
            self._send_json(404, {"error": f"Unknown API endpoint: {path}"})
            return
        self._send_json(405, {"error": f"Method POST is not allowed on {path}."})
