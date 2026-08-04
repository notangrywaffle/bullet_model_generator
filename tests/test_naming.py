import pytest

from bulletgen.naming import (
    ModelName,
    NamingError,
    headstamp_filename,
    validate_slug,
)


def test_filenames_match_the_documented_scheme():
    assert (
        ModelName(part="case", cartridge="9x19", lod=0).filename() == "9x19_case_lod0.obj"
    )
    assert (
        ModelName(part="case", cartridge="9x19", lod=0, fired=True).filename()
        == "9x19_case_lod0_fired.obj"
    )
    assert (
        ModelName(
            part="projectile", cartridge="9x19", projectile_type="fmj", lod=0
        ).filename()
        == "9x19_projectile_fmj_lod0.obj"
    )
    assert (
        ModelName(part="round", cartridge="9x19", projectile_type="jhp", lod=1).filename()
        == "9x19_round_jhp_lod1.obj"
    )


def test_primers_are_keyed_by_size_not_cartridge():
    # Primers are standardised, so one model per size is shared by every
    # cartridge that takes it.
    assert (
        ModelName(part="primer", primer_size="small", lod=0).filename()
        == "primer_small_lod0.obj"
    )
    with pytest.raises(NamingError, match="must not carry a cartridge"):
        ModelName(part="primer", primer_size="small", cartridge="9x19", lod=0)
    with pytest.raises(NamingError, match="require a primer_size"):
        ModelName(part="primer", lod=0)


@pytest.mark.parametrize(
    "name",
    [
        "9x19_case_lod0.obj",
        "9x19_case_lod0_fired.obj",
        "9x19_case_lod1.obj",
        "9x19_projectile_fmj_lod0.obj",
        "9x19_round_fmj_lod0.obj",
        "30-06_case_lod0.obj",
        "primer_small_lod0.obj",
        "primer_large_lod1_fired.obj",
    ],
)
def test_parse_round_trips(name):
    assert ModelName.parse(name).filename("obj") == name


def test_parse_tolerates_paths_and_bare_stems():
    assert ModelName.parse("exported_models/9x19_case_lod0.obj").cartridge == "9x19"
    assert ModelName.parse("9x19_case_lod0").lod == 0


def test_field_presence_is_determined_by_part():
    # A case is identical whatever is loaded into it, so it never carries a
    # projectile type; a fired round does not exist as an object.
    with pytest.raises(NamingError, match="must not carry a projectile_type"):
        ModelName(part="case", cartridge="9x19", projectile_type="fmj", lod=0)
    with pytest.raises(NamingError, match="requires a projectile_type"):
        ModelName(part="round", cartridge="9x19", lod=0)
    with pytest.raises(NamingError, match="no fired state"):
        ModelName(
            part="round", cartridge="9x19", projectile_type="fmj", lod=0, fired=True
        )


@pytest.mark.parametrize(
    "bad",
    [
        ".45acp",  # leading dot hides the file on Unix
        "9x19_case",  # underscore is the field separator
        "5.56x45",  # dots break extension splitting
        "9X19",  # uppercase breaks on case-sensitive filesystems
        "9x19 luger",  # space
        "",
    ],
)
def test_unsafe_slugs_are_rejected_rather_than_sanitised(bad):
    # Sanitising would let Python and JavaScript diverge on the same input.
    with pytest.raises(NamingError):
        validate_slug(bad)


def test_valid_slugs_pass_through_unchanged():
    for slug in ("9x19", "30-06", "5-56x45", "38-special", "fmj", "lc-12"):
        assert validate_slug(slug) == slug


def test_headstamp_has_a_stamp_variant_but_no_lod():
    # One map serves both poly levels; per-LOD duplicates would be waste.
    assert headstamp_filename("9x19", "lc-12") == "9x19_headstamp_lc-12.png"
