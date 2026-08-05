"""2D profiles that get revolved into meshes.

Nearly every part of a cartridge is a surface of revolution, so each component
is described as an ordered list of `(r, z)` points in the half-plane and then
lathed around the Z axis. Everything here is in **millimetres** — the
conversion to Blender units happens in the OBJ writer.

Two fields on each point do most of the work:

* `material` tags the faces generated *forward* of that point, which is what
  gives the jacket/lead split on a projectile and the cup/anvil split on a
  primer without any extra machinery.
* `detail` controls level of detail. `DETAIL_BASE` points survive at every LOD;
  `DETAIL_HIGH` points are dropped for the low-poly variant. Fillet arcs are
  emitted as `DETAIL_HIGH`, so poly reduction is a filter rather than a
  decimation algorithm.

Profiles are closed loops. A case runs up the outside, over the mouth rim, down
the inside wall, across the web and back to the axis, which makes it a
watertight hollow solid. That is not optional: the case is a standalone
deliverable and a solid one reads as a brass slug the moment you look into the
mouth.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Iterable, List, Optional, Sequence

DETAIL_BASE = 0
DETAIL_HIGH = 1

#: Cylindrical unwrap: u is the angle, v the distance along the profile. Right
#: for anything tubular, which is nearly all of a cartridge.
UV_CYLINDRICAL = "cylindrical"
#: Polar unwrap filling the texture square, for a flat disc viewed face-on. The
#: case head needs this: under a cylindrical unwrap it gets a sliver of v space
#: and a headstamp drawn on it would be illegible.
UV_CAP = "cap"
#: Cylindrical, but with v renormalised so this run alone fills 0..1.
#:
#: The same problem the cap has, in the other direction. Plain cylindrical v is
#: the distance around the *whole closed profile* -- which continues over the
#: mouth, down the inside wall and through the primer pocket -- so the outside
#: of a shotshell hull occupies about a quarter of it. A marking printed on that
#: quarter would be squeezed into a quarter of the texture, and how big a
#: quarter depends on the cartridge and even on which crimp it has.
#:
#: So a band measures v along itself. The run is whatever contiguous stretch of
#: the profile shares this mode, which for a hull is exactly the printed tube.
UV_BAND = "band"


@dataclass(frozen=True)
class ProfilePoint:
    """One point on the profile, in millimetres."""

    r: float
    z: float
    #: Material for faces generated forward of this point. `None` inherits the
    #: previous point's material.
    material: Optional[str] = None
    #: UV unwrap for faces generated forward of this point, same inheritance
    #: rule as `material`. A change here forces a texture seam in the lathe.
    uv_mode: Optional[str] = None
    detail: int = DETAIL_BASE
    #: Corner radius in mm, expanded into an arc by `apply_fillets`. Ignored on
    #: the first and last points of an open run and on points at r == 0.
    fillet: float = 0.0
    #: Arc segments for this corner, overriding the LOD default. `1` yields two
    #: points with a straight line between them -- that is, a chamfer rather
    #: than a radius. Which one a case shows is a manufacturing artefact of the
    #: form tool that cut it, so it is a per-corner choice, not a global one.
    fillet_segments: Optional[int] = None

    def with_(self, **kwargs) -> "ProfilePoint":
        return replace(self, **kwargs)


@dataclass
class Profile:
    """A closed loop of points to be revolved around the Z axis."""

    points: List[ProfilePoint]
    name: str = ""

    def __post_init__(self) -> None:
        if len(self.points) < 3:
            raise ValueError(
                f"profile {self.name!r} needs at least 3 points, got {len(self.points)}"
            )
        if any(p.r < 0 for p in self.points):
            raise ValueError(f"profile {self.name!r} has a negative radius")

    def __len__(self) -> int:
        return len(self.points)

    @property
    def z_bounds(self) -> tuple:
        zs = [p.z for p in self.points]
        return min(zs), max(zs)

    @property
    def max_radius(self) -> float:
        return max(p.r for p in self.points)

    def translated(self, dz: float) -> "Profile":
        return Profile([p.with_(z=p.z + dz) for p in self.points], self.name)

    def resolved_materials(self, default: str) -> List[str]:
        """Per-point material with `None` inherited from the previous point."""
        return self._resolved("material", default)

    def resolved_uv_modes(self, default: str = UV_CYLINDRICAL) -> List[str]:
        """Per-point UV mode, inherited the same way as materials."""
        return self._resolved("uv_mode", default)

    def _resolved(self, field: str, default: str) -> List[str]:
        out: List[str] = []
        current = default
        for point in self.points:
            value = getattr(point, field)
            if value is not None:
                current = value
            out.append(current)
        return out


def _corner_arc(
    prev: ProfilePoint,
    corner: ProfilePoint,
    nxt: ProfilePoint,
    radius: float,
    segments: int,
) -> List[ProfilePoint]:
    """Replace `corner` with a tangent arc of `radius` between its two edges.

    Returns the arc points, or `[corner]` unchanged when the geometry cannot
    take a fillet of that size (collinear edges, or edges too short).
    """
    ax, ay = prev.r - corner.r, prev.z - corner.z
    bx, by = nxt.r - corner.r, nxt.z - corner.z
    a_len = math.hypot(ax, ay)
    b_len = math.hypot(bx, by)
    if a_len < 1e-9 or b_len < 1e-9:
        return [corner]

    ax, ay = ax / a_len, ay / a_len
    bx, by = bx / b_len, by / b_len

    cos_theta = max(-1.0, min(1.0, ax * bx + ay * by))
    theta = math.acos(cos_theta)
    # Collinear or doubled back: nothing sensible to round.
    if theta < 1e-6 or abs(math.pi - theta) < 1e-6:
        return [corner]

    # Distance from the corner to each tangent point.
    tangent = radius / math.tan(theta / 2.0)
    if tangent > a_len * 0.5 or tangent > b_len * 0.5:
        # Would eat more than half of an adjacent edge; leave the corner sharp
        # rather than producing self-intersecting geometry.
        return [corner]

    start = (corner.r + ax * tangent, corner.z + ay * tangent)
    end = (corner.r + bx * tangent, corner.z + by * tangent)

    # Centre lies along the angle bisector, at radius / sin(theta/2).
    bis_x, bis_y = ax + bx, ay + by
    bis_len = math.hypot(bis_x, bis_y)
    if bis_len < 1e-9:
        return [corner]
    bis_x, bis_y = bis_x / bis_len, bis_y / bis_len
    centre_dist = radius / math.sin(theta / 2.0)
    cx = corner.r + bis_x * centre_dist
    cy = corner.z + bis_y * centre_dist

    a0 = math.atan2(start[1] - cy, start[0] - cx)
    a1 = math.atan2(end[1] - cy, end[0] - cx)
    # Take the short way round.
    sweep = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi

    out: List[ProfilePoint] = []
    for i in range(segments + 1):
        t = a0 + sweep * (i / segments)
        out.append(
            corner.with_(
                r=max(0.0, cx + radius * math.cos(t)),
                z=cy + radius * math.sin(t),
                detail=DETAIL_HIGH,
                fillet=0.0,
            )
        )
    # The first arc point carries the corner's material change; the rest inherit.
    return [out[0]] + [p.with_(material=None) for p in out[1:]]


def apply_fillets(profile: Profile, segments: int = 3) -> Profile:
    """Expand each point's `fillet` radius into an arc.

    Arc points are `DETAIL_HIGH`, so the low-poly filter drops them and the
    corner snaps back to sharp. `segments <= 0` disables filleting entirely.
    """
    if segments <= 0:
        return Profile(list(profile.points), profile.name)

    pts = profile.points
    n = len(pts)
    out: List[ProfilePoint] = []
    for i, point in enumerate(pts):
        if point.fillet <= 0.0:
            out.append(point)
            continue
        # A per-corner override picks a chamfer (1 segment, so a straight cut)
        # over a radius. The LOD default still gates whether either happens.
        corner_segments = (
            point.fillet_segments if point.fillet_segments is not None else segments
        )
        if corner_segments <= 0:
            out.append(point)
            continue
        out.extend(
            _corner_arc(
                pts[(i - 1) % n], point, pts[(i + 1) % n], point.fillet, corner_segments
            )
        )
    return Profile(out, profile.name)


def filter_detail(profile: Profile, max_detail: int) -> Profile:
    """Drop points above `max_detail`, preserving material transitions.

    A dropped point that introduced a material change would silently move the
    boundary, so its material is pushed onto the next surviving point.
    """
    kept: List[ProfilePoint] = []
    pending: dict = {}
    for point in profile.points:
        if point.detail <= max_detail:
            carry = {
                field: value
                for field, value in pending.items()
                if getattr(point, field) is None
            }
            if carry:
                point = point.with_(**carry)
            pending = {}
            kept.append(point)
        else:
            for field in ("material", "uv_mode"):
                value = getattr(point, field)
                if value is not None:
                    pending[field] = value

    # A transition on a dropped trailing point still has to land somewhere, or
    # the loop closes with the wrong material on its last face.
    if pending and kept:
        kept[0] = kept[0].with_(**pending)

    return Profile(kept, profile.name)


def dedupe(profile: Profile, tolerance: float = 1e-6) -> Profile:
    """Remove consecutive coincident points, including across the loop join."""
    pts = profile.points
    out: List[ProfilePoint] = []
    for point in pts:
        if out and math.hypot(point.r - out[-1].r, point.z - out[-1].z) < tolerance:
            # Keep explicit material and UV transitions even when the point
            # itself is a duplicate; losing them silently moves a boundary.
            carry = {
                field: getattr(point, field)
                for field in ("material", "uv_mode")
                if getattr(point, field) is not None
            }
            if carry:
                out[-1] = out[-1].with_(**carry)
            continue
        out.append(point)
    while (
        len(out) > 3
        and math.hypot(out[0].r - out[-1].r, out[0].z - out[-1].z) < tolerance
    ):
        out.pop()
    return Profile(out, profile.name)


def prepare(profile: Profile, *, max_detail: int, fillet_segments: int) -> Profile:
    """Full profile pre-pass: fillet, then filter by LOD, then dedupe."""
    return dedupe(filter_detail(apply_fillets(profile, fillet_segments), max_detail))


def self_intersections(profile: Profile) -> List[tuple]:
    """Pairs of non-adjacent profile segments that cross.

    A profile that folds back through itself still lathes and still comes out
    watertight, so the usual checks pass -- but the faces on the folded stretch
    end up pointing into the solid, which reads as inverted normals on the
    model. That is how a hollow point whose cavity was wider than the nose
    opening it sits in got shipped: nothing else caught it.
    """
    points = profile.points
    n = len(points)
    out: List[tuple] = []
    for i in range(n):
        a1 = points[i]
        a2 = points[(i + 1) % n]
        for j in range(i + 1, n):
            # Adjacent segments share an endpoint by definition.
            if j == i or (j + 1) % n == i or (i + 1) % n == j:
                continue
            b1 = points[j]
            b2 = points[(j + 1) % n]
            if _segments_cross(a1, a2, b1, b2):
                out.append((i, j))
    return out


def _orientation(p, q, r) -> float:
    return (q.r - p.r) * (r.z - p.z) - (q.z - p.z) * (r.r - p.r)


def _segments_cross(a1, a2, b1, b2, tolerance: float = 1e-9) -> bool:
    d1 = _orientation(b1, b2, a1)
    d2 = _orientation(b1, b2, a2)
    d3 = _orientation(a1, a2, b1)
    d4 = _orientation(a1, a2, b2)
    # Strict crossing only: profiles legitimately touch at the axis and at
    # coincident radii, and treating those as intersections would be noise.
    if (d1 * d2 < -tolerance) and (d3 * d4 < -tolerance):
        return True
    return False


def loop(points: Iterable[ProfilePoint], name: str = "") -> Profile:
    return Profile(list(points), name)


def line(
    coords: Sequence[Sequence[float]],
    *,
    material: Optional[str] = None,
    detail: int = DETAIL_BASE,
) -> List[ProfilePoint]:
    """Shorthand for a run of plain `(r, z)` pairs sharing one material."""
    out: List[ProfilePoint] = []
    for i, (r, z) in enumerate(coords):
        out.append(
            ProfilePoint(
                r=r, z=z, material=material if i == 0 else None, detail=detail
            )
        )
    return out
