"""Unit conversion and display formatting. Everything is stored in metric."""
from typing import Optional

KM_PER_MILE = 1.609344


def km_to_user(km: float, units: str) -> float:
    return km / KM_PER_MILE if units == "imperial" else km


def user_to_km(value: float, units: str) -> float:
    return value * KM_PER_MILE if units == "imperial" else value


def dist_unit(units: str) -> str:
    return "mi" if units == "imperial" else "km"


def speed_unit(units: str) -> str:
    return "mph" if units == "imperial" else "km/h"


def temp_unit(units: str) -> str:
    return "°F" if units == "imperial" else "°C"


def fmt_distance(km: Optional[float], units: str) -> str:
    if km is None:
        return "--"
    return f"{round(km_to_user(km, units)):,}"


def fmt_speed(kmh: Optional[float], units: str) -> str:
    return "--" if kmh is None else f"{round(km_to_user(kmh, units))}"


def fmt_temp(c: Optional[float], units: str) -> str:
    if c is None:
        return "--"
    return f"{round(c * 9 / 5 + 32)}" if units == "imperial" else f"{round(c)}"
