"""Danmaku track layout shared by the ASS exporter, screenshots and previews.

Scroll comments (mode 1) enter at the right edge and leave at the left edge
after `scroll_dur` seconds. A lane accepts a new comment when the previous
one has fully entered the screen and the new one (possibly faster, because
longer text moves faster) cannot catch up with it before it leaves.
Top (mode 5) and bottom (mode 4) comments stay `fixed_dur` seconds."""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from typing import Callable

from .util import text_width


@dataclass
class Placed:
    idx: int          # index into the records list
    start: float
    end: float
    lane: int
    mode: int
    width: float      # px
    y: float          # px, top of the line
    font_px: float
    overlap: bool = False

    def x_at(self, t: float, W: float) -> float:
        if self.mode == 1:
            v = (W + self.width) / (self.end - self.start)
            return W - v * (t - self.start)
        return (W - self.width) / 2

    def active(self, t: float) -> bool:
        return self.start <= t <= self.end


def _crosses(ts: float, w: float, v: float, W: float, a: float, b: float, t0: float, t1: float) -> bool:
    """Does a scroll comment entering at `ts` (width w, speed v) pass over the
    x-range [a, b] at some moment inside [t0, t1]?"""
    enter = ts + (W - b) / v      # its left edge reaches b
    leave = ts + (W + w - a) / v  # its right edge passes a
    return enter < t1 and leave > t0


def _real_first(record: dict) -> bool:
    return record.get("source") == "existing"


