"""Variants: what one manufacturer's ammunition looks like.

Groove style, case finish and headstamp are all things a manufacturer decides,
so binding them into a single named variant is what makes the customisation
tool coherent rather than a pile of unrelated sliders. It is also what lets the
delivery set be keyed by manufacturer while the preview set is keyed by groove
style alone -- the browser applies stamp and finish live, so only the geometry
needs prebuilding.

Variants live in `manifest.toml` rather than in `bulletgen/specs/`, because they
are project configuration -- which ammunition this game wants -- not reference
data about how cartridges are dimensioned.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .cases import GROOVE_STYLES
from .materials import DEFAULT_FINISH, DEFAULT_HULL, FINISHES, HULLS
from .naming import validate_slug
from .specs.loader import CartridgeSpec, PrimerSpec, SpecError
from .markings import INK_CROWNS, INK_MODES, INK_SOLID, MarkingSpec
from .stamp import StampSpec


@dataclass(frozen=True)
class Variant:
    slug: str
    name: str
    groove_style: str
    finish: str
    stamp: StampSpec
    #: Colour of the plastic tube. Ignored on a metallic cartridge, which has no
    #: hull -- so it defaults rather than being stated on every variant that
    #: never meets one.
    #:
    #: Separate from `finish` because the two really are separate: `finish` is
    #: the metal of the head and the primer, and a maker picks it once, while
    #: the colour of the tube tracks what is loaded into it. Binding them
    #: together, as the old `shell-*` finishes did, made "blue" silently mean
    #: "blue with a nickel head".
    hull: str = DEFAULT_HULL
    #: What is printed down the side of a shotshell hull. Ignored on metallic
    #: cartridges, which have nothing to print on.
    marking: MarkingSpec = field(default_factory=MarkingSpec)
    #: Cartridges this variant applies to. Empty means all of them.
    cartridges: List[str] = field(default_factory=list)
    #: Loads this variant applies to. Empty means all of them.
    #:
    #: Needed because of shotshells, where hull colour follows the LOAD rather
    #: than the maker: orange is a flare and blue is less-lethal, near enough
    #: universally, and both conventions exist so that nobody chambers the wrong
    #: one in the dark. Splitting `hull` out of `finish` did not remove the
    #: need for this -- a variant still names exactly one hull colour, so
    #: without the scope a red birdshot variant would still emit a red flare.
    #: It is the same argument `cartridges` makes, one field along.
    projectiles: List[str] = field(default_factory=list)

    def applies_to(self, cartridge_slug: str) -> bool:
        return not self.cartridges or cartridge_slug in self.cartridges

    def loads(self, projectile_slug: str) -> bool:
        return not self.projectiles or projectile_slug in self.projectiles

    def loads_for(self, available: List[str]) -> List[str]:
        """Whichever of `available` this variant actually loads, in order."""
        return [slug for slug in available if self.loads(slug)]


def primer_fraction(spec: CartridgeSpec, primer: Optional[PrimerSpec]) -> float:
    """How much of the case head the primer covers, as a radius fraction.

    The stamp layout needs this to keep text out of the middle, where the
    primer would hide it. Derived from published dimensions on both sides.

    Zero on a rimfire: there is no primer, so the whole head is available and
    the stamp can use the middle. Real rimfire headstamps are a single letter
    sitting right there.
    """
    if primer is None:
        return 0.0
    return primer.value("diameter") / spec.value("rim_diameter")


def stamp_for(variant: Variant, spec: CartridgeSpec) -> StampSpec:
    """Fill in the calibre from the cartridge when the variant leaves it blank.

    Saves repeating the designation for every cartridge a variant covers, which
    is the common case for a manufacturer that loads several.
    """
    if variant.stamp.calibre:
        return variant.stamp
    return StampSpec(
        manufacturer=variant.stamp.manufacturer,
        calibre=spec.name.upper(),
        year=variant.stamp.year,
        nato_cross=variant.stamp.nato_cross,
        text_radius=variant.stamp.text_radius,
        font_size=variant.stamp.font_size,
        depth=variant.stamp.depth,
    )


def _stamp_from(block: dict, slug: str) -> StampSpec:
    known = {
        "manufacturer",
        "calibre",
        "year",
        "nato_cross",
        "text_radius",
        "font_size",
        "depth",
    }
    unknown = set(block) - known
    if unknown:
        raise SpecError(
            f"variant {slug!r} stamp has unknown keys {sorted(unknown)}; "
            f"expected some of {sorted(known)}"
        )
    return StampSpec(
        manufacturer=str(block.get("manufacturer", "")),
        calibre=str(block.get("calibre", "")),
        year=str(block.get("year", "")),
        nato_cross=bool(block.get("nato_cross", False)),
        text_radius=float(block.get("text_radius", 0.70)),
        font_size=float(block.get("font_size", 0.11)),
        depth=float(block.get("depth", 0.75)),
    )


def load_variants(manifest: dict) -> Dict[str, Variant]:
    """Read the `[variants.*]` blocks out of a loaded manifest."""
    out: Dict[str, Variant] = {}
    for key, block in manifest.get("variants", {}).items():
        slug = validate_slug(block.get("slug", key), field=f"variants.{key}.slug")

        groove_style = block.get("groove_style")
        if groove_style not in GROOVE_STYLES:
            raise SpecError(
                f"variant {slug!r} has groove style {groove_style!r}; known "
                f"styles are {sorted(GROOVE_STYLES)}"
            )
        finish = block.get("finish", DEFAULT_FINISH)
        if finish not in FINISHES:
            raise SpecError(
                f"variant {slug!r} has finish {finish!r}; known finishes are "
                f"{sorted(FINISHES)}"
            )
        hull = block.get("hull", DEFAULT_HULL)
        if hull not in HULLS:
            raise SpecError(
                f"variant {slug!r} has hull colour {hull!r}; known colours are "
                f"{sorted(HULLS)}"
            )

        out[slug] = Variant(
            slug=slug,
            name=block.get("name", slug),
            groove_style=groove_style,
            finish=finish,
            hull=hull,
            stamp=_stamp_from(block.get("stamp", {}), slug),
            marking=_marking_from(block.get("marking", {}), slug),
            cartridges=[
                validate_slug(c, field=f"variants.{key}.cartridges")
                for c in block.get("cartridges", [])
            ],
            projectiles=[
                validate_slug(p, field=f"variants.{key}.projectiles")
                for p in block.get("projectiles", [])
            ],
        )
    return out


def _quotable(value: str, field: str) -> str:
    """Refuse text that would need TOML escaping.

    Neither this nor its JavaScript mirror escapes, and escaping on one side
    only would silently emit a manifest that no longer parses. Rejecting is the
    honest option, and it matters more since the static designer lets anyone
    type a manufacturer name.
    """
    if '"' in value or "\\" in value:
        raise SpecError(
            f"{field} {value!r} must not contain a quote or a backslash: TOML "
            f"would need escaping, and the manifest is meant to stay "
            f"hand-editable"
        )
    return value


def to_toml_block(variant: Variant) -> str:
    """Serialise a variant back to TOML, for the designer's write-back.

    Hand-written rather than via a library so the output keeps the same shape
    and ordering as the hand-authored blocks already in the manifest -- a
    write-back that reformatted the file would make its diffs unreadable.

    Mirrored by `toTomlBlock` in `tools/designer/manifest.js`, which the static
    site uses because there is no server to ask. Keep the two in step; the
    omit-if-default rules below are the part most likely to drift, and
    `tests/test_toml_parity.py` diffs them.
    """
    stamp = variant.stamp
    lines = [
        f"[variants.{variant.slug}]",
        f'name = "{_quotable(variant.name, "name")}"',
        f'groove_style = "{variant.groove_style}"',
        f'finish = "{variant.finish}"',
    ]
    # Omitted at the default, like the stamp numbers below: a metallic variant
    # has no hull at all, and spelling out `hull = "red"` on every one of them
    # would bury the field on the few that mean it.
    if variant.hull != DEFAULT_HULL:
        lines.append(f'hull = "{variant.hull}"')
    if variant.cartridges:
        listed = ", ".join(f'"{c}"' for c in variant.cartridges)
        lines.append(f"cartridges = [{listed}]")
    # Not decoration: a shotshell variant scopes itself to the loads whose
    # colour it matches, and a block that dropped this would silently widen a
    # flare variant to every load in the cartridge. It was being dropped.
    if variant.projectiles:
        listed = ", ".join(f'"{p}"' for p in variant.projectiles)
        lines.append(f"projectiles = [{listed}]")

    stamp_fields = [
        f'manufacturer = "{_quotable(stamp.manufacturer, "manufacturer")}"'
    ]
    if stamp.calibre:
        stamp_fields.append(f'calibre = "{_quotable(stamp.calibre, "calibre")}"')
    if stamp.year:
        stamp_fields.append(f'year = "{_quotable(stamp.year, "year")}"')
    if stamp.nato_cross:
        stamp_fields.append("nato_cross = true")
    if abs(stamp.text_radius - 0.70) > 1e-9:
        stamp_fields.append(f"text_radius = {stamp.text_radius:.3f}")
    if abs(stamp.font_size - 0.11) > 1e-9:
        stamp_fields.append(f"font_size = {stamp.font_size:.3f}")
    if abs(stamp.depth - 0.75) > 1e-9:
        stamp_fields.append(f"depth = {stamp.depth:.3f}")
    lines.append(f"stamp = {{ {', '.join(stamp_fields)} }}")

    # Same omit-at-default rule as the stamp, and the whole block goes when
    # every field is default -- which is every metallic variant, so this costs
    # them nothing. It was being dropped entirely, which meant saving a
    # shotshell from the designer lost its print.
    marking = variant.marking
    marking_fields = []
    for key in ("brand", "calibre", "detail"):
        value = getattr(marking, key)
        if value:
            marking_fields.append(f'{key} = "{_quotable(value, key)}"')
    if abs(marking.font_size - MarkingSpec.font_size) > 1e-9:
        marking_fields.append(f"font_size = {marking.font_size:.3f}")
    ink = _ink_name(marking.ink)
    if ink != DEFAULT_INK:
        marking_fields.append(f'ink = "{ink}"')
    if marking.ribs:
        marking_fields.append(f"ribs = {marking.ribs}")
    if marking.ink_mode != INK_SOLID:
        marking_fields.append(f'ink_mode = "{marking.ink_mode}"')
    if marking.sideways:
        marking_fields.append("sideways = true")
    if marking_fields:
        lines.append(f"marking = {{ {', '.join(marking_fields)} }}")

    return "\n".join(lines) + "\n"


def _ink_name(rgb) -> str:
    """Which named ink an RGB triple is. The manifest speaks slugs."""
    for name, value in MARKING_INKS.items():
        if tuple(value) == tuple(rgb):
            return name
    return DEFAULT_INK


def from_payload(payload: dict) -> Variant:
    """Build a variant from the designer's JSON, validating as we go."""
    slug = validate_slug(str(payload.get("slug", "")), field="slug")
    block = {
        "slug": slug,
        "name": payload.get("name", slug),
        "groove_style": payload.get("groove_style"),
        "finish": payload.get("finish", DEFAULT_FINISH),
        "hull": payload.get("hull", DEFAULT_HULL),
        "stamp": payload.get("stamp", {}),
        "cartridges": payload.get("cartridges", []),
        "projectiles": payload.get("projectiles", []),
    }
    loaded = load_variants({"variants": {slug: block}})
    return loaded[slug]


