"""Where you look: the small interface between Mira and an eye tracker.

Mira reads gaze from a *source*. A source talks to one eye tracker and hands
Mira samples: when each one arrived, and where it fell as x and y in 0..1 of the
tracker's display area (the screen the tracker is set up for: 0,0 its top-left
corner, 1,1 its bottom-right). Values past 0..1 mean you looked past that
screen's edges; `--extend` uses them to reach other screens. A sample with no
point means the tracker saw no eyes (a blink, or you looked away).

Samples stay in memory for a few seconds only. Mira never writes gaze to disk
and never sends it anywhere; a source must not either.

To add an eye tracker:

1. Subclass GazeSource in a module of its own (tobii.py is the first one;
   mouse.py, a pretend tracker that follows the mouse, is the smallest).
2. start(): connect, then call self.sample(x, y) for every sample, from any
   thread (self.lost() when it sees no eyes). Raise GazeError with a helpful
   message if the tracker cannot be reached.
3. pause(paused): stop the tracker sending gaze, or start it again. The base
   class already drops samples while paused; a real tracker should also stop.
4. stop(): disconnect.
5. Optional: display_area_mm() or mounted_on() for screen = "auto",
   self.head_pose(...) if the tracker gives head position, from_config() to
   read settings from mira.toml.
6. Add it to SOURCES below, or name it in mira.toml without changing Mira:
   tracker = "your_package.your_module:YourSource".
"""

from __future__ import annotations

import importlib
import threading
import time
from collections import deque
from dataclasses import dataclass

from .i18n import tr

# A sample as Mira reads it: (time.monotonic() when it arrived, (x, y) or None when no eyes were seen).
Sample = tuple[float, "tuple[float, float] | None"]

SOURCES = {
    "tobii": "mira.tobii:TobiiGaze",  # Tobii consumer trackers, through Tobii's own Stream Engine
    "mouse": "mira.mouse:MouseGaze",  # no tracker: the mouse pointer stands in for your gaze (for trying Mira)
}


class GazeError(RuntimeError):
    """The tracker cannot be reached or set up; the message says what to do."""


@dataclass(frozen=True)
class Gaze:
    """One sample: x, y in 0..1 of the tracker's display area (outside when you look past it)."""

    x: float
    y: float
    t: float  # time.monotonic() when it arrived


@dataclass(frozen=True)
class HeadPose:
    """Head position (mm, tracker coordinates) and rotation (radians: pitch, yaw, roll)."""

    position: tuple[float, float, float]
    rotation: tuple[float, float, float]
    t: float


class GazeSource:
    """Base class for an eye tracker. Keeps the last few seconds of samples, in memory only."""

    name = "gaze"  # what it is connected to, shown when Mira starts
    KEEP = 160  # samples kept: a few seconds at 30-60 Hz, for the fixation filter and calibration

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._recent: deque[Sample] = deque(maxlen=self.KEEP)
        self._latest: Gaze | None = None
        self._head: HeadPose | None = None
        self._want_paused = False
        self._paused = False
        self.status = "starting"  # "ok", "paused", "reconnecting", or what went wrong
        self.has_head_pose = False

    @classmethod
    def from_config(cls, cfg: dict) -> GazeSource:
        """Make the source from mira.toml's settings (tobii_dll, say). Default: no settings."""
        return cls()

    # -- what each tracker implements ---------------------------------------
    def start(self) -> None:
        """Connect and begin calling self.sample() / self.lost(). Raise GazeError on failure."""
        raise NotImplementedError

    def stop(self) -> None:
        """Disconnect. Called once, also after a failed start."""
        raise NotImplementedError

    def display_area_mm(self) -> tuple[float, float] | None:
        """Width and height in mm of the screen the tracker is set up for, if it knows: with
        screen = "auto", Mira picks the screen of that size. None: the screen must be named."""
        return None

    def mounted_on(self) -> str | None:
        """The screen (DISPLAY1, DISPLAY2...) the tracker sits on, if the source itself knows it.
        None: Mira finds it from display_area_mm(), or from screen = ... in mira.toml."""
        return None

    def pause(self, paused: bool) -> None:
        """Your gaze off (True) or on again. From the moment this is called, samples are dropped;
        a tracker that can stop sending should also do so (override, then call _set_paused)."""
        self._want_paused = paused
        self._set_paused(paused)

    # -- what Mira reads ------------------------------------------------------
    @property
    def paused(self) -> bool:
        return self._paused

    def latest(self, max_age_s: float = 0.25) -> Gaze | None:
        """The newest point, if it arrived within max_age_s."""
        with self._lock:
            g = self._latest
        if g is None or time.monotonic() - g.t > max_age_s:
            return None
        return g

    def since(self, t: float) -> list[Sample]:
        """Samples that arrived after time t (time.monotonic()), oldest first; None for no eyes."""
        with self._lock:
            return [s for s in self._recent if s[0] > t]

    def head(self, max_age_s: float = 0.25) -> HeadPose | None:
        with self._lock:
            h = self._head
        if h is None or time.monotonic() - h.t > max_age_s:
            return None
        return h

    # -- what a tracker calls, from any thread ----------------------------------
    def sample(self, x: float, y: float, t: float | None = None) -> None:
        """A point where you look, in 0..1 of the display area."""
        if self._want_paused or self._paused:
            return  # gaze off: nothing is kept
        g = Gaze(float(x), float(y), time.monotonic() if t is None else t)
        with self._lock:
            self._recent.append((g.t, (g.x, g.y)))
            self._latest = g

    def lost(self, t: float | None = None) -> None:
        """The tracker saw no eyes for this sample (a blink, or you looked away)."""
        if self._want_paused or self._paused:
            return
        with self._lock:
            self._recent.append((time.monotonic() if t is None else t, None))

    def head_pose(self, position: tuple[float, float, float], rotation: tuple[float, float, float],
                  t: float | None = None) -> None:
        if self._want_paused or self._paused:
            return
        h = HeadPose(tuple(position), tuple(rotation), time.monotonic() if t is None else t)
        with self._lock:
            self._head = h

    def _set_paused(self, paused: bool) -> None:
        """Record that the gaze stopped or started; what was kept of it is dropped on pause."""
        self._paused = paused
        if paused:
            with self._lock:
                self._latest = None
                self._head = None
                self._recent.clear()
        self.status = "paused" if paused else "ok"


def open_source(cfg: dict) -> GazeSource:
    """The source mira.toml names with tracker = ...: a name in SOURCES, or "package.module:Class"."""
    spec = str(cfg.get("tracker", "tobii"))
    path = SOURCES.get(spec.lower(), spec)
    module, _, cls_name = path.partition(":")
    if not module or not cls_name:
        raise GazeError(tr(f"tracker = {spec!r}: usa {' o '.join(map(repr, SOURCES))}, "
                           "o 'paquete.modulo:Clase' para una fuente tuya",
                           f"tracker = {spec!r}: use {' or '.join(map(repr, SOURCES))}, "
                           "or 'package.module:Class' for a source of your own"))
    try:
        cls = getattr(importlib.import_module(module), cls_name)
    except (ImportError, AttributeError) as exc:
        raise GazeError(tr(f"tracker = {spec!r}: no se puede cargar ({exc})",
                           f"tracker = {spec!r}: cannot load it ({exc})")) from exc
    if not (isinstance(cls, type) and issubclass(cls, GazeSource)):
        raise GazeError(tr(f"tracker = {spec!r}: {cls_name} no es un GazeSource (ver mira/gaze.py)",
                           f"tracker = {spec!r}: {cls_name} is not a GazeSource (see mira/gaze.py)"))
    return cls.from_config(cfg)
