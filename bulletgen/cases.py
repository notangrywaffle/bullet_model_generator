"""Case profiles, one builder per case family.

The traversal convention is fixed by the lathe: walk the brass cross-section so
the metal stays on the **left**. Concretely that means up the outside, in across
the mouth, down the inside wall, through the web and primer pocket, then out
across the head face to close the loop. Walking it the other way exports a case
that is inside-out, which `mesh.signed_volume` catches.

Cases are hollow, and not optionally so. The case is a standalone deliverable,
so a solid one reads as a brass slug the moment anyone looks into the mouth. The
flash hole is modelled too, which costs four points and means the fired-case
variant will look right when it arrives.
"""

from __future__ import annotations

import math
from typing import List

from .profile import DETAIL_BASE, DETAIL_HIGH, Profile, ProfilePoint
from .specs.loader import (
    FAMILY_RIMLESS_BOTTLENECK,
    FAMILY_RIMLESS_STRAIGHT,
    FAMILY_RIMMED,
    CartridgeSpec,
    PrimerSpec,
    SpecError,
)

BRASS = "brass"

#: Corner radii in mm. Small enough to read as a crisp edge, big enough to catch
#: a highlight at lod0. Dropped entirely at lod1, where corners snap back sharp.
FILLET_EDGE = 0.15
FILLET_GROOVE = 0.20
FILLET_SHOULDER = 0.30


def _pt(r: float, z: float, *, fillet: float = 0.0, detail: int = DETAIL_BASE) -> ProfilePoint:
    return ProfilePoint(r=r, z=z, fillet=fillet, detail=detail)


def _outer_head(spec: CartridgeSpec) -> List[ProfilePoint]:
    """From the head-face rim up to where the case body proper begins.

    Rimmed cases step down from a flange; rimless cases have an extractor groove
    cut into an otherwise full-diameter head.
    """
    rim_r = spec.value("rim_diameter") / 2.0
    base_r = spec.value("base_diameter") / 2.0
    rim_t = spec.value("rim_thickness")

    if spec.family == FAMILY_RIMMED:
        # A flange: full rim diameter for the rim thickness, then a step in to
        # the body. No extractor groove -- the rim is what the extractor grips.
        return [
            _pt(rim_r, 0.0, fillet=FILLET_EDGE),
            _pt(rim_r, rim_t, fillet=FILLET_EDGE),
            _pt(base_r, rim_t, fillet=FILLET_EDGE),
        ]

    groove_r = spec.value("groove_diameter") / 2.0
    groove_start = spec.value("groove_start")
    groove_end = spec.value("groove_end")
    if not 0 < groove_start < groove_end:
        raise SpecError(f"{spec.slug}: extractor groove bounds are out of order")

    return [
        _pt(rim_r, 0.0, fillet=FILLET_EDGE),
        _pt(rim_r, groove_start, fillet=FILLET_GROOVE),
        _pt(groove_r, groove_start + FILLET_GROOVE, fillet=FILLET_GROOVE),
        _pt(groove_r, groove_end - FILLET_GROOVE, fillet=FILLET_GROOVE),
        _pt(base_r, groove_end, fillet=FILLET_GROOVE),
    ]


def _outer_body(spec: CartridgeSpec) -> List[ProfilePoint]:
    """From the top of the head section to the case mouth, outer surface."""
    base_r = spec.value("base_diameter") / 2.0
    neck_r = spec.value("neck_diameter") / 2.0
    case_length = spec.value("case_length")
    body_start = (
        spec.value("rim_thickness")
        if spec.family == FAMILY_RIMMED
        else spec.value("groove_end")
    )

    if spec.family in (FAMILY_RIMMED, FAMILY_RIMLESS_STRAIGHT):
        # Straight or gently tapered wall: a single run to the mouth. 9x19 is
        # tapered (base 9.93 -> neck 9.65); .38 Special is parallel.
        return [_pt(neck_r, case_length)]

    if spec.family != FAMILY_RIMLESS_BOTTLENECK:
        raise SpecError(f"{spec.slug}: unhandled case family {spec.family!r}")

    shoulder_r = spec.value("shoulder_diameter") / 2.0
    neck_length = spec.value("neck_length")
    half_angle = math.radians(spec.value("shoulder_half_angle_deg"))

    neck_start = case_length - neck_length
    # The shoulder cone's axial length follows from its radial drop and angle,
    # so the published angle and diameters stay consistent by construction.
    shoulder_axial = (shoulder_r - neck_r) / math.tan(half_angle)
    shoulder_start = neck_start - shoulder_axial
    if shoulder_start <= body_start:
        raise SpecError(
            f"{spec.slug}: shoulder starts at {shoulder_start:.2f}mm, at or below "
            f"the end of the head section ({body_start:.2f}mm)"
        )

    return [
        _pt(shoulder_r, shoulder_start, fillet=FILLET_SHOULDER),
        _pt(neck_r, neck_start, fillet=FILLET_SHOULDER),
        _pt(neck_r, case_length),
    ]


