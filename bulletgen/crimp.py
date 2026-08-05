"""The star crimp, which is the one part of a shotshell the lathe cannot make.

Everything else in this project is a surface of revolution. A fold crimp is not:
the mouth of the hull is pleated inward in six (sometimes eight) segments that
meet at the centre, and the fold lines swirl slightly because the pleats are
pressed in one rotational pass. It has the same shape of problem as the
headstamp -- the feature that identifies the object at a glance is the feature
the revolve cannot express -- but it gets the opposite answer, because a stamp is
a tenth of a millimetre deep and never breaks the silhouette while a crimp *is*
the silhouette.

So it is generated directly as a closed mesh and merged as its own `o` group,
which is what `assembly` already does for the primer and the projectile. Two
independently closed shells merged still satisfy the watertight check -- every
edge is shared by exactly two faces -- so nothing has to be welded.

The shape is a shallow ridged dome rather than an attempt at real folded
material. At the scale this is viewed, what reads as a star crimp is the six
ridges, the swirl and the flat-ish top; modelling the actual overlapping pleats
would multiply the triangle count for detail nobody can see.
"""

from __future__ import annotations

import math
from typing import List, Optional

from .materials import HULL_BODY
from .mesh import Face, Mesh, smooth_normals
from .specs.loader import CartridgeSpec, SpecError

#: Rings between the rim and the centre, per LOD. The dome is shallow, so it
#: needs far fewer than a profile would.
LOD_RINGS = {0: 6, 1: 4}

#: Radial segments per LOD. Both are multiples of six so the fold lines land on
#: vertices rather than being averaged away between them -- a ridge sampled
#: off-crest is a ridge that disappears.
#:
#: 18 rather than the lathe's usual 16 at lod1, for two reasons: 16 does not
#: divide by six, and a 12-gon holds only 95.5% of its circle against a 48-gon's
#: 99.9%, which is a 4.4% volume drop from tessellation alone. On a thin-walled
#: lathed part that mostly cancels -- the bore shrinks with the outside -- but a
#: crimp is a solid cap and nothing cancels it.
LOD_SEGMENTS = {0: 48, 1: 18}

#: How far the ridges rise and fall either side of the dome, as a fraction of
#: the crimp depth.
RIDGE = 0.16

#: How far the fold lines rotate between the rim and the centre, in radians.
#: A real crimp is pressed in one turning pass, so the pleats lean.
SWIRL = 0.85

#: Gap between the underside of the cap and the mouth of the hull.
#:
#: The fold is made of the tube wall and in reality is continuous with it, but
#: they are separate closed meshes here and `weld_map` merges coincident
#: vertices -- so a cap sitting exactly on the mouth shares a ring with it, and
#: that ring becomes an edge with four faces on it. The watertight check is
#: right to object. Invisible at this size, and it is also why the underside is
#: a flat disc rather than an annulus: the disc covers the hole the gap opens.
CLEARANCE = 0.05

#: Exponent on the dome. Below 1 the surface rises quickly off the rim and then
#: flattens, which is what a crimped shell actually looks like end-on -- nearly
#: flat, with the fold detail concentrated near the middle.
DOME = 0.55


def _height(t: float, theta: float, petals: int) -> float:
    """Dome height at radial fraction `t` and angle `theta`, in 0..1.

    Pinned to 0 at the rim and 1 at the centre so the cap always meets the hull
    and always reaches the top of the shell. The ridge term is faded out at both
    ends by the sine, which is what keeps those two guarantees true -- and at
    the centre it also has to vanish, or six different heights would meet at one
    point on the axis.
    """
    dome = t ** DOME
    ridge = RIDGE * math.sin(math.pi * t) * math.cos(petals * (theta + SWIRL * t))
    return max(0.0, min(1.0, dome + ridge))


