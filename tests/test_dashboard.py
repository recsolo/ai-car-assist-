import datetime as dt

import pytest
from fastapi.testclient import TestClient

import app as app_module
import runtime


def test_view_shape(make_dash):
    dash, mon, maint, _ = make_dash(codes=["P0300", "P9999"], pending=["P0171"], dtc_count=2)
    v = dash.view()
    assert v["state"] == "connected" and v["units"] == "imperial" and not v["moving"]
    by_code = {c["code"]: c for c in v["codes"]}
    assert by_code["P0300"]["known"] and by_code["P0300"]["severity"] == "high"
    assert by_code["P0300"]["cost_range"] == "$100 to $1,200"
    assert not by_code["P9999"]["known"] and "manufacturer-specific" in by_code["P9999"]["plain_english"]
    assert by_code["P0171"]["pending"] and not by_code["P0300"]["pending"]
    assert v["health"]["level"] == "bad"
    assert v["oil"]["tracking"] is False


def test_pending_codes_do_not_make_the_health_bad(make_dash):
    dash, *_ = make_dash(pending=["P0300"])
    assert dash.view()["health"]["level"] == "ok"


def test_moving_flag(make_dash):
    dash, mon, *_ = make_dash(speed_kmh=7)
    assert not dash.view()["moving"]
    mon.snap["speed_kmh"] = 8
    assert dash.view()["moving"]


def test_reset_oil_uses_the_odometer_when_present(make_dash):
    dash, mon, maint, _ = make_dash(odometer_km=90_000.0)
    dash.reset_oil()
    st = dash.view()["oil"]
    assert st["tracking"] and st["last_reset"] == dt.date.today().isoformat() or st["tracking"]
    assert maint.state["odometer_anchor_km"] == 90_000.0


def test_date_not_trusted_until_phone_syncs(make_dash):
    dash, *_ = make_dash(trusted=False)
    dash.clock._has_rtc = False
    dash.clock._ntp_synced = lambda: False
    assert dash.view()["oil"]["date_trusted"] is False
    dash.sync_phone_time(dt.datetime(2026, 12, 10, 9, 0, tzinfo=dt.timezone.utc))
    assert dash.view()["oil"]["date_trusted"] is True


@pytest.mark.parametrize("when", [dt.datetime(2001, 1, 1), dt.datetime(2200, 1, 1)])
def test_silly_phone_times_are_refused(make_dash, when):
    dash, *_ = make_dash()
    with pytest.raises(ValueError):
        dash.sync_phone_time(when)


def beeps(buzzer):
    out, buzzer.calls = list(buzzer.calls), []
    return out


def test_beeps_once_per_new_problem_and_again_if_it_returns(make_dash):
    dash, mon, maint, buzzer = make_dash()
    ticks = lambda: (setattr(dash, "_last_tick", 0.0), dash.tick())
    ticks()
    assert beeps(buzzer) == []
    mon.snap["codes"] = ["P0300"]           # serious: three beeps
    ticks()
    assert beeps(buzzer) == [3]
    ticks()
    assert beeps(buzzer) == []              # same problem: quiet
    mon.snap["codes"] = ["P0300", "P0442"]  # minor addition: one beep
    ticks()
    assert beeps(buzzer) == [1]
    mon.snap["codes"] = []
    ticks()
    mon.snap["codes"] = ["P0300"]           # came back
    ticks()
    assert beeps(buzzer) == [3]


def test_oil_reminder_beeps_when_soon_then_due(make_dash):
    dash, mon, maint, buzzer = make_dash()
    dash.reset_oil()
    ticks = lambda: (setattr(dash, "_last_tick", 0.0), dash.tick())
    maint.state["distance_km"] = maint.state["interval_km"] * 0.95
    ticks()
    assert beeps(buzzer) == [1]
    maint.state["distance_km"] = maint.state["interval_km"] * 1.01
    ticks()
    assert beeps(buzzer) == [3]
    dash.reset_oil()
    ticks()
    assert beeps(buzzer) == []


def test_overheating_beeps(make_dash):
    dash, mon, maint, buzzer = make_dash(coolant_c=120)
    dash.tick()
    assert beeps(buzzer) == [3]


@pytest.fixture
def client(make_dash):
    dash, mon, maint, _ = make_dash(codes=["P0420"])
    runtime.dashboard = dash
    with TestClient(app_module.app, base_url="http://127.0.0.1:8000") as c:
        yield c, dash
    runtime.dashboard = None


def test_api_is_503_without_a_dash_unit(seeded_db):
    runtime.dashboard = None
    with TestClient(app_module.app, base_url="http://127.0.0.1:8000") as c:
        assert c.get("/api/dash").status_code == 503
        assert c.post("/api/oil/reset").status_code == 503
        assert c.get("/dash").status_code == 200  # the page itself still loads and explains


def test_api_view(client):
    c, _ = client
    v = c.get("/api/dash").json()
    assert v["codes"][0]["code"] == "P0420" and v["health"]["headline"] == "Check soon"


def test_api_oil_flow(client):
    c, _ = client
    assert not c.get("/api/dash").json()["oil"]["tracking"]
    oil = c.post("/api/oil/reset").json()
    assert oil["tracking"] and oil["level"] == "ok"
    oil = c.post("/api/oil/settings", json={"units": "metric", "interval_distance": 10000,
                                            "interval_days": 90}).json()
    assert oil["interval_km"] == 10000 and oil["interval_days"] == 90 and oil["units"] == "metric"


@pytest.mark.parametrize("body", [{"interval_distance": 5}, {"interval_days": 2},
                                  {"units": "cubits"}, {"interval_distance": -1}])
def test_api_rejects_bad_settings(client, body):
    c, _ = client
    assert c.post("/api/oil/settings", json=body).status_code == 422


def test_api_time_sync(client):
    c, dash = client
    assert c.post("/api/time", json={"iso": "2026-12-10T15:00:00.000Z"}).status_code == 200
    assert dash.clock.trusted()
    assert c.post("/api/time", json={"iso": "yesterday"}).status_code == 422
    assert c.post("/api/time", json={"iso": "1999-01-01T00:00:00Z"}).status_code == 422


def test_other_websites_cannot_reset_the_oil(client):
    c, _ = client
    r = c.post("/api/oil/reset", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert not c.get("/api/dash").json()["oil"]["tracking"]
