"""Shotshell hulls.

A separate module from `cases` because a shell is a different object, not a
different set of numbers for the same one. A metallic case is one drawn piece of
brass whose walls follow the chamber; a shell is a plastic tube pressed into a
brass head, with a base wad plugging the bottom and a folded crimp closing the
top over a payload. Sharing a builder would mean a function that is two
functions with a flag.

What *is* shared is everything above the head face and below the tube: the rim,
the head step and the primer pocket are drawn exactly as a rimmed metallic case
draws them, which is why a 12-gauge still declares `family = "rimmed"` and gets
the groove styles' corner treatment for free.

The traversal law is the same as everywhere else -- material stays on the LEFT:
up the outside, in across the mouth, down the inside, out across the head face.

Two crimps ship, and the difference between them is not cosmetic:

* **Roll** is a surface of revolution. The mouth curls inward over a top wad and
  the whole thing stays in the profile, costing no new machinery. Slugs and
  flares are roll-crimped in reality, so this is not a shortcut.
* **Star** is a six-fold fold and is not a revolve at all. It is generated as a
  separate closed mesh in `crimp.py` and merged as its own group, exactly as the
  primer and the projectile already are. This is the same problem the headstamp
  has -- the defining feature of the object is the one part the lathe cannot
  make -- and it gets a different answer, because unlike a stamp a crimp does
  break the silhouette.
"""

from __future__ import annotations

from typing import List, Optional

from .cases import FILLET_EDGE, GrooveStyle, get_groove_style, sanity_check
from .materials import CASE_BODY, CASE_HEAD, HULL_BODY, HULL_PRINT
from .profile import UV_BAND, UV_CAP, UV_CYLINDRICAL, Profile, ProfilePoint
from .specs.loader import CartridgeSpec, PrimerSpec, SpecError

CRIMP_STAR = "star"
CRIMP_ROLL = "roll"
CRIMPS = (CRIMP_STAR, CRIMP_ROLL)
DEFAULT_CRIMP = CRIMP_STAR

#: Radius of the curl on a roll crimp, as a fraction of the wall thickness. A
#: rolled mouth is the tube turned over on itself, so the curl is about as wide
#: as the material is thick.
ROLL_CURL = 2.0

#: The step from the brass head out to the plastic tube gets a small fillet: on
#: a real shell the brass is crimped down onto the hull and the transition is
#: visible but soft.
FILLET_HEAD_STEP = 0.20


def get_crimp(name: Optional[str]) -> str:
    key = name or DEFAULT_CRIMP
    if key not in CRIMPS:
        raise SpecError(f"unknown crimp {key!r}; known crimps are {list(CRIMPS)}")
    return key


def hull_top(spec: CartridgeSpec, crimp: str) -> float:
    """How far up the lathed hull actually reaches.

    Both crimps now run the tube the full height of the shell, and the function
    stays because the two get there differently -- a roll crimp is part of the
    profile, while a star crimp's tube is a plain wall that a separate cap folds
    down *inside*.

    The star case used to stop at `crimp_start` and let the cap carry the top of
    the shell, which put the fold proud of the tube like a hat. A real crimp is
    the opposite way round: the mouth of the tube is the outermost thing on the
    shell and the folded star is recessed below it. So the wall goes to the top
    and `crimp.build_star_crimp` fits inside the bore.
    """
    return spec.value("case_length")


def _outer_head(spec: CartridgeSpec, style: GrooveStyle) -> List[ProfilePoint]:
    """Rim, head step, brass head wall, then the step out to the plastic tube."""
    rim_r = spec.value("rim_diameter") / 2.0
    base_r = spec.value("base_diameter") / 2.0
    hull_r = spec.value("hull_outer_diameter") / 2.0
    rim_t = spec.value("rim_thickness")
    head_h = spec.value("head_height")
    segs = style.corner_segments

    if hull_r > base_r:
        raise SpecError(
            f"{spec.slug}: the plastic hull ({hull_r * 2}mm) is wider than the "
            f"brass head ({base_r * 2}mm) it is pressed into"
        )

    return [
        # The head face rim, and the flange. A shell extracts on its rim exactly
        # as a .38 Special does.
        ProfilePoint(rim_r, 0.0, fillet=style.head_edge, fillet_segments=segs),
        ProfilePoint(rim_r, rim_t, fillet=style.rim_corner, fillet_segments=segs),
        ProfilePoint(base_r, rim_t, fillet=style.body_corner, fillet_segments=segs),
        # Up the brass, then in and up onto the tube. The material changes here,
        # so the point carries it: every face generated forward of it is hull.
        ProfilePoint(base_r, head_h, fillet=FILLET_HEAD_STEP),
        # The printed tube. `UV_BAND` gives this run its own 0..1 of texture
        # rather than the sliver of the whole closed profile it would otherwise
        # get -- see `profile.UV_BAND`. It is the surface the brand, the gauge
        # and the shot size are printed on, and the only one that needs it.
        #
        # `HULL_PRINT` rather than `HULL_BODY`, and the two must be told apart
        # here rather than downstream: a material tag applies to every face
        # forward of its point, so a single plastic name would carry the
        # marking map on over the mouth and down the whole inside of the tube.
        # `_mouth` sets it back.
        ProfilePoint(
            hull_r,
            head_h,
            material=HULL_PRINT,
            uv_mode=UV_BAND,
            fillet=FILLET_HEAD_STEP,
        ),
    ]


