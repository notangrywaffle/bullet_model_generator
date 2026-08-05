"""The deployable directory `bulletgen site` emits.

Nothing here renders anything -- these are the checks that catch a deployment
that looks fine locally and is broken once served. All three of the failures
this guards against are silent: a missing stylesheet reads as a CSS bug, an
absolute URL only breaks under a subpath, and a stale `saveToManifest` gives
the visitor a button that does nothing.
"""

import json
import os
import re
import zipfile

import pytest

from bulletgen.bundle import BUNDLE_MANIFEST
from bulletgen.cli import build_parser, main

MANIFEST = "manifest.toml"


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    """One real build, shared: it is the slow part of this file."""
    root = tmp_path_factory.mktemp("out")
    out = str(root / "site")
    code = main(
        [
            "site",
            "--manifest", MANIFEST,
            "--output", str(root / "models"),
            "--site", out,
            "--cartridge", "9x19",
            "--quiet",
        ]
    )
    assert code == 0
    return out


def test_the_designer_arrives_whole(site):
    """Copy the directory, not a list -- a list goes stale silently."""
    for name in (
        "index.html",
        "designer.js",
        "designer.css",
        "viewer.js",
        "stamp.js",
        "zip.js",
        "png.js",
        "manifest.js",
        "delivery.js",
        "catalogue.json",
        os.path.join("vendor", "three.module.js"),
        os.path.join("vendor", "OBJLoader.js"),
        os.path.join("vendor", "fonts", "arimo-bold.ttf"),
    ):
        assert os.path.exists(os.path.join(site, name)), f"{name} did not land"


def test_everything_index_html_references_is_present(site):
    """The build must not need to know what index.html happens to link."""
    with open(os.path.join(site, "index.html"), encoding="utf-8") as stream:
        html = stream.read()

    referenced = re.findall(r'(?:src|href)="\./([^"]+)"', html)
    assert referenced, "found no local references at all -- has the markup changed?"
    for name in referenced:
        assert os.path.exists(os.path.join(site, name)), f"{name} is referenced but absent"


def test_no_probe_files_are_published(site):
    """The parity tests write probes into the designer directory."""
    for directory, _, files in os.walk(site):
        for name in files:
            assert not name.startswith("_"), f"{name} should not be deployed"
            assert not name.endswith(".py")


def test_the_catalogue_says_write_back_is_unavailable(site):
    with open(os.path.join(site, "catalogue.json"), encoding="utf-8") as stream:
        catalogue = json.load(stream)
    assert catalogue["capabilities"]["saveToManifest"] is False
    assert catalogue["cartridges"], "a site with no cartridges has nothing to show"
    assert catalogue["variants"], "the shipped manufacturers should still be loadable"


def test_bundles_are_present_and_readable(site):
    bundles = os.path.join(site, "models", "bundles")
    names = sorted(os.listdir(bundles))
    assert names, "no bundles were copied"
    assert all(n.endswith(".zip") for n in names)

    for name in names:
        with zipfile.ZipFile(os.path.join(bundles, name)) as archive:
            assert BUNDLE_MANIFEST in archive.namelist()
            manifest = json.loads(archive.read(BUNDLE_MANIFEST))
            assert manifest["entries"]


def test_the_full_set_is_split_into_servable_pieces(site):
    """Every piece holds part of the set, and the union is the whole thing.

    The per-cartridge Download is assembled in the browser from what is on
    screen; this is the published set, built by the pipeline, so its headstamp
    maps are Pillow's. If the two ever meant different things, "download
    everything" would be a lie.
    """
    from bulletgen.site import FULL_INDEX, FULL_SUBDIR, README_PIECE

    full = os.path.join(site, "models", FULL_SUBDIR)
    with open(os.path.join(full, FULL_INDEX), encoding="utf-8") as stream:
        index = json.load(stream)

    assert index["pieces"], "the set was split into nothing"

    # The index is what the browser trusts instead of guessing filenames, so it
    # has to describe what is actually on disk.
    on_disk = {n for n in os.listdir(full) if n.endswith(".zip")}
    assert {p["name"] for p in index["pieces"]} == on_disk
    for piece in index["pieces"]:
        assert os.path.getsize(os.path.join(full, piece["name"])) == piece["bytes"]
    assert index["totalBytes"] == sum(p["bytes"] for p in index["pieces"])

    names = set()
    for piece in index["pieces"]:
        with zipfile.ZipFile(os.path.join(full, piece["name"])) as archive:
            assert archive.testzip() is None, f"{piece['name']} failed its CRC check"
            members = archive.namelist()
            # A name in two pieces would silently duplicate in the merge.
            assert not (names & set(members)), f"{piece['name']} overlaps another piece"
            names.update(members)

    assert "README.txt" in names
    with zipfile.ZipFile(os.path.join(full, README_PIECE)) as archive:
        assert "1 Blender unit = 1 metre" in archive.read("README.txt").decode()

    objs = {n for n in names if n.endswith(".obj")}
    assert objs, "the pieces carry no models"
    for name in objs:
        assert name[: -len(".obj")] + ".mtl" in names, f"{name} has no MTL beside it"

    # Built for one cartridge by the fixture, across every variant that applies.
    assert any("_case_federal_" in n for n in objs)
    assert any(n.endswith(".png") for n in names), "headstamp maps are missing"


