"""Headstamp rendering.

A headstamp is text impressed into the flat base of the case: manufacturer,
calibre, sometimes a year and a NATO cross. It is high-frequency detail, which
is why it is a texture rather than geometry -- resolving a 0.2mm letter stroke
with vertex colours would take thousands of vertices on the head alone.

Two maps come out of here:

* **Height**, single channel, and canonical. White is the case surface, darker
  is deeper, because the letters are impressed rather than raised. There is no
  albedo variation to store -- an impressed stamp is uniform brass, and the
  letters read dark only because they are recessed and shadowed.
* **Normal**, derived from the height by a Sobel gradient. Not independent
  data; it exists because plenty of targets cannot derive one in a shader, and
  because OBJ/MTL round-trips a normal map more reliably than a bare height.

The usable area is an **annulus**. The primer occupies the middle of the head,
so anything drawn there is invisible on a finished round. `primer_fraction`
records where that hole is and the layout keeps clear of it.

This module has a twin in JavaScript, `tools/designer/stamp.js`, so the designer
can render the same layout live. **This one is authoritative.** Keep the layout
maths here small and explicit so there is little room for the two to disagree,
and treat any visible difference as a bug in the designer.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

#: Texture size. 512 puts roughly ten pixels across a letter stroke on a 9mm
#: head, which is comfortable; 256 is the practical floor.
DEFAULT_SIZE = 512

#: The vendored face, shared with the designer. `tools/` sits outside the
#: package, so this resolves from the repo root and is simply absent in a
#: non-editable install -- in which case the system fonts below take over.
VENDORED_FONT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "tools",
    "designer",
    "vendor",
    "fonts",
    "arimo-bold.ttf",
)

#: Fonts to try, in order. Headstamps are stamped with plain grotesque
#: capitals, so anything condensed and bold is closer than a serif.
#:
#: The vendored face comes first, and that ordering is load-bearing rather than
#: cosmetic. A zip downloaded from the static site carries headstamp maps
#: rasterised by the *browser*, so the two sides have to agree on the font or
#: the same design produces visibly different letterforms depending on which
#: one drew it. `tools/designer/designer.css` loads this same file and
#: `stamp.js` names it first. The system fonts remain as a fallback for a
#: checkout without `tools/`, where nothing is being compared anyway.
FONT_CANDIDATES = (
    VENDORED_FONT,
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:\\Windows\\Fonts\\arialbd.ttf",
)

SURFACE = 255  # undisturbed case head


@dataclass(frozen=True)
class StampSpec:
    """What a headstamp says and roughly where it sits.

    Real headstamps carry the manufacturer and the calibre designation, and
    often more: military brass typically uses a manufacturer code plus a
    two-digit year and a NATO cross, while commercial brass spells out a brand
    name. So the answer to "manufacturer or calibre?" is normally both.
    """

    manufacturer: str = ""
    calibre: str = ""
    year: str = ""
    nato_cross: bool = False
    #: Radius of the text baseline, as a fraction of the head radius.
    text_radius: float = 0.70
    #: Cap height, as a fraction of the texture size.
    font_size: float = 0.11
    #: How deep the impression goes, 0 to 1 of the full height range.
    depth: float = 0.75

    def is_empty(self) -> bool:
        return not (self.manufacturer or self.calibre or self.year or self.nato_cross)


def load_font(size_px: int, path: Optional[str] = None) -> ImageFont.FreeTypeFont:
    """Find a usable font, preferring bold grotesque capitals."""
    candidates: Sequence[str] = (path,) if path else FONT_CANDIDATES
    for candidate in candidates:
        if candidate and os.path.exists(candidate):
            try:
                return ImageFont.truetype(candidate, size_px)
            except OSError:
                continue
    if path:
        raise FileNotFoundError(f"font {path!r} could not be loaded")
    # Pillow's bundled default is a real vector face on modern versions, so
    # this degrades legibly rather than failing the whole render.
    return ImageFont.load_default(size=size_px)


def _glyph_width(draw: ImageDraw.ImageDraw, char: str, font) -> float:
    box = draw.textbbox((0, 0), char, font=font)
    advance = draw.textlength(char, font=font)
    return max(advance, box[2] - box[0])


def _draw_arc_text(
    image: Image.Image,
    text: str,
    font,
    radius: float,
    centre_deg: float,
    fill: int,
    inward: bool,
) -> None:
    """Draw `text` along a circular arc, centred on `centre_deg`.

    Angles run clockwise from twelve o'clock. `inward` flips each glyph so text
    along the bottom of the head reads the right way up when the case is turned
    round, which is how real headstamps are laid out.

    Each glyph is drawn upright onto its own layer and the layer is then rotated
    about the centre of the image, which keeps the glyph tangent to the arc
    without any per-glyph trigonometry.
    """
    if not text:
        return

    size = image.size[0]
    centre = size / 2.0
    scratch = Image.new("L", image.size, 0)
    measure = ImageDraw.Draw(scratch)

    widths = [_glyph_width(measure, char, font) for char in text]
    total = sum(widths)
    if radius <= 0:
        return
    # Arc length converts straight to angle, so letter spacing stays even.
    span_deg = math.degrees(total / radius)
    cursor = -span_deg / 2.0

    glyphs = list(zip(text, widths))
    if inward:
        # Flipping a glyph reverses which way "along the arc" runs, so the
        # string has to be walked backwards to come out reading forwards.
        glyphs.reverse()

    for char, width in glyphs:
        step = math.degrees(width / radius)
        angle = cursor + step / 2.0
        cursor += step

        layer = Image.new("L", image.size, 0)
        pen = ImageDraw.Draw(layer)
        if inward:
            # Glyph sits below the centre, upside down, so rotating it into
            # place leaves it readable from outside the case.
            pen.text((centre, centre + radius), char, font=font, fill=fill, anchor="ms")
            layer = layer.rotate(180, center=(centre, centre), resample=Image.BILINEAR)
        else:
            pen.text((centre, centre - radius), char, font=font, fill=fill, anchor="ms")
        # Bilinear, not bicubic: bicubic overshoots on rotation, and an
        # overshoot in a height map is a bright lip around every letter.
        layer = layer.rotate(
            -(centre_deg + angle), center=(centre, centre), resample=Image.BILINEAR
        )
        # `lighter` keeps the deepest impression where glyphs overlap. The
        # layer is bright-on-black and gets inverted at the end, so lighter
        # here means deeper in the finished height map.
        image.paste(ImageChops.lighter(image, layer), (0, 0))


def _draw_nato_cross(
    image: Image.Image, radius: float, size_px: float, fill: int
) -> None:
    """The cross marking NATO-specification ammunition, at three o'clock."""
    size = image.size[0]
    centre = size / 2.0
    cx = centre + radius
    cy = centre
    arm = size_px * 0.42
    bar = max(2.0, size_px * 0.16)
    pen = ImageDraw.Draw(image)
    pen.rectangle([cx - arm, cy - bar / 2, cx + arm, cy + bar / 2], fill=fill)
    pen.rectangle([cx - bar / 2, cy - arm, cx + bar / 2, cy + arm], fill=fill)


