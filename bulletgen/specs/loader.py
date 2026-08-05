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
PAYLOADS_PATH = os.path.join(_HERE, "payloads.toml")

NOSE_OGIVE = "ogive"
NOSE_HOLLOW = "hollow"
NOSE_FLAT = "flat"
NOSE_SHAPES = (NOSE_OGIVE, NOSE_HOLLOW, NOSE_FLAT)

# -- payload forms --------------------------------------------------------
#
# What a shotshell is loaded with, and specifically how its geometry is made.
# See specs/payloads.toml for why these are not projectile types.

FORM_LATHE = "lathe"      # a surface of revolution, like everything else
FORM_PELLETS = "pellets"  # N spheres: the one payload that is not a revolve
FORM_COLUMN = "column"    # a cylinder standing in for shot too fine to model
FORMS = (FORM_LATHE, FORM_PELLETS, FORM_COLUMN)

WAD_CUP = "cup"    # a shot cup, holding pellets together down the barrel
WAD_POST = "post"  # a gas seal on a post, under a slug
WAD_SEAL = "seal"  # a plain gas seal and nothing more
WADS = (WAD_CUP, WAD_POST, WAD_SEAL)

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
#: Belted magnums. The rim is not a flange: the head carries a raised band just
#: forward of the extractor groove, at rim diameter, and the case headspaces on
#: the front of it. Distinct from `proud` because the extractor groove is still
#: there and still doing the extracting -- a rimmed case has neither -- and
#: because a spec claiming this must actually carry `belt_diameter`.
RIM_BELTED = "belted"    # .300 Win Mag, .458 Win Mag, the H&H family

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
FAMILY_BELTED_STRAIGHT = "belted-straight"
FAMILY_BELTED_BOTTLENECK = "belted-bottleneck"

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
    # Belted magnums keep the extractor groove and add a raised band in front of
    # it, so like semi-rimmed they are a grooved head with something extra --
    # the difference is that the extra is a band with a length, not just a
    # bigger number for the rim.
    FAMILY_BELTED_STRAIGHT: (HEAD_GROOVED, BODY_STRAIGHT, RIM_BELTED),
    FAMILY_BELTED_BOTTLENECK: (HEAD_GROOVED, BODY_BOTTLENECK, RIM_BELTED),
}

FAMILIES = tuple(FAMILY_SHAPES)

# -- construction ---------------------------------------------------------
#
# The head/body/rim decomposition above describes a DRAWN METALLIC CASE, and it
# describes every one of them. A shotshell is not a variation on that: it is a
# plastic tube on a metal head, closed with a folded crimp over a payload that
# is not a projectile. None of the three columns has an answer for it.
#
# So construction is a fourth, orthogonal axis rather than another family. A
# 12-gauge still declares `family = "rimmed"`, which is dimensionally true --
# its rim stands 8% proud of its head -- and that keeps the head shape, the
# groove styles and the rim validation working exactly as they do for a .38
# Special. What changes is which dimensions exist and how the walls are drawn.

