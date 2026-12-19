"""Click snapping: a click lands on the middle of the small button, tab or icon nearest your gaze.

Tobii's own error is about 16 px (4 mm) on its screen: enough to miss a browser tab or a toolbar
icon by a couple of millimetres. Before each click, Mira asks Windows UI Automation what is under
the gaze point and under a ring of points around it, up to snap_px away. Of what it finds it keeps
the clickable controls (buttons, tabs, menu items, links, list items...) that are enabled and
small. The one under the gaze wins; otherwise the one nearest the gaze. Nothing clickable near, a
text field under the gaze, or UI Automation slow or failing: the click lands on the gaze point, as
with snapping off.

A short side of the element is centred; along a longer side (a list row, a link) the click keeps
the gaze's position, a little inside. A tab is clicked in its middle, away from its close button: a
small button inside a tab (its X, its mute icon) gets the click only if the gaze is well inside it,
so a look that lands on the X's edge selects the tab instead of closing it. Before aiming at a
spot, Mira checks that the element is what a click there would hit (no window over it, not
scrolled out of sight); if not, it clicks where it saw the element.

UI Automation runs on threads of its own, asking about the points of a round at once, and a click
waits for it at most BUDGET_S: an app that does not answer can hold those threads, never Mira's
message loop (which also serves the keyboard hook). Nothing is stored or printed but control types
and sizes: no gaze, no names, no text.

The search starts before the press: as soon as the gaze settles somewhere (look), and again every
REFRESH_S while it stays. An app that has been idle answers its first question slowly, so at the
press the answer is usually there already; the click then only checks, with one question, that the
element is still at that spot (a page may have scrolled), and searches again if it is not. The
same answer lets the ring show, before the press, where the click would land (aimed_at).

COM is called through ctypes by vtable index, as in taskbar.py; indices are from
UIAutomationClient.h, checked on the real desktop (cached values equal current ones, timeouts read
back as their documented defaults).

Run alone, it shows once a second what a click at the mouse pointer would snap to, clicking nothing:
    python -m mira.snap [seconds] [snap_px]
"""

from __future__ import annotations

import math
import os
import sys
import threading
import time
from concurrent.futures import Executor, Future, ThreadPoolExecutor, wait
import ctypes
from ctypes import POINTER, byref, c_double, c_int, c_void_p
from ctypes import wintypes as w
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Iterator

from .taskbar import _call, _guid, _release, ole32

# What a click is meant for (UIA control type ids).
CLICKABLE = {50000: "Button", 50002: "CheckBox", 50003: "ComboBox", 50005: "Hyperlink", 50007: "ListItem",
             50011: "MenuItem", 50013: "RadioButton", 50019: "TabItem", 50024: "TreeItem", 50029: "DataItem",
             50031: "SplitButton"}
# Under the gaze, these keep the click right there: you look at a text field to type in it, not
# at the button beside it.
STAY = {50004: "Edit", 50014: "ScrollBar", 50015: "Slider", 50027: "Thumb"}
# Holders of clickable things, never inside one: looking further up from them finds nothing.
CONTAINERS = frozenset((50008, 50009, 50010, 50017, 50018, 50021, 50023, 50028, 50030, 50032, 50033, 50036,
                        50037, 50040))  # List, Menu, MenuBar, StatusBar, Tab, ToolBar, Tree, DataGrid,
#                                         Document, Window, Pane, Table, TitleBar, AppBar
LARGE_PX = 100  # an element longer than this on both sides needs no snapping
CENTRE_PX = 48  # a side this short is centred; along a longer one the click stays where you look...
INSET_PX = 12  # ...at least this far inside the element
ANCESTORS = 2  # from the deepest element at a point (a link's text, a button's icon), parents to look at
BUTTON, TAB_ITEM = 50000, 50019
IN_TAB_PX = 32  # a button no longer than this may sit inside a tab (its X, its mute icon)...
WELL_INSIDE = 0.25  # ...and gets the click only if the gaze is this far inside it (a share of each side)
BUDGET_S = 0.13  # a click waits this long at most, then lands on the gaze point (real searches: 10-150 ms)
TOO_SLOW = "too slow"  # the why of a click that did not wait for UI Automation
TIMEOUT_MS = 1000  # an app that does not answer UI Automation lets go of a snapping thread after this
LOOK_S = 0.5  # a search started while you look may take this long (no click waits on it longer than BUDGET_S)
NEAR_PX = 8  # the gaze moved less than this: still the same spot, the answer found for it holds
REFRESH_S = 1.0  # still looking at the same spot: search again this often (the screen may change)
STALE_S = 1.5  # an answer older than this is not used for a click


