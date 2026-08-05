"""Revolve a 2D profile into a mesh.

Winding convention: with the profile traversed so the solid interior lies to the
*left* of travel in the `(r, z)` half-plane, quads are emitted as
`(i, s) -> (i, s+1) -> (i+1, s+1) -> (i+1, s)`, which puts face normals
outward. `mesh.signed_volume` asserts this, so a profile authored the wrong way
round fails the test suite rather than quietly exporting inside-out.

Shading: normals come from the profile tangent, averaged across a point when the
two adjacent edges meet at a shallow angle and split into two rows when they do
not. Cartridges need smooth shading around the circumference but genuinely hard
edges at the rim, extractor groove and shoulder, and computing that here is more
predictable than leaving it to Blender's auto-smooth.

UVs: `u` is the angle fraction, `v` the normalised cumulative arc length along
the profile. Nothing is textured yet, but this is exactly what the headstamp
will need and generating it now avoids reopening the lathe later. Note that the
head disc falls out of this as `u = angle, v = radius`, i.e. already a polar
unwrap — but it occupies only a sliver of the global `v` range, so the headstamp
pass will want to give the head material its own UV island rather than reuse
this one.
"""

from __future__ import annotations

import math
from typing import List, Optional, Tuple

from .mesh import Face, Mesh
from .profile import DETAIL_BASE, DETAIL_HIGH, UV_BAND, UV_CAP, Profile, prepare

#: Profile corners meeting at more than this angle get split normals.
DEFAULT_SHARP_ANGLE_DEG = 30.0

#: Radii below this are treated as on-axis, where a ring collapses to a point.
POLE_EPSILON = 1e-7

#: Radial segments and fillet detail per LOD.
LOD_SETTINGS = {
    0: {"segments": 64, "fillet_segments": 3, "max_detail": DETAIL_HIGH},
    1: {"segments": 16, "fillet_segments": 0, "max_detail": DETAIL_BASE},
}


def _band_spans(uv_modes, cumulative) -> dict:
    """Where each `UV_BAND` edge sits within its own run.

    Returned as `edge -> (offset of the edge's start, edge length, run total)`,
    which is enough to place either end of the edge on a 0..1 scale along the
    band alone.

    Offsets are accumulated by walking rather than subtracted from `cumulative`,
    because the profile is a closed loop and a run may wrap past the end of it.
    Rotating which point a profile starts at must not change its UVs.
    """
    n = len(uv_modes)
    band = [i for i in range(n) if uv_modes[i] == UV_BAND]
    if not band:
        return {}

    lengths = [cumulative[i + 1] - cumulative[i] for i in range(n)]
    # Start after a non-band edge so walking forward never begins mid-run. If
    # every edge is a band there is nothing to wrap around and index 0 will do.
    first = next((i for i in range(n) if uv_modes[i] != UV_BAND), 0)

    spans, run = {}, []
    for step in range(n + 1):
        i = (first + step) % n
        if step < n and uv_modes[i] == UV_BAND:
            run.append(i)
            continue
        if run:
            total = sum(lengths[e] for e in run) or 1e-12
            offset = 0.0
            for edge in run:
                spans[edge] = (offset, lengths[edge], total)
                offset += lengths[edge]
            run = []
    return spans


def _edge_normals(points) -> List[Tuple[float, float]]:
    """Outward 2D normal of each profile edge, in `(r, z)` space.

    The edge from point i to i+1 has tangent `(dr, dz)`; rotating it by -90
    degrees gives `(dz, -dr)`, which points away from the interior given the
    left-hand traversal convention above.
    """
    n = len(points)
    out: List[Tuple[float, float]] = []
    for i in range(n):
        a, b = points[i], points[(i + 1) % n]
        dr, dz = b.r - a.r, b.z - a.z
        length = math.hypot(dr, dz)
        if length < 1e-12:
            out.append((0.0, 0.0))
        else:
            out.append((dz / length, -dr / length))
    return out


