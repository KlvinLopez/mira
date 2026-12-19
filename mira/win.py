"""The Win32 pieces: pointer and clicks (SendInput), and a click-through ring that shows where you look."""

from __future__ import annotations

import ctypes
import math
from ctypes import wintypes as w

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetModuleHandleW.restype = w.HMODULE  # a 64-bit handle; the default int truncates it

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
user32.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
user32.CreateWindowExW.restype = w.HWND
user32.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetForegroundWindow.restype = w.HWND

# Every event Mira injects carries this tag, so its own hook can tell them from yours.
MIRA_TAG = 0x4D495241  # "MIRA"

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP = 0x0001, 0x0002


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD), ("dwFlags", w.DWORD), ("time", w.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD), ("time", w.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", w.DWORD), ("wParamL", w.WORD), ("wParamH", w.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", w.DWORD), ("u", _INPUTUNION)]


def _send(*inputs: _INPUT) -> None:
    arr = (_INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT))


def _mouse(flags: int, data: int = 0) -> _INPUT:
    return _INPUT(INPUT_MOUSE, _INPUTUNION(mi=_MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, MIRA_TAG)))


def _key(vk: int, up: bool, extended: bool = False) -> _INPUT:
    flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if extended else 0)
    return _INPUT(INPUT_KEYBOARD, _INPUTUNION(ki=_KEYBDINPUT(vk, 0, flags, 0, MIRA_TAG)))


def move_pointer(x: int, y: int) -> None:
    user32.SetCursorPos(x, y)


def button(which: str, down: bool) -> None:
    flags = {
        ("left", True): MOUSEEVENTF_LEFTDOWN,
        ("left", False): MOUSEEVENTF_LEFTUP,
        ("right", True): MOUSEEVENTF_RIGHTDOWN,
        ("right", False): MOUSEEVENTF_RIGHTUP,
    }[(which, down)]
    _send(_mouse(flags))


def scroll(notches: int) -> None:
    _send(_mouse(MOUSEEVENTF_WHEEL, 120 * notches))


def wheel(delta: int) -> None:
    """Turn the wheel by any amount, in 1/120ths of a notch: smaller steps scroll smoothly."""
    _send(_mouse(MOUSEEVENTF_WHEEL, delta))


def tap_key(vk: int, extended: bool = False) -> None:
    _send(_key(vk, False, extended), _key(vk, True, extended))


# Keys whose key-up carries the extended flag: arrows, Insert..Delete, Windows, Menu, right Ctrl and Alt...
EXTENDED_VKS = frozenset((0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0x6F, 0x90,
                          0xA3, 0xA5))
MOUSE_UPS = {0x01: MOUSEEVENTF_LEFTUP, 0x02: MOUSEEVENTF_RIGHTUP, 0x04: MOUSEEVENTF_MIDDLEUP}
SKIP_VKS = frozenset((0x03, 0x05, 0x06))  # Cancel and the side mouse buttons


def _is_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def release_held(is_down=_is_down) -> list[int]:
    """Let go of every key and mouse button that is down, and return them.

    A program closed in the middle of an action (Freefall, turned off with its
    button) can leave Shift, Ctrl or a mouse button down."""
    held = [vk for vk in range(1, 0xFF) if vk not in SKIP_VKS and is_down(vk)]
    ups = [_mouse(MOUSE_UPS[vk]) if vk in MOUSE_UPS else _key(vk, True, vk in EXTENDED_VKS) for vk in held]
    if ups:
        _send(*ups)
    return held


def foreground() -> int:
    """The window you are working in (0 if none)."""
    return user32.GetForegroundWindow() or 0


def pointer_pos() -> tuple[int, int]:
    p = w.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


# -- the ring ---------------------------------------------------------------
WS_POPUP = 0x80000000
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOPMOST = 0x00080000, 0x00000020, 0x00000008
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000
LWA_COLORKEY = 0x1
WM_PAINT = 0x000F
SWP_NOSIZE, SWP_NOACTIVATE, SWP_SHOWWINDOW, SWP_HIDEWINDOW = 0x0001, 0x0010, 0x0040, 0x0080
HWND_TOPMOST = w.HWND(-1)

