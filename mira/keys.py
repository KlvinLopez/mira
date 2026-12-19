"""Key names for mira.toml <-> Windows virtual-key codes (only the keys presenters and remotes send)."""

from __future__ import annotations

from .i18n import tr

VK = {
    "Backspace": 0x08, "Tab": 0x09, "Enter": 0x0D, "Escape": 0x1B, "Space": 0x20,
    "PageUp": 0x21, "PageDown": 0x22, "End": 0x23, "Home": 0x24,
    "Left": 0x25, "Up": 0x26, "Right": 0x27, "Down": 0x28,
    "LWin": 0x5B, "RWin": 0x5C, "Apps": 0x5D,
    "B": 0x42, "W": 0x57, "Period": 0xBE,
    "F5": 0x74, "F11": 0x7A,
    "BrowserBack": 0xA6, "BrowserForward": 0xA7, "BrowserHome": 0xAC,
    "VolumeMute": 0xAD, "VolumeDown": 0xAE, "VolumeUp": 0xAF,
    "MediaNext": 0xB0, "MediaPrev": 0xB1, "MediaStop": 0xB2, "MediaPlayPause": 0xB3,
    "Shift": 0x10, "Ctrl": 0x11, "Alt": 0x12, "LShift": 0xA0, "RShift": 0xA1,
    "LCtrl": 0xA2, "RCtrl": 0xA3, "LAlt": 0xA4, "RAlt": 0xA5,
}
NAMES = {code: name for name, code in VK.items()}
NAMES.update({0x70 + i: f"F{i + 1}" for i in range(24)})


def parse(name: str) -> int:
    """'PageDown', 'F5' or '0x22'."""
    if name.lower().startswith("0x"):
        return int(name, 16)
    if name.upper().startswith("F") and name[1:].isdigit():
        return 0x6F + int(name[1:])
    for known, code in VK.items():
        if known.lower() == name.lower():
            return code
    raise ValueError(tr(f"tecla desconocida {name!r}; usa un nombre como PageDown o un código como 0x22",
                        f"unknown key {name!r}; use a name like PageDown or a code like 0x22"))


def name(code: int) -> str:
    return NAMES.get(code, f"0x{code:02X}")
