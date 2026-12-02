"""Contracts for recording a harness before its conductor pinout is known."""

import pytest

from wiring_atlas.model import (
    Cable,
    Circuit,
    Component,
    ComponentEndpoint,
    Endpoint,
    Port,
    PortEndpoint,
    Splice,
    SpliceEndpoint,
    Terminal,
    Wire,
    WiringError,
)
from wiring_atlas.table import cable_rows, connection_rows, render_markdown


def test_port_only_harness_adds_one_cable_and_no_wire():
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {
                "CTRL-MOTION": {"label": "Controller", "ports": {"E0": {"label": "Motor socket"}}},
                "MOTOR": {"label": "Feed motor", "ports": {"lead": {}}},
            },
            "cables": {
                "H": {
                    "ends": [
                        {"component": "CTRL-MOTION", "port": "E0"},
                        {"component": "MOTOR", "port": "lead"},
                    ],
                    "colors": ["black"],
                }
            },
        }
    )
    assert not circuit.components["CTRL-MOTION"].terminals
    assert not circuit.components["CTRL-MOTION"].internal_groups
    assert connection_rows(circuit) == []
    (row,) = cable_rows(circuit)
    assert row.cable_id == "H"
    assert row.ends == (PortEndpoint("CTRL-MOTION", "E0"), PortEndpoint("MOTOR", "lead"))
    assert row.colors == ("black",)
    markdown = render_markdown(circuit)
    assert markdown.count("| H |") == 1
    assert "CTRL-MOTION · E0 (Motor socket) | MOTOR · lead" in markdown


@pytest.mark.parametrize("direct", [True, False])
def test_independent_landings_preserve_unknown_contacts_without_inventing_pins(direct):
    source = {"component": "supply"} if direct else {"component": "supply", "port": "out"}
    target = {"component": "device", "port": "in"}
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {
                "supply": {"label": "Supply", "ports": {"out": {"label": "Outlet"}}},
                "device": {"label": "Device", "ports": {"in": {}}, "terminals": {"7": {}}},
            },
            "cables": {"cord": {"ends": [source, target]}},
            "wires": {
                "core": {
                    "cable": "cord",
                    "ends": [{"component": "device", "terminal": "7"}, source],
                }
            },
        }
    )
    source_end = ComponentEndpoint("supply") if direct else PortEndpoint("supply", "out")
    assert cable_rows(circuit)[0].ends == (source_end, PortEndpoint("device", "in"))
    assert connection_rows(circuit)[0].ends == (Endpoint("device", "7"), source_end)
    assert circuit.cable_end_indices(circuit.wires["core"]) == (1, 0)
    assert not circuit.components["supply"].terminals
    source_label = "supply · direct entry" if direct else "supply · out (Outlet)"
    assert f"| core | device · 7 | {source_label} · terminal unknown | cord |" in render_markdown(
        circuit
    )


def test_component_landing_matches_only_its_direct_terminals():
    a = Component(
        "A", "A", {"1": Terminal("1"), "2": Terminal("2")}, ports={"J": Port("J", terminals=("2",))}
    )
    cable = Cable("C", ends=(ComponentEndpoint("A"), PortEndpoint("A", "J")))
    known = Wire("W", (Endpoint("A", "2"), Endpoint("A", "1")), cable="C")
    circuit = Circuit({"A": a}, {"W": known}, {"C": cable})
    assert circuit.cable_end_indices(known) == (1, 0)
    untraced = Wire("W", (PortEndpoint("A", "J"), ComponentEndpoint("A")), cable="C")
    assert Circuit({"A": a}, {"W": untraced}, {"C": cable}).cable_end_indices(untraced) == (1, 0)


def test_untraced_core_end_must_match_the_declared_cable_landing():
    a = Component("A", "A", ports={"P": Port("P"), "Q": Port("Q")})
    b = Component("B", "B", {"1": Terminal("1")})
    untraced = Wire("W", (PortEndpoint("A", "P"), Endpoint("B", "1")), cable="C")
    for source in (ComponentEndpoint("A"), PortEndpoint("A", "Q")):
        cable = Cable("C", ends=(source, ComponentEndpoint("B")))
        with pytest.raises(WiringError, match="incompatible with cable 'C'"):
            Circuit({"A": a, "B": b}, {"W": untraced}, {"C": cable})
    with pytest.raises(WiringError, match="needs declared ends"):
        Circuit({"A": a, "B": b}, {"W": untraced}, {"C": Cable("C")})


def test_a_core_can_be_added_without_rebuilding_the_port_level_connection():
    board = Component(
        "ctrl",
        "Board",
        {"1": Terminal("1"), "2": Terminal("2")},
        ports={"E0": Port("E0", terminals=("1",)), "E1": Port("E1", terminals=("2",))},
    )
    motor = Component("motor", "Motor", {"p": Terminal("p")}, ports={"lead": Port("lead")})
    cable = Cable("H", ends=(PortEndpoint("ctrl", "E0"), PortEndpoint("motor", "lead")))
    core = Wire("W", (Endpoint("motor", "p"), Endpoint("ctrl", "1")), cable="H", core_id="PE")
    circuit = Circuit({"ctrl": board, "motor": motor}, {"W": core}, {"H": cable})
    assert circuit.cable_end_indices(core) == (1, 0)
    assert [row.wire_id for row in connection_rows(circuit)] == ["W"]
    assert len(cable_rows(circuit)) == 1
    bad = Wire("W", (Endpoint("motor", "p"), Endpoint("ctrl", "2")), cable="H")
    with pytest.raises(WiringError, match="wires.W.ends:.*E0"):
        Circuit(circuit.components, {"W": bad}, circuit.cables)


