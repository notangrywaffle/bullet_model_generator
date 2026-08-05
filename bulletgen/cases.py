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
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .materials import CASE_BODY, CASE_HEAD
from .profile import DETAIL_BASE, DETAIL_HIGH, UV_CAP, Profile, ProfilePoint
from .specs.loader import (
    BODY_BOTTLENECK,
    HEAD_FLANGED,
    CartridgeSpec,
    PrimerSpec,
    SpecError,
)

BRASS = CASE_BODY  # kept as a name for callers; the head is CASE_HEAD

#: Corner radii in mm. Small enough to read as a crisp edge, big enough to catch
#: a highlight at lod0. Dropped entirely at lod1, where corners snap back sharp.
FILLET_EDGE = 0.15
FILLET_SHOULDER = 0.30
#: The interior cavity floor. Not part of the groove style -- nobody sees inside
#: an unfired case, and the radius here is a drawing artefact, not a tooling one.
FILLET_CAVITY = 0.20

CHAMFER_SEGMENTS = 1  # a one-segment "arc" is a straight cut


@dataclass(frozen=True)
class GrooveStyle:
    """How the extractor groove is cut.

    The groove exists so the extractor claw can grip the case and pull it out of
    the chamber. That is what makes some of these surfaces negotiable and others
    not, and the split is worth keeping in mind before editing the numbers:

    * The **rear wall** -- the forward face of the rim, which the claw actually
      engages -- has to present a reliable ledge, so it stays at or near
      perpendicular in every style. This is the functional face.
    * The **forward wall**, where the groove ramps back out to body diameter, is
      barely constrained at all, and is where most of the real-world variety
      lives: a square step, a 45-degree chamfer, a long shallow taper.
    * The **head edge** varies too. A chamfer there helps the case slide up
      under the extractor claw when feeding.

    Standards give a tolerance envelope -- groove diameter, rim thickness -- not
    a shape. Within it the profile is essentially the shape of the form tool
    that cut it, so this is a manufacturer trait rather than a property of the
    cartridge. When manufacturer profiles land alongside headstamps, this is
    what they should drive.

    Angles are measured from perpendicular-to-the-axis, so 0 is a square face.
    """

    name: str
    #: Lean on the extractor-engaging face. Kept small everywhere by design.
    rear_angle_deg: float
    #: Ramp back out to body diameter. 0 is a square step, 60 a long taper.
    forward_angle_deg: float
    rim_corner: float
    floor_corner: float
    body_corner: float
    head_edge: float
    #: When 1, corners are cut straight (a chamfer) rather than radiused.
    corner_segments: Optional[int] = None


GROOVE_STYLES: Dict[str, GrooveStyle] = {
    # Crisp, near-square corners. Reads as older or harder-tooled brass.
    "square": GrooveStyle(
        "square",
        rear_angle_deg=0.0,
        forward_angle_deg=0.0,
        rim_corner=0.05,
        floor_corner=0.05,
        body_corner=0.05,
        head_edge=0.08,
    ),
    # Distinct flat bevels rather than radii. Common on military brass, where a
    # pronounced chamfer helps feeding in automatic weapons.
    "chamfered": GrooveStyle(
        "chamfered",
        rear_angle_deg=5.0,
        forward_angle_deg=45.0,
        rim_corner=0.10,
        floor_corner=0.10,
        body_corner=0.12,
        head_edge=0.25,
        corner_segments=CHAMFER_SEGMENTS,
    ),
    # Generously blended corners, typical of modern commercial brass.
    "radiused": GrooveStyle(
        "radiused",
        rear_angle_deg=3.0,
        forward_angle_deg=30.0,
        rim_corner=0.25,
        floor_corner=0.25,
        body_corner=0.25,
        head_edge=0.15,
    ),
    # Long shallow ramp out of the groove; seen on a lot of rifle brass.
    "tapered": GrooveStyle(
        "tapered",
        rear_angle_deg=0.0,
        forward_angle_deg=60.0,
        rim_corner=0.12,
        floor_corner=0.12,
        body_corner=0.10,
        head_edge=0.12,
    ),
}

#: Used when nothing specifies a style. Manufacturer profiles will override it.
DEFAULT_GROOVE_STYLE = "radiused"


def get_groove_style(name: Optional[str]) -> GrooveStyle:
    key = name or DEFAULT_GROOVE_STYLE
    try:
        return GROOVE_STYLES[key]
    except KeyError:
        raise SpecError(
            f"unknown groove style {key!r}; known styles are {sorted(GROOVE_STYLES)}"
        ) from None


def _pt(
    r: float,
    z: float,
    *,
    fillet: float = 0.0,
    detail: int = DETAIL_BASE,
    fillet_segments: Optional[int] = None,
) -> ProfilePoint:
    return ProfilePoint(
        r=r, z=z, fillet=fillet, detail=detail, fillet_segments=fillet_segments
    )


