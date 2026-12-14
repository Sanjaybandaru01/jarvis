"""Vercel serverless health check endpoint."""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler


class handler(BaseHTTPRequestHandler):  # noqa: N801
    def do_GET(self) -> None:  # noqa: N802
        api_key = (os.environ.get("GROQ_API_KEY") or "").strip()
        model = (os.environ.get("GROQ_MODEL") or "openai/gpt-oss-20b").strip()
        payload = {
            "status": "online",
            "groq_configured": bool(api_key and api_key != "your_groq_api_key"),
            "default_model": model,
        }
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
