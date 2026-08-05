# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Status

Geometry and textures are implemented: cases, primers, projectiles and assembled rounds at two LODs, plus headstamp height and normal maps, hull print and ribbing maps, and a live customisation tool that also builds as a static site. Twenty-five cartridges across **two case archetypes** -- drawn metallic cases, and 12-gauge shotshells with hulls, wads, payloads and crimps. Fired cases are specified but not generated.

A shotshell's plastic is chosen independently of its metal: `finish` is the head and primer, `hull` the tube. Ribbing is a normal map on the printed band rather than geometry, so it costs nothing at either LOD, and the print can be masked to the rib crowns the way a roller leaves it on a real fluted hull.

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
- **LOD shape stability** — lod1 volume within 5% of lod0. This exists because it caught a real bug: the bottleneck case's interior neck and shoulder were marked as high-detail, so lod1 dropped them and replaced the powder cavity with a plain cone. **Only fillet arcs and curve tessellations may be `DETAIL_HIGH`, and any such run must keep enough `DETAIL_BASE` points that lod1 holds the silhouette** — which is what this check measures. Structural points must never be high-detail. The rule reads "fillets and tessellations" rather than "fillets" because the ogive has always been the latter: `_ogive_points` marks most of its curve `DETAIL_HIGH` and deliberately keeps about four points, and the spherically blunted nose does the same with its cap.

- **Density** — multiply `signed_volume` by the material density and compare against what the real bullet weighs. This used to be a note saying "do it by hand"; it is now `tests/test_density.py`, because `projectile_length` is fitted rather than published and a fitted number with nothing checking it drifts. The two figures it was fitted to — `projectile_nominal_grains` and `projectile_density_g_cm3` — live in the spec table rather than in a comment, which is the whole reason it can be a test. It also catches the subtler failure: a length that matches the mass but not the *real bullet*, which means the density assumption is wrong. .50 BMG is the clearest case — at the usual 10.75 the modelled M33 came out a full calibre short, because M33 has a steel core and weighs what steel weighs. At 7.87 it lands within 0.2% of the real 58.7 mm.
- **Load applicability** — the sweeps read `manifest.toml` rather than taking the cross product of every cartridge against every load. Merely wasteful while everything was a metallic centrefire round; a test failure now that the set contains buckshot and 12-gauges. `tests/loads.py` owns that, and `tests/test_variants.py` asserts every cartridge in the spec table is actually built and claimed by a manufacturer — two silent gaps that meet there, neither of which raises anything on its own.

- **Measurement** — `bulletgen/metrics.py` weighs a built model, and `tests/test_geometry.py` checks the figures it produces against the published overall length and widest diameter. This is the density check's sibling rather than a second implementation of it: a projectile is weighed at the same averaged `projectile_density_g_cm3` that `test_density.py` uses, so the two agree by construction. The same numbers are baked into every bundle and shown in the designer, which means the dimensional check is now visible on screen rather than only in a test run.
- **Volume partition** — per-material volumes must sum to the closed volume of their mesh. `mesh.volume_by_material` measures an *open* region, which is only sound because of the vector field it picks (`F = (x, y, 0)/2`, whose flux through a flat annulus perpendicular to Z is zero, so the caps that would close a region contribute nothing). The property that makes the parts meaningful is the same one that makes them sum, so the sum is the thing to assert. It matters: a shotshell's brass head and plastic tube share one `o` group with a nine-to-one density difference, and weighing that group at one density put a 12-gauge at 84 g against a real 48.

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

