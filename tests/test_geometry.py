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
from bulletgen.specs.loader import load_cartridges, load_loads, load_primers
from .loads import (
    ALL_PAIR_IDS,
    ALL_PAIRS,
    LOADS,
    METALLIC,
    PAIR_IDS,
    PAIRS,
    assemble,
    representative,
)

CARTRIDGES = load_cartridges()
PRIMERS = load_primers()
TYPES = load_loads()

TOLERANCE_MM = 0.01

CARTRIDGE_IDS = sorted(CARTRIDGES)


def _primer_for(slug):
    """None for rimfire, where the priming compound is spun into the rim."""
    return PRIMERS.get(CARTRIDGES[slug].primer)


def all_models():
    """Every model the generator is actually asked to produce.

    Driven by the manifest rather than by the cross product of cartridges and
    types: not every type exists for every cartridge, and building the ones
    that do not is at best wasted work and at worst a test failure for a model
    nobody wants. See `tests/loads.py`.
    """
    from bulletgen.assembly import build_payload, build_wad

    for slug, types in LOADS.items():
        spec = CARTRIDGES[slug]
        primer = _primer_for(slug)
        for lod in LOD_SETTINGS:
            yield build_case(spec, primer, lod)
            for load in types:
                if spec.is_shotshell:
                    yield build_payload(spec, TYPES[load], lod)
                    yield build_wad(spec, TYPES[load], lod)
                else:
                    yield build_projectile(spec, TYPES[load], lod)
                yield assemble(slug, lod, load)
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
    # Merged, not the first group: a star-crimped shell's hull stops where the
    # fold begins and a separate cap finishes it, so measuring one mesh would
    # report the case four millimetres short.
    mesh = M.merge(build_case(spec, _primer_for(slug), lod).meshes)
    lo, hi = mesh.bounds()

    assert hi[2] - lo[2] == pytest.approx(spec.value("case_length"), abs=TOLERANCE_MM)
    assert lo[2] == pytest.approx(0.0, abs=TOLERANCE_MM), "case head sits at z = 0"
    # The widest point of a case is its rim -- unless the rim is rebated, in
    # which case it is deliberately the narrower of the two and the body wins,
    # or the case is belted, where the band can stand proudest of all. 5.7x28
    # made the distinction necessary and the spec now owns the rule, so this
    # test and `cases._sanity_check` cannot drift apart.
    assert hi[0] - lo[0] == pytest.approx(spec.widest_diameter, abs=TOLERANCE_MM)


@pytest.mark.parametrize("slug,ptype", PAIRS, ids=PAIR_IDS)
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
    model = assemble(slug, lod)
    zs = [v[2] for mesh in model.meshes for v in mesh.vertices]
    assert max(zs) - min(zs) == pytest.approx(
        spec.value("overall_length"), abs=TOLERANCE_MM
    )


@pytest.mark.parametrize("slug", CARTRIDGE_IDS)
def test_primer_seats_inside_its_pocket(slug):
    spec = CARTRIDGES[slug]
    primer = _primer_for(slug)
    model = assemble(slug, 0)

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


@pytest.mark.parametrize("slug", METALLIC)
def test_projectile_tapers_from_the_case_mouth_upward(slug):
    """No bare cylinder should show above the mouth on a loaded round.

    Photographs show the ogive starting at the case mouth. Measured here on the
    assembled round: a millimetre above the mouth the projectile must already
    be narrower than full diameter, and it must keep narrowing.
    """
    spec = CARTRIDGES[slug]
    model = assemble(slug, 0)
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


@pytest.mark.parametrize("slug", METALLIC)
def test_projectile_seats_inside_the_case_mouth(slug):
    spec = CARTRIDGES[slug]
    model = assemble(slug, 0)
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
    high = assemble(slug, 0)
    low = assemble(slug, 1)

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


@pytest.mark.parametrize("slug,ptype", PAIRS, ids=PAIR_IDS)
def test_projectile_regions_are_tagged(slug, ptype):
    # Every region the type declares must appear on the mesh, and no others.
    # Regions come free from the profile -- a point tags every face generated
    # forward of it -- so a missing one means a point lost its material rather
    # than anything more interesting.
    declared = TYPES[ptype]
    mesh = build_projectile(CARTRIDGES[slug], declared, 0).meshes[0]
    expected = {declared.body_material, declared.base_material}
    if declared.tip_material:
        expected.add(declared.tip_material)
    assert set(mesh.materials) == expected


@pytest.mark.parametrize(
    "slug", sorted(s for s, types in LOADS.items() if "ap" in types)
)
def test_armour_piercing_carries_a_black_tip_and_a_steel_core(slug):
    # Tip colour coding is convention with meaning, not decoration: black is
    # armour piercing in US practice.
    ap = build_projectile(CARTRIDGES[slug], TYPES["ap"], 0).meshes[0]
    assert "tip-black" in ap.materials
    assert "steel" in ap.materials


