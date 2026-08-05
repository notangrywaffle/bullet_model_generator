"""Spec table validation.

The point of these is that a bad number in the TOML should fail loudly at load
time rather than producing a plausible-looking but wrong model.
"""

import dataclasses

import pytest

from bulletgen.specs.loader import (
    FAMILIES,
    NO_PRIMER,
    CartridgeSpec,
    SpecError,
    load_cartridges,
    load_primers,
    load_projectile_types,
)

from .loads import METALLIC, SHELLS

CARTRIDGES = load_cartridges()
PRIMERS = load_primers()
TYPES = load_projectile_types()


def test_every_cartridge_cites_a_source():
    # A dimension with no provenance is the one thing that makes this project
    # worthless, so the source string is not optional.
    for spec in CARTRIDGES.values():
        raw = spec.published
        assert raw, f"{spec.slug} has no published block"
        assert spec.family in FAMILIES


#: The envelope dimensions a standard actually gives, per archetype. A shell
#: publishes a bore where a metallic case publishes a bullet and a neck, and it
#: has neither -- but the rule is the same in both cases: these come from the
#: standard and never from `modelled`.
PUBLISHED_ENVELOPE = (
    "base_diameter",
    "rim_diameter",
    "case_length",
    "overall_length",
)
PUBLISHED_METALLIC = ("bullet_diameter", "neck_diameter")
PUBLISHED_SHOTSHELL = ("bore_diameter",)


@pytest.mark.parametrize("slug", sorted(CARTRIDGES))
def test_published_and_modelled_stay_separate(slug):
    spec = CARTRIDGES[slug]
    # Envelope dimensions must come from the standard, never from the modelled
    # block, or the split stops meaning anything.
    extra = PUBLISHED_SHOTSHELL if spec.is_shotshell else PUBLISHED_METALLIC
    for key in PUBLISHED_ENVELOPE + extra:
        assert key in spec.published, f"{slug}: {key} must be a published value"
        assert key not in spec.modelled


@pytest.mark.parametrize("slug", METALLIC)
def test_mouth_wall_is_derived_not_guessed(slug):
    spec = CARTRIDGES[slug]
    # The mouth closes on the heel where there is one. On a rimfire the bullet
    # is as wide as the outside of the case, so taking the bullet diameter here
    # would say the case has no wall at all.
    expected = (spec.value("neck_diameter") - spec.gripped_diameter) / 2
    assert spec.mouth_wall_thickness == pytest.approx(expected)
    # Brass at the case mouth is thin but real.
    assert 0.1 < spec.mouth_wall_thickness < 1.0


@pytest.mark.parametrize("slug", sorted(CARTRIDGES))
def test_interior_fits_inside_the_case(slug):
    spec = CARTRIDGES[slug]
    primer = PRIMERS.get(spec.primer)
    if primer is None:
        # Rimfire: no pocket and no flash hole, so the web is the whole stack.
        assert spec.value("web_thickness") < spec.value("case_length")
        assert spec.get("flash_hole_diameter") is None
        return
    stack = primer.value("pocket_depth") + spec.value("web_thickness")
    assert stack < spec.value("case_length")
    assert spec.value("flash_hole_diameter") < primer.value("diameter")


@pytest.mark.parametrize("slug", METALLIC)
def test_projectile_leaves_room_for_a_bearing_surface(slug):
    spec = CARTRIDGES[slug]
    assert spec.nose_length < spec.value("projectile_length")
    assert spec.value("projectile_length") < spec.value("overall_length")


@pytest.mark.parametrize("slug", METALLIC)
def test_exposed_length_is_derived_from_published_values(slug):
    spec = CARTRIDGES[slug]
    assert spec.exposed_projectile_length == pytest.approx(
        spec.value("overall_length") - spec.value("case_length")
    )
    # However long the projectile is, this much of it shows.
    assert spec.value("projectile_length") > spec.exposed_projectile_length


@pytest.mark.parametrize("slug", METALLIC)
def test_ogive_covers_the_whole_exposed_projectile(slug):
    # Loaded rounds show essentially no bare cylinder above the case mouth --
    # the taper starts at the mouth. A nose shorter than the exposed length
    # leaves a straight section that reads as wrong against photographs.
    spec = CARTRIDGES[slug]
    assert spec.nose_length >= spec.exposed_projectile_length - 0.01


def test_primers_are_shared_and_seat_below_flush():
    for primer in PRIMERS.values():
        assert primer.value("cup_height") <= primer.value("pocket_depth")
        assert primer.value("face_dish") < primer.value("cup_wall"), (
            "a dish deeper than the wall would pierce the primer face"
        )
    # Every centrefire cartridge names a primer that actually exists, and every
    # primer that exists is named by a cartridge -- the large primer model was
    # shipped for a while before any cartridge called for one, which meant it
    # was never really exercised. Equality in both directions catches that and
    # also catches a primer size left behind when its cartridge is removed.
    sizes = {c.primer for c in CARTRIDGES.values() if c.primer != NO_PRIMER}
    assert sizes == set(PRIMERS), (
        f"unused primer sizes {set(PRIMERS) - sizes}, "
        f"unknown primer sizes {sizes - set(PRIMERS)}"
    )


