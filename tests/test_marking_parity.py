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


# -- ribs ------------------------------------------------------------------
#
# The rib phase is shared by the relief and the ink mask, and it is shared
# across two languages as well. Both of those are assertions rather than
# arguments, below.
#
# Columns at the ends, at the middle, and either side of a crown edge; rib
# counts that divide the width and counts that emphatically do not, since an
# awkward count is where a floor-versus-truncate disagreement would surface.
RIB_COLUMNS = [0, 1, 63, 127, 128, 255, 256, 383, 511]
RIB_COUNTS = [0, 1, 6, 12, 13, 37]
RIB_WIDTHS = [256, 512, 1024]

RIB_PROBE = """
import { ribHeight, ribNormalRgb, inkCovers, ribShade } from './markings.js';
const cases = JSON.parse(process.argv[2]);
console.log(JSON.stringify(cases.map(([x, width, ribs]) => ({
  height: ribHeight(x, width, ribs),
  normal: ribNormalRgb(x, width, ribs),
  ink: inkCovers(x, width, ribs),
  shade: ribShade(x, width, ribs),
}))));
"""


def _rib_cases():
    return [
        [x, width, ribs]
        for width in RIB_WIDTHS
        for ribs in RIB_COUNTS
        for x in RIB_COLUMNS
        if x < width
    ]


def test_rib_relief_agrees_across_languages():
    """Heights, then the encoded bytes, then the mask -- in one sweep.

    The bytes are compared *exactly*, not within a tolerance, and that is the
    point of computing the slope as a central difference on `rib_height` rather
    than as the derivative of the smoothstep: both languages then run the
    identical sequence of float64 operations on identical inputs. It is a
    stronger guarantee than the headstamp gets, where Pillow and canvas
    legitimately disagree about antialiasing.
    """
    from bulletgen.markings import (
        ink_covers,
        rib_height,
        rib_normal_rgb,
        rib_shade,
    )

    cases = _rib_cases()
    theirs = _js(RIB_PROBE, cases)
    assert len(theirs) == len(cases)

    for (x, width, ribs), other in zip(cases, theirs):
        label = f"x={x} width={width} ribs={ribs}"
        assert other["height"] == pytest.approx(
            rib_height(x, width, ribs), abs=1e-12
        ), label
        assert tuple(other["normal"]) == rib_normal_rgb(x, width, ribs), label
        assert other["ink"] is ink_covers(x, width, ribs), label
        assert other["shade"] == pytest.approx(
            rib_shade(x, width, ribs), abs=1e-12
        ), label


def test_the_ink_mask_and_the_rib_relief_cannot_drift_apart():
    """The invariant the striped print rests on.

    Both come from `rib_height`, so ink lands exactly where the relief is raised
    and nowhere else. Asserted rather than argued because the failure would be
    subtle -- stripes half a rib out of step read as a printing artefact rather
    than as a bug.
    """
    from bulletgen.markings import INK_THRESHOLD, ink_covers, rib_height

    width, ribs = 512, 12
    for x in range(width):
        assert ink_covers(x, width, ribs) == (
            rib_height(x, width, ribs) >= INK_THRESHOLD
        )

    # And the pattern tiles: the map wraps around the tube, so the column past
    # the last one has to be the first one again.
    assert rib_height(0, width, ribs) == pytest.approx(
        rib_height(width, width, ribs), abs=1e-12
    )

    # A smooth hull is crown everywhere, which is what makes solid print and
    # crowns-only print the same code path rather than two.
    assert all(ink_covers(x, width, 0) for x in range(0, width, 16))


def test_rib_defaults_match_the_python_constants():
    from bulletgen.markings import (
        INK_THRESHOLD,
        RIB_CROWN,
        RIB_OCCLUSION,
        RIB_STRENGTH,
    )

    source = open(f"{DESIGNER}/markings.js", encoding="utf-8").read()
    assert f"RIB_CROWN = {RIB_CROWN}" in source
    assert f"RIB_STRENGTH = {RIB_STRENGTH}" in source
    assert f"INK_THRESHOLD = {INK_THRESHOLD}" in source
    assert f"RIB_OCCLUSION = {RIB_OCCLUSION}" in source
    spec = MarkingSpec()
    assert f"ribs: {spec.ribs}" in source
    assert f"inkMode: '{spec.ink_mode}'" in source


