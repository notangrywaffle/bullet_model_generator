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
