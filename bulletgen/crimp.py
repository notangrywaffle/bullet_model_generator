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

The shape is a shallow faceted dome rather than an attempt at real folded
material. What reads as a star crimp is a small number of flat triangular
wedges meeting at the centre, divided by creased fold lines, sitting *below* the
mouth of the tube. Modelling the actual overlapping pleats would multiply the
triangle count for detail nobody can see.

Two things about that were wrong at first and are worth keeping written down,
because both are easy to reintroduce:

* **The cap goes inside the bore, not on top of the tube.** It used to sit on
  the mouth with the hull stopping at `crimp_start`, which put the fold proud of
  the shell like a hat. On a real crimped shell the tube is the outermost thing
  and the star is recessed below its rim, so the hull now runs the full height
  (see `shotshell.hull_top`) and this fits within its inner wall.
* **The wedges have to be flat and the folds have to be creases.** A cosine
  across the petals -- which is what a genuinely faceted pyramid would give,
  since a plane sampled around a circle varies as `cos` -- reads as an organic
  wobble rather than as a star. What makes a facet look like a facet is the
  crease at its edge, so the angular profile is a rounded trapezoid: flat across
  the wedge, lifting to a bead along the fold.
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
#: A **target**, rounded to a multiple of the petal count by `segments_for`.
#:
#: It used to be a fixed number that the petal count had to divide, and that was
#: a trap rather than a constraint: eight-point crimps are real and the spec
#: table already allows them, but 18 % 8 is 2, so an eight-petal shell simply
#: could not be built at lod1. Deriving the count instead means any petal count
#: works and the fold lines still land on vertices.
#:
#: 72 at lod0 rather than the 48 this started with, because the fold is now a
#: crease rather than a broad wave and a crease needs segments to round off
#: over: at 48 a six-fold crimp had eight segments per petal, which left about
#: two for the shoulder. lod1 stays at 18 -- the shape is barely visible there
#: and the round has a triangle budget.
LOD_SEGMENTS = {0: 72, 1: 18}

#: How far the middle of a wedge sinks below its fold lines, as a fraction of
#: the crimp depth.
#:
#: Subtracted from the dome rather than added to it, so the fold lines sit at
#: full height and nothing can push the cap through the ceiling the recess
#: leaves it.
DISH = 0.50

#: How much the wedge cross-section is eased away from a straight ramp, 0 for a
#: pure triangle wave and 1 for a smoothstep.
#:
#: This is the number that decides whether the crimp reads as folded triangles
#: or as a wobble, and the reason is what the *middle* of a wedge does rather
#: than what the fold does. A ramp makes each half-wedge a plane, so adjacent
#: halves tilt away from each other and catch the light differently, which is
#: what the eye reads as a facet. A flat-topped profile -- which is what this
#: was first -- gives the wedge a constant normal across its whole width, so
#: there is no facet to see and the fold lines shade as faint scratches on what
#: is otherwise a plain dome. Keep it low.
FOLD_ROUND = 0.35

#: How far the fold lines rotate between the rim and the centre, in radians.
#:
#: Zero, and kept as a named constant rather than deleted because the reason is
#: not obvious and somebody will want to put the lean back. A real crimp is
#: pressed in one turning pass so its pleats do lean, and this was 0.85 -- some
#: fifty degrees of twist, which is most of why the old shape read as an organic
#: pinwheel rather than as a star.
#:
#: What rules it out entirely is not taste but sampling. Radial segments are
#: chosen so the fold lines land on vertices (see `segments_for`); a swirl means
#: they can only do so at one radius, and everywhere else the crest falls
#: between two of them. A broad cosine survives that -- sampled off-crest it
#: still captures most of its amplitude -- but a narrow crease does not. At
#: lod1 a six-fold crimp has three samples per petal, and with the lean none of
#: them landed on the fold: the crease lost four fifths of its depth and the
#: star quietly flattened out. Straight folds are also, for what it is worth,
#: exactly what "six triangles" means.
SWIRL = 0.0

#: How far the very centre sinks below the top of the dome, as a fraction of the
#: crimp depth. Where several folds meet there is more material than the space
#: can hold, so a real crimp puckers there rather than coming to a clean point.
DIMPLE = 0.10

