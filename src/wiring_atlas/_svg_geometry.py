"""Geometry specific to drawing and labeling an already routed diagram."""

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

Point = tuple[float, float]
Path = tuple[Point, ...]
Rect = tuple[float, float, float, float]


def number(value: float) -> str:
    return str(int(value)) if value == int(value) else str(value)


def _xy(p: Point) -> str:
    return f"{number(p[0])} {number(p[1])}"


@dataclass(frozen=True)
class Trace:
    kind: str
    key: str
    points: Path
    width: float


def _jump_spans(radii: dict[float, float], lo: float, hi: float, jacket: bool):
    """Fit upward arches to a horizontal run, spanning close crossings together on jackets."""
    groups: list[list[float]] = []
    for x in sorted(radii):
        if jacket and groups and x - radii[x] < groups[-1][-1] + radii[groups[-1][-1]]:
            groups[-1].append(x)
        else:
            groups.append([x])
    for i, group in enumerate(groups):
        first, last = group[0], group[-1]
        left_room = first - lo if i == 0 else (first - groups[i - 1][-1]) / 2
        right_room = hi - last if i + 1 == len(groups) else (groups[i + 1][0] - last) / 2
        if jacket:
            # Preserve the visible opening even if a bend limits one shoulder.
            left = first - min(radii[first], 0.9 * left_room)
            right = last + min(radii[last], 0.9 * right_room)
            # Limit the rise when a single jacket bridges a wide bank of wires.
            height = min((right - left) / 2, 1.5 * max(radii[x] for x in group))
        else:
            height = min(radii[first], 0.9 * left_room, 0.9 * right_room)
            left, right = first - height, first + height
        yield left, right, height, group


class Crossings:
    """Index the vertical runs once; hops are decorative and never change the layout."""

    def __init__(self, traces: list[Trace]) -> None:
        runs = [
            (x, min(y, ny), max(y, ny), i, trace.width)
            for i, trace in enumerate(traces)
            for (x, y), (nx, ny) in pairwise(trace.points)
            if x == nx and y != ny
        ]
        # A port continuation and its trunk belong to one physical jacket.
        self.owners = [
            ("cable", trace.key) if trace.kind in ("cable", "port-lead") else ("wire", index)
            for index, trace in enumerate(traces)
        ]
        self.runs = sorted(runs)
        self.xs = [r[0] for r in self.runs]
        self.hidden_by: dict[int, list[tuple[str, float]]] = {}
        self.hop_bounds: list[list[Rect]] = [[] for _ in traces]

    def path(self, trace: Trace, index: int) -> str:
        points = trace.points
        jacket = trace.kind in ("cable", "port-lead")
        ink_radius = trace.width / 2 + 1
        pieces = [f"M {_xy(points[0])}"]
        for (x0, y0), (x1, y1) in pairwise(points):
            if y0 != y1 or x0 == x1:
                pieces.append(f"L {number(x1)} {number(y1)}")
                continue
            lo, hi = sorted((x0, x1))
            at: dict[float, float] = {}
            under: dict[float, set[int]] = {}
            for x, ymin, ymax, owner, width in self.runs[
                bisect_right(self.xs, lo) : bisect_left(self.xs, hi)
            ]:
                if self.owners[owner] != self.owners[index] and ymin < y0 < ymax:
                    radius = 5 + (width + trace.width) / 2
                    if jacket:
                        radius = max(radius, 3 * ink_radius)
                    at[x] = max(at.get(x, 0), radius)
                    under.setdefault(x, set()).add(owner)
            # SVG flips sweep direction when the polyline is traversed right-to-left.
            forward = x1 > x0
            spans = list(_jump_spans(at, lo, hi, jacket))
            for left, right, height, group in spans if forward else reversed(spans):
                rx = (right - left) / 2 if jacket else height
                radii = f"{number(rx)} {number(height)}"
                start, end = (left, right) if forward else (right, left)
                pieces.append(f"H {number(start)}")
                pieces.append(f"A {radii} 0 0 {int(forward)} {number(end)} {number(y0)}")
                mask_arc = (
                    f"M {number(left)} {number(y0)} A {radii} 0 0 1 {number(right)} {number(y0)}"
                )
                mask_width = trace.width + (6 if jacket else 1)
                for owner in set().union(*(under[x] for x in group)):
                    self.hidden_by.setdefault(owner, []).append((mask_arc, mask_width))
                self.hop_bounds[index].append(
                    (
                        left - ink_radius,
                        y0 - height - ink_radius,
                        right + ink_radius,
                        y0 + ink_radius,
                    )
                )
            pieces.append(f"H {number(x1)}")
        return " ".join(pieces)


