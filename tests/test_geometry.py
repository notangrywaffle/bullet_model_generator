"""Headless verification of the generated geometry.

Blender is not necessarily installed wherever this runs, so nothing here relies
on looking at a model. The dimensional tests are the highest-value ones: they
check a generated mesh against the published figure in the spec table, which
exercises spec -> profile -> lathe in a single assertion.
"""

import math

import pytest

from bulletgen import mesh as M
from bulletgen.assembly import build_case, build_primer, build_projectile, build_round
from bulletgen.lathe import LOD_SETTINGS
from bulletgen.projectiles import projectile_length
from bulletgen.specs.loader import (
    load_cartridges,
    load_primers,
    load_projectile_types,
)

CARTRIDGES = load_cartridges()
PRIMERS = load_primers()
TYPES = load_projectile_types()

TOLERANCE_MM = 0.01

CARTRIDGE_IDS = sorted(CARTRIDGES)
TYPE_IDS = sorted(TYPES)


def _primer_for(slug):
    """None for rimfire, where the priming compound is spun into the rim."""
    return PRIMERS.get(CARTRIDGES[slug].primer)


def all_models():
    """Every model the generator can produce, for the invariant sweeps."""
    for slug, spec in CARTRIDGES.items():
        primer = _primer_for(slug)
        for lod in LOD_SETTINGS:
            yield build_case(spec, primer, lod)
            for ptype in TYPES.values():
                yield build_projectile(spec, ptype, lod)
                yield build_round(spec, primer, ptype, lod)
    for primer in PRIMERS.values():
        for lod in LOD_SETTINGS:
            yield build_primer(primer, lod)


ALL = list(all_models())
ALL_IDS = [m.name.stem for m in ALL]


# -- dimensional ----------------------------------------------------------


@pytest.mark.parametrize("slug", CARTRIDGE_IDS)
@pytest.mark.parametrize("lod", sorted(LOD_SETTINGS))
def test_case_matches_published_dimensions(slug, lod):
    spec = CARTRIDGES[slug]
    mesh = build_case(spec, _primer_for(slug), lod).meshes[0]
    lo, hi = mesh.bounds()

    assert hi[2] - lo[2] == pytest.approx(spec.value("case_length"), abs=TOLERANCE_MM)
    assert lo[2] == pytest.approx(0.0, abs=TOLERANCE_MM), "case head sits at z = 0"
    # The widest point of a case is its rim -- unless the rim is rebated, in
    # which case it is deliberately the narrower of the two and the body wins.
    # 5.7x28 is the one that made this distinction necessary.
    widest = max(spec.value("rim_diameter"), spec.value("base_diameter"))
    assert hi[0] - lo[0] == pytest.approx(widest, abs=TOLERANCE_MM)


@pytest.mark.parametrize("slug", CARTRIDGE_IDS)
@pytest.mark.parametrize("ptype", TYPE_IDS)
def test_projectile_matches_published_diameter_and_length(slug, ptype):
    spec = CARTRIDGES[slug]
    mesh = build_projectile(spec, TYPES[ptype], 0).meshes[0]
    lo, hi = mesh.bounds()
    # Not the cartridge's nominal length: a type may scale it, because that
    # figure is fitted to the mass of one nominal bullet and a wadcutter is a
    # lighter one. Diameter is not negotiable -- it is the bore.
    assert hi[2] - lo[2] == pytest.approx(
        projectile_length(spec, TYPES[ptype]), abs=TOLERANCE_MM
    )
    assert hi[0] - lo[0] == pytest.approx(
        spec.value("bullet_diameter"), abs=TOLERANCE_MM
    )


@pytest.mark.parametrize("slug", CARTRIDGE_IDS)
@pytest.mark.parametrize("lod", sorted(LOD_SETTINGS))
def test_assembled_round_matches_published_overall_length(slug, lod):
    spec = CARTRIDGES[slug]
    model = build_round(spec, _primer_for(slug), TYPES["fmj"], lod)
    zs = [v[2] for mesh in model.meshes for v in mesh.vertices]
    assert max(zs) - min(zs) == pytest.approx(
        spec.value("overall_length"), abs=TOLERANCE_MM
    )