# Declared so 64-bit handles are passed whole, never cut to a 32-bit int.
user32.BeginPaint.argtypes = [w.HWND, ctypes.c_void_p]
user32.BeginPaint.restype = w.HDC
user32.EndPaint.argtypes = [w.HWND, ctypes.c_void_p]
user32.FillRect.argtypes = [w.HDC, ctypes.POINTER(w.RECT), w.HBRUSH]
user32.InvalidateRect.argtypes = [w.HWND, ctypes.c_void_p, w.BOOL]
user32.SetLayeredWindowAttributes.argtypes = [w.HWND, w.COLORREF, w.BYTE, w.DWORD]
user32.DestroyWindow.argtypes = [w.HWND]
user32.UnregisterClassW.argtypes = [w.LPCWSTR, w.HINSTANCE]
user32.DrawTextW.argtypes = [w.HDC, w.LPCWSTR, ctypes.c_int, ctypes.POINTER(w.RECT), w.UINT]
gdi32.CreateSolidBrush.argtypes = [w.COLORREF]
gdi32.CreateSolidBrush.restype = w.HBRUSH
gdi32.CreatePen.argtypes = [ctypes.c_int, ctypes.c_int, w.COLORREF]
gdi32.CreatePen.restype = w.HPEN
gdi32.GetStockObject.argtypes = [ctypes.c_int]
gdi32.GetStockObject.restype = w.HGDIOBJ
gdi32.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]
gdi32.SelectObject.restype = w.HGDIOBJ
gdi32.DeleteObject.argtypes = [w.HGDIOBJ]
gdi32.Ellipse.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
gdi32.SetTextColor.argtypes = [w.HDC, w.COLORREF]
gdi32.SetBkMode.argtypes = [w.HDC, ctypes.c_int]
gdi32.CreateFontW.argtypes = [ctypes.c_int] * 5 + [w.DWORD] * 8 + [w.LPCWSTR]
gdi32.CreateFontW.restype = w.HFONT
gdi32.Arc.argtypes = [w.HDC] + [ctypes.c_int] * 8
gdi32.SetArcDirection.argtypes = [w.HDC, ctypes.c_int]
KEY_COLOR = 0x00FF00FF  # magenta is see-through


class _PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", w.HDC), ("fErase", w.BOOL), ("rcPaint", w.RECT), ("fRestore", w.BOOL),
                ("fIncUpdate", w.BOOL), ("rgbReserved", ctypes.c_byte * 32)]


class _WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", w.HINSTANCE), ("hIcon", w.HICON), ("hCursor", w.HANDLE), ("hbrBackground", w.HBRUSH),
                ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR)]


def _rgb(hex_color: str) -> int:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return r | (g << 8) | (b << 16)


