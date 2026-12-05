# Placement, routes and SVG

Call `render_svg(circuit)` for a drawing with automatic placement and routing. All geometry uses SVG user units. Positive x goes right and positive y goes down. The generated SVG has a transparent background. Use `theme="light"` or `theme="dark"`. Supply a positive numeric `width` or `height` in CSS pixels to scale the complete drawing proportionally. Supplying both fits the drawing inside that viewport and centers it.

Open the SVG itself in a browser and click a component ID to select the whole identifier for copying. Names, terminal labels and wire labels support ordinary text selection.

## Cable endings

![Four cable endings. A jacket can enter a component directly or enter a plug seated in a port. Traced wires can land directly on component terminals or pass through the plug to their contacts.](images/four-cable-endings.svg)

Read each end of the cable independently. A cable attached directly to a component meets the enclosure. A cable attached to a named port has a plug at that port. When individual landings are known, each wire can be followed to its own terminal. When only the attachment point is known, the jacket runs to that point.

In the [power cord example](../examples/power-cord.json), both ends plug in. The wall outlet is known only by its port, while the charger's three contacts have individually traced wires. The [resulting diagram](../examples/output/power-cord-light.svg) shows the intact jacket entering the wall plug and the colored cores passing through the charger plug.

## Place components

```python
from wiring_atlas import auto_place, auto_route, load_wiring, render_svg

circuit = load_wiring("examples/reversed-cable.json")
positions = auto_place(circuit)
positions["J2"].y += 64
layout = auto_route(circuit, positions)
svg = render_svg(circuit, layout, width=800)
```

A placement's `x` and `y` locate its upper-left corner. You can also supply a mapping of ID to `Placement(x, y)`. Missing components retain automatic placements. Terminals appear on the left or right. To place a particular ordinary terminal on a drawing side, set its entry in `placement.terminal_sides` to `"left"` or `"right"`. Set a rack's `flipped` to true to swap where sides A and B are drawn. Every wire still refers to the same physical side.

## Edit wire bends

A manual route is an ordered sequence of bend points between two anchors. The wire supplies the anchors. Omitting its entry selects auto-routing. Passing an empty sequence explicitly requests a single straight segment. Each segment, including the first and last, must be horizontal or vertical. A wire leaves and enters a terminal horizontally from its exposed side.

```python
from wiring_atlas import auto_place, auto_route, build_route, load_wiring

circuit = load_wiring("examples/terminal-rack.json")
positions = auto_place(circuit)
positions["EXT1"].y += 32
initial = auto_route(circuit, positions)

start, *_, end = initial.wires["W1"][0]
mid_x = (start[0] + end[0]) / 2
bends = [(mid_x, start[1]), (mid_x, end[1])]
path = build_route(circuit, positions, "W1", bends)
edited = auto_route(circuit, positions, wire_bends={"W1": bends})
```

`build_route` validates one loose wire and returns its complete path, including its anchors. `auto_route` applies the same validation to all proposed paths. A `RouteError` identifies the wire or route with the invalid segment. If a placement changes, pass the desired bend lists through `auto_route` again.

Automatic routing reserves the approach to a terminal for its conductors. At a plug, wires and jackets aim to run straight for 24 units beyond the housing before turning. A nearby component can shorten that exit. For parallel wires, the router looks for a gap between their visible outlines, including where one wire turns alongside another. For runs involving a cable, it aims for 12 units of visible space between the outer edges. It prefers a clear detour over an extra crossing and penalizes bends that would look like electrical junctions. Wires sharing a terminal can share its approach. Explicit bend lists keep the path you supplied.

When a cable would wrap stripped cores around a component, the router looks for space to put the breakout on the side with the terminals. This lets the jacket make the longer turn. At a facing breakout, the cores bend in terminal order as they enter the jacket. The router reserves space around the collar and along the first section of jacket so a reader can distinguish the merge from a nearby crossing. Crowded placements can still require closer spacing or crossings.

