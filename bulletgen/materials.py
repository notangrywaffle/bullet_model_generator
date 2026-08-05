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
    #: g/cm3, for weighing a built model. Zero means "not weighable on its own"
    #: and is the honest answer for the tip colours: they are paint on a jacket
    #: rather than a material anything is made of, and a projectile is weighed
    #: from the cartridge's own averaged density anyway. `metrics.py` says why.
    density_g_cm3: float = 0.0


MATERIALS: Dict[str, Material] = {
    "brass": Material(
        "brass",
        (0.718, 0.549, 0.239),
        shininess=90.0,
        specular=(0.45, 0.40, 0.25),
        density_g_cm3=8.53,
    ),
    # Fired brass darkens and dulls; used by the soot pass later.
    "brass-fired": Material(
        "brass-fired",
        (0.545, 0.404, 0.180),
        shininess=45.0,
        specular=(0.25, 0.22, 0.15),
        density_g_cm3=8.53,
    ),
    "copper": Material(
        "copper",
        (0.722, 0.408, 0.239),
        shininess=80.0,
        specular=(0.40, 0.28, 0.20),
        density_g_cm3=8.96,
    ),
    "lead": Material(
        "lead",
        (0.502, 0.510, 0.529),
        shininess=12.0,
        specular=(0.12, 0.12, 0.14),
        density_g_cm3=11.34,
    ),
    "steel": Material(
        "steel",
        (0.396, 0.416, 0.443),
        shininess=110.0,
        specular=(0.50, 0.50, 0.52),
        density_g_cm3=7.87,
    ),
    # Lacquered steel cases read greener and duller than bare steel.
    "steel-lacquered": Material(
        "steel-lacquered",
        (0.310, 0.337, 0.290,
    ),
        shininess=55.0,
        specular=(0.25, 0.27, 0.24), density_g_cm3=7.85
    ),
    "nickel": Material(
        "nickel",
        (0.776, 0.776, 0.761),
        shininess=120.0,
        specular=(0.55, 0.55, 0.55),
        density_g_cm3=8.9,
    ),
    "tip-black": Material(
        "tip-black",
        (0.071, 0.071, 0.078),
        shininess=30.0,
    ),
    "tip-green": Material(
        "tip-green",
        (0.243, 0.412, 0.196),
        shininess=30.0,
    ),
    "tip-red": Material(
        "tip-red",
        (0.600, 0.129, 0.129),
        shininess=30.0,
    ),
    "tip-orange": Material(
        "tip-orange",
        (0.784, 0.400, 0.106),
        shininess=30.0,
    ),
    "polymer": Material(
        "polymer",
        (0.145, 0.278, 0.478),
        shininess=70.0,
        specular=(0.30, 0.30, 0.35),
        density_g_cm3=0.95,
    ),
    # Compressed powdered metal, sintered rather than cast. It reads as a dull
    # grey-copper with almost no specular -- the matte finish is how you tell a
    # frangible round from a jacketed one at a glance, so the low shininess is
    # the distinguishing feature rather than the colour.
    "frangible": Material(
        "frangible",
        (0.545, 0.494, 0.463),
        shininess=8.0,
        specular=(0.08, 0.08, 0.08),
        density_g_cm3=8.0,
    ),
    # -- shotshell hulls --------------------------------------------------
    #
    # Hull colour is not decoration. Red and green are house colours (Federal
    # and Remington), black marks buckshot and tactical loads, but orange and
    # blue carry meaning: orange is a flare, and blue is the near-universal
    # convention for a less-lethal round -- loading one into a duty gun by
    # mistake is exactly what the colour exists to prevent.
    "plastic-red": Material(
        "plastic-red",
        (0.545, 0.098, 0.106),
        shininess=55.0,
        specular=(0.22, 0.18, 0.18),
        density_g_cm3=0.95,
    ),
    "plastic-black": Material(
        "plastic-black",
        (0.086, 0.086, 0.094),
        shininess=50.0,
        specular=(0.20, 0.20, 0.22),
        density_g_cm3=0.95,
    ),
    "plastic-green": Material(
        "plastic-green",
        (0.129, 0.353, 0.204),
        shininess=55.0,
        specular=(0.18, 0.22, 0.18),
        density_g_cm3=0.95,
    ),
    "plastic-orange": Material(
        "plastic-orange",
        (0.851, 0.353, 0.055),
        shininess=55.0,
        specular=(0.25, 0.20, 0.15),
        density_g_cm3=0.95,
    ),
    "plastic-blue": Material(
        "plastic-blue",
        (0.129, 0.271, 0.545),
        shininess=55.0,
        specular=(0.18, 0.20, 0.25),
        density_g_cm3=0.95,
    ),
    # -- payloads ---------------------------------------------------------
    "rubber": Material(
        "rubber",
        (0.129, 0.129, 0.133),
        shininess=6.0,
        specular=(0.05, 0.05, 0.05),
        density_g_cm3=1.2,
    ),
    # A bean bag is woven ballistic cloth, undyed. Almost no specular at all --
    # cloth is the least shiny thing in this file.
    "fabric": Material(
        "fabric",
        (0.729, 0.686, 0.596),
        shininess=3.0,
        specular=(0.03, 0.03, 0.03),
        density_g_cm3=0.7,
    ),
    # Pressed pyrotechnic composition: chalky, matte, and never seen unless the
    # shell is cut open.
    "pyrotechnic": Material(
        "pyrotechnic",
        (0.851, 0.784, 0.635),
        shininess=5.0,
        specular=(0.05, 0.05, 0.05),
        density_g_cm3=1.8,
    ),
}

