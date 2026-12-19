"""Mira's setup wizard: language, eye tracker, screens, presenter and options, in a few clicks.

Run:  python -m mira.setup     (the installer opens it; Start menu: "Configurar Mira" / "Set up Mira")

What it sees stays in this window: the gaze dot on the screen map and the presenter's keys are shown
and forgotten. It writes your settings (~/.config/mira/mira.toml) when you press Save, and each
screen's calibration map when you calibrate one (screens.toml: a few numbers per screen, no gaze).
The logic it needs (what a button sent, which buttons to write) is in plain functions at the top,
tested without windows; the window itself is the Wizard class.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from . import app, i18n, keys, paths, rawkeys, screens, settings, voice
from .i18n import tr

TOBII_DOWNLOAD = "https://gaming.tobii.com/getstarted/"
EDGES = ["top", "bottom", "left", "right"]  # lupa_zones when the lupa opens by itself on the edges
MODIFIERS = {0x10: "Shift", 0xA0: "Shift", 0xA1: "Shift", 0x11: "Ctrl", 0xA2: "Ctrl", 0xA3: "Ctrl",
             0x12: "Alt", 0xA4: "Alt", 0xA5: "Alt", 0x5B: "Win", 0x5C: "Win"}
VOLUME_VKS = (0xAF, 0xAE)  # VolumeUp, VolumeDown: Windows types them itself, naming no device
COMBO_S = 0.1  # a modifier then a key this close together: one combination ("Alt+Tab")
QUIET_S = 0.8  # no key for this long after a press: that press is over
UI_ACTIONS = ("left_click", "right_click", "zoom", "scroll_up", "scroll_down", "gaze", "voice", "windows", "ring",
              "none")


def action_label(action: str) -> str:
    return {
        "left_click": tr("Clic izquierdo", "Left click"),
        "right_click": tr("Clic derecho", "Right click"),
        "zoom": tr("Lupa", "Magnifier (lupa)"),
        "scroll_up": tr("Subir la página", "Scroll up"),
        "scroll_down": tr("Bajar la página", "Scroll down"),
        "gaze": tr("Apagar y encender la mirada", "Turn gaze off and on"),
        "voice": tr("Voz de Freefall", "Freefall voice"),
        "windows": tr("Menú Inicio", "Start menu"),
        "ring": tr("Mostrar u ocultar el anillo", "Show or hide the ring"),
        "none": tr("Nada", "Nothing"),
    }[action]


@dataclass(frozen=True)
class Role:
    key: str
    optional: bool
    holds: bool  # holding it can send another key (volume keys just repeat: Mira scrolls on)
    tap: str  # default actions
    hold: str

    def label(self) -> str:
        return {"main": tr("Botón principal", "Main button"), "back": tr("Retroceso", "Back button"),
                "home": tr("Tercer botón (casa)", "Third button (home)"),
                "up": tr("Subir volumen", "Volume up"), "down": tr("Bajar volumen", "Volume down")}[self.key]

    def ask(self) -> str:
        return {"main": tr("el botón PRINCIPAL (el que avanza la diapositiva)",
                           "the MAIN button (the one that goes to the next slide)"),
                "back": tr("el botón de RETROCESO (el que regresa la diapositiva)",
                           "the BACK button (the one that goes to the previous slide)"),
                "home": tr("el TERCER botón, si tu presentador lo tiene",
                           "the THIRD button, if your presenter has one"),
                "up": tr("SUBIR VOLUMEN, si lo tiene", "VOLUME UP, if it has one"),
                "down": tr("BAJAR VOLUMEN, si lo tiene", "VOLUME DOWN, if it has one")}[self.key]


ROLES = (Role("main", False, True, "left_click", "zoom"), Role("back", True, True, "right_click", "none"),
         Role("home", True, True, "gaze", "voice"), Role("up", True, False, "scroll_up", "none"),
         Role("down", True, False, "scroll_down", "none"))


@dataclass
class Learned:
    tap: str | None = None
    hold: str | None = None  # None: holding it sends nothing else


# The Baseus presenter Mira was tried with (receiver "Wireless Present").
BASEUS_ID = "VID_1EA7&PID_1066"
BASEUS = {"main": Learned("PageDown", "B"), "back": Learned("PageUp", "Shift+F5"), "home": Learned("Tab", "Alt+Tab"),
          "up": Learned("VolumeUp"), "down": Learned("VolumeDown")}


def key_sent(events: list[tuple[float, int, bool]]) -> str | None:
    """What one press sent, the way mira.toml names it: "PageDown", "B", "Shift+F5", "Alt+Tab"...
    events: (time, virtual key, is_release), in order."""
    downs = [(t, vk) for t, vk, up in events if not up]
    if not downs:
        return None
    t0, first = downs[0]
    if first in MODIFIERS:
        for t, vk in downs[1:]:
            if vk not in MODIFIERS:
                return f"{MODIFIERS[first]}+{keys.name(vk)}" if t - t0 <= COMBO_S else keys.name(vk)
        return MODIFIERS[first]
    return keys.name(first)


def typing_key(vk: int) -> bool:
    """Letters, digits, space and Enter: your keyboard's typing, which never counts as a presenter."""
    return vk in (0x20, 0x0D) or 0x30 <= vk <= 0x5A


def buttons_for(learned: dict[str, Learned], actions: dict[tuple[str, str], str]) -> dict[str, str]:
    """[buttons] for mira.toml: each key a button sends -> its action. actions: (role, "tap"/"hold")."""
    out: dict[str, str] = {}
    for role in ROLES:
        got = learned.get(role.key)
        if not got or not got.tap:
            continue
        out[got.tap] = actions.get((role.key, "tap"), role.tap)
        if got.hold and got.hold != got.tap:
            out[got.hold] = actions.get((role.key, "hold"), role.hold)
    return out


def default_actions(learned: dict[str, Learned], has_voice: bool) -> dict[tuple[str, str], str]:
    acts: dict[tuple[str, str], str] = {}
    for role in ROLES:
        acts[(role.key, "tap")] = role.tap
        hold = role.hold
        if hold == "voice" and not has_voice:
            hold = "none"
        acts[(role.key, "hold")] = hold
    return acts


def side_of(s: screens.Screen, of: screens.Screen) -> str:
    """Where screen s is next to screen of: "arriba", "a la derecha"... (or English)."""
    dx = (s.left + s.width / 2) - (of.left + of.width / 2)
    dy = (s.top + s.height / 2) - (of.top + of.height / 2)
    if abs(dx) >= abs(dy):
        return tr("a la derecha", "to the right") if dx > 0 else tr("a la izquierda", "to the left")
    return tr("abajo", "below") if dy > 0 else tr("arriba", "above")


