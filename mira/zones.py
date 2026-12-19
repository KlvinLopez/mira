"""Help zones: the corners and edges of a screen where aiming with your eyes is hardest.

Tobii's calibration dots go from 8 % to 92 % of a screen's width and from 10 % to 90 % of its
height: the strip along each edge is never measured, and that is where a browser keeps its back,
reload and close buttons. In a help zone the ring shows even with ring = "click" or "aiming", over
the button a click would hit, so you can correct your look before you press. Pure geometry:
nothing is stored.
"""

from __future__ import annotations

from .i18n import tr

NAMES = ("top-left", "top-right", "bottom-left", "bottom-right", "top", "bottom", "left", "right")
DEFAULT_PX = 160  # a corner zone is a square this big; an edge zone a strip this wide
MAX_PX = 600


def problem(names: object, px: object) -> str | None:
    """What is wrong with ring_zones / ring_zone_px in mira.toml; None when they are fine."""
    if not isinstance(names, list) or not all(isinstance(n, str) and n in NAMES for n in names):
        options = ", ".join(map(repr, NAMES))
        return tr(f"ring_zones = {names!r}; usa una lista de {options}, o [] para ninguna",
                  f"ring_zones = {names!r}; use a list of {options}, or [] for none")
    if isinstance(px, bool) or not isinstance(px, int) or not 1 <= px <= MAX_PX:
        return tr(f"ring_zone_px = {px!r}; usa un número entero de píxeles, de 1 a {MAX_PX}",
                  f"ring_zone_px = {px!r}; use a whole number of pixels from 1 to {MAX_PX}")
    return None


def inside(x: int, y: int, screen, names, px: int) -> bool:
    """Whether (x, y) on this screen (left, top, width, height) is in one of the named zones."""
    left = x - screen.left < px
    right = screen.left + screen.width - x <= px
    top = y - screen.top < px
    bottom = screen.top + screen.height - y <= px
    near = {"top-left": top and left, "top-right": top and right, "bottom-left": bottom and left,
            "bottom-right": bottom and right, "top": top, "bottom": bottom, "left": left, "right": right}
    return any(near[n] for n in names)