12ga_case_federal-shell_lod0.obj    hull and crimp, as two groups
12ga_payload_00buck_lod0.obj        the load; the third field is a payload here
12ga_wad_00buck_lod0.obj            the shot cup that carries it
12ga_marking_federal-shell.png      printed down the side of the hull; no LOD
```

Part values are `case`, `projectile`, `primer`, `round`, `payload` and `wad`. The last two are a shotshell's: they are separate parts rather than material regions of the round because they really are separate objects — a fired shell leaves the wad on the ground and sends the payload downrange. `bulletgen/naming.py` is the single source of truth and is deliberately pure — explicit fields in, string out, no filesystem access. It is **not** mirrored in JavaScript; the designer reads names it produced. Only `validate_slug` is mirrored, because the designer must reject a slug the visitor typed.

**Primers are the one exception to cartridge-first naming.** Primer dimensions are largely standardised (small is .175″, large is .210″ across all centrefire cartridges), so a primer model is keyed by size and shared by every cartridge that takes it. The first field is the part rather than a cartridge slug, and there is one model per size rather than one per calibre. Four sizes ship: `small` and `large` are the standardised pair, and two are genuinely different objects rather than size variants -- `bmg` is the .50 BMG's arsenal primer, nearly twice a large rifle one, and `209` is a shotshell battery cup, which is a cup inside a cup and so a different *shape*. Pistol and rifle primers of a given size differ by well under 0.2 mm, which is invisible at this scale. `fired` will apply to primers as well as cases once spent variants land — a struck primer is dented. Rimfire cartridges have no primer at all, so a spec may legitimately declare `primer = "none"`.

Rules, each of which exists for a reason:

- **All lowercase.** macOS is case-insensitive and Linux is not, so a `Case`/`case` mismatch works locally and fails on CI — a miserable bug to chase.
- **`-` inside a field, `_` between fields.** Lets slugs like `30-06` survive intact.
- **The cartridge slug is an explicit field in the spec table, never derived from the display name.** Cartridge designations are hostile to filenames: `.30-06 Springfield` contains a hyphen, `.45 ACP` a space and a leading dot (which hides the file on Unix), `5.56×45mm` a dot and possibly a Unicode `×`. If Python and JS each slugify by algorithm they will diverge — `.30-06` could plausibly become `30-06`, `3006`, or `30_06`. Both sides read the stored slug verbatim, so there is no shared algorithm to keep in sync. This is the mitigation for the cross-language risk noted above; do not replace it with a slugify function.
- **`lod0`/`lod1`, not `high`/`low`.** Matches what engines expect, and leaves room for a middle tier.
- **`round` for the assembled model**, since `cartridge` is already the first field and would read confusingly.
- **MTL matches its OBJ basename.**

Field presence is determined by the part, so the varying field count is unambiguous:

- `projectile-type` appears on `projectile`, `round`, `payload` and `wad`, never on `case` — the case is identical whatever is loaded into it. **On a shotshell that field holds a payload slug** (`12ga_payload_00buck_lod0`) rather than a projectile type. They share the position rather than getting one each, because `ModelName.parse` reads fields by position and a fourth optional field would make the count ambiguous; which registry a slug belongs to follows from the cartridge's construction, which the caller already knows.
- `variant` appears on `case` and `round`, the two parts that carry case geometry. Never on `projectile` or `primer`, which are shared across variants — that sharing is the point, since it avoids duplicating identical meshes.
- `fired` appears only on `case` and `primer`. A fired round does not exist as an object: firing is what separates the two.
- The headstamp map carries a variant but **no LOD** — one map serves both poly levels, which is a consequence of doing the stamp as a texture. Do not generate per-LOD duplicates. The height map takes the bare name because it is canonical; the derived normal is suffixed `_normal`. The hull marking map follows the same rule and is **also a pair, but inverted**: its canonical map is colour (`12ga_marking_federal-shell.png`), because print is ink lying on the plastic, and the `_normal` beside it is not derived from that colour at all — it carries the *ribbing*, which is relief the print knows nothing about. A variant with no ribs ships only the albedo. No rib height map ships in either case: the relief holds no design information the rib count does not, so the manifest field is the source of truth and the map is a rendering of it.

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

**Print on a hull is the exception, and it is albedo.** That rule above is about an *impressed* headstamp, and it is right about one: the brass is uniform, the letters read darker only because they are recessed, and there is no colour to store. Print is not impressed. The brand and gauge down the side of a shotshell hull are ink of a different colour lying on the plastic; they do not deform it, and a height map of them would be flat. So `markings.py` writes colour, through `map_Kd`, and it is the only thing in the project that does.

Five consequences, all of which are the cost of that. The first two are about which faces the map may touch, and both were found by looking at a shell rather than at a test:

- **The printed band is its own material, `hull-print`.** `hull-body` is the same plastic everywhere else — the mouth, the inside wall, the crimp — and the split mirrors `case-body` / `case-head` exactly: the body is one flat colour and one region carries a map. It has to be two names rather than a UV range, because `map_Kd` applies to a whole material. While they shared a name, a profile point's material tag applying *forward* meant the print ran over the mouth rim and all the way down the bore, sampling the texture with UVs that never meant anything.
- **The material under a `map_Kd` is written white.** Renderers disagree about whether the map replaces the diffuse value or multiplies it, and since the map already carries the plastic colour, one that multiplies gives the hull colour *squared* — a shell far darker than its finish, with white ink coming out as a muddy tint of it. White makes both readings agree. The same applies in the viewer, where three.js multiplies `color` by `map`.
- **The map carries the hull colour as well as the ink**, because `map_Kd` replaces a material's diffuse value rather than tinting it. A marking map therefore belongs to a *hull colour* as well as a variant — fine, since a variant chooses one, but it means these cannot be shared the way geometry is.
- **The band needs its own UV run.** Cylindrical `v` is distance around the whole closed profile, which continues over the mouth, down the inside wall and through the primer pocket — so the printed outside of a hull gets about a quarter of it, and how big a quarter depends on the cartridge and even on which crimp it has. `UV_BAND` renormalises `v` across the contiguous run that shares the mode, so the printed tube fills 0..1 on its own.
- **Ribbing lands on that same band, which makes `hull-print` the first material here to carry two maps.** Real hulls are fluted, and the print on a fluted hull catches only the crowns — so the ink mask and the relief have to share one rib phase exactly, and they do: `rib_height` is the single function, and `ink_covers`, `rib_normal_rgb` and `rib_shade` are all functions of it. Ribbing is texture rather than geometry for the same reason the headstamp is: a rib is about a tenth of a millimetre on a 20mm tube, so it never touches the silhouette and the low-poly hull gets it for nothing.

  **The occlusion term is not optional, and this is the part that is easy to get wrong.** A normal map cannot say which of two *flat* surfaces is the higher one: the top of a crown and the floor of a groove face the same way and shade identically, so all the relief lives in the slopes between them. Rendered that way a ribbed hull reads as a bevelled zigzag, and — the symptom that found it — the print appears to sit in the troughs rather than on the ribs. A groove is dark because it is shadowed, so `RIB_OCCLUSION` darkens the albedo into it. Note what could *not* have been wrong: the ink mask puts print on the crowns by construction, since it and the relief are the same function, and the parity test pins that. Only the shading could have been at fault, which is what made it diagnosable rather than a coin flip. The normal's sign is the textbook `-dh/du`, matching `stamp.height_to_normal`, whose headstamps demonstrably read as impressed.

Vertex colours are still the right tool for one thing: **soot discolouration on fired cases**, which is a genuine smooth gradient that flat materials cannot express. Fired cases are in scope, so this is needed — it is the only place in the pipeline that writes vertex colours.

Note that the OBJ vertex-colour extension (`v x y z r g b`) is non-standard, unlike the MTL texture references used elsewhere. Verify it survives import into the Blender version actually in use before relying on it for soot; a per-material split into clean and sooted regions is the fallback if it does not.

## Two asset sets

Keeping these apart is what lets one filename field mean two things without ambiguity — the directory says which.

- **Delivery** (`exported_models/`) — keyed by **variant** (a manufacturer), fully resolved: one groove style, one finish, one headstamp, with the maps rendered and wired into the MTL. This is what goes into the game.
- **Preview** (`exported_models/preview/`) — keyed by **groove style**, neutral materials, no baked textures. The designer applies stamp, normal map and finish live, so only geometry needs prebuilding. Without that split the preview set would multiply by every knob rather than the one that changes geometry.

A **variant** binds what a real manufacturer decides: groove style, finish, hull colour, headstamp and hull markings together.

**`finish` and `hull` are separate axes, and conflating them was a real bug rather than a tidiness complaint.** A finish is the metal of the head and the primer; a hull is the colour of the plastic tube. They used to be one field, and the names hid what that cost: `shell-blue` quietly bound a *nickel* head to its blue tube, so there was no way to ask for a blue hull on brass, or a nickel head on a red one, and nobody could see that from the manifest. Combined Systems was the variant carrying that, and it keeps its nickel head now because it says so.

A variant may also scope itself to certain *loads* as well as certain cartridges, and splitting the two fields did **not** remove the need for that. Hull colour follows the load rather than the maker — orange is a flare, blue is less-lethal, near enough universally, so that nobody chambers the wrong one in the dark — and a variant still names exactly one hull colour. Without the scope, a red birdshot variant would still emit a red flare. Variants live in `manifest.toml` rather than `bulletgen/specs/`, because they are project configuration — which ammunition this game wants — not reference data about how cartridges are dimensioned.

## Interfaces

This is a batch asset pipeline, not an interactive tool. The realistic usage pattern is one burst to generate everything the game needs, then occasional additions when a new calibre or manufacturer is wanted. Nobody sits in it. Two surfaces, and only two:

**A manifest plus a thin CLI.** A TOML file lists every cartridge and stamp variant the game needs, and a single command regenerates the whole set — that is the "one click". CLI flags stay available for one-off iteration on a single model while tuning. The manifest is the part that earns its keep: the real deliverable is *the set*, and a manifest makes it reproducible, diffable, and version-controlled next to the code. Adding a manufacturer becomes a three-line commit rather than something that lives only in a shell history.

Explicitly rejected: a TUI (a slower CLI for a small enumerable parameter space, and unscriptable), and a web front end for model browsing (Blender is already open and is a better 3D viewer than anything built here). Regeneration should be fast and idempotent, because the real loop is tweak → regenerate → alt-tab → reimport.

**The customisation designer.** `bulletgen preview` builds the preview set, serves `tools/designer/`, and opens it. Typing a brand name redraws the stamp on the model immediately; changing the groove style swaps which prebuilt OBJ is fetched; changing the finish is only a material colour write.

This narrows an earlier decision rather than reversing it wholesale. A web front end is still the wrong way to *browse* finished models — Blender is already open and is a better viewer. It is the right way to *edit*, because you cannot judge headstamp arc spacing or whether a chamfer reads at all without seeing it change as you type.

Mechanics worth knowing:

- **A server is needed**, because `fetch()` from `file://` is blocked. The "no server" goal softens to "no backend logic", with one exception: a localhost POST that appends a variant to the manifest and renders its maps. That write-back is why it is a `bulletgen` subcommand rather than a bare `http.server`. It appends rather than rewrites, so the manifest keeps its hand-authored comments and its diffs stay readable. It is also the **only** thing the local server does that the static build cannot.
- **The preview server sends `Cache-Control: no-store`.** The loop this exists for is tweak → regenerate → look, and `SimpleHTTPRequestHandler` sends `Last-Modified` with no cache directive, which lets a browser hold a bundle zip across a rebuild on its own heuristics. That failure is invisible in the worst way — the page is fine, the zip is fine on disk, and the model on screen is simply an old one, so you go looking for a bug in geometry that was already fixed. Nothing is traded away by refusing on localhost. A static host is the opposite case and gets no such header.
- **three.js is vendored** under `tools/designer/vendor/`, resolved through an import map. No build step, no CDN.
- **A mesh's `material` must keep its shape — array or single — and `meshes.js` owns that.** three.js draws an array material by iterating `geometry.groups`, one call per group, and draws a single material outright; `OBJLoader` only calls `addGroup` when a mesh has more than one material. So normalising a lone material into a one-element array gives "array material, zero groups": valid geometry, valid material, in the scene, never drawn, and *nothing* logged. That was 1472 of 3584 meshes — the star crimp, the shot cup, the payload, and the primer on every metallic cartridge, which went unnoticed because a primer sits in its pocket where the case hides it. `tests/test_viewer_meshes.py` asserts the draw-call count is non-zero rather than trusting the rule to stay obvious.
- **The stamp is a `CanvasTexture`**, redrawn per keystroke; the normal map is a second canvas running the same Sobel as the Python side, so the preview shows real embossing rather than a flat decal. The hull print and its rib normal are two more, drawn the same way, with a preview panel of their own — non-square, because the band's proportions come from the cartridge and the crimp rather than being chosen.
- **The viewport carries a metrics overlay**: length, width, mass and triangle count for whatever is on screen, with the published length beside it on an assembled round. Every figure is baked by Python (see `metrics.py`); the designer formats and nothing more.
- **Material colours are served from the palette** via the catalogue rather than duplicated in JS. MTL *text* is baked by Python into each bundle, so there is no JS material table at all.
- **Every URL in the designer is relative.** Absolute paths work under the local server and silently break a static host serving under a subpath. `tests/test_site.py` guards this.

