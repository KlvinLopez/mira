"""Offline tests for click snapping (snap.py): UI Automation is faked as rectangles."""

import sys
import time
from pathlib import Path

import pytest

BUTTON, EDIT, LINK, ROW, TAB, TEXT, PANE, STRIP, BAR = 50000, 50004, 50005, 50007, 50019, 50020, 50033, 50018, 50021


class _FakeDesktop:
    """UI Automation as rectangles: at a point, the deepest element is the smallest one holding
    it and its parents are the larger ones; a window in `over` hides what is under it. Counts the
    elements it is asked to read."""

    def __init__(self, *elements, over=(), fail=False):
        from mira import snap

        self.elements, self.fail, self.reads = list(elements), fail, 0
        self.over = [snap.Element(PANE, r) for r in over]
        self.root = snap.Element(PANE, (-5000, -5000, 5000, 5000))

    def chain_at(self, x, y):
        if self.fail:
            raise OSError("UI Automation: element not available")
        on_top = [e for e in self.over if e.contains(x, y)]
        holding = on_top or sorted((e for e in self.elements if e.contains(x, y)),
                                   key=lambda e: e.size[0] * e.size[1])
        for e in holding + [self.root]:
            self.reads += 1
            yield e


def _snapper(desk, snap_px=24, **kw):
    from mira import snap

    return snap.Snapper(desk.chain_at, snap_px, **kw)


def _el(kind, left, top, right, bottom, **kw):
    from mira import snap

    return snap.Element(kind, (left, top, right, bottom), **kw)


FAR = 10**9  # a deadline that never comes


def test_snap_looks_no_farther_than_snap_px():
    from mira import snap

    inner, outer = snap.rings_around(500, 500, 24)
    assert len(inner) == 4 and len(outer) == 8
    assert all(abs(((x - 500) ** 2 + (y - 500) ** 2) ** 0.5 - 12) < 1 for x, y in inner)
    assert all(abs(((x - 500) ** 2 + (y - 500) ** 2) ** 0.5 - 24) < 1 for x, y in outer)
    assert (500, 488) in inner and (500, 512) in inner  # straight up and down: short tabs are missed that way


def test_a_small_button_under_the_gaze_is_clicked_in_its_middle():
    desk = _FakeDesktop(_el(BUTTON, 100, 100, 130, 130), _el(BAR, 0, 90, 1920, 140))
    s = _snapper(desk).find(104, 126, FAR)
    assert s.at == (114, 114) and s.why == "Button 30x30"


def test_a_tab_missed_by_a_few_millimetres_gets_the_click():
    # Brave's tab strip, and its toolbar with the address bar under it: the gaze lands 8 px under a tab.
    desk = _FakeDesktop(_el(TAB, 200, 0, 274, 40), _el(STRIP, 0, 0, 1920, 40),
                        _el(EDIT, 300, 46, 1200, 74), _el(BAR, 0, 40, 1920, 80))
    s = _snapper(desk).find(230, 48, FAR)
    assert s.at == (236, 19) and s.why == "TabItem 74x40"  # its middle: anywhere picks a tab, away from its X
    # looking at the address bar is looking at the address bar
    assert _snapper(desk).find(320, 50, FAR) == _snap_none("Edit under the gaze")


def _snap_none(why):
    from mira import snap

    return snap.Snap(None, why)


def test_the_nearest_of_two_buttons_wins():
    desk = _FakeDesktop(_el(BUTTON, 60, 90, 90, 120), _el(BUTTON, 112, 90, 142, 120), _el(BAR, 0, 80, 400, 130))
    s = _snapper(desk).find(103, 105, FAR)  # 13 px from the left one's edge, 9 px from the right one's
    assert s.at == (126, 104)


def test_a_links_text_leads_to_the_link():
    desk = _FakeDesktop(_el(LINK, 500, 500, 580, 520), _el(TEXT, 505, 502, 575, 518))
    s = _snapper(desk).find(510, 510, FAR)
    assert s.at == (512, 509) and s.why == "Hyperlink 80x20"  # its middle line, a little inside its start
    assert desk.reads <= 2 + 2  # text and link, twice (where you look, then the spot): never up to the desktop


