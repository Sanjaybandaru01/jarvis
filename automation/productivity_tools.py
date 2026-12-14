"""Weather, advanced file ops, network diagnostics, timers, and finance utilities."""

from __future__ import annotations

import ctypes
import hashlib
import logging
import os
import random
import shutil
import socket
import tempfile
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil
import requests

from automation.app_launcher import ActionResult
from automation.file_manager import SafeFileManager
from core.event_manager import EventManager

logger = logging.getLogger(__name__)

WMO_WEATHER_CODES: dict[int, str] = {
    0: "clear sky",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "foggy",
    48: "rime fog",
    51: "light drizzle",
    53: "moderate drizzle",
    55: "dense drizzle",
    61: "light rain",
    63: "moderate rain",
    65: "heavy rain",
    71: "light snow",
    73: "moderate snow",
    75: "heavy snow",
    80: "rain showers",
    81: "moderate rain showers",
    82: "heavy rain showers",
    95: "thunderstorm",
}

JOKES = [
    "Why do programmers prefer dark mode? Because light attracts bugs.",
    "Why did the developer go broke? Because he used up all his cache.",
    "There are only 10 kinds of people in the world: those who understand binary, and those who don't.",
    "A SQL query walks into a bar, walks up to two tables, and asks: Can I join you?",
]

INTERESTING_FACTS = [
    "Octopuses have three hearts, nine brains, and blue copper-based blood.",
    "Honey never spoils; edible honey has been found in ancient Egyptian tombs over 3,000 years old.",
    "A day on Venus is longer than a year on Venus because it rotates very slowly.",
    "Bananas are botanically berries, while strawberries are not.",
]


