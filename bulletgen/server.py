"""The local preview server.

Almost all of this is static file serving. A server exists at all because
`fetch()` from a `file://` page is blocked, so the designer cannot lazily load
models without one -- the "no server" goal from CLAUDE.md softens to "no
backend logic", with exactly one exception.

That exception is **write-back**: a POST that appends a finished variant to the
manifest and renders its headstamp maps. It is what turns the designer from a
thing you copy values out of into a thing that finishes the job, and it is the
reason this is a `bulletgen` subcommand rather than a bare `http.server`.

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
    CASE_BODY,
    CASE_HEAD,
    FINISHES,
    MATERIALS,
    PRIMER_CUP,
    resolve,
)
from .specs.loader import SpecError, load_cartridges, load_primers
from .variants import from_payload, load_variants, to_toml_block

DEFAULT_MANIFEST = "manifest.toml"

DESIGNER_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "designer"
)


def _hex(rgb) -> str:
    return "#" + "".join(f"{int(round(c * 255)):02x}" for c in rgb)


def _catalogue(manifest_path: str) -> dict:
    """Everything the designer needs to populate its controls."""
    from .cli import load_manifest

    cartridges = load_cartridges()
    primers = load_primers()
    manifest = load_manifest(manifest_path) if os.path.exists(manifest_path) else {}
    plan = manifest.get("cartridges", {})
    variants = load_variants(manifest)

    return {
        "cartridges": [
            {
                "slug": spec.slug,
                "name": spec.name,
                "family": spec.family,
                "projectiles": list(plan.get(spec.slug, {}).get("projectiles", [])),
                # The stamp layout needs to know how much of the head the
                # primer hides, so the designer can draw the same guide.
                "primerFraction": (
                    primers[spec.primer].value("diameter")
                    / spec.value("rim_diameter")
                ),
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
                for material in (CASE_BODY, CASE_HEAD, PRIMER_CUP)
            }
            for name in sorted(FINISHES)
        },
        "materials": {
            name: _hex(MATERIALS[name].diffuse)
            for name in ("copper", "lead", "steel", "tip-black", "polymer", "nickel")
        },
        "variants": [
            {
                "slug": v.slug,
                "name": v.name,
                "grooveStyle": v.groove_style,
                "finish": v.finish,
                "cartridges": v.cartridges,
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
            spec, primers[spec.primer], variant, delivery_dir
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
"""


def _download(payload: dict) -> tuple:
    """Build one cartridge in one variant into a zip, in memory.

    Generated on demand rather than served from the prebuilt set, so the zip
    matches whatever is on screen -- including a design that has not been saved
    to the manifest yet. A single cartridge takes well under a second, which is
    why this is worth doing live even though the preview deliberately is not.
    """
    import io
    import tempfile
    import zipfile

    from .cli import load_manifest
    from .specs.loader import load_projectile_types

    slug = payload.get("cartridge")
    cartridges = load_cartridges()
    if slug not in cartridges:
        raise SpecError(f"unknown cartridge {slug!r}")
    spec = cartridges[slug]

    # An unsaved design has no slug yet; the zip should still work.
    slug_for_variant = payload.get("slug") or "custom"
    variant = from_payload(
        {
            **payload,
            "slug": slug_for_variant,
            "name": payload.get("name") or slug_for_variant,
        }
    )
    primers = load_primers()
    primer = primers[spec.primer]
    types = load_projectile_types()

    manifest = load_manifest(DEFAULT_MANIFEST) if os.path.exists(DEFAULT_MANIFEST) else {}
    wanted = list(
        manifest.get("cartridges", {}).get(slug, {}).get("projectiles", [])
    ) or list(types)
    lods = [int(x) for x in manifest.get("lods", [0, 1])]

    report = builders.BuildReport()
    with tempfile.TemporaryDirectory() as work:
        builders.build_delivery(
            spec, primer, types, wanted, lods, variant, work, report
        )
        builders.build_shared(spec, types, wanted, lods, work, report)
        builders.build_primers(primers, [spec.primer], lods, work, report)

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in sorted(os.listdir(work)):
                archive.write(os.path.join(work, name), name)
            archive.writestr(
                "README.txt", README.format(cartridge=spec.name, variant=variant.name)
            )

    return f"{slug}_{variant.slug}.zip", buffer.getvalue()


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
            if self.path.split("?")[0] == "/api/catalogue":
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
                if route == "/api/variant":
                    return self._json(_save(manifest_path, delivery_dir, payload))
                if route == "/api/download":
                    filename, body = _download(payload)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header(
                        "Content-Disposition", f'attachment; filename="{filename}"'
                    )
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    return self.wfile.write(body)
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
