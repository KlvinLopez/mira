"""Calibrate by looking at dots, like Tobii Experience does.

The screen goes black with a green frame, so you know which one it is and
nothing behind the dots distracts. A dot appears: an amber ring. Look at its
centre. While your gaze holds still there, the ring fills with green like a
loading bar; if your gaze moves or the tracker loses your eyes, it empties. A
blink does not empty it. Full: the dot turns green, it is measured (in memory
only, leaving out the samples around a blink) and the next one appears. The
first dot gives you more time to find it. A dot that never fills is lost, and
the output says why: the tracker did not see your eyes, or it saw them moving.

- On another screen: fits a map from the tracker's extended gaze to that screen.
- On the tracker's own screen: measures Tobii's error there and fits a
  correction on top of it, kept only if it predicts unseen dots better.

Errors are honest: each dot is predicted by a map fitted without it.
"""

from __future__ import annotations

import ctypes
import datetime
import statistics
import time
from ctypes import wintypes as w

from . import homography
from . import win
from .extend import Extension, placement
from .screens import Screen
from .gaze import GazeSource
from .i18n import tr

user32 = win.user32
user32.PeekMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT]
clock = time.monotonic  # swapped in tests

INTRO_S = 3.0  # the screen goes black with a green frame: time to find it before the first dot
LOOK_S = (1.0, 0.25)  # first dot / the next ones: samples before this are the eyes still travelling
HOLD_S = 1.2  # gaze held still this long on a dot measures it; the ring fills meanwhile
STEADY_R = 0.025  # "still": every sample within this of where the eyes are now (tracker units, about 1 degree)
GAP_S = 0.45  # a blink up to this long does not break a hold
AWAY_R = 0.06  # a hold this close to the previous dot's gaze is the eyes still there, not on the new dot
TIMEOUT_S = (12.0, 6.0)  # first dot / the next ones: unfilled by then, the dot is lost
TICK_S = 0.03
DONE_S = 0.35  # the full green dot stays this long
SAMPLE_HZ = 33
BEFORE_BLINK_S, AFTER_BLINK_S = 0.07, 0.06
MIN_SAMPLES = 10
MIN_POINTS = 5  # a map needs 4; one more lets us measure its error
KEEP_IF_BETTER, MIN_GAIN_PX = 0.9, 5  # a correction of Tobii's own screen must cut its error by 10 % and 5 px


def targets(s: Screen) -> list[tuple[float, float]]:
    """A grid in 0..1 of the screen: 4 x 3, turned for a portrait screen."""
    long_side, short_side = (0.08, 0.36, 0.64, 0.92), (0.1, 0.5, 0.9)
    cols, rows = (short_side, long_side) if s.height > s.width else (long_side, short_side)
    return [(c, r) for r in rows for c in cols]


def pump(seconds: float) -> None:
    """Keep the dot window painting while we wait."""
    msg = w.MSG()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        time.sleep(0.01)


def clean(samples) -> list[tuple[float, float, float]]:
    """Valid samples as (t, x, y), without the eyelid closing before a loss or opening after it."""
    lost = [t for t, xy in samples if xy is None]
    out = []
    for t, xy in samples:
        if xy is None:
            continue
        if any(0 <= lt - t < BEFORE_BLINK_S or 0 <= t - lt < AFTER_BLINK_S for lt in lost):
            continue
        out.append((t, xy[0], xy[1]))
    return out


def steady_run(samples, now: float) -> list[tuple[float, float, float]]:
    """The current hold, oldest first: the newest samples and every one before them within
    STEADY_R of where the eyes are now, with no gap longer than a blink. Empty when the
    tracker has not seen the eyes for longer than a blink."""
    good = clean(samples)
    if not good or now - good[-1][0] > GAP_S:
        return []
    last = good[-5:]
    ax, ay = statistics.median(g[1] for g in last), statistics.median(g[2] for g in last)
    run, later = [], None
    for t, x, y in reversed(good):
        if (later is not None and later - t > GAP_S) or ((x - ax) ** 2 + (y - ay) ** 2) ** 0.5 > STEADY_R:
            break
        run.append((t, x, y))
        later = t
    run.reverse()
    return run


def _centre(run) -> tuple[float, float]:
    return statistics.median(r[1] for r in run), statistics.median(r[2] for r in run)


def hold_progress(run, previous, plausible) -> tuple[float, bool]:
    """How full the ring is (0..1), and whether a hold was refused for being in the wrong place:
    still on the previous dot, or somewhere this dot cannot be."""
    if len(run) < 3:
        return 0.0, False
    p = min(1.0, (run[-1][0] - run[0][0]) / HOLD_S)
    if len(run) < MIN_SAMPLES:
        p = min(p, 0.95)
    cx, cy = _centre(run)
    near_previous = previous is not None and ((cx - previous[0]) ** 2 + (cy - previous[1]) ** 2) ** 0.5 < AWAY_R
    if near_previous or (plausible is not None and not plausible(cx, cy)):
        return 0.0, p >= 0.5
    return p, False


