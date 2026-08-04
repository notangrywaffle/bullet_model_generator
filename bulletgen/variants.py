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
from .materials import FINISHES
from .naming import validate_slug
from .specs.loader import CartridgeSpec, PrimerSpec, SpecError
from .stamp import StampSpec


@dataclass(frozen=True)
class Variant:
    slug: str
    name: str
    groove_style: str
    finish: str
    stamp: StampSpec
    #: Cartridges this variant applies to. Empty means all of them.
    cartridges: List[str] = field(default_factory=list)

    def applies_to(self, cartridge_slug: str) -> bool:
        return not self.cartridges or cartridge_slug in self.cartridges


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
        finish = block.get("finish", "brass")
        if finish not in FINISHES:
            raise SpecError(
                f"variant {slug!r} has finish {finish!r}; known finishes are "
                f"{sorted(FINISHES)}"
            )

        out[slug] = Variant(
            slug=slug,
            name=block.get("name", slug),
            groove_style=groove_style,
            finish=finish,
            stamp=_stamp_from(block.get("stamp", {}), slug),
            cartridges=[
                validate_slug(c, field=f"variants.{key}.cartridges")
                for c in block.get("cartridges", [])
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
    if variant.cartridges:
        listed = ", ".join(f'"{c}"' for c in variant.cartridges)
        lines.append(f"cartridges = [{listed}]")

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
    return "\n".join(lines) + "\n"


def from_payload(payload: dict) -> Variant:
    """Build a variant from the designer's JSON, validating as we go."""
    slug = validate_slug(str(payload.get("slug", "")), field="slug")
    block = {
        "slug": slug,
        "name": payload.get("name", slug),
        "groove_style": payload.get("groove_style"),
        "finish": payload.get("finish", "brass"),
        "stamp": payload.get("stamp", {}),
        "cartridges": payload.get("cartridges", []),
    }
    loaded = load_variants({"variants": {slug: block}})
    return loaded[slug]
