# Python API

Import the library from `wiring_atlas`. A `Circuit` holds the physical wiring. Use it directly to make a table, or supply it together with an optional `Layout` to draw an SVG. The [package exports](../src/wiring_atlas/__init__.py) list the public names.

## Build a circuit

`load_wiring(path)` reads a UTF-8 file from a string or `Path` and returns a validated `Circuit`. Use `Circuit.from_dict(document)` when your application already has a mapping in the [wiring document format](wiring-format.md). You can also construct the records directly.

```python
from wiring_atlas import Circuit, Component, Endpoint, Terminal, Wire, connection_rows

switch = Component("S1", "Switch", terminals={"1": Terminal("1", "COM")})
lamp = Component("L1", "Lamp", terminals={"A": Terminal("A", "Supply")})
wire = Wire("W1", (Endpoint("S1", "1"), Endpoint("L1", "A")), colors=("blue",))
circuit = Circuit(components={"S1": switch, "L1": lamp}, wires={"W1": wire})

(row,) = connection_rows(circuit)
assert row.wire_id == "W1"
assert row.ends[1] == Endpoint("L1", "A")
```

Use the object's own ID as its map key. Model records are frozen dataclasses. Construction copies the ID maps into read-only mappings and normalizes sequences such as wire ends and colors to tuples. Construct a new circuit when the wiring changes.

| Record | What it identifies |
| --- | --- |
| `Component`, `Terminal`, `Port` | A device and its local terminal and connector inventory. |
| `Wire`, `Cable`, `Splice`, `JumperBar` | A physical wire segment, cable assembly, joint, or removable rack bridge. |
| `Endpoint`, `SpliceEndpoint` | A traced wire end at a terminal or splice. |
| `ComponentEndpoint`, `PortEndpoint` | A direct cable entry or connector. The same record can identify the known attachment of a core whose contact is untraced. |

`CableEndpoint` is the type alias for the two cable attachment forms. `WireEndpoint` includes all four endpoint types. For a wire in a cable with declared ends, `circuit.cable_end_indices(wire)` returns the two indices into `wire.ends` in cable-attachment order. This lets callers match opposite ends even when a wire was entered in reverse.

## Read rows and render output

| Call | Return value |
| --- | --- |
| `connection_rows(circuit)` | A list of frozen `ConnectionRow` records sorted by `wire_id`. Each holds its two `ends` in input order, optional `cable` and `core_id`, and ordered `colors`. |
| `cable_rows(circuit)` | A list of frozen `CableRow` records sorted by `cable_id`. Includes each cable with declared `ends`, even if it has no traced cores. Each row also holds its jacket `colors`. |
| `render_markdown(circuit)` | A Markdown string. Optional columns and sections reflect the available physical records. Use the row functions to build your own columns. |
| `render_svg(circuit, layout=None, *, theme="light", width=None, height=None, title="Wiring diagram", cutaway_ports=None)` | An SVG string. Omitting the layout places and routes the circuit automatically. See the [layout guide](layout.md) for sizing, themes and port selection. |

The renderers return text for the caller to embed or write. To join SVG elements to host records, read the original IDs from the `data-component-id`, `data-wire-id`, `data-cable-id`, `data-splice-id` and `data-jumper-bar-id` attributes. A component header includes invisible spans around its ID for mouse selection, so flattening its text can duplicate the ID. Look up `data-port-id` and `data-terminal-id` within their component group. On a rack, `data-side` distinguishes the two contacts at the same position.

```python
from wiring_atlas import load_wiring, render_markdown, render_svg

circuit = load_wiring("examples/reversed-cable.json")
diagram = render_svg(circuit)
table = render_markdown(circuit)
```

## Edit geometry

| Call | Use |
| --- | --- |
| `auto_place(circuit)` | Get a dictionary of editable `Placement` records keyed by component ID. |
| `auto_route(circuit, placements=None, ...)` | Build a `Layout` using automatic routes and any supplied manual overrides. Each placed component has a `Box` with terminal `Pin` anchors. |
| `build_route(circuit, placements, wire_id, bends, ...)` | Validate one loose wire against its actual anchors and obstacles and return a `Polyline` including both ends. |
| `validate_route(start, end, bends, ...)` | Validate geometry directly from two `Pin` anchors and optional rectangular obstacles. A `Point` is an `(x, y)` pair and a `Polyline` is a tuple of points. |
| `layout_to_dict(layout)`, `layout_from_dict(circuit, document)` | Save JSON-compatible drawing instructions and restore them against the circuit. |

The [placement and routing examples](layout.md#place-components) show how to change one box or bend, inspect a wire's paths and save the result.

## Handle invalid input

- Catch `WiringError` for invalid model fields or references, whether constructing records in Python or parsing a wiring document. The file loader also uses it for duplicate JSON object keys.
- When reading a file, malformed JSON raises `json.JSONDecodeError`, invalid UTF-8 raises `UnicodeDecodeError`, and filesystem failures raise `OSError`.
- Catch `RouteError` for an invalid placement, saved layout or route. Both `WiringError` and `RouteError` are subclasses of `ValueError`.
