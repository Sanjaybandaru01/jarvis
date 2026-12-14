"""Vercel serverless Wikipedia / Weather / YouTube helper endpoint."""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler


def _fetch_json(url: str, timeout: float = 8.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "JARVIS-AI-Web/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class handler(BaseHTTPRequestHandler):  # noqa: N801
    def _send_json(self, status_code: int, payload: dict) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        mode = (params.get("mode", ["wiki"])[0] or "wiki").lower()
        q = (params.get("q", [""])[0] or "").strip()

        if mode == "weather":
            try:
                city = q
                if city:
                    geo = _fetch_json(
                        "https://geocoding-api.open-meteo.com/v1/search?count=1&name="
                        + urllib.parse.quote(city)
                    )
                    res = (geo.get("results") or [None])[0]
                    if not res:
                        self._send_json(404, {"error": f"Location '{city}' not found."})
                        return
                    lat, lon, place = res["latitude"], res["longitude"], res.get("name", city)
                else:
                    # Fallback Hyderabad/auto coordinates if no city given
                    lat, lon, place = 17.385, 78.4867, "your region"
                    try:
                        ip = self.headers.get("x-forwarded-for", "").split(",")[0].strip()
                        loc_url = f"https://ipapi.co/{ip}/json/" if ip else "https://ipapi.co/json/"
                        loc = _fetch_json(loc_url, timeout=4.0)
                        if "latitude" in loc and "longitude" in loc:
                            lat, lon = loc["latitude"], loc["longitude"]
                            place = loc.get("city") or loc.get("region") or place
                    except Exception:
                        pass

                wx = _fetch_json(
                    f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
                    "&current=temperature_2m,relative_humidity_2m,weather_code&timezone=auto"
                )
                curr = wx.get("current") or {}
                temp = curr.get("temperature_2m", "?")
                hum = curr.get("relative_humidity_2m", "?")
                self._send_json(
                    200,
                    {
                        "reply": f"Weather in {place}: {temp}°C with {hum}% humidity.",
                        "place": place,
                        "temp": temp,
                        "humidity": hum,
                    },
                )
            except Exception as exc:
                self._send_json(502, {"error": f"Weather unavailable: {exc}"})
            return

        if mode == "youtube" and q:
            try:
                url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q)
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=6.0) as resp:
                    html = resp.read().decode("utf-8", errors="ignore")
                ids = re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', html)
                watch_url = f"https://www.youtube.com/watch?v={ids[0]}" if ids else url
                self._send_json(200, {"url": watch_url, "reply": f"Opening {q} on YouTube."})
            except Exception:
                self._send_json(
                    200,
                    {
                        "url": "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q),
                        "reply": f"Searching YouTube for {q}.",
                    },
                )
            return

        if not q:
            self._send_json(400, {"error": "Query parameter 'q' is required."})
            return

        try:
            wiki_url = "https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(
                q.replace(" ", "_")
            )
            data = _fetch_json(wiki_url)
            extract = (data.get("extract") or "").strip()
            page_url = ((data.get("content_urls") or {}).get("desktop") or {}).get("page", "")
            self._send_json(
                200,
                {
                    "title": data.get("title", q),
                    "reply": extract or f"No summary found for {q}.",
                    "url": page_url,
                },
            )
        except Exception as exc:
            self._send_json(404, {"error": f"Could not fetch Wikipedia summary: {exc}"})