def mira_running() -> bool:
    """Whether a Mira is running now (its lock, see app.only_one)."""
    try:
        h = ctypes.windll.kernel32.OpenMutexW(0x00100000, False, "Local\\mira")  # SYNCHRONIZE
    except (AttributeError, OSError):
        return False
    if h:
        ctypes.windll.kernel32.CloseHandle(h)
        return True
    return False


def console_python() -> str:
    """python.exe next to this Python (the wizard may run under pythonw.exe, with no console)."""
    exe = Path(sys.executable)
    console = exe.with_name("python.exe")
    return str(console if console.is_file() else exe)


def launch(what: str = "", admin: bool = False) -> None:
    """Open Mira (or "probar", the guided test) in its own console window, maybe as administrator."""
    args = ["-m", "mira.launch"] + ([what] if what else [])
    if admin:
        ctypes.windll.shell32.ShellExecuteW(None, "runas", console_python(), subprocess.list2cmdline(args),
                                            None, 1)
    else:
        subprocess.Popen([console_python(), *args], creationflags=subprocess.CREATE_NEW_CONSOLE)


# -- the window ---------------------------------------------------------------------------------------

INK, MUTED, LINE, SOFT, BG = "#0F172A", "#64748B", "#E2E8F0", "#F1F5F9", "#FFFFFF"
ACCENT, ACCENT_DARK, ACCENT_SOFT = "#0E7490", "#155E75", "#CFFAFE"
OK, WARN, BAD, GAZE = "#15803D", "#B45309", "#B91C1C", "#F59E0B"
SIDE, SIDE_TEXT, SIDE_DIM = "#0F172A", "#F8FAFC", "#94A3B8"


