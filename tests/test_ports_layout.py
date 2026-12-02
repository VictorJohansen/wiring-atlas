import json
from itertools import pairwise

import pytest

from wiring_atlas import (
    Circuit,
    Placement,
    RouteError,
    auto_place,
    auto_route,
    build_route,
    layout_from_dict,
    layout_to_dict,
)


def harness(wires=None, splices=None):
    return Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {
                "CTRL": {
                    "label": "Controller",
                    "ports": {"E0": {"terminals": ["2", "1"]}},
                    "terminals": {"1": {}, "2": {}, "7": {}},
                },
                "M": {"label": "Motor", "ports": {"lead": {}}, "terminals": {"a": {}, "b": {}}},
            },
            "cables": {
                "H": {
                    "ends": [
                        {"component": "M", "port": "lead"},
                        {"component": "CTRL", "port": "E0"},
                    ]
                }
            },
            "wires": wires or {},
            "splices": splices or {},
        }
    )


def test_port_only_jacket_lands_on_port_pins_in_declared_end_order():
    circuit = harness()
    layout = auto_route(circuit)
    assert layout.wires == {}
    a = layout.boxes["M"].ports["lead"]
    b = layout.boxes["CTRL"].ports["E0"]
    assert layout.cables["H"] == (a.point, b.point)
    assert layout.boxes["CTRL"].port_terminals["E0"] == ("2", "1")
    assert (
        layout.boxes["CTRL"].pins["2", None].point[1]
        < layout.boxes["CTRL"].pins["1", None].point[1]
    )
    assert layout_from_dict(circuit, layout_to_dict(layout)) == layout
    with pytest.raises(RouteError, match="must land on both port anchors"):
        auto_route(circuit, cable_ends={"H": [(0, 0), (100, 0)]})


def test_recorded_cores_group_by_port_even_when_endpoint_orders_differ():
    circuit = harness(
        {
            "W1": {
                "cable": "H",
                "ends": [
                    {"component": "CTRL", "terminal": "1"},
                    {"component": "M", "terminal": "b"},
                ],
            },
            "W2": {
                "cable": "H",
                "ends": [
                    {"component": "M", "terminal": "a"},
                    {"component": "CTRL", "terminal": "2"},
                ],
            },
        }
    )
    layout = auto_route(circuit)
    assert layout.port_leads == {}
    assert layout.boxes["M"].port_terminals["lead"] == ("b", "a")
    for wire in circuit.wires.values():
        for i, e in enumerate(wire.ends):
            points = layout.wires[wire.id][i]
            assert points[0] == layout.boxes[e.component].pins[e.terminal, None].point
            assert points[-1][0] == layout.cables["H"][0 if e.component == "M" else -1][0]
    assert layout_from_dict(circuit, layout_to_dict(layout)) == layout


def test_four_core_fan_staggers_turns_on_both_faces_and_keeps_reversed_contacts():
    contacts = ["1", "2", "3", "4"]
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {
                part: {
                    "label": part,
                    "ports": {"socket": {"terminals": contacts}},
                    "terminals": {pin: {} for pin in contacts},
                }
                for part in ("A", "B")
            },
            "cables": {
                "C": {"ends": [{"component": part, "port": "socket"} for part in ("A", "B")]}
            },
            "wires": {
                pin: {
                    "cable": "C",
                    "ends": [
                        {"component": "A", "terminal": pin},
                        {"component": "B", "terminal": mate},
                    ],
                }
                for pin, mate in zip(contacts, reversed(contacts))
            },
        }
    )
    places = {"A": Placement(0, 30), "B": Placement(760, 0)}
    layout = auto_route(circuit, places)
    for face, part in enumerate(("A", "B")):
        cap = layout.cables["C"][0 if face == 0 else -1]
        cap_leads = {}
        for wire in circuit.wires.values():
            pin = wire.ends[face].terminal
            start, first_turn, last_turn, end = layout.wires[wire.id][face]
            assert start == layout.boxes[part].pins[pin, None].point
            assert first_turn[0] == last_turn[0] and end[0] == cap[0]
            cap_leads[pin] = abs(end[0] - last_turn[0])
        assert cap_leads["1"] < cap_leads["2"]
        assert cap_leads["4"] < cap_leads["3"]

    # An explicit arm can take a different clear lane from its automatic one.
    start, _, _, end = layout.wires["1"][0]
    mid = (start[0] + end[0]) / 2
    bends = [(mid, start[1]), (mid, end[1])]
    manual = auto_route(circuit, places, fanout_bends={("1", 0): bends})
    assert manual.wires["1"][0] == (start, *bends, end)


