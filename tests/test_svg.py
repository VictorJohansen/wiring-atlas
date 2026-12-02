import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from wiring_atlas._svg_geometry import Labels, Trace, overlap
from wiring_atlas.layout import Placement, auto_route
from wiring_atlas.model import Circuit, PortEndpoint, load_wiring
from wiring_atlas.svg import render_svg

S = {"s": "http://www.w3.org/2000/svg"}
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def parsed(circuit, *args, **kwargs):
    return ET.fromstring(render_svg(circuit, *args, **kwargs))


def test_cable_fanout_label_colors_and_anchors():
    circuit = load_wiring(EXAMPLES / "reversed-cable.json")
    layout = auto_route(circuit)
    svg = parsed(circuit, layout)
    wires = {g.get("data-wire-id"): g for g in svg.findall(".//s:g[@data-wire-id]", S)}
    assert set(wires) == set(circuit.wires)
    for key, wire in circuit.wires.items():
        expected = f"{wire.core_id} · {'/'.join(wire.colors)}"
        labels = wires[key].findall("s:text", S)
        assert [label.text for label in labels] == [expected, expected]
        traces = wires[key].findall("s:path", S)
        for end, fanout, centerline in zip(wire.ends, layout.wires[key], traces[1::2], strict=True):
            anchor = layout.boxes[end.component].pins[(end.terminal, end.side)].point
            assert fanout[0] == anchor
            command, x, y, *_ = centerline.get("d").split()
            assert command == "M"
            assert (float(x), float(y)) == anchor
    striped = svg.find(".//s:pattern", S)
    assert striped is not None
    assert len(striped.findall("s:rect", S)) == 2
    jacket = svg.find(".//s:g[@data-cable-id='C1']", S)
    assert jacket is not None
    assert jacket.find("s:text", S).text == "C1 · black jacket"


@pytest.mark.parametrize("sign", [-1, 1])
def test_fanout_label_stays_on_an_exposed_run_that_fits(sign):
    points = ((0, 0), (8 * sign, 0), (8 * sign, 8), (200 * sign, 8))
    _, baseline, rect = Labels([], []).place(points, "green/yellow", near_terminal=True, stroke=2)
    left, right = sorted((8 * sign, 200 * sign))
    assert left <= rect[0] < rect[2] <= right
    assert baseline == 1  # Above the long final segment at y=8.

    # A core can also be exposed for less than one label's width in its entirety.
    cx, _, _ = Labels([], []).place(points[:2], "green/yellow", near_terminal=True, stroke=2)
    assert cx == 4 * sign


def test_wire_label_slides_along_its_run_to_clear_a_crossing():
    points = ((0, 0), (240, 0))
    crossing = Trace("wire", "crossing", ((120, -100), (120, 100)), 4)
    labels = Labels([], [crossing])
    _, _, rect = labels.place(points, "green/yellow", near_terminal=False, stroke=2)
    assert 0 <= rect[0] < rect[2] <= 240
    assert overlap(rect, labels.routes[0]) == 0
    cx, _, _ = Labels([], []).place(points, "green/yellow", near_terminal=False, stroke=2)
    assert cx == 120  # Retain the midpoint when it is clear.


def test_fanout_label_can_fit_between_component_and_parallel_core():
    points = ((0, 0), (240, 0))
    housing = (0, -100, 240, -19)
    neighbor = Trace("wire", "neighbor", ((0, 12), (240, 12)), 3.5)
    labels = Labels([housing], [Trace("wire", "core", points, 3.5), neighbor])
    _, _, rect = labels.place(points, "green/yellow", near_terminal=True, stroke=3.5)
    assert overlap(rect, housing) == 0
    assert all(overlap(rect, route) == 0 for route in labels.routes)
    assert labels.leader is None


def test_fanout_color_label_leaves_space_around_the_breakout_fitting():
    svg = parsed(load_wiring(EXAMPLES / "power-cord.json"))
    cap = svg.find(".//*[@data-cable-id='CORD']/s:rect", S)
    label = svg.find(".//*[@data-wire-id='W3']/s:text", S)
    assert label.text == "green/yellow"
    left, top, width, height = (float(cap.get(k)) for k in ("x", "y", "width", "height"))
    cx, baseline = float(label.get("x")), float(label.get("y"))
    half_width = 4 * len(label.text)
    text_bounds = (cx - half_width, baseline - 12, cx + half_width, baseline + 3)
    fitting_bounds = (left - 4, top - 4, left + width + 4, top + height + 4)
    assert overlap(text_bounds, fitting_bounds) == 0


