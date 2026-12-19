"""Offline tests for the lupa (lupa.py) and how Mira opens it, clicks through it and closes it."""

import sys
import time
from pathlib import Path

import pytest

from mira.screens import Screen

TOP = Screen(r"\\.\DISPLAY2", 0, -1080, 1920, 1080, False, "LEN61A6", (530, 300))
RELOAD = (110, -1020)  # Brave's reload button, 60 px under the top of the Tobii's screen


def test_the_lupa_sits_in_the_middle_and_shows_the_corner_you_looked_at():
    from mira import lupa

    v = lupa.plan(*RELOAD, TOP, zoom=3)
    assert v.image == (480, -810, 960, 540)  # half the screen, in its middle
    assert v.source == (0, -1080, 320, 180)  # a third of that, kept inside the screen at the corner
    on_lupa = (480 + 110 * 3 + 1, -810 + 60 * 3 + 1)
    assert v.to_real(*on_lupa) == RELOAD
    assert v.to_lupa(*RELOAD) == on_lupa  # the middle of the enlarged pixel
    assert v.to_real(479, -700) is None and v.covers(479, -700)  # on its frame: not the picture
    assert v.to_lupa(400, -500) is None  # not in what it shows


def test_the_lupa_round_trips_and_stays_inside_the_screen_at_every_corner():
    from mira import lupa

    for gaze in ((960, -540), (1919, -1), (0, -1), (1900, -1075)):
        v = lupa.plan(*gaze, TOP, zoom=4)
        sl, st, sw, sh = v.source
        assert TOP.left <= sl and sl + sw <= TOP.left + TOP.width and TOP.top <= st and st + sh <= TOP.top + TOP.height
        assert v.to_real(*v.to_lupa(*gaze)) == gaze
    v = lupa.plan(960, -540, TOP, zoom=4)
    assert v.source == (840, -607, 240, 135)  # in the middle: the gaze in the middle of what it shows


class _Lens:
    def __init__(self, ok=True):
        self.ok, self.opened, self.hidden = ok, [], 0

    def open(self, view):
        self.opened.append(view)
        return self.ok

    def hide(self):
        self.hidden += 1

    def hot(self, on):
        self.lit = on


class _Snapping:
    """Records where a click asked about, and whether the lupa was still open then."""

    def __init__(self, app, at=None, aimed=None):
        self.app, self.at, self.aimed, self.asked = app, at, aimed, []

    def snap(self, x, y):
        from mira import snap

        self.asked.append(((x, y), self.app.view is None))
        return snap.Snap(self.at, "Button 34x34" if self.at else "nothing clickable near")

    def aimed_at(self, x, y):
        return self.aimed


def _app(monkeypatch, point=RELOAD):
    from mira import app as core
    from mira import win

    sent = []
    monkeypatch.setattr(win, "button", lambda which, down: sent.append(("button", which, down)))
    monkeypatch.setattr(win, "move_pointer", lambda x, y: sent.append(("move", x, y)))
    monkeypatch.setattr(win, "pointer_pos", lambda: (7, 7))
    monkeypatch.setattr(win, "scroll", lambda notches: sent.append(("scroll", notches)))
    app = core.Mira.__new__(core.Mira)
    app.point, app.where, app.screens, app.screen = point, "DISPLAY2", [TOP], TOP
    app.ring, app.lens, app.snapping = None, _Lens(), None
    app.clicks = app.snapped = app.too_slow = 0
    app._flash_at, app._flash_until = None, 0.0
    app.log = core.ButtonLog(None)
    return app, sent


def _press(action):
    from mira import app as core

    return core.Press(0x74, action, False, time.monotonic(), modifier=0x10 if action == "zoom" else None)


def test_a_click_on_the_lupa_lands_on_the_real_spot_after_the_lupa_is_gone(monkeypatch):
    app, sent = _app(monkeypatch)
    app.snapping = _Snapping(app, at=(118, -1022))
    app._act(_press("zoom"))
    assert app.view is not None and app.lens.opened == [app.view]
    assert app.view.source[:2] == (0, -1080)
    app.point = app.view.to_lupa(112, -1019)  # you look at reload's picture in the lupa
    app._act(_press("left_click"))
    assert app.snapping.asked == [((112, -1019), True)]  # asked about the real spot, the lupa already hidden
    assert sent == [("move", 118, -1022), ("button", "left", True), ("button", "left", False)]
    assert app.view is None and app.lens.hidden == 1
    assert app._flash_at == (118, -1022) and (app.clicks, app.snapped) == (1, 1)


def test_the_lupa_closes_with_no_click_on_its_button_any_other_or_a_look_away(monkeypatch):
    app, sent = _app(monkeypatch)
    app._act(_press("zoom"))
    app._act(_press("zoom"))  # held again: never mind
    assert app.view is None and not sent
    app._act(_press("zoom"))
    app._act(_press("scroll_down"))  # any other button: closed first, then it does its thing
    assert app.view is None and sent == [("move", *RELOAD), ("scroll", -3)]
    sent.clear()
    app._act(_press("zoom"))
    app.point = (1700, -100)  # off the lupa: the click lands where you look, as without it
    app._act(_press("left_click"))
    assert app.view is None and sent[0] == ("move", 1700, -100)


