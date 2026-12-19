"""The edge test: how far off your gaze lands in the corners and along the edges.

Calibration measures from 8 to 92 % of the width and from 10 to 90 % of the height: the strip
along each edge, where a browser keeps back, reload and close, is never measured. This test puts
10 dots there, and one in the middle to compare, and says for each one how many pixels off, and
which way, your gaze landed, as Mira places it. At the end it suggests which help zones to set in
mira.toml, and whether the error is even (and so can be corrected). It keeps nothing: what it
measures is only shown in this window. It speaks the language set in mira.toml.

Run it with Mira closed (its ring would show over the dots):
    python -m mira.orillas            (the tracker's screen)
    python -m mira.orillas DISPLAY1   (another screen with a map)
"""

from __future__ import annotations

import argparse
import math
import statistics
import sys
from . import app, calibrate, extend, homography, i18n, paths, screens, win
from .gaze import GazeError, open_source
from .i18n import tr

EDGE_PX = 45  # a dot's centre this far from the edge: its 76 px ring still fits on the screen
NEAR_PX = 130  # the second dot from a top corner: about where reload, or a panel's X, sits
HARD_PX = 16  # off by this much, a click can land on the next toolbar button (half of one)
EVEN_PX = 8  # a side whose dots are all off the same way by at least this much can be corrected
SIDES = {"top": ("top-left", "top", "top-right"), "bottom": ("bottom-left", "bottom", "bottom-right"),
         "left": ("top-left", "left", "bottom-left"), "right": ("top-right", "right", "bottom-right")}


