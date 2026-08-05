"""The local preview server.

Almost all of this is static file serving. A server exists at all because
`fetch()` from a `file://` page is blocked, so the designer cannot lazily load
models without one -- the "no server" goal from CLAUDE.md softens to "no
backend logic", with exactly one exception.

That exception is **write-back**: a POST that appends a finished variant to the
manifest and renders its headstamp maps. It is what turns the designer from a
thing you copy values out of into a thing that finishes the job, and it is the
reason this is a `bulletgen` subcommand rather than a bare `http.server`.

It is also the only thing here that `bulletgen site` cannot reproduce, which is
why the static designer offers "copy the manifest block" instead. Everything
else this serves, that build bakes to a file: the catalogue becomes
`catalogue.json`, and the download is assembled in the browser from a bundle in
both modes. Keeping those identical is deliberate -- two zip builders would
drift, and the one on the public site is the one nobody would notice breaking.

Bound to localhost. It writes into the working tree, so it is not something to
expose.
"""

from __future__ import annotations

import http.server
import json
import os
import socketserver
import threading
import webbrowser
from typing import Optional

from . import build as builders
from .cases import GROOVE_STYLES
from .materials import (
    DEFAULT_FINISH,
    FINISHES,
    HULLS,
    MATERIALS,
    SEMANTIC_CASE,
    SEMANTIC_HULL,
    resolve,
)
from .specs.loader import SpecError, load_cartridges, load_primers
from .variants import (
    MARKING_INKS,
    from_payload,
    load_variants,
    primer_fraction,
    to_toml_block,
)

DEFAULT_MANIFEST = "manifest.toml"

DESIGNER_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "designer"
)


def _hex(rgb) -> str:
    return "#" + "".join(f"{int(round(c * 255)):02x}" for c in rgb)


def _ink_name(rgb) -> str:
    """Which named ink this triple is. The catalogue speaks slugs, not RGB."""
    for name, value in MARKING_INKS.items():
        if tuple(value) == tuple(rgb):
            return name
    return "white"


def _parts_for(spec) -> list:
    """The `part` values present in this cartridge's bundle, in display order."""
    shared = ["payload", "wad"] if spec.is_shotshell else ["projectile"]
    return ["round", "case"] + shared