def _cap_flip(edge_normal: Tuple[float, float]) -> float:
    """Which way a polar cap's U axis has to run, from the way the cap faces.

    A texture is read from *outside* the surface. A cap facing +Z is viewed from
    +Z, where model +X appears to the right, so U can follow +X. The case head
    faces -Z and is viewed from -Z, where +X appears to the *left* -- follow +X
    there and the headstamp comes out mirrored.

    Deriving the sign from the face normal rather than hardcoding it means a cap
    at the other end of a model, such as a flat-nosed projectile, unwraps
    correctly without a second special case.
    """
    return -1.0 if edge_normal[1] < 0 else 1.0


def _arc_lengths(points) -> List[float]:
    """Cumulative arc length at each point, plus the total, for the V coordinate."""
    n = len(points)
    cumulative = [0.0]
    for i in range(n):
        a, b = points[i], points[(i + 1) % n]
        cumulative.append(cumulative[-1] + math.hypot(b.r - a.r, b.z - a.z))
    return cumulative


def revolve(
    profile: Profile,
    *,
    segments: int,
    material_default: str = "default",
    sharp_angle_deg: float = DEFAULT_SHARP_ANGLE_DEG,
    name: str = "",
) -> Mesh:
    """Revolve a closed profile around the Z axis."""
    if segments < 3:
        raise ValueError(f"need at least 3 radial segments, got {segments}")

    points = profile.points
    n = len(points)
    materials = profile.resolved_materials(material_default)
    uv_modes = profile.resolved_uv_modes()
    edge_normals = _edge_normals(points)
    cumulative = _arc_lengths(points)
    total_length = cumulative[-1]
    if total_length <= 0:
        raise ValueError(f"profile {profile.name!r} has zero length")

    # Radius that a cap unwrap maps to the edge of the texture. The widest point
    # of the profile is the rim, which is exactly the extent of the case head.
    cap_reference = profile.max_radius

    sharp_cos = math.cos(math.radians(sharp_angle_deg))

    # Build vertex rows. A smooth point contributes one row with an averaged
    # normal; a point that needs a split contributes two, one per adjacent edge.
    # `row_for[(point, edge)]` finds the right one.
    #
    # There are two independent reasons to split. A sharp corner needs separate
    # normals so the crease survives export. A change of UV mode needs separate
    # texture coordinates -- but its normals stay averaged, because that is a
    # texture seam and not a shading crease. The case head runs into the rim
    # through a fillet, so without this it would be smooth, share vertices, and
    # have nowhere to put a second set of UVs.
    spans = _band_spans(uv_modes, cumulative)

    def v_for(i: int, edge: int) -> float:
        """How far along its unwrap point `i` sits, coming in on `edge`.

        Cylindrical v runs over the whole closed profile; a band's runs over
        the band alone. A point is the start of its own edge and the end of the
        previous one, which is why the edge has to be named -- at the join
        between a band and its neighbour, the same point is at v = 1 on one
        side and somewhere else entirely on the other.
        """
        if uv_modes[edge] != UV_BAND:
            return cumulative[i] / total_length
        offset, edge_length, run_total = spans[edge]
        at_end = i != edge
        return (offset + (edge_length if at_end else 0.0)) / run_total

    rows: List[dict] = []
    row_for: dict = {}
    for i, point in enumerate(points):
        prev_edge = (i - 1) % n
        this_edge = i
        pn = edge_normals[prev_edge]
        tn = edge_normals[this_edge]
        prev_uv, this_uv = uv_modes[prev_edge], uv_modes[this_edge]

        ar, az = pn[0] + tn[0], pn[1] + tn[1]
        length = math.hypot(ar, az)
        averaged = (ar / length, az / length) if length > 1e-12 else tn

        is_sharp = (pn[0] * tn[0] + pn[1] * tn[1]) < sharp_cos
        if is_sharp or prev_uv != this_uv:
            prev_normal, this_normal = (pn, tn) if is_sharp else (averaged, averaged)
            for edge, normal, uv_mode in (
                (prev_edge, prev_normal, prev_uv),
                (this_edge, this_normal, this_uv),
            ):
                row_for[(i, edge)] = len(rows)
                rows.append(
                    {
                        "r": point.r,
                        "z": point.z,
                        "n": normal,
                        "v": v_for(i, edge),
                        "uv": uv_mode,
                        "flip": _cap_flip(edge_normals[edge]),
                    }
                )
        else:
            row_for[(i, prev_edge)] = row_for[(i, this_edge)] = len(rows)
            rows.append(
                {
                    "r": point.r,
                    "z": point.z,
                    "n": averaged,
                    "v": v_for(i, this_edge),
                    "uv": this_uv,
                    "flip": _cap_flip(edge_normals[this_edge]),
                }
            )

    # Emit vertices: segments + 1 columns, the last duplicating the first so the
    # UV seam has u = 1 rather than wrapping to 0.
    columns = segments + 1
    vertices: List[Tuple[float, float, float]] = []
    uvs: List[Tuple[float, float]] = []
    normals: List[Tuple[float, float, float]] = []
    for row in rows:
        nr, nz = row["n"]
        for s in range(columns):
            theta = 2.0 * math.pi * (s / segments)
            cos_t, sin_t = math.cos(theta), math.sin(theta)
            vertices.append((row["r"] * cos_t, row["r"] * sin_t, row["z"]))
            if row["uv"] == UV_CAP:
                # Disc mapped into the unit square, so the whole texture is
                # available to the headstamp rather than a sliver of it.
                frac = (row["r"] / cap_reference) if cap_reference > 0 else 0.0
                uvs.append(
                    (
                        0.5 + row["flip"] * frac * cos_t * 0.5,
                        0.5 + frac * sin_t * 0.5,
                    )
                )
            else:
                uvs.append((s / segments, row["v"]))
            if row["r"] < POLE_EPSILON and abs(nr) > 1e-9:
                # On-axis ring: the radial part of the normal has no meaningful
                # direction, so fall back to the axial component alone.
                normals.append((0.0, 0.0, 1.0 if nz >= 0 else -1.0))
            else:
                normals.append((nr * cos_t, nr * sin_t, nz))

    def index(row_idx: int, s: int) -> int:
        return row_idx * columns + s

    faces: List[Face] = []
    for i in range(n):
        start = row_for[(i, i)]
        end = row_for[((i + 1) % n, i)]
        r_start, r_end = rows[start]["r"], rows[end]["r"]
        if r_start < POLE_EPSILON and r_end < POLE_EPSILON:
            continue  # a run along the axis has no surface
        material = materials[i]
        for s in range(segments):
            a, b = index(start, s), index(start, s + 1)
            c, d = index(end, s + 1), index(end, s)
            if r_start < POLE_EPSILON:
                faces.append(Face((a, c, d), material))  # fan from the pole
            elif r_end < POLE_EPSILON:
                faces.append(Face((a, b, c), material))
            else:
                faces.append(Face((a, b, c, d), material))

    return Mesh(
        name=name or profile.name,
        vertices=vertices,
        uvs=uvs,
        normals=normals,
        faces=faces,
    )


def build(
    profile: Profile,
    lod: int,
    *,
    material_default: str = "default",
    name: str = "",
    segments: Optional[int] = None,
) -> Mesh:
    """Prepare a profile for `lod` and revolve it.

    LOD is two independent knobs — radial segment count and the profile detail
    filter — so there is no decimation step and the low-poly variant is
    deterministic rather than approximate.
    """
    if lod not in LOD_SETTINGS:
        raise ValueError(f"unknown lod {lod!r}, expected one of {sorted(LOD_SETTINGS)}")
    settings = LOD_SETTINGS[lod]
    prepared = prepare(
        profile,
        max_detail=settings["max_detail"],
        fillet_segments=settings["fillet_segments"],
    )
    return revolve(
        prepared,
        segments=segments if segments is not None else settings["segments"],
        material_default=material_default,
        name=name,
    )
