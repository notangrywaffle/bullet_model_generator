# bullet_model_generator

Generates dimensionally accurate 3D models of ammunition for import into Blender —
cartridge cases, projectiles, primers and assembled rounds, at two levels of detail.

Built for a gun modification / repair game, where the case and the projectile need
to exist both separately and together.

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m bulletgen
```

That regenerates everything listed in `manifest.toml` into `exported_models/`.
Import any `.obj` into Blender; the `.mtl` beside it carries the colours.

```bash
.venv/bin/python -m bulletgen --list                     # what's available
.venv/bin/python -m bulletgen --cartridge 9x19 --lod 1   # just one, while iterating
.venv/bin/python -m bulletgen --groove-style chamfered   # try a different case head
.venv/bin/python -m pytest -q                            # verify
```

## Extractor groove styles

Real cases differ in how the extractor groove is cut — square, chamfered, radiused,
long-tapered. That is a manufacturer trait rather than a property of the cartridge:
standards fix the groove diameter and bounds, but the corner profile is the shape of
the form tool. Pick one with `--groove-style`, or set `groove_style` per cartridge in
`manifest.toml`.

The face the extractor actually grips stays near perpendicular in every style, since
that one is functional rather than cosmetic.

## What it produces

Currently 9×19mm Parabellum, 5.56×45mm NATO and .38 Special — one per case family
(rimless straight-wall, rimless bottleneck, rimmed) — with FMJ, JHP, soft point and
armour piercing projectiles.

```
9x19_case_lod0.obj              case alone, hollow, with primer pocket and flash hole
9x19_projectile_fmj_lod0.obj    projectile alone
9x19_round_fmj_lod0.obj         assembled, as three separable groups
primer_small_lod0.obj           shared across every cartridge of that primer size
```

`lod0` is the high-poly variant, `lod1` the low-poly one.

## Conventions

- **1 Blender unit = 1 metre.** A 19.15 mm case exports as 0.01915.
- **+Z along the bore, origin at the case head**, on every part, so anything dropped
  into one scene lines up without being moved.

## Adding a cartridge

Add a block to `bulletgen/specs/cartridges.toml` with its published dimensions and a
`source`, then list it in `manifest.toml`. Dimensions come from SAAMI or CIP drawings —
see `CLAUDE.md` for why the `published` and `modelled` blocks are kept separate, and
why the filename slug is stored explicitly rather than derived.

## Not built yet

Headstamp textures and the stamp designer page, fired-case variants, and the belted
and rebated-rim case families. All have reserved slots in the naming scheme and spec
format, so none is blocked.
