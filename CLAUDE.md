# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Status

Geometry and headstamps are both implemented: cases, primers, projectiles and assembled rounds at two LODs, plus headstamp height and normal maps, plus a live customisation tool that also builds as a static site. Fired cases are specified but not generated.

Blender is not installed on this machine, so nothing here has been visually confirmed. Correctness is asserted headlessly instead; see **Verification** below.

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'

.venv/bin/python -m bulletgen                    # build the delivery set from manifest.toml
.venv/bin/python -m bulletgen preview            # build preview assets and open the designer
.venv/bin/python -m bulletgen site               # emit a deployable static site/
.venv/bin/python -m bulletgen list               # cartridges, types, styles, finishes, variants
.venv/bin/python -m bulletgen --cartridge 9x19 --lod 1   # narrow while iterating
.venv/bin/python -m pytest -q                    # full suite
.venv/bin/python -m pytest tests/test_geometry.py -k watertight   # one check
```

No subcommand means `generate`, so the one-click case stays one word.

Dependencies: `tomli` on Python < 3.11 (`tomllib` is stdlib above that), plus Pillow and numpy for headstamp rasterisation and the Sobel that derives the normal map. The system Python here is 3.9.6. `node` is optional and used only by the cross-language parity test.

## Verification

The suite runs without Blender, which is the point. The load-bearing checks:

- **Dimensional** — a generated case's bounding box against the published case length and rim diameter, and an assembled round against published overall length. One assertion covers spec → profile → lathe.
- **Unit boundary** — exported OBJs are parsed back off disk and checked to be in metres. Trusting the in-memory mesh would skip the exact step most likely to be wrong.
- **Watertight** — every edge shared by exactly two faces, computed on *welded* positions. The lathe legitimately duplicates vertices at the UV seam and at hard edges; a check on raw indices reports false holes.
- **Winding** — signed volume positive, so nothing exports inside-out.
- **LOD shape stability** — lod1 volume within 5% of lod0. This exists because it caught a real bug: the bottleneck case's interior neck and shoulder were marked as high-detail, so lod1 dropped them and replaced the powder cavity with a plain cone. Only fillets may be `DETAIL_HIGH`; structural points must not be.

A useful informal check, not automated: multiply `signed_volume` by the material density and compare against real brass or bullet weights. A 9×19 case comes out at 3.90 g against ~4.0 g actual. This is what revealed the projectile lengths were wrong.

Final confirmation is manual and belongs to the user: import `9x19_round_fmj_lod0.obj` and check it looks like a 9mm round and measures 29.69 mm.

## Purpose

Generate dimensionally accurate 3D models of ammunition for a gun modification / repair game. Given an ammunition type (e.g. `9x19mm`, `5.56x45mm`, `.45 ACP`), the tool emits models ready to import into Blender. A single command should produce a complete set for one cartridge.

Required outputs per ammunition type:

- **Projectile** (the bullet proper) and **cartridge case** as separate models — the game needs them apart.
- A **combined** model for the assembled round, to save a merge step when the two are together.
- **High-poly and low-poly** variants of each.

Export format is OBJ, with an accompanying MTL and a small number of texture maps. See **Colour and surface detail** below — the approach is deliberately split by what each part of the model actually needs.

## Non-negotiable conventions

- **Scale: 1 Blender unit = 1 metre.** Cartridge specs are published in millimetres or inches, so every dimension must be converted before it reaches the exporter (mm → units is `× 0.001`). Keep spec tables in their published units and convert once, at a single well-defined boundary — mixing units inside geometry code is the most likely source of silently wrong models.
- Origin and axis convention should be consistent across all variants so the separate case and projectile models line up when a user drops them into the same scene. Pick one (e.g. +Z along the bore, origin at the case head) and apply it everywhere, including the combined model.
- `exported_models/` is the output directory.
- **Output naming.** See **Naming scheme** below. Python is the only implementation. The designer emits files meant to drop into the output folder unrenamed, but it does not *construct* names — it substitutes one token into templates that `naming.py` produced at build time. See **The static site** below.

## Naming scheme

```
<cartridge>_<part>[_<projectile-type>][_<variant>]_<lod>[_fired].<ext>

