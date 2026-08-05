"""Projectile profiles.

Dimensions come from the cartridge (a 9mm FMJ and a 5.56 FMJ share nothing but a
shape family), while the projectile *type* supplies nose family, material
regions and tip colour. Adding a type is therefore a few appearance fields
rather than a new set of measurements.

The nose is a tangent ogive, which is what almost every jacketed projectile
actually is: the curve meets the bearing surface tangentially, so there is no
crease at the junction. For a nose of length `L` on a bullet of radius `R` the
ogive radius is `(R^2 + L^2) / 2R`, and the profile is

    y(x) = sqrt(rho^2 - (L - x)^2) + R - rho     for x measured from the tip.

A real projectile is not pointed to nothing -- it has a small flat, the meplat --
so the curve is truncated rather than run to a singular tip.

That is right for a spitzer and wrong for a round nose, and the difference is
not one of degree. Truncation leaves a *disc*, and on a blunt cartridge the disc
is most of the nose: the 6.5x50's meplat is 52% of calibre, so the Type 38 ball
its spec table describes as "a true round nose" came out looking like a
wadcutter. A cartridge may therefore declare `projectile_tip_diameter` instead,
which makes its nose a **spherically blunted** tangent ogive -- the curve runs
tangent into a nose sphere whose apex sits at the projectile length, so the
bullet is rounded rather than lengthened and the published overall length does
not move. See `_blunt_radius`.

Material regions come free from the profile: tagging a point switches the
material for every face generated forward of it, which is how the exposed lead
base, the soft-point lead nose and the coloured AP tip all work without any
extra machinery.
"""

from __future__ import annotations

import math
from typing import List, Optional

from .profile import DETAIL_BASE, DETAIL_HIGH, Profile, ProfilePoint
from .specs.loader import (
    NOSE_FLAT,
    NOSE_HOLLOW,
    NOSE_OGIVE,
    CartridgeSpec,
    ProjectileType,
    SpecError,
)

#: Points used to tessellate the ogive curve at lod0. The low-poly filter drops
#: all but the endpoints and a couple of structural ones.
OGIVE_POINTS = 14
OGIVE_POINTS_LOW = 4

#: Points on the spherical cap of a blunt nose, tangency point exclusive.
#:
#: Twelve rather than a handful because the cap turns through most of a right
#: angle in a very short run -- the 6.5x50's sweeps 83 degrees over 2mm, so six
#: chords would each tilt about 7 degrees and the tip would read as faceted on
#: exactly the bullets this exists to make look round. A quarter of them survive
#: the low-poly filter, so lod1 keeps a four-point dome rather than flattening
#: the tip back into the disc.
CAP_POINTS = 12


def _ogive_radius(base_r: float, nose_length: float, meplat_r: float) -> float:
    """Ogive radius that rises from `base_r` to `meplat_r` over `nose_length`.

    Solving the tangent-ogive equation for rho given the meplat gives

        rho = (Ln^2 + k^2) / 2k    where k = base_r - meplat_r

    which reduces to the familiar `(R^2 + L^2) / 2R` when the meplat is zero.
    Deriving rho this way rather than truncating a full-length ogive afterwards
    means `projectile_length` in the spec is the real overall length, not the
    length of a virtual point the bullet never reaches.
    """
    k = base_r - meplat_r
    if k <= 0:
        raise SpecError("meplat is as wide as the projectile")
    return (nose_length * nose_length + k * k) / (2.0 * k)


