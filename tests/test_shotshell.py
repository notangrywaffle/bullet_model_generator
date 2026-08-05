"""Shotshells: the second case archetype.

The generic sweeps in `test_geometry` already cover a shell as they cover
everything else -- watertight, wound outward, dimensionally right. What is here
is what those cannot see, because it is specific to a plastic tube on a brass
head with a folded crimp over a payload.

The star crimp gets most of the attention. It is the only part of this project
that is not a surface of revolution, so it is the only part where the shape
comes from a generator rather than from a profile, and a generator can be wrong
in ways a lathe cannot: fold lines falling between vertices, a cap that does not
reach the top of the shell, a six-fold pattern that is quietly five-fold.
"""

import math
from dataclasses import replace

import pytest

from bulletgen import mesh as M
from bulletgen.assembly import build_case, build_payload, build_shell, build_wad
from bulletgen.crimp import LOD_SEGMENTS, build_star_crimp
from bulletgen.materials import CASE_BODY, CASE_HEAD, HULL_BODY, HULL_PRINT
from bulletgen.payloads import hull_inner_radius, stack
from bulletgen.shotshell import CRIMP_ROLL, CRIMP_STAR, CRIMPS, build_hull_profile, hull_top
from bulletgen.specs.loader import (
    FORM_PELLETS,
    SpecError,
    _validate_cartridge,
    load_cartridges,
    load_payloads,
    load_primers,
)

from .loads import LOADS, SHELL_PAIR_IDS, SHELL_PAIRS, SHELLS

CARTRIDGES = load_cartridges()
PRIMERS = load_primers()
PAYLOADS = load_payloads()

TOLERANCE_MM = 0.01


def _primer(slug):
    return PRIMERS[CARTRIDGES[slug].primer]


def _mouth_index(profile):
    """Index of the last point on the outside of the hull.

    The profile is a closed loop: up the outside, across the mouth, then back
    down the inside. Anything measuring the exterior has to stop here or it
    picks up interior geometry at heights the outside never reaches.
    """
    top = max(p.z for p in profile.points)
    return next(i for i, p in enumerate(profile.points) if abs(p.z - top) < 1e-9)


def test_there_is_a_shotshell_to_test():
    assert SHELLS, "no cartridge declares shotshell construction"


# -- the hull -------------------------------------------------------------


@pytest.mark.parametrize("slug", SHELLS)
@pytest.mark.parametrize("fold", CRIMPS)
def test_the_hull_runs_the_full_height_of_the_shell(slug, fold):
    """Both crimps, and for a star that is the point.

    The tube used to stop at `crimp_start` and let the cap carry the top of the
    shell, which put the fold proud of the mouth like a hat. A real crimped
    shell is the other way round: the rim of the tube is the outermost thing on
    it and the star is folded down inside. Neither arrangement shows up as a
    manifold error, so it is asserted.
    """
    spec = CARTRIDGES[slug]
    profile = build_hull_profile(spec, _primer(slug), crimp=fold)
    top = max(p.z for p in profile.points)
    assert top == pytest.approx(hull_top(spec, fold), abs=1e-9)
    assert top == pytest.approx(spec.value("case_length"), abs=1e-9)


@pytest.mark.parametrize("slug", SHELLS)
def test_the_printed_band_still_stops_below_the_fold(slug):
    """Running the tube higher must not carry the print up with it.

    The band is whatever contiguous run shares `UV_BAND`, and `bundle.py` sizes
    the texture from `crimp_start - head_height`. Let the run continue to the
    mouth and the two disagree: every line lands correctly on a map of the wrong
    proportions. The crimped collar is distorted material and is not printed on
    anyway.
    """
    from bulletgen.profile import UV_BAND

    spec = CARTRIDGES[slug]
    profile = build_hull_profile(spec, _primer(slug), crimp=CRIMP_STAR)
    modes = profile.resolved_uv_modes()
    banded = [i for i, mode in enumerate(modes) if mode == UV_BAND]
    assert banded, "the hull has no printed band at all"

    # A material or UV tag applies to the faces generated *forward* of its
    # point, so the run reaches the point after the last tagged one -- which is
    # where the band actually ends and what has to line up with `crimp_start`.
    assert profile.points[banded[0]].z == pytest.approx(
        spec.value("head_height"), abs=1e-9
    )
    end = profile.points[banded[-1] + 1]
    assert end.z == pytest.approx(spec.value("crimp_start"), abs=1e-9)


