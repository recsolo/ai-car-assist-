import health


def snap(**kw):
    base = dict(state="connected", rpm=2000, battery_v=14.2, coolant_c=90, stft_pct=0, ltft_pct=0,
                mil_on=False)
    base.update(kw)
    return base


def code(c="P0420", severity="moderate", known=True):
    return {"code": c, "title": "Some code", "severity": severity, "known": known}


def test_all_good():
    r = health.assess(snap(), [], None)
    assert r["level"] == "ok" and r["headline"] == "All good" and r["problems"] == []


def test_battery_thresholds_depend_on_the_engine():
    run = lambda v: health.check_battery(v, True)[0]
    off = lambda v: health.check_battery(v, False)[0]
    assert [run(v) for v in (14.4, 13.2, 13.0, 12.4, 12.3, 15.5)] == ["ok", "ok", "warn", "warn", "bad", "bad"]
    assert [off(v) for v in (12.8, 12.4, 12.2, 11.9)] == ["ok", "ok", "warn", "bad"]
    assert health.check_battery(None, True)[0] == "unknown"


def test_coolant_thresholds():
    lvl = lambda c: health.check_coolant(c)[0]
    assert [lvl(c) for c in (20, 59, 60, 95, 105, 106, 112, 113)] == [
        "ok", "ok", "ok", "ok", "ok", "warn", "warn", "bad"]


def test_trims_say_which_way_the_mixture_is_off():
    assert health.check_trims(0, 5)[0] == "ok"
    level, note = health.check_trims(0, 12)
    assert level == "warn" and "lean" in note
    level, note = health.check_trims(0, -25)
    assert level == "bad" and "rich" in note


def test_serious_code_is_bad_minor_is_warn():
    assert health.assess(snap(), [code(severity="high")], None)["level"] == "bad"
    assert health.assess(snap(), [code(severity="low")], None)["level"] == "warn"
    assert health.assess(snap(), [code(known=False)], None)["level"] == "warn"


def test_worst_code_is_named():
    r = health.assess(snap(), [code("P0420", "moderate"), code("P0300", "high")], None)
    assert r["problems"][0]["value"] == "2 stored"
    assert r["problems"][0]["note"] == "Some code" and r["level"] == "bad"


def test_light_on_without_a_readable_code():
    r = health.assess(snap(mil_on=True), [], None)
    assert r["level"] == "warn" and "no code" in r["problems"][0]["note"]


def test_oil_only_counts_once_tracking():
    oil = {"tracking": True, "level": "due"}
    assert health.assess(snap(), [], oil)["level"] == "bad"
    assert health.assess(snap(), [], {"tracking": True, "level": "soon"})["level"] == "warn"
    assert health.assess(snap(), [], {"tracking": False, "level": "due"})["level"] == "ok"


def test_overheating_outranks_a_flat_battery_in_the_headline():
    r = health.assess(snap(coolant_c=118, battery_v=11.8), [], None)
    assert [p["name"] for p in r["problems"]] == ["Coolant", "Battery"]


def test_nothing_to_judge_when_not_connected():
    r = health.assess({"state": "adapter_only", "rpm": None, "battery_v": None, "coolant_c": None,
                       "ltft_pct": None}, [], None)
    assert r["level"] == "unknown" and r["headline"] == "Waiting for the car"
