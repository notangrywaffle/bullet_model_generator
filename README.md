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
.venv/bin/python -m bulletgen preview                    # designer, with live 3D preview
.venv/bin/python -m bulletgen site                       # deployable static build
.venv/bin/python -m pytest -q                            # verify
```

## Designer

`bulletgen preview` builds the untextured preview assets, serves the designer and
opens it. Type a brand name and the headstamp updates on the model as you go;
switch the extractor groove style, case finish or projectile type and the preview
follows. Saving writes the variant into `manifest.toml` and renders its headstamp
maps — run `bulletgen` afterwards to build its models.

Models are never generated in the browser. Geometry is loaded from prebuilt
bundles — one zip per cartridge and groove style — and stamp, normal map and
finish are applied on top at runtime. **Download** repacks that bundle into a
complete delivery set for whatever is currently on screen, including a design
that was never saved.

## Hosting it

```bash
.venv/bin/python -m bulletgen site
dollama host add ./site --name bulletgen --private
```

`bulletgen site` emits a self-contained directory — about 7 MB, no server-side
code — that any static host can serve. Everything works there except writing to
`manifest.toml`, which nothing static can do: the Save button becomes **Copy
manifest block**, handing you the TOML to paste in yourself.

The one thing that differs from a local build: headstamp maps in a zip downloaded
from the site are rasterised by the browser rather than by Pillow, so that the
download matches what you designed on screen. Both sides use the same vendored
font and the same layout arithmetic, so the difference is antialiasing.
`bulletgen` itself still renders the maps that ship in `exported_models/`.

Add `--with-models` to also emit the loose OBJs, which is worth it only when you
want to fetch one off a deployed site to look at.

## Variants

A variant is a manufacturer: it binds an extractor groove style, a case finish and a
headstamp, because those are all things a real manufacturer decides. They live in
`manifest.toml`.

```toml
[variants.lc]
name = "Lake City"
groove_style = "chamfered"
finish = "brass"
cartridges = ["5-56x45"]
stamp = { manufacturer = "LC", calibre = "5.56MM", year = "12", nato_cross = true }
```

Groove styles are `square`, `chamfered`, `radiused` and `tapered`. Real cases differ
here because standards fix the groove diameter and bounds but not the corner profile,
which is the shape of the form tool that cut it. The face the extractor actually grips
stays near perpendicular in every style, since that one is functional rather than
cosmetic.

## What it produces

Fifteen cartridges, nine projectile types, eleven manufacturers.

**Western commercial and NATO**

| Cartridge | Family | Primer | Loads |
|---|---|---|---|
| 9×19mm Parabellum | rimless straight | small | FMJ, JHP, tracer, frangible |
| .45 ACP | rimless straight | large | FMJ, JHP, SWC, frangible |
| .38 Special | rimmed | small | FMJ, JHP, SP, WC, SWC |
| .357 Magnum | rimmed | small | FMJ, JHP, SP, SWC |
| .22 Long Rifle | rimmed | **none** | FMJ, JHP |
| 5.56×45mm NATO | rimless bottleneck | small | FMJ, AP, JHP, SP, tracer, BT |
| .308 Winchester | rimless bottleneck | large | FMJ, SP, BT, JHP, AP |
| .30-06 Springfield | rimless bottleneck | large | FMJ, AP, tracer, SP, BT |
| 5.7×28mm | **rebated** bottleneck | small | FMJ, AP, BT, JHP |

**Soviet and Russian**

| Cartridge | Family | Primer | Loads |
|---|---|---|---|
| 7.62×39mm | rimless bottleneck | large | FMJ, AP, tracer, SP, JHP |
| 5.45×39mm | rimless bottleneck | small | FMJ, AP, tracer |
| 7.62×54mmR | **rimmed** bottleneck | large | FMJ, AP, tracer, SP |

**Chinese and Japanese**

| Cartridge | Family | Primer | Loads |
|---|---|---|---|
| 5.8×42mm | rimless bottleneck | small | FMJ, AP, tracer |
| 7.7×58mm Arisaka | rimless bottleneck | large | FMJ, AP, tracer |
| 6.5×50mmSR Arisaka | **semi-rimmed** bottleneck | large | FMJ, SP |

Which loads exist is listed per cartridge in `manifest.toml` rather than taken as a
cross product: there is no .38 Special armour piercing, no 5.56 wadcutter, and
Federal has never stamped a 5.8×42.

Four of these exercise paths nothing else does. **.22 LR is rimfire** — no primer
pocket, no flash hole, no primer model, and a round that is two objects rather than
three — and it uses a **heeled** bullet whose visible body is as wide as the outside
of the case. **5.7×28** is rebated: its rim is *narrower* than its body, so the
widest point of the case is not the rim. **7.62×54mmR** is rimmed *and* bottlenecked,
and **6.5×50 Arisaka** is semi-rimmed, a small rim standing proud of an extractor
groove.

```
9x19_case_federal_lod0.obj          case alone, hollow, with primer pocket and flash hole
9x19_projectile_fmj_lod0.obj        projectile alone, shared across variants
9x19_round_fmj_federal_lod0.obj     assembled, as three separable groups
9x19_headstamp_federal.png          headstamp height map
9x19_headstamp_federal_normal.png   derived normal map
primer_small_lod0.obj               shared across every cartridge of that primer size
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

Fired-case variants, soot, skiving on hollow points, texture atlasing, and the belted
and rebated-rim case families. All have reserved slots in the naming scheme and spec
format, so none is blocked.

**Belted** is the one case family still missing — .300 Win Mag, .375 H&H. Structurally
it is an extractor groove inverted: a raised band placed by the same start/end/diameter
values, so it is a branch in `cases.py` plus belt dimensions, which the published
infoboxes do not carry and which would therefore be modelled rather than cited.

Rebated and semi-rimmed *are* now supported — see the table above. A case family is
stored as one label but resolves to three things: a head shape (grooved or flanged), a
body shape (straight or bottleneck), and where the rim sits relative to the base. That
decomposition is why 7.62×54mmR and 6.5×50 Arisaka cost almost no new geometry — they
are combinations of parts that already existed.