@dataclass(frozen=True)
class Element:
    kind: int  # UIA control type id
    rect: tuple[int, int, int, int]  # left, top, right, bottom; right and bottom are just outside
    enabled: bool = True
    ours: bool = False  # in Mira's own process (its ring)

    @property
    def name(self) -> str:
        return CLICKABLE.get(self.kind) or STAY.get(self.kind) or f"type {self.kind}"

    @property
    def size(self) -> tuple[int, int]:
        left, top, right, bottom = self.rect
        return right - left, bottom - top

    def contains(self, x: int, y: int) -> bool:
        left, top, right, bottom = self.rect
        return left <= x < right and top <= y < bottom

    def distance(self, x: int, y: int) -> float:
        """From (x, y) to the nearest pixel of the element; 0 inside it."""
        left, top, right, bottom = self.rect
        return math.hypot(max(left - x, 0, x - (right - 1)), max(top - y, 0, y - (bottom - 1)))


@dataclass
class Snap:
    at: tuple[int, int] | None  # where to click; None: on the gaze point itself
    why: str  # what was found, or why not: control types and sizes only
    ms: float = 0.0
    on: Element | None = None  # the element the click is aimed at


def rings_around(x: int, y: int, snap_px: int) -> list[list[tuple[int, int]]]:
    """Points to look at around the gaze: four at half snap_px (up, down, left, right: a short tab
    is missed up or down), then eight at snap_px, between them."""
    out: list[list[tuple[int, int]]] = []
    taken = {(x, y)}
    for radius, count, turn in ((snap_px / 2, 4, 0.0), (snap_px, 8, 0.5)):
        ring = []
        for i in range(count):
            a = 2 * math.pi * (i + turn) / count
            p = (round(x + radius * math.cos(a)), round(y + radius * math.sin(a)))
            if p not in taken:
                taken.add(p)
                ring.append(p)
        out.append(ring)
    return out


def target(chain: Iterable[Element], small_only: bool = False,
           at: tuple[int, int] | None = None) -> Element | None:
    """What a click at a point is for, from the deepest element there and its first parents: the
    first clickable one or text field. None when there is neither. A small button inside a tab
    (its X) stands for its tab unless `at`, the point asked about, is well inside it.

    small_only: stop at the first large element, whose parents can only be larger (around the
    gaze only small things count, and each step up is one more question to the app)."""
    it = iter(chain)
    try:
        for depth, e in enumerate(it):
            if e.kind in CLICKABLE or e.kind in STAY:
                if e.kind == BUTTON and max(e.size) <= IN_TAB_PX and not (at and well_inside(e, *at)):
                    return _tab_holding(it) or e  # one more question, only for a small button
                return e
            if depth >= ANCESTORS or e.kind in CONTAINERS or (small_only and min(e.size) > LARGE_PX):
                return None
        return None
    finally:
        close = getattr(it, "close", None)
        if close:
            close()  # a lookup still walking up lets go of what it holds now


def _tab_holding(parents: Iterator[Element]) -> Element | None:
    """The tab a small button sits in, from its next parents; None when it is in no tab."""
    for _, e in zip(range(ANCESTORS), parents):
        if e.kind == TAB_ITEM:
            return e
        if e.kind in CONTAINERS or e.kind in CLICKABLE:
            return None
    return None


