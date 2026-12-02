"""Connection rows and GitHub-flavored Markdown derived from a wiring model."""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

from .model import (
    CableEndpoint,
    Circuit,
    ComponentEndpoint,
    PortEndpoint,
    SpliceEndpoint,
    WireEndpoint,
)


@dataclass(frozen=True)
class ConnectionRow:
    wire_id: str
    ends: tuple[WireEndpoint, WireEndpoint]
    cable: str | None
    core_id: str | None
    colors: tuple[str, ...]


@dataclass(frozen=True)
class CableRow:
    cable_id: str
    ends: tuple[CableEndpoint, CableEndpoint]
    colors: tuple[str, ...]


def cable_rows(circuit: Circuit) -> list[CableRow]:
    """Return the documented cable connections, even without traced cores."""
    rows = []
    for key in sorted(circuit.cables):
        cable = circuit.cables[key]
        if cable.ends is not None:
            rows.append(CableRow(key, cable.ends, cable.colors))
    return rows


def connection_rows(circuit: Circuit) -> list[ConnectionRow]:
    """Return one row per physical wire, sorted by its stable ID.

    The two ends retain their input order for display. Neither end has direction.
    """
    rows = []
    for key in sorted(circuit.wires):
        wire = circuit.wires[key]
        rows.append(ConnectionRow(key, wire.ends, wire.cable, wire.core_id, wire.colors))
    return rows


_MARKDOWN_PUNCTUATION = str.maketrans({char: f"&#{ord(char)};" for char in r"\|`*~_[]!"})


def _cell(text: str) -> str:
    return "<br>".join(escape(text, quote=False).translate(_MARKDOWN_PUNCTUATION).splitlines())


def _line(values: list[str]) -> str:
    return "| " + " | ".join(_cell(value) for value in values) + " |"


def _header(columns: list[str]) -> list[str]:
    return [_line(columns), "| " + " | ".join("---" for _ in columns) + " |"]


def _end_text(circuit: Circuit, end: WireEndpoint) -> str:
    if isinstance(end, CableEndpoint):
        return f"{_landing_text(circuit, end)} · terminal unknown"
    if isinstance(end, SpliceEndpoint):
        splice = circuit.splices[end.splice]
        return f"Splice {splice.id}" + (f" ({splice.label})" if splice.label else "")
    label = circuit.components[end.component].terminals[end.terminal].label
    side = f" · side {end.side.upper()}" if end.side else ""
    suffix = f" ({label})" if label else ""
    return f"{end.component} · {end.terminal}{side}{suffix}"


def _landing_text(circuit: Circuit, end: CableEndpoint) -> str:
    if isinstance(end, ComponentEndpoint):
        return f"{end.component} · direct entry"
    label = circuit.components[end.component].ports[end.port].label
    return f"{end.component} · {end.port}" + (f" ({label})" if label else "")


def render_markdown(circuit: Circuit) -> str:
    """Render physical wire segments, cable landings, jumper bars and internal groups."""
    rows = connection_rows(circuit)
    cables = cable_rows(circuit)
    show_cable = any(row.cable for row in rows)
    show_core = any(row.core_id for row in rows)
    show_colors = any(row.colors for row in rows)
    columns = ["Wire", "End A", "End B"]
    if show_cable:
        columns.append("Cable")
    if show_core:
        columns.append("Core")
    if show_colors:
        columns.append("Color")
    lines = _header(columns) if rows or not cables else []
    for row in rows:
        values = [row.wire_id, *(_end_text(circuit, end) for end in row.ends)]
        if show_cable:
            values.append(row.cable or "")
        if show_core:
            values.append(row.core_id or "")
        if show_colors:
            values.append("/".join(row.colors))
        lines.append(_line(values))

    if cables:
        jacket_colors = any(row.colors for row in cables)
        kind = (
            "Port"
            if all(isinstance(end, PortEndpoint) for row in cables for end in row.ends)
            else "End"
        )
        cable_columns = ["Cable", f"{kind} A", f"{kind} B"] + (
            ["Jacket color"] if jacket_colors else []
        )
        if lines:
            lines.append("")
        lines.extend(["### Cable connections", "", *_header(cable_columns)])
        for cable in cables:
            values = [cable.cable_id, *(_landing_text(circuit, end) for end in cable.ends)]
            if jacket_colors:
                values.append("/".join(cable.colors))
            lines.append(_line(values))

    if circuit.jumper_bars:
        lines.extend(["", "### Jumper bars", "", *_header(["Bar", "Rack", "Side", "Positions"])])
        for key in sorted(circuit.jumper_bars):
            bar = circuit.jumper_bars[key]
            lines.append(_line([bar.id, bar.rack, bar.side.upper(), ", ".join(bar.positions)]))

    groups = [
        [key, ", ".join(group)]
        for key in sorted(circuit.components)
        for group in circuit.components[key].internal_groups
    ]
    if groups:
        lines.extend(
            ["", "### Internal connections", "", *_header(["Component", "Joined terminals"])]
        )
        lines.extend(_line(group) for group in groups)
    return "\n".join(lines) + "\n"
