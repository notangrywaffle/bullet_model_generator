"""The output filename scheme — the single source of truth.

    <cartridge>_<part>[_<projectile-type>]_<lod>[_fired].<ext>

    9x19_case_lod0.obj
    9x19_case_lod0_fired.obj
    9x19_projectile_fmj_lod0.obj
    9x19_round_fmj_lod0.obj
    9x19_headstamp_lc-12.png
    primer_small_lod0.obj
    12ga_payload_00buck_lod0.obj
    12ga_wad_00buck_lod0.obj

This module is deliberately pure: explicit fields in, string out, no filesystem
access and no reliance on anything else in the package. Keep it that way.

**There is deliberately no JavaScript mirror of this module, and there should
not be one.** An earlier draft assumed the designer would reproduce these names
in JS. It does not. The static site build (`bulletgen site`) calls this module
to produce every name the browser needs, with the variant field set to a
sentinel, and writes them into each bundle's `bundle.json` as templates like
`9x19_case_{variant}_lod0`. The browser substitutes one token and never
constructs a name from parts. That is the same mitigation the cartridge slug
already uses -- both sides read a stored value verbatim, so there is no shared
algorithm to keep in sync. A real mirror would mean porting the validation rules
below and the part-to-field-presence tables, permanently.

`validate_slug` *is* mirrored in `tools/designer/manifest.js`, because the
designer must reject a bad slug the visitor typed before it builds anything.
That is a validator, not a constructor, and it is parity-tested.

Two rules that are easy to get wrong and are enforced here:

* Slugs are never derived from display names. `.30-06 Springfield` has to become
  `30-06` by a decision recorded in the spec table, not by an algorithm that
  Python and JavaScript would each guess differently. `validate_slug` only
  checks that a stored slug is filename-safe; it deliberately cannot construct
  one.
* Which fields appear is determined by the part, so the varying field count
  stays unambiguous. `projectile_type` appears on projectiles and rounds only;
  `fired` on cases and primers only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

PART_CASE = "case"
PART_PROJECTILE = "projectile"
PART_PRIMER = "primer"
PART_ROUND = "round"
#: A shotshell's payload -- buckshot, a slug, a flare, a bean bag -- and the
#: plastic wad that carries it. Separate parts rather than material regions of
#: the round, because they really are separate objects: a fired shell leaves the
#: wad on the ground and sends the payload downrange.
PART_PAYLOAD = "payload"
PART_WAD = "wad"

PARTS = (
    PART_CASE,
    PART_PROJECTILE,
    PART_PRIMER,
    PART_ROUND,
    PART_PAYLOAD,
    PART_WAD,
)

#: Parts that take a projectile type. A case is identical whatever is loaded
#: into it, so it never carries one.
#:
#: On a shotshell the third field holds a PAYLOAD slug rather than a projectile
#: type -- `12ga_payload_00buck_lod0`. They share the field position rather than
#: getting one each, because `ModelName.parse` reads fields by position and a
#: fourth optional field would make the count ambiguous. The registry a slug
#: belongs to follows from the cartridge's construction, which the caller
#: already knows.
PARTS_WITH_PROJECTILE_TYPE = (
    PART_PROJECTILE,
    PART_ROUND,
    PART_PAYLOAD,
    PART_WAD,
)

#: Parts that can be spent. A fired *round* does not exist as an object --
#: firing is precisely what separates the case from the projectile.
PARTS_WITH_FIRED_STATE = (PART_CASE, PART_PRIMER)

#: Parts that carry case geometry, and so vary by variant. A variant slug means
#: one of two things depending on which set it belongs to:
#:
#: * In the **preview** set it is a groove style, because the browser applies
#:   stamp and finish live and only the geometry needs prebuilding.
#: * In the **delivery** set it is a manufacturer, which binds a groove style,
#:   a finish and a headstamp together.
#:
#: The directory disambiguates, which is why the field itself is just a slug.
PARTS_WITH_VARIANT = (PART_CASE, PART_ROUND)

LOD_HIGH = 0
LOD_LOW = 1
LODS = (LOD_HIGH, LOD_LOW)

FIRED_SUFFIX = "fired"
HEADSTAMP_PART = "headstamp"
MARKING_PART = "marking"

# Lowercase alphanumerics, hyphen-separated. Permits `9x19`, `30-06`, `fmj`,
# `lc-12`; rejects uppercase (macOS is case-insensitive, Linux is not), spaces,
# underscores (the field separator) and a leading dot (which would hide the
# file on Unix).
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class NamingError(ValueError):
    """A model name could not be built or parsed."""


def validate_slug(slug: str, *, field: str = "slug") -> str:
    """Check a stored slug is filename-safe. Returns it unchanged.

    This intentionally does not sanitise. A slug that fails here is a bug in the
    spec table that should be fixed there, so that Python and JavaScript both
    read the same literal value.
    """
    if not isinstance(slug, str) or not _SLUG_RE.match(slug):
        raise NamingError(
            f"{field} {slug!r} is not filename-safe: expected lowercase "
            f"alphanumerics separated by hyphens, e.g. '9x19' or '30-06'"
        )
    return slug


@dataclass(frozen=True)
class ModelName:
    """The identity of one exported model, independent of file format."""

    part: str
    lod: int
    #: Cartridge slug for cartridge-specific parts. `None` for primers.
    cartridge: Optional[str] = None
    #: Primer size slug (`small`/`large`). Only set on primers.
    primer_size: Optional[str] = None
    projectile_type: Optional[str] = None
    #: Groove style or manufacturer, depending on the set. Optional: an
    #: untagged case is still a valid name, which keeps the plain generator
    #: output readable when no variants are in play.
    variant: Optional[str] = None
    fired: bool = False

    def __post_init__(self) -> None:
        if self.part not in PARTS:
            raise NamingError(f"unknown part {self.part!r}, expected one of {PARTS}")
        if self.lod not in LODS:
            raise NamingError(f"unknown lod {self.lod!r}, expected one of {LODS}")

        # Primers are standardised across cartridges, so they are keyed by size
        # rather than by calibre and there is only ever one model per size.
        if self.part == PART_PRIMER:
            if self.cartridge is not None:
                raise NamingError(
                    "primers are shared across cartridges and must not carry a "
                    "cartridge slug"
                )
            if self.primer_size is None:
                raise NamingError("primers require a primer_size")
            validate_slug(self.primer_size, field="primer_size")
        else:
            if self.primer_size is not None:
                raise NamingError(f"{self.part} must not carry a primer_size")
            if self.cartridge is None:
                raise NamingError(f"{self.part} requires a cartridge slug")
            validate_slug(self.cartridge, field="cartridge")

        needs_type = self.part in PARTS_WITH_PROJECTILE_TYPE
        if needs_type and self.projectile_type is None:
            raise NamingError(f"{self.part} requires a projectile_type")
        if not needs_type and self.projectile_type is not None:
            raise NamingError(f"{self.part} must not carry a projectile_type")
        if self.projectile_type is not None:
            validate_slug(self.projectile_type, field="projectile_type")

        if self.variant is not None:
            if self.part not in PARTS_WITH_VARIANT:
                raise NamingError(
                    f"{self.part} carries no case geometry, so it has no variant; "
                    f"only {PARTS_WITH_VARIANT} do"
                )
            validate_slug(self.variant, field="variant")

        if self.fired and self.part not in PARTS_WITH_FIRED_STATE:
            raise NamingError(
                f"{self.part} has no fired state; only {PARTS_WITH_FIRED_STATE} do"
            )

    @property
    def stem(self) -> str:
        """The filename without extension."""
        if self.part == PART_PRIMER:
            fields = [PART_PRIMER, self.primer_size]
        else:
            fields = [self.cartridge, self.part]
            if self.projectile_type is not None:
                fields.append(self.projectile_type)
            if self.variant is not None:
                fields.append(self.variant)
        fields.append(f"lod{self.lod}")
        if self.fired:
            fields.append(FIRED_SUFFIX)
        return "_".join(fields)

    def filename(self, ext: str = "obj") -> str:
        return f"{self.stem}.{ext.lstrip('.')}"

    @classmethod
    def parse(cls, name: str) -> "ModelName":
        """Inverse of `stem`. Accepts a bare stem or a filename with extension."""
        basename = name.rsplit("/", 1)[-1]
        stem = basename.rsplit(".", 1)[0] if "." in basename else basename
        fields = stem.split("_")

        fired = False
        if fields and fields[-1] == FIRED_SUFFIX:
            fired = True
            fields = fields[:-1]

        if not fields or not fields[-1].startswith("lod"):
            raise NamingError(f"{name!r} has no lod field")
        try:
            lod = int(fields[-1][3:])
        except ValueError as exc:
            raise NamingError(f"{name!r} has a malformed lod field") from exc
        fields = fields[:-1]

        if fields and fields[0] == PART_PRIMER:
            if len(fields) != 2:
                raise NamingError(f"{name!r} is not a valid primer name")
            return cls(part=PART_PRIMER, primer_size=fields[1], lod=lod, fired=fired)

        if len(fields) < 2:
            raise NamingError(f"{name!r} is missing a cartridge or part field")
        cartridge, part = fields[0], fields[1]
        rest = fields[2:]

        # Which optional fields are present follows from the part, so a varying
        # field count stays unambiguous. A projectile's third field can only be
        # its type; a case's can only be a variant.
        projectile_type = None
        variant = None
        if part in PARTS_WITH_PROJECTILE_TYPE:
            if not rest:
                raise NamingError(f"{name!r} is missing a projectile type")
            projectile_type, rest = rest[0], rest[1:]
        if rest and part in PARTS_WITH_VARIANT:
            variant, rest = rest[0], rest[1:]
        if rest:
            raise NamingError(f"{name!r} has more fields than the scheme allows")

        return cls(
            part=part,
            cartridge=cartridge,
            projectile_type=projectile_type,
            variant=variant,
            lod=lod,
            fired=fired,
        )


#: Map kinds. Height is canonical; the normal is derived from it.
MAP_HEIGHT = "height"
MAP_NORMAL = "normal"
MAP_KINDS = (MAP_HEIGHT, MAP_NORMAL)

#: The canonical kind for a hull marking, which is colour rather than height.
MAP_ALBEDO = "albedo"


def headstamp_filename(
    cartridge: str, stamp: str, kind: str = MAP_HEIGHT, ext: str = "png"
) -> str:
    """Name a headstamp map.

    Deliberately not a `ModelName`: a headstamp carries a stamp variant but no
    LOD, because one map serves both poly levels. Do not generate per-LOD
    duplicates.

    The height map takes the bare name because it is the source of truth; the
    derived normal is suffixed.
    """
    validate_slug(cartridge, field="cartridge")
    validate_slug(stamp, field="stamp")
    if kind not in MAP_KINDS:
        raise NamingError(f"unknown map kind {kind!r}, expected one of {MAP_KINDS}")
    suffix = "" if kind == MAP_HEIGHT else f"_{kind}"
    return f"{cartridge}_{HEADSTAMP_PART}_{stamp}{suffix}.{ext.lstrip('.')}"


#: Map kinds a hull marking comes in. The albedo is canonical and takes the
#: bare name, exactly as the headstamp's height map does.
MARKING_KINDS = (MAP_ALBEDO, MAP_NORMAL)


def marking_filename(
    cartridge: str, stamp: str, kind: str = MAP_ALBEDO, ext: str = "png"
) -> str:
    """Name a body marking map.

    The same shape as `headstamp_filename` and for the same reasons: it carries
    a variant but no LOD, because one map serves both poly levels.

    A pair, but *inverted* from the headstamp's. The canonical map here is
    colour, not height, because print is ink lying on the plastic rather than an
    impression in it -- this is the one place the project stores albedo, and
    `markings.py` says why. The normal is not derived from it: it carries the
    ribs, which are relief the print knows nothing about. No rib height map
    ships, because the relief holds no design information that the rib count
    does not already hold -- the manifest field is the source of truth and the
    map is a rendering of it.
    """
    validate_slug(cartridge, field="cartridge")
    validate_slug(stamp, field="stamp")
    if kind not in MARKING_KINDS:
        raise NamingError(
            f"unknown marking map kind {kind!r}, expected one of {MARKING_KINDS}"
        )
    suffix = "" if kind == MAP_ALBEDO else f"_{kind}"
    return f"{cartridge}_{MARKING_PART}_{stamp}{suffix}.{ext.lstrip('.')}"
