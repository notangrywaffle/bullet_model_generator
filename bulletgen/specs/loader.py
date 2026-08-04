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

FAMILY_RIMLESS_STRAIGHT = "rimless-straight"
FAMILY_RIMLESS_BOTTLENECK = "rimless-bottleneck"
FAMILY_RIMMED = "rimmed"
FAMILIES = (FAMILY_RIMLESS_STRAIGHT, FAMILY_RIMLESS_BOTTLENECK, FAMILY_RIMMED)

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
    def mouth_wall_thickness(self) -> float:
        """Derived, not modelled: the case mouth grips the projectile.

        Wall = (neck diameter - bullet diameter) / 2, so this follows from two
        published values rather than being a guess.
        """
        return (self.value("neck_diameter") - self.value("bullet_diameter")) / 2.0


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
        raise SpecError(
            f"{spec.slug}: neck diameter must exceed bullet diameter, else the "
            f"case has no wall at the mouth"
        )
    if spec.family == FAMILY_RIMMED:
        if spec.value("rim_diameter") <= spec.value("base_diameter"):
            raise SpecError(f"{spec.slug}: a rimmed case needs rim > base diameter")
    if spec.family == FAMILY_RIMLESS_BOTTLENECK:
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
        )
        if ptype.nose == NOSE_HOLLOW and not (
            ptype.cavity_depth_fraction and ptype.cavity_mouth_fraction
        ):
            raise SpecError(f"projectile type {slug!r} is hollow but has no cavity")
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
