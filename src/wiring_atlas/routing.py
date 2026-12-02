"""Orthogonal routing primitives shared by manual placement and the automatic router."""

from __future__ import annotations

import itertools
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from heapq import heappop, heappush
from math import ceil, isfinite
from typing import Literal

Point = tuple[float, float]
Polyline = tuple[Point, ...]
Side = Literal["left", "right"]
Rect = tuple[float, float, float, float]
Segment = tuple[Point, Point]
# Each group shares a preferred pitch and a distance where its painted edges touch.
Tracks = Sequence[tuple[Sequence[Segment], float, float]]

# A cable pair needs a readable strip of background between their painted edges.
# Include the casing on both paths; the thin-wire spacing also allows convergence.
WIRE_OUTLINE = 4.9
JACKET_OUTLINE = 16
_JACKET_GAP = 12
_WIRE_JACKET_PITCH = ceil((WIRE_OUTLINE + JACKET_OUTLINE) / 2 + _JACKET_GAP)
_JACKET_PITCH = JACKET_OUTLINE + _JACKET_GAP
PLUG_DEPTH = 64
PLUG_LEAD = PLUG_DEPTH + 24
_WIRE_PITCH = 12
_CONVERGENCE_LENGTH = 20
_TERMINAL_LEAD = 14
_CROSSING_COST = 120
# A shared-looking bend is harder to interpret than a proper line jump.
_TOUCH_COST = 4 * _CROSSING_COST


class RouteError(ValueError):
    """A proposed route cannot connect its terminals as drawn."""


@dataclass(frozen=True)
class Pin:
    point: Point
    side: Side

    def __post_init__(self) -> None:
        if self.side not in ("left", "right"):
            raise RouteError(f"invalid drawing side {self.side!r}; expected left or right")
        object.__setattr__(self, "point", _point(self.point, "pin"))


def _point(value, name: str) -> Point:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise RouteError(f"{name}: expected an (x, y) pair")
    for coordinate in value:
        if (
            isinstance(coordinate, bool)
            or not isinstance(coordinate, (float, int))
            or not isfinite(coordinate)
        ):
            raise RouteError(f"{name}: coordinates must be finite numbers")
    return value[0], value[1]


def _intersects(a: Point, b: Point, r: Rect) -> bool:
    """The open interior is blocked; touching the perimeter is permissible."""
    x, y, right, bottom = r
    if a[1] == b[1]:
        return y < a[1] < bottom and max(a[0], b[0]) > x and min(a[0], b[0]) < right
    return x < a[0] < right and max(a[1], b[1]) > y and min(a[1], b[1]) < bottom


def _outward(pin: Pin, adjacent: Point) -> bool:
    x, y = pin.point
    return adjacent[1] == y and (adjacent[0] < x if pin.side == "left" else adjacent[0] > x)


