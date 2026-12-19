"""Turn the tracker's samples into a steady point: it moves when the eyes settle, not on every twitch.

The eyes rest on a spot (a fixation), then jump (a saccade). Between, the
tracker reports jitter, and around a blink it reports a dip as the eyelid
covers the pupil, then nothing, then a rise as it opens. This filter:

- inside a fixation, shows the average of its recent samples: still, not shaky;
- moves only once new samples have stayed together for `settle_s`: a real look
  somewhere else, not a twitch;
- at a blink, drops the samples just before it and ignores the ones just after,
  and holds the point for up to `hold_s` so the ring does not jump or vanish.
"""

from __future__ import annotations

from collections import deque

Sample = tuple[float, tuple[float, float] | None]  # (time in seconds, (x, y) in pixels or None when lost)


def _mean(pts) -> tuple[float, float]:
    n = len(pts)
    return sum(p[1] for p in pts) / n, sum(p[2] for p in pts) / n


def _spread(pts) -> float:
    cx, cy = _mean(pts)
    return max(((p[1] - cx) ** 2 + (p[2] - cy) ** 2) ** 0.5 for p in pts)


class FixationFilter:
    def __init__(self, radius_px: float = 50, settle_s: float = 0.08, hold_s: float = 0.5,
                 before_blink_s: float = 0.07, after_blink_s: float = 0.06, window: int = 8):
        self.radius = radius_px
        self.settle_s = settle_s
        self.hold_s = hold_s
        self.before_blink_s = before_blink_s
        self.after_blink_s = after_blink_s
        self.window = window
        self.reset()

    def reset(self) -> None:
        self.point: tuple[float, float] | None = None
        self._fix: deque = deque(maxlen=self.window)  # (t, x, y) of the current fixation
        self._new: list = []  # samples away from it that may become the next fixation
        self._lost_at: float | None = None
        self._back_at: float | None = None  # when samples returned after a loss

    def feed(self, t: float, xy: tuple[float, float] | None) -> None:
        if xy is None:
            if self._lost_at is None:
                self._lost_at = t
                # The samples just before a loss are the eyelid closing: they do not count.
                while self._fix and self._fix[-1][0] > t - self.before_blink_s and len(self._fix) > 1:
                    self._fix.pop()
                if self._fix:
                    self.point = _mean(self._fix)
            self._new.clear()
            return
        if self._lost_at is not None:
            self._lost_at = None
            self._back_at = t
        if self._back_at is not None and t - self._back_at < self.after_blink_s:
            return  # the eyelid still opening
        x, y = xy
        if self.point and ((x - self.point[0]) ** 2 + (y - self.point[1]) ** 2) ** 0.5 <= self.radius:
            self._fix.append((t, x, y))
            self.point = _mean(self._fix)
            self._new.clear()
            return
        self._new.append((t, x, y))
        while len(self._new) > 1 and _spread(self._new) > self.radius:
            self._new.pop(0)  # still moving: keep only the samples that agree
        if self._new[-1][0] - self._new[0][0] >= self.settle_s:
            self._fix = deque(self._new, maxlen=self.window)
            self.point = _mean(self._fix)
            self._new = []

    def current(self, now: float) -> tuple[float, float] | None:
        """The point to show, or None once the eyes have been lost longer than a blink."""
        if self._lost_at is not None and now - self._lost_at > self.hold_s:
            self.reset()
        return self.point
