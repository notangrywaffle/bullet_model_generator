"""Bundles: the unit of transport for the static site.

One zip per cartridge x groove style, holding the preview OBJs for that
combination plus a `bundle.json` describing what the browser should turn them
into. The designer fetches one, and from it can both display models and build a
complete delivery-set zip for any variant -- without a server, and without any
geometry code in JavaScript.

That works because a delivery OBJ *is* a preview OBJ with one line changed::

    $ diff exported_models/preview/9x19_case_radiused_lod0.obj \\
           exported_models/9x19_case_federal_lod0.obj
    4c4
    < mtllib 9x19_case_radiused_lod0.mtl
    > mtllib 9x19_case_federal_lod0.mtl

Projectiles and primers are byte-identical between the sets, because they carry
no variant field, and `o` group names come from the spec slug rather than the
filename. So the only thing standing between the preview set and the delivery
set is naming -- and naming is exactly what this module hands over.

**The browser never constructs a filename.** Every name is built here, by
`naming.py`, with the variant field set to `TOKEN_SLUG`, then rewritten to carry
a `{variant}` token. The browser substitutes that one token. This is the same
mitigation the cartridge slug already uses: both sides read a stored value
verbatim, so there is no shared algorithm to keep in sync, and no `naming.js` to
drift. See `naming.py`'s docstring.

MTL text is baked here too, for every finish, for the same reason -- a JS
emitter would be a parity surface over float formatting in exchange for about
18 KB of text per bundle. Shipping all finishes keeps a finish change a material
colour write with no refetch.
"""

from __future__ import annotations

import io
import json
import math
import os
import zipfile
from typing import Dict, Iterable, List, Optional, Tuple

from .materials import DEFAULT_FINISH, DEFAULT_HULL, FINISHES, HULLS, write_mtl
from .markings import band_aspect, map_size
from .naming import (
    MAP_ALBEDO,
    MAP_HEIGHT,
    MAP_NORMAL,
    PART_CASE,
    PART_PAYLOAD,
    PART_PRIMER,
    PART_PROJECTILE,
    PART_ROUND,
    PART_WAD,
    PARTS_WITH_VARIANT,
    ModelName,
    headstamp_filename,
    marking_filename,
)
from .build import read_metrics
from .specs.loader import CartridgeSpec, PrimerSpec, SpecError

#: A legal slug used to build names, then swapped for the token below.
#: `validate_slug` would reject `{variant}` outright, so the substitution has to
#: happen after naming rather than during it. Deliberately not a word that could
#: occur as a cartridge, part, projectile or primer slug -- `test_bundle.py`
#: asserts that.
TOKEN_SLUG = "variantslug"

#: What the browser substitutes. Appears in entry stems, in the MTL bump line,
#: in the headstamp map names and in the archive name -- never inside geometry.
TOKEN = "{variant}"

#: The variant's display name, used only in the README.
TOKEN_NAME = "{variantName}"

BUNDLE_MANIFEST = "bundle.json"

README = """bulletgen -- {cartridge} / {variant}

Import any .obj; the .mtl beside it carries the colours, and the case head's
material references the headstamp height map.

Conventions
  1 Blender unit = 1 metre. A 19.15mm case is 0.01915 units.
  +Z runs along the bore, origin at the case head, on every part -- so the
  case, primer and projectile line up if you drop them into one scene.

Files
  *_case_*      hollow, with primer pocket and flash hole
  *_projectile_*  shared across variants: it carries no case geometry
  *_round_*     assembled, as three separable objects
  primer_*      shared across every cartridge taking that primer size
  *_headstamp_*.png         height map, the canonical one
  *_headstamp_*_normal.png  derived from it by Sobel gradient

lod0 is the high-poly variant, lod1 the low-poly one.

The headstamp is a texture rather than geometry because it is impressed about a
tenth of a millimetre -- that never breaks the silhouette, so the low-poly
variant gets an identical stamp for zero polygons.

The headstamp maps in this archive were rendered in your browser, so that they
match exactly what you designed on screen. Running `bulletgen` yourself renders
them with Pillow instead; both sides use the same layout arithmetic and the same
font, so the difference is antialiasing.
"""


def _tokenise(name: str) -> str:
    """Swap the sentinel slug for the token the browser substitutes."""
    return name.replace(TOKEN_SLUG, TOKEN)


