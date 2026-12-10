"""Read-only client for ELM327 OBD-II adapters.

This only ever asks the car questions (modes 01, 03, 07 and 0A). It never sends
the clear-codes command (mode 04) or anything else that changes the car.

The transport is separate from the protocol so the protocol can be tested
without a car: SerialTransport talks to a real adapter (USB, or Bluetooth
bound to /dev/rfcomm0), and tests use a fake that answers like an adapter.
"""
import re
import time
from typing import Callable, Optional, Protocol


class ObdError(Exception):
    """Something went wrong talking to the adapter or the car."""


class AdapterNotFound(ObdError):
    """The serial port is missing or the adapter did not answer."""


class ObdTimeout(ObdError):
    """The adapter stopped answering partway through a command."""


class NoVehicle(ObdError):
    """The adapter works but the car's computer is not answering (ignition off?)."""


class Transport(Protocol):
    def send(self, command: str, timeout: float) -> str:
        """Send one command and return everything the adapter said before its '>' prompt."""

    def close(self) -> None: ...


class SerialTransport:
    """A real adapter on a serial port such as /dev/ttyUSB0 or /dev/rfcomm0."""

    def __init__(self, port: str, baud: int = 38400):
        try:
            import serial
        except ImportError as exc:
            raise AdapterNotFound("pyserial is not installed (pip install pyserial)") from exc
        try:
            self._ser = serial.Serial(port, baudrate=baud, timeout=0.1, write_timeout=2)
        except (serial.SerialException, OSError) as exc:
            raise AdapterNotFound(f"Could not open {port}: {exc}") from exc

    def send(self, command: str, timeout: float = 3.0) -> str:
        import serial
        try:
            self._ser.reset_input_buffer()
            self._ser.write(command.encode("ascii") + b"\r")
            buf = b""
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                chunk = self._ser.read(256)
                if chunk:
                    buf += chunk
                    if b">" in buf:
                        return buf.replace(b">", b"").decode("ascii", "ignore")
        except (serial.SerialException, OSError) as exc:
            raise AdapterNotFound(f"Lost the adapter: {exc}") from exc
        raise ObdTimeout(f"No answer to {command!r} within {timeout:.0f} s")

    def close(self) -> None:
        try:
            self._ser.close()
        except Exception:
            pass


class SocketTransport:
    """An adapter reached over a network or Bluetooth socket (see open_target)."""

    def __init__(self, sock):
        self._sock = sock
        self._sock.settimeout(0.1)

    def send(self, command: str, timeout: float = 3.0) -> str:
        import socket
        try:
            self._drain()
            self._sock.sendall(command.encode("ascii") + b"\r")
            buf = b""
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                try:
                    chunk = self._sock.recv(256)
                except socket.timeout:
                    continue
                if not chunk:
                    raise AdapterNotFound("The adapter closed the connection")
                buf += chunk
                if b">" in buf:
                    return buf.replace(b">", b"").decode("ascii", "ignore")
        except OSError as exc:
            raise AdapterNotFound(f"Lost the adapter: {exc}") from exc
        raise ObdTimeout(f"No answer to {command!r} within {timeout:.0f} s")

    def _drain(self) -> None:
        import socket
        try:
            while self._sock.recv(256):
                pass
        except (socket.timeout, BlockingIOError):
            pass

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass


def open_target(target: str) -> "Elm327":
    """Connect to an adapter and set it up.

    target is one of:
      /dev/ttyUSB0, /dev/rfcomm0, COM3     a serial port (USB adapters)
      bt:AA:BB:CC:DD:EE:FF[/channel]       Bluetooth (classic SPP), paired beforehand
      tcp:192.168.0.10:35000               Wi-Fi adapters
    """
    import socket
    kind, _, rest = target.partition(":")
    if kind == "tcp":
        host, _, port = rest.rpartition(":")
        try:
            sock = socket.create_connection((host, int(port)), timeout=4)
        except (OSError, ValueError) as exc:
            raise AdapterNotFound(f"Could not reach the adapter at {rest}: {exc}") from exc
    elif kind == "bt":
        mac, _, channel = rest.partition("/")
        try:
            sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
            sock.settimeout(8)
            sock.connect((mac, int(channel or 1)))
        except AttributeError as exc:
            raise AdapterNotFound("This Python has no Bluetooth support. Use a /dev/rfcomm0 "
                                  "port or a USB adapter instead.") from exc
        except (OSError, ValueError) as exc:
            raise AdapterNotFound(f"Could not connect to {mac}: {exc}. Is it paired?") from exc
    else:
        return open_serial(target)
    elm = Elm327(SocketTransport(sock))
    try:
        elm.initialize()
    except ObdError:
        elm.close()
        raise
    return elm


