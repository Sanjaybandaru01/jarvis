"""Safe web browser control, free web search, and Wikipedia lookup for JARVIS AI."""

from __future__ import annotations

import logging
import urllib.parse
import webbrowser
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import wikipedia

from automation.app_launcher import ActionResult

logger = logging.getLogger(__name__)

KNOWN_WEBSITES: dict[str, str] = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "youtube music": "https://music.youtube.com",
    "github": "https://github.com",
    "wikipedia": "https://www.wikipedia.org",
    "gmail": "https://mail.google.com",
    "linkedin": "https://www.linkedin.com",
    "chatgpt": "https://chatgpt.com",
    "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com",
    "netflix": "https://www.netflix.com",
    "amazon": "https://www.amazon.in",
    "google maps": "https://maps.google.com",
    "maps": "https://maps.google.com",
    "reddit": "https://www.reddit.com",
    "stackoverflow": "https://stackoverflow.com",
    "stack overflow": "https://stackoverflow.com",
    "groq": "https://console.groq.com",
}


@dataclass
class SearchResultItem:
    """Single web search result with verified URL."""

    title: str
    url: str
    snippet: str


class BrowserController:
    """Handles safe URL opening, DuckDuckGo web search, and Wikipedia queries."""

    @staticmethod
    def normalize_url(raw_url: str) -> str:
        """Validate and normalize a URL to http/https."""
        candidate = (raw_url or "").strip()
        if not candidate:
            raise ValueError("URL cannot be empty.")

        lowered = candidate.lower()
        if lowered in KNOWN_WEBSITES:
            return KNOWN_WEBSITES[lowered]

        if "://" not in candidate:
            candidate = "https://" + candidate

        parsed = urlparse(candidate)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"Unsupported or invalid URL: '{raw_url}'. Only http/https URLs are allowed.")
        return candidate

    @staticmethod
    def _friendly_site_name(url: str) -> str:
        parsed = urlparse(url)
        host = (parsed.netloc or "").lower().removeprefix("www.")
        for key in KNOWN_WEBSITES:
            if key in host:
                return key.capitalize()
        return host or url

    def open_website(self, target: str) -> ActionResult:
        """Open a validated URL or known website in the default browser."""
        try:
            url = self.normalize_url(target)
        except ValueError as exc:
            return ActionResult(success=False, message=str(exc))

        try:
            opened = webbrowser.open(url)
            if not opened:
                return ActionResult(
                    success=False,
                    message=f"Could not launch the web browser for {self._friendly_site_name(url)}.",
                )
            logger.info("Opened URL in default browser: %s", url)
            return ActionResult(
                success=True,
                message=f"Opening {self._friendly_site_name(url)}.",
                data={"url": url},
            )
        except Exception as exc:
            logger.error("Failed to open URL %s: %s", url, exc)
            return ActionResult(success=False, message=f"Failed to open {self._friendly_site_name(url)}: {exc}")

    def open_google_search(self, query: str) -> ActionResult:
        """Open a Google search in the user's browser."""
        clean = (query or "").strip()
        if not clean:
            return self.open_website("https://www.google.com")
        encoded = urllib.parse.quote_plus(clean)
        url = f"https://www.google.com/search?q={encoded}"
        return self.open_website(url)

    def search_nearby(self, place_query: str) -> ActionResult:
        """Open Google Maps search for nearby places or directions."""
        clean = (place_query or "").strip()
        if not clean:
            return self.open_website("https://maps.google.com")
        url = f"https://www.google.com/maps/search/{urllib.parse.quote_plus(clean)}"
        webbrowser.open(url)
        return ActionResult(success=True, message=f"Searching Google Maps for {clean}.", data={"url": url})

    def search_amazon(self, product: str) -> ActionResult:
        """Open Amazon search for a product."""
        clean = (product or "").strip()
        if not clean:
            return self.open_website("amazon")
        url = f"https://www.amazon.in/s?k={urllib.parse.quote_plus(clean)}"
        webbrowser.open(url)
        return ActionResult(success=True, message=f"Searching Amazon for {clean}.", data={"url": url})

    def search_web(self, query: str, max_results: int = 5) -> ActionResult:
        """Perform a free live web search via DuckDuckGo (`ddgs`) with browser fallback."""
        clean = (query or "").strip()
        if not clean:
            return ActionResult(success=False, message="Search query cannot be empty.")

        try:
            from ddgs import DDGS

            raw_results: list[dict[str, Any]] = []
            with DDGS() as ddgs:
                raw_results = list(ddgs.text(clean, max_results=max_results))

            items: list[dict[str, str]] = []
            for item in raw_results:
                title = str(item.get("title") or "Untitled").strip()
                href = str(item.get("href") or item.get("link") or "").strip()
                body = str(item.get("body") or item.get("snippet") or "").strip()
                if href:
                    items.append({"title": title, "url": href, "snippet": body})

            if not items:
                fallback_url = f"https://www.google.com/search?q={urllib.parse.quote_plus(clean)}"
                return ActionResult(
                    success=True,
                    message=f"No direct search snippets were returned for '{clean}'. You can open the search in your browser.",
                    data={
                        "query": clean,
                        "results": [],
                        "fallback_url": fallback_url,
                    },
                )

            summary_lines = [f"Web search results for '{clean}':"]
            for idx, r in enumerate(items, start=1):
                summary_lines.append(f"{idx}. {r['title']} — {r['snippet']}\n   Source: {r['url']}")

            return ActionResult(
                success=True,
                message="\n".join(summary_lines),
                data={
                    "query": clean,
                    "results": items,
                    "fallback_url": f"https://www.google.com/search?q={urllib.parse.quote_plus(clean)}",
                },
            )
        except Exception as exc:
            logger.warning("Web search failed for '%s': %s", clean, exc)
            fallback_url = f"https://www.google.com/search?q={urllib.parse.quote_plus(clean)}"
            return ActionResult(
                success=False,
                message=(
                    f"Live web search failed ({exc}). "
                    f"You can still open Google Search in your browser: {fallback_url}"
                ),
                data={"query": clean, "results": [], "fallback_url": fallback_url},
            )

    def search_wikipedia(self, query: str, sentences: int = 3) -> ActionResult:
        """Query Wikipedia and return a concise summary with the page URL."""
        clean = (query or "").strip()
        if not clean:
            return ActionResult(success=False, message="Please provide a topic to search on Wikipedia.")

        try:
            wikipedia.set_lang("en")
            page = wikipedia.page(clean, auto_suggest=True)
            summary = wikipedia.summary(page.title, sentences=sentences, auto_suggest=False)
            return ActionResult(
                success=True,
                message=f"According to Wikipedia ({page.title}):\n{summary}\n\nSource: {page.url}",
                data={"title": page.title, "summary": summary, "url": page.url},
            )
        except wikipedia.DisambiguationError as exc:
            options = exc.options[:5]
            if options:
                try:
                    page = wikipedia.page(options[0], auto_suggest=False)
                    summary = wikipedia.summary(page.title, sentences=sentences, auto_suggest=False)
                    others = ", ".join(options[1:])
                    msg = f"Wikipedia ({page.title}):\n{summary}\n\nSource: {page.url}"
                    if others:
                        msg += f"\nRelated topics: {others}"
                    return ActionResult(
                        success=True,
                        message=msg,
                        data={"title": page.title, "summary": summary, "url": page.url},
                    )
                except Exception:
                    pass
            return ActionResult(
                success=False,
                message=f"'{clean}' matches multiple Wikipedia topics: {', '.join(options)}.",
            )
        except wikipedia.PageError:
            return ActionResult(
                success=False,
                message=f"I could not find a Wikipedia article matching '{clean}'.",
            )
        except Exception as exc:
            logger.warning("Wikipedia lookup error for '%s': %s", clean, exc)
            return ActionResult(
                success=False,
                message=f"Wikipedia lookup failed: {exc}",
            )
