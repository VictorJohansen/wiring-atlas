"""Physical wiring, independent of drawing coordinates and output formats."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TypeVar


class WiringError(ValueError):
    """A wiring document or an in-memory wiring model is invalid."""


_INVALID_XML_CHARACTER = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _text(value: object, path: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise WiringError(f"{path}: expected a nonempty string")
    if _INVALID_XML_CHARACTER.search(value):
        raise WiringError(f"{path}: text contains a character that cannot appear in SVG")


def _optional_text(value: object, path: str) -> None:
    if value is not None:
        _text(value, path)


def _sequence(value: object, path: str) -> tuple:
    if not isinstance(value, (list, tuple)):
        raise WiringError(f"{path}: expected an array")
    return tuple(value)


def _strings(value: object, path: str) -> tuple[str, ...]:
    items = _sequence(value, path)
    for item in items:
        _text(item, path)
    return items


def _object(value: object, path: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise WiringError(f"{path}: expected an object")
    return value


T = TypeVar("T")


def _id_map(value: Mapping[str, T], item_type: type[T], path: str) -> Mapping[str, T]:
    copied = dict(_object(value, path))
    for key, item in copied.items():
        _text(key, path)
        if not isinstance(item, item_type) or item.id != key:
            raise WiringError(f"{path}.{key}: expected a {item_type.__name__} with ID {key!r}")
    return MappingProxyType(copied)


@dataclass(frozen=True)
class Terminal:
    id: str
    label: str | None = None

    def __post_init__(self) -> None:
        _text(self.id, "terminal ID")
        _optional_text(self.label, f"terminal {self.id}.label")


@dataclass(frozen=True)
class Port:
    """A named connector or captive lead on a component; contacts may be unknown."""

    id: str
    label: str | None = None
    terminals: tuple[str, ...] = ()
    connector_type: str | None = None

    def __post_init__(self) -> None:
        _text(self.id, "port ID")
        _optional_text(self.label, f"port {self.id}.label")
        _optional_text(self.connector_type, f"port {self.id}.connector_type")
        terminals = _strings(self.terminals, f"port {self.id}.terminals")
        if len(set(terminals)) != len(terminals):
            raise WiringError(f"port {self.id}.terminals: repeated terminal ID")
        object.__setattr__(self, "terminals", terminals)


@dataclass(frozen=True)
class Component:
    id: str
    label: str
    terminals: Mapping[str, Terminal] = field(default_factory=dict)
    kind: str = "component"
    description: str | None = None
    internal_groups: tuple[tuple[str, ...], ...] = ()
    ports: Mapping[str, Port] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _text(self.id, "component ID")
        path = f"components.{self.id}"
        _text(self.label, f"{path}.label")
        _optional_text(self.description, f"{path}.description")
        if self.kind not in ("component", "rack", "external"):
            raise WiringError(f"{path}.kind: expected 'component', 'rack' or 'external'")
        object.__setattr__(
            self, "terminals", _id_map(self.terminals, Terminal, f"{path}.terminals")
        )
        ports = _id_map(self.ports, Port, f"{path}.ports")
        owners = {}
        for port in ports.values():
            for terminal in port.terminals:
                where = f"{path}.ports.{port.id}.terminals"
                if terminal not in self.terminals:
                    raise WiringError(f"{where}: unknown terminal {terminal!r}")
                if terminal in owners:
                    raise WiringError(
                        f"{where}: terminal {terminal!r} already belongs to port {owners[terminal]!r}"
                    )
                owners[terminal] = port.id
        object.__setattr__(self, "ports", ports)
        groups = []
        for index, group in enumerate(_sequence(self.internal_groups, f"{path}.internal_groups")):
            group_path = f"{path}.internal_groups[{index}]"
            positions = _strings(group, group_path)
            _check_positions(positions, self, group_path)
            groups.append(positions)
        object.__setattr__(self, "internal_groups", tuple(groups))


def _check_positions(positions: tuple[str, ...], component: Component, path: str) -> None:
    if len(positions) < 2 or len(set(positions)) != len(positions):
        raise WiringError(f"{path}: specify at least two distinct terminal IDs, each once")
    for position in positions:
        if position not in component.terminals:
            raise WiringError(f"{path}: unknown terminal {position!r} on {component.id!r}")


@dataclass(frozen=True)
class Endpoint:
    component: str
    terminal: str
    side: str | None = None

    def __post_init__(self) -> None:
        _text(self.component, "endpoint.component")
        _text(self.terminal, "endpoint.terminal")
        if self.side not in (None, "a", "b"):
            raise WiringError("endpoint.side: expected 'a' or 'b'")


@dataclass(frozen=True)
class ComponentEndpoint:
    """A jacket entering a component directly, without a named port."""

    component: str

    def __post_init__(self) -> None:
        _text(self.component, "component endpoint.component")


@dataclass(frozen=True)
class PortEndpoint:
    component: str
    port: str

    def __post_init__(self) -> None:
        _text(self.component, "port endpoint.component")
        _text(self.port, "port endpoint.port")


@dataclass(frozen=True)
class Splice:
    """A conductive joint shared by the wire ends referencing this splice ID."""

    id: str
    label: str | None = None

    def __post_init__(self) -> None:
        _text(self.id, "splice ID")
        _optional_text(self.label, f"splices.{self.id}.label")


@dataclass(frozen=True)
class SpliceEndpoint:
    splice: str

    def __post_init__(self) -> None:
        _text(self.splice, "endpoint.splice")


CableEndpoint = ComponentEndpoint | PortEndpoint
WireEndpoint = Endpoint | SpliceEndpoint | CableEndpoint


@dataclass(frozen=True)
class Wire:
    id: str
    ends: tuple[WireEndpoint, WireEndpoint]
    cable: str | None = None
    core_id: str | None = None
    colors: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _text(self.id, "wire ID")
        path = f"wires.{self.id}"
        ends = _sequence(self.ends, f"{path}.ends")
        if len(ends) != 2 or not all(isinstance(end, WireEndpoint) for end in ends):
            raise WiringError(f"{path}.ends: expected two endpoints")
        if self.cable is None and any(isinstance(end, CableEndpoint) for end in ends):
            raise WiringError(
                f"{path}.ends: a loose wire needs two endpoints at terminals or splices"
            )
        object.__setattr__(self, "ends", ends)
        _optional_text(self.cable, f"{path}.cable")
        _optional_text(self.core_id, f"{path}.core_id")
        if self.core_id is not None and self.cable is None:
            raise WiringError(f"{path}.core_id: a core marking needs a cable")
        object.__setattr__(self, "colors", _strings(self.colors, f"{path}.colors"))


@dataclass(frozen=True)
class Cable:
    id: str
    colors: tuple[str, ...] = ()
    ends: tuple[CableEndpoint, CableEndpoint] | None = None

    def __post_init__(self) -> None:
        _text(self.id, "cable ID")
        object.__setattr__(self, "colors", _strings(self.colors, f"cables.{self.id}.colors"))
        if self.ends is not None:
            path = f"cables.{self.id}.ends"
            ends = _sequence(self.ends, path)
            if len(ends) != 2 or not all(isinstance(end, CableEndpoint) for end in ends):
                raise WiringError(
                    f"{path}: expected two port endpoints or direct component landings"
                )
            object.__setattr__(self, "ends", ends)


@dataclass(frozen=True)
class JumperBar:
    id: str
    rack: str
    side: str
    positions: tuple[str, ...]

    def __post_init__(self) -> None:
        _text(self.id, "jumper bar ID")
        _text(self.rack, f"jumper_bars.{self.id}.rack")
        if self.side not in ("a", "b"):
            raise WiringError(f"jumper_bars.{self.id}.side: expected 'a' or 'b'")
        object.__setattr__(
            self, "positions", _strings(self.positions, f"jumper_bars.{self.id}.positions")
        )


@dataclass(frozen=True)
class Circuit:
    components: Mapping[str, Component]
    wires: Mapping[str, Wire] = field(default_factory=dict)
    cables: Mapping[str, Cable] = field(default_factory=dict)
    jumper_bars: Mapping[str, JumperBar] = field(default_factory=dict)
    splices: Mapping[str, Splice] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name, item_type in (
            ("components", Component),
            ("wires", Wire),
            ("cables", Cable),
            ("jumper_bars", JumperBar),
            ("splices", Splice),
        ):
            object.__setattr__(self, name, _id_map(getattr(self, name), item_type, name))
        for cable in self.cables.values():
            for index, end in enumerate(cable.ends or ()):
                self._check_endpoint(end, f"cables.{cable.id}.ends[{index}]")
        core_ids: set[tuple[str, str]] = set()
        inferred_landings: dict[tuple[str, str], CableEndpoint] = {}
        for wire in self.wires.values():
            path = f"wires.{wire.id}"
            for index, end in enumerate(wire.ends):
                self._check_endpoint(end, f"{path}.ends[{index}]")
            if wire.cable is not None:
                if wire.cable not in self.cables:
                    raise WiringError(f"{path}.cable: unknown cable {wire.cable!r}")
                cable = self.cables[wire.cable]
                if cable.ends is not None:
                    for landing, index in zip(cable.ends, self.cable_end_indices(wire)):
                        end = wire.ends[index]
                        if isinstance(end, Endpoint):
                            previous = inferred_landings.setdefault(
                                (end.component, end.terminal), landing
                            )
                            if previous != landing:
                                if isinstance(previous, PortEndpoint) and isinstance(
                                    landing, PortEndpoint
                                ):
                                    conflict = f"both ports {previous.port!r} and {landing.port!r}"
                                else:
                                    conflict = f"both cable landings {_landing_name(previous)} and {_landing_name(landing)}"
                                raise WiringError(
                                    f"{path}.ends[{index}]: terminal {end.component}/{end.terminal} "
                                    f"is assigned to {conflict}"
                                )
                elif any(isinstance(end, CableEndpoint) for end in wire.ends):
                    raise WiringError(
                        f"{path}.ends: an untraced landing needs declared ends on cable {cable.id!r}"
                    )
                if wire.core_id is not None:
                    key = (wire.cable, wire.core_id)
                    if key in core_ids:
                        raise WiringError(
                            f"{path}.core_id: duplicate core {key[1]!r} on {key[0]!r}"
                        )
                    core_ids.add(key)
        for bar in self.jumper_bars.values():
            path = f"jumper_bars.{bar.id}"
            rack = self.components.get(bar.rack)
            if rack is None or rack.kind != "rack":
                raise WiringError(f"{path}.rack: expected a rack, got {bar.rack!r}")
            _check_positions(bar.positions, rack, f"{path}.positions")

    def cable_end_indices(self, wire: Wire) -> tuple[int, int]:
        """Index the unordered wire ends in the order of the cable's declared landings.

        An intermediate splice has no contact assignment. When no contacts are
        involved, input order provides a deterministic drawing convention.
        """
        cable = self.cables.get(wire.cable) if wire.cable is not None else None
        if cable is None or cable.ends is None:
            raise WiringError(f"wires.{wire.id}: expected a cable with declared endpoints")
        a, b = cable.ends
        first, second = wire.ends
        forward = self._matches_landing(first, a) and self._matches_landing(second, b)
        reverse = self._matches_landing(first, b) and self._matches_landing(second, a)
        if forward and reverse and a != b and any(isinstance(end, Endpoint) for end in wire.ends):
            raise WiringError(
                f"wires.{wire.id}.ends: ambiguous ports or direct landings {_landing_name(a)} "
                f"and {_landing_name(b)}; list the contact on its port"
            )
        if forward:
            return 0, 1
        if reverse:
            return 1, 0
        raise WiringError(
            f"wires.{wire.id}.ends: endpoints are incompatible with cable {cable.id!r} "
            f"landings {_landing_name(a)} and {_landing_name(b)}"
        )

    def _matches_landing(self, end: WireEndpoint, landing: CableEndpoint) -> bool:
        if isinstance(end, SpliceEndpoint):
            return True
        if isinstance(end, CableEndpoint):
            return end == landing
        if end.component != landing.component:
            return False
        component = self.components[end.component]
        if isinstance(landing, PortEndpoint):
            port = component.ports[landing.port]
            if port.terminals:
                return end.terminal in port.terminals
        return not any(end.terminal in other.terminals for other in component.ports.values())

    def _check_endpoint(self, end: WireEndpoint, path: str) -> None:
        if isinstance(end, SpliceEndpoint):
            if end.splice not in self.splices:
                raise WiringError(f"{path}.splice: unknown splice {end.splice!r}")
            return
        component = self.components.get(end.component)
        if component is None:
            raise WiringError(f"{path}.component: unknown component {end.component!r}")
        if isinstance(end, CableEndpoint):
            if isinstance(end, PortEndpoint) and end.port not in component.ports:
                raise WiringError(f"{path}.port: unknown port {end.port!r} on {end.component!r}")
            return
        if end.terminal not in component.terminals:
            raise WiringError(
                f"{path}.terminal: unknown terminal {end.terminal!r} on {end.component!r}"
            )
        if component.kind == "rack" and end.side is None:
            raise WiringError(
                f"{path}.side: supply physical side 'a' or 'b' for rack {end.component!r}"
            )
        if component.kind != "rack" and end.side is not None:
            raise WiringError(f"{path}.side: only racks have a physical side")

    @classmethod
    def from_dict(cls, document: Mapping) -> Circuit:
        """Load a version 1 wiring document. Paths in errors use the original IDs."""
        root = _fields(
            document,
            "$",
            ("schema_version", "components"),
            ("wires", "cables", "jumper_bars", "splices"),
        )
        if type(root["schema_version"]) is not int or root["schema_version"] != 1:
            raise WiringError("$.schema_version: expected integer 1")
        return cls(
            components=_records(root["components"], "components", _read_component),
            wires=_records(root.get("wires", {}), "wires", _read_wire),
            cables=_records(root.get("cables", {}), "cables", _read_cable),
            jumper_bars=_records(root.get("jumper_bars", {}), "jumper_bars", _read_bar),
            splices=_records(root.get("splices", {}), "splices", _read_splice),
        )


def _landing_name(end: CableEndpoint) -> str:
    return f"{end.component}/{end.port}" if isinstance(end, PortEndpoint) else end.component


def _fields(value: object, path: str, required: tuple, optional: tuple = ()) -> Mapping:
    obj = _object(value, path)
    for key in required:
        if key not in obj:
            raise WiringError(f"{path}.{key}: missing required field")
    for key in obj:
        if key not in required and key not in optional:
            raise WiringError(f"{path}.{key}: unknown field")
    return obj


def _records(value: object, path: str, read: Callable[[str, object, str], T]) -> dict[str, T]:
    result = {}
    for key, record in _object(value, path).items():
        _text(key, path)
        result[key] = read(key, record, f"{path}.{key}")
    return result


def _read_terminal(key: str, record: object, path: str) -> Terminal:
    return Terminal(key, **_fields(record, path, (), ("label",)))


def _read_port(key: str, record: object, path: str) -> Port:
    return Port(key, **_fields(record, path, (), ("label", "terminals", "connector_type")))


def _read_splice(key: str, record: object, path: str) -> Splice:
    return Splice(key, **_fields(record, path, (), ("label",)))


def _read_component(key: str, record: object, path: str) -> Component:
    fields = dict(
        _fields(
            record,
            path,
            ("label",),
            ("terminals", "kind", "description", "internal_groups", "ports"),
        )
    )
    fields["terminals"] = _records(fields.get("terminals", {}), f"{path}.terminals", _read_terminal)
    fields["ports"] = _records(fields.get("ports", {}), f"{path}.ports", _read_port)
    return Component(key, **fields)


def _read_landing(obj: Mapping, path: str) -> CableEndpoint:
    if "port" in obj:
        return PortEndpoint(**_fields(obj, path, ("component", "port")))
    return ComponentEndpoint(**_fields(obj, path, ("component",)))


def _read_wire(key: str, record: object, path: str) -> Wire:
    fields = dict(_fields(record, path, ("ends",), ("cable", "core_id", "colors")))
    ends = []
    for i, raw in enumerate(_sequence(fields["ends"], f"{path}.ends")):
        where = f"{path}.ends[{i}]"
        obj = _object(raw, where)
        try:
            if "splice" in obj:
                ends.append(SpliceEndpoint(**_fields(obj, where, ("splice",))))
            elif "terminal" in obj:
                ends.append(Endpoint(**_fields(obj, where, ("component", "terminal"), ("side",))))
            else:
                ends.append(_read_landing(obj, where))
        except WiringError as error:
            raise WiringError(f"{where}: {error}") from error
    fields["ends"] = tuple(ends)
    return Wire(key, **fields)


def _read_cable(key: str, record: object, path: str) -> Cable:
    fields = dict(_fields(record, path, (), ("colors", "ends")))
    if fields.get("ends") is not None:
        ends = []
        for index, raw in enumerate(_sequence(fields["ends"], f"{path}.ends")):
            where = f"{path}.ends[{index}]"
            try:
                ends.append(_read_landing(_object(raw, where), where))
            except WiringError as error:
                raise WiringError(f"{where}: {error}") from error
        fields["ends"] = tuple(ends)
    return Cable(key, **fields)


def _read_bar(key: str, record: object, path: str) -> JumperBar:
    return JumperBar(key, **_fields(record, path, ("rack", "side", "positions")))


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise WiringError(f"Duplicate JSON key {key!r}")
        result[key] = value
    return result


def load_wiring(path: str | Path) -> Circuit:
    """Read a UTF-8 JSON document, rejecting duplicate keys before conversion."""
    with Path(path).open(encoding="utf-8") as stream:
        document = json.load(stream, object_pairs_hook=_unique_keys)
    return Circuit.from_dict(document)
