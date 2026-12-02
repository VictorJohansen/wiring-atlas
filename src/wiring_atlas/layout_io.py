"""Save editing instructions separately from the wiring being drawn."""

from collections.abc import Mapping

from .layout import Layout, Placement, _opposite, auto_route
from .model import Circuit
from .routing import RouteError


def layout_to_dict(layout: Layout) -> dict:
    """Capture a routed layout as JSON-compatible placements and manual bends."""
    placements = {}
    for key, box in layout.boxes.items():
        place = {"x": box.x, "y": box.y}
        drawing_sides = {}
        flipped = box.flipped or any(
            side == "a" and pin.side == "right" for (_, side), pin in box.pins.items()
        )
        if flipped:
            place["flipped"] = True
        for (terminal, physical_side), pin in box.pins.items():
            if physical_side is None:
                drawing_sides[terminal] = _opposite(pin.side) if flipped else pin.side
        if drawing_sides:
            place["terminal_sides"] = drawing_sides
        if box.ports:
            # Rack flip is applied after resolving drawing-side choices.
            place["port_sides"] = {
                pid: _opposite(pin.side) if flipped else pin.side for pid, pin in box.ports.items()
            }
        placements[key] = place

    def bends(path):
        return [list(point) for point in path[1:-1]]

    cable_ends = {}
    for key, path in layout.cables.items():
        if key in layout.port_attached_cables:
            continue
        ends = []
        for i, point in enumerate((path[0], path[-1])):
            anchor = layout.jacket_landings.get((key, i))
            ends.append(None if anchor and anchor.point == point else list(point))
        if any(end is not None for end in ends):
            cable_ends[key] = ends

    return {
        "schema_version": 1,
        **(
            {"splice_positions": {key: list(point) for key, point in layout.splices.items()}}
            if layout.splices
            else {}
        ),
        "placements": placements,
        "wire_bends": {
            key: bends(paths[0]) for key, paths in layout.wires.items() if len(paths) == 1
        },
        "fanout_bends": {
            key: {str(index): bends(path) for index, path in enumerate(paths) if path}
            for key, paths in layout.wires.items()
            if len(paths) == 2 and any(paths)
        },
        "cable_ends": cable_ends,
        "cable_bends": {key: bends(path) for key, path in layout.cables.items()},
    }


def _mapping(value: object, name: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise RouteError(f"{name}: expected an object")
    return value


def _points(value: object, name: str) -> list | tuple:
    if not isinstance(value, (list, tuple)):
        raise RouteError(f"{name}: expected a list of points")
    return value


def layout_from_dict(circuit: Circuit, document: Mapping) -> Layout:
    """Restore and validate a saved layout. Unspecified placements and runs are automatic."""
    document = _mapping(document, "layout")
    allowed = {
        "schema_version",
        "placements",
        "wire_bends",
        "cable_bends",
        "cable_ends",
        "fanout_bends",
        "splice_positions",
    }
    if unknown := document.keys() - allowed:
        raise RouteError(f"layout: unknown field {next(iter(unknown))!r}")
    if type(document.get("schema_version")) is not int or document["schema_version"] != 1:
        raise RouteError("layout.schema_version: expected integer 1")

    placements = {}
    for key, record in _mapping(document.get("placements", {}), "placements").items():
        place = _mapping(record, f"placements.{key}")
        if (place.keys() - {"x", "y", "flipped", "terminal_sides", "port_sides"}) or not {
            "x",
            "y",
        } <= place.keys():
            raise RouteError(f"placements.{key}: use x, y and optional flipped and side maps")
        flipped = place.get("flipped", False)
        if not isinstance(flipped, bool):
            raise RouteError(f"placements.{key}.flipped: expected true or false")
        sides = _mapping(place.get("terminal_sides", {}), f"placements.{key}.terminal_sides")
        ports = _mapping(place.get("port_sides", {}), f"placements.{key}.port_sides")
        placements[key] = Placement(
            place["x"],
            place["y"],
            flipped=flipped,
            terminal_sides=dict(sides),
            port_sides=dict(ports),
        )

    def routes(name):
        return {
            key: _points(value, f"{name}.{key}")
            for key, value in _mapping(document.get(name, {}), name).items()
        }

    fanouts = {}
    for key, ends in _mapping(document.get("fanout_bends", {}), "fanout_bends").items():
        for index, points in _mapping(ends, f"fanout_bends.{key}").items():
            if index not in ("0", "1"):
                raise RouteError(f"fanout_bends.{key}: expected endpoint key '0' or '1'")
            fanouts[key, int(index)] = _points(points, f"fanout_bends.{key}.{index}")
    return auto_route(
        circuit,
        placements,
        wire_bends=routes("wire_bends"),
        cable_bends=routes("cable_bends"),
        cable_ends=routes("cable_ends"),
        fanout_bends=fanouts,
        splice_positions=_mapping(document.get("splice_positions", {}), "splice_positions"),
    )
