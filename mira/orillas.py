"""Prueba de las orillas, en español: qué tan lejos cae tu mirada en las esquinas y los bordes.

La calibración mide del 8 al 92 % de lo ancho y del 10 al 90 % de lo alto: la franja de cada
orilla, donde un navegador tiene atrás, recargar y cerrar, nunca se mide. Esta prueba pone ahí
10 puntos, y uno en el centro para comparar, y dice de cada uno cuántos píxeles y hacia dónde
cayó tu mirada, tal como la coloca Mira. Al final sugiere qué zonas de ayuda poner en
mira.toml y si el error es parejo (y por tanto corregible). No guarda nada: lo medido sólo se
muestra en esta ventana.

Corre, con Mira cerrada (su anillo saldría sobre los puntos):
    python -m mira.orillas            (la pantalla del rastreador)
    python -m mira.orillas DISPLAY1   (otra pantalla con mapa)
"""

from __future__ import annotations

import argparse
import math
import statistics
import sys
from . import app, calibrate, extend, homography, paths, screens, win
from .gaze import GazeError, open_source

EDGE_PX = 45  # a dot's centre this far from the edge: its 76 px ring still fits on the screen
NEAR_PX = 130  # the second dot from a top corner: about where reload, or a panel's X, sits
HARD_PX = 16  # off by this much, a click can land on the next toolbar button (half of one)
EVEN_PX = 8  # a side whose dots are all off the same way by at least this much can be corrected
SIDES = {"arriba": ("top-left", "top", "top-right"), "abajo": ("bottom-left", "bottom", "bottom-right"),
         "a la izquierda": ("top-left", "left", "bottom-left"), "a la derecha": ("top-right", "right", "bottom-right")}