def test_the_lupa_closes_by_itself_and_needs_a_gaze_to_open(monkeypatch):
    from mira import lupa

    app, sent = _app(monkeypatch, point=None)
    app._act(_press("zoom"))
    assert app.view is None and not app.lens.opened  # no gaze: nothing to enlarge
    app.point = RELOAD
    app._act(_press("zoom"))
    assert app._view_until - time.monotonic() == pytest.approx(lupa.OPEN_S, abs=0.5)
    app._view_until = time.monotonic() - 1  # ten seconds later
    app.presses, app.gaze_on, app.voice = {}, False, None
    app.tick()
    assert app.view is None
    failing, _ = _app(monkeypatch)
    failing.lens = _Lens(ok=False)  # the screen could not be copied
    failing._act(_press("zoom"))
    assert failing.view is None


def test_on_the_lupa_the_ring_shows_the_button_where_the_lupa_draws_it(monkeypatch):
    app, _ = _app(monkeypatch)
    app._act(_press("zoom"))
    app.point = app.view.to_lupa(*RELOAD)
    app.snapping = _Snapping(app, aimed=(114, -1018))
    assert app._aim() == RELOAD
    assert app._ring_spot() == app.view.to_lupa(114, -1018)
    app.point = (1700, -100)  # off the lupa
    assert app._ring_spot() == (114, -1018) and app._aim() == (1700, -100)


PRESENTER_PATH = r"\\?\HID#VID_1EA7&PID_1066&MI_00#8&2b1f&0&0000#{884b96c3-56ef-11d1-bc8c-00a0c91405dd}"
SHIFT_KEY, F5 = 0xA0, 0x74


def _hooked(monkeypatch):
    """An app whose keys go through the hook's decisions: back held = Shift+F5 = zoom."""
    from mira import win

    app, sent = _app(monkeypatch)
    monkeypatch.setattr(win, "_send", lambda *inputs: sent.append(("send", len(inputs))))
    app.presenter, app.presses, app.given_back = "VID_1EA7&PID_1066", {}, 0
    app.mapping, app.combos, app._modifiers_down = {0x21: "right_click"}, {(0x10, F5): "zoom"}, {}
    app.gaze_on, app.voice, app.gaze = True, None, None
    return app, sent


def test_holding_back_sends_shift_f5_and_opens_the_lupa(monkeypatch):
    """F5 has no button of its own: its press is held back all the same, and its release opens the lupa
    (before, the release went unseen, so the lupa never opened and F5 was typed later: a reload)."""
    app, sent = _hooked(monkeypatch)
    assert not app._on_key(SHIFT_KEY, True, False)  # Shift passes...
    assert app._on_key(F5, True, False)  # ...but F5 right after it is held back
    assert app._on_key(F5, True, False)  # and its repeats
    assert not app._on_key(F5, False, False)  # its release goes on, so Raw Input names the device
    assert not app._on_key(SHIFT_KEY, False, False)
    app._decide_keys(time.monotonic() + 0.1)  # not typed back while it waits for its device
    assert not sent
    app.on_raw(F5, True, PRESENTER_PATH)
    assert app.view is not None and not app.presses and not sent


def test_shift_f5_on_the_keyboard_still_reloads(monkeypatch):
    app, sent = _hooked(monkeypatch)
    app._on_key(SHIFT_KEY, True, False)
    app._modifiers_down[0x10] -= 0.3  # you hold Shift, then press F5
    assert not app._on_key(F5, True, False) and not app.presses and not sent
    app._on_key(SHIFT_KEY, False, False)
    assert app._on_key(SHIFT_KEY, True, False) is False and app._on_key(F5, True, False)  # quick: held back
    app._on_key(F5, False, False)
    app.on_raw(F5, True, r"\\?\ACPI#MSF0001#4&1f0f&0#{884b96c3-56ef-11d1-bc8c-00a0c91405dd}")
    assert app.view is None and app.given_back == 1  # from the keyboard: typed back


def test_config_checks_zoom(tmp_path):
    from mira import app as core

    p = tmp_path / "m.toml"
    p.write_text('[buttons]\n"Shift+F5" = "zoom"\n', encoding="utf-8")
    cfg = core.load_config(p)
    assert cfg["zoom"] == 3 and cfg["combos"] == {(0x10, 0x74): "zoom"}
    for bad in ("1", "7", "2.5", "true"):
        p.write_text(f"zoom = {bad}\n", encoding="utf-8")
        with pytest.raises(SystemExit, match="zoom"):
            core.load_config(p)