def _model_pairs(
    spec: CartridgeSpec,
    projectile_slugs: Iterable[str],
    lods: Iterable[int],
    style: str,
    primer_size: Optional[str],
) -> List[Tuple[ModelName, ModelName]]:
    """Every model in a bundle, as (delivery name, preview name).

    The two differ only where a variant field exists: the preview set puts the
    groove style there, the delivery set a manufacturer. Projectiles, payloads,
    wads and primers carry no variant, so both names are identical and the file
    is reused as-is.

    Which shared parts appear follows from the cartridge: a metallic round ships
    a projectile, a shotshell ships a payload and the wad that carries it.
    """
    projectile_slugs = list(projectile_slugs)
    lods = list(lods)
    pairs: List[Tuple[ModelName, ModelName]] = []

    for lod in lods:
        pairs.append(
            (
                ModelName(
                    part=PART_CASE, cartridge=spec.slug, variant=TOKEN_SLUG, lod=lod
                ),
                ModelName(part=PART_CASE, cartridge=spec.slug, variant=style, lod=lod),
            )
        )
        for slug in projectile_slugs:
            pairs.append(
                (
                    ModelName(
                        part=PART_ROUND,
                        cartridge=spec.slug,
                        projectile_type=slug,
                        variant=TOKEN_SLUG,
                        lod=lod,
                    ),
                    ModelName(
                        part=PART_ROUND,
                        cartridge=spec.slug,
                        projectile_type=slug,
                        variant=style,
                        lod=lod,
                    ),
                )
            )
        shared_parts = (
            (PART_PAYLOAD, PART_WAD) if spec.is_shotshell else (PART_PROJECTILE,)
        )
        for slug in projectile_slugs:
            for part in shared_parts:
                shared = ModelName(
                    part=part,
                    cartridge=spec.slug,
                    projectile_type=slug,
                    lod=lod,
                )
                pairs.append((shared, shared))
        # Rimfire has no primer to ship: the priming compound is in the rim and
        # is part of the case.
        if primer_size is not None:
            primer = ModelName(part=PART_PRIMER, primer_size=primer_size, lod=lod)
            pairs.append((primer, primer))

    return pairs


def _materials_of(preview_dir: str, preview: ModelName) -> List[str]:
    """The material names of a model, in the order its MTL declares them.

    Read back off disk rather than rebuilt, so a bundle costs no geometry work.
    `write_obj` writes `newmtl` in first-appearance order of `usemtl`, so this
    order is the one the delivery MTL must preserve; `test_bundle.py` pins that.
    """
    path = os.path.join(preview_dir, preview.filename("mtl"))
    try:
        with open(path, encoding="utf-8") as stream:
            lines = stream.readlines()
    except FileNotFoundError:
        raise SpecError(
            f"{path} is missing -- build the preview set before bundling it"
        ) from None
    return [line.split(None, 1)[1].strip() for line in lines if line.startswith("newmtl ")]


def _finish_for(delivery: ModelName, finish: str) -> str:
    """Which finish a model's MTL is actually written at.

    Only the parts that carry case geometry take the variant's finish, which is
    the same partition as the variant field itself: a projectile and a primer
    are shared across every variant, so `build_shared` and `build_primers` write
    them at the default and one file serves all of them. Varying them here would
    put a different comment header in the download than in the delivery set --
    which is cosmetic, and exactly the kind of cosmetic difference that makes a
    byte-comparison test useless if you paper over it.
    """
    return finish if delivery.part in PARTS_WITH_VARIANT else DEFAULT_FINISH


def _mtl_text(
    materials: Iterable[str],
    finish: str,
    hull: str,
    head_map: Optional[str],
    body_map: Optional[str] = None,
    body_normal: Optional[str] = None,
) -> str:
    """Delivery MTL for one model in one finish and hull, via the one writer."""
    buffer = io.StringIO()
    write_mtl(
        materials,
        buffer,
        finish=finish,
        hull=hull,
        head_map=head_map,
        body_map=body_map,
        body_normal=body_normal,
    )
    return buffer.getvalue()


def bundle_name(cartridge: str, style: str) -> str:
    return f"{cartridge}_{style}.zip"