def test_fanout_marking_fits_the_clear_slot_beside_a_vertical_leg():
    # The full marking fits on one side of the core, between two adjacent rows.
    core, left, right = (Trace("wire", str(x), ((x, 0), (x, 27)), 3.5) for x in (0, -66, 107))
    rows = [(-120, -80, 140, -1), (-120, 28, 140, 100)]
    labels = Labels(rows, [core, left, right])
    _, _, rect = labels.place(core.points, "green/yellow", near_terminal=True, stroke=3.5)
    assert all(overlap(rect, obstacle) == 0 for obstacle in rows + labels.routes)
    assert labels.leader is None


def test_crowded_wire_gets_a_separate_dashed_leader_to_its_label():
    pins = ("1", "2", "3")
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {k: {"label": k, "terminals": {n: {} for n in pins}} for k in ("A", "B")},
            "wires": {
                n: {
                    "ends": [{"component": k, "terminal": n} for k in ("A", "B")],
                    "colors": ["green", "yellow"] if n == "2" else [],
                }
                for n in pins
            },
        }
    )
    placements = {
        "A": Placement(0, 0, terminal_sides=dict.fromkeys(pins, "right")),
        "B": Placement(356, 32, terminal_sides=dict.fromkeys(pins, "left")),
    }
    bends = {
        "1": [(204, 63), (204, 79), (348, 79), (348, 95)],
        "2": [(348, 95), (348, 127)],
        "3": [(204, 127), (204, 111), (348, 111), (348, 159)],
    }
    layout = auto_route(circuit, placements, wire_bends=bends)
    drawing = parsed(circuit, layout)
    wire = drawing.find(".//s:g[@data-wire-id='2']", S)
    leader = wire.find("s:line[@class='label-leader']", S)
    assert leader is not None
    assert leader.get("stroke-dasharray")
    assert wire.find("s:text", S).text == "green/yellow"
    # The leader points back to the middle wire's vertical run at x=348.
    assert 0 < 348 - float(leader.get("x1")) < 5
    assert 95 < float(leader.get("y1")) == float(leader.get("y2")) < 127
    assert float(leader.get("x2")) < float(leader.get("x1"))
    assert drawing.find(".//s:g[@data-wire-id='3']/s:line[@class='label-leader']", S) is None


@pytest.mark.parametrize("vertical", [False, True])
def test_jacket_label_finds_clear_space_beyond_a_bank_of_crossing_cables(vertical):
    def turn(x, y):
        return (y, x) if vertical else (x, y)

    cable = Trace("cable", "MOTOR-HARNESS", (turn(0, 0), turn(100, 0)), 14)
    crossings = [
        Trace("cable", str(x), (turn(x, -70), turn(x, 70)), 14) for x in (20, 35, 50, 65, 80)
    ]
    boxes = [(*turn(-100, -70), *turn(0, 70)), (*turn(100, -70), *turn(200, 70))]
    labels = Labels(boxes, [cable, *crossings])
    _, _, rect = labels.place(cable.points, cable.key, near_terminal=False, stroke=cable.width)
    assert all(overlap(rect, other) == 0 for other in boxes + labels.routes)
    (x, y), (ex, ey) = labels.leader
    assert abs(x - ex) + abs(y - ey) > 34
    leader = (min(x, ex) - 0.5, min(y, ey) - 0.5, max(x, ex) + 0.5, max(y, ey) + 0.5)
    assert all(overlap(leader, other) == 0 for other in boxes + labels.routes)


