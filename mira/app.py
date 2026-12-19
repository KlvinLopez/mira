"""Mira: look at something, press the presenter's button, and it is clicked.

Run:  python -m mira                    (Ctrl+C in its window quits)
      python -m mira --learn            (what each key sends, and from which device)
      python -m mira --extend DISPLAY2  (calibrate: the tracker's screen or another one)
      python -m mira --init             (copy the default settings to ~/.config/mira/mira.toml)

The eye tracker (gaze.py; tobii.py for a Tobii) gives where you look on the screen it is
mounted on, and on other screens mapped with --extend. A small ring shows that
point. A button set to
`left_click` clicks where you look when you let go of it: tap to click; hold it
and the pointer follows your eyes, then let go to click where it is. With no
gaze on any screen, the click lands where the pointer already is. With snap_px
set, a click goes to the middle of the small button, tab or icon nearest your
gaze (snap.py); the ring then shows that button, before you press. In help zones
(zones.py: corners and edges, where aiming is hardest) the ring shows even when
it is set to show only clicks. A button set to `zoom` opens the lupa (lupa.py):
the area around your gaze, enlarged in the middle of that screen; a click on it
lands on the real spot it shows. In lupa_zones a steady look opens it by itself;
its big X closes it. The volume keys scroll: held, on and on; twice, to the end
(volumen.py).

Only the presenter's keys act. The keyboard hook swallows the press of a
mapped key and lets its release through; Raw Input then names the device that
sent it. From the presenter, the action runs; from any other keyboard, the key
is typed back, on release instead of on press.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import tomllib
from ctypes import wintypes as w
from dataclasses import dataclass
from pathlib import Path

from . import calibrate, extend, i18n, keys, lupa, paths, rawkeys, screens, snap, taskbar, voice, volumen, win, zones
from .gaze import GazeError, GazeSource, open_source
from .i18n import tr
from .smooth import FixationFilter

user32, kernel32 = win.user32, win.kernel32
LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, w.WPARAM, w.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, w.HINSTANCE, w.DWORD]
user32.SetWindowsHookExW.restype = w.HHOOK
user32.CallNextHookEx.argtypes = [w.HHOOK, ctypes.c_int, w.WPARAM, w.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.PostThreadMessageW.argtypes = [w.DWORD, w.UINT, w.WPARAM, w.LPARAM]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short

WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
WM_TIMER, WM_QUIT = 0x0113, 0x0012
LLKHF_EXTENDED, LLKHF_INJECTED = 0x01, 0x10
MODIFIERS = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # Shift, Ctrl, Alt, Windows: Alt+Tab and friends stay the keyboard's
SHIFT, CTRL, ALT, WIN = 0x10, 0x11, 0x12, 0x5B
MODIFIER_NAMES = {"shift": SHIFT, "ctrl": CTRL, "alt": ALT, "win": WIN}
# Left and right modifier keys, as the keyboard hook names them, to the four above.
GENERIC_MODIFIER = {0x10: SHIFT, 0xA0: SHIFT, 0xA1: SHIFT, 0x11: CTRL, 0xA2: CTRL, 0xA3: CTRL,
                    0x12: ALT, 0xA4: ALT, 0xA5: ALT, 0x5B: WIN, 0x5C: WIN}
# A presenter's long press can send a combination (the Baseus home button: Alt+Tab). It sends the
# modifier and the key together; a person pressing Alt then Tab takes far longer than this.
COMBO_S = 0.04
MASK_VK = 0xE8  # unassigned key: typed under a held Alt or Windows key, so letting go of it opens no menu
ACTIONS = ("left_click", "right_click", "voice", "gaze", "ring", "windows", "scroll_up", "scroll_down", "zoom",
           "none", "pass")  # none: the presenter's key does nothing at all; pass: it stays the key it is
CLICKS = ("left_click", "right_click")
SCROLLS = ("scroll_up", "scroll_down")
RING_MODES = ("always", "click", "aiming", "off")
# Volume, mute and media keys: Windows names no device for them, so the presenter's are told
# apart by its consumer control reports (rawkeys.RawKeys.consumer_from).
CONSUMER_VKS = frozenset(range(0xAD, 0xB8))
# The presenter's USB receiver, as Raw Input names it (--learn shows it). "": every keyboard's mapped keys act.
DEFAULT_PRESENTER = ""
OFF_SCREEN_MARGIN = 0.04  # gaze this far past the tracker screen's edge still counts (0..1 units)
AIM_AFTER_S = 0.25  # a click button held this long makes the pointer follow your eyes
NO_DEVICE_S = 0.3  # Raw Input should name the device within this; if not, the key is given back
# The presenter sends a key's press and release together. A key held longer comes from a
# keyboard: it is typed at once, so holding it repeats and typing stays in order.
# (Click keys wait for their release instead: some presenters hold them to aim.)
TYPE_AFTER_S = 0.05
CONSUMER_BEFORE_S = 0.3  # a presenter volume report this long before the key still counts
CONSUMER_WAIT_S = 0.15  # no presenter report by then: the volume key is the laptop's
FLASH_S = 0.6  # with ring = "click", how long the ring shows where a click landed
MAX_SNAP_PX = 80  # snap_px past this would pull clicks onto things you did not look at
TICK_MS = 30


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", w.DWORD), ("scanCode", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


@dataclass
class Press:
    """A mapped key whose press was swallowed: we learn who sent it when it is released."""

    vk: int
    action: str
    extended: bool
    t_down: float
    released_at: float | None = None
    pointer_before: tuple[int, int] | None = None  # set once it started aiming
    typed: bool = False  # found to be a keyboard's while still down: typed then, its release passes
    acted_at: float | None = None  # a presenter volume key: when it last scrolled
    modifier: int | None = None  # a combination's modifier (ALT for Alt+Tab)
    injected: bool = False  # a volume key Windows typed itself (it names no device for them)


def load_config(path: Path) -> dict:
    cfg = tomllib.loads(path.read_text(encoding="utf-8-sig"))  # -sig: Windows editors may add a BOM
    if cfg.setdefault("language", "auto") not in i18n.CHOICES:
        raise SystemExit(tr(f"mira.toml: language = {cfg['language']!r}; usa \"auto\" (el idioma de Windows), "
                            "\"es\" o \"en\"",
                            f"mira.toml: language = {cfg['language']!r}; use \"auto\" (the language of Windows), "
                            "\"es\" or \"en\""))
    buttons, combos = {}, {}
    for key_name, action in (cfg.get("buttons") or {}).items():
        if action not in ACTIONS:
            raise SystemExit(tr(f"mira.toml: {key_name} = {action!r}; las acciones son {', '.join(ACTIONS)}",
                                f"mira.toml: {key_name} = {action!r}; actions are {', '.join(ACTIONS)}"))
        try:
            if "+" in key_name:  # "Alt+Tab": a combination a long press sends
                modifier, _, key = key_name.partition("+")
                if modifier.strip().lower() not in MODIFIER_NAMES or "+" in key:
                    names = ", ".join(n.title() for n in MODIFIER_NAMES)
                    raise SystemExit(tr(f"mira.toml: {key_name!r}; una combinación es {names}, '+' y una tecla, "
                                        "como \"Alt+Tab\"",
                                        f"mira.toml: {key_name!r}; a combination is one of {names}, '+' and a key, "
                                        "like \"Alt+Tab\""))
                combos[(MODIFIER_NAMES[modifier.strip().lower()], keys.parse(key.strip()))] = action
            else:
                buttons[keys.parse(key_name)] = action
        except ValueError as exc:  # a key name Mira does not know
            raise SystemExit(f"mira.toml: {exc}") from exc
    cfg["buttons"], cfg["combos"] = buttons, combos
    cfg.setdefault("presenter", DEFAULT_PRESENTER)
    if cfg.setdefault("ring", "always") not in RING_MODES:
        raise SystemExit(tr(f"mira.toml: ring = {cfg['ring']!r}; usa {', '.join(map(repr, RING_MODES))}",
                            f"mira.toml: ring = {cfg['ring']!r}; use {', '.join(map(repr, RING_MODES))}"))
    if cfg.setdefault("voice", "cloud") not in voice.MODELS:
        raise SystemExit(tr(f"mira.toml: voice = {cfg['voice']!r}; usa {' o '.join(map(repr, voice.MODELS))}",
                            f"mira.toml: voice = {cfg['voice']!r}; use {' or '.join(map(repr, voice.MODELS))}"))
    if not isinstance(cfg.setdefault("freefall", ""), str):
        raise SystemExit(tr(f"mira.toml: freefall = {cfg['freefall']!r}; usa la carpeta de una instalación de "
                            "Freefall, entre comillas, o \"\" (sin voz)",
                            f"mira.toml: freefall = {cfg['freefall']!r}; use the folder of a Freefall install in "
                            "quotes, or \"\" (no voice)"))
    if not isinstance(cfg.setdefault("tracker", "tobii"), str):
        raise SystemExit(tr(f"mira.toml: tracker = {cfg['tracker']!r}; usa \"tobii\", \"mouse\" o "
                            "\"paquete.modulo:Clase\"",
                            f"mira.toml: tracker = {cfg['tracker']!r}; use \"tobii\", \"mouse\" or "
                            "\"package.module:Class\""))
    snap_px = cfg.setdefault("snap_px", 0)
    if isinstance(snap_px, bool) or not isinstance(snap_px, int) or not 0 <= snap_px <= MAX_SNAP_PX:
        raise SystemExit(tr(f"mira.toml: snap_px = {snap_px!r}; usa un número entero de píxeles, de 0 (sin imán) "
                            f"a {MAX_SNAP_PX}",
                            f"mira.toml: snap_px = {snap_px!r}; use a whole number of pixels from 0 (off) "
                            f"to {MAX_SNAP_PX}"))
    wrong = zones.problem(cfg.setdefault("ring_zones", []), cfg.setdefault("ring_zone_px", zones.DEFAULT_PX))
    if wrong:
        raise SystemExit(f"mira.toml: {wrong}")
    if not isinstance(cfg.setdefault("ring_on_target", True), bool):
        raise SystemExit(tr(f"mira.toml: ring_on_target = {cfg['ring_on_target']!r}; usa true o false",
                            f"mira.toml: ring_on_target = {cfg['ring_on_target']!r}; use true or false"))
    zoom = cfg.setdefault("zoom", lupa.ZOOM)
    if isinstance(zoom, bool) or not isinstance(zoom, int) or not lupa.MIN_ZOOM <= zoom <= lupa.MAX_ZOOM:
        raise SystemExit(tr(f"mira.toml: zoom = {zoom!r}; usa un número entero de {lupa.MIN_ZOOM} a {lupa.MAX_ZOOM}",
                            f"mira.toml: zoom = {zoom!r}; use a whole number from {lupa.MIN_ZOOM} to {lupa.MAX_ZOOM}"))
    speed = cfg.setdefault("scroll_speed", volumen.SPEED_NPS)
    if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not (
            volumen.MIN_SPEED <= speed <= volumen.MAX_SPEED):
        raise SystemExit(tr(f"mira.toml: scroll_speed = {speed!r}; usa vueltas de rueda por segundo, de "
                            f"{volumen.MIN_SPEED} a {volumen.MAX_SPEED}",
                            f"mira.toml: scroll_speed = {speed!r}; use notches per second from {volumen.MIN_SPEED} "
                            f"to {volumen.MAX_SPEED}"))
    wrong = zones.problem(cfg.setdefault("lupa_zones", []), cfg.setdefault("lupa_zone_px", zones.DEFAULT_PX))
    if wrong:
        raise SystemExit(f"mira.toml: {wrong.replace('ring_zone', 'lupa_zone')}")
    dwell = cfg.setdefault("lupa_dwell_ms", round(lupa.DWELL_S * 1000))
    if isinstance(dwell, bool) or not isinstance(dwell, int) or not 300 <= dwell <= 5000:
        raise SystemExit(tr(f"mira.toml: lupa_dwell_ms = {dwell!r}; usa milisegundos, de 300 a 5000",
                            f"mira.toml: lupa_dwell_ms = {dwell!r}; use milliseconds from 300 to 5000"))
    return cfg


def _modifier_held() -> bool:
    return any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in MODIFIERS)


class ButtonLog:
    """What the presenter's buttons did, in its window and in botones.log (new at each start; see
    paths.py). Only the presenter's buttons and volume keys: never what you type on a keyboard,
    never where you look."""

    def __init__(self, path: Path | None):
        self.path = path
        if path:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("", encoding="utf-8")
            except OSError:
                self.path = None

    def write(self, line: str) -> None:
        line = f"  [{time.strftime('%H:%M:%S')}] {line}"
        print(line, flush=True)
        if self.path:
            try:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(line.strip() + "\n")
            except OSError:
                pass


class Mira:
    log = ButtonLog(None)  # writes nowhere until __init__ names botones.log
    gaze_on = True
    ring_zones: tuple[str, ...] = ()  # help zones: the ring shows there even with ring = "click"
    ring_zone_px = zones.DEFAULT_PX
    ring_on_target = True  # the ring shows over the button a click would hit, not on the gaze
    lens: lupa.Lupa | None = None  # the lupa's window, with a "zoom" button set
    view: lupa.View | None = None  # what the lupa shows while it is open
    zoom = lupa.ZOOM
    _view_until = 0.0
    dwell: lupa.Dwell | None = None  # with lupa_zones: the lupa opens by itself on a steady look there
    scroller: volumen.Scroller | None = None  # the volume keys as a wheel: made at their first press
    scroll_speed = volumen.SPEED_NPS

    def __init__(self, cfg: dict, gaze: GazeSource, screen: screens.Screen, extensions: list[extend.Extension]):
        self.gaze = gaze
        self.screen = screen
        self.extensions = extensions
        self.free = not cfg.get("trust_tobii", True)  # Tobii's own plane matches no screen: maps only
        self.filter = FixationFilter(float(cfg.get("fixation_px", 50)), float(cfg.get("settle_ms", 80)) / 1000,
                                     float(cfg.get("blink_hold_ms", 500)) / 1000)
        self.screens = ([] if self.free else [screen]) + [
            e.screen for e in extensions if self.free or e.screen.device != screen.device]
        self._seen_until = time.monotonic()  # gaze samples up to here are already in the filter
        self._last_sample = self._seen_until
        try:
            self.start = taskbar.StartButtons()
        except OSError:
            self.start = None  # the Windows key then opens Start on the main screen
        snap_px = cfg.get("snap_px", 0)
        self.snapping = snap.Snapping(snap_px) if snap_px else None  # None: clicks land on the gaze point
        self.clicks = self.snapped = self.too_slow = 0  # clicks where you looked: for the status line
        self.ring_mode = cfg.get("ring", "always")
        self._flash_at: tuple[int, int] | None = None  # ring = "click": where the last click landed
        self._flash_until = 0.0
        self.ring = win.Ring(int(cfg.get("ring_size", 36))) if self.ring_mode != "off" else None
        self.ring_zones = tuple(cfg.get("ring_zones", ()))
        self.ring_zone_px = cfg.get("ring_zone_px", zones.DEFAULT_PX)
        self.ring_on_target = cfg.get("ring_on_target", True)
        self.mapping: dict[int, str] = {vk: a for vk, a in cfg["buttons"].items() if a != "pass"}
        self.combos: dict[tuple[int, int], str] = {k: a for k, a in cfg.get("combos", {}).items() if a != "pass"}
        self.presenter: str = cfg["presenter"]
        actions = set(self.mapping.values()) | set(self.combos.values())
        # Freefall's voice: only with a "voice" button and freefall = the folder of a Freefall install.
        self.voice = voice.Voice(cfg["freefall"], cfg.get("voice") == "local") \
            if "voice" in actions and cfg.get("freefall") else None
        auto = cfg.get("lupa_zones") or ()
        self.lens = lupa.Lupa() if "zoom" in actions or auto else None
        self.zoom = cfg.get("zoom", lupa.ZOOM)
        self.dwell = lupa.Dwell(auto, cfg.get("lupa_zone_px", zones.DEFAULT_PX),
                                cfg.get("lupa_dwell_ms", 1000) / 1000) if auto else None
        self.scroll_speed = cfg.get("scroll_speed", volumen.SPEED_NPS)
        self.gaze_on = True  # the "gaze" button turns your gaze off: no ring, clicks where the pointer is
        self._modifiers_down: dict[int, float] = {}  # SHIFT/CTRL/ALT/WIN held on a keyboard: since when
        self.log = ButtonLog(paths.BUTTON_LOG)
        self.presses: dict[int, Press] = {}
        self.point: tuple[int, int] | None = None  # smoothed gaze in pixels, None when on no screen
        self.where = ""  # the screen the gaze is on
        self.given_back = 0  # keyboard keys typed back: shown in the status line
        self.tid = kernel32.GetCurrentThreadId()
        self._hook_proc = HOOKPROC(self._hook)
        self.raw = rawkeys.RawKeys(self.on_raw)

    # -- gaze -------------------------------------------------------------
    def tick(self) -> None:
        now = time.monotonic()
        self._decide_keys(now)
        self._volume_tick(now)
        if self.view and now > self._view_until:
            self._close_lupa()  # no click for a while: never mind

        if self.ring and self.voice:
            self.ring.set_listening(self.voice.on)
        if not self.gaze_on:
            self.point, self.where = None, ""
            if self.dwell:
                self.dwell.feed(now, None, None)
            flash = self._flash_at if now < self._flash_until else None
            if self.ring:
                self.ring.show_at(*flash) if flash else self.ring.hide()
            return

        for t, g in self.gaze.since(self._seen_until):
            self._seen_until = self._last_sample = t
            spot = extend.locate(g[0], g[1], self.screen, self.extensions, OFF_SCREEN_MARGIN, self.free) if g else None
            self.filter.feed(t, spot[1:] if spot else None)  # off every screen counts as lost
        if now - self._last_sample > 0.2:
            self.filter.feed(now, None)  # no samples at all: the tracker stopped
        pt = self.filter.current(now)
        flash = self._flash_at if now < self._flash_until else None
        if pt is None:
            self.point, self.where = None, ""
            if self.dwell:
                self.dwell.feed(now, None, None)
            if self.ring:
                self.ring.show_at(*flash) if flash else self.ring.hide()
            return
        self.point = (round(pt[0]), round(pt[1]))
        self.where = next((s.name for s in self.screens if s.left <= self.point[0] < s.left + s.width
                           and s.top <= self.point[1] < s.top + s.height), self.screen.name)
        if self.view:
            self.lens.hot(self.view.on_close(*self.point))  # the X lights up while you look at it
        elif self.dwell and not any(q.released_at is None and not q.typed for q in self.presses.values()):
            screen = next((s for s in self.screens if s.name == self.where), self.screen)
            if self.dwell.feed(now, self.point, screen):
                self.log.write(f"lupa: opened by itself, after {self.dwell.dwell_s:.1f} s")  # never where
                self._open_lupa()
        aim = self._aim()
        if self.snapping and not (self.view and self.view.covers(*aim)):  # under the lupa: asked once it hides
            self.snapping.look(*aim)  # search before the press, in the background: never waits

        aiming = False
        for p in self.presses.values():
            if p.released_at is None and not p.typed and p.action in CLICKS and now - p.t_down >= AIM_AFTER_S:
                if p.pointer_before is None:
                    p.pointer_before = win.pointer_pos()
                aiming = True
        if aiming:
            win.move_pointer(*self.point)
        self._show_ring(aiming, flash)

    def _show_ring(self, aiming: bool, flash: tuple[int, int] | None) -> None:
        """While aiming, on your gaze; with ring = "always" or in a help zone, over the button a click
        would hit; else, for a moment, where the last click landed."""
        if not self.ring:
            return
        if aiming:
            self.ring.show_at(*self.point, aiming=True)
        elif self.ring_mode == "always" or (not flash and self._in_help_zone()):
            self.ring.show_at(*self._ring_spot())
        elif flash:
            self.ring.show_at(*flash)
        else:
            self.ring.hide()

    def _in_help_zone(self) -> bool:
        """The gaze is in a corner or edge set in ring_zones (on the lupa: the spot it shows there):
        the ring shows there whatever ring says."""
        if not self.ring_zones:
            return False
        screen = next((s for s in self.screens if s.name == self.where), self.screen)
        return zones.inside(*self._aim(), screen, self.ring_zones, self.ring_zone_px)

    def _aim(self) -> tuple[int, int]:
        """What a click now would be for: with the lupa open and your gaze on it, the real spot it
        shows there; else where you look."""
        return (self.view.to_real(*self.point) if self.view else None) or self.point

    def _ring_spot(self) -> tuple[int, int]:
        """Over the button a click would hit, once the search before the press knows it; else the gaze.
        On the lupa, where it shows that button."""
        on_lupa = self.view.to_real(*self.point) if self.view else None
        at = on_lupa or self.point
        spot = (self.snapping.aimed_at(*at) if self.snapping and self.ring_on_target else None) or at
        return (self.view.to_lupa(*spot) or self.point) if on_lupa else spot

    def _decide_keys(self, now: float) -> None:
        """Held-back keys whose sender is known by now: act, or type them back."""
        for p in list(self.presses.values()):
            if p.typed:
                continue
            if p.vk in CONSUMER_VKS:
                if self.presenter and self.raw.consumer_from(self.presenter, p.t_down - CONSUMER_BEFORE_S):
                    if p.acted_at is None:
                        self._volume_press(p) if p.action in SCROLLS else self._act(p)
                        p.acted_at = now  # held, it keeps scrolling: _volume_tick
                    if p.released_at:
                        self.presses.pop(p.vk, None)
                elif p.acted_at is not None:
                    if p.released_at:
                        self.presses.pop(p.vk, None)
                elif now - p.t_down > CONSUMER_WAIT_S:
                    seen = ", ".join(sorted({rawkeys.short_id(d) for d in self.raw.consumer})) or "none"
                    self.log.write(f"{keys.name(p.vk)}: no volume report from the presenter, so it stays a volume "
                                   f"key (typed by Windows: {'yes' if p.injected else 'no'}; reports from: {seen})")
                    self._keyboard_key(p)
            elif p.released_at and now - p.released_at > NO_DEVICE_S:
                self.presses.pop(p.vk, None)
                self._give_back(p)  # no device named: better to type the key than to lose it
            elif p.released_at is None and p.action not in CLICKS and now - p.t_down > TYPE_AFTER_S:
                self._type_down([p])  # held: a keyboard's

    def _keyboard_key(self, p: Press) -> None:
        """A held-back key turned out to be a keyboard's: type it now (still down, or tapped)."""
        if p.released_at:
            self.presses.pop(p.vk, None)
            self._give_back(p)
        else:
            self._type_down([p])

    def _type_down(self, presses: list[Press], then: tuple[int, bool] | None = None) -> None:
        """Type the press of keys held back, in order, then optionally one more key's press.
        Their repeats and releases then pass as from any keyboard."""
        inputs = [win._key(p.vk, False, p.extended) for p in presses]
        if then:
            inputs.append(win._key(then[0], False, then[1]))
        for p in presses:
            p.typed = True
            if p.pointer_before:
                win.move_pointer(*p.pointer_before)
        win._send(*inputs)
        self.given_back += len(presses)

    # -- buttons ----------------------------------------------------------
    def _hook(self, code, wparam, lparam):
        if code == 0:
            k = KBDLLHOOKSTRUCT.from_address(lparam)
            if takes(k) and self._on_key(k.vkCode, wparam in (WM_KEYDOWN, WM_SYSKEYDOWN),
                                         bool(k.flags & LLKHF_EXTENDED), injected=bool(k.flags & LLKHF_INJECTED)):
                return 1
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _on_key(self, vk: int, down: bool, extended: bool, injected: bool = False) -> bool:
        """A key from a keyboard or the presenter; True holds it back."""
        now = time.monotonic()
        modifier = GENERIC_MODIFIER.get(vk)
        if modifier is not None:
            if down:
                self._modifiers_down.setdefault(modifier, now)
            else:
                self._modifiers_down.pop(modifier, None)
        action = self.mapping.get(vk)
        p = self.presses.get(vk)
        if down and p is None:
            waiting = [q for q in self.presses.values() if q.released_at is None and not q.typed]
            if waiting:
                # Two keys down at once: a keyboard's, never the presenter's. Type the held-back
                # ones first; an unmapped key goes after them, so the order you typed stays.
                self._type_down(waiting, None if action else (vk, extended))
                if not action:
                    return True
        combo = self._combo(vk, now) if down and p is None else None
        if combo:
            if combo[0] in (ALT, WIN):
                win._send(win._key(MASK_VK, False), win._key(MASK_VK, True))
            self.presses[vk] = Press(vk, self.combos[combo], extended, now, modifier=combo[0])
            return True  # held back until its release names the device
        if not action and p is None:
            return False  # a combination's key (F5 of Shift+F5) has no action of its own, but its press is held
        if p is None:
            if not down or _modifier_held():
                return False
            self.presses[vk] = Press(vk, action, extended, now, injected=injected)
            return True  # held back until we know who sent it
        if p.typed:
            if not down:
                self.presses.pop(vk, None)
            return False  # a keyboard key now: its repeats and release pass
        if down:
            return True  # repeats are held back too
        if p.released_at is None:
            p.released_at = time.monotonic()  # the release goes on, so Raw Input names its device
        return False

    def _combo(self, vk: int, now: float) -> tuple[int, int] | None:
        """(modifier, key) when this key came with one modifier pressed just before it: a presenter's
        long press. A modifier you hold on purpose went down long before."""
        if len(self._modifiers_down) != 1:
            return None
        (modifier, since), = self._modifiers_down.items()
        if (modifier, vk) in self.combos and now - since <= COMBO_S:
            return modifier, vk
        return None

    def on_raw(self, vk: int, up: bool, device: str) -> None:
        if not up or (vk in CONSUMER_VKS and not device):
            return  # volume keys name no device: _decide_keys looks at the consumer reports
        p = self.presses.get(vk)
        if p is None or p.released_at is None:
            return
        self.presses.pop(vk)
        from_presenter = rawkeys.is_device(device, self.presenter) if self.presenter else bool(device)
        if from_presenter:
            self._act(p)
        else:
            self._give_back(p)

    def _act(self, p: Press, quiet: bool = False) -> None:
        if not quiet:
            button = keys.name(p.vk) if p.modifier is None else f"{keys.name(p.modifier)}+{keys.name(p.vk)}"
            self.log.write(f"presenter {button} -> {p.action}")
        if self.dwell:
            self.dwell.pause(self.point)
        if self.view and p.action in CLICKS and self.point and self.view.on_close(*self.point):
            self._close_lupa()  # its X: closed, and no click anywhere
            self.log.write("lupa: closed with its X")
            return
        if self.view and p.action not in CLICKS:
            self._close_lupa()  # the button that opened it, or any other: closed with no click
            if p.action == "zoom":
                return
        if p.action in CLICKS:
            at = self._click_point()
            if at:
                win.move_pointer(*at)
            self._flash(at or win.pointer_pos())  # with ring = "click", the ring shows where it landed
            which = "left" if p.action == "left_click" else "right"
            win.button(which, True)
            win.button(which, False)
        elif p.action == "voice":
            if self.voice:
                self.voice.toggle()
            else:
                self.log.write("voice: off; set freefall in mira.toml to the folder of a Freefall install")
        elif p.action == "ring":
            self.toggle_ring()
        elif p.action == "gaze":
            self.toggle_gaze()
        elif p.action == "windows":
            # Start opens on the screen you look at: click that taskbar's Start button.
            spot = self.start.start_button_at(*(self.point or win.pointer_pos())) if self.start else None
            if spot:
                back = win.pointer_pos()
                win.move_pointer(*spot)
                win.button("left", True)
                win.button("left", False)
                win.move_pointer(*back)
            else:
                win.tap_key(keys.VK["LWin"], extended=True)
        elif p.action in ("scroll_up", "scroll_down"):
            if self.point:
                win.move_pointer(*self.point)  # scroll what you look at
            win.scroll(3 if p.action == "scroll_up" else -3)
        elif p.action == "zoom":
            self._open_lupa()

    def _click_point(self) -> tuple[int, int] | None:
        """Where a click lands: the gaze point or, with snapping, the middle of the small button,
        tab or icon nearest it. On the lupa, the real spot it shows there. None with no gaze: the
        click lands where the pointer already is."""
        at = self._aim() if self.point else None
        if self.view:
            self._close_lupa()  # gone before UI Automation is asked and the click lands: it would be in the way
        if not at:
            return None
        self.clicks += 1
        if not self.snapping:
            return at
        s = self.snapping.snap(*at)  # at most snap.BUDGET_S
        self.snapped += s.at is not None
        self.too_slow += s.why == snap.TOO_SLOW
        return s.at or at

    def _flash(self, at: tuple[int, int]) -> None:
        self._flash_at, self._flash_until = at, time.monotonic() + FLASH_S

    def _open_lupa(self) -> None:
        """The area around your gaze, enlarged in the middle of that screen (lupa.py)."""
        if not self.lens or not self.point:
            return
        screen = next((s for s in self.screens if s.name == self.where), self.screen)
        view = lupa.plan(*self.point, screen, self.zoom)
        if self.ring:
            self.ring.hide()  # not in the copy
        if self.lens.open(view):
            self.view, self._view_until = view, time.monotonic() + lupa.OPEN_S

    def _close_lupa(self) -> None:
        if self.lens:
            self.lens.hide()
        self.view = None

    def _volume_press(self, p: Press) -> None:
        """A presenter volume key set to scroll: a tap scrolls what you look at, a double tap goes
        to the top or the bottom, and held it keeps scrolling (volumen.py)."""
        if self.view:
            self._close_lupa()
        if self.dwell:
            self.dwell.pause(self.point)
        if self.scroller is None:
            self.scroller = volumen.Scroller(self.scroll_speed)
        holding = self.scroller.holding
        moves = self.scroller.press(time.monotonic(), p.action == "scroll_up")
        if moves or not holding:
            self.log.write(f"presenter {keys.name(p.vk)} -> {p.action}")
        self._wheel(moves, keys.name(p.vk))

    def _volume_tick(self, now: float) -> None:
        if self.scroller is None:
            return
        held = bool(self.presenter) and self.raw.consumer_held(self.presenter)
        holding = self.scroller.holding
        moves = self.scroller.tick(now, held)
        if self.scroller.holding and not holding:
            self.log.write(f"presenter volume held -> keeps scrolling {'up' if self.scroller.up else 'down'}")
        self._wheel(moves, "volume")

    def _wheel(self, moves: list, button: str) -> None:
        for m in moves:
            if isinstance(m, volumen.Jump):
                self._page_end(m.up, button)
            else:
                if m.tap and self.point:
                    win.move_pointer(*self.point)  # scroll what you look at; held, it stays on it
                win.wheel(m.delta)

    def _page_end(self, up: bool, button: str) -> None:
        """A double tap: what scrolls where the taps went (the page, a panel) goes to its top or bottom,
        asked through UI Automation on a thread of its own; if nothing there answers, many wheel turns."""
        where = "top" if up else "bottom"
        x, y = win.pointer_pos()

        def done(found, why):
            if found:
                self.log.write(f"presenter {button} twice -> {found[0]} to the {where} (was at {found[1]:.0f} %)")
                return
            self.log.write(f"presenter {button} twice -> to the {where} with the wheel "
                           f"({why or 'nothing scrolls there'})")
            for i in range(volumen.BURST_TURNS):
                if i:
                    time.sleep(volumen.BURST_GAP_S)
                win.wheel(volumen.BURST_NOTCHES * volumen.NOTCH * (1 if up else -1))

        snap.page_end(x, y, up, done)

    def toggle_ring(self) -> None:
        """Ring always on <-> only where a click lands. Going hidden, it shows once more where you look."""
        if not self.ring:
            return
        self.ring_mode = "click" if self.ring_mode == "always" else "always"
        if self.ring_mode == "click" and self.point:
            self._flash(self.point)

    def toggle_gaze(self) -> None:
        """Your gaze off (the tracker stops sending it) or on again, with two tones that fall or rise."""
        self.gaze_on = not self.gaze_on
        self.gaze.pause(not self.gaze_on)
        self.filter.feed(time.monotonic(), None)
        voice._tones((440, 120), (660, 160)) if self.gaze_on else voice._tones((660, 120), (440, 160))
        self.log.write("gaze on" if self.gaze_on else "gaze off: clicks land where the pointer is")

    def _give_back(self, p: Press) -> None:
        if p.pointer_before:
            win.move_pointer(*p.pointer_before)
        win.tap_key(p.vk, extended=p.extended)
        self.given_back += 1

    # -- loop -------------------------------------------------------------
    def run(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc, hinst, 0)
        if not hook:
            error = ctypes.get_last_error()
            raise SystemExit(tr(f"Mira no puede escuchar el teclado (error {error})",
                                f"Mira cannot listen to the keyboard (error {error})"))
        timer = user32.SetTimer(None, 0, TICK_MS, None)
        msg = w.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_TIMER and not msg.hWnd:
                    self.tick()
                else:
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            user32.KillTimer(None, timer)
            user32.UnhookWindowsHookEx(hook)
            for p in list(self.presses.values()):  # a key still held back goes to the app it was meant for
                self.presses.pop(p.vk, None)
                if p.released_at:
                    self._give_back(p)
            if self.voice:
                self.voice.stop()  # nothing keeps listening once Mira is gone
            if self.snapping:
                self.snapping.close()
            if self.ring:
                self.ring.close()
            if self.lens:
                self.lens.close()  # and the copy of the screen it held, if open
            self.raw.close()