9x19_case_federal_lod0.obj          delivery set: variant is a manufacturer
9x19_case_chamfered_lod0.obj        preview set:  variant is a groove style
9x19_round_fmj_federal_lod0.obj
9x19_projectile_fmj_lod0.obj        no case geometry, so no variant
9x19_headstamp_federal.png          height map, the canonical one
9x19_headstamp_federal_normal.png   derived
primer_small_lod0.obj               shared across cartridges
30-06_case_lod0_fired.obj
```

Part values are `case`, `projectile`, `primer` and `round`. `bulletgen/naming.py` is the single source of truth and is deliberately pure — explicit fields in, string out, no filesystem access. It is **not** mirrored in JavaScript; the designer reads names it produced. Only `validate_slug` is mirrored, because the designer must reject a slug the visitor typed.

**Primers are the one exception to cartridge-first naming.** Primer dimensions are standardised (small is .175″, large is .210″ across all centrefire cartridges), so a primer model is keyed by size and shared by every cartridge that takes it. The first field is the part rather than a cartridge slug, and there are two primer models rather than one per calibre. Pistol and rifle primers of a given size differ by well under 0.2 mm, which is invisible at this scale. `fired` will apply to primers as well as cases once spent variants land — a struck primer is dented. Rimfire cartridges have no primer at all, so a spec may legitimately declare `primer = "none"`.

Rules, each of which exists for a reason:

- **All lowercase.** macOS is case-insensitive and Linux is not, so a `Case`/`case` mismatch works locally and fails on CI — a miserable bug to chase.
- **`-` inside a field, `_` between fields.** Lets slugs like `30-06` survive intact.
- **The cartridge slug is an explicit field in the spec table, never derived from the display name.** Cartridge designations are hostile to filenames: `.30-06 Springfield` contains a hyphen, `.45 ACP` a space and a leading dot (which hides the file on Unix), `5.56×45mm` a dot and possibly a Unicode `×`. If Python and JS each slugify by algorithm they will diverge — `.30-06` could plausibly become `30-06`, `3006`, or `30_06`. Both sides read the stored slug verbatim, so there is no shared algorithm to keep in sync. This is the mitigation for the cross-language risk noted above; do not replace it with a slugify function.
- **`lod0`/`lod1`, not `high`/`low`.** Matches what engines expect, and leaves room for a middle tier.
- **`round` for the assembled model**, since `cartridge` is already the first field and would read confusingly.
- **MTL matches its OBJ basename.**

Field presence is determined by the part, so the varying field count is unambiguous:

- `projectile-type` appears on `projectile` and `round`, never on `case` — the case is identical whatever is loaded into it.
- `variant` appears on `case` and `round`, the two parts that carry case geometry. Never on `projectile` or `primer`, which are shared across variants — that sharing is the point, since it avoids duplicating identical meshes.
- `fired` appears only on `case` and `primer`. A fired round does not exist as an object: firing is what separates the two.
- The headstamp map carries a variant but **no LOD** — one map serves both poly levels, which is a consequence of doing the stamp as a texture. Do not generate per-LOD duplicates. The height map takes the bare name because it is canonical; the derived normal is suffixed `_normal`.

The field is `headstamp`, not `head`. In cartridge terms the *head* is the base of the case, but "head" colloquially suggests the pointy end, and the pointy end is the projectile — which has its own type axis. Keeping the full word removes the ambiguity.

## Colour and surface detail

An earlier draft of this file specified vertex colours throughout. That was wrong for the headstamp and unnecessary everywhere else. The rule is: **flat materials for the body, one texture for the head.**

**Bodies use MTL materials with face groups.** Each object has only two colour regions with hard boundaries — the case is brass plus a primer cup, the projectile is jacket plus any exposed lead. Two materials and a face group each covers it. No UVs, no maps, no vertex colours. A texture here would buy nothing over a solid `Kd` value.

**The case head uses a texture.** The headstamp is high-frequency detail and vertex colours cannot represent it at any usable poly count: resolving a ~0.2mm letter stroke needs vertices ~0.1mm apart, which is roughly 7,800 vertices on the head cap of a 9mm case alone — for barely legible text, against a low-poly budget in the low hundreds for the whole round.

**Store the head as a single-channel height map, not an albedo/normal pair.** An impressed headstamp is uniform brass; the letters read as darker only because they are recessed and shadowed, not because the material changes. There is no albedo variation to store. Derive both the normal and the ambient occlusion darkening from the height map in the shader. That is roughly a 6× cut in head texture memory against shipping two RGB maps, and it composes fine with atlasing later.

**Height drives all the depth; never model the stamp as geometry.** Real headstamps are impressed on the order of a tenth of a millimetre. That never breaks the silhouette even in close-up, and the head is normally viewed close to face-on rather than at the grazing angles where normal mapping fails. The low-poly variant therefore gets an identical headstamp for zero polygons.

Practical constraints on this:

- **Give the head cap its own map, not a share of a whole-case unwrap.** Unwrapped together, the head disc lands as a small fraction of the UV area and the text turns to mush. A dedicated polar unwrap at 256–512px is enough — 512 puts roughly 10 pixels across a letter stroke.
- **The lathe geometry hands you the UVs.** Body is `u = angle / 2π`, `v = arc length along the profile`; the cap is a polar unwrap. Both fall straight out of the profile-and-revolve approach described below.
- **Generating the map needs no heavy dependency.** Draw the headstamp text into a height mask with Pillow. If a baked normal map is needed as well for a target that cannot derive one in-shader, a Sobel gradient over the height with numpy produces it.
- OBJ/MTL has no slot for a bare height map. Wire it through `bump` (or ship a derived normal via `norm`) so a plain Blender import still shows the stamp; the single-channel height remains the source of truth for the game engine.

Vertex colours are still the right tool for one thing: **soot discolouration on fired cases**, which is a genuine smooth gradient that flat materials cannot express. Fired cases are in scope, so this is needed — it is the only place in the pipeline that writes vertex colours.

Note that the OBJ vertex-colour extension (`v x y z r g b`) is non-standard, unlike the MTL texture references used elsewhere. Verify it survives import into the Blender version actually in use before relying on it for soot; a per-material split into clean and sooted regions is the fallback if it does not.

## Two asset sets

Keeping these apart is what lets one filename field mean two things without ambiguity — the directory says which.

- **Delivery** (`exported_models/`) — keyed by **variant** (a manufacturer), fully resolved: one groove style, one finish, one headstamp, with the maps rendered and wired into the MTL. This is what goes into the game.
- **Preview** (`exported_models/preview/`) — keyed by **groove style**, neutral materials, no baked textures. The designer applies stamp, normal map and finish live, so only geometry needs prebuilding. Without that split the preview set would multiply by every knob rather than the one that changes geometry.

A **variant** binds what a real manufacturer decides: groove style, finish and headstamp together. They live in `manifest.toml` rather than `bulletgen/specs/`, because they are project configuration — which ammunition this game wants — not reference data about how cartridges are dimensioned.

## Interfaces

This is a batch asset pipeline, not an interactive tool. The realistic usage pattern is one burst to generate everything the game needs, then occasional additions when a new calibre or manufacturer is wanted. Nobody sits in it. Two surfaces, and only two:

**A manifest plus a thin CLI.** A TOML file lists every cartridge and stamp variant the game needs, and a single command regenerates the whole set — that is the "one click". CLI flags stay available for one-off iteration on a single model while tuning. The manifest is the part that earns its keep: the real deliverable is *the set*, and a manifest makes it reproducible, diffable, and version-controlled next to the code. Adding a manufacturer becomes a three-line commit rather than something that lives only in a shell history.

Explicitly rejected: a TUI (a slower CLI for a small enumerable parameter space, and unscriptable), and a web front end for model browsing (Blender is already open and is a better 3D viewer than anything built here). Regeneration should be fast and idempotent, because the real loop is tweak → regenerate → alt-tab → reimport.

**The customisation designer.** `bulletgen preview` builds the preview set, serves `tools/designer/`, and opens it. Typing a brand name redraws the stamp on the model immediately; changing the groove style swaps which prebuilt OBJ is fetched; changing the finish is only a material colour write.

This narrows an earlier decision rather than reversing it wholesale. A web front end is still the wrong way to *browse* finished models — Blender is already open and is a better viewer. It is the right way to *edit*, because you cannot judge headstamp arc spacing or whether a chamfer reads at all without seeing it change as you type.

Mechanics worth knowing:

- **A server is needed**, because `fetch()` from `file://` is blocked. The "no server" goal softens to "no backend logic", with one exception: a localhost POST that appends a variant to the manifest and renders its maps. That write-back is why it is a `bulletgen` subcommand rather than a bare `http.server`. It appends rather than rewrites, so the manifest keeps its hand-authored comments and its diffs stay readable. It is also the **only** thing the local server does that the static build cannot.
- **three.js is vendored** under `tools/designer/vendor/`, resolved through an import map. No build step, no CDN.
- **The stamp is a `CanvasTexture`**, redrawn per keystroke; the normal map is a second canvas running the same Sobel as the Python side, so the preview shows real embossing rather than a flat decal.
- **Material colours are served from the palette** via the catalogue rather than duplicated in JS. MTL *text* is baked by Python into each bundle, so there is no JS material table at all.
- **Every URL in the designer is relative.** Absolute paths work under the local server and silently break a static host serving under a subpath. `tests/test_site.py` guards this.