def test_jumper_bar_and_physical_side_survive_flipping_the_rack():
    circuit = load_wiring(EXAMPLES / "terminal-rack.json")
    bar = next(iter(circuit.jumper_bars.values()))
    for flipped in [False, True]:
        layout = auto_route(circuit, {bar.rack: Placement(520, 0, flipped=flipped)})
        svg = parsed(circuit, layout)
        rack = svg.find(f".//s:g[@data-component-id='{bar.rack}']", S)
        pin = rack.find(f"s:g[@data-terminal-id='{bar.positions[0]}'][@data-side='{bar.side}']", S)
        assert pin.find("s:text", S).text == bar.side.upper() + bar.positions[0]
        physical_pin = layout.boxes[bar.rack].pins[bar.positions[0], bar.side]
        assert float(pin.find("s:circle", S).get("cx")) == physical_pin.point[0]
        actual = svg.find(f".//s:g[@data-jumper-bar-id='{bar.id}']", S)
        assert len(actual.findall("s:circle", S)) == len(bar.positions)
        assert len(actual.findall("s:rect", S)) == 1
        ext = svg.find(".//s:g[@data-component-id='EXT1']", S)
        assert len({p.get("cx") for p in ext.findall(".//s:circle", S)}) == 1


@pytest.mark.parametrize("reverse", [False, True])
def test_horizontal_wire_always_jumps_up_and_vertical_stays_straight(reverse):
    ids = ("H1", "H2", "V1", "V2")
    components = {i: {"label": i, "terminals": {"1": {}}} for i in ids}

    def ends(a, b):
        return [{"component": c, "terminal": "1"} for c in (a, b)]

    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": components,
            "wires": {
                "H": {"ends": ends("H2", "H1") if reverse else ends("H1", "H2")},
                "V": {"ends": ends("V1", "V2")},
            },
        }
    )
    ps = {
        "H1": Placement(0, 64, terminal_sides={"1": "right"}),
        "H2": Placement(600, 64, terminal_sides={"1": "left"}),
        "V1": Placement(240, -110, terminal_sides={"1": "right"}),
        "V2": Placement(240, 140, terminal_sides={"1": "right"}),
    }
    layout = auto_route(circuit, ps, wire_bends={"H": [], "V": [(500, -47), (500, 203)]})
    svg = parsed(circuit, layout)
    horizontal = svg.find(".//s:g[@data-wire-id='H']/s:path", S).get("d")
    vertical = svg.find(".//s:g[@data-wire-id='V']/s:path", S).get("d")
    # Sweep flag reverses with traversal; the semicircle always bulges upward.
    sweep = int(not reverse)
    assert " A " in horizontal and f" 0 0 {sweep} " in horizontal
    assert " A " not in vertical
    mask_url = svg.find(".//s:g[@data-wire-id='V']/s:path", S).get("mask")
    assert mask_url is not None
    mask_id = mask_url.removeprefix("url(#").removesuffix(")")
    assert svg.find(f".//s:mask[@id='{mask_id}']/s:path", S) is not None


@pytest.mark.parametrize(("reverse", "theme"), [(False, "light"), (True, "dark")])
def test_thick_jacket_bridges_two_close_wires_with_one_open_arch(reverse, theme):
    parts = ("A", "B")
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {
                **{k: {"label": k, "ports": {"p": {}}} for k in parts},
                **{k: {"label": k, "terminals": {"1": {}, "2": {}}} for k in ("top", "bottom")},
            },
            "cables": {
                "C": {
                    "ends": [
                        {"component": k, "port": "p"}
                        for k in (reversed(parts) if reverse else parts)
                    ]
                }
            },
            "wires": {
                pin: {
                    "ends": [
                        {"component": "top", "terminal": pin},
                        {"component": "bottom", "terminal": other},
                    ]
                }
                for pin, other in (("1", "2"), ("2", "1"))
            },
        }
    )
    places = {"A": Placement(0, 0), "B": Placement(680, 0)}
    for key, y in (("top", -180), ("bottom", 240)):
        places[key] = Placement(200, y, terminal_sides={"1": "right", "2": "right"})
    crossings = (472, 460)
    bends = {"1": [(472, -117), (472, 335)], "2": [(460, -85), (460, 303)]}
    svg = parsed(circuit, auto_route(circuit, places, wire_bends=bends), theme=theme)
    jacket = svg.find(".//*[@data-cable-id='C']/s:path", S)
    path = jacket.get("d").split()
    assert path.count("A") == 1
    i = path.index("A")
    start, end = sorted((float(path[i - 1]), float(path[i + 6])))
    assert start < min(crossings) < max(crossings) < end
    assert path[i + 5] == str(int(not reverse))
    assert float(path[i + 2]) > float(jacket.get("stroke-width"))
    for pin in ("1", "2"):
        vertical = svg.find(f".//*[@data-wire-id='{pin}']/s:path", S)
        assert " A " not in vertical.get("d")
        mask_id = vertical.get("mask").removeprefix("url(#").removesuffix(")")
        (cutout,) = svg.findall(f".//s:mask[@id='{mask_id}']/s:path", S)
        assert float(cutout.get("stroke-width")) > float(jacket.get("stroke-width"))
        commands = cutout.get("d").split()
        assert float(commands[1]) == start and float(commands[-2]) == end