def _interior(spec: CartridgeSpec, cavity_z: float) -> List[ProfilePoint]:
    """Inner wall, from the case mouth downward to the cavity floor.

    Wall thickness interpolates from `wall_thickness_base` at the web to the
    derived mouth wall at the case mouth, so the interior follows the exterior
    without needing a separate set of published dimensions.
    """
    case_length = spec.value("case_length")
    base_r = spec.value("base_diameter") / 2.0
    bullet_r = spec.value("bullet_diameter") / 2.0
    wall_base = spec.value("wall_thickness_base")
    cavity_base_r = base_r - wall_base

    if spec.family == FAMILY_RIMLESS_BOTTLENECK:
        shoulder_r = spec.value("shoulder_diameter") / 2.0
        neck_r = spec.value("neck_diameter") / 2.0
        neck_length = spec.value("neck_length")
        half_angle = math.radians(spec.value("shoulder_half_angle_deg"))
        neck_start = case_length - neck_length
        shoulder_start = neck_start - (shoulder_r - neck_r) / math.tan(half_angle)

        # Wall thins through the shoulder; interpolate between the two known ends.
        span = case_length - cavity_z
        wall_at_shoulder = wall_base + (spec.mouth_wall_thickness - wall_base) * (
            (shoulder_start - cavity_z) / span
        )
        # These are DETAIL_BASE deliberately. The interior neck and shoulder are
        # structural, not decoration: dropping them at lod1 replaces the cavity
        # with a plain cone, which shrinks the powder space and leaves the case
        # noticeably heavier than the high-poly version. Only fillets are
        # DETAIL_HIGH.
        inner = [
            _pt(bullet_r, case_length),
            _pt(bullet_r, neck_start, fillet=FILLET_SHOULDER),
            _pt(shoulder_r - wall_at_shoulder, shoulder_start, fillet=FILLET_SHOULDER),
            _pt(cavity_base_r, cavity_z, fillet=FILLET_GROOVE),
        ]
    else:
        inner = [
            _pt(bullet_r, case_length),
            _pt(cavity_base_r, cavity_z, fillet=FILLET_GROOVE),
        ]
    return inner


def build_case_profile(spec: CartridgeSpec, primer: PrimerSpec) -> Profile:
    """The full closed cross-section of an unfired case."""
    case_length = spec.value("case_length")
    rim_r = spec.value("rim_diameter") / 2.0
    pocket_r = primer.value("diameter") / 2.0
    pocket_depth = primer.value("pocket_depth")
    web = spec.value("web_thickness")
    flash_r = spec.value("flash_hole_diameter") / 2.0
    cavity_z = pocket_depth + web

    if cavity_z >= case_length:
        raise SpecError(f"{spec.slug}: primer pocket and web fill the whole case")
    if flash_r >= pocket_r:
        raise SpecError(f"{spec.slug}: flash hole is wider than the primer pocket")

    points: List[ProfilePoint] = []
    points.extend(_outer_head(spec))
    points.extend(_outer_body(spec))

    # Across the case mouth, outer edge to inner edge.
    bullet_r = spec.value("bullet_diameter") / 2.0
    points.append(_pt(bullet_r, case_length, fillet=FILLET_EDGE))

    # Down the inside. The first interior point duplicates the mouth inner edge,
    # so drop it; `dedupe` would otherwise remove it later anyway.
    points.extend(_interior(spec, cavity_z)[1:])

    # Across the cavity floor, down the flash hole, out along the pocket floor,
    # down the pocket wall, then out across the head face to close.
    points.extend(
        [
            _pt(flash_r, cavity_z, fillet=FILLET_EDGE),
            _pt(flash_r, pocket_depth, fillet=FILLET_EDGE),
            _pt(pocket_r, pocket_depth, fillet=FILLET_EDGE),
            _pt(pocket_r, 0.0, fillet=FILLET_EDGE),
            # Head face runs out to the rim, closing against the first point.
            # The headstamp pass will want these faces as their own UV island;
            # they are identifiable as the faces at z == 0.
        ]
    )

    profile = Profile(points, name=f"{spec.slug}_case")
    _sanity_check(spec, profile, rim_r, case_length)
    return profile


def _sanity_check(spec: CartridgeSpec, profile: Profile, rim_r: float, case_length: float) -> None:
    """Catch a malformed profile here rather than as a puzzling mesh later."""
    zs = [p.z for p in profile.points]
    if abs(max(zs) - case_length) > 1e-6:
        raise SpecError(
            f"{spec.slug}: profile reaches {max(zs):.3f}mm but case length is "
            f"{case_length:.3f}mm"
        )
    if min(zs) < -1e-9:
        raise SpecError(f"{spec.slug}: profile dips below the head face")
    if abs(profile.max_radius - rim_r) > 1e-6:
        raise SpecError(
            f"{spec.slug}: widest profile radius is {profile.max_radius:.3f}mm, "
            f"expected the rim at {rim_r:.3f}mm"
        )