CONSTRUCTION_METALLIC = "metallic"
CONSTRUCTION_SHOTSHELL = "shotshell"
CONSTRUCTIONS = (CONSTRUCTION_METALLIC, CONSTRUCTION_SHOTSHELL)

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
    construction: str = CONSTRUCTION_METALLIC
    #: How a shotshell's mouth is closed, when nothing says otherwise. A star
    #: fold is right for shot and wrong for anything solid, and the standalone
    #: case model has no payload to ask -- so the cartridge carries the default
    #: and a loaded round overrides it from what it is loaded with. Validated in
    #: `shotshell.get_crimp` rather than here, to keep the loader from importing
    #: the geometry it describes.
    default_crimp: str = "star"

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
    def is_belted(self) -> bool:
        return self.rim_position == RIM_BELTED

    @property
    def is_shotshell(self) -> bool:
        """A plastic hull on a metal head, rather than a drawn brass case.

        Branch on this for anything that assumes a seated projectile: a shell
        has a payload instead, and much of what a metallic spec publishes --
        bullet and neck diameter, an overall length longer than the case --
        simply does not exist for one.
        """
        return self.construction == CONSTRUCTION_SHOTSHELL

    @property
    def widest_diameter(self) -> float:
        """The widest point of the case, which is not always its rim.

        On a rebated case it is the body (5.7x28's rim is narrower than its
        base); on a belted case it is the belt. Both the profile sanity check
        and the dimensional tests measure against this rather than assuming the
        rim wins, because a case that is widest somewhere unexpected is exactly
        the kind of thing a bounding-box test is for.
        """
        widest = max(self.value("rim_diameter"), self.value("base_diameter"))
        belt = self.get("belt_diameter")
        return max(widest, belt) if belt is not None else widest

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

    def get(self, key: str, default: Optional[float] = None) -> Optional[float]:
        """Like `value`, but for dimensions only some primers carry."""
        try:
            return self.value(key)
        except SpecError:
            return default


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
        construction = block.get("construction", CONSTRUCTION_METALLIC)
        if construction not in CONSTRUCTIONS:
            raise SpecError(
                f"cartridge {slug!r} has construction {construction!r}, expected "
                f"one of {CONSTRUCTIONS}"
            )
        spec = CartridgeSpec(
            slug=slug,
            name=block.get("name", slug),
            family=family,
            primer=block.get("primer", NO_PRIMER),
            published=_numeric(block.get("published", {})),
            modelled=_numeric(block.get("modelled", {})),
            construction=construction,
            default_crimp=block.get("crimp", "star"),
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

#: A shell has no bullet and no neck; what it has instead is a bore, a brass
#: head of some height, a base wad and a crimp. The head dimensions are shared
#: with the metallic list because a 12-gauge really does have a rim standing
#: proud of a head, and that half of the geometry is identical.
_REQUIRED_SHOTSHELL = (
    "bore_diameter",
    "base_diameter",
    "rim_diameter",
    "rim_thickness",
    "case_length",
    "overall_length",
    "head_height",
    "hull_wall_thickness",
    "base_wad_height",
    "crimp_start",
)


def _validate_belt(spec: CartridgeSpec, rim: float, base: float) -> None:
    """A belted family must actually carry a belt, and it must be a band.

    The whole reason belted is its own rim position rather than `proud` is that
    the claim carries obligations a number alone cannot: a belt has a length,
    sits forward of the extractor groove, and steps back down to the body. A
    spec that says `belted` and gives no `belt_diameter` would otherwise build a
    perfectly good rimless case and be silently the wrong cartridge, which is
    exactly the failure the family labels exist to catch.
    """
    belt = spec.get("belt_diameter")
    if belt is None:
        raise SpecError(
            f"{spec.slug}: family {spec.family!r} claims a belt, but no "
            f"belt_diameter is given"
        )
    if belt <= base * (1 + RIM_TOLERANCE):
        raise SpecError(
            f"{spec.slug}: belt {belt} is not meaningfully wider than base "
            f"{base}, so there is no band to raise"
        )
    # The rim and the belt are the same feature on these cases: the band runs
    # from the head face forward, and the extractor groove is cut into it.
    if abs(rim - belt) > belt * RIM_TOLERANCE:
        raise SpecError(
            f"{spec.slug}: rim {rim} and belt {belt} differ by more than "
            f"{RIM_TOLERANCE:.0%}; on a belted case they are one feature"
        )
    belt_end = spec.get("belt_end")
    groove_end = spec.get("groove_end")
    if belt_end is None or spec.get("belt_step") is None:
        raise SpecError(f"{spec.slug}: a belt needs both belt_end and belt_step")
    if groove_end is not None and belt_end <= groove_end:
        raise SpecError(
            f"{spec.slug}: belt ends at {belt_end}mm, at or before the extractor "
            f"groove ends at {groove_end}mm -- the belt sits forward of the groove"
        )


def _validate_shotshell(spec: CartridgeSpec) -> None:
    """The projectile-shaped invariants, restated for a hull.

    Every check here replaces one that assumes a seated bullet. The load-bearing
    difference is the overall length: on a metallic round it must EXCEED the
    case, because the projectile sticks out. A crimp does the opposite -- folding
    the mouth shut makes the shell shorter than the tube it was made from -- so
    the loaded height and the case height are the same number, and the
    uncrimped hull length is recorded separately as what the "2 3/4 inch"
    designation actually names.
    """
    for key in _REQUIRED_SHOTSHELL:
        spec.value(key)

    if spec.value("overall_length") != spec.value("case_length"):
        raise SpecError(
            f"{spec.slug}: a crimped shell has nothing protruding, so its overall "
            f"length and case length are the same measurement"
        )
    hull_length = spec.get("hull_length")
    if hull_length is not None and hull_length <= spec.value("case_length"):
        raise SpecError(
            f"{spec.slug}: hull length {hull_length}mm is not longer than the "
            f"crimped shell ({spec.value('case_length')}mm) -- crimping shortens it"
        )
    wall = spec.value("hull_wall_thickness")
    if wall * 2 >= spec.value("bore_diameter"):
        raise SpecError(f"{spec.slug}: hull walls meet in the middle")
    crimp_start = spec.value("crimp_start")
    if not spec.value("base_wad_height") < crimp_start < spec.value("case_length"):
        raise SpecError(
            f"{spec.slug}: the crimp must begin above the base wad and below the "
            f"top of the shell"
        )
    if spec.value("head_height") >= crimp_start:
        raise SpecError(f"{spec.slug}: the brass head reaches into the crimp")


def _validate_cartridge(spec: CartridgeSpec) -> None:
    if spec.is_shotshell:
        _validate_shotshell(spec)
    else:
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
    if position == RIM_BELTED:
        _validate_belt(spec, rim, base)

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

    # The interior has to fit inside the case. A shell has a base wad where a
    # metallic case has a web, and its height is checked against the crimp in
    # `_validate_shotshell` -- a tighter bound than the case length.
    if not spec.is_shotshell:
        if spec.value("web_thickness") >= spec.value("case_length"):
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

    _validate_blunt_nose(spec)


def _validate_blunt_nose(spec: "CartridgeSpec") -> None:
    """A tip radius has to describe a sphere the ogive can actually meet.

    Both bounds are singularities rather than judgement calls, which is why they
    are checked here instead of being left to the geometry to trip over.

    The first is the real one: at `tip == bullet` the expression for rho divides
    by zero. The second guards the tangency point falling on or beyond the apex,
    which needs `rho > nose_length` -- and that is very nearly free, because

        rho - L = (L - R)^2 / (2 (R - r))

    so it holds for every nose except one exactly as long as the bullet's
    radius. Worth keeping anyway, and worth writing the identity down: without
    it the bound looks like a constraint a real cartridge might trip, and
    somebody would eventually go looking for the ones that do.
    """
    tip = spec.get("projectile_tip_diameter")
    if tip is None:
        return

    base_r = spec.value("bullet_diameter") / 2.0
    tip_r = tip / 2.0
    if not 0.0 < tip_r < base_r:
        raise SpecError(
            f"{spec.slug}: tip diameter {tip:.2f}mm must be positive and "
            f"narrower than the {spec.value('bullet_diameter'):.2f}mm bullet"
        )

    nose_length = spec.nose_length
    span = nose_length - tip_r
    rho = (span * span + base_r * base_r - tip_r * tip_r) / (2.0 * (base_r - tip_r))
    if rho <= nose_length:
        raise SpecError(
            f"{spec.slug}: a {tip:.2f}mm tip sphere on a {nose_length:.2f}mm "
            f"nose gives an ogive radius of {rho:.2f}mm, which puts the "
            f"tangency point beyond the tip"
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


@dataclass(frozen=True)
class Payload:
    """What a shotshell carries. Dimensions that scale come from the shell."""

    slug: str
    name: str
    form: str
    material: str
    wad: str
    crimp: str
    nominal_grains: float
    density_g_cm3: float
    #: pellets and column
    pellet_diameter: float = 0.0
    pellet_count: int = 0
    #: lathe
    diameter_fraction: float = 0.0
    length: float = 0.0
    nose_fraction: float = 0.0
    cavity_mouth_fraction: float = 0.0
    cavity_depth_fraction: float = 0.0

    @property
    def is_hollow(self) -> bool:
        return bool(self.cavity_mouth_fraction and self.cavity_depth_fraction)


def load_payloads(path: str = PAYLOADS_PATH) -> Dict[str, Payload]:
    from ..shotshell import CRIMPS  # local: shotshell imports the loader

    raw = _load_toml(path).get("payloads", {})
    out: Dict[str, Payload] = {}
    for key, block in raw.items():
        slug = validate_slug(block.get("slug", key), field=f"payloads.{key}.slug")
        form = block.get("form")
        if form not in FORMS:
            raise SpecError(
                f"payload {slug!r} has form {form!r}, expected one of {FORMS}"
            )
        if block.get("wad") not in WADS:
            raise SpecError(
                f"payload {slug!r} has wad {block.get('wad')!r}, expected one of "
                f"{WADS}"
            )
        if block.get("crimp") not in CRIMPS:
            raise SpecError(
                f"payload {slug!r} has crimp {block.get('crimp')!r}, expected one "
                f"of {list(CRIMPS)}"
            )
        payload = Payload(
            slug=slug,
            name=block.get("name", slug),
            form=form,
            material=block["material"],
            wad=block["wad"],
            crimp=block["crimp"],
            nominal_grains=float(block["nominal_grains"]),
            density_g_cm3=float(block["density_g_cm3"]),
            pellet_diameter=float(block.get("pellet_diameter", 0.0)),
            pellet_count=int(block.get("pellet_count", 0)),
            diameter_fraction=float(block.get("diameter_fraction", 0.0)),
            length=float(block.get("length", 0.0)),
            nose_fraction=float(block.get("nose_fraction", 0.0)),
            cavity_mouth_fraction=float(block.get("cavity_mouth_fraction", 0.0)),
            cavity_depth_fraction=float(block.get("cavity_depth_fraction", 0.0)),
        )
        _validate_payload(payload)
        out[slug] = payload
    if not out:
        raise SpecError(f"no payloads found in {path}")
    return out


def _validate_payload(payload: Payload) -> None:
    """Each form needs its own fields, and only its own.

    Stated as a requirement rather than left to default, for the same reason a
    wadcutter must give its nose and meplat fractions: for these forms the
    fields *are* the shape, and a zero would silently build nothing.
    """
    if payload.form in (FORM_PELLETS, FORM_COLUMN):
        if not (payload.pellet_diameter > 0 and payload.pellet_count > 0):
            raise SpecError(
                f"payload {payload.slug!r} is {payload.form} but gives no pellet "
                f"diameter and count"
            )
    if payload.form == FORM_LATHE:
        if not (0.0 < payload.diameter_fraction <= 1.0):
            raise SpecError(
                f"payload {payload.slug!r} has diameter_fraction "
                f"{payload.diameter_fraction}, which must be a fraction of the bore"
            )
        if payload.length <= 0:
            raise SpecError(f"payload {payload.slug!r} has no length")
        if not 0.0 <= payload.nose_fraction < 1.0:
            raise SpecError(
                f"payload {payload.slug!r} has nose_fraction "
                f"{payload.nose_fraction}, which must be a fraction of its length"
            )
        if payload.is_hollow and not 0.0 < payload.cavity_mouth_fraction < 1.0:
            raise SpecError(
                f"payload {payload.slug!r} has a cavity mouth wider than itself"
            )
    if payload.nominal_grains <= 0:
        raise SpecError(f"payload {payload.slug!r} gives no nominal weight")
    # Loose shot is mostly air, so a column's density is well under lead's --
    # that is the packing fraction doing its job, not a mistake.
    if not 0.5 < payload.density_g_cm3 <= 11.4:
        raise SpecError(
            f"payload {payload.slug!r} has density {payload.density_g_cm3} g/cm3, "
            f"which is not something a payload is made of"
        )


def load_loads(
    projectiles_path: str = PROJECTILES_PATH, payloads_path: str = PAYLOADS_PATH
) -> Dict[str, object]:
    """Projectile types and shotshell payloads in one lookup, keyed by slug.

    They are different kinds of thing and live in different tables, but they
    occupy the same slot everywhere downstream: the manifest lists them per
    cartridge under one key, and the filename scheme gives them the same field.
    Which registry a slug came from is never ambiguous, because the CARTRIDGE
    decides -- a shotshell is loaded with payloads and nothing else is.

    The two key sets must stay disjoint, and that is asserted rather than
    assumed: a slug in both would resolve differently depending on the cartridge
    it was asked about, which is exactly the kind of thing that would go
    unnoticed until a 12-gauge quietly built a soft point.
    """
    types = load_projectile_types(projectiles_path)
    payloads = load_payloads(payloads_path)
    clash = set(types) & set(payloads)
    if clash:
        raise SpecError(
            f"{sorted(clash)} name both a projectile type and a shotshell "
            f"payload; the two registries share a namespace and must not collide"
        )
    merged: Dict[str, object] = dict(types)
    merged.update(payloads)
    return merged