def test_every_delivery_filename_lands_in_a_piece():
    """`_piece_for` must accept every name shape the set can contain.

    No fixture, because this is about names rather than bytes -- and because
    the fixture builds one metallic cartridge, which is exactly how a shotshell
    slipped past. The marking map is not a `ModelName`: like the headstamp it
    carries a variant and no LOD, so `ModelName.parse` rejects it, and the
    build failed on the first 12-gauge with `has no lod field`.

    A map belongs with the case it is painted on, so both maps and the case
    have to agree on a piece -- otherwise the browser stitches a set whose
    MTL references a texture in a file it never fetched.
    """
    from bulletgen.naming import headstamp_filename, marking_filename
    from bulletgen.site import PRIMERS_PIECE, _piece_for

    case = _piece_for("12ga_case_federal-shell_lod0.obj")
    assert case == "12ga_federal-shell.zip"

    for name in (
        headstamp_filename("12ga", "federal-shell"),
        headstamp_filename("12ga", "federal-shell", kind="normal"),
        marking_filename("12ga", "federal-shell"),
        "12ga_round_00buck_federal-shell_lod0.obj",
    ):
        assert _piece_for(name) == case, f"{name} was split away from its case"

    # Shared parts stay shared: a payload and a wad carry no variant, so they
    # belong to the cartridge rather than to one manufacturer.
    for name in ("12ga_payload_00buck_lod0.obj", "12ga_wad_00buck_lod0.obj"):
        assert _piece_for(name) == "12ga_projectiles.zip"
    assert _piece_for("primer_209_lod0.obj") == PRIMERS_PIECE


def test_the_catalogue_points_at_the_piece_index(site):
    from bulletgen.site import FULL_ARCHIVE

    with open(os.path.join(site, "catalogue.json"), encoding="utf-8") as stream:
        capabilities = json.load(stream)["capabilities"]

    full = capabilities["fullArchive"]
    assert full["archive"] == FULL_ARCHIVE
    assert os.path.exists(os.path.join(site, full["index"]))
    assert full["pieces"] > 1, "the whole point is that it is more than one file"
    assert full["bytes"] > 0


def test_nothing_emitted_exceeds_what_a_host_will_serve(site):
    """The regression guard for the bug that prompted all of this.

    A single 39 MB archive shipped for a while and 413'd on every request, so
    the download button on the deployed site had never once worked. Any file
    over the limit is now a build failure; this checks the tree it produced.
    """
    from bulletgen.site import _oversized

    assert _oversized(site) == []


def test_the_size_guard_catches_an_oversized_file(site, tmp_path):
    """...and that it would actually notice. A guard nobody tests is a comment."""
    from bulletgen.site import MAX_SERVED_BYTES, _oversized

    planted = os.path.join(site, "models", "toobig.bin")
    try:
        with open(planted, "wb") as stream:
            stream.write(b"\0" * (MAX_SERVED_BYTES + 1))
        assert _oversized(site) == [os.path.join("models", "toobig.bin")]
    finally:
        os.remove(planted)
    assert _oversized(site) == []


REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMMITTED_SITE = os.path.join(REPO, "site")


def test_the_committed_site_is_not_stale():
    """`site/` is build output that lives in version control, so it can rot.

    Committing it is what makes `git pull` on another machine produce a
    deployable page. The cost is that every file in it except catalogue.json is
    a copy of something in `tools/designer/`, and nothing stops the two
    diverging -- edit the designer, forget to rebuild, and the deployed page
    keeps serving the old one. That failure is silent and survives review,
    because the diff looks complete.

    So: if the committed copy exists, it must match its source. Skipped when it
    does not, which is only true if someone has deleted it.
    """
    if not os.path.isdir(COMMITTED_SITE):
        pytest.skip("site/ has not been built -- run scripts/build-site.sh")

    from bulletgen.site import IGNORED

    stale = []
    for directory, dirnames, filenames in os.walk(DESIGNER := os.path.join(
        REPO, "tools", "designer"
    )):
        ignored = IGNORED(directory, dirnames + filenames)
        dirnames[:] = [d for d in dirnames if d not in ignored]
        for name in filenames:
            if name in ignored:
                continue
            rel = os.path.relpath(os.path.join(directory, name), DESIGNER)
            deployed = os.path.join(COMMITTED_SITE, rel)
            if not os.path.exists(deployed):
                stale.append(f"{rel} is missing from site/")
                continue
            with open(os.path.join(directory, name), "rb") as a, open(deployed, "rb") as b:
                if a.read() != b.read():
                    stale.append(f"{rel} differs from tools/designer/{rel}")

    assert not stale, (
        "the committed site/ is out of date -- run scripts/build-site.sh:\n  "
        + "\n  ".join(stale)
    )


def test_preview_mode_offers_no_full_archive():
    """Locally the same set is already in exported_models/; a link would be odd."""
    from bulletgen.server import _catalogue

    assert _catalogue(MANIFEST)["capabilities"]["fullArchive"] is None