def _outer_head(
    spec: CartridgeSpec, style: GrooveStyle
) -> Tuple[List[ProfilePoint], float]:
    """From the head-face rim up to where the case body proper begins.

    Rimmed cases step down from a flange; rimless cases have an extractor groove
    cut into an otherwise full-diameter head; belted cases have both a groove
    and a raised band in front of it.

    Returns the points *and* the z where the body takes over. With three head
    shapes that is no longer something a caller can re-derive from one
    dimension, and two places disagreeing about where the head ends is the kind
    of bug that surfaces as a shoulder in the wrong place.
    """
    rim_r = spec.value("rim_diameter") / 2.0
    base_r = spec.value("base_diameter") / 2.0
    rim_t = spec.value("rim_thickness")
    segs = style.corner_segments

    if spec.head_shape == HEAD_FLANGED:
        # A flange: full rim diameter for the rim thickness, then a step in to
        # the body. No extractor groove -- the rim itself is what the extractor
        # (or the revolver's ejector star) grips -- so only the edge treatment
        # from the style applies.
        return [
            _pt(rim_r, 0.0, fillet=style.head_edge, fillet_segments=segs),
            _pt(rim_r, rim_t, fillet=style.rim_corner, fillet_segments=segs),
            _pt(base_r, rim_t, fillet=style.body_corner, fillet_segments=segs),
        ], rim_t

    groove_r = spec.value("groove_diameter") / 2.0
    groove_start = spec.value("groove_start")
    groove_end = spec.value("groove_end")
    if not 0 < groove_start < groove_end:
        raise SpecError(f"{spec.slug}: extractor groove bounds are out of order")
    if groove_r >= min(rim_r, base_r):
        raise SpecError(f"{spec.slug}: extractor groove is not cut below the body")

    # On a belted case the groove's forward wall climbs to the belt rather than
    # straight to the body, because the belt is what stands in front of it.
    belt_r = spec.value("belt_diameter") / 2.0 if spec.is_belted else base_r

    # Each wall's axial extent follows from its angle and its radial rise, so
    # the published groove diameter and bounds stay honoured whatever the style.
    rear_axial = (rim_r - groove_r) * math.tan(math.radians(style.rear_angle_deg))
    forward_axial = (belt_r - groove_r) * math.tan(
        math.radians(style.forward_angle_deg)
    )
    floor_start = groove_start + rear_axial
    floor_end = groove_end - forward_axial
    if floor_end <= floor_start:
        raise SpecError(
            f"{spec.slug}: groove style {style.name!r} ramps so far that the "
            f"groove floor disappears (floor would run {floor_start:.2f} to "
            f"{floor_end:.2f}mm)"
        )

    points = [
        _pt(rim_r, 0.0, fillet=style.head_edge, fillet_segments=segs),
        _pt(rim_r, groove_start, fillet=style.rim_corner, fillet_segments=segs),
        _pt(groove_r, floor_start, fillet=style.floor_corner, fillet_segments=segs),
        _pt(groove_r, floor_end, fillet=style.floor_corner, fillet_segments=segs),
        _pt(belt_r, groove_end, fillet=style.body_corner, fillet_segments=segs),
    ]
    if not spec.is_belted:
        return points, groove_end
    return points + _belt(spec, base_r, belt_r, style), _body_start(spec)


def _belt(
    spec: CartridgeSpec, base_r: float, belt_r: float, style: GrooveStyle
) -> List[ProfilePoint]:
    """The raised band, from the top of the groove's forward wall to the body.

    Two points: along the belt at full diameter, then the short step back down
    to the body. Both are `DETAIL_BASE` by default and must stay that way -- a
    belt that vanished at lod1 would change the case's *shape* rather than its
    smoothness, which is the one thing the detail filter must never do.
    """
    belt_end = spec.value("belt_end")
    step = spec.value("belt_step")
    segs = style.corner_segments
    return [
        _pt(belt_r, belt_end, fillet=style.body_corner, fillet_segments=segs),
        _pt(base_r, belt_end + step, fillet=style.body_corner, fillet_segments=segs),
    ]


def _body_start(spec: CartridgeSpec) -> float:
    """Where the head section hands off to the body."""
    if spec.head_shape == HEAD_FLANGED:
        return spec.value("rim_thickness")
    if spec.is_belted:
        return spec.value("belt_end") + spec.value("belt_step")
    return spec.value("groove_end")


def _outer_body(spec: CartridgeSpec, body_start: float) -> List[ProfilePoint]:
    """From the top of the head section to the case mouth, outer surface."""
    neck_r = spec.value("neck_diameter") / 2.0
    case_length = spec.value("case_length")

    if not spec.is_bottleneck:
        # Straight or gently tapered wall: a single run to the mouth. 9x19 is
        # tapered (base 9.93 -> neck 9.65); .38 Special is parallel.
        return [_pt(neck_r, case_length)]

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

    if spec.is_bottleneck:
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
            _pt(cavity_base_r, cavity_z, fillet=FILLET_CAVITY),
        ]
    else:
        inner = [
            _pt(bullet_r, case_length),
            _pt(cavity_base_r, cavity_z, fillet=FILLET_CAVITY),
        ]
    return inner


