"""Materials, and the finishes that resolve them.

Bodies are flat colour regions with hard boundaries, so a solid `Kd` per
material is all they need. Only the case head gets a texture, and only because
the headstamp is high-frequency detail that vertex colours cannot represent.

Two kinds of name appear in a mesh:

* **Semantic** -- `case-body`, `case-head`, `primer-cup`. What the surface *is*,
  not what colour it is. These are resolved through a `Finish`, which is what
  lets a nickel-plated case reuse the identical geometry of a brass one: only
  the MTL changes. `case-head` is also how the designer finds the face to put a
  headstamp on.
* **Concrete** -- `copper`, `lead`, `steel`, `tip-black`. Used where the
  material is a property of the thing rather than a finish choice: an armour
  piercing core really is steel, and its tip really is painted black.

Tip colour coding carries meaning rather than decoration: in US practice black
is armour piercing, red or orange a tracer, and 5.56 M855 is known by its green
tip.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, Tuple

RGB = Tuple[float, float, float]


@dataclass(frozen=True)
class Material:
    name: str
    diffuse: RGB
    #: Specular exponent. Bare metal reads better polished; lead is dull.
    shininess: float = 60.0
    specular: RGB = (0.35, 0.35, 0.35)


MATERIALS: Dict[str, Material] = {
    "brass": Material(
        "brass", (0.718, 0.549, 0.239), shininess=90.0, specular=(0.45, 0.40, 0.25)
    ),
    # Fired brass darkens and dulls; used by the soot pass later.
    "brass-fired": Material(
        "brass-fired", (0.545, 0.404, 0.180), shininess=45.0, specular=(0.25, 0.22, 0.15)
    ),
    "copper": Material(
        "copper", (0.722, 0.408, 0.239), shininess=80.0, specular=(0.40, 0.28, 0.20)
    ),
    "lead": Material(
        "lead", (0.502, 0.510, 0.529), shininess=12.0, specular=(0.12, 0.12, 0.14)
    ),
    "steel": Material(
        "steel", (0.396, 0.416, 0.443), shininess=110.0, specular=(0.50, 0.50, 0.52)
    ),
    # Lacquered steel cases read greener and duller than bare steel.
    "steel-lacquered": Material(
        "steel-lacquered",
        (0.310, 0.337, 0.290),
        shininess=55.0,
        specular=(0.25, 0.27, 0.24),
    ),
    "nickel": Material(
        "nickel", (0.776, 0.776, 0.761), shininess=120.0, specular=(0.55, 0.55, 0.55)
    ),
    "tip-black": Material("tip-black", (0.071, 0.071, 0.078), shininess=30.0),
    "tip-green": Material("tip-green", (0.243, 0.412, 0.196), shininess=30.0),
    "tip-red": Material("tip-red", (0.600, 0.129, 0.129), shininess=30.0),
    "tip-orange": Material("tip-orange", (0.784, 0.400, 0.106), shininess=30.0),
    "polymer": Material(
        "polymer", (0.145, 0.278, 0.478), shininess=70.0, specular=(0.30, 0.30, 0.35)
    ),
    # Compressed powdered metal, sintered rather than cast. It reads as a dull
    # grey-copper with almost no specular -- the matte finish is how you tell a
    # frangible round from a jacketed one at a glance, so the low shininess is
    # the distinguishing feature rather than the colour.
    "frangible": Material(
        "frangible", (0.545, 0.494, 0.463), shininess=8.0, specular=(0.08, 0.08, 0.08)
    ),
}

# -- semantic names -------------------------------------------------------

CASE_BODY = "case-body"
CASE_HEAD = "case-head"
PRIMER_CUP = "primer-cup"

SEMANTIC = (CASE_BODY, CASE_HEAD, PRIMER_CUP)


@dataclass(frozen=True)
class Finish:
    """Maps semantic names onto concrete materials."""

    name: str
    case: str
    primer: str


FINISHES: Dict[str, Finish] = {
    "brass": Finish("brass", case="brass", primer="nickel"),
    "nickel": Finish("nickel", case="nickel", primer="nickel"),
    "steel": Finish("steel", case="steel-lacquered", primer="brass"),
    # Spent brass, for when fired cases land.
    "fired": Finish("fired", case="brass-fired", primer="nickel"),
}

DEFAULT_FINISH = "brass"


class MaterialError(KeyError):
    """An unknown material or finish."""


def get_finish(name: str = DEFAULT_FINISH) -> Finish:
    try:
        return FINISHES[name]
    except KeyError:
        raise MaterialError(
            f"unknown finish {name!r}; known finishes are {sorted(FINISHES)}"
        ) from None


def resolve(name: str, finish: str = DEFAULT_FINISH) -> Material:
    """Concrete material for a mesh material name, semantic or not."""
    spec = get_finish(finish)
    concrete = {
        CASE_BODY: spec.case,
        CASE_HEAD: spec.case,
        PRIMER_CUP: spec.primer,
    }.get(name, name)
    try:
        return MATERIALS[concrete]
    except KeyError:
        raise MaterialError(
            f"unknown material {name!r}; known materials are "
            f"{sorted(MATERIALS) + list(SEMANTIC)}"
        ) from None


def write_mtl(
    names: Iterable[str], stream, finish: str = DEFAULT_FINISH, head_map: str = None
) -> None:
    """Write an MTL for the given material names, in order.

    Materials keep their semantic names in the file so a finish swap is a
    different MTL over the identical OBJ. `head_map` wires a headstamp height
    map onto the case head; OBJ has no slot for a bare height map, so it goes
    through `bump` and Blender reads it as relief.
    """
    stream.write(f"# Generated by bulletgen. Finish: {finish}.\n")
    for name in names:
        mat = resolve(name, finish)
        r, g, b = mat.diffuse
        sr, sg, sb = mat.specular
        stream.write(f"\nnewmtl {name}\n")
        stream.write(f"Kd {r:.4f} {g:.4f} {b:.4f}\n")
        stream.write(f"Ka {r * 0.1:.4f} {g * 0.1:.4f} {b * 0.1:.4f}\n")
        stream.write(f"Ks {sr:.4f} {sg:.4f} {sb:.4f}\n")
        stream.write(f"Ns {mat.shininess:.1f}\n")
        stream.write("d 1.0\nillum 2\n")
        if head_map and name == CASE_HEAD:
            stream.write(f"bump -bm 1.0 {head_map}\n")
