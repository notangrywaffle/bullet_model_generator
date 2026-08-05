"""Bundles: what the static site ships instead of a download endpoint.

Most of this file is the old `POST /api/download` suite, repointed. Those
assertions were about the shape of a delivery set -- every OBJ has a sibling
MTL, the README records the scale convention, an unknown cartridge is refused --
and they still matter; only the thing producing it moved.

The one genuinely new check is the first, and it is the load-bearing one. The
browser does not build filenames: it substitutes `{variant}` into templates
that `naming.py` produced here. That is what lets there be no `naming.js`, so
the templates have to be exactly what `naming.py` would have said.
"""

import io
import json
import os
import zipfile

import pytest

from bulletgen import build as builders
from bulletgen.bundle import (
    BUNDLE_MANIFEST,
    TOKEN,
    TOKEN_NAME,
    TOKEN_SLUG,
    build_bundle,
    bundle_manifest,
    bundle_name,
    write_bundles,
)
from bulletgen.materials import DEFAULT_FINISH, FINISHES, HULLS, write_mtl
from bulletgen.naming import PARTS_WITH_VARIANT, ModelName
from bulletgen.specs.loader import (
    SpecError,
    load_cartridges,
    load_primers,
    load_projectile_types,
)

CARTRIDGE = "9x19"
PROJECTILES = ["fmj", "jhp"]
LODS = [0, 1]
STYLE = "radiused"


@pytest.fixture(scope="module")
def pieces():
    return load_cartridges(), load_primers(), load_projectile_types()


@pytest.fixture(scope="module")
def preview(tmp_path_factory, pieces):
    """A preview set for one cartridge, which is all a bundle reads."""
    cartridges, primers, types = pieces
    spec = cartridges[CARTRIDGE]
    out = str(tmp_path_factory.mktemp("preview"))
    report = builders.BuildReport()
    builders.build_preview(
        spec, primers[spec.primer], types, PROJECTILES, LODS, out, report, styles=[STYLE]
    )
    builders.build_shared(spec, types, PROJECTILES, LODS, out, report)
    builders.build_primers(primers, [spec.primer], LODS, out, report)
    return out


@pytest.fixture(scope="module")
def manifest(preview, pieces):
    cartridges, primers, _ = pieces
    spec = cartridges[CARTRIDGE]
    return bundle_manifest(
        preview, spec, primers[spec.primer], PROJECTILES, LODS, STYLE
    )


def test_bundle_names_match_the_delivery_set(manifest, pieces):
    """Substituted templates must be exactly what naming.py would produce.

    This is the whole reason there is no `naming.js`. If it ever fails, the
    designer is emitting filenames the pipeline would not, and the two asset
    sets have quietly stopped being interchangeable.
    """
    cartridges, primers, _ = pieces
    spec = cartridges[CARTRIDGE]
    slug = "testco"

    expected = set()
    for lod in LODS:
        expected.add(
            ModelName(part="case", cartridge=spec.slug, variant=slug, lod=lod).stem
        )
        for projectile in PROJECTILES:
            expected.add(
                ModelName(
                    part="round",
                    cartridge=spec.slug,
                    projectile_type=projectile,
                    variant=slug,
                    lod=lod,
                ).stem
            )
            expected.add(
                ModelName(
                    part="projectile",
                    cartridge=spec.slug,
                    projectile_type=projectile,
                    lod=lod,
                ).stem
            )
        expected.add(
            ModelName(part="primer", primer_size=primers[spec.primer].slug, lod=lod).stem
        )

    got = {entry["stem"].replace(TOKEN, slug) for entry in manifest["entries"]}
    assert got == expected


def test_token_slug_is_unambiguous(pieces):
    """The sentinel must not collide with anything it could be mistaken for.

    Substitution is a plain string replace, so a cartridge or projectile that
    happened to be called `variantslug` would be silently rewritten too.
    """
    cartridges, primers, types = pieces
    vocabulary = (
        set(cartridges)
        | set(primers)
        | set(types)
        | {"case", "projectile", "primer", "round", "headstamp"}
        | set(FINISHES)
        | set(HULLS)
    )
    assert TOKEN_SLUG not in vocabulary
    assert not any(TOKEN_SLUG in word for word in vocabulary)


def test_only_parts_carrying_case_geometry_take_the_token(manifest):
    """A projectile is shared across variants, so its name must not vary."""
    for entry in manifest["entries"]:
        carries = entry["part"] in PARTS_WITH_VARIANT
        assert (TOKEN in entry["stem"]) == carries, entry["stem"]


def test_every_obj_template_has_a_sibling_mtl_template(manifest):
    stems = {e["stem"] for e in manifest["entries"]}
    assert set(manifest["mtl"]) == set(FINISHES)
    for finish, by_hull in manifest["mtl"].items():
        assert set(by_hull) == set(HULLS), finish
        for hull, texts in by_hull.items():
            assert set(texts) == stems, f"{finish}/{hull}"


def test_the_hull_axis_is_emitted_even_where_it_cannot_matter(manifest):
    """A metallic bundle carries all five hulls, and they are identical.

    Uniform on purpose. MTL deflates about 65:1, so the whole cross product
    costs a couple of kilobytes on a bundle of well over a megabyte, and it buys
    one shape with no conditional on either side of the language boundary. The
    duplication is the cheap half of that trade, so assert it rather than
    letting somebody later mistake it for an oversight.
    """
    assert manifest["marking"] is None, "9x19 is metallic; it has no hull"
    texts = [manifest["mtl"][DEFAULT_FINISH][hull] for hull in HULLS]
    assert all(t == texts[0] for t in texts)