def test_partial_core_preserves_untraced_port_and_splice_as_distinct_landings():
    circuit = harness(
        {"W": {"cable": "H", "ends": [{"splice": "S"}, {"component": "CTRL", "terminal": "2"}]}},
        {"S": {}},
    )
    layout = auto_route(circuit, splice_positions={"S": (495, 220)})
    assert layout.splices["S"] == (495, 220)
    assert layout.wires["W"][0][0] == layout.splices["S"]
    assert layout.port_leads["H"][0][-1] == layout.boxes["M"].ports["lead"].point
    assert layout_from_dict(circuit, json.loads(json.dumps(layout_to_dict(layout)))) == layout


def test_distinct_splices_in_a_pair_of_jackets_are_individual_joints():
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "splices": {"S1": {}, "S2": {}},
            "components": {
                cid: {"label": cid, "terminals": {"1": {}, "2": {}}} for cid in ("A", "B")
            },
            "cables": {"C1": {}, "C2": {}},
            "wires": {
                f"{cid}{n}": {
                    "cable": cable,
                    "ends": [{"component": cid, "terminal": str(n)}, {"splice": f"S{n}"}],
                }
                for cid, cable in (("A", "C1"), ("B", "C2"))
                for n in (1, 2)
            },
        }
    )
    layout = auto_route(circuit)
    assert set(layout.boxes) == {"A", "B"}
    assert layout.splices["S1"] != layout.splices["S2"]
    for n in (1, 2):
        assert layout.wires[f"A{n}"][1][0] == layout.wires[f"B{n}"][1][0] == layout.splices[f"S{n}"]
    assert layout == layout_from_dict(circuit, layout_to_dict(layout))


@pytest.mark.parametrize(
    ("target_y", "splice", "bends"),
    [
        (0, (300, 63), []),
        (30, (300, 93), [(316, 63), (316, 93)]),
    ],
    ids=["through-center", "bend-inside-sleeve-end"],
)
def test_unrelated_splice_sleeve_blocks_manual_wire(target_y, splice, bends):
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "splices": {"unrelated": {}},
            "components": {cid: {"label": cid, "terminals": {"1": {}}} for cid in ("A", "B")},
            "wires": {
                "W": {
                    "ends": [
                        {"component": "A", "terminal": "1"},
                        {"component": "B", "terminal": "1"},
                    ]
                }
            },
        }
    )
    places = {"A": Placement(0, 0), "B": Placement(500, target_y)}
    splice_positions = {"unrelated": splice}
    with pytest.raises(RouteError, match="splice"):
        build_route(circuit, places, "W", bends, splice_positions=splice_positions)
    assert len(auto_route(circuit, places, splice_positions=splice_positions).wires["W"][0]) > 2


def test_isolated_components_pack_into_multiple_rows_and_columns():
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {str(i): {"label": "Part", "terminals": {}} for i in range(15)},
        }
    )
    positions = auto_place(circuit)
    assert 1 < len({p.y for p in positions.values()}) < len(positions)
    assert 1 < len({p.x for p in positions.values()}) < len(positions)
    assert positions == auto_place(circuit)
    rects = [box.rect for box in auto_route(circuit).boxes.values()]
    for i, (x, y, r, b) in enumerate(rects):
        assert all(
            r <= ox or ot >= b or oright <= x or ob <= y for ox, ot, oright, ob in rects[i + 1 :]
        )