def test_the_lupas_big_x_sits_under_its_bottom_right_corner_where_aiming_is_easy():
    from mira import lupa

    v = lupa.plan(*RELOAD, TOP, zoom=3)
    wl, wt, ww, wh = v.window
    assert v.close == (wl + ww - lupa.CLOSE_PX, wt + wh + lupa.CLOSE_GAP, lupa.CLOSE_PX, lupa.CLOSE_PX)
    cx, cy = v.close[0] + 60, v.close[1] + 60
    assert v.on_close(cx, cy) and v.on_close(v.close[0] - 20, cy)  # a look a bit off still counts
    assert not v.on_close(v.close[0] - 30, cy) and v.covers(cx, cy) and v.to_real(cx, cy) is None
    _, sy, _, sh = TOP.left, TOP.top, TOP.width, TOP.height
    assert v.close[1] + lupa.CLOSE_PX < sy + sh  # on the screen, under the lupa


def test_looking_at_the_x_and_pressing_closes_the_lupa_with_no_click(monkeypatch):
    app, sent = _app(monkeypatch)
    app._act(_press("zoom"))
    x, y, side, _ = app.view.close
    app.point = (x + side // 2, y + side // 2)
    app._act(_press("left_click"))
    assert app.view is None and not sent and app.clicks == 0


def _steady(dwell, at, screen, start, seconds, step=0.03):
    t, opened = start, False
    while t < start + seconds:
        opened = dwell.feed(t, at, screen) or opened
        t += step
    return opened


def test_a_steady_look_at_a_hard_corner_opens_the_lupa_by_itself_once():
    from mira import lupa

    d = lupa.Dwell(["top-left", "top-right", "right"], 160, dwell_s=1.0)
    assert not _steady(d, RELOAD, TOP, 0.0, 0.9)  # not yet
    assert d.feed(1.0, (RELOAD[0] + 30, RELOAD[1] + 20), TOP)  # a second on it, trembling a little: opens
    assert not _steady(d, RELOAD, TOP, 1.1, 3.0)  # still there: not again
    assert not d.feed(4.2, (960, -540), TOP)  # you look away (the middle is no hard zone)...
    assert not _steady(d, RELOAD, TOP, 4.3, 0.9) and d.feed(5.3, RELOAD, TOP)  # ...and back: it can open again


def test_reading_along_an_edge_or_looking_at_easy_places_does_not_open_it():
    from mira import lupa

    d = lupa.Dwell(["top-left", "top-right", "right"], 160, dwell_s=1.0)
    assert not any(d.feed(i * 0.03, (1800, -900 + i * 4), TOP) for i in range(100))  # moving down the edge
    assert not _steady(d, (40, -540), TOP, 5.0, 3.0)  # the left edge measured fine: not a lupa zone
    assert not _steady(d, (960, -540), TOP, 9.0, 3.0)
    assert not _steady(lupa.Dwell([], 160), RELOAD, TOP, 0.0, 3.0)  # no zones: never by itself


def test_after_a_press_on_a_corner_button_the_lupa_waits_for_you_to_look_away():
    from mira import lupa

    d = lupa.Dwell(["top-left"], 160, dwell_s=1.0)
    _steady(d, RELOAD, TOP, 0.0, 0.5)
    d.pause(RELOAD)  # you clicked reload straight away
    assert not _steady(d, RELOAD, TOP, 0.6, 3.0)  # and watch it load: no lupa
    d.feed(4.0, (960, -540), TOP)
    assert _steady(d, RELOAD, TOP, 4.1, 1.2)


def test_mira_opens_the_lupa_by_itself_from_its_tick(monkeypatch):
    from mira import lupa

    app, sent = _app(monkeypatch)
    app.dwell = lupa.Dwell(["top-left"], 160, dwell_s=0.0)
    app.presses, app.gaze_on, app.voice, app.free, app.extensions = {}, True, None, False, []
    app.gaze = type("Gaze", (), {"since": lambda self, t: []})()
    app.filter = type("Filter", (), {"feed": lambda self, t, p: None, "current": lambda self, now: RELOAD})()
    app._seen_until = app._last_sample = time.monotonic() + 60
    app.tick()
    assert app.view is None
    app.tick()  # still on reload: opens
    assert app.view is not None and app.view.source[:2] == (0, -1080)


def test_none_does_nothing_but_close_the_lupa(monkeypatch):
    app, sent = _app(monkeypatch)
    app._act(_press("none"))
    assert not sent and app.view is None
    app._act(_press("zoom"))
    app._act(_press("none"))
    assert app.view is None and not sent


def test_config_checks_the_lupa_by_itself_and_the_scroll_speed(tmp_path):
    from mira import app as core

    p = tmp_path / "m.toml"
    p.write_text('lupa_zones = ["right"]\n', encoding="utf-8")
    cfg = core.load_config(p)
    assert (cfg["lupa_zone_px"], cfg["lupa_dwell_ms"], cfg["scroll_speed"]) == (160, 1000, 20)
    for bad in ('lupa_zones = ["middle"]', "lupa_dwell_ms = 100", "lupa_dwell_ms = 1.5", "scroll_speed = 0",
                "scroll_speed = 100", "lupa_zone_px = 2000"):
        p.write_text(bad + "\n", encoding="utf-8")
        with pytest.raises(SystemExit, match="lupa|scroll"):
            core.load_config(p)