def open_serial(port: str, bauds=(38400, 115200, 9600)) -> "Elm327":
    """Open the port, trying the usual adapter speeds until one answers."""
    last: Optional[Exception] = None
    for baud in bauds:
        transport = SerialTransport(port, baud)
        elm = Elm327(transport)
        try:
            elm.initialize()
            return elm
        except ObdError as exc:
            last = exc
            transport.close()
    raise AdapterNotFound(f"{port} did not answer like an ELM327 adapter ({last})")


# --- Decoding ---------------------------------------------------------------

def _u16(d: bytes) -> int:
    return (d[0] << 8) | d[1]


# pid -> (name, number of data bytes, decoder)
PIDS: dict[int, tuple[str, int, Callable[[bytes], float]]] = {
    0x04: ("load_pct", 1, lambda d: d[0] * 100 / 255),
    0x05: ("coolant_c", 1, lambda d: d[0] - 40),
    0x06: ("stft_pct", 1, lambda d: d[0] * 100 / 128 - 100),
    0x07: ("ltft_pct", 1, lambda d: d[0] * 100 / 128 - 100),
    0x0C: ("rpm", 2, lambda d: _u16(d) / 4),
    0x0D: ("speed_kmh", 1, lambda d: d[0]),
    0x0F: ("intake_c", 1, lambda d: d[0] - 40),
    0x11: ("throttle_pct", 1, lambda d: d[0] * 100 / 255),
    0x1F: ("runtime_s", 2, lambda d: _u16(d)),
    0x2F: ("fuel_pct", 1, lambda d: d[0] * 100 / 255),
    0x42: ("module_v", 2, lambda d: _u16(d) / 1000),
    0x5C: ("oil_c", 1, lambda d: d[0] - 40),
    0xA6: ("odometer_km", 4, lambda d: int.from_bytes(d[:4], "big") / 10),
}

_NO_ANSWER = ("NO DATA", "STOPPED")
_NO_CAR = ("UNABLE TO CONNECT", "BUS INIT", "CAN ERROR", "BUS ERROR", "BUS BUSY",
           "FB ERROR", "DATA ERROR", "LV RESET", "ERR")
_HEX = re.compile(r"^[0-9A-F]+$")


def decode_dtc(b1: int, b2: int) -> str:
    """Two bytes -> a code such as P0420."""
    letter = "PCBU"[b1 >> 6]
    return f"{letter}{(b1 >> 4) & 3}{b1 & 0xF:X}{b2 >> 4:X}{b2 & 0xF:X}"


