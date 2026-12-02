from itertools import pairwise

import pytest

from wiring_atlas import Circuit, Placement, auto_route
from wiring_atlas.routing import JACKET_OUTLINE, PLUG_LEAD, WIRE_OUTLINE, Pin, plan_route


@pytest.mark.parametrize(
    "first_is_jacket, second_is_jacket", [(True, True), (False, True), (True, False)]
)
def test_long_parallel_runs_leave_visible_space_outside_casings(first_is_jacket, second_is_jacket):
    wires, jackets = [], []
    plan_route(
        Pin((0, 0), "right"),
        Pin((300, 0), "left"),
        [],
        (),
        wires,
        "first",
        used_jackets=jackets,
        jacket=first_is_jacket,
    )
    path = plan_route(
        Pin((0, 12), "right"),
        Pin((300, 12), "left"),
        None,
        (),
        wires,
        "second",
        used_jackets=jackets,
        jacket=second_is_jacket,
    )
    # The only initially free centerline is 12 units from the first path, much
    # less than 12 clear units when one or both paths have a jacket.
    half_widths = (
        sum(JACKET_OUTLINE if j else WIRE_OUTLINE for j in (first_is_jacket, second_is_jacket)) / 2
    )
    long_runs = [(a, b) for a, b in pairwise(path) if abs(b[0] - a[0]) >= 150]
    assert long_runs
    assert all(abs(a[1]) - half_widths >= 12 for a, _ in long_runs)


def test_plug_exit_stays_straight_and_manual_route_still_controls_bends():
    start, end = Pin((0, 0), "right"), Pin((300, 80), "left")
    route = plan_route(
        start,
        end,
        None,
        (),
        [],
        "plug",
        first_leg_fraction=0.1,
        lead_lengths=(PLUG_LEAD, PLUG_LEAD),
    )
    assert route[1][0] - start.point[0] >= PLUG_LEAD
    assert end.point[0] - route[-2][0] >= PLUG_LEAD
    manual = [(5, 0), (5, 80)]
    assert plan_route(
        start, end, manual, (), [], "manual", lead_lengths=(PLUG_LEAD, PLUG_LEAD)
    ) == (
        start.point,
        *manual,
        end.point,
    )


def test_jacket_casing_clears_a_box_beside_a_straight_route():
    start, end = Pin((0, 0), "right"), Pin((300, 0), "left")
    box = (70, 3, 160, 50)
    path = plan_route(start, end, None, [box], [], "cable", jacket=True)
    passing = [
        a[1]
        for a, b in pairwise(path)
        if a[1] == b[1] and min(a[0], b[0]) <= box[0] < box[2] <= max(a[0], b[0])
    ]
    assert passing
    assert all(max(box[1] - y, y - box[3]) - JACKET_OUTLINE / 2 >= 12 for y in passing)


def test_close_facing_plugs_share_the_available_space():
    start, end = Pin((0, 0), "right"), Pin((104, 80), "left")
    path = plan_route(start, end, None, (), [], "plug", lead_lengths=(PLUG_LEAD, PLUG_LEAD))
    assert path == (start.point, (52, 0), (52, 80), end.point)


def test_clear_two_bend_path_wins_over_crossing_after_a_long_plug_lead():
    start, end = Pin((0, 0), "right"), Pin((240, 40), "left")
    used = [((96, -16), (96, 32))]
    path = plan_route(start, end, None, (), used, "plug", lead_lengths=(88, 0))
    # Turning before x=96 passes around the other wire. A length-weighted
    # search alone would take the shortest lane at x=226, crossing it.
    assert len(path) == 4
    assert 88 <= path[1][0] < 96


@pytest.mark.parametrize("top_first", [True, False])
def test_power_pair_crosses_jacket_without_crossing_each_other(top_first):
    # The two wires must cross the jacket's long horizontal run. An initial
    # turn too near its right-hand bend would box the other wire into a detour.
    jackets = [((-500, 220), (436, 220)), ((436, 220), (436, 0)), ((436, 0), (524, 0))]
    wires = []
    turns = {}
    for y in (0, 32) if top_first else (32, 0):
        path = plan_route(
            Pin((0, y), "right"),
            Pin((524, y + 360), "left"),
            None,
            (),
            wires,
            "supply",
            used_jackets=jackets,
            lead_lengths=(0, PLUG_LEAD),
        )
        start, a, b, end = path
        assert a[1] == start[1] and b[1] == end[1] and a[0] == b[0]
        turns[y] = a[0]
    # A lower start and end bend first; the upper wire passes on the outside.
    assert turns[32] < turns[0]


def test_obstacle_shortens_only_the_plug_lead_it_blocks():
    start, end = Pin((0, 0), "right"), Pin((300, 100), "right")
    path = plan_route(
        start, end, None, [(40, -16, 100, 16)], [], "plug", lead_lengths=(PLUG_LEAD, PLUG_LEAD)
    )
    assert 0 < path[1][0] - start.point[0] < 40
    assert path[-2][0] - end.point[0] >= PLUG_LEAD


def test_short_unrelated_bends_keep_their_painted_edges_apart():
    # The first-choice lane at x=150 would overlap the other wire's insulation.
    occupied = [((153, -2), (153, 18))]
    _, turn, _, _ = plan_route(
        Pin((0, 0), "right"), Pin((300, 20), "left"), None, (), occupied, "w"
    )
    assert 153 - turn[0] - WIRE_OUTLINE >= 7


@pytest.mark.parametrize("order", [("red", "black"), ("black", "red")])
def test_wire_pair_leaves_two_clear_lanes_beside_a_jacket_breakout(order):
    components, placements = {}, {}
    for name, x, y, side, pins in (
        ("supply", 0, 0, "right", ("red", "black")),
        ("board", 720, 519, "left", ("red", "black")),
        ("source", -400, 128, "right", ("1", "2", "3")),
        ("inlet", 720, 32, "left", ("1", "2", "3")),
    ):
        components[name] = {"label": name, "terminals": {pin: {} for pin in pins}}
        placements[name] = Placement(x, y, terminal_sides=dict.fromkeys(pins, side))
    wires = {
        pin: {
            "cable": "cord",
            "ends": [{"component": c, "terminal": pin} for c in ("source", "inlet")],
        }
        for pin in ("1", "2", "3")
    }
    for pin in order:
        ends = ("supply", "board") if pin == "red" else ("board", "supply")
        wires[pin] = {"ends": [{"component": c, "terminal": pin} for c in ends]}
    circuit = Circuit.from_dict(
        {"schema_version": 1, "components": components, "wires": wires, "cables": {"cord": {}}}
    )
    # Fix the intervening jacket and its two collars. The pair must pass to the
    # left of x=400 to clear the traced cores at the right-hand breakout.
    jacket = [(-60, 223), (-24, 223), (-24, 297), (400, 297), (400, 127), (436, 127)]
    drawing = auto_route(
        circuit,
        placements,
        cable_ends={"cord": (jacket[0], jacket[-1])},
        cable_bends={"cord": jacket[1:-1]},
    )
    assert drawing.cables["cord"] == tuple(jacket)
    _, red_turn, red_return, _ = drawing.wires["red"][0]
    _, black_turn, black_return, _ = drawing.wires["black"][0]
    assert red_turn[0] == red_return[0] and black_turn[0] == black_return[0]
    assert red_turn[0] - black_turn[0] - WIRE_OUTLINE >= 7
    assert 400 - red_turn[0] - (JACKET_OUTLINE + WIRE_OUTLINE) / 2 >= 12
