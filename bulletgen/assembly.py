"""Building the parts and assembling the round.

Assembly is transform-and-merge, never booleans: the projectile is translated so
its base sits at `overall_length - projectile_length`, and the primer is dropped
into its pocket. Nothing is welded or cut, so the assembled round can be split
back into its three parts in Blender.

Everything shares one origin and axis convention -- +Z along the bore, origin at
the case head -- so a case, primer and projectile dropped into the same scene
line up without anyone having to move them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from . import cases, primers, projectiles
from .lathe import build as lathe_build
from .mesh import Mesh
from .naming import (
    PART_CASE,
    PART_PRIMER,
    PART_PROJECTILE,
    PART_ROUND,
    ModelName,
)
from .specs.loader import CartridgeSpec, PrimerSpec, ProjectileType, SpecError


@dataclass(frozen=True)
class BuiltModel:
    name: ModelName
    meshes: List[Mesh]

    @property
    def triangle_count(self) -> int:
        return sum(m.triangle_count for m in self.meshes)


def build_case(
    spec: CartridgeSpec,
    primer: PrimerSpec,
    lod: int,
    groove_style: Optional[str] = None,
) -> BuiltModel:
    profile = cases.build_case_profile(spec, primer, groove_style)
    mesh = lathe_build(
        profile, lod, material_default=cases.BRASS, name=f"{spec.slug}_case"
    )
    return BuiltModel(
        ModelName(part=PART_CASE, cartridge=spec.slug, lod=lod), [mesh]
    )


def build_primer(primer: PrimerSpec, lod: int) -> BuiltModel:
    profile = primers.build_primer_profile(primer)
    mesh = lathe_build(
        profile,
        lod,
        material_default=primers.PRIMER_MATERIAL,
        name=f"primer_{primer.slug}",
    )
    return BuiltModel(
        ModelName(part=PART_PRIMER, primer_size=primer.slug, lod=lod), [mesh]
    )


def build_projectile(
    spec: CartridgeSpec, ptype: ProjectileType, lod: int
) -> BuiltModel:
    profile = projectiles.build_projectile_profile(spec, ptype)
    mesh = lathe_build(
        profile,
        lod,
        material_default=ptype.body_material,
        name=f"{spec.slug}_projectile_{ptype.slug}",
    )
    return BuiltModel(
        ModelName(
            part=PART_PROJECTILE,
            cartridge=spec.slug,
            projectile_type=ptype.slug,
            lod=lod,
        ),
        [mesh],
    )


def build_round(
    spec: CartridgeSpec,
    primer: PrimerSpec,
    ptype: ProjectileType,
    lod: int,
    groove_style: Optional[str] = None,
) -> BuiltModel:
    """Case, seated primer and seated projectile as three groups in one model."""
    overall = spec.value("overall_length")
    projectile_length = spec.value("projectile_length")
    seat_z = overall - projectile_length
    if seat_z <= 0 or seat_z >= spec.value("case_length"):
        raise SpecError(
            f"{spec.slug}: projectile base would seat at {seat_z:.2f}mm, which is "
            f"outside the case (0 to {spec.value('case_length'):.2f}mm)"
        )

    case_mesh = build_case(spec, primer, lod, groove_style).meshes[0]
    primer_mesh = build_primer(primer, lod).meshes[0]
    projectile_mesh = build_projectile(spec, ptype, lod).meshes[0]

    # A primer seats a few hundredths below flush rather than proud of the head.
    recess = primer.value("seat_recess")

    return BuiltModel(
        ModelName(
            part=PART_ROUND,
            cartridge=spec.slug,
            projectile_type=ptype.slug,
            lod=lod,
        ),
        [
            case_mesh,
            primer_mesh.translated(recess, name=f"{spec.slug}_primer"),
            projectile_mesh.translated(
                seat_z, name=f"{spec.slug}_projectile_{ptype.slug}"
            ),
        ],
    )


def build_all(
    spec: CartridgeSpec,
    primer: PrimerSpec,
    types: Dict[str, ProjectileType],
    projectile_slugs: List[str],
    lods: List[int],
    groove_style: Optional[str] = None,
) -> List[BuiltModel]:
    """Every model for one cartridge. Primers are emitted separately, once."""
    out: List[BuiltModel] = []
    for lod in lods:
        out.append(build_case(spec, primer, lod, groove_style))
        for slug in projectile_slugs:
            if slug not in types:
                raise SpecError(
                    f"{spec.slug}: unknown projectile type {slug!r}; known types "
                    f"are {sorted(types)}"
                )
            ptype = types[slug]
            out.append(build_projectile(spec, ptype, lod))
            out.append(build_round(spec, primer, ptype, lod, groove_style))
    return out