class Elm327:
    """The adapter protocol. Methods raise ObdError subclasses on failure."""

    def __init__(self, transport: Transport):
        self.t = transport
        self.is_can = False
        self.supported: set[int] = set()

    def close(self) -> None:
        self.t.close()

    # -- plumbing --
    def _lines(self, command: str, timeout: float = 2.0) -> list[str]:
        raw = self.t.send(command, timeout)
        lines = [ln.strip().upper() for ln in re.split(r"[\r\n]+", raw) if ln.strip()]
        squashed = command.replace(" ", "").upper()
        if lines and lines[0].replace(" ", "") == squashed:  # the adapter echoed us
            lines = lines[1:]
        return lines

    @staticmethod
    def _raise_for_errors(lines: list[str]) -> None:
        text = " ".join(lines)
        if any(e in text for e in _NO_CAR):
            raise NoVehicle(lines[-1] if lines else "no answer")

    # -- setup --
    def initialize(self) -> None:
        """Reset the adapter and set it up for plain, short answers."""
        reply = " ".join(self._lines("ATZ", 5.0))
        if not reply:
            raise AdapterNotFound("The adapter did not answer ATZ")
        for command in ("ATE0", "ATL0", "ATS0", "ATH0", "ATSP0"):
            self._lines(command)

    def connect_vehicle(self) -> set[int]:
        """Find the car's protocol and which values it can report."""
        lines = self._lines("0100", 12.0)
        self._raise_for_errors(lines)
        if any(any(n in ln for n in _NO_ANSWER) for ln in lines):
            raise NoVehicle("The car did not answer")
        proto = "".join(self._lines("ATDPN")).replace("A", "", 1)
        self.is_can = proto[:1] in ("6", "7", "8", "9")
        self.supported = self._read_supported(first=lines)
        if not self.supported:
            raise NoVehicle("The car answered but reported no supported values")
        return self.supported

    def _read_supported(self, first: Optional[list[str]] = None) -> set[int]:
        found: set[int] = set()
        for base in (0x00, 0x20, 0x40, 0x60, 0x80, 0xA0):
            data = self._data(f"{base:02X}", first if base == 0 else None)
            if data is None or len(data) < 4:
                break
            mask = int.from_bytes(data[:4], "big")
            found.update(base + i + 1 for i in range(32) if mask & (1 << (31 - i)))
            if not mask & 1:  # last bit: "the next range is supported too"
                break
        return found

    # -- reading values --
    def _data(self, pid: str, lines: Optional[list[str]] = None) -> Optional[bytes]:
        """Data bytes for a mode 01 PID, or None if the car has no answer for it."""
        if lines is None:
            lines = self._lines("01" + pid)
        self._raise_for_errors(lines)
        want = "41" + pid.upper()
        for ln in lines:
            ln = ln.replace(" ", "")
            if ln.startswith(want) and _HEX.match(ln) and len(ln) % 2 == 0:
                return bytes.fromhex(ln[len(want):])
        return None

    def read(self, pid: int) -> Optional[float]:
        """One decoded value, or None if unsupported or unavailable."""
        name, size, decode = PIDS[pid]
        data = self._data(f"{pid:02X}")
        if data is None or len(data) < size:
            return None
        return decode(data)

    def read_status(self) -> Optional[tuple[bool, int]]:
        """(check-engine light on, number of stored codes)."""
        data = self._data("01")
        if not data:
            return None
        return bool(data[0] & 0x80), data[0] & 0x7F

    def battery_voltage(self) -> Optional[float]:
        """Voltage at the OBD port. Works even when the car's computer is asleep."""
        text = " ".join(self._lines("ATRV"))
        match = re.search(r"(\d+(?:\.\d+)?)\s*V?", text)
        return float(match.group(1)) if match else None

    def read_dtcs(self, kind: str = "stored") -> list[str]:
        """Trouble codes. kind: 'stored' (mode 03), 'pending' (07) or 'permanent' (0A)."""
        mode, reply = {"stored": ("03", 0x43), "pending": ("07", 0x47),
                       "permanent": ("0A", 0x4A)}[kind]
        lines = self._lines(mode, 5.0)
        self._raise_for_errors(lines)
        responses: list[bytes] = []
        multi: list[tuple[int, bytes]] = []
        for ln in lines:
            if any(n in ln for n in _NO_ANSWER) or "SEARCHING" in ln:
                continue
            m = re.match(r"^([0-9A-F]):\s*(.*)$", ln)
            if m:  # one frame of a multi-frame answer
                idx, rest = int(m.group(1), 16), m.group(2).replace(" ", "")
                if idx == 0 and multi:
                    responses.append(b"".join(b for _, b in sorted(multi)))
                    multi = []
                if _HEX.match(rest) and len(rest) % 2 == 0:
                    multi.append((idx, bytes.fromhex(rest)))
                continue
            flat = ln.replace(" ", "")
            if re.fullmatch(r"[0-9A-F]{3}", flat):  # length header before frames
                continue
            if _HEX.match(flat) and len(flat) % 2 == 0:
                responses.append(bytes.fromhex(flat))
        if multi:
            responses.append(b"".join(b for _, b in sorted(multi)))

        codes: list[str] = []
        for resp in responses:
            if not resp or resp[0] != reply:
                continue
            body = resp[1:]
            if self.is_can:  # CAN answers start with a count of codes
                if not body:
                    continue
                body = body[1:1 + 2 * body[0]]
            for i in range(0, len(body) - 1, 2):
                if body[i] == 0 and body[i + 1] == 0:
                    if self.is_can:
                        continue
                    break
                code = decode_dtc(body[i], body[i + 1])
                if code not in codes:
                    codes.append(code)
        return codes
