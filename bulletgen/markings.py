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

    def is_empty(self) -> bool:
        return not (self.brand or self.calibre or self.detail)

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
    image = Image.new("RGB", (width, height), base)
    lines = spec.lines()
    if not lines:
        return image

    layout = layout_of(spec, width, height, len(lines))
    font = load_font(layout.font_px, font_path)
    pen = ImageDraw.Draw(image)

    for index, text in enumerate(lines):
        y = layout.first_baseline + index * layout.line_height
        # Centred on the seam's opposite side, so the text is not cut in half
        # by the wrap. `ms` anchors on the baseline, which is what the layout
        # arithmetic above computes.
        pen.text((width / 2.0, y), text, font=font, fill=spec.ink, anchor="ms")
    return image