def test_svg_escapes_labels_preserves_host_ids_and_ignores_unknown_paint():
    key = 'pin"/<&'
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {key: {"label": '<Panel & "input">', "terminals": {"1": {}, "2": {}}}},
            "wires": {
                "W/1": {
                    "ends": [{"component": key, "terminal": t} for t in ("1", "2")],
                    "colors": ["url(https://outside.test/a)"],
                }
            },
        }
    )
    svg = parsed(circuit)
    group = next(g for g in svg.findall(".//s:g", S) if g.get("data-component-id") == key)
    assert group.find("s:text", S).text == '<Panel & "input">'
    assert svg.find(".//s:g[@data-wire-id='W/1']", S) is not None
    assert not any("outside" in p.get("stroke", "") for p in svg.findall(".//s:path", S))
    assert svg.get("role") == "img"


def test_viewport_scales_independently_of_drawing_and_palette():
    c = load_wiring(EXAMPLES / "reversed-cable.json")
    base = parsed(c)
    wide = parsed(c, width=1200, theme="dark")
    high = parsed(c, height=300)
    fixed = parsed(c, width=800, height=100)
    w, h = (float(base.get(key)) for key in ("width", "height"))
    assert float(wide.get("height")) == pytest.approx(1200 * h / w)
    assert float(high.get("width")) == pytest.approx(300 * w / h)
    assert (fixed.get("width"), fixed.get("height")) == ("800", "100")
    for image in [wide, high, fixed]:
        assert image.get("viewBox") == base.get("viewBox")
        assert image.get("preserveAspectRatio") == "xMidYMid meet"
    # Transparent page; themed fills are limited to diagram symbols and actual wires.
    assert base.findall("s:rect", S) == []
    assert base.find("s:defs/s:style", S).text != wide.find("s:defs/s:style", S).text


@pytest.mark.parametrize(
    "kwargs",
    [
        {"width": 0},
        {"height": -1},
        {"width": float("nan")},
        {"height": float("inf")},
        {"height": True},
        {"theme": "purple"},
    ],
)
def test_invalid_viewport_or_theme_fails_before_rendering(kwargs):
    with pytest.raises(ValueError):
        render_svg(load_wiring(EXAMPLES / "reversed-cable.json"), **kwargs)


def test_factory_bridge_between_rack_rows():
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {
                "R": {
                    "kind": "rack",
                    "label": "Common feeds",
                    "terminals": {"1": {}, "2": {}, "3": {}},
                    "internal_groups": [["1", "3"]],
                }
            },
        }
    )
    svg = parsed(circuit)
    bridge = svg.find(".//s:g[@data-component-id='R']/s:g[@data-internal-group]", S)
    assert bridge is not None
    assert len(bridge.findall("s:line", S)) == 1
    dots = bridge.findall("s:circle", S)
    assert {float(dot.get("cy")) for dot in dots} == {63.0, 127.0}
    assert svg.find(".//s:g[@data-jumper-bar-id]", S) is None


