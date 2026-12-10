# Dash unit

A Pi (Zero 2 W or better) with a 5-inch touchscreen and an ELM327 OBD adapter. It reads the car itself,
shows health, trouble-code meanings and oil-change reminders (by distance AND date), and is optionally
viewable from a phone at `http://<pi>:8000/dash`. Navigation is not included.

## Run
    pip install -r requirements-dash.txt
    python dash.py --demo                 # fake car, to try the screen
    python dash.py --port /dev/ttyUSB0    # USB adapter
    python dash.py --port bt:AA:BB:CC:DD:EE:FF   # paired classic-Bluetooth adapter (untested)
    python dash.py --port tcp:192.168.0.10:35000 # Wi-Fi adapter
Options: `--no-display`, `--windowed`, `--size WxH`, `--no-web`, `--demo-codes`.

## Safety
* Read-only: the software never sends mode 04 (clear codes); a test enforces this.
* While the car moves (>= 8 km/h) code details are hidden; only the title, severity and whether it is safe to drive show.
* Power it from an ignition-switched fuse tap through a 12 V to 5 V converter. Use ASA/PETG for the case, not PLA.

## Oil reminders
Distance comes from the odometer (PID A6) when the car reports it, otherwise from integrated speed.
Date counting needs a trusted clock: a Pi has no battery clock, so the date is used only after the phone
page syncs time, NTP syncs, or `HAS_RTC=1` is set. Until then the screen says so and only distance counts.
Reminder shows "soon" at 90% of the interval or 14 days left, then "due". Defaults: 5000 mi / 180 days.
State is in `data/maintenance.json` (override with `CAR_AI_STATE`).

## Not tested
Real Pi, screen, GPIO buzzer, Bluetooth RFCOMM, systemd unit, and real cars. Tested: the ELM327 emulator
over serial and TCP, the unit tests, and headless renders.