def well_inside(e: Element, x: int, y: int) -> bool:
    left, top, right, bottom = e.rect
    dx, dy = (right - left) * WELL_INSIDE, (bottom - top) * WELL_INSIDE
    return left + dx <= x < right - dx and top + dy <= y < bottom - dy


def usable(e: Element) -> bool:
    width, height = e.size
    return (e.kind in CLICKABLE and e.enabled and not e.ours and width > 0 and height > 0
            and min(width, height) <= LARGE_PX)


def _along(lo: int, hi: int, at: int) -> int:
    if hi - lo <= CENTRE_PX:
        return (lo + hi - 1) // 2
    return min(max(at, lo + INSET_PX), hi - 1 - INSET_PX)


def aim(e: Element, x: int, y: int) -> tuple[int, int]:
    """Where to click e: the middle of a short side, the gaze's place (a little inside) along a long
    one. A tab, anywhere picked alike: its middle, away from its X."""
    left, top, right, bottom = e.rect
    if e.kind == TAB_ITEM:
        return (left + right - 1) // 2, (top + bottom - 1) // 2
    return _along(left, right, x), _along(top, bottom, y)


class Snapper:
    """Decides where a click lands, from what a lookup says is at a few points.

    chain_at(x, y) gives the deepest element at a point, then its parents, as far as asked. With a
    pool (a concurrent.futures executor), the points of one round are asked about at once: an app
    answers each question in 1 to 100 ms, and one at a time a ring of them would not fit the budget."""

    def __init__(self, chain_at: Callable[[int, int], Iterable[Element]], snap_px: int,
                 clock: Callable[[], float] = time.perf_counter, pool: Executor | None = None):
        self.chain_at, self.snap_px, self.clock, self.pool = chain_at, snap_px, clock, pool

    def find(self, x: int, y: int, deadline: float) -> Snap:
        if self.snap_px <= 0:
            return Snap(None, "snapping off")
        first = self._targets([((x, y), False)], deadline)  # alone: it decides most clicks
        if first is None:
            return Snap(None, TOO_SLOW)
        under = first[0]
        if under is not None:
            if usable(under):
                return self._aimed(under, (x, y), x, y, deadline)
            return Snap(None, f"{under.name} under the gaze")  # a text field, or big enough already
        inner, outer = rings_around(x, y, self.snap_px)
        near = self._targets([(p, True) for p in inner], deadline)
        if near is None:
            return Snap(None, TOO_SLOW)
        seen = [e for e in near if e is not None]
        found = [(e, p) for e, p in zip(near, inner) if e is not None and usable(e)]
        if not found:  # on the inner ring it would be nearer than anything only the outer one shows
            outer = [p for p in outer if not any(e.contains(*p) for e in seen)]
            more = self._targets([(p, True) for p in outer], deadline)
            if more is None:
                return Snap(None, TOO_SLOW)  # a half-searched ring could pick the wrong button
            found = [(e, p) for e, p in zip(more, outer) if e is not None and usable(e)]
        if not found:
            return Snap(None, "nothing clickable near")
        best, seen_at = min(found, key=lambda f: (f[0].distance(x, y), f[0].size[0] * f[0].size[1]))
        return self._aimed(best, seen_at, x, y, deadline)

    def _aimed(self, e: Element, seen_at: tuple[int, int], x: int, y: int, deadline: float) -> Snap:
        """Aim at e if a click there hits e (no window over that part, not scrolled out of sight);
        if not, at the point where e was seen."""
        at = aim(e, x, y)
        if at != seen_at:
            hits = self.hits(e, at, deadline)
            if hits is None:
                return Snap(None, TOO_SLOW)
            if not hits:
                at = seen_at
        width, height = e.size
        return Snap(None if at == (x, y) else at, f"{e.name} {width}x{height}", on=e)

    def hits(self, e: Element, at: tuple[int, int], deadline: float) -> bool | None:
        """Whether a click at `at` is for e (None: no answer before the deadline)."""
        there = self._targets([(at, False)], deadline)
        if there is None:
            return None
        return there[0] is not None and (there[0].kind, there[0].rect) == (e.kind, e.rect)

    def _target(self, ask: tuple[tuple[int, int], bool]) -> Element | None:
        (px, py), small_only = ask
        try:
            # around the gaze (small_only) no point is where you look: a tab's X there stands for its tab
            return target(self.chain_at(px, py), small_only, None if small_only else (px, py))
        except OSError:
            return None  # an element that went away, or a window UI Automation may not read

    def _targets(self, asks: list[tuple[tuple[int, int], bool]], deadline: float) -> list[Element | None] | None:
        """target() at each point, all at once with a pool; None if the deadline comes first."""
        if self.pool is None:
            out = []
            for ask in asks:
                if self.clock() > deadline:
                    return None
                out.append(self._target(ask))
            return out
        futures = [self.pool.submit(self._target, ask) for ask in asks]
        _, pending = wait(futures, timeout=max(0.0, deadline - self.clock()))
        if pending:
            for f in pending:
                f.cancel()  # not started yet: never mind; started: its answer is not waited for
            return None
        return [f.result() for f in futures]


