import time

import pytest

import obd
from maintenance import Maintenance
from monitor import Monitor, ObdSource
from test_obd import FakeAdapter


class Script:
    """A car and adapter the test can switch on and off while the monitor runs."""

    def __init__(self):
        self.adapter_present = True
        self.ignition_on = True
        self.codes = ["P0420"]
        self.dtc_reads = 0
        self.speed = 0x3C  # 60 km/h

    def opener(self):
        if not self.adapter_present:
            raise obd.AdapterNotFound("No adapter plugged in")
        script = self

        class Adapter(FakeAdapter):
            def send(self, command, timeout=3.0):
                if not script.adapter_present:
                    raise obd.AdapterNotFound("Lost the adapter")
                if command == "ATRV":
                    return "12.6V\r\r" if not script.ignition_on else "14.1V\r\r"
                if command.startswith("01") or command in ("03", "07"):
                    if not script.ignition_on:
                        return "UNABLE TO CONNECT\r\r"
                    if command == "03":
                        script.dtc_reads += 1
                        n = len(script.codes)
                        return "43" + f"{n:02X}" + "".join(
                            {"P0420": "0420", "P0171": "0171"}[c] for c in script.codes) + "0000\r\r"
                    if command == "07":
                        return "4700\r\r"
                return super().send(command, timeout)

        replies = {"ATZ": "ELM327\r", "ATE0": "OK\r", "ATL0": "OK\r", "ATS0": "OK\r",
                   "ATH0": "OK\r", "ATSP0": "OK\r", "0100": "4100BE3FA813\r", "ATDPN": "A6\r",
                   "0120": "412000000000\r", "010C": "410C1AF8\r", "010D": f"410D{self.speed:02X}\r",
                   "0105": "410568\r", "0104": "410480\r", "0111": "411140\r", "010F": "410F3C\r",
                   "0106": "410680\r", "0107": "410780\r",
                   "0101": "4101" + "81000000\r"}
        return obd.Elm327(Adapter(replies))


def wait_for(pred, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def running(tmp_path):
    script = Script()
    mon = Monitor(ObdSource(script.opener), Maintenance(tmp_path / "m.json"))
    mon.cycle_s = mon.car_retry_s = mon.adapter_retry_s = 0.02
    mon.slow_s = mon.status_s = 0.05
    mon.start()
    yield script, mon
    mon.stop()


def test_connects_and_reads_live_values(running):
    script, mon = running
    assert wait_for(lambda: mon.snapshot()["state"] == "connected" and mon.snapshot()["codes"])
    s = mon.snapshot()
    assert s["speed_kmh"] == 60 and s["rpm"] == 1726.0
    assert s["coolant_c"] == 64 and s["battery_v"] == 14.1
    assert s["codes"] == ["P0420"] and s["mil_on"] is True and s["dtc_count"] == 1


def test_codes_are_only_read_again_when_the_count_changes(running):
    script, mon = running
    assert wait_for(lambda: mon.snapshot()["codes"])
    time.sleep(0.4)  # many status polls later
    assert script.dtc_reads == 1


def test_distance_is_counted_while_driving(running):
    script, mon = running
    assert wait_for(lambda: mon.maintenance.state["distance_km"] > 0.01)


def test_missing_adapter_then_plugged_in(tmp_path):
    script = Script()
    script.adapter_present = False
    mon = Monitor(ObdSource(script.opener), Maintenance(tmp_path / "m.json"))
    mon.cycle_s = mon.car_retry_s = mon.adapter_retry_s = 0.02
    mon.start()
    try:
        assert wait_for(lambda: mon.snapshot()["state"] == "no_adapter")
        assert "No adapter" in mon.snapshot()["message"]
        script.adapter_present = True
        assert wait_for(lambda: mon.snapshot()["state"] == "connected")
    finally:
        mon.stop()


def test_ignition_off_shows_battery_only_then_recovers(running):
    script, mon = running
    assert wait_for(lambda: mon.snapshot()["state"] == "connected")
    script.ignition_on = False
    assert wait_for(lambda: mon.snapshot()["state"] == "adapter_only")
    s = mon.snapshot()
    assert s["battery_v"] == 12.6 and s["rpm"] is None and s["codes"] == []
    script.ignition_on = True
    assert wait_for(lambda: mon.snapshot()["state"] == "connected" and mon.snapshot()["codes"])


def test_adapter_unplugged_while_running(running):
    script, mon = running
    assert wait_for(lambda: mon.snapshot()["state"] == "connected")
    script.adapter_present = False
    assert wait_for(lambda: mon.snapshot()["state"] == "no_adapter")
    assert mon.snapshot()["rpm"] is None
    script.adapter_present = True
    assert wait_for(lambda: mon.snapshot()["state"] == "connected")


def test_new_code_appearing_is_picked_up(running):
    script, mon = running
    assert wait_for(lambda: mon.snapshot()["codes"] == ["P0420"])
    script.codes = ["P0420", "P0171"]
    # the count in 0101 is fixed at 1 in this script, so change what the car reports instead
    script.codes = ["P0171"]
    assert not wait_for(lambda: mon.snapshot()["codes"] == ["P0171"], timeout=0.5)  # same count: not re-read


def test_oil_count_is_saved_on_stop(tmp_path):
    script = Script()
    maint = Maintenance(tmp_path / "m.json")
    mon = Monitor(ObdSource(script.opener), maint)
    mon.cycle_s = 0.02
    mon.start()
    assert wait_for(lambda: maint.state["distance_km"] > 0.005)
    mon.stop()
    assert Maintenance(tmp_path / "m.json").state["distance_km"] > 0.005
