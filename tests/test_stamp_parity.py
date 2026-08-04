"""Cross-language parity between the two stamp layouts.

`bulletgen/stamp.py` renders the asset that ships; `tools/designer/stamp.js`
renders the preview the user designs against. Two implementations of the same
layout will drift, and the drift is invisible until someone notices the shipped
stamp does not match what they laid out.

Rendering differently is survivable -- Pillow and canvas rasterise text
differently no matter what. Disagreeing about *where* things go is not, so the
placement arithmetic is extracted on both sides and diffed here directly.

Skipped when node is unavailable, since it is only needed for this check.
"""

import json
import os
import shutil
import subprocess

import pytest

from bulletgen.stamp import StampSpec, layout_of

DESIGNER = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "designer"
)
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

# Spread across the interesting corners: a default, a big primer that forces
# the text outward, a huge font that has to be shrunk to fit, and a text radius
# pushed past both limits.
CASES = [
    ({}, 512, 0.0),
    ({}, 512, 0.45),
    ({}, 256, 0.45),
    ({"font_size": 0.30}, 512, 0.5),
    ({"text_radius": 0.99}, 512, 0.45),
    ({"text_radius": 0.10}, 512, 0.45),
    ({"font_size": 0.05, "text_radius": 0.85}, 1024, 0.3),
    ({"font_size": 0.20}, 128, 0.6),
]


def _js_layouts():
    script = """
import { layoutOf } from './stamp.js';
const cases = JSON.parse(process.argv[2]);
const out = cases.map(([spec, size, primer]) => {
  const full = { textRadius: 0.70, fontSize: 0.11, depth: 0.75, ...spec };
  return layoutOf(full, size, primer);
});
console.log(JSON.stringify(out));
"""
    path = os.path.join(DESIGNER, "_parity_probe.mjs")
    js_names = {
        "text_radius": "textRadius",
        "font_size": "fontSize",
        "depth": "depth",
    }
    payload = json.dumps(
        [
            [{js_names[k]: v for k, v in overrides.items()}, size, primer]
            for overrides, size, primer in CASES
        ]
    )
    try:
        with open(path, "w", encoding="utf-8") as stream:
            stream.write(script)
        result = subprocess.run(
            [NODE, path, payload],
            cwd=DESIGNER,
            capture_output=True,
            text=True,
            timeout=30,
        )
    finally:
        if os.path.exists(path):
            os.remove(path)

    if result.returncode != 0:
        pytest.fail(f"node probe failed:\n{result.stderr}")
    return json.loads(result.stdout)


def test_layouts_agree_across_languages():
    js = _js_layouts()
    assert len(js) == len(CASES)

    for (overrides, size, primer), other in zip(CASES, js):
        spec = StampSpec(**overrides)
        mine = layout_of(spec, size, primer)
        label = f"{overrides} size={size} primer={primer}"

        assert other["fontPx"] == mine.font_px, f"font size differs for {label}"
        assert other["textRadius"] == pytest.approx(mine.text_radius, abs=1e-9), (
            f"text radius differs for {label} -- the designer would place text "
            f"somewhere the pipeline will not"
        )
        assert other["primerRadius"] == pytest.approx(mine.primer_radius, abs=1e-9)
        assert other["headRadius"] == pytest.approx(mine.head_radius, abs=1e-9)


def test_designer_defaults_match_the_python_dataclass():
    """The two default sets have to agree, or a fresh stamp differs immediately."""
    source = open(os.path.join(DESIGNER, "stamp.js"), encoding="utf-8").read()
    defaults = StampSpec()
    for js_name, value in (
        ("textRadius", defaults.text_radius),
        ("fontSize", defaults.font_size),
        ("depth", defaults.depth),
    ):
        assert f"{js_name}: {value}" in source, (
            f"designer default for {js_name} does not match StampSpec ({value})"
        )
