"""Beeps for reminders. Uses a small buzzer on a GPIO pin if one is fitted."""
import os
import threading
import time


class NullBuzzer:
    """No buzzer fitted (or running on a laptop). Remembers what it was asked to do."""

    def __init__(self):
        self.calls: list[int] = []

    def beep(self, times: int = 1) -> None:
        self.calls.append(times)


class GpioBuzzer:
    def __init__(self, pin: int):
        from gpiozero import Buzzer
        self._buzzer = Buzzer(pin)

    def beep(self, times: int = 1) -> None:
        def run():
            for _ in range(times):
                self._buzzer.on()
                time.sleep(0.2)
                self._buzzer.off()
                time.sleep(0.2)
        threading.Thread(target=run, daemon=True).start()


def make_buzzer():
    """A GPIO buzzer if BUZZER_PIN is set and gpiozero works, otherwise a silent stand-in."""
    pin = os.environ.get("BUZZER_PIN")
    if pin:
        try:
            return GpioBuzzer(int(pin))
        except Exception as exc:  # not a Pi, library missing, bad pin
            print(f"Buzzer on pin {pin} is not available ({exc}); alerts are silent.")
    return NullBuzzer()
