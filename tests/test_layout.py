from __future__ import annotations

import json
from itertools import pairwise

import pytest

from wiring_atlas.layout import Placement, RouteError, auto_place, auto_route, build_route
from wiring_atlas.model import Circuit, Component, Endpoint, Terminal, Wire
from wiring_atlas.routing import (
    Pin,
    _approach_cost,
    _approach_rects,
    _occupancy,
    plan_route,
    validate_route,
)


def pair(cabled=False):
    data = {
        "schema_version": 1,
        "components": {
            "J1": {"label": "Left jack", "terminals": {"1": {}, "2": {}, "3": {}}},
            "J2": {"label": "Right jack", "terminals": {"1": {}, "2": {}, "3": {}}},
        },
        "wires": {
            f"W{i}": {
                "ends": [
                    {"component": "J1", "terminal": str(i)},
                    {"component": "J2", "terminal": str(4 - i)},
                ]
            }
            for i in range(1, 4)
        },
    }
    if cabled:
        data["cables"] = {"C1": {}}
        for wire in data["wires"].values():
            wire["cable"] = "C1"
        # Endpoint order is arbitrary even on wires sharing a cable.
        data["wires"]["W2"]["ends"].reverse()
    return data


def test_manual_and_auto_share_the_entire_route_contract():
    c = Circuit.from_dict(pair())
    placements = auto_place(c)
    layout = auto_route(c, placements)
    for wire in c.wires.values():
        (route,) = layout.wires[wire.id]
        assert build_route(c, placements, wire.id, route[1:-1]) == route
        assert auto_route(c, placements, wire_bends={wire.id: route[1:-1]}).wires[wire.id] == (
            route,
        )
    with pytest.raises(RouteError, match="W1: segment 1.*diagonal"):
        auto_route(c, placements, wire_bends={"W1": []})
    assert len(build_route(c, placements, "W2", [])) == 2


def test_manual_route_checks_approach_and_each_segment():
    start, end = Pin((0, 0), "right"), Pin((100, 30), "left")
    assert validate_route(start, end, [(50, 0), (50, 30)]) == ((0, 0), (50, 0), (50, 30), (100, 30))
    with pytest.raises(RouteError, match="first segment"):
        validate_route(start, end, [(0, 30)])
    with pytest.raises(RouteError, match="last segment"):
        validate_route(start, end, [(100, 0)])
    with pytest.raises(RouteError, match="segment 2.*diagonal"):
        validate_route(start, end, [(25, 0), (50, 30)])
    with pytest.raises(RouteError, match="zero length"):
        validate_route(start, end, [(25, 0), (25, 0), (25, 30)])


def test_long_parallel_wires_separate_but_manual_straight_route_is_preserved():
    start, end = Pin((0, 4), "right"), Pin((300, 4), "left")
    occupied = [((0, 0), (300, 0))]
    path = plan_route(start, end, None, (), occupied.copy(), "second conductor")
    assert validate_route(start, end, path[1:-1]) == path
    for a, b in pairwise(path):
        if abs(a[0] - b[0]) > 40:
            assert abs(a[1]) >= 12
    assert plan_route(start, end, [], (), occupied.copy(), "fixed conductor") == (
        start.point,
        end.point,
    )


def test_crossing_cost_is_independent_of_search_grid_subdivision():
    occupied = [((0, -15), (0, 15))]
    left, center, right = (-20, 0), (0, 0), (20, 0)
    full = _occupancy(left, right, occupied)
    assert full > 0
    assert _occupancy(left, center, occupied) + _occupancy(center, right, occupied) == full


@pytest.mark.parametrize("tip", [(0, 20), (20, 0)])
def test_touching_an_unrelated_run_endpoint_costs_more_than_a_clean_crossing(tip):
    corner = (0, 0)
    used = [(corner, tip)]
    left, right = (-12, 0), (12, 0)
    proper = _occupancy(left, right, [((0, -20), (0, 20))])
    assert _occupancy(left, corner, used) > proper
    assert _occupancy(left, corner, used, landings=(corner,)) == 0
    assert _occupancy(left, right, used) == (
        _occupancy(left, corner, used) + _occupancy(corner, right, used)
    )


def test_bank_wire_can_turn_one_lane_inside_passing_traffic():
    bank = (Pin((0, 0), "right"), Pin((0, 32), "right"))
    end = Pin((200, -50), "left")
    local = _approach_rects(bank[1], end, [bank])
    passing = _approach_rects(Pin((-40, 16), "right"), end, [bank])
    # Both wires must avoid pin 1's immediate approach. Further from the
    # wall, a wire leaving pin 2 has a lane of its own to turn past pin 1.
    for approaches in (local, passing):
        assert _approach_cost((14, -10), (14, 10), approaches) > 0
    assert _approach_cost((32, -10), (32, 10), local) == 0
    assert _approach_cost((32, -10), (32, 10), passing) > 0