# -- semantic names -------------------------------------------------------

CASE_BODY = "case-body"
CASE_HEAD = "case-head"
PRIMER_CUP = "primer-cup"
#: The plastic of a shotshell. Separate from `case-body` because the two are
#: different materials on the same object -- a shell head is brass whatever
#: colour the hull is -- which is the first time that has been true here.
HULL_BODY = "hull-body"
#: The printed band down the outside of the tube, and *only* that.
#:
#: Split from `hull-body` for the same reason `case-head` is split from
#: `case-body`: the body is one flat colour and one region carries a map. It
#: has to be a separate name rather than a UV range, because `map_Kd` applies
#: to a whole material -- so while these shared a name, the mouth, the inside
#: wall and the crimp were all sampling the marking texture with UVs that
#: never meant anything, and the brand name smeared over the rim and down the
#: inside of the hull.
HULL_PRINT = "hull-print"

#: The metal names, resolved by a `Finish`.
SEMANTIC_CASE = (CASE_BODY, CASE_HEAD, PRIMER_CUP)
#: The plastic ones, resolved by a hull colour. Split because the two axes are
#: now independent, and the catalogue exposes them to the designer as two
#: dropdowns rather than one.
SEMANTIC_HULL = (HULL_BODY, HULL_PRINT)

SEMANTIC = SEMANTIC_CASE + SEMANTIC_HULL


@dataclass(frozen=True)
class Finish:
    """Maps the *metal* semantic names onto concrete materials.

    A finish used to carry the hull colour too, and that was wrong in a way the
    names hid: `shell-blue` bound a nickel head to a blue tube, so asking for a
    blue hull silently also changed the metal, and there was no way to ask for a
    nickel head on a red one. Metal and plastic are independent on a real shell
    -- the head is whatever the maker draws it from, the tube is whatever colour
    the load calls for -- so they are independent here. See `HULLS`.
    """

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

#: Hull colour, the fourth knob on a variant and the only one a metallic
#: cartridge ignores entirely.
#:
#: Named for the colour rather than for the plastic, because the colour is what
#: the choice means: two of these are safety conventions before they are
#: appearances, and `orange` says "flare" in a way `plastic-orange` does not.
HULLS: Dict[str, str] = {
    "red": "plastic-red",
    "green": "plastic-green",
    "black": "plastic-black",
    "orange": "plastic-orange",
    "blue": "plastic-blue",
}

DEFAULT_HULL = "red"


class MaterialError(KeyError):
    """An unknown material or finish."""


def get_finish(name: str = DEFAULT_FINISH) -> Finish:
    try:
        return FINISHES[name]
    except KeyError:
        raise MaterialError(
            f"unknown finish {name!r}; known finishes are {sorted(FINISHES)}"
        ) from None