def test_bundle_mtl_matches_what_the_pipeline_writes(manifest, preview, pieces):
    """The baked MTL has to be `write_mtl`'s output, not merely similar."""
    cartridges, _, _ = pieces
    spec = cartridges[CARTRIDGE]
    head_map = f"{spec.slug}_headstamp_{TOKEN}.png"

    for entry in manifest["entries"]:
        source = os.path.join(preview, entry["source"].replace(".obj", ".mtl"))
        with open(source, encoding="utf-8") as stream:
            materials = [
                line.split(None, 1)[1].strip()
                for line in stream
                if line.startswith("newmtl ")
            ]

        for finish in FINISHES:
            # Shared parts are written at the default finish by build_shared and
            # build_primers, because one file serves every variant.
            effective = finish if entry["part"] in PARTS_WITH_VARIANT else DEFAULT_FINISH
            for hull in HULLS:
                buffer = io.StringIO()
                write_mtl(
                    materials,
                    buffer,
                    finish=effective,
                    hull=hull,
                    head_map=head_map,
                )
                assert (
                    manifest["mtl"][finish][hull][entry["stem"]] == buffer.getvalue()
                ), f"{entry['stem']} in {finish}/{hull} does not match write_mtl"


def test_the_readme_records_the_scale_convention(manifest):
    readme = manifest["readme"]
    assert "1 Blender unit = 1 metre" in readme
    assert "+Z" in readme
    assert TOKEN_NAME in readme, "the variant name is never filled in"
    assert "9x19mm Parabellum" in readme


def test_the_readme_says_where_the_maps_came_from(manifest):
    """The one place Python is not authoritative should say so in the box."""
    assert "rendered in your browser" in manifest["readme"]


def test_the_archive_and_map_names_are_templates(manifest):
    assert manifest["archive"] == f"{CARTRIDGE}_{TOKEN}.zip"
    assert manifest["headstamp"]["height"] == f"{CARTRIDGE}_headstamp_{TOKEN}.png"
    assert manifest["headstamp"]["normal"] == f"{CARTRIDGE}_headstamp_{TOKEN}_normal.png"


def test_the_bundle_covers_only_its_own_cartridge(manifest):
    for entry in manifest["entries"]:
        # Primers are shared across cartridges and so carry no cartridge slug.
        if entry["part"] != "primer":
            assert entry["stem"].startswith(f"{CARTRIDGE}_")


def test_zip_members_match_the_manifest(preview, pieces):
    cartridges, primers, _ = pieces
    spec = cartridges[CARTRIDGE]
    data = build_bundle(preview, spec, primers[spec.primer], PROJECTILES, LODS, STYLE)

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = set(archive.namelist())
        manifest = json.loads(archive.read(BUNDLE_MANIFEST))

    assert names == {BUNDLE_MANIFEST} | {e["source"] for e in manifest["entries"]}


def test_bundles_are_reproducible(preview, pieces):
    """Same inputs, same bytes -- so a rebuild is not a spurious diff."""
    cartridges, primers, _ = pieces
    spec = cartridges[CARTRIDGE]
    args = (preview, spec, primers[spec.primer], PROJECTILES, LODS, STYLE)
    assert build_bundle(*args) == build_bundle(*args)


def test_an_unbuilt_preview_set_is_a_clear_error(tmp_path, pieces):
    cartridges, primers, _ = pieces
    spec = cartridges[CARTRIDGE]
    with pytest.raises(SpecError, match="build the preview set"):
        build_bundle(str(tmp_path), spec, primers[spec.primer], PROJECTILES, LODS, STYLE)


def test_a_rimfire_bundle_carries_no_primer(tmp_path, pieces):
    """There is no primer model to ship, so there must be no entry for one.

    A `primer_small_lod0.obj` in a .22 zip would be worse than useless: it is a
    part the cartridge does not have, and the browser would go looking for a
    file the bundle never contained.
    """
    cartridges, primers, types = pieces
    spec = cartridges["22-lr"]
    assert primers.get(spec.primer) is None, "22-lr should be rimfire"

    preview_dir = str(tmp_path / "preview")
    report = builders.BuildReport()
    builders.build_preview(
        spec, None, types, ["fmj"], LODS, preview_dir, report, styles=[STYLE]
    )
    builders.build_shared(spec, types, ["fmj"], LODS, preview_dir, report)

    manifest = bundle_manifest(preview_dir, spec, None, ["fmj"], LODS, STYLE)
    parts = {entry["part"] for entry in manifest["entries"]}
    assert "primer" not in parts
    assert parts == {"case", "round", "projectile"}


def test_write_bundles_emits_one_per_cartridge_and_style(tmp_path, preview, pieces):
    cartridges, primers, _ = pieces
    plan = {CARTRIDGE: {"projectiles": PROJECTILES, "lods": LODS}}
    written = write_bundles(
        preview, cartridges, primers, plan, [STYLE], output_dir=str(tmp_path)
    )
    assert [os.path.basename(p) for p in written] == [bundle_name(CARTRIDGE, STYLE)]
    assert os.path.exists(os.path.join(str(tmp_path), bundle_name(CARTRIDGE, STYLE)))
