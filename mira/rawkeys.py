"""Which keyboard sent a key: Windows Raw Input, received by a hidden window.

The low-level keyboard hook decides before Raw Input exists, so it cannot
tell the presenter from the laptop's keyboard. Raw Input can, but only for
keys the hook lets through. Mira therefore swallows a mapped key's press,
lets its release through, and reads here which device sent that release.

Volume and media keys come from a device's "consumer control" part, and Windows
turns them into keys with no device named. The reports of that part are read
here too, so a volume key can still be told to come from the presenter.
"""

from __future__ import annotations

import ctypes
import time
from collections.abc import Callable
from ctypes import wintypes as w

from . import win
from .i18n import tr

user32, kernel32 = win.user32, win.kernel32
user32.RegisterRawInputDevices.argtypes = [ctypes.c_void_p, w.UINT, w.UINT]
user32.GetRawInputData.argtypes = [w.HANDLE, w.UINT, ctypes.c_void_p, ctypes.POINTER(w.UINT), w.UINT]
user32.GetRawInputData.restype = w.UINT
user32.GetRawInputDeviceInfoW.argtypes = [w.HANDLE, w.UINT, ctypes.c_void_p, ctypes.POINTER(w.UINT)]
user32.GetRawInputDeviceInfoW.restype = w.UINT

WM_INPUT = 0x00FF
RID_INPUT = 0x10000003
RIDI_DEVICENAME = 0x20000007
RIDEV_INPUTSINK = 0x00000100
RIDEV_REMOVE = 0x00000001
RIM_TYPEKEYBOARD, RIM_TYPEHID = 1, 2
KEYBOARD = (0x01, 0x06)  # generic desktop / keyboard
CONSUMER = (0x0C, 0x01)  # consumer control: volume and media keys
RI_KEY_BREAK = 1
HWND_MESSAGE = -3


class _RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [("usUsagePage", w.USHORT), ("usUsage", w.USHORT), ("dwFlags", w.DWORD), ("hwndTarget", w.HWND)]


class _RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", w.DWORD), ("dwSize", w.DWORD), ("hDevice", w.HANDLE), ("wParam", w.WPARAM)]


class _RAWKEYBOARD(ctypes.Structure):
    _fields_ = [("MakeCode", w.USHORT), ("Flags", w.USHORT), ("Reserved", w.USHORT), ("VKey", w.USHORT),
                ("Message", w.UINT), ("ExtraInformation", w.ULONG)]


class _RAWHID(ctypes.Structure):
    _fields_ = [("dwSizeHid", w.DWORD), ("dwCount", w.DWORD)]


