"""Freefall por voz en modo real: escucha, actúa y vuelve a escuchar. Opcional: sólo con Freefall.

Freefall (https://github.com/walidboulanouar/freefall) es otro proyecto: un agente que usa la
computadora por ti, por voz. Mira lo abre con el botón que tenga la acción "voice", si en mira.toml
pones freefall = la carpeta de tu instalación de Freefall (la que tiene .venv). Corre con el
Python de esa instalación, no con el de Mira:

  <freefall>\\.venv\\Scripts\\python.exe mira\\freefall_voz.py           modelo de su config.toml
  <freefall>\\.venv\\Scripts\\python.exe mira\\freefall_voz.py --local   qwen3-vl:4b local (Ollama)
  <freefall>\\.venv\\Scripts\\python.exe mira\\freefall_voz.py --oculto  sin ventana (así lo abre Mira)

Cada corrida de Freefall hace una tarea; al terminar, este programa lo vuelve a
abrir. Un tono agudo avisa cada vez que ya te escucha. Antes de cada corrida, las
tareas que otra corrida dejó a medias (cortadas, o una frase mal oída) se dan por
terminadas, para que Freefall no las vea como pendientes.

Cuando Freefall pregunta antes de enviar, borrar, pagar o escribir contraseñas:
  - con ventana, ésta pasa al frente con tres tonos y respondes con el teclado
    (y = sí; Enter solo = no). Ctrl+C la cierra.
  - con --oculto, aparece un cuadro con Sí y No, encima de todo, con No marcado:
    lo contestas con la mirada y el presentador. Mira lo cierra con el mismo botón que lo abrió.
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
    kernel32.SetConsoleTitleW("Freefall voz: te escucho")
    print("\n=== Te escucho. ===", flush=True)
    _tones((880, 110), (1320, 150))


def ask_in_window(prompt: str) -> None:
    """Bring the window to the front: Freefall waits for an answer typed here."""
    kernel32.SetConsoleTitleW("Freefall voz: te pregunta algo")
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
        yes = box(f"Freefall quiere hacer esto:\n\n{what_it_asks(prompt)}\n\n¿Lo hago?", "Freefall pregunta") == IDYES
        print(f"\n[respuesta: {'sí' if yes else 'no'}]", flush=True)
        answer("y\n" if yes else "\n")

    threading.Thread(target=run, daemon=True).start()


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
    kernel32.SetConsoleTitleW("Freefall voz: abriendo")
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
    ap = argparse.ArgumentParser(description="Freefall por voz en modo real, una tarea tras otra")
    ap.add_argument("--local", action="store_true", help=f"modelo en esta computadora ({LOCAL_MODEL})")
    ap.add_argument("--oculto", action="store_true", help="sin ventana: pregunta con un cuadro de Sí y No (Mira)")
    ap.add_argument("--freefall", type=Path, default=None,
                    help="carpeta de la instalación de Freefall (sin nada: la del Python que corre esto)")
    ap.add_argument("--ventana", default="", help="LEFT,TOP,WIDTH,HEIGHT de esta ventana")
    ap.add_argument("--devolver", type=int, default=0, help="ventana que recupera el foco al abrir")
    args = ap.parse_args(argv)

    place(args.ventana, args.devolver)
    folder_ff = args.freefall or install_folder()
    exe = freefall_exe(folder_ff)
    if not exe.exists():
        print(f"No encuentro Freefall en {exe}.")
        return 2
    print("Freefall por voz, modo real: hace clic y escribe en esta computadora.")
    print(f"  Modelo: {LOCAL_MODEL + ' en esta computadora' if args.local else 'el de su config.toml'}.")
    print("  Esc dos veces detiene la tarea en curso. Ctrl+C aquí cierra Freefall.")
    print("  Antes de enviar, borrar, pagar o escribir contraseñas te pregunta.\n", flush=True)
    cmd = command(args.local, exe)
    folder = data_dir()
    quick = 0
    try:
        while True:
            if n := forget_old_tasks(folder):
                print(f"(di por terminadas {n} tareas que quedaron a medias)", flush=True)
            t0 = time.monotonic()
            code = run_once(cmd, args.oculto, cwd=folder_ff)

            quick = quick + 1 if time.monotonic() - t0 < QUICK_S else 0
            if wait := wait_after(quick):
                print(f"\n--- Freefall se cerró al arrancar (código {code}). Lo intento de nuevo en {wait} s. ---",
                      flush=True)
                time.sleep(wait)
            else:
                print("\n--- Vuelvo a escuchar. ---", flush=True)
    except KeyboardInterrupt:
        print("\nFreefall cerrado.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