**The drift risk is real and now tested.** `tools/designer/stamp.js` and `bulletgen/stamp.py` are two implementations of one layout, and the user designs against the JS one. Pillow and canvas will always rasterise text slightly differently — that is survivable. Disagreeing about *where* things go is not. So the placement arithmetic is extracted on both sides (`layout_of` / `layoutOf`) and diffed directly in `tests/test_stamp_parity.py`, which runs the JS under node. Python remains authoritative; a visible difference is a bug in the designer.

There are exactly three JavaScript mirrors of Python behaviour, and each is parity-tested under node by that same harness. Do not add a fourth without a reason that survives the question "could Python bake this instead?":

| JS | Python | Why it must exist |
|---|---|---|
| `stamp.js` `layoutOf` | `stamp.py` `layout_of` | The stamp is redrawn per keystroke |
| `manifest.js` `toTomlBlock` | `variants.py` `to_toml_block` | The block describes unsaved UI state |
| `manifest.js` `validateSlug` | `naming.py` `validate_slug` | The visitor types the slug |

**The one place Python is no longer authoritative** is the headstamp maps inside a zip downloaded from the static site: those are the browser's canvases, because the requirement is that the download match what is on screen. To keep the two rasterisers from diverging visibly, one font (Liberation Sans Bold) is vendored and placed first in *both* `stamp.py`'s `FONT_CANDIDATES` and `stamp.js`'s `FONT_STACK`, so the difference is antialiasing rather than letterforms. `bulletgen` itself still renders its maps with Pillow, and those remain the ones that ship in the delivery set.

