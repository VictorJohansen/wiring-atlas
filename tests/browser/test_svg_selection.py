"""Exercise native mouse selection in a standalone SVG (see AGENTS.md)."""

import pytest

from wiring_atlas import Circuit, render_svg

playwright = pytest.importorskip("playwright.sync_api")

COMPONENT_ID = "LAB-BOX-007-003"
NAME = "Bench sensor"


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def browser(request):
    with (
        playwright.sync_playwright() as browsers,
        getattr(browsers, request.param).launch() as instance,
    ):
        yield instance


@pytest.fixture(scope="module")
def drawing(tmp_path_factory):
    circuit = Circuit.from_dict(
        {
            "schema_version": 1,
            "components": {
                COMPONENT_ID: {"label": NAME, "terminals": {"A": {}}},
                "J2": {"label": "Panel", "terminals": {"B": {}}},
            },
            "wires": {
                "W1": {
                    "ends": [
                        {"component": COMPONENT_ID, "terminal": "A"},
                        {"component": "J2", "terminal": "B"},
                    ]
                }
            },
        }
    )
    path = tmp_path_factory.mktemp("drawing") / "diagram.svg"
    path.write_text(render_svg(circuit), encoding="utf-8")
    return path.as_uri()


@pytest.mark.parametrize(
    ("css_class", "gesture", "expected"),
    [
        ("code", "drag left", COMPONENT_ID),
        ("code", "drag right", COMPONENT_ID),
        ("code", "click", COMPONENT_ID),
        ("name", "drag within", "Bench"),
    ],
)
def test_header_selection(browser, drawing, css_class, gesture, expected):
    with browser.new_page() as page:
        page.goto(drawing)
        label = page.locator(f'[data-component-id="{COMPONENT_ID}"] > text.{css_class}')
        # Measure the visible characters, excluding any extra hit area.
        left, right, y = label.evaluate(
            """(element, length) => {
                const start = element.getStartPositionOfChar(0);
                const end = element.getEndPositionOfChar(length - 1);
                const glyph = element.getExtentOfChar(0);
                const matrix = element.getScreenCTM();
                const middle = new DOMPoint(start.x, glyph.y + glyph.height / 2);
                return [start.matrixTransform(matrix).x, end.matrixTransform(matrix).x,
                        middle.matrixTransform(matrix).y];
            }""",
            len(expected),
        )
        if gesture == "click":
            page.mouse.click((left + right) / 2, y)
        else:
            start, end = {
                "drag left": (right - 1, left - 5),
                "drag right": (left + 1, right + 5),
                "drag within": (left + 1, right - 1),
            }[gesture]
            page.mouse.move(start, y)
            page.mouse.down()
            page.mouse.move(end, y, steps=10)
            page.mouse.up()
        assert page.evaluate("window.getSelection().toString()") == expected