# -- profile soundness ----------------------------------------------------


def _all_profiles():
    from bulletgen.cases import GROOVE_STYLES, build_case_profile
    from bulletgen.payloads import build_column_profile, build_lathe_profile
    from bulletgen.payloads import build_wad_profile
    from bulletgen.primers import build_primer_profile
    from bulletgen.projectiles import build_projectile_profile
    from bulletgen.shotshell import CRIMPS, build_hull_profile
    from bulletgen.specs.loader import FORM_COLUMN, FORM_LATHE

    for slug, spec in CARTRIDGES.items():
        primer = _primer_for(slug)
        for style in sorted(GROOVE_STYLES):
            if spec.is_shotshell:
                for fold in CRIMPS:
                    yield (
                        f"{slug}/hull/{style}/{fold}",
                        build_hull_profile(spec, primer, style, fold),
                    )
            else:
                yield f"{slug}/case/{style}", build_case_profile(spec, primer, style)
        for load in LOADS[slug]:
            chosen = TYPES[load]
            if not spec.is_shotshell:
                yield (
                    f"{slug}/projectile/{load}",
                    build_projectile_profile(spec, chosen),
                )
                continue
            # Pellets have no profile at all -- that is the whole reason they
            # need their own generator -- so only the other two forms appear.
            yield f"{slug}/wad/{load}", build_wad_profile(spec, chosen)
            if chosen.form == FORM_LATHE:
                yield f"{slug}/payload/{load}", build_lathe_profile(spec, chosen)
            elif chosen.form == FORM_COLUMN:
                yield f"{slug}/payload/{load}", build_column_profile(spec, chosen)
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


# -- round noses -----------------------------------------------------------
#
# A cartridge declaring `projectile_tip_diameter` ends its nose in a sphere
# tangent to the ogive rather than in a flat meplat. Both facts below are
# constraints the derivation in `projectiles._blunt_radius` exists to satisfy,
# and neither shows up anywhere else: a non-tangent join still lathes, still
# comes out watertight and still weighs the right amount.

BLUNT = sorted(
    slug for slug in CARTRIDGES if CARTRIDGES[slug].get("projectile_tip_diameter")
)


def _blunt_profile(slug):
    from bulletgen.projectiles import build_projectile_profile

    spec = CARTRIDGES[slug]
    return spec, build_projectile_profile(spec, TYPES[representative(slug)])


def _circle_through(a, b, c):
    """Centre of the circle through three (r, z) points.

    Used to recover the ogive from the profile it produced, so this test does
    not simply restate `_blunt_radius` back to itself: if the derivation there
    is wrong, the circle fitted here is the wrong circle and the tangency fails.
    """
    ax, ay, bx, by, cx, cy = a.r, a.z, b.r, b.z, c.r, c.z
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    assert abs(d) > 1e-12, "three collinear points do not define a circle"
    ua = ax * ax + ay * ay
    ub = bx * bx + by * by
    uc = cx * cx + cy * cy
    return (
        (ua * (by - cy) + ub * (cy - ay) + uc * (ay - by)) / d,
        (ua * (cx - bx) + ub * (ax - cx) + uc * (bx - ax)) / d,
    )


@pytest.mark.parametrize("slug", BLUNT)
def test_a_blunt_nose_meets_its_ogive_tangentially(slug):
    """No crease where the sphere takes over from the curve.

    This is the entire reason the ogive radius is *solved* for rather than
    picked: a sphere merely stuck on the end of an ordinary ogive meets it at an
    angle, and the only symptom is a visible ring around the nose -- the mesh is
    still watertight, still wound outward, and still weighs the right amount.

    Measured on the two curves rather than on the chords between their
    tessellation points. A chord tilts away from its tangent by half the step it
    spans, which on the cap is several degrees and swamps the thing being
    checked; the underlying tangency is exact and should test as exact.
    """
    spec, profile = _blunt_profile(slug)
    tip_r = spec.value("projectile_tip_diameter") / 2.0
    sphere_centre = (0.0, spec.value("projectile_length") - tip_r)

    points = [p for p in profile.points if p.r > 0]
    on_sphere = [
        i
        for i, p in enumerate(points)
        if math.hypot(p.r - sphere_centre[0], p.z - sphere_centre[1])
        == pytest.approx(tip_r, abs=1e-9)
    ]
    assert on_sphere, f"{slug}: no profile point lies on the tip sphere"
    join = points[on_sphere[0]]

    # Fit the ogive from three of its own points, counted back from the join
    # rather than forward from the base: a heeled bullet opens with a heel, a
    # step and a shoulder, and fitting a circle through those measures the
    # wrong curve entirely.
    j = on_sphere[0]
    ogive_centre = _circle_through(points[j - 10], points[j - 5], points[j - 1])

    def tangent(centre):
        # Perpendicular to the radius, which is what a tangent to a circle is.
        dr, dz = join.r - centre[0], join.z - centre[1]
        length = math.hypot(dr, dz)
        return -dz / length, dr / length

    a, b = tangent(ogive_centre), tangent(sphere_centre)
    cosine = abs(a[0] * b[0] + a[1] * b[1])
    angle = math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
    assert angle < 0.05, (
        f"{slug}: the ogive and the tip sphere meet at {angle:.3f} degrees "
        f"rather than tangentially, so there is a ring around the nose"
    )


