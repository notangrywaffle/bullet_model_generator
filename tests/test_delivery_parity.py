"""The download, checked against the thing it is imitating.

`bulletgen site` moved the download into the browser. That is what makes a
static deployment possible, but it means the zip a user unpacks into Blender is
assembled by JavaScript from parts Python prepared, rather than written by
Python directly. The risk is not that it crashes -- it is that it quietly
produces a *slightly different* delivery set: a name with the wrong field
order, an MTL for the wrong finish, a `mtllib` line pointing at a file that is
not there.

So this builds both, for the same variant, and requires them to be identical.
Every `.obj` and `.mtl` must match byte for byte. The two headstamp PNGs are
excluded by construction, because those genuinely differ -- the browser
rasterises them with canvas so that the download matches what was on screen --
but their *filenames* are still checked, since a map the MTL cannot find is
just as broken as a missing one.
"""

import base64
import json
import os
import zipfile

import pytest

from bulletgen import build as builders
from bulletgen.bundle import build_bundle
from bulletgen.cases import GROOVE_STYLES
from bulletgen.markings import MarkingSpec
from bulletgen.specs.loader import load_cartridges, load_loads, load_primers
from bulletgen.stamp import StampSpec
from bulletgen.variants import Variant

from .nodeprobe import requires_node, run

pytestmark = requires_node

CARTRIDGE = "9x19"
PROJECTILES = ["fmj", "jhp"]
LODS = [0, 1]

#: Exercised separately because it has no primer and a heeled bullet, which is
#: the shape most likely to be got wrong on the way through a bundle.
RIMFIRE = "22-lr"

#: And separately again, because a shotshell is the other case archetype: it
#: ships a payload and a wad where a metallic round ships a projectile, its case
#: comes out as two meshes rather than one, and it is the only thing here whose
#: MTL carries a `map_Kd`. All three are places the browser could diverge.
SHOTSHELL = "12ga"

PROBE = """
import { readZip } from './zip.js';
import { assembleDelivery, archiveName } from './delivery.js';

const { bundle, finish, hull, slug, name, printed, ribbed } =
  JSON.parse(process.argv[2]);
const bytes = Uint8Array.from(atob(bundle), (c) => c.charCodeAt(0));
const files = await readZip(bytes.buffer);
const manifest = JSON.parse(new TextDecoder().decode(files.get('bundle.json')));

// Stand-ins for the canvas output: assembleDelivery only places these, it does
// not look inside them, and the real pixels are not what this test is about.
const maps = { height: Uint8Array.of(1, 2, 3), normal: Uint8Array.of(4, 5, 6) };
const marking = manifest.marking && printed ? Uint8Array.of(7, 8, 9) : null;
const markingNormal = manifest.marking && ribbed ? Uint8Array.of(10, 11) : null;

const entries = assembleDelivery({
  manifest,
  files,
  finish,
  hull,
  slug,
  name,
  maps,
  marking,
  markingNormal,
});
const out = {};
for (const entry of entries) {
  out[entry.name] =
    typeof entry.data === 'string'
      ? Buffer.from(entry.data, 'utf-8').toString('base64')
      : Buffer.from(entry.data).toString('base64');
}
console.log(JSON.stringify({ archive: archiveName(manifest, slug), entries: out }));
"""


def _variant(slug, finish, style, stamp, hull="red", marking=None):
    return Variant(
        slug=slug,
        name=slug.title(),
        groove_style=style,
        finish=finish,
        hull=hull,
        stamp=stamp,
        marking=marking or MarkingSpec(),
    )


@pytest.fixture(scope="module")
def pieces():
    return load_cartridges(), load_primers(), load_loads()


def _build_delivery(tmp_path, pieces, variant, slug=CARTRIDGE, types_wanted=None):
    """What `bulletgen` itself would write for this variant."""
    cartridges, primers, types = pieces
    spec = cartridges[slug]
    primer = primers.get(spec.primer)
    wanted = types_wanted or PROJECTILES
    out = str(tmp_path / "delivery")
    report = builders.BuildReport()
    builders.build_delivery(
        spec, primer, types, wanted, LODS, variant, out, report
    )
    builders.build_shared(spec, types, wanted, LODS, out, report)
    if primer is not None:
        builders.build_primers(primers, [spec.primer], LODS, out, report)
    return out


