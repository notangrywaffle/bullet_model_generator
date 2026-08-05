"""Measuring a built model: how long, how wide, how heavy.

Exists so the designer can put those three numbers on screen next to the round,
which is a convenience for anyone who likes ammunition and a *check* for anyone
building it -- a 9x19 round that does not read 29.69mm is wrong, and until now
nothing said so outside the test suite.

**Python measures; JavaScript only displays.** CLAUDE.md's rule is to ask
"could Python bake this instead?" before adding another mirror of Python
behaviour to the designer, and here it plainly can: mass is volume times
density, and both of those already live here. So the numbers are computed at
bundle time and shipped as data. There is no arithmetic on the other side to
drift.

**Mass is summed per material region**, which needs `mesh.volume_by_material`
rather than `signed_volume`, and that function's docstring explains the trick
that makes an open region measurable at all. The obvious alternative -- one
density per `o` group -- is what this did first, and a 12-gauge showed why it
cannot stand: hull and brass head are a single group with a nine-to-one density
difference, so the shell came out at 84g against a real 48.

Two groups are still weighed whole, and deliberately:

* a **projectile**, at the cartridge's own `projectile_density_g_cm3`. That is
  already an average over jacket and core, it is already what
  `tests/test_density.py` weighs the bullet at, and using it here means the
  overlay and that test agree by construction rather than by coincidence.
* a **payload**, at its own `density_g_cm3`, which carries the packing fraction
  of loose shot as well as the density of lead.

Both are mixtures rather than assemblies -- one number in the spec table, one
number here -- so splitting them by material would be inventing detail the data
does not have.

One known overweight remains, and it is geometry rather than arithmetic: a
shotshell's base wad is modelled as part of the brass head, so a 12-gauge reads
about 10g heavy. Worth knowing before trusting the figure to a gram; not worth
faking in the measurement.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from . import mesh as M
from .materials import DEFAULT_FINISH, DEFAULT_HULL, MaterialError, resolve
from .naming import PART_PAYLOAD, PART_PROJECTILE

#: Grams per grain. Ammunition is weighed in grains everywhere it is discussed,
#: so the overlay reports both and this is the only place the conversion lives.
GRAIN_G = 0.06479891


@dataclass(frozen=True)
class Metrics:
    """What a built model measures, in millimetres and grams."""

    length_mm: float
    width_mm: float
    mass_g: float
    #: Triangles the renderer actually draws, fan-triangulating quads the way
    #: every engine does. Reported because it is the number that decides whether
    #: an lod1 is worth having, and because seeing it next to lod0 is the
    #: quickest way to tell that the LOD filter did anything at all.
    triangles: int = 0

    @property
    def mass_grains(self) -> float:
        return self.mass_g / GRAIN_G

    def as_dict(self) -> Dict[str, float]:
        """The shape `bundle.json` carries, rounded to what is worth showing.

        Three decimals on the millimetres because the dimensional tests work to
        0.01mm and a reader should be able to see the digit under that; two on
        the grams because a tenth of a grain is already below what anyone
        measures a loaded round to.
        """
        return {
            "lengthMm": round(self.length_mm, 3),
            "widthMm": round(self.width_mm, 3),
            "massG": round(self.mass_g, 3),
            "massGr": round(self.mass_grains, 2),
            "triangles": self.triangles,
        }


def _mass_of(
    mesh_obj,
    spec,
    load=None,
    finish: str = DEFAULT_FINISH,
    hull: str = DEFAULT_HULL,
) -> float:
    """Mass of one `o` group, in grams.

    Two groups are weighed whole at an averaged density, because they are
    genuinely mixtures rather than assemblies of separable materials -- a
    jacketed bullet and a column of shot are each one number in the spec table
    and one number here, and it is the same number the density test uses.

    Everything else is weighed per material region. A shotshell's case is why:
    brass head and plastic tube are one group with a nine-to-one difference in
    density, so a single density for the group is out by a factor of two. The
    regions come out as an outer surface and an inner one -- `hull-print` is the
    solid cylinder the tube's outside sweeps, `hull-body` subtracts the bore --
    which sums to the tube, and the same for the brass. See
    `mesh.volume_by_material`.
    """
    name = mesh_obj.name or ""
    volumes = M.volume_by_material(mesh_obj)

    if spec is not None and f"_{PART_PROJECTILE}" in name:
        density = spec.get("projectile_density_g_cm3")
        if density:
            return sum(volumes.values()) / 1000.0 * float(density)
    if f"_{PART_PAYLOAD}" in name and load is not None:
        density = getattr(load, "density_g_cm3", None)
        if density:
            return sum(volumes.values()) / 1000.0 * float(density)

    grams = 0.0
    for material, volume in volumes.items():
        try:
            resolved = resolve(material, finish, hull)
        except MaterialError:
            continue
        grams += volume / 1000.0 * resolved.density_g_cm3
    return grams


def measure(
    model,
    spec,
    load=None,
    finish: str = DEFAULT_FINISH,
    hull: str = DEFAULT_HULL,
) -> Metrics:
    """Measure a `BuiltModel`: its bounding box, and the sum of its parts.

    Length is along the bore and width across it, which is the pair anyone
    reaches for -- and on a rebated or belted case the width is legitimately not
    the rim, so it is measured off the mesh rather than read off the spec.
    """
    lo_z = hi_z = None
    half_width = 0.0
    mass_g = 0.0
    triangles = 0

    for part in model.meshes:
        mass_g += _mass_of(part, spec, load, finish, hull)
        triangles += len(part.triangulated())
        for x, y, z in part.vertices:
            lo_z = z if lo_z is None else min(lo_z, z)
            hi_z = z if hi_z is None else max(hi_z, z)
            half_width = max(half_width, abs(x), abs(y))

    if lo_z is None:
        return Metrics(0.0, 0.0, 0.0, 0)
    return Metrics(hi_z - lo_z, half_width * 2.0, mass_g, triangles)