def test_no_javascript_fetches_an_absolute_path(site):
    """Absolute URLs work at the root and break under a subpath.

    `bulletgen preview` serves the page at `/`, so `/models/x` resolves and
    nothing complains. Hosted at `example.net/bulletgen/` the same URL reaches
    for the wrong origin path and every model 404s -- which is why this is
    checked against the *emitted* files rather than trusted to review.
    """
    offenders = []
    for name in sorted(os.listdir(site)):
        if not name.endswith(".js"):
            continue
        with open(os.path.join(site, name), encoding="utf-8") as stream:
            for number, line in enumerate(stream, 1):
                if re.search(r"""fetch\(\s*['"`]/""", line):
                    offenders.append(f"{name}:{number}: {line.strip()}")
    assert not offenders, "absolute fetch paths break subpath hosting:\n" + "\n".join(
        offenders
    )


def test_every_import_resolves_to_a_real_export(site):
    """A renamed export fails at load time, in the browser, with a blank page.

    The DOM-free modules are exercised under node by the parity tests, but
    `designer.js` and `viewer.js` cannot be imported there -- they need a
    document and a WebGL context. This links the graph statically instead, which
    is enough to catch the mistake that actually happens: renaming an export and
    missing one of its callers.
    """
    exports = {}
    sources = {}
    for name in sorted(os.listdir(site)):
        if not name.endswith(".js"):
            continue
        with open(os.path.join(site, name), encoding="utf-8") as stream:
            sources[name] = stream.read()
        exports[name] = set(
            re.findall(
                r"^export\s+(?:async\s+)?(?:function|class|const|let|var)\s+(\w+)",
                sources[name],
                re.M,
            )
        )

    problems = []
    for name, source in sources.items():
        for names, target in re.findall(
            r"import\s*\{([^}]+)\}\s*from\s*'\./([\w.]+)'", source
        ):
            if target not in exports:
                problems.append(f"{name} imports from missing ./{target}")
                continue
            for symbol in (n.strip().split(" as ")[0] for n in names.split(",")):
                if symbol and symbol not in exports[target]:
                    problems.append(f"{name} imports {symbol!r}, not exported by {target}")

    assert not problems, "\n".join(problems)


def test_site_is_a_known_subcommand():
    """Missing from `known` in main(), `bulletgen site` becomes `generate site`."""
    args = build_parser().parse_args(["site", "--site", "somewhere"])
    assert args.site == "somewhere"

    # The no-subcommand shim must not swallow it.
    from bulletgen import cli

    source = open(cli.__file__, encoding="utf-8").read()
    known = re.search(r"known = \{([^}]*)\}", source).group(1)
    assert '"site"' in known


def test_every_element_the_designer_asks_for_exists():
    """`$('missing')` returns null, and the listener registration throws.

    Which would be survivable if it failed loudly, and it does not: the throw
    happens inside `bind()`, so every control registered *after* the missing one
    silently stops working while the page still loads and still renders. A typo
    in an id is therefore an invisible half-dead UI, and the only cheap way to
    catch it is to check the two files agree about what exists.
    """
    designer = os.path.join(REPO, "tools", "designer")
    with open(os.path.join(designer, "designer.js"), encoding="utf-8") as stream:
        wanted = set(re.findall(r"\$\('([a-z0-9-]+)'\)", stream.read()))
    with open(os.path.join(designer, "index.html"), encoding="utf-8") as stream:
        present = set(re.findall(r'id="([^"]+)"', stream.read()))

    assert wanted, "found no element lookups at all -- has designer.js changed shape?"
    missing = sorted(wanted - present)
    assert not missing, f"designer.js asks for ids index.html does not define: {missing}"


def test_the_logo_never_reaches_the_manifest():
    """A silent-data-loss path, pinned rather than commented.

    An uploaded logo exists only in the visitor's browser: it goes into the zip
    downloaded from the page and `bulletgen` cannot reproduce it. That is an
    accepted divergence, and what keeps it safe is that no manifest ever claims
    it -- so a variant saved with a logo builds without one rather than building
    something the pipeline quietly drops on the floor.
    """
    from bulletgen.variants import MARKING_KEYS

    assert not [k for k in MARKING_KEYS if "logo" in k], (
        "the manifest gained a logo key, which the pipeline cannot honour"
    )

    designer = os.path.join(REPO, "tools", "designer")
    with open(os.path.join(designer, "manifest.js"), encoding="utf-8") as stream:
        # Comments stripped: the module says at length why there is no logo
        # field, and that prose is the opposite of the thing being guarded
        # against. What must not appear is a logo in the emitted TOML.
        code = re.sub(r"//.*", "", stream.read())
    assert "logo" not in code, "toTomlBlock emits a logo; it must not be serialisable"

    # And the page has to say so, because the divergence is the visitor's to
    # know about rather than ours to keep quiet.
    with open(os.path.join(designer, "index.html"), encoding="utf-8") as stream:
        assert 'id="hint-logo"' in stream.read()