@pytest.mark.parametrize("slug", SHELLS)
@pytest.mark.parametrize("fold", CRIMPS)
@pytest.mark.parametrize("lod", (0, 1))
def test_the_finished_case_is_as_tall_as_the_shell(slug, fold, lod):
    spec = CARTRIDGES[slug]
    merged = M.merge(build_case(spec, _primer(slug), lod, crimp=fold).meshes)
    lo, hi = merged.bounds()
    assert hi[2] - lo[2] == pytest.approx(spec.value("case_length"), abs=TOLERANCE_MM)
    assert lo[2] == pytest.approx(0.0, abs=TOLERANCE_MM)


@pytest.mark.parametrize("slug", SHELLS)
def test_the_hull_is_plastic_on_a_brass_head(slug):
    # Four regions where a metallic case has two. Two of them are the reason
    # `hull-body` exists at all -- a shell head is brass whatever colour the
    # tube is -- and the fourth is the printed band, split off for the same
    # reason `case-head` is split from `case-body`.
    spec = CARTRIDGES[slug]
    mesh = build_case(spec, _primer(slug), 0).meshes[0]
    assert set(mesh.materials) == {CASE_BODY, CASE_HEAD, HULL_BODY, HULL_PRINT}


@pytest.mark.parametrize("slug", SHELLS)
@pytest.mark.parametrize("fold", CRIMPS)
def test_only_the_outside_of_the_tube_is_printed(slug, fold):
    """The marking map must not reach the mouth, the bore or the crimp.

    `map_Kd` applies to a whole material, so the only thing keeping print off
    the inside of the hull is which faces carry `hull-print`. While the two
    plastics shared one name the brand smeared over the mouth rim and ran all
    the way down the inside wall, sampling the texture with UVs that were
    never meant for it.

    Checked on the profile rather than by eye, and on both crimps, because a
    material tag applies to every face *forward* of its point -- so this is
    really asserting that the run is closed again, not merely opened.
    """
    spec = CARTRIDGES[slug]
    profile = build_hull_profile(spec, _primer(slug), crimp=fold)
    materials = profile.resolved_materials(CASE_BODY)
    printed = [p for p, m in zip(profile.points, materials) if m == HULL_PRINT]
    assert printed, "nothing is printed at all"

    hull_r = spec.value("hull_outer_diameter") / 2.0
    for point in printed:
        assert point.r == pytest.approx(hull_r, abs=1e-9), (
            f"print at radius {point.r}mm is not on the outside of the tube"
        )

    # And the run is contiguous: print starts at the brass and stops at the
    # mouth, rather than resuming somewhere down the bore.
    indices = [i for i, m in enumerate(materials) if m == HULL_PRINT]
    assert indices == list(range(indices[0], indices[-1] + 1))

    # The crimp is plastic but unprinted -- nobody prints on a fold.
    for mesh in build_case(spec, _primer(slug), 0, crimp=fold).meshes[1:]:
        assert HULL_PRINT not in set(mesh.materials)


