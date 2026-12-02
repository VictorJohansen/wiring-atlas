# Wiring Atlas

Wiring Atlas is a Python library for documenting physical wiring. Describe components, terminals and wires in JSON or Python. From that one wiring model, generate an SVG diagram for tracing a cable and a Markdown table for looking up where each wire lands.

[Render your first diagram](#render-your-first-diagram) · [Use the Python API](docs/python-api.md) · [Write wiring JSON](docs/wiring-format.md) · [Edit a layout](docs/layout.md) · [Extend the library](docs/extending-the-model.md) · [Run the checks](AGENTS.md#development-checks)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="examples/output/reversed-cable-dark.svg">
  <img src="examples/output/reversed-cable-light.svg" alt="Cable C1 fans into three colored wires at both plugs. The brown core connects J1 pin 1 to J2 pin 3.">
</picture>

[Open the diagram](examples/output/reversed-cable-light.svg) · [Read its connection table](examples/output/reversed-cable.md) · [See its wiring JSON](examples/reversed-cable.json)

## Render your first diagram

Start in the root of a fresh checkout with Git and [uv installed](https://docs.astral.sh/uv/getting-started/installation/). Wiring Atlas runs on Python 3.11 or later. The first command installs the project and its locked development tools into a local virtual environment.

```sh
uv sync --locked
uv run --locked python examples/render.py examples/reversed-cable.json build/first-diagram
```

Open `build/first-diagram/reversed-cable-light.svg` in a browser. The same directory contains the dark SVG and `reversed-cable.md`. Find wire **W1** in the table and follow its brown core between the same two pins in the diagram. To change a landing, edit the example JSON and run the second command again. The [example script](examples/render.py) shows the Python calls that produce both views.

## Use Wiring Atlas in another project

From the consuming project, add the tagged source with uv.

```sh
uv add 'git+https://github.com/VictorJohansen/wiring-atlas-python.git@v0.6.4'
```

To try your own checkout, use `uv add /path/to/wiring-atlas` from the consuming project. The [Python API guide](docs/python-api.md) shows how to load a file or dictionary, work with connection rows and render in memory.

## Explore wiring examples

- [A motor harness](examples/port-harness.json) plugs into a controller and enters the motor directly. The [guide to cable endings](docs/layout.md#cable-endings) illustrates how a jacket or traced core meets a component.
- [A spliced cable](examples/output/spliced-cable-light.svg) shows individual wire segments meeting at sleeved joints. [Wiring JSON](examples/spliced-cable.json)
- [A terminal rack](examples/output/terminal-rack-light.svg) shows feed-through positions and a jumper bar. [Wiring JSON](examples/terminal-rack.json)

## License

The code, documentation, and example artwork are available under the [MIT License](LICENSE).