def takes(k: KBDLLHOOKSTRUCT) -> bool:
    """Whether the hook looks at this key. What programs type (and what Mira types back) passes,
    except volume and media keys: Windows types those itself for the presenter, naming no device."""
    if not k.flags & LLKHF_INJECTED:
        return True
    return k.vkCode in CONSUMER_VKS and k.dwExtraInfo != win.MIRA_TAG


# How Mira is started: python -m mira, mira.cmd, the mira command pip makes, or mira/app.py itself.
MIRA_RUN = re.compile(r"(?:-m\s+mira(?=\s|$)|\bmira\.(?:cmd|exe)\b|\bmira[\\/]app\.py\b)", re.IGNORECASE)


def older_miras(processes: list[tuple[int, int, str]], me: int) -> list[int]:
    """Of (pid, parent pid, command line), the Miras to close: every one but this one and the
    windows that started it. Only the top of each one's tree: closing it closes the rest."""
    parent = {pid: ppid for pid, ppid, _ in processes}
    mine, pid = set(), me
    while pid and pid not in mine:
        mine.add(pid)
        pid = parent.get(pid, 0)
    found = {pid for pid, _, cmd in processes
             if MIRA_RUN.search(cmd or "") and not re.search(r"--(learn|extend|init)", cmd or "") and pid not in mine}
    return sorted(pid for pid in found if parent.get(pid) not in found)