@pytest.mark.parametrize("slug", SHELLS)
def test_the_brass_reaches_exactly_as_far_up_as_the_head_is_tall(slug):
    # `head_height` is a manufacturer choice -- SAAMI does not specify it -- so
    # it is worth checking that the number in the spec is the number drawn.
    spec = CARTRIDGES[slug]
    profile = build_hull_profile(spec, _primer(slug))
    materials = profile.resolved_materials(CASE_BODY)
    # Only the exterior. The profile is a closed loop that carries on down the
    # inside of the tube, and that stretch is hull too -- at heights below the
    # brass, which would make a minimum over the whole loop meaningless.
    outer = list(zip(profile.points, materials))[: _mouth_index(profile) + 1]
    # Either plastic: the tube changes name at the mouth, where print stops,
    # and this is asking where brass ends rather than where ink begins.
    plastic = (HULL_BODY, HULL_PRINT)
    first_hull = min(point.z for point, material in outer if material in plastic)
    assert first_hull == pytest.approx(spec.value("head_height"), abs=1e-9)


# -- the star crimp -------------------------------------------------------


@pytest.mark.parametrize("slug", SHELLS)
@pytest.mark.parametrize("lod", (0, 1))
def test_the_crimp_is_folded_into_the_mouth_rather_than_sitting_on_it(slug, lod):
    """Recessed below the rim, and inside the bore. Both, or it is a hat.

    The fold is the tube wall turned inward, so it can reach the wall's inner
    face and no further, and it has to finish below the mouth -- run a
    fingernail across a real crimped shell and it catches on the rim, not on
    the star.
    """
    spec = CARTRIDGES[slug]
    wall = spec.value("hull_wall_thickness")
    bore_r = spec.value("hull_outer_diameter") / 2.0 - wall

    cap = build_star_crimp(spec, lod)
    lo, hi = cap.bounds()

    assert hi[2] < spec.value("case_length"), "the fold stands proud of the mouth"
    # Far enough below to read as recessed rather than as a rounding error, and
    # not so far that the shell looks unfinished.
    recess = spec.value("case_length") - hi[2]
    assert 0.3 * wall < recess < 4.0 * wall, (
        f"{slug}: the fold sits {recess:.2f}mm below a {wall:.2f}mm wall"
    )
    assert (hi[0] - lo[0]) / 2.0 <= bore_r + 1e-9, "the cap reaches into the wall"
    assert (hi[0] - lo[0]) / 2.0 > bore_r - 0.5, "the cap does not fill the bore"


@pytest.mark.parametrize("slug", SHELLS)
@pytest.mark.parametrize("lod", (0, 1))
def test_the_fold_pattern_has_the_petals_it_claims(slug, lod):
    """The defining feature, asserted rather than eyeballed.

    Sampled around one circle on the cap: the height profile must repeat
    exactly once per petal and must actually vary, because a crimp whose ridges
    had been flattened would still be a perfectly sound closed mesh.
    """
    spec = CARTRIDGES[slug]
    petals = int(spec.value("crimp_petals"))
    cap = build_star_crimp(spec, lod)
    base = spec.value("crimp_start")

    # One ring of the top surface, picked by exact radius -- the rings are
    # discrete, and a tolerance band wide enough to be robust would straddle
    # two of them and interleave their heights. Keyed by angle so the seam
    # column, which duplicates angle zero, collapses onto its twin.
    #
    # Measured against the BORE, which is where the cap now reaches: the fold
    # is the wall turned inward and stops at its inner face. Against the hull's
    # outer radius the band below picks rings far closer to the centre than it
    # means to, where the fold bead has legitimately faded out.
    outer_r = spec.value("hull_outer_diameter") / 2.0 - spec.value(
        "hull_wall_thickness"
    )
    rings = {}
    for x, y, z in cap.vertices:
        if z <= base + 0.5:
            continue  # the flat underside, and the rim band below the dome
        # The modulo runs again after rounding: the seam column is generated at
        # theta = 2*pi, whose sine is a whisker below zero, so it comes back as
        # 359.9999... and rounds to 360 rather than collapsing onto 0.
        angle = round(math.degrees(math.atan2(y, x)) % 360.0, 4) % 360.0
        rings.setdefault(round(math.hypot(x, y), 6), {})[angle] = z
    interior = {
        r: angles for r, angles in rings.items() if 0.15 * outer_r < r < 0.85 * outer_r
    }
    assert interior, "no ring of the dome between the rim and the centre"

    for radius, angles in interior.items():
        heights = [z for _, z in sorted(angles.items())]
        assert len(heights) % petals == 0, (
            f"ring at r={radius} has {len(heights)} samples, which {petals} "
            f"petals do not divide"
        )
        # Relative to the depth the fold has to work in, not an absolute
        # millimetre: the bead is a fraction of that depth, it is faded out
        # towards the rim, and a 26.5mm flare has a far shallower crimp than a
        # 12-gauge. An absolute threshold passes or fails on shell size rather
        # than on whether the folds are there.
        depth = spec.value("case_length") - base
        assert max(heights) - min(heights) > 0.01 * depth, (
            "the fold lines have been flattened"
        )
        # Rotating by one petal must land on exactly the same heights.
        step = len(heights) // petals
        rotated = heights[step:] + heights[:step]
        assert rotated == pytest.approx(heights, abs=1e-9)