@dataclass(frozen=True)
class Layout:
    """Where the text actually ends up, after fitting it to the annulus."""

    head_radius: float
    primer_radius: float
    font_px: int
    text_radius: float


def layout_of(spec: StampSpec, size: int, primer_fraction: float) -> Layout:
    """Fit the stamp to the annulus between the primer and the rim.

    Kept separate from the drawing so the designer's copy of this arithmetic can
    be diffed against it directly -- see `tests/test_stamp_parity.py`. The two
    renderers drawing differently is survivable; the two disagreeing about
    *where* things go is not, because that is what the preview is for.

    Text is fitted rather than placed where asked: a stamp that strays inside
    the primer is invisible on a loaded round, and one past the rim falls off
    the model. Glyphs drawn inward extend toward the centre from their baseline
    by about a cap height, which is why the inner limit allows a whole font
    size.
    """
    head_radius = size / 2.0
    primer_radius = head_radius * primer_fraction
    annulus = head_radius - primer_radius

    font_px = max(6, int(min(size * spec.font_size, annulus * 0.45)))
    inner_limit = primer_radius + font_px
    outer_limit = head_radius - font_px * 0.75
    text_radius = min(max(head_radius * spec.text_radius, inner_limit), outer_limit)

    return Layout(head_radius, primer_radius, font_px, text_radius)


