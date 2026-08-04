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


def make_handler(manifest_path: str, assets_dir: str, delivery_dir: str):
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=DESIGNER_DIR, **kwargs)

        def log_message(self, fmt, *args):  # quieter than the default
            if "POST" in (args[0] if args else ""):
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
            if self.path.split("?")[0] != "/api/variant":
                return self._json({"error": "unknown endpoint"}, 404)
            try:
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length) or b"{}")
                return self._json(_save(manifest_path, delivery_dir, payload))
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
