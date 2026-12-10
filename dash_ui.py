"""The touchscreen display, drawn with pygame so it stays light enough for a Pi Zero 2 W.

Designed for an 800x480 screen and scaled to whatever size it is given. Everything
is tappable with a finger: no small targets, no gestures, no typing.
"""
import datetime as dt
from typing import Callable

import health
import units as U

BASE_W, BASE_H = 800, 480
TOP_H, TAB_H = 46, 70

BG = (14, 17, 23)
CARD = (26, 32, 42)
CARD2 = (40, 49, 64)
TEXT = (231, 236, 243)
MUTED = (150, 160, 175)
GREEN = (46, 170, 95)
YELLOW = (232, 170, 30)
ORANGE = (235, 120, 40)
RED = (222, 72, 72)
BLUE = (96, 150, 250)
GREY = (90, 98, 112)
LEVEL = {"ok": GREEN, "warn": YELLOW, "bad": RED, "unknown": GREY}
SEVERITY = {"low": GREEN, "moderate": YELLOW, "high": ORANGE, "critical": RED}
CONNECTION = {
    "connected": ("Connected", GREEN),
    "demo": ("Demo data", BLUE),
    "adapter_only": ("Waiting for the car", YELLOW),
    "no_adapter": ("No adapter", RED),
    "starting": ("Starting", GREY),
}
ROWS_PER_PAGE = 5