def test_big_disabled_and_own_things_are_left_alone():
    big = _FakeDesktop(_el(BUTTON, 0, 0, 300, 200), _el(BUTTON, 305, 50, 330, 75))
    assert _snapper(big).find(290, 60, FAR) == _snap_none("Button under the gaze")  # a big one needs no help
    near = _FakeDesktop(_el(BUTTON, 100, 100, 130, 130, enabled=False), _el(BUTTON, 140, 70, 170, 100, ours=True))
    assert _snapper(near).find(135, 115, FAR) == _snap_none("nothing clickable near")


def test_a_wide_row_keeps_the_gaze_along_it():
    desk = _FakeDesktop(_el(ROW, 0, 300, 1000, 330))
    assert _snapper(desk).find(700, 336, FAR).at == (700, 314)  # into its middle line, not to x = 500
    assert _snapper(desk).find(3, 336, FAR).at == (12, 314)  # and a little inside its end


def test_a_button_half_under_another_window_is_clicked_where_it_was_seen():
    desk = _FakeDesktop(_el(BUTTON, 100, 100, 140, 140), over=[(90, 60, 160, 125)])
    s = _snapper(desk).find(120, 146, FAR)
    assert s.at == (120, 134) and s.why == "Button 40x40"  # its middle is under the window: not there


def test_no_snap_when_off_failing_or_too_slow():
    from mira import snap

    desk = _FakeDesktop(_el(BUTTON, 100, 100, 130, 130))
    assert _snapper(desk, snap_px=0).find(135, 115, FAR).at is None
    assert _snapper(_FakeDesktop(fail=True)).find(135, 115, FAR) == _snap_none("nothing clickable near")
    now = [0.0]

    def slow(x, y):  # every question takes the app 30 % of the budget
        now[0] += 0.3 * snap.BUDGET_S
        return desk.chain_at(x, y)

    s = snap.Snapper(slow, 24, clock=lambda: now[0]).find(135, 115, snap.BUDGET_S)
    assert s == _snap_none(snap.TOO_SLOW)  # half a ring is not enough to pick a button


def test_an_app_that_does_not_answer_never_holds_the_click():
    import threading

    from mira import snap

    answer = threading.Event()

    class _Hung:
        def chain_at(self, x, y):
            answer.wait(5)
            yield from ()

    snapping = snap.Snapping(24, budget_s=0.05, make=_Hung)
    t = time.perf_counter()
    s = snapping.snap(500, 500)
    assert s.at is None and s.why == snap.TOO_SLOW and time.perf_counter() - t < 0.5
    answer.set()
    snapping.close()


def test_snapping_off_when_ui_automation_cannot_start():
    from mira import snap

    def broken():
        raise OSError("no UI Automation here")

    snapping = snap.Snapping(24, make=broken)
    assert snapping.error and snapping.snap(10, 10).at is None
    snapping.close()


def test_rings_at_once_find_the_same_button():
    from concurrent.futures import ThreadPoolExecutor

    desk = _FakeDesktop(_el(TAB, 200, 0, 274, 40), _el(STRIP, 0, 0, 1920, 40), _el(BAR, 0, 40, 1920, 80))
    with ThreadPoolExecutor(4) as pool:
        assert _snapper(desk, pool=pool).find(230, 48, time.perf_counter() + 5).at == (236, 19)


class _SlowDesktop(_FakeDesktop):
    """An app that takes `delay` seconds to answer each question, like an idle Brave."""

    def __init__(self, *elements, delay):
        super().__init__(*elements)
        self.delay = delay

    def chain_at(self, x, y):
        time.sleep(self.delay)
        yield from super().chain_at(x, y)


def _brave_toolbar(**kw):
    kind = _SlowDesktop if "delay" in kw else _FakeDesktop
    return kind(_el(TAB, 200, 0, 274, 40), _el(STRIP, 0, 0, 1920, 40), _el(EDIT, 300, 46, 1200, 74),
                _el(BAR, 0, 40, 1920, 80), **kw)


def test_a_search_begun_while_you_look_lets_a_slow_app_snap_in_time():
    from mira import snap

    desk = _brave_toolbar(delay=0.06)  # 8 px under a tab: three rounds of questions, 0.18 s
    cold = snap.Snapping(24, make=lambda: desk)
    assert cold.snap(230, 48).why == snap.TOO_SLOW  # asked only at the press: past the budget
    cold.close()
    warm = snap.Snapping(24, make=lambda: desk)
    t = time.perf_counter()
    warm.look(230, 48)
    assert time.perf_counter() - t < 0.02  # looking never waits
    warm._look.future.result(timeout=2)  # done while you are still looking
    s = warm.snap(232, 50)  # the gaze moved a pixel or two within the fixation
    assert s.at == (236, 19) and s.why == "TabItem 74x40"
    assert s.ms < snap.BUDGET_S * 1000  # one question at the press: is the tab still there
    warm.close()


