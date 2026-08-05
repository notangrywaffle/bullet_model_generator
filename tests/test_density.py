"""The mass check, which used to be done by hand.

Multiply a modelled projectile's volume by an assumed density and compare
against what the real bullet weighs. It is the check that caught the projectile
lengths being wrong in the first place, and it stays the most useful one because
`projectile_length` is the softest number in the spec table -- it is fitted, not
published, and a fitted number with nothing checking it drifts.

It also catches the subtler failure the file's comments keep running into: a
length that matches the mass but not the real bullet, which means the *density*
assumption is wrong rather than the length. .50 BMG is the clearest case -- at
the usual 10.75 the modelled M33 was a full calibre too short, because M33 has a
steel core and weighs what steel weighs.

Both figures now live in the spec table rather than in a comment, which is the
whole reason this can be a test at all.
"""

import pytest

from bulletgen import mesh as M
from bulletgen.assembly import build_projectile
from bulletgen.specs.loader import (
    load_cartridges,
    load_payloads,
    load_projectile_types,
)

from .loads import LOADS, METALLIC, SHELL_PAIRS, SHELL_PAIR_IDS, representative

CARTRIDGES = load_cartridges()
TYPES = load_projectile_types()
PAYLOADS = load_payloads()

#: Metallic only. A shell has no projectile to weigh -- its payload carries the
#: mass, and it is checked separately at the bottom of this module.
SLUGS = METALLIC

GRAIN_G = 0.06479891

#: How far the modelled mass may sit from the nominal weight. The lengths are
#: fitted to hit it, so anything beyond a couple of percent means either the
#: fit has gone stale or the geometry underneath it changed shape.
TOLERANCE = 0.03

#: Plausible range for a bullet's average density, in g/cm3. Solid lead is
#: 11.34 and steel is 7.87; a jacketed bullet sits between them, and a polymer
#: tip or an air pocket pulls it lower still. Outside this band the assumption
#: is not a bullet material, it is a typo.
DENSITY_RANGE = (7.0, 11.4)


def _nominal(slug):
    spec = CARTRIDGES[slug]
    grains = spec.get("projectile_nominal_grains")
    density = spec.get("projectile_density_g_cm3")
    return spec, grains, density


@pytest.mark.parametrize("slug", SLUGS)
def test_every_cartridge_records_what_its_length_was_fitted_to(slug):
    # Without these the length is an unexplained number, and nothing downstream
    # can tell a deliberate change from a mistake.
    _, grains, density = _nominal(slug)
    assert grains, f"{slug} gives no projectile_nominal_grains"
    assert density, f"{slug} gives no projectile_density_g_cm3"
    low, high = DENSITY_RANGE
    assert low <= density <= high, (
        f"{slug}: assumed density {density} g/cm3 is outside anything a bullet "
        f"is made of ({low}-{high})"
    )


@pytest.mark.parametrize("slug", SLUGS)
def test_modelled_projectile_weighs_what_the_real_one_does(slug):
    spec, grains, density = _nominal(slug)
    ptype = TYPES[representative(slug)]
    # The nominal weight belongs to the cartridge's own length, so a type that
    # scales it is measuring something else. Those are checked separately.
    assert ptype.length_fraction == 1.0, (
        f"{slug}'s first load {ptype.slug!r} scales the length, so it cannot be "
        f"what the nominal weight refers to"
    )

    mesh = build_projectile(spec, ptype, 0).meshes[0]
    modelled_g = M.signed_volume(mesh) / 1000.0 * density
    expected_g = grains * GRAIN_G

    assert modelled_g == pytest.approx(expected_g, rel=TOLERANCE), (
        f"{slug} {ptype.slug}: modelled {modelled_g / GRAIN_G:.1f}gr against a "
        f"nominal {grains}gr. Check projectile_length, and check the density "
        f"assumption before changing it -- see this module's docstring."
    )


SCALED = sorted(
    (slug, t)
    for slug in SLUGS
    for t in LOADS[slug]
    if TYPES[t].length_fraction != 1.0
)


@pytest.mark.parametrize("slug,type_slug", SCALED)
def test_a_scaled_type_stays_a_believable_weight(slug, type_slug):
    # `length_fraction` exists because a type can genuinely be a different
    # weight -- a .38 wadcutter is 148gr where the length is fitted to 158gr,
    # and a monolithic brass solid is longer because brass is lighter. The
    # scaling is deliberate, so this only checks it stayed in the same world.
    spec = CARTRIDGES[slug]
    ptype = TYPES[type_slug]
    _, grains, density = _nominal(slug)

    mesh = build_projectile(spec, ptype, 0).meshes[0]
    modelled_gr = M.signed_volume(mesh) / 1000.0 * density / GRAIN_G
    ratio = modelled_gr / grains
    assert 0.6 < ratio < 1.4, (
        f"{slug} {type_slug}: {modelled_gr:.0f}gr against the cartridge's "
        f"nominal {grains}gr, a factor of {ratio:.2f}. length_fraction "
        f"{ptype.length_fraction} is doing something unintended."
    )


# -- shotshell payloads ---------------------------------------------------


@pytest.mark.parametrize("slug,payload_slug", SHELL_PAIRS, ids=SHELL_PAIR_IDS)
def test_payload_weighs_what_the_real_load_does(slug, payload_slug):
    """The same check, for the thing a shell carries instead of a bullet.

    Worth having for its own reasons rather than symmetry. The pellet stack is
    generated -- layer count and nesting are computed, not declared -- so
    nothing else would notice if the packing changed and quietly dropped a
    pellet. And the column form derives its height from this figure, which
    means the check also confirms the derivation runs the right way round.
    """
    from bulletgen.assembly import build_payload

    payload = PAYLOADS[payload_slug]
    mesh = build_payload(CARTRIDGES[slug], payload, 0).meshes[0]
    modelled_gr = M.signed_volume(mesh) / 1000.0 * payload.density_g_cm3 / GRAIN_G

    assert modelled_gr == pytest.approx(payload.nominal_grains, rel=TOLERANCE), (
        f"{slug} {payload_slug}: modelled {modelled_gr:.1f}gr against a nominal "
        f"{payload.nominal_grains}gr"
    )


@pytest.mark.parametrize("slug,payload_slug", SHELL_PAIRS, ids=SHELL_PAIR_IDS)
def test_low_poly_pellets_hold_the_same_lead(slug, payload_slug):
    """Volume compensation, asserted rather than assumed.

    An inscribed polyhedron under-fills, and at lod1 segment counts a pellet
    would hold a fifth less lead than at lod0 -- enough to fail the LOD volume
    check on its own. The radius is scaled to make up the deficit, so the two
    detail levels should agree to far better than tessellation would allow.
    """
    from bulletgen.assembly import build_payload

    payload = PAYLOADS[payload_slug]
    spec = CARTRIDGES[slug]
    high = M.signed_volume(build_payload(spec, payload, 0).meshes[0])
    low = M.signed_volume(build_payload(spec, payload, 1).meshes[0])
    limit = 0.001 if payload.form == "pellets" else 0.05
    assert low == pytest.approx(high, rel=limit)
