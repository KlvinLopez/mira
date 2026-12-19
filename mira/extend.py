"""Gaze on the screens the Tobii is not set up for.

Tobii reports where your gaze crosses the plane of its own screen, and keeps
going past the edges. `python -m mira --extend DISPLAY3` has you look at targets on
another screen and fits a map (homography) from those extended coordinates to
that screen's pixels. Only the fitted map is kept, in ~/.config/mira/screens.toml:
eight numbers per screen and its error, never the gaze samples themselves.

Run on the tracker's own screen, --extend fits a correction on top of Tobii's
own calibration, kept only when it predicts unseen targets better than Tobii.

A map holds while your head stays about where it was when you fitted it, and
only while the Tobii stays where it was: each map records the Tobii's place
(its screen, and whether Tobii Experience is set up for it there), and is used
only with the Tobii in that place. Maps for several places can be kept, so
moving the Tobii back needs no new calibration.

"Free" place: the Tobii sits where Tobii Experience does not know it (say,
turned on its side on the vertical screen). Its gaze then lands on a plane
that matches no screen, and every screen, its own included, gets a map.
"""

from __future__ import annotations

import datetime
import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import homography, paths
from .i18n import tr
from .screens import Screen

STORE = paths.SCREENS
SLACK = 0.06  # how far past a mapped screen's edge (share of its size) still counts as on it


@dataclass(frozen=True)
class Extension:
    screen: Screen
    h: homography.Matrix
    error_px: float  # median leave-one-out error when it was fitted
    points: int
    fitted: str
    tracker: str = ""  # the Tobii's place when this map was fitted: see placement()


def placement(tracker: Screen, free: bool = False) -> str:
    """The Tobii's place, as maps record it: its screen's device, marked when Tobii Experience
    is not set up for it there."""
    return f"{tracker.device}|free" if free else tracker.device


def _place_name(place: str, screens: list[Screen]) -> str:
    device, _, mode = place.partition("|")
    name = next((s.name for s in screens if s.device == device), tr("otra pantalla", "another screen"))
    return tr(f"{name} (modo libre)", f"{name} (free)") if mode else name


def _rect(s: Screen) -> list[int]:
    return [s.left, s.top, s.width, s.height]


def load(screens: list[Screen], path: Path = STORE, place: str | None = None) -> tuple[list[Extension], list[str]]:
    """Maps for screens still where they were when fitted, made with the Tobii in this place,
    and a note for each screen left without one."""
    if not path.is_file():
        return [], []
    data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    by_device = {s.device: s for s in screens}
    out, notes, elsewhere = [], [], {}
    for e in data.get("screen", []):
        s = by_device.get(e.get("device"))
        if s is None or _rect(s) != list(e.get("rect", [])):
            device = e.get("device")
            notes.append(tr(f"{device}: se movió o ya no está desde que se mapeó; mapéala otra vez con --extend",
                            f"{device}: moved or gone since it was mapped; map it again with --extend"))
            continue
        fitted_with = str(e.get("tracker", ""))
        if place is not None and fitted_with and fitted_with != place:
            elsewhere.setdefault(s.name, _place_name(fitted_with, screens))
            continue
        flat = [float(v) for v in e["h"]]
        h = [flat[0:3], flat[3:6], flat[6:9]]
        out.append(Extension(s, h, float(e.get("error_px", 0)), int(e.get("points", 0)), str(e.get("fitted", "")),
                             fitted_with))
    mapped = {e.screen.name for e in out}
    notes += [tr(f"{name}: sólo tiene mapa con el Tobii en {was}; mapéala otra vez con --extend",
                 f"{name}: mapped only with the Tobii on {was}; map it again with --extend")
              for name, was in elsewhere.items() if name not in mapped]
    return out, notes


def _entries(path: Path) -> list[dict]:
    return tomllib.loads(path.read_text(encoding="utf-8-sig")).get("screen", []) if path.is_file() else []


def _write(entries: list[dict], path: Path) -> None:
    lines = ["# Mira: maps from the eye tracker's extended gaze to screens (python -m mira --extend)", ""]
    for e in entries:
        lines += [
            "[[screen]]",
            f"device = '{e['device']}'",  # literal string: device names have backslashes
            f"rect = [{', '.join(str(int(v)) for v in e['rect'])}]",
            f"h = [{', '.join(repr(float(v)) for v in e['h'])}]",
            f"error_px = {float(e['error_px'])}",
            f"points = {int(e['points'])}",
            f"fitted = \"{e['fitted']}\"",
        ]
        if e.get("tracker"):
            lines.append(f"tracker = '{e['tracker']}'")
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def save(ext: Extension, path: Path = STORE) -> None:
    """Add or replace the map for this screen and Tobii place; every other map stays."""
    entries = [e for e in _entries(path)
               if not (e.get("device") == ext.screen.device and e.get("tracker", "") == ext.tracker)]
    entries.append({
        "device": ext.screen.device,
        "rect": _rect(ext.screen),
        "h": [v for row in ext.h for v in row],
        "error_px": round(ext.error_px, 1),
        "points": ext.points,
        "fitted": ext.fitted or datetime.date.today().isoformat(),
        "tracker": ext.tracker,
    })
    _write(entries, path)


def forget(device: str, path: Path = STORE, place: str | None = None) -> bool:
    """Remove this screen's map (for this Tobii place, if given); True if there was one."""
    entries = _entries(path)
    rest = [e for e in entries if not (e.get("device") == device and (place is None or e.get("tracker", "") == place))]
    if len(rest) == len(entries):
        return False
    _write(rest, path)
    return True


def _clamp(s: Screen, u: float, v: float) -> tuple[int, int]:
    return min(max(round(u), s.left), s.left + s.width - 1), min(max(round(v), s.top), s.top + s.height - 1)


def locate(gx: float, gy: float, tracker: Screen, extensions: list[Extension], margin: float, free: bool = False):
    """(screen, x, y) in pixels for a gaze sample in the tracker screen's 0..1 units, or None.

    free: Tobii's 0..1 plane matches no screen, so only the maps say where you look."""
    if not free and -margin <= gx <= 1 + margin and -margin <= gy <= 1 + margin:
        fix = next((e for e in extensions if e.screen.device == tracker.device), None)
        if fix:
            return (tracker, *_clamp(tracker, *homography.apply(fix.h, gx, gy)))
        x, y = tracker.to_pixels(gx, gy)
        return tracker, x, y
    best = None
    for e in extensions:
        if not free and e.screen.device == tracker.device:
            continue
        h = e.h
        d = h[2][0] * gx + h[2][1] * gy + h[2][2]
        if d <= 1e-9:  # behind the map's horizon: not a point on that screen
            continue
        u, v = homography.apply(h, gx, gy)
        s = e.screen
        out = max((s.left - u) / s.width, (u - (s.left + s.width - 1)) / s.width,
                  (s.top - v) / s.height, (v - (s.top + s.height - 1)) / s.height, 0.0)
        if out <= SLACK and (best is None or out < best[0]):
            best = (out, s, *_clamp(s, u, v))
    return best[1:] if best else None
