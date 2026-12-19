"""Start Mira (or one of its guided tests) the way the Start menu does.

    python -m mira.launch [--admin] [probar | orillas] [their options]

It runs in its own console window titled Mira, and that window stays open after an error, so you
can read it. --admin opens it as administrator: then Mira also clicks in administrator windows
(Task Manager, installers), and Windows asks for permission each time.
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
from pathlib import Path

from . import i18n
from .i18n import tr

TOOLS = {"probar", "orillas"}


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def elevate(args: list[str]) -> bool:
    """Start this again as administrator, in a console of its own. False if declined or it failed.

    The elevated copy starts in System32 with a fresh environment, so it is told where Mira is: run
    from a downloaded folder, Mira is not installed anywhere Python would look."""
    where = str(Path(__file__).resolve().parent.parent)
    code = f"import sys; sys.path.insert(0, {where!r}); from mira.launch import main; sys.exit(main())"
    shell = ctypes.windll.shell32
    shell.ShellExecuteW.restype = ctypes.c_ssize_t
    done = shell.ShellExecuteW(None, "runas", sys.executable, subprocess.list2cmdline(["-c", code, *args]),
                               where, 1)
    return done > 32


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    admin = "--admin" in args
    args = [a for a in args if a != "--admin"]
    if admin and not is_admin():
        if not elevate(args):  # declined, or Windows could not start it; else this console ends here
            print(tr("Mira no se abrió como administrador.", "Mira was not opened as administrator."))
            input(tr("Presiona Enter para cerrar...", "Press Enter to close..."))
            return 1
        return 0
    tool = args.pop(0) if args and args[0] in TOOLS else ""
    ctypes.windll.kernel32.SetConsoleTitleW("Mira" + (f" - {tool}" if tool else ""))
    if tool == "probar":
        from .probar import main as run
    elif tool == "orillas":
        from .orillas import main as run
    else:
        from .app import main as run
    sys.argv = [f"mira {tool}".strip(), *args]
    try:
        code = run()
    except KeyboardInterrupt:
        code = 0
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
        if exc.code and not isinstance(exc.code, int):
            print(exc.code)
    if code:
        i18n.current()
        input(tr("\nPresiona Enter para cerrar...", "\nPress Enter to close..."))
    return code or 0


if __name__ == "__main__":
    sys.exit(main())