class ProductivityTools:
    """Provides weather, timers, file utilities, system network checks, and calculators."""

    def __init__(self, file_manager: SafeFileManager, events: EventManager | None = None) -> None:
        self.file_manager = file_manager
        self.events = events
        self._timers: list[threading.Timer] = []

    # ------------------------------------------------------------------
    # Timers & Study/Pomodoro Sessions
    # ------------------------------------------------------------------
    def start_timer(self, seconds: int, label: str = "Timer") -> ActionResult:
        secs = max(1, int(seconds))
        clean_label = (label or "Timer").strip()

        def _on_fire() -> None:
            if self.events:
                self.events.emit(
                    "reminder_due",
                    {"id": 0, "title": f"{clean_label} finished!", "remind_at": datetime.now().isoformat()},
                )

        timer = threading.Timer(secs, _on_fire)
        timer.daemon = True
        timer.start()
        self._timers.append(timer)

        if secs >= 3600:
            hrs = round(secs / 3600, 1)
            human = f"{hrs} hour(s)"
        elif secs >= 60:
            mins = round(secs / 60)
            human = f"{mins} minute(s)"
        else:
            human = f"{secs} second(s)"
        return ActionResult(success=True, message=f"Started {clean_label} for {human}.")

    # ------------------------------------------------------------------
    # Free Live Weather & 7-Day Forecast (Open-Meteo)
    # ------------------------------------------------------------------
    def get_weather(self, city: str = "", mode: str = "today") -> ActionResult:
        try:
            lat: float | None = None
            lon: float | None = None
            place_name = city.strip()

            if place_name:
                geo = requests.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": place_name, "count": 1},
                    timeout=6.0,
                ).json()
                results = geo.get("results") or []
                if not results:
                    return ActionResult(success=False, message=f"Could not find weather location '{place_name}'.")
                lat = float(results[0]["latitude"])
                lon = float(results[0]["longitude"])
                place_name = results[0].get("name", place_name)
            else:
                loc = requests.get("https://ipapi.co/json/", timeout=6.0).json()
                lat = float(loc["latitude"])
                lon = float(loc["longitude"])
                place_name = str(loc.get("city") or loc.get("region") or "your area")

            wx = requests.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,weather_code",
                    "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
                    "timezone": "auto",
                    "forecast_days": 7,
                },
                timeout=8.0,
            ).json()

            curr = wx.get("current", {})
            daily = wx.get("daily", {})
            temp = curr.get("temperature_2m", "?")
            hum = curr.get("relative_humidity_2m", "?")
            cond = WMO_WEATHER_CODES.get(int(curr.get("weather_code", 0)), "clear")

            if mode == "temperature":
                return ActionResult(success=True, message=f"The current temperature in {place_name} is {temp}°C.")
            if mode == "humidity":
                return ActionResult(success=True, message=f"Current humidity in {place_name} is {hum}%.")
            if mode == "rain":
                probs = daily.get("precipitation_probability_max") or [0]
                return ActionResult(
                    success=True,
                    message=f"Chance of rain today in {place_name} is {probs[0]}%, currently {cond}.",
                )
            if mode == "tomorrow":
                hi = (daily.get("temperature_2m_max") or ["?", "?"])[1]
                lo = (daily.get("temperature_2m_min") or ["?", "?"])[1]
                code = (daily.get("weather_code") or [0, 0])[1]
                t_cond = WMO_WEATHER_CODES.get(int(code), "clear")
                return ActionResult(
                    success=True,
                    message=f"Tomorrow in {place_name}: {t_cond}, high {hi}°C, low {lo}°C.",
                )
            if mode == "forecast":
                dates = daily.get("time") or []
                his = daily.get("temperature_2m_max") or []
                los = daily.get("temperature_2m_min") or []
                codes = daily.get("weather_code") or []
                parts = [f"7-day forecast for {place_name}:"]
                for i in range(min(7, len(dates))):
                    c = WMO_WEATHER_CODES.get(int(codes[i]), "clear")
                    parts.append(f"{dates[i]}: {c}, {los[i]} to {his[i]}°C")
                return ActionResult(success=True, message="\n".join(parts))

            return ActionResult(
                success=True,
                message=f"Weather in {place_name}: {cond}, {temp}°C, humidity {hum}%.",
            )
        except Exception as exc:
            logger.warning("Weather lookup failed: %s", exc)
            return ActionResult(
                success=False,
                message="Unable to fetch live weather right now. Check your internet connection.",
            )

    # ------------------------------------------------------------------
    # Advanced File & Folder Operations
    # ------------------------------------------------------------------
    def create_folder(self, name: str, root_hint: str = "desktop") -> ActionResult:
        clean = (name or "New Folder").strip().strip('"')
        root_dir = self.file_manager.resolve_folder(root_hint) or (Path.home() / "Desktop")
        target = root_dir / clean
        target.mkdir(parents=True, exist_ok=True)
        return ActionResult(
            success=True,
            message=f"Created folder '{clean}' in {root_dir.name}.",
            data={"path": str(target)},
        )

    def create_text_file(self, name: str, content: str = "", root_hint: str = "desktop") -> ActionResult:
        clean = (name or f"note_{datetime.now().strftime('%H%M%S')}.txt").strip().strip('"')
        if not clean.lower().endswith(".txt"):
            clean += ".txt"
        root_dir = self.file_manager.resolve_folder(root_hint) or (Path.home() / "Desktop")
        target = root_dir / clean
        target.write_text(content, encoding="utf-8")
        return ActionResult(
            success=True,
            message=f"Created text file '{clean}' in {root_dir.name}.",
            data={"path": str(target)},
        )

    def find_latest_download(self, open_it: bool = False) -> ActionResult:
        downloads = Path.home() / "Downloads"
        if not downloads.exists():
            return ActionResult(success=False, message="Downloads folder not found.")
        files = [p for p in downloads.iterdir() if p.is_file()]
        if not files:
            return ActionResult(success=True, message="Your Downloads folder is empty.")
        latest = max(files, key=lambda p: p.stat().st_mtime)
        if open_it:
            return self.file_manager.open_file(str(latest))
        return ActionResult(
            success=True,
            message=f"Your latest downloaded file is {latest.name}.",
            data={"path": str(latest)},
        )

    def get_recent_files(self, limit: int = 8) -> ActionResult:
        known = self.file_manager.get_known_folders()
        items: list[tuple[float, Path]] = []
        for key in ("desktop", "downloads", "documents"):
            folder = known.get(key)
            if not folder:
                continue
            try:
                for p in folder.iterdir():
                    if p.is_file():
                        items.append((p.stat().st_mtime, p))
            except OSError:
                continue
        if not items:
            return ActionResult(success=True, message="No recent files found.")
        items.sort(key=lambda x: x[0], reverse=True)
        names = [p.name for _, p in items[:limit]]
        return ActionResult(
            success=True,
            message="Recent files: " + ", ".join(names),
            data={"files": [str(p) for _, p in items[:limit]]},
        )

    def find_large_files(self, min_mb: float = 100.0, limit: int = 10) -> ActionResult:
        min_bytes = int(min_mb * 1024 * 1024)
        known = self.file_manager.get_known_folders()
        found: list[tuple[int, Path]] = []
        for key in ("downloads", "desktop", "documents", "videos"):
            root_dir = known.get(key)
            if not root_dir:
                continue
            for root, dirs, files in os.walk(root_dir):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in (".venv", "node_modules")]
                for fname in files:
                    p = Path(root) / fname
                    try:
                        sz = p.stat().st_size
                        if sz >= min_bytes:
                            found.append((sz, p))
                    except OSError:
                        continue
        if not found:
            return ActionResult(success=True, message=f"No files larger than {int(min_mb)} MB were found.")
        found.sort(key=lambda x: x[0], reverse=True)
        lines = [f"{p.name} ({round(sz / (1024 * 1024), 1)} MB)" for sz, p in found[:limit]]
        return ActionResult(
            success=True,
            message=f"Found {len(found)} large file(s): " + "; ".join(lines),
            data={"files": [str(p) for _, p in found[:limit]]},
        )

    def compress_folder(self, folder_query: str) -> ActionResult:
        folder = self.file_manager.resolve_folder(folder_query)
        if folder is None:
            return ActionResult(success=False, message=f"Could not find folder '{folder_query}'.")
        archive_base = str(folder.parent / f"{folder.name}_archive")
        zip_path = shutil.make_archive(archive_base, "zip", root_dir=str(folder))
        return ActionResult(
            success=True,
            message=f"Compressed {folder.name} into {Path(zip_path).name}.",
            data={"path": zip_path},
        )

    def backup_folder(self, folder_query: str) -> ActionResult:
        folder = self.file_manager.resolve_folder(folder_query)
        if folder is None:
            return ActionResult(success=False, message=f"Could not find folder '{folder_query}'.")
        backup_dir = Path.home() / "Documents" / "JARVIS_Backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        archive_base = str(backup_dir / f"{folder.name}_backup_{stamp}")
        zip_path = shutil.make_archive(archive_base, "zip", root_dir=str(folder))
        return ActionResult(
            success=True,
            message=f"Backed up {folder.name} to {Path(zip_path).name}.",
            data={"path": zip_path},
        )

    def extract_zip(self, zip_query: str) -> ActionResult:
        res = self.file_manager.open_file_smart(zip_query) if not Path(zip_query).exists() else None
        zip_path = Path(zip_query) if Path(zip_query).is_file() else (Path(res.data["path"]) if res and res.data else None)
        if zip_path is None or not zip_path.exists() or zip_path.suffix.lower() != ".zip":
            return ActionResult(success=False, message=f"Could not find ZIP file '{zip_query}'.")
        out_dir = zip_path.parent / zip_path.stem
        out_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(out_dir)
        return ActionResult(
            success=True,
            message=f"Extracted {zip_path.name} into {out_dir.name}.",
            data={"path": str(out_dir)},
        )

    def organize_downloads(self) -> ActionResult:
        downloads = Path.home() / "Downloads"
        if not downloads.exists():
            return ActionResult(success=False, message="Downloads folder not found.")
        ext_map = {
            "Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"},
            "Documents": {".pdf", ".docx", ".doc", ".txt", ".xlsx", ".csv", ".pptx", ".md"},
            "Videos": {".mp4", ".mkv", ".mov", ".avi", ".webm"},
            "Audio": {".mp3", ".wav", ".flac", ".m4a", ".aac"},
            "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
            "Installers": {".exe", ".msi"},
        }
        moved = 0
        for item in list(downloads.iterdir()):
            if not item.is_file():
                continue
            ext = item.suffix.lower()
            dest_cat = "Other"
            for cat, exts in ext_map.items():
                if ext in exts:
                    dest_cat = cat
                    break
            dest_dir = downloads / dest_cat
            dest_dir.mkdir(exist_ok=True)
            target = dest_dir / item.name
            if not target.exists():
                shutil.move(str(item), str(target))
                moved += 1
        return ActionResult(success=True, message=f"Organized {moved} file(s) in Downloads.")

    def find_duplicates(self, folder_query: str = "downloads") -> ActionResult:
        folder = self.file_manager.resolve_folder(folder_query)
        if folder is None:
            return ActionResult(success=False, message=f"Folder '{folder_query}' not found.")
        by_size: dict[int, list[Path]] = {}
        for p in folder.iterdir():
            if p.is_file():
                by_size.setdefault(p.stat().st_size, []).append(p)
        dups: list[str] = []
        for sz, paths in by_size.items():
            if len(paths) < 2:
                continue
            hashes: dict[str, Path] = {}
            for p in paths:
                h = hashlib.md5(p.read_bytes()[:65536]).hexdigest()
                if h in hashes:
                    dups.append(f"{p.name} (duplicate of {hashes[h].name})")
                else:
                    hashes[h] = p
        if not dups:
            return ActionResult(success=True, message=f"No duplicate files found in {folder.name}.")
        return ActionResult(
            success=True,
            message=f"Found {len(dups)} duplicate(s): " + ", ".join(dups[:8]),
        )

    def read_pdf(self, query: str) -> ActionResult:
        from pypdf import PdfReader

        res = self.file_manager.open_file_smart(query) if not Path(query).is_file() else ActionResult(True, "", {"path": query})
        # Find path without opening in viewer if possible
        known = self.file_manager.get_known_folders()
        pdf_path: Path | None = Path(query) if Path(query).is_file() else None
        if pdf_path is None:
            ql = query.lower()
            for k in ("desktop", "downloads", "documents"):
                rd = known.get(k)
                if rd:
                    for p in rd.rglob("*.pdf"):
                        if ql in p.name.lower():
                            pdf_path = p
                            break
                if pdf_path:
                    break
        if pdf_path is None or not pdf_path.exists():
            return ActionResult(success=False, message=f"Could not find PDF matching '{query}'.")
        reader = PdfReader(str(pdf_path))
        text_parts = [(page.extract_text() or "").strip() for page in reader.pages[:2]]
        excerpt = " ".join(t for t in text_parts if t)[:600].strip()
        if not excerpt:
            return ActionResult(success=True, message=f"Opened {pdf_path.name}, but it contains no selectable text.")
        return ActionResult(success=True, message=f"Excerpt from {pdf_path.name}: {excerpt}")

    @staticmethod
    def empty_recycle_bin() -> ActionResult:
        if os.name != "nt":
            return ActionResult(success=False, message="Only supported on Windows.")
        # SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND
        res = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x0007)
        if res == 0:
            return ActionResult(success=True, message="Recycle Bin emptied.")
        return ActionResult(success=True, message="Recycle Bin is already empty.")

    @staticmethod
    def clear_temp_files() -> ActionResult:
        temp_dir = Path(tempfile.gettempdir())
        removed = 0
        for item in temp_dir.iterdir():
            try:
                if item.is_file():
                    item.unlink()
                    removed += 1
            except OSError:
                continue
        return ActionResult(success=True, message=f"Cleared {removed} temporary file(s).")

    # ------------------------------------------------------------------
    # Network & System Diagnostics
    # ------------------------------------------------------------------
    @staticmethod
    def check_internet() -> ActionResult:
        start = time.perf_counter()
        try:
            socket.create_connection(("1.1.1.1", 53), timeout=3.0).close()
            latency_ms = int((time.perf_counter() - start) * 1000)
            return ActionResult(success=True, message=f"Internet is connected ({latency_ms} ms response).")
        except OSError:
            return ActionResult(success=False, message="No active internet connection detected.")

    @staticmethod
    def get_running_apps(limit: int = 12) -> ActionResult:
        names: list[str] = []
        seen: set[str] = set()
        for proc in psutil.process_iter(["name"]):
            try:
                name = str(proc.info.get("name") or "")
                low = name.lower()
                if name and low not in seen and low not in ("svchost.exe", "system", "registry", "idle"):
                    seen.add(low)
                    names.append(name.removesuffix(".exe"))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            if len(names) >= limit:
                break
        return ActionResult(success=True, message="Running processes include: " + ", ".join(names))

    @staticmethod
    def get_active_connections() -> ActionResult:
        try:
            conns = [c for c in psutil.net_connections(kind="inet") if c.status == "ESTABLISHED"]
            return ActionResult(
                success=True,
                message=f"There are currently {len(conns)} established network connections.",
            )
        except Exception as exc:
            return ActionResult(success=False, message=f"Could not read network connections: {exc}")

    @staticmethod
    def get_system_temperature() -> ActionResult:
        if hasattr(psutil, "sensors_temperatures"):
            temps = psutil.sensors_temperatures() or {}
            if temps:
                first_group = next(iter(temps.values()))
                if first_group:
                    return ActionResult(
                        success=True,
                        message=f"Current system temperature is {first_group[0].current}°C.",
                    )
        return ActionResult(
            success=True,
            message="Hardware temperature sensors are not exposed by Windows on this device.",
        )

    # ------------------------------------------------------------------
    # Finance & Unit Conversions
    # ------------------------------------------------------------------
    @staticmethod
    def calculate_emi(principal: float, annual_rate_pct: float, months: int) -> ActionResult:
        p = float(principal)
        n = max(1, int(months))
        r = (float(annual_rate_pct) / 12.0) / 100.0
        if r == 0:
            emi = p / n
        else:
            emi = p * r * ((1 + r) ** n) / (((1 + r) ** n) - 1)
        total = emi * n
        return ActionResult(
            success=True,
            message=f"Monthly EMI is {emi:,.2f}, total payable is {total:,.2f}.",
        )

    @staticmethod
    def convert_currency(amount: float, from_cur: str, to_cur: str) -> ActionResult:
        src = from_cur.strip().upper()
        dst = to_cur.strip().upper()
        try:
            data = requests.get(f"https://open.er-api.com/v6/latest/{src}", timeout=6.0).json()
            rates = data.get("rates") or {}
            if dst not in rates:
                return ActionResult(success=False, message=f"Currency '{dst}' is not supported.")
            converted = float(amount) * float(rates[dst])
            return ActionResult(success=True, message=f"{amount:g} {src} equals {converted:,.2f} {dst}.")
        except Exception as exc:
            return ActionResult(success=False, message=f"Currency conversion failed: {exc}")

    @staticmethod
    def convert_units(value: float, from_unit: str, to_unit: str) -> ActionResult:
        u1 = from_unit.strip().lower().rstrip("s")
        u2 = to_unit.strip().lower().rstrip("s")
        v = float(value)

        if u1 in ("c", "celsius") and u2 in ("f", "fahrenheit"):
            return ActionResult(success=True, message=f"{v:g}°C is {(v * 9 / 5) + 32:.2f}°F.")
        if u1 in ("f", "fahrenheit") and u2 in ("c", "celsius"):
            return ActionResult(success=True, message=f"{v:g}°F is {(v - 32) * 5 / 9:.2f}°C.")

        factors: dict[tuple[str, str], float] = {
            ("km", "mile"): 0.621371,
            ("kilometer", "mile"): 0.621371,
            ("mile", "km"): 1.60934,
            ("mile", "kilometer"): 1.60934,
            ("kg", "lb"): 2.20462,
            ("kg", "pound"): 2.20462,
            ("kilogram", "pound"): 2.20462,
            ("pound", "kg"): 0.453592,
            ("lb", "kg"): 0.453592,
            ("cm", "inch"): 0.393701,
            ("inch", "cm"): 2.54,
            ("gb", "mb"): 1024.0,
            ("mb", "gb"): 1.0 / 1024.0,
            ("liter", "gallon"): 0.264172,
            ("gallon", "liter"): 3.78541,
        }
        factor = factors.get((u1, u2))
        if factor is None:
            return ActionResult(success=False, message=f"Unit conversion from {from_unit} to {to_unit} is not built in.")
        return ActionResult(success=True, message=f"{v:g} {from_unit} equals {v * factor:.3f} {to_unit}.")

    @staticmethod
    def random_joke() -> str:
        return random.choice(JOKES)

    @staticmethod
    def random_fact() -> str:
        return random.choice(INTERESTING_FACTS)
