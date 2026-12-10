"""A quick health read from live values. Indicative only, not a diagnosis.

The thresholds are conservative rules of thumb for ordinary gasoline cars. They
are deliberately simple and written down here so they are easy to change.
"""
from typing import Optional

LEVELS = ("ok", "warn", "bad")
_RANK = {"unknown": -1, "ok": 0, "warn": 1, "bad": 2}


def _worse(a: str, b: str) -> str:
    return a if _RANK[a] >= _RANK[b] else b


def check_battery(volts: Optional[float], engine_running: bool) -> tuple[str, str]:
    if volts is None:
        return "unknown", "No reading"
    if engine_running:
        if volts > 15.0:
            return "bad", "Charging too high. Have the charging system checked."
        if volts >= 13.2:
            return "ok", "Charging normally"
        if volts >= 12.4:
            return "warn", "Charging looks weak. Have the alternator tested."
        return "bad", "Not charging. The battery will run flat."
    if volts >= 12.4:
        return "ok", "Battery is healthy"
    if volts >= 12.0:
        return "warn", "Battery is getting low"
    return "bad", "Battery is very low. It may not start the car."


def check_coolant(c: Optional[float]) -> tuple[str, str]:
    if c is None:
        return "unknown", "No reading"
    if c < 60:
        return "ok", "Warming up"
    if c <= 105:
        return "ok", "Normal"
    if c <= 112:
        return "warn", "Running hot. Watch the gauge."
    return "bad", "Overheating. Pull over safely and switch the engine off."


def check_trims(stft: Optional[float], ltft: Optional[float]) -> tuple[str, str]:
    if ltft is None:
        return "unknown", "No reading"
    size = abs(ltft)
    way = "lean (too much air or too little fuel)" if ltft > 0 else "rich (too much fuel)"
    if size > 20:
        return "bad", f"Running very {way}"
    if size > 10:
        return "warn", f"Running {way}"
    return "ok", "Fuel mixture is normal"


def assess(snap: dict, codes: list[dict], oil: Optional[dict]) -> dict:
    """snap: live values. codes: facts for each stored code. oil: maintenance status."""
    running = (snap.get("rpm") or 0) > 300
    items = []

    if snap.get("state") == "connected":
        if codes:
            worst = max(codes, key=lambda c: ("low", "moderate", "high", "critical").index(
                c["severity"]) if c.get("known") else 1)
            level = "bad" if worst.get("known") and worst["severity"] in ("high", "critical") else "warn"
            n = len(codes)
            items.append({"name": "Trouble codes", "level": level,
                          "value": f"{n} stored" if n > 1 else codes[0]["code"],
                          "note": worst["title"] if worst.get("known") else "Code not in the database"})
        elif snap.get("mil_on"):
            items.append({"name": "Trouble codes", "level": "warn", "value": "Light on",
                          "note": "The check-engine light is on but no code could be read"})
        else:
            items.append({"name": "Trouble codes", "level": "ok", "value": "None",
                          "note": "No stored codes"})

    for name, value, (level, note) in (
        ("Battery", snap.get("battery_v"), check_battery(snap.get("battery_v"), running)),
        ("Coolant", snap.get("coolant_c"), check_coolant(snap.get("coolant_c"))),
        ("Fuel mixture", snap.get("ltft_pct"), check_trims(snap.get("stft_pct"), snap.get("ltft_pct"))),
    ):
        if level != "unknown":
            items.append({"name": name, "level": level, "value": value, "note": note})

    if oil and oil["tracking"] and oil["level"] != "ok":
        items.append({"name": "Oil change", "level": "bad" if oil["level"] == "due" else "warn",
                      "value": oil["level"], "note": "Oil change is due" if oil["level"] == "due"
                      else "Oil change is coming up"})

    level = "ok"
    for item in items:
        level = _worse(level, item["level"])
    problems = [i for i in items if i["level"] != "ok"]
    # Worst first. Between equals, whatever can hurt the engine soonest comes first.
    urgency = ["Coolant", "Trouble codes", "Battery", "Fuel mixture", "Oil change"]
    problems.sort(key=lambda i: (-_RANK[i["level"]], urgency.index(i["name"])))

    if not items:
        headline = "Waiting for the car"
    elif level == "ok":
        headline = "All good"
    elif level == "warn":
        headline = "Check soon"
    else:
        headline = "Needs attention"
    return {"level": level if items else "unknown", "headline": headline,
            "items": items, "problems": problems}
