"""Monitors in Windows' virtual desktop, and which one the eye tracker is mounted on."""

from __future__ import annotations

import ctypes
import subprocess
from ctypes import wintypes as w
from dataclasses import dataclass

from .i18n import tr


@dataclass(frozen=True)
class Screen:
    device: str  # \\.\DISPLAY2
    left: int
    top: int
    width: int
    height: int
    primary: bool
    model: str  # EDID maker + product code, e.g. LEN61A6
    size_mm: tuple[int, int] | None  # as mounted (swapped for a portrait screen)

    @property
    def name(self) -> str:
        return self.device.replace("\\\\.\\", "")

    def to_pixels(self, nx: float, ny: float) -> tuple[int, int]:
        """0..1 on this screen -> virtual desktop pixels, kept on the screen."""
        x = self.left + min(max(nx, 0.0), 1.0) * (self.width - 1)
        y = self.top + min(max(ny, 0.0), 1.0) * (self.height - 1)
        return round(x), round(y)


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD),
                ("szDevice", w.WCHAR * 32)]


class _DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("DeviceName", w.WCHAR * 32), ("DeviceString", w.WCHAR * 128),
                ("StateFlags", w.DWORD), ("DeviceID", w.WCHAR * 128), ("DeviceKey", w.WCHAR * 128)]


def make_dpi_aware() -> None:
    """Per-monitor v2: every coordinate below is a physical pixel."""
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


def _physical_sizes() -> dict[str, tuple[int, int]]:
    """EDID image size per model code, in mm (landscape), from WMI."""
    cmd = (
        "Get-CimInstance -Namespace root\\wmi -ClassName WmiMonitorBasicDisplayParams | "
        "ForEach-Object { $_.InstanceName + '|' + $_.MaxHorizontalImageSize + '|' + $_.MaxVerticalImageSize }"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=15
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    sizes = {}
    for line in out.splitlines():
        parts = line.strip().split("|")
        if len(parts) == 3 and "\\" in parts[0]:
            model = parts[0].split("\\")[1]
            sizes[model] = (int(parts[1]) * 10, int(parts[2]) * 10)
    return sizes


def list_screens() -> list[Screen]:
    user32 = ctypes.windll.user32
    sizes = _physical_sizes()
    found: list[Screen] = []

    def cb(hmon, _hdc, _rc, _lp):
        mi = _MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(mi)
        user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
        dd = _DISPLAY_DEVICEW()
        dd.cb = ctypes.sizeof(dd)
        user32.EnumDisplayDevicesW(mi.szDevice, 0, ctypes.byref(dd), 0)
        model = dd.DeviceID.split("\\")[1] if "\\" in dd.DeviceID else ""
        r = mi.rcMonitor
        width, height = r.right - r.left, r.bottom - r.top
        size = sizes.get(model)
        if size and height > width:
            size = (size[1], size[0])
        found.append(Screen(mi.szDevice, r.left, r.top, width, height, bool(mi.dwFlags & 1), model, size))
        return True

    proc = ctypes.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC, ctypes.POINTER(w.RECT), w.LPARAM)
    user32.EnumDisplayMonitors(None, None, proc(cb), 0)
    return found


def pick_tracker_screen(
    screens: list[Screen], wanted: str, area_mm: tuple[float, float] | None
) -> tuple[Screen, str]:
    """The screen the tracker sits on: named in the config, else the one whose size and
    orientation match the display area set up in Tobii Experience. Returns (screen, why)."""
    if wanted and wanted.lower() != "auto":
        for s in screens:
            if s.name.lower() == wanted.lower():
                return s, tr(f"{s.name}, según los ajustes", f"{s.name} from the config")
        names = ", ".join(s.name for s in screens)
        raise ValueError(tr(f"no hay una pantalla llamada {wanted}; pantallas: {names}",
                            f"no screen named {wanted}; screens: {names}"))
    if area_mm is None:
        raise ValueError(tr(
            "Tobii todavía no tiene una pantalla configurada: en Tobii Experience, configura la pantalla donde "
            "está montado el rastreador y calibra, o pon la pantalla en mira.toml (screen = \"DISPLAY2\")",
            "Tobii has no screen set up yet: in Tobii Experience, set up the display the tracker is "
            "mounted on and calibrate, or name the screen in mira.toml (screen = \"DISPLAY2\")"
        ))
    aw, ah = area_mm
    candidates = [s for s in screens if s.size_mm]
    if not candidates:
        raise ValueError(tr("no se pueden leer los tamaños físicos de las pantallas; pon la pantalla en mira.toml",
                            "cannot read the screens' physical sizes; name the screen in mira.toml"))

    def miss(s: Screen) -> float:
        sw, sh = s.size_mm  # type: ignore[misc]
        return abs(sw - aw) / aw + abs(sh - ah) / ah

    best = min(candidates, key=miss)
    ties = [s for s in candidates if abs(miss(s) - miss(best)) < 1e-6]
    if len(ties) > 1:
        names = ", ".join(s.name for s in ties)
        raise ValueError(tr(f"las pantallas {names} se parecen igual a la de Tobii; pon una en mira.toml",
                            f"screens {names} match Tobii's display equally; name one in mira.toml"))
    return best, tr(f"{best.name}: coincide con el área de pantalla de Tobii, {aw:.0f}x{ah:.0f} mm",
                    f"{best.name}: matches Tobii's display area {aw:.0f}x{ah:.0f} mm")