# -- sideways print --------------------------------------------------------

SIDEWAYS_PROBE = """
import { renderMarking, DEFAULTS } from './markings.js';

// A recorder rather than a canvas. node has no 2D context, and what is being
// checked is not rasterisation anyway -- it is *where the text lands* once the
// rotation is applied, which is a transform, and a transform can be replayed.
function recorder(width, height) {
  let m = [1, 0, 0, 1, 0, 0]; // a, b, c, d, e, f
  const stack = [];
  const mul = (n) => {
    m = [
      m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1],
      m[0] * n[2] + m[2] * n[3], m[1] * n[2] + m[3] * n[3],
      m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5],
    ];
  };
  const hits = [];
  return {
    hits,
    ctx: {
      set fillStyle(v) {}, set font(v) {}, set textAlign(v) {},
      set textBaseline(v) {},
      fillRect() {},
      save() { stack.push(m.slice()); },
      restore() { m = stack.pop(); },
      translate(x, y) { mul([1, 0, 0, 1, x, y]); },
      rotate(a) { mul([Math.cos(a), Math.sin(a), -Math.sin(a), Math.cos(a), 0, 0]); },
      fillText(text, x, y) {
        hits.push([text, m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]]);
      },
    },
  };
}

const cases = JSON.parse(process.argv[2]);
console.log(JSON.stringify(cases.map(([spec, width, height]) => {
  const rec = recorder(width, height);
  const canvas = { width: 0, height: 0, getContext: () => rec.ctx };
  renderMarking(canvas, { ...DEFAULTS, ...spec }, '#000000', [width, height]);
  return rec.hits;
})));
"""


def test_sideways_text_lands_the_same_way_up():
    """The one place three sign conventions have to agree.

    Pillow rotates anticlockwise for a positive angle, canvas rotates clockwise
    in its y-down space, and the marking texture is then flipped in `flipY`. Get
    any one of them backwards and the print comes out mirrored or upside down --
    which looks like a design choice rather than a bug, so it is asserted here
    rather than reasoned about in a comment.

    Compared as positions, not pixels: Pillow and canvas will never rasterise
    the same glyphs, but they must put them in the same place.
    """
    from bulletgen.markings import layout_of

    cases = [
        ({"brand": "AB", "calibre": "CD", "detail": "EF", "sideways": True}, 512, 384),
        ({"brand": "AB", "sideways": True}, 256, 128),
        # Upright, as the control: the same arithmetic with no rotation at all.
        ({"brand": "AB", "calibre": "CD", "sideways": False}, 512, 384),
    ]
    theirs = _js(SIDEWAYS_PROBE, [[spec, w, h] for spec, w, h in cases])

    for (spec, width, height), hits in zip(cases, theirs):
        sideways = spec.get("sideways", False)
        draw_w, draw_h = (height, width) if sideways else (width, height)
        lines = [spec[k] for k in ("brand", "calibre", "detail") if spec.get(k)]
        layout = layout_of(MarkingSpec(sideways=sideways), draw_w, draw_h, len(lines))

        assert [h[0] for h in hits] == lines, spec

        for index, (_, x, y) in enumerate(hits):
            baseline = layout.first_baseline + index * layout.line_height
            if sideways:
                # 90 degrees clockwise: Pillow's `rotate(-90, expand=True)` sends
                # a source point (sx, sy) to (draw_h - sy, sx).
                want = (width - baseline, height / 2.0)
            else:
                want = (width / 2.0, float(baseline))
            assert x == pytest.approx(want[0], abs=1.0), f"{spec} line {index} x"
            assert y == pytest.approx(want[1], abs=1.0), f"{spec} line {index} y"