#: Radial fraction over which that pucker forms.
DIMPLE_SPAN = 0.35

#: How far the fold sits below the mouth of the tube, in wall thicknesses.
#:
#: The fold is made of the wall, so the wall is the natural scale for it. The
#: point of the recess is that the rim of the tube should be the outermost thing
#: on the shell -- run a fingernail across a real crimped shell and it catches
#: on the mouth, not on the star.
RECESS_WALLS = 1.2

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


def segments_for(petals: int, lod: int) -> int:
    """Radial segments for a crimp of this many petals, at this LOD.

    Rounded to a multiple of `petals` so the fold lines land on vertices rather
    than between them -- a ridge sampled off-crest is a ridge that disappears,
    and the result would look merely a bit wrong rather than broken.
    """
    target = LOD_SEGMENTS[lod]
    return max(petals * 3, petals * round(target / petals))


def _smoothstep(edge0: float, edge1: float, value: float) -> float:
    """Hermite interpolation, zero-derivative at both ends."""
    if edge1 == edge0:
        return 0.0
    t = max(0.0, min(1.0, (value - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def _fold(t: float, theta: float, petals: int) -> float:
    """Where this point sits across its wedge: 0 at the middle, 1 on the fold.

    A rounded triangle wave. The ramp is the important half of that -- it makes
    each side of a wedge a plane, which is what gives the crimp facets to read
    instead of a single curved surface with lines scratched on it. The rounding
    is what keeps the fold an edge with a radius rather than a knife, and it
    softens the middle of the wedge too, where two planes would otherwise meet
    in a second crease nobody wants.
    """
    turns = petals * (theta + SWIRL * t) / (2.0 * math.pi)
    # Explicit floor rather than `%`, matching the convention used for the hull
    # ribs: the two behave differently on negatives and `theta` is always
    # positive here, but the habit is worth keeping.
    phase = turns - math.floor(turns)
    across = abs(2.0 * phase - 1.0)
    return across + FOLD_ROUND * (_smoothstep(0.0, 1.0, across) - across)


def _height(t: float, theta: float, petals: int) -> float:
    """Dome height at radial fraction `t` and angle `theta`, in 0..1.

    Pinned to 0 at the rim so the cap always meets the hull. The fold bead is
    faded out at both ends by the sine, which is what keeps that true -- and at
    the centre it also has to vanish, or several different heights would meet at
    one point on the axis.
    """
    dome = t ** DOME
    pucker = DIMPLE * _smoothstep(1.0 - DIMPLE_SPAN, 1.0, t)
    dish = DISH * math.sin(math.pi * t) * (1.0 - _fold(t, theta, petals))
    return max(0.0, min(1.0, dome - pucker - dish))


def build_star_crimp(
    spec: CartridgeSpec,
    lod: int,
    segments: Optional[int] = None,
    name: str = "",
) -> Mesh:
    """A closed cap folded into the mouth of a star-crimped hull.

    Sits *inside* the tube and below its rim: its outer edge is at the hull's
    inner radius and its rim band is one wall thickness tall, because the fold
    is made of the tube wall and has the tube wall's thickness.
    """
    if not spec.is_shotshell:
        raise SpecError(f"{spec.slug} is not a shotshell and has no crimp")

    petals = int(spec.get("crimp_petals", 6) or 6)
    if petals < 3:
        raise SpecError(f"{spec.slug}: a crimp needs at least three petals")

    wall = spec.value("hull_wall_thickness")
    # Inside the bore, not across the tube: the fold is the wall turned inward,
    # so it reaches as far as the wall's inner face and no further. Backed off
    # by the clearance for the same reason the underside is -- these are two
    # separate closed meshes and coincident surfaces would z-fight.
    outer_r = spec.value("hull_outer_diameter") / 2.0 - wall - CLEARANCE
    base_z = spec.value("crimp_start") + CLEARANCE
    top_z = spec.value("case_length") - RECESS_WALLS * wall

    rings = LOD_RINGS[lod]
    seg = segments if segments is not None else segments_for(petals, lod)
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
