"""Optional: a presenter button turns Freefall's voice on and off.

Freefall (https://github.com/walidboulanouar/freefall) is a separate project, an
agent that uses the computer for you, by voice. Mira does not need it. To use
it, install Freefall, give a button the action "voice" and set, in mira.toml,
freefall = the folder of that install (the one with .venv inside).

On: freefall_voz.py (next to this file) starts with Freefall's own Python, with
no window, and listens, one task after another; a high tone says when it hears
you. The ring turns blue. Before a risky action Freefall asks in a Yes/No box,
above every window, that you answer by looking and clicking.
Off: it and Freefall are closed, so nothing listens. Keys and mouse buttons
Freefall may have left down are let go. The ring is green again.

A process started by Mira gets Mira's rights: start Mira as administrator
(mira.cmd) and Freefall reaches administrator windows too.
"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

from . import i18n, win
from .i18n import tr

SCRIPT = Path(__file__).resolve().parent / "freefall_voz.py"
MODELS = ("cloud", "local")  # cloud: the model in Freefall's config.toml; local: LOCAL_MODEL with Ollama
LOCAL_MODEL = "qwen3-vl:4b"


def python_of(folder: str | Path) -> Path:
    return Path(folder) / ".venv" / "Scripts" / "python.exe"


def problem(folder: str | Path) -> str | None:
    """What is wrong with freefall = folder in mira.toml; None when Freefall is there."""
    if not python_of(folder).is_file() or not (Path(folder) / ".venv" / "Scripts" / "freefall.exe").is_file():
        return tr(f"apagada: no hay una instalación de Freefall en {folder} (busqué .venv\\Scripts\\python.exe y "
                  "freefall.exe ahí); pon en freefall, en mira.toml, la carpeta donde instalaste Freefall",
                  f"off: no Freefall install in {folder} (looked for .venv\\Scripts\\python.exe and freefall.exe "
                  "there); set freefall in mira.toml to the folder you installed Freefall in")
    return None


def _kill_tree(pid: int) -> None:
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                   creationflags=subprocess.CREATE_NO_WINDOW)


def _tones(*notes: tuple[int, int]) -> None:
    def play() -> None:
        import winsound

        for freq, ms in notes:
            winsound.Beep(freq, ms)

    threading.Thread(target=play, daemon=True).start()


class Voice:
    def __init__(self, freefall: str | Path, local: bool = False, popen=subprocess.Popen, kill=_kill_tree,
                 release=win.release_held, tones=_tones, check=problem):
        self.freefall = Path(freefall)
        self.local = local
        self._popen, self._kill, self._release, self._tones, self._check = popen, kill, release, tones, check
        self.proc = None
        self._busy = threading.Lock()

    @property
    def on(self) -> bool:
        """Freefall is running (ending it from Task Manager turns the voice off too)."""
        return self.proc is not None and self.proc.poll() is None

    def toggle(self) -> None:
        """Called from the keyboard hook's thread: the work runs on its own, so keys keep flowing."""
        threading.Thread(target=self._toggle, daemon=True).start()

    def _toggle(self) -> None:
        if not self._busy.acquire(blocking=False):
            return  # still opening or closing: a second press is ignored
        try:
            if self.on:
                self.stop()
            else:
                self.start()
        finally:
            self._busy.release()

    def command(self) -> list[str]:
        """freefall_voz.py with Freefall's Python; it speaks Mira's language (--lang)."""
        return ([str(python_of(self.freefall)), str(SCRIPT), "--oculto", "--freefall", str(self.freefall)]
                + (["--local"] if self.local else []) + ["--lang", i18n.current()])

    def start(self) -> None:
        if self._check(self.freefall):
            self._tones((440, 160), (330, 220))  # low: no Freefall there (Mira's window says why at start)
            return
        # No window: nothing to see on screen, nothing takes the focus.
        self.proc = self._popen(self.command(), creationflags=subprocess.CREATE_NO_WINDOW)
        self._tones((523, 90))  # opening; the high "te escucho" tone comes when it listens

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        if proc.poll() is None:
            self._kill(proc.pid)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        self._release()
        self._tones((880, 110), (440, 160))
