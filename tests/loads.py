"""Which loads each cartridge takes, and how to assemble one.

Not a test. Two jobs, both of which exist so the test modules do not each
reinvent them.

**What is loaded into what.** The sweeps used to take the full cross product of
every cartridge against every projectile type, which was merely wasteful while
every cartridge was a metallic centrefire round -- a .22 LR wadcutter is
nonsense but it still builds. It stops being harmless as soon as the set
contains two case archetypes: there is no full metal jacket 12-gauge, and no
buckshot .308. `manifest.toml` already answers this, and answers it
deliberately, so the tests read the manifest rather than keeping a second list.

**Which builder to call.** A metallic cartridge assembles into a round with a
seated projectile; a shotshell assembles into a shell with a wad and a payload.
`assemble` dispatches on the cartridge exactly as `build._assemble` does, so a
test that only cares that *a loaded round* comes out does not have to branch.
"""

import os

from bulletgen.assembly import build_round, build_shell
from bulletgen.cli import _plan, load_manifest
from bulletgen.specs.loader import load_cartridges, load_loads, load_primers

MANIFEST = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "manifest.toml"
)

CARTRIDGES = load_cartridges()
PRIMERS = load_primers()
REGISTRY = load_loads()

_PLAN = _plan(load_manifest(MANIFEST), CARTRIDGES)

#: cartridge slug -> the loads the manifest lists for it.
LOADS = {slug: list(work["projectiles"]) for slug, work in _PLAN.items()}

#: Split by archetype. Most tests want one or the other, because the questions
#: worth asking differ: a projectile has a published diameter and an ogive, and
#: a payload has neither.
METALLIC = sorted(s for s in LOADS if not CARTRIDGES[s].is_shotshell)
SHELLS = sorted(s for s in LOADS if CARTRIDGES[s].is_shotshell)


def loads_for(slug):
    """Every load this cartridge takes. May be empty."""
    return LOADS.get(slug, [])


def representative(slug):
    """One load that makes sense for this cartridge.

    The sweeps want a single "typical" round per cartridge and used to hardcode
    `fmj`. That is not universal even among metallic cartridges -- a .700 Nitro
    Express is loaded with soft points and solids, and nothing sensible is a
    full metal jacket -- and it is meaningless for a shell. Taking the
    manifest's first entry keeps the choice honest and one edit away.
    """
    types = loads_for(slug)
    if not types:
        raise AssertionError(
            f"{slug} is in the spec table but loads nothing in manifest.toml, "
            f"so the delivery build would silently skip it"
        )
    return types[0]


def primer_for(slug):
    """None for rimfire, where the priming compound is spun into the rim."""
    return PRIMERS.get(CARTRIDGES[slug].primer)


def assemble(slug, lod, load=None, groove_style=None):
    """A loaded round, whichever kind of round this cartridge makes."""
    spec = CARTRIDGES[slug]
    chosen = REGISTRY[load or representative(slug)]
    if spec.is_shotshell:
        return build_shell(spec, primer_for(slug), chosen, lod, groove_style)
    return build_round(spec, primer_for(slug), chosen, lod, groove_style)


def _pairs(slugs):
    return sorted((slug, t) for slug in slugs for t in LOADS[slug])


#: (cartridge, load) for every combination that really exists, split the same
#: way as the slug lists above.
PAIRS = _pairs(METALLIC)
PAIR_IDS = [f"{slug}-{t}" for slug, t in PAIRS]
SHELL_PAIRS = _pairs(SHELLS)
SHELL_PAIR_IDS = [f"{slug}-{t}" for slug, t in SHELL_PAIRS]
ALL_PAIRS = PAIRS + SHELL_PAIRS
ALL_PAIR_IDS = PAIR_IDS + SHELL_PAIR_IDS
