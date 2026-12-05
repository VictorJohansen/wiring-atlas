# Working on Wiring Atlas

## Development checks

Run these commands from the repository root. The test suite checks model validation, layout, rendering and the checked-in example outputs.

```sh
uv sync --locked
uv run --locked pytest
uv run --locked ruff check
uv run --locked ruff format --check
```

Use a test path such as `uv run --locked pytest tests/test_svg.py` while working. Run `uv build` when changing packaging or the public API. The [CI workflow](.github/workflows/check.yml) also installs the wheel outside the checkout and renders the examples from that install.

To check text selection in standalone SVGs, install the two browser engines and run the mouse-interaction tests. These checks use Playwright as an optional test tool.

```sh
uv run --locked --with playwright playwright install chromium webkit
uv run --locked --with playwright pytest tests/browser
```

## Changes

Use short-lived branches, conventional commit messages and pull requests. Include tests for changes to validation, layout or generated output. Refresh the runnable example and its checked-in outputs when an output convention changes.

The [extension guide](docs/extending-the-model.md) describes layer boundaries, validation and output conventions. Keep the model independent of rendering and external services. Keep the README focused on using the package and implementation guides under [docs](docs/).