def port_document():
    return {
        "schema_version": 1,
        "components": {
            "CTRL": {"label": "Controller", "terminals": {}, "ports": {"E0": {"label": "Feeder"}}},
            "MOTOR": {"label": "Feed motor", "terminals": {}, "ports": {"lead": {}}},
        },
        "cables": {
            "H1": {
                "ends": [
                    {"component": "CTRL", "port": "E0"},
                    {"component": "MOTOR", "port": "lead"},
                ],
                "colors": ["black"],
            },
        },
    }


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_whole_jacket_ends_at_both_plug_backs_without_inventing_contacts(theme):
    circuit = Circuit.from_dict(port_document())
    layout = auto_route(circuit)
    svg = parsed(circuit, layout, theme=theme)
    ports = svg.findall(".//s:g[@data-port-id]", S)
    assert [g.get("data-port-id") for g in ports] == ["E0", "lead"]
    assert all(g.get("data-port-style") == "plug" for g in ports)
    assert all(svg.find(f".//s:g[@data-housing-for='{g.get('id')}']", S) is not None for g in ports)
    assert len({g.get("id") for g in ports}) == 2
    assert svg.find(".//s:g[@data-wire-id]", S) is None
    assert svg.find(".//s:g[@data-terminal-id]", S) is None
    (cable,) = svg.findall(".//s:g[@data-cable-id]", S)
    assert cable.get("data-cable-id") == "H1"
    assert cable.find("s:desc", S).text == "CTRL / E0 — MOTOR / lead"
    assert [label.text for label in cable.findall("s:text", S)] == ["H1 · black jacket"]
    assert cable.findall("s:rect", S) == []  # Breakout caps belong to exposed cores.
    d = cable.find("s:path", S).get("d").split()
    start_x, end_x = float(d[1]), float(d[-1])
    path = layout.cables["H1"]
    assert abs(start_x - path[0][0]) == 64
    assert abs(end_x - path[-1][0]) == 64
    assert {path[0], path[-1]} == {
        layout.boxes[e.component].ports[e.port].point for e in circuit.cables["H1"].ends
    }


def test_known_contacts_belong_visually_to_the_port_without_a_phantom_wire():
    document = port_document()
    for component, port in [("CTRL", "E0"), ("MOTOR", "lead")]:
        document["components"][component]["terminals"] = {"1": {"label": "A"}, "2": {"label": "B"}}
        document["components"][component]["ports"][port]["terminals"] = ["1", "2"]
    document["wires"] = {
        "W1": {
            "cable": "H1",
            "core_id": "1",
            "colors": ["red"],
            "ends": [
                {"component": "MOTOR", "terminal": "2"},
                {"component": "CTRL", "terminal": "1"},
            ],
        }
    }
    svg = parsed(Circuit.from_dict(document))
    ctrl = svg.find(".//s:g[@data-component-id='CTRL']/s:g[@data-port-id='E0']", S)
    assert [g.get("data-terminal-id") for g in ctrl.findall("s:g[@data-terminal-id]", S)] == [
        "1",
        "2",
    ]
    assert svg.find(".//s:g[@data-internal-group]", S) is None
    assert len(svg.findall(".//s:g[@data-cable-id]", S)) == 1
    (wire,) = svg.findall(".//s:g[@data-wire-id]", S)
    assert [e.text for e in wire.findall("s:text", S)] == ["1 · red", "1 · red"]


def test_direct_jacket_meets_plain_wall_and_keeps_untraced_core_addressable():
    document = port_document()
    document["components"]["MOTOR"].pop("ports")
    ends = [{"component": "CTRL", "port": "E0"}, {"component": "MOTOR"}]
    document["cables"]["H1"]["ends"] = ends
    document["wires"] = {"hidden": {"cable": "H1", "ends": ends, "core_id": "1"}}
    circuit = Circuit.from_dict(document)
    layout = auto_route(circuit)
    svg = parsed(circuit, layout)
    (port,) = svg.findall(".//s:g[@data-port-id]", S)
    assert port.get("data-port-style") == "plug"
    (jacket,) = svg.findall(".//s:g[@data-cable-id]", S)
    assert jacket.find("s:desc", S).text == "CTRL / E0 — MOTOR"
    stroke = jacket.find("s:path", S)
    assert stroke.get("stroke-linecap") == "butt"
    assert float(stroke.get("d").split()[-1]) == layout.boxes["MOTOR"].x
    assert jacket.find("s:rect", S) is None
    core = jacket.find("s:g[@data-wire-id='hidden']", S)
    assert core.find("s:title", S).text == "hidden · H1"
    assert core.find("s:path", S) is None
    assert svg.find(".//*[@data-terminal-id]", S) is None


def test_partial_layout_does_not_attach_plug_to_an_omitted_wire():
    document = port_document()
    document.pop("cables")
    for component, port in [("CTRL", "E0"), ("MOTOR", "lead")]:
        document["components"][component]["terminals"] = {"1": {}}
        document["components"][component]["ports"][port]["terminals"] = ["1"]
    document["wires"] = {
        "W": {"ends": [{"component": name, "terminal": "1"} for name in ("CTRL", "MOTOR")]}
    }
    circuit = Circuit.from_dict(document)
    layout = auto_route(circuit)
    layout.wires.clear()
    svg = parsed(circuit, layout)
    assert all(g.get("data-port-style") == "socket" for g in svg.findall(".//*[@data-port-id]", S))
    assert svg.find(".//*[@data-housing-for]", S) is None