def test_rack_with_port_keeps_feedthrough_pairs_at_same_height_after_flip():
    data = {
        "schema_version": 1,
        "components": {
            "TB": {
                "kind": "rack",
                "label": "Rack",
                "terminals": {"1": {}, "2": {}},
                "ports": {"field": {"terminals": ["2"]}},
            },
            "X": {"label": "external", "kind": "external", "ports": {"L": {}}},
        },
        "cables": {
            "H": {"ends": [{"component": "X", "port": "L"}, {"component": "TB", "port": "field"}]}
        },
    }
    c = Circuit.from_dict(data)
    for flipped in (True, False):
        layout = auto_route(c, {"TB": Placement(0, 0, flipped=flipped)})
        for k in ("1", "2"):
            a, b = (layout.boxes["TB"].pins[k, s] for s in ("a", "b"))
            assert a.side != b.side and a.point[1] == b.point[1]
        assert layout_from_dict(c, layout_to_dict(layout)) == layout


def test_moving_an_untraced_jacket_does_not_pin_its_ports_to_old_coordinates():
    c = harness()
    first = auto_route(c)
    doc = layout_to_dict(first)
    assert "H" not in doc["cable_ends"]
    doc["placements"]["M"]["y"] += 80
    del doc["cable_bends"]["H"]
    moved = layout_from_dict(c, doc)
    assert moved.cables["H"][0] == moved.boxes["M"].ports["lead"].point
    assert moved.cables["H"][0] != first.cables["H"][0]


def test_three_motor_jackets_fan_to_separate_lanes_without_crossing_or_skimming_boxes():
    parts = {"CTRL": {"label": "Controller", "ports": {name: {} for name in ("P1", "P2", "P3")}}}
    cables = {}
    for port, name in (("P1", "first"), ("P2", "middle"), ("P3", "last")):
        parts[name] = {"label": name, "ports": {"lead": {}}}
        cables[name] = {
            "ends": [{"component": "CTRL", "port": port}, {"component": name, "port": "lead"}]
        }
    c = Circuit.from_dict({"schema_version": 1, "components": parts, "cables": cables})
    l = auto_route(c)
    assert len(l.cables["first"]) == 2
    mid, last = l.cables["middle"], l.cables["last"]
    assert len(mid) == len(last) == 4
    assert mid[1][0] - last[1][0] >= 20
    assert last[1][0] < l.boxes["middle"].x - 22


@pytest.mark.parametrize("port", [False, True], ids=["direct", "socket"])
def test_jacket_lands_at_unknown_end_and_fans_only_to_confirmed_terminals(port):
    landing = {"component": "A", **({"port": "out"} if port else {})}
    c = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {
                "A": {"label": "Source", "ports": {"out": {}} if port else {}},
                "B": {"label": "Device", "terminals": {"1": {}, "2": {}}},
            },
            "cables": {"H": {"ends": [landing, {"component": "B"}]}},
            "wires": {
                "W1": {"ends": [{"component": "B", "terminal": "1"}, landing], "cable": "H"},
                "W2": {"ends": [landing, {"component": "B", "terminal": "2"}], "cable": "H"},
            },
        }
    )
    for flipped in (False, True):
        layout = auto_route(c, {"A": Placement(0, 0, flipped=flipped)})
        box = layout.boxes["A"]
        anchor = box.ports["out"] if port else box.cable_entries["H", 0]
        assert not box.pins
        assert layout.jacket_landings == {("H", 0): anchor}
        assert layout.cables["H"][0] == anchor.point
        assert not layout.boxes["B"].cable_entries
        assert layout.wires["W1"][1] == layout.wires["W2"][0] == ()
        assert layout.wires["W1"][0][0] == layout.boxes["B"].pins["1", None].point
        assert layout.wires["W2"][1][0] == layout.boxes["B"].pins["2", None].point
        doc = layout_to_dict(layout)
        assert doc["cable_ends"]["H"] == [None, list(layout.cables["H"][-1])]
        assert doc["fanout_bends"]["W1"].keys() == {"0"}
        assert layout_from_dict(c, json.loads(json.dumps(doc))) == layout
        doc["placements"]["A"]["y"] += 50
        del doc["cable_bends"]["H"]
        moved = layout_from_dict(c, doc)
        assert moved.cables["H"][0][1] == anchor.point[1] + 50
    with pytest.raises(RouteError, match="unknown cable fan-out"):
        auto_route(c, fanout_bends={("W1", 1): []})
    with pytest.raises(RouteError, match="must land on its cable anchor"):
        auto_route(c, cable_ends={"H": [(1234, 456), None]})