def close_older_miras() -> list[int]:
    """Close the Miras already running, windows and all: an older one keeps its ring and its
    keyboard hook, and would keep taking the presenter's buttons."""
    script = ("Get-CimInstance Win32_Process -Filter \"Name='python.exe' or Name='cmd.exe'\" | "
              "ForEach-Object { '{0} {1} {2}' -f $_.ProcessId, $_.ParentProcessId, $_.CommandLine }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, timeout=30,
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows = []
    for line in out.splitlines():
        parts = line.split(" ", 2)
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            rows.append((int(parts[0]), int(parts[1]), parts[2] if len(parts) > 2 else ""))
    closed = []
    for pid in older_miras(rows, os.getpid()):
        r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        if r.returncode == 0:
            closed.append(pid)
    return closed


def only_one(name: str = "Local\\mira") -> object | None:
    """A named mutex: None when another Mira already holds it (two would both draw a ring,
    and the newest alone would get the presenter's keys)."""
    kernel32.CreateMutexW.restype = w.HANDLE
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle or ctypes.get_last_error() in (183, 5):  # already exists; or held by Mira as administrator
        if handle:
            kernel32.CloseHandle(handle)
        return None
    return handle


def quit_on_ctrl_c(tid: int) -> object:
    handler_type = ctypes.WINFUNCTYPE(w.BOOL, w.DWORD)

    def handler(_event):
        user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
        return True

    h = handler_type(handler)
    kernel32.SetConsoleCtrlHandler(h, True)
    return h  # keep a reference


def learn(seconds: float, presenter: str) -> None:
    """Print each key (not letters or digits) and the device that sent it, so you can fill [buttons]
    and presenter in mira.toml."""
    print(tr(f"Presiona cada botón del presentador ({seconds:.0f} s). Las letras y los números de los teclados "
             "no se muestran.",
             f"Press each presenter button ({seconds:.0f} s). Letters and digits from keyboards are not shown."))
    if not presenter:
        print(tr("presenter todavía no está puesto: la columna del dispositivo dice quién mandó cada tecla. Pon el\n"
                 "VID_xxxx&PID_xxxx de tu presentador en mira.toml (presenter = \"...\"); así también se ven sus "
                 "letras.",
                 "presenter is not set yet: the device column shows each key's sender; put your presenter's\n"
                 "VID_xxxx&PID_xxxx in mira.toml (presenter = \"...\"), then letters it sends are shown too."))
    down_at: dict[int, float] = {}

    def on_key(vk: int, up: bool, device: str) -> None:
        from_presenter = rawkeys.is_device(device, presenter)
        if (vk == 0x20 or 0x30 <= vk <= 0x5A) and not from_presenter:
            return  # your typing stays private; the presenter's letters are shown
        who = tr("presentador", "presenter") if from_presenter else (
            tr("teclado", "keyboard") if device else tr("sin dispositivo", "no device named"))
        sender = f"  [{_vid_pid(device)}]" if device else ""
        if not up and vk not in down_at:
            down_at[vk] = time.monotonic()
            print(f"  {keys.name(vk):<14} {tr('presiona', 'down')}  {who}{sender}", flush=True)
        elif up:
            held = time.monotonic() - down_at.pop(vk, time.monotonic())
            how_long = tr(f"(presionada {held:.1f} s)", f"(held {held:.1f} s)")
            print(f"  {keys.name(vk):<14} {tr('suelta  ', 'up  ')}  {who}  {how_long}{sender}", flush=True)

    raw = rawkeys.RawKeys(on_key)
    keep = quit_on_ctrl_c(kernel32.GetCurrentThreadId())
    timer = user32.SetTimer(None, 0, int(seconds * 1000), None)
    msg = w.MSG()
    try:
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_TIMER and not msg.hWnd:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    finally:
        user32.KillTimer(None, timer)
        raw.close()
    del keep


def _vid_pid(device: str) -> str:
    """Just the vendor and product of a device path ("VID_1EA7&PID_1066"): what presenter = needs.
    The rest of the path (a serial-like instance id) stays off the screen."""
    m = re.search(r"VID_[0-9A-F]{4}&PID_[0-9A-F]{4}", device, re.IGNORECASE)
    return m.group(0).upper() if m else rawkeys.short_id(device).split("&MI_")[0]


def calibrate_screen(gaze: GazeSource,
 tracker: screens.Screen, target: screens.Screen, free: bool = False) -> int:
    """--extend: correct the tracker's own screen, or map another one; save what is worth keeping.

    free: Tobii Experience is not set up for where the Tobii sits, so every screen gets a full map."""
    if target is tracker and not free:
        fix = calibrate.correct_tracker_screen(gaze, tracker)
        if fix:
            extend.save(fix)
            print(tr(f"Corrección guardada en {extend.STORE}; Mira la usa desde su próximo arranque.",
                     f"Correction saved to {extend.STORE}; Mira uses it from its next start."))
        elif extend.forget(tracker.device, place=extend.placement(tracker)):
            print(tr("Se quitó la corrección anterior de esta pantalla.",
                     "The earlier correction of this screen was removed."))
        return 0
    ext = calibrate.map_screen(gaze, tracker, target, free=free)
    if ext:
        extend.save(ext)
        print(tr(f"Mapa guardado en {extend.STORE}; Mira lo usa desde su próximo arranque.",
                 f"Saved to {extend.STORE}; Mira uses it from its next start."))
    return 0 if ext else 1


def tracker_screen(cfg: dict, all_screens: list[screens.Screen], gaze: GazeSource) -> tuple[screens.Screen, str]:
    """The screen the eye tracker sits on. With trust_tobii = false it must be named: Tobii Experience
    is set up for another place, so its display area says nothing about where the Tobii is."""
    wanted = str(cfg.get("screen", "auto"))
    if not cfg.get("trust_tobii", True) and wanted.lower() == "auto":
        raise ValueError(tr('con trust_tobii = false, di en qué pantalla está el Tobii: screen = "DISPLAY3"',
                            'with trust_tobii = false, name the screen the Tobii sits on: screen = "DISPLAY3"'))
    if wanted.lower() == "auto" and gaze.mounted_on():
        wanted = gaze.mounted_on()  # the source knows (the mouse source: the screen it follows)
    return screens.pick_tracker_screen(all_screens, wanted, gaze.display_area_mm())


def _find_screen(all_screens: list[screens.Screen], name: str) -> screens.Screen:
    for s in all_screens:
        if s.name.lower() == name.lower():
            return s
    names = ", ".join(s.name for s in all_screens)
    raise SystemExit(tr(f"no hay una pantalla llamada {name}; pantallas: {names}",
                        f"no screen named {name}; screens: {names}"))


def init_config(source: Path | None) -> int:
    """--init: copy Mira's default settings (or the file named) to ~/.config/mira/mira.toml, to edit there.
    The defaults come with their comments in the language in use (mira.toml or mira.en.toml)."""
    if paths.USER_CONFIG.is_file():
        print(tr(f"{paths.USER_CONFIG} ya existe: edítalo ahí (no se copió nada)",
                 f"{paths.USER_CONFIG} already exists: edit it there (nothing was copied)"))
        return 1
    src = source or paths.default_config(i18n.current())
    load_config(src)  # a file with a mistake is not copied
    paths.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, paths.USER_CONFIG)
    print(tr(f"Copié {src} a {paths.USER_CONFIG}. Edítalo ahí; Mira lo lee la próxima vez que arranque.",
             f"Copied {src} to {paths.USER_CONFIG}. Edit it there; Mira reads it at its next start."))
    return 0