class Wizard:
    STEPS = ("lang", "tracker", "screens", "presenter", "options", "done")

    def __init__(self, lang: str | None = None):
        import tkinter as tk
        from tkinter import ttk

        self.tk, self.ttk = tk, ttk
        screens.make_dpi_aware()  # the same pixels Mira uses
        self.lang = i18n.use(lang or "auto")
        self.root = tk.Tk()
        try:
            dpi = ctypes.windll.user32.GetDpiForSystem()
        except (AttributeError, OSError):
            dpi = 96
        self.scale = dpi / 96
        self.root.tk.call("tk", "scaling", dpi / 72)
        self.root.title("Mira")
        icon = paths.HERE / "mira.ico"
        if icon.is_file():
            self.root.iconbitmap(default=str(icon))
        self.root.configure(bg=BG)
        self.root.minsize(self.px(860), self.px(600))
        self._place_window(self.px(960), self.px(660))
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TCombobox", padding=self.px(4))
        self.f_title = ("Segoe UI Semibold", 20)
        self.f_h2 = ("Segoe UI Semibold", 12)
        self.f_body = ("Segoe UI", 11)
        self.f_small = ("Segoe UI", 9)
        self.f_big = ("Segoe UI Semibold", 15)

        self.step = 0
        self.all_screens = screens.list_screens()
        self.tracker_kind = "tobii"
        self.gaze = None  # the wizard's own connection to the tracker, while it is open
        self.gaze_error = ""
        self.gaze_busy = False
        self.area_mm = None
        self.tracker_screen: screens.Screen | None = None
        self.auto_screen: screens.Screen | None = None  # the one Tobii Experience is set up for
        self.calibrate_these: dict[str, object] = {}
        self.cal_status: dict[str, str] = {}
        self.cal_running = False
        self.presenter_mode = ""  # "baseus", "learn" or "none"
        self.presenter_id = ""
        self.learned: dict[str, Learned] = {}
        self.actions: dict[tuple[str, str], str] = {}
        self.action_vars: dict[tuple[str, str], object] = {}
        self.learn_at = 0  # which role is being learned
        self.learn_phase = "tap"
        self.capture: list[tuple[float, int, bool]] = []
        self.last_key_t = 0.0
        self.heard = ""  # what the Baseus check heard
        self.listener: KeyListener | None = None
        self.opt_lupa = tk.BooleanVar(value=True)
        self.opt_ring = tk.StringVar(value="click")
        self.opt_snap = tk.BooleanVar(value=True)
        self.opt_voice = tk.BooleanVar(value=False)
        self.freefall = tk.StringVar(value="")
        self.saved: tuple[Path, Path | None] | None = None
        self.save_error = ""

        self.side = tk.Frame(self.root, bg=SIDE, width=self.px(220))
        self.side.pack(side="left", fill="y")
        self.side.pack_propagate(False)
        self.main = tk.Frame(self.root, bg=BG)
        self.main.pack(side="left", fill="both", expand=True)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.show(0)
        self.root.after(100, self._tick)

    # -- small helpers ------------------------------------------------------------------------------
    def px(self, n: float) -> int:
        return int(round(n * self.scale))

    def _place_window(self, width: int, height: int) -> None:
        """In the middle of the screen your mouse is on."""
        from . import win

        x, y = win.pointer_pos()
        s = next((s for s in self.all_screens_or_none() if s.left <= x < s.left + s.width
                  and s.top <= y < s.top + s.height), None)
        if s is None:
            self.root.geometry(f"{width}x{height}")
            return
        self.root.geometry(f"{width}x{height}+{s.left + (s.width - width) // 2}+{s.top + (s.height - height) // 2}")

    def all_screens_or_none(self) -> list[screens.Screen]:
        try:
            return screens.list_screens()
        except OSError:
            return []

    def label(self, parent, text: str, font=None, fg=INK, bg=BG, wrap: int = 620, **kw):
        lab = self.tk.Label(parent, text=text, font=font or self.f_body, fg=fg, bg=bg, justify="left", anchor="w",
                            wraplength=self.px(wrap), **kw)
        return lab

    def button(self, parent, text: str, command, primary: bool = True):
        tk = self.tk
        b = tk.Button(parent, text=text, command=command, font=self.f_h2, cursor="hand2", relief="flat", bd=0,
                      padx=self.px(18), pady=self.px(8),
                      bg=ACCENT if primary else SOFT, fg=BG if primary else ACCENT_DARK,
                      activebackground=ACCENT_DARK if primary else LINE,
                      activeforeground=BG if primary else ACCENT_DARK, highlightthickness=0)
        return b

    def card(self, parent, title: str, text: str, selected: bool, command):
        tk = self.tk
        c = tk.Frame(parent, bg=ACCENT_SOFT if selected else BG, highlightthickness=self.px(2),
                     highlightbackground=ACCENT if selected else LINE, cursor="hand2")
        t = self.label(c, title, self.f_h2, bg=c["bg"], wrap=560)
        t.pack(fill="x", padx=self.px(14), pady=(self.px(10), 0 if text else self.px(10)))
        widgets = [c, t]
        if text:
            d = self.label(c, text, self.f_small, fg=MUTED, bg=c["bg"], wrap=560)
            d.pack(fill="x", padx=self.px(14), pady=(self.px(2), self.px(10)))
            widgets.append(d)
        for widget in widgets:
            widget.bind("<Button-1>", lambda _e: command())
        return c

    def status_row(self, parent, state: str, text: str, detail: str = ""):
        """A line with a coloured mark: state is "ok", "wait", "bad" or "warn"."""
        mark = {"ok": ("✓", OK), "wait": ("…", MUTED), "bad": ("✕", BAD), "warn": ("!", WARN)}[state]
        row = self.tk.Frame(parent, bg=BG)
        self.tk.Label(row, text=mark[0], font=self.f_big, fg=mark[1], bg=BG, width=2).pack(side="left", anchor="n")
        box = self.tk.Frame(row, bg=BG)
        box.pack(side="left", fill="x", expand=True)
        self.label(box, text, self.f_h2).pack(fill="x")
        if detail:
            self.label(box, detail, self.f_small, fg=MUTED, wrap=600).pack(fill="x")
        return row

    # -- pages ----------------------------------------------------------------------------------------
    def show(self, step: int) -> None:
        if self.STEPS[self.step] == "presenter" and self.STEPS[step] != "presenter":
            self._stop_listening()
        self.step = step
        for child in list(self.side.winfo_children()) + list(self.main.winfo_children()):
            child.destroy()
        self._sidebar()
        self.footer = self.tk.Frame(self.main, bg=BG)
        self.footer.pack(side="bottom", fill="x", padx=self.px(36), pady=self.px(22))
        body = self.tk.Frame(self.main, bg=BG)
        body.pack(fill="both", expand=True, padx=self.px(36), pady=(self.px(28), 0))
        self.body = body
        self.live: dict[str, object] = {}
        getattr(self, f"page_{self.STEPS[step]}")()

    def _sidebar(self) -> None:
        tk = self.tk
        tk.Label(self.side, text="◉  Mira", font=("Segoe UI Semibold", 18), fg=SIDE_TEXT, bg=SIDE,
                 anchor="w").pack(fill="x", padx=self.px(22), pady=(self.px(26), self.px(4)))
        tk.Label(self.side, text=tr("Configuración", "Setup"), font=self.f_small, fg=SIDE_DIM, bg=SIDE,
                 anchor="w").pack(fill="x", padx=self.px(24), pady=(0, self.px(22)))
        names = {"lang": tr("Idioma", "Language"), "tracker": tr("Rastreador", "Eye tracker"),
                 "screens": tr("Pantallas", "Screens"), "presenter": tr("Presentador", "Presenter"),
                 "options": tr("Opciones", "Options"), "done": tr("Listo", "Done")}
        for i, key in enumerate(self.STEPS):
            done, now = i < self.step, i == self.step
            mark = "✓" if done else str(i + 1)
            tk.Label(self.side, text=f"{mark}   {names[key]}", anchor="w",
                     font=("Segoe UI Semibold", 11) if now else ("Segoe UI", 11),
                     fg=SIDE_TEXT if now else ("#67E8F9" if done else SIDE_DIM), bg=SIDE).pack(
                fill="x", padx=self.px(24), pady=self.px(6))
        tk.Label(self.side, text=tr("Tu mirada nunca se guarda\nni se envía.", "Your gaze is never stored\nor sent."),
                 font=self.f_small, fg=SIDE_DIM, bg=SIDE, justify="left", anchor="w").pack(
            side="bottom", fill="x", padx=self.px(24), pady=self.px(22))

    def nav(self, next_text: str | None = None, can_next: bool = True, back: bool = True) -> None:
        if back and self.step > 0:
            self.button(self.footer, tr("Atrás", "Back"), lambda: self.show(self.step - 1), primary=False).pack(
                side="left")
        if next_text is not False:
            b = self.button(self.footer, next_text or tr("Siguiente", "Next"), self.next_step)
            b.pack(side="right")
            if not can_next:
                b.configure(state="disabled", bg=LINE, cursor="arrow")
            self.live["next"] = b

    def next_step(self) -> None:
        self.show(min(self.step + 1, len(self.STEPS) - 1))

    def heading(self, title: str, sub: str = "") -> None:
        self.label(self.body, title, self.f_title).pack(fill="x")
        if sub:
            self.label(self.body, sub, fg=MUTED).pack(fill="x", pady=(self.px(4), self.px(16)))

    # 1. language
    def page_lang(self) -> None:
        self.heading("Mira", tr("Tu mirada apunta, un presentador hace clic. Vamos a dejarlo listo en unos minutos.",
                                "Your gaze points, a presenter clicks. Let's get it ready in a few minutes."))
        row = self.tk.Frame(self.body, bg=BG)
        row.pack(fill="x", pady=(0, self.px(18)))
        for code, name, note in (("es", "Español", "Mira te habla en español"),
                                 ("en", "English", "Mira speaks English")):
            c = self.card(row, name, note, self.lang == code, lambda code=code: self._set_lang(code))
            c.pack(side="left", fill="x", expand=True, padx=(0, self.px(12)))
        self.label(self.body, tr("Vas a necesitar", "You will need"), self.f_h2).pack(fill="x", pady=(self.px(6), 0))
        for line in (tr("Un rastreador de mirada con su app: Tobii Experience, con tu pantalla configurada y "
                        "calibrada.",
                        "An eye tracker with its app: Tobii Experience, with your screen set up and calibrated."),
                     tr("Un presentador inalámbrico de diapositivas, para hacer clic (puedes agregarlo después).",
                        "A wireless slide presenter, to click (you can add it later)."),
                     tr("Unos 5 minutos, y 1 minuto más por cada pantalla extra que quieras calibrar.",
                        "About 5 minutes, plus 1 minute for each extra screen you want to calibrate.")):
            self.label(self.body, "•  " + line).pack(fill="x", pady=self.px(2))
        if mira_running():
            self.status_row(self.body, "warn", tr("Mira está abierto", "Mira is running"),
                            tr("Ciérralo (Ctrl+C en su ventana) antes de seguir: si no, también toma los botones "
                               "del presentador.",
                               "Close it (Ctrl+C in its window) before you go on, or it also takes the presenter's "
                               "buttons.")).pack(fill="x", pady=(self.px(14), 0))
        self.nav(tr("Empezar", "Start"), back=False)

    def _set_lang(self, code: str) -> None:
        self.lang = i18n.use(code)
        self.show(self.step)

    # 2. eye tracker
    def page_tracker(self) -> None:
        from . import tobii

        self.heading(tr("Tu rastreador de mirada", "Your eye tracker"),
                     tr("Mira lee tu mirada de Tobii Experience. Mira al centro de tu pantalla mientras reviso.",
                        "Mira reads your gaze from Tobii Experience. Look at the middle of your screen while I check."))
        if self.tracker_kind == "mouse":
            self.status_row(self.body, "ok", tr("Sin rastreador: el mouse hace de mirada", "No tracker: the mouse "
                                                "stands in for your gaze"),
                            tr("Sirve para conocer Mira (anillo, imán, lupa, botones), no para usarlo de verdad.",
                               "Good for getting to know Mira (ring, snap, lupa, buttons), not for real use.")).pack(
                fill="x", pady=self.px(6))
            self.button(self.body, tr("Usar mi rastreador", "Use my eye tracker"), self._use_tobii, primary=False).pack(
                anchor="w", pady=self.px(12))
            self.nav()
            return
        installed = tobii.DEFAULT_DLL.is_file()
        self.status_row(self.body, "ok" if installed else "bad",
                        tr("Tobii Experience instalado", "Tobii Experience installed") if installed else
                        tr("No encontré Tobii Experience", "Tobii Experience not found"),
                        "" if installed else tr("Instálalo, conecta tu Tobii, configura tu pantalla y calibra.",
                                                "Install it, plug in your Tobii, set up your screen and calibrate.")
                        ).pack(fill="x", pady=self.px(6))
        if not installed:
            self.button(self.body, tr("Descargar Tobii Experience", "Download Tobii Experience"),
                        lambda: webbrowser.open(TOBII_DOWNLOAD), primary=False).pack(anchor="w", padx=self.px(40))
        holder = self.tk.Frame(self.body, bg=BG)
        holder.pack(fill="x")
        self.live["tracker_rows"] = holder
        self.live["tracker_state"] = None
        if installed and self.gaze is None and not self.gaze_busy:
            self._connect()
        links = self.tk.Frame(self.body, bg=BG)
        links.pack(fill="x", pady=(self.px(18), 0))
        self.button(links, tr("Reintentar", "Try again"), self._reconnect, primary=False).pack(side="left")
        self.button(links, tr("No tengo rastreador: probar con el mouse", "I have no tracker: try with the mouse"),
                    self._use_mouse, primary=False).pack(side="left", padx=self.px(10))
        self.nav(can_next=self.gaze is not None)

    def _use_mouse(self) -> None:
        self._disconnect()
        self.tracker_kind = "mouse"
        self.show(self.step)

    def _use_tobii(self) -> None:
        self.tracker_kind = "tobii"
        self.show(self.step)

    def _reconnect(self) -> None:
        self._disconnect()
        self.show(self.step)

    def _connect(self) -> None:
        """Open the tracker on a thread: Tobii can take a second or two to answer."""
        from .gaze import GazeError, open_source

        self.gaze_busy, self.gaze_error = True, ""

        def work() -> None:
            try:
                g = open_source({"tracker": "tobii", "tobii_dll": ""})
                g.start()
                area = g.display_area_mm()
            except (GazeError, OSError) as exc:
                self.gaze_error = str(exc)
                self.gaze_busy = False
                return
            self.area_mm = area
            try:
                self.auto_screen, _ = screens.pick_tracker_screen(self.all_screens, "auto", area)
            except ValueError:
                self.auto_screen = None
            if self.tracker_screen is None:
                self.tracker_screen = self.auto_screen
            self.gaze = g
            self.gaze_busy = False

        threading.Thread(target=work, name="setup-tracker", daemon=True).start()

    def _disconnect(self) -> None:
        g, self.gaze = self.gaze, None
        if g is not None:
            try:
                g.stop()
            except OSError:
                pass

    def _tracker_rows(self) -> None:
        """Refresh the tracker's lines when what we know changes."""
        holder = self.live.get("tracker_rows")
        if holder is None:
            return
        seen = self.gaze.latest(0.3) if self.gaze else None
        state = (self.gaze_busy, self.gaze_error, self.gaze is not None, seen is not None, self.area_mm is not None)
        if state == self.live.get("tracker_state"):
            return
        self.live["tracker_state"] = state
        for child in holder.winfo_children():
            child.destroy()
        rows = []
        if self.gaze_busy:
            rows.append(("wait", tr("Conectando con el rastreador…", "Connecting to the tracker…"), ""))
        elif self.gaze_error:
            rows.append(("bad", tr("No pude abrir el rastreador", "Could not open the tracker"), self.gaze_error))
        elif self.gaze is not None:
            rows.append(("ok", tr(f"{self.gaze.name} conectado", f"{self.gaze.name} connected"), ""))
            if seen:
                rows.append(("ok", tr("Te ve: encontré tus ojos", "It sees you: your eyes were found"), ""))
            else:
                rows.append(("wait", tr("Mira a tu pantalla: todavía no veo tus ojos",
                                        "Look at your screen: no eyes seen yet"),
                             tr("Siéntate como siempre, frente al rastreador.", "Sit as usual, facing the tracker.")))
            if self.area_mm:
                w_mm, h_mm = self.area_mm
                rows.append(("ok", tr("Pantalla configurada en Tobii Experience", "Screen set up in Tobii Experience"),
                             f"{w_mm:.0f} × {h_mm:.0f} mm"))
            else:
                rows.append(("warn", tr("Falta configurar tu pantalla en Tobii Experience",
                                        "Your screen is not set up in Tobii Experience yet"),
                             tr("En Tobii Experience: configuración de pantalla, luego calibrar. O elige la pantalla "
                                "en el siguiente paso.",
                                "In Tobii Experience: display setup, then calibrate. Or pick the screen in the next "
                                "step.")))
        for state_, text, detail in rows:
            self.status_row(holder, state_, text, detail).pack(fill="x", pady=self.px(6))
        nxt = self.live.get("next")
        if nxt is not None and self.gaze is not None:
            nxt.configure(state="normal", bg=ACCENT, cursor="hand2")

    # 3. screens
    def page_screens(self) -> None:
        self.heading(tr("Tus pantallas", "Your screens"),
                     tr("Haz clic en la pantalla donde está montado tu rastreador. El punto naranja es tu mirada.",
                        "Click the screen your eye tracker is mounted on. The orange dot is your gaze."))
        tk = self.tk
        cw, ch = self.px(640), self.px(230)
        canvas = tk.Canvas(self.body, width=cw, height=ch, bg=SOFT, highlightthickness=0)
        canvas.pack(fill="x")
        self.live["canvas"] = canvas
        self._draw_screens()
        canvas.bind("<Button-1>", self._click_screen)
        t = self.tracker_screen
        if self.tracker_kind == "mouse":
            note = tr("Con el mouse no hace falta calibrar.", "With the mouse there is nothing to calibrate.")
        elif t is None:
            note = tr("Tobii Experience no dice dónde está: elígela con un clic.",
                      "Tobii Experience does not say where it is: pick it with a click.")
        elif self.auto_screen and t.name == self.auto_screen.name:
            note = tr(f"Tobii Experience dice que está en {t.name}.", f"Tobii Experience says it is on {t.name}.")
        else:
            note = tr(f"Elegiste {t.name}. Configura esa pantalla en Tobii Experience y calibra ahí.",
                      f"You picked {t.name}. Set up that screen in Tobii Experience and calibrate there.")
        self.label(self.body, note, fg=MUTED).pack(fill="x", pady=(self.px(8), self.px(10)))
        others = [s for s in self.all_screens if t and s.name != t.name]
        if self.tracker_kind != "mouse" and t and self.gaze is not None and others:
            self.label(self.body, tr("Otras pantallas (opcional)", "Other screens (optional)"),
                       self.f_h2).pack(fill="x")
            self.label(self.body, tr("Mira las alcanza con un mapa: cada una se pone negra y miras 12 puntos, hasta "
                                     "que cada anillo se llene. Más cerca del rastreador, mejor.",
                                     "Mira reaches them with a map: each one goes black and you look at 12 dots "
                                     "until each ring fills. Closer to the tracker works better."),
                       self.f_small, fg=MUTED).pack(fill="x", pady=(0, self.px(4)))
            for s in others:
                var = self.calibrate_these.setdefault(s.name, tk.BooleanVar(value=False))
                line = tk.Frame(self.body, bg=BG)
                line.pack(fill="x")
                tk.Checkbutton(line, text=tr(f"Calibrar {s.name} ({side_of(s, t)})", f"Calibrate {s.name} "
                                             f"({side_of(s, t)})"), variable=var, font=self.f_body, bg=BG,
                               activebackground=BG, anchor="w").pack(side="left")
                lab = self.label(line, self.cal_status.get(s.name, ""), self.f_small, fg=MUTED, wrap=380)
                lab.pack(side="left", padx=self.px(10))
                self.live[f"cal_{s.name}"] = lab
            b = self.button(self.body, tr("Calibrar las elegidas", "Calibrate the ones picked"), self._calibrate,
                            primary=False)
            b.pack(anchor="w", pady=(self.px(8), 0))
            self.live["cal_button"] = b
        self.nav(can_next=t is not None or self.tracker_kind == "mouse")

    def _draw_screens(self) -> None:
        canvas = self.live.get("canvas")
        if canvas is None:
            return
        canvas.delete("all")
        ss = self.all_screens
        if not ss:
            return
        left, top = min(s.left for s in ss), min(s.top for s in ss)
        right, bottom = max(s.left + s.width for s in ss), max(s.top + s.height for s in ss)
        cw, ch = int(canvas["width"]), int(canvas["height"])
        pad = self.px(16)
        k = min((cw - 2 * pad) / (right - left), (ch - 2 * pad - self.px(14)) / (bottom - top))
        ox = (cw - (right - left) * k) / 2
        oy = pad
        self.live["map"] = (left, top, k, ox, oy)
        for s in ss:
            x0, y0 = ox + (s.left - left) * k, oy + (s.top - top) * k
            x1, y1 = x0 + s.width * k, y0 + s.height * k
            mine = self.tracker_screen is not None and s.name == self.tracker_screen.name
            canvas.create_rectangle(x0 + 2, y0 + 2, x1 - 2, y1 - 2, fill=ACCENT_SOFT if mine else BG,
                                    outline=ACCENT if mine else "#CBD5E1", width=3 if mine else 1)
            star = "  ★" if s.primary else ""
            canvas.create_text((x0 + x1) / 2, (y0 + y1) / 2 - self.px(9), text=f"{s.name}{star}",
                               font=self.f_h2, fill=INK)
            canvas.create_text((x0 + x1) / 2, (y0 + y1) / 2 + self.px(10), text=f"{s.width} × {s.height}",
                               font=self.f_small, fill=MUTED)
            if mine and self.tracker_kind != "mouse":
                bw = (x1 - x0) * 0.36
                cx = (x0 + x1) / 2
                canvas.create_rectangle(cx - bw / 2, y1 + 3, cx + bw / 2, y1 + self.px(9), fill=INK, outline="")
        self._draw_gaze()

    def _draw_gaze(self) -> None:
        canvas, m = self.live.get("canvas"), self.live.get("map")
        if canvas is None or m is None:
            return
        canvas.delete("gaze")
        t = self.tracker_screen
        g = self.gaze.latest(0.3) if self.gaze else None
        if t is None or g is None:
            return
        left, top, k, ox, oy = m
        x = ox + (t.left + g.x * t.width - left) * k
        y = oy + (t.top + g.y * t.height - top) * k
        r = self.px(7)
        canvas.create_oval(x - r, y - r, x + r, y + r, fill=GAZE, outline=BG, width=2, tags="gaze")

    def _click_screen(self, event) -> None:
        m = self.live.get("map")
        if m is None:
            return
        left, top, k, ox, oy = m
        x, y = left + (event.x - ox) / k, top + (event.y - oy) / k
        for s in self.all_screens:
            if s.left <= x < s.left + s.width and s.top <= y < s.top + s.height:
                self.tracker_screen = s
                self.show(self.step)
                return

    def _calibrate(self) -> None:
        """Calibrate each screen ticked, one after the other, with Mira's own --extend (its windows)."""
        if self.cal_running or self.tracker_screen is None:
            return
        todo = [name for name, var in self.calibrate_these.items() if var.get()]
        if not todo:
            return
        self.cal_running = True
        cfg_dir = Path(tempfile.mkdtemp(prefix="mira-setup-"))
        cfg = cfg_dir / "mira.toml"
        cfg.write_text(settings.render(settings.template_for(self.lang).read_text(encoding="utf-8"),
                                       self._values(), {}), encoding="utf-8")
        self._disconnect()  # the calibration opens the tracker itself
        for name in todo:
            self.cal_status[name] = tr("en espera", "waiting")

        def work() -> None:
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
            for name in todo:
                self.cal_status[name] = tr("calibrando: mira los puntos…", "calibrating: look at the dots…")
                run = subprocess.run([console_python(), "-m", "mira", "--config", str(cfg), "--extend", name],
                                     capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                                     creationflags=subprocess.CREATE_NO_WINDOW)
                lines = [ln.strip() for ln in (run.stdout + run.stderr).splitlines() if ln.strip()]
                tail = " · ".join(lines[-2:]) if lines else ""
                ok = run.returncode == 0
                self.cal_status[name] = ("✓ " if ok else "✕ ") + (tail or (tr("listo", "done") if ok else
                                                                          tr("no se guardó", "not saved")))
            cfg.unlink(missing_ok=True)
            try:
                cfg_dir.rmdir()
            except OSError:
                pass
            self.cal_running = False
            self._connect()

        threading.Thread(target=work, name="setup-calibrate", daemon=True).start()

    # 4. presenter
    def page_presenter(self) -> None:
        self.heading(tr("Tu presentador", "Your presenter"),
                     tr("Sus botones hacen los clics. Sólo los suyos: las mismas teclas en tu teclado siguen igual.",
                        "Its buttons do the clicking. Only its own: the same keys on your keyboard stay as they are."))
        modes = (("baseus", tr("Baseus (probado con Mira)", "Baseus (tried with Mira)"),
                  tr("Su receptor USB se llama \"Wireless Present\". Ya sé qué manda cada botón.",
                     "Its USB receiver is called \"Wireless Present\". I already know what each button sends.")),
                 ("learn", tr("Otro presentador: enséñame sus botones", "Another presenter: show me its buttons"),
                  tr("Presionas cada botón y yo apunto qué manda. Casi todos sirven (AvPág, RePág...).",
                     "You press each button and I note what it sends. Most presenters work (PageDown, PageUp...).")),
                 ("none", tr("Sin presentador por ahora", "No presenter for now"),
                  tr("Sólo verás el anillo de tu mirada. Vuelve a este asistente cuando tengas uno.",
                     "You will only see your gaze ring. Come back to this wizard when you have one.")))
        grid = self.tk.Frame(self.body, bg=BG)
        grid.pack(fill="x")
        for key, title, text in modes:
            if self.presenter_mode:  # chosen: a row of three, titles only, to leave room for its buttons
                self.card(grid, title.split(":")[0].split(" (")[0], "", self.presenter_mode == key,
                          lambda key=key: self._set_presenter(key)).pack(side="left", fill="x", expand=True,
                                                                         padx=(0, self.px(8)))
            else:
                self.card(grid, title, text, False, lambda key=key: self._set_presenter(key)).pack(
                    fill="x", pady=self.px(4))
        area = self.tk.Frame(self.body, bg=BG)
        area.pack(fill="both", expand=True, pady=(self.px(12), 0))
        self.live["presenter_area"] = area
        if self.presenter_mode in ("baseus", "learn"):
            self._start_listening()
        self._presenter_area()
        ready = self.presenter_mode == "none" or bool(self.learned.get("main") and self.learned["main"].tap)
        self.nav(can_next=ready)

    def _set_presenter(self, mode: str) -> None:
        self.presenter_mode = mode
        if mode == "baseus":
            self.presenter_id = BASEUS_ID
            self.learned = {k: Learned(v.tap, v.hold) for k, v in BASEUS.items()}
            self.heard = ""
        elif mode == "learn":
            self.presenter_id = ""
            self.learned = {}
            self.learn_at, self.learn_phase, self.capture = 0, "tap", []
        else:
            self.presenter_id = ""
            self.learned = {}
        self.actions = default_actions(self.learned, bool(self.freefall.get()))
        self.show(self.step)

    def _presenter_area(self) -> None:
        area = self.live.get("presenter_area")
        if area is None:
            return
        for child in area.winfo_children():
            child.destroy()
        if self.presenter_mode == "learn" and self.learn_at < len(ROLES):
            role = ROLES[self.learn_at]
            if self.learn_phase == "tap":
                ask = tr(f"Presiona y suelta {role.ask()}.", f"Press and let go of {role.ask()}.")
            else:
                ask = tr("Ahora mantenlo presionado unos 2 segundos y suéltalo.",
                         "Now hold it down for about 2 seconds and let go.")
            self.label(area, ask, self.f_big, fg=ACCENT_DARK).pack(fill="x")
            hint = tr("Si un botón te cambia de ventana, regresa aquí: el asistente sigue escuchando.",
                      "If a button switches windows, come back here: the wizard keeps listening.")
            self.label(area, hint, self.f_small, fg=MUTED).pack(fill="x", pady=(self.px(2), self.px(8)))
            row = self.tk.Frame(area, bg=BG)
            row.pack(fill="x")
            self.button(row, tr("Repetir este botón", "Redo this button"), self._redo_role, primary=False).pack(
                side="left")
            if role.optional or self.learn_phase == "hold":
                skip = tr("Saltar", "Skip") if self.learn_phase == "tap" else tr("No hace nada distinto", "It does "
                                                                                  "nothing different")
                self.button(row, skip, self._skip_role, primary=False).pack(side="left", padx=self.px(10))
        elif self.presenter_mode == "baseus":
            heard = self.heard or tr("Presiona un botón del presentador para comprobar que es el tuyo.",
                                     "Press a presenter button to check it is yours.")
            self.label(area, heard, fg=MUTED).pack(fill="x", pady=(0, self.px(6)))
        if self.presenter_mode in ("baseus", "learn") and self.learned:
            self._mapping(area)

    def _mapping(self, parent) -> None:
        """Each learned key and what it does, with a list to change it."""
        ttk = self.ttk
        table = self.tk.Frame(parent, bg=BG)
        table.pack(fill="x", pady=(self.px(8), 0))
        labels = [action_label(a) for a in UI_ACTIONS]
        r = 0
        for role in ROLES:
            got = self.learned.get(role.key)
            if not got or not got.tap:
                continue
            for kind, key in (("tap", got.tap), ("hold", got.hold)):
                if not key or (kind == "hold" and key == got.tap):
                    continue
                what = role.label() if kind == "tap" else tr("   mantenido", "   held")
                self.label(table, what, self.f_body, wrap=200).grid(row=r, column=0, sticky="w", pady=self.px(1))
                self.label(table, key, self.f_small, fg=MUTED, wrap=160).grid(row=r, column=1, sticky="w",
                                                                              padx=self.px(10))
                var = self.tk.StringVar(value=action_label(self.actions.get((role.key, kind), "none")))
                box = ttk.Combobox(table, values=labels, textvariable=var, state="readonly", width=28)
                box.grid(row=r, column=2, sticky="w", pady=self.px(1))
                box.bind("<<ComboboxSelected>>", lambda _e, rk=(role.key, kind), v=var: self._pick_action(rk, v))
                r += 1

    def _pick_action(self, role_kind: tuple[str, str], var) -> None:
        by_label = {action_label(a): a for a in UI_ACTIONS}
        self.actions[role_kind] = by_label.get(var.get(), "none")

    def _redo_role(self) -> None:
        self.learn_phase, self.capture = "tap", []
        self.learned.pop(ROLES[self.learn_at].key, None)
        self._presenter_area()

    def _skip_role(self) -> None:
        self.capture = []
        self.learn_phase = "tap"
        self.learn_at += 1
        self._learning_changed()

    def _learning_changed(self) -> None:
        self.actions = {**default_actions(self.learned, bool(self.freefall.get())), **self.actions}
        self._presenter_area()
        nxt = self.live.get("next")
        if nxt is not None and self.learned.get("main") and self.learned["main"].tap:
            nxt.configure(state="normal", bg=ACCENT, cursor="hand2")

    def _start_listening(self) -> None:
        if self.listener is None:
            self.listener = KeyListener()
            self.listener.start()

    def _stop_listening(self) -> None:
        if self.listener is not None:
            self.listener.stop()
            self.listener = None

    def _keys(self) -> None:
        """Take what the presenter sent since the last tick."""
        if self.listener is None:
            return
        now = time.monotonic()
        while True:
            try:
                t, vk, up, device = self.listener.events.get_nowait()
            except queue.Empty:
                break
            if device and self.presenter_id and not rawkeys.is_device(device, self.presenter_id):
                if self.presenter_mode == "baseus" and not up and not typing_key(vk):
                    self.heard = tr(f"Ese botón llegó de otro aparato ({app._vid_pid(device)}). Si es tu "
                                    "presentador, elige «Otro presentador».",
                                    f"That button came from another device ({app._vid_pid(device)}). If it is your "
                                    "presenter, pick \"Another presenter\".")
                    self._presenter_area()
                continue
            if not device and vk not in VOLUME_VKS:
                continue
            if device and not self.presenter_id:
                if typing_key(vk):
                    continue  # your keyboard's typing does not make it the presenter
                self.presenter_id = app._vid_pid(device)
            if self.presenter_mode == "baseus":
                if not up:
                    self.heard = tr(f"✓ Llegó {keys.name(vk)} de tu Baseus.", f"✓ {keys.name(vk)} came from your "
                                                                             "Baseus.")
                    self._presenter_area()
                continue
            self.capture.append((t, vk, up))
            self.last_key_t = t
        if self.presenter_mode == "learn" and self.capture and now - self.last_key_t > QUIET_S:
            self._press_done()

    def _press_done(self) -> None:
        if self.learn_at >= len(ROLES):
            self.capture = []
            return
        role = ROLES[self.learn_at]
        sent = key_sent(self.capture)
        self.capture = []
        if sent is None:
            return
        if self.learn_phase == "tap":
            self.learned[role.key] = Learned(sent)
            if role.holds:
                self.learn_phase = "hold"
            else:
                self.learn_at += 1
        else:
            got = self.learned.setdefault(role.key, Learned(sent))
            got.hold = sent if sent != got.tap else None
            self.learn_phase = "tap"
            self.learn_at += 1
        self._learning_changed()

    # 5. options
    def page_options(self) -> None:
        tk = self.tk
        self.heading(tr("Opciones", "Options"),
                     tr("Lo recomendado ya está marcado. Todo se puede cambiar después en mira.toml o con este "
                        "asistente.",
                        "The recommended choices are ticked. You can change everything later in mira.toml or with "
                        "this wizard."))

        def check(var, title, text):
            box = tk.Frame(self.body, bg=BG)
            box.pack(fill="x", pady=self.px(5))
            tk.Checkbutton(box, text=title, variable=var, font=self.f_h2, bg=BG, activebackground=BG,
                           anchor="w").pack(fill="x")
            self.label(box, text, self.f_small, fg=MUTED).pack(fill="x", padx=self.px(26))

        check(self.opt_lupa, tr("La lupa se abre sola en las orillas", "The lupa opens by itself at the edges"),
              tr("Si miras quieto 1 segundo una orilla de la pantalla (barra de tareas, pestañas), aparece una copia "
                 "ampliada en el centro, donde el rastreador atina mejor. Una X grande la cierra.",
                 "If you look steadily at a screen edge for 1 second (taskbar, tabs), an enlarged copy shows in the "
                 "middle, where the tracker aims best. A big X closes it."))
        check(self.opt_snap, tr("Imán", "Snap"),
              tr("El clic cae en el centro del botón, pestaña o ícono más cercano a tu mirada.",
                 "The click lands in the middle of the nearest button, tab or icon."))
        ring = tk.Frame(self.body, bg=BG)
        ring.pack(fill="x", pady=self.px(5))
        self.label(ring, tr("El anillo de tu mirada", "Your gaze ring"), self.f_h2).pack(fill="x")
        for value, text in (("click", tr("Sólo un destello donde cae cada clic (menos distracción)",
                                         "Only a flash where each click lands (less distracting)")),
                            ("always", tr("Siempre visible, siguiendo tu mirada", "Always on, following your gaze"))):
            tk.Radiobutton(ring, text=text, value=value, variable=self.opt_ring, font=self.f_body, bg=BG,
                           activebackground=BG, anchor="w").pack(fill="x", padx=self.px(4))
        voice_box = tk.Frame(self.body, bg=BG)
        voice_box.pack(fill="x", pady=self.px(5))
        tk.Checkbutton(voice_box, text=tr("Voz de Freefall (opcional)", "Freefall voice (optional)"),
                       variable=self.opt_voice, font=self.f_h2, bg=BG, activebackground=BG, anchor="w",
                       command=lambda: self.show(self.step)).pack(fill="x")
        if self.opt_voice.get():
            line = tk.Frame(voice_box, bg=BG)
            line.pack(fill="x", padx=self.px(26))
            tk.Entry(line, textvariable=self.freefall, font=self.f_body, width=44, relief="solid", bd=1).pack(
                side="left")
            self.button(line, tr("Elegir carpeta", "Pick folder"), self._pick_freefall, primary=False).pack(
                side="left", padx=self.px(8))
            folder = self.freefall.get()
            msg = (tr("La carpeta donde instalaste Freefall (la que tiene .venv).",
                      "The folder you installed Freefall in (the one with .venv).") if not folder else
                   (tr("✓ Freefall encontrado.", "✓ Freefall found.") if not voice.problem(folder) else
                    tr("No encontré Freefall en esa carpeta.", "No Freefall in that folder.")))
            self.label(voice_box, msg, self.f_small, fg=MUTED).pack(fill="x", padx=self.px(26))
        if self.save_error:
            self.status_row(self.body, "bad", tr("No se guardó", "Not saved"), self.save_error).pack(fill="x")
        self.nav(tr("Guardar", "Save"))
        self.live["next"].configure(command=self._save)

    def _pick_freefall(self) -> None:
        from tkinter import filedialog

        folder = filedialog.askdirectory(parent=self.root, title="Freefall")
        if folder:
            self.freefall.set(str(Path(folder)))
            self.show(self.step)

    def _values(self) -> dict[str, object]:
        t = self.tracker_screen
        screen = "auto" if t is None or (self.auto_screen and t.name == self.auto_screen.name) else t.name
        freefall = self.freefall.get() if self.opt_voice.get() else ""
        return {"language": self.lang, "tracker": self.tracker_kind, "screen": screen,
                "presenter": self.presenter_id if self.presenter_mode in ("baseus", "learn") else "",
                "ring": self.opt_ring.get(), "snap_px": 24 if self.opt_snap.get() else 0,
                "lupa_zones": EDGES if self.opt_lupa.get() else [], "freefall": freefall}

    def _buttons(self) -> dict[str, str]:
        if self.presenter_mode not in ("baseus", "learn"):
            return {}
        acts = dict(self.actions)
        if not (self.opt_voice.get() and self.freefall.get()):
            acts = {k: ("none" if a == "voice" else a) for k, a in acts.items()}
        return buttons_for(self.learned, acts)

    def _save(self) -> None:
        text = settings.render(settings.template_for(self.lang).read_text(encoding="utf-8"), self._values(),
                               self._buttons())
        try:
            self.saved = settings.save(text)
        except SystemExit as exc:
            self.save_error = str(exc)
            self.show(self.step)
            return
        self.save_error = ""
        self.show(self.step + 1)

    # 6. done
    def page_done(self) -> None:
        self.heading(tr("¡Listo!", "All set!"), tr("Tus ajustes están guardados. Abre Mira y mira un botón: el "
                                                   "principal del presentador hace clic ahí.",
                                                   "Your settings are saved. Open Mira and look at a button: the "
                                                   "presenter's main button clicks there."))
        if self.saved:
            where, backup = self.saved
            self.status_row(self.body, "ok", tr("Ajustes guardados", "Settings saved"), str(where) + (
                tr(f"\nLos anteriores quedaron en {backup.name}.", f"\nThe earlier ones were kept as {backup.name}.")
                if backup else "")).pack(fill="x", pady=self.px(6))
        buttons = self._buttons()
        if buttons:
            lines = "\n".join(f"{k}  →  {action_label(a)}" for k, a in buttons.items() if a != "none")
            self.status_row(self.body, "ok", tr("Botones", "Buttons"), lines).pack(fill="x", pady=self.px(6))
        row = self.tk.Frame(self.body, bg=BG)
        row.pack(fill="x", pady=(self.px(16), 0))
        self.button(row, tr("Abrir Mira", "Open Mira"), lambda: self._open("")).pack(side="left")
        self.button(row, tr("Como administrador", "As administrator"), lambda: self._open("", admin=True),
                    primary=False).pack(side="left", padx=self.px(10))
        self.button(row, tr("Prueba guiada", "Guided test"), lambda: self._open("probar"), primary=False).pack(
            side="left")
        self.label(self.body, tr("Como administrador, Mira también hace clic en ventanas de administrador "
                                 "(Administrador de tareas, instaladores); Windows pide permiso cada vez.",
                                 "As administrator, Mira also clicks in administrator windows (Task Manager, "
                                 "installers); Windows asks for permission each time."),
                   self.f_small, fg=MUTED).pack(fill="x", pady=(self.px(10), 0))
        self.label(self.body, tr("Ctrl+C en la ventana de Mira lo cierra. Este asistente está en el menú Inicio: "
                                 "\"Configurar Mira\".",
                                 "Ctrl+C in Mira's window closes it. This wizard is in the Start menu: "
                                 "\"Set up Mira\"."),
                   self.f_small, fg=MUTED).pack(fill="x", pady=(self.px(4), 0))
        self.nav(tr("Cerrar", "Close"))
        self.live["next"].configure(command=self.quit)

    def _open(self, what: str, admin: bool = False) -> None:
        self._disconnect()
        launch(what, admin)
        self.root.after(400, self.quit)

    # -- ticking ------------------------------------------------------------------------------------
    def _tick(self) -> None:
        try:
            page = self.STEPS[self.step]
            if page == "tracker":
                self._tracker_rows()
            elif page == "screens":
                self._draw_gaze()
                for name, text in self.cal_status.items():
                    lab = self.live.get(f"cal_{name}")
                    if lab is not None and lab.winfo_exists() and lab["text"] != text:
                        lab.configure(text=text)
                b = self.live.get("cal_button")
                if b is not None and b.winfo_exists():
                    b.configure(state="disabled" if self.cal_running else "normal")
            elif page == "presenter":
                self._keys()
        finally:
            self.root.after(60, self._tick)

    def quit(self) -> None:
        self._stop_listening()
        self._disconnect()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


