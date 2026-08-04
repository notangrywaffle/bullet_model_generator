"""Spec table validation.

The point of these is that a bad number in the TOML should fail loudly at load
time rather than producing a plausible-looking but wrong model.
"""

import dataclasses

import pytest

from bulletgen.specs.loader import (
    FAMILIES,
    CartridgeSpec,
    SpecError,
    load_cartridges,
    load_primers,
    load_projectile_types,
)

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


@pytest.mark.parametrize("slug", sorted(CARTRIDGES))
def test_published_and_modelled_stay_separate(slug):
    spec = CARTRIDGES[slug]
    # Envelope dimensions must come from the standard, never from the modelled
    # block, or the split stops meaning anything.
    for key in (
        "bullet_diameter",
        "neck_diameter",
        "base_diameter",
        "rim_diameter",
        "case_length",
        "overall_length",
    ):
        assert key in spec.published, f"{slug}: {key} must be a published value"
        assert key not in spec.modelled


@pytest.mark.parametrize("slug", sorted(CARTRIDGES))
def test_mouth_wall_is_derived_not_guessed(slug):
    spec = CARTRIDGES[slug]
    expected = (spec.value("neck_diameter") - spec.value("bullet_diameter")) / 2
    assert spec.mouth_wall_thickness == pytest.approx(expected)
    # Brass at the case mouth is thin but real.
    assert 0.1 < spec.mouth_wall_thickness < 1.0


@pytest.mark.parametrize("slug", sorted(CARTRIDGES))
def test_interior_fits_inside_the_case(slug):
    spec = CARTRIDGES[slug]
    primer = PRIMERS[spec.primer]
    stack = primer.value("pocket_depth") + spec.value("web_thickness")
    assert stack < spec.value("case_length")
    assert spec.value("flash_hole_diameter") < primer.value("diameter")


@pytest.mark.parametrize("slug", sorted(CARTRIDGES))
def test_projectile_leaves_room_for_a_bearing_surface(slug):
    spec = CARTRIDGES[slug]
    assert spec.nose_length < spec.value("projectile_length")
    assert spec.value("projectile_length") < spec.value("overall_length")


@pytest.mark.parametrize("slug", sorted(CARTRIDGES))
def test_exposed_length_is_derived_from_published_values(slug):
    spec = CARTRIDGES[slug]
    assert spec.exposed_projectile_length == pytest.approx(
        spec.value("overall_length") - spec.value("case_length")
    )
    # However long the projectile is, this much of it shows.
    assert spec.value("projectile_length") > spec.exposed_projectile_length


@pytest.mark.parametrize("slug", sorted(CARTRIDGES))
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
    # All three seeded cartridges are centrefire and take small primers, so a
    # single shared model covers them.
    assert {c.primer for c in CARTRIDGES.values()} == {"small"}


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
    with pytest.raises(SpecError, match="rim > base"):
        _validate_cartridge(_mutate(spec, rim_diameter=spec.value("base_diameter")))
