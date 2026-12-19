"""Where the Start button is on each screen's taskbar, through Windows UI Automation.

The Windows key always opens Start on the main screen. To open it where you
look, Mira clicks the Start button of that screen's taskbar instead. With
icons centred, that button moves as apps open and close, so it is looked up on
each press (a few milliseconds).

UI Automation is a COM interface; this calls it through ctypes, by vtable index,
to need no extra package. Indices are from UIAutomationClient.h.
"""

from __future__ import annotations

import ctypes
from ctypes import POINTER, byref, c_int, c_void_p
from ctypes import wintypes as w

from . import win

user32 = win.user32
ole32 = ctypes.OleDLL("ole32")
oleaut32 = ctypes.WinDLL("oleaut32")
oleaut32.SysAllocString.restype = c_void_p
oleaut32.SysAllocString.argtypes = [w.LPCWSTR]
oleaut32.SysFreeString.argtypes = [c_void_p]

CLSID_CUIAutomation = "{ff48dba4-60ef-4201-aa87-54103eef594e}"
IID_IUIAutomation = "{30cbe57d-d9d0-452a-ab13-7ac5ac4825ee}"
UIA_AutomationIdPropertyId = 30011
TreeScope_Descendants = 4
VT_BSTR = 8
# vtable slots
RELEASE = 2
AUTOMATION_ELEMENT_FROM_HANDLE = 6
AUTOMATION_CREATE_PROPERTY_CONDITION = 23
ELEMENT_FIND_FIRST = 5
ELEMENT_GET_BOUNDING_RECTANGLE = 43

TASKBAR_CLASSES = ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")


class _GUID(ctypes.Structure):
    _fields_ = [("a", w.DWORD), ("b", w.WORD), ("c", w.WORD), ("d", ctypes.c_ubyte * 8)]


class _VARIANT(ctypes.Structure):
    _fields_ = [("vt", w.USHORT), ("r1", w.USHORT), ("r2", w.USHORT), ("r3", w.USHORT),
                ("ptr", c_void_p), ("pad", c_void_p)]


def _guid(text: str) -> _GUID:
    g = _GUID()
    ole32.CLSIDFromString(w.LPCWSTR(text), byref(g))
    return g


def _call(obj: c_void_p, slot: int, *args_and_types):
    """Call COM method `slot` of obj; args_and_types alternates ctypes type, value."""
    types = args_and_types[0::2]
    values = args_and_types[1::2]
    vtable = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, *types)(vtable[slot])
    return fn(obj, *values)


def _release(obj: c_void_p) -> None:
    if obj:
        vtable = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
        ctypes.WINFUNCTYPE(w.ULONG, c_void_p)(vtable[RELEASE])(obj)


class StartButtons:
    def __init__(self):
        try:
            ole32.CoInitializeEx(None, 2)  # apartment-threaded, like the message loop it runs on
        except OSError:
            pass  # already initialised on this thread
        self._uia = c_void_p()
        ole32.CoCreateInstance(byref(_guid(CLSID_CUIAutomation)), None, 1, byref(_guid(IID_IUIAutomation)),
                               byref(self._uia))
        bstr = oleaut32.SysAllocString("StartButton")
        v = _VARIANT(VT_BSTR, 0, 0, 0, bstr, None)
        self._cond = c_void_p()
        try:
            _call(self._uia, AUTOMATION_CREATE_PROPERTY_CONDITION,
                  c_int, UIA_AutomationIdPropertyId, _VARIANT, v, POINTER(c_void_p), byref(self._cond))
        finally:
            oleaut32.SysFreeString(bstr)

    def taskbars(self) -> list[tuple[int, w.RECT]]:
        out = []
        proc = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

        def cb(hwnd, _):
            cls = ctypes.create_unicode_buffer(32)
            user32.GetClassNameW(hwnd, cls, 32)
            if cls.value in TASKBAR_CLASSES and user32.IsWindowVisible(hwnd):
                r = w.RECT()
                user32.GetWindowRect(hwnd, byref(r))
                out.append((hwnd, r))
            return True

        user32.EnumWindows(proc(cb), 0)
        return out

    def start_button_at(self, x: int, y: int) -> tuple[int, int] | None:
        """Centre of the Start button on the taskbar of the screen that holds (x, y), or None."""
        mon = user32.MonitorFromPoint(w.POINT(x, y), 2)
        for hwnd, r in self.taskbars():
            if user32.MonitorFromPoint(w.POINT((r.left + r.right) // 2, (r.top + r.bottom) // 2), 2) != mon:
                continue
            element, button = c_void_p(), c_void_p()
            try:
                _call(self._uia, AUTOMATION_ELEMENT_FROM_HANDLE, w.HWND, hwnd, POINTER(c_void_p), byref(element))
                _call(element, ELEMENT_FIND_FIRST, c_int, TreeScope_Descendants, c_void_p, self._cond,
                      POINTER(c_void_p), byref(button))
                if not button:
                    return None
                rect = w.RECT()
                _call(button, ELEMENT_GET_BOUNDING_RECTANGLE, POINTER(w.RECT), byref(rect))
                return (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2
            except OSError:
                return None
            finally:
                _release(button)
                _release(element)
        return None


user32.MonitorFromPoint.argtypes = [w.POINT, w.DWORD]
user32.MonitorFromPoint.restype = w.HMONITOR
