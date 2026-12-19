"""Freefall by voice, in real mode: it listens, acts and listens again. Optional: only with Freefall.

Freefall (https://github.com/walidboulanouar/freefall) is another project: an agent that uses the
computer for you, by voice. Mira opens it with the button that has the "voice" action, if mira.toml
has freefall = the folder of your Freefall install (the one with .venv). It runs with that
install's Python, not with Mira's:

  <freefall>\\.venv\\Scripts\\python.exe mira\\freefall_voz.py           the model in its config.toml
  <freefall>\\.venv\\Scripts\\python.exe mira\\freefall_voz.py --local   qwen3-vl:4b, local (Ollama)
  <freefall>\\.venv\\Scripts\\python.exe mira\\freefall_voz.py --oculto  no window (how Mira opens it)
  ... --lang es|en|auto: the language it speaks (Mira passes its own; auto: the language of Windows)

Each Freefall run does one task; when it ends, this program opens it again. A high
tone says each time that it listens. Before each run, the tasks another run left
half done (cut short, or a misheard phrase) are marked finished, so Freefall does
not see them as pending.

When Freefall asks before it sends, deletes, pays or types passwords:
  - with a window, the window comes to the front with three tones and you answer
    on the keyboard (y = yes; Enter alone = no). Ctrl+C closes it.
  - with --oculto, a box with Yes and No shows above everything, with No selected:
    you answer it with your gaze and the presenter. Mira closes it with the button that opened it.
"""

from __future__ import annotations

import argparse
import codecs
import ctypes
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

if __package__:
    from . import i18n
else:  # run as a script, with Freefall's Python: i18n.py sits next to this file
    import importlib.util

    _spec = importlib.util.spec_from_file_location("mira_i18n", Path(__file__).with_name("i18n.py"))
    i18n = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(i18n)
tr = i18n.tr

LOCAL_MODEL = "ollama:qwen3-vl:4b"
# Freefall opens the microphone right after this line: "[  0.062] voice: microphone -> VAD -> parakeet:v3"
READY = re.compile(r"(?:^|\] )voice: .+ -> VAD -> ")
ASKS = ("[confirm]", "[y/N]")  # its question before a risky action; the prompt has no line end
QUESTION = re.compile(r"\[confirm\]\s*(.*?)\s*Run it\?\s*\[y/N\]", re.S)
QUICK_S = 5.0  # a run that ends sooner than this did not get to listen
WAITS_S = (2, 5, 15, 30)  # how long to wait after one, two, three... quick runs in a row


def install_folder(python: str = sys.executable) -> Path:
    """The Freefall install whose Python runs this: <folder>\\.venv\\Scripts\\python.exe."""
    return Path(python).parent.parent.parent


def freefall_exe(folder: Path) -> Path:
    return folder / ".venv" / "Scripts" / "freefall.exe"


def command(local: bool, exe: Path) -> list[str]:
    cmd = [str(exe), "run", "--voice", "--live", "--yes-live"]
    if local:
        cmd += ["--provider", LOCAL_MODEL]
    return cmd


class Watch:
    """Reads Freefall's output as it arrives: says when it listens and when it asks (with the question)."""

    def __init__(self, on_ready, on_ask):
        self.on_ready, self.on_ask = on_ready, on_ask
        self.tail = ""  # the line being written, with no line end yet
        self._asked = False  # on_ask already ran for this line

    def feed(self, text: str) -> None:
        *done, self.tail = (self.tail + text).split("\n")
        for line in done:
            if READY.search(line.strip("\r")):
                self.on_ready()
        if done:
            self._asked = False
        if not self._asked and all(a in self.tail for a in ASKS):
            self._asked = True
            self.on_ask(self.tail)


def what_it_asks(prompt: str) -> str:
    """"[confirm] type 'hola' into Gmail  (sends a message). Run it? [y/N] " -> the part in the middle."""
    m = QUESTION.search(prompt)
    return (m.group(1) if m else prompt).strip()


def wait_after(quick_runs: int) -> int:
    """Seconds to wait before starting again, after this many quick runs in a row (0: none)."""
    return WAITS_S[min(quick_runs, len(WAITS_S)) - 1] if quick_runs else 0


def data_dir() -> Path:
    try:
        from freefall.config import load_config

        return Path(load_config().data_dir)
    except Exception:
        return Path.home() / ".freefall"


