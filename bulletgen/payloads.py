"""What a shotshell carries, and the wad that carries it.

Three forms, and only one of them is new machinery.

`lathe` payloads -- the slug, the flare, the bean bag, the rubber baton -- are
ordinary surfaces of revolution and go through the same profile-and-revolve path
as everything else. A folded bean bag really is a short rounded cylinder inside
the hull; that it splays in flight and pancakes on impact is true and is not
what this models.

`column` is a cylinder standing in for shot too fine to draw. See payloads.toml
for the arithmetic, but briefly: birdshot is hundreds of pellets and modelling
them individually costs more triangles than the whole round is allowed.

`pellets` is the one that needs its own generator, because N spheres in a cup is
not a surface of revolution. Two things about it are worth knowing:

* **The stack is nested, not piled.** Alternate layers are rotated half a step
  and dropped until the spheres touch, which is what shot actually does and
  which is also the only way nine 8.38mm balls fit into a 2 3/4 inch hull.
* **Low-poly pellets are scaled to preserve volume.** An inscribed polyhedron
  always holds less than the sphere it approximates, and the shortfall gets
  worse fast as segments are dropped -- enough that lod1 buckshot would fail the
  5% LOD volume check on its own. Scaling the radius by the cube root of the
  deficit makes lod0 and lod1 hold the same volume by construction, and a
  slightly circumscribed low-poly ball is a better silhouette than an inscribed
  one anyway.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Tuple

from .mesh import Face, Mesh, merge, signed_volume, smooth_normals
from .lathe import build as lathe_build
from .profile import Profile, ProfilePoint
from .specs.loader import (
    FORM_COLUMN,
    FORM_LATHE,
    FORM_PELLETS,
    WAD_CUP,
    WAD_POST,
    WAD_SEAL,
    CartridgeSpec,
    Payload,
    SpecError,
)

GRAIN_G = 0.06479891

#: Gap left between the top of the payload and the start of the crimp, so the
#: fold has something to close over rather than something to close onto.
CLEARANCE = 0.50

#: The gas seal at the bottom of every wad.
WAD_BASE = 2.50

#: Shot cup wall. Thin, and it has to be: at 0.4mm three 00 pellets no longer
#: fit across a 12-gauge hull, which is a real constraint rather than a
#: modelling one -- 00 buckshot is a tight fit in a shot cup in reality too.
WAD_WALL = 0.25

#: Gap between the payload and the wad it sits in.
#:
#: Not cosmetic. The parts are separate closed meshes merged into one round, and
#: `weld_map` treats coincident vertices as one -- so a payload resting exactly
#: on the wad floor at exactly the cup's inner radius welds to it, and the
#: shared ring is then an edge with four faces on it. The watertight check
#: catches that, correctly: two solids cannot occupy the same surface. Real
#: parts have clearance, so the model has some too.
SEAT_CLEARANCE = 0.05

#: Extra room left for the volume-preserving swell on a low-poly pellet, as a
#: fraction of its radius. The compensation scales a lod1 sphere up by about 4%,
#: and without allowing for it the outermost pellets would push through the shot
#: cup at low detail and not at high.
PELLET_SWELL = 0.06

#: How far the wad's wall rises past its floor, as a fraction of the payload's
#: height. A shot cup nearly encloses its load; a slug wad only grips the skirt.
WAD_WALL_FRACTION = {WAD_CUP: 0.85, WAD_POST: 0.25, WAD_SEAL: 0.0}

WAD_MATERIAL = "polymer"

#: Sphere tessellation per LOD, as (latitude bands, longitude segments).
#:
#: lod1 is very coarse, and can afford to be: the volume compensation above
#: means a rougher ball is not a smaller one, so the only thing dropping bands
#: costs is silhouette -- on an 8mm sphere, inside a hull, at low detail.
PELLET_LOD = {0: (8, 12), 1: (3, 6)}

#: Points around a lathed payload's nose.
NOSE_POINTS = 8

#: How much of a hollow base's depth is the tapered roof rather than the
#: straight wall, as a fraction. A Foster slug's cavity is cast, so the top of
#: it comes to a soft point rather than a flat ceiling.
CAVITY_TAPER = 0.30


@dataclass(frozen=True)
class Stack:
    """Where everything sits inside the hull, measured from the head face."""

    wad_bottom: float
    wad_floor: float
    payload_bottom: float
    payload_top: float
    wall_top: float
    inner_radius: float


def hull_inner_radius(spec: CartridgeSpec) -> float:
    return spec.value("hull_outer_diameter") / 2.0 - spec.value("hull_wall_thickness")


def payload_height(spec: CartridgeSpec, payload: Payload) -> float:
    """How tall the payload stands, which depends on what kind of thing it is."""
    if payload.form == FORM_LATHE:
        return payload.length
    if payload.form == FORM_COLUMN:
        # Derived rather than declared: a shot charge is as tall as its mass
        # makes it. The density already carries the packing fraction -- loose
        # shot is about 62% lead and 38% air -- so this comes out at the height
        # the charge really stands, not the height solid lead would.
        volume_mm3 = payload.nominal_grains * GRAIN_G / payload.density_g_cm3 * 1000.0
        radius = hull_inner_radius(spec) - WAD_WALL - SEAT_CLEARANCE
        return volume_mm3 / (math.pi * radius * radius)
    layers, _, spacing = _packing(spec, payload)
    return payload.pellet_diameter + spacing * (layers - 1)


def stack(spec: CartridgeSpec, payload: Payload) -> Stack:
    """Lay the wad and payload out inside the hull, working down from the crimp.

    Top-down rather than bottom-up because the constraint that matters is at the
    top: the payload must clear the crimp. Whatever is left underneath is powder
    space, which is not modelled and does not need to be.
    """
    inner_r = hull_inner_radius(spec)
    top = spec.value("crimp_start") - CLEARANCE
    height = payload_height(spec, payload)
    bottom = top - height
    floor = bottom - SEAT_CLEARANCE
    wad_bottom = floor - WAD_BASE
    wall_top = bottom + height * WAD_WALL_FRACTION[payload.wad]

    if wad_bottom <= spec.value("base_wad_height"):
        raise SpecError(
            f"{spec.slug} loaded with {payload.slug}: the wad reaches down to "
            f"{wad_bottom:.1f}mm, at or below the base wad at "
            f"{spec.value('base_wad_height'):.1f}mm -- there is no room for powder"
        )
    return Stack(wad_bottom, floor, bottom, top, wall_top, inner_r)


# -- the wad --------------------------------------------------------------


def build_wad_profile(spec: CartridgeSpec, payload: Payload) -> Profile:
    """A gas seal, with a wall above it if the payload needs holding."""
    place = stack(spec, payload)
    outer_r = place.inner_radius
    floor = place.wad_floor

    points: List[ProfilePoint] = [
        ProfilePoint(0.0, place.wad_bottom),
        ProfilePoint(outer_r, place.wad_bottom, fillet=0.3),
    ]
    if payload.wad == WAD_SEAL:
        points.extend(
            [
                ProfilePoint(outer_r, floor, fillet=0.3),
                ProfilePoint(0.0, floor),
            ]
        )
    else:
        points.extend(
            [
                ProfilePoint(outer_r, place.wall_top, fillet=0.2),
                ProfilePoint(outer_r - WAD_WALL, place.wall_top, fillet=0.2),
                ProfilePoint(outer_r - WAD_WALL, floor, fillet=0.2),
                ProfilePoint(0.0, floor),
            ]
        )
    return Profile(points, name=f"{spec.slug}_wad_{payload.slug}")


def build_wad(spec: CartridgeSpec, payload: Payload, lod: int, segments=None) -> Mesh:
    return lathe_build(
        build_wad_profile(spec, payload),
        lod,
        material_default=WAD_MATERIAL,
        name=f"{spec.slug}_wad_{payload.slug}",
        segments=segments,
    )


# -- lathed and column payloads -------------------------------------------


def build_lathe_profile(spec: CartridgeSpec, payload: Payload) -> Profile:
    """A slug, a flare candle, a bean bag or a rubber baton.

    Origin at the payload's base, which `assembly` then translates into the
    hull. A hollow base is what makes a Foster slug fly nose-first out of a
    smooth bore, so the cavity is not detail -- take it away and the thing
    weighs three times what it should and would not work.
    """
    outer_r = hull_inner_radius(spec) * payload.diameter_fraction
    length = payload.length
    nose = length * payload.nose_fraction
    shoulder = length - nose

    points: List[ProfilePoint] = [ProfilePoint(outer_r, 0.0, fillet=0.2)]
    points.append(ProfilePoint(outer_r, shoulder))
    # Up and over the nose. A quarter-ellipse rather than a tangent ogive:
    # none of these is a bullet, and every one of them is blunt.
    for i in range(1, NOSE_POINTS + 1):
        t = i / NOSE_POINTS
        points.append(
            ProfilePoint(
                outer_r * math.sqrt(max(0.0, 1.0 - t * t)),
                shoulder + nose * t,
            )
        )
    if not payload.is_hollow:
        points.append(ProfilePoint(0.0, 0.0))
        return Profile(points, name=f"{spec.slug}_payload_{payload.slug}")

    # Down the axis into the cavity, out along its roof, down its wall, and
    # across the base annulus to close. The axial run makes no surface, so the
    # lathe drops it.
    #
    # The cavity is a CYLINDER with a tapered roof, not a cone. A cone deep
    # enough to bring a 1oz slug down to 1oz would have to run out past the
    # nose: the volume it has to remove is over half the slug, and a cone only
    # holds a third of the cylinder it fits inside.
    cavity_r = outer_r * payload.cavity_mouth_fraction
    cavity_top = length * payload.cavity_depth_fraction
    if cavity_top >= shoulder:
        raise SpecError(
            f"{payload.slug}: the cavity reaches into the nose, leaving no metal "
            f"where the mass is supposed to be"
        )
    taper = cavity_top * CAVITY_TAPER
    points.extend(
        [
            ProfilePoint(0.0, cavity_top),
            ProfilePoint(cavity_r, cavity_top - taper, fillet=0.2),
            ProfilePoint(cavity_r, 0.0, fillet=0.2),
        ]
    )
    return Profile(points, name=f"{spec.slug}_payload_{payload.slug}")


def build_column_profile(spec: CartridgeSpec, payload: Payload) -> Profile:
    """A plain cylinder of shot, as tall as its charge weight makes it."""
    radius = hull_inner_radius(spec) - WAD_WALL - SEAT_CLEARANCE
    height = payload_height(spec, payload)
    return Profile(
        [
            ProfilePoint(radius, 0.0, fillet=0.3),
            ProfilePoint(radius, height, fillet=0.3),
            ProfilePoint(0.0, height),
            ProfilePoint(0.0, 0.0),
        ],
        name=f"{spec.slug}_payload_{payload.slug}",
    )


# -- pellets --------------------------------------------------------------


def _packing(spec: CartridgeSpec, payload: Payload) -> Tuple[int, int, float]:
    """(layers, pellets per layer, vertical spacing) for a stack of shot."""
    d = payload.pellet_diameter
    count = payload.pellet_count
    available = hull_inner_radius(spec) - WAD_WALL - SEAT_CLEARANCE - d / 2.0 * (1.0 + PELLET_SWELL)
    if available <= 0:
        raise SpecError(
            f"{spec.slug}: a {d}mm pellet does not fit inside the shot cup"
        )

    # The most pellets that will sit on a ring without overlapping. A ring of k
    # needs a radius of at least d / (2 sin(pi/k)); anything less and adjacent
    # centres are closer together than the pellets are wide.
    per_layer = 1
    for k in range(2, 13):
        if d / (2.0 * math.sin(math.pi / k)) <= available:
            per_layer = k
    layers = math.ceil(count / per_layer)

    if per_layer == 1:
        return layers, 1, d

    ring_r = available
    # Alternate layers are rotated half a step, so they nest: drop each layer
    # until its pellets just touch the ones below rather than sitting on top of
    # them. This is what shot does under recoil, and for 00 buck it is the
    # difference between three layers and four.
    offset = 2.0 * ring_r * math.sin(math.pi / (2.0 * per_layer))
    spacing = math.sqrt(max(d * d - offset * offset, (d * 0.35) ** 2))
    return layers, per_layer, spacing


def _unit_sphere(rings: int, segments: int) -> Tuple[List[tuple], List[tuple], List[tuple]]:
    """A unit UV sphere, scaled so it holds the volume of the real one.

    See the module docstring: an inscribed polyhedron under-fills, badly at low
    segment counts, and uncorrected that alone would break the LOD volume check.
    """
    vertices, uvs, faces = [], [], []
    for i in range(rings + 1):
        phi = math.pi * i / rings
        for s in range(segments + 1):
            theta = 2.0 * math.pi * s / segments
            vertices.append(
                (
                    math.sin(phi) * math.cos(theta),
                    math.sin(phi) * math.sin(theta),
                    math.cos(phi),
                )
            )
            uvs.append((s / segments, 1.0 - i / rings))

    # Wound so the normals point outward, which `signed_volume` then confirms:
    # rows run north to south, so the quad goes down the near edge and back up
    # the far one. The pole rows are a ring of coincident vertices, so their
    # quads collapse to triangles and the doubled index is dropped.
    columns = segments + 1
    for i in range(rings):
        for s in range(segments):
            a = i * columns + s
            b = a + 1
            c = (i + 1) * columns + s + 1
            e = (i + 1) * columns + s
            if i == 0:
                faces.append((a, e, c))
            elif i == rings - 1:
                faces.append((a, e, b))
            else:
                faces.append((a, e, c, b))

    probe = Mesh(vertices=vertices, faces=[Face(f, "probe") for f in faces])
    volume = signed_volume(probe)
    if volume <= 0:
        raise AssertionError("unit sphere is wound inside out")
    # The volume-preserving scale. An inscribed polyhedron always under-fills,
    # and at lod1 segment counts it under-fills by a fifth -- see the module
    # docstring for why that alone would break the LOD volume check.
    scale = (4.0 / 3.0 * math.pi / volume) ** (1.0 / 3.0)
    return [tuple(c * scale for c in v) for v in vertices], uvs, faces


def build_pellets(
    spec: CartridgeSpec, payload: Payload, lod: int, name: str = ""
) -> Mesh:
    """Every pellet in the load, as one mesh of separate closed spheres.

    Merged rather than returned as a list because they are one thing to the
    game: nobody wants nine files. Merging closed shells keeps the result
    manifold, which is the same reason the assembled round can be one mesh.
    """
    layers, per_layer, spacing = _packing(spec, payload)
    place = stack(spec, payload)
    radius = payload.pellet_diameter / 2.0
    ring_r = (
        0.0
        if per_layer == 1
        else place.inner_radius
        - WAD_WALL
        - SEAT_CLEARANCE
        - radius * (1.0 + PELLET_SWELL)
    )

    rings, segments = PELLET_LOD[lod]
    unit, uvs, faces = _unit_sphere(rings, segments)

    remaining = payload.pellet_count
    shells: List[Mesh] = []
    for layer in range(layers):
        z = place.payload_bottom + radius + spacing * layer
        # Half a step of rotation per layer is what lets the stack nest.
        phase = math.pi / per_layer * (layer % 2)
        for k in range(min(per_layer, remaining)):
            theta = phase + 2.0 * math.pi * k / per_layer
            cx, cy = ring_r * math.cos(theta), ring_r * math.sin(theta)
            shells.append(
                Mesh(
                    vertices=[
                        (cx + x * radius, cy + y * radius, z + zz * radius)
                        for x, y, zz in unit
                    ],
                    uvs=list(uvs),
                    faces=[Face(f, payload.material) for f in faces],
                )
            )
        remaining -= per_layer

    out = merge(shells, name=name or f"{spec.slug}_payload_{payload.slug}")
    out.normals = smooth_normals(out)
    return out


# -- the entry point ------------------------------------------------------


def build_payload(
    spec: CartridgeSpec,
    payload: Payload,
    lod: int,
    segments: Optional[int] = None,
    name: str = "",
) -> Mesh:
    """One payload, positioned where it sits inside the hull."""
    label = name or f"{spec.slug}_payload_{payload.slug}"
    if payload.form == FORM_PELLETS:
        return build_pellets(spec, payload, lod, name=label)

    profile = (
        build_lathe_profile(spec, payload)
        if payload.form == FORM_LATHE
        else build_column_profile(spec, payload)
    )
    mesh = lathe_build(
        profile,
        lod,
        material_default=payload.material,
        name=label,
        segments=segments,
    )
    return mesh.translated(stack(spec, payload).payload_bottom, name=label)