**The drift risk is real and now tested.** `tools/designer/stamp.js` and `bulletgen/stamp.py` are two implementations of one layout, and the user designs against the JS one. Pillow and canvas will always rasterise text slightly differently — that is survivable. Disagreeing about *where* things go is not. So the placement arithmetic is extracted on both sides (`layout_of` / `layoutOf`) and diffed directly in `tests/test_stamp_parity.py`, which runs the JS under node. Python remains authoritative; a visible difference is a bug in the designer.

There are exactly four JavaScript **modules** mirroring Python behaviour, and each is parity-tested under node by that same harness. Do not add a fifth without a reason that survives the question "could Python bake this instead?":

| JS | Python | Why it must exist |
|---|---|---|
| `stamp.js` `layoutOf` | `stamp.py` `layout_of` | The stamp is redrawn per keystroke |
| `manifest.js` `toTomlBlock` | `variants.py` `to_toml_block` | The block describes unsaved UI state |
| `manifest.js` `validateSlug` | `naming.py` `validate_slug` | The visitor types the slug |
| `markings.js` `layoutOf` / `mapSize` / `ribHeight` / `ribNormalRgb` / `inkCovers` / `ribShade` | the same names in `markings.py` | The hull marking and its ribbing are redrawn per keystroke |

**The count is of modules, not functions**, and the distinction is load-bearing. A new pure function inside an already-mirrored, already-parity-tested module extends an existing test; a new *file* that mirrors Python opens a surface nothing is watching. That is the thing to justify. The rib functions arrived under the fourth row for exactly this reason, and they are held to a stricter standard than anything else here: their encoded bytes are compared **exactly** rather than within a tolerance, which is affordable because the slope is a central difference on `rib_height` rather than the derivative of the smoothstep — both languages then run the identical sequence of float64 operations on identical inputs, and there is no derivative algebra to keep in step.