## The static site

`bulletgen site` emits a directory of static files — no server-side code, GET/HEAD only — for hosting on dollama (served off this machine) or a static CDN. Everything the designer does still works there **except** manifest write-back, which becomes "copy the TOML block to the clipboard and paste it in yourself".

The whole thing rests on one fact: a delivery OBJ is a preview OBJ with one line changed.

```
$ diff exported_models/preview/9x19_case_radiused_lod0.obj \
       exported_models/9x19_case_federal_lod0.obj
4c4
< mtllib 9x19_case_radiused_lod0.mtl
> mtllib 9x19_case_federal_lod0.mtl
```

Projectiles and primers are byte-identical between the sets, because they carry no variant field. `o` group names come from the spec slug, not the filename. So the browser can turn preview geometry into a delivery set without any geometry code.

**Bundles** (`bulletgen/bundle.py`) are the unit of transport: one zip per cartridge × groove style, holding the preview OBJs, MTL text baked by Python for every finish, and a `bundle.json` of delivery-name *templates* carrying a `{variant}` token. The browser fetches one, substitutes the token, rewrites each `mtllib` line, adds its two canvas PNGs and a README, and re-zips.

Why this shape, in each case because the alternative was worse:

- **Templates rather than a `naming.js`.** No second naming implementation to keep in sync. See `naming.py`'s docstring.
- **MTL baked by Python rather than emitted in JS.** Avoids a parity surface over float formatting for ~18 KB of text per bundle. All finishes ship so changing finish stays a colour write with no refetch.
- **The token lives in metadata, never in the geometry bytes.** Substituting inside an OBJ would force an inflate/re-deflate anyway and leave a magic string in shipped models.
- **The viewer reads from bundles too**, so the deployment is ~7 MB rather than ~41 MB and the download costs zero extra network bytes — a bundle fetched to display the case has already loaded everything the zip needs. `--with-models` still emits loose OBJs when you want to `curl` one.
- **One zip implementation.** The old `POST /api/download` is gone; local preview serves the same bundles, so there is one code path and one set of tests.

