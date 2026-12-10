"""Oil change reminders by distance driven and by date, whichever comes first.

Distance comes from the car's odometer when it reports one (many do not over
OBD) and otherwise from adding up speed over time. Either way it is counted
from the day you press "I changed the oil".

The state is saved to a small file. The unit loses power with the ignition, so
it saves about every 30 seconds while driving and whenever you change anything.
"""
import datetime as dt
import json
import os
import threading
from pathlib import Path
from typing import Optional

import units as U

BASE_DIR = Path(__file__).resolve().parent
STATE_PATH = Path(os.environ.get("CAR_AI_STATE", BASE_DIR / "data" / "maintenance.json"))

DEFAULTS = {
    "version": 1,
    "units": "imperial",
    "interval_km": round(5000 * U.KM_PER_MILE, 1),
    "interval_days": 180,
    "last_reset": None,        # ISO date of the last oil change
    "distance_km": 0.0,        # driven since then
    "odometer_anchor_km": None,  # odometer reading at the last reset, if the car reports one
}
MAX_GAP_S = 5.0     # a longer gap between readings is not counted as driving
SOON_FRACTION = 0.9
SOON_DAYS = 14


class Maintenance:
    def __init__(self, path: Path = STATE_PATH):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._last_t: Optional[float] = None
        self._dirty = False
        self._last_save = 0.0
        self.load_problem: Optional[str] = None
        self.state = dict(DEFAULTS)
        self._load()

    # -- storage --
    def _load(self) -> None:
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("not an object")
            self.state.update({k: loaded[k] for k in DEFAULTS if k in loaded})
        except FileNotFoundError:
            pass
        except (ValueError, OSError) as exc:
            self.load_problem = f"Could not read {self.path.name} ({exc}); starting fresh."
            try:
                self.path.replace(self.path.with_suffix(".bad"))
            except OSError:
                pass

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.state, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)  # a power cut leaves the old file, never half a file
            self._dirty = False

    def save_if_due(self, now: float, every: float = 30.0) -> None:
        with self._lock:
            if self._dirty and now - self._last_save >= every:
                self._last_save = now
                self.save()

    # -- counting --
    def update(self, speed_kmh: Optional[float], odometer_km: Optional[float], now: float) -> None:
        """Feed one reading. `now` is a monotonic clock in seconds."""
        with self._lock:
            last, self._last_t = self._last_t, now
            s = self.state
            if odometer_km is not None:
                if s["odometer_anchor_km"] is None:
                    # First time we see the odometer: line it up with the trip distance so far.
                    s["odometer_anchor_km"] = odometer_km - s["distance_km"]
                new = max(0.0, odometer_km - s["odometer_anchor_km"])
                if abs(new - s["distance_km"]) >= 0.1:
                    s["distance_km"] = new
                    self._dirty = True
            elif speed_kmh is not None and last is not None and 0 < now - last <= MAX_GAP_S:
                s["distance_km"] += speed_kmh * (now - last) / 3600
                self._dirty = True

    # -- changes from the user --
    def reset(self, today: dt.date, odometer_km: Optional[float] = None) -> None:
        with self._lock:
            self.state.update(last_reset=today.isoformat(), distance_km=0.0,
                              odometer_anchor_km=odometer_km)
            self.save()

    def configure(self, units: Optional[str] = None, interval_distance: Optional[float] = None,
                  interval_days: Optional[int] = None) -> None:
        """interval_distance is in the units the user sees."""
        with self._lock:
            if units is not None:
                if units not in ("imperial", "metric"):
                    raise ValueError("units must be 'imperial' or 'metric'")
                self.state["units"] = units
            if interval_distance is not None:
                if not 500 <= U.user_to_km(interval_distance, self.state["units"]) <= 50_000:
                    raise ValueError("Oil change distance must be between about 300 and 30,000 miles")
                self.state["interval_km"] = round(
                    U.user_to_km(interval_distance, self.state["units"]), 1)
            if interval_days is not None:
                if not 7 <= interval_days <= 730:
                    raise ValueError("Oil change interval must be between 7 and 730 days")
                self.state["interval_days"] = int(interval_days)
            self.save()

    # -- reading --
    @property
    def units(self) -> str:
        return self.state["units"]

    def status(self, today: dt.date, date_trusted: bool) -> dict:
        with self._lock:
            s = dict(self.state)
        interval = s["interval_km"]
        remaining_km = interval - s["distance_km"]
        days_left = None
        if s["last_reset"] and date_trusted:
            try:
                due_on = dt.date.fromisoformat(s["last_reset"]) + dt.timedelta(days=s["interval_days"])
                days_left = (due_on - today).days
            except ValueError:
                pass

        if remaining_km <= 0 or (days_left is not None and days_left <= 0):
            level, reason = "due", "distance" if remaining_km <= 0 else "date"
        elif s["distance_km"] >= SOON_FRACTION * interval or (
                days_left is not None and days_left <= SOON_DAYS):
            level = "soon"
            reason = "distance" if s["distance_km"] >= SOON_FRACTION * interval else "date"
        else:
            level, reason = "ok", None

        return {
            "level": level,
            "reason": reason,
            "units": s["units"],
            "interval_km": interval,
            "interval_days": s["interval_days"],
            "distance_km": s["distance_km"],
            "remaining_km": remaining_km,
            "fraction_used": max(0.0, min(1.0, s["distance_km"] / interval)),
            "days_left": days_left,
            "last_reset": s["last_reset"],
            "date_trusted": date_trusted,
            "tracking": s["last_reset"] is not None,
            "source": "odometer" if s["odometer_anchor_km"] is not None else "trip",
        }