def build_star_crimp(
    spec: CartridgeSpec,
    lod: int,
    segments: Optional[int] = None,
    name: str = "",
) -> Mesh:
    """A closed cap covering the mouth of a star-crimped hull.

    Sits on top of the tube: its outer edge is at the hull's outer radius and
    its rim band is one wall thickness tall, because the fold is made of the
    tube wall and has the tube wall's thickness.
    """
    if not spec.is_shotshell:
        raise SpecError(f"{spec.slug} is not a shotshell and has no crimp")

    petals = int(spec.get("crimp_petals", 6) or 6)
    if petals < 3:
        raise SpecError(f"{spec.slug}: a crimp needs at least three petals")

    outer_r = spec.value("hull_outer_diameter") / 2.0
    wall = spec.value("hull_wall_thickness")
    base_z = spec.value("crimp_start") + CLEARANCE
    top_z = spec.value("case_length")

    rings = LOD_RINGS[lod]
    seg = segments if segments is not None else LOD_SEGMENTS[lod]
    if seg % petals:
        raise SpecError(
            f"{spec.slug}: {seg} radial segments do not divide into {petals} "
            f"petals, so the fold lines would fall between vertices"
        )

    rim_z = base_z + wall
    depth = top_z - rim_z
    if depth <= 0:
        raise SpecError(
            f"{spec.slug}: the crimp starts at {base_z}mm and the shell ends at "
            f"{top_z}mm, which leaves no room to fold into"
        )

    columns = seg + 1  # the last duplicates the first, so the UV seam gets u = 1
    vertices: List[tuple] = []
    uvs: List[tuple] = []

    def ring(radius_at, height_at):
        """Append one ring of vertices and return its starting index."""
        start = len(vertices)
        for s in range(columns):
            theta = 2.0 * math.pi * (s / seg)
            r = radius_at(theta)
            vertices.append((r * math.cos(theta), r * math.sin(theta), height_at(theta)))
            # Polar unwrap, the same convention the case head uses, so a crimp
            # texture would land the same way up as a headstamp.
            frac = r / outer_r if outer_r else 0.0
            uvs.append((0.5 + frac * math.cos(theta) * 0.5, 0.5 + frac * math.sin(theta) * 0.5))
        return start

    # Rings are spaced evenly in HEIGHT, not in radius. The dome's exponent is
    # below one, so its slope at the rim is vertical and a radially even
    # spacing under-samples exactly where the surface turns most -- which is
    # also where the radius is largest and so where the volume is. Evenly
    # spaced in radius, lod1 came out 13% under lod0 and six rings only got
    # that to 4%; spaced this way two rings are enough.
    steps = [(i / rings) ** (1.0 / DOME) for i in range(rings + 1)]

    # Top surface: rim outward edge in to the centre, rising to the top.
    top_rows = [
        ring(
            (lambda t: lambda theta: outer_r * (1.0 - t))(t),
            (lambda t: lambda theta: rim_z + depth * _height(t, theta, petals))(t),
        )
        for t in steps
    ]
    # Underside: a flat disc at the foot of the rim, closing the cap.
    bottom_rows = [
        ring(
            (lambda t: lambda theta: outer_r * (1.0 - t))(t),
            (lambda t: lambda theta: base_z)(t),
        )
        for t in steps
    ]

    faces: List[Face] = []

    def index(row_start, s):
        return row_start + s

    def band(lower, upper, flip=False):
        """Quads between two rings, collapsing to triangles at the axis."""
        for s in range(seg):
            a, b = index(lower, s), index(lower, s + 1)
            c, d = index(upper, s + 1), index(upper, s)
            lower_on_axis = _on_axis(vertices, [a, b])
            upper_on_axis = _on_axis(vertices, [c, d])
            if lower_on_axis and upper_on_axis:
                continue
            if upper_on_axis:
                quad = (a, b, c)
            elif lower_on_axis:
                quad = (a, c, d)
            else:
                quad = (a, b, c, d)
            faces.append(Face(tuple(reversed(quad)) if flip else quad, HULL_BODY))

    # The rim band, joining the underside's outer edge to the top's.
    band(bottom_rows[0], top_rows[0])
    for i in range(rings):
        band(top_rows[i], top_rows[i + 1])
    for i in range(rings):
        band(bottom_rows[i], bottom_rows[i + 1], flip=True)

    shell = Mesh(name=name or f"{spec.slug}_crimp", vertices=vertices, uvs=uvs, faces=faces)
    # No profile to take normals from, so they are accumulated from the faces.
    shell.normals = smooth_normals(shell)
    return shell


def _on_axis(vertices, indices, epsilon: float = 1e-9) -> bool:
    return all(
        math.hypot(vertices[i][0], vertices[i][1]) < epsilon for i in indices
    )