@pytest.mark.parametrize("slug", BLUNT)
def test_a_blunt_nose_reaches_the_published_length(slug):
    """Rounded, not lengthened.

    The apex is pinned to `projectile_length` so the assembled round keeps its
    published overall length -- which is what makes this a change of shape
    rather than a change of dimension, and what lets the two of the seven that
    needed a mass refit be the only ones that moved.
    """
    spec, profile = _blunt_profile(slug)
    apex = max(p.z for p in profile.points)
    assert apex == pytest.approx(spec.value("projectile_length"), abs=1e-9)
    # And it really is a point, not a disc.
    tip = [p for p in profile.points if p.z == pytest.approx(apex, abs=1e-9)]
    assert all(p.r == pytest.approx(0.0, abs=1e-9) for p in tip), (
        f"{slug}: the nose still ends in a flat {2 * max(p.r for p in tip):.2f}mm across"
    )


# -- measuring -------------------------------------------------------------


@pytest.mark.parametrize("slug,ptype", ALL_PAIRS, ids=ALL_PAIR_IDS)
def test_material_volumes_sum_to_the_whole(slug, ptype):
    """`volume_by_material` partitions the mesh rather than approximating it.

    The per-region figures are what the mass overlay adds up, and the property
    that makes them meaningful -- that a flat annulus perpendicular to Z
    contributes nothing, so an open region needs no cap -- is exactly the
    property that makes them sum to the closed volume. If they stop summing,
    they have stopped meaning anything, and the masses go quietly wrong.
    """
    model = assemble(slug, 0, ptype)
    for part in model.meshes:
        by_material = M.volume_by_material(part)
        assert sum(by_material.values()) == pytest.approx(
            M.signed_volume(part), rel=1e-9
        ), f"{slug}/{ptype}: {part.name} does not partition"
        assert all(name for name in by_material), "a face with no material"


@pytest.mark.parametrize("slug,ptype", ALL_PAIRS, ids=ALL_PAIR_IDS)
def test_a_measured_round_matches_its_published_length(slug, ptype):
    """The overlay's headline figure, checked against the spec table.

    The same assertion the dimensional tests make, but through `metrics.measure`
    -- so the number the designer puts on screen is verified, not merely the
    geometry behind it.
    """
    from bulletgen.metrics import measure

    spec = CARTRIDGES[slug]
    model = assemble(slug, 0, ptype)
    metrics = measure(model, spec, TYPES[ptype])
    # A full wadcutter seats flush with the mouth, so its round is as long as
    # its case: the published overall length describes the standard load for the
    # calibre and does not apply. The overlay is right to show the shorter
    # figure, which is why it only offers the published one to compare against
    # on a round -- see `showMetrics` in the designer.
    # A payload has no such notion -- what closes a shotshell is its crimp, not
    # how deep something is seated -- so `getattr` rather than a branch on
    # construction, which would say the same thing at more length.
    published = (
        spec.value("case_length")
        if getattr(TYPES[ptype], "seated_flush", False)
        else spec.value("overall_length")
    )
    assert metrics.length_mm == pytest.approx(published, abs=TOLERANCE_MM)
    assert metrics.width_mm == pytest.approx(spec.widest_diameter, abs=TOLERANCE_MM)
    assert metrics.mass_g > 0
    assert metrics.triangles > 0


@pytest.mark.parametrize("slug", CARTRIDGE_IDS)
def test_a_measured_round_weighs_more_than_its_bullet(slug):
    """A sanity bound that needs no second source of truth.

    An assembled round is its case plus everything in it, so it cannot weigh
    less than the payload alone -- and on a shotshell, where the case is brass
    and plastic in one group, getting that split wrong is exactly the mistake
    that would trip this.
    """
    from bulletgen.metrics import measure

    spec = CARTRIDGES[slug]
    load = representative(slug)
    whole = measure(assemble(slug, 0, load), spec, TYPES[load])

    if spec.is_shotshell:
        from bulletgen.assembly import build_payload

        inner = build_payload(spec, TYPES[load], 0)
    else:
        inner = build_projectile(spec, TYPES[load], 0)
    part = measure(inner, spec, TYPES[load])

    assert whole.mass_g > part.mass_g, (
        f"{slug}: the loaded round weighs {whole.mass_g:.2f}g, no more than the "
        f"{part.mass_g:.2f}g it is loaded with"
    )