def _why_lost(samples, start: float, now: float, best: float, elsewhere: bool) -> str:
    span = min(now - start, 160 / SAMPLE_HZ)  # the tracker keeps the last 160 samples
    seen = sum(1 for t, xy in samples if xy is not None and t >= now - span) / max(span * SAMPLE_HZ, 1)
    seen = min(seen, 1.0)
    if elsewhere:
        return tr("PERDIDO: tu mirada se quedó quieta, pero no en este punto (seguía en el anterior, o en otra "
                  "pantalla)",
                  "LOST: your gaze held still, but not on this dot (still on the last one, or on another screen)")
    if seen < 0.5:
        return tr(f"PERDIDO: el rastreador vio tus ojos sólo el {seen:.0%} del tiempo",
                  f"LOST: the tracker saw your eyes only {seen:.0%} of the time")
    return tr(f"PERDIDO: el rastreador vio tus ojos el {seen:.0%} del tiempo, pero nunca se quedaron quietos "
              f"(lo más: {best:.0%})",
              f"LOST: the tracker saw your eyes {seen:.0%} of the time, but they never held still (best {best:.0%})")


summary: list[dict] = []  # one entry per screen calibrated in this run, for a final comparison


def look_at_targets(gaze: GazeSource, target: Screen, out=print, plausible=None, grid=None):
    """For each dot: its pixel position and the median gaze there (tracker 0..1 units), or None if lost.

    plausible(gx, gy) -> bool, when given, refuses holds where this screen's dots cannot be.
    grid: the dots, in 0..1 of the screen (default: targets())."""
    curtain = win.Curtain(target.left, target.top, target.width, target.height)
    dot = win.Target()
    results = []
    grid = grid or targets(target)
    previous = None
    try:
        curtain.show(tr("Calibrando esta pantalla", "Calibrating this screen"))
        pump(INTRO_S)
        curtain.show()
        for i, (fx, fy) in enumerate(grid, 1):
            x = target.left + round(fx * (target.width - 1))
            y = target.top + round(fy * (target.height - 1))
            dot.show_at(x, y)
            shown = clock()
            look = LOOK_S[0] if i == 1 else LOOK_S[1]
            timeout = TIMEOUT_S[0] if i == 1 else TIMEOUT_S[1]
            seen, run, best, elsewhere = None, [], 0.0, False
            while clock() - shown < timeout:
                pump(TICK_S)
                now = clock()
                if now - shown < look:
                    continue
                run = steady_run(gaze.since(shown + look), now)
                p, refused = hold_progress(run, previous, plausible)
                best, elsewhere = max(best, p), elsewhere or refused
                dot.set_progress(p)
                if p >= 1.0:
                    seen = _centre(run)
                    break
            if seen:
                dot.finish()
                pump(DONE_S)
                previous = seen
                note = tr(f"alcanzado ({len(run)} muestras quietas)", f"reached ({len(run)} samples held still)")
            else:
                now = clock()
                note = _why_lost(gaze.since(shown + look), shown + look, now, best, elsewhere)
            out(tr(f"  {i:>2}/{len(grid)}  punto a {fx:.0%} de ancho y {fy:.0%} de alto: {note}",
                   f"  {i:>2}/{len(grid)}  dot at {fx:.0%} across, {fy:.0%} down: {note}"))
            results.append(((x, y), seen))
    finally:
        dot.close()  # destroyed, not just hidden: no window may outlive its Python code
        curtain.close()
    out(tr(f"  alcance en {target.name} (o alcanzado, x perdido), como están los puntos en la pantalla:",
           f"  reach on {target.name} (o reached, x lost), as the dots sit on the screen:"))
    cols = len({fx for fx, _ in grid})
    marks = ["o" if seen else "x" for _, seen in results]
    for r in range(0, len(marks), cols):
        out("      " + " ".join(marks[r:r + cols]))
    head = gaze.head(max_age_s=1.0)
    out(tr(f"  posición de la cabeza desde el rastreador: {'sí' if head else 'no'} (una versión futura puede "
           "usarla para seguir tu cabeza)",
           f"  head position from the tracker: {'yes' if head else 'no'} (a later version can use it to follow "
           "your head)"))
    summary.append({"screen": target.name, "reached": sum(1 for _, v in results if v), "total": len(results)})
    return results


# The kinds of map best_map fits, as the Spanish output names them.
KIND_ES = {"perspective": "en perspectiva", "affine": "afín"}


def _mm(target: Screen, px: float) -> str:
    return f" (~{px * target.size_mm[0] / target.width:.0f} mm)" if target.size_mm else ""


def best_map(src, dst):
    """Perspective (8 numbers) or affine (6): whichever predicts the unseen dot better.

    Returns (matrix, typical error, worst error, kind)."""
    candidates = []
    for kind, fitter in (("perspective", homography.fit), ("affine", homography.fit_affine)):
        loo = homography.leave_one_out(src, dst, fitter)
        candidates.append((statistics.median(loo), max(loo), kind, fitter))
    err, worst, kind, fitter = min(candidates, key=lambda c: c[0])
    return fitter(src, dst), err, worst, kind