class RawKeys:
    """Calls on_key(vk, up, device) for every key from every keyboard, even when another app has focus.

    device is the device path, e.g. "\\\\?\\HID#VID_1EA7&PID_1066&MI_00#...", or "" for keys a
    program typed (SendInput). Keys reach on_key only through the thread's message loop.
    """

    def __init__(self, on_key: Callable[[int, bool, str], None]):
        self.on_key = on_key
        self._names: dict[int, str] = {}
        self._proc = win.WNDPROC(self._wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        cls = self._cls = f"MiradaRawKeys{id(self):x}"
        wc = win._WNDCLASSW(lpfnWndProc=self._proc, hInstance=hinst, lpszClassName=cls)
        user32.RegisterClassW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(0, cls, "mira keys", 0, 0, 0, 0, 0, w.HWND(HWND_MESSAGE), None, hinst, None)
        if not self.hwnd:
            error = ctypes.get_last_error()
            raise OSError(tr(f"no se puede crear la ventana de Raw Input (error {error})",
                             f"cannot create the Raw Input window (error {error})"))
        self._registered: list[tuple[int, int]] = []
        if not self._register(KEYBOARD):
            error = ctypes.get_last_error()
            raise OSError(tr(f"no se puede escuchar Raw Input (error {error})",
                             f"cannot listen to Raw Input (error {error})"))
        self._register(CONSUMER)  # without it, volume keys simply stay volume keys
        # Consumer control reports per device: when the last one came, the last with a key down,
        # and whether a key is down now.
        self.consumer: dict[str, tuple[float, float, bool]] = {}

    def _register(self, usage: tuple[int, int]) -> bool:
        dev = _RAWINPUTDEVICE(usage[0], usage[1], RIDEV_INPUTSINK, self.hwnd)
        ok = bool(user32.RegisterRawInputDevices(ctypes.byref(dev), 1, ctypes.sizeof(dev)))
        if ok:
            self._registered.append(usage)
        return ok

    def close(self) -> None:
        """Stop listening and destroy the window. Without this, Windows keeps sending keys to a window
        whose code Python has freed, and the program crashes on the next key (seen: after an Enter)."""
        if self.hwnd:
            for page, usage in self._registered:
                stop = _RAWINPUTDEVICE(page, usage, RIDEV_REMOVE, None)
                user32.RegisterRawInputDevices(ctypes.byref(stop), 1, ctypes.sizeof(stop))
            self._registered = []
            user32.DestroyWindow(self.hwnd)
            user32.UnregisterClassW(self._cls, kernel32.GetModuleHandleW(None))
            self.hwnd = None

    def device_name(self, handle: int | None) -> str:
        if not handle:
            return ""
        if handle not in self._names:
            size = w.UINT(0)
            user32.GetRawInputDeviceInfoW(handle, RIDI_DEVICENAME, None, ctypes.byref(size))
            buf = ctypes.create_unicode_buffer(size.value + 1)
            user32.GetRawInputDeviceInfoW(handle, RIDI_DEVICENAME, buf, ctypes.byref(size))
            self._names[handle] = buf.value
        return self._names[handle]

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_INPUT:
            self._read(lparam)
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _read(self, handle) -> None:
        header = ctypes.sizeof(_RAWINPUTHEADER)
        size = w.UINT(0)
        user32.GetRawInputData(handle, RID_INPUT, None, ctypes.byref(size), header)
        if size.value < header + ctypes.sizeof(_RAWHID):
            return
        buf = ctypes.create_string_buffer(size.value)
        if user32.GetRawInputData(handle, RID_INPUT, buf, ctypes.byref(size), header) != size.value:
            return
        h = _RAWINPUTHEADER.from_buffer(buf)
        if h.dwType == RIM_TYPEHID:
            hid = _RAWHID.from_buffer(buf, header)
            start = header + ctypes.sizeof(_RAWHID)
            data = buf.raw[start:start + hid.dwSizeHid * hid.dwCount]
            reports = [data[i:i + hid.dwSizeHid] for i in range(0, len(data), hid.dwSizeHid or 1)]
            # Byte 0 is the report's number; any other byte set means a key is down.
            self.on_consumer(self.device_name(h.hDevice), any(any(r[1:]) for r in reports))
            return
        if h.dwType != RIM_TYPEKEYBOARD or size.value < header + ctypes.sizeof(_RAWKEYBOARD):
            return
        k = _RAWKEYBOARD.from_buffer(buf, header)
        if k.VKey in (0, 0xFF):  # fake keys some keyboards send around real ones
            return
        self.on_key(k.VKey, bool(k.Flags & RI_KEY_BREAK), self.device_name(h.hDevice))

    def on_consumer(self, device: str, down: bool, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        _, last_down, _ = self.consumer.get(device, (0.0, 0.0, False))
        self.consumer[device] = (now, now if down else last_down, down)

    def consumer_from(self, ids: str, since: float) -> bool:
        """A device matching ids pressed a volume or media key at or after `since`, or holds one now."""
        return any(is_device(dev, ids) and (held or last_down >= since)
                   for dev, (_, last_down, held) in self.consumer.items())

    def consumer_held(self, ids: str) -> bool:
        return any(is_device(dev, ids) and held for dev, (_, _, held) in self.consumer.items())


def is_device(device: str, ids: str) -> bool:
    """True when the device path contains this id, e.g. "VID_1EA7&PID_1066" (case ignored)."""
    return bool(ids) and ids.upper() in device.upper()


def short_id(device: str) -> str:
    """The vendor, product and part of a device path: "VID_1EA7&PID_1066&MI_01&Col02"."""
    parts = device.split("#")
    return parts[1] if len(parts) > 2 else (device or "no device")