def _assemble_in_node(tmp_path, pieces, variant, slug=CARTRIDGE, types_wanted=None):
    """What the designer would build, from a bundle, in the browser."""
    cartridges, primers, types = pieces
    spec = cartridges[slug]
    primer = primers.get(spec.primer)
    wanted = types_wanted or PROJECTILES

    preview = str(tmp_path / "preview")
    report = builders.BuildReport()
    builders.build_preview(
        spec,
        primer,
        types,
        wanted,
        LODS,
        preview,
        report,
        styles=[variant.groove_style],
    )
    builders.build_shared(spec, types, wanted, LODS, preview, report)
    if primer is not None:
        builders.build_primers(primers, [spec.primer], LODS, preview, report)

    data = build_bundle(
        preview, spec, primer, wanted, LODS, variant.groove_style
    )
    result = run(
        PROBE,
        {
            "bundle": base64.b64encode(data).decode("ascii"),
            "finish": variant.finish,
            "hull": variant.hull,
            "slug": variant.slug,
            "name": variant.name,
            "printed": not variant.marking.is_empty(),
            "ribbed": bool(variant.marking.ribs),
        },
    )
    return result["archive"], {
        name: base64.b64decode(body) for name, body in result["entries"].items()
    }


def test_the_browser_builds_the_same_rimfire_set(tmp_path, pieces):
    """.22 LR: no primer, and a heeled bullet. Both survive the round trip."""
    variant = _variant(
        "testco", "brass", "radiused", StampSpec(manufacturer="U")
    )
    delivery = _build_delivery(tmp_path, pieces, variant, RIMFIRE, ["fmj"])
    archive, built = _assemble_in_node(tmp_path, pieces, variant, RIMFIRE, ["fmj"])

    assert archive == f"{RIMFIRE}_testco.zip"
    assert not any("primer" in name for name in built), (
        "a rimfire zip must not carry a primer model"
    )

    expected = set(os.listdir(delivery))
    assert set(built) == expected | {"README.txt"}
    for name in sorted(expected):
        if name.endswith(".png"):
            continue
        with open(os.path.join(delivery, name), "rb") as stream:
            assert built[name] == stream.read(), f"{name} differs"


@pytest.mark.parametrize(
    "finish,style",
    [("brass", "radiused"), ("nickel", "tapered"), ("steel", "square")],
)
def test_the_browser_builds_the_same_delivery_set(tmp_path, pieces, finish, style):
    variant = _variant(
        "testco", finish, style, StampSpec(manufacturer="TESTCO", year="24")
    )

    delivery = _build_delivery(tmp_path, pieces, variant)
    archive, built = _assemble_in_node(tmp_path, pieces, variant)

    assert archive == f"{CARTRIDGE}_testco.zip"

    expected = set(os.listdir(delivery))
    assert set(built) == expected | {"README.txt"}, (
        "the designer would put a different set of files in the zip"
    )

    for name in sorted(expected):
        if name.endswith(".png"):
            continue  # rasterised by canvas rather than Pillow, by design
        with open(os.path.join(delivery, name), "rb") as stream:
            assert built[name] == stream.read(), (
                f"{name} differs between the designer and the pipeline"
            )


MERGE_PROBE = """
import { mergeZips } from './zip.js';
import { readFileSync, writeFileSync } from 'node:fs';

const { dir, index, out } = JSON.parse(process.argv[2]);
const manifest = JSON.parse(readFileSync(index, 'utf8'));
const buffers = manifest.pieces.map(({ name }) => {
  const b = readFileSync(`${dir}/${name}`);
  return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);
});
const merged = mergeZips(buffers);
writeFileSync(out, merged);
console.log(JSON.stringify({ pieces: manifest.pieces.length, bytes: merged.length }));
"""