def forget_old_tasks(folder: Path) -> int:
    """Each run does one task. A task a run left unfinished (cut short, or a misheard phrase) would
    show to the next run as queued work, and the model may act on it: mark it done instead."""
    path = folder / "tasks.sqlite"
    if not path.is_file():
        return 0
    try:
        with closing(sqlite3.connect(path, timeout=5)) as db:
            n = db.execute("UPDATE tasks SET status='done', updated=? WHERE status IN ('active', 'queued')",
                           (time.time(),)).rowcount
            db.commit()
            return n
    except sqlite3.Error:
        return 0


# -- the window, the question box and the sounds -----------------------------
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetConsoleWindow.restype = ctypes.c_void_p
user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.MoveWindow.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_bool]
user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_uint]
user32.MessageBoxW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
SW_RESTORE = 9
HWND_TOPMOST, HWND_NOTOPMOST = ctypes.c_void_p(-1), ctypes.c_void_p(-2)
SWP_NOMOVE, SWP_NOSIZE = 0x2, 0x1
# Yes/No, warning, "No" pre-selected, above every window, brought to the front.
MB_FLAGS = 0x4 | 0x30 | 0x100 | 0x1000 | 0x10000 | 0x40000
IDYES = 6


def _tones(*notes: tuple[int, int]) -> None:
    def play() -> None:
        import winsound

        for freq, ms in notes:
            winsound.Beep(freq, ms)

    threading.Thread(target=play, daemon=True).start()


def ready() -> None:
    kernel32.SetConsoleTitleW(tr("Freefall voz: te escucho", "Freefall voice: listening"))
    print(tr("\n=== Te escucho. ===", "\n=== Listening. ==="), flush=True)
    _tones((880, 110), (1320, 150))


def ask_in_window(prompt: str) -> None:
    """Bring the window to the front: Freefall waits for an answer typed here."""
    kernel32.SetConsoleTitleW(tr("Freefall voz: te pregunta algo", "Freefall voice: it asks you something"))
    hwnd = kernel32.GetConsoleWindow()
    if hwnd:
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE)
        user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE)
        user32.SetForegroundWindow(hwnd)
    _tones((660, 160), (660, 160), (660, 160))


def ask_in_box(prompt: str, answer, box=None) -> None:
    """Show Freefall's question in a Yes/No box and send the answer; on its own thread, so
    Freefall's output keeps flowing while you read."""
    box = box or (lambda text, title: user32.MessageBoxW(None, text, title, MB_FLAGS))

    def run() -> None:
        _tones((660, 160), (660, 160), (660, 160))
        yes = box(question_text(prompt), tr("Freefall pregunta", "Freefall asks")) == IDYES
        print(tr(f"\n[respuesta: {'sí' if yes else 'no'}]", f"\n[answer: {'yes' if yes else 'no'}]"), flush=True)
        answer("y\n" if yes else "\n")

    threading.Thread(target=run, daemon=True).start()


def question_text(prompt: str) -> str:
    """What the Yes/No box says: Freefall's question, with a line before and after it."""
    what = what_it_asks(prompt)
    return tr(f"Freefall quiere hacer esto:\n\n{what}\n\n¿Lo hago?",
              f"Freefall wants to do this:\n\n{what}\n\nShall I do it?")


def place(window: str, give_back: int) -> None:
    """Move this window to LEFT,TOP,WIDTH,HEIGHT; then give the focus back to the window you were in."""
    hwnd = kernel32.GetConsoleWindow()
    if hwnd and window:
        # Screen pixels, as Mira measures them, whatever each screen's scaling.
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per monitor v2
        x, y, w, h = (int(v) for v in window.split(","))
        user32.MoveWindow(hwnd, x, y, w, h, True)
    if give_back:
        user32.SetForegroundWindow(ctypes.c_void_p(give_back))


# -- the loop -----------------------------------------------------------------
def run_once(cmd: list[str], hidden: bool = False, cwd: Path | None = None) -> int:
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    kernel32.SetConsoleTitleW(tr("Freefall voz: abriendo", "Freefall voice: opening"))
    # With a window, Freefall reads its answers from it; hidden, from the question box.
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=cwd,
                            stdin=subprocess.PIPE if hidden else None)

    def answer(text: str) -> None:
        try:
            proc.stdin.write(text.encode())
            proc.stdin.flush()
        except OSError:
            pass  # Freefall already ended

    on_ask = (lambda prompt: ask_in_box(prompt, answer)) if hidden else ask_in_window
    watch = Watch(ready, on_ask)
    decode = codecs.getincrementaldecoder("utf-8")(errors="replace")
    try:
        while chunk := proc.stdout.read1(4096):
            text = decode.decode(chunk)
            sys.stdout.write(text)
            sys.stdout.flush()
            watch.feed(text)
        return proc.wait()
    except KeyboardInterrupt:
        proc.wait()  # Ctrl+C reached Freefall too: it stops on its own
        raise