def render_height(
    spec: StampSpec,
    size: int = DEFAULT_SIZE,
    primer_fraction: float = 0.0,
    font_path: Optional[str] = None,
) -> Image.Image:
    """Render the headstamp as a single-channel height map.

    The head disc is inscribed in the square, matching the polar UV island the
    lathe generates, so the texture edge lines up with the case rim.
    """
    if not 0.0 <= primer_fraction < 1.0:
        raise ValueError(f"primer_fraction must be in [0, 1), got {primer_fraction}")

    # Impressions are accumulated bright on black, then inverted, so that
    # overlapping glyphs take the deeper value rather than adding up.
    marks = Image.new("L", (size, size), 0)
    if spec.is_empty():
        return Image.new("L", (size, size), SURFACE)

    layout = layout_of(spec, size, primer_fraction)
    font_px = layout.font_px
    text_radius = layout.text_radius
    font = load_font(font_px, font_path)

    depth = int(round(max(0.0, min(1.0, spec.depth)) * SURFACE))

    if spec.manufacturer:
        _draw_arc_text(marks, spec.manufacturer, font, text_radius, 0.0, depth, False)
    if spec.calibre:
        _draw_arc_text(marks, spec.calibre, font, text_radius, 180.0, depth, True)
    if spec.year:
        _draw_arc_text(marks, spec.year, font, text_radius, 270.0, depth, False)
    if spec.nato_cross:
        _draw_nato_cross(marks, text_radius, font_px, depth)

    # Invert: surface is white, impressions run darker.
    height = Image.new("L", (size, size), SURFACE)
    return ImageChops.subtract(height, marks)


def height_to_normal(height: Image.Image, strength: float = 2.5) -> Image.Image:
    """Derive a tangent-space normal map from a height map by Sobel gradient.

    `strength` scales the gradient. Headstamps are impressed on the order of a
    tenth of a millimetre across a head about ten across, so the slope at a
    letter edge is steep in texture space and a fairly high value reads right.
    """
    data = np.asarray(height.convert("L"), dtype=np.float32) / 255.0

    # Replicate edges so the border does not register as a cliff.
    padded = np.pad(data, 1, mode="edge")
    gx = (
        padded[:-2, 2:] + 2 * padded[1:-1, 2:] + padded[2:, 2:]
        - padded[:-2, :-2] - 2 * padded[1:-1, :-2] - padded[2:, :-2]
    )
    gy = (
        padded[2:, :-2] + 2 * padded[2:, 1:-1] + padded[2:, 2:]
        - padded[:-2, :-2] - 2 * padded[:-2, 1:-1] - padded[:-2, 2:]
    )

    nx = -gx * strength
    ny = -gy * strength
    nz = np.ones_like(nx)
    length = np.sqrt(nx * nx + ny * ny + nz * nz)
    nx, ny, nz = nx / length, ny / length, nz / length

    rgb = np.stack(
        [
            (nx * 0.5 + 0.5) * 255.0,
            (ny * 0.5 + 0.5) * 255.0,
            (nz * 0.5 + 0.5) * 255.0,
        ],
        axis=-1,
    )
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))


def render(
    spec: StampSpec,
    size: int = DEFAULT_SIZE,
    primer_fraction: float = 0.0,
    font_path: Optional[str] = None,
    strength: float = 2.5,
):
    """Both maps for one stamp. Height is canonical; the normal is derived."""
    height = render_height(spec, size, primer_fraction, font_path)
    return height, height_to_normal(height, strength)