def _pairs(results):
    src = [seen for _, seen in results if seen]
    dst = [(float(x), float(y)) for (x, y), seen in results if seen]
    return src, dst


def correct_tracker_screen(gaze: GazeSource, tracker: Screen, out=print) -> Extension | None:
    out(tr(f"Calibrando {tracker.name}, la pantalla del propio rastreador: mira cada punto. Naranja: búscalo.",
           f"Calibrating {tracker.name}, the tracker's own screen: look at each dot. Amber: find it."))
    out(tr("El anillo se llena mientras tu mirada se queda quieta en su centro; lleno, pasa solo al siguiente.",
           "The ring fills while your gaze holds still on its centre; full, it moves on by itself."))
    results = look_at_targets(gaze, tracker, out)
    src, dst = _pairs(results)
    if len(src) < MIN_POINTS:
        out(tr(f"Sólo {len(src)} de {len(results)} puntos alcanzados: ¿Tobii Experience ve tus ojos? "
               "No se guardó nada.",
               f"Only {len(src)} of {len(results)} dots reached: is Tobii Experience seeing your eyes? "
               "Nothing saved."))
        return None
    raw = [((px - x) ** 2 + (py - y) ** 2) ** 0.5 for (gx, gy), (x, y) in zip(src, dst)
           for px, py in [tracker.to_pixels(gx, gy)]]
    raw_err = statistics.median(raw)
    h, err, worst, kind = best_map(src, dst)
    out(tr(f"Error del propio Tobii en {tracker.name}: típico {raw_err:.0f} px{_mm(tracker, raw_err)}, "
           f"el peor {max(raw):.0f} px.",
           f"Tobii's own error on {tracker.name}: typical {raw_err:.0f} px{_mm(tracker, raw_err)}, "
           f"worst {max(raw):.0f} px."))
    out(tr(f"Con la corrección de Mira ({KIND_ES.get(kind, kind)}): típico {err:.0f} px{_mm(tracker, err)}, "
           f"el peor {worst:.0f} px.",
           f"With Mira's correction ({kind}): typical {err:.0f} px{_mm(tracker, err)}, worst {worst:.0f} px."))
    if err > raw_err * KEEP_IF_BETTER or raw_err - err < MIN_GAIN_PX:
        out(tr("La corrección no ayuda lo suficiente: aquí Mira se queda con la calibración del propio Tobii.",
               "The correction does not help enough: Mira keeps Tobii's own calibration here."))
        summary[-1]["error_px"] = raw_err
        return None
    summary[-1]["error_px"] = err
    return Extension(tracker, h, err, len(src), datetime.date.today().isoformat(), placement(tracker))


def map_screen(gaze: GazeSource, tracker: Screen, target: Screen, out=print, free: bool = False) -> Extension | None:
    """Map target from the tracker's gaze. free: Tobii Experience is not set up for the tracker's
    place, so its 0..1 plane matches no screen and every screen, its own included, needs a map."""
    if free:
        where = tr(f"el Tobii en {tracker.name} (modo libre: Tobii Experience no está configurado ahí)",
                   f"the Tobii on {tracker.name} (free: Tobii Experience not set up there)")
    else:
        where = tr(f"el Tobii en {tracker.name}", f"the Tobii on {tracker.name}")
    out(tr(f"Mapeando {target.name} desde {where}. Siéntate como siempre y mira cada punto",
           f"Mapping {target.name} from {where}. Sit as you usually do and look at each dot"))
    out(tr("de esa pantalla. El anillo se llena mientras tu mirada se queda quieta en su centro; lleno, pasa solo "
           "al siguiente.",
           "on that screen. The ring fills while your gaze holds still on its centre; full, it moves on by itself."))

    def plausible(gx, gy):  # a hold well inside the tracker's own screen is not on this one
        return not (0.05 < gx < 0.95 and 0.05 < gy < 0.95)

    results = look_at_targets(gaze, target, out, None if free else plausible)
    src, dst = _pairs(results)
    if len(src) < MIN_POINTS:
        out(tr(f"Sólo {len(src)} de {len(results)} puntos alcanzados: el rastreador pierde tus ojos en "
               f"{target.name}. No se guardó ningún mapa.",
               f"Only {len(src)} of {len(results)} dots reached: the tracker loses your eyes on {target.name}. "
               "No map saved."))
        return None
    h, err, worst, kind = best_map(src, dst)
    out(tr(f"Mapa de {target.name}: {len(src)} de {len(results)} puntos alcanzados; mapa {KIND_ES.get(kind, kind)}, "
           f"error típico {err:.0f} px{_mm(target, err)}, el peor {worst:.0f} px.",
           f"Map for {target.name}: {len(src)} of {len(results)} dots reached; {kind} map, "
           f"typical error {err:.0f} px{_mm(target, err)}, worst {worst:.0f} px."))
    summary[-1]["error_px"] = err
    return Extension(target, h, err, len(src), datetime.date.today().isoformat(), placement(tracker, free))
