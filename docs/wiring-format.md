# Wiring document

A wiring document describes the installed parts and their connections. Start with the [three-core example](../examples/reversed-cable.json) to see a complete document.

## Document shape

The root is a UTF-8 JSON object. Supply the integer `1` for `schema_version` and an object for `components`. The other four collections are optional and default to empty objects. Each collection is keyed by ID. Keep IDs as nonblank strings, including numeric markings such as `"01"`. A reference uses that exact key. The loader rejects unknown fields and duplicate JSON object keys.

| Collection | Contents |
| --- | --- |
| `components` | Installed objects keyed by component ID. Each has a label and can declare terminals and named ports. |
| `wires` | Physical conductors keyed by wire ID. Each has two endpoint records in `ends`. |
| `cables` | Cable assemblies keyed by ID. A cable can specify its two physical attachment points, its jacket colors, or both. Each traced wire can refer to its cable. |
| `splices` | Individual conductor joints keyed by splice ID. Each can have a display label. |
| `jumper_bars` | Installed bridges keyed by ID. Each names a rack, a physical side and the positions it joins. |

A terminal has an ID local to its component and an optional display label. For example, two distinct terminal keys can both carry the label `GND`. Optional component descriptions can explain the installed part. Several wires may land on one terminal. A terminal may also be listed without any wire.

## Connections and parts

Each wire has exactly two undirected ends. A loose wire can end at a terminal or a splice. A terminal endpoint has the shape `{"component": "J1", "terminal": "A3"}`. For a rack terminal, also supply its physical `"side": "a"` or `"side": "b"`. Each position of a component with `"kind": "rack"` connects straight through between A and B. A jumper bar joins at least two distinct positions on one side. A wire jumper is an ordinary wire. See the [rack example](../examples/terminal-rack.json).

A `kind: "external"` component identifies the visible end of a connection that continues beyond the diagram. For a distribution block, use an ordinary component and declare `"internal_groups": [["1", "2", "3"]]`. Each listed group describes terminals already connected inside that part.

An optional `cable` on a wire refers to the jacket. An optional `core_id` holds a marking unique within that cable. The wire ID is unique within `wires`. Both jackets and wires accept an optional ordered `colors` list, for example `["black"]` or `["green", "yellow"]`. Multiple colors describe stripes on one wire or jacket. Omit `core_id` or `colors` when the marking is unknown.

## Ports and cable assemblies

Choose each entry in `cables.<id>.ends` by how that end of the cable attaches. The [illustrated guide](layout.md#cable-endings) shows all four renderings.

| Cable attachment | JSON endpoint | Python endpoint |
| --- | --- | --- |
| Direct entry into the component, such as a captive motor lead | `{"component": "M1"}` | `ComponentEndpoint("M1")` |
| Plug seated in a named port | `{"component": "CTRL", "port": "E0"}` | `PortEndpoint("CTRL", "E0")` |

A port ID is unique within its component. A cable may connect any two attachment points before a conductor has been traced. The [motor harness example](../examples/port-harness.json) has a plug at the controller end, a direct entry at the motor, and zero wire rows.

If you know a core lands on a particular terminal, use its terminal endpoint in `wires.<id>.ends`. If you know the core belongs to the cable but its contact at one end is untraced, repeat the cable's attachment point at that end. For example, a core in the [power cord](../examples/power-cord.json) runs from `{"component": "WALL", "port": "out"}` to `{"component": "PS1", "terminal": "2"}`. The table records the known attachment and the diagram draws the core at the charger. Use this representation only for a core in a cable with declared ends.

When the physical connector is known, use the optional `connector_type` field. For example, `"J1": {"label": "Service", "connector_type": "USB-C"}` records a USB-C service port. Labels and connector types can repeat across ports. Use any nonblank designation from the host project and omit the field when it is unknown. In Python, read it from `port.connector_type`. Wiring Atlas uses the port ID for connections and accepts cables with different connector types at their ends.

When a connector's contacts are known, list their existing component-local IDs on its port. This controller assigns two contacts to socket E0.

```json
{
  "label": "Motion controller",
  "terminals": {"E0.1": {"label": "A"}, "E0.2": {"label": "B"}},
  "ports": {"E0": {"label": "Motor socket", "terminals": ["E0.1", "E0.2"]}}
}
```

Port membership describes where the contacts are located. Each listed terminal must exist on the component and can belong to at most one port. Electrical continuity is expressed by wires, splices, rack feed-throughs and `internal_groups`. Add an individual wire with its real endpoints and cable ID when its landings are known. The order of a wire's ends can be the reverse of the declared cable ends. If two ports on one device could both own a traced contact, specify the terminal membership to resolve the ambiguity.

## Splices

Use one splice ID per electrical joint. In the [spliced cable example](../examples/spliced-cable.json), the green wire in C1 and the yellow wire in C2 each have an end at `{"splice": "S1"}`. The white return wires share a separate joint, S2. Even when the joints sit next to each other, they stay electrically independent. In Python, the same endpoint is `SpliceEndpoint("S1")`. A branch splice can have three or more wire ends. Each segment retains its own ID, color and cable membership in the connection table. The diagram draws a small joint at the splice.

## Validate a document

Use the [bundled JSON Schema](../src/wiring_atlas/wiring.schema.json) to configure an editor or validate the field shapes in an exporter. You can read the schema from an installed package with the standard library.

```python
import json
from importlib.resources import files

resource = files("wiring_atlas").joinpath("wiring.schema.json")
schema = json.loads(resource.read_text(encoding="utf-8"))
```

Load the document with Wiring Atlas to check relationships between records, including endpoint existence, cable membership, core-marking uniqueness and physical rack sides. For rows and SVG attributes that expose those IDs to your application, see [Read rows and render output](python-api.md#read-rows-and-render-output).
