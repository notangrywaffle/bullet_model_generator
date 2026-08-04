"""Primer cups.

Primers are standardised, so these are keyed by size and shared by every
cartridge that takes them -- there is no per-calibre primer model. A primer is a
drawn metal cup: closed face outward (visible, flush with the case head), open
end inward.

The cup is modelled hollow because the fired variant will need the interior, and
because an unfired primer seated in a case shows only its outer face anyway --
so the hollow costs nothing visible and buys the later work for free.
"""

from __future__ import annotations

from typing import List

from .profile import Profile, ProfilePoint
from .specs.loader import PrimerSpec, SpecError

from .materials import PRIMER_CUP

PRIMER_MATERIAL = PRIMER_CUP

FILLET_EDGE = 0.08


def build_primer_profile(spec: PrimerSpec) -> Profile:
    """Closed cross-section of a primer cup, origin at its visible face."""
    cup_r = spec.value("diameter") / 2.0
    height = spec.value("cup_height")
    wall = spec.value("cup_wall")
    dish = spec.value("face_dish")

    if wall <= dish:
        raise SpecError(
            f"primer {spec.slug!r}: face dish ({dish}mm) is at least as deep as "
            f"the cup wall ({wall}mm), so the face would be pierced"
        )
    if wall * 2 >= cup_r:
        raise SpecError(f"primer {spec.slug!r}: wall thickness leaves no cavity")

    points: List[ProfilePoint] = [
        # Up the outside.
        ProfilePoint(cup_r, 0.0, fillet=FILLET_EDGE),
        ProfilePoint(cup_r, height, fillet=FILLET_EDGE),
        # Across the open rim and down the inside.
        ProfilePoint(cup_r - wall, height, fillet=FILLET_EDGE),
        ProfilePoint(cup_r - wall, wall, fillet=FILLET_EDGE),
        # Interior floor in to the axis, then out across the slightly dished
        # visible face, closing back to the first point.
        ProfilePoint(0.0, wall),
        ProfilePoint(0.0, dish),
    ]
    return Profile(points, name=f"primer_{spec.slug}")