def get_hull(name: str = DEFAULT_HULL) -> str:
    try:
        return HULLS[name]
    except KeyError:
        raise MaterialError(
            f"unknown hull colour {name!r}; known colours are {sorted(HULLS)}"
        ) from None


def resolve(
    name: str, finish: str = DEFAULT_FINISH, hull: str = DEFAULT_HULL
) -> Material:
    """Concrete material for a mesh material name, semantic or not."""
    spec = get_finish(finish)
    plastic = get_hull(hull)
    concrete = {
        CASE_BODY: spec.case,
        CASE_HEAD: spec.case,
        PRIMER_CUP: spec.primer,
        HULL_BODY: plastic,
        # The same plastic. Only the map differs, and a map is not a material.
        HULL_PRINT: plastic,
    }.get(name, name)
    try:
        return MATERIALS[concrete]
    except KeyError:
        raise MaterialError(
            f"unknown material {name!r}; known materials are "
            f"{sorted(MATERIALS) + list(SEMANTIC)}"
        ) from None


def write_mtl(
    names: Iterable[str],
    stream,
    finish: str = DEFAULT_FINISH,
    hull: str = DEFAULT_HULL,
    head_map: str = None,
    body_map: str = None,
    body_normal: str = None,
) -> None:
    """Write an MTL for the given material names, in order.

    Materials keep their semantic names in the file so a finish swap is a
    different MTL over the identical OBJ. `head_map` wires a headstamp height
    map onto the case head; OBJ has no slot for a bare height map, so it goes
    through `bump` and Blender reads it as relief.

    The header names the hull only when there is one. A metallic case has no
    plastic on it, so `Hull: red` in its MTL would be a claim about nothing --
    and, less cosmetically, it would make the five hull copies of that MTL
    differ by a comment line when they are otherwise the same file. The bundle
    ships all of them; identical bytes are what makes that cheap.
    """
    names = list(names)
    hulled = any(name in SEMANTIC_HULL for name in names)
    header = f"# Generated by bulletgen. Finish: {finish}."
    stream.write(f"{header} Hull: {hull}.\n" if hulled else f"{header}\n")
    for name in names:
        mat = resolve(name, finish, hull)
        r, g, b = mat.diffuse
        sr, sg, sb = mat.specular
        printed = bool(body_map) and name == HULL_PRINT
        stream.write(f"\nnewmtl {name}\n")
        # White under a `map_Kd`, because renderers disagree about whether the
        # map replaces the diffuse value or multiplies it. The map already
        # carries the plastic colour, so a renderer that multiplies would give
        # the hull colour squared -- a shell far darker than its finish, with
        # the ink coming out as a muddy tint of it instead of white. White here
        # makes both readings agree.
        if printed:
            stream.write("Kd 1.0000 1.0000 1.0000\n")
        else:
            stream.write(f"Kd {r:.4f} {g:.4f} {b:.4f}\n")
        stream.write(f"Ka {r * 0.1:.4f} {g * 0.1:.4f} {b * 0.1:.4f}\n")
        stream.write(f"Ks {sr:.4f} {sg:.4f} {sb:.4f}\n")
        stream.write(f"Ns {mat.shininess:.1f}\n")
        stream.write("d 1.0\nillum 2\n")
        if head_map and name == CASE_HEAD:
            stream.write(f"bump -bm 1.0 {head_map}\n")
        # Print is ink lying on the plastic rather than an impression in it, so
        # it goes through `map_Kd` -- colour -- where the headstamp goes through
        # `bump`. The map carries the hull colour as well as the ink, because
        # map_Kd replaces the diffuse value rather than tinting it.
        if body_map and name == HULL_PRINT:
            stream.write(f"map_Kd {body_map}\n")
        # Ribbing, which makes `hull-print` the first material here to carry two
        # maps. It is relief on a printed surface, so the two are not
        # alternatives: the colour says what the tube says, the normal says what
        # shape the tube is.
        if body_normal and name == HULL_PRINT:
            stream.write(f"norm -bm 1.0 {body_normal}\n")
