"""Variants, the two asset sets, and the designer's write-back."""

import json
import os

import pytest

from bulletgen import build as builders
from bulletgen.cli import load_manifest, main
from bulletgen.naming import ModelName
from bulletgen.server import _catalogue, _save
from bulletgen.specs.loader import SpecError, load_cartridges, load_primers
from bulletgen.stamp import StampSpec
from bulletgen.variants import (
    Variant,
    from_payload,
    load_variants,
    primer_fraction,
    stamp_for,
    to_toml_block,
)

MANIFEST = "manifest.toml"
CARTRIDGES = load_cartridges()
PRIMERS = load_primers()
VARIANTS = load_variants(load_manifest(MANIFEST))


def test_manifest_variants_load():
    assert VARIANTS, "the manifest should ship some example variants"
    federal = VARIANTS["federal"]
    assert federal.groove_style == "radiused"
    assert federal.finish == "brass"
    assert federal.stamp.manufacturer == "FEDERAL"


def test_a_variant_can_be_scoped_to_certain_cartridges():
    # Lake City is a 5.56 producer; it has no business stamping .38 Special.
    lc = VARIANTS["lc"]
    assert lc.applies_to("5-56x45")
    assert not lc.applies_to("38-special")
    # An unscoped variant covers everything.
    assert VARIANTS["federal"].applies_to("38-special")


def test_calibre_falls_back_to_the_cartridge():
    # Saves repeating the designation for every calibre a manufacturer loads.
    spec = CARTRIDGES["9x19"]
    filled = stamp_for(VARIANTS["federal"], spec)
    assert filled.calibre == spec.name.upper()
    # An explicit calibre wins.
    assert stamp_for(VARIANTS["lc"], CARTRIDGES["5-56x45"]).calibre == "5.56MM"


def test_primer_fraction_comes_from_published_dimensions():
    spec = CARTRIDGES["9x19"]
    primer = PRIMERS[spec.primer]
    expected = primer.value("diameter") / spec.value("rim_diameter")
    assert primer_fraction(spec, primer) == pytest.approx(expected)
    # A small primer covers a good chunk of a 9mm head.
    assert 0.3 < primer_fraction(spec, primer) < 0.6


@pytest.mark.parametrize("bad", [{"groove_style": "bevelled"}, {"finish": "chrome"}])
def test_unknown_style_or_finish_is_rejected(bad):
    block = {"groove_style": "radiused", "finish": "brass", **bad}
    with pytest.raises(SpecError, match="known"):
        load_variants({"variants": {"x": block}})


def test_unknown_stamp_keys_are_rejected():
    # A typo in the manifest should say so rather than silently do nothing.
    with pytest.raises(SpecError, match="unknown keys"):
        load_variants(
            {
                "variants": {
                    "x": {
                        "groove_style": "radiused",
                        "stamp": {"manufacturor": "OOPS"},
                    }
                }
            }
        )


def test_toml_round_trips_through_the_manifest_loader():
    variant = Variant(
        slug="test-co",
        name="Test Co",
        groove_style="square",
        finish="nickel",
        stamp=StampSpec(manufacturer="TEST", year="99", nato_cross=True, depth=0.5),
        cartridges=["9x19"],
    )
    block = to_toml_block(variant)
    parsed = load_variants(_parse_toml(block))["test-co"]

    assert parsed.groove_style == "square"
    assert parsed.finish == "nickel"
    assert parsed.cartridges == ["9x19"]
    assert parsed.stamp.manufacturer == "TEST"
    assert parsed.stamp.nato_cross is True
    assert parsed.stamp.depth == pytest.approx(0.5)


def _parse_toml(text):
    try:
        import tomllib
    except ModuleNotFoundError:
        import tomli as tomllib
    return tomllib.loads(text)


# -- asset sets -----------------------------------------------------------


def test_delivery_set_is_keyed_by_variant_and_carries_textures(tmp_path):
    spec = CARTRIDGES["9x19"]
    report = builders.BuildReport()
    builders.build_delivery(
        spec,
        PRIMERS[spec.primer],
        {},
        [],
        [0],
        VARIANTS["federal"],
        str(tmp_path),
        report,
        stamp_size=128,
    )
    written = set(os.listdir(tmp_path))
    assert "9x19_case_federal_lod0.obj" in written
    assert "9x19_headstamp_federal.png" in written
    # Both maps wherever a stamp exists.
    assert "9x19_headstamp_federal_normal.png" in written

    mtl = open(tmp_path / "9x19_case_federal_lod0.mtl", encoding="utf-8").read()
    assert "9x19_headstamp_federal.png" in mtl


def test_preview_set_is_keyed_by_groove_style_and_untextured(tmp_path):
    spec = CARTRIDGES["9x19"]
    report = builders.BuildReport()
    builders.build_preview(
        spec, PRIMERS[spec.primer], {}, [], [1], str(tmp_path), report
    )
    written = sorted(os.listdir(tmp_path))
    assert "9x19_case_radiused_lod1.obj" in written
    assert "9x19_case_chamfered_lod1.obj" in written
    # Stamp and finish are applied in the browser, so nothing is baked here --
    # otherwise the preview set would multiply by every knob.
    assert not any(f.endswith(".png") for f in written)


def test_the_two_sets_use_the_same_filename_slot():
    # One field, two meanings, disambiguated by directory. Both must parse.
    preview = ModelName.parse("9x19_case_chamfered_lod0.obj")
    delivery = ModelName.parse("9x19_case_federal_lod0.obj")
    assert preview.variant == "chamfered"
    assert delivery.variant == "federal"


