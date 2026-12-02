"""Model contracts shared by the JSON and Python entry points."""

import json

import pytest

from wiring_atlas.model import (
    Cable,
    Circuit,
    Component,
    Endpoint,
    JumperBar,
    Terminal,
    Wire,
    WiringError,
    load_wiring,
)
from wiring_atlas.table import connection_rows, render_markdown


@pytest.fixture
def document():
    return {
        "schema_version": 1,
        "components": {
            "J1": {
                "label": "Controller",
                "terminals": {"2": {"label": "GND"}, "A7": {"label": "GND"}},
            },
            "TB1": {
                "kind": "rack",
                "label": "Rack",
                "terminals": {"1": {}, "2": {}, "3": {}},
            },
        },
        "cables": {"C1": {"colors": ["black"]}},
        "wires": {
            "W2": {
                "ends": [
                    {"component": "J1", "terminal": "A7"},
                    {"component": "TB1", "side": "a", "terminal": "1"},
                ],
                "cable": "C1",
                "core_id": "PE",
                "colors": ["green", "yellow"],
            },
            "W1": {
                "ends": [
                    {"component": "J1", "terminal": "2"},
                    {"component": "TB1", "side": "a", "terminal": "1"},
                ]
            },
        },
        "jumper_bars": {"B1": {"rack": "TB1", "side": "b", "positions": ["2", "3"]}},
    }


def test_ingest_and_export_preserve_identity_and_shared_landings(document, tmp_path):
    file = tmp_path / "wiring.json"
    file.write_text(json.dumps(document), encoding="utf-8")
    circuit = load_wiring(file)
    assert circuit.components["J1"].terminals["2"].label == "GND"
    assert circuit.cables["C1"].colors == ("black",)
    assert circuit.components["TB1"].kind == "rack"

    first, second = connection_rows(circuit)
    assert (first.wire_id, second.wire_id) == ("W1", "W2")
    assert second.ends == (Endpoint("J1", "A7"), Endpoint("TB1", "1", "a"))
    assert first.ends[1] == second.ends[1]
    assert (second.cable, second.core_id, second.colors) == ("C1", "PE", ("green", "yellow"))
    table = render_markdown(circuit)
    assert "J1 · A7 (GND) | TB1 · 1 · side A | C1 | PE | green/yellow" in table
    assert table.count("| B1 | TB1 | B | 2, 3 |") == 1
    assert table.count("| W") == 3  # Header and two physical wires.


def test_cable_core_id_scope(document):
    document["wires"]["W1"].update(cable="C1", core_id="PE")
    with pytest.raises(WiringError, match="duplicate core 'PE' on 'C1'"):
        Circuit.from_dict(document)
    document["cables"]["C2"] = {}
    document["wires"]["W1"]["cable"] = "C2"
    assert Circuit.from_dict(document).wires["W1"].core_id == "PE"


@pytest.mark.parametrize(
    "end,problem",
    [
        ({"component": "J4", "terminal": "2"}, "unknown component"),
        ({"component": "J1", "terminal": "N"}, "unknown terminal"),
        ({"component": "J1", "terminal": "2", "side": "a"}, "only racks"),
        ({"component": "TB1", "terminal": "1"}, "physical side"),
        ({"component": "TB1", "terminal": "1", "side": "left"}, "expected 'a' or 'b'"),
    ],
)
def test_bad_endpoint_identifies_wire_and_end(document, end, problem):
    document["wires"]["W2"]["ends"][0] = end
    with pytest.raises(WiringError, match=r"wires.W2.ends\[0\].*" + problem):
        Circuit.from_dict(document)


def test_invalid_jumper_and_internal_group(document):
    bar = document["jumper_bars"]["B1"]
    bar["positions"] = ["2", "2"]
    with pytest.raises(WiringError, match="two distinct"):
        Circuit.from_dict(document)
    bar["positions"] = ["2", "missing"]
    with pytest.raises(WiringError, match="unknown terminal 'missing'"):
        Circuit.from_dict(document)
    del document["jumper_bars"]
    document["components"]["J1"]["internal_groups"] = [["2", "N"]]
    with pytest.raises(WiringError, match="unknown terminal 'N'"):
        Circuit.from_dict(document)


def test_direct_objects_validate_and_preserve_inputs():
    parts = {"strip": Component("strip", "Rack", {"1": Terminal("1"), "2": Terminal("2")}, "rack")}
    rack_end = Endpoint("strip", "1", "a")
    wire = Wire("W", (rack_end, Endpoint("strip", "2", "b")), cable="C")
    bar = JumperBar("JB", "strip", "b", ("1", "2"))
    circuit = Circuit(parts, wires={"W": wire}, cables={"C": Cable("C")}, jumper_bars={"JB": bar})
    parts.clear()
    assert circuit.components["strip"].terminals["1"].id == "1"
    with pytest.raises(WiringError, match="wires.W.cable: unknown cable"):
        Circuit(circuit.components, wires={"W": wire})


def test_internals_do_not_add_phantom_wires_or_expose_markup():
    name = "J|<x>"
    group = Component(
        name,
        "Distribution block",
        {"1": Terminal("1"), "2": Terminal("2")},
        internal_groups=(("1", "2"),),
    )
    circuit = Circuit({name: group})
    assert connection_rows(circuit) == []
    md = render_markdown(circuit)
    assert "J&#124;&lt;x&gt; | 1, 2" in md
    assert "### Internal connections" in md
    assert "Cable" not in md


def test_bad_version_wrong_shape_and_duplicate_file_keys(document, tmp_path):
    with pytest.raises(WiringError, match="cannot appear in SVG"):
        Terminal("invalid\0pin")
    with pytest.raises(WiringError, match="schema_version"):
        Circuit.from_dict({"schema_version": True, "components": {}})
    document["wires"]["W2"]["core_id"] = 2
    with pytest.raises(WiringError, match="core_id"):
        Circuit.from_dict(document)
    file = tmp_path / "duplicate.json"
    file.write_text('{"schema_version": 1, "components": {}, "components": {}}', encoding="utf-8")
    with pytest.raises(WiringError, match="Duplicate JSON key 'components'"):
        load_wiring(file)