def _catalogue(
    manifest_path: str, *, save: bool = True, full_archive: Optional[dict] = None
) -> dict:
    """Everything the designer needs to populate its controls.

    `save` is what distinguishes the two modes the designer runs in. Served
    live it is true and the Save button writes the manifest; baked to
    `catalogue.json` by `bulletgen site` it is false and the button copies a
    TOML block to the clipboard instead. That one flag is the *entire*
    difference -- the static build ships the same JavaScript, fetching the same
    relative URLs -- which is what stops the two drifting into separate
    designers.
    """
    from .cli import load_manifest

    cartridges = load_cartridges()
    primers = load_primers()
    manifest = load_manifest(manifest_path) if os.path.exists(manifest_path) else {}
    plan = manifest.get("cartridges", {})
    variants = load_variants(manifest)

    return {
        "capabilities": {
            "saveToManifest": save,
            "manifest": os.path.basename(manifest_path),
            # Where to find the complete delivery set, when one was built
            # alongside: an index naming the pieces, how many there are and how
            # many bytes in total, so the button can say what it is about to
            # fetch before it starts. Null under `bulletgen preview`, where the
            # same set is already sitting in exported_models/.
            "fullArchive": full_archive,
        },
        "cartridges": [
            {
                "slug": spec.slug,
                "name": spec.name,
                "family": spec.family,
                "projectiles": list(plan.get(spec.slug, {}).get("projectiles", [])),
                # The published figure the metrics overlay holds the measured
                # one up against. Only the assembled round is comparable with
                # it -- a bare case is a part of a round, not a short one.
                "overallLength": spec.value("overall_length"),
                "widestDiameter": spec.widest_diameter,
                # The stamp layout needs to know how much of the head the
                # primer hides, so the designer can draw the same guide.
                # Zero on a rimfire: no primer, so the whole head takes stamp.
                "primerFraction": primer_fraction(
                    spec, primers.get(spec.primer)
                ),
                # Which parts the bundle holds. Emitted rather than hardcoded
                # in JS, because it now varies by archetype: a metallic round
                # ships a projectile and a shell ships a payload and a wad.
                "parts": _parts_for(spec),
            }
            for spec in cartridges.values()
            if spec.slug in plan
        ],
        "grooveStyles": sorted(GROOVE_STYLES),
        # Colours come from the palette rather than being duplicated in JS, so
        # a finish tweak shows up in the designer without touching two files.
        "finishes": {
            name: {
                material: _hex(resolve(material, name).diffuse)
                for material in SEMANTIC_CASE
            }
            for name in sorted(FINISHES)
        },
        # The other half of what used to be one dropdown. Same shape as
        # `finishes` deliberately, so the designer merges the two with a spread
        # rather than special-casing either.
        "hulls": {
            name: {
                material: _hex(resolve(material, DEFAULT_FINISH, name).diffuse)
                for material in SEMANTIC_HULL
            }
            for name in sorted(HULLS)
        },
        # Named inks, served rather than mirrored: the designer needs the two
        # hexes to draw with, and reading them from here keeps the table in one
        # language. Adding a third ink is then a Python change alone.
        "inks": {name: _hex([c / 255.0 for c in rgb]) for name, rgb in MARKING_INKS.items()},
        # Every concrete material, rather than the handful the projectiles
        # happened to use when this was written. A hardcoded list goes stale
        # silently: a new type with a red tip renders in the viewer's fallback
        # colour and looks like a shading bug rather than a missing entry.
        "materials": {name: _hex(mat.diffuse) for name, mat in MATERIALS.items()},
        "variants": [
            {
                "slug": v.slug,
                "name": v.name,
                "grooveStyle": v.groove_style,
                "finish": v.finish,
                "hull": v.hull,
                "cartridges": v.cartridges,
                # Both of these were missing, and both are load-bearing: the
                # designer could not show a shipped shell's print, and reloading
                # a load-scoped variant silently widened it to every load.
                "projectiles": v.projectiles,
                "marking": {
                    "brand": v.marking.brand,
                    "calibre": v.marking.calibre,
                    "detail": v.marking.detail,
                    "fontSize": v.marking.font_size,
                    "ink": _ink_name(v.marking.ink),
                    "ribs": v.marking.ribs,
                    "inkMode": v.marking.ink_mode,
                    "sideways": v.marking.sideways,
                },
                "stamp": {
                    "manufacturer": v.stamp.manufacturer,
                    "calibre": v.stamp.calibre,
                    "year": v.stamp.year,
                    "natoCross": v.stamp.nato_cross,
                    "textRadius": v.stamp.text_radius,
                    "fontSize": v.stamp.font_size,
                    "depth": v.stamp.depth,
                },
            }
            for v in variants.values()
        ],
    }


def _append_variant(manifest_path: str, block: str, slug: str) -> None:
    """Append a variant to the manifest, refusing to clobber an existing one.

    Appending rather than rewriting keeps the file's hand-authored shape and
    comments intact; a write-back that reformatted everything would make its
    diffs unreadable.
    """
    from .cli import load_manifest

    existing = load_variants(load_manifest(manifest_path))
    if slug in existing:
        raise SpecError(
            f"variant {slug!r} already exists in {manifest_path}. Rename it, or "
            f"edit the existing block by hand -- overwriting would discard "
            f"whatever else is in there."
        )
    with open(manifest_path, "a", encoding="utf-8") as stream:
        stream.write("\n" + block)