class KeyListener(threading.Thread):
    """Keys and the device that sent them (Raw Input), on a thread of its own: its hidden window
    needs its own message loop. Nothing here blocks or swallows a key: it only listens."""

    def __init__(self) -> None:
        super().__init__(name="setup-keys", daemon=True)
        self.events: queue.Queue = queue.Queue()
        self._stop = threading.Event()

    def run(self) -> None:
        from . import calibrate

        raw = rawkeys.RawKeys(lambda vk, up, device: self.events.put((time.monotonic(), vk, up, device)))
        try:
            while not self._stop.is_set():
                calibrate.pump(0.05)
        finally:
            raw.close()

    def stop(self) -> None:
        self._stop.set()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m mira.setup", description="Mira's setup wizard")
    ap.add_argument("--lang", choices=i18n.LANGS, help="es or en (default: your settings, else Windows' language)")
    args = ap.parse_args(argv)
    lang = args.lang
    if lang is None and paths.USER_CONFIG.is_file():
        try:
            lang = app.load_config(paths.USER_CONFIG).get("language")
        except SystemExit:
            lang = None
    try:
        import tkinter  # noqa: F401
    except ImportError:
        print(tr("Este Python no trae tkinter: instala Python desde python.org (con tcl/tk).",
                 "This Python has no tkinter: install Python from python.org (with tcl/tk)."))
        return 2
    Wizard(lang).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
