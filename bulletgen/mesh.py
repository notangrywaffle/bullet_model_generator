"""Mesh container, transforms, and the validation used by the test suite.

Blender is not necessarily installed wherever this runs, so correctness has to
be checkable headlessly. The helpers at the bottom of this module are what the
tests assert on: bounds prove the model matches its published dimensions,
manifold-ness proves the profile closed properly, and signed volume proves the
winding faces outward.

One subtlety runs through all of it. The lathe duplicates vertices in two
places — at the UV seam where the revolve wraps, and wherever a hard edge needs
a split normal. Those duplicates are geometrically coincident but have
different indices, so any topological check has to run on *welded* positions
rather than raw indices, or a perfectly good mesh looks full of holes. See
`weld_map`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

Vec2 = Tuple[float, float]
Vec3 = Tuple[float, float, float]


@dataclass(frozen=True)
class Face:
    #: Indices into `Mesh.vertices`. Triangles or quads.
    indices: Tuple[int, ...]
    material: str


@dataclass
class Mesh:
    """Geometry in millimetres. Converted to metres only by the OBJ writer."""

    name: str = ""
    vertices: List[Vec3] = field(default_factory=list)
    uvs: List[Vec2] = field(default_factory=list)
    normals: List[Vec3] = field(default_factory=list)
    faces: List[Face] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.uvs and len(self.uvs) != len(self.vertices):
            raise ValueError("uvs must be parallel to vertices")
        if self.normals and len(self.normals) != len(self.vertices):
            raise ValueError("normals must be parallel to vertices")

    # -- basic properties -------------------------------------------------

    @property
    def triangle_count(self) -> int:
        return sum(max(0, len(f.indices) - 2) for f in self.faces)

    @property
    def materials(self) -> List[str]:
        seen: List[str] = []
        for f in self.faces:
            if f.material not in seen:
                seen.append(f.material)
        return seen

    def bounds(self) -> Tuple[Vec3, Vec3]:
        if not self.vertices:
            raise ValueError(f"mesh {self.name!r} is empty")
        xs, ys, zs = zip(*self.vertices)
        return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))

    def dimensions(self) -> Vec3:
        lo, hi = self.bounds()
        return (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2])

    # -- transforms -------------------------------------------------------

    def translated(self, dz: float, name: Optional[str] = None) -> "Mesh":
        """Translate along the bore axis. The only transform the pipeline needs."""
        return Mesh(
            name=name if name is not None else self.name,
            vertices=[(x, y, z + dz) for x, y, z in self.vertices],
            uvs=list(self.uvs),
            normals=list(self.normals),
            faces=list(self.faces),
        )

    def triangulated(self) -> List[Tuple[int, int, int]]:
        """Fan-triangulate every face. Used by the volume and area checks."""
        tris: List[Tuple[int, int, int]] = []
        for f in self.faces:
            for i in range(1, len(f.indices) - 1):
                tris.append((f.indices[0], f.indices[i], f.indices[i + 1]))
        return tris


def merge(meshes: Sequence[Mesh], name: str = "") -> Mesh:
    """Concatenate meshes, offsetting indices. No booleans, no welding.

    Sub-meshes keep their identity via `Mesh.name`, which the OBJ writer emits
    as separate `o` groups so the assembled round can be split again in Blender.
    """
    out = Mesh(name=name)
    for mesh in meshes:
        offset = len(out.vertices)
        out.vertices.extend(mesh.vertices)
        out.uvs.extend(mesh.uvs)
        out.normals.extend(mesh.normals)
        out.faces.extend(
            Face(tuple(i + offset for i in f.indices), f.material) for f in mesh.faces
        )
    return out


def smooth_normals(mesh: Mesh, tolerance: float = 1e-5) -> List[Vec3]:
    """Per-vertex normals, from area-weighted face normals.

    The lathe computes its normals from the profile, which is both cheaper and
    sharper -- it knows which edges are creases. Meshes that are *not* surfaces
    of revolution have no profile to ask, so they get this instead: the star
    crimp and the shot pellets.

    Accumulated over **welded** positions, for the same reason every topology
    check here is: a generator that duplicates the seam column so the UVs can
    reach u = 1 would otherwise give the two coincident columns different
    normals, and a lighting seam would appear straight up the model.
    """
    weld = weld_map(mesh, tolerance)
    accumulated: Dict[int, List[float]] = {}
    for face in mesh.faces:
        for a, b, c in _fan(face.indices):
            ax, ay, az = mesh.vertices[a]
            bx, by, bz = mesh.vertices[b]
            cx, cy, cz = mesh.vertices[c]
            ux, uy, uz = bx - ax, by - ay, bz - az
            vx, vy, vz = cx - ax, cy - ay, cz - az
            # Not normalised: the cross product's length is twice the triangle's
            # area, which is exactly the weighting wanted.
            nx = uy * vz - uz * vy
            ny = uz * vx - ux * vz
            nz = ux * vy - uy * vx
            for index in face.indices:
                slot = accumulated.setdefault(weld[index], [0.0, 0.0, 0.0])
                slot[0] += nx
                slot[1] += ny
                slot[2] += nz

    out: List[Vec3] = []
    for index in range(len(mesh.vertices)):
        nx, ny, nz = accumulated.get(weld[index], [0.0, 0.0, 1.0])
        length = math.sqrt(nx * nx + ny * ny + nz * nz)
        out.append((nx / length, ny / length, nz / length) if length > 1e-12 else (0.0, 0.0, 1.0))
    return out


def _fan(indices: Sequence[int]) -> List[Tuple[int, int, int]]:
    return [
        (indices[0], indices[i], indices[i + 1]) for i in range(1, len(indices) - 1)
    ]


# -- validation -----------------------------------------------------------


def weld_map(mesh: Mesh, tolerance: float = 1e-5) -> List[int]:
    """Map each vertex index to a canonical index for coincident positions.

    Needed because the lathe legitimately duplicates vertices at the UV seam and
    at hard edges. Topology checks that skip this step report false holes.
    """
    quantum = tolerance * 2
    lookup: Dict[Tuple[int, int, int], int] = {}
    out: List[int] = []
    for idx, (x, y, z) in enumerate(mesh.vertices):
        key = (round(x / quantum), round(y / quantum), round(z / quantum))
        canonical = lookup.setdefault(key, idx)
        out.append(canonical)
    return out


def non_manifold_edges(mesh: Mesh, tolerance: float = 1e-5) -> List[Tuple[int, int]]:
    """Edges not shared by exactly two faces, on welded positions.

    An empty result means the surface is closed — which for these models means
    the profile loop closed properly and the poles collapsed cleanly.
    """
    weld = weld_map(mesh, tolerance)
    counts: Dict[Tuple[int, int], int] = {}
    for f in mesh.faces:
        welded = [weld[i] for i in f.indices]
        for i in range(len(welded)):
            a, b = welded[i], welded[(i + 1) % len(welded)]
            if a == b:
                continue  # collapsed at a pole; not a real edge
            counts[(a, b) if a < b else (b, a)] = (
                counts.get((a, b) if a < b else (b, a), 0) + 1
            )
    return sorted(edge for edge, count in counts.items() if count != 2)


def signed_volume(mesh: Mesh) -> float:
    """Signed volume by the divergence theorem, in mm^3.

    Positive means faces wind counter-clockwise seen from outside, i.e. normals
    point outward. A negative result means the profile was built in the wrong
    direction and the model will look inside-out in Blender.
    """
    total = 0.0
    verts = mesh.vertices
    for a, b, c in mesh.triangulated():
        ax, ay, az = verts[a]
        bx, by, bz = verts[b]
        cx, cy, cz = verts[c]
        total += (
            ax * (by * cz - bz * cy)
            - ay * (bx * cz - bz * cx)
            + az * (bx * cy - by * cx)
        )
    return total / 6.0


def volume_by_material(mesh: Mesh) -> Dict[str, float]:
    """Volume in mm^3 attributable to each material region, exactly.

    Needed because a material region is *not* a closed surface -- it is a tag on
    some faces -- so `signed_volume` cannot measure one. A shotshell's case is
    the reason: brass head and plastic tube are a single `o` group with two
    materials and a nine-to-one difference in density, so weighing the group at
    one of them is out by a factor of two.

    The trick is the choice of vector field. `signed_volume` uses `F = r/3`,
    whose flux through a partial surface is the volume of the *cone from the
    origin*, not the volume of the region -- correct in total, meaningless per
    part. Use `F = (x, y, 0)/2` instead, which also has unit divergence, and the
    flux through a flat annulus perpendicular to Z is exactly zero because `F`
    has no Z component. Every material region on a lathed part is bounded by
    exactly such annuli, so the caps that would close it contribute nothing and
    each region's faces alone give its true solid volume.

    Sums to `signed_volume` for a closed mesh, which `tests/test_geometry.py`
    asserts rather than takes on trust.
    """
    out: Dict[str, float] = {}
    verts = mesh.vertices
    for face in mesh.faces:
        total = 0.0
        for i in range(1, len(face.indices) - 1):
            ax, ay, az = verts[face.indices[0]]
            bx, by, bz = verts[face.indices[i]]
            cx, cy, cz = verts[face.indices[i + 1]]
            ux, uy, uz = bx - ax, by - ay, bz - az
            vx, vy, vz = cx - ax, cy - ay, cz - az
            # Twice the area-weighted normal; only X and Y matter, since F has
            # no Z component.
            nx = uy * vz - uz * vy
            ny = uz * vx - ux * vz
            total += 0.25 * (nx * (ax + bx + cx) / 3.0 + ny * (ay + by + cy) / 3.0)
        out[face.material] = out.get(face.material, 0.0) + total
    return out


def degenerate_faces(mesh: Mesh, min_area: float = 1e-9) -> List[int]:
    """Indices of triangles with effectively zero area, e.g. at collapsed poles."""
    verts = mesh.vertices
    out: List[int] = []
    for i, (a, b, c) in enumerate(mesh.triangulated()):
        ax, ay, az = verts[a]
        bx, by, bz = verts[b]
        cx, cy, cz = verts[c]
        ux, uy, uz = bx - ax, by - ay, bz - az
        vx, vy, vz = cx - ax, cy - ay, cz - az
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        if 0.5 * math.sqrt(nx * nx + ny * ny + nz * nz) < min_area:
            out.append(i)
    return out