@pytest.mark.parametrize("slug", CARTRIDGE_IDS)
def test_primer_seats_inside_its_pocket(slug):
    spec = CARTRIDGES[slug]
    primer = _primer_for(slug)
    model = build_round(spec, primer, TYPES["fmj"], 0)

    if primer is None:
        # Rimfire: the priming compound is spun into the rim, so there is no
        # primer group at all and the round is two objects rather than three.
        assert not any("primer" in m.name for m in model.meshes)
        assert len(model.meshes) == 2
        return

    primer_mesh = next(m for m in model.meshes if "primer" in m.name)
    lo, hi = primer_mesh.bounds()

    assert lo[2] >= 0.0, "primer must not stand proud of the case head"
    assert hi[2] <= primer.value("pocket_depth") + TOLERANCE_MM, (
        "primer bottoms out inside the pocket"
    )
    assert hi[0] - lo[0] == pytest.approx(primer.value("diameter"), abs=TOLERANCE_MM)


@pytest.mark.parametrize("slug", CARTRIDGE_IDS)
def test_projectile_tapers_from_the_case_mouth_upward(slug):
    """No bare cylinder should show above the mouth on a loaded round.

    Photographs show the ogive starting at the case mouth. Measured here on the
    assembled round: a millimetre above the mouth the projectile must already
    be narrower than full diameter, and it must keep narrowing.
    """
    spec = CARTRIDGES[slug]
    model = build_round(spec, _primer_for(slug), TYPES["fmj"], 0)
    projectile = next(m for m in model.meshes if "projectile" in m.name)
    mouth_z = spec.value("case_length")
    full_r = spec.value("bullet_diameter") / 2.0

    # Widest radius at each distinct height on the projectile.
    levels = {}
    for x, y, z in projectile.vertices:
        key = round(z, 4)
        levels[key] = max(levels.get(key, 0.0), math.hypot(x, y))
    heights = sorted(levels)

    widest_at = max(heights, key=lambda z: levels[z])
    assert widest_at <= mouth_z + 0.01, (
        f"projectile is still at full diameter {widest_at - mouth_z:.2f}mm above "
        f"the case mouth; the ogive should begin at the mouth"
    )

    above = [z for z in heights if z > mouth_z]
    radii = [levels[z] for z in above]
    assert all(b <= a + 1e-9 for a, b in zip(radii, radii[1:])), (
        "projectile widens again above the case mouth"
    )

    # And it must taper appreciably, not merely stop growing.
    def radius_at(target):
        below = max(z for z in heights if z <= target)
        above_z = min(z for z in heights if z >= target)
        if above_z == below:
            return levels[below]
        t = (target - below) / (above_z - below)
        return levels[below] + t * (levels[above_z] - levels[below])

    # Measured a quarter of the way up the ogive, as a fraction of the drop the
    # nose actually has to make. Two earlier versions of this were wrong in
    # different ways: a fixed 3mm probe fails a .308, whose 20mm spitzer ogive
    # is legitimately still 98% of calibre that far up, and a fixed percentage
    # of calibre fails a .22, whose round nose is so blunt it has only 1.3mm of
    # drop available in total. Scaled against the drop, every cartridge here
    # sits between 5.2% and 6.3% -- that consistency is a property of the
    # tangent ogive rather than a coincidence, which is what makes it worth
    # asserting.
    meplat_r = spec.get("projectile_meplat_diameter", 0.0) / 2.0
    quarter_up = mouth_z + spec.nose_length * 0.25
    taken = (full_r - radius_at(quarter_up)) / (full_r - meplat_r)
    assert taken > 0.04, (
        f"the ogive is barely curving ({taken:.1%} of its drop a quarter of the "
        f"way up): the nose reads as a cylinder"
    )


@pytest.mark.parametrize("slug", CARTRIDGE_IDS)
def test_projectile_seats_inside_the_case_mouth(slug):
    spec = CARTRIDGES[slug]
    model = build_round(spec, _primer_for(slug), TYPES["fmj"], 0)
    projectile = next(m for m in model.meshes if "projectile" in m.name)
    lo, _ = projectile.bounds()
    assert 0 < lo[2] < spec.value("case_length"), (
        "the projectile base must sit inside the case, not above the mouth"
    )


# -- topology and winding, across every model -----------------------------


@pytest.mark.parametrize("model", ALL, ids=ALL_IDS)
def test_every_mesh_is_watertight(model):
    # Checked on welded positions: the lathe legitimately duplicates vertices at
    # the UV seam and at hard edges, which is not a hole.
    for mesh in model.meshes:
        bad = M.non_manifold_edges(mesh)
        assert not bad, f"{mesh.name} has {len(bad)} non-manifold edges"


@pytest.mark.parametrize("model", ALL, ids=ALL_IDS)
def test_every_mesh_winds_outward(model):
    # Negative volume means the profile was authored in the wrong direction and
    # the model would import inside-out.
    for mesh in model.meshes:
        assert M.signed_volume(mesh) > 0, f"{mesh.name} is inside-out"