def overlap(a: Rect, b: Rect) -> float:
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _label_centers(
    start: float, end: float, inset: float, *, near_start: bool = False
) -> tuple[float, ...]:
    """Keep the label on the exposed run and try nearby clear space on either side."""
    middle = (start + end) / 2
    if abs(end - start) <= 2 * inset:
        return (middle,)
    sign = 1 if end > start else -1
    first, last = start + sign * inset, end - sign * inset
    preferred = first + sign * min(7, abs(middle - first)) if near_start else middle
    return tuple(
        dict.fromkeys((preferred, middle, (first + middle) / 2, (last + middle) / 2, first, last))
    )


def _free_edge(
    obstacles: list[Rect],
    span: tuple[float, float],
    edge: float,
    depth: float,
    *,
    axis: int,
    side: int,
) -> float:
    """Find space for the full label by sweeping outwards along its leader."""
    transverse = 1 - axis
    lo, hi = span
    intervals = []
    for box in obstacles:
        if box[transverse] < hi and lo < box[transverse + 2]:
            a, b = box[axis], box[axis + 2]
            intervals.append((a, b) if side > 0 else (-b, -a))
    edge *= side
    for near, far in sorted(intervals):
        if near >= edge + depth:
            break
        if far > edge:
            edge = far + 1
    return side * edge