def dots(s: screens.Screen) -> list[tuple[str, str | None, int, int]]:
    """(name, help zone, x, y), x and y in pixels from the screen's top left corner. One after
    another they are far apart: a hold near the last dot's gaze would be taken for the eyes still there."""
    w, h, e, n = s.width, s.height, EDGE_PX, NEAR_PX
    return [
        (tr("arriba a la izquierda", "top left"), "top-left", e, e),
        (tr("en el centro", "in the middle"), None, w // 2, h // 2),
        (tr("arriba a la derecha", "top right"), "top-right", w - 1 - e, e),
        (tr("abajo a la izquierda", "bottom left"), "bottom-left", e, h - 1 - e),
        (tr("arriba, cerca de la izquierda", "top, near the left"), "top-left", n, e),
        (tr("abajo a la derecha", "bottom right"), "bottom-right", w - 1 - e, h - 1 - e),
        (tr("arriba, cerca de la derecha", "top, near the right"), "top-right", w - 1 - n, e),
        (tr("a la izquierda, a media altura", "left, halfway down"), "left", e, h // 2),
        (tr("arriba al centro", "top, in the middle"), "top", w // 2, e),
        (tr("a la derecha, a media altura", "right, halfway down"), "right", w - 1 - e, h // 2),
        (tr("abajo al centro", "bottom, in the middle"), "bottom", w // 2, h - 1 - e),
    ]


def placed(gx: float, gy: float, target: screens.Screen, tracker: screens.Screen,
           extensions: list[extend.Extension], free: bool) -> tuple[float, float] | None:
    """Where Mira puts a gaze on this screen, in pixels, not kept on the screen (to see how far
    off it is past the edge too). None: this screen has no map."""
    if not free and target.device == tracker.device:
        fix = next((e for e in extensions if e.screen.device == tracker.device), None)
        if fix:
            return homography.apply(fix.h, gx, gy)
        return tracker.left + gx * (tracker.width - 1), tracker.top + gy * (tracker.height - 1)
    m = next((e for e in extensions if e.screen.device == target.device), None)
    return homography.apply(m.h, gx, gy) if m else None


def way(dx: float, dy: float) -> str:
    """'31 px abajo y 4 px a la derecha' / '31 px down and 4 px to the right', in words."""
    parts = []
    if abs(dy) >= 3:
        parts.append(tr(f"{abs(dy):.0f} px {'abajo' if dy > 0 else 'arriba'}",
                        f"{abs(dy):.0f} px {'down' if dy > 0 else 'up'}"))
    if abs(dx) >= 3:
        parts.append(tr(f"{abs(dx):.0f} px {'a la derecha' if dx > 0 else 'a la izquierda'}",
                        f"{abs(dx):.0f} px {'to the right' if dx > 0 else 'to the left'}"))
    return tr(" y ", " and ").join(parts) or tr("en el punto", "on the dot")


def _side(side: str) -> str:
    """How a summary line names a side: "Orilla arriba" / "Top edge"."""
    es = {"top": "arriba", "bottom": "abajo", "left": "a la izquierda", "right": "a la derecha"}[side]
    return tr(f"Orilla {es}", f"{side.title()} edge")


def _off_way(side: str, mean: float) -> str:
    """Which way a side's dots all landed: "más abajo" / "lower"..."""
    if side in ("top", "bottom"):  # off up or down along the top and bottom; sideways on the sides
        return tr("más abajo", "lower") if mean > 0 else tr("más arriba", "higher")
    return tr("más a la derecha", "further right") if mean > 0 else tr("más a la izquierda", "further left")


def summary(measured: list[tuple[str, str | None, float, float]], snap_px: int) -> list[str]:
    """Lines to print from (name, zone, dx, dy) of each dot reached."""
    out = []
    off = {name: math.hypot(dx, dy) for name, _, dx, dy in measured}
    centre = [off[name] for name, zone, _, _ in measured if zone is None]
    edges = [off[name] for name, zone, _, _ in measured if zone is not None]
    if centre and edges:
        c, typical, worst_px = centre[0], statistics.median(edges), max(edges)
        out.append(tr(f"En el centro tu mirada cayó a {c:.0f} px; en las orillas, típicamente a "
                      f"{typical:.0f} px (la peor, {worst_px:.0f} px). El imán alcanza {snap_px} px.",
                      f"In the middle your gaze landed {c:.0f} px off; at the edges, typically "
                      f"{typical:.0f} px (the worst, {worst_px:.0f} px). Snapping reaches {snap_px} px."))
    worst: dict[str, float] = {}
    for name, zone, _, _ in measured:
        if zone:
            worst[zone] = max(worst.get(zone, 0.0), off[name])
    hard = [z for z in ("top-left", "top-right", "bottom-left", "bottom-right", "top", "bottom", "left", "right")
            if worst.get(z, 0.0) >= HARD_PX]
    if hard:
        out.append(tr(f"Zonas difíciles (a {HARD_PX} px o más, el clic puede caer en el botón de al lado): "
                      f"{', '.join(hard)}.",
                      f"Hard zones ({HARD_PX} px off or more, a click can land on the next button): "
                      f"{', '.join(hard)}."))
        setting = "ring_zones = [" + ", ".join(f'"{z}"' for z in hard) + "]"
        out.append(tr(f"En mira.toml quedaría:  {setting}", f"In mira.toml that would be:  {setting}"))
    else:
        out.append(tr(f"Ninguna zona pasa de {HARD_PX} px: las orillas no son más difíciles que el resto.",
                      f"No zone is past {HARD_PX} px: the edges are no harder than the rest."))
    for side, zones_ in SIDES.items():
        got = [(dx, dy) for _, zone, dx, dy in measured if zone in zones_]
        if len(got) < 2:
            continue
        across = side in ("top", "bottom")  # off up or down along the top and bottom; sideways on the sides
        values = [dy if across else dx for dx, dy in got]
        mean = statistics.mean(values)
        if abs(mean) >= EVEN_PX and all(v * mean > 0 for v in values):
            words = _off_way(side, mean)
            out.append(tr(f"{_side(side)}: los {len(got)} puntos cayeron {words}, en promedio {abs(mean):.0f} px. "
                          f"Es parejo: se puede corregir.",
                          f"{_side(side)}: all {len(got)} dots landed {words}, {abs(mean):.0f} px on average. "
                          f"It is even: it can be corrected."))
    return out


def main() -> int:
    i18n.use(i18n.language_of(paths.config_file()))  # --help already speaks your language
    ap = argparse.ArgumentParser(prog="python -m mira.orillas", description=tr(
        "Prueba de las orillas: qué tan lejos cae tu mirada en esquinas y bordes",
        "The edge test: how far off your gaze lands in the corners and along the edges"))
    ap.add_argument("pantalla", nargs="?", metavar=tr("PANTALLA", "SCREEN"),
                    help=tr("DISPLAY1, DISPLAY2...; sin nada, la del rastreador",
                            "DISPLAY1, DISPLAY2...; none: the tracker's screen"))
    args = ap.parse_args()
    screens.make_dpi_aware()
    cfg = app.load_config(paths.config_file())
    i18n.use(cfg["language"])
    lock = app.only_one()
    if lock is None:
        print(tr("Mira está abierta: su anillo saldría sobre los puntos. Ciérrala con Ctrl+C en su ventana,",
                 "Mira is open: its ring would show over the dots. Close it with Ctrl+C in its window,"))
        print(tr("corre esta prueba y luego ábrela otra vez con mira.cmd.",
                 "run this test, then open it again with mira.cmd."))
        return 2
    win.kernel32.CloseHandle(lock)  # only a check: Mira may start again whenever you like

    try:
        gaze = open_source(cfg)
    except GazeError as exc:
        print(tr(f"Rastreador: {exc}", f"Tracker: {exc}"))
        return 2
    try:
        try:
            gaze.start()
        except GazeError as exc:
            print(tr(f"Rastreador: {exc}", f"Tracker: {exc}"))
            return 2
        all_screens = screens.list_screens()
        try:
            tracker, _ = app.tracker_screen(cfg, all_screens, gaze)
        except ValueError as exc:
            print(tr(f"Pantalla: {exc}", f"Screen: {exc}"))
            return 2
        free = not cfg.get("trust_tobii", True)
        extensions, _ = extend.load(all_screens, place=extend.placement(tracker, free))
        target = app._find_screen(all_screens, args.pantalla) if args.pantalla else tracker
        if placed(0.5, 0.5, target, tracker, extensions, free) is None:
            print(tr(f"{target.name} no tiene mapa todavía: primero corre python -m mira.probar --pantallas",
                     f"{target.name} has no map yet: first run python -m mira.probar --screens"))

            return 2
        grid = dots(target)
        print(tr(f"Prueba de las orillas en {target.name}: {len(grid)} puntos, casi todos pegados a las orillas.",
                 f"Edge test on {target.name}: {len(grid)} dots, almost all of them right at the edges."))
        print(tr("   La pantalla se pone negra con un marco verde. Mira el centro de cada punto naranja;",
                 "   The screen turns black with a green frame. Look at the middle of each amber dot;"))
        print(tr("   se llena de verde mientras tu vista está quieta y pasa solo al siguiente.",
                 "   it fills with green while your eyes hold still, then the next one comes."))
        print(tr("   Mantén la cabeza como la tienes al usar la computadora.",
                 "   Hold your head as you do when you use the computer."))
        input(tr("   Enter para empezar... ", "   Press Enter to start... "))
        fractions = [(x / (target.width - 1), y / (target.height - 1)) for _, _, x, y in grid]
        results = calibrate.look_at_targets(gaze, target, plausible=None, grid=fractions)
        measured = []
        print()
        for (name, zone, _, _), ((px, py), seen) in zip(grid, results):
            if not seen:
                print(f"  {name:<32} {tr('perdido', 'lost')}")
                continue
            ux, uy = placed(*seen, target, tracker, extensions, free)
            dx, dy = ux - px, uy - py
            measured.append((name, zone, dx, dy))
            print(tr(f"  {name:<32} cayó {way(dx, dy)} ({math.hypot(dx, dy):.0f} px)",
                     f"  {name:<32} landed {way(dx, dy)} ({math.hypot(dx, dy):.0f} px)"))
        print()
        for line in summary(measured, cfg.get("snap_px", 0)):
            print(line)
        return 0
    finally:
        gaze.stop()


if __name__ == "__main__":
    raise SystemExit(main())