def test_hollow_point_declares_a_cavity():
    jhp = TYPES["jhp"]
    assert jhp.nose == "hollow"
    assert jhp.cavity_depth_fraction > 0 and jhp.cavity_mouth_fraction > 0


def test_coloured_tips_declare_how_far_they_extend():
    for ptype in TYPES.values():
        if ptype.tip_material:
            assert ptype.tip_fraction > 0


def _mutate(spec: CartridgeSpec, **overrides) -> CartridgeSpec:
    published = dict(spec.published)
    modelled = dict(spec.modelled)
    for key, value in overrides.items():
        (published if key in published else modelled)[key] = value
    return dataclasses.replace(spec, published=published, modelled=modelled)


def test_inconsistent_dimensions_are_rejected():
    from bulletgen.specs.loader import _validate_cartridge

    spec = CARTRIDGES["9x19"]
    with pytest.raises(SpecError, match="overall length"):
        _validate_cartridge(_mutate(spec, overall_length=10.0))
    with pytest.raises(SpecError, match="no wall at the mouth"):
        _validate_cartridge(_mutate(spec, neck_diameter=1.0))
    with pytest.raises(SpecError, match="web thickness"):
        _validate_cartridge(_mutate(spec, web_thickness=99.0))


def test_rimmed_case_must_actually_have_a_rim():
    from bulletgen.specs.loader import _validate_cartridge

    spec = CARTRIDGES["38-special"]
    with pytest.raises(SpecError, match="not meaningfully wider"):
        _validate_cartridge(_mutate(spec, rim_diameter=spec.value("base_diameter")))


def test_the_family_label_must_match_where_the_rim_actually_sits():
    """Rimless, semi-rimmed and rebated share a head shape and differ by a
    number, so a mislabelled family would build a perfectly good model of the
    wrong cartridge. Only the label catches it."""
    from bulletgen.specs.loader import _validate_cartridge

    rimless = CARTRIDGES["9x19"]
    base = rimless.value("base_diameter")
    # A rim well proud of the body is not a rimless case.
    with pytest.raises(SpecError, match="not a rimless case"):
        _validate_cartridge(_mutate(rimless, rim_diameter=base * 1.2))
    # Nor is one narrower than it.
    with pytest.raises(SpecError, match="not a rimless case"):
        _validate_cartridge(_mutate(rimless, rim_diameter=base * 0.8))


def test_a_tip_sphere_must_be_one_the_ogive_can_meet():
    """Both bounds are singularities, not judgement calls.

    At a tip as wide as the bullet the expression for the ogive radius divides
    by zero; past a certain size the tangency point falls beyond the apex and
    the two curves stop meeting on the nose at all, which folds the profile back
    through itself. Neither is something the geometry should be left to discover.
    """
    from bulletgen.specs.loader import _validate_cartridge

    spec = CARTRIDGES["6-5x50"]
    bullet = spec.value("bullet_diameter")

    with pytest.raises(SpecError, match="narrower than"):
        _validate_cartridge(_mutate(spec, projectile_tip_diameter=bullet))
    with pytest.raises(SpecError, match="narrower than"):
        _validate_cartridge(_mutate(spec, projectile_tip_diameter=0.0))

    # The second bound needs a degenerate *nose*, not a degenerate tip. Since
    # rho - L = (L - R)^2 / 2(R - r), the tangency point only reaches the apex
    # when the nose is exactly as long as the bullet's radius -- which is the
    # one case that has to be refused rather than divided by.
    degenerate = _mutate(
        spec,
        projectile_nose_length=spec.value("bullet_diameter") / 2.0,
        projectile_tip_diameter=1.0,
    )
    with pytest.raises(SpecError, match="tangency point beyond the tip"):
        _validate_cartridge(degenerate)


def test_a_round_nose_is_declared_rather_than_inferred():
    """The presence of the field is what makes a nose round.

    Same argument as the family label: bluntness is a spectrum and a meplat
    alone cannot say whether a given cartridge ends in a disc or a dome, so the
    spec says which. Every cartridge that claims one has to be buildable.
    """
    blunt = [s for s, c in CARTRIDGES.items() if c.get("projectile_tip_diameter")]
    assert blunt, "no cartridge declares a tip radius, so the round nose is dead code"
    for slug in blunt:
        spec = CARTRIDGES[slug]
        tip = spec.value("projectile_tip_diameter")
        assert 0.0 < tip < spec.value("bullet_diameter")
        # A tip sphere narrower than the meplat it replaces would be a *sharper*
        # nose, which is the opposite of what this is for.
        meplat = spec.get("projectile_meplat_diameter") or 0.0
        assert tip >= meplat, (
            f"{slug}: a {tip}mm tip sphere is narrower than the {meplat}mm flat "
            f"it replaces, so the nose got pointier rather than rounder"
        )