The two modes differ in exactly one JSON literal and zero URLs: `catalogue.json` carries `capabilities.saveToManifest`, true from the live server and false from the baked file.

### Nothing may exceed `MAX_SERVED_BYTES`

**A hosting limit, not a format one.** dollama refuses a whole-file GET above roughly 2.5 MB with a 413 and the advice "request a byte range" — advice which does not work, because ranged requests are refused too. Measured against the live host: 2.5 MB served, 3.0 MB did not.

The complete delivery set used to be one 39 MB `bulletgen-all.zip`, which meant the "download everything" button on the deployed site had never once worked, and nothing said so. It now goes out as ~70 pieces under `models/full/`, split along the lines the set already has — a case, its rounds and its headstamps belong to one manufacturer; projectiles are shared across a cartridge's variants; primers across everything. Per-*cartridge* is the obvious first split and it is not enough: nine of fifteen come out over the limit.

Two things keep this from recurring:

- **`bulletgen site` fails the build** when any emitted file is over the limit, rather than warning. The whole failure mode was a file that looked fine locally.
- **The browser stitches the pieces with `mergeZips`**, which copies the already-compressed bodies through and rebuilds only the offsets. Re-deflating 40 MB in a tab would be slow and memory-hungry for a byte-identical result; as it is, the merge takes about 20ms. `tests/test_delivery_parity.py` byte-compares the stitched archive against a real pipeline build, because an offset mistake here would surface as a corrupt zip in somebody's Blender import rather than as an error.

## Domain model

The distinction matters throughout the code and in anything shown to the user:

- **Cartridge** — the whole round. Colloquially "a bullet", but not what the word means here.
- **Projectile / bullet** — the part that leaves the barrel.
- **Case** — the container. Holds the propellant, the primer at the head, the projectile at the mouth.
- **Primer** — the small cup in the centre of the case head. Visually distinct (different metal, often a different colour from the brass) and dented once fired.

Cases are generated **fired and unfired**. A fired case differs by: a dented primer (or an empty pocket if it has been knocked out), a slightly expanded and fire-formed body, a mouth no longer crimped onto a projectile, and soot discolouration — which is the one place vertex colours earn their keep, being a smooth gradient rather than geometry.

Case geometry falls into a handful of families, and the profile generator needs to cover all of them:

- **Rimless bottleneck** — 5.56×45, 7.62×51/.308, .30-06, 7.62×39: a wide body necking down to a narrower neck.
- **Rimless straight-wall** — 9×19, .45 ACP: mild taper, no shoulder.
- **Rimmed** — .38 Special, .357 Magnum, .22 LR: a flange at the head wider than the body. Also **rimmed bottleneck**, 7.62×54mmR, which is both.
- **Semi-rimmed** — 6.5×50 Arisaka: a small rim standing proud of the body *and* an extractor groove beneath it.
- **Rebated rim** — 5.7×28, .50 Beowulf: rim narrower than the body.
- **Belted** — .300 Win Mag: a raised band just forward of the extractor groove. The one still unimplemented.

**A family is not an atom.** It resolves to three independent things, and the geometry branches on those rather than on the family name — otherwise the list becomes a cross product and every new combination is a new special case:

| | values | decides |
|---|---|---|
| head | grooved / flanged | whether there is an extractor groove or a flange |
| body | straight / bottleneck | whether there is a shoulder |
| rim | level / proud / rebated | where the rim sits relative to the base |

Rimless, semi-rimmed and rebated all share the *grooved* head shape and differ only in that third column — which is a number, not a shape. That is why the family label still has to be declared and validated: a mislabelled spec would build a perfectly good model of the wrong cartridge, and only the label catches it. `RIM_TOLERANCE` is the line between "a rimless rim is drawn a hair proud of the body" (9×19 is 9.96 on a 9.93 base) and "this cartridge has an actual rim".