def test_generate_builds_every_applicable_variant(tmp_path):
    out = str(tmp_path / "models")
    assert main(["--output", out, "--quiet", "--cartridge", "9x19", "--lod", "1"]) == 0
    written = set(os.listdir(out))
    # 9x19 is covered by federal (all), wolf and speer -- but not lc.
    for slug in ("federal", "wolf", "speer"):
        assert f"9x19_case_{slug}_lod1.obj" in written
    assert not any("_lc_" in f for f in written)
    # Projectiles carry no case geometry, so they are shared across variants.
    assert "9x19_projectile_fmj_lod1.obj" in written


# -- write-back -----------------------------------------------------------


def _manifest_copy(tmp_path):
    target = tmp_path / "manifest.toml"
    target.write_text(open(MANIFEST, encoding="utf-8").read(), encoding="utf-8")
    return str(target)


def test_saving_a_variant_appends_and_renders(tmp_path):
    manifest = _manifest_copy(tmp_path)
    delivery = str(tmp_path / "out")
    before = open(manifest, encoding="utf-8").read()

    result = _save(
        manifest,
        delivery,
        {
            "slug": "acme",
            "name": "Acme",
            "groove_style": "square",
            "finish": "nickel",
            "cartridges": ["9x19"],
            "stamp": {"manufacturer": "ACME"},
        },
    )
    assert result["ok"]

    after = open(manifest, encoding="utf-8").read()
    # Appended, not rewritten: the hand-authored comments survive.
    assert after.startswith(before)
    assert "[variants.acme]" in after
    assert load_variants(load_manifest(manifest))["acme"].finish == "nickel"

    written = os.listdir(delivery)
    assert "9x19_headstamp_acme.png" in written
    assert "9x19_headstamp_acme_normal.png" in written
    # Scoped to 9x19, so nothing else got a stamp.
    assert not any(f.startswith("38-special") for f in written)


def test_saving_refuses_to_clobber_an_existing_variant(tmp_path):
    manifest = _manifest_copy(tmp_path)
    with pytest.raises(SpecError, match="already exists"):
        _save(
            manifest,
            str(tmp_path / "out"),
            {"slug": "federal", "groove_style": "square", "stamp": {}},
        )


def test_a_bad_slug_is_rejected_before_anything_is_written(tmp_path):
    manifest = _manifest_copy(tmp_path)
    before = open(manifest, encoding="utf-8").read()
    with pytest.raises(Exception):
        from_payload({"slug": "Acme Corp!", "groove_style": "square"})
    assert open(manifest, encoding="utf-8").read() == before


def test_catalogue_gives_the_designer_what_its_controls_need():
    data = _catalogue(MANIFEST)
    assert {c["slug"] for c in data["cartridges"]} == set(
        load_manifest(MANIFEST)["cartridges"]
    )
    for cartridge in data["cartridges"]:
        assert cartridge["projectiles"], "a cartridge with no projectiles is unusable"
        assert 0 < cartridge["primerFraction"] < 1
    assert "radiused" in data["grooveStyles"]
    # Colours are served rather than duplicated in JS.
    assert data["finishes"]["brass"]["case-body"].startswith("#")
    assert data["finishes"]["nickel"] != data["finishes"]["brass"]
    assert json.dumps(data)  # must survive serialisation


# -- download -------------------------------------------------------------


def _unzip(body):
    import io
    import zipfile

    return zipfile.ZipFile(io.BytesIO(body))


def test_download_packs_everything_for_one_cartridge():
    from bulletgen.server import _download

    name, body = _download(
        {
            "cartridge": "9x19",
            "slug": "testco",
            "name": "Test Co",
            "groove_style": "chamfered",
            "finish": "nickel",
            "stamp": {"manufacturer": "TEST CO"},
        }
    )
    assert name == "9x19_testco.zip"
    entries = set(_unzip(body).namelist())

    for expected in (
        "9x19_case_testco_lod0.obj",
        "9x19_case_testco_lod1.obj",
        "9x19_round_fmj_testco_lod0.obj",
        "9x19_projectile_fmj_lod0.obj",
        "primer_small_lod0.obj",
        "9x19_headstamp_testco.png",
        "9x19_headstamp_testco_normal.png",
        "README.txt",
    ):
        assert expected in entries, f"{expected} missing from the zip"

    # Only the selected cartridge.
    assert not any(e.startswith("5-56") or e.startswith("38-") for e in entries)
    # Every OBJ has its MTL beside it, or it imports grey.
    for entry in entries:
        if entry.endswith(".obj"):
            assert entry[:-4] + ".mtl" in entries


def test_download_works_without_saving_first():
    # The zip should match what is on screen, including an unnamed design.
    from bulletgen.server import _download

    name, body = _download(
        {"cartridge": "9x19", "groove_style": "square", "stamp": {"manufacturer": "X"}}
    )
    assert name == "9x19_custom.zip"
    assert "9x19_case_custom_lod0.obj" in set(_unzip(body).namelist())


def test_download_readme_records_the_scale_convention():
    # The zip lands in Blender, where getting the scale wrong is silent.
    from bulletgen.server import _download

    _, body = _download({"cartridge": "9x19", "groove_style": "radiused", "stamp": {}})
    readme = _unzip(body).read("README.txt").decode()
    assert "1 Blender unit = 1 metre" in readme
    assert "+Z" in readme


def test_download_rejects_an_unknown_cartridge():
    from bulletgen.server import _download

    with pytest.raises(SpecError, match="unknown cartridge"):
        _download({"cartridge": "9x18", "groove_style": "radiused", "stamp": {}})