def test_a_button_gone_from_its_spot_is_searched_again():
    from mira import snap

    desk = _FakeDesktop(_el(BUTTON, 100, 100, 130, 130), _el(BAR, 0, 90, 1920, 160))
    snapping = snap.Snapping(24, make=lambda: desk)
    snapping.look(104, 126)
    assert snapping._look.future.result(timeout=2).at == (114, 114)
    desk.elements[0] = _el(BUTTON, 100, 120, 130, 150)  # the page scrolled 20 px before the press
    assert snapping.snap(104, 126).at == (114, 134)  # not where the button was a moment ago
    snapping.close()


def test_the_early_answer_is_only_for_its_spot_and_one_click():
    from mira import snap

    desk = _FakeDesktop(_el(BUTTON, 100, 100, 130, 130), _el(BUTTON, 400, 100, 430, 130))
    snapping = snap.Snapping(24, make=lambda: desk)
    snapping.look(104, 126)
    first = snapping._look.future
    first.result(timeout=2)
    assert snapping.snap(404, 126).at == (414, 114)  # you looked away before pressing
    snapping.look(104, 126)
    assert snapping._look.future is not first  # after a click the screen may change: search again
    snapping.close()


def test_looking_at_an_app_that_does_not_answer_holds_neither_mira_nor_the_click():
    import threading

    from mira import snap

    answer = threading.Event()

    class _Hung:
        def chain_at(self, x, y):
            answer.wait(5)
            yield from ()

    snapping = snap.Snapping(24, budget_s=0.05, make=_Hung)
    t = time.perf_counter()
    for _ in range(10):
        snapping.look(500, 500)  # every tick while the search hangs
    assert time.perf_counter() - t < 0.05
    s = snapping.snap(500, 500)
    assert s.why == snap.TOO_SLOW and time.perf_counter() - t < 0.5
    answer.set()
    snapping.close()


def _tab_with_its_x():
    # a Brave tab 220 px wide, its 16 px X near its right end, the toolbar under the tab strip
    return _FakeDesktop(_el(BUTTON, 392, 12, 408, 28), _el(TAB, 200, 0, 420, 40), _el(STRIP, 0, 0, 1920, 40),
                        _el(BAR, 0, 40, 1920, 80))


def test_a_look_on_the_edge_of_a_tabs_x_picks_the_tab_instead_of_closing_it():
    desk = _tab_with_its_x()
    s = _snapper(desk).find(394, 26, FAR)  # on the X, 2 px inside its corner: a look at the tab's end
    assert s.at == (309, 19) and s.why == "TabItem 220x40"
    s = _snapper(desk).find(400, 20, FAR)  # in the X's middle: you meant to close it
    assert s.at == (399, 19) and s.why == "Button 16x16"


def test_a_tabs_x_seen_only_around_the_gaze_stands_for_its_tab():
    from mira import snap

    desk = _tab_with_its_x()
    assert snap.target(desk.chain_at(400, 20), small_only=True).kind == TAB  # a ring point is not where you look
    assert snap.target(desk.chain_at(400, 20), at=(400, 20)).kind == BUTTON
    toolbar = _FakeDesktop(_el(BUTTON, 100, 48, 124, 72), _el(BAR, 0, 40, 1920, 80))
    assert snap.target(toolbar.chain_at(101, 50), at=(101, 50)).kind == BUTTON  # a small button in no tab


def test_the_ring_can_show_where_the_click_would_land_before_the_press():
    from mira import snap

    desk = _FakeDesktop(_el(BUTTON, 100, 100, 130, 130), _el(BAR, 0, 90, 1920, 160))
    snapping = snap.Snapping(24, make=lambda: desk)
    assert snapping.aimed_at(104, 126) is None  # nothing searched yet
    snapping.look(104, 126)
    snapping._look.future.result(timeout=2)
    assert snapping.aimed_at(105, 125) == (114, 114)  # the same fixation: that button's middle
    assert snapping.aimed_at(300, 126) is None  # another spot: not known
    snapping.snap(104, 126)
    assert snapping.aimed_at(104, 126) is None  # the click may have changed the screen
    snapping.close()