def dots(s: screens.Screen) -> list[tuple[str, str | None, int, int]]:
    """(name, help zone, x, y), x and y in pixels from the screen's top left corner. One after
    another they are far apart: a hold near the last dot's gaze would be taken for the eyes still there."""
    w, h, e, n = s.width, s.height, EDGE_PX, NEAR_PX
    return [
        ("arriba a la izquierda", "top-left", e, e),
        ("en el centro", None, w // 2, h // 2),
        ("arriba a la derecha", "top-right", w - 1 - e, e),
        ("abajo a la izquierda", "bottom-left", e, h - 1 - e),
        ("arriba, cerca de la izquierda", "top-left", n, e),
        ("abajo a la derecha", "bottom-right", w - 1 - e, h - 1 - e),
        ("arriba, cerca de la derecha", "top-right", w - 1 - n, e),
        ("a la izquierda, a media altura", "left", e, h // 2),
        ("arriba al centro", "top", w // 2, e),
        ("a la derecha, a media altura", "right", w - 1 - e, h // 2),
        ("abajo al centro", "bottom", w // 2, h - 1 - e),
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
    """'31 px abajo y 4 px a la derecha', in words."""
    parts = []
    if abs(dy) >= 3:
        parts.append(f"{abs(dy):.0f} px {'abajo' if dy > 0 else 'arriba'}")
    if abs(dx) >= 3:
        parts.append(f"{abs(dx):.0f} px {'a la derecha' if dx > 0 else 'a la izquierda'}")
    return " y ".join(parts) or "en el punto"


def summary(measured: list[tuple[str, str | None, float, float]], snap_px: int) -> list[str]:
    """Lines to print from (name, zone, dx, dy) of each dot reached."""
    out = []
    off = {name: math.hypot(dx, dy) for name, _, dx, dy in measured}
    centre = [off[name] for name, zone, _, _ in measured if zone is None]
    edges = [off[name] for name, zone, _, _ in measured if zone is not None]
    if centre and edges:
        out.append(f"En el centro tu mirada cayó a {centre[0]:.0f} px; en las orillas, típicamente a "
                   f"{statistics.median(edges):.0f} px (la peor, {max(edges):.0f} px). El imán alcanza {snap_px} px.")
    worst: dict[str, float] = {}
    for name, zone, _, _ in measured:
        if zone:
            worst[zone] = max(worst.get(zone, 0.0), off[name])
    hard = [z for z in ("top-left", "top-right", "bottom-left", "bottom-right", "top", "bottom", "left", "right")
            if worst.get(z, 0.0) >= HARD_PX]
    if hard:
        out.append(f"Zonas difíciles (a {HARD_PX} px o más, el clic puede caer en el botón de al lado): "
                   f"{', '.join(hard)}.")
        out.append("En mira.toml quedaría:  ring_zones = [" + ", ".join(f'"{z}"' for z in hard) + "]")
    else:
        out.append(f"Ninguna zona pasa de {HARD_PX} px: las orillas no son más difíciles que el resto.")
    for side, zones_ in SIDES.items():
        got = [(dx, dy) for _, zone, dx, dy in measured if zone in zones_]
        if len(got) < 2:
            continue
        across = side in ("arriba", "abajo")  # off up or down along the top and bottom; sideways on the sides
        values = [dy if across else dx for dx, dy in got]
        mean = statistics.mean(values)
        if abs(mean) >= EVEN_PX and all(v * mean > 0 for v in values):
            words = ("más abajo" if mean > 0 else "más arriba") if across else \
                ("más a la derecha" if mean > 0 else "más a la izquierda")
            out.append(f"Orilla {side}: los {len(got)} puntos cayeron {words}, en promedio {abs(mean):.0f} px. "
                       f"Es parejo: se puede corregir.")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m mira.orillas",
                                 description="Prueba de las orillas: qué tan lejos cae tu mirada en esquinas y bordes")
    ap.add_argument("pantalla", nargs="?", help="DISPLAY1, DISPLAY2...; sin nada, la del rastreador")
    args = ap.parse_args()
    screens.make_dpi_aware()
    cfg = app.load_config(paths.config_file())
    lock = app.only_one()
    if lock is None:
        print("Mira está abierta: su anillo saldría sobre los puntos. Ciérrala con Ctrl+C en su ventana,")
        print("corre esta prueba y luego ábrela otra vez con mira.cmd.")
        return 2
    win.kernel32.CloseHandle(lock)  # only a check: Mira may start again whenever you like

    try:
        gaze = open_source(cfg)
    except GazeError as exc:
        print(f"Rastreador: {exc}")
        return 2
    try:
        try:
            gaze.start()
        except GazeError as exc:
            print(f"Rastreador: {exc}")
            return 2
        all_screens = screens.list_screens()
        tracker, _ = app.tracker_screen(cfg, all_screens, gaze)
        free = not cfg.get("trust_tobii", True)
        extensions, _ = extend.load(all_screens, place=extend.placement(tracker, free))
        target = app._find_screen(all_screens, args.pantalla) if args.pantalla else tracker
        if placed(0.5, 0.5, target, tracker, extensions, free) is None:
            print(f"{target.name} no tiene mapa todavía: primero corre python -m mira.probar --pantallas")

            return 2
        grid = dots(target)
        print(f"Prueba de las orillas en {target.name}: {len(grid)} puntos, casi todos pegados a las orillas.")
        print("   La pantalla se pone negra con un marco verde. Mira el centro de cada punto naranja;")
        print("   se llena de verde mientras tu vista está quieta y pasa solo al siguiente.")
        print("   Mantén la cabeza como la tienes al usar la computadora.")
        input("   Enter para empezar... ")
        fractions = [(x / (target.width - 1), y / (target.height - 1)) for _, _, x, y in grid]
        results = calibrate.look_at_targets(gaze, target, plausible=None, grid=fractions)
        measured = []
        print()
        for (name, zone, _, _), ((px, py), seen) in zip(grid, results):
            if not seen:
                print(f"  {name:<32} perdido")
                continue
            ux, uy = placed(*seen, target, tracker, extensions, free)
            dx, dy = ux - px, uy - py
            measured.append((name, zone, dx, dy))
            print(f"  {name:<32} cayó {way(dx, dy)} ({math.hypot(dx, dy):.0f} px)")
        print()
        for line in summary(measured, cfg.get("snap_px", 0)):
            print(line)
        return 0
    finally:
        gaze.stop()


if __name__ == "__main__":
    raise SystemExit(main())