def test_the_browser_stitches_the_pieces_back_into_the_published_set(tmp_path, pieces):
    """The complete set, split for serving and reassembled in the browser, must
    come back byte-identical to what the pipeline wrote.

    This is the one that matters. The set is served in pieces only because no
    host will hand over a 40 MB file in one GET, and the user is supposed to be
    unable to tell: same names, same bytes, one archive. `mergeZips` copies the
    compressed bodies through untouched rather than re-deflating them, so a
    mistake here is an offset error that would surface as a corrupt zip in
    somebody's Blender import.
    """
    from bulletgen.site import FULL_INDEX, FULL_SUBDIR, write_full_pieces

    variant = _variant("testco", "brass", "radiused", StampSpec(manufacturer="TESTCO"))
    delivery = _build_delivery(tmp_path, pieces, variant)

    site_dir = str(tmp_path / "site")
    index = write_full_pieces(delivery, site_dir)
    full = os.path.join(site_dir, "models", FULL_SUBDIR)

    merged = str(tmp_path / "merged.zip")
    result = run(
        MERGE_PROBE,
        {"dir": full, "index": os.path.join(full, FULL_INDEX), "out": merged},
    )
    assert result["pieces"] == len(index["pieces"])

    with zipfile.ZipFile(merged) as archive:
        assert archive.testzip() is None, "a member of the merged archive failed its CRC"
        built = {name: archive.read(name) for name in archive.namelist()}

    expected = sorted(os.listdir(delivery))
    assert set(built) == set(expected) | {"README.txt"}, (
        "the stitched archive holds a different set of files than the pipeline built"
    )
    for name in expected:
        with open(os.path.join(delivery, name), "rb") as stream:
            assert built[name] == stream.read(), f"{name} did not survive the split"


def test_a_name_in_two_pieces_is_refused(tmp_path, pieces):
    """The pieces partition the set; an overlap would duplicate silently."""
    from bulletgen.site import FULL_INDEX, FULL_SUBDIR, write_full_pieces

    variant = _variant("testco", "brass", "radiused", StampSpec(manufacturer="T"))
    delivery = _build_delivery(tmp_path, pieces, variant)
    site_dir = str(tmp_path / "site")
    index = write_full_pieces(delivery, site_dir)
    full = os.path.join(site_dir, "models", FULL_SUBDIR)

    # Hand the merge the same piece twice.
    doubled = dict(index)
    doubled["pieces"] = list(index["pieces"]) + [index["pieces"][0]]
    path = os.path.join(full, "doubled.json")
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(doubled, stream)

    probe = MERGE_PROBE.replace(
        "const merged = mergeZips(buffers);",
        "let merged; try { merged = mergeZips(buffers); }"
        " catch (e) { console.log(JSON.stringify({refused: true})); process.exit(0); }",
    )
    assert run(probe, {"dir": full, "index": path, "out": str(tmp_path / "x.zip")}) == {
        "refused": True
    }


def test_every_obj_names_an_mtl_that_is_in_the_zip(tmp_path, pieces):
    """A dangling mtllib imports as untextured grey and is easy to miss."""
    variant = _variant("testco", "brass", "radiused", StampSpec(manufacturer="T"))
    _, built = _assemble_in_node(tmp_path, pieces, variant)

    for name, body in built.items():
        if not name.endswith(".obj"):
            continue
        referenced = [
            line.split(" ", 1)[1].strip()
            for line in body.decode("utf-8").splitlines()
            if line.startswith("mtllib ")
        ]
        assert referenced == [name[: -len(".obj")] + ".mtl"]
        assert referenced[0] in built, f"{name} references a missing {referenced[0]}"


