import datetime as dt
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pytest

import db
from alerts import NullBuzzer
from clock import Clock
from dashboard import Dashboard
from maintenance import Maintenance


class FakeMonitor:
    """Stands in for monitor.Monitor with a snapshot the test controls."""

    def __init__(self, **values):
        self.snap = dict(
            state="connected", message="Connected", battery_v=14.1, rpm=2100, speed_kmh=0,
            coolant_c=92, load_pct=34, throttle_pct=17, intake_c=24, stft_pct=1.5, ltft_pct=3.0,
            fuel_pct=60, oil_c=None, odometer_km=None, mil_on=False, dtc_count=0, codes=[],
            pending=[], updated=0)
        self.snap.update(values)

    def snapshot(self):
        return dict(self.snap)


@pytest.fixture
def seeded_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    db.init_db()


@pytest.fixture
def make_dash(tmp_path, seeded_db):
    """make_dash(**snapshot_values) -> (Dashboard, FakeMonitor, Maintenance, NullBuzzer)."""
    def build(trusted=True, **values):
        mon = FakeMonitor(**values)
        maint = Maintenance(tmp_path / "m.json")
        clock = Clock()
        if trusted:
            clock.sync_from_phone(dt.datetime(2026, 12, 10, 12, 0))
        buzzer = NullBuzzer()
        return Dashboard(mon, maint, clock, buzzer), mon, maint, buzzer
    return build
