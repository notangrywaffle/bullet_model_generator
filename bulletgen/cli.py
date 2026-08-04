"""Command line entry point.

The manifest is the primary interface: `bulletgen` with no arguments
regenerates the whole delivery set, which is the one-click case. Flags exist
for the other loop -- iterating on a single model while tuning it -- and narrow
what the manifest already declares rather than replacing it.

`bulletgen preview` builds the untextured preview set and serves the designer,
where stamp text, groove style, finish and projectile type can be changed with
the result visible immediately.

Regeneration is idempotent and cheap, because the real workflow is tweak,
regenerate, alt-tab to Blender, reimport.
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Dict, List, Optional

from . import build as builders
from .cases import DEFAULT_GROOVE_STYLE, GROOVE_STYLES
from .materials import FINISHES
from .naming import LODS
from .specs.loader import (
    NO_PRIMER,
    CartridgeSpec,
    SpecError,
    load_cartridges,
    load_primers,
    load_projectile_types,
)
from .stamp import DEFAULT_SIZE
from .variants import Variant, load_variants
from .stamp import StampSpec

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib  # type: ignore[no-redef]

DEFAULT_MANIFEST = "manifest.toml"
DEFAULT_OUTPUT = "exported_models"
PREVIEW_SUBDIR = "preview"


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
    only_cartridge: Optional[str] = None,
    only_projectile: Optional[str] = None,
    only_lod: Optional[int] = None,
) -> Dict[str, dict]:
    """Resolve the manifest and any narrowing flags into concrete work."""
    lods = [int(x) for x in manifest.get("lods", list(LODS))]
    if only_lod is not None:
        lods = [only_lod]
    for lod in lods:
        if lod not in LODS:
            raise SpecError(f"unknown lod {lod}, expected one of {list(LODS)}")

    plan: Dict[str, dict] = {}
    for slug, block in manifest.get("cartridges", {}).items():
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


def _fallback_variant(groove_style: Optional[str]) -> Variant:
    """Used when a manifest declares no variants at all.

    Keeps the plain generator usable without anyone having to invent a
    manufacturer first: an untagged, unstamped, brass case.
    """
    return Variant(
        slug="plain",
        name="Plain",
        groove_style=groove_style or DEFAULT_GROOVE_STYLE,
        finish="brass",
        stamp=StampSpec(),
    )


def _load_all():
    return load_cartridges(), load_primers(), load_projectile_types()


def cmd_generate(args) -> int:
    cartridges, primers, types = _load_all()
    manifest = load_manifest(args.manifest)
    plan = _plan(manifest, cartridges, args.cartridge, args.projectile, args.lod)
    variants = load_variants(manifest)

    if args.variant:
        if args.variant not in variants:
            raise SpecError(
                f"unknown variant {args.variant!r}; the manifest defines "
                f"{sorted(variants) or 'none'}"
            )
        variants = {args.variant: variants[args.variant]}
    if not variants:
        variants = {"plain": _fallback_variant(args.groove_style)}

    report = builders.BuildReport()
    primer_sizes = set()

    for slug, work in plan.items():
        spec = cartridges[slug]
        if spec.primer == NO_PRIMER:
            raise SpecError(
                f"{slug}: rimfire cartridges are not supported yet -- the "
                f"priming compound is in the rim, not a separate cup."
            )
        primer = primers[spec.primer]
        primer_sizes.add(spec.primer)

        applicable = [v for v in variants.values() if v.applies_to(slug)]
        if not applicable:
            continue
        if not args.quiet:
            names = ", ".join(v.slug for v in applicable)
            print(f"{spec.name} ({slug}) -- {names}")

        for variant in applicable:
            style = args.groove_style or variant.groove_style
            resolved = variant if not args.groove_style else _restyle(variant, style)
            builders.build_delivery(
                spec,
                primer,
                types,
                work["projectiles"],
                work["lods"],
                resolved,
                args.output,
                report,
                stamp_size=args.stamp_size,
            )
        builders.build_shared(
            spec, types, work["projectiles"], work["lods"], args.output, report
        )

    builders.build_primers(
        primers,
        primer_sizes,
        plan and list(plan.values())[0]["lods"] or list(LODS),
        args.output,
        report,
    )
    _summarise(report, args.output, args.quiet)
    return 0


def _restyle(variant: Variant, style: str) -> Variant:
    import dataclasses

    return dataclasses.replace(variant, groove_style=style)


def cmd_preview(args) -> int:
    from .server import serve

    cartridges, primers, types = _load_all()
    manifest = load_manifest(args.manifest)
    plan = _plan(manifest, cartridges, args.cartridge, None, args.lod)

    output = os.path.join(args.output, PREVIEW_SUBDIR)
    report = builders.BuildReport()
    primer_sizes = set()

    if not args.skip_build:
        for slug, work in plan.items():
            spec = cartridges[slug]
            primer = primers[spec.primer]
            primer_sizes.add(spec.primer)
            if not args.quiet:
                print(f"{spec.name} ({slug}) -- {len(GROOVE_STYLES)} groove styles")
            builders.build_preview(
                spec, primer, types, work["projectiles"], work["lods"], output, report
            )
            builders.build_shared(
                spec, types, work["projectiles"], work["lods"], output, report
            )
        builders.build_primers(
            primers,
            primer_sizes,
            plan and list(plan.values())[0]["lods"] or list(LODS),
            output,
            report,
        )
        _summarise(report, output, args.quiet)

    return serve(
        manifest_path=args.manifest,
        assets_dir=output,
        delivery_dir=args.output,
        port=args.port,
        open_browser=not args.no_browser,
    )


def _summarise(report: builders.BuildReport, output: str, quiet: bool) -> None:
    if quiet:
        return
    parts = [f"{report.models} models"]
    if report.textures:
        parts.append(f"{report.textures} textures")
    print(f"\n{' and '.join(parts)} written to {output}/")


def cmd_list(args) -> int:
    cartridges, primers, types = _load_all()
    variants = {}
    if os.path.exists(args.manifest):
        variants = load_variants(load_manifest(args.manifest))

    print("Cartridges:")
    for spec in cartridges.values():
        print(
            f"  {spec.slug:12} {spec.name:22} {spec.family:20} primer={spec.primer}"
        )
    print("Projectile types:")
    for ptype in types.values():
        print(f"  {ptype.slug:12} {ptype.name:22} nose={ptype.nose}")
    print("Groove styles:")
    for name in sorted(GROOVE_STYLES):
        marker = " (default)" if name == DEFAULT_GROOVE_STYLE else ""
        print(f"  {name}{marker}")
    print("Finishes:")
    for name in sorted(FINISHES):
        print(f"  {name}")
    print("Primers:")
    for primer in primers.values():
        print(f"  {primer.slug:12} {primer.name}")
    print("Variants (from the manifest):")
    for variant in variants.values() or []:
        scope = ", ".join(variant.cartridges) if variant.cartridges else "all"
        print(
            f"  {variant.slug:12} {variant.name:16} {variant.groove_style:10} "
            f"{variant.finish:8} [{scope}]"
        )
    if not variants:
        print("  none")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bulletgen",
        description=(
            "Generate ammunition models for Blender. Dimensions in millimetres, "
            "exported at 1 unit = 1 metre."
        ),
    )
    sub = parser.add_subparsers(dest="command")

    def common(p):
        p.add_argument("--manifest", default=DEFAULT_MANIFEST)
        p.add_argument("--output", default=DEFAULT_OUTPUT)
        p.add_argument("--cartridge", help="only this cartridge slug, e.g. 9x19")
        p.add_argument("--lod", type=int, choices=list(LODS))
        p.add_argument("--quiet", action="store_true")
        return p

    generate = common(sub.add_parser("generate", help="build the delivery set"))
    generate.add_argument("--projectile", help="only this projectile type, e.g. fmj")
    generate.add_argument("--variant", help="only this variant slug")
    generate.add_argument(
        "--groove-style",
        choices=sorted(GROOVE_STYLES),
        help=(
            "override every variant's groove style. Real cases vary here "
            "because the profile is the shape of the form tool that cut it; "
            "standards fix only the groove diameter and bounds."
        ),
    )
    generate.add_argument("--stamp-size", type=int, default=DEFAULT_SIZE)
    generate.set_defaults(func=cmd_generate)

    preview = common(sub.add_parser("preview", help="build preview assets and serve"))
    preview.add_argument("--port", type=int, default=8765)
    preview.add_argument("--no-browser", action="store_true")
    preview.add_argument(
        "--skip-build", action="store_true", help="serve without rebuilding assets"
    )
    preview.set_defaults(func=cmd_preview)

    listing = sub.add_parser("list", help="show everything available")
    listing.add_argument("--manifest", default=DEFAULT_MANIFEST)
    listing.set_defaults(func=cmd_list)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()

    # No subcommand means generate, so the one-click case stays one word.
    known = {"generate", "preview", "list"}
    if not argv or (argv[0] not in known and not argv[0].startswith("-h")):
        if argv and argv[0] in ("--help",):
            parser.print_help()
            return 0
        argv = ["generate"] + argv

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 1

    try:
        return args.func(args)
    except (SpecError, KeyError, ValueError, FileNotFoundError) as exc:
        print(f"bulletgen: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