def test_same_component_different_ports_and_documented_membership():
    pins = {p: Terminal(p) for p in ("1", "2")}
    panel = Component("U", "Panel", pins, ports={"a": Port("a"), "b": Port("b", terminals=("2",))})
    cable = Cable("C", ends=(PortEndpoint("U", "a"), PortEndpoint("U", "b")))
    wire = Wire("W", (Endpoint("U", "2"), Endpoint("U", "1")), cable="C")
    circuit = Circuit({"U": panel}, {"W": wire}, {"C": cable})
    assert circuit.cable_end_indices(wire) == (1, 0)
    with pytest.raises(WiringError, match="wires.W.ends"):
        Circuit(
            {"U": panel},
            {"W": Wire("W", (Endpoint("U", "2"), Endpoint("U", "2")), cable="C")},
            {"C": cable},
        )


def test_splice_namespaces_and_multiway_conductor_segments():
    # Splices are distinct from the component with the same ID. Wires on S2
    # must stay separate from the three-way physical joint at S1.
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {"S1": {"label": "Connector", "terminals": {"1": {}, "2": {}, "3": {}}}},
            "splices": {"S1": {"label": "green to yellow"}, "S2": {}},
            "cables": {"left": {}, "right": {}},
            "wires": {
                "green": {
                    "cable": "left",
                    "colors": ["green"],
                    "ends": [{"component": "S1", "terminal": "1"}, {"splice": "S1"}],
                },
                "yellow": {
                    "cable": "right",
                    "colors": ["yellow"],
                    "ends": [{"splice": "S1"}, {"component": "S1", "terminal": "2"}],
                },
                "branch": {"ends": [{"splice": "S1"}, {"splice": "S2"}]},
                "other": {"ends": [{"splice": "S2"}, {"component": "S1", "terminal": "3"}]},
            },
        }
    )
    assert circuit.splices["S1"] == Splice("S1", "green to yellow")
    rows = connection_rows(circuit)
    assert [r.wire_id for r in rows] == ["branch", "green", "other", "yellow"]
    assert sum(SpliceEndpoint("S1") in r.ends for r in rows) == 3
    assert not cable_rows(circuit)
    table = render_markdown(circuit)
    assert table.count("Splice S1 (green to yellow)") == 3
    assert "S1 · 1 | Splice S1" in table
    assert table.count("Splice S2") == 2


def test_declared_port_harness_can_pass_through_splices():
    c = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {
                name: {"label": name, "ports": {"J": {"terminals": ["1"]}}, "terminals": {"1": {}}}
                for name in ("A", "B")
            },
            "splices": {"S": {}, "T": {}},
            "cables": {
                "C": {"ends": [{"component": "A", "port": "J"}, {"component": "B", "port": "J"}]}
            },
            "wires": {
                "wa": {
                    "ends": [{"splice": "S"}, {"component": "A", "terminal": "1"}],
                    "cable": "C",
                },
                "wb": {
                    "ends": [{"component": "B", "terminal": "1"}, {"splice": "T"}],
                    "cable": "C",
                },
                "mid": {"ends": [{"splice": "T"}, {"splice": "S"}], "cable": "C"},
            },
        }
    )
    assert c.cable_end_indices(c.wires["wa"]) == (1, 0)
    assert c.cable_end_indices(c.wires["wb"]) == (1, 0)
    assert c.cable_end_indices(c.wires["mid"]) == (0, 1)


@pytest.mark.parametrize(
    "ports,problem",
    [
        ({"J": Port("J", terminals=("missing",))}, "unknown terminal 'missing'"),
        (
            {"P": Port("P", terminals=("1",)), "Q": Port("Q", terminals=("1",))},
            "already belongs to port",
        ),
    ],
)
def test_invalid_port_membership(ports, problem):
    with pytest.raises(WiringError, match=problem):
        Component("C", "Part", {"1": Terminal("1")}, ports=ports)


def test_unknown_cable_landing_and_splice_are_rejected():
    comp = Component("C", "component", ports={"E": Port("E")})
    with pytest.raises(WiringError, match=r"cables.H.ends\[1\].port: unknown port"):
        Circuit(
            {"C": comp},
            cables={"H": Cable("H", ends=(PortEndpoint("C", "E"), PortEndpoint("C", "F")))},
        )
    with pytest.raises(WiringError, match=r"wires.W.ends\[0\].splice: unknown splice"):
        Circuit({"C": comp}, wires={"W": Wire("W", (SpliceEndpoint("S"), SpliceEndpoint("T")))})
    with pytest.raises(WiringError, match="expected two port endpoints"):
        Cable("H", ends=(PortEndpoint("C", "E"),))
    with pytest.raises(WiringError, match="two endpoints"):
        Wire("W", (PortEndpoint("C", "E"), SpliceEndpoint("S")))
    with pytest.raises(WiringError, match="repeated terminal ID"):
        Port("P", terminals=["1", "1"])