The fourth row earned its place on the same test as the first: the visitor types the text, so it has to redraw as they type, and Python cannot bake something that does not exist yet. `mapSize` is mirrored as well as the layout because the marking texture is sized from the band's proportions rather than being square, and a browser that guessed a different size would place every line correctly on a canvas of the wrong shape. Adding it immediately caught a real divergence: Python's `round` rounds halves to even and JavaScript's `Math.round` rounds them up, and a three-line block on a 384-pixel band lands on exactly that half. `markings._round_half_up` exists because of it.

Two things that look like they should be mirrors and deliberately are not:

- **Sideways print is a dimension swap, not an orientation branch.** Text running along the tube is the same layout on a band turned on its side, so both renderers swap width and height, call the one `layout_of` they already have, and rotate the result. `layout_of` never learns which way up it is. What *is* tested is the rotation direction, because three sign conventions have to agree there — Pillow rotates anticlockwise for a positive angle, canvas rotates clockwise in its y-down space, and the texture is uploaded with `flipY` — and getting one backwards gives a mirrored map that reads as a design choice rather than a bug.
- **Dimensions and mass are baked, not computed.** `bulletgen/metrics.py` measures every model at bundle time and ships the numbers in `bundle.json`; the designer only formats them. Mass is volume times density and both live in the spec table, so this is the clearest possible case of "Python could bake it instead".