def build_case_profile(
    spec: CartridgeSpec,
    primer: Optional[PrimerSpec] = None,
    groove_style: Optional[str] = None,
) -> Profile:
    """The full closed cross-section of an unfired case.

    `groove_style` selects how the extractor groove is cut. It defaults to
    commercial-looking radiused brass; see `GROOVE_STYLES`.

    `primer` is `None` for rimfire, where the priming compound is spun into the
    rim itself. There is then no pocket and no flash hole: the inside of the
    case runs down to the web and stops, and the head face is a solid disc all
    the way to the axis.
    """
    style = get_groove_style(groove_style)
    case_length = spec.value("case_length")
    rim_r = spec.value("rim_diameter") / 2.0
    web = spec.value("web_thickness")

    if primer is None:
        pocket_r = 0.0
        pocket_depth = 0.0
        flash_r = 0.0
        cavity_z = web
    else:
        pocket_r = primer.value("diameter") / 2.0
        pocket_depth = primer.value("pocket_depth")
        flash_r = spec.value("flash_hole_diameter") / 2.0
        cavity_z = pocket_depth + web

    if cavity_z >= case_length:
        raise SpecError(f"{spec.slug}: primer pocket and web fill the whole case")
    if primer is not None and flash_r >= pocket_r:
        raise SpecError(f"{spec.slug}: flash hole is wider than the primer pocket")

    points: List[ProfilePoint] = []
    head, body_start = _outer_head(spec, style)
    points.extend(head)
    points.extend(_outer_body(spec, body_start))

    # Across the case mouth, outer edge to inner edge.
    bullet_r = spec.value("bullet_diameter") / 2.0
    points.append(_pt(bullet_r, case_length, fillet=FILLET_EDGE))

    # Down the inside. The first interior point duplicates the mouth inner edge,
    # so drop it; `dedupe` would otherwise remove it later anyway.
    points.extend(_interior(spec, cavity_z)[1:])

    # Across the cavity floor, down the flash hole, out along the pocket floor,
    # down the pocket wall, then out across the head face to close.
    #
    # Rimfire skips the middle three: the floor runs straight to the axis and
    # down it to the head face. The axial run generates no surface, so the lathe
    # drops it and the head comes out as a solid disc.
    if primer is None:
        points.append(_pt(0.0, cavity_z))
    else:
        points.extend(
            [
                _pt(flash_r, cavity_z, fillet=FILLET_EDGE),
                _pt(flash_r, pocket_depth, fillet=FILLET_EDGE),
                _pt(pocket_r, pocket_depth, fillet=FILLET_EDGE),
            ]
        )

    points.extend(
        [
            # The head face runs from here out to the rim, closing the loop
            # against the first point. It carries the headstamp, so it gets its
            # own material and a polar UV island filling the whole texture --
            # under the cylindrical unwrap used everywhere else it would occupy
            # a sliver of v space and the stamp would be illegible.
            ProfilePoint(
                r=pocket_r,
                z=0.0,
                material=CASE_HEAD,
                uv_mode=UV_CAP,
                # No fillet on the axis: rounding a corner at r = 0 would carry
                # the profile through negative radius and fold the head inside
                # out. Rimfire lands here with pocket_r = 0.
                fillet=FILLET_EDGE if pocket_r > 0 else 0.0,
            ),
        ]
    )

    profile = Profile(points, name=f"{spec.slug}_case")
    sanity_check(spec, profile, rim_r, case_length)
    return profile


def sanity_check(
    spec: CartridgeSpec, profile: Profile, rim_r: float, expected_top: float
) -> None:
    """Catch a malformed profile here rather than as a puzzling mesh later.

    `expected_top` is the case length for a metallic case, but a star-crimped
    shotshell hull deliberately stops short of the top of the shell and lets a
    separate cap finish it -- so the caller says how tall it should be rather
    than this assuming.
    """
    zs = [p.z for p in profile.points]
    if abs(max(zs) - expected_top) > 1e-6:
        raise SpecError(
            f"{spec.slug}: profile reaches {max(zs):.3f}mm but should top out at "
            f"{expected_top:.3f}mm"
        )
    if min(zs) < -1e-9:
        raise SpecError(f"{spec.slug}: profile dips below the head face")
    # The widest point is normally the rim, but not on a rebated case, where the
    # rim is deliberately narrower than the body -- that is what "rebated" means,
    # and it is why 5.7x28 would not build before this allowed for it. A belt
    # can win too, so the rule lives on the spec rather than being spelled out
    # here and in the two tests that check the same thing.
    widest = spec.widest_diameter / 2.0
    if abs(profile.max_radius - widest) > 1e-6:
        raise SpecError(
            f"{spec.slug}: widest profile radius is {profile.max_radius:.3f}mm, "
            f"expected {widest:.3f}mm (rim {rim_r:.3f}, base "
            f"{spec.value('base_diameter') / 2.0:.3f})"
        )