@pytest.mark.parametrize("model", ALL, ids=ALL_IDS)
def test_no_degenerate_faces(model):
    for mesh in model.meshes:
        bad = M.degenerate_faces(mesh)
        assert not bad, f"{mesh.name} has {len(bad)} zero-area triangles"


@pytest.mark.parametrize("model", ALL, ids=ALL_IDS)
def test_uvs_and_normals_are_present_and_parallel(model):
    for mesh in model.meshes:
        assert len(mesh.uvs) == len(mesh.vertices)
        assert len(mesh.normals) == len(mesh.vertices)
        for nx, ny, nz in mesh.normals:
            assert math.isclose(
                math.sqrt(nx * nx + ny * ny + nz * nz), 1.0, abs_tol=1e-6
            ), f"{mesh.name} has an unnormalised normal"


# -- level of detail ------------------------------------------------------


@pytest.mark.parametrize("slug", CARTRIDGE_IDS)
def test_low_poly_stays_within_budget_and_keeps_its_shape(slug):
    spec = CARTRIDGES[slug]
    primer = _primer_for(slug)
    high = build_round(spec, primer, TYPES["fmj"], 0)
    low = build_round(spec, primer, TYPES["fmj"], 1)

    assert low.triangle_count < high.triangle_count / 4
    assert low.triangle_count <= 1500, "lod1 should stay cheap"
    assert high.triangle_count <= 16000, "lod0 is a prop, not a hero asset"

    # LOD should change tessellation, not shape. A volume difference beyond what
    # an N-gon approximation explains means detail points were dropped that were
    # actually structural -- which is how the bottleneck interior was lost once.
    for mesh_hi, mesh_lo in zip(high.meshes, low.meshes):
        v_hi = M.signed_volume(mesh_hi)
        v_lo = M.signed_volume(mesh_lo)
        assert v_lo == pytest.approx(v_hi, rel=0.05), (
            f"{mesh_hi.name}: lod1 volume differs from lod0 by more than "
            f"tessellation explains"
        )


@pytest.mark.parametrize("slug", CARTRIDGE_IDS)
def test_case_interior_is_hollow(slug):
    # A solid case reads as a brass slug the moment anyone looks into the mouth.
    spec = CARTRIDGES[slug]
    mesh = build_case(spec, _primer_for(slug), 0).meshes[0]
    solid = (
        math.pi * (spec.value("base_diameter") / 2.0) ** 2 * spec.value("case_length")
    )
    assert M.signed_volume(mesh) < solid * 0.5, "case appears to be solid"


# -- materials ------------------------------------------------------------


@pytest.mark.parametrize("slug", CARTRIDGE_IDS)
def test_projectile_regions_are_tagged(slug):
    spec = CARTRIDGES[slug]
    fmj = build_projectile(spec, TYPES["fmj"], 0).meshes[0]
    # Standard FMJ shows lead at the base and jacket everywhere else.
    assert set(fmj.materials) == {"copper", "lead"}

    ap = build_projectile(spec, TYPES["ap"], 0).meshes[0]
    assert "tip-black" in ap.materials, "armour piercing carries a black tip"
    assert "steel" in ap.materials


# -- profile soundness ----------------------------------------------------


def _all_profiles():
    from bulletgen.cases import GROOVE_STYLES, build_case_profile
    from bulletgen.primers import build_primer_profile
    from bulletgen.projectiles import build_projectile_profile

    for slug, spec in CARTRIDGES.items():
        primer = _primer_for(slug)
        for style in sorted(GROOVE_STYLES):
            yield f"{slug}/case/{style}", build_case_profile(spec, primer, style)
        for ptype in TYPES.values():
            yield (
                f"{slug}/projectile/{ptype.slug}",
                build_projectile_profile(spec, ptype),
            )
    for primer in PRIMERS.values():
        yield f"primer/{primer.slug}", build_primer_profile(primer)


PROFILES = list(_all_profiles())


@pytest.mark.parametrize("label,profile", PROFILES, ids=[p[0] for p in PROFILES])
def test_profiles_do_not_fold_through_themselves(label, profile):
    """A folded profile still lathes and still comes out watertight.

    What it does not do is face the right way: the folded stretch generates
    faces pointing into the solid, which reads as inverted normals. A hollow
    point whose cavity was wider than the nose opening shipped exactly that,
    and nothing else in the suite noticed.
    """
    from bulletgen.profile import self_intersections

    crossings = self_intersections(profile)
    assert not crossings, (
        f"{label}: profile segments {crossings} cross, so some faces will point "
        f"into the solid"
    )