def main() -> int:
    i18n.use(i18n.language_of(paths.config_named(sys.argv[1:])))  # --help and --init speak your language
    ap = argparse.ArgumentParser(prog="mira", description=tr(
        "Mira y haz clic: la mirada de un rastreador + los botones de un presentador",
        "Look and click: gaze from an eye tracker + presenter buttons"))
    ap.add_argument("--config", type=Path, default=None,
                    help=tr(f"archivo de ajustes (si no: {paths.USER_CONFIG} si existe, si no los de fábrica de Mira)",
                            f"settings file (default: {paths.USER_CONFIG} if it exists, else Mira's defaults)"))
    ap.add_argument("--dll", type=Path, default=None,
                    help=tr("el tobii_stream_engine.dll de Tobii, si no está donde lo pone Tobii",
                            "Tobii's tobii_stream_engine.dll, if not where Tobii puts it"))
    ap.add_argument("--learn", action="store_true",
                    help=tr("muestra qué manda cada tecla y desde qué dispositivo, y sale",
                            "show what each key sends and from which device, then exit"))
    ap.add_argument("--seconds", type=float, default=60.0,
                    help=tr("cuánto tiempo escucha --learn", "how long --learn listens"))
    ap.add_argument("--extend", metavar=tr("PANTALLA", "SCREEN"),
                    help=tr("mapea otra pantalla (por ejemplo DISPLAY3) mirando unos puntos; con la pantalla del "
                            "rastreador, mide su precisión",
                            "map another screen (e.g. DISPLAY3) by looking at targets; with the tracker's own "
                            "screen, measure its accuracy instead"))
    ap.add_argument("--init", nargs="?", const="", metavar=tr("ARCHIVO", "FILE"),
                    help=tr(f"copia los ajustes de fábrica (o ARCHIVO, por ejemplo examples/...toml) a "
                            f"{paths.USER_CONFIG}",
                            f"copy the default settings (or FILE, e.g. examples/...toml) to {paths.USER_CONFIG}"))
    args = ap.parse_args()

    if args.init is not None:
        return init_config(Path(args.init) if args.init else None)
    screens.make_dpi_aware()
    config_path = args.config or paths.config_file()
    cfg = load_config(config_path)
    i18n.use(cfg["language"])
    if args.dll:
        cfg["tobii_dll"] = str(args.dll)
    if args.learn:
        learn(args.seconds, cfg["presenter"])
        return 0

    try:
        gaze = open_source(cfg)
    except GazeError as exc:
        print(tr(f"rastreador: {exc}", f"tracker: {exc}"))
        return 2
    try:
        try:
            gaze.start()
        except GazeError as exc:
            print(tr(f"rastreador: {exc}", f"tracker: {exc}"))
            return 2
        all_screens = screens.list_screens()
        try:
            screen, why = tracker_screen(cfg, all_screens, gaze)
        except ValueError as exc:
            print(tr(f"pantalla: {exc}", f"screen: {exc}"))
            return 2
        free = not cfg.get("trust_tobii", True)

        if args.extend:
            return calibrate_screen(gaze, screen, _find_screen(all_screens, args.extend), free)

        extensions, notes = extend.load(all_screens, place=extend.placement(screen, free))
        size = f"{screen.width}x{screen.height}"
        print(f"mira: {gaze.name}")
        print(tr(f"ajustes: {config_path}", f"settings: {config_path}"))
        print(tr(f"pantalla: {why} ({size} en {screen.left},{screen.top})",
                 f"screen: {why} ({size} at {screen.left},{screen.top})"))
        if free:
            print(tr("  modo libre: Tobii Experience no está configurado para este lugar; sólo los mapas de Mira "
                     "ubican tu mirada",
                     "  free: Tobii Experience is not set up for this place; only Mira's maps place your gaze"))
            if not extensions:
                print(tr("  todavía no hay mapas para este lugar: corre python -m mira.probar --pantallas",
                         "  no maps yet for this place: run python -m mira.probar --screens"))
        for e in extensions:
            if free:
                what = tr("con mapa", "mapped")
            elif e.screen.device == screen.device:
                what = tr("corregida", "corrected")
            else:
                what = tr("también", "also")
            print(tr(f"  {what} {e.screen.name}: calibrada el {e.fitted}, error típico {e.error_px:.0f} px",
                     f"  {what} {e.screen.name}: calibrated {e.fitted}, typical error {e.error_px:.0f} px"))
        for n in notes:
            print(f"  {n}")
        if cfg["buttons"]:
            who = cfg["presenter"] or tr("cualquier teclado (pon presenter en mira.toml: python -m mira --learn)",
                                         "any keyboard (set presenter in mira.toml: python -m mira --learn)")
            print(tr(f"presentador: {who}", f"presenter: {who}"))
            for vk, action in cfg["buttons"].items():
                print(f"  {keys.name(vk):<14} -> {action}")
            for (modifier, vk), action in cfg["combos"].items():
                print(f"  {keys.name(modifier) + '+' + keys.name(vk):<14} -> {action}")
        else:
            print(tr("  sin botones: el anillo muestra tu mirada; llena [buttons] en mira.toml para hacer clic",
                     "  no buttons set: the ring shows your gaze; fill [buttons] in mira.toml to click"))
        print(tr("Ctrl+C aquí cierra Mira.", "Ctrl+C here quits."))

        if "voice" in set(cfg["buttons"].values()) | set(cfg["combos"].values()):
            if not cfg["freefall"]:
                print(tr("voz: apagada (pon en freefall, en mira.toml, la carpeta de una instalación de Freefall)",
                         "voice: off (set freefall in mira.toml to the folder of a Freefall install)"))
            else:
                problem = voice.problem(cfg["freefall"])
                local = cfg["voice"] == "local"
                if problem:
                    print(tr(f"voz: {problem}", f"voice: {problem}"))
                else:
                    model = voice.LOCAL_MODEL + " (local)" if local else tr("el de su config.toml",
                                                                             "from its config.toml")
                    print(tr(f"voz: Freefall de {cfg['freefall']}, sin ventana, modelo {model}",
                             f"voice: Freefall from {cfg['freefall']}, with no window, model {model}"))
        print(tr("como administrador: sí", "as administrator: yes") if ctypes.windll.shell32.IsUserAnAdmin() else
              tr("como administrador: no (mira.cmd la abre como administrador)",
                 "as administrator: no (mira.cmd starts it as administrator)"))
        closed = close_older_miras()
        if closed:
            n, s = len(closed), "s" * (len(closed) > 1)
            print(tr(f"se cerró la Mira que ya estaba abierta ({n} ventana{s})",
                     f"closed the Mira that was already running ({n} window{s})"))
            time.sleep(0.5)  # its hook, ring and lock go with it
        lock = only_one()
        if lock is None:
            print(tr("Mira ya está abierta (busca su ventana, quizá como administrador); ciérrala primero",
                     "Mira is already running (look for its window, maybe as administrator); close it first"))
            return 2
        app = Mira(cfg, gaze, screen, extensions)
        if app.snapping and app.snapping.error:
            print(tr(f"imán: apagado, UI Automation no arrancó ({app.snapping.error}); el clic cae donde miras",
                     f"snap: off, UI Automation did not start ({app.snapping.error}); clicks land where you look"))
        elif app.snapping:
            print(tr(f"imán: el clic va al botón, pestaña o ícono chico más cercano, hasta a {cfg['snap_px']} px "
                     f"de tu mirada",
                     f"snap: a click goes to the nearest small button, tab or icon up to {cfg['snap_px']} px "
                     f"from your gaze"))
        if app.ring and app.ring_zones:
            where = f"{', '.join(app.ring_zones)} ({app.ring_zone_px} px)"
            if app.snapping and app.ring_on_target:
                where += tr(", sobre el botón que recibiría el clic", ", over the button a click would hit")
            print(tr(f"anillo: también se ve en {where}", f"ring: also shows in {where}"))
        if app.lens:
            print(tr(f"lupa: {app.zoom}x, al centro de la pantalla que miras; el clic cae en el punto de verdad; "
                     f"la cierran su X, su botón otra vez, cualquier otro o {lupa.OPEN_S:.0f} s",
                     f"lupa: {app.zoom}x, in the middle of the screen you look at; the click lands on the real spot; "
                     f"its X, its button again, any other, or {lupa.OPEN_S:.0f} s closes it"))
        if app.dwell:
            where = f"{', '.join(app.dwell.names)} ({app.dwell.px} px)"
            print(tr(f"lupa: se abre sola tras {app.dwell.dwell_s:.1f} s de mirar quieto {where}",
                     f"lupa: opens by itself after {app.dwell.dwell_s:.1f} s looking steadily at {where}"))
        keep = quit_on_ctrl_c(app.tid)
        threading.Thread(target=_report, args=(app,), daemon=True).start()
        app.run()
        del keep
        print(tr("Mira se detuvo", "Mira stopped"))
        return 0
    finally:
        gaze.stop()