class Labels:
    """Pick horizontal text positions that avoid symbols, routes, and prior labels."""

    def __init__(self, boxes: list[Rect], traces: list[Trace]) -> None:
        self.occupied = list(boxes)
        self.routes: list[Rect] = []
        self.leader: tuple[Point, Point] | None = None
        for trace in traces:
            pad = trace.width / 2 + 1
            for (x, y), (ex, ey) in pairwise(trace.points):
                self.routes.append(
                    (min(x, ex) - pad, min(y, ey) - pad, max(x, ex) + pad, max(y, ey) + pad)
                )

    def _callout(self, segments: list[tuple[Point, Point]], width: float, stroke: float):
        """Find the nearest clear caption reachable from an exposed run."""
        obstacles = self.occupied + self.routes
        half = width / 2 + 2
        touch = stroke / 2 + 2
        offset = touch + 10
        best = None
        best_score = (True, float("inf"))
        for (x, y), (ex, ey) in segments:
            horizontal = y == ey
            start, end = (x, ex) if horizontal else (y, ey)
            for along in _label_centers(start, end, 6):
                for side in (-1, 1):
                    for align in (0, -1, 1):
                        if horizontal:
                            cx = along + align * (half - 4)
                            span = (cx - half, cx + half)
                            edge = _free_edge(
                                obstacles, span, y + side * offset, 15, axis=1, side=side
                            )
                            baseline = edge + (12 if side > 0 else -3)
                            lead = ((along, y + side * touch), (along, edge - side))
                        else:
                            baseline = along + 4 + align * 4
                            span = (baseline - 12, baseline + 3)
                            edge = _free_edge(
                                obstacles, span, x + side * offset, 2 * half, axis=0, side=side
                            )
                            cx = edge + side * half
                            lead = ((x + side * touch, along), (edge - side, along))
                        rect = (cx - half, baseline - 12, cx + half, baseline + 3)
                        (sx, sy), (tx, ty) = lead
                        line = (
                            min(sx, tx) - 0.5,
                            min(sy, ty) - 0.5,
                            max(sx, tx) + 0.5,
                            max(sy, ty) + 0.5,
                        )
                        reach = abs(tx - sx) + abs(ty - sy)
                        obstruction = sum(overlap(line, b) for b in obstacles)
                        # An enclosed run can force its dashed leader across ink.
                        # The text always occupies the clear box beyond it.
                        score = (bool(obstruction), reach + 30 * obstruction)
                        if score < best_score:
                            best_score = score
                            best = cx, baseline, rect, lead, line
        return best

    def point_label(self, point: Point, text: str) -> tuple[float, float, Rect]:
        """Use clear space around a small junction for its identifying text."""
        x, y = point
        width = max(10, 8 * len(text))
        candidates = []
        for baseline in (y - 10, y + 21):
            for cx in (x, x + width / 2 + 7, x - width / 2 - 7):
                rect = (cx - width / 2 - 2, baseline - 12, cx + width / 2 + 2, baseline + 3)
                cost = sum(overlap(rect, r) for r in self.occupied) * 30
                cost += sum(overlap(rect, r) for r in self.routes)
                candidates.append((cost, cx, baseline, rect))
        _, cx, baseline, rect = min(candidates, key=lambda candidate: candidate[0])
        self.occupied.append(rect)
        return cx, baseline, rect

    def place(
        self,
        points: Path,
        text: str,
        *,
        near_terminal: bool,
        stroke: float,
        housings: Sequence[Rect] = (),
    ) -> tuple[float, float, Rect]:
        width = max(10, 8 * len(text))
        choices: list[tuple[tuple[bool, float], float, float, Rect]] = []
        short_runs: list[tuple[tuple[bool, float], float, float, Rect]] = []
        segments = []
        self.leader = None
        for n, ((x, y), (ex, ey)) in enumerate(pairwise(points)):
            if housings and y == ey:
                # Label the exposed insulation, measured from the face of the plug.
                forward = x < ex
                lo, hi = sorted((x, ex))
                for left, top, right, bottom in housings:
                    if top <= y <= bottom:
                        if left <= lo < right:
                            lo = right
                        if left < hi <= right:
                            hi = left
                if lo >= hi:
                    continue
                x, ex = (lo, hi) if forward else (hi, lo)
            distance = abs(x - ex) + abs(y - ey)
            if not distance:
                continue
            segments.append(((x, y), (ex, ey)))
            clearance = 6 + stroke / 2
            if y == ey:
                inset = width / 2 + 2
                centers = _label_centers(x, ex, inset, near_start=near_terminal)
                candidates = (
                    (cx, baseline)
                    for gap in (clearance, clearance - 2)
                    for cx in centers
                    for baseline in (y - gap, y + gap + 12)
                )
                cost = max(0, width + 10 - distance) * 0.35
            else:
                inset = 8
                candidates = (
                    (cx, cy + 4)
                    for gap in (clearance, clearance - 2)
                    for cy in _label_centers(y, ey, inset)
                    for cx in (x + gap + width / 2, x - gap - width / 2)
                )
                cost = 14  # A long vertical leg can still be preferable to a tiny horizontal one.
            cost += n * 16 if near_terminal else 45 / distance
            placements = choices if distance >= 2 * inset else short_runs
            for priority, (cx, baseline) in enumerate(candidates):
                rect = (cx - width / 2 - 2, baseline - 12, cx + width / 2 + 2, baseline + 3)
                penalty = sum(overlap(rect, other) for other in self.occupied) * 30
                penalty += sum(overlap(rect, other) for other in self.routes)
                placements.append(((bool(penalty), cost + penalty + priority), cx, baseline, rect))
                if penalty == 0:
                    break  # Later candidates on this segment have lower preference.
        choices = choices or short_runs
        if not choices:
            x, y = points[0]
            choices.append(((True, 0), x, y - 8, (x - width / 2, y - 20, x + width / 2, y - 6)))
        (blocked, _), cx, baseline, rect = min(choices, key=lambda candidate: candidate[0])
        if blocked:
            callout = self._callout(segments, width, stroke)
            if callout:
                cx, baseline, rect, self.leader, line = callout
                self.occupied.append(line)
        self.occupied.append(rect)
        return cx, baseline, rect
