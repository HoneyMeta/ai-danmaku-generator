"""Danmaku track layout shared by the ASS exporter, screenshots and previews.

Scroll comments (mode 1) enter at the right edge and leave at the left edge
after `scroll_dur` seconds. A lane accepts a new comment when the previous
one has fully entered the screen and the new one (possibly faster, because
longer text moves faster) cannot catch up with it before it leaves.
Top (mode 5) and bottom (mode 4) comments stay `fixed_dur` seconds."""

from __future__ import annotations

from dataclasses import dataclass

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


def layout(records: list[dict], W: float, H: float, font_px: float, *, scroll_dur: float = 8.0, fixed_dur: float = 4.0,
           area: float = 1.0, line_ratio: float = 1.22, gap_px: float = 18.0, overlap: str = "allow",
           time_key: str = "t") -> list[Placed]:
    line_h = font_px * line_ratio
    n_lanes = max(1, int((H * area) // line_h))
    n_fixed = max(1, int((H * 0.5) // line_h))
    scroll_last: list[tuple[float, float, float] | None] = [None] * n_lanes  # (start, width, speed)
    scroll_hist: list[list[tuple[float, float, float]]] = [[] for _ in range(n_lanes)]
    fixed_active: list[tuple[float, float, float, float, float]] = []  # (y, t0, t1, x0, x1)
    top_until = [-1e9] * n_fixed
    bottom_until = [-1e9] * n_fixed
    out: list[Placed] = []
    order = sorted(range(len(records)), key=lambda i: (records[i][time_key], i))

    def scroll_lanes_at(y: float) -> list[int]:
        return [k for k in range(n_lanes) if abs(k * line_h - y) < line_h * 0.9]

    def fixed_blocks(k: int, t: float, w: float, v: float) -> bool:
        y = k * line_h
        return any(abs(fy - y) < line_h * 0.9 and _crosses(t, w, v, W, x0, x1, f0, f1) for fy, f0, f1, x0, x1 in fixed_active)

    def scroll_hits(y: float, t: float, x0: float, x1: float) -> int:
        return sum(1 for k in scroll_lanes_at(y) for s0, w0, v0 in scroll_hist[k] if _crosses(s0, w0, v0, W, x0, x1, t, t + fixed_dur))

    for i in order:
        r = records[i]
        t = float(r[time_key])
        size_scale = (r.get("size", 25) or 25) / 25.0
        fpx = font_px * size_scale
        w = text_width(r["text"]) * fpx + 4
        mode = int(r.get("mode", 1))
        fixed_active = [f for f in fixed_active if f[2] > t]
        for k in range(n_lanes):
            scroll_hist[k] = [s for s in scroll_hist[k] if s[0] + scroll_dur > t]
        if mode in (4, 5):
            lanes = top_until if mode == 5 else bottom_until
            x0, x1 = (W - w) / 2, (W + w) / 2

            def lane_y(k: int) -> float:
                return k * line_h if mode == 5 else H - (k + 1) * line_h

            free = [k for k, until in enumerate(lanes) if until <= t]
            # the free fixed lane that the fewest scrolling comments will cross (ideally none)
            chosen = min(free, key=lambda k: (scroll_hits(lane_y(k), t, x0, x1), k)) if free else None
            if chosen is not None and overlap == "drop" and scroll_hits(lane_y(chosen), t, x0, x1):
                chosen = None  # like a player's 防遮挡: a comment that can't be read cleanly is not shown
            ov = chosen is None
            if ov:
                if overlap == "drop":
                    continue
                chosen = min(range(len(lanes)), key=lambda k: lanes[k])
            lanes[chosen] = t + fixed_dur
            y = lane_y(chosen)
            fixed_active.append((y, t, t + fixed_dur, x0, x1))
            out.append(Placed(i, t, t + fixed_dur, chosen, mode, w, y, fpx, ov))
            continue
        v = (W + w) / scroll_dur
        chosen = None
        best_k, best_wait = 0, 1e18
        for k in range(n_lanes):
            if fixed_active and fixed_blocks(k, t, w, v):
                continue
            last = scroll_last[k]
            if last is None:
                chosen = k
                break
            s0, w0, v0 = last
            enter_ok = s0 + (w0 + gap_px) / v0
            catch_ok = s0 + scroll_dur - W / v
            ready = max(enter_ok, catch_ok)
            if ready <= t:
                chosen = k
                break
            if ready < best_wait:
                best_k, best_wait = k, ready
        ov = chosen is None
        if ov:
            if overlap == "drop":
                continue
            chosen = best_k
        scroll_last[chosen] = (t, w, v)
        scroll_hist[chosen].append((t, w, v))
        out.append(Placed(i, t, t + scroll_dur, chosen, 1, w, chosen * line_h, fpx, ov))
    out.sort(key=lambda p: p.start)
    return out


def active_at(placed: list[Placed], t: float) -> list[Placed]:
    return [p for p in placed if p.start <= t <= p.end]
