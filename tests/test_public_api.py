"""Integration contracts at the API used by a host project."""

import json
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from wiring_atlas import (
    Circuit,
    PortEndpoint,
    RouteError,
    auto_place,
    auto_route,
    connection_rows,
    layout_from_dict,
    layout_to_dict,
    load_wiring,
    render_markdown,
    render_svg,
)

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SVG = "{http://www.w3.org/2000/svg}"


def test_reversed_cores_survive_moving_the_equipment():
    circuit = load_wiring(EXAMPLES / "reversed-cable.json")
    positions = auto_place(circuit)
    layout = auto_route(circuit, positions)
    assert [
        (r.wire_id, r.ends[0].terminal, r.ends[1].terminal) for r in connection_rows(circuit)
    ] == [("W1", "1", "3"), ("W2", "2", "2"), ("W3", "3", "1")]
    table = render_markdown(circuit)
    positions["J2"].y += 100
    moved = auto_route(circuit, positions)
    assert moved.cables != layout.cables
    assert table == render_markdown(circuit)
    root = ET.fromstring(render_svg(circuit, moved))
    groups = {g.get("data-wire-id"): g for g in root.iter(f"{SVG}g") if "data-wire-id" in g.attrib}
    assert set(groups) == set(circuit.wires)
    for wid, wire in circuit.wires.items():
        for index, end in enumerate(wire.ends):
            assert (
                moved.wires[wid][index][0]
                == moved.boxes[end.component].pins[end.terminal, end.side].point
            )
        marking = wire.core_id + " · " + "/".join(wire.colors)
        assert [node.text for node in groups[wid].iter(f"{SVG}text")].count(marking) == 2


@pytest.mark.parametrize(
    "filename", ["reversed-cable", "terminal-rack", "port-harness", "spliced-cable", "power-cord"]
)
def test_editable_layout_persists_both_ends_and_all_lanes(filename):
    circuit = load_wiring(EXAMPLES / f"{filename}.json")
    positions = auto_place(circuit)
    if "TB1" in positions:
        positions["TB1"].flipped = True
    layout = auto_route(circuit, positions)
    record = json.loads(json.dumps(layout_to_dict(layout)))
    assert layout_from_dict(circuit, record) == layout
    assert layout_from_dict(circuit, {"schema_version": 1}) == auto_route(circuit)


def test_saved_manual_bends_get_the_same_validation_as_live_edits():
    circuit = load_wiring(EXAMPLES / "terminal-rack.json")
    doc = {"schema_version": 1, "placements": {"EXT1": {"x": 0, "y": 12}}, "wire_bends": {"W1": []}}
    with pytest.raises(RouteError, match="W1: segment 1.*diagonal"):
        layout_from_dict(circuit, doc)
    del doc["wire_bends"]["W1"]
    assert layout_from_dict(circuit, doc).wires["W1"]


def test_splice_keeps_two_solid_wire_segments_distinct_from_one_striped_wire():
    document = {
        "schema_version": 1,
        "components": {
            "J1": {"label": "Source", "terminals": {"A1": {}}},
            "S": {
                "label": "Splice",
                "terminals": {"1": {}, "2": {}},
                "internal_groups": [["1", "2"]],
            },
            "J2": {"label": "Panel", "terminals": {"B2": {}, "B4": {}}},
        },
        "wires": {
            "W1": {
                "ends": [
                    {"component": "J1", "terminal": "A1"},
                    {"component": "S", "terminal": "1"},
                ],
                "colors": ["blue"],
            },
            "W2": {
                "ends": [
                    {"component": "S", "terminal": "2"},
                    {"component": "J2", "terminal": "B2"},
                ],
                "colors": ["orange"],
            },
        },
    }
    circuit = Circuit.from_dict(document)
    rows = connection_rows(circuit)
    assert [row.colors for row in rows] == [("blue",), ("orange",)]
    assert all(end.terminal != "B4" for row in rows for end in row.ends)
    root = ET.fromstring(render_svg(circuit))
    assert root.find(f".//{SVG}g[@data-terminal-id='B4']") is not None
    assert not list(root.iter(f"{SVG}pattern"))


def test_power_cord_renders_each_end_from_its_own_evidence():
    circuit = load_wiring(EXAMPLES / "power-cord.json")
    layout = auto_route(circuit)
    root = ET.fromstring(render_svg(circuit, layout))
    wall = root.find(f".//{SVG}g[@data-component-id='WALL']/{SVG}g[@data-port-id='out']")
    charger = root.find(f".//{SVG}g[@data-component-id='PS1']/{SVG}g[@data-port-id='AC']")
    assert wall is not None and wall.get("data-port-style") == "plug"
    assert charger is not None and charger.get("data-port-style") == "cutaway"
    assert not wall.findall(f".//{SVG}g[@data-terminal-id]")
    assert len(charger.findall(f".//{SVG}g[@data-terminal-id]")) == 3
    for row in connection_rows(circuit):
        assert row.ends[0] == PortEndpoint("WALL", "out")
        wall_arm, charger_arm = layout.wires[row.wire_id]
        assert not wall_arm
        assert charger_arm[0] == layout.boxes["PS1"].pins[row.ends[1].terminal, None].point


@pytest.mark.parametrize("filename", sorted(path.stem for path in EXAMPLES.glob("*.json")))
def test_published_examples_are_generated_by_the_current_package(filename):
    circuit = load_wiring(EXAMPLES / f"{filename}.json")
    out = EXAMPLES / "output"
    assert (out / f"{filename}.md").read_text() == render_markdown(circuit)
    for theme in ("light", "dark"):
        expected = render_svg(circuit, theme=theme, title=filename.replace("-", " ").title())
        assert (out / f"{filename}-{theme}.svg").read_text() == expected
