"""Belted magnums.

A belt is a raised band at rim diameter sitting just forward of the extractor
groove, and the case headspaces on the front of it. It is easy to get wrong in a
way nothing else here would notice: on every belted cartridge modelled so far
the belt and the rim are the same diameter, so a build that dropped the band
entirely would still produce a case of exactly the right width and pass the
dimensional test. These tests look for the band itself.
"""

import pytest

from bulletgen import mesh as M
from bulletgen.assembly import build_case
from bulletgen.cases import GROOVE_STYLES, build_case_profile
from bulletgen.profile import prepare
from bulletgen.specs.loader import (
    HEAD_GROOVED,
    RIM_BELTED,
    SpecError,
    _validate_cartridge,
    load_cartridges,
    load_primers,
)
from dataclasses import replace

CARTRIDGES = load_cartridges()
PRIMERS = load_primers()
STYLES = sorted(GROOVE_STYLES)
BELTED = sorted(slug for slug, spec in CARTRIDGES.items() if spec.is_belted)


def _primer_for(slug):
    return PRIMERS[CARTRIDGES[slug].primer]


def _outer_run(profile):
    """The exterior of the case, up to the mouth. See test_groove_styles."""
    top = max(p.z for p in profile.points)
    for i, point in enumerate(profile.points):
        if abs(point.z - top) < 1e-9:
            return profile.points[: i + 1]
    raise AssertionError("profile never reaches the case mouth")


def test_the_belted_families_are_actually_used():
    # A family nothing declares is a family nobody has checked.
    assert BELTED, "no cartridge declares a belted family"


def _band_segments(profile, belt_r):
    """Consecutive point pairs running at belt diameter, as (start_z, end_z).

    The band is a straight run, so it is two points and nothing in between --
    which is why this looks at segments rather than filtering points by height.
    """
    outer = _outer_run(profile)
    return [
        (a.z, b.z)
        for a, b in zip(outer, outer[1:])
        if abs(a.r - belt_r) < 1e-9 and abs(b.r - belt_r) < 1e-9 and b.z > a.z
    ]


@pytest.mark.parametrize("slug", BELTED)
@pytest.mark.parametrize("style", STYLES)
def test_the_band_is_present_at_full_diameter(slug, style):
    spec = CARTRIDGES[slug]
    profile = build_case_profile(spec, _primer_for(slug), style)
    belt_r = spec.value("belt_diameter") / 2.0
    groove_end = spec.value("groove_end")
    belt_end = spec.value("belt_end")

    # One of the runs at belt diameter must be the belt itself: it starts where
    # the groove's forward wall tops out and ends at the front of the band. The
    # other such run is the rim, below the groove, which is why this looks for
    # a match rather than asserting there is exactly one.
    bands = _band_segments(profile, belt_r)
    assert (groove_end, belt_end) in [
        (round(a, 6), round(b, 6)) for a, b in bands
    ], f"no run at belt diameter from {groove_end} to {belt_end}; found {bands}"


@pytest.mark.parametrize("slug", BELTED)
def test_the_band_survives_the_low_poly_filter(slug):
    # The belt is structural, not a fillet. Dropping it at lod1 would change the
    # case's shape rather than its smoothness, which is the one thing the detail
    # filter must never do.
    spec = CARTRIDGES[slug]
    profile = build_case_profile(spec, _primer_for(slug))
    low = prepare(profile, max_detail=0, fillet_segments=0)
    belt_r = spec.value("belt_diameter") / 2.0
    bands = [(round(a, 6), round(b, 6)) for a, b in _band_segments(low, belt_r)]
    assert (spec.value("groove_end"), spec.value("belt_end")) in bands, (
        f"the band is gone at lod1; runs at belt diameter were {bands}"
    )


@pytest.mark.parametrize("slug", BELTED)
def test_the_body_starts_exactly_where_the_belt_ends(slug):
    # The step down to body diameter belongs immediately after the band. Pinned
    # to the exact height rather than merely "somewhere after", because a belt
    # that was never raised would satisfy the looser version -- the case would
    # simply reach body diameter later, at the shoulder or the mouth.
    spec = CARTRIDGES[slug]
    profile = build_case_profile(spec, _primer_for(slug))
    base_r = spec.value("base_diameter") / 2.0
    expected = spec.value("belt_end") + spec.value("belt_step")
    narrowed = [
        p.z
        for p in _outer_run(profile)
        if p.z >= spec.value("groove_end") and p.r <= base_r + 1e-9
    ]
    assert narrowed, "the case never comes back down to body diameter"
    assert min(narrowed) == pytest.approx(expected, abs=1e-6), (
        f"case reaches body diameter at {min(narrowed)}mm, expected the belt's "
        f"step to put it there at {expected}mm"
    )


@pytest.mark.parametrize("slug", BELTED)
def test_a_belted_case_still_has_a_usable_extractor_groove(slug):
    # A belt does not replace the groove -- that is the whole reason belted is
    # a grooved head rather than a flanged one.
    spec = CARTRIDGES[slug]
    assert spec.head_shape == HEAD_GROOVED
    assert spec.rim_position == RIM_BELTED
    profile = build_case_profile(spec, _primer_for(slug))
    groove_r = spec.value("groove_diameter") / 2.0
    cut = [
        p
        for p in _outer_run(profile)
        if spec.value("groove_start") < p.z < spec.value("groove_end")
    ]
    assert min(p.r for p in cut) == pytest.approx(groove_r, abs=0.01)


@pytest.mark.parametrize("slug", BELTED)
@pytest.mark.parametrize("lod", (0, 1))
def test_a_belted_case_is_sound(slug, lod):
    m = build_case(CARTRIDGES[slug], _primer_for(slug), lod).meshes[0]
    assert not M.non_manifold_edges(m)
    assert M.signed_volume(m) > 0
    assert not M.degenerate_faces(m)


def test_claiming_a_belt_without_giving_one_is_refused():
    # The family label is a claim, and an unbacked claim would build a
    # perfectly good rimless case and silently be the wrong cartridge.
    spec = CARTRIDGES["300-wm"]
    stripped = {k: v for k, v in spec.modelled.items() if k != "belt_diameter"}
    with pytest.raises(SpecError, match="belt"):
        _validate_cartridge(replace(spec, modelled=stripped))


def test_a_belt_behind_the_extractor_groove_is_refused():
    # The band sits in front of the groove. Behind it there is nothing to grip.
    spec = CARTRIDGES["300-wm"]
    moved = dict(spec.modelled, belt_end=spec.value("groove_start"))
    with pytest.raises(SpecError, match="forward of the groove"):
        _validate_cartridge(replace(spec, modelled=moved))


def test_a_belt_no_wider_than_the_body_is_refused():
    spec = CARTRIDGES["300-wm"]
    flat = dict(spec.modelled, belt_diameter=spec.value("base_diameter"))
    with pytest.raises(SpecError, match="no band to raise|not meaningfully wider"):
        _validate_cartridge(replace(spec, modelled=flat))
