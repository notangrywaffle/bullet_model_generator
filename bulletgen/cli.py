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
from . import bundle
from .cases import DEFAULT_GROOVE_STYLE, GROOVE_STYLES
from .materials import DEFAULT_FINISH, DEFAULT_HULL, FINISHES, HULLS
from .naming import LODS
from .specs.loader import (
    NO_PRIMER,
    CartridgeSpec,
    Payload,
    SpecError,
    load_cartridges,
    load_loads,
    load_primers,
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
DEFAULT_SITE = "site"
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
    """Specs, primers, and the merged projectile-type / payload registry.

    One registry rather than two because they occupy the same slot everywhere
    downstream -- the manifest lists them under one key per cartridge and the
    filename scheme gives them the same field. See `loader.load_loads`.
    """
    return load_cartridges(), load_primers(), load_loads()


def _build_delivery_set(
    cartridges,
    primers,
    types,
    plan,
    variants,
    output: str,
    *,
    stamp_size: int = DEFAULT_SIZE,
    groove_style: Optional[str] = None,
    quiet: bool = False,
) -> builders.BuildReport:
    """Every variant of everything in the plan, fully resolved.

    Shared by `generate` and `site`: the archive the site offers has to be the
    same set `bulletgen` writes, or "download everything" would mean something
    different depending on where you got it.
    """
    report = builders.BuildReport()
    primer_sizes = set()

    for slug, work in plan.items():
        spec = cartridges[slug]
        # Rimfire has no primer at all -- the compound is spun into the rim --
        # so it contributes no primer model and passes None downstream.
        primer = None if spec.primer == NO_PRIMER else primers[spec.primer]
        if primer is not None:
            primer_sizes.add(spec.primer)

        applicable = [v for v in variants.values() if v.applies_to(slug)]
        if not applicable:
            continue
        if not quiet:
            names = ", ".join(v.slug for v in applicable)
            print(f"{spec.name} ({slug}) -- {names}")

        for variant in applicable:
            resolved = variant if not groove_style else _restyle(variant, groove_style)
            builders.build_delivery(
                spec,
                primer,
                types,
                work["projectiles"],
                work["lods"],
                resolved,
                output,
                report,
                stamp_size=stamp_size,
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
    return report


def _variants_for(manifest, args, groove_style=None):
    variants = load_variants(manifest)
    if getattr(args, "variant", None):
        if args.variant not in variants:
            raise SpecError(
                f"unknown variant {args.variant!r}; the manifest defines "
                f"{sorted(variants) or 'none'}"
            )
        variants = {args.variant: variants[args.variant]}
    if not variants:
        variants = {"plain": _fallback_variant(groove_style)}
    return variants


def cmd_generate(args) -> int:
    cartridges, primers, types = _load_all()
    manifest = load_manifest(args.manifest)
    plan = _plan(manifest, cartridges, args.cartridge, args.projectile, args.lod)
    variants = _variants_for(manifest, args, args.groove_style)

    report = _build_delivery_set(
        cartridges,
        primers,
        types,
        plan,
        variants,
        args.output,
        stamp_size=args.stamp_size,
        groove_style=args.groove_style,
        quiet=args.quiet,
    )
    _summarise(report, args.output, args.quiet)
    return 0


def _restyle(variant: Variant, style: str) -> Variant:
    import dataclasses

    return dataclasses.replace(variant, groove_style=style)


def _build_preview_set(args, cartridges, primers, types, plan) -> str:
    """Build the preview geometry and the bundles over it. Returns the directory.

    Shared by `preview` and `site` so the two cannot diverge: whatever the
    designer loads locally is byte-for-byte what gets deployed. Bundles land
    under the preview directory rather than beside it, which means the local
    server reaches them through the `/models/` mount it already has and needs
    no new route.
    """
    output = os.path.join(args.output, PREVIEW_SUBDIR)
    if args.skip_build:
        return output

    report = builders.BuildReport()
    primer_sizes = set()

    for slug, work in plan.items():
        spec = cartridges[slug]
        primer = None if spec.primer == NO_PRIMER else primers[spec.primer]
        if primer is not None:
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
    # What every model measures, alongside the geometry it measures. Written
    # here because this is the pass that has the built meshes in hand.
    builders.write_metrics(output, report)

    # After the geometry, never before: a bundle reads the OBJs back off disk.
    bundles = bundle.write_bundles(
        output, cartridges, primers, plan, sorted(GROOVE_STYLES)
    )
    if not args.quiet and bundles:
        total = sum(os.path.getsize(p) for p in bundles)
        print(f"{len(bundles)} bundles, {total / 1e6:.1f} MB")
    return output


def cmd_preview(args) -> int:
    from .server import serve

    cartridges, primers, types = _load_all()
    manifest = load_manifest(args.manifest)
    plan = _plan(manifest, cartridges, args.cartridge, None, args.lod)

    output = _build_preview_set(args, cartridges, primers, types, plan)

    return serve(
        manifest_path=args.manifest,
        assets_dir=output,
        delivery_dir=args.output,
        port=args.port,
        open_browser=not args.no_browser,
    )


def cmd_site(args) -> int:
    import tempfile

    from .site import emit

    cartridges, primers, types = _load_all()
    manifest = load_manifest(args.manifest)
    plan = _plan(manifest, cartridges, args.cartridge, None, args.lod)

    preview_dir = _build_preview_set(args, cartridges, primers, types, plan)

    # The complete set goes into the site as one prebuilt zip. Built into a
    # temporary directory rather than into --output, so that emitting a site
    # never quietly rewrites the delivery set someone is working against.
    with tempfile.TemporaryDirectory() as work:
        delivery = None
        if not args.no_full_archive:
            variants = _variants_for(manifest, args)
            _build_delivery_set(
                cartridges, primers, types, plan, variants, work, quiet=True
            )
            delivery = work
        emit(
            site_dir=args.site,
            preview_dir=preview_dir,
            manifest_path=args.manifest,
            plan=plan,
            styles=sorted(GROOVE_STYLES),
            delivery_dir=delivery,
            with_models=args.with_models,
            quiet=args.quiet,
        )
    return 0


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
    for load in types.values():
        if isinstance(load, Payload):
            continue
        print(f"  {load.slug:12} {load.name:22} nose={load.nose}")
    print("Shotshell payloads:")
    for load in types.values():
        if not isinstance(load, Payload):
            continue
        print(
            f"  {load.slug:12} {load.name:22} {load.form:8} "
            f"wad={load.wad:5} crimp={load.crimp}"
        )
    print("Groove styles:")
    for name in sorted(GROOVE_STYLES):
        marker = " (default)" if name == DEFAULT_GROOVE_STYLE else ""
        print(f"  {name}{marker}")
    print("Finishes (head and primer metal):")
    for name in sorted(FINISHES):
        marker = " (default)" if name == DEFAULT_FINISH else ""
        print(f"  {name}{marker}")
    print("Hull colours (shotshell tube):")
    for name in sorted(HULLS):
        marker = " (default)" if name == DEFAULT_HULL else ""
        print(f"  {name}{marker}")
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

    site = common(sub.add_parser("site", help="emit a deployable static site"))
    site.add_argument("--site", default=DEFAULT_SITE, help="output directory")
    site.add_argument(
        "--skip-build", action="store_true", help="reuse the existing preview assets"
    )
    site.add_argument(
        "--no-full-archive",
        action="store_true",
        help=(
            "skip the prebuilt zip of the complete delivery set. It is the "
            "slowest part of the build, so this is worth having while iterating "
            "on the page itself."
        ),
    )
    site.add_argument(
        "--with-models",
        action="store_true",
        help=(
            "also copy the loose preview OBJs. The designer reads geometry from "
            "the bundles and does not need them; this is for being able to curl "
            "one off a deployed site."
        ),
    )
    site.set_defaults(func=cmd_site)

    listing = sub.add_parser("list", help="show everything available")
    listing.add_argument("--manifest", default=DEFAULT_MANIFEST)
    listing.set_defaults(func=cmd_list)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()

    # No subcommand means generate, so the one-click case stays one word. Every
    # subcommand must be listed here as well as in the parser, or the shim below
    # rewrites `bulletgen site` into `generate site` and fails confusingly.
    known = {"generate", "preview", "site", "list"}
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