@pytest.mark.parametrize(("theme", "ctrl_x"), [("light", 600), ("dark", 0)])
def test_cutaway_groups_contacts_at_existing_wire_landings(theme, ctrl_x):
    document = port_document()
    for component in document["components"].values():
        component["terminals"] = {"1": {}, "2": {}, "3": {}}
    # Contacts on the controller are inferred from the physical cable.
    document["components"]["MOTOR"]["ports"]["lead"]["terminals"] = ["1", "2", "3"]
    document["wires"] = {
        f"W{i}": {
            "cable": "H1",
            "colors": colors,
            "ends": [{"component": device, "terminal": str(i)} for device in ("MOTOR", "CTRL")],
        }
        for i, colors in enumerate((["brown"], ["blue"], ["green", "yellow"]), start=1)
    }
    circuit = Circuit.from_dict(document)
    layout = auto_route(
        circuit, {"CTRL": Placement(ctrl_x, 0), "MOTOR": Placement(600 - ctrl_x, 0)}
    )
    legacy = parsed(circuit, layout, theme=theme, cutaway_ports=[])
    svg = parsed(circuit, layout, theme=theme, cutaway_ports=(PortEndpoint("CTRL", "E0"),))
    port_path = ".//s:g[@data-component-id='CTRL']/s:g[@data-port-id='E0']"
    port = svg.find(port_path, S)
    assert port.get("data-port-style") == "cutaway"
    assert port.get("id") == legacy.find(port_path, S).get("id")
    assert not legacy.findall(".//*[@data-port-style='cutaway']", S)
    motor_port = ".//s:g[@data-component-id='MOTOR']/s:g[@data-port-id='lead']"
    assert ET.tostring(svg.find(motor_port, S)) == ET.tostring(legacy.find(motor_port, S))

    pins = port.findall("s:g[@data-terminal-id]", S)
    assert [pin.get("data-terminal-id") for pin in pins] == ["1", "2", "3"]
    for pin in pins:
        circle = pin.find("s:circle", S)
        point = float(circle.get("cx")), float(circle.get("cy"))
        assert point == layout.boxes["CTRL"].pins[pin.get("data-terminal-id"), None].point
    middle_label = pins[1].find("s:text", S)
    legend = next(label for label in port.findall("s:text", S) if label.text == "Feeder")
    assert float(legend.get("y")) == pytest.approx(float(middle_label.get("y")), abs=2)
    divider = port.find("s:line", S)
    assert divider.get("x1") == divider.get("x2")
    assert float(divider.get("y1")) <= float(pins[0].find("s:circle", S).get("cy"))
    assert float(divider.get("y2")) >= float(pins[-1].find("s:circle", S).get("cy"))
    inward = 1 if ctrl_x else -1
    inner_x = float(divider.get("x1"))
    assert inward * (inner_x - float(middle_label.get("x"))) > 0
    assert inward * (float(legend.get("x")) - inner_x) > 0
    assert port.find("s:rect", S) is None  # Every core lands on a contact.

    for key in circuit.wires:
        paths = f".//s:g[@data-wire-id='{key}']/s:path"
        original = {(p.get("d"), p.get("stroke")) for p in legacy.findall(paths, S)}
        actual = {(p.get("d"), p.get("stroke")) for p in svg.findall(paths, S)}
        assert original and original <= actual
    housing = svg.find(f".//s:g[@data-housing-for='{port.get('id')}']", S)
    routes = svg.find("s:g[@id='routes']", S)
    order = list(svg.iter())
    assert housing is not None and order.index(housing) < order.index(routes)