def test_two_intact_direct_cables_share_a_component_without_sharing_an_entry():
    c = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {"A": {"label": "Enclosure"}, "B": {"label": "Field"}},
            "cables": {k: {"ends": [{"component": "A"}, {"component": "B"}]} for k in ("C", "D")},
        }
    )
    layout = auto_route(c)
    for i, key in enumerate(("A", "B")):
        box = layout.boxes[key]
        assert not box.pins and not box.ports
        assert box.cable_entries["C", i].point != box.cable_entries["D", i].point
        for cable in c.cables:
            assert layout.cables[cable][0 if i == 0 else -1] == box.cable_entries[cable, i].point
    doc = layout_to_dict(layout)
    assert doc["cable_ends"] == {}
    assert layout_from_dict(c, doc) == layout


def test_partially_traced_cable_end_renders_its_known_arms_only():
    unknown = {"component": "M", "port": "lead"}
    c = harness(
        {
            "full": {
                "cable": "H",
                "ends": [
                    {"component": "CTRL", "terminal": "1"},
                    {"component": "M", "terminal": "a"},
                ],
            },
            "partial": {"cable": "H", "ends": [unknown, {"component": "CTRL", "terminal": "2"}]},
        }
    )
    layout = auto_route(c)
    assert layout.wires["partial"][0] == ()
    assert layout.wires["full"][1][0] == layout.boxes["M"].pins["a", None].point
    assert len(layout.wires["partial"][1]) >= 2
    assert not layout.jacket_landings and not layout.port_leads
    assert layout_from_dict(c, layout_to_dict(layout)) == layout


def terminal_bank(side, obstruction=None):
    terminals = {f"T{n}": {} for n in range(1, 10)}
    inlet = {"component": "charger", "port": "AC"}
    components = {
        "supply": {"label": "Supply", "terminals": terminals},
        "charger": {"label": "Charger", "ports": {"AC": {}}},
    }
    places = {
        "supply": Placement(0, 0, terminal_sides=dict.fromkeys(terminals, side)),
        "charger": Placement(700 if side == "left" else -700, 0, port_sides={"AC": side}),
    }
    if obstruction:
        components["blocker"] = {"label": "Blocker", "terminals": {"1": {}}}
        places["blocker"] = Placement(*obstruction)
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": components,
            "cables": {"lead": {"ends": [{"component": "supply"}, inlet]}},
            "wires": {
                key: {
                    "cable": "lead",
                    "ends": [{"component": "supply", "terminal": terminal}, inlet],
                }
                for key, terminal in (("earth", "T7"), ("neutral", "T8"), ("live", "T9"))
            },
        }
    )
    return circuit, places


@pytest.mark.parametrize("side", ["left", "right"])
def test_back_facing_bank_keeps_each_core_in_front_and_wraps_the_jacket(side):
    circuit, places = terminal_bank(side)
    layout = auto_route(circuit, places)
    cap, adjacent, *_, landing = layout.cables["lead"]
    sign = -1 if side == "left" else 1
    bank = layout.boxes["supply"].pins
    wall, middle = bank["T8", None].point
    assert (cap[0] - wall) * sign > 0 and cap[1] == middle
    assert (adjacent[0] - cap[0]) * sign > 0
    assert landing == layout.boxes["charger"].ports["AC"].point
    for paths in layout.wires.values():
        assert paths[1] == ()
        assert all(0 <= (x - wall) * sign <= (cap[0] - wall) * sign for x, _ in paths[0])
        assert paths[0][-1][0] == cap[0]
    assert layout_from_dict(circuit, layout_to_dict(layout)) == layout