class Ring:
    """A small circle that follows your gaze. Clicks go through it; it never takes focus."""

    def __init__(self, size: int = 36, color: str = "#22C55E", aim_color: str = "#F59E0B", dot: bool = False,
                 listen_color: str = "#3B82F6"):
        self.size = size
        self.dot = dot  # a filled centre to fix your eyes on (calibration targets)
        self._colors = {"rest": _rgb(color), "aim": _rgb(aim_color), "listen": _rgb(listen_color)}
        self._aiming = False
        self._listening = False  # blue while Freefall's voice is on
        self._visible = False
        self._proc = WNDPROC(self._wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        # One window class per ring: a class keeps the window procedure of the ring that registered it.
        cls = self._cls = f"MiradaRing{id(self):x}"
        wc = _WNDCLASSW(lpfnWndProc=self._proc, hInstance=hinst, lpszClassName=cls)
        user32.RegisterClassW(ctypes.byref(wc))
        ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        self.hwnd = user32.CreateWindowExW(ex, cls, "mira", WS_POPUP, 0, 0, size, size, None, None, hinst, None)
        user32.SetLayeredWindowAttributes(self.hwnd, KEY_COLOR, 0, LWA_COLORKEY)

    def show_at(self, x: int, y: int, aiming: bool = False) -> None:
        if aiming != self._aiming:
            self._aiming = aiming
            user32.InvalidateRect(self.hwnd, None, True)
        half = self.size // 2
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, x - half, y - half, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
        self._visible = True

    def set_listening(self, on: bool) -> None:
        if on != self._listening:
            self._listening = on
            user32.InvalidateRect(self.hwnd, None, True)

    def _color(self) -> int:
        return self._colors["aim" if self._aiming else "listen" if self._listening else "rest"]

    def hide(self) -> None:
        if self._visible:
            user32.SetWindowPos(self.hwnd, None, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE | SWP_HIDEWINDOW)
            self._visible = False

    def close(self) -> None:
        """Destroy the window before this object goes: Windows must never call back into freed code."""
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            user32.UnregisterClassW(self._cls, kernel32.GetModuleHandleW(None))
            self.hwnd = None

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_PAINT:
            ps = _PAINTSTRUCT()
            hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
            bg = gdi32.CreateSolidBrush(KEY_COLOR)
            rc = w.RECT(0, 0, self.size, self.size)
            user32.FillRect(hdc, ctypes.byref(rc), bg)
            pen = gdi32.CreatePen(0, 3, self._color())
            old_pen = gdi32.SelectObject(hdc, pen)
            old_brush = gdi32.SelectObject(hdc, gdi32.GetStockObject(5))  # NULL_BRUSH
            gdi32.Ellipse(hdc, 2, 2, self.size - 2, self.size - 2)
            gdi32.SelectObject(hdc, old_brush)
            if self.dot:
                fill = gdi32.CreateSolidBrush(self._color())
                gdi32.SelectObject(hdc, fill)
                c, r = self.size // 2, max(3, self.size // 10)
                gdi32.Ellipse(hdc, c - r, c - r, c + r + 1, c + r + 1)
                gdi32.SelectObject(hdc, old_brush)
                gdi32.DeleteObject(fill)
            gdi32.SelectObject(hdc, old_pen)
            gdi32.DeleteObject(pen)
            gdi32.DeleteObject(bg)
            user32.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


class Target:
    """A calibration dot that fills like a loading ring while your gaze holds still on it.

    Amber ring and centre: look here. A green arc grows clockwise from the top as the hold
    lasts; it empties when your gaze moves or the tracker loses you. All green: measured."""

    AMBER, GREEN = _rgb("#F59E0B"), _rgb("#22C55E")

    def __init__(self, size: int = 76):
        self.size = size
        self.progress = 0.0
        self.done = False
        self._proc = WNDPROC(self._wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        self._cls = f"MiradaTarget{id(self):x}"
        wc = _WNDCLASSW(lpfnWndProc=self._proc, hInstance=hinst, lpszClassName=self._cls)
        user32.RegisterClassW(ctypes.byref(wc))
        ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        self.hwnd = user32.CreateWindowExW(ex, self._cls, "mira", WS_POPUP, 0, 0, size, size, None, None, hinst, None)
        user32.SetLayeredWindowAttributes(self.hwnd, KEY_COLOR, 0, LWA_COLORKEY)

    def show_at(self, x: int, y: int) -> None:
        """A new dot: empty ring."""
        self.progress, self.done = 0.0, False
        user32.InvalidateRect(self.hwnd, None, True)
        half = self.size // 2
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, x - half, y - half, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)

    def set_progress(self, p: float) -> None:
        p = min(max(p, 0.0), 1.0)
        if abs(p - self.progress) >= 1 / 72 or (p == 0.0) != (self.progress == 0.0):
            self.progress = p
            user32.InvalidateRect(self.hwnd, None, True)

    def finish(self) -> None:
        self.progress, self.done = 1.0, True
        user32.InvalidateRect(self.hwnd, None, True)

    def close(self) -> None:
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            user32.UnregisterClassW(self._cls, kernel32.GetModuleHandleW(None))
            self.hwnd = None

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_PAINT:
            ps = _PAINTSTRUCT()
            hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
            s = self.size
            bg = gdi32.CreateSolidBrush(KEY_COLOR)
            user32.FillRect(hdc, ctypes.byref(w.RECT(0, 0, s, s)), bg)
            width = max(6, s // 9)
            m = width // 2 + 2
            base = self.GREEN if self.done else self.AMBER
            null_brush = gdi32.GetStockObject(5)
            old_brush = gdi32.SelectObject(hdc, null_brush)
            track = gdi32.CreatePen(0, width, base)
            old_pen = gdi32.SelectObject(hdc, track)
            gdi32.Ellipse(hdc, m, m, s - m, s - m)
            arc = None
            if 0.0 < self.progress < 1.0 and not self.done:
                arc = gdi32.CreatePen(0, width, self.GREEN)
                gdi32.SelectObject(hdc, arc)
                gdi32.SetArcDirection(hdc, 2)  # clockwise
                c, far = s // 2, 10000  # far points only give the directions: no rounding at small angles
                angle = self.progress * 2 * math.pi
                gdi32.Arc(hdc, m, m, s - m, s - m, c, c - far,
                          c + round(far * math.sin(angle)), c - round(far * math.cos(angle)))
            fill = gdi32.CreateSolidBrush(base)
            gdi32.SelectObject(hdc, fill)
            gdi32.SelectObject(hdc, gdi32.GetStockObject(8))  # NULL_PEN
            c, r = s // 2, max(4, s // 10)
            gdi32.Ellipse(hdc, c - r, c - r, c + r + 1, c + r + 1)
            gdi32.SelectObject(hdc, old_brush)
            gdi32.SelectObject(hdc, old_pen)
            for obj in (track, arc, fill, bg):
                if obj:
                    gdi32.DeleteObject(obj)
            user32.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


class Curtain:
    """Covers one screen in black with a green frame, so dots stand out from whatever is behind them.

    Optional large text in the middle. Clicks go through it; it never takes focus."""

    def __init__(self, left: int, top: int, width: int, height: int, frame: str = "#22C55E", border: int = 14):
        self.rect = (left, top, width, height)
        self.border = border
        self.text = ""
        self._frame = _rgb(frame)
        self._proc = WNDPROC(self._wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        self._cls = f"MiradaCurtain{id(self):x}"
        wc = _WNDCLASSW(lpfnWndProc=self._proc, hInstance=hinst, lpszClassName=self._cls)
        user32.RegisterClassW(ctypes.byref(wc))
        ex = WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_LAYERED
        self.hwnd = user32.CreateWindowExW(ex, self._cls, "mira", WS_POPUP, left, top, width, height,
                                           None, None, hinst, None)
        user32.SetLayeredWindowAttributes(self.hwnd, 0, 255, 0x2)  # LWA_ALPHA, opaque: layered only for click-through

    def show(self, text: str = "") -> None:
        self.text = text
        user32.InvalidateRect(self.hwnd, None, True)
        left, top, width, height = self.rect
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, left, top, width, height, SWP_NOACTIVATE | SWP_SHOWWINDOW)

    def close(self) -> None:
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            user32.UnregisterClassW(self._cls, kernel32.GetModuleHandleW(None))
            self.hwnd = None

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_PAINT:
            ps = _PAINTSTRUCT()
            hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
            _, _, width, height = self.rect
            black = gdi32.CreateSolidBrush(0)
            green = gdi32.CreateSolidBrush(self._frame)
            user32.FillRect(hdc, ctypes.byref(w.RECT(0, 0, width, height)), green)
            b = self.border
            user32.FillRect(hdc, ctypes.byref(w.RECT(b, b, width - b, height - b)), black)
            if self.text:
                font = gdi32.CreateFontW(-max(28, min(width, height) // 22), 0, 0, 0, 600, 0, 0, 0, 0, 0, 0, 4, 0, "Segoe UI")
                old = gdi32.SelectObject(hdc, font)
                gdi32.SetTextColor(hdc, 0xFFFFFF)
                gdi32.SetBkMode(hdc, 1)  # transparent
                rc = w.RECT(b, b, width - b, height - b)
                user32.DrawTextW(hdc, self.text, -1, ctypes.byref(rc), 0x1 | 0x4 | 0x20)  # one line, centred
                gdi32.SelectObject(hdc, old)
                gdi32.DeleteObject(font)
            gdi32.DeleteObject(black)
            gdi32.DeleteObject(green)
            user32.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