def test_a_cartridge_without_a_stamp_drops_the_bump_line(tmp_path, pieces):
    """Rimfire has no headstamp, so the MTL must not point at a map."""
    cartridges, primers, types = pieces
    spec = cartridges[CARTRIDGE]
    variant = _variant("plain", "brass", "radiused", StampSpec())

    preview = str(tmp_path / "preview")
    report = builders.BuildReport()
    builders.build_preview(
        spec, primers[spec.primer], types, PROJECTILES, LODS, preview, report,
        styles=["radiused"],
    )
    builders.build_shared(spec, types, PROJECTILES, LODS, preview, report)
    builders.build_primers(primers, [spec.primer], LODS, preview, report)
    data = build_bundle(
        preview, spec, primers[spec.primer], PROJECTILES, LODS, "radiused"
    )

    probe = PROBE.replace(
        "const maps = { height: Uint8Array.of(1, 2, 3), normal: Uint8Array.of(4, 5, 6) };",
        "const maps = null;",
    )
    result = run(
        probe,
        {
            "bundle": base64.b64encode(data).decode("ascii"),
            "finish": "brass",
            "hull": "red",
            "slug": "plain",
            "name": "Plain",
        },
    )
    built = {n: base64.b64decode(b) for n, b in result["entries"].items()}

    assert not [n for n in built if n.endswith(".png")]
    for name, body in built.items():
        if name.endswith(".mtl"):
            assert b"bump " not in body, f"{name} still references a headstamp map"


def test_the_browser_builds_the_same_shotshell_set(tmp_path, pieces):
    """A 12-gauge, which differs from a metallic round in three ways at once.

    Its case is a hull plus a separate crimp cap, its shared parts are a payload
    and a wad rather than a projectile, and its MTL carries a `map_Kd` pointing
    at the printed band. Each of those is somewhere the browser's half of the
    delivery build could quietly disagree with the pipeline's -- and a
    disagreement here surfaces as a broken import in somebody's Blender rather
    than as a test failure, which is the whole reason this comparison exists.

    Deliberately a non-default hull on a plain brass head: that is the
    combination the old `shell-*` finishes could not express, and it is the one
    that proves the browser indexes `mtl[finish][hull]` the same way the
    pipeline writes it. At `red` the comparison would pass on the default alone.
    """
    variant = _variant(
        "testco",
        "brass",
        "radiused",
        StampSpec(manufacturer="TESTCO"),
        hull="green",
        # Ribbed and crown-printed, so the second hull map and the `norm` line
        # that points at it are both exercised. Without ribs this test would
        # only ever prove the browser drops them correctly.
        marking=MarkingSpec(detail="00 BUCK", ribs=12, ink_mode="crowns"),
    )
    loads = ["00buck", "slug"]
    delivery = _build_delivery(tmp_path, pieces, variant, SHOTSHELL, loads)
    archive, built = _assemble_in_node(tmp_path, pieces, variant, SHOTSHELL, loads)

    assert archive == f"{SHOTSHELL}_testco.zip"
    expected = set(os.listdir(delivery))
    assert set(built) == expected | {"README.txt"}

    for name in sorted(expected):
        if name.endswith(".png"):
            continue  # rasterised by canvas rather than Pillow, by design
        with open(os.path.join(delivery, name), "rb") as stream:
            assert built[name] == stream.read(), (
                f"{name} differs between the designer and the pipeline"
            )

    # The printed band is the one map that is not a headstamp, so its name is
    # checked explicitly rather than left to the set comparison to imply.
    assert f"{SHOTSHELL}_marking_testco.png" in built
    hull_mtl = built[f"{SHOTSHELL}_case_testco_lod0.mtl"].decode("utf-8")
    assert f"map_Kd {SHOTSHELL}_marking_testco.png" in hull_mtl

    # The printed band must be white under its map, and the plastic beside it
    # must not be. Renderers disagree about whether `map_Kd` replaces the
    # diffuse value or multiplies it, and the map already carries the hull
    # colour -- so a coloured `Kd` here gives the hull colour squared in
    # anything that multiplies, which is what it looked like in the designer.
    blocks = dict(
        (b.split("\n", 1)[0].strip(), b) for b in hull_mtl.split("newmtl ")[1:]
    )
    assert "Kd 1.0000 1.0000 1.0000" in blocks["hull-print"]
    assert "Kd 1.0000 1.0000 1.0000" not in blocks["hull-body"], (
        "the unprinted plastic carries no map, so it still needs its own colour"
    )
    # And the shared parts really are the shell's, not a projectile's.
    assert f"{SHOTSHELL}_payload_00buck_lod0.obj" in built
    assert f"{SHOTSHELL}_wad_00buck_lod0.obj" in built
