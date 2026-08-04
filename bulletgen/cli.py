"""Command line entry point.

The manifest is the primary interface: `bulletgen` with no arguments regenerates
the whole set, which is the one-click case. The flags exist for the other loop --
iterating on a single model while tuning it -- and narrow what the manifest
already declares rather than replacing it.

Regeneration is idempotent and cheap, because the real workflow is
tweak, regenerate, alt-tab to Blender, reimport.
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Dict, List, Optional

from .assembly import BuiltModel, build_all, build_primer
from .cases import DEFAULT_GROOVE_STYLE, GROOVE_STYLES
from .naming import LODS
from .obj import write_obj
from .specs.loader import (
    NO_PRIMER,
    CartridgeSpec,
    PrimerSpec,
    ProjectileType,
    SpecError,
    load_cartridges,
    load_primers,
    load_projectile_types,
)

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib  # type: ignore[no-redef]

DEFAULT_MANIFEST = "manifest.toml"
DEFAULT_OUTPUT = "exported_models"


def load_manifest(path: str) -> dict:
    if not os.path.exists(path):
        raise SpecError(
            f"no manifest at {path!r}. The manifest declares which models the "
            f"game needs; see manifest.toml in the repository root."
        )
    with open(path, "rb") as stream:
        return tomllib.load(stream)


def _plan(
    manifest: dict,
    cartridges: Dict[str, CartridgeSpec],
    only_cartridge: Optional[str],
    only_projectile: Optional[str],
    only_lod: Optional[int],
) -> Dict[str, dict]:
    """Resolve the manifest and any narrowing flags into concrete work."""
    lods = [int(x) for x in manifest.get("lods", list(LODS))]
    if only_lod is not None:
        lods = [only_lod]
    for lod in lods:
        if lod not in LODS:
            raise SpecError(f"unknown lod {lod}, expected one of {list(LODS)}")

    entries = manifest.get("cartridges", {})
    plan: Dict[str, dict] = {}
    for slug, block in entries.items():
        if only_cartridge and slug != only_cartridge:
            continue
        if slug not in cartridges:
            raise SpecError(
                f"manifest lists cartridge {slug!r}, which has no spec. Known "
                f"cartridges are {sorted(cartridges)}."
            )
        types = list(block.get("projectiles", []))
        if only_projectile:
            if only_projectile not in types:
                continue
            types = [only_projectile]
        plan[slug] = {
            "projectiles": types,
            "lods": lods,
            "groove_style": block.get("groove_style"),
        }

    if only_cartridge and not plan:
        raise SpecError(
            f"cartridge {only_cartridge!r} is not in the manifest. Add it there, "
            f"or check the slug against {sorted(cartridges)}."
        )
    return plan


def _write(model: BuiltModel, output_dir: str, quiet: bool) -> str:
    path = os.path.join(output_dir, model.name.filename("obj"))
    write_obj(path, model.meshes)
    if not quiet:
        print(f"  {model.name.filename('obj'):42} {model.triangle_count:6} tris")
    return path


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bulletgen",
        description=(
            "Generate ammunition models for Blender. Dimensions in millimetres, "
            "exported at 1 unit = 1 metre."
        ),
    )
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST)
    parser.add_argument("--output", default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--cartridge", help="only this cartridge slug, e.g. 9x19"
    )
    parser.add_argument(
        "--projectile", help="only this projectile type, e.g. fmj"
    )
    parser.add_argument("--lod", type=int, choices=list(LODS))
    parser.add_argument(
        "--groove-style",
        choices=sorted(GROOVE_STYLES),
        help=(
            "how the extractor groove is cut. Real cases vary because the "
            "profile is the shape of the form tool that cut it; standards fix "
            "only the groove diameter and bounds. Defaults to "
            f"{DEFAULT_GROOVE_STYLE!r}."
        ),
    )
    parser.add_argument(
        "--list", action="store_true", help="list known cartridges and types, then exit"
    )
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    try:
        cartridges = load_cartridges()
        primer_specs = load_primers()
        types = load_projectile_types()

        if args.list:
            print("Cartridges:")
            for spec in cartridges.values():
                print(
                    f"  {spec.slug:12} {spec.name:22} {spec.family:20} "
                    f"primer={spec.primer}"
                )
            print("Groove styles:")
            for name in sorted(GROOVE_STYLES):
                marker = " (default)" if name == DEFAULT_GROOVE_STYLE else ""
                print(f"  {name}{marker}")
            print("Projectile types:")
            for ptype in types.values():
                print(f"  {ptype.slug:12} {ptype.name:22} nose={ptype.nose}")
            print("Primers:")
            for primer in primer_specs.values():
                print(f"  {primer.slug:12} {primer.name}")
            return 0

        manifest = load_manifest(args.manifest)
        plan = _plan(
            manifest, cartridges, args.cartridge, args.projectile, args.lod
        )
        # A per-cartridge manifest setting is the default; the flag overrides it
        # so a style can be eyeballed without editing the manifest.
        default_style = manifest.get("groove_style")

        written = 0
        primer_sizes = set()
        for slug, work in plan.items():
            spec = cartridges[slug]
            if spec.primer == NO_PRIMER:
                raise SpecError(
                    f"{slug}: rimfire cartridges are not supported yet -- the "
                    f"priming compound is in the rim, not a separate cup."
                )
            primer = primer_specs[spec.primer]
            primer_sizes.add(spec.primer)

            if not args.quiet:
                print(f"{spec.name} ({slug})")
            style = args.groove_style or work["groove_style"] or default_style
            for model in build_all(
                spec, primer, types, work["projectiles"], work["lods"], style
            ):
                _write(model, args.output, args.quiet)
                written += 1

        # Primers are shared across cartridges, so they are emitted once per
        # size rather than once per calibre.
        if primer_sizes and not args.quiet:
            print("Primers (shared across cartridges)")
        for size in sorted(primer_sizes):
            for lod in (plan and list(plan.values())[0]["lods"]) or list(LODS):
                _write(build_primer(primer_specs[size], lod), args.output, args.quiet)
                written += 1

        if not args.quiet:
            print(f"\n{written} models written to {args.output}/")
        return 0

    except (SpecError, KeyError, ValueError) as exc:
        print(f"bulletgen: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
