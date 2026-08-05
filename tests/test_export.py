"""Export-level checks, read back from the written file.

These deliberately parse the OBJ from disk rather than inspecting the in-memory
mesh. The unit conversion happens in the writer, so trusting the mesh would skip
the exact step most likely to be wrong.
"""

import os

import pytest

from bulletgen.assembly import build_case, build_round
from bulletgen.cli import main
from bulletgen.obj import MM_TO_UNITS, read_obj_bounds, write_obj
from bulletgen.specs.loader import load_cartridges, load_primers, load_projectile_types

from .loads import assemble, representative

CARTRIDGES = load_cartridges()
PRIMERS = load_primers()
TYPES = load_projectile_types()
CARTRIDGE_IDS = sorted(CARTRIDGES)


@pytest.mark.parametrize("slug", CARTRIDGE_IDS)
def test_exported_case_is_in_metres_not_millimetres(tmp_path, slug):
    spec = CARTRIDGES[slug]
    model = build_case(spec, PRIMERS.get(spec.primer), 0)
    path = os.path.join(tmp_path, model.name.filename())
    write_obj(path, model.meshes)

    lo, hi = read_obj_bounds(path)
    expected = spec.value("case_length") * MM_TO_UNITS
    assert hi[2] - lo[2] == pytest.approx(expected, abs=1e-5)
    # A 19mm case is 0.019 units. If this ever reads ~19, the conversion has
    # escaped the writer.
    assert hi[2] - lo[2] < 0.1


@pytest.mark.parametrize("slug", CARTRIDGE_IDS)
def test_exported_round_matches_published_overall_length(tmp_path, slug):
    spec = CARTRIDGES[slug]
    model = assemble(slug, 0)
    path = os.path.join(tmp_path, model.name.filename())
    write_obj(path, model.meshes)

    lo, hi = read_obj_bounds(path)
    assert hi[2] - lo[2] == pytest.approx(
        spec.value("overall_length") * MM_TO_UNITS, abs=1e-5
    )


def test_round_keeps_its_parts_as_separate_groups(tmp_path):
    spec = CARTRIDGES["9x19"]
    model = build_round(spec, PRIMERS.get(spec.primer), TYPES[representative("9x19")], 0)
    path = os.path.join(tmp_path, model.name.filename())
    write_obj(path, model.meshes)

    groups = [
        line.split(None, 1)[1].strip()
        for line in open(path, encoding="utf-8")
        if line.startswith("o ")
    ]
    # Nothing is welded, so the assembled round can be split again in Blender.
    assert len(groups) == 3
    assert any("case" in g for g in groups)
    assert any("primer" in g for g in groups)
    assert any("projectile" in g for g in groups)


def test_mtl_is_written_alongside_and_referenced(tmp_path):
    spec = CARTRIDGES["9x19"]
    model = build_round(spec, PRIMERS.get(spec.primer), TYPES[representative("9x19")], 0)
    path = os.path.join(tmp_path, model.name.filename())
    write_obj(path, model.meshes)

    text = open(path, encoding="utf-8").read()
    mtl_name = model.name.filename("mtl")
    assert f"mtllib {mtl_name}" in text
    mtl = open(os.path.join(tmp_path, mtl_name), encoding="utf-8").read()
    # Case and primer regions carry semantic names, resolved through a finish.
    # Projectile regions stay concrete: an AP core really is steel.
    for material in ("case-body", "case-head", "primer-cup", "copper", "lead"):
        assert f"newmtl {material}" in mtl


def test_finish_changes_only_the_mtl(tmp_path):
    # A nickel case must reuse the identical geometry of a brass one, or the
    # whole point of semantic material names is lost.
    spec = CARTRIDGES["9x19"]
    model = build_case(spec, PRIMERS.get(spec.primer), 0)

    paths = {}
    for finish in ("brass", "nickel"):
        directory = os.path.join(tmp_path, finish)
        path = os.path.join(directory, model.name.filename())
        write_obj(path, model.meshes, finish=finish)
        paths[finish] = (path, os.path.join(directory, model.name.filename("mtl")))

    brass_obj = open(paths["brass"][0], encoding="utf-8").read()
    nickel_obj = open(paths["nickel"][0], encoding="utf-8").read()
    assert brass_obj == nickel_obj

    brass_mtl = open(paths["brass"][1], encoding="utf-8").read()
    nickel_mtl = open(paths["nickel"][1], encoding="utf-8").read()
    assert brass_mtl != nickel_mtl
    assert "newmtl case-body" in nickel_mtl  # name is stable, colour is not


def test_head_map_is_wired_onto_the_case_head_only(tmp_path):
    spec = CARTRIDGES["9x19"]
    model = build_case(spec, PRIMERS.get(spec.primer), 0)
    path = os.path.join(tmp_path, model.name.filename())
    write_obj(path, model.meshes, head_map="9x19_headstamp_federal.png")

    mtl = open(os.path.join(tmp_path, model.name.filename("mtl")), encoding="utf-8")
    blocks = mtl.read().split("newmtl ")
    head = next(b for b in blocks if b.startswith("case-head"))
    body = next(b for b in blocks if b.startswith("case-body"))
    # OBJ has no slot for a bare height map, so it goes through `bump`.
    assert "bump" in head and "9x19_headstamp_federal.png" in head
    assert "bump" not in body


def test_cli_regenerates_the_manifest_set(tmp_path):
    out = os.path.join(tmp_path, "models")
    assert main(["--output", out, "--quiet"]) == 0

    written = sorted(f for f in os.listdir(out) if f.endswith(".obj"))
    # Cases and rounds carry case geometry, so they are tagged with the variant
    # that produced them; projectiles and primers are shared.
    assert "9x19_case_federal_lod0.obj" in written
    assert "9x19_round_fmj_federal_lod1.obj" in written
    assert "9x19_projectile_fmj_lod0.obj" in written
    # Primers are shared, so there is one per size rather than one per cartridge.
    assert "primer_small_lod0.obj" in written
    assert not any(f.startswith("9x19_primer") for f in written)

    # Idempotent: the real loop is tweak, regenerate, reimport.
    before = {f: os.path.getsize(os.path.join(out, f)) for f in written}
    assert main(["--output", out, "--quiet"]) == 0
    after = {f: os.path.getsize(os.path.join(out, f)) for f in os.listdir(out) if f.endswith(".obj")}
    assert before == after


def test_cli_can_narrow_to_a_single_model(tmp_path):
    out = os.path.join(tmp_path, "one")
    assert main(["--output", out, "--quiet", "--cartridge", "9x19", "--lod", "1"]) == 0
    written = {f for f in os.listdir(out) if f.endswith(".obj")}
    assert "9x19_case_federal_lod1.obj" in written
    assert not any("lod0" in f for f in written)
    assert not any(f.startswith("5-56") for f in written)


def test_cli_reports_an_unknown_cartridge(tmp_path, capsys):
    assert main(["--output", str(tmp_path), "--cartridge", "9x18"]) == 1
    assert "not in the manifest" in capsys.readouterr().err
