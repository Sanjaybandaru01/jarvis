"""System telemetry, date/time, battery, and daily greeting utilities."""

from __future__ import annotations

import platform
from datetime import datetime
from typing import Any

import psutil

from automation.app_launcher import ActionResult


class SystemInfoProvider:
    """Provides real-time local hardware, OS, battery, and date/time telemetry."""

    @staticmethod
    def get_snapshot() -> dict[str, Any]:
        """Collect current CPU, RAM, disk, battery, and OS metrics."""
        cpu_percent = psutil.cpu_percent(interval=None)
        vm = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None

        battery_data: dict[str, Any] | None = None
        if battery is not None:
            battery_data = {
                "percent": round(battery.percent, 1),
                "plugged_in": bool(battery.power_plugged),
                "secs_left": battery.secsleft,
            }

        boot_ts = psutil.boot_time()
        uptime_secs = max(0, int(datetime.now().timestamp() - boot_ts))
        hours, rem = divmod(uptime_secs, 3600)
        minutes, _ = divmod(rem, 60)

        return {
            "os": f"{platform.system()} {platform.release()}",
            "machine": platform.machine(),
            "processor": platform.processor() or "Unknown CPU",
            "cpu_percent": round(cpu_percent, 1),
            "cpu_cores": psutil.cpu_count(logical=True) or 1,
            "ram_percent": round(vm.percent, 1),
            "ram_used_gb": round(vm.used / (1024**3), 2),
            "ram_total_gb": round(vm.total / (1024**3), 2),
            "disk_percent": round(disk.percent, 1),
            "disk_free_gb": round(disk.free / (1024**3), 1),
            "uptime": f"{hours}h {minutes}m",
            "battery": battery_data,
        }

    def get_system_info_result(self) -> ActionResult:
        """Return a human-readable system diagnostics report."""
        snap = self.get_snapshot()
        lines = [
            f"System: {snap['os']} ({snap['machine']})",
            f"CPU Usage: {snap['cpu_percent']}% across {snap['cpu_cores']} logical cores",
            f"Memory (RAM): {snap['ram_used_gb']} GB / {snap['ram_total_gb']} GB ({snap['ram_percent']}%)",
            f"Disk Usage: {snap['disk_percent']}% ({snap['disk_free_gb']} GB free)",
            f"System Uptime: {snap['uptime']}",
        ]
        if snap["battery"]:
            status = "Plugged in" if snap["battery"]["plugged_in"] else "On battery"
            lines.append(f"Battery: {snap['battery']['percent']}% ({status})")
        else:
            lines.append("Battery: No battery detected (desktop/AC power)")

        return ActionResult(success=True, message="\n".join(lines), data=snap)

    def get_battery_result(self) -> ActionResult:
        """Return battery status if available."""
        battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        if battery is None:
            return ActionResult(
                success=True,
                message="No battery was detected on this system (likely a desktop PC).",
                data=None,
            )
        status = "charging / plugged in" if battery.power_plugged else "discharging on battery"
        return ActionResult(
            success=True,
            message=f"Battery is at {round(battery.percent, 1)}% and currently {status}.",
            data={"percent": round(battery.percent, 1), "plugged_in": bool(battery.power_plugged)},
        )

    @staticmethod
    def get_current_time() -> ActionResult:
        now = datetime.now()
        formatted = now.strftime("%I:%M %p").lstrip("0")
        return ActionResult(
            success=True,
            message=f"The current time is {formatted}.",
            data={"time": formatted, "iso": now.isoformat()},
        )

    @staticmethod
    def get_current_date() -> ActionResult:
        now = datetime.now()
        formatted = now.strftime("%A, %B %d, %Y")
        return ActionResult(
            success=True,
            message=f"Today is {formatted}.",
            data={"date": formatted, "iso": now.date().isoformat()},
        )

    @staticmethod
    def get_daily_greeting() -> str:
        hour = datetime.now().hour
        if hour < 12:
            period = "Good morning"
        elif hour < 17:
            period = "Good afternoon"
        else:
            period = "Good evening"
        return f"{period}. JARVIS systems are online and ready to assist."
