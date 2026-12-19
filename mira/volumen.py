"""The presenter's volume keys as a scroll wheel: a tap scrolls a little, held they keep scrolling
(fast from the start, smoothly), and a double tap goes to the top or the bottom.

The Baseus says a key is held in one of two ways, and both are read here: its volume report stays
down (and Windows repeats the key), or it sends taps one after another. So a double tap waits
CONFIRM_S for a third press before it jumps: a third one means the key is held.
"""

from __future__ import annotations

from dataclasses import dataclass

NOTCH = 120  # wheel units in one notch of a mouse wheel
TAP_NOTCHES = 3  # one tap: as Mira always scrolled
DOUBLE_S = 0.4  # a second tap this soon after the first goes to the top or the bottom...
CONFIRM_S = 0.3  # ...once no third press follows this soon
HOLD_S = 0.3  # a press held this long keeps scrolling
PULSE_GAP_S = 0.3  # presses this close together are one key held (a presenter that repeats taps)
SPEED_NPS = 20  # notches per second while held, from the start (mira.toml scroll_speed)
MIN_SPEED, MAX_SPEED = 5, 60
MIN_DELTA = 30  # wheel units per event: a quarter notch, small enough to look smooth
# A double tap asks the page itself to go to its top or bottom (snap.page_end, like dragging its
# scroll bar to the end): one big turn of the wheel only went part of the way in Brave. If nothing
# there answers, the wheel turns this many times instead, a little apart so none get merged.
BURST_TURNS, BURST_NOTCHES, BURST_GAP_S = 15, 10, 0.03


@dataclass(frozen=True)
class Scroll:
    delta: int  # wheel units, up when positive
    tap: bool = False  # a tap's scroll: it goes to what you look at


@dataclass(frozen=True)
class Jump:
    up: bool  # to the top (or the bottom)


class Scroller:
    """press() on each new press of a volume key from the presenter; tick() every TICK_MS with
    whether its volume report is still down. Both return what to scroll now."""

    def __init__(self, speed: float = SPEED_NPS):
        self.speed = speed
        self.up = True
        self.taps = 0  # presses in this gesture so far
        self.last_press: float | None = None
        self.second: float | None = None  # a double tap's second press, waiting for CONFIRM_S
        self.holding_since: float | None = None
        self._carry = 0.0
        self._last_tick: float | None = None

    @property
    def holding(self) -> bool:
        return self.holding_since is not None

    def press(self, now: float, up: bool) -> list[Scroll | Jump]:
        same = up == self.up and self.last_press is not None
        if self.holding and same and now - self.last_press <= PULSE_GAP_S:
            self.last_press = now  # a presenter repeating a held key as taps
            return []
        self.holding_since = None
        if self.second is not None and same:
            self.second, self.last_press = None, now
            self._hold(now)  # a third press right after a double tap: the key is held
            return []
        if same and self.taps == 1 and now - self.last_press <= DOUBLE_S:
            self.second, self.last_press, self.taps = now, now, 2
            return []
        self.up, self.last_press, self.taps, self.second = up, now, 1, None
        return [Scroll(self._signed(TAP_NOTCHES * NOTCH), tap=True)]

    def tick(self, now: float, held: bool) -> list[Scroll | Jump]:
        dt = 0.0 if self._last_tick is None else min(now - self._last_tick, 0.1)
        self._last_tick = now
        if self.second is not None:
            if held and now - self.second >= HOLD_S:
                self.second = None
                self._hold(now)  # tapped, then held: keep scrolling
            elif not held and now - self.second >= CONFIRM_S:
                self.second, self.taps, self.last_press = None, 0, None
                return [Jump(self.up)]
        elif not self.holding and self.taps == 1 and held and now - self.last_press >= HOLD_S:
            self._hold(now)
        if not self.holding:
            return []
        if not held and now - self.last_press > PULSE_GAP_S:
            self.holding_since, self.taps, self._carry = None, 0, 0.0  # let go
            return []
        self._carry += self.speed * NOTCH * dt
        if self._carry < MIN_DELTA:
            return []
        delta = int(self._carry)
        self._carry -= delta
        return [Scroll(self._signed(delta))]

    def _hold(self, now: float) -> None:
        self.holding_since, self._carry = now, 0.0

    def _signed(self, delta: int) -> int:
        return delta if self.up else -delta