# What the tracker says when it is not "ok" (gaze.GazeSource.status), in Spanish.
STATUS_ES = {"starting": "arrancando", "paused": "en pausa", "reconnecting": "reconectando"}


def status_line(app: Mira) -> str:
    """Which screen the gaze is on, keys typed back, clicks snapped: the line _report prints."""
    if not app.gaze_on:
        now = tr("mirada apagada (su botón la enciende otra vez)", "gaze off (its button turns it on again)")
    elif app.gaze.status != "ok":
        now = tr(f"rastreador {STATUS_ES.get(app.gaze.status, app.gaze.status)}", f"tracker {app.gaze.status}")
    elif app.point:
        now = tr(f"mirada en {app.where}", f"gaze on {app.where}")
    else:
        now = tr("sin mirada en ninguna pantalla", "no gaze on any screen")
    if app.given_back:
        now += tr(f"; {app.given_back} teclas del teclado pasaron", f"; {app.given_back} keyboard keys passed through")
    if app.snapping and app.clicks:
        now += tr(f"; imán en {app.snapped} de {app.clicks} clics", f"; snapped {app.snapped} of {app.clicks} clicks")
        if app.too_slow:
            now += tr(f" ({app.too_slow} sin tiempo para buscar)", f" ({app.too_slow} too slow to look)")
    return now


def _report(app: Mira) -> None:
    """One status line when something changes: which screen the gaze is on, keys typed back."""
    last = None
    while True:
        time.sleep(2)
        now = status_line(app)
        if now != last:
            print(f"  [{time.strftime('%H:%M:%S')}] {now}", flush=True)
            last = now


if __name__ == "__main__":
    sys.exit(main())
