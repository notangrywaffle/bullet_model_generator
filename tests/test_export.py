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

CARTRIDGES = load_cartridges()
PRIMERS = load_primers()
TYPES = load_projectile_types()
CARTRIDGE_IDS = sorted(CARTRIDGES)


@pytest.mark.parametrize("slug", CARTRIDGE_IDS)
def test_exported_case_is_in_metres_not_millimetres(tmp_path, slug):
    spec = CARTRIDGES[slug]
    model = build_case(spec, PRIMERS[spec.primer], 0)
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
    model = build_round(spec, PRIMERS[spec.primer], TYPES["fmj"], 0)
    path = os.path.join(tmp_path, model.name.filename())
    write_obj(path, model.meshes)

    lo, hi = read_obj_bounds(path)
    assert hi[2] - lo[2] == pytest.approx(
        spec.value("overall_length") * MM_TO_UNITS, abs=1e-5
    )


def test_round_keeps_its_parts_as_separate_groups(tmp_path):
    spec = CARTRIDGES["9x19"]
    model = build_round(spec, PRIMERS[spec.primer], TYPES["fmj"], 0)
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
    model = build_round(spec, PRIMERS[spec.primer], TYPES["fmj"], 0)
    path = os.path.join(tmp_path, model.name.filename())
    write_obj(path, model.meshes)

    text = open(path, encoding="utf-8").read()
    mtl_name = model.name.filename("mtl")
    assert f"mtllib {mtl_name}" in text
    mtl = open(os.path.join(tmp_path, mtl_name), encoding="utf-8").read()
    for material in ("brass", "nickel", "copper", "lead"):
        assert f"newmtl {material}" in mtl


def test_cli_regenerates_the_manifest_set(tmp_path):
    out = os.path.join(tmp_path, "models")
    assert main(["--output", out, "--quiet"]) == 0

    written = sorted(f for f in os.listdir(out) if f.endswith(".obj"))
    assert "9x19_case_lod0.obj" in written
    assert "9x19_round_fmj_lod1.obj" in written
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
    assert "9x19_case_lod1.obj" in written
    assert not any("lod0" in f for f in written)
    assert not any(f.startswith("5-56") for f in written)


def test_cli_reports_an_unknown_cartridge(tmp_path, capsys):
    assert main(["--output", str(tmp_path), "--cartridge", "9x18"]) == 1
    assert "not in the manifest" in capsys.readouterr().err
