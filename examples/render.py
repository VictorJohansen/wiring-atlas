"""Generate the light and dark diagrams and connection table for a wiring document."""

import argparse
from collections.abc import Sequence
from pathlib import Path

from wiring_atlas import PortEndpoint, auto_route, load_wiring, render_markdown, render_svg


def write_example(
    source: Path, output_dir: Path, *, cutaway_ports: Sequence[PortEndpoint] | None = None
) -> None:
    circuit = load_wiring(source)
    layout = auto_route(circuit)
    output_dir.mkdir(parents=True, exist_ok=True)
    for theme in ("light", "dark"):
        svg = render_svg(
            circuit,
            layout,
            theme=theme,
            title=source.stem.replace("-", " ").title(),
            cutaway_ports=cutaway_ports,
        )
        (output_dir / f"{source.stem}-{theme}.svg").write_text(svg, encoding="utf-8")
    (output_dir / f"{source.stem}.md").write_text(render_markdown(circuit), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument(
        "--cutaway",
        nargs=2,
        action="append",
        metavar=("COMPONENT", "PORT"),
        help="limit the plug style to these ports (repeatable; default: all ports)",
    )
    args = parser.parse_args()
    write_example(
        args.source,
        args.output_dir,
        cutaway_ports=[PortEndpoint(*end) for end in args.cutaway] if args.cutaway else None,
    )