**The one place Python is no longer authoritative** is the headstamp and hull maps inside a zip downloaded from the static site: those are the browser's canvases, because the requirement is that the download match what is on screen. To keep the two rasterisers from diverging visibly, one font (Liberation Sans Bold) is vendored and placed first in *both* `stamp.py`'s `FONT_CANDIDATES` and `stamp.js`'s `FONT_STACK`, so the difference is antialiasing rather than letterforms. `bulletgen` itself still renders its maps with Pillow, and those remain the ones that ship in the delivery set.

**And one place it cannot be: an uploaded logo.** The designer accepts an image file and composites it into the hull print. That file exists only in the visitor's tab, so `bulletgen` cannot reproduce it — the browser's zip has it and a pipeline build does not. This is a deliberate, accepted divergence rather than an oversight, and it is contained by never writing it anywhere: the logo is absent from `payloadOf()`, from `toTomlBlock`, and from `MARKING_KEYS`, so no manifest can claim something the pipeline would silently drop. The UI says so in as many words whenever a logo is loaded, and `tests/test_site.py` greps for all three absences, because a silent-data-loss path deserves an assertion rather than a comment.

Its placement crosses no boundary either: the logo takes the first line slot, so `layout_of` is called with one more line than there is text. Python computes an identical layout for an identical count — it simply never has a reason to.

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

