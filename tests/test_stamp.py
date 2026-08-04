"""Headstamp rendering.

Deliberately structural rather than a golden-image comparison: the output
depends on whichever font the host has, so pinning exact pixels would fail on
someone else's machine for no useful reason. What is pinned is everything that
would make a stamp wrong rather than merely different -- depth, clearance from
the primer, orientation, and determinism.
"""

import math

import numpy as np
import pytest
from PIL import Image

from bulletgen.stamp import (
    SURFACE,
    StampSpec,
    height_to_normal,
    render,
    render_height,
)

FEDERAL = StampSpec(manufacturer="FEDERAL", calibre="9MM LUGER")
MILITARY = StampSpec(
    manufacturer="LC", calibre="5.56MM", year="12", nato_cross=True
)


def _array(image):
    return np.asarray(image.convert("L"), dtype=np.int16)


def test_impressions_go_down_from_the_surface():
    # Letters are stamped into the head, not raised off it, so the surface is
    # the brightest value in the map.
    data = _array(render_height(FEDERAL, 256))
    assert data.max() == SURFACE
    assert data.min() < SURFACE


def test_depth_is_honoured():
    shallow = _array(render_height(StampSpec(manufacturer="AB", depth=0.25), 256))
    deep = _array(render_height(StampSpec(manufacturer="AB", depth=0.9), 256))
    assert shallow.min() == pytest.approx(SURFACE * 0.75, abs=2)
    assert deep.min() == pytest.approx(SURFACE * 0.1, abs=2)
    assert deep.min() < shallow.min()


def test_an_empty_stamp_is_a_flat_surface():
    # Rimfire has no headstamp at all, and a blank variant should not produce
    # a subtly textured head.
    data = _array(render_height(StampSpec(), 128))
    assert data.min() == data.max() == SURFACE


@pytest.mark.parametrize("primer_fraction", [0.0, 0.35, 0.5, 0.6])
def test_text_clears_the_primer_pocket(primer_fraction):
    """Nothing may be drawn where the primer will cover it.

    The primer occupies the middle of the head, so a stamp rendered into that
    disc is invisible on a loaded round -- the failure looks like a texture
    that simply does not appear.
    """
    size = 256
    data = _array(render_height(MILITARY, size, primer_fraction=primer_fraction))

    centre = size / 2.0
    ys, xs = np.mgrid[0:size, 0:size]
    radius = np.hypot(xs - centre + 0.5, ys - centre + 0.5)
    inside_primer = radius < (centre * primer_fraction)

    if inside_primer.any():
        assert (data[inside_primer] == SURFACE).all(), (
            "stamp intrudes into the primer pocket, where it cannot be seen"
        )


def test_stamp_stays_inside_the_head_disc():
    # The head is inscribed in the square by the polar UV island, so anything
    # outside that circle falls off the model entirely.
    size = 256
    data = _array(render_height(MILITARY, size))
    centre = size / 2.0
    ys, xs = np.mgrid[0:size, 0:size]
    outside = np.hypot(xs - centre + 0.5, ys - centre + 0.5) > centre
    assert (data[outside] == SURFACE).all()


def test_manufacturer_sits_opposite_the_calibre():
    # Top and bottom, the conventional arrangement. Checked by where the
    # impressed mass falls rather than by reading the text back.
    size = 256
    data = _array(render_height(FEDERAL, size))
    impressed = data < SURFACE
    top = impressed[: size // 3].sum()
    middle = impressed[size // 3 : 2 * size // 3].sum()
    bottom = impressed[2 * size // 3 :].sum()

    assert top > 0 and bottom > 0
    assert middle < top and middle < bottom, "text should not cross the centre"


def test_nato_cross_appears_only_when_asked():
    plain = _array(render_height(StampSpec(manufacturer="LC"), 256))
    crossed = _array(render_height(StampSpec(manufacturer="LC", nato_cross=True), 256))
    assert (crossed < SURFACE).sum() > (plain < SURFACE).sum()


def test_rendering_is_deterministic():
    # The designer and the pipeline are compared by eye; a renderer that
    # wobbled between runs would make that impossible.
    first = _array(render_height(MILITARY, 256))
    second = _array(render_height(MILITARY, 256))
    assert np.array_equal(first, second)


def test_normal_map_is_flat_where_the_surface_is():
    height, normal = render(FEDERAL, 256, primer_fraction=0.4)
    rgb = np.asarray(normal, dtype=np.int16)

    assert normal.mode == "RGB"
    assert normal.size == height.size
    # Untouched surface encodes as straight up: (0, 0, 1) -> (128, 128, 255).
    corner = rgb[0, 0]
    assert corner[0] == pytest.approx(128, abs=1)
    assert corner[1] == pytest.approx(128, abs=1)
    assert corner[2] == pytest.approx(255, abs=1)


def test_normal_map_has_gradient_at_letter_edges():
    _, normal = render(FEDERAL, 256)
    rgb = np.asarray(normal, dtype=np.int16)
    # Some pixels must lean away from vertical, or the map carries no relief.
    leaning = (np.abs(rgb[:, :, 0] - 128) > 20) | (np.abs(rgb[:, :, 1] - 128) > 20)
    assert leaning.sum() > 100


def test_normal_strength_scales_the_relief():
    height = render_height(FEDERAL, 256)
    weak = np.asarray(height_to_normal(height, strength=0.5), dtype=np.int16)
    strong = np.asarray(height_to_normal(height, strength=5.0), dtype=np.int16)
    assert np.abs(strong[:, :, 0] - 128).max() > np.abs(weak[:, :, 0] - 128).max()


def test_primer_fraction_is_validated():
    with pytest.raises(ValueError, match="primer_fraction"):
        render_height(FEDERAL, 128, primer_fraction=1.5)
