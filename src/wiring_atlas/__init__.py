"""Model physical wiring and render connection tables and diagrams."""

from .layout import Box, Layout, Placement, auto_place, auto_route, build_route
from .layout_io import layout_from_dict, layout_to_dict
from .model import (
    Cable,
    CableEndpoint,
    Circuit,
    Component,
    ComponentEndpoint,
    Endpoint,
    JumperBar,
    Port,
    PortEndpoint,
    Splice,
    SpliceEndpoint,
    Terminal,
    Wire,
    WireEndpoint,
    WiringError,
    load_wiring,
)
from .routing import Pin, Point, Polyline, RouteError, validate_route
from .svg import render_svg
from .table import CableRow, ConnectionRow, cable_rows, connection_rows, render_markdown

__all__ = [
    "Box",
    "Cable",
    "CableEndpoint",
    "CableRow",
    "Circuit",
    "Component",
    "ComponentEndpoint",
    "ConnectionRow",
    "Endpoint",
    "JumperBar",
    "Layout",
    "Pin",
    "Placement",
    "Point",
    "Polyline",
    "Port",
    "PortEndpoint",
    "RouteError",
    "Splice",
    "SpliceEndpoint",
    "Terminal",
    "Wire",
    "WireEndpoint",
    "WiringError",
    "auto_place",
    "auto_route",
    "build_route",
    "cable_rows",
    "connection_rows",
    "layout_from_dict",
    "layout_to_dict",
    "load_wiring",
    "render_markdown",
    "render_svg",
    "validate_route",
]