def main(argv: list[str] | None = None) -> int:
    first = argparse.ArgumentParser(add_help=False)  # the language first, so that --help speaks it too
    first.add_argument("--lang", default="auto")
    i18n.use(first.parse_known_args(argv)[0].lang)
    ap = argparse.ArgumentParser(description=tr("Freefall por voz en modo real, una tarea tras otra",
                                                "Freefall by voice, in real mode, one task after another"))
    ap.add_argument("--local", action="store_true",
                    help=tr(f"modelo en esta computadora ({LOCAL_MODEL})", f"a model on this computer ({LOCAL_MODEL})"))
    ap.add_argument("--oculto", action="store_true",
                    help=tr("sin ventana: pregunta con un cuadro de Sí y No (Mira)",
                            "no window: it asks in a Yes/No box (as Mira opens it)"))
    ap.add_argument("--freefall", type=Path, default=None,
                    help=tr("carpeta de la instalación de Freefall (sin nada: la del Python que corre esto)",
                            "the folder of the Freefall install (none: the one whose Python runs this)"))
    ap.add_argument("--ventana", default="", help=tr("LEFT,TOP,WIDTH,HEIGHT de esta ventana",
                                                     "LEFT,TOP,WIDTH,HEIGHT of this window"))
    ap.add_argument("--devolver", type=int, default=0, help=tr("ventana que recupera el foco al abrir",
                                                               "the window that gets the focus back on opening"))
    ap.add_argument("--lang", choices=i18n.CHOICES, default="auto",
                    help=tr("idioma: auto (el de Windows), es o en", "language: auto (that of Windows), es or en"))
    args = ap.parse_args(argv)

    place(args.ventana, args.devolver)
    folder_ff = args.freefall or install_folder()
    exe = freefall_exe(folder_ff)
    if not exe.exists():
        print(tr(f"No encuentro Freefall en {exe}.", f"Cannot find Freefall at {exe}."))
        return 2
    print(tr("Freefall por voz, modo real: hace clic y escribe en esta computadora.",
             "Freefall by voice, real mode: it clicks and types on this computer."))
    print(tr(f"  Modelo: {LOCAL_MODEL + ' en esta computadora' if args.local else 'el de su config.toml'}.",
             f"  Model: {LOCAL_MODEL + ' on this computer' if args.local else 'the one in its config.toml'}."))
    print(tr("  Esc dos veces detiene la tarea en curso. Ctrl+C aquí cierra Freefall.",
             "  Esc twice stops the task under way. Ctrl+C here closes Freefall."))
    print(tr("  Antes de enviar, borrar, pagar o escribir contraseñas te pregunta.\n",
             "  Before it sends, deletes, pays or types passwords, it asks you.\n"), flush=True)
    cmd = command(args.local, exe)
    folder = data_dir()
    quick = 0
    try:
        while True:
            if n := forget_old_tasks(folder):
                print(tr(f"(di por terminadas {n} tareas que quedaron a medias)",
                         f"(marked {n} half-done tasks as finished)"), flush=True)
            t0 = time.monotonic()
            code = run_once(cmd, args.oculto, cwd=folder_ff)

            quick = quick + 1 if time.monotonic() - t0 < QUICK_S else 0
            if wait := wait_after(quick):
                print(tr(f"\n--- Freefall se cerró al arrancar (código {code}). Lo intento de nuevo en {wait} s. ---",
                         f"\n--- Freefall closed as it started (code {code}). Trying again in {wait} s. ---"),
                      flush=True)
                time.sleep(wait)
            else:
                print(tr("\n--- Vuelvo a escuchar. ---", "\n--- Listening again. ---"), flush=True)
    except KeyboardInterrupt:
        print(tr("\nFreefall cerrado.", "\nFreefall closed."))
        return 0


if __name__ == "__main__":
    sys.exit(main())
