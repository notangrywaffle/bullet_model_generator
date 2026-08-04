"""Cross-language parity for the manifest block the designer writes.

On the static site there is no server to append a variant, so the designer
builds the TOML itself and the user pastes it in. That makes
`tools/designer/manifest.js` a second implementation of
`variants.to_toml_block`, and a divergence here does not fail loudly -- it
produces a block that parses but describes a slightly different variant, so the
models the user later builds do not match what they designed.

The omit-if-default rules are the whole risk, so the cases below sit on every
one of those boundaries.
"""

import json

import pytest

from bulletgen.naming import NamingError, validate_slug
from bulletgen.specs.loader import SpecError
from bulletgen.stamp import StampSpec
from bulletgen.variants import Variant, to_toml_block

from .nodeprobe import requires_node, run

pytestmark = requires_node

# Every field, on and off, plus the numeric fields exactly on and just past the
# 1e-9 tolerance -- which is what decides whether they appear at all.
CASES = [
    {"slug": "federal", "name": "Federal", "stamp": {"manufacturer": "FEDERAL"}},
    {
        "slug": "lc",
        "name": "Lake City",
        "groove_style": "chamfered",
        "cartridges": ["5-56x45"],
        "stamp": {
            "manufacturer": "LC",
            "calibre": "5.56MM",
            "year": "12",
            "nato_cross": True,
        },
    },
    {
        "slug": "speer",
        "name": "Speer",
        "finish": "nickel",
        "cartridges": ["9x19", "38-special"],
        "stamp": {"manufacturer": "SPEER"},
    },
    # Defaults restated explicitly: every one of these must be omitted.
    {
        "slug": "defaults",
        "name": "Defaults",
        "stamp": {
            "manufacturer": "D",
            "text_radius": 0.70,
            "font_size": 0.11,
            "depth": 0.75,
        },
    },
    # Just inside the tolerance, so still omitted.
    {
        "slug": "epsilon",
        "name": "Epsilon",
        "stamp": {"manufacturer": "E", "text_radius": 0.70 + 5e-10},
    },
    # Just outside it, so written -- and rounded to three places.
    {
        "slug": "past-epsilon",
        "name": "Past Epsilon",
        "stamp": {"manufacturer": "P", "text_radius": 0.70 + 1e-8},
    },
    # Awkward to format: a repeating binary fraction, a value that rounds up at
    # the third place, and one that would tie if the rounding rules differed.
    {
        "slug": "rounding",
        "name": "Rounding",
        "stamp": {
            "manufacturer": "R",
            "text_radius": 0.1 + 0.2,
            "font_size": 0.1235,
            "depth": 0.0005,
        },
    },
    {
        "slug": "all-moved",
        "name": "All Moved",
        "stamp": {
            "manufacturer": "AM",
            "calibre": "9MM",
            "year": "24",
            "nato_cross": True,
            "text_radius": 0.55,
            "font_size": 0.09,
            "depth": 0.4,
        },
    },
    # The empty-string fields are falsy on both sides and must drop out.
    {
        "slug": "blank",
        "name": "Blank",
        "stamp": {"manufacturer": "B", "calibre": "", "year": ""},
    },
]


def _payload(case):
    """Fill in what the designer's `payloadOf()` always sends."""
    stamp = {
        "manufacturer": "",
        "calibre": "",
        "year": "",
        "nato_cross": False,
        "text_radius": 0.70,
        "font_size": 0.11,
        "depth": 0.75,
        **case["stamp"],
    }
    return {
        "slug": case["slug"],
        "name": case["name"],
        "groove_style": case.get("groove_style", "radiused"),
        "finish": case.get("finish", "brass"),
        "cartridges": case.get("cartridges", []),
        "stamp": stamp,
    }