The complete delivery set used to be one 39 MB `bulletgen-all.zip`, which meant the "download everything" button on the deployed site had never once worked, and nothing said so. It now goes out as ~70 pieces under `models/full/`, split along the lines the set already has — a case, its rounds and its headstamps belong to one manufacturer; projectiles are shared across a cartridge's variants; primers across everything. Per-*cartridge* is the obvious first split and it is not enough: most come out over the limit.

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
- **Belted** — .300 Win Mag and .458 Win Mag: a raised band at rim diameter sitting just forward of the extractor groove, which the case headspaces on. It is its own `rim` value rather than `proud`, because the claim carries obligations a number alone cannot: the groove is still there and still extracting, and a spec saying `belted` must actually carry a `belt_diameter` or it would build a perfectly good rimless case and be silently the wrong cartridge.

**A family is not an atom.** It resolves to three independent things, and the geometry branches on those rather than on the family name — otherwise the list becomes a cross product and every new combination is a new special case:

| | values | decides |
|---|---|---|
| head | grooved / flanged | whether there is an extractor groove or a flange |
| body | straight / bottleneck | whether there is a shoulder |
| rim | level / proud / rebated / belted | where the rim sits relative to the base |

Rimless, semi-rimmed and rebated all share the *grooved* head shape and differ only in that third column — which is a number, not a shape. That is why the family label still has to be declared and validated: a mislabelled spec would build a perfectly good model of the wrong cartridge, and only the label catches it. `RIM_TOLERANCE` is the line between "a rimless rim is drawn a hair proud of the body" (9×19 is 9.96 on a 9.93 base) and "this cartridge has an actual rim".

The one place this leaks into the rest of the code is that **the widest point of a case is not always its rim** — on a rebated case it is the body, and on a belted one it can be the belt. The rule lives on the spec as `CartridgeSpec.widest_diameter`, so `cases.sanity_check` and the two dimensional tests cannot drift apart from it.

### Construction: the fourth axis

**The three columns above describe a drawn metallic case, and they describe every one of them.** A shotshell is not a variation on that. It is a plastic tube pressed into a brass head, with a base wad plugging the bottom and a folded crimp closing the top over a payload that is not a projectile. None of the three columns has an answer for it, and stretching one to fit would have meant a family label that no longer meant what it says.

So `construction` is a fourth, orthogonal axis — `metallic` or `shotshell` — and a 12-gauge still declares `family = "rimmed"`, which is dimensionally true: its rim stands 8% proud of its head. That keeps the head shape, the groove styles and the rim validation working on it exactly as they do on a .38 Special. What changes is which dimensions exist and how the walls are drawn, and both live in `bulletgen/shotshell.py` rather than branching `cases.py`.

Three things follow, each of which is a real departure rather than a detail:

- **The crimp is not a surface of revolution.** A six-fold star crimp is generated directly as a closed mesh in `bulletgen/crimp.py` and merged as its own `o` group, the way the primer and the projectile already are. Two independently closed shells merged still satisfy the watertight check, so nothing has to be welded. This is the same shape of problem the headstamp has — the feature that identifies the object at a glance is the one the lathe cannot make — and it gets the *opposite* answer, because a stamp is a tenth of a millimetre deep and a crimp is the silhouette. A **roll** crimp is a revolve and stays in the profile; slugs and flares really are roll-crimped, so that is not a shortcut.
- **A payload is not a projectile.** `specs/payloads.toml` is a separate table for the same reason a projectile type is separate from a cartridge: every field on a projectile type — ogive, meplat, boat tail, heel — assumes one solid thing seated in a case mouth, and buckshot is nine loose spheres. Payloads declare a `form`: `lathe` (an ordinary revolve), `column` (a cylinder standing in for shot too fine to draw), or `pellets` (N spheres, the only other thing here that is not a revolve). They share the manifest key and the filename field with projectile types, and `loader.load_loads` merges the two registries and asserts they never collide — which registry a slug came from follows from the cartridge.
- **Parts that touch must not be coincident.** The hull, the crimp, the wad and the payload are separate closed meshes merged into one round, and `weld_map` treats coincident vertices as one — so a cap sitting exactly on the mouth of the tube turns their shared ring into an edge with four faces, and the watertight check is right to object. Real parts have clearance, so the model has some too: `payloads.SEAT_CLEARANCE` and `crimp.CLEARANCE` exist for that and nothing else.

**Low-poly pellets are scaled to preserve volume.** An inscribed polyhedron always holds less than the sphere it approximates, and at lod1 segment counts it holds about a fifth less — enough to fail the 5% LOD volume check on buckshot alone. Scaling the radius by the cube root of the deficit makes the two levels hold the same volume by construction. The same arithmetic explains why shotshells lathe at 48/18 segments rather than the usual 64/16: a 12-gon holds 95.5% of its circle, which on a solid cap like the crimp is a 4.4% volume drop from tessellation alone.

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

**Round noses needed geometry, but not a new type field.** A tangent ogive truncated at a meplat leaves a flat *disc*, which is right for a spitzer and wrong for a round nose — and on a blunt cartridge the disc is most of the nose. The 6.5x50's meplat is 52% of calibre, so the Type 38 ball its own spec comment calls "a true round nose" was coming out looking like a wadcutter, and six others were affected. A cartridge may now declare `projectile_tip_diameter`, which makes its nose a **spherically blunted** tangent ogive: the curve runs tangent into a nose sphere, so there is no edge anywhere on it.

Three things about that are worth keeping:

- **The apex is pinned to `projectile_length`**, so the bullet is rounded rather than lengthened and the published overall length does not move. The tangency condition then fixes the ogive radius rather than leaving it free — `_blunt_radius` solves for it, and a sphere merely stuck on the end of an ordinary ogive would meet it at an angle. The only symptom of getting that wrong is a visible ring around the nose: the mesh stays watertight, stays wound outward, and still weighs the right amount. So `test_a_blunt_nose_meets_its_ogive_tangentially` fits a circle to the profile's own points and checks the two tangents agree to within 0.05 degrees, rather than restating the formula back to itself.
- **It is a cartridge dimension, not a type proportion.** The natural reflex is to put it on the projectile type, and that would be wrong: a tip radius is a measurement in millimetres, not a portable fraction, and bluntness belongs to the cartridge exactly as the meplat does. A .45 and a 6.5x50 are both FMJ. This is what keeps "a projectile type is a few appearance fields" true.
- **Volume is tunable, so five of the seven lengths did not move.** The tangency point slides down as the tip radius grows and the ogive below it thins, so nose volume is monotonic in the tip radius and crosses the old flat-meplat volume. The fitting procedure is therefore "pick a tip radius that keeps the mass inside `test_density.py`'s 3%", not "re-fit the length" — and only .22 LR and .458 Win Mag needed the latter.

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

`projectile_tip_diameter` is `modelled` rather than `published`: no infobox carries a nose radius. Its arrival forced two `projectile_length` values to be re-fitted, and that refit is closed-form rather than searched — volume is affine in the length above the nose, so `dL = dV / pi r^2` lands in one step.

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

Shotshells widen this a little and it is worth naming: a hull's maps multiply by **hull colour** as well as by variant, because `map_Kd` replaces a material's diffuse value rather than tinting it and so the plastic's colour is baked into the print map. A ribbed variant also ships a second map beside it. Both are cheap — vertical stripes and flat colour compress to almost nothing — but the count grows on an axis the headstamps do not have.