def bundle_manifest(
    preview_dir: str,
    spec: CartridgeSpec,
    primer: Optional[PrimerSpec],
    projectile_slugs: Iterable[str],
    lods: Iterable[int],
    style: str,
) -> Dict:
    """Everything the browser needs to turn this bundle into a delivery set."""
    pairs = _model_pairs(
        spec, projectile_slugs, lods, style, primer.slug if primer else None
    )
    # Keyed by the PREVIEW stem, because that is what names the geometry -- the
    # delivery stem carries a variant, and a variant changes no dimension and no
    # mass. Read off disk rather than measured here, so bundling stays free of
    # geometry work.
    measured = read_metrics(preview_dir)

    head_map = _tokenise(headstamp_filename(spec.slug, TOKEN_SLUG, MAP_HEIGHT))
    # Only a shotshell has a printed side. The name is emitted whether or not
    # the browser ends up drawing anything on it, for the same reason the
    # headstamp's is: the MTL has to reference a stable filename, and an empty
    # marking simply produces a map of flat hull colour.
    body_map = (
        _tokenise(marking_filename(spec.slug, TOKEN_SLUG, MAP_ALBEDO))
        if spec.is_shotshell
        else None
    )
    # Always named, never conditionally: which of the two maps a given variant
    # actually ships is a property of the variant, not of the bundle, and the
    # bundle is shared by all of them. The browser drops the `norm` line when it
    # has no ribs to draw, exactly as it already drops `bump` for a rimfire.
    body_normal = (
        _tokenise(marking_filename(spec.slug, TOKEN_SLUG, MAP_NORMAL))
        if spec.is_shotshell
        else None
    )

    entries = []
    # Keyed finish -> hull -> stem, and emitted on EVERY bundle rather than only
    # the shotshells. On a metallic cartridge the five hull entries are
    # byte-identical duplicates, which looks wasteful and is not: MTL is so
    # repetitive that it deflates about 65:1, and identical copies deflate
    # harder still, so the whole cross product costs roughly 2 KB on a 1.2 MB
    # bundle. That buys one shape the browser can index into without a
    # conditional, which is worth more than the two kilobytes.
    mtl: Dict[str, Dict[str, Dict[str, str]]] = {
        finish: {hull: {} for hull in sorted(HULLS)} for finish in sorted(FINISHES)
    }
    for delivery, preview in pairs:
        stem = _tokenise(delivery.stem)
        entry = {
            "stem": stem,
            "source": preview.filename("obj"),
            "part": delivery.part,
            "lod": delivery.lod,
        }
        if delivery.projectile_type is not None:
            entry["projectile"] = delivery.projectile_type
        metrics = measured.get(preview.stem)
        if metrics is not None:
            entry["metrics"] = metrics
        entries.append(entry)

        materials = _materials_of(preview_dir, preview)
        for finish, by_hull in mtl.items():
            effective = _finish_for(delivery, finish)
            for hull in by_hull:
                by_hull[hull][stem] = _mtl_text(
                    materials, effective, hull, head_map, body_map, body_normal
                )

    return {
        "cartridge": spec.slug,
        "cartridgeName": spec.name,
        "grooveStyle": style,
        "archive": f"{spec.slug}_{TOKEN}.zip",
        "headstamp": {
            "height": head_map,
            "normal": _tokenise(
                headstamp_filename(spec.slug, TOKEN_SLUG, MAP_NORMAL)
            ),
        },
        # What the browser needs to draw the printed band: the filename to
        # write, and the texture size, which comes from the band's proportions
        # rather than being square. See `markings.map_size`.
        "marking": (
            {
                "map": body_map,
                "normal": body_normal,
                "size": list(
                    map_size(
                        band_aspect(
                            math.pi * spec.value("hull_outer_diameter"),
                            spec.value("crimp_start") - spec.value("head_height"),
                        )
                    )
                ),
            }
            if body_map
            else None
        ),
        "entries": entries,
        "mtl": mtl,
        "readme": README.format(cartridge=spec.name, variant=TOKEN_NAME),
    }


# 1980-01-01, the earliest a zip can express. Fixed so a bundle is a pure
# function of its inputs -- otherwise every build churns the file and the tests
# cannot compare bytes.
_EPOCH = (1980, 1, 1, 0, 0, 0)


def build_bundle(
    preview_dir: str,
    spec: CartridgeSpec,
    primer: Optional[PrimerSpec],
    projectile_slugs: Iterable[str],
    lods: Iterable[int],
    style: str,
) -> bytes:
    """One bundle, in memory."""
    manifest = bundle_manifest(
        preview_dir, spec, primer, projectile_slugs, lods, style
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        info = zipfile.ZipInfo(BUNDLE_MANIFEST, date_time=_EPOCH)
        info.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(info, json.dumps(manifest, indent=1, sort_keys=True))

        # Stored under the *source* name. The browser renames on the way out;
        # keeping the preview name here means a bundle can be unzipped and
        # diffed against exported_models/preview/ directly.
        for entry in manifest["entries"]:
            source = entry["source"]
            if source in archive.namelist():
                continue  # projectiles and primers repeat across lods
            with open(os.path.join(preview_dir, source), "rb") as stream:
                info = zipfile.ZipInfo(source, date_time=_EPOCH)
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, stream.read())

    return buffer.getvalue()


def write_bundles(
    preview_dir: str,
    cartridges: Dict[str, CartridgeSpec],
    primers: Dict[str, PrimerSpec],
    plan: Dict[str, Dict],
    styles: Iterable[str],
    output_dir: Optional[str] = None,
) -> List[str]:
    """A bundle per cartridge x groove style, into `<preview_dir>/bundles/`.

    Written under the preview directory so the local server serves them through
    the `/models/` mount it already has -- local preview stays a strict superset
    of the static site, with no extra route.
    """
    output_dir = output_dir or os.path.join(preview_dir, "bundles")
    os.makedirs(output_dir, exist_ok=True)

    written = []
    for slug, work in plan.items():
        spec = cartridges[slug]
        primer = primers.get(spec.primer)  # None for rimfire
        for style in sorted(styles):
            data = build_bundle(
                preview_dir,
                spec,
                primer,
                work["projectiles"],
                work["lods"],
                style,
            )
            path = os.path.join(output_dir, bundle_name(slug, style))
            with open(path, "wb") as stream:
                stream.write(data)
            written.append(path)
    return written