@pytest.mark.parametrize(("inward", "theme"), [(1, "light"), (-1, "dark")])
def test_cutaway_heading_keeps_divider_beside_all_contact_rows(inward, theme):
    circuit = load_wiring(EXAMPLES / "cutaway-inlet.json")
    places = {
        "J1": Placement(-600 * inward, 0),
        "PS1": Placement(0, 0),
        "U1": Placement(600 * inward, 0),
    }
    layout = auto_route(circuit, places)
    port = parsed(circuit, layout, theme=theme).find(".//*[@data-port-id='AC']", S)
    rows = port.findall("s:g[@data-terminal-id]", S)
    assert len(rows) == 3
    levels = [float(row.find("s:circle", S).get("cy")) for row in rows]
    name = next(t for t in port.findall("s:text", S) if t.text == "AC inlet")
    assert float(name.get("y")) < min(levels)
    (divider,) = port.findall("s:line", S)
    assert divider.get("x1") == divider.get("x2")
    assert float(divider.get("y1")) < min(levels) <= max(levels) < float(divider.get("y2"))
    assert all(
        inward * (float(divider.get("x1")) - float(row.find("s:text", S).get("x"))) > 0
        for row in rows
    )


def test_rack_port_divider_leaves_each_feedthrough_clear():
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {
                "TB": {
                    "kind": "rack",
                    "label": "Rack",
                    "terminals": {"1": {}, "2": {}},
                    "ports": {"field": {"terminals": ["1", "2"]}},
                },
                "X": {"label": "Switch", "terminals": {"1": {}}},
            },
            "wires": {
                "W1": {
                    "ends": [
                        {"component": "X", "terminal": "1"},
                        {"component": "TB", "terminal": "1", "side": "a"},
                    ]
                }
            },
        }
    )
    layout = auto_route(
        circuit, {"TB": Placement(500, 0, port_sides={"field": "left"}), "X": Placement(0, 0)}
    )
    port = parsed(circuit, layout).find(".//*[@data-port-id='field']", S)
    levels = [layout.boxes["TB"].pins[key, "a"].point[1] for key in ("1", "2")]
    segments = port.findall("s:line", S)
    assert len(segments) == 3
    assert len({s.get(axis) for s in segments for axis in ("x1", "x2")}) == 1
    for level, before, after in zip(levels, segments, segments[1:]):
        assert float(before.get("y1")) < float(before.get("y2")) < level
        assert level < float(after.get("y1")) < float(after.get("y2"))


def test_cutaway_selection_styles_only_the_selected_port():
    circuit = Circuit.from_dict(port_document())
    svg = parsed(circuit, cutaway_ports={PortEndpoint("CTRL", "E0")})
    path = ".//s:g[@data-component-id='CTRL']/s:g[@data-port-id='E0']"
    assert svg.find(path, S).get("data-port-style") == "plug"
    assert svg.find(".//s:g[@data-port-id='lead']", S).get("data-port-style") is None
    assert parsed(circuit).find(".//s:g[@data-port-id='lead']", S).get("data-port-style") == "plug"


def test_intact_jacket_uses_port_heading_for_untraced_known_contact_inventory():
    document = port_document()
    controller = document["components"]["CTRL"]
    controller["terminals"] = {"1": {}, "2": {}}
    controller["ports"]["E0"]["terminals"] = ["1", "2"]
    circuit = Circuit.from_dict(document)
    layout = auto_route(circuit)
    svg = parsed(circuit, layout, cutaway_ports=[PortEndpoint("CTRL", "E0")])
    port = svg.find(".//s:g[@data-component-id='CTRL']/s:g[@data-port-id='E0']", S)
    assert port.get("data-port-style") == "plug"
    assert port.find("s:rect", S) is None
    assert [p.get("data-terminal-id") for p in port.findall("s:g", S)] == ["1", "2"]
    assert port.find("s:text", S).get("y") == str(layout.cables["H1"][0][1] + 4.5)


@pytest.mark.parametrize("side", ["left", "right"])
def test_unused_port_keeps_its_empty_socket_and_contact_inventory(side):
    document = port_document()
    controller = document["components"]["CTRL"]
    controller["terminals"] = {"1": {}}
    controller["ports"]["E0"]["terminals"] = ["1"]
    circuit = Circuit.from_dict({"schema_version": 1, "components": {"CTRL": controller}})
    layout = auto_route(circuit, {"CTRL": Placement(0, 0, port_sides={"E0": side})})
    svg = parsed(circuit, layout, cutaway_ports=[PortEndpoint("CTRL", "E0")])
    port = svg.find(".//s:g[@data-port-id='E0']", S)
    assert port.get("data-port-style") == "socket"
    assert port.find("s:rect", S) is not None
    assert port.find("s:g[@data-terminal-id='1']", S) is not None
    assert svg.find(".//*[@data-housing-for]", S) is None


