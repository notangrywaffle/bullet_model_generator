"""Extractor groove styles.

Standards fix the groove diameter and its bounds but not its shape, so the
corner treatment is essentially the profile of the form tool that cut it. These
tests pin the part that is *not* free: whatever the style, the groove must stay
within its published envelope and keep a usable ledge for the extractor claw.
"""

import math

import pytest

from bulletgen import mesh as M
from bulletgen.assembly import build_case
from bulletgen.cases import (
    DEFAULT_GROOVE_STYLE,
    GROOVE_STYLES,
    build_case_profile,
    get_groove_style,
)
from bulletgen.specs.loader import (
    HEAD_GROOVED,
    SpecError,
    load_cartridges,
    load_primers,
)

CARTRIDGES = load_cartridges()
PRIMERS = load_primers()
STYLES = sorted(GROOVE_STYLES)
# Cases with an extractor groove cut into the head. Selected on head shape
# rather than family: a rimmed-bottleneck case like 7.62x54R is not "rimless",
# but it is flanged and so has no groove for these tests to look at.
RIMLESS = sorted(
    slug for slug, spec in CARTRIDGES.items() if spec.head_shape == HEAD_GROOVED
)
ALL_SLUGS = sorted(CARTRIDGES)


def _primer_for(slug):
    return PRIMERS.get(CARTRIDGES[slug].primer)


def _outer_run(profile):
    """The exterior of the case: the profile up to the case mouth.

    A case profile is a closed loop that continues down the inside wall and
    through the primer pocket, so filtering by height alone would pick up
    interior geometry and report a far narrower radius than the groove.
    """
    top = max(p.z for p in profile.points)
    for i, point in enumerate(profile.points):
        if abs(point.z - top) < 1e-9:
            return profile.points[: i + 1]
    raise AssertionError("profile never reaches the case mouth")


@pytest.mark.parametrize("slug", ALL_SLUGS)
@pytest.mark.parametrize("style", STYLES)
def test_every_style_produces_a_sound_case(slug, style):
    mesh = build_case(CARTRIDGES[slug], _primer_for(slug), 0, style).meshes[0]
    assert not M.non_manifold_edges(mesh)
    assert M.signed_volume(mesh) > 0
    assert not M.degenerate_faces(mesh)


@pytest.mark.parametrize("slug", ALL_SLUGS)
@pytest.mark.parametrize("style", STYLES)
def test_style_never_changes_published_dimensions(slug, style):
    # Styling the groove must not move the case length or the rim diameter --
    # those come from the standard, the corner treatment does not.
    spec = CARTRIDGES[slug]
    # Merged: a star-crimped shell finishes with a separate cap, so its first
    # group stops where the fold begins.
    mesh = M.merge(build_case(spec, _primer_for(slug), 0, style).meshes)
    lo, hi = mesh.bounds()
    assert hi[2] - lo[2] == pytest.approx(spec.value("case_length"), abs=0.01)
    # The widest point is the rim on most cases, the body on a rebated one and
    # the belt on a magnum. `widest_diameter` is where that rule lives.
    assert hi[0] - lo[0] == pytest.approx(spec.widest_diameter, abs=0.01)


@pytest.mark.parametrize("slug", RIMLESS)
@pytest.mark.parametrize("style", STYLES)
def test_groove_stays_within_its_published_envelope(slug, style):
    spec = CARTRIDGES[slug]
    profile = build_case_profile(spec, _primer_for(slug), style)
    groove_r = spec.value("groove_diameter") / 2.0

    # Nothing on the outside of the head may be cut narrower than the
    # published groove diameter, whatever the corner treatment.
    head = [
        p for p in _outer_run(profile) if p.z <= spec.value("groove_end") + 0.01
    ]
    narrowest = min(p.r for p in head)
    assert narrowest >= groove_r - 0.01, "style cut deeper than the published groove"


@pytest.mark.parametrize("slug", RIMLESS)
@pytest.mark.parametrize("style", STYLES)
def test_extractor_face_stays_near_perpendicular(slug, style):
    """The functional constraint the styles must all respect.

    The rear wall of the groove is what the extractor claw grips. However the
    rest of the groove is shaped, that face has to stay close to perpendicular
    to the axis or there is no reliable ledge to pull on.
    """
    spec = CARTRIDGES[slug]
    definition = get_groove_style(style)
    rim_r = spec.value("rim_diameter") / 2.0
    groove_r = spec.value("groove_diameter") / 2.0

    rear_axial = (rim_r - groove_r) * math.tan(
        math.radians(definition.rear_angle_deg)
    )
    lean = math.degrees(math.atan2(rear_axial, rim_r - groove_r))
    assert lean <= 10.0, f"{style} leans the extractor face {lean:.1f} degrees"


def test_styles_are_actually_distinguishable():
    # If two styles produced identical geometry there would be no point offering
    # both, and a typo in the table would go unnoticed.
    spec = CARTRIDGES["9x19"]
    primer = _primer_for("9x19")
    shapes = {}
    for style in STYLES:
        profile = build_case_profile(spec, primer, style)
        shapes[style] = tuple(
            (round(p.z, 4), round(p.r, 4)) for p in profile.points
        )
    assert len(set(shapes.values())) == len(STYLES)


def test_chamfered_style_cuts_straight_corners():
    # A chamfer is a one-segment arc, so it costs fewer points than a radius.
    spec = CARTRIDGES["9x19"]
    primer = _primer_for("9x19")
    chamfered = build_case(spec, primer, 0, "chamfered").meshes[0]
    radiused = build_case(spec, primer, 0, "radiused").meshes[0]
    assert chamfered.triangle_count < radiused.triangle_count


def test_rimmed_cases_accept_a_style_but_have_no_groove():
    # The rim is what gets gripped, so there is nothing to cut; only the edge
    # treatment applies.
    spec = CARTRIDGES["38-special"]
    primer = _primer_for("38-special")
    base_r = spec.value("base_diameter") / 2.0
    for style in STYLES:
        profile = build_case_profile(spec, primer, style)
        head = [
            p
            for p in _outer_run(profile)
            if p.z <= spec.value("rim_thickness") + 0.01
        ]
        assert min(p.r for p in head) >= base_r - 0.3


def test_low_poly_drops_the_style_difference():
    # At lod1 corners snap back sharp, so the styles converge. That is intended:
    # a 0.1mm chamfer is not worth a vertex on the low-poly variant.
    spec = CARTRIDGES["9x19"]
    primer = _primer_for("9x19")
    counts = {
        style: build_case(spec, primer, 1, style).meshes[0].triangle_count
        for style in STYLES
    }
    assert len(set(counts.values())) == 1


def test_unknown_style_is_rejected_with_the_known_ones():
    with pytest.raises(SpecError, match="known styles are"):
        get_groove_style("bevelled")


def test_default_style_exists():
    assert DEFAULT_GROOVE_STYLE in GROOVE_STYLES
    assert get_groove_style(None).name == DEFAULT_GROOVE_STYLE