def layout(records: list[dict], W: float, H: float, font_px: float, *, scroll_dur: float = 8.0, fixed_dur: float = 4.0,
           area: float = 1.0, line_ratio: float = 1.22, gap_px: float = 18.0, overlap: str = "allow",
           time_key: str = "t", first: Callable[[dict], bool] | None = _real_first,
           width: Callable[[str], float] = text_width) -> list[Placed]:
    """Place every comment in a lane. Records for which `first(record)` is true
    (by default real comments from a gap-fill) are placed before all others,
    so generated comments only take the room real ones leave free and never
    push a real comment off screen. `width`: of a text in em (Lang.width)."""
    line_h = font_px * line_ratio
    n_lanes = max(1, int((H * area) // line_h))
    n_fixed = max(1, int((H * 0.5) // line_h))
    scroll: list[list[tuple[float, float, float]]] = [[] for _ in range(n_lanes)]  # per lane, by start: (start, width, speed)
    scroll_starts: list[list[float]] = [[] for _ in range(n_lanes)]
    fixed_lanes = {5: [[] for _ in range(n_fixed)], 4: [[] for _ in range(n_fixed)]}  # per lane: sorted starts (each lasts fixed_dur)
    fixed_all: list[tuple[float, float, float, float, float]] = []  # by start: (t0, t1, y, x0, x1)
    fixed_starts: list[float] = []
    out: list[Placed] = []

    def scroll_lanes_at(y: float) -> list[int]:
        return [k for k in range(n_lanes) if abs(k * line_h - y) < line_h * 0.9]

    def scroll_between(k: int, lo: float, hi: float) -> list[tuple[float, float, float]]:
        st = scroll_starts[k]
        return scroll[k][bisect.bisect_right(st, lo):bisect.bisect_left(st, hi)]

    def follow_at(a: tuple[float, float, float], v: float) -> float:
        """Earliest start for a comment with speed v behind scroll comment a in the same lane:
        a has fully entered (plus a gap), and the follower can't catch it before it leaves."""
        s0, w0, v0 = a
        return max(s0 + (w0 + gap_px) / v0, s0 + scroll_dur - W / v)

    def lane_wait(k: int, t: float, w: float, v: float) -> float:
        """t if lane k takes the comment now, else when it could (inf: a later comment is in the way).

        A lane's comments never catch each other, and "B can follow A" is
        transitive, so the nearest neighbour on each side is all that needs checking."""
        st = scroll_starts[k]
        j = bisect.bisect_right(st, t)
        ready = follow_at(scroll[k][j - 1], v) if j else t
        if j < len(st) and st[j] < follow_at((t, w, v), scroll[k][j][2]):
            return float("inf")
        return max(ready, t)

    def fixed_near(t: float) -> list[tuple[float, float, float, float, float]]:
        a = bisect.bisect_right(fixed_starts, t - fixed_dur)
        b = bisect.bisect_left(fixed_starts, t + scroll_dur)
        return fixed_all[a:b]

    def fixed_blocks(near: list, k: int, t: float, w: float, v: float) -> bool:
        y = k * line_h
        return any(abs(fy - y) < line_h * 0.9 and _crosses(t, w, v, W, x0, x1, f0, f1) for f0, f1, fy, x0, x1 in near)

    def scroll_hits(y: float, t: float, x0: float, x1: float) -> int:
        return sum(1 for k in scroll_lanes_at(y) for s0, w0, v0 in scroll_between(k, t - scroll_dur, t + fixed_dur)
                   if _crosses(s0, w0, v0, W, x0, x1, t, t + fixed_dur))

    def place(i: int) -> None:
        r = records[i]
        t = float(r[time_key])
        size_scale = (r.get("size", 25) or 25) / 25.0
        fpx = font_px * size_scale
        w = width(r["text"]) * fpx + 4
        mode = int(r.get("mode", 1))
        if mode in (4, 5):
            lanes = fixed_lanes[mode]
            x0, x1 = (W - w) / 2, (W + w) / 2

            def lane_y(k: int) -> float:
                return k * line_h if mode == 5 else H - (k + 1) * line_h

            def busy_until(k: int) -> float:
                st = lanes[k]
                hit = st[bisect.bisect_right(st, t - fixed_dur):bisect.bisect_left(st, t + fixed_dur)]
                return hit[-1] + fixed_dur if hit else -1e9

            free = [k for k in range(n_fixed) if busy_until(k) <= -1e8]
            # the free fixed lane that the fewest scrolling comments will cross (ideally none)
            chosen = min(free, key=lambda k: (scroll_hits(lane_y(k), t, x0, x1), k)) if free else None
            if chosen is not None and overlap == "drop" and scroll_hits(lane_y(chosen), t, x0, x1):
                chosen = None  # like a player's 防遮挡: a comment that can't be read cleanly is not shown
            ov = chosen is None
            if ov:
                if overlap == "drop":
                    return
                chosen = min(range(n_fixed), key=busy_until)
            bisect.insort(lanes[chosen], t)
            y = lane_y(chosen)
            j = bisect.bisect_right(fixed_starts, t)
            fixed_starts.insert(j, t)
            fixed_all.insert(j, (t, t + fixed_dur, y, x0, x1))
            out.append(Placed(i, t, t + fixed_dur, chosen, mode, w, y, fpx, ov))
            return
        v = (W + w) / scroll_dur
        chosen = None
        best_k, best_wait = 0, float("inf")
        near = fixed_near(t) if fixed_all else []
        for k in range(n_lanes):
            if near and fixed_blocks(near, k, t, w, v):
                continue
            ready = lane_wait(k, t, w, v)
            if ready <= t:
                chosen = k
                break
            if ready < best_wait:
                best_k, best_wait = k, ready
        ov = chosen is None
        if ov:
            if overlap == "drop":
                return
            chosen = best_k
        j = bisect.bisect_right(scroll_starts[chosen], t)
        scroll_starts[chosen].insert(j, t)
        scroll[chosen].insert(j, (t, w, v))
        out.append(Placed(i, t, t + scroll_dur, chosen, 1, w, chosen * line_h, fpx, ov))

    order = sorted(range(len(records)), key=lambda i: (records[i][time_key], i))
    if first is not None:
        front = [i for i in order if first(records[i])]
        if front:
            taken = set(front)
            order = front + [i for i in order if i not in taken]
    for i in order:
        place(i)
    out.sort(key=lambda p: (p.start, p.idx))
    return out


def active_at(placed: list[Placed], t: float) -> list[Placed]:
    return [p for p in placed if p.start <= t <= p.end]