MARKING_KEYS = (
    "brand",
    "calibre",
    "detail",
    "font_size",
    "ink",
    "ribs",
    "ink_mode",
    "sideways",
)

#: Named inks rather than raw RGB, so the manifest stays slugs the way every
#: other colour choice in it is. Two is enough: print on a shell is white on a
#: dark hull or black on a light one, and there is no third convention.
MARKING_INKS = {"white": (245, 243, 236), "black": (26, 26, 26)}
DEFAULT_INK = "white"


def _marking_from(block: dict, slug: str) -> MarkingSpec:
    unknown = set(block) - set(MARKING_KEYS)
    if unknown:
        raise SpecError(
            f"variant {slug!r} has unknown marking keys {sorted(unknown)}; "
            f"known keys are {list(MARKING_KEYS)}"
        )

    ink = block.get("ink", DEFAULT_INK)
    if ink not in MARKING_INKS:
        raise SpecError(
            f"variant {slug!r} has ink {ink!r}; known inks are "
            f"{sorted(MARKING_INKS)}"
        )

    ribs = block.get("ribs", 0)
    if not isinstance(ribs, int) or isinstance(ribs, bool) or ribs < 0:
        raise SpecError(
            f"variant {slug!r} has ribs {ribs!r}; expected a count of zero or more"
        )

    ink_mode = block.get("ink_mode", INK_SOLID)
    if ink_mode not in INK_MODES:
        raise SpecError(
            f"variant {slug!r} has ink mode {ink_mode!r}; known modes are "
            f"{list(INK_MODES)}"
        )
    # Crowns-only print on a smooth hull has no crowns to land on, so it would
    # silently render solid. Refuse rather than quietly do something else.
    if ink_mode == INK_CROWNS and ribs <= 0:
        raise SpecError(
            f"variant {slug!r} prints on the rib crowns but has no ribs; set "
            f"`ribs` or leave the ink mode at {INK_SOLID!r}"
        )

    return MarkingSpec(
        brand=str(block.get("brand", "")),
        calibre=str(block.get("calibre", "")),
        detail=str(block.get("detail", "")),
        font_size=float(block.get("font_size", MarkingSpec.font_size)),
        ink=MARKING_INKS[ink],
        ribs=ribs,
        ink_mode=ink_mode,
        sideways=bool(block.get("sideways", False)),
    )


def marking_for(variant: Variant, spec: CartridgeSpec) -> MarkingSpec:
    """Fill in what the variant left blank, from the variant and the cartridge.

    The same convenience `stamp_for` provides, and the same reasoning: a maker
    prints its own name and the gauge on every shell it loads, so repeating
    both for each one would be noise. What it does NOT fill in is the load --
    "00 BUCK" and the rest -- because a case is identical whatever is loaded
    into it, and that is exactly why the case has no projectile field. A
    variant that wants a line there says so with `detail`.
    """
    import dataclasses

    brand = variant.marking.brand or variant.stamp.manufacturer
    calibre = variant.marking.calibre or variant.stamp.calibre or spec.name.upper()
    return dataclasses.replace(variant.marking, brand=brand, calibre=calibre)
