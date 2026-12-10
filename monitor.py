"""Keeps a live picture of the car in the background.

States the display shows:
  no_adapter    the adapter is missing, unplugged or not paired
  adapter_only  the adapter works but the car's computer is not answering
                (ignition off). Battery voltage is still read.
  connected     the car is answering
  demo          fake data, for trying the display without a car
"""
import math
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Callable, Optional

import obd
from maintenance import Maintenance

LIVE_FIELDS = ("rpm", "speed_kmh", "coolant_c", "load_pct", "throttle_pct", "intake_c",
               "stft_pct", "ltft_pct", "fuel_pct", "odometer_km", "oil_c")


@dataclass
class Snapshot:
    state: str = "starting"
    message: str = "Starting up"
    battery_v: Optional[float] = None
    rpm: Optional[float] = None
    speed_kmh: Optional[float] = None
    coolant_c: Optional[float] = None
    load_pct: Optional[float] = None
    throttle_pct: Optional[float] = None
    intake_c: Optional[float] = None
    stft_pct: Optional[float] = None
    ltft_pct: Optional[float] = None
    fuel_pct: Optional[float] = None
    oil_c: Optional[float] = None
    odometer_km: Optional[float] = None
    mil_on: Optional[bool] = None
    dtc_count: Optional[int] = None
    codes: list = field(default_factory=list)
    pending: list = field(default_factory=list)
    updated: float = 0.0


class ObdSource:
    """A real adapter. `opener` returns an initialised obd.Elm327."""

    def __init__(self, opener: Callable[[], obd.Elm327]):
        self._opener = opener
        self.elm: Optional[obd.Elm327] = None
        self.car_connected = False

    @property
    def adapter_open(self) -> bool:
        return self.elm is not None

    def open_adapter(self) -> None:
        self.elm = self._opener()

    def connect_car(self) -> None:
        self.elm.connect_vehicle()
        self.car_connected = True

    def close(self) -> None:
        if self.elm is not None:
            self.elm.close()
        self.elm, self.car_connected = None, False

    def _read(self, pids: dict[int, str]) -> dict:
        out = {}
        for pid, name in pids.items():
            if pid in self.elm.supported:
                out[name] = self.elm.read(pid)
        return out

    def voltage(self) -> Optional[float]:
        return self.elm.battery_voltage()

    def fast(self) -> dict:
        return self._read({0x0C: "rpm", 0x0D: "speed_kmh"})

    def slow(self) -> dict:
        return self._read({0x05: "coolant_c", 0x04: "load_pct", 0x11: "throttle_pct",
                           0x0F: "intake_c", 0x06: "stft_pct", 0x07: "ltft_pct",
                           0x2F: "fuel_pct", 0x5C: "oil_c"})

    def odometer(self) -> dict:
        return self._read({0xA6: "odometer_km"})

    def status(self) -> dict:
        got = self.elm.read_status()
        return {} if got is None else {"mil_on": got[0], "dtc_count": got[1]}

    def codes(self) -> dict:
        return {"codes": self.elm.read_dtcs("stored"), "pending": self.elm.read_dtcs("pending")}


class DemoSource:
    """Pretend car, so the display and the phone page can be tried without one."""

    def __init__(self, codes=("P0420",), speed_scale: float = 1.0):
        self._codes = list(codes)
        self._t0 = time.monotonic()
        self._scale = speed_scale
        self.adapter_open = True
        self.car_connected = False

    def open_adapter(self) -> None:
        pass

    def connect_car(self) -> None:
        self.car_connected = True

    def close(self) -> None:
        pass

    def _t(self) -> float:
        return time.monotonic() - self._t0

    def voltage(self) -> float:
        return 14.1

    def fast(self) -> dict:
        t = self._t()
        speed = max(0.0, (45 + 40 * math.sin(t / 15)) * self._scale)
        return {"speed_kmh": round(speed), "rpm": round(800 + speed * 28)}

    def slow(self) -> dict:
        t = self._t()
        return {"coolant_c": min(92, 40 + t * 2), "load_pct": 35 + 10 * math.sin(t / 5),
                "throttle_pct": 18 + 6 * math.sin(t / 4), "intake_c": 24,
                "stft_pct": 1.5, "ltft_pct": 3.2, "fuel_pct": 62}

    def odometer(self) -> dict:
        return {}

    def status(self) -> dict:
        return {"mil_on": bool(self._codes), "dtc_count": len(self._codes)}

    def codes(self) -> dict:
        return {"codes": list(self._codes), "pending": []}


class Monitor:
    def __init__(self, source, maintenance: Maintenance, demo: bool = False,
                 on_cycle: Optional[Callable[[], None]] = None):
        self.source = source
        self.maintenance = maintenance
        self.demo = demo
        self.on_cycle = on_cycle
        self._snap = Snapshot()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_count: Optional[int] = None
        # How long to wait between tries. Tests shorten these.
        self.cycle_s, self.car_retry_s, self.adapter_retry_s = 0.15, 3.0, 4.0
        self.slow_s, self.status_s = 3.0, 5.0

    # -- public --
    def snapshot(self) -> dict:
        with self._lock:
            return asdict(self._snap)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="obd-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        try:
            self.source.close()
        finally:
            self.maintenance.save()

    # -- internals --
    def _publish(self, **values) -> None:
        with self._lock:
            for k, v in values.items():
                setattr(self._snap, k, v)
            self._snap.updated = time.time()

    def _clear_live(self) -> None:
        self._publish(**{f: None for f in LIVE_FIELDS}, mil_on=None, dtc_count=None,
                      codes=[], pending=[])
        self._last_count = None

    def _run(self) -> None:
        next_slow = next_status = next_volt = next_odo = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            try:
                if not self.source.adapter_open:
                    self.source.open_adapter()
                if not self.source.car_connected:
                    self._publish(state="demo" if self.demo else "adapter_only",
                                  message="Starting the car's computer" if self.demo else
                                  "Waiting for the car (turn the ignition on)")
                    try:
                        self.source.connect_car()
                    except obd.NoVehicle:
                        self._clear_live()
                        self._publish(battery_v=self.source.voltage())
                        self._wait(self.car_retry_s)
                        continue
                    next_slow = next_status = next_volt = next_odo = 0.0
                    self._last_count = None

                live = self.source.fast()
                if now >= next_slow:
                    live.update(self.source.slow())
                    next_slow = now + self.slow_s
                if now >= next_odo:
                    live.update(self.source.odometer())
                    next_odo = now + 20.0
                extra = {}
                if now >= next_volt:
                    extra["battery_v"] = self.source.voltage()
                    next_volt = now + self.slow_s
                if now >= next_status:
                    status = self.source.status()
                    extra.update(status)
                    next_status = now + self.status_s
                    count = status.get("dtc_count")
                    if count is not None and count != self._last_count:
                        extra.update(self.source.codes())
                        self._last_count = count
                self._publish(state="demo" if self.demo else "connected",
                              message="Demo data" if self.demo else "Connected",
                              **live, **extra)
                snap = self.snapshot()
                self.maintenance.update(snap["speed_kmh"], snap["odometer_km"], now)
                self.maintenance.save_if_due(now)
                if self.on_cycle:
                    self.on_cycle()
                self._wait(self.cycle_s)
            except obd.NoVehicle:
                self.source.car_connected = False  # ignition went off: wait for it
            except obd.ObdError as exc:
                self.source.close()
                self._clear_live()
                self._publish(state="no_adapter", message=str(exc), battery_v=None)
                self._wait(self.adapter_retry_s)

    def _wait(self, seconds: float) -> None:
        self._stop.wait(seconds)
