"""What is printed down the side of a shotshell hull.

The sibling of `stamp.py`, and deliberately shaped like it -- a spec, a layout
function kept separate so the designer's copy can be diffed against it, and a
renderer. What it is not is the same kind of map, and that difference is the
whole reason this module exists rather than another argument to the stamp.

**A headstamp is height; a marking is albedo.** An impressed headstamp is
uniform brass. The letters read darker only because they are recessed and
shadowed, so there is no colour to store and a single-channel height map is the
honest representation -- CLAUDE.md argues that at length and it is right. Print
is not impressed. It is ink of a different colour sitting on the plastic, it
does not deform the surface, and a height map of it would be flat. So this
writes colour, through `map_Kd`, and it is the first thing in the project that
does.

Two consequences worth stating plainly:

* **The map has to carry the hull colour too**, because `map_Kd` replaces the
  diffuse value rather than modulating it. So a marking map belongs to a
  finish as well as to a variant -- which is fine, since a variant chooses a
  finish, but it does mean these cannot be shared the way geometry is.
* **The band's aspect ratio matters.** A tube 50mm tall and 63mm around is not
  square, and a square texture stretched onto it would set the text visibly
  taller than it is wide. The texture is sized from the band instead.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw

from .stamp import load_font

#: Texture width, which maps to the way round the hull. Height follows from the
#: band's proportions -- see `map_size`.
DEFAULT_WIDTH = 512

#: Heights are rounded to a multiple of this. Engines are happier with texture
#: dimensions that factor cleanly, and the few percent of distortion the
#: rounding introduces is far less than squaring the map off would cause.
HEIGHT_QUANTUM = 64
MIN_HEIGHT = 128


#: Fraction of a rib's pitch taken up by the flat crown, the rest being the
#: shoulders and the valley floor between them.
RIB_CROWN = 0.55

#: Slope scale when the rib height is encoded as a normal. Nothing physical --
#: the ribs are a tenth of a millimetre on a 20mm tube, so a literal slope would
#: be invisible. This is the number to turn if they read too soft or too harsh.
RIB_STRENGTH = 1.8

#: Height above which a column counts as crown, for `ink_covers`.
INK_THRESHOLD = 0.5

#: How far the plastic darkens at the bottom of a rib groove, as a fraction.
#:
#: Not decoration, and the reason ribbing needs it: a normal map alone cannot
#: say which of two flat surfaces is the higher one. The top of a crown and the
#: floor of a valley face the same way, so they shade identically, and all the
#: relief lives in the slopes between -- which reads as a bevelled zigzag rather
#: than as ribs, and leaves the print looking like it sits in the troughs.
#:
#: A groove is dark because it is shadowed, so the map says so. This is the same
#: argument CLAUDE.md already makes for the headstamp, where the height map
#: doubles as an ambient occlusion term; ribs get it baked into the albedo
#: instead, because that map is already being drawn per column.
RIB_OCCLUSION = 0.35

#: How the ink lands on a ribbed hull.
INK_SOLID = "solid"
INK_CROWNS = "crowns"
INK_MODES = (INK_SOLID, INK_CROWNS)


def _smoothstep(edge0: float, edge1: float, value: float) -> float:
    """Hermite interpolation, zero-derivative at both ends.

    Both ends matter here: that is what gives the rib a flat crown and a flat
    valley with an S-curve between, rather than the sine a cosine would give or
    the cliff a step would. A flat crown is also what makes the ink mask a clean
    stripe instead of a fade.
    """
    if edge1 == edge0:
        return 0.0
    t = (value - edge0) / (edge1 - edge0)
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def rib_height(x: float, width: int, ribs: int, crown: float = RIB_CROWN) -> float:
    """Relief at pixel column `x`, from 0 in the valley to 1 on the crown.

    Takes a pixel column rather than an angle so that both languages start from
    exactly the same integer and there is no chance of the two deriving `u`
    differently. It is the single source of the rib phase: the normal map and
    the ink mask are both functions of this, so they cannot fall out of step.

    `ribs <= 0` is a smooth hull and returns 1.0 everywhere -- which is what
    makes solid print and crowns-only print the same code path, since a hull
    with no ribs has crown everywhere.
    """
    if ribs <= 0:
        return 1.0
    t = (x + 0.5) / width * ribs
    # Explicit floor rather than `%`: Python's modulo and JavaScript's disagree
    # on negatives, and this has to agree with `markings.js` exactly.
    phase = t - math.floor(t)
    distance = abs(phase - 0.5) * 2.0
    return 1.0 - _smoothstep(crown, 1.0, distance)


def rib_normal_rgb(
    x: float,
    width: int,
    ribs: int,
    crown: float = RIB_CROWN,
    strength: float = RIB_STRENGTH,
) -> Tuple[int, int, int]:
    """One column of the rib normal map, as an encoded RGB triple.

    The slope is a central difference on `rib_height` rather than the derivative
    of the smoothstep, which is deliberate and buys two things. Both languages
    then run the identical sequence of float64 operations on identical inputs,
    so the encoded bytes come out bit-identical -- a stronger guarantee than the
    headstamp gets. And there is no derivative algebra to keep in sync, which is
    the part that would drift silently.

    The sign is `-dh/du`, the textbook tangent-space convention, and it is the
    same one `stamp.height_to_normal` uses -- whose headstamps demonstrably read
    as impressed rather than embossed, which is the only ground truth available
    here for which way round this frame runs.
    """
    if ribs <= 0:
        return (128, 128, 255)
    step = 1.0 / (4.0 * width)
    # Sampled in the same pixel units `rib_height` takes, so the difference is
    # taken on the very function being encoded.
    ahead = rib_height(x + step * width, width, ribs, crown)
    behind = rib_height(x - step * width, width, ribs, crown)
    nx = -(ahead - behind) / (2.0 * step) * strength
    length = math.sqrt(nx * nx + 1.0)
    return (
        _round_half_up((nx / length * 0.5 + 0.5) * 255),
        _round_half_up((0.0 * 0.5 + 0.5) * 255),
        _round_half_up((1.0 / length * 0.5 + 0.5) * 255),
    )


def rib_shade(
    x: float,
    width: int,
    ribs: int,
    crown: float = RIB_CROWN,
    occlusion: float = RIB_OCCLUSION,
) -> float:
    """How much light reaches this column, 1 on a crown down to `1 - occlusion`.

    The third thing `rib_height` feeds, alongside the relief and the ink mask,
    so all three share one phase by construction. See `RIB_OCCLUSION`.
    """
    if ribs <= 0:
        return 1.0
    return 1.0 - occlusion * (1.0 - rib_height(x, width, ribs, crown))


def ink_covers(x: float, width: int, ribs: int, crown: float = RIB_CROWN) -> bool:
    """Whether print reaches this column.

    On a ribbed hull the roller only touches the crowns, so the brand comes out
    striped -- which is what a real ribbed shell looks like and is why this
    shares `rib_height` with the relief rather than having a phase of its own.
    """
    return rib_height(x, width, ribs, crown) >= INK_THRESHOLD


@dataclass(frozen=True)
class MarkingSpec:
    """What the side of the hull says.

    Three lines because that is what a real hull carries: whose it is, what it
    fits, and what is in it. The third is the one that matters operationally --
    "00 BUCK" and "LESS LETHAL" are read off the side of a shell in a hurry.
    """

    brand: str = ""
    calibre: str = ""
    detail: str = ""
    #: Cap height as a fraction of the texture height.
    font_size: float = 0.13
    #: Ink colour. White reads on every hull colour that ships.
    ink: Tuple[int, int, int] = (245, 243, 236)
    #: Longitudinal ribs down the tube. 0 is a smooth hull.
    #:
    #: Relief rather than print, but it lives on the marking because the ribbed
    #: surface and the printed surface are the same surface -- the `UV_BAND` run
    #: `shotshell._outer_head` tags -- and because the ink has to know where the
    #: crowns are. Splitting them would mean keeping two rib phases in step.
    ribs: int = 0
    #: Whether the ink covers the tube or only the crowns of the ribs.
    ink_mode: str = INK_SOLID
    #: Print running along the tube rather than around it.
    #:
    #: Deliberately never reaches `layout_of`. Sideways text is the same layout
    #: on a band with its dimensions swapped, so the renderer swaps them and
    #: rotates the result -- which keeps one layout function with one parity
    #: test, instead of an orientation branch on each side of the language
    #: boundary that could disagree.
    sideways: bool = False

    def is_empty(self) -> bool:
        """Whether there is any *print*. Says nothing about ribs.

        Deliberately not "nothing to draw": the albedo map and the rib normal
        are needed independently. A ribbed hull with no text still needs its
        relief, and coupling the two would make the ribs vanish the moment
        somebody cleared the detail line.
        """
        return not (self.brand or self.calibre or self.detail)

    def is_smooth(self) -> bool:
        return self.ribs <= 0

    def lines(self) -> List[str]:
        return [line for line in (self.brand, self.calibre, self.detail) if line]


def _round_half_up(value: float) -> int:
    """Round halves away from zero, the way `Math.round` does.

    Python's built-in `round` rounds halves to even, so 134.5 becomes 134 while
    JavaScript makes it 135. A three-line block on a 384-pixel band lands on
    exactly that half, and the parity test caught it -- which is what the parity
    test is for. Matching JavaScript rather than the other way round, because
    rounding half up is what a reader expects of a pixel position.
    """
    return int(math.floor(value + 0.5))


def band_aspect(circumference: float, height: float) -> float:
    """How many times wider than tall the printed band is."""
    if height <= 0:
        raise ValueError("a printed band with no height cannot be unwrapped")
    return circumference / height


def map_size(aspect: float, width: int = DEFAULT_WIDTH) -> Tuple[int, int]:
    """Texture dimensions for a band of the given aspect ratio.

    Kept out of the renderer and free of Pillow so the designer can call the
    same arithmetic -- see `tests/test_marking_parity.py`.
    """
    raw = width / aspect if aspect > 0 else width
    height = _round_half_up(raw / HEIGHT_QUANTUM) * HEIGHT_QUANTUM
    return width, max(MIN_HEIGHT, height)


@dataclass(frozen=True)
class Layout:
    """Where the lines end up once fitted to the band."""

    width: int
    height: int
    font_px: int
    line_height: int
    first_baseline: int


def layout_of(spec: MarkingSpec, width: int, height: int, line_count: int) -> Layout:
    """Stack the lines centrally down the band.

    Separate from the drawing for the same reason `stamp.layout_of` is: the two
    renderers rasterising text slightly differently is survivable, and the two
    disagreeing about *where* it goes is not, because seeing it in the right
    place is what the designer is for.

    Lines are fitted rather than placed where asked. A block taller than the
    band would run off the top of the tube and onto the crimp, so the font
    shrinks until it fits -- which is what a printer would do too.
    """
    font_px = max(8, int(height * spec.font_size))
    line_height = _round_half_up(font_px * 1.45)
    if line_count:
        # Shrink to fit rather than overflow. 0.8 leaves a margin at each end
        # of the band, so nothing sits hard against the brass or the crimp.
        while line_count * line_height > height * 0.8 and font_px > 8:
            font_px -= 1
            line_height = _round_half_up(font_px * 1.45)
    block = line_height * line_count
    first_baseline = _round_half_up((height - block) / 2.0 + font_px)
    return Layout(width, height, font_px, line_height, first_baseline)


def render_albedo(
    spec: MarkingSpec,
    background: Sequence[float],
    size: Tuple[int, int],
    font_path: Optional[str] = None,
) -> Image.Image:
    """The printed band as a colour map.

    `background` is the hull's own diffuse colour, as 0..1 floats, and it fills
    the map: `map_Kd` replaces the material's diffuse value outright rather
    than tinting it, so anything the ink does not cover has to be the plastic.
    """
    width, height = size
    base = tuple(int(round(max(0.0, min(1.0, c)) * 255)) for c in background)
    # One column of plastic per pixel, already shaded for the rib grooves. Both
    # the initial fill and the crowns-only knock-back below paint from this, so
    # neither can disagree with the other about where a groove is.
    columns = [
        tuple(
            int(round(c * rib_shade(x, width, spec.ribs)))
            for c in base
        )
        for x in range(width)
    ]

    lines = spec.lines()
    if not lines:
        return _plastic(columns, width, height)

    # Sideways print is the same layout on a band turned on its side, so the
    # text is drawn into a buffer with the dimensions swapped and the whole
    # thing rotated afterwards. `layout_of` never learns which way up it is.
    draw_w, draw_h = (height, width) if spec.sideways else (width, height)
    # Flat while the text is drawn: the shading is a property of the finished
    # band, and rotating a shaded buffer would turn vertical grooves horizontal.
    image = Image.new("RGB", (draw_w, draw_h), base)

    layout = layout_of(spec, draw_w, draw_h, len(lines))
    font = load_font(layout.font_px, font_path)
    pen = ImageDraw.Draw(image)

    for index, text in enumerate(lines):
        y = layout.first_baseline + index * layout.line_height
        # Centred on the seam's opposite side, so the text is not cut in half
        # by the wrap. `ms` anchors on the baseline, which is what the layout
        # arithmetic above computes.
        pen.text((draw_w / 2.0, y), text, font=font, fill=spec.ink, anchor="ms")

    if spec.sideways:
        # Clockwise, so the text reads bottom-to-top on the standing shell --
        # which is the way round a shell is printed and the way a viewer tilts
        # their head. `test_png_parity.py` pins the direction against canvas,
        # because three sign conventions have to agree here and reasoning about
        # them is exactly how you get a mirrored map.
        image = image.rotate(-90, expand=True)

    if spec.ink_mode == INK_CROWNS and not spec.is_smooth():
        _knock_back_valleys(image, spec, columns)
    _shade_grooves(image, columns, base)
    return image


def _plastic(columns, width: int, height: int) -> Image.Image:
    """A band of bare shaded plastic, with nothing printed on it."""
    image = Image.new("RGB", (width, height))
    row = Image.new("RGB", (width, 1))
    row.putdata(columns)
    for y in range(height):
        image.paste(row, (0, y))
    return image


def _shade_grooves(image: Image.Image, columns, base) -> None:
    """Darken the whole band into the grooves, ink included.

    Applied last and to everything, because a groove shadows whatever is in it:
    where print does reach down a slope it has to darken with the plastic, or it
    would read as glowing out of the shadow.
    """
    width, height = image.size
    pixels = image.load()
    for x in range(width):
        if columns[x] == base:
            continue
        scale = [c / b if b else 1.0 for c, b in zip(columns[x], base)]
        for y in range(height):
            r, g, b = pixels[x, y]
            pixels[x, y] = (
                int(round(r * scale[0])),
                int(round(g * scale[1])),
                int(round(b * scale[2])),
            )


def _knock_back_valleys(image: Image.Image, spec: MarkingSpec, columns) -> None:
    """Repaint the columns between the rib crowns, striping the print.

    Done as a knock-back after the text rather than as a clip before it so the
    letters are laid out and rasterised exactly as they are on a smooth hull --
    the stripe is something that happens *to* the print, which is also what
    happens on the real thing: the roller lays down a whole word and only the
    raised parts of the tube take it.
    """
    width, height = image.size
    for x in range(width):
        if not ink_covers(x, width, spec.ribs):
            image.paste(Image.new("RGB", (1, height), columns[x]), (x, 0))


def render_rib_normal(
    size: Tuple[int, int],
    ribs: int,
    crown: float = RIB_CROWN,
    strength: float = RIB_STRENGTH,
) -> Image.Image:
    """The rib relief as a tangent-space normal map.

    Ribs run the length of the tube, so the map is constant down `v` and one
    row of columns is the whole of it -- built once and repeated, which is why
    this costs nothing next to the albedo pass.

    This is the second map on a hull, and it is not the pair a headstamp ships.
    A headstamp's normal is *derived* from a height map that is itself the
    source of truth; here there is no height map to ship, because the relief is
    a pure function of the rib count and the map size. The manifest field is the
    source of truth and this is a rendering of it.
    """
    width, height = size
    row = [rib_normal_rgb(x, width, ribs, crown, strength) for x in range(width)]
    image = Image.new("RGB", (width, height))
    strip = Image.new("RGB", (width, 1))
    strip.putdata(row)
    for y in range(height):
        image.paste(strip, (0, y))
    return image