def test_close_facing_terminals_can_use_a_valid_crossing():
    start, end = Pin((0, 0), "right"), Pin((16, 0), "left")
    boxes = [(-20, -20, 0, 20), (16, -20, 36, 20)]
    used = [((8, -20), (8, 20))]
    assert plan_route(start, end, None, boxes, used, "close terminals") == (start.point, end.point)


def test_detour_leaves_space_for_a_later_lead_on_a_component_wall():
    used = []
    plan_route(
        Pin((0, 0), "right"),
        Pin((260, 70), "left"),
        None,
        [(100, -10, 200, 80)],
        used,
        "A",
        reserved_approaches=[[Pin((100, 0), "left")]],
    )
    # A wire will leave this terminal on the same row as A.
    assert _occupancy((86, 0), (100, 0), used) == 0


@pytest.fixture
def switch_approach():
    places = {
        "inlet": Placement(0, 0, terminal_sides={"1": "right"}),
        "rocker": Placement(496, 0, terminal_sides={"1": "left"}),
        "earth": Placement(496, 202, terminal_sides={"1": "right"}),
        "supply": Placement(1020, 0, terminal_sides={"1": "left"}),
    }
    circuit = Circuit(
        components={k: Component(k, k, {"1": Terminal("1")}) for k in places},
        wires={
            "PE": Wire("PE", (Endpoint("inlet", "1"), Endpoint("earth", "1"))),
            "switched": Wire("switched", (Endpoint("rocker", "1"), Endpoint("supply", "1"))),
        },
    )
    return circuit, places


@pytest.mark.parametrize("first_wire", ["PE", "switched"])
def test_unrelated_wire_clears_the_switch_approach_in_either_order(switch_approach, first_wire):
    circuit, places = switch_approach
    if first_wire == "switched":
        circuit = Circuit(circuit.components, dict(reversed(circuit.wires.items())))
    layout = auto_route(circuit, places)
    (earth,) = layout.wires["PE"]
    (switched,) = layout.wires["switched"]

    def touches(path, left, top, right, bottom):
        # For rectilinear segments, closed bounding boxes intersect exactly when the paths touch.
        return any(
            min(x1, x2) <= right
            and max(x1, x2) >= left
            and min(y1, y2) <= bottom
            and max(y1, y2) >= top
            for (x1, y1), (x2, y2) in pairwise(path)
        )

    # Two unrelated elbows previously met 14 units outside the switch at (482, 63).
    # Neither segment crossed the other's interior, so counting strict crossings missed it.
    for path, other in ((earth, switched), (switched, earth)):
        for x, y in path[1:-1]:
            assert not touches(other, x, y, x, y), f"bend {(x, y)} touches the other wire"
    x, y = layout.boxes["rocker"].pins["1", None].point
    assert not touches(earth, x - 14, y, x, y)


def test_manual_bends_and_intentional_shared_landings_keep_their_geometry(switch_approach):
    circuit, places = switch_approach
    # These explicit routes deliberately touch at their first bends.
    manual = {
        "PE": [(482, 63), (482, 197), (706, 197), (706, 265)],
        "switched": [(482, 63), (482, -5), (1006, -5), (1006, 63)],
    }
    shared = Wire("shared", (Endpoint("rocker", "1"), Endpoint("earth", "1")))
    circuit = Circuit(circuit.components, {**circuit.wires, "shared": shared})
    layout = auto_route(circuit, places, wire_bends=manual)
    for key, bends in manual.items():
        assert layout.wires[key][0][1:-1] == tuple(bends)
    assert layout.wires["shared"][0][0] == layout.wires["switched"][0][0]
    assert layout.wires["shared"][0][-1] == layout.wires["PE"][0][-1]


def test_manual_collinear_waypoints_do_not_open_gaps_for_later_wires():
    start, end = Pin((0, 0), "right"), Pin((300, 0), "left")
    waypoints = [(x, 0) for x in range(20, 300, 20)]
    plain, subdivided = [], []
    plan_route(start, end, [], (), plain, "plain wire")
    saved = plan_route(start, end, waypoints, (), subdivided, "wire with waypoints")
    assert saved == (start.point, *waypoints, end.point)
    assert _occupancy((100, -20), (100, 20), subdivided) == _occupancy((100, -20), (100, 20), plain)
    anchors = Pin((0, 4), "right"), Pin((300, 4), "left")
    assert plan_route(*anchors, None, (), subdivided, "neighbor") == plan_route(
        *anchors, None, (), plain, "neighbor"
    )


