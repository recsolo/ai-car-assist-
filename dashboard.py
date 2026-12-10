"""Joins the live car data, code facts, health rules and oil reminders into one view.

Both the screen on the unit and the phone page read `view()`.
"""
import datetime as dt
import threading
import time
from typing import Optional

import db
import health
import llm
import parsing
from clock import Clock
from maintenance import Maintenance
from monitor import Monitor

MOVING_KMH = 8  # about 5 mph. Above this the screen shows short answers only.


class Dashboard:
    def __init__(self, monitor: Monitor, maintenance: Maintenance, clock: Clock, buzzer):
        self.monitor = monitor
        self.maintenance = maintenance
        self.clock = clock
        self.buzzer = buzzer
        self._facts: dict[str, dict] = {}
        self._active: set[str] = set()
        self._last_tick = 0.0
        self._lock = threading.Lock()

    # -- code facts --
    def _code_entry(self, code: str, pending: bool) -> dict:
        if code not in self._facts:
            fact = db.get_fact(code)
            if fact:
                self._facts[code] = {
                    "code": code, "known": True, "title": fact["title"],
                    "severity": fact["severity"], "plain_english": fact["plain_english"],
                    "safe_to_drive": fact["safe_to_drive"],
                    "common_causes": fact["common_causes"], "next_checks": fact["next_checks"],
                    "cost_range": llm.cost_range(fact),
                    "misdiagnosis_notes": fact["misdiagnosis_notes"],
                }
            else:
                self._facts[code] = {
                    "code": code, "known": False, "title": "Not in the database yet",
                    "severity": "moderate",
                    "plain_english": parsing.describe_code_structure(code),
                    "safe_to_drive": "Unknown. Have this code looked at by a mechanic.",
                    "common_causes": [], "next_checks": [], "cost_range": "",
                    "misdiagnosis_notes": "",
                }
        return {**self._facts[code], "pending": pending}

    # -- the view --
    def view(self) -> dict:
        snap = self.monitor.snapshot()
        codes = [self._code_entry(c, False) for c in snap["codes"]]
        codes += [self._code_entry(c, True) for c in snap["pending"] if c not in snap["codes"]]
        oil = self.maintenance.status(self.clock.today(), self.clock.trusted())
        report = health.assess(snap, [c for c in codes if not c["pending"]], oil)
        speed = snap["speed_kmh"]
        return {
            "state": snap["state"],
            "message": snap["message"],
            "units": self.maintenance.units,
            "moving": speed is not None and speed >= MOVING_KMH,
            "live": {k: snap[k] for k in (
                "battery_v", "rpm", "speed_kmh", "coolant_c", "load_pct", "throttle_pct",
                "intake_c", "stft_pct", "ltft_pct", "fuel_pct", "odometer_km", "oil_c",
                "mil_on")},
            "codes": codes,
            "health": report,
            "oil": oil,
            "notice": self.maintenance.load_problem,
        }

    # -- user actions --
    def reset_oil(self) -> None:
        self.maintenance.reset(self.clock.today(), self.monitor.snapshot()["odometer_km"])
        self._active -= {"oil_soon", "oil_due"}

    def configure(self, **changes) -> None:
        self.maintenance.configure(**changes)

    def sync_phone_time(self, when: dt.datetime) -> None:
        if not dt.datetime(2024, 1, 1).astimezone() <= when.astimezone() <= \
                dt.datetime(2100, 1, 1).astimezone():
            raise ValueError("That time does not look right")
        self.clock.sync_from_phone(when)

    # -- beeps --
    def tick(self) -> None:
        """Called every monitor cycle. Beeps once when something newly needs attention."""
        now = time.monotonic()
        if now - self._last_tick < 1.0:
            return
        self._last_tick = now
        v = self.view()
        wanted: dict[str, int] = {}
        if v["oil"]["tracking"] and v["oil"]["level"] in ("soon", "due"):
            wanted[f"oil_{v['oil']['level']}"] = 3 if v["oil"]["level"] == "due" else 1
        for code in v["codes"]:
            if not code["pending"]:
                serious = code["severity"] in ("high", "critical")
                wanted[f"code:{code['code']}"] = 3 if serious else 1
        for item in v["health"]["items"]:
            if item["level"] == "bad" and item["name"] in ("Coolant", "Battery"):
                wanted[f"bad:{item['name']}"] = 3
        with self._lock:
            fresh = [k for k in wanted if k not in self._active]
            self._active = set(wanted)  # a cleared problem can beep again if it returns
        if fresh:
            self.buzzer.beep(max(wanted[k] for k in fresh))