def test_obstructed_bank_uses_shorter_reach_or_an_exterior_breakout():
    circuit, places = terminal_bank("left")
    preferred = auto_route(circuit, places).cables["lead"][0]
    circuit, places = terminal_bank("left", obstruction=(-294, 244))
    narrower = auto_route(circuit, places)
    cap = narrower.cables["lead"][0]
    assert preferred[0] < cap[0] < 0
    assert cap[0] > narrower.boxes["blocker"].rect[2]
    circuit, places = terminal_bank("left", obstruction=(-216, 244))
    boxed_in = auto_route(circuit, places)
    assert boxed_in.cables["lead"][0][1] > boxed_in.boxes["supply"].rect[3]
    assert layout_from_dict(circuit, layout_to_dict(boxed_in)) == boxed_in


def test_manual_jacket_from_before_bank_routing_keeps_implicit_or_explicit_breakout():
    circuit, places = terminal_bank("left")
    # This is the valid outward-facing trunk saved by the previous layout algorithm.
    bends = {"lead": [(455, 365), (455, 63)]}
    for overrides in ({}, {"lead": [(210, 365), None]}):
        layout = auto_route(circuit, places, cable_bends=bends, cable_ends=overrides)
        assert layout.cables["lead"] == ((210, 365), (455, 365), (455, 63), (700, 63))
        assert layout_from_dict(circuit, layout_to_dict(layout)) == layout


def test_saved_bank_routes_remain_valid_when_a_box_moves_close_to_the_fanout():
    circuit, places = terminal_bank("left", obstruction=(-1000, 500))
    layout = auto_route(circuit, places)
    saved = layout_to_dict(layout)
    # The box enters the automatic placement margin, five units above the top core.
    top_core_y = layout.boxes["supply"].pins["T7", None].point[1]
    saved["placements"]["blocker"].update(x=-216, y=top_core_y - 5 - layout.boxes["blocker"].height)
    restored = layout_from_dict(circuit, saved)
    assert restored.cables == layout.cables
    assert restored.wires == layout.wires


@pytest.mark.parametrize("through_first", [True, False])
def test_unrelated_jacket_leaves_clear_space_at_a_core_breakout(through_first):
    terminals = {"1": {}, "2": {}}
    ports = [{"component": part, "port": "p"} for part in ("upper", "lower")]
    cores = {
        pin: {"cable": "fan", "ends": [{"component": part, "terminal": pin} for part in ("A", "B")]}
        for pin in terminals
    }
    intact = {"untraced": {"cable": "through", "ends": ports}}
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {
                **{part: {"label": part, "terminals": terminals} for part in ("A", "B")},
                **{part: {"label": part, "ports": {"p": {}}} for part in ("upper", "lower")},
            },
            "cables": {"through": {"ends": ports}, "fan": {}},
            "wires": {**intact, **cores} if through_first else {**cores, **intact},
        }
    )
    places = {
        "A": Placement(0, 0),
        "B": Placement(1050, 0),
        "upper": Placement(0, -300),
        "lower": Placement(628, 300),
    }
    caps = {"fan": [(400, 79), (800, 79)]}
    drawing = auto_route(circuit, places, cable_ends=caps)
    for (x, y), (ex, ey) in pairwise(drawing.cables["through"]):
        if x == ex and min(y, ey) <= 79 <= max(y, ey):
            # There must be room for the collar and the full arch before a
            # crossing. The old first-choice vertical lane was at x=412.
            assert x <= 380 or x >= 450
    assert layout_from_dict(circuit, layout_to_dict(drawing)) == drawing
    a, *_, b = drawing.cables["through"]
    fixed = [(412, a[1]), (412, b[1])]
    manual = auto_route(circuit, places, cable_ends=caps, cable_bends={"through": fixed})
    assert manual.cables["through"] == (a, *fixed, b)
