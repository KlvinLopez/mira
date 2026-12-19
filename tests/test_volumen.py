"""Offline tests for the volume keys as a wheel (volumen.py) and how Mira turns them into scrolling."""

import sys
import time
from pathlib import Path

from mira import volumen
from mira.volumen import Jump, Scroll

TICK = 0.03


def _run(s, start, end, held=lambda t: False):
    """Ticks from start to end; every scroll and jump they give."""
    out, t = [], start
    while t <= end + 1e-9:
        out += s.tick(t, held(t))
        t += TICK
    return out


def test_a_tap_scrolls_three_notches_and_nothing_more():
    s = volumen.Scroller()
    assert s.press(0.0, up=True) == [Scroll(360, tap=True)]
    assert _run(s, 0.03, 2.0) == []
    assert s.press(2.0, up=False) == [Scroll(-360, tap=True)]  # a tap down, later


def test_a_double_tap_goes_to_the_top_once_no_third_press_follows():
    s = volumen.Scroller()
    s.press(0.0, up=True)
    assert s.press(0.25, up=True) == []  # not yet: a third press would mean it is held
    assert _run(s, 0.27, 0.5) == []
    assert _run(s, 0.53, 1.0) == [Jump(True)]  # CONFIRM_S after the second
    s.press(3.0, up=False)
    s.press(3.2, up=False)
    assert _run(s, 3.23, 4.0) == [Jump(False)]  # to the bottom
    s.press(5.0, up=True)
    assert s.press(5.6, up=True) == [Scroll(360, tap=True)]  # too slow for a double tap: two taps


def _held_scrolls(moves):
    assert all(isinstance(m, Scroll) and not m.tap for m in moves)
    return [m.delta for m in moves]


def test_held_it_scrolls_fast_from_the_start_smoothly_and_stops_when_let_go():
    s = volumen.Scroller(speed=20)
    s.press(0.0, up=False)
    assert _run(s, 0.03, 0.27, held=lambda t: True) == []  # held, but not long enough yet
    first = _held_scrolls(_run(s, 0.3, 1.3, held=lambda t: True))
    _run(s, 1.33, 2.77, held=lambda t: True)
    later = _held_scrolls(_run(s, 2.8, 3.8, held=lambda t: True))
    assert first and all(-120 < d < 0 for d in first)  # down, in small steps
    assert -20 * 120 * 1.1 < sum(first) < -20 * 120 * 0.9  # full speed in its first second
    assert abs(sum(later) - sum(first)) < 120  # and no faster later
    assert _run(s, 3.83, 4.5) == [] and not s.holding  # let go: it stops at once


def test_a_presenter_that_repeats_a_held_key_as_taps_scrolls_on_without_jumping():
    s = volumen.Scroller()
    presses = [0.2 * i for i in range(10)]  # five taps a second for two seconds
    moves, t = [], 0.0
    while t < 2.6:
        if presses and t >= presses[0] - 1e-9:
            moves += s.press(presses.pop(0), up=True)
        moves += s.tick(t, held=False)
        t = round(t + TICK, 6)
    assert moves[0] == Scroll(360, tap=True)
    assert not any(isinstance(m, Jump) for m in moves)
    rest = _held_scrolls(moves[1:])
    assert sum(rest) > 2 * 360 and not s.holding  # it kept going, then stopped after the last one


def test_tap_then_hold_keeps_scrolling_instead_of_jumping():
    s = volumen.Scroller()
    s.press(0.0, up=True)
    s.press(0.25, up=True)
    moves = _run(s, 0.28, 1.5, held=lambda t: True)
    assert moves and not any(isinstance(m, Jump) for m in moves) and s.holding


def test_the_other_volume_key_ends_a_hold_and_taps_the_other_way():
    s = volumen.Scroller()
    s.press(0.0, up=True)
    _run(s, 0.03, 1.0, held=lambda t: True)
    assert s.holding
    assert s.press(1.05, up=False) == [Scroll(-360, tap=True)] and not s.holding


def _mira(monkeypatch, found):
    from mira import app as core
    from mira import snap
    from mira import win

    sent, asked, lines = [], [], []
    monkeypatch.setattr(win, "wheel", lambda delta: sent.append(("wheel", delta)))
    monkeypatch.setattr(win, "move_pointer", lambda x, y: sent.append(("move", x, y)))
    monkeypatch.setattr(win, "pointer_pos", lambda: (300, -400))
    monkeypatch.setattr(snap, "page_end", lambda x, y, up, done: (asked.append((x, y, up)), done(found, "")))
    monkeypatch.setattr(volumen, "BURST_GAP_S", 0)
    app = core.Mira.__new__(core.Mira)
    app.point, app.presenter, app.view = (300, -400), "VID_1EA7&PID_1066", None
    app.raw = type("Raw", (), {"consumer_held": lambda self, ids: False})()
    app.log = type("Log", (), {"write": lambda self, line: lines.append(line)})()
    vol_down = core.Press(0xAE, "scroll_down", False, time.monotonic())
    app._volume_press(vol_down)
    app._volume_press(vol_down)
    app._volume_tick(time.monotonic() + volumen.CONFIRM_S + 0.05)
    return sent, asked, lines


def test_a_double_tap_asks_the_page_itself_to_go_to_its_bottom(monkeypatch):
    sent, asked, lines = _mira(monkeypatch, ("Document", 12.0))
    assert asked == [(300, -400, False)]  # where the taps scrolled
    assert sent == [("move", 300, -400), ("wheel", -360)]  # only the first tap's wheel
    assert lines[-1] == "presenter volume twice -> Document to the bottom (was at 12 %)"


def test_where_nothing_answers_the_double_tap_turns_the_wheel_many_times(monkeypatch):
    sent, asked, lines = _mira(monkeypatch, None)
    turns = sent[2:]
    assert turns == [("wheel", -volumen.BURST_NOTCHES * 120)] * volumen.BURST_TURNS
    assert "with the wheel" in lines[-1]
