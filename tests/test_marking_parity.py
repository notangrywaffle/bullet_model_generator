"""Cross-language parity for the body markings.

The fourth and last mirror of Python behaviour in the designer, and it is held
to the same bargain as the other three: `bulletgen/markings.py` renders what
ships, `tools/designer/markings.js` renders what the visitor designs against,
and the two must agree about *where* the text goes even though Pillow and canvas
will never agree about how it is rasterised.

It exists at all because the visitor types the text and it has to redraw as they
type, which is the same reason `stamp.js` exists. Both `layoutOf` and `mapSize`
are diffed, the second because the texture is sized from the band's proportions
rather than being square -- and a browser that guessed a different size would
place every line correctly on a canvas of the wrong shape.

Skipped when node is unavailable, since it is only needed for this check.
"""

import pytest

from bulletgen.markings import (
    DEFAULT_WIDTH,
    MarkingSpec,
    band_aspect,
    layout_of,
    map_size,
)

from .nodeprobe import DESIGNER, requires_node, run

pytestmark = requires_node

# Spread across the corners that matter: a default three-line block, one line,
# a font so large it has to shrink to fit, a font so small it hits the floor,
# and a band far from square in both directions.
LAYOUT_CASES = [
    ({}, 512, 384, 3),
    ({}, 512, 384, 1),
    ({}, 512, 384, 0),
    ({"font_size": 0.40}, 512, 384, 3),
    ({"font_size": 0.60}, 512, 256, 3),
    ({"font_size": 0.01}, 512, 384, 2),
    ({"font_size": 0.13}, 256, 128, 3),
    ({"font_size": 0.22}, 1024, 768, 4),
]

# Aspect ratios: a 12-gauge band, a square one, and both extremes of a hull
# that is far taller than it is round or the other way about.
SIZE_CASES = [
    (63.5, 50.0),
    (40.0, 40.0),
    (63.5, 12.0),
    (20.0, 90.0),
    (100.0, 33.0),
]


def _js(script, payload):
    return run(script, payload)


def test_layouts_agree_across_languages():
    script = """
import { layoutOf } from './markings.js';
const cases = JSON.parse(process.argv[2]);
const out = cases.map(([spec, width, height, lines]) => {
  const full = { fontSize: 0.13, ...spec };
  return layoutOf(full, width, height, lines);
});
console.log(JSON.stringify(out));
"""
    payload = [
        [{"fontSize": v for k, v in overrides.items()}, width, height, lines]
        for overrides, width, height, lines in LAYOUT_CASES
    ]
    theirs = _js(script, payload)

    for (overrides, width, height, lines), other in zip(LAYOUT_CASES, theirs):
        mine = layout_of(MarkingSpec(**overrides), width, height, lines)
        label = f"{overrides} {width}x{height} x{lines}"
        # Integers, compared exactly: these are pixel positions, and "nearly
        # the same baseline" is a visibly different layout.
        assert other["fontPx"] == mine.font_px, label
        assert other["lineHeight"] == mine.line_height, label
        assert other["firstBaseline"] == mine.first_baseline, label
        assert other["width"] == mine.width, label
        assert other["height"] == mine.height, label


def test_texture_sizes_agree_across_languages():
    script = """
import { bandAspect, mapSize } from './markings.js';
const cases = JSON.parse(process.argv[2]);
console.log(JSON.stringify(cases.map(([c, h]) => mapSize(bandAspect(c, h)))));
"""
    theirs = _js(script, [list(pair) for pair in SIZE_CASES])
    for (circumference, height), other in zip(SIZE_CASES, theirs):
        mine = map_size(band_aspect(circumference, height))
        assert tuple(other) == mine, f"{circumference}x{height}"


def test_designer_defaults_match_the_python_dataclass():
    # A source grep rather than a run: the defaults are what a visitor who
    # changes nothing gets, so they have to agree even though nothing calls
    # them with an explicit value.
    source = open(
        f"{DESIGNER}/markings.js", encoding="utf-8"
    ).read()
    spec = MarkingSpec()
    assert f"fontSize: {spec.font_size}" in source
    assert f"DEFAULT_WIDTH = {DEFAULT_WIDTH}" in source
    ink = "#" + "".join(f"{c:02x}" for c in spec.ink)
    assert f"ink: '{ink}'" in source
