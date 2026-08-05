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

from . import cases, crimp as crimps, payloads, primers, projectiles, shotshell
from .lathe import build as lathe_build
from .mesh import Mesh
from .naming import (
    PART_CASE,
    PART_PAYLOAD,
    PART_PRIMER,
    PART_PROJECTILE,
    PART_ROUND,
    PART_WAD,
    ModelName,
)
from .specs.loader import (
    CartridgeSpec,
    Payload,
    PrimerSpec,
    ProjectileType,
    SpecError,
)


@dataclass(frozen=True)
class BuiltModel:
    name: ModelName
    meshes: List[Mesh]

    @property
    def triangle_count(self) -> int:
        return sum(m.triangle_count for m in self.meshes)


def build_case(
    spec: CartridgeSpec,
    primer: Optional[PrimerSpec],
    lod: int,
    groove_style: Optional[str] = None,
    crimp: Optional[str] = None,
) -> BuiltModel:
    """The empty container: a drawn brass case, or a crimped shotshell hull.

    `crimp` applies only to shells and decides how the mouth closes. It defaults
    to the star fold, because an empty hull sitting on a bench is a crimped one
    -- opening it is what firing does.
    """
    name = ModelName(part=PART_CASE, cartridge=spec.slug, lod=lod)
    if not spec.is_shotshell:
        profile = cases.build_case_profile(spec, primer, groove_style)
        mesh = lathe_build(
            profile, lod, material_default=cases.BRASS, name=f"{spec.slug}_case"
        )
        return BuiltModel(name, [mesh])

    fold = shotshell.get_crimp(crimp or spec.default_crimp)
    # The hull and the crimp share a segment count so the fold lines meet the
    # tube where it ends rather than a fraction of a degree away from it.
    segments = crimps.LOD_SEGMENTS[lod]
    profile = shotshell.build_hull_profile(spec, primer, groove_style, fold)
    meshes = [
        lathe_build(
            profile,
            lod,
            material_default=cases.BRASS,
            name=f"{spec.slug}_case",
            segments=segments,
        )
    ]
    if fold == shotshell.CRIMP_STAR:
        # Its own group, like the primer: a six-fold crimp is not a surface of
        # revolution, so it cannot come out of the same lathe as the hull.
        meshes.append(
            crimps.build_star_crimp(spec, lod, segments, name=f"{spec.slug}_crimp")
        )
    return BuiltModel(name, meshes)


def build_wad(spec: CartridgeSpec, payload: Payload, lod: int) -> BuiltModel:
    """The plastic carrier under a shotshell's payload, already positioned."""
    mesh = payloads.build_wad(
        spec, payload, lod, segments=crimps.LOD_SEGMENTS[lod]
    )
    return BuiltModel(
        ModelName(
            part=PART_WAD,
            cartridge=spec.slug,
            projectile_type=payload.slug,
            lod=lod,
        ),
        [mesh],
    )


def build_payload(spec: CartridgeSpec, payload: Payload, lod: int) -> BuiltModel:
    """Shot, a slug, a flare or a bean bag, already positioned in the hull.

    Unlike a projectile, this is emitted where it sits rather than at the
    origin: a payload has no meaning outside the shell that carries it, and the
    stack it belongs to is what fixes its height.
    """
    mesh = payloads.build_payload(
        spec, payload, lod, segments=crimps.LOD_SEGMENTS[lod]
    )
    return BuiltModel(
        ModelName(
            part=PART_PAYLOAD,
            cartridge=spec.slug,
            projectile_type=payload.slug,
            lod=lod,
        ),
        [mesh],
    )


def build_shell(
    spec: CartridgeSpec,
    primer: PrimerSpec,
    payload: Payload,
    lod: int,
    groove_style: Optional[str] = None,
) -> BuiltModel:
    """A loaded shotshell: hull, crimp, primer, wad and payload as groups.

    The crimp comes from the payload rather than being a separate choice,
    because it is not one: shot gets folded over and a slug gets rolled over,
    and no manufacturer does it the other way round.
    """
    meshes = list(build_case(spec, primer, lod, groove_style, payload.crimp).meshes)
    meshes.append(
        build_primer(primer, lod)
        .meshes[0]
        .translated(primer.value("seat_recess"), name=f"{spec.slug}_primer")
    )
    meshes.append(build_wad(spec, payload, lod).meshes[0])
    meshes.append(build_payload(spec, payload, lod).meshes[0])
    return BuiltModel(
        ModelName(
            part=PART_ROUND,
            cartridge=spec.slug,
            projectile_type=payload.slug,
            lod=lod,
        ),
        meshes,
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
    primer: Optional[PrimerSpec],
    ptype: ProjectileType,
    lod: int,
    groove_style: Optional[str] = None,
) -> BuiltModel:
    """Case, seated primer and seated projectile as groups in one model.

    Two groups rather than three on a rimfire, which has no primer to seat --
    the priming compound is spun into the rim and is part of the case.
    """
    length = projectiles.projectile_length(spec, ptype)
    case_length = spec.value("case_length")

    # A full wadcutter sits flush with the case mouth, so its round is as long
    # as its case -- the published overall length describes the standard load
    # for the calibre and does not apply. Seating it to that figure instead
    # would leave a cylinder of lead standing proud of the mouth, which is a
    # shape no wadcutter has ever had.
    if ptype.seated_flush:
        seat_z = case_length - length
    else:
        seat_z = spec.value("overall_length") - length

    if seat_z <= 0 or seat_z >= case_length:
        raise SpecError(
            f"{spec.slug}: projectile base would seat at {seat_z:.2f}mm, which is "
            f"outside the case (0 to {case_length:.2f}mm)"
        )

    meshes = [build_case(spec, primer, lod, groove_style).meshes[0]]

    if primer is not None:
        # A primer seats a few hundredths below flush, not proud of the head.
        recess = primer.value("seat_recess")
        meshes.append(
            build_primer(primer, lod).meshes[0].translated(
                recess, name=f"{spec.slug}_primer"
            )
        )

    meshes.append(
        build_projectile(spec, ptype, lod)
        .meshes[0]
        .translated(seat_z, name=f"{spec.slug}_projectile_{ptype.slug}")
    )

    return BuiltModel(
        ModelName(
            part=PART_ROUND,
            cartridge=spec.slug,
            projectile_type=ptype.slug,
            lod=lod,
        ),
        meshes,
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
