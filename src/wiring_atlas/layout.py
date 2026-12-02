"""Editable component placements and orthogonal wiring geometry, in SVG user units."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from math import sqrt
from statistics import median

from .model import (
    Circuit,
    Component,
    ComponentEndpoint,
    Endpoint,
    PortEndpoint,
    SpliceEndpoint,
    Wire,
)
from .routing import (
    PLUG_LEAD,
    Pin,
    Point,
    Polyline,
    Rect,
    RouteError,
    Side,
    _outward,
    _point,
    plan_route,
    validate_route,
)

HEADER_HEIGHT = 38
ROW_STEP = 32
FIRST_PIN = 63
SPLICE_HALF_LENGTH = 21
_BREAKOUT_LEAD = 36


@dataclass
class Placement:
    x: float
    y: float
    flipped: bool = False
    terminal_sides: dict[str, Side] = field(default_factory=dict)
    port_sides: dict[str, Side] = field(default_factory=dict)


@dataclass
class Box:
    x: float
    y: float
    width: float
    height: float
    pins: dict[tuple[str, str | None], Pin]

    ports: dict[str, Pin] = field(default_factory=dict)
    port_terminals: dict[str, tuple[str, ...]] = field(default_factory=dict)
    cable_entries: dict[tuple[str, int], Pin] = field(default_factory=dict)
    flipped: bool = False

    @property
    def rect(self) -> Rect:
        return self.x, self.y, self.x + self.width, self.y + self.height


@dataclass
class Layout:
    boxes: dict[str, Box]
    wires: dict[str, tuple[Polyline, ...]]
    cables: dict[str, Polyline]
    splices: dict[str, Point] = field(default_factory=dict)
    port_leads: dict[str, tuple[Polyline, ...]] = field(default_factory=dict)
    port_attached_cables: frozenset[str] = frozenset()
    # Keyed in declared cable-end order. Includes both trunks and jacket continuations.
    jacket_landings: dict[tuple[str, int], Pin] = field(default_factory=dict)


def _width(component: Component) -> float:
    # A row may hold a terminal on either edge. Reserve enough for the two
    # longest pin/label combinations even after a caller swaps their sides.
    text_widths = sorted(
        (
            len(pin.id) * 8 + len(pin.label or "") * 8 + 36
            for pin in (*component.terminals.values(), *component.ports.values())
        ),
        reverse=True,
    )
    return max(
        196, len(component.label) * 9 + len(component.id) * 8 + 54, sum(text_widths[:2]) + 14
    )


def _height(rows: int) -> int:
    return FIRST_PIN + max(0, rows - 1) * ROW_STEP + 22


Node = tuple[str, str]


def _node(end) -> Node:
    if isinstance(end, SpliceEndpoint):
        return ("splice", end.splice)
    return ("component", end.component)


def _graph(circuit: Circuit):
    neighbors = {("component", cid): [] for cid in circuit.components}
    neighbors.update({("splice", sid): [] for sid in circuit.splices})
    spacing = dict.fromkeys(neighbors, 300.0)

    def connect(ends, gap):
        a, b = map(_node, ends)
        neighbors[a].append(b)
        neighbors[b].append(a)
        for node in (a, b):
            spacing[node] = max(spacing[node], gap)

    for cable in circuit.cables.values():
        if cable.ends is not None:
            connect(cable.ends, 300)
    for wire in circuit.wires.values():
        label = " · ".join(filter(None, (wire.core_id, "/".join(wire.colors))))
        gap = max(520, (len(label) * 8 + 30) / 0.24) if wire.cable is not None else 300
        connect(wire.ends, gap)
    return neighbors, spacing


def _default_positions(circuit: Circuit, neighbors, spacing) -> dict[Node, Point]:
    """Place each connected island, then pack the islands into horizontal shelves."""
    direct_counts = defaultdict(int)
    for cable in circuit.cables.values():
        for end in cable.ends or ():
            if isinstance(end, ComponentEndpoint):
                direct_counts[end.component] += 1
    dimensions = {
        ("component", cid): (
            _width(c),
            _height(len(c.terminals) + len(c.ports) + direct_counts[cid]),
        )
        for cid, c in circuit.components.items()
    }
    dimensions.update({("splice", sid): (12, 16) for sid in circuit.splices})
    islands = []
    seen = set()
    for root in neighbors:
        if root in seen:
            continue
        columns = defaultdict(list)
        queue = deque([(root, 0)])
        seen.add(root)
        while queue:
            node, depth = queue.popleft()
            columns[depth].append(node)
            for other in neighbors[node]:
                if other not in seen:
                    seen.add(other)
                    queue.append((other, depth + 1))
        points = {}
        x = right = bottom = 0.0
        for column in columns.values():
            y = 0.0
            for node in column:
                w, h = dimensions[node]
                is_splice = node[0] == "splice"
                points[node] = (x, y + FIRST_PIN if is_splice else y)
                bottom = max(bottom, points[node][1] + h)
                right = max(right, x + w)
                y += ROW_STEP if is_splice else h + 82
            x += max(dimensions[node][0] + spacing[node] for node in column)
        islands.append((points, right, bottom))

    if not islands:
        return {}
    gap = 82
    area = sum((w + gap) * (h + gap) for _, w, h in islands)
    shelf_width = max(max(w for _, w, _ in islands), sqrt(area * 2))
    x = y = shelf_height = 0.0
    result = {}
    for points, w, h in islands:
        if x and x + w > shelf_width:
            x = 0.0
            y += shelf_height + gap
            shelf_height = 0.0
        for node, (nx, ny) in points.items():
            result[node] = (x + nx, y + ny)
        x += w + gap
        shelf_height = max(shelf_height, h)
    return result


def auto_place(circuit: Circuit) -> dict[str, Placement]:
    """Lay out connected wiring in columns and pack separate islands together."""
    points = _default_positions(circuit, *_graph(circuit))
    return {cid: Placement(*points["component", cid]) for cid in circuit.components}


def _positions(circuit, overrides, splice_positions):
    neighbors, spacing = _graph(circuit)
    points = _default_positions(circuit, neighbors, spacing)
    placements = {cid: Placement(*points["component", cid]) for cid in circuit.components}
    if overrides is not None:
        if unknown := overrides.keys() - placements.keys():
            raise RouteError(f"placement references unknown component {sorted(unknown)!r}")
        placements.update(overrides)
    for key, pos in placements.items():
        if not isinstance(pos, Placement):
            raise RouteError(f"{key}: use a Placement for its position")
        _point((pos.x, pos.y), key)

    splices = {}
    for sid in circuit.splices:
        pos = points["splice", sid]
        # A joint follows the average translation of its neighboring components.
        adj = [key for kind, key in neighbors["splice", sid] if kind == "component"]
        if adj:
            dx = sum(placements[k].x - points["component", k][0] for k in adj) / len(adj)
            dy = sum(placements[k].y - points["component", k][1] for k in adj) / len(adj)
            pos = (pos[0] + dx, pos[1] + dy)
        splices[sid] = pos
    if splice_positions is not None:
        if unknown := splice_positions.keys() - splices.keys():
            raise RouteError(f"placement references unknown splice {sorted(unknown)!r}")
        splices.update({sid: _point(p, sid) for sid, p in splice_positions.items()})
    return placements, splices


def _opposite(side: Side) -> Side:
    return "right" if side == "left" else "left"


def _boxes(circuit: Circuit, placements, splices):
    directions = defaultdict(int)
    entries = defaultdict(dict)
    port_members = {
        (c.id, port.id): list(port.terminals)
        for c in circuit.components.values()
        for port in c.ports.values()
    }

    def x_of(end):
        return (
            splices[end.splice][0]
            if isinstance(end, SpliceEndpoint)
            else placements[end.component].x
        )

    for cable in circuit.cables.values():
        if cable.ends:
            for i, end in enumerate(cable.ends):
                dx = x_of(cable.ends[1 - i]) - x_of(end)
                weight = (dx > 0) - (dx < 0)
                if isinstance(end, PortEndpoint):
                    directions["port", end.component, end.port] += weight
                else:
                    entries[end.component][cable.id, i] = weight
    for wire in circuit.wires.values():
        for i, end in enumerate(wire.ends):
            if isinstance(end, Endpoint):
                dx = x_of(wire.ends[1 - i]) - x_of(end)
                directions["pin", end.component, end.terminal] += (dx > 0) - (dx < 0)
        cable = circuit.cables.get(wire.cable)
        if cable and cable.ends:
            for face, end_index in enumerate(circuit.cable_end_indices(wire)):
                end = wire.ends[end_index]
                if isinstance(end, Endpoint):
                    landing = cable.ends[face]
                    if isinstance(landing, PortEndpoint):
                        group = port_members[landing.component, landing.port]
                        if end.terminal not in group:
                            group.append(end.terminal)
                    else:
                        # Cores land on the component terminals instead of an intact jacket.
                        entries[end.component].pop((cable.id, face), None)

    return {
        cid: _box(component, placements[cid], directions, port_members, entries[cid])
        for cid, component in circuit.components.items()
    }


def _box(component, place, directions, port_members, entries):
    cid = component.id
    for overrides, known, label in (
        (place.terminal_sides, component.terminals, "terminal"),
        (place.port_sides, component.ports, "port"),
    ):
        for key, side in overrides.items():
            if key not in known or side not in ("left", "right"):
                raise RouteError(f"{cid}: invalid drawing side {side!r} for {label} {key!r}")
    if component.kind == "rack" and place.terminal_sides:
        raise RouteError(f"{cid}: use flipped to swap rack drawing sides")
    external_side = (
        "right"
        if sum(directions["pin", cid, t] for t in component.terminals)
        + sum(directions["port", cid, p] for p in component.ports)
        + sum(entries.values())
        > 0
        else "left"
    )
    if component.kind == "external":
        chosen = set(place.port_sides.values()) | set(place.terminal_sides.values())
        if len(chosen) > 1:
            raise RouteError(f"{cid}: an external connection has one drawing side")
        if chosen:
            external_side = chosen.pop()
    rows = {"left": 0, "right": 0}
    pins = {}
    ports = {}
    width = _width(component)

    def next_pin(side):
        drawn_side = _opposite(side) if place.flipped else side
        x = place.x if drawn_side == "left" else place.x + width
        y = place.y + FIRST_PIN + ROW_STEP * rows[drawn_side]
        rows[drawn_side] += 1
        return Pin((x, y), drawn_side)

    def add_terminal(tid, side):
        if component.kind == "rack":
            for physical, drawing in (("a", "left"), ("b", "right")):
                pins[tid, physical] = next_pin(drawing)
        else:
            pins[tid, None] = next_pin(side)

    grouped = set()
    for pid in component.ports:
        members = port_members[cid, pid]
        chosen = {place.terminal_sides[t] for t in members if t in place.terminal_sides}
        if pid in place.port_sides:
            chosen.add(place.port_sides[pid])
        if len(chosen) > 1:
            raise RouteError(f"{cid}.{pid}: a port and its contacts must occupy one drawing side")
        weight = directions["port", cid, pid] or sum(directions["pin", cid, t] for t in members)
        side = "right" if weight > 0 else "left"
        if component.kind == "external":
            side = external_side
        elif chosen:
            side = chosen.pop()
        ports[pid] = next_pin(side)
        if component.kind == "rack":
            # Feed-through positions align even though the port header occupies one side.
            rows["left"] = rows["right"] = max(rows.values())
        for tid in members:
            if tid not in grouped:
                add_terminal(tid, side)
                grouped.add(tid)
    for tid in component.terminals:
        if tid in grouped:
            continue
        side = (
            external_side
            if component.kind == "external"
            else ("right" if directions["pin", cid, tid] > 0 else "left")
        )
        add_terminal(tid, place.terminal_sides.get(tid, side))
    cable_entries = {
        key: next_pin(
            external_side if component.kind == "external" else "right" if weight > 0 else "left"
        )
        for key, weight in entries.items()
    }
    return Box(
        place.x,
        place.y,
        width,
        _height(max(rows.values())),
        pins,
        ports,
        {pid: tuple(port_members[cid, pid]) for pid in ports},
        cable_entries,
        place.flipped,
    )


def _obstacles(boxes, splices, ends=()):
    """A route may meet its own splice. Every other joint needs a clear perimeter."""
    incident = {end.splice for end in ends if isinstance(end, SpliceEndpoint)}
    return [box.rect for box in boxes.values()] + [
        (x - SPLICE_HALF_LENGTH, y - 7, x + SPLICE_HALF_LENGTH, y + 7)
        for sid, (x, y) in splices.items()
        if sid not in incident
    ]


def _wire_pins(wire: Wire, boxes, splices):
    def end_x(end):
        if isinstance(end, SpliceEndpoint):
            return splices[end.splice][0]
        box = boxes[end.component]
        if isinstance(end, Endpoint):
            return box.pins[end.terminal, end.side].point[0]
        if isinstance(end, PortEndpoint):
            return box.ports[end.port].point[0]
        return box.x + box.width / 2

    result = []
    for i, end in enumerate(wire.ends):
        if isinstance(end, SpliceEndpoint):
            xy = splices[end.splice]
            side = "left" if end_x(wire.ends[1 - i]) < xy[0] else "right"
            result.append(Pin(xy, side))
        elif isinstance(end, Endpoint):
            result.append(boxes[end.component].pins[end.terminal, end.side])
        else:
            result.append(None)
    return result


def build_route(
    circuit: Circuit,
    placements: Mapping[str, Placement],
    wire_id: str,
    bends: Sequence[Point],
    *,
    splice_positions: Mapping[str, Point] | None = None,
) -> Polyline:
    """Validate manual bends for one loose wire and return its full path including terminal anchors."""
    if wire_id not in circuit.wires:
        raise RouteError(f"unknown wire {wire_id!r}")
    wire = circuit.wires[wire_id]
    if wire.cable is not None:
        raise RouteError(f"{wire_id}: use fanout_bends for a bundled wire")
    placements, splices = _positions(circuit, placements, splice_positions)
    boxes = _boxes(circuit, placements, splices)
    start, end = _wire_pins(wire, boxes, splices)
    return validate_route(
        start, end, bends, obstacles=_obstacles(boxes, splices, wire.ends), name=wire_id
    )


def _breakout(x: float, y: float, boxes: list[Rect]) -> Point:
    # A cable end needs horizontal access on both faces for the jacket and cores.
    def available(cy):
        return all(x + 26 < l or x - 26 > r or cy + 12 < t or cy - 12 > b for l, t, r, b in boxes)

    if available(y):
        return x, y
    alternatives = [v for _, t, _, b in boxes for v in (t - 24, b + 24)]
    return x, min((v for v in alternatives if available(v)), key=lambda v: (abs(v - y), v))


def _arm_groups(circuit: Circuit, cable, wire_pins, members):
    groups = [[], []]
    for wid in members:
        wire = circuit.wires[wid]
        pins = wire_pins[wid]
        if cable.ends is not None:
            order = circuit.cable_end_indices(wire)
        else:
            order = sorted(
                (0, 1),
                key=lambda i: (
                    pins[i].point,
                    _node(wire.ends[i]),
                    getattr(wire.ends[i], "terminal", ""),
                ),
            )
        for group, i in zip(groups, order):
            if pins[i] is not None:
                group.append((pins[i], wid, i))
    return groups


def _cable_contacts(circuit, members, boxes, wire_pins):
    """Resolve physical landings before any route can occupy their approaches."""
    contacts = {}
    jacket_landings = {}
    for cid, ids in members.items():
        cable = circuit.cables[cid]
        groups = _arm_groups(circuit, cable, wire_pins, ids)
        anchors = [None, None]
        for i, end in enumerate(cable.ends or ()):
            box = boxes[end.component]
            anchor = (
                box.ports[end.port]
                if isinstance(end, PortEndpoint)
                else box.cable_entries.get((cid, i))
            )
            anchors[i] = anchor
            # Traced terminal contacts take the individual cores. Otherwise the
            # jacket reaches the stated port or entry, even with a splice arm.
            if anchor and all(
                isinstance(circuit.wires[wid].ends[j], SpliceEndpoint) for _, wid, j in groups[i]
            ):
                jacket_landings[cid, i] = anchor
        contacts[cid] = groups, anchors
    return contacts, jacket_landings


def _approach_banks(circuit, wire_pins, jacket_landings):
    """Group occupied contacts by physical symbol and drawing side."""
    banks = defaultdict(set)
    for wid, pins in wire_pins.items():
        for end, pin in zip(circuit.wires[wid].ends, pins):
            if pin is not None:
                banks[_node(end), pin.side].add(pin)
    for (cid, i), pin in jacket_landings.items():
        end = circuit.cables[cid].ends[i]
        banks[_node(end), pin.side].add(pin)
    return tuple(tuple(sorted(bank, key=lambda pin: pin.point)) for bank in banks.values())


def _plug_pins(circuit, boxes, jacket_landings):
    pins = {
        pin
        for (cid, index), pin in jacket_landings.items()
        if isinstance(circuit.cables[cid].ends[index], PortEndpoint)
    }
    for box in boxes.values():
        for pid, members in box.port_terminals.items():
            pins.update(
                pin
                for (tid, _), pin in box.pins.items()
                if tid in members and pin.side == box.ports[pid].side
            )
    return pins


def _first_wires_between_banks(circuit, wire_pins, wire_bends):
    """Leave one neighboring lane when starting a group between facing component walls."""
    banks = defaultdict(list)
    for wire in circuit.wires.values():
        if wire.cable is not None or wire.id in wire_bends:
            continue
        if not all(isinstance(end, Endpoint) for end in wire.ends):
            continue
        (left, left_pin), (right, right_pin) = sorted(
            zip(wire.ends, wire_pins[wire.id]), key=lambda contact: contact[1].point[0]
        )
        if (
            left_pin.side == "right"
            and right_pin.side == "left"
            and left_pin.point[0] < right_pin.point[0]
        ):
            banks[left.component, right.component].append(wire.id)
    return {group[0] for group in banks.values() if len(group) > 1}


def _breakout_region(pin: Pin) -> Rect:
    """Leave room for the ferrule, its cores and a readable length of intact jacket."""
    x, y = pin.point
    sign = -1 if pin.side == "left" else 1
    # Allow room for the painted arch beyond the straight section of jacket.
    near, far = x - sign * 20, x + sign * (_BREAKOUT_LEAD + 20)
    return min(near, far), y - 22, max(near, far), y + 22


def _bank_breakout(circuit, group, obstacles, fixed_point):
    """Keep the stripped cores in front of a terminal bank; the jacket can wrap the box."""
    if len(group) < 2:
        return None
    pin = group[0][0]
    wall = pin.point[0]
    ends = [circuit.wires[wid].ends[i] for _, wid, i in group]
    if (
        any(not isinstance(end, Endpoint) for end in ends)
        or len({end.component for end in ends}) != 1
    ):
        return None
    if any(p.side != pin.side or p.point[0] != wall for p, _, _ in group):
        return None
    if fixed_point is not None:
        # Explicit routes validate their own geometry. Only automatic placement
        # needs a clear area in front of the entire bank.
        return Pin(fixed_point, pin.side)
    ys = [p.point[1] for p, _, _ in group]
    top, bottom = min(ys) - 12, max(ys) + 12
    sign = -1 if pin.side == "left" else 1
    # Keep room for labels and staggered bends. In a narrow corridor try a closer
    # breakout; if the bank is boxed in, leave the external detour to the router.
    for reach in (140, 112, 80, 48):
        x = wall + sign * reach
        left, right = sorted((wall, x + sign * 26))
        if all(right <= l or left >= r or bottom <= t or top >= b for l, t, r, b in obstacles):
            return Pin((x, median(ys)), pin.side)
    return None


def _fanout_rows(group):
    ordered = sorted(group, key=lambda item: (item[0].point[1], item[1], item[2]))
    for index, (terminal, wid, end_index) in enumerate(ordered):
        offset = 0.0 if len(ordered) == 1 else -5 + 10 * index / (len(ordered) - 1)
        yield terminal, wid, end_index, offset


def _fanout_first_leg(terminal: Pin, socket: Pin, index: int, count: int) -> float:
    """Stagger the turns of facing cores so their closely spaced cap leads stay short."""
    dx = socket.point[0] - terminal.point[0]
    forward = dx if terminal.side == "right" else -dx
    if count > 1 and terminal.side != socket.side:
        # The outside core turns closest to the jacket on each half of the fan.
        depth = index if terminal.point[1] < socket.point[1] else count - 1 - index
        cap_lead = 7 + 10 * depth
        if forward > cap_lead + 12:
            return 1 - cap_lead / forward
    return 0.8


def _jacket_pins(circuit, cid, groups, anchors, end_points, obstacles, jacket_bends, fanout_bends):
    """Fix intact ends at their wall and place each fan-out near its contacts."""
    overrides = [None, None] if end_points is None else end_points
    if not isinstance(overrides, (tuple, list)) or len(overrides) != 2:
        raise RouteError(f"{cid}: cable_ends must contain two jacket end points")
    xs = [
        anchor.point[0] if anchor else median(pin.point[0] for pin, _, _ in group)
        for anchor, group in zip(anchors, groups)
    ]
    direction = 1 if xs[1] >= xs[0] else -1
    if abs(xs[1] - xs[0]) < 120:
        xs[0] -= 100 * direction
        xs[1] += 100 * direction
    gap = (xs[1] - xs[0]) * 0.30
    starts = []
    for i, (group, anchor, override) in enumerate(zip(groups, anchors, overrides)):
        point = _point(override, cid) if override is not None else None
        if not group:
            if point is not None and point != anchor.point:
                if not any(groups):
                    raise RouteError(
                        f"{cid}: intact jacket must land on both port anchors or direct entries"
                    )
                raise RouteError(f"{cid}: intact end {i} must land on its cable anchor")
            point = anchor.point
        elif point is None:
            x = xs[i] + (gap if i == 0 else -gap)
            point = _breakout(x, median(pin.point[1] for pin, _, _ in group), obstacles)
        starts.append(point)
    if starts[0] == starts[1] and any(groups):
        raise RouteError(f"{cid}: jacket end points must be distinct")
    start_side: Side = "right" if starts[0][0] <= starts[1][0] else "left"
    pins = [
        Pin(point, side) if group else anchor
        for point, side, group, anchor in zip(
            starts, (start_side, _opposite(start_side)), groups, anchors
        )
    ]
    for i, group in enumerate(groups):
        if not group or all(terminal.side == pins[i].side for terminal, _, _ in group):
            continue
        # The first jacket bend and last core bends indicate which way a saved
        # cap opens. Keep explicit cap coordinates and accept either orientation
        # if its actual horizontal approaches match. Older layouts remain valid.
        fixed_point = starts[i] if overrides[i] is not None else None
        proposed = _bank_breakout(circuit, group, obstacles, fixed_point)
        if proposed is None or proposed.point == pins[1 - i].point:
            continue
        has_manual_approach = jacket_bends is not None
        if jacket_bends is not None:
            adjacent = (
                _point(jacket_bends[0 if i == 0 else -1], cid) if jacket_bends else starts[1 - i]
            )
            if not _outward(proposed, adjacent):
                continue
        for terminal, wid, j, offset in _fanout_rows(group):
            bends = fanout_bends.get((wid, j))
            if bends is None:
                continue
            has_manual_approach = True
            core_tip = Pin(
                (proposed.point[0], proposed.point[1] + offset), _opposite(proposed.side)
            )
            adjacent = _point(bends[-1], wid) if bends else terminal.point
            if not _outward(core_tip, adjacent):
                break
        else:
            if overrides[i] is None or has_manual_approach:
                pins[i] = proposed
    return pins


def auto_route(
    circuit: Circuit,
    placements: Mapping[str, Placement] | None = None,
    *,
    wire_bends: Mapping[str, Sequence[Point]] | None = None,
    cable_bends: Mapping[str, Sequence[Point]] | None = None,
    cable_ends: Mapping[str, Sequence[Point | None]] | None = None,
    fanout_bends: Mapping[tuple[str, int], Sequence[Point]] | None = None,
    splice_positions: Mapping[str, Point] | None = None,
) -> Layout:
    """Route all wires and cable jackets.

    Omitted routes are automatic. An explicit [] requests a straight route.
    A bundled wire has one fan-out per end, keyed by (wire ID, endpoint index).
    cable_ends can reposition breakouts, in trunk order. Intact ends follow their anchors.
    A wire end whose terminal is untraced has an empty path at its input index.
    """
    placements, splices = _positions(circuit, placements, splice_positions)
    boxes = _boxes(circuit, placements, splices)
    obstacles = _obstacles(boxes, splices)
    wire_bends, cable_bends, fanout_bends = wire_bends or {}, cable_bends or {}, fanout_bends or {}
    cable_ends = cable_ends or {}
    loose = {w.id for w in circuit.wires.values() if w.cable is None}
    members: dict[str, list[str]] = defaultdict(list)
    for wire in circuit.wires.values():
        if wire.cable is not None:
            members[wire.cable].append(wire.id)
    for cable in circuit.cables.values():
        if cable.ends is not None:
            members.setdefault(cable.id, [])
    for supplied, valid, kind in (
        (wire_bends, loose, "loose wire"),
        (cable_bends, members.keys(), "nonempty cable"),
        (cable_ends, members.keys(), "nonempty cable"),
        (
            fanout_bends,
            {
                (wire.id, i)
                for wire in circuit.wires.values()
                if wire.cable is not None
                for i, end in enumerate(wire.ends)
                if isinstance(end, (Endpoint, SpliceEndpoint))
            },
            "cable fan-out",
        ),
    ):
        if unknown := supplied.keys() - valid:
            raise RouteError(f"manual route references unknown {kind}: {unknown!r}")
    used: list[tuple[Point, Point]] = []
    used_jackets: list[tuple[Point, Point]] = []
    cables = {}
    wires: dict[str, tuple[Polyline, ...]] = {}
    arms = {}
    port_leads = {}
    wire_pins = {wid: _wire_pins(wire, boxes, splices) for wid, wire in circuit.wires.items()}
    contacts, jacket_landings = _cable_contacts(circuit, members, boxes, wire_pins)
    reserved_approaches = _approach_banks(circuit, wire_pins, jacket_landings)
    plug_pins = _plug_pins(circuit, boxes, jacket_landings)
    trunks = {}
    breakout_regions = {}
    # Reserve every split before planning the first conductor. A jacket routed
    # early must also clear the breakouts of cables routed later.
    for cid, (groups, anchors) in contacts.items():
        trunk = trunks[cid] = _jacket_pins(
            circuit,
            cid,
            groups,
            anchors,
            cable_ends.get(cid),
            obstacles,
            cable_bends.get(cid),
            fanout_bends,
        )
        for face, group in enumerate(groups):
            if group:
                breakout_regions[cid, face] = _breakout_region(trunk[face])

    for cid, ids in members.items():
        cable = circuit.cables[cid]
        groups, _ = contacts[cid]
        trunk = trunks[cid]
        jacket_obstacles = obstacles
        if not all(groups):
            # Keep thick jackets clear of components other than their own landings.
            attached = {end.component for end in cable.ends}
            jacket_obstacles = list(obstacles)
            for index, (key, box) in enumerate(boxes.items()):
                if key not in attached:
                    x, y, r, b = box.rect
                    jacket_obstacles[index] = (x - 9, y - 9, r + 9, b + 9)
        cables[cid] = plan_route(
            *trunk,
            cable_bends.get(cid),
            jacket_obstacles,
            used,
            cid,
            jacket=True,
            used_jackets=used_jackets,
            lead_lengths=tuple(
                PLUG_LEAD if pin in plug_pins else _BREAKOUT_LEAD if group else 0
                for pin, group in zip(trunk, groups)
            ),
            reserved_regions=[
                rect for (owner, _), rect in breakout_regions.items() if owner != cid
            ],
            reserved_approaches=reserved_approaches,
        )
        extensions = []
        for i, group in enumerate(groups):
            anchor = jacket_landings.get((cid, i))
            if group and anchor:
                cap = Pin(trunk[i].point, _opposite(trunk[i].side))
                extensions.append(
                    plan_route(
                        cap,
                        anchor,
                        None,
                        obstacles,
                        used,
                        f"{cid} end {i}",
                        jacket=True,
                        used_jackets=used_jackets,
                        lead_lengths=(0, PLUG_LEAD if anchor in plug_pins else 0),
                        reserved_regions=[
                            r for key, r in breakout_regions.items() if key != (cid, i)
                        ],
                        reserved_approaches=reserved_approaches,
                    )
                )
        if extensions:
            port_leads[cid] = tuple(extensions)
        for face, group in enumerate(groups):
            for index, (terminal, wid, end_index, offset) in enumerate(_fanout_rows(group)):
                x, y = trunk[face].point
                socket = Pin((x, y + offset), _opposite(trunk[face].side))
                key = (wid, end_index)
                arms[key] = plan_route(
                    terminal,
                    socket,
                    fanout_bends.get(key),
                    _obstacles(boxes, splices, (circuit.wires[wid].ends[end_index],)),
                    used,
                    f"{wid} end {end_index}",
                    first_leg_fraction=_fanout_first_leg(terminal, socket, index, len(group)),
                    used_jackets=used_jackets,
                    lead_lengths=(PLUG_LEAD if terminal in plug_pins else 0, 0),
                    reserved_regions=[
                        r for cap, r in breakout_regions.items() if cap != (cid, face)
                    ],
                    reserved_approaches=reserved_approaches,
                )
        wires.update({wid: (arms.get((wid, 0), ()), arms.get((wid, 1), ())) for wid in ids})
    first_in_bank = _first_wires_between_banks(circuit, wire_pins, wire_bends)
    for wid, wire in circuit.wires.items():
        if wid in loose:
            start, end = wire_pins[wid]
            wires[wid] = (
                plan_route(
                    start,
                    end,
                    wire_bends.get(wid),
                    _obstacles(boxes, splices, wire.ends),
                    used,
                    wid,
                    used_jackets=used_jackets,
                    spare_lane=wid in first_in_bank,
                    lead_lengths=tuple(
                        PLUG_LEAD if pin in plug_pins else 0 for pin in (start, end)
                    ),
                    reserved_regions=tuple(breakout_regions.values()),
                    reserved_approaches=reserved_approaches,
                ),
            )
    return Layout(
        boxes,
        wires,
        cables,
        splices,
        port_leads,
        frozenset(
            cid
            for cid, ids in members.items()
            if not ids and all(isinstance(end, PortEndpoint) for end in circuit.cables[cid].ends)
        ),
        jacket_landings,
    )
