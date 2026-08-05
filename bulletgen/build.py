"""Building the two asset sets.

**Delivery** (`exported_models/`) is what goes into the game: keyed by variant,
fully resolved, with the headstamp maps rendered and wired into the MTL.

**Preview** (`exported_models/preview/`) is what the designer loads: keyed by
groove style, neutral materials, no baked textures. The browser applies stamp,
normal map and finish live, which is why only the geometry needs prebuilding --
and why the preview set is four groove styles rather than every combination of
every knob.

Keeping them apart is what lets one filename field mean a groove style in one
place and a manufacturer in the other without ambiguity: the directory says
which.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional

from .assembly import (
    BuiltModel,
    build_case,
    build_payload,
    build_primer,
    build_projectile,
    build_round,
    build_shell,
    build_wad,
)
from .cases import GROOVE_STYLES
from .markings import band_aspect, map_size, render_albedo
from .materials import HULL_PRINT, resolve
from .naming import MAP_HEIGHT, MAP_NORMAL, headstamp_filename, marking_filename
from .obj import write_obj
from .specs.loader import CartridgeSpec, PrimerSpec, ProjectileType
from .stamp import DEFAULT_SIZE, render
from .variants import Variant, marking_for, primer_fraction, stamp_for


@dataclass
class BuildReport:
    models: int = 0
    textures: int = 0
    paths: List[str] = None

    def __post_init__(self):
        if self.paths is None:
            self.paths = []

    def record(self, path: str, texture: bool = False) -> None:
        self.paths.append(path)
        if texture:
            self.textures += 1
        else:
            self.models += 1


def _tagged(model: BuiltModel, variant: Optional[str]) -> BuiltModel:
    """Re-label a built model with a variant slug."""
    if variant is None:
        return model
    import dataclasses

    return BuiltModel(dataclasses.replace(model.name, variant=variant), model.meshes)


def render_stamp_maps(
    spec: CartridgeSpec,
    primer: Optional[PrimerSpec],
    variant: Variant,
    output_dir: str,
    size: int = DEFAULT_SIZE,
) -> Dict[str, str]:
    """Render a variant's headstamp for one cartridge. Returns filenames by kind.

    Both maps are written wherever a stamp exists. A cartridge with no stamp --
    rimfire, where the priming compound is in the rim -- gets neither.
    """
    stamp = stamp_for(variant, spec)
    if stamp.is_empty():
        return {}

    height, normal = render(
        stamp, size=size, primer_fraction=primer_fraction(spec, primer)
    )
    os.makedirs(output_dir, exist_ok=True)

    names = {
        MAP_HEIGHT: headstamp_filename(spec.slug, variant.slug, MAP_HEIGHT),
        MAP_NORMAL: headstamp_filename(spec.slug, variant.slug, MAP_NORMAL),
    }
    height.save(os.path.join(output_dir, names[MAP_HEIGHT]))
    normal.save(os.path.join(output_dir, names[MAP_NORMAL]))
    return names


def render_marking_map(
    spec: CartridgeSpec, variant: Variant, output_dir: str
) -> Optional[str]:
    """Render a variant's body markings for one cartridge, if it has any.

    Only shotshells do: a metallic case has no printed surface, and its whole
    identity is in the headstamp. Returns the filename, or None.

    The map carries the hull colour as well as the ink, so unlike a headstamp
    it depends on the FINISH as well as the variant -- `map_Kd` replaces the
    diffuse value rather than tinting it. That is why this is rendered per
    variant rather than shared, and it is the cost of print being albedo.
    """
    if not spec.is_shotshell:
        return None
    marking = marking_for(variant, spec)
    if marking.is_empty():
        return None

    circumference = math.pi * spec.value("hull_outer_diameter")
    height = spec.value("crimp_start") - spec.value("head_height")
    size = map_size(band_aspect(circumference, height))
    # The map's background is the plastic, because `map_Kd` replaces the
    # diffuse value rather than tinting it -- so it has to be the colour of the
    # material it lands on, which is the printed band.
    image = render_albedo(
        marking, resolve(HULL_PRINT, variant.finish).diffuse, size
    )

    os.makedirs(output_dir, exist_ok=True)
    name = marking_filename(spec.slug, variant.slug)
    image.save(os.path.join(output_dir, name))
    return name


def build_delivery(
    spec: CartridgeSpec,
    primer: Optional[PrimerSpec],
    types: Dict[str, ProjectileType],
    projectile_slugs: Iterable[str],
    lods: Iterable[int],
    variant: Variant,
    output_dir: str,
    report: BuildReport,
    stamp_size: int = DEFAULT_SIZE,
) -> None:
    """One cartridge in one variant: textures, case, rounds."""
    maps = render_stamp_maps(spec, primer, variant, output_dir, stamp_size)
    for name in maps.values():
        report.record(os.path.join(output_dir, name), texture=True)
    head_map = maps.get(MAP_HEIGHT)
    body_map = render_marking_map(spec, variant, output_dir)
    if body_map:
        report.record(os.path.join(output_dir, body_map), texture=True)

    for lod in lods:
        case = _tagged(build_case(spec, primer, lod, variant.groove_style), variant.slug)
        _write(
            case,
            output_dir,
            report,
            finish=variant.finish,
            head_map=head_map,
            body_map=body_map,
        )

        for slug in variant.loads_for(list(projectile_slugs)):
            load = types[slug]
            assembled = _tagged(
                _assemble(spec, primer, load, lod, variant.groove_style),
                variant.slug,
            )
            _write(
                assembled,
                output_dir,
                report,
                finish=variant.finish,
                head_map=head_map,
                body_map=body_map,
            )


def _assemble(spec, primer, load, lod, groove_style):
    """The loaded round, whichever kind of round this cartridge makes."""
    if spec.is_shotshell:
        return build_shell(spec, primer, load, lod, groove_style)
    return build_round(spec, primer, load, lod, groove_style)


def build_shared(
    spec: CartridgeSpec,
    types: Dict[str, ProjectileType],
    projectile_slugs: Iterable[str],
    lods: Iterable[int],
    output_dir: str,
    report: BuildReport,
) -> None:
    """The parts that carry no case geometry, and so no variant.

    A projectile for a metallic cartridge; a payload and its wad for a shell.
    Both are shared across manufacturers for the same reason -- the case is what
    a manufacturer decides, and none of these is part of the case.
    """
    for lod in lods:
        for slug in projectile_slugs:
            if spec.is_shotshell:
                _write(build_payload(spec, types[slug], lod), output_dir, report)
                _write(build_wad(spec, types[slug], lod), output_dir, report)
            else:
                _write(build_projectile(spec, types[slug], lod), output_dir, report)


def build_primers(
    primers: Dict[str, PrimerSpec],
    sizes: Iterable[str],
    lods: Iterable[int],
    output_dir: str,
    report: BuildReport,
) -> None:
    """Primers are standardised, so one model per size serves every cartridge."""
    for size in sorted(set(sizes)):
        for lod in lods:
            _write(build_primer(primers[size], lod), output_dir, report)


def build_preview(
    spec: CartridgeSpec,
    primer: Optional[PrimerSpec],
    types: Dict[str, ProjectileType],
    projectile_slugs: Iterable[str],
    lods: Iterable[int],
    output_dir: str,
    report: BuildReport,
    styles: Optional[Iterable[str]] = None,
) -> None:
    """Every groove style for one cartridge, untextured.

    Finish and stamp are applied in the browser, so they are deliberately not
    baked here -- otherwise the preview set would multiply by every knob rather
    than just the one that changes geometry.
    """
    for style in styles or sorted(GROOVE_STYLES):
        for lod in lods:
            case = _tagged(build_case(spec, primer, lod, style), style)
            _write(case, output_dir, report)
            for slug in projectile_slugs:
                assembled = _tagged(
                    _assemble(spec, primer, types[slug], lod, style), style
                )
                _write(assembled, output_dir, report)


def _write(
    model: BuiltModel,
    output_dir: str,
    report: BuildReport,
    finish: str = "brass",
    head_map: Optional[str] = None,
    body_map: Optional[str] = None,
) -> str:
    path = os.path.join(output_dir, model.name.filename("obj"))
    write_obj(
        path, model.meshes, finish=finish, head_map=head_map, body_map=body_map
    )
    report.record(path)
    return path
