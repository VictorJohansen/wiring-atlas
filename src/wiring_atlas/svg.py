"""Render the wiring model and an optional orthogonal layout as a standalone SVG."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ._svg_geometry import Crossings, Labels, Rect, Trace, number
from .layout import SPLICE_HALF_LENGTH, Layout, auto_route
from .model import Endpoint, PortEndpoint
from .routing import JACKET_OUTLINE, PLUG_DEPTH, WIRE_OUTLINE

if TYPE_CHECKING:
    from .layout import Box
    from .model import Circuit, Component


@dataclass(frozen=True)
class _Palette:
    ink: str
    muted: str
    outline: str
    head: str
    face: str
    line: str
    feed: str
    casing: str
    screw: str


_THEMES = {
    "light": _Palette(
        "#162e39",
        "#536975",
        "#536b75",
        "#eaf0f1",
        "#fcfdfd",
        "#ced9da",
        "#667c83",
        "#667782",
        "#795c2f",
    ),
    "dark": _Palette(
        "#e6efef",
        "#adbdc4",
        "#b1c6c9",
        "#23333b",
        "#18252c",
        "#35474e",
        "#99b0b7",
        "#a3b0ba",
        "#e8c78e",
    ),
}

# Ink choices for common insulation colors match the reviewed visual samples.
_COLORS = {
    "black": "#24292c",
    "brown": "#926140",
    "blue": "#428cc4",
    "green": "#238451",
    "yellow": "#f3d346",
    "red": "#c64142",
    "white": "#ffffff",
    "gray": "#81888d",
    "grey": "#81888d",
    "pink": "#e998b6",
    "violet": "#8455b4",
    "orange": "#df822f",
}
_HEX = re.compile(r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?\Z")
_CSS_NAME = re.compile(r"[a-zA-Z]+\Z")


def _paint(value: str, fallback: str) -> str:
    key = value.lower()
    if key in _COLORS:
        return _COLORS[key]
    if _HEX.fullmatch(key):
        return key
    # Named CSS colors are useful for less common markings. CSS-wide or invalid
    # keywords must not suppress an otherwise visible wire.
    if _CSS_NAME.fullmatch(key) and key in _OTHER_NAMED_COLORS:
        return key
    return fallback


_CSS_NAMED_PAINTS = """
aliceblue antiquewhite aqua aquamarine azure beige bisque blanchedalmond blueviolet burlywood
cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan
darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange
darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise
darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia
gainsboro ghostwhite gold goldenrod greenyellow honeydew hotpink indianred indigo ivory khaki
lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow
lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray
lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine
mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise
mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab
orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru plum
powderblue purple rebeccapurple rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell
sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal thistle tomato
turquoise wheat whitesmoke yellowgreen
"""
_OTHER_NAMED_COLORS = frozenset(_CSS_NAMED_PAINTS.split())


def _safe_id(kind: str, key: str) -> str:
    # Encode even literal underscores to prevent collisions with escaped characters.
    return kind + "-" + re.sub(r"[^a-zA-Z0-9.-]", lambda m: f"_{ord(m[0]):x}_", key)


def _el(parent: ET.Element, tag: str, **attrs) -> ET.Element:
    return ET.SubElement(
        parent,
        tag,
        {
            key.replace("_", "-"): number(val) if isinstance(val, (int, float)) else val
            for key, val in attrs.items()
        },
    )


def _text(parent, x, y, text, *, style="label", align="start"):
    el = _el(parent, "text", x=x, y=y, text_anchor=align)
    el.set("class", style)
    el.text = text
    return el


def _line(parent, x, y, ex, ey, stroke, width=1):
    return _el(parent, "line", x1=x, y1=y, x2=ex, y2=ey, stroke=stroke, stroke_width=width)


def _record(parent: ET.Element, kind: str, key: str) -> ET.Element:
    return _el(parent, "g", id=_safe_id(kind, key), **{f"data-{kind}-id": key})


def _caption(parent: ET.Element, title: str):
    _el(parent, "title").text = title


def _stylesheet(p: _Palette) -> str:
    return (
        f"text{{font-family:Inter,'Helvetica Neue',Arial,sans-serif;fill:{p.ink}}}"
        ".name{font-size:15px;font-weight:600}.label{font-size:14px}"
        ".pin,.code,.wire-label{font-family:'SFMono-Regular',Menlo,Consolas,monospace}"
        f".pin,.code{{font-size:12px;fill:{p.muted}}}.wire-label{{font-size:13px}}"
        "[data-component-id]>text.code{-webkit-user-select:all;user-select:all;cursor:text}"
        ".id-margin{white-space:pre;-webkit-user-select:none;user-select:none}"
    )


def _wire_paint(defs, colors, palette, patterns, *, fallback=None):
    fallback = fallback or palette.ink
    if not colors:
        return fallback
    strokes = tuple(_paint(value, fallback) for value in colors)
    if len(strokes) == 1:
        return strokes[0]
    if strokes not in patterns:
        name = f"insulation-{len(patterns) + 1}"
        patterns[strokes] = name
        width = 5 * len(strokes)
        pat = _el(
            defs,
            "pattern",
            id=name,
            patternUnits="userSpaceOnUse",
            patternTransform="rotate(35)",
            width=width,
            height=width,
        )
        _el(pat, "rect", width=width, height=width, fill=strokes[-1])
        for i, color in enumerate(strokes[:-1]):
            _el(pat, "rect", x=5 * i, width=5, height=width, fill=color)
    return f"url(#{patterns[strokes]})"


def _stroke(parent, d, color, width):
    return _el(
        parent,
        "path",
        d=d,
        stroke=color,
        fill="none",
        stroke_width=width,
        stroke_linecap="round",
        stroke_linejoin="round",
    )


def _plug_housing(parent, scoped_id, x, lo, hi, sign, p, depth):
    """Draw the mating nose, socket lip and stepped shell behind the wire strokes."""
    center = (lo + hi) / 2
    half = (hi - lo) / 2 + 15
    plug = _el(
        parent,
        "g",
        data_housing_for=scoped_id,
        # The stepped shell below is drawn on a 64-unit template.
        transform=f"translate({number(x)} {number(center)}) scale({number(sign * depth / 64)} 1)",
        stroke=p.outline,
        stroke_width=1.15,
        stroke_linejoin="round",
    )
    _el(plug, "rect", x=-20, y=9 - half, width=16, height=2 * half - 18, fill="#a3b4ba")
    _el(plug, "rect", x=-7, y=1 - half, width=7, height=2 * half - 2, rx=2, fill="#748993")
    if lo == hi:
        # Keep the jacket entry as thick as its insulation while leaving space
        # between neighboring ports on the same 32-unit pitch.
        shell = (
            "M -64 -8 q 0 -2 3 -2 h 8 l 8 -4 q 2 -1 4 -1 h 18 q 4 0 4 4 "
            "V 11 q 0 4 -4 4 h -18 q -2 0 -4 -1 l -8 -4 h -8 q -3 0 -3 -2 Z"
        )
    else:
        shell = (
            f"M -64 {13 - half} q 0 -4 4 -4 h 5 q 2 0 4 -2 l 5 -5 q 2 -2 5 -2 "
            f"h 20 q 4 0 4 4 V {half - 4} q 0 4 -4 4 h -20 q -3 0 -5 -2 "
            "l -5 -5 q -2 -2 -4 -2 h -5 q -4 0 -4 -4 Z"
        )
    _el(plug, "path", d=shell, fill="#425c67")
    outer = x - sign * depth
    return (min(x, outer) - 1, center - half - 1, max(x, outer) + 1, center + half + 1)


def _row_width(key, label, inset):
    """Estimate the inward extent of a monospaced ID and its optional label."""
    width = inset + len(key) * 7.4
    return width + 9 + len(label) * 8 if label else width


def _cutaway_label(socket, component, box, key, contacts, sign, p):
    """Group the contact rows and place the port name beside or above them."""
    x, y = box.ports[key].point
    port = component.ports[key]
    lo, hi = min(contacts.values()), max(contacts.values())
    room = box.width - 10
    terminal_width = 0.0
    for (tid, physical), pin in box.pins.items():
        name = physical.upper() + tid if physical else tid
        label = component.terminals[tid].label
        if (tid, physical) in contacts:
            terminal_width = max(terminal_width, _row_width(name, label, 13))
        elif pin.side != box.ports[key].side and lo - 12 <= pin.point[1] <= hi + 12:
            # An opposite cutaway may also need space for a centered heading.
            room = min(room, box.width / 2 - 4, box.width - _row_width(name, label, 18) - 8)
    for other, pin in box.ports.items():
        if pin.side != box.ports[key].side and lo - 12 <= pin.point[1] <= hi + 12:
            room = min(room, box.width - _row_width(other, component.ports[other].label, 15) - 8)

    divider = terminal_width + 7
    rule_x = x + sign * divider
    top = lo - 6
    if component.kind == "rack":
        # Leave a gap at each feed-through so the divider cannot look like a bus.
        for level in sorted(contacts.values()):
            _line(socket, rule_x, top, rule_x, level - 3, p.feed, 1)
            top = level + 3
    _line(socket, rule_x, top, rule_x, hi + 6, p.feed, 1)

    label_start = divider + 10
    if component.kind != "rack" and _row_width(key, port.label, label_start) <= room:
        return label_start, (lo + hi) / 2
    return 13, y


def _ports(group, component, box, p, selected, housings, bounds, plug_depths, wired_pins):
    """Draw ports and return the semantic SVG groups for their terminal rows."""
    contact_groups = {}
    for key, port in component.ports.items():
        pin = box.ports[key]
        x, y = pin.point
        sign = 1 if pin.side == "left" else -1
        align = "start" if pin.side == "left" else "end"
        scoped_id = _safe_id("port", f"{len(component.id)}:{component.id}{key}")
        socket = _el(group, "g", id=scoped_id, data_port_id=key)
        _caption(socket, f"{component.id} · {key}" + (f" · {port.label}" if port.label else ""))
        members = box.port_terminals[key]
        end = PortEndpoint(component.id, key)
        style = "socket"
        label_start, label_y = 13, y
        if selected is None or end in selected:
            contacts = {
                address: contact.point[1]
                for address, contact in box.pins.items()
                if address[0] in members and contact.side == pin.side
            }
            approach = min(
                (wired_pins[addr] for addr in contacts if addr in wired_pins), default=None
            )
            if approach is not None:
                label_start, label_y = _cutaway_label(
                    socket, component, box, key, contacts, sign, p
                )
            if approach is not None or end in plug_depths:
                style = "cutaway" if approach is not None else "plug"
                # An untraced jacket lands at the port heading. Only traced landings
                # open a cutaway across the contact rows.
                levels = list(contacts.values()) if approach is not None else []
                if end in plug_depths:
                    levels.append(y)
                bounds.append(
                    _plug_housing(
                        housings,
                        scoped_id,
                        x,
                        min(levels),
                        max(levels),
                        sign,
                        p,
                        plug_depths.get(end, approach),
                    )
                )
            socket.set("data-port-style", style)
        if style == "socket":
            _el(
                socket,
                "rect",
                x=x - 4,
                y=y - 8,
                width=8,
                height=16,
                rx=2,
                fill=p.head,
                stroke=p.outline,
                stroke_width=1.7,
            )
            if socket.get("data-port-style") == "socket":
                _line(socket, x, y - 4.5, x, y + 4.5, p.muted, 1.6)
        _text(socket, x + sign * label_start, label_y + 4.5, key, style="code", align=align).set(
            "font-weight", "600"
        )
        if port.label:
            offset = label_start + 11 + len(key) * 7.4
            caption = _text(socket, x + sign * offset, label_y + 4.5, port.label, align=align)
            if style != "socket":
                caption.set("font-weight", "600")
        for terminal in members:
            contact_groups[terminal] = socket
    return contact_groups


def _component_id(group, right, baseline, key):
    label = _text(group, right, baseline, key, style="code", align="end")
    # SVG selection can jump to the device name when a drag ends in empty space.
    # Two spaces at each edge catch short overruns without joining the selection.
    for anchor in ("start", "end"):
        margin = _el(label, "tspan", x=right, text_anchor=anchor, aria_hidden="true")
        margin.set("class", "id-margin")
        margin.text = "  "
        if anchor == "end":
            # Right-align this run to the ID. Its hidden text measures the real
            # glyph advances, including when the browser substitutes a font.
            _el(margin, "tspan", visibility="hidden").text = key


def _component(
    parent,
    component: Component,
    box: Box,
    p: _Palette,
    selected,
    housings,
    bounds,
    plug_depths,
    wired_pins,
):
    group = _record(parent, "component", component.id)
    _caption(group, f"{component.id} · {component.label}")
    if component.description:
        _el(group, "desc").text = component.description
    x, y, w, h = box.x, box.y, box.width, box.height
    _el(
        group,
        "rect",
        x=x,
        y=y,
        width=w,
        height=h,
        rx=6,
        fill=p.face,
        stroke=p.outline,
        stroke_width=1.6,
    )
    _el(
        group,
        "path",
        fill=p.head,
        d=(
            f"M{x + 6} {y + 1} H{x + w - 6} Q{x + w - 1} {y + 1} {x + w - 1} {y + 6} V{y + 38} "
            f"H{x + 1} V{y + 6} Q{x + 1} {y + 1} {x + 6} {y + 1} Z"
        ),
    )
    _line(group, x + 1, y + 38, x + w - 1, y + 38, p.line)
    _text(group, x + 13, y + 24, component.label, style="name")
    _component_id(group, x + w - 13, y + 24, component.id)

    if component.kind == "rack":
        for terminal in component.terminals:
            a = box.pins[(terminal, "a")].point
            b = box.pins[(terminal, "b")].point
            _line(group, *a, *b, p.feed, 1.7)
    elif component.kind == "external" and (box.pins or box.ports or box.cable_entries):
        side = next(iter((box.pins or box.ports or box.cable_entries).values())).side
        boundary = x + w - 5 if side == "left" else x + 5
        _line(group, boundary, y + 42, boundary, y + h - 5, p.feed, 1.7)

    # Built-in bridges belong to the component. They are independent of installed wires.
    for i, ids in enumerate(component.internal_groups):
        bus = x + w * (i + 1) / (len(component.internal_groups) + 1)
        physical_side = "a" if component.kind == "rack" else None
        contacts = [box.pins[(key, physical_side)] for key in ids]
        bridge = _el(group, "g", data_internal_group=i)
        _caption(bridge, "Internally connected: " + ", ".join(ids))
        if component.kind == "rack":
            levels = [pin.point[1] for pin in contacts]
            _line(bridge, bus, min(levels), bus, max(levels), p.feed, 1.7)
            for py in levels:
                _el(bridge, "circle", cx=bus, cy=py, r=2.4, fill=p.feed)
            continue
        levels = []
        for pin in contacts:
            px, py = pin.point
            inward = px + (7 if pin.side == "left" else -7)
            levels.append(py + 9)
            _stroke(bridge, f"M{px} {py} H{inward} V{py + 9} H{bus}", p.feed, 1.35)
        _line(bridge, bus, min(levels), bus, max(levels), p.feed, 1.35)

    contact_groups = _ports(
        group, component, box, p, selected, housings, bounds, plug_depths, wired_pins
    )
    for (key, physical_side), pin in box.pins.items():
        px, py = pin.point
        left = pin.side == "left"
        sign = 1 if left else -1
        align = "start" if left else "end"
        terminal = component.terminals[key]
        tgroup = _el(contact_groups.get(key, group), "g", data_terminal_id=key)
        if physical_side:
            tgroup.set("data-side", physical_side)
        _el(tgroup, "circle", cx=px, cy=py, r=3.8, fill=p.face, stroke=p.outline, stroke_width=1.9)
        name = physical_side.upper() + key if physical_side else key
        baseline = py - 6 if physical_side else py + 4.5
        owner = contact_groups.get(key)
        indent = 5 if owner is not None and "data-port-style" not in owner.attrib else 0
        _text(tgroup, px + sign * (13 + indent), baseline, name, style="pin", align=align)
        if terminal.label:
            offset = 22 + indent + len(name) * 7.4
            _text(tgroup, px + sign * offset, baseline, terminal.label, align=align)


def _splices(parent, circuit, layout, palette, labels: Labels, bounds):
    # Wire ends enter a splice horizontally. Keep the sleeve within its routing clearance.
    half_length, half_height = SPLICE_HALF_LENGTH, 4
    marker_bounds = [
        (x - half_length, y - half_height, x + half_length, y + half_height)
        for x, y in layout.splices.values()
    ]
    bounds.extend(marker_bounds)
    labels.occupied.extend(marker_bounds)
    for splice_id, splice in circuit.splices.items():
        x, y = layout.splices[splice_id]
        group = _record(parent, "splice", splice_id)
        text = splice_id + (f" · {splice.label}" if splice.label else "")
        _caption(group, text)
        _el(
            group,
            "rect",
            x=x - half_length + 0.5,
            y=y - half_height + 0.5,
            width=2 * half_length - 1,
            height=2 * half_height - 1,
            rx=1.5,
            fill=palette.outline,
            stroke=palette.ink,
            stroke_width=1,
        )
        cx, baseline, rect = labels.point_label((x, y), text)
        _text(group, cx, baseline, text, style="wire-label", align="middle")
        bounds.append(rect)


def _jumper_bars(parent, circuit, layout, palette, labels: Labels, bounds):
    # Bars on the same side may need distinct lanes when their spans overlap.
    used: dict[tuple[str, str], list[list[tuple[float, float]]]] = {}
    for bar in circuit.jumper_bars.values():
        box = layout.boxes[bar.rack]
        pins = [box.pins[(key, bar.side)] for key in bar.positions]
        x = pins[0].point[0]
        ys = [pin.point[1] for pin in pins]
        lo, hi = min(ys), max(ys)
        sign = 1 if pins[0].side == "right" else -1
        lanes = used.setdefault((bar.rack, bar.side), [])
        lane = next(
            (
                i
                for i, spans in enumerate(lanes)
                if all(hi + 14 < a or b + 14 < lo for a, b in spans)
            ),
            len(lanes),
        )
        if lane == len(lanes):
            lanes.append([])
        lanes[lane].append((lo, hi))
        bx = x + sign * (20 + lane * 21)
        group = _record(parent, "jumper-bar", bar.id)
        _caption(
            group, f"{bar.id} · {bar.rack} side {bar.side.upper()} · " + ", ".join(bar.positions)
        )
        for py in ys:
            _line(group, x + sign * 4, py, bx, py, palette.screw, 4.5)
        _el(
            group,
            "rect",
            x=bx - 5.5,
            y=lo - 7,
            width=11,
            height=hi - lo + 14,
            rx=3,
            fill="#cfa763",
            stroke=palette.screw,
            stroke_width=1.6,
        )
        for py in ys:
            _el(group, "circle", cx=bx, cy=py, r=2.4, fill="#795c2f")
        anchor = "start" if sign == 1 else "end"
        tx, ty = bx + sign * 12, (lo + hi) / 2 + 4
        _text(group, tx, ty, bar.id, style="code", align=anchor)
        right = tx + sign * 8 * len(bar.id)
        rect = (min(right, x, bx - 6), lo - 8, max(right, x, bx + 6), hi + 8)
        bounds.append(rect)
        labels.occupied.append(rect)


def _jacket_caps(points, attached):
    for i, (p, q) in enumerate(((points[0], points[1]), (points[-1], points[-2]))):
        if i in attached:
            continue
        x, y = p
        w, h = (7, 20) if p[1] == q[1] else (20, 7)
        yield (x - w / 2, y - h / 2, x + w / 2, y + h / 2)


def _dimension(value, name):
    if (
        isinstance(value, bool)
        or not isinstance(value, (float, int))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"{name} must be a positive finite number")
    return value


def _jacket_traces(circuit, layout, selected):
    """End the visible insulation at the rear of a plug or flush with a bare wall."""
    jackets = [
        Trace("port-lead", key, points, JACKET_OUTLINE - 2)
        for key, leads in layout.port_leads.items()
        for points in leads
    ]
    jackets.extend(
        Trace("cable", key, points, JACKET_OUTLINE - 2) for key, points in layout.cables.items()
    )
    walls = defaultdict(dict)
    for (key, index), pin in layout.jacket_landings.items():
        end = circuit.cables[key].ends[index]
        if not isinstance(end, PortEndpoint) or selected is None or end in selected:
            walls[key][pin.point] = end

    # A tight manual bend or two closely placed plugs can shorten a housing.
    # A shared port uses the shortest approach of all jackets landing there.
    plug_depths = {}
    attached = defaultdict(set)
    for trace in jackets:
        for i, (p, q) in enumerate(
            ((trace.points[0], trace.points[1]), (trace.points[-1], trace.points[-2]))
        ):
            if (end := walls[trace.key].get(p)) is None:
                continue
            if trace.kind == "cable":
                attached[trace.key].add(i)
            if isinstance(end, PortEndpoint):
                room = abs(p[0] - q[0]) * (0.45 if len(trace.points) == 2 else 0.9)
                plug_depths[end] = min(plug_depths.get(end, PLUG_DEPTH), room)

    visible = []
    for trace in jackets:
        points = list(trace.points)
        for i, j in ((0, 1), (-1, -2)):
            x, y = trace.points[i]
            end = walls[trace.key].get((x, y))
            if end in plug_depths:
                side = 1 if trace.points[j][0] > x else -1
                points[i] = (x + side * plug_depths[end], y)
        visible.append(Trace(trace.kind, trace.key, tuple(points), trace.width))
    return visible, plug_depths, attached


def _contact_approaches(circuit, layout):
    """Available straight run at each wired contact, in its outward direction."""
    wired = defaultdict(dict)
    for key, paths in layout.wires.items():
        wire = circuit.wires[key]
        for i, end in enumerate(wire.ends):
            if not isinstance(end, Endpoint):
                continue
            path_index = i if wire.cable is not None else 0
            if path_index >= len(paths) or len(paths[path_index]) < 2:
                continue
            path = paths[path_index]
            p, q = path[-2:] if wire.cable is None and i else path[:2]
            address = end.terminal, end.side
            room = abs(p[0] - q[0])
            if wire.cable is None and len(paths[0]) == 2:
                room /= 2
            pins = wired[end.component]
            pins[address] = min(pins.get(address, PLUG_DEPTH), room * 0.9)
    return wired


def render_svg(
    circuit: Circuit,
    layout: Layout | None = None,
    *,
    theme: str = "light",
    width: float | None = None,
    height: float | None = None,
    title: str = "Wiring diagram",
    cutaway_ports: Iterable[PortEndpoint] | None = None,
) -> str:
    """Render a transparent SVG. By default every cable end uses its modeled attachment."""
    if theme not in _THEMES:
        raise ValueError("theme must be 'light' or 'dark'")
    if width is not None:
        _dimension(width, "width")
    if height is not None:
        _dimension(height, "height")
    selected = None
    if cutaway_ports is not None:
        selected = set()
        for end in cutaway_ports:
            if not isinstance(end, PortEndpoint):
                raise TypeError("cutaway_ports entries must be PortEndpoint objects")
            component = circuit.components.get(end.component)
            if component is None or end.port not in component.ports:
                raise ValueError(f"unknown cutaway port {end.component!r}/{end.port!r}")
            selected.add(end)
    p = _THEMES[theme]
    if layout is None:
        layout = auto_route(circuit)

    root = ET.Element(
        "svg",
        {
            "xmlns": "http://www.w3.org/2000/svg",
            "role": "img",
            "aria-labelledby": "atlas-title atlas-desc",
            "preserveAspectRatio": "xMidYMid meet",
        },
    )
    _el(root, "title", id="atlas-title").text = title
    _el(root, "desc", id="atlas-desc").text = (
        f"{len(circuit.components)} components, {len(circuit.wires)} wires, "
        f"{len(circuit.cables)} cables, {len(circuit.jumper_bars)} jumper bars."
    )
    if circuit.splices:
        count = len(circuit.splices)
        root.find("desc").text += f" {count} splice{'s' if count != 1 else ''}."
    defs = _el(root, "defs")
    _el(defs, "style").text = _stylesheet(p)
    bounds: list[Rect] = [(b.x, b.y, b.x + b.width, b.y + b.height) for b in layout.boxes.values()]
    traces = [
        Trace("wire", wire_id, tuple(points), 3.5)
        for wire_id, paths in layout.wires.items()
        for points in paths
        if len(points) >= 2
    ]
    jackets, plug_depths, attached = _jacket_traces(circuit, layout, selected)
    traces.extend(jackets)
    jumps = Crossings(traces)
    paths = [jumps.path(trace, i) for i, trace in enumerate(traces)]
    wired = _contact_approaches(circuit, layout)
    housing_bounds: list[Rect] = []
    housings = _el(root, "g", id="plug-housings")
    # Route order keeps the thin leads below the jacket fittings.
    lines = _el(root, "g", id="routes")
    symbols = _el(root, "g", id="components")
    bars = _el(root, "g", id="jumpers")
    for component in circuit.components.values():
        _component(
            symbols,
            component,
            layout.boxes[component.id],
            p,
            selected,
            housings,
            housing_bounds,
            plug_depths,
            wired[component.id],
        )
    if len(housings) == 0:
        root.remove(housings)
    bounds.extend(housing_bounds)
    labels = Labels(bounds, traces)
    for extents in jumps.hop_bounds:
        labels.routes.extend(extents)
    caps = {
        trace.key: list(_jacket_caps(trace.points, attached[trace.key]))
        for trace in jackets
        if trace.kind == "cable"
    }
    for fittings in caps.values():
        labels.occupied.extend((l - 4, t - 4, r + 4, b + 4) for l, t, r, b in fittings)
    _jumper_bars(bars, circuit, layout, p, labels, bounds)
    if circuit.splices:
        _splices(_el(root, "g", id="splices"), circuit, layout, p, labels, bounds)
    patterns: dict[tuple[str, ...], str] = {}
    wire_groups: dict[str, ET.Element] = {}
    cable_groups: dict[str, ET.Element] = {}
    pending = []
    for i, trace in enumerate(traces):
        d = paths[i]
        ink = [(x - 11, y - 23, x + 11, y + 11) for x, y in trace.points] + jumps.hop_bounds[i]
        bounds.extend(ink)
        hidden = jumps.hidden_by.get(i, ())
        if hidden:
            # Explicit user-space bounds also support perfectly vertical paths,
            # whose own SVG bounding box has zero width.
            left, top, right, bottom = zip(*ink, strict=True)
            area = {
                "x": min(left),
                "y": min(top),
                "width": max(right) - min(left),
                "height": max(bottom) - min(top),
            }
            mask = _el(defs, "mask", id=f"crossing-mask-{i}", maskUnits="userSpaceOnUse", **area)
            _el(mask, "rect", fill="white", **area)
            for arch, width_at_crossing in hidden:
                _stroke(mask, arch, "black", width_at_crossing)

        if trace.kind in ("cable", "port-lead"):
            cable = circuit.cables[trace.key]
            if cable.id not in cable_groups:
                group = _record(lines, "cable", cable.id)
                cable_groups[cable.id] = group
                _caption(group, cable.id)
                if cable.ends is not None:
                    _el(group, "desc").text = " — ".join(
                        (
                            f"{end.component} / {end.port}"
                            if isinstance(end, PortEndpoint)
                            else end.component
                        )
                        for end in cable.ends
                    )
            group = cable_groups[cable.id]
            casing = _stroke(group, d, p.casing, JACKET_OUTLINE)
            color = _wire_paint(defs, cable.colors, p, patterns, fallback=p.muted)
            centerline = _stroke(group, d, color, trace.width)
            if trace.kind == "port-lead" or attached.get(cable.id):
                casing.set("stroke-linecap", "butt")
                centerline.set("stroke-linecap", "butt")
            if trace.kind == "cable":
                for l, t, r, b in caps[cable.id]:
                    _el(group, "rect", x=l, y=t, width=r - l, height=b - t, rx=2, fill=p.casing)
                marking = cable.id + (
                    " · " + "/".join(cable.colors) + " jacket" if cable.colors else ""
                )
                pending.insert(0, (group, trace, marking, False))
        else:
            wire = circuit.wires[trace.key]
            if wire.id not in wire_groups:
                wire_groups[wire.id] = _record(lines, "wire", wire.id)
                _caption(wire_groups[wire.id], wire.id + (" · " + wire.cable if wire.cable else ""))
            group = wire_groups[wire.id]
            color = _wire_paint(defs, wire.colors, p, patterns)
            casing = _stroke(group, d, p.casing, WIRE_OUTLINE) if wire.colors else None
            centerline = _stroke(group, d, color, trace.width)
            marking = " · ".join(s for s in (wire.core_id, "/".join(wire.colors)) if s)
            if marking or not wire.cable:
                pending.append((group, trace, marking or wire.id, bool(wire.cable)))
        if hidden:
            centerline.set("mask", f"url(#crossing-mask-{i})")
            if casing is not None:
                casing.set("mask", f"url(#crossing-mask-{i})")
    # Place jackets first, then give the longest wire markings first choice of free space.
    pending.sort(key=lambda entry: (1, -len(entry[2])) if entry[1].kind == "wire" else (0, 0))
    for group, trace, text, terminal_label in pending:
        x, y, rect = labels.place(
            trace.points,
            text,
            near_terminal=terminal_label,
            stroke=trace.width,
            housings=housing_bounds,
        )
        if labels.leader:
            start, end = labels.leader
            leader = _line(group, *start, *end, p.muted)
            leader.set("class", "label-leader")
            leader.set("stroke-dasharray", "2 2")
        _text(group, x, y, text, style="wire-label", align="middle")
        bounds.append(rect)

    for wire in circuit.wires.values():
        if wire.id not in wire_groups and wire.cable in cable_groups:
            # A recorded core with two unknown contacts has an identity but no
            # visible fan-out. Keep it addressable within its cable.
            group = _record(cable_groups[wire.cable], "wire", wire.id)
            _caption(group, f"{wire.id} · {wire.cable}")

    if not bounds:
        bounds.append((0, 0, 120, 64))
    x0 = math.floor(min(r[0] for r in bounds) - 18)
    y0 = math.floor(min(r[1] for r in bounds) - 18)
    w = math.ceil(max(r[2] for r in bounds) + 18) - x0
    h = math.ceil(max(r[3] for r in bounds) + 18) - y0
    root.set("viewBox", f"{x0} {y0} {w} {h}")
    viewport_w = width if width is not None else (height * w / h if height is not None else w)
    viewport_h = height if height is not None else (width * h / w if width is not None else h)
    root.set("width", number(viewport_w))
    root.set("height", number(viewport_h))
    return ET.tostring(root, encoding="unicode")