def test_obstacles_route_around_an_unrelated_component():
    data = pair()
    data["components"]["BLOCK"] = {"label": "Obstruction", "terminals": {}}
    c = Circuit.from_dict(data)
    p = {"J1": Placement(0, 0), "BLOCK": Placement(265, 15), "J2": Placement(550, 0)}
    result = auto_route(c, p)
    with pytest.raises(RouteError, match="passes through a component"):
        build_route(c, p, "W2", [])
    assert len(result.wires["W2"][0]) > 2
    assert build_route(c, p, "W2", result.wires["W2"][0][1:-1]) == result.wires["W2"][0]


def test_reversed_bundle_tracks_both_anchors_and_survives_json_round_trip():
    source = pair(cabled=True)
    c = Circuit.from_dict(json.loads(json.dumps(source)))
    p = auto_place(c)
    old = auto_route(c, p)
    assert auto_route(c, p) == old
    p["J2"].y += 120
    moved = auto_route(c, p)
    assert old.cables != moved.cables
    manual = auto_route(
        c,
        p,
        cable_bends={"C1": moved.cables["C1"][1:-1]},
        fanout_bends={
            (wid, i): path[1:-1]
            for wid, paths in moved.wires.items()
            for i, path in enumerate(paths)
        },
    )
    assert manual == moved
    for wid, wire in c.wires.items():
        for i, endpoint in enumerate(wire.ends):
            assert (
                moved.wires[wid][i][0]
                == moved.boxes[endpoint.component].pins[endpoint.terminal, endpoint.side].point
            )
        assert len(moved.wires[wid]) == 2
    with pytest.raises(RouteError, match="unknown loose wire"):
        auto_route(c, p, wire_bends={"W2": []})


def test_flipping_the_rack_preserves_physical_pin_identity():
    data = pair()
    data["components"]["J2"]["kind"] = "rack"
    for wire in data["wires"].values():
        wire["ends"][1]["side"] = "a"
    c = Circuit.from_dict(data)
    p = auto_place(c)
    first = auto_route(c, p)
    p["J2"].flipped = True
    second = auto_route(c, p)
    before = first.boxes["J2"].pins["3", "a"]
    after = second.boxes["J2"].pins["3", "a"]
    assert (before.side, after.side) == ("left", "right")
    assert second.wires["W1"][0][-1] == after.point
    assert before.point != after.point


def test_external_connections_only_expose_one_side():
    data = pair()
    data["components"]["J2"]["kind"] = "external"
    c = Circuit.from_dict(data)
    p = auto_place(c)
    p["J2"].terminal_sides = {"1": "right"}
    assert {pin.side for pin in auto_route(c, p).boxes["J2"].pins.values()} == {"right"}
    p["J2"].terminal_sides["2"] = "left"
    with pytest.raises(RouteError, match="one drawing side"):
        auto_route(c, p)


def test_same_terminal_draws_a_closed_exterior_loop():
    data = pair()
    endpoint = {"component": "J1", "terminal": "1"}
    data["wires"] = {"W": {"ends": [endpoint, endpoint]}}
    c = Circuit.from_dict(data)
    positions = auto_place(c)
    (path,) = auto_route(c, positions).wires["W"]
    assert path[0] == path[-1]
    assert len(path) >= 5
    assert build_route(c, positions, "W", path[1:-1]) == path


def test_manual_jacket_caps_and_bends_reuse_shared_route_validation():
    c = Circuit.from_dict(pair(cabled=True))
    ends = [(340, 18), (500, 40)]
    bends = [(420, 18), (420, 40)]
    layout = auto_route(c, cable_ends={"C1": ends}, cable_bends={"C1": bends})
    assert layout.cables["C1"] == (ends[0], *bends, ends[1])
    assert all(path[-1][0] in {340, 500} for paths in layout.wires.values() for path in paths)
    with pytest.raises(RouteError, match="C1.*diagonal"):
        auto_route(c, cable_ends={"C1": ends}, cable_bends={"C1": []})
    with pytest.raises(RouteError, match="unknown nonempty cable"):
        auto_route(c, cable_ends={"missing": ends})


def test_pin_requires_finite_coordinates_and_a_left_or_right_side():
    with pytest.raises(RouteError, match="invalid drawing side"):
        Pin((0, 0), "up")
    with pytest.raises(RouteError, match="finite numbers"):
        Pin((float("inf"), 0), "left")
