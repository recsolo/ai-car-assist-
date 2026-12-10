import pytest

pygame = pytest.importorskip("pygame")

from dash_ui import DashUI  # noqa: E402


class Actions:
    def __init__(self, dash):
        self.dash, self.calls = dash, []

    def reset_oil(self):
        self.calls.append("reset")
        self.dash.reset_oil()

    def configure(self, **kw):
        self.calls.append(kw)
        self.dash.configure(**kw)


@pytest.fixture
def ui_for(make_dash):
    pygame.init()

    def build(**snap):
        dash, mon, maint, buzzer = make_dash(**snap)
        actions = Actions(dash)
        ui = DashUI(dash.view, actions)
        surf = pygame.Surface((800, 480))
        ui.draw(surf)
        return ui, surf, dash, mon, actions
    return build


def center(ui, label_text):
    """Click the button whose label was drawn; found by capturing text draws."""
    raise NotImplementedError


def drawn_text(ui, surf):
    seen = []
    original = ui.text

    def spy(surface, s, *a, **kw):
        seen.append(str(s))
        return original(surface, s, *a, **kw)
    ui.text = spy
    ui.draw(surf)
    ui.text = original
    return " | ".join(seen)


@pytest.mark.parametrize("size", [(800, 480), (480, 320), (1024, 600), (320, 240)])
@pytest.mark.parametrize("page", ["home", "codes", "oil", "live"])
def test_every_page_draws_at_every_size(ui_for, page, size):
    ui, _, *_ = ui_for(codes=["P0300", "P0420"], pending=["P0171"], dtc_count=2)
    ui._go(page)
    ui.draw(pygame.Surface(size))


@pytest.mark.parametrize("state", ["starting", "no_adapter", "adapter_only", "demo"])
def test_every_connection_state_draws(ui_for, state):
    ui, surf, dash, mon, _ = ui_for()
    mon.snap.update(state=state, message="Some message", rpm=None, speed_kmh=None, coolant_c=None,
                    battery_v=12.5 if state == "adapter_only" else None)
    for page in ("home", "codes", "oil", "live"):
        ui._go(page)
        ui.draw(surf)


def test_tabs_switch_pages(ui_for):
    ui, surf, *_ = ui_for()
    for x, page in ((250, "codes"), (450, "oil"), (650, "live"), (100, "home")):
        ui.click((x, 445))
        assert ui.page == page
        ui.draw(surf)


def test_home_tiles_open_their_pages(ui_for):
    ui, surf, *_ = ui_for()
    ui.click((120, 340))
    assert ui.page == "live"
    ui._go("home")
    ui.draw(surf)
    ui.click((650, 340))
    assert ui.page == "oil"


def test_code_list_and_detail_flow(ui_for):
    ui, surf, *_ = ui_for(codes=["P0300", "P0420"], dtc_count=2)
    ui._go("codes")
    ui.draw(surf)
    ui.click((300, 127))
    assert ui.detail == "P0300"
    assert "worn spark plugs" in drawn_text(ui, surf)
    ui.click((70, 77))  # Back
    assert ui.detail is None and ui.page == "codes"


def test_detail_is_short_while_driving(ui_for):
    ui, surf, dash, mon, _ = ui_for(codes=["P0300"], dtc_count=1)
    ui._go("codes", "P0300")
    parked = drawn_text(ui, surf)
    assert "worn spark plugs" in parked and "Check next".upper() in parked
    mon.snap["speed_kmh"] = 80
    moving = drawn_text(ui, surf)
    assert "worn spark plugs" not in moving and "Drive as little as possible" in moving
    assert "when the car is stopped" in moving


def test_detail_for_a_code_that_cleared(ui_for):
    ui, surf, dash, mon, _ = ui_for(codes=["P0300"], dtc_count=1)
    ui._go("codes", "P0300")
    mon.snap["codes"] = []
    assert "has cleared" in drawn_text(ui, surf)


