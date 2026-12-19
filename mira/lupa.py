"""The lupa: a still, enlarged copy of the area around your gaze, in the middle of its screen.

Your gaze lands farthest off near the corners and edges (orillas.py measures how far), and that
is where a browser keeps back, reload and close. In the middle of a screen the Tobii is at its
best. So the lupa copies the area around where you look, `zoom` times bigger, into the middle of
that screen, framed in amber: look at what you want in it and press, and the click lands on that
spot of the real screen, where the error is now `zoom` times smaller. The lupa goes away before
the click (UI Automation must see the real screen, and so must the click); the imán still centres
it on its button. It opens with a button, or by itself when you look steadily at a hard corner or
edge (Dwell). A big X under its corner, where the Tobii aims well, closes it with no click; so
does the button that opens it, any other button, and OPEN_S with no click.

The copy lives only in memory, while the lupa is open: nothing is saved.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes as w
from dataclasses import dataclass

from . import win
from .win import gdi32, kernel32, user32

ZOOM = 3  # default; mira.toml zoom
MIN_ZOOM, MAX_ZOOM = 2, 6
SHARE = 0.5  # the lupa covers this share of its screen's width and height
OPEN_S = 10.0  # no click by then: it closes by itself
FRAME_PX = 6
FRAME = "#F59E0B"  # amber, like the ring while aiming: this is not the real screen
CLOSE_PX, CLOSE_GAP = 120, 14  # the X: its side, and how far it sits from the lupa
CLOSE_SLACK = 24  # a look this far around the X still counts as on it
CLOSE, CLOSE_HOT, CLOSE_MARK = "#991B1B", "#EF4444", "#FFFFFF"  # its colour, while you look at it, the X
DWELL_S = 1.0  # default; mira.toml lupa_dwell_ms
DWELL_PX = 70  # a look that stays this close to where it began is steady

SRCCOPY, HALFTONE = 0x00CC0020, 4
user32.GetDC.argtypes = [w.HWND]
user32.GetDC.restype = w.HDC
user32.ReleaseDC.argtypes = [w.HWND, w.HDC]
gdi32.CreateCompatibleDC.argtypes = [w.HDC]
gdi32.CreateCompatibleDC.restype = w.HDC
gdi32.CreateCompatibleBitmap.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = w.HBITMAP
gdi32.DeleteDC.argtypes = [w.HDC]
gdi32.BitBlt.argtypes = [w.HDC] + [ctypes.c_int] * 4 + [w.HDC, ctypes.c_int, ctypes.c_int, w.DWORD]
gdi32.StretchBlt.argtypes = [w.HDC] + [ctypes.c_int] * 4 + [w.HDC] + [ctypes.c_int] * 4 + [w.DWORD]
gdi32.SetStretchBltMode.argtypes = [w.HDC, ctypes.c_int]
gdi32.SetBrushOrgEx.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
gdi32.GetPixel.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int]
gdi32.GetPixel.restype = w.COLORREF
gdi32.MoveToEx.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
gdi32.LineTo.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int]

Rect = tuple[int, int, int, int]  # left, top, width, height, in desktop pixels


@dataclass(frozen=True)
class View:
    """What a lupa shows: `source`, a part of the real screen, drawn `zoom` times bigger at `image`
    (the lupa's picture, inside its frame)."""

    image: Rect
    source: Rect
    close: Rect = (0, 0, 0, 0)  # the X that closes it

    @property
    def window(self) -> Rect:
        left, top, width, height = self.image
        return left - FRAME_PX, top - FRAME_PX, width + 2 * FRAME_PX, height + 2 * FRAME_PX

    def covers(self, x: int, y: int) -> bool:
        return _inside(self.window, x, y) or self.on_close(x, y)

    def on_close(self, x: int, y: int) -> bool:
        left, top, width, height = self.close
        return width > 0 and _inside((left - CLOSE_SLACK, top - CLOSE_SLACK, width + 2 * CLOSE_SLACK,
                                      height + 2 * CLOSE_SLACK), x, y)

    def to_real(self, x: int, y: int) -> tuple[int, int] | None:
        """A point on the lupa's picture -> the point of the real screen it shows; None off the picture."""
        if not _inside(self.image, x, y):
            return None
        (il, it, iw, ih), (sl, st, sw, sh) = self.image, self.source
        return sl + (x - il) * sw // iw, st + (y - it) * sh // ih

    def to_lupa(self, x: int, y: int) -> tuple[int, int] | None:
        """A point of the real screen -> where the lupa shows it (the middle of its enlarged pixel)."""
        if not _inside(self.source, x, y):
            return None
        (il, it, iw, ih), (sl, st, sw, sh) = self.image, self.source
        return il + ((x - sl) * 2 + 1) * iw // (2 * sw), it + ((y - st) * 2 + 1) * ih // (2 * sh)


def _inside(r: Rect, x: int, y: int) -> bool:
    left, top, width, height = r
    return left <= x < left + width and top <= y < top + height


def plan(x: int, y: int, screen, zoom: int = ZOOM) -> View:
    """The lupa for a gaze at (x, y) on this screen (left, top, width, height): in its middle,
    showing the area around the gaze, moved inside the screen when the gaze is near an edge."""
    sw = max(1, round(screen.width * SHARE / zoom))
    sh = max(1, round(screen.height * SHARE / zoom))
    iw, ih = sw * zoom, sh * zoom  # whole pixels: each real pixel is zoom x zoom in the lupa
    il = screen.left + (screen.width - iw) // 2
    it = screen.top + (screen.height - ih) // 2
    sl = min(max(x - sw // 2, screen.left), screen.left + screen.width - sw)
    st = min(max(y - sh // 2, screen.top), screen.top + screen.height - sh)
    view = View((il, it, iw, ih), (sl, st, sw, sh))
    wl, wt, ww, wh = view.window
    cx, cy = wl + ww - CLOSE_PX, wt + wh + CLOSE_GAP  # under its bottom right corner
    if cy + CLOSE_PX > screen.top + screen.height:
        cx, cy = wl + ww + CLOSE_GAP, wt + wh - CLOSE_PX  # no room under it: at its right
    cx = min(max(cx, screen.left), screen.left + screen.width - CLOSE_PX)
    cy = min(max(cy, screen.top), screen.top + screen.height - CLOSE_PX)
    return View(view.image, view.source, (cx, cy, CLOSE_PX, CLOSE_PX))


class Dwell:
    """The lupa opens by itself when your look rests DWELL_S in a hard zone (zones.py names): it
    stays within DWELL_PX of where it began there. Once it opened, it waits for your look to leave
    that spot before it can open again."""

    def __init__(self, names, px: int, dwell_s: float = DWELL_S):
        self.names, self.px, self.dwell_s = tuple(names), px, dwell_s
        self._since: float | None = None
        self._at: tuple[int, int] | None = None
        self._spent: tuple[int, int] | None = None  # where it last opened: not again until you look away

    def feed(self, now: float, point: tuple[int, int] | None, screen) -> bool:
        """True when the lupa should open now."""
        from . import zones

        if point is None or not self.names or not zones.inside(*point, screen, self.names, self.px):
            self._since = self._at = self._spent = None
            return False
        if self._spent and _close(point, self._spent):
            return False
        self._spent = None
        if self._at is None or not _close(point, self._at):
            self._since, self._at = now, point
            return False
        if now - self._since >= self.dwell_s:
            self._spent, self._since, self._at = self._at, None, None
            return True
        return False

    def pause(self, point: tuple[int, int] | None) -> None:
        """You pressed a button: no lupa for this spot until your look leaves it (a click straight
        on a corner button, then a look while the page loads, must not open it)."""
        self._since = self._at = None
        self._spent = point


def _close(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 <= DWELL_PX ** 2


class Lupa:
    """The window. Clicks go through it; it never takes focus. open() copies the screen first."""

    def __init__(self):
        self.view: View | None = None
        self._mem = self._bitmap = self._old = None
        self._frame = win._rgb(FRAME)
        self._hot = False  # your look is on the X
        self._proc = win.WNDPROC(self._wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        self._cls = f"MiradaLupa{id(self):x}"
        wc = win._WNDCLASSW(lpfnWndProc=self._proc, hInstance=hinst, lpszClassName=self._cls)
        user32.RegisterClassW(ctypes.byref(wc))
        ex = win.WS_EX_TRANSPARENT | win.WS_EX_TOPMOST | win.WS_EX_TOOLWINDOW | win.WS_EX_NOACTIVATE | win.WS_EX_LAYERED
        self.hwnd = user32.CreateWindowExW(ex, self._cls, "mira", win.WS_POPUP, 0, 0, 1, 1, None, None, hinst, None)
        user32.SetLayeredWindowAttributes(self.hwnd, 0, 255, 0x2)  # LWA_ALPHA, opaque: layered only for click-through
        self.x_hwnd = user32.CreateWindowExW(ex, self._cls, "mira", win.WS_POPUP, 0, 0, 1, 1, None, None, hinst,
                                             None)
        user32.SetLayeredWindowAttributes(self.x_hwnd, 0, 255, 0x2)

    def open(self, view: View) -> bool:
        """Copy the screen under view.source, then show it enlarged. False if the copy failed."""
        self.hide()
        sl, st, sw, sh = view.source
        screen = user32.GetDC(None)  # the whole desktop, every screen, in physical pixels
        if not screen:
            return False
        try:
            mem = gdi32.CreateCompatibleDC(screen)
            bitmap = gdi32.CreateCompatibleBitmap(screen, sw, sh)
            if not mem or not bitmap:
                if bitmap:
                    gdi32.DeleteObject(bitmap)
                if mem:
                    gdi32.DeleteDC(mem)
                return False
            self._mem, self._bitmap = mem, bitmap
            self._old = gdi32.SelectObject(mem, bitmap)
            gdi32.BitBlt(mem, 0, 0, sw, sh, screen, sl, st, SRCCOPY)  # no CAPTUREBLT: Mira's ring stays out
        finally:
            user32.ReleaseDC(None, screen)
        self.view = view
        left, top, width, height = view.window
        user32.InvalidateRect(self.hwnd, None, True)
        user32.SetWindowPos(self.hwnd, win.HWND_TOPMOST, left, top, width, height,
                            win.SWP_NOACTIVATE | win.SWP_SHOWWINDOW)
        self._hot = False
        cl, ct, cw, ch = view.close
        user32.InvalidateRect(self.x_hwnd, None, True)
        user32.SetWindowPos(self.x_hwnd, win.HWND_TOPMOST, cl, ct, cw, ch, win.SWP_NOACTIVATE | win.SWP_SHOWWINDOW)
        return True

    def hot(self, on: bool) -> None:
        """Light the X while your look is on it."""
        if self.view and on != self._hot:
            self._hot = on
            user32.InvalidateRect(self.x_hwnd, None, True)

    def pixel(self, x: int, y: int) -> int | None:
        """The copied colour at a real-screen point (for checks); None when not copied."""
        if not self.view or not self._mem or not _inside(self.view.source, x, y):
            return None
        return gdi32.GetPixel(self._mem, x - self.view.source[0], y - self.view.source[1])

    def hide(self) -> None:
        if self.view:
            for hwnd in (self.hwnd, self.x_hwnd):
                user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, win.SWP_NOSIZE | win.SWP_NOACTIVATE | win.SWP_HIDEWINDOW)
            self.view = None
        if self._mem:
            gdi32.SelectObject(self._mem, self._old)
            gdi32.DeleteObject(self._bitmap)
            gdi32.DeleteDC(self._mem)
            self._mem = self._bitmap = self._old = None

    def close(self) -> None:
        """Destroy the window before this object goes: Windows must never call back into freed code."""
        self.hide()
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            user32.DestroyWindow(self.x_hwnd)
            user32.UnregisterClassW(self._cls, kernel32.GetModuleHandleW(None))
            self.hwnd = self.x_hwnd = None

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == win.WM_PAINT:
            ps = win._PAINTSTRUCT()
            hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
            self.draw_close(hdc) if hwnd == self.x_hwnd else self.draw(hdc)
            user32.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def draw(self, hdc) -> None:
        """The frame and the enlarged copy, on a device context the size of view.window."""
        if not self.view or not self._mem:
            return
        _, _, width, height = self.view.window
        frame = gdi32.CreateSolidBrush(self._frame)
        user32.FillRect(hdc, ctypes.byref(w.RECT(0, 0, width, height)), frame)
        gdi32.DeleteObject(frame)
        _, _, iw, ih = self.view.image
        _, _, sw, sh = self.view.source
        gdi32.SetStretchBltMode(hdc, HALFTONE)
        gdi32.SetBrushOrgEx(hdc, 0, 0, None)
        gdi32.StretchBlt(hdc, FRAME_PX, FRAME_PX, iw, ih, self._mem, 0, 0, sw, sh, SRCCOPY)

    def draw_close(self, hdc) -> None:
        """The X: a big square, brighter while you look at it."""
        if not self.view:
            return
        _, _, side, _ = self.view.close
        fill = gdi32.CreateSolidBrush(win._rgb(CLOSE_HOT if self._hot else CLOSE))
        user32.FillRect(hdc, ctypes.byref(w.RECT(0, 0, side, side)), fill)
        gdi32.DeleteObject(fill)
        pen = gdi32.CreatePen(0, max(4, side // 9), win._rgb(CLOSE_MARK))  # PS_SOLID
        old = gdi32.SelectObject(hdc, pen)
        a, b = side // 4, side - side // 4
        for (x0, y0), (x1, y1) in (((a, a), (b, b)), ((b, a), (a, b))):
            gdi32.MoveToEx(hdc, x0, y0, None)
            gdi32.LineTo(hdc, x1, y1)
        gdi32.SelectObject(hdc, old)
        gdi32.DeleteObject(pen)