def _variant(payload):
    stamp = payload["stamp"]
    return Variant(
        slug=payload["slug"],
        name=payload["name"],
        groove_style=payload["groove_style"],
        finish=payload["finish"],
        cartridges=payload["cartridges"],
        stamp=StampSpec(
            manufacturer=stamp["manufacturer"],
            calibre=stamp["calibre"],
            year=stamp["year"],
            nato_cross=stamp["nato_cross"],
            text_radius=stamp["text_radius"],
            font_size=stamp["font_size"],
            depth=stamp["depth"],
        ),
    )


BLOCK_PROBE = """
import { toTomlBlock } from './manifest.js';
const cases = JSON.parse(process.argv[2]);
console.log(JSON.stringify(cases.map((c) => toTomlBlock(c))));
"""


def test_blocks_agree_across_languages():
    payloads = [_payload(case) for case in CASES]
    js = run(BLOCK_PROBE, payloads)
    assert len(js) == len(payloads)

    for payload, other in zip(payloads, js):
        mine = to_toml_block(_variant(payload))
        assert other == mine, (
            f"variant {payload['slug']!r} serialises differently in the "
            f"designer:\n--- python ---\n{mine}\n--- javascript ---\n{other}"
        )


def test_blocks_round_trip_through_the_manifest_loader(tmp_path):
    """Whatever the designer emits, the loader has to accept."""
    from bulletgen.cli import load_manifest
    from bulletgen.variants import load_variants

    js = run(BLOCK_PROBE, [_payload(case) for case in CASES])
    path = tmp_path / "manifest.toml"
    path.write_text("\n".join(js), encoding="utf-8")

    loaded = load_variants(load_manifest(str(path)))
    assert sorted(loaded) == sorted(case["slug"] for case in CASES)
    assert loaded["lc"].stamp.nato_cross is True
    assert loaded["speer"].cartridges == ["9x19", "38-special"]
    assert loaded["defaults"].stamp.text_radius == pytest.approx(0.70)


SLUG_PROBE = """
import { validateSlug } from './manifest.js';
const slugs = JSON.parse(process.argv[2]);
console.log(JSON.stringify(slugs.map((s) => {
  try { validateSlug(s); return true; } catch { return false; }
})));
"""

SLUGS = [
    "federal",
    "9x19",
    "30-06",
    "lc-12",
    "5-56x45",
    "a",
    "",
    "Federal",
    "has space",
    "under_score",
    ".hidden",
    "trailing-",
    "-leading",
    "double--hyphen",
    "9x19/etc",
    "café",
]


def test_slug_validation_agrees_across_languages():
    js = run(SLUG_PROBE, SLUGS)
    for slug, accepted in zip(SLUGS, js):
        try:
            validate_slug(slug)
            mine = True
        except NamingError:
            mine = False
        assert accepted == mine, (
            f"{slug!r}: python {'accepts' if mine else 'rejects'} it, the "
            f"designer does not agree"
        )


QUOTE_PROBE = """
import { toTomlBlock } from './manifest.js';
const cases = JSON.parse(process.argv[2]);
console.log(JSON.stringify(cases.map((c) => {
  try { toTomlBlock(c); return true; } catch { return false; }
})));
"""


def test_names_needing_escaping_are_refused_on_both_sides():
    """A public designer lets anyone type a name; neither side escapes TOML."""
    hostile = [
        _payload({"slug": "quoted", "name": 'Acme "Premium"', "stamp": {"manufacturer": "A"}}),
        _payload({"slug": "slashed", "name": "Acme\\Corp", "stamp": {"manufacturer": "A"}}),
        _payload({"slug": "ok", "name": "Acme", "stamp": {"manufacturer": 'AC"ME'}}),
        _payload({"slug": "fine", "name": "Acme", "stamp": {"manufacturer": "ACME"}}),
    ]
    js = run(QUOTE_PROBE, hostile)

    for payload, accepted in zip(hostile, js):
        try:
            to_toml_block(_variant(payload))
            mine = True
        except SpecError:
            mine = False
        assert accepted == mine, f"{payload['slug']!r} disagrees on quote handling"

    assert js == [False, False, False, True]
