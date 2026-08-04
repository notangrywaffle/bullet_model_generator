"""Load and validate the spec tables.

The `published` / `modelled` split from the TOML is preserved on the dataclasses
rather than flattened, so it stays obvious which numbers came from a standard
and which are plausible values chosen to make the model look right. When a model
looks wrong, `modelled` is where to look first.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, Optional

from ..naming import validate_slug

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # 3.9 / 3.10 backport
    import tomli as tomllib  # type: ignore[no-redef]

_HERE = os.path.dirname(os.path.abspath(__file__))
CARTRIDGES_PATH = os.path.join(_HERE, "cartridges.toml")
PRIMERS_PATH = os.path.join(_HERE, "primers.toml")
PROJECTILES_PATH = os.path.join(_HERE, "projectiles.toml")

NOSE_OGIVE = "ogive"
NOSE_HOLLOW = "hollow"
NOSE_FLAT = "flat"
NOSE_SHAPES = (NOSE_OGIVE, NOSE_HOLLOW, NOSE_FLAT)

# -- case families --------------------------------------------------------
#
# A family is really two independent choices plus a constraint, and saying so
# is what keeps the list from becoming a combinatorial mess:
#
#   head  how the extractor gets a grip -- a groove cut into a head the same
#         width as the body, or a flange standing proud of it
#   body  straight (or gently tapered) to the mouth, or necked down at a
#         shoulder
#   rim   where the rim sits relative to the base, which is what separates
#         rimless from semi-rimmed from rebated. Those three share a head
#         *shape* and differ only in a number.
#
# Spec tables still name one family, because that is the vocabulary the domain
# uses and one string is easier to read than two. The geometry branches on the
# shapes below, never on the family directly.

HEAD_GROOVED = "grooved"
HEAD_FLANGED = "flanged"

BODY_STRAIGHT = "straight"
BODY_BOTTLENECK = "bottleneck"

#: Where the rim sits relative to the base.
RIM_LEVEL = "level"      # rimless: the rim is the body, give or take a hair
RIM_PROUD = "proud"      # rimmed and semi-rimmed
RIM_REBATED = "rebated"  # narrower than the body -- 5.7x28, .50 Beowulf

#: A rimless rim is not exactly flush: 9x19 is 9.96 against a 9.93 base. This
#: is the line between "that is just how a rimless case is drawn" and "this
#: cartridge has an actual rim", and every cartridge here sits well clear of
#: it -- the largest rimless is 0.7%, the smallest semi-rim 5.5%.
RIM_TOLERANCE = 0.03

FAMILY_RIMLESS_STRAIGHT = "rimless-straight"
FAMILY_RIMLESS_BOTTLENECK = "rimless-bottleneck"
FAMILY_RIMMED = "rimmed"
FAMILY_RIMMED_BOTTLENECK = "rimmed-bottleneck"
FAMILY_SEMI_RIMMED_BOTTLENECK = "semi-rimmed-bottleneck"
FAMILY_REBATED_BOTTLENECK = "rebated-bottleneck"

#: family -> (head shape, body shape, where the rim sits)
FAMILY_SHAPES = {
    FAMILY_RIMLESS_STRAIGHT: (HEAD_GROOVED, BODY_STRAIGHT, RIM_LEVEL),
    FAMILY_RIMLESS_BOTTLENECK: (HEAD_GROOVED, BODY_BOTTLENECK, RIM_LEVEL),
    FAMILY_RIMMED: (HEAD_FLANGED, BODY_STRAIGHT, RIM_PROUD),
    FAMILY_RIMMED_BOTTLENECK: (HEAD_FLANGED, BODY_BOTTLENECK, RIM_PROUD),
    # Semi-rimmed keeps the extractor groove and adds a small rim on top of it:
    # geometrically a rimless head, with the rim standing further proud.
    FAMILY_SEMI_RIMMED_BOTTLENECK: (HEAD_GROOVED, BODY_BOTTLENECK, RIM_PROUD),
    FAMILY_REBATED_BOTTLENECK: (HEAD_GROOVED, BODY_BOTTLENECK, RIM_REBATED),
}

FAMILIES = tuple(FAMILY_SHAPES)

NO_PRIMER = "none"


class SpecError(ValueError):
    """A spec table is missing a value or contains an inconsistent one."""


@dataclass(frozen=True)
class CartridgeSpec:
    slug: str
    name: str
    family: str
    primer: str
    published: Dict[str, float] = field(default_factory=dict)
    modelled: Dict[str, float] = field(default_factory=dict)

    def value(self, key: str) -> float:
        """Fetch a dimension from either block, published taking precedence."""
        if key in self.published:
            return float(self.published[key])
        if key in self.modelled:
            return float(self.modelled[key])
        raise SpecError(f"cartridge {self.slug!r} has no dimension {key!r}")

    def get(self, key: str, default: Optional[float] = None) -> Optional[float]:
        try:
            return self.value(key)
        except SpecError:
            return default

    @property
    def has_primer(self) -> bool:
        return self.primer != NO_PRIMER

    @property
    def exposed_projectile_length(self) -> float:
        """How much projectile shows above the case mouth.

        Derived from two published values, so it is not a guess: whatever the
        projectile's total length, exactly this much of it is visible on a
        loaded round.
        """
        return self.value("overall_length") - self.value("case_length")

    @property
    def nose_length(self) -> float:
        """Ogive length, defaulting to the exposed length.

        Photographs of loaded rounds show the curve beginning at or just below
        the case mouth, with little or no bare cylinder visible. Deriving the
        nose this way rather than storing a guess keeps that true, and keeps it
        true if the published overall length is ever corrected.

        A spec may still set `projectile_nose_length` explicitly -- a wadcutter
        has no ogive at all, and some designs do show a shank above the mouth.
        """
        explicit = self.get("projectile_nose_length")
        return explicit if explicit is not None else self.exposed_projectile_length

    @property
    def head_shape(self) -> str:
        """Grooved or flanged. Branch on this, not on the family."""
        return FAMILY_SHAPES[self.family][0]

    @property
    def body_shape(self) -> str:
        """Straight or bottleneck."""
        return FAMILY_SHAPES[self.family][1]

    @property
    def rim_position(self) -> str:
        return FAMILY_SHAPES[self.family][2]

    @property
    def is_bottleneck(self) -> bool:
        return self.body_shape == BODY_BOTTLENECK

    @property
    def gripped_diameter(self) -> float:
        """The diameter the case mouth actually closes on.

        Normally the bullet itself. On a **heeled** bullet -- .22 LR and the
        other rimfires -- it is the reduced heel: the visible body of the bullet
        is as wide as the outside of the case, and only the heel goes in. Take
        the bullet diameter there and the case appears to have no wall at all.
        """
        heel = self.get("projectile_heel_diameter")
        return heel if heel is not None else self.value("bullet_diameter")

    @property
    def is_heeled(self) -> bool:
        return self.get("projectile_heel_diameter") is not None

    @property
    def mouth_wall_thickness(self) -> float:
        """Derived, not modelled: the case mouth grips the projectile.

        Wall = (neck diameter - gripped diameter) / 2, so this follows from
        published values rather than being a guess.
        """
        return (self.value("neck_diameter") - self.gripped_diameter) / 2.0


@dataclass(frozen=True)
class PrimerSpec:
    slug: str
    name: str
    published: Dict[str, float] = field(default_factory=dict)
    modelled: Dict[str, float] = field(default_factory=dict)

    def value(self, key: str) -> float:
        if key in self.published:
            return float(self.published[key])
        if key in self.modelled:
            return float(self.modelled[key])
        raise SpecError(f"primer {self.slug!r} has no dimension {key!r}")


@dataclass(frozen=True)
class ProjectileType:
    """Appearance and nose family. Dimensions come from the cartridge."""

    slug: str
    name: str
    nose: str
    body_material: str
    base_material: str
    tip_material: Optional[str] = None
    tip_fraction: float = 0.0
    cavity_depth_fraction: float = 0.0
    cavity_mouth_fraction: float = 0.0
    #: Flat noses only. A `flat` nose is a truncated cone rather than a curve,
    #: so it needs its own two numbers -- the cartridge's ogive length and
    #: meplat are derived for a pointed bullet and mean nothing here. Both are
    #: fractions: of the projectile length, and of the bullet diameter.
    nose_fraction: float = 0.0
    meplat_fraction: float = 0.0
    #: Seated so the nose is level with the case mouth, rather than to the
    #: cartridge's published overall length. True of full wadcutters, which is
    #: half of what makes them wadcutters -- a flush bullet leaves a clean hole
    #: in a paper target.
    seated_flush: bool = False
    #: Scales the cartridge's `projectile_length`. A proportion rather than a
    #: measurement, so it stays true across calibres and a new type is still a
    #: few appearance fields -- but it matters, because the cartridge's length is
    #: calibrated to the mass of *one* nominal bullet. A .38 wadcutter is 148gr
    #: against the 158gr the length was fitted to, and left unscaled it comes out
    #: a third overheavy, which the density sanity check catches immediately.
    length_fraction: float = 1.0


def _load_toml(path: str) -> dict:
    with open(path, "rb") as stream:
        return tomllib.load(stream)


def _numeric(block: dict) -> Dict[str, float]:
    return {k: float(v) for k, v in block.items() if isinstance(v, (int, float))}


def load_cartridges(path: str = CARTRIDGES_PATH) -> Dict[str, CartridgeSpec]:
    raw = _load_toml(path).get("cartridges", {})
    out: Dict[str, CartridgeSpec] = {}
    for key, block in raw.items():
        slug = validate_slug(block.get("slug", key), field=f"cartridges.{key}.slug")
        family = block.get("family")
        if family not in FAMILIES:
            raise SpecError(
                f"cartridge {slug!r} has family {family!r}, expected one of {FAMILIES}"
            )
        spec = CartridgeSpec(
            slug=slug,
            name=block.get("name", slug),
            family=family,
            primer=block.get("primer", NO_PRIMER),
            published=_numeric(block.get("published", {})),
            modelled=_numeric(block.get("modelled", {})),
        )
        _validate_cartridge(spec)
        out[slug] = spec
    if not out:
        raise SpecError(f"no cartridges found in {path}")
    return out


_REQUIRED = (
    "bullet_diameter",
    "neck_diameter",
    "base_diameter",
    "rim_diameter",
    "rim_thickness",
    "case_length",
    "overall_length",
)


def _validate_cartridge(spec: CartridgeSpec) -> None:
    for key in _REQUIRED:
        spec.value(key)  # raises if absent

    if spec.value("overall_length") <= spec.value("case_length"):
        raise SpecError(
            f"{spec.slug}: overall length must exceed case length, or the "
            f"projectile would be fully inside the case"
        )
    if spec.mouth_wall_thickness <= 0:
        what = "the bullet heel" if spec.is_heeled else "bullet diameter"
        raise SpecError(
            f"{spec.slug}: neck diameter must exceed {what}, else the case has "
            f"no wall at the mouth"
        )
    if spec.is_heeled:
        if spec.get("projectile_heel_length") is None:
            raise SpecError(
                f"{spec.slug}: a heeled bullet needs projectile_heel_length as "
                f"well as projectile_heel_diameter"
            )
        if spec.get("projectile_boat_tail_length"):
            raise SpecError(
                f"{spec.slug}: a heeled bullet has a flat base; a boat tail on "
                f"one would be a shape that does not exist"
            )
    # The family label is a claim about where the rim sits, so check it. This
    # is the only thing distinguishing rimless from semi-rimmed from rebated --
    # they share a head shape and differ by a number, so a mislabelled spec
    # would otherwise build happily and silently be the wrong cartridge.
    rim = spec.value("rim_diameter")
    base = spec.value("base_diameter")
    position = spec.rim_position
    if position == RIM_PROUD and rim <= base * (1 + RIM_TOLERANCE):
        raise SpecError(
            f"{spec.slug}: family {spec.family!r} claims a rim standing proud of "
            f"the body, but rim {rim} is not meaningfully wider than base {base}"
        )
    if position == RIM_REBATED and rim >= base:
        raise SpecError(
            f"{spec.slug}: family {spec.family!r} claims a rebated rim, but rim "
            f"{rim} is not narrower than base {base}"
        )
    if position == RIM_LEVEL and abs(rim - base) > base * RIM_TOLERANCE:
        raise SpecError(
            f"{spec.slug}: rim {rim} differs from base {base} by more than "
            f"{RIM_TOLERANCE:.0%}, so this is not a rimless case -- did you mean "
            f"a semi-rimmed or rebated family?"
        )

    if spec.head_shape == HEAD_GROOVED:
        # The groove is cut below whichever of rim and body is narrower, or
        # there is nothing for the claw to catch behind.
        groove = spec.get("groove_diameter")
        if groove is not None and groove >= min(rim, base):
            raise SpecError(
                f"{spec.slug}: extractor groove {groove} is not cut below the "
                f"narrower of rim {rim} and base {base}"
            )

    if spec.is_bottleneck:
        for key in ("shoulder_diameter", "neck_length", "shoulder_half_angle_deg"):
            spec.value(key)
        if spec.value("shoulder_diameter") <= spec.value("neck_diameter"):
            raise SpecError(f"{spec.slug}: shoulder must be wider than the neck")

    # The interior has to fit inside the case.
    head_stack = spec.value("web_thickness")
    if head_stack >= spec.value("case_length"):
        raise SpecError(f"{spec.slug}: web thickness exceeds the case length")

    if spec.get("projectile_length") is not None:
        if spec.nose_length >= spec.value("projectile_length"):
            raise SpecError(
                f"{spec.slug}: nose length {spec.nose_length:.2f}mm leaves no "
                f"bearing surface in a {spec.value('projectile_length'):.2f}mm "
                f"projectile"
            )
        if spec.value("projectile_length") <= spec.exposed_projectile_length:
            raise SpecError(
                f"{spec.slug}: projectile is shorter than the "
                f"{spec.exposed_projectile_length:.2f}mm that must show above "
                f"the case mouth"
            )


def load_projectile_types(path: str = PROJECTILES_PATH) -> Dict[str, ProjectileType]:
    raw = _load_toml(path).get("types", {})
    out: Dict[str, ProjectileType] = {}
    for key, block in raw.items():
        slug = validate_slug(block.get("slug", key), field=f"types.{key}.slug")
        nose = block.get("nose")
        if nose not in NOSE_SHAPES:
            raise SpecError(
                f"projectile type {slug!r} has nose {nose!r}, expected one of "
                f"{NOSE_SHAPES}"
            )
        ptype = ProjectileType(
            slug=slug,
            name=block.get("name", slug),
            nose=nose,
            body_material=block["body_material"],
            base_material=block["base_material"],
            tip_material=block.get("tip_material"),
            tip_fraction=float(block.get("tip_fraction", 0.0)),
            cavity_depth_fraction=float(block.get("cavity_depth_fraction", 0.0)),
            cavity_mouth_fraction=float(block.get("cavity_mouth_fraction", 0.0)),
            nose_fraction=float(block.get("nose_fraction", 0.0)),
            meplat_fraction=float(block.get("meplat_fraction", 0.0)),
            seated_flush=bool(block.get("seated_flush", False)),
            length_fraction=float(block.get("length_fraction", 1.0)),
        )
        if not 0.0 < ptype.length_fraction <= 1.5:
            raise SpecError(
                f"projectile type {slug!r} has length_fraction "
                f"{ptype.length_fraction}, which is not a plausible multiple of "
                f"the cartridge's nominal projectile length"
            )
        if ptype.nose == NOSE_HOLLOW and not (
            ptype.cavity_depth_fraction and ptype.cavity_mouth_fraction
        ):
            raise SpecError(f"projectile type {slug!r} is hollow but has no cavity")
        if ptype.nose == NOSE_FLAT:
            # Required rather than defaulted: these two numbers *are* the shape.
            # A flat nose with neither would be a cone run to a point, which is
            # the one thing a wadcutter is not.
            if not (ptype.nose_fraction and ptype.meplat_fraction):
                raise SpecError(
                    f"projectile type {slug!r} has a flat nose but no "
                    f"nose_fraction and meplat_fraction; those define its shape"
                )
            if not 0.0 < ptype.meplat_fraction < 1.0:
                raise SpecError(
                    f"projectile type {slug!r} has meplat_fraction "
                    f"{ptype.meplat_fraction}, which must be between 0 and 1 -- "
                    f"it is a fraction of the bullet diameter"
                )
            if not 0.0 < ptype.nose_fraction < 1.0:
                raise SpecError(
                    f"projectile type {slug!r} has nose_fraction "
                    f"{ptype.nose_fraction}, which must be between 0 and 1 -- it "
                    f"is a fraction of the projectile length"
                )
        if ptype.tip_material and not ptype.tip_fraction:
            raise SpecError(
                f"projectile type {slug!r} names a tip material but no tip_fraction, "
                f"so the colour would never be applied"
            )
        out[slug] = ptype
    if not out:
        raise SpecError(f"no projectile types found in {path}")
    return out


def load_primers(path: str = PRIMERS_PATH) -> Dict[str, PrimerSpec]:
    raw = _load_toml(path).get("primers", {})
    out: Dict[str, PrimerSpec] = {}
    for key, block in raw.items():
        slug = validate_slug(block.get("slug", key), field=f"primers.{key}.slug")
        spec = PrimerSpec(
            slug=slug,
            name=block.get("name", slug),
            published=_numeric(block.get("published", {})),
            modelled=_numeric(block.get("modelled", {})),
        )
        for required in ("diameter", "pocket_depth", "cup_height"):
            spec.value(required)
        if spec.value("cup_height") > spec.value("pocket_depth"):
            raise SpecError(
                f"primer {slug!r}: cup is taller than its pocket, so it would "
                f"stand proud of the case head"
            )
        out[slug] = spec
    if not out:
        raise SpecError(f"no primers found in {path}")
    return out
