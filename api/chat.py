"""Vercel serverless Groq chat endpoint for JARVIS web/mobile client."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler

DEFAULT_SYSTEM_PROMPT = (
    "You are JARVIS, a concise, intelligent personal AI assistant. Answer clearly and "
    "directly in 1 to 2 short sentences unless detailed explanation is explicitly asked. "
    "Do not include raw URLs or markdown clutter unless needed."
)


class handler(BaseHTTPRequestHandler):  # noqa: N801
    def _send_json(self, status_code: int, payload: dict) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Groq-Key")
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw_body = self.rfile.read(length) if length > 0 else b"{}"
            data = json.loads(raw_body.decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": "Invalid JSON request body."})
            return

        env_key = (os.environ.get("GROQ_API_KEY") or "").strip()
        header_key = (self.headers.get("X-Groq-Key") or "").strip()
        api_key = env_key if (env_key and env_key != "your_groq_api_key") else header_key
        if not api_key:
            self._send_json(
                401,
                {
                    "error": (
                        "Groq API key is not configured on the server. "
                        "Add GROQ_API_KEY in Vercel Environment Variables or enter your key in Web Settings."
                    )
                },
            )
            return

        model = str(data.get("model") or os.environ.get("GROQ_MODEL") or "openai/gpt-oss-20b").strip()
        temperature = float(data.get("temperature", 0.7))
        max_tokens = int(data.get("max_tokens", 512))
        history = data.get("messages") or []
        memories = data.get("memories") or []

        sys_parts = [DEFAULT_SYSTEM_PROMPT]
        if memories:
            mem_lines = [f"- {str(m)}" for m in memories[:12]]
            sys_parts.append("Saved user memories:\n" + "\n".join(mem_lines))

        payload_messages = [{"role": "system", "content": "\n\n".join(sys_parts)}]
        for msg in history[-14:]:
            role = msg.get("role")
            content = str(msg.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                payload_messages.append({"role": role, "content": content})

        req_body = json.dumps(
            {
                "model": model,
                "messages": payload_messages,
                "temperature": max(0.0, min(2.0, temperature)),
                "max_tokens": max(64, min(4096, max_tokens)),
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            "https://api.groq.com/openai/v1/chat/completions",
            data=req_body,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "JARVIS-AI-Web/1.0",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                resp_json = json.loads(resp.read().decode("utf-8"))
            choices = resp_json.get("choices") or []
            reply = (
                (choices[0].get("message") or {}).get("content", "").strip()
                if choices
                else ""
            )
            if not reply:
                reply = "I received an empty response. Please try rephrasing."
            self._send_json(
                200,
                {
                    "reply": reply,
                    "model": resp_json.get("model", model),
                },
            )
        except urllib.error.HTTPError as exc:
            try:
                err_payload = json.loads(exc.read().decode("utf-8"))
                err_msg = (err_payload.get("error") or {}).get("message") or str(exc)
            except Exception:
                err_msg = str(exc)
            self._send_json(exc.code, {"error": f"Groq API error: {err_msg}"})
        except Exception as exc:
            self._send_json(502, {"error": f"Failed to reach Groq API: {exc}"})