def _ogive_points(
    base_r: float,
    nose_length: float,
    z_start: float,
    meplat_r: float,
    material: Optional[str] = None,
) -> List[ProfilePoint]:
    """Tangent ogive from the bearing surface up to the meplat, bottom-to-top.

    A handful of points are marked `DETAIL_BASE` so the low-poly nose keeps its
    silhouette instead of collapsing to a cone.
    """
    rho = _ogive_radius(base_r, nose_length, meplat_r)
    offset = base_r - rho

    out: List[ProfilePoint] = []
    keep_every = max(1, OGIVE_POINTS // (OGIVE_POINTS_LOW - 1))
    for i in range(OGIVE_POINTS + 1):
        d = nose_length * (i / OGIVE_POINTS)  # axial distance above the ogive base
        y = math.sqrt(max(0.0, rho * rho - d * d)) + offset
        detail = DETAIL_BASE if (i % keep_every == 0 or i == OGIVE_POINTS) else DETAIL_HIGH
        out.append(
            ProfilePoint(
                r=max(0.0, y),
                z=z_start + d,
                material=material if i == 0 else None,
                detail=detail,
            )
        )
    return out


def _blunt_radius(base_r: float, nose_length: float, tip_r: float) -> float:
    """Ogive radius for a nose that ends in a tangent sphere, not a flat.

    A round nose is not a truncated ogive. Truncating leaves a disc, and on a
    blunt cartridge that disc is most of the nose -- the 6.5x50's is 52% of
    calibre, which reads as a wadcutter rather than the Type 38 round nose the
    spec table describes. What a real one is is a *spherically blunted* tangent
    ogive: the curve runs tangent into a nose sphere, so there is no edge
    anywhere on it.

    The sphere sits on the axis with its apex at `nose_length`, which is what
    keeps the published overall length unchanged -- the nose is rounded, not
    lengthened. Internal tangency between the sphere and the ogive then fixes
    rho: with the ogive centred at `(base_r - rho, 0)` and the sphere at
    `(0, nose_length - tip_r)`, the centres must lie `rho - tip_r` apart, and
    solving that for rho gives

        rho = ((L - r_s)^2 + R^2 - r_s^2) / (2 (R - r_s))

    which reduces to the familiar `(L^2 + R^2) / 2R` as the tip radius goes to
    zero -- the same expression `_ogive_radius` reaches from the other side.
    """
    if tip_r <= 0:
        raise SpecError("a blunt nose needs a positive tip radius")
    if tip_r >= base_r:
        raise SpecError("tip sphere is as wide as the projectile")
    span = nose_length - tip_r
    return (span * span + base_r * base_r - tip_r * tip_r) / (2.0 * (base_r - tip_r))


def _blunt_points(
    base_r: float,
    nose_length: float,
    z_start: float,
    tip_r: float,
    material: Optional[str] = None,
) -> List[ProfilePoint]:
    """Tangent ogive up to the tangency point, then a spherical cap to the apex.

    Ends *on the axis*, unlike `_ogive_points`, because the cap closes the nose
    itself -- there is no meplat left to run across.

    The junction is tangent by construction, so it needs no fillet: both curves
    share a normal there and the lathe's shallow-angle averaging carries the
    shading across it. `test_geometry.py` asserts the join stays under a degree,
    since a crease there would be the one visible symptom of the algebra above
    being wrong and nothing else would notice.
    """
    rho = _blunt_radius(base_r, nose_length, tip_r)
    if rho <= nose_length:
        raise SpecError("tip sphere is too large for this nose length")
    offset = base_r - rho
    # Where the two curves meet, on the line joining their centres.
    span = nose_length - tip_r
    tangent_z = rho * span / (rho - tip_r)
    # Its radius comes off the ogive rather than off the sphere: the point lies
    # on both, so one expression is enough and two would have to be kept equal.
    tangent_r = math.sqrt(max(0.0, rho * rho - tangent_z * tangent_z)) + offset

    out: List[ProfilePoint] = []
    keep_every = max(1, OGIVE_POINTS // (OGIVE_POINTS_LOW - 1))
    for i in range(OGIVE_POINTS + 1):
        d = tangent_z * (i / OGIVE_POINTS)
        y = math.sqrt(max(0.0, rho * rho - d * d)) + offset
        detail = DETAIL_BASE if (i % keep_every == 0 or i == OGIVE_POINTS) else DETAIL_HIGH
        out.append(
            ProfilePoint(
                r=max(0.0, y),
                z=z_start + d,
                material=material if i == 0 else None,
                detail=detail,
            )
        )

    # The cap, from the tangency point round to the apex on the axis. Angles are
    # measured at the sphere's centre, which sits at `nose_length - tip_r`.
    centre_z = nose_length - tip_r
    start = math.atan2(tangent_r, tangent_z - centre_z)
    keep_cap = max(1, CAP_POINTS // 4)
    for i in range(1, CAP_POINTS + 1):
        angle = start * (1.0 - i / CAP_POINTS)
        # The apex is exact rather than trigonometric: it is the constraint the
        # whole derivation exists to satisfy, so it must not drift by a rounding.
        if i == CAP_POINTS:
            r, z = 0.0, nose_length
        else:
            r = tip_r * math.sin(angle)
            z = centre_z + tip_r * math.cos(angle)
        detail = DETAIL_BASE if (i % keep_cap == 0 or i == CAP_POINTS) else DETAIL_HIGH
        out.append(ProfilePoint(r=max(0.0, r), z=z_start + z, detail=detail))
    return out


def _base_points(spec: CartridgeSpec, base_r: float, material: str) -> List[ProfilePoint]:
    """Base of the projectile: heeled, boat-tailed, or plain flat."""
    if spec.is_heeled:
        # A heeled bullet is a step, not a taper: the visible body is as wide as
        # the outside of the case and a narrower heel drops into the mouth. It
        # is what lets a .22 rimfire have a case no thicker than its bullet.
        # Walking up the outside, that is heel, step out, then bearing surface.
        heel_r = spec.value("projectile_heel_diameter") / 2.0
        heel_length = spec.value("projectile_heel_length")
        if heel_r >= base_r:
            raise SpecError(
                f"{spec.slug}: the heel is not narrower than the bullet, so "
                f"there is no step for the case mouth to close on"
            )
        return [
            ProfilePoint(heel_r, 0.0, material=material, fillet=0.06),
            ProfilePoint(heel_r, heel_length),
            ProfilePoint(base_r, heel_length),
        ]

    boat_tail = spec.get("projectile_boat_tail_length", 0.0) or 0.0
    if boat_tail <= 0:
        return [ProfilePoint(base_r, 0.0, material=material, fillet=0.10)]

    angle = math.radians(spec.get("projectile_boat_tail_angle_deg", 9.0))
    heel_r = base_r - boat_tail * math.tan(angle)
    if heel_r <= 0:
        raise SpecError(f"{spec.slug}: boat tail angle closes the base to nothing")
    return [
        ProfilePoint(heel_r, 0.0, material=material, fillet=0.10),
        ProfilePoint(base_r, boat_tail, fillet=0.10),
    ]


def _flat_points(
    base_r: float, nose_length: float, z_start: float, meplat_r: float
) -> List[ProfilePoint]:
    """A truncated cone: the wadcutter family's whole nose, in one segment.

    Straight rather than curved, and deliberately unfilleted -- the sharp
    shoulder where the cone meets the bearing surface is the defining feature of
    a semi-wadcutter, the thing that cuts a clean hole in a paper target. Round
    it off and you have drawn a round nose.

    One segment also means there is nothing for the low-poly filter to drop, so
    a wadcutter is identical at both levels of detail.
    """
    return [ProfilePoint(r=meplat_r, z=z_start + nose_length, detail=DETAIL_BASE)]


def projectile_length(spec: CartridgeSpec, ptype: ProjectileType) -> float:
    """How long this type's bullet is in this cartridge.

    The cartridge carries one nominal length, fitted to the mass of one nominal
    bullet, and a type scales it. Both the profile and the seating need the same
    answer, so neither computes it itself.
    """
    return spec.value("projectile_length") * ptype.length_fraction


def build_projectile_profile(spec: CartridgeSpec, ptype: ProjectileType) -> Profile:
    """Closed cross-section of a projectile, origin at its base."""
    base_r = spec.value("bullet_diameter") / 2.0
    length = projectile_length(spec, ptype)
    # Defaults to the exposed length, so the ogive starts at the case mouth.
    nose_length = spec.nose_length

    if ptype.nose == NOSE_FLAT:
        # The cartridge's ogive length and meplat are derived for a pointed
        # bullet: the nose length is however much sticks out of the case, which
        # for a flush-seated wadcutter is nothing at all. A flat nose carries
        # its own proportions instead.
        nose_length = length * ptype.nose_fraction
        meplat_r = base_r * ptype.meplat_fraction
    elif ptype.nose == NOSE_HOLLOW:
        # A hollow point's ogive terminates at the OUTER edge of the opening,
        # not at a small meplat: looking into the nose you see a ring of jacket
        # with a hole in it. Terminating at the FMJ meplat instead makes the
        # cavity wider than the nose it opens into, which folds the profile back
        # through itself and leaves the ring facing into the bullet.
        cavity_mouth_r = _cavity_mouth_radius(spec, ptype)
        meplat_r = cavity_mouth_r + _jacket_rim(base_r)
    else:
        meplat_r = spec.get("projectile_meplat_diameter", 0.0) / 2.0

    # A tip radius says "this nose ends in a sphere, not a flat", and only the
    # ogive family can act on it: a wadcutter's truncated cone has no ogive to
    # be tangent to, and a hollow point already terminates on the jacket ring
    # around its cavity, which is a real edge rather than a truncation.
    tip_radius = spec.get("projectile_tip_diameter")
    blunt = tip_radius is not None and ptype.nose == NOSE_OGIVE

    if nose_length >= length:
        raise SpecError(
            f"{spec.slug}: nose length {nose_length}mm leaves no bearing surface "
            f"in a {length}mm projectile"
        )
    if meplat_r >= base_r:
        raise SpecError(f"{spec.slug}: meplat is as wide as the projectile")

    shoulder_z = length - nose_length  # top of the cylindrical bearing surface

    points: List[ProfilePoint] = []
    # Up the outside: base (or boat tail), bearing surface, ogive.
    points.extend(_base_points(spec, base_r, ptype.base_material))
    points.append(ProfilePoint(base_r, shoulder_z, material=ptype.body_material))
    if ptype.nose == NOSE_FLAT:
        points.extend(_flat_points(base_r, nose_length, shoulder_z, meplat_r))
    elif blunt:
        points.extend(
            _blunt_points(base_r, nose_length, shoulder_z, tip_radius / 2.0)
        )
    else:
        points.extend(_ogive_points(base_r, nose_length, shoulder_z, meplat_r))

    tip_z = points[-1].z
    tip_r = points[-1].r

    if ptype.nose == NOSE_HOLLOW:
        points.extend(_hollow_cavity(spec, ptype, base_r, nose_length, tip_r, tip_z))
    else:
        # Across the meplat to the axis, then straight down it to the base. The
        # axial run generates no surface and the lathe skips it. A blunt nose
        # has already closed itself on the axis, so there is nothing to cross --
        # appending anyway would leave two coincident on-axis points and a
        # zero-length edge for `_edge_normals` to take a direction from.
        if tip_r > 0:
            points.append(ProfilePoint(0.0, tip_z))
        points.append(ProfilePoint(0.0, 0.0))

    profile = Profile(points, name=f"{spec.slug}_projectile_{ptype.slug}")
    _apply_tip_material(profile, ptype, length, nose_length)
    return profile


def _cavity_mouth_radius(spec: CartridgeSpec, ptype: ProjectileType) -> float:
    return spec.value("bullet_diameter") * ptype.cavity_mouth_fraction / 2.0


def _jacket_rim(base_r: float) -> float:
    """Width of jacket left standing around the cavity mouth.

    Thin, as it is on a real hollow point, but never zero -- a cavity opening
    flush with the ogive would leave a knife edge that reads as an artefact.
    """
    return max(0.15, base_r * 0.08)


def _hollow_cavity(
    spec: CartridgeSpec,
    ptype: ProjectileType,
    base_r: float,
    nose_length: float,
    tip_r: float,
    tip_z: float,
) -> List[ProfilePoint]:
    """The nose cavity of a hollow point -- still a surface of revolution.

    Entered from the outer edge of the nose opening, so the traversal continues
    to run with metal on the left: inward across the jacket rim, down the cavity
    wall, across the floor to the axis.
    """
    depth = nose_length * ptype.cavity_depth_fraction
    mouth_r = _cavity_mouth_radius(spec, ptype)
    if mouth_r >= tip_r:
        raise SpecError(
            f"{spec.slug}: hollow point cavity mouth ({mouth_r * 2:.2f}mm) is not "
            f"inside the nose opening ({tip_r * 2:.2f}mm); the profile would fold "
            f"back through itself"
        )
    floor_z = tip_z - depth
    if floor_z <= 0:
        raise SpecError(f"{spec.slug}: hollow point cavity is deeper than the bullet")

    return [
        # Inward across the jacket rim, then down the cavity wall, which tapers
        # slightly so the cavity is wider at the mouth than at the floor.
        ProfilePoint(mouth_r, tip_z, fillet=0.08),
        ProfilePoint(mouth_r * 0.55, floor_z, fillet=0.12),
        ProfilePoint(0.0, floor_z),
        ProfilePoint(0.0, 0.0),
    ]


def _apply_tip_material(
    profile: Profile, ptype: ProjectileType, length: float, nose_length: float
) -> None:
    """Recolour the forward part of the nose for soft points and coloured tips.

    Mutates in place: the first profile point above the threshold takes the tip
    material, and every face forward of it inherits.
    """
    if not ptype.tip_material or not ptype.tip_fraction:
        return
    threshold = length - nose_length * ptype.tip_fraction
    for i, point in enumerate(profile.points):
        if point.z >= threshold and point.r > 0:
            profile.points[i] = point.with_(material=ptype.tip_material)
            return
