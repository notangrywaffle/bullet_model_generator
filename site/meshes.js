// Binding a parsed OBJ mesh to the viewer's materials.
//
// Six lines, in their own file, for one reason: viewer.js imports three, which
// needs an import map, and the node test harness has none. This rule was wrong
// in a way nothing could see -- no error, no warning, just 41% of the meshes in
// the designer silently never drawn -- so it is worth being able to test.
//
// **The shape of `mesh.material` is load-bearing.** three.js renders a mesh
// whose material is an array by iterating `geometry.groups` and drawing one
// batch per group; a mesh with a single material is drawn outright. OBJLoader
// only calls `addGroup` when a mesh has more than one material, so a
// single-material mesh has *no* groups. Wrap its lone material in an array and
// the renderer's loop runs zero times: the mesh is in the scene, it has valid
// geometry and a valid material, and it is never drawn.
//
// That hid the star crimp, the shot cup, the payload and -- on every metallic
// cartridge in the set -- the primer.

/**
 * Replace a mesh's materials in place, preserving array-ness.
 *
 * @param mesh   a THREE.Mesh, or anything with a `material` property
 * @param lookup name -> material
 */
export function bindMaterials(mesh, lookup) {
  mesh.material = Array.isArray(mesh.material)
    ? mesh.material.map((source) => lookup(source.name))
    : lookup(mesh.material.name);
  return mesh.material;
}

/**
 * How many draw calls the renderer would issue for a mesh -- 0 means invisible.
 *
 * Mirrors the branch in `WebGLRenderer.projectObject`. Exists so the invariant
 * can be asserted rather than reasoned about.
 */
export function drawCallCount(mesh) {
  if (!Array.isArray(mesh.material)) return 1;
  return (mesh.geometry?.groups || []).length;
}
