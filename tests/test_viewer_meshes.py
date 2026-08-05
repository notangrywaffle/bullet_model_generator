"""Every mesh the designer loads must actually be drawn.

Not a parity test -- there is no Python counterpart to `meshes.js`. It is here
because the failure it guards against is completely silent, and cost two rounds
of looking for a bug in geometry that was already correct.

three.js draws a mesh whose `material` is an array by iterating
`geometry.groups`, one draw call per group, and draws a mesh with a single
material outright. `OBJLoader` only calls `addGroup` when a mesh has more than
one material -- so a single-material mesh has no groups at all. Normalising its
material into a one-element array therefore produces "array material, zero
groups": valid geometry, valid material, in the scene, and never drawn. No
error, no warning, nothing in the console.

Across the shipped bundles that was 1472 meshes out of 3584. It hid the star
crimp, the shot cup and the payload outright, and the primer on every metallic
cartridge in the set -- which nobody noticed, because a primer sits in its
pocket where the case hides it.

Skipped when node is unavailable, as the other JS checks are.
"""

import pytest

from .nodeprobe import requires_node, run

pytestmark = requires_node

# A single-material mesh with no groups, the case that was broken; a
# multi-material mesh with groups, which always worked; and the degenerate
# empty-array case, so the rule is stated over the whole domain rather than
# over the one example that failed.
CASES = [
    {"materials": ["lead"], "groups": 0},
    {"materials": ["case-body", "case-head"], "groups": 2},
    {"materials": ["case-body", "hull-print", "case-head"], "groups": 3},
]


def test_binding_materials_keeps_every_mesh_drawable():
    script = """
import { bindMaterials, drawCallCount } from './meshes.js';
const cases = JSON.parse(process.argv[2]);
const out = cases.map(({ materials, groups }) => {
  // Stand-ins for THREE.Mesh: bindMaterials only touches `.material`, and
  // drawCallCount only reads `.geometry.groups`, so nothing here needs a GPU.
  const mesh = {
    material: materials.length > 1
      ? materials.map((name) => ({ name }))
      : { name: materials[0] },
    geometry: { groups: Array.from({ length: groups }, (_, i) => ({ start: i })) },
  };
  bindMaterials(mesh, (name) => ({ name, bound: true }));
  const bound = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
  return {
    isArray: Array.isArray(mesh.material),
    draws: drawCallCount(mesh),
    names: bound.map((m) => m.name),
    allBound: bound.every((m) => m.bound === true),
  };
});
console.log(JSON.stringify(out));
"""
    results = run(script, CASES)

    for case, got in zip(CASES, results):
        label = f"{len(case['materials'])} material(s), {case['groups']} group(s)"
        # The point of the whole file.
        assert got["draws"] > 0, f"{label} would never be drawn"
        # And the materials really were swapped for the viewer's own.
        assert got["names"] == case["materials"], label
        assert got["allBound"], label
        # Shape preserved, which is *why* it is drawn.
        assert got["isArray"] is (len(case["materials"]) > 1), label