The one place this leaks into the rest of the code is that **the widest point of a case is not always its rim** — on a rebated case it is the body. Both `_sanity_check` and the dimensional tests allow for that.

### Projectile types

The projectile varies independently of the case — the same 9×19 case takes any of these — which is why `projectile-type` is a filename field and the case has none. The common types:

- **FMJ** (full metal jacket) — lead core, copper jacket, ogive nose. The baseline.
- **JHP** (jacketed hollow point) — a cavity in the nose that expands on impact. Visibly open at the tip.
- **SP** (soft point) — jacket stops short, leaving exposed lead at the nose.
- **AP** (armour piercing) — a hardened steel or tungsten penetrator core. Often close to FMJ in profile, distinguished mainly by tip colour coding.
- **Tracer** — pyrotechnic composition in the base, coloured tip.
- **Frangible** — compressed powdered metal, designed to break up. Usually a plain profile with a distinctive matte finish.
- **Wadcutter / semi-wadcutter** — flat-nosed target rounds, revolver calibres.
- **Ballistic tip** — a coloured polymer insert in the nose.

Tip colour coding is a real convention and carries meaning, not just decoration — in US practice black indicates armour piercing, red or orange a tracer, and 5.56 M855 is widely known by its green tip. Treat the tip colour as data belonging to the projectile type.

**This needs no new machinery.** A projectile type is exactly two things: a different 2D profile, and a different split of material regions (jacket / lead / steel / polymer tip). Both drop straight into the lathe-and-face-groups approach already described. Even a hollow point's cavity is a surface of revolution. Ballistic tip, tracer and frangible turned out to need *nothing* but a type entry — they are ogives with a different material split, which `tip_material`/`tip_fraction` already expressed.

Three fields on a type exist because "appearance only" was very slightly too strong:

- **`nose_fraction` / `meplat_fraction`** on `flat` noses. The wadcutter family is a truncated cone, so the cartridge's ogive length and meplat — both derived for a pointed bullet — mean nothing, and it carries its own proportions. They are fractions rather than measurements, so a type is still portable across calibres.
- **`length_fraction`**, which scales the cartridge's `projectile_length`. That figure is fitted to the mass of *one* nominal bullet, so a type that is genuinely a different weight has to say so: a .38 wadcutter is 148gr where the length was fitted to 158gr, and unscaled it comes out near 200gr. The density check catches this immediately, which is exactly what that check is for.
- **`seated_flush`**, because a full wadcutter is seated level with the case mouth and its round is therefore as long as its case, not the published overall length.

The one exception is **skiving** — the radial serrations cut into some hollow point jackets. Those are not rotationally symmetric, so like the headstamp they break the revolve, and like the headstamp they are a good candidate for a normal map rather than geometry.

Not every type exists for every cartridge — there is no armour piercing .22 LR and no wadcutter 5.56. The manifest should therefore express which types each cartridge supports rather than assuming a full cross product, or the generator will emit a large number of models that do not exist in reality.

### Geometry approach

Nearly every part of a cartridge is a **surface of revolution**, so each component is a 2D profile of `(radius, z)` points lathed around the axis. The headstamp is the main feature that is *not* a revolve and needs separate treatment.

Implementation notes that are easy to get wrong:

- **Traversal direction is load-bearing.** Walk the cross-section so the metal stays on the *left*: up the outside, in across the top, down the inside, out across the bottom. Reversed, the model exports inside-out. `mesh.signed_volume` catches it.
- **LOD is two independent knobs**, not a decimation pass: radial segment count, and a filter on each point's `detail` field. Only fillet arcs may be `DETAIL_HIGH` — marking structural points as high-detail silently changes the *shape* at lod1, not just its smoothness.
- **Material regions come free.** A profile point tags the material for every face generated forward of it, which is what produces the exposed lead base, the soft-point nose and the coloured AP tip without extra machinery.
- **Cases are hollow**, including the flash hole. Not optional — the case is a standalone deliverable and a solid one reads as a brass slug through the mouth.

### Extractor groove styles

The groove near the case head exists so the extractor claw can grip the case and pull it out of the chamber. Real cases vary noticeably here — square, chamfered, radiused, long-tapered — and the variation is **not** determined by cartridge. Standards give a tolerance envelope (groove diameter, rim thickness, bounds) but not a shape; within it the profile is essentially the shape of the form tool that cut it. It is therefore a **manufacturer** trait.