class DashUI:
    def __init__(self, get_view: Callable[[], dict], actions):
        """actions needs reset_oil() and configure(units=, interval_distance=, interval_days=)."""
        import pygame
        self.pg = pygame
        self.get_view = get_view
        self.actions = actions
        self.page = "home"
        self.detail: str | None = None
        self.offset = 0
        self.confirm = False
        self.s = 1.0
        self._fonts: dict = {}
        self._hits: list = []
        self.view: dict = {}

    # -- drawing helpers --
    def font(self, size: int):
        key = (size, round(self.s, 3))
        if key not in self._fonts:
            self._fonts[key] = self.pg.font.Font(None, max(10, round(size * self.s)))
        return self._fonts[key]

    def R(self, x, y, w, h):
        s = self.s
        return self.pg.Rect(round(x * s), round(y * s), round(w * s), round(h * s))

    def text(self, surf, s, size, color, x, y, anchor="topleft"):
        img = self.font(size).render(str(s), True, color)
        rect = img.get_rect()
        setattr(rect, anchor, (round(x * self.s), round(y * self.s)))
        surf.blit(img, rect)
        return rect

    def fit(self, s: str, size: int, max_w: float) -> str:
        font, limit = self.font(size), max_w * self.s
        if font.size(s)[0] <= limit:
            return s
        while s and font.size(s + "...")[0] > limit:
            s = s[:-1]
        return s.rstrip() + "..."

    def wrap(self, s: str, size: int, max_w: float, max_lines: int) -> list[str]:
        font, limit = self.font(size), max_w * self.s
        lines, line = [], ""
        for word in s.split():
            trial = f"{line} {word}".strip()
            if font.size(trial)[0] <= limit:
                line = trial
            else:
                lines.append(line)
                line = word
        if line:
            lines.append(line)
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            lines[-1] = self.fit(lines[-1] + " ...", size, max_w)
        return lines

    def box(self, surf, rect, color, radius=12):
        self.pg.draw.rect(surf, color, rect, border_radius=round(radius * self.s))

    def button(self, surf, x, y, w, h, label, cb, color=CARD2, fg=TEXT, size=30):
        rect = self.R(x, y, w, h)
        self.box(surf, rect, color)
        self.text(surf, label, size, fg, (x + w / 2), (y + h / 2), "center")
        self._hits.append((rect, cb))
        return rect

    def chip(self, surf, label, color, x, y, size=24, fg=BG):
        font = self.font(size)
        w = font.size(label)[0] / self.s + 22
        rect = self.R(x, y, w, size * 1.15 + 6)
        self.box(surf, rect, color, 14)
        self.text(surf, label, size, fg, x + w / 2, y + (size * 1.15 + 6) / 2, "center")
        return w

    # -- events --
    def click(self, pos) -> None:
        for rect, cb in reversed(self._hits):
            if rect.collidepoint(pos):
                cb()
                return

    def _go(self, page, detail=None):
        self.page, self.detail, self.offset = page, detail, 0

    # -- main draw --
    def draw(self, surf) -> None:
        self.s = surf.get_width() / BASE_W
        self.view = self.get_view()
        self._hits = []
        surf.fill(BG)
        self._topbar(surf)
        if self.page == "codes" and self.detail:
            self._code_detail(surf)
        else:
            {"home": self._home, "codes": self._codes, "oil": self._oil,
             "live": self._live}[self.page](surf)
        self._tabbar(surf)
        if self.confirm:
            self._confirm(surf)

    def _topbar(self, surf):
        v = self.view
        label, color = CONNECTION.get(v["state"], CONNECTION["starting"])
        self.pg.draw.circle(surf, color, (round(28 * self.s), round(TOP_H / 2 * self.s)),
                            round(8 * self.s))
        self.text(surf, label, 26, TEXT, 46, TOP_H / 2, "midleft")
        if v["state"] in ("connected", "demo"):
            self.text(surf, "Driving" if v["moving"] else "Parked", 24, MUTED,
                      BASE_W - 20, TOP_H / 2, "midright")

    def _tabbar(self, surf):
        v = self.view
        tabs = [("home", "Home", None), ("codes", "Codes", len(v["codes"]) or None),
                ("oil", "Oil", v["oil"]["level"] if v["oil"]["tracking"] and
                 v["oil"]["level"] != "ok" else None), ("live", "Live", None)]
        w = BASE_W / len(tabs)
        for i, (key, label, badge) in enumerate(tabs):
            x = i * w
            active = self.page == key
            rect = self.R(x + 4, BASE_H - TAB_H + 4, w - 8, TAB_H - 8)
            self.box(surf, rect, CARD2 if active else CARD)
            self.text(surf, label, 32, TEXT if active else MUTED, x + w / 2,
                      BASE_H - TAB_H / 2, "center")
            if badge is not None:
                color = RED if badge in ("due",) or isinstance(badge, int) and v["health"]["level"] == "bad" else YELLOW
                text = str(badge) if isinstance(badge, int) else "!"
                cx, cy = x + w / 2 + 52, BASE_H - TAB_H / 2 - 12
                self.pg.draw.circle(surf, color, (round(cx * self.s), round(cy * self.s)),
                                    round(13 * self.s))
                self.text(surf, text, 24, BG, cx, cy, "center")
            self._hits.append((rect, lambda k=key: self._go(k)))

    # -- home --
    def _home(self, surf):
        v, h = self.view, self.view["health"]
        connected = v["state"] in ("connected", "demo")
        if connected:
            color, headline = LEVEL[h["level"]], h["headline"]
            sub = h["problems"][0]["note"] if h["problems"] else "Everything I can read looks normal."
        else:
            color = YELLOW if v["state"] == "adapter_only" else GREY
            headline = {"adapter_only": "Waiting for the car", "no_adapter": "No adapter found"
                        }.get(v["state"], "Starting")
            sub = ("Turn the ignition on to read the car." if v["state"] == "adapter_only"
                   else v["message"])
        self.box(surf, self.R(16, 58, 768, 108), CARD)
        self.box(surf, self.R(16, 58, 14, 108), color, 7)
        self.text(surf, headline, 64, color if connected else TEXT, 46, 74)
        for i, line in enumerate(self.wrap(sub, 26, 720, 1)):
            self.text(surf, line, 26, MUTED, 46, 132 + i * 28)

        y = 178
        for item in (h["problems"][1:4] if connected else []):
            self.pg.draw.circle(surf, LEVEL[item["level"]], (round(34 * self.s),
                                round((y + 14) * self.s)), round(8 * self.s))
            line = self.fit(f"{item['name']}: {item['note']}", 26, 700)
            self.text(surf, line, 26, TEXT, 54, y + 14, "midleft")
            y += 34

        # tiles
        live, oil = v["live"], v["oil"]
        running = (live["rpm"] or 0) > 300
        b_level, _ = health.check_battery(live["battery_v"], running)
        c_level, _ = health.check_coolant(live["coolant_c"])
        tiles = [
            ("Battery", f"{live['battery_v']:.1f}" if live["battery_v"] is not None else "--", "V",
             LEVEL[b_level], "live"),
            ("Coolant", U.fmt_temp(live["coolant_c"], v["units"]), U.temp_unit(v["units"]),
             LEVEL[c_level], "live"),
        ]
        if oil["tracking"]:
            left = U.fmt_distance(max(0, oil["remaining_km"]), v["units"])
            tiles.append(("Oil change in", left, U.dist_unit(v["units"]),
                          {"ok": GREEN, "soon": YELLOW, "due": RED}[oil["level"]], "oil"))
        else:
            tiles.append(("Oil change", "Set up", "", GREY, "oil"))
        for i, (label, value, unit, color, target) in enumerate(tiles):
            x = 16 + i * 262
            rect = self.R(x, 290, 244, 106)
            self.box(surf, rect, CARD)
            self.text(surf, label, 24, MUTED, x + 16, 302)
            r = self.text(surf, value, 60 if len(value) < 7 else 44, color, x + 16, 330)
            self.text(surf, unit, 26, MUTED, r.right / self.s + 8, 362, "bottomleft")
            self._hits.append((rect, lambda t=target: self._go(t)))

    # -- codes --
    def _codes(self, surf):
        v = self.view
        codes = v["codes"]
        self.text(surf, "Trouble codes", 36, TEXT, 20, 58)
        if not codes:
            ok = v["state"] in ("connected", "demo")
            msg = "No stored trouble codes" if ok else v["message"]
            self.pg.draw.circle(surf, GREEN if ok else GREY, (round(400 * self.s),
                                round(190 * self.s)), round(46 * self.s))
            if ok:
                pts = [(378, 190), (395, 208), (426, 170)]
                self.pg.draw.lines(surf, BG, False, [(round(x * self.s), round(y * self.s))
                                                     for x, y in pts], round(10 * self.s))
            self.text(surf, msg, 34, TEXT, 400, 270, "center")
            return
        pages = (len(codes) + ROWS_PER_PAGE - 1) // ROWS_PER_PAGE
        self.offset = min(self.offset, (pages - 1) * ROWS_PER_PAGE)
        self.text(surf, f"{len(codes)} found", 26, MUTED, 250, 66)
        if pages > 1:
            self.button(surf, 560, 52, 100, 40, "Prev", lambda: self._page(-1), size=26)
            self.button(surf, 676, 52, 100, 40, "Next", lambda: self._page(1), size=26)
        for i, c in enumerate(codes[self.offset:self.offset + ROWS_PER_PAGE]):
            y = 100 + i * 61
            rect = self.R(16, y, 768, 55)
            self.box(surf, rect, CARD)
            self.box(surf, self.R(16, y, 10, 55), SEVERITY[c["severity"]], 5)
            self.text(surf, c["code"], 36, TEXT, 42, y + 27, "midleft")
            right = 750
            if c["pending"]:
                w = self.chip(surf, "pending", GREY, right - 100, y + 12, 22, TEXT)
                right -= w + 14
            self.text(surf, self.fit(c["title"], 26, right - 170), 26, MUTED, 160, y + 28, "midleft")
            self._hits.append((rect, lambda code=c["code"]: self._go("codes", code)))

    def _page(self, step):
        n = len(self.view["codes"])
        self.offset = max(0, min(self.offset + step * ROWS_PER_PAGE, n - 1))

    def _code_detail(self, surf):
        v = self.view
        c = next((x for x in v["codes"] if x["code"] == self.detail), None)
        self.button(surf, 16, 54, 120, 46, "Back", lambda: self._go("codes"), size=28)
        if c is None:
            self.text(surf, "That code has cleared.", 32, TEXT, 400, 240, "center")
            return
        self.text(surf, c["code"], 54, TEXT, 156, 76, "midleft")
        self.chip(surf, f"{c['severity']} severity", SEVERITY[c["severity"]], 330, 62, 26)
        if c["cost_range"] and not v["moving"]:
            self.text(surf, f"Repair: {c['cost_range']}", 26, MUTED, 784, 76, "midright")
        y = 110
        for line in self.wrap(c["title"], 30, 760, 2):
            self.text(surf, line, 30, TEXT, 20, y)
            y += 30
        y += 4

        def section(label, body, size=26, lines=2):
            nonlocal y
            if not body:
                return
            self.text(surf, label.upper(), 20, MUTED, 20, y)
            y += 20
            for line in self.wrap(body, size, 760, lines):
                self.text(surf, line, size, TEXT, 20, y)
                y += size + 3
            y += 6

        if v["moving"]:
            section("Safe to drive?", c["safe_to_drive"], 32, 4)
            self.box(surf, self.R(16, 338, 768, 62), CARD)
            self.text(surf, "Full details appear when the car is stopped.", 26, MUTED,
                      400, 369, "center")
            return
        section("What it means", c["plain_english"], 26, 2)
        section("Safe to drive?", c["safe_to_drive"], 26, 2)
        section("Common causes", ", ".join(c["common_causes"]), 24, 2)
        section("Check next", ", ".join(c["next_checks"]), 24, 2)
        if c["misdiagnosis_notes"] and y < 340:
            section("Before buying parts", c["misdiagnosis_notes"], 24, 2)

    # -- oil --
    def _oil(self, surf):
        v, oil, units = self.view, self.view["oil"], self.view["units"]
        du = U.dist_unit(units)
        self.box(surf, self.R(16, 58, 500, 336), CARD)
        self.text(surf, "Oil change", 30, MUTED, 36, 74)
        if not oil["tracking"]:
            self.text(surf, "Not set up yet", 54, TEXT, 36, 130)
            for i, line in enumerate(self.wrap(
                    "When you change the oil, tap the green button. The unit then counts the "
                    "miles and days for you.", 28, 460, 4)):
                self.text(surf, line, 28, MUTED, 36, 200 + i * 32)
        else:
            color = {"ok": GREEN, "soon": YELLOW, "due": RED}[oil["level"]]
            word = {"ok": "OK", "soon": "Due soon", "due": "Due now"}[oil["level"]]
            self.chip(surf, word, color, 376, 70, 28)
            left = oil["remaining_km"]
            r = self.text(surf, U.fmt_distance(abs(left), units), 110, color, 36, 106)
            label = f"{du} {'left' if left >= 0 else 'overdue'}"
            self.text(surf, label, 34, MUTED, r.right / self.s + 12, 180, "bottomleft")
            bar = self.R(36, 222, 460, 26)
            self.box(surf, bar, CARD2, 13)
            fill = bar.copy()
            fill.width = max(round(bar.height), round(bar.width * oil["fraction_used"]))
            self.box(surf, fill, color, 13)
            used = U.fmt_distance(oil["distance_km"], units)
            self.text(surf, f"{used} {du} driven since the last change", 26, TEXT, 36, 262)
            if oil["days_left"] is not None:
                days = oil["days_left"]
                s = f"{days} days left" if days >= 0 else f"{-days} days overdue"
                self.text(surf, s, 26, TEXT, 36, 296)
            elif not oil["date_trusted"]:
                for i, line in enumerate(self.wrap(
                        "Date counting is off: this unit has no clock. Open the phone page "
                        "to set it, or fit a clock module.", 22, 460, 2)):
                    self.text(surf, line, 22, YELLOW, 36, 296 + i * 24)
            src = "from the car's odometer" if oil["source"] == "odometer" else "from trip distance"
            self.text(surf, f"Counted {src}", 22, MUTED, 36, 360)

        self.button(surf, 536, 58, 248, 76, "I changed the oil", lambda: setattr(self, "confirm", True),
                    color=GREEN, fg=BG, size=30)
        step = 500 if units == "imperial" else 1000
        dist = round(U.km_to_user(oil["interval_km"], units))
        self.text(surf, "Change every", 24, MUTED, 536, 150)
        self.button(surf, 536, 176, 60, 54, "-", lambda: self._set(interval_distance=dist - step), size=40)
        self.text(surf, f"{dist:,} {du}", 28, TEXT, 660, 203, "center")
        self.button(surf, 724, 176, 60, 54, "+", lambda: self._set(interval_distance=dist + step), size=40)
        days = oil["interval_days"]
        self.button(surf, 536, 240, 60, 54, "-", lambda: self._set(interval_days=days - 30), size=40)
        self.text(surf, f"{days} days", 28, TEXT, 660, 267, "center")
        self.button(surf, 724, 240, 60, 54, "+", lambda: self._set(interval_days=days + 30), size=40)
        other = "metric" if units == "imperial" else "imperial"
        self.button(surf, 536, 318, 248, 76, f"Units: {units}", lambda: self._set(units=other),
                    size=28)

    def _set(self, **kw):
        try:
            self.actions.configure(**kw)
        except ValueError:
            pass  # out of range: ignore the tap

    def _confirm(self, surf):
        dim = self.pg.Surface(surf.get_size(), self.pg.SRCALPHA)
        dim.fill((0, 0, 0, 170))
        surf.blit(dim, (0, 0))
        self._hits = []
        self.box(surf, self.R(100, 120, 600, 240), CARD, 18)
        self.text(surf, "Reset the oil reminder?", 44, TEXT, 400, 170, "center")
        for i, line in enumerate(self.wrap(
                "Only do this after the oil has been changed. Counting starts again from today.",
                28, 520, 2)):
            self.text(surf, line, 28, MUTED, 400, 222 + i * 32, "center")
        self.button(surf, 130, 282, 260, 62, "Cancel", lambda: setattr(self, "confirm", False))
        self.button(surf, 410, 282, 260, 62, "Yes, reset", self._do_reset, color=GREEN, fg=BG)

    def _do_reset(self):
        self.actions.reset_oil()
        self.confirm = False

    # -- live --
    def _live(self, surf):
        v = self.view
        live, units = v["live"], v["units"]
        running = (live["rpm"] or 0) > 300
        b_level, _ = health.check_battery(live["battery_v"], running)
        c_level, _ = health.check_coolant(live["coolant_c"])
        _, ltft_note = health.check_trims(live["stft_pct"], live["ltft_pct"])
        t_level, _ = health.check_trims(live["stft_pct"], live["ltft_pct"])

        def pct(x):
            return "--" if x is None else f"{x:.0f}"

        tiles = [
            ("Speed", U.fmt_speed(live["speed_kmh"], units), U.speed_unit(units), TEXT),
            ("Engine speed", "--" if live["rpm"] is None else f"{live['rpm']:.0f}", "rpm", TEXT),
            ("Coolant", U.fmt_temp(live["coolant_c"], units), U.temp_unit(units), LEVEL[c_level]),
            ("Battery", "--" if live["battery_v"] is None else f"{live['battery_v']:.1f}", "V",
             LEVEL[b_level]),
            ("Engine load", pct(live["load_pct"]), "%", TEXT),
            ("Throttle", pct(live["throttle_pct"]), "%", TEXT),
            ("Fuel mixture", "--" if live["ltft_pct"] is None else f"{live['ltft_pct']:+.0f}", "%",
             LEVEL[t_level]),
            ("Intake air", U.fmt_temp(live["intake_c"], units), U.temp_unit(units), TEXT),
        ]
        for i, (label, value, unit, color) in enumerate(tiles):
            x, y = 16 + (i % 4) * 193, 58 + (i // 4) * 172
            self.box(surf, self.R(x, y, 181, 160), CARD)
            self.text(surf, label, 24, MUTED, x + 14, y + 14)
            r = self.text(surf, value, 62 if len(value) < 5 else 46, color, x + 14, y + 58)
            self.text(surf, unit, 26, MUTED, x + 14, y + 134, "bottomleft")


def run_display(ui: DashUI, fullscreen: bool = True, size=(BASE_W, BASE_H), fps: int = 10) -> None:
    """Open the window and run until the window is closed or Escape is pressed."""
    pg = ui.pg
    pg.init()
    flags = pg.FULLSCREEN if fullscreen else 0
    surf = pg.display.set_mode(size, flags)
    pg.display.set_caption("Car dash")
    if fullscreen:
        pg.mouse.set_visible(False)
    clock = pg.time.Clock()
    running = True
    while running:
        for event in pg.event.get():
            if event.type == pg.QUIT or (event.type == pg.KEYDOWN and event.key == pg.K_ESCAPE):
                running = False
            elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
                ui.click(event.pos)  # touches arrive as left clicks
        ui.draw(surf)
        pg.display.flip()
        clock.tick(fps)
    pg.quit()