Two references inform these choices. Wybrow, Marriott and Stuckey describe ordering connectors before spacing their parallel segments. The yFiles routing guide treats spacing along a run and the lengths of the approaches to its endpoints as separate controls. [Orthogonal Connector Routing, §5](https://users.monash.edu/~mwybrow/papers/wybrow-gd-2009.pdf) · [yFiles edge routing](https://docs.yworks.com/yfiles-html/dguide/polyline_router/#_distances_and_lengths)

For cables, use `cable_bends={"C1": bends}` for the jacket and `fanout_bends={("W1", 0): bends}` for an individual wire end. Endpoint index 0 or 1 refers to its position in `wire.ends`. Each fan-out runs from the component toward the jacket. Read the generated positions from `layout.boxes`, wire paths from `layout.wires` and jacket paths from `layout.cables`. To reuse a generated path as a manual bend list, take `path[1:-1]`.

SVG line jumps are added after routing. The horizontal conductor arches upward at a crossing. A cable jacket uses a taller arch to leave visible space underneath. It can span several closely spaced vertical conductors in one jump. When a label cannot fit beside its wire or cable, the renderer places it in open space and draws a dashed leader back to the conductor. Changing the display size, theme or routing has no effect on the connection rows.

## Save a layout

Save drawing geometry alongside the wiring document when you want repeatable manual edits. The same wiring document can have several layouts.

```python
import json

from wiring_atlas import auto_route, layout_from_dict, layout_to_dict, load_wiring

circuit = load_wiring("examples/reversed-cable.json")
drawing = layout_to_dict(auto_route(circuit))
saved_json = json.dumps(drawing, indent=2)
restored = layout_from_dict(circuit, json.loads(saved_json))
```

Only the integer `schema_version` field is required. Use version `1`. The optional maps are `placements`, `splice_positions`, `wire_bends`, `cable_ends`, `cable_bends` and `fanout_bends`. For example, `"fanout_bends": {"W1": {"0": [[60, 40], [60, 70]]}}` sets the bends at one end. The anchors come from the current boxes and jacket. Remove a route entry to let the router recompute it. Restore applies the same path checks as editing through Python. For a jacket fixed at one end and fanning out at the other, a saved entry such as `"cable_ends": {"C1": [null, [350, 95]]}` keeps the first end attached and places the second breakout. Only traced wire ends have fan-out bends.

## Port appearance

A connected port has a plug body on the outside of the component. For traced landings, the wires cross the housing and reach their terminal circles at the component wall. A vertical divider spans the port’s terminal rows. When the name is too wide to sit beside the divider, it moves above the pins, as in the [power supply example](../examples/output/cutaway-inlet-light.svg). On a termination rack the name also sits above the pins, and the divider has a small gap at each feed-through. An unused port shows its socket.

Use `placements["CTRL"].port_sides["E0"] = "right"` to place a port on a particular side. By default all ports use the illustrated appearance. To limit it to selected ports, pass an iterable such as `cutaway_ports=[PortEndpoint("PS1", "AC")]` to `render_svg`. An empty list selects the compact markers throughout. To adopt the automatic appearance in a caller that previously selected individual ports, omit the argument.

## Splices

A splice appears as a horizontal sleeve, 42 units long and 8 units thick, labeled with its ID. All wires joined by the splice meet at the center of the sleeve, including when three or more conductors share the joint. A line jump denotes an unrelated crossing. Use `splice_positions` to move the center of the sleeve independently of the components.

```python
from wiring_atlas import auto_place, auto_route, load_wiring

circuit = load_wiring("examples/spliced-cable.json")
placements = auto_place(circuit)
drawing = auto_route(circuit, placements)
x, y = drawing.splices["S1"]
edited = auto_route(circuit, placements, splice_positions={"S1": (x + 40, y)})
```

`layout_to_dict` preserves splice positions and port sides for editing or restoring a drawing. Automatic placement packs disconnected groups side by side when space permits.