What is and is not negotiable, which is what `GrooveStyle` in `cases.py` encodes:

- **Rear wall** — the forward face of the rim, which the claw actually engages. Stays at or near perpendicular in every style. This is the functional face and a test asserts it never leans more than 10°.
- **Forward wall** — the ramp back out to body diameter. Barely constrained; this is where most real variety lives.
- **Head edge** — varies. A chamfer helps the case slide under the extractor claw when feeding.

Four styles ship: `square`, `chamfered` (military-looking, straight bevels), `radiused` (modern commercial, the default) and `tapered`. A chamfer is expressed as a one-segment fillet, so `ProfilePoint.fillet_segments` picks a straight cut over a radius per corner. Styles converge at lod1, where all fillets are dropped.

**When manufacturer profiles land with the headstamps, they should drive this**, since headstamp and groove style are both manufacturer properties. At that point case filenames will need a manufacturer field — currently a style is a build-time choice with no effect on the name, so generating two styles of the same cartridge overwrites.

### Spec data

Dimensions are published by SAAMI (US) and CIP (Europe); cite which, since they disagree slightly. Each cartridge in `bulletgen/specs/cartridges.toml` splits into two blocks, and the split matters:

- **`published`** — envelope dimensions from the standard, with a `source` string. Authoritative. Never edit from memory.
- **`modelled`** — internal geometry the drawings do not give in citable form: web thickness, extractor groove placement, neck length, wall thickness, projectile length. Plausible values, not standards. **This is where to look first when a model looks wrong.**

Projectile lengths are the softest data in the project. They are calibrated so the modelled volume matches the nominal bullet weight at an assumed density, with the derivation recorded in the file. Real measured bullet lengths should replace them outright if available.

Dimensions live with the cartridge; a projectile *type* supplies only nose family, material regions, tip colour and a few shape *proportions* (see **Projectile types** above). That keeps a new type a few fields rather than a new set of measurements.

**Heeled bullets.** A rimfire's bullet is as wide as the outside of its case, with a narrower heel inside — which means `neck_diameter == bullet_diameter` and the case appears to have no wall. `gripped_diameter` resolves this: the mouth closes on the heel where one exists. The heel is modelled, not published, because the infoboxes do not carry it.

**Rimfire.** `primer = "none"` is a real path, not just a reserved value: no primer pocket, no flash hole, no primer model, and a round that is two objects rather than three. The head face runs solid to the axis, and `primer_fraction` is zero, so a rimfire headstamp may use the middle of the head — which is where the single letter on real rimfire brass sits.

## Open design questions

These came from the user and are not yet decided. Ask before assuming an answer; do not silently pick one and build it out.

- **Headstamp content** — *what* the markings say, not how they are rendered (that is settled: texture plus normal map, see above). Real headstamps carry the **manufacturer** and the **calibre designation**, and often more: military brass typically uses a manufacturer code plus a two-digit year (and a NATO cross on NATO-spec ammunition), while commercial brass usually spells out a brand name and the calibre. So the answer to "manufacturer or size?" is normally both. Customisable is the right call; the open part is what the default set of manufacturers and layouts should be.

## Known technical risk

Head maps vary per cartridge type and per manufacturer, so their count grows with the product of the two while the body materials stay shared. Single-channel height keeps each one cheap, so this is fine at the scale of a handful of cartridges, but it is the thing to watch if the ammunition list grows.

**Atlasing is the mitigation, and it is deliberately deferred.** The real win is not sharing across calibres — those are different meshes and will not batch together regardless. It is many instances of the *same* mesh with different stamps (a box of mixed-manufacturer 9mm): separate maps mean separate materials, which breaks instancing on an otherwise identical mesh, whereas one atlas plus a per-instance UV offset stays a single draw. Two reasons not to build it yet:

- It is an engine-side optimisation. The per-instance UV offset comes from a material parameter, and **OBJ cannot express it** — OBJ UVs are static per file, so doing it here means baking duplicate meshes just to vary the offset, giving most of the saving back.
- Nothing has shown texture count to be a bottleneck.

Emit one map per stamp, keep one file = one stamp for debuggability, and add atlas packing as a downstream build step if a profiler ever asks for it.
