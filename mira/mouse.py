"""A pretend eye tracker: the mouse pointer stands in for your gaze.

For trying Mira (the ring, the lupa, the imán, the presenter's buttons) and for
working on it without an eye tracker: tracker = "mouse" in mira.toml. It is
also the smallest example of a gaze source (see gaze.py). Mira moves the pointer
itself when it clicks, so this is not a way to use Mira for real.
"""

from __future__ import annotations

import threading

from . import screens, win
from .gaze import GazeError, GazeSource
from .i18n import tr


class MouseGaze(GazeSource):
    name = "mouse (no eye tracker)"
    HZ = 60

    def __init__(self, screen_name: str = ""):
        super().__init__()
        self.name = tr("mouse (sin rastreador)", "mouse (no eye tracker)")
        self.screen_name = screen_name  # "" = the main screen
        self.screen: screens.Screen | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @classmethod
    def from_config(cls, cfg: dict) -> MouseGaze:
        wanted = str(cfg.get("screen", "auto"))
        return cls("" if wanted.lower() == "auto" else wanted)

    def start(self) -> None:
        found = screens.list_screens()
        pick = [s for s in found if (s.name.lower() == self.screen_name.lower() if self.screen_name else s.primary)]
        if not pick:
            names = ", ".join(s.name for s in found)
            raise GazeError(tr(f"no hay una pantalla llamada {self.screen_name}; pantallas: {names}",
                               f"no screen named {self.screen_name}; screens: {names}"))
        self.screen = pick[0]
        self.name = tr(f"mouse en {self.screen.name} (sin rastreador)", f"mouse on {self.screen.name} (no eye tracker)")
        self.status = "ok"
        self._thread = threading.Thread(target=self._run, name="mouse-gaze", daemon=True)
        self._thread.start()

    def mounted_on(self) -> str | None:
        return self.screen.name if self.screen else None

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)

    def _run(self) -> None:
        s = self.screen
        while not self._stop.wait(1 / self.HZ):
            x, y = win.pointer_pos()
            self.sample((x - s.left) / max(s.width - 1, 1), (y - s.top) / max(s.height - 1, 1))
