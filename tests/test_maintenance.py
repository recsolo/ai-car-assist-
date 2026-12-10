import datetime as dt
import json

import pytest

import units as U
from maintenance import Maintenance

TODAY = dt.date(2026, 12, 10)


@pytest.fixture
def m(tmp_path):
    return Maintenance(tmp_path / "m.json")


def test_defaults_are_not_tracking_until_the_first_reset(m):
    st = m.status(TODAY, True)
    assert not st["tracking"] and st["interval_days"] == 180
    assert round(U.km_to_user(st["interval_km"], "imperial")) == 5000


def test_distance_from_speed(m):
    m.update(36, None, 0.0)
    m.update(36, None, 1.0)
    m.update(36, None, 2.0)
    assert m.state["distance_km"] == pytest.approx(0.02)


def test_long_gaps_do_not_count_as_driving(m):
    m.update(100, None, 0.0)
    m.update(100, None, 600.0)  # the unit was off for ten minutes
    assert m.state["distance_km"] == 0
    m.update(100, None, 601.0)
    assert m.state["distance_km"] == pytest.approx(100 / 3600)


def test_missing_speed_adds_nothing(m):
    m.update(None, None, 0.0)
    m.update(None, None, 1.0)
    assert m.state["distance_km"] == 0


def test_odometer_takes_over_and_continues_the_trip_count(m):
    m.update(36, None, 0.0)
    m.update(36, None, 10.0 - 6)  # 4 s of driving
    trip = m.state["distance_km"]
    m.update(36, 50_000.0, 5.0)   # the odometer shows up
    assert m.state["distance_km"] == pytest.approx(trip)
    m.update(36, 50_010.0, 6.0)
    assert m.state["distance_km"] == pytest.approx(trip + 10)
    assert m.status(TODAY, True)["source"] == "odometer"


def test_reset_anchors_to_the_odometer(m):
    m.reset(TODAY, odometer_km=80_000.0)
    m.update(0, 80_100.0, 0.0)
    assert m.state["distance_km"] == pytest.approx(100)
    assert m.state["last_reset"] == "2026-12-10"


def test_levels_by_distance(m):
    m.reset(TODAY)
    km = m.state["interval_km"]
    for used, level in ((0.5, "ok"), (0.89, "ok"), (0.9, "soon"), (0.99, "soon"), (1.0, "due"), (1.3, "due")):
        m.state["distance_km"] = km * used
        st = m.status(TODAY, True)
        assert st["level"] == level, used
    m.state["distance_km"] = km * 1.1
    assert m.status(TODAY, True)["remaining_km"] < 0


def test_levels_by_date(m):
    m.reset(dt.date(2026, 6, 14))
    # 180 days after June 14 is December 11.
    cases = [(dt.date(2026, 6, 15), "ok", 179), (dt.date(2026, 11, 26), "ok", 15),
             (dt.date(2026, 11, 27), "soon", 14), (dt.date(2026, 12, 10), "soon", 1),
             (dt.date(2026, 12, 11), "due", 0), (dt.date(2027, 1, 1), "due", -21)]
    for day, level, days_left in cases:
        st = m.status(day, True)
        assert (st["level"], st["days_left"]) == (level, days_left), day


def test_date_is_ignored_when_the_clock_cannot_be_trusted(m):
    m.reset(dt.date(2020, 1, 1))
    st = m.status(TODAY, False)
    assert st["days_left"] is None and st["level"] == "ok" and not st["date_trusted"]


def test_reason_is_reported(m):
    m.reset(dt.date(2026, 1, 1))
    assert m.status(TODAY, True)["reason"] == "date"
    m.reset(TODAY)
    m.state["distance_km"] = m.state["interval_km"] + 1
    assert m.status(TODAY, True)["reason"] == "distance"


def test_persistence_round_trip(tmp_path):
    a = Maintenance(tmp_path / "m.json")
    a.reset(TODAY)
    a.configure(units="metric", interval_distance=8000, interval_days=120)
    a.update(36, None, 0.0)
    a.update(36, None, 2.0)
    a.save()
    b = Maintenance(tmp_path / "m.json")
    assert b.state["units"] == "metric" and b.state["interval_km"] == 8000
    assert b.state["interval_days"] == 120 and b.state["last_reset"] == "2026-12-10"
    assert b.state["distance_km"] == pytest.approx(0.02)


def test_save_is_throttled_but_reset_saves_at_once(tmp_path):
    m = Maintenance(tmp_path / "m.json")
    m.update(36, None, 0.0)
    m.update(36, None, 1.0)
    m.save_if_due(1.0, every=30)          # first save is allowed once 30 s have passed
    assert not (tmp_path / "m.json").exists()
    m.save_if_due(31.0, every=30)
    assert (tmp_path / "m.json").exists()
    m.update(36, None, 32.0)
    saved = json.loads((tmp_path / "m.json").read_text())["distance_km"]
    m.save_if_due(40.0, every=30)         # too soon: nothing written
    assert json.loads((tmp_path / "m.json").read_text())["distance_km"] == saved
    m.reset(TODAY)
    assert json.loads((tmp_path / "m.json").read_text())["distance_km"] == 0


def test_no_partial_file_left_behind(tmp_path):
    m = Maintenance(tmp_path / "m.json")
    m.reset(TODAY)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["m.json"]


def test_corrupt_file_is_set_aside_not_fatal(tmp_path):
    path = tmp_path / "m.json"
    path.write_text("{ this is not json")
    m = Maintenance(path)
    assert m.load_problem and not m.status(TODAY, True)["tracking"]
    assert (tmp_path / "m.bad").exists()


def test_unknown_keys_in_the_file_are_ignored(tmp_path):
    (tmp_path / "m.json").write_text(json.dumps({"interval_days": 90, "junk": 1}))
    m = Maintenance(tmp_path / "m.json")
    assert m.state["interval_days"] == 90 and "junk" not in m.state


@pytest.mark.parametrize("kwargs", [
    {"units": "furlongs"}, {"interval_distance": 10}, {"interval_distance": 500_000},
    {"interval_days": 3}, {"interval_days": 5000}])
def test_configure_rejects_silly_values(m, kwargs):
    with pytest.raises(ValueError):
        m.configure(**kwargs)


def test_changing_units_keeps_the_interval_distance(m):
    m.configure(interval_distance=5000)
    before = m.state["interval_km"]
    m.configure(units="metric")
    assert m.state["interval_km"] == before
    m.configure(interval_distance=10000)  # now means kilometres
    assert m.state["interval_km"] == 10000
