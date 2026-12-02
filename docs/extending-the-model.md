# Extend the model or a renderer

## Choose a starting point

| What you want to change | Start here |
| --- | --- |
| Describe a part with terminals that are permanently tied together | Use a component with `internal_groups`. The [wiring format](wiring-format.md#connections-and-parts) describes the existing physical parts. |
| Represent an installed item with its own identity or new references | [Add a model type](#add-a-model-type). A removable jumper bar is an example of a separately identifiable part. |
| Change where a component or wire goes | Edit placement or routing in [layout.py](../src/wiring_atlas/layout.py) or [routing.py](../src/wiring_atlas/routing.py). Check manual, automatic and [saved layouts](layout.md#save-a-layout). |
| Draw an existing connection differently, add a column or write another output format | [Extend a renderer](#extend-a-renderer). Use the circuit and its public row or layout records. |

## Add a model type

1. **Describe one real connection.** Write a small wiring document showing where the part connects and what its ID means. Decide which references are local to a component or cable and which identify a record across its collection.
2. **Add the record and its validation together.** The [model](../src/wiring_atlas/model.py) contains the frozen records, their field checks and the versioned dictionary parser. Put checks requiring another record in `Circuit`. For example, a wire checks its own two ends, and the circuit resolves their component, terminal or splice IDs. Exercise direct Python construction and `Circuit.from_dict` so both paths enforce the rule.
3. **Update the interchange contract.** Change the [schema](../src/wiring_atlas/wiring.schema.json) and the [wiring guide](wiring-format.md) for new JSON fields. Preserve the meaning of existing version 1 documents. An optional collection with an empty default is how splices were added. If callers construct the new record, export it from [the package root](../src/wiring_atlas/__init__.py) and document it in the [Python API](python-api.md).
4. **Carry the part into the appropriate outputs.** An installed wire contributes one connection row. A permanent internal tie belongs to its component. Give a new physical symbol its own SVG group linked to its model ID. Serialize any editable position or bend list in the layout. Pass manual and automatic routes through the shared route validator.
5. **Verify the path a user takes.** Test a valid connection and a bad reference with a useful error. Render the example and inspect its rows and SVG identifiers. For a part with geometry, move it or flip the rack and check its original connections as well as the saved-layout round trip. The [host integration tests](../tests/test_public_api.py) show these checks together.

## Extend a renderer

A connectivity report takes a `Circuit`. Start with [the row functions](python-api.md#read-rows-and-render-output) to obtain typed endpoints, IDs and ordered colors. For example, an application can group `ConnectionRow` records by `row.cable` to print a separate schedule for each cable. Look up device or pin labels on the circuit when formatting a row. Keep endpoint references available for callers even if two printed labels are identical.

A drawing also needs a `Layout`. In the [SVG renderer](../src/wiring_atlas/svg.py), use `layout.boxes` for contact locations and `layout.wires` or `layout.cables` for the routed paths. The [SVG geometry helpers](../src/wiring_atlas/_svg_geometry.py) fit line jumps and place text after routing. A change to the jump shape belongs there. A change to the route's bend points belongs in the router, where it also affects saved layouts. Both geometry layers use the same drawing units. See the [layout guide](layout.md).

Preserve stable model IDs at output boundaries. Keep displayed text and attributes escaped for their output format. The Markdown renderer's cell helper handles table delimiters and line breaks, while the SVG renderer constructs XML elements. Test generated SVG by parsing it and locating the affected model element by its `data-*` attribute, then check the rendered light and dark examples when appearance changes.

Keep the example JSON next to [the render script](../examples/render.py). To refresh a changed example's checked-in SVGs and Markdown table, run the script with its source path and the output directory.

```sh
uv run --locked python examples/render.py examples/reversed-cable.json examples/output
```

Follow the [development checks and contribution workflow](../AGENTS.md) before submitting a change.