def test_discriminated_endpoints_reject_mixed_shapes():
    end = {"splice": "S", "component": "C", "terminal": "1"}
    with pytest.raises(WiringError, match="unknown field"):
        Circuit.from_dict(
            {"schema_version": 1, "components": {}, "wires": {"W": {"ends": [end, end]}}}
        )


def test_wire_and_cable_tables_escape_markings_and_labels():
    c = Component("C", "Device", ports={"p": Port("p", "<p>|")})
    cable = Cable("H|", ends=(PortEndpoint("C", "p"), PortEndpoint("C", "p")))
    splice = Splice("S|", "<x>")
    wire = Wire("W", (SpliceEndpoint("S|"), SpliceEndpoint("S|")))
    diagram = Circuit({"C": c}, {"W": wire}, {"H|": cable}, splices={"S|": splice})
    md = render_markdown(diagram)
    assert "Splice S&#124; (&lt;x&gt;)" in md and "C · p (&lt;p&gt;&#124;)" in md


def test_port_only_markdown_has_no_empty_wire_table():
    component = Component("board", "Board", ports={"P": Port("P"), "Q": Port("Q")})
    cable = Cable("c", ends=(PortEndpoint("board", "P"), PortEndpoint("board", "Q")))
    result = render_markdown(Circuit({"board": component}, cables={"c": cable}))
    assert result.startswith("### Cable connections\n\n")
    assert "| Wire |" not in result


def test_distinct_cables_cannot_assign_the_same_contact_to_different_ports():
    component = Component(
        "a", "Board", {"1": Terminal("1")}, ports={"P": Port("P"), "Q": Port("Q")}
    )
    motor = Component("b", "Motor", {"2": Terminal("2")}, ports={"M": Port("M")})
    cables = {p: Cable(p, ends=(PortEndpoint("a", p), PortEndpoint("b", "M"))) for p in ("P", "Q")}
    wires = {p: Wire(p, (Endpoint("b", "2"), Endpoint("a", "1")), cable=p) for p in cables}
    with pytest.raises(WiringError, match="assigned to both ports"):
        Circuit({"a": component, "b": motor}, wires, cables)


def test_ambiguous_same_device_ports_request_contact_data():
    component = Component(
        "a",
        "Board",
        {"1": Terminal("1"), "2": Terminal("2")},
        ports={"P": Port("P"), "Q": Port("Q")},
    )
    cable = Cable("c", ends=(PortEndpoint("a", "P"), PortEndpoint("a", "Q")))
    wire = Wire("w", (Endpoint("a", "1"), Endpoint("a", "2")), cable="c")
    with pytest.raises(WiringError, match="ambiguous ports.*list the contact"):
        Circuit({"a": component}, {"w": wire}, {"c": cable})


def test_optional_values_and_schema_shapes():
    c = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {"p": {"label": "Panel", "ports": {"j": {"label": None}}}},
            "splices": {"joint": {"label": None}},
            "cables": {"spare": {"ends": None}},
        }
    )
    assert c.cables["spare"].ends is None
    assert c.components["p"].ports["j"].terminals == ()
    with pytest.raises(WiringError, match="expected an array"):
        Circuit.from_dict(
            {
                "schema_version": 1,
                "components": {"p": {"label": "Panel", "ports": {"j": {"terminals": None}}}},
            }
        )


def test_port_connector_types_preserve_endpoint_identity_and_support_mixed_cables():
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {
                "hub": {
                    "label": "Hub",
                    "ports": {
                        "J1": {"label": "Service", "connector_type": "USB-C"},
                        "J2": {"label": "Camera", "connector_type": "USB-C"},
                        "J3": {"connector_type": "Custom keyed plug"},
                        "J4": {},
                        "J5": {"connector_type": None},
                    },
                }
            },
            "cables": {
                "C1": {
                    "ends": [
                        {"component": "hub", "port": "J2"},
                        {"component": "hub", "port": "J3"},
                    ]
                }
            },
        }
    )
    ports = circuit.components["hub"].ports
    assert ports["J1"] == Port("J1", "Service", (), connector_type="USB-C")
    assert ports["J1"].connector_type == ports["J2"].connector_type
    assert ports["J3"].connector_type == "Custom keyed plug"
    assert ports["J4"].connector_type is None
    assert ports["J5"].connector_type is None
    assert cable_rows(circuit)[0].ends == (PortEndpoint("hub", "J2"), PortEndpoint("hub", "J3"))


@pytest.mark.parametrize("invalid", ["", "   ", 42])
def test_invalid_connector_type_identifies_port(invalid):
    with pytest.raises(WiringError, match=r"port J1\.connector_type: expected a nonempty string"):
        Port("J1", connector_type=invalid)