@pytest.mark.parametrize("end", [PortEndpoint("absent", "E0"), PortEndpoint("CTRL", "absent")])
def test_unknown_cutaway_port_is_reported(end):
    with pytest.raises(ValueError, match="absent"):
        render_svg(Circuit.from_dict(port_document()), cutaway_ports=[end])


def test_three_conductors_meet_at_one_labeled_splice_sleeve():
    document = {
        "schema_version": 1,
        "components": {k: {"label": k, "terminals": {"1": {}}} for k in ("J1", "J2", "J3")},
        "splices": {"S1": {"label": "Common return"}},
        "wires": {
            f"W{i}": {
                "ends": [{"component": f"J{i}", "terminal": "1"}, {"splice": "S1"}],
                "colors": [color],
            }
            for i, color in enumerate(["green", "yellow", "blue"], start=1)
        },
    }
    circuit = Circuit.from_dict(document)
    layout = auto_route(circuit)
    svg = parsed(circuit, layout)
    (joint,) = svg.findall(".//s:g[@data-splice-id]", S)
    assert joint.get("data-splice-id") == "S1"
    (sleeve,) = joint.findall("s:rect", S)
    width, height = (float(sleeve.get(axis)) for axis in ("width", "height"))
    stroke = float(sleeve.get("stroke-width"))
    assert (width + stroke, height + stroke) == (42, 8)
    center = float(sleeve.get("x")) + width / 2, float(sleeve.get("y")) + height / 2
    assert center == layout.splices["S1"]
    assert all(paths[0][-1] == center for paths in layout.wires.values())
    strokes = svg.findall(".//s:g[@data-wire-id]/s:path", S)
    assert width > height > max(float(path.get("stroke-width")) for path in strokes)
    assert 0 < float(sleeve.get("rx")) <= height / 2
    assert joint.find("s:circle", S) is None
    assert joint.find("s:text", S).text == "S1 · Common return"
    assert [g.get("data-component-id") for g in svg.findall(".//s:g[@data-component-id]", S)] == [
        "J1",
        "J2",
        "J3",
    ]


def test_trace_to_splice_keeps_port_continuation_in_same_cable_group():
    doc = port_document()
    doc["components"]["CTRL"]["terminals"] = {"p": {}}
    doc["splices"] = {"joint": {}}
    doc["wires"] = {
        "seg": {
            "cable": "H1",
            "ends": [{"component": "CTRL", "terminal": "p"}, {"splice": "joint"}],
        }
    }
    circuit = Circuit.from_dict(doc)
    layout = auto_route(circuit)
    svg = parsed(circuit, layout)
    (lead,) = layout.port_leads["H1"]
    assert layout.boxes["MOTOR"].ports["lead"].point in (lead[0], lead[-1])
    (jacket,) = svg.findall(".//s:g[@data-cable-id]", S)
    assert (
        len(jacket.findall("s:path", S)) == 4
    )  # Casing + centerline on the trunk and the port continuation.
    assert [label.text for label in jacket.findall("s:text", S)] == ["H1 · black jacket"]
    assert svg.find(".//s:g[@data-port-id='E0']/s:g[@data-terminal-id='p']", S) is not None


def test_same_port_id_gets_distinct_svg_identity_on_each_device():
    doc = port_document()
    doc["components"]["MOTOR"]["ports"] = {"E0": {}}
    doc["cables"]["H1"]["ends"][1]["port"] = "E0"
    svg = parsed(Circuit.from_dict(doc))
    ports = svg.findall(".//s:g[@data-port-id='E0']", S)
    assert len({g.get("id") for g in ports}) == 2


def test_port_continuation_does_not_hop_over_its_own_jacket():
    from wiring_atlas._svg_geometry import Crossings, Trace

    trunk = Trace("cable", "C1", ((0, 20), (80, 20)), 14)
    extension = Trace("port-lead", "C1", ((20, 0), (20, 40)), 14)
    other = Trace("cable", "C2", ((60, 0), (60, 40)), 14)
    crossings = Crossings([trunk, extension, other])
    assert crossings.path(trunk, 0).count(" A ") == 1
    assert 1 not in crossings.hidden_by
    assert 2 in crossings.hidden_by