def validate_route(
    start: Pin,
    end: Pin,
    bends: Iterable[Point],
    *,
    obstacles: Sequence[Rect] = (),
    name: str = "route",
) -> Polyline:
    """Return the complete path, checking both terminals, every segment and all box interiors."""
    points = (start.point, *(_point(p, name) for p in bends), end.point)
    for index, (a, b) in enumerate(itertools.pairwise(points), start=1):
        if a == b:
            raise RouteError(f"{name}: segment {index} has zero length at {a}")
        if a[0] != b[0] and a[1] != b[1]:
            raise RouteError(f"{name}: segment {index} from {a} to {b} is diagonal")
        if any(_intersects(a, b, rect) for rect in obstacles):
            raise RouteError(
                f"{name}: segment {index} from {a} to {b} passes through a component or splice"
            )
    if not _outward(start, points[1]):
        raise RouteError(f"{name}: first segment must leave the {start.side} side horizontally")
    if not _outward(end, points[-2]):
        raise RouteError(f"{name}: last segment must enter the {end.side} side horizontally")
    for a, b, c in zip(points, points[1:], points[2:]):
        if (b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (c[1] - b[1]) < 0:
            raise RouteError(f"{name}: path reverses direction at {b}")
    return points


def _compact(points: Iterable[Point]) -> Polyline:
    result: list[Point] = []
    for p in points:
        if result and result[-1] == p:
            continue
        if len(result) > 1:
            a, b = result[-2:]
            if (a[0] == b[0] == p[0] or a[1] == b[1] == p[1]) and (
                (b[0] - a[0]) * (p[0] - b[0]) + (b[1] - a[1]) * (p[1] - b[1]) > 0
            ):
                result.pop()
        result.append(p)
    return tuple(result)


def _occupancy(
    a: Point,
    b: Point,
    used: Sequence[tuple[Point, Point]],
    clearance: float = 0,
    touching_distance: float = 0,
    *,
    landings: tuple[Point, ...] = (),
) -> float:
    """Prefer a separate lane, then a crossing, over drawing along an existing wire."""
    cost = 0.0
    axis = 0 if a[1] == b[1] else 1
    cross = 1 - axis
    lo, hi = sorted((a[axis], b[axis]))
    for c, d in used:
        if c[cross] == d[cross]:
            gap = abs(a[cross] - c[cross])
            p, q = sorted((c[axis], d[axis]))
            if gap == 0:
                cost += 24 * max(0, min(hi, q) - max(lo, p))
                # Collinear runs can look joined even when their only common
                # point is a bend. A real shared landing may connect here.
                for tip in (c, d):
                    if tip not in landings:
                        cost += _contact_cost(lo, hi, tip[axis], _TOUCH_COST)
            elif gap < clearance:
                if gap < touching_distance:
                    # Count overlapping paint up to a bend, including short runs.
                    # Cores may converge at adjacent positions on their own collar.
                    ink_lo, ink_hi = p, q
                    for tip in (c, d):
                        if any(
                            tip[axis] == pin[axis]
                            and abs(tip[cross] - pin[cross]) < touching_distance
                            for pin in landings
                        ):
                            if tip[axis] == p:
                                ink_lo += _CONVERGENCE_LENGTH
                            else:
                                ink_hi -= _CONVERGENCE_LENGTH
                    cost += (touching_distance - gap) * max(0, min(hi, ink_hi) - max(lo, ink_lo))
                # Nearby corners may converge briefly. Penalize following the
                # interior of the run, where the two wires become hard to trace.
                p += _CONVERGENCE_LENGTH
                q -= _CONVERGENCE_LENGTH
                cost += 4 * max(0, min(hi, q) - max(lo, p))
        elif lo <= c[axis] <= hi and min(c[cross], d[cross]) <= a[cross] <= max(c[cross], d[cross]):
            # A line jump can only show a crossing through the interior of
            # both runs. Touching a bend looks like a wired junction.
            if a[cross] == c[cross]:
                charge = 0 if c in landings else _TOUCH_COST
            elif a[cross] == d[cross]:
                charge = 0 if d in landings else _TOUCH_COST
            else:
                charge = _CROSSING_COST
            cost += _contact_cost(lo, hi, c[axis], charge)
    return cost


def _contact_cost(lo: float, hi: float, at: float, charge: float) -> float:
    # At a grid boundary each adjacent edge owns half the point charge, so
    # adding a search vertex on a run cannot erase or duplicate a contact.
    if lo < at < hi:
        return charge
    return charge / 2 if at == lo or at == hi else 0


def _approach_cost(a: Point, b: Point, approaches: Sequence[Rect]) -> float:
    # Charge the distance inside another contact's short horizontal approach.
    # A soft reservation still permits a route in a tightly constrained gap.
    cost = 0.0
    if a[1] == b[1]:
        lo, hi = sorted((a[0], b[0]))
        for left, top, right, bottom in approaches:
            if top < a[1] < bottom:
                cost += max(0, min(hi, right) - max(lo, left))
    else:
        lo, hi = sorted((a[1], b[1]))
        for left, top, right, bottom in approaches:
            if left < a[0] < right:
                cost += max(0, min(hi, bottom) - max(lo, top))
    return 80 * cost


def _approach_rects(start: Pin, end: Pin, banks: Sequence[Sequence[Pin]]) -> list[Rect]:
    approaches = []
    for bank in banks:
        # A wire landing on this bank needs space to turn past its neighbors.
        # Keep through traffic one lane further out so it can pass that turn.
        reach = _TERMINAL_LEAD + (_WIRE_PITCH if start in bank or end in bank else 2 * _WIRE_PITCH)
        for pin in bank:
            if pin in (start, end):
                continue
            x, y = pin.point
            tip = x - reach if pin.side == "left" else x + reach
            approaches.append((min(x, tip), y - _WIRE_PITCH / 2, max(x, tip), y + _WIRE_PITCH / 2))
    return approaches


def _route_cost(path, tracks, approaches):
    landings = (path[0], path[-1])
    return sum(
        sum(
            _occupancy(a, b, runs, pitch, touch, landings=landings) for runs, pitch, touch in tracks
        )
        + _approach_cost(a, b, approaches)
        for a, b in itertools.pairwise(path)
    )


def _search(
    start: Pin,
    end: Pin,
    boxes: Sequence[Rect],
    tracks: Tracks,
    name: str,
    side_margin: float,
    approaches: Sequence[Rect],
    leads: tuple[float, float],
) -> Polyline:
    # The terminal leads force the horizontal approach. A rectilinear grid includes
    # each obstacle boundary, allowing A* to find detours around other boxes.
    sign_a = -1 if start.side == "left" else 1
    sign_b = -1 if end.side == "left" else 1
    a = (start.point[0] + max(_TERMINAL_LEAD, leads[0]) * sign_a, start.point[1])
    b = (end.point[0] + max(_TERMINAL_LEAD, leads[1]) * sign_b, end.point[1])
    padded = [(l - side_margin, t - 5, r + side_margin, bot + 5) for l, t, r, bot in boxes]
    xs = {a[0], b[0], (a[0] + b[0]) / 2, a[0] + 14 * sign_a, b[0] + 14 * sign_b}
    ys = {a[1], b[1], (a[1] + b[1]) / 2, a[1] - 14, a[1] + 14, b[1] - 14, b[1] + 14}
    for l, t, r, bot in padded:
        xs.update((l, r))
        ys.update((t, bot))
    # Supply local tracks just outside nearby approaches. All reservations
    # still participate in scoring when a detour travels further afield.
    xlo, xhi = sorted((a[0], b[0]))
    ylo, yhi = sorted((a[1], b[1]))
    for l, t, r, bot in approaches:
        if l < xhi + 48 and r > xlo - 48 and t < yhi + 48 and bot > ylo - 48:
            xs.update((l, r))
            ys.update((t, bot))
    for runs, pitch, _ in tracks:
        lane = max(7, pitch)
        for c, d in runs:
            if c[0] == d[0] and xlo - lane * 2 <= c[0] <= xhi + lane * 2:
                xs.update((c[0] - lane, c[0] + lane))
            if c[1] == d[1] and ylo - lane * 2 <= c[1] <= yhi + lane * 2:
                ys.update((c[1] - lane, c[1] + lane))
    xs.update((min(xs) - 20, max(xs) + 20))
    ys.update((min(ys) - 20, max(ys) + 20))
    xx, yy = sorted(xs), sorted(ys)
    initial = (xx.index(a[0]), yy.index(a[1]), 0)
    dest = (xx.index(b[0]), yy.index(b[1]))
    queue = [(abs(a[0] - b[0]) + abs(a[1] - b[1]), 0.0, initial)]
    distances = {initial: 0.0}
    parents = {}
    landings = (start.point, end.point)
    edge_costs = {}
    while queue:
        _, cost, state = heappop(queue)
        if cost != distances[state]:
            continue
        i, j, incoming = state
        p = (xx[i], yy[j])
        if (i, j) == dest:
            points = [p]
            while state in parents:
                state = parents[state]
                points.append((xx[state[0]], yy[state[1]]))
            return _compact((start.point, *reversed(points), end.point))
        for di, dj, axis in ((-1, 0, 0), (1, 0, 0), (0, -1, 1), (0, 1, 1)):
            ni, nj = i + di, j + dj
            if not (0 <= ni < len(xx) and 0 <= nj < len(yy)):
                continue
            if (i, j) == initial[:2] and di == -sign_a or (ni, nj) == dest and di == sign_b:
                continue
            q = (xx[ni], yy[nj])
            # The two approach directions and the reverse search step see the
            # same segment geometry. Evaluate it once for this search.
            edge = (min(i, ni), min(j, nj), axis)
            if edge not in edge_costs:
                if any(_intersects(p, q, rect) for rect in padded):
                    edge_costs[edge] = float("inf")
                else:
                    edge_costs[edge] = (
                        abs(p[0] - q[0])
                        + abs(p[1] - q[1])
                        + sum(
                            _occupancy(p, q, runs, pitch, touch, landings=landings)
                            for runs, pitch, touch in tracks
                        )
                        + _approach_cost(p, q, approaches)
                    )
            next_cost = cost + (18 if axis != incoming else 0) + edge_costs[edge]
            key = (ni, nj, axis)
            if next_cost < distances.get(key, float("inf")):
                distances[key] = next_cost
                parents[key] = (i, j, incoming)
                remaining = abs(q[0] - b[0]) + abs(q[1] - b[1])
                heappush(queue, (next_cost + remaining, next_cost, key))
    raise RouteError(f"{name}: no clear orthogonal route; check the space around the terminals")


def _automatic_route(start, end, obstacles, tracks, name, first_leg_fraction, approaches, leads):
    if start == end:
        # A wire can leave and return to the same landing. The terminal fixes the
        # direction of both leads, so they briefly share the same horizontal run.
        x, y = start.point
        direction = 1 if start.side == "right" else -1
        loops = []
        for offset in (-24, 24):
            inner = x + max(16, leads[0]) * direction
            outer = x + max(44, leads[1], abs(inner - x) + 28) * direction
            proposed = ((inner, y), (inner, y + offset), (outer, y + offset), (outer, y))
            try:
                loop = validate_route(start, end, proposed, obstacles=obstacles, name=name)
            except RouteError:
                continue
            loops.append((_route_cost(loop, tracks, approaches), loop))
        if not loops:
            raise RouteError(f"{name}: insufficient clearance for a loop at {start.point}")
        return min(loops, key=lambda option: option[0])[1]
    # Common cases have a clear straight or two-bend route. Using these early
    # also keeps the wiring predictable when the drawing grows.
    mid = start.point[0] + (end.point[0] - start.point[0]) * first_leg_fraction
    lanes = [mid]
    if start.point[0] != end.point[0]:
        # Adjacent wires and jackets can often keep two bends by staggering
        # their vertical legs. Try nearby tracks before taking a longer detour.
        lo, hi = sorted((start.point[0], end.point[0]))
        choices = {
            a[0] + d
            for runs, pitch, _ in tracks
            for a, b in runs
            if a[0] == b[0]
            for d in (-pitch, pitch)
        }
        for pin, lead in zip((start, end), leads):
            if lead:
                choices.add(pin.point[0] + (lead if pin.side == "right" else -lead))
        lanes.extend(
            sorted(
                (x for x in choices if lo + _WIRE_PITCH < x < hi - _WIRE_PITCH and x != mid),
                key=lambda x: (abs(x - mid), x),
            )
        )
    fallback = None
    fallback_cost = float("inf")
    for x in lanes:
        candidate = _compact((start.point, (x, start.point[1]), (x, end.point[1]), end.point))
        try:
            direct = validate_route(start, end, candidate[1:-1], obstacles=obstacles, name=name)
        except RouteError:
            continue
        if len(direct) > 2 and (
            abs(direct[1][0] - start.point[0]) < leads[0]
            or abs(direct[-2][0] - end.point[0]) < leads[1]
        ):
            continue
        cost = _route_cost(direct, tracks, approaches)
        if cost == 0:
            return direct
        if cost < fallback_cost:
            fallback_cost, fallback = cost, direct
    # Retain a valid direct crossing when even the tighter search cannot find
    # an alternative. Check the fixed lead segments as well as the grid edges.
    for side_margin in (_TERMINAL_LEAD, 5):
        try:
            path = _search(start, end, obstacles, tracks, name, side_margin, approaches, leads)
            path = validate_route(start, end, path[1:-1], obstacles=obstacles, name=name)
            # A two-bend candidate already has the shortest Manhattan length.
            # On equal conflicts keep its preferred lane, leaving more choices
            # for neighboring wires than a gratuitous detour along a housing.
            if fallback is not None and _route_cost(path, tracks, approaches) >= fallback_cost:
                return fallback
            return path
        except RouteError:
            if fallback is not None:
                return fallback
            if side_margin == 5:
                raise


def _available_lead(pin: Pin, requested: float, obstacles: Sequence[Rect]) -> float:
    """Shorten just this end if a nearby physical obstacle blocks the horizontal exit."""
    if not requested:
        return 0
    x, y = pin.point
    for left, top, right, bottom in obstacles:
        if top < y < bottom:
            gap = left - x if pin.side == "right" else x - right
            if 0 <= gap < requested + _TERMINAL_LEAD:
                requested = min(requested, max(0, gap - _TERMINAL_LEAD))
    return requested


def plan_route(
    start: Pin,
    end: Pin,
    bends: Iterable[Point] | None,
    obstacles: Sequence[Rect],
    used: list[Segment],
    name: str,
    *,
    first_leg_fraction: float = 0.5,
    lane_clearance: float = _WIRE_PITCH,
    reserved_approaches: Sequence[Sequence[Pin]] = (),
    reserved_regions: Sequence[Rect] = (),
    used_jackets: list[Segment] | None = None,
    jacket: bool = False,
    spare_lane: bool = False,
    lead_lengths: tuple[float, float] = (0, 0),
) -> Polyline:
    if bends is not None:
        result = validate_route(start, end, bends, obstacles=obstacles, name=name)
    else:
        extra = _WIRE_PITCH if spare_lane else 0
        radius = (JACKET_OUTLINE if jacket else WIRE_OUTLINE) / 2
        wire_pitch = _WIRE_JACKET_PITCH if jacket else lane_clearance
        tracks = [(used, wire_pitch + extra, radius + WIRE_OUTLINE / 2)]
        if used_jackets:
            jacket_pitch = _JACKET_PITCH if jacket else _WIRE_JACKET_PITCH
            tracks.append((used_jackets, jacket_pitch + extra, radius + JACKET_OUTLINE / 2))
        approaches = [*_approach_rects(start, end, reserved_approaches), *reserved_regions]
        if jacket:
            # A jacket can loop around its own device after leaving the plug.
            # Score its painted edge even when the centerline clears the box.
            margin = JACKET_OUTLINE / 2 + _JACKET_GAP
            approaches.extend(
                (l - margin, t - margin, r + margin, b + margin) for l, t, r, b in obstacles
            )
        # Close placements can leave less exposed insulation than the preferred
        # runout. Only automatic geometry may shorten its requested leads.
        lead_lengths = (
            _available_lead(start, lead_lengths[0], obstacles),
            _available_lead(end, lead_lengths[1], obstacles),
        )
        reach = 1.0
        dx = end.point[0] - start.point[0]
        if (
            sum(lead_lengths)
            and start.side != end.side
            and (dx if start.side == "right" else -dx) > 0
        ):
            reach = min(reach, abs(dx) / sum(lead_lengths))
        for factor in (reach, reach / 2, reach / 4, 0) if any(lead_lengths) else (0,):
            leads = (factor * lead_lengths[0], factor * lead_lengths[1])
            try:
                result = _automatic_route(
                    start, end, obstacles, tracks, name, first_leg_fraction, approaches, leads
                )
                break
            except RouteError:
                if not factor:
                    raise

    # A redundant manual waypoint remains in the saved path, but it does not
    # end a run or open an apparent gap for subsequent conductors.
    occupied = used_jackets if jacket and used_jackets is not None else used
    occupied.extend(itertools.pairwise(_compact(result)))
    return result