@pytest.mark.parametrize("slug", SHELLS)
def test_a_segment_count_that_splits_the_petals_is_refused(slug):
    # Fold lines have to land on vertices. Sampled between them the ridges are
    # averaged away, and the crimp comes out as a plain dome -- which would
    # look merely a bit wrong rather than broken, so it is checked rather than
    # left to be noticed.
    spec = CARTRIDGES[slug]
    petals = int(spec.value("crimp_petals"))
    assert LOD_SEGMENTS[0] % petals == 0 and LOD_SEGMENTS[1] % petals == 0
    with pytest.raises(SpecError, match="do not divide"):
        build_star_crimp(spec, 0, segments=petals * 2 + 1)


@pytest.mark.parametrize("slug", SHELLS)
def test_the_cap_and_the_hull_do_not_share_a_surface(slug):
    # They are separate closed meshes merged into one model, and `weld_map`
    # treats coincident vertices as one -- so a cap sitting exactly on the
    # mouth turns their shared ring into an edge with four faces. The clearance
    # that prevents it is invisible, which is exactly why it needs a test.
    spec = CARTRIDGES[slug]
    for lod in (0, 1):
        merged = M.merge(build_case(spec, _primer(slug), lod, crimp=CRIMP_STAR).meshes)
        assert not M.non_manifold_edges(merged)


# -- the payload and its wad ----------------------------------------------


@pytest.mark.parametrize("slug,payload_slug", SHELL_PAIRS, ids=SHELL_PAIR_IDS)
def test_the_load_fits_inside_the_hull(slug, payload_slug):
    spec = CARTRIDGES[slug]
    payload = PAYLOADS[payload_slug]
    inner_r = hull_inner_radius(spec)
    place = stack(spec, payload)

    for model in (
        build_payload(spec, payload, 0),
        build_wad(spec, payload, 0),
    ):
        lo, hi = model.meshes[0].bounds()
        assert max(abs(lo[0]), abs(hi[0])) <= inner_r + 1e-6, (
            f"{model.name.stem} is wider than the hull bore"
        )
        assert lo[2] >= spec.value("base_wad_height") - 1e-6, (
            f"{model.name.stem} reaches down into the base wad"
        )
        assert hi[2] <= spec.value("crimp_start") + 1e-6, (
            f"{model.name.stem} reaches up into the crimp"
        )
    assert place.payload_top <= spec.value("crimp_start")


@pytest.mark.parametrize("slug,payload_slug", SHELL_PAIRS, ids=SHELL_PAIR_IDS)
def test_a_loaded_shell_keeps_its_parts_separable(slug, payload_slug):
    """Hull, crimp, primer, wad and payload stay their own objects.

    Same reason a metallic round stays three: nothing is welded, so the shell
    can be taken apart again in Blender. A roll-crimped shell is one group
    shorter because its crimp lives in the hull profile.
    """
    spec = CARTRIDGES[slug]
    payload = PAYLOADS[payload_slug]
    model = build_shell(spec, _primer(slug), payload, 0)
    names = [m.name for m in model.meshes]

    assert any("_case" in n for n in names)
    assert any("primer" in n for n in names)
    assert any("wad" in n for n in names)
    assert any("payload" in n for n in names)
    expected = 5 if payload.crimp == CRIMP_STAR else 4
    assert len(names) == expected
    assert any("crimp" in n for n in names) == (payload.crimp == CRIMP_STAR)


