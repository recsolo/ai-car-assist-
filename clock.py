"""Can the date be trusted?

A Raspberry Pi has no battery-backed clock. Parked with no internet, it wakes up
believing it is still the moment it last shut down, so "days since the oil
change" would silently stop counting. Mileage does not have this problem.

The date is trusted only if one of these is true:
  * a phone told us the time this session (it opens the /dash page),
  * the system clock reports that it is synchronised (NTP), or
  * you fitted a battery-backed clock module and set HAS_RTC=1.
"""
import datetime as dt
import os
import subprocess
import time
from typing import Optional


class Clock:
    def __init__(self):
        self._phone_offset: Optional[float] = None
        self._has_rtc = os.environ.get("HAS_RTC") == "1"

    def sync_from_phone(self, phone_time: dt.datetime) -> None:
        if phone_time.tzinfo is None:
            phone_time = phone_time.astimezone()
        self._phone_offset = phone_time.timestamp() - time.time()

    def _ntp_synced(self) -> bool:
        try:
            out = subprocess.run(
                ["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                capture_output=True, text=True, timeout=2)
            return out.stdout.strip() == "yes"
        except (OSError, subprocess.SubprocessError):
            return False

    def trusted(self) -> bool:
        return self._phone_offset is not None or self._has_rtc or self._ntp_synced()

    def today(self) -> dt.date:
        now = time.time() + (self._phone_offset or 0.0)
        return dt.datetime.fromtimestamp(now).date()