def _mouth(spec: CartridgeSpec, crimp: str, hull_r: float, inner_r: float):
    """Up the tube and across the mouth, in whichever way it is closed."""
    top = hull_top(spec, crimp)

    if crimp == CRIMP_STAR:
        # The tube runs to the top and ends in a flat annulus -- the visible rim
        # of a crimped shell, with the folded star recessed inside it.
        return [
            # Print stops where the fold begins, well below the mouth: the
            # crimped collar is distorted material and nobody prints on it.
            # This point exists only to end the band, which is why it carries a
            # material and a UV mode but no fillet -- there is no corner here,
            # the wall simply carries on.
            ProfilePoint(
                hull_r,
                spec.value("crimp_start"),
                material=HULL_BODY,
                uv_mode=UV_CYLINDRICAL,
            ),
            ProfilePoint(hull_r, top, fillet=FILLET_EDGE),
            ProfilePoint(inner_r, top, fillet=FILLET_EDGE),
        ]

    # Roll: the mouth turns inward over the top wad. Three points make the curl
    # read as a rolled lip rather than a chamfer -- straight up, over the top,
    # and back down inside far enough that the fold has a visible thickness.
    curl = min(
        spec.value("hull_wall_thickness") * ROLL_CURL,
        (hull_r - inner_r) * 0.9,
        (top - spec.value("crimp_start")) * 0.9,
    )
    return [
        # The band stops where the fold begins: a rolled lip is not a printed
        # surface, and letting it run on would stretch the last line of text
        # over the curl.
        ProfilePoint(
            hull_r,
            top - curl,
            material=HULL_BODY,
            uv_mode=UV_CYLINDRICAL,
            fillet=curl * 0.5,
        ),
        ProfilePoint(hull_r - curl, top, fillet=curl * 0.5),
        ProfilePoint(inner_r, top - curl, fillet=curl * 0.5),
    ]


def _interior(spec: CartridgeSpec, inner_r: float) -> List[ProfilePoint]:
    """Down the inside of the tube to the top of the base wad, then across it.

    The base wad is a plug filling the bottom of the hull, so the powder space
    has a flat floor at its top and the interior is a plain cylinder above it.
    Nothing here is visible on a loaded shell -- it exists for the same reason a
    metallic case is hollow, which is that the empty hull is a deliverable in
    its own right and a solid one reads as a slug of plastic.
    """
    wad_top = spec.value("base_wad_height")
    return [
        ProfilePoint(inner_r, wad_top, fillet=FILLET_EDGE),
    ]


def build_hull_profile(
    spec: CartridgeSpec,
    primer: Optional[PrimerSpec] = None,
    groove_style: Optional[str] = None,
    crimp: Optional[str] = None,
) -> Profile:
    """The closed cross-section of an unfired shotshell hull.

    `crimp` decides how the mouth closes and therefore how tall this is; see
    `hull_top`. The star cap that finishes a star-crimped shell is a separate
    mesh -- see `crimp.build_star_crimp`.
    """
    if not spec.is_shotshell:
        raise SpecError(f"{spec.slug} is not a shotshell")
    if primer is None:
        raise SpecError(f"{spec.slug}: a shotshell needs a primer")

    style = get_groove_style(groove_style)
    crimp = get_crimp(crimp)

    hull_r = spec.value("hull_outer_diameter") / 2.0
    wall = spec.value("hull_wall_thickness")
    inner_r = hull_r - wall
    wad_top = spec.value("base_wad_height")

    pocket_r = primer.value("diameter") / 2.0
    pocket_depth = primer.value("pocket_depth")
    flash_r = spec.value("flash_hole_diameter") / 2.0

    if pocket_depth >= wad_top:
        raise SpecError(
            f"{spec.slug}: the primer pocket ({pocket_depth}mm) reaches through "
            f"the base wad ({wad_top}mm)"
        )
    if flash_r >= pocket_r:
        raise SpecError(f"{spec.slug}: flash hole is wider than the primer pocket")
    if inner_r <= pocket_r:
        raise SpecError(f"{spec.slug}: the primer pocket is wider than the hull bore")

    points: List[ProfilePoint] = []
    points.extend(_outer_head(spec, style))
    points.extend(_mouth(spec, crimp, hull_r, inner_r))
    points.extend(_interior(spec, inner_r))

    # Across the top of the base wad, down the flash hole, out along the pocket
    # floor, then down the pocket wall to the head face -- the same run a
    # metallic centrefire case makes, because below the tube it is one.
    points.extend(
        [
            ProfilePoint(flash_r, wad_top, fillet=FILLET_EDGE),
            ProfilePoint(flash_r, pocket_depth, fillet=FILLET_EDGE),
            # Back to brass: the pocket is pressed into the head, not the wad.
            ProfilePoint(pocket_r, pocket_depth, material=CASE_BODY, fillet=FILLET_EDGE),
            ProfilePoint(
                r=pocket_r,
                z=0.0,
                material=CASE_HEAD,
                uv_mode=UV_CAP,
                fillet=FILLET_EDGE,
            ),
        ]
    )

    profile = Profile(points, name=f"{spec.slug}_case")
    sanity_check(
        spec,
        profile,
        spec.value("rim_diameter") / 2.0,
        hull_top(spec, crimp),
    )
    return profile