def _mta() -> None:
    try:
        ole32.CoInitializeEx(None, COINIT_MULTITHREADED)  # UI Automation clients belong in the MTA
    except OSError:
        pass  # already set up on this thread


def _near(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return math.hypot(a[0] - b[0], a[1] - b[1]) < NEAR_PX


def _search(snapper: Snapper, x: int, y: int, deadline: float) -> Snap:
    try:
        return snapper.find(x, y, deadline)
    except Exception as exc:  # noqa: BLE001 - an app's provider failing must not end clicking
        return Snap(None, f"UI Automation failed ({type(exc).__name__})")


@dataclass
class _Look:
    """A search started before the press, for the spot the gaze had settled on."""
    point: tuple[int, int]
    started: float
    future: Future
    used: bool = False  # a click took it: what it found may be gone now


class Snapping:
    """Click snapping as Mira uses it: UI Automation made and called only on threads of its own,
    so an app that does not answer holds one of those, never Mira's message loop (which also
    serves the keyboard hook). look() never waits; snap() returns within about budget_s."""

    def __init__(self, snap_px: int, budget_s: float = BUDGET_S, make: Callable[[], object] | None = None,
                 workers: int = 5):
        self.snap_px, self.budget_s = snap_px, budget_s
        self.error: str | None = None
        self._pool = ThreadPoolExecutor(workers, thread_name_prefix="mira-snap", initializer=_mta)
        # searches before the press: one at a time on a thread of their own, asking on threads of their own
        self._looker = ThreadPoolExecutor(1, thread_name_prefix="mira-look", initializer=_mta)
        self._look_pool = ThreadPoolExecutor(4, thread_name_prefix="mira-look", initializer=_mta)
        self._look: _Look | None = None
        self._looked_before: _Look | None = None  # the last finished one, shown while the next runs
        self._uia = None
        try:
            self._uia = self._pool.submit(make or Uia).result(timeout=5)
        except Exception as exc:  # noqa: BLE001 - any failure here only turns snapping off
            self.error = f"{type(exc).__name__}: {exc}"
            return
        self._snapper = Snapper(self._uia.chain_at, snap_px, pool=self._pool)
        self._early_snapper = Snapper(self._uia.chain_at, snap_px, pool=self._look_pool)

    def look(self, x: int, y: int) -> None:
        """The gaze is at (x, y): search there now, in the background, if not already done."""
        if self.error:
            return
        now = time.perf_counter()
        last = self._look
        if last is not None:
            if not last.future.done():
                return  # one at a time: an app answers one question at a time anyway
            if not last.used and _near(last.point, (x, y)) and now - last.started < REFRESH_S:
                return
            self._looked_before = last
        future = self._looker.submit(_search, self._early_snapper, x, y, now + LOOK_S)
        self._look = _Look((x, y), now, future)

    def aimed_at(self, x: int, y: int) -> tuple[int, int] | None:
        """Where a click would land now, from what a search for this spot already found; never
        waits, so the ring can show it before the press. None: not known yet, or nothing to snap to."""
        for look in (self._look, self._looked_before):
            if look is None or look.used or not _near(look.point, (x, y)) or not look.future.done():
                continue
            found = look.future.result()
            if found.on is not None:
                return found.at or look.point
            if found.why != TOO_SLOW:
                return None  # nothing clickable near, or a text field under the gaze
        return None

    def snap(self, x: int, y: int) -> Snap:
        start = time.perf_counter()  # monotonic() ticks every 15.6 ms on Windows: too coarse here
        if self.error:
            return Snap(None, f"no UI Automation ({self.error})")
        deadline = start + self.budget_s
        try:
            result = self._looked(x, y, start, deadline) or self._snapper.find(x, y, deadline)
        except Exception as exc:  # noqa: BLE001 - an app's provider failing must not end clicking
            result = Snap(None, f"UI Automation failed ({type(exc).__name__})")
        for look in (self._look, self._looked_before):
            if look is not None:
                look.used = True  # the click changes the screen: the next look searches again
        result.ms = (time.perf_counter() - start) * 1000
        return result

    def _looked(self, x: int, y: int, start: float, deadline: float) -> Snap | None:
        """The click, from the search started before the press; None: search now instead."""
        last = self._look
        if last is None or last.used or not _near(last.point, (x, y)) or start - last.started > STALE_S:
            return None
        done, _ = wait([last.future], timeout=max(0.0, deadline - time.perf_counter()))
        if not done:
            return Snap(None, TOO_SLOW)  # a second search would only wait behind it at the app
        found = last.future.result()
        if found.why == TOO_SLOW:
            return None  # the app is awake by now: it may answer in time
        if found.on is None:
            return found  # nothing clickable near, or a text field under the gaze
        at = found.at or last.point
        if self._snapper.hits(found.on, at, deadline) is False:
            return None  # gone from that spot (scrolled, closed): search again
        # still there, or no answer in time to that one question: the answer of a moment ago holds
        return Snap(None if at == (x, y) else at, found.why, on=found.on)

    def close(self) -> None:
        pools = (self._looker, self._look_pool, self._pool)
        for pool in pools:
            pool.shutdown(wait=False, cancel_futures=True)
        if getattr(self._uia, "close", None):
            # released once no question is still out (a search before the press may be), on an MTA thread
            threading.Thread(target=self._release, args=(pools,), name="mira-snap-close", daemon=True).start()

    def _release(self, pools) -> None:
        for pool in pools:
            pool.shutdown(wait=True)
        _mta()
        self._uia.close()


# -- UI Automation through ctypes ---------------------------------------------
CLSID_CUIAutomation = "{ff48dba4-60ef-4201-aa87-54103eef594e}"
IID_IUIAutomation = "{30cbe57d-d9d0-452a-ab13-7ac5ac4825ee}"
CLSID_CUIAutomation8 = "{e22ad333-b25f-460c-83d0-0581107395c9}"
IID_IUIAutomation2 = "{34723aff-0c9d-49d0-9896-7ab52df8cd8a}"
COINIT_MULTITHREADED, CLSCTX_INPROC_SERVER = 0, 1
# property ids
BOUNDING_RECTANGLE, PROCESS_ID, CONTROL_TYPE, IS_ENABLED = 30001, 30002, 30003, 30010
# vtable slots: IUIAutomation(2)
CONTROL_VIEW_WALKER, CREATE_CACHE_REQUEST, ELEMENT_FROM_POINT_BUILD_CACHE = 14, 20, 11
PUT_CONNECTION_TIMEOUT, PUT_TRANSACTION_TIMEOUT = 61, 63
# IUIAutomationCacheRequest, IUIAutomationTreeWalker
CACHE_ADD_PROPERTY, WALKER_PARENT_BUILD_CACHE = 3, 9
# IUIAutomationElement, cached values
CACHED_PROCESS_ID, CACHED_CONTROL_TYPE, CACHED_IS_ENABLED, CACHED_BOUNDING_RECTANGLE = 52, 53, 60, 75
# The top or the bottom of a page (page_end): IUIAutomation ElementFromPoint, the walker's
# GetParentElement, the element's GetCurrentPatternAs and CurrentControlType, then its scroll pattern.
ELEMENT_FROM_POINT, WALKER_PARENT, GET_CURRENT_PATTERN_AS, CURRENT_CONTROL_TYPE = 7, 3, 14, 21
SCROLL_PATTERN, IID_IUIAutomationScrollPattern = 10004, "{88f4d42a-e881-459d-a77c-73bbbb7e02dc}"
SET_SCROLL_PERCENT, CURRENT_VERTICAL_PERCENT, CURRENT_VERTICALLY_SCROLLABLE = 4, 6, 10
NO_SCROLL = -1.0  # UIA_ScrollPatternNoScroll: leave this direction as it is
PAGE_ANCESTORS = 40  # how far up from the element at a point to look for what scrolls


class Uia:
    """UI Automation, made and used on MTA threads: the element at a point, then its parents."""

    def __init__(self, timeout_ms: int = TIMEOUT_MS):
        _mta()
        self._uia = c_void_p()
        try:
            ole32.CoCreateInstance(byref(_guid(CLSID_CUIAutomation8)), None, CLSCTX_INPROC_SERVER,
                                   byref(_guid(IID_IUIAutomation2)), byref(self._uia))
            _call(self._uia, PUT_CONNECTION_TIMEOUT, w.DWORD, timeout_ms)  # defaults: 2 s and 20 s
            _call(self._uia, PUT_TRANSACTION_TIMEOUT, w.DWORD, timeout_ms)
        except OSError:
            _release(self._uia)
            self._uia = c_void_p()
            ole32.CoCreateInstance(byref(_guid(CLSID_CUIAutomation)), None, CLSCTX_INPROC_SERVER,
                                   byref(_guid(IID_IUIAutomation)), byref(self._uia))
        self._cache, self._walker = c_void_p(), c_void_p()
        _call(self._uia, CREATE_CACHE_REQUEST, POINTER(c_void_p), byref(self._cache))
        for prop in (BOUNDING_RECTANGLE, PROCESS_ID, CONTROL_TYPE, IS_ENABLED):
            _call(self._cache, CACHE_ADD_PROPERTY, c_int, prop)  # one round trip per element brings them all
        _call(self._uia, CONTROL_VIEW_WALKER, POINTER(c_void_p), byref(self._walker))
        self._pid = os.getpid()

    def chain_at(self, x: int, y: int) -> Iterator[Element]:
        el = c_void_p()
        _call(self._uia, ELEMENT_FROM_POINT_BUILD_CACHE, w.POINT, w.POINT(x, y), c_void_p, self._cache,
              POINTER(c_void_p), byref(el))
        try:
            while el:
                yield self._read(el)
                parent = c_void_p()
                _call(self._walker, WALKER_PARENT_BUILD_CACHE, c_void_p, el, c_void_p, self._cache,
                      POINTER(c_void_p), byref(parent))
                _release(el)
                el = parent
        finally:
            _release(el)

    def _read(self, el: c_void_p) -> Element:
        kind, enabled, pid, rect = c_int(), w.BOOL(), c_int(), w.RECT()
        _call(el, CACHED_CONTROL_TYPE, POINTER(c_int), byref(kind))
        _call(el, CACHED_IS_ENABLED, POINTER(w.BOOL), byref(enabled))
        _call(el, CACHED_PROCESS_ID, POINTER(c_int), byref(pid))
        _call(el, CACHED_BOUNDING_RECTANGLE, POINTER(w.RECT), byref(rect))
        return Element(kind.value, (rect.left, rect.top, rect.right, rect.bottom), bool(enabled.value),
                       pid.value == self._pid)

    def page_end(self, x: int, y: int, up: bool, move: bool = True) -> tuple[str, float] | None:
        """Scroll what scrolls up and down at a point (the page, a panel) all the way to its top or
        bottom, as its own scroll bar would. Returns its kind and where it was (0-100 %), or None:
        nothing there scrolls. With move=False it only looks."""
        el = c_void_p()
        _call(self._uia, ELEMENT_FROM_POINT, w.POINT, w.POINT(x, y), POINTER(c_void_p), byref(el))
        iid = _guid(IID_IUIAutomationScrollPattern)
        try:
            for _ in range(PAGE_ANCESTORS):
                if not el:
                    return None
                pattern = c_void_p()
                try:
                    _call(el, GET_CURRENT_PATTERN_AS, c_int, SCROLL_PATTERN, c_void_p, ctypes.addressof(iid),
                          POINTER(c_void_p), byref(pattern))
                    if pattern:
                        scrollable, before = w.BOOL(), c_double()
                        _call(pattern, CURRENT_VERTICALLY_SCROLLABLE, POINTER(w.BOOL), byref(scrollable))
                        if scrollable.value:
                            _call(pattern, CURRENT_VERTICAL_PERCENT, POINTER(c_double), byref(before))
                            kind = c_int()
                            _call(el, CURRENT_CONTROL_TYPE, POINTER(c_int), byref(kind))
                            if move:
                                _call(pattern, SET_SCROLL_PERCENT, c_double, NO_SCROLL, c_double,
                                      0.0 if up else 100.0)
                            return CLICKABLE.get(kind.value) or CONTROL_NAMES.get(kind.value, str(kind.value)), \
                                before.value
                finally:
                    _release(pattern)
                parent = c_void_p()
                _call(self._walker, WALKER_PARENT, c_void_p, el, POINTER(c_void_p), byref(parent))
                _release(el)
                el = parent
            return None
        finally:
            _release(el)

    def close(self) -> None:
        for obj in (self._walker, self._cache, self._uia):
            _release(obj)
        self._walker = self._cache = self._uia = c_void_p()


CONTROL_NAMES = {50020: "Text", 50025: "Custom", 50026: "Group", 50030: "Document", 50032: "Window", 50033: "Pane",
                 50008: "List", 50023: "Tree", 50028: "DataGrid", 50036: "Table"}


def page_end(x: int, y: int, up: bool, done: Callable[[tuple[str, float] | None, str], None]) -> None:
    """page_end on a thread of its own (UI Automation never runs on Mira's message loop); done gets
    its answer, or None and why."""
    def run():
        uia, why = None, ""
        try:
            uia = Uia()
            for _ in range(2):  # an app asked for the first time may take too long: it answers the next time
                try:
                    done(uia.page_end(x, y, up), "")
                    return
                except OSError as e:
                    why = f"UI Automation: {e}"
            done(None, why)
        except OSError as e:
            done(None, f"UI Automation: {e}")
        finally:
            if uia:
                uia.close()
    threading.Thread(target=run, name="mira-page-end", daemon=True).start()


def main() -> int:
    """Once a second, what a click at the mouse pointer would snap to. Clicks nothing."""
    from . import i18n, paths, screens
    from . import win
    from .i18n import tr

    i18n.use(i18n.language_of(paths.config_file()))
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 20.0
    snap_px = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    screens.make_dpi_aware()
    worker = Snapping(snap_px)
    if worker.error:
        print(f"UI Automation: {worker.error}")
        return 1
    print(tr(f"Apunta con el mouse; un clic caería en... (snap_px {snap_px}, {seconds:.0f} s, no hace clic)",
             f"Point with the mouse; a click would land on... (snap_px {snap_px}, {seconds:.0f} s, clicks nothing)"))
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        x, y = win.pointer_pos()
        worker.look(x, y)
        time.sleep(0.4)  # as if you looked there a moment before pressing
        s = worker.snap(x, y)  # ms: how long the click would wait
        if s.at:
            d = math.hypot(s.at[0] - x, s.at[1] - y)
            moved = tr(f"movido {d:.0f} px", f"moved {d:.0f} px")
        else:
            moved = tr("el puntero mismo", "the pointer itself")
        print(f"  {s.ms:5.1f} ms  {moved:<18} {s.why}", flush=True)
        time.sleep(0.6)
    worker.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