def test_unknown_code_detail_is_honest(ui_for):
    ui, surf, *_ = ui_for(codes=["P1234"], dtc_count=1)
    ui._go("codes", "P1234")
    text = drawn_text(ui, surf)
    assert "Not in the database yet" in text and "manufacturer-specific" in text


def test_many_codes_page_through(ui_for):
    codes = ["P0300", "P0301", "P0302", "P0303", "P0304", "P0420", "P0171"]
    ui, surf, *_ = ui_for(codes=codes, dtc_count=7)
    ui._go("codes")
    ui.draw(surf)
    assert "P0300" in drawn_text(ui, surf) and "P0171" not in drawn_text(ui, surf)
    ui.click((726, 72))  # Next
    text = drawn_text(ui, surf)
    assert "P0171" in text and "P0300" not in text
    ui.click((610, 72))  # Prev
    assert "P0300" in drawn_text(ui, surf)


def test_oil_reset_needs_a_confirmation(ui_for):
    ui, surf, dash, mon, actions = ui_for()
    ui._go("oil")
    ui.draw(surf)
    ui.click((650, 96))               # I changed the oil
    ui.draw(surf)
    assert ui.confirm and actions.calls == []
    ui.click((260, 313))              # Cancel
    assert not ui.confirm and actions.calls == []
    ui.draw(surf)
    ui.click((650, 96))
    ui.draw(surf)
    ui.click((540, 313))              # Yes, reset
    assert actions.calls == ["reset"] and dash.view()["oil"]["tracking"]


def test_a_tap_behind_the_dialog_does_nothing(ui_for):
    ui, surf, dash, mon, actions = ui_for()
    ui._go("oil")
    ui.draw(surf)
    ui.click((650, 96))
    ui.draw(surf)
    ui.click((650, 360))              # the Units button, hidden behind the dialog's dim layer
    assert actions.calls == [] and ui.confirm


def test_oil_settings_buttons(ui_for):
    ui, surf, dash, mon, actions = ui_for()
    ui._go("oil")
    ui.draw(surf)
    ui.click((754, 203))              # distance +
    ui.draw(surf)
    assert round(dash.view()["oil"]["interval_km"] / 1.609344) == 5500
    ui.click((566, 267))              # days -
    ui.draw(surf)
    assert dash.view()["oil"]["interval_days"] == 150
    ui.click((660, 356))              # units
    ui.draw(surf)
    assert dash.view()["units"] == "metric"


def test_out_of_range_taps_are_ignored(ui_for):
    ui, surf, dash, mon, actions = ui_for()
    dash.configure(interval_days=30)
    ui._go("oil")
    for _ in range(4):
        ui.draw(surf)
        ui.click((566, 267))          # days - keeps going below the minimum
    assert dash.view()["oil"]["interval_days"] == 30 - 30 + 7 or dash.view()["oil"]["interval_days"] >= 7


def test_oil_page_before_setup_and_when_overdue(ui_for):
    ui, surf, dash, mon, actions = ui_for()
    ui._go("oil")
    assert "Not set up yet" in drawn_text(ui, surf)
    dash.reset_oil()
    dash.maintenance.state["distance_km"] = dash.maintenance.state["interval_km"] + 160.9
    text = drawn_text(ui, surf)
    assert "overdue" in text and "Due now" in text


def test_oil_page_explains_an_untrusted_clock(ui_for):
    ui, surf, dash, mon, _ = ui_for(trusted=False)
    dash.clock._ntp_synced = lambda: False
    dash.clock._has_rtc = False
    dash.reset_oil()
    ui._go("oil")
    assert "no clock" in drawn_text(ui, surf)


def test_metric_units_show_on_screen(ui_for):
    ui, surf, dash, mon, _ = ui_for()
    dash.configure(units="metric")
    ui._go("live")
    text = drawn_text(ui, surf)
    assert "km/h" in text and "°C" in text and "mph" not in text
