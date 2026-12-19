"""Offline tests for the help zones (zones.py) and where Mira shows its ring."""

import sys
from pathlib import Path

import pytest

from mira.screens import Screen

TOP = Screen(r"\\.\DISPLAY2", 0, -1080, 1920, 1080, False, "LEN61A6", (530, 300))
RELOAD = (110, -1020)  # Brave's reload button, 60 px under the top of the Tobii's screen


def test_corners_and_edges_of_a_screen():
    from mira import zones

    assert zones.inside(*RELOAD, TOP, ["top-left"], 160)
    assert not zones.inside(*RELOAD, TOP, ["top-right", "bottom-left"], 160)
    assert zones.inside(1890, -980, TOP, ["top-right"], 160)  # a side panel's X
    assert not zones.inside(960, -1020, TOP, ["top-left", "top-right"], 160)  # a tab mid-strip: easy
    assert zones.inside(960, -1020, TOP, ["top"], 160)
    assert zones.inside(159, -1000, TOP, ["left"], 160) and not zones.inside(160, -1000, TOP, ["left"], 160)
    assert zones.inside(1760, -500, TOP, ["right"], 160) and not zones.inside(1759, -500, TOP, ["right"], 160)
    assert zones.inside(960, -1, TOP, ["bottom"], 160)
    assert not zones.inside(*RELOAD, TOP, [], 160)


def test_config_checks_the_help_zones(tmp_path):
    from mira import app as core

    p = tmp_path / "m.toml"
    p.write_text("[buttons]\n", encoding="utf-8")
    cfg = core.load_config(p)
    assert (cfg["ring_zones"], cfg["ring_zone_px"], cfg["ring_on_target"]) == ([], 160, True)  # none unless asked
    p.write_text('ring_zones = ["top-left", "top-right"]\nring_zone_px = 200\nring_on_target = false\n',
                 encoding="utf-8")
    cfg = core.load_config(p)
    assert (cfg["ring_zones"], cfg["ring_zone_px"], cfg["ring_on_target"]) == (["top-left", "top-right"], 200, False)
    for bad, word in (('ring_zones = "top-left"', "ring_zones"), ('ring_zones = ["arriba"]', "ring_zones"),
                      ("ring_zone_px = 0", "ring_zone_px"), ("ring_zone_px = 2.5", "ring_zone_px"),
                      ('ring_on_target = "yes"', "ring_on_target")):
        p.write_text(bad + "\n", encoding="utf-8")
        with pytest.raises(SystemExit, match=word):
            core.load_config(p)


class _Ring:
    def __init__(self):
        self.shown = []

    def show_at(self, x, y, aiming=False):
        self.shown.append((x, y))

    def hide(self):
        self.shown.append(None)


class _Aimed:
    """What the search before the press found: where a click would land (None: not known yet)."""

    def __init__(self, spot):
        self.spot = spot

    def aimed_at(self, x, y):
        return self.spot


def _app(mode="click", zones=("top-left", "top-right"), spot=(98, -1018), point=RELOAD):
    from mira import app as core

    app = core.Mira.__new__(core.Mira)
    app.ring, app.ring_mode, app.point, app.where = _Ring(), mode, point, "DISPLAY2"
    app.screens, app.screen, app.ring_zones = [TOP], TOP, tuple(zones)
    app.snapping = _Aimed(spot)
    return app


def test_with_ring_click_the_ring_shows_only_in_a_help_zone_over_the_button():
    app = _app()
    app._show_ring(False, None)
    assert app.ring.shown == [(98, -1018)]  # over reload's middle, before the press
    app.point = (960, -500)
    app._show_ring(False, None)
    assert app.ring.shown[-1] is None  # the middle of the screen: no ring, as you like it


def test_in_a_help_zone_the_ring_waits_on_the_gaze_until_the_button_is_known():
    app = _app(spot=None)
    app._show_ring(False, None)
    assert app.ring.shown == [RELOAD]
    app = _app()
    app.ring_on_target = False  # ring_on_target = false: always where you look
    app._show_ring(False, None)
    assert app.ring.shown == [RELOAD]


def test_a_flash_shows_where_a_click_landed_even_in_a_help_zone():
    app = _app()
    app._show_ring(False, (100, -1015))
    assert app.ring.shown == [(100, -1015)]


def test_ring_always_shows_the_button_everywhere_and_no_zones_unless_set():
    app = _app(mode="always", zones=(), point=(960, -500), spot=(955, -490))
    app._show_ring(False, None)
    assert app.ring.shown == [(955, -490)]
    from mira import app as core

    assert core.Mira.ring_zones == ()  # a Mira made without zones in mira.toml has none
    app = _app(zones=())
    app._show_ring(False, None)
    assert app.ring.shown == [None]


def test_the_edge_test_dots_sit_on_the_edges_and_far_from_the_one_before():
    from mira import calibrate
    from mira import orillas

    grid = orillas.dots(TOP)
    assert len(grid) == 11 and sum(zone is None for _, zone, _, _ in grid) == 1  # one in the middle, to compare
    for _, zone, x, y in grid:
        assert 0 <= x < TOP.width and 0 <= y < TOP.height
        assert zone is None or zones_inside(x, y, zone)
    for (_, _, x0, y0), (_, _, x1, y1) in zip(grid, grid[1:]):
        # in the tracker's 0..1 units, as calibrate compares a hold with the last dot's gaze
        assert ((x1 - x0) / TOP.width) ** 2 + ((y1 - y0) / TOP.height) ** 2 > (2 * calibrate.AWAY_R) ** 2


def zones_inside(x, y, zone):
    from mira import zones

    return zones.inside(TOP.left + x, TOP.top + y, TOP, [zone], zones.DEFAULT_PX)


def test_the_edge_test_places_the_gaze_as_mira_does_without_keeping_it_on_the_screen(spanish):
    from mira import orillas

    assert orillas.placed(0.5, 0.5, TOP, TOP, [], False) == (959.5, -540.5)
    assert orillas.placed(0.5, -0.01, TOP, TOP, [], False)[1] < TOP.top  # above the top edge: still measured
    side = Screen(r"\\.\DISPLAY3", 1920, -1368, 1080, 1920, False, "LEN61A6", (300, 530))
    assert orillas.placed(0.5, 0.5, side, TOP, [], False) is None  # no map for that screen
    assert orillas.way(4, 31) == "31 px abajo y 4 px a la derecha" and orillas.way(1, -2) == "en el punto"


def test_the_edge_test_names_the_hard_zones_and_an_even_error(spanish):
    from mira import orillas

    measured = [("en el centro", None, 3, 4), ("arriba a la izquierda", "top-left", 2, 30),
                ("arriba, cerca de la izquierda", "top-left", -4, 26), ("arriba al centro", "top", 0, 12),
                ("arriba a la derecha", "top-right", 5, 28), ("arriba, cerca de la derecha", "top-right", 1, 22),
                ("abajo al centro", "bottom", 6, -5)]
    lines = orillas.summary(measured, 24)
    assert lines[0].startswith("En el centro tu mirada cayó a 5 px")
    assert 'ring_zones = ["top-left", "top-right"]' in "\n".join(lines)
    assert any(line.startswith("Orilla arriba: los 5 puntos cayeron más abajo, en promedio 24 px") for line in lines)
    calm = orillas.summary([("en el centro", None, 2, 2), ("arriba al centro", "top", -6, 5)], 24)
    assert any("Ninguna zona" in line for line in calm)


def test_aiming_keeps_the_ring_on_the_gaze():
    app = _app(mode="off")
    app._show_ring(True, None)
    assert app.ring.shown == [RELOAD]