def _save(manifest_path: str, delivery_dir: str, payload: dict) -> dict:
    variant = from_payload(payload)
    _append_variant(manifest_path, to_toml_block(variant), variant.slug)

    cartridges = load_cartridges()
    primers = load_primers()
    report = builders.BuildReport()
    written = []
    for spec in cartridges.values():
        if not variant.applies_to(spec.slug):
            continue
        maps = builders.render_stamp_maps(
            spec, primers.get(spec.primer), variant, delivery_dir
        )
        written.extend(maps.values())

    return {
        "ok": True,
        "slug": variant.slug,
        "textures": written,
        "message": (
            f"Saved variant {variant.slug!r} to the manifest and rendered "
            f"{len(written)} maps. Run `bulletgen` to build its models."
        ),
    }


def make_handler(manifest_path: str, assets_dir: str, delivery_dir: str):
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=DESIGNER_DIR, **kwargs)

        def log_message(self, fmt, *args):  # quieter than the default
            # send_error() reaches this through log_error() with an HTTPStatus
            # as args[0] rather than a request line, so coerce before matching.
            # Without it every 404 raises TypeError inside the handler and takes
            # the request thread down with a traceback -- which includes both the
            # favicon a browser always asks for and the missing-model path the
            # designer relies on to show "run `bulletgen preview` to build it".
            if args and "POST" in str(args[0]):
                super().log_message(fmt, *args)

        def end_headers(self):
            # Never cache anything from the preview server.
            #
            # The whole loop this exists for is tweak -> regenerate -> look, and
            # `SimpleHTTPRequestHandler` sends `Last-Modified` with no
            # `Cache-Control`, which lets a browser hold a bundle across a
            # rebuild on its own heuristics. That failure is invisible in the
            # worst way: the page is fine, the zip is fine on disk, and the
            # model on screen is simply an old one. This is a dev server on
            # localhost, so there is nothing to trade away by refusing.
            self.send_header("Cache-Control", "no-store, must-revalidate")
            super().end_headers()

        def translate_path(self, path):
            # Models live outside the designer directory, so they are mounted
            # rather than copied -- a rebuild should not need a second copy step.
            clean = path.split("?", 1)[0].split("#", 1)[0]
            if clean.startswith("/models/"):
                return os.path.join(assets_dir, *clean[len("/models/"):].split("/"))
            return super().translate_path(path)

        def _json(self, payload, status=200):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            # Named for the file the static build writes rather than as an
            # `/api/` route, so the designer fetches the same relative URL in
            # both modes and there is no endpoint to special-case.
            if self.path.split("?")[0] == "/catalogue.json":
                try:
                    return self._json(_catalogue(manifest_path))
                except Exception as exc:  # surfaced in the page, not the console
                    return self._json({"error": str(exc)}, 500)
            return super().do_GET()

        def do_POST(self):
            route = self.path.split("?")[0]
            try:
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length) or b"{}")
            except Exception as exc:
                return self._json({"error": f"bad request body: {exc}"}, 400)

            try:
                # Write-back is the only thing here the static site cannot do,
                # and so the only POST that survives. The download is built in
                # the browser from a bundle in both modes -- one implementation,
                # one set of tests, and no chance of the two disagreeing about
                # what a delivery set contains.
                if route == "/api/variant":
                    return self._json(_save(manifest_path, delivery_dir, payload))
                return self._json({"error": "unknown endpoint"}, 404)
            except Exception as exc:
                return self._json({"error": str(exc)}, 400)

    return Handler


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def serve(
    manifest_path: str,
    assets_dir: str,
    delivery_dir: str,
    port: int = 8765,
    open_browser: bool = True,
) -> int:
    if not os.path.isdir(DESIGNER_DIR):
        raise SpecError(f"designer not found at {DESIGNER_DIR}")

    handler = make_handler(manifest_path, assets_dir, delivery_dir)
    url = f"http://127.0.0.1:{port}/"
    with _Server(("127.0.0.1", port), handler) as httpd:
        print(f"\nDesigner running at {url}")
        print("Ctrl-C to stop.")
        if open_browser:
            threading.Timer(0.5, lambda: webbrowser.open(url)).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nstopped")
    return 0
