import pytest

import obd


class FakeAdapter:
    """Answers like an ELM327. replies maps a command to the raw text it sends back."""

    def __init__(self, replies):
        self.replies, self.sent, self.closed = replies, [], False

    def send(self, command, timeout=3.0):
        self.sent.append(command)
        reply = self.replies.get(command, "?\r\r")
        if isinstance(reply, Exception):
            raise reply
        return reply

    def close(self):
        self.closed = True


def elm_with(replies, can=True):
    elm = obd.Elm327(FakeAdapter(replies))
    elm.is_can = can
    return elm


BASIC = {"ATZ": "\r\rELM327 v1.5\r\r", "ATE0": "OK\r\r", "ATL0": "OK\r\r", "ATS0": "OK\r\r",
         "ATH0": "OK\r\r", "ATSP0": "OK\r\r"}


def test_initialize_sets_up_the_adapter_in_order():
    elm = elm_with(BASIC)
    elm.initialize()
    assert elm.t.sent == ["ATZ", "ATE0", "ATL0", "ATS0", "ATH0", "ATSP0"]


def test_initialize_rejects_silence():
    with pytest.raises(obd.AdapterNotFound):
        elm_with({"ATZ": ""}).initialize()


def test_connect_reads_supported_values():
    elm = elm_with({
        "0100": "SEARCHING...\r4100BE3FA813\r\r", "ATDPN": "A6\r\r", "0120": "412000000000\r\r"})
    supported = elm.connect_vehicle()
    assert {0x01, 0x04, 0x05, 0x0C, 0x0D, 0x11, 0x1F} <= supported
    assert 0x02 not in supported and 0x0A not in supported
    assert elm.is_can


def test_protocol_detection():
    base = {"0100": "4100BE3FA813\r", "0120": "412000000000\r"}
    for dpn, can in (("A6", True), ("6", True), ("A3", False), ("5", False)):
        elm = elm_with({**base, "ATDPN": dpn + "\r\r"}, can=False)
        elm.connect_vehicle()
        assert elm.is_can is can, dpn


@pytest.mark.parametrize("reply", ["UNABLE TO CONNECT\r\r", "BUS INIT: ...ERROR\r\r", "CAN ERROR\r\r"])
def test_no_car_raises(reply):
    with pytest.raises(obd.NoVehicle):
        elm_with({"0100": reply}).connect_vehicle()


@pytest.mark.parametrize("pid,reply,expected", [
    (0x0C, "410C1AF8", 1726.0),
    (0x05, "410541", 25),
    (0x0D, "410D3C", 60),
    (0x04, "410480", 128 * 100 / 255),
    (0x11, "411180", 128 * 100 / 255),
    (0x0F, "410F3C", 20),
    (0x07, "410780", 0.0),
    (0x06, "410664", -21.875),
    (0x2F, "412FFF", 100.0),
    (0x42, "41423A98", 15.0),
    (0xA6, "41A60001E240", 12345.6),
    (0x1F, "411F0E10", 3600),
])
def test_decoding(pid, reply, expected):
    elm = elm_with({f"01{pid:02X}": reply + "\r\r"})
    assert elm.read(pid) == pytest.approx(expected)


def test_echo_is_ignored_and_spaces_are_tolerated():
    elm = elm_with({"010C": "010C\r41 0C 1A F8 \r\r"})
    assert elm.read(0x0C) == 1726.0


def test_several_computers_answering():
    elm = elm_with({"010D": "410D3C\r410D3C\r\r"})
    assert elm.read(0x0D) == 60


def test_no_data_and_short_answers_are_none():
    elm = elm_with({"0105": "NO DATA\r\r", "010C": "410C1A\r\r", "010D": "garbage\r\r"})
    assert elm.read(0x05) is None
    assert elm.read(0x0C) is None  # one byte where two were needed
    assert elm.read(0x0D) is None


def test_ignition_off_mid_poll():
    with pytest.raises(obd.NoVehicle):
        elm_with({"010C": "UNABLE TO CONNECT\r\r"}).read(0x0C)


def test_status():
    assert elm_with({"0101": "410182000000\r\r"}).read_status() == (True, 2)
    assert elm_with({"0101": "410100000000\r\r"}).read_status() == (False, 0)
    assert elm_with({"0101": "NO DATA\r\r"}).read_status() is None


@pytest.mark.parametrize("reply,expected", [("12.4V\r\r", 12.4), ("14.1V", 14.1), ("13\r\r", 13.0),
                                            ("?\r\r", None)])
def test_battery_voltage(reply, expected):
    assert elm_with({"ATRV": reply}).battery_voltage() == expected


@pytest.mark.parametrize("b1,b2,code", [
    (0x01, 0x33, "P0133"), (0x04, 0x20, "P0420"), (0x20, 0x96, "P2096"), (0x43, 0x00, "C0300"),
    (0x81, 0x00, "B0100"), (0xC1, 0x00, "U0100"), (0x03, 0x00, "P0300"), (0x01, 0x71, "P0171"),
])
def test_decode_dtc(b1, b2, code):
    assert obd.decode_dtc(b1, b2) == code


def test_dtcs_can_single_frame_uses_the_count():
    elm = elm_with({"03": "43020133020000\r\r"})
    assert elm.read_dtcs() == ["P0133", "P0200"]


def test_dtcs_can_none():
    assert elm_with({"03": "4300\r\r"}).read_dtcs() == []
    assert elm_with({"03": "NO DATA\r\r"}).read_dtcs() == []


def test_dtcs_can_multi_frame_matches_real_adapter_layout():
    elm = elm_with({"03": "00A\r0: 430301330200\r1: 03000000\r\r"})
    assert elm.read_dtcs() == ["P0133", "P0200", "P0300"]


def test_dtcs_non_can_stops_at_padding():
    elm = elm_with({"03": "43013302000000\r\r"}, can=False)
    assert elm.read_dtcs() == ["P0133", "P0200"]


def test_dtcs_two_computers_are_merged_without_duplicates():
    elm = elm_with({"03": "430201330420 00\r43010133\r\r"})
    assert elm.read_dtcs() == ["P0133", "P0420"]


def test_pending_and_permanent_use_their_own_modes():
    elm = elm_with({"07": "47010171000000\r\r", "0A": "4A00\r\r"})
    assert elm.read_dtcs("pending") == ["P0171"]
    assert elm.read_dtcs("permanent") == []


def test_never_sends_a_command_that_changes_the_car():
    adapter = FakeAdapter({"0100": "4100BE3FA813\r", "ATDPN": "A6\r", "0120": "412000000000\r",
                           "0101": "410182000000\r", "03": "4300\r", "07": "4700\r"})
    elm = obd.Elm327(adapter)
    elm.initialize()
    elm.connect_vehicle()
    for pid in obd.PIDS:
        elm.read(pid)
    elm.read_status()
    elm.read_dtcs("stored")
    elm.read_dtcs("pending")
    elm.battery_voltage()
    allowed = ("AT", "01", "03", "07", "0A")
    assert all(c.startswith(allowed) for c in adapter.sent), adapter.sent
    assert "04" not in adapter.sent  # mode 04 clears codes