@pytest.mark.parametrize("slug,payload_slug", SHELL_PAIRS, ids=SHELL_PAIR_IDS)
def test_every_pellet_in_the_load_is_actually_there(slug, payload_slug):
    # The stack is generated -- layer count, ring size and nesting are all
    # computed -- so a packing change could quietly drop or double a pellet
    # while leaving a perfectly sound mesh behind.
    payload = PAYLOADS[payload_slug]
    if payload.form != FORM_PELLETS:
        pytest.skip("not a pellet load")

    mesh = build_payload(CARTRIDGES[slug], payload, 0).meshes[0]
    # Each pellet is its own closed shell, so counting connected components
    # counts pellets. Welded positions, as every topology check here is.
    weld = M.weld_map(mesh)
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for face in mesh.faces:
        welded = [weld[i] for i in face.indices]
        for other in welded[1:]:
            a, b = find(welded[0]), find(other)
            if a != b:
                parent[a] = b
    assert len({find(weld[i]) for i in range(len(mesh.vertices))}) == payload.pellet_count


# -- spec validation ------------------------------------------------------


def test_a_shell_whose_overall_length_exceeds_its_case_is_refused():
    # The inverse of the metallic rule, and it is a real distinction: a bullet
    # sticks out, a crimp folds in. A shell that claimed otherwise would be
    # describing an uncrimped tube with something loose on top of it.
    spec = CARTRIDGES[SHELLS[0]]
    published = dict(spec.published, overall_length=spec.value("case_length") + 5.0)
    with pytest.raises(SpecError, match="nothing protruding"):
        _validate_cartridge(replace(spec, published=published))


def test_a_hull_shorter_than_the_shell_it_crimps_into_is_refused():
    spec = CARTRIDGES[SHELLS[0]]
    published = dict(spec.published, hull_length=spec.value("case_length") - 1.0)
    with pytest.raises(SpecError, match="crimping shortens it"):
        _validate_cartridge(replace(spec, published=published))


def test_a_crimp_starting_below_the_base_wad_is_refused():
    spec = CARTRIDGES[SHELLS[0]]
    modelled = dict(spec.modelled, crimp_start=spec.value("base_wad_height") - 1.0)
    with pytest.raises(SpecError, match="above the base wad"):
        _validate_cartridge(replace(spec, modelled=modelled))


def test_brass_reaching_into_the_crimp_is_refused():
    spec = CARTRIDGES[SHELLS[0]]
    modelled = dict(spec.modelled, head_height=spec.value("crimp_start") + 1.0)
    with pytest.raises(SpecError, match="brass head reaches into the crimp"):
        _validate_cartridge(replace(spec, modelled=modelled))


def test_a_payload_with_no_room_for_powder_is_refused():
    # 00 buck magnum is a 3in load, and asking a 2 3/4in hull for it puts the
    # wad through the floor. Worth refusing rather than drawing, because the
    # manifest is where that pairing would be made by mistake.
    spec = CARTRIDGES["12ga"]
    with pytest.raises(SpecError, match="no room for powder"):
        build_shell(spec, _primer("12ga"), PAYLOADS["00buck-mag"], 0)


def test_the_manifest_does_not_ask_for_a_load_that_does_not_fit():
    # The check above is the guard; this is the assertion that it is not
    # currently firing on anything real.
    for slug in SHELLS:
        for payload_slug in LOADS[slug]:
            build_shell(CARTRIDGES[slug], _primer(slug), PAYLOADS[payload_slug], 1)