def test_while_it_searches_again_the_ring_keeps_the_last_answer():
    import threading

    from mira import snap

    gate = threading.Event()

    class _Desk(_FakeDesktop):
        hold = False

        def chain_at(self, x, y):
            if self.hold:
                gate.wait(5)
            yield from super().chain_at(x, y)

    desk = _Desk(_el(BUTTON, 100, 100, 130, 130), _el(BAR, 0, 90, 1920, 160))
    snapping = snap.Snapping(24, make=lambda: desk)
    snapping.look(104, 126)
    snapping._look.future.result(timeout=2)
    desk.hold = True
    snapping._look.started -= snap.REFRESH_S  # a second later, still looking there
    snapping.look(104, 126)
    assert not snapping._look.future.done()  # asking again
    assert snapping.aimed_at(104, 126) == (114, 114)  # the ring stays on the button meanwhile
    gate.set()
    snapping.close()


class _FakeSnapping:
    def __init__(self, at, why="Button 30x30"):
        self.at, self.why, self.asked = at, why, []

    def snap(self, x, y):
        from mira import snap

        self.asked.append((x, y))
        return snap.Snap(self.at, self.why)


def _clicker(monkeypatch, snapping, point=(100, -500)):
    """A Mira with only what a click needs, and the input it would send recorded."""
    from mira import app as core
    from mira import win

    sent = []
    monkeypatch.setattr(win, "button", lambda which, down: sent.append(("button", which, down)))
    monkeypatch.setattr(win, "move_pointer", lambda x, y: sent.append(("move", x, y)))
    monkeypatch.setattr(win, "pointer_pos", lambda: (7, 7))
    app = core.Mira.__new__(core.Mira)
    app.point, app.snapping = point, snapping
    app.clicks = app.snapped = app.too_slow = 0
    app._flash_at, app._flash_until = None, 0.0
    return app, sent, core.Press(0x22, "left_click", True, time.monotonic())


def test_a_presenter_click_lands_on_the_snapped_spot_and_the_flash_shows_it(monkeypatch):
    app, sent, press = _clicker(monkeypatch, _FakeSnapping((114, -490)))
    app._act(press)
    assert app.snapping.asked == [(100, -500)]  # asked about where you look
    assert sent == [("move", 114, -490), ("button", "left", True), ("button", "left", False)]
    assert app._flash_at == (114, -490)  # with ring = "click", the ring flashes where the click landed
    assert (app.clicks, app.snapped, app.too_slow) == (1, 1, 0)


def test_a_click_ui_automation_was_too_slow_for_lands_where_you_look(monkeypatch):
    from mira import snap

    app, sent, press = _clicker(monkeypatch, _FakeSnapping(None, snap.TOO_SLOW))
    app._act(press)
    assert sent[0] == ("move", 100, -500) and app._flash_at == (100, -500)
    assert (app.clicks, app.snapped, app.too_slow) == (1, 0, 1)


def test_without_snapping_or_gaze_the_click_is_as_before(monkeypatch):
    app, sent, press = _clicker(monkeypatch, None)
    app._act(press)
    assert sent[0] == ("move", 100, -500)
    snapping = _FakeSnapping((1, 1))
    app, sent, press = _clicker(monkeypatch, snapping, point=None)
    app._act(press)  # no gaze: where the pointer is, nothing asked
    assert sent == [("button", "left", True), ("button", "left", False)] and not snapping.asked
    assert app._flash_at == (7, 7)


def test_config_checks_snap_px(tmp_path):
    from mira import app as core

    p = tmp_path / "m.toml"
    p.write_text("snap_px = 24\n", encoding="utf-8")
    assert core.load_config(p)["snap_px"] == 24
    p.write_text("[buttons]\n", encoding="utf-8")
    assert core.load_config(p)["snap_px"] == 0  # not set: off
    for bad in ("-3", "2.5", '"24"', "500", "true"):
        p.write_text(f"snap_px = {bad}\n", encoding="utf-8")
        with pytest.raises(SystemExit, match="snap_px"):
            core.load_config(p)
