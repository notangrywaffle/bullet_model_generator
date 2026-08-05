// Controls, state, and the two things you can do with a finished design:
// download it, or record it in the manifest.
//
// Every URL here is **relative**. Absolute paths work under `bulletgen preview`,
// which serves the page at the root, and break silently on a static host that
// serves it under a subpath. `tests/test_site.py` guards that.

import { Viewer } from './viewer.js';
import { DEFAULTS, fontReady, isEmpty, renderHeight, renderNormal } from './stamp.js';
import {
  DEFAULTS as MARKING_DEFAULTS,
  isEmpty as markingIsEmpty,
  renderMarking,
  renderRibNormal,
} from './markings.js';
import { mergeZips, readZip, writeZip } from './zip.js';
import { greyscalePngOf, rgbPngOf } from './png.js';
import { archiveName, assembleDelivery } from './delivery.js';
import { toTomlBlock, validateSlug, ManifestError } from './manifest.js';

// Must match `stamp.DEFAULT_SIZE`; a source-grep check in
// tests/test_stamp_parity.py pins the two together, because the download's map
// resolution now depends on it.
const TEXTURE_SIZE = 512;

// An unsaved design still has to produce a working zip, so it gets a name.
// Mirrors what the old server-side download did.
const UNNAMED = 'custom';

const state = {
  cartridge: null,
  part: 'round',
  projectile: null,
  grooveStyle: 'radiused',
  finish: 'brass',
  hull: 'red',
  lod: 0,
  stamp: { ...DEFAULTS, manufacturer: 'FEDERAL' },
  // Brand and gauge fall back to the stamp when blank, mirroring
  // `variants.marking_for`.
  marking: { ...MARKING_DEFAULTS, inkName: 'white' },
};

let catalogue = null;
let viewer = null;
const height = document.createElement('canvas');
const normal = document.createElement('canvas');
// Sized when the bundle says how, because the band is not square.
const marking = document.createElement('canvas');
// The ribs. A second map on the same band, because relief and print are
// different questions about the same surface.
const ribs = document.createElement('canvas');
// An uploaded logo, if there is one. Lives here and nowhere else: it is the one
// thing in the designer Python cannot reproduce, so it never reaches the
// manifest and `#hint-logo` says so on screen.
let logo = null;
height.width = height.height = TEXTURE_SIZE;
normal.width = normal.height = TEXTURE_SIZE;

const $ = (id) => document.getElementById(id);

function cartridgeOf(slug) {
  return catalogue.cartridges.find((c) => c.slug === slug);
}

function primerFraction() {
  const cartridge = cartridgeOf(state.cartridge);
  return cartridge ? cartridge.primerFraction : 0;
}

// Mirror of variants.stamp_for(): a blank calibre means "stamp the cartridge's
// own designation", which saves repeating it for every calibre a manufacturer
// loads. The preview has to apply the same fallback or it shows an empty
// bottom arc while the generated asset would carry text.
function effectiveStamp() {
  if (state.stamp.calibre) return state.stamp;
  const cartridge = cartridgeOf(state.cartridge);
  return { ...state.stamp, calibre: cartridge ? cartridge.name.toUpperCase() : '' };
}

// Mirror of variants.marking_for(): brand and gauge come from the headstamp,
// because a maker prints the same two things it stamps. The load is
// deliberately absent -- a case is identical whatever is loaded into it, which
// is also why the case carries no projectile field in its name.
function effectiveMarking() {
  const stamp = effectiveStamp();
  return {
    ...state.marking,
    brand: state.marking.brand || stamp.manufacturer,
    calibre: state.marking.calibre || stamp.calibre,
  };
}

// The size and the plastic colour both come from elsewhere: the band's
// proportions are in the bundle, and `map_Kd` replaces a material's diffuse
// value rather than tinting it, so the map has to carry the hull colour too.
function markingSize() {
  const bundle = bundles.get(`${state.cartridge}/${state.grooveStyle}`);
  return bundle?.manifest?.marking?.size || null;
}

function hullColour() {
  // The band the marking is drawn on, since the map replaces that material's
  // diffuse value outright and so has to repaint the plastic under the ink.
  // Comes from the hull colour rather than the finish: the finish is the metal
  // of the head and the primer, and has no opinion about the tube.
  return catalogue.hulls[state.hull]?.['hull-print'] || '#8b191b';
}

function redrawMarking() {
  const size = markingSize();
  if (!size) return;
  const spec = effectiveMarking();
  renderMarking(marking, spec, hullColour(), size);
  drawLogo(spec, size);
  renderRibNormal(ribs, spec.ribs, size);
  drawMarkingPreview(size);
  viewer.refreshStamp();
}

// The logo takes the slot above the text, which is why `renderMarking` was
// given the line count rather than the lines: Python computes the identical
// layout for the identical count, it simply never has a reason to. So the only
// thing crossing the language boundary here is an integer that `layout_of`
// already takes as an argument -- there is nothing new to mirror.
function drawLogo(spec, size) {
  if (!logo) return;
  const [width, height] = size;
  const ctx = marking.getContext('2d');
  const box = Math.max(16, Math.round(height * spec.fontSize * 2.2));
  const scale = Math.min(box / logo.width, box / logo.height);
  const w = logo.width * scale;
  const h = logo.height * scale;
  ctx.drawImage(logo, (width - w) / 2, Math.round(height * 0.08), w, h);
}

// The tube unwrapped, at whatever aspect the band actually has. Unlike the
// headstamp's square panel this cannot be sized in the markup, because the
// proportions arrive with the bundle and differ per cartridge and per crimp.
function drawMarkingPreview(size) {
  const canvas = $('flat-marking');
  if (!canvas) return;
  const [width, height] = size;
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, width, height);
  ctx.drawImage(marking, 0, 0);
}

// Redraw the stamp and push it to the GPU. Called on every keystroke, which is
// the whole point of the tool -- you cannot judge arc spacing from a TOML file.
function redrawStamp() {
  const layout = renderHeight(height, effectiveStamp(), primerFraction());
  renderNormal(height, normal, 2.5);
  redrawMarking();
  viewer.refreshStamp();
  drawGuides(layout);
}

// The 2D panel shows the texture with the primer and rim drawn on, because the
// usable area is an annulus and text placed in the middle is invisible on a
// finished round.
function drawGuides(layout) {
  const canvas = $('flat');
  const ctx = canvas.getContext('2d');
  const size = canvas.width;
  ctx.clearRect(0, 0, size, size);
  ctx.drawImage(height, 0, 0, size, size);

  // These two colours are --accent and --ink-light, mirrored by .legend-key and
  // .legend-key.rim in designer.css. Change one side and the key starts lying.
  const scale = size / TEXTURE_SIZE;
  const centre = size / 2;
  ctx.save();
  ctx.strokeStyle = 'rgba(181, 71, 58, 0.9)';
  ctx.setLineDash([5, 4]);
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.arc(centre, centre, layout.primerRadius * scale, 0, Math.PI * 2);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.strokeStyle = 'rgba(107, 107, 107, 0.75)';
  ctx.beginPath();
  ctx.arc(centre, centre, layout.headRadius * scale - 1, 0, Math.PI * 2);
  ctx.stroke();
  ctx.restore();
}

// One bundle per cartridge and groove style, fetched once and kept. It holds
// every model for that combination, so switching part, LOD or projectile is
// free after the first load -- and by the time you press Download, everything
// the zip needs is already here. Geometry only varies by groove style, which is
// why that is the axis bundles are cut along.
const bundles = new Map();
const decoder = new TextDecoder();

async function bundleFor(cartridge = state.cartridge, style = state.grooveStyle) {
  const key = `${cartridge}/${style}`;
  if (bundles.has(key)) return bundles.get(key);

  const url = `./models/bundles/${cartridge}_${style}.zip`;
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} -- ${response.status}`);

  const files = await readZip(await response.arrayBuffer());
  const manifest = JSON.parse(decoder.decode(files.get('bundle.json')));
  const bundle = { manifest, files };
  bundles.set(key, bundle);
  return bundle;
}

// Entries are matched on what they *are*, never by rebuilding their name --
// the names come from naming.py and this side does not know how to make one.
function entryFor(manifest, part = state.part, lod = state.lod) {
  return manifest.entries.find(
    (e) =>
      e.part === part &&
      e.lod === lod &&
      // Entries for parts that carry no load simply have no `projectile`
      // field, so this asks the entry rather than keeping a list of which
      // parts those are.
      (e.projectile === undefined || e.projectile === state.projectile)
  );
}

async function reload() {
  const label = `${state.cartridge} ${state.part} lod${state.lod}`;
  setStatus(`loading ${label}`);
  try {
    const { manifest, files } = await bundleFor();
    // The band's proportions arrive with the bundle, so the marking cannot be
    // drawn until now -- and has to be redrawn when the cartridge changes.
    $('marking-field').hidden = !manifest.marking;
    // A metallic cartridge has no tube to colour, so the control that colours
    // one would be inert. Same rule, and the same signal, as the print field.
    $('hull-field').hidden = !manifest.marking;
    redrawMarking();
    const entry = entryFor(manifest);
    if (!entry) throw new Error(`no ${state.part} in this bundle`);
    await viewer.load(entry.source, decoder.decode(files.get(entry.source)));
    showMetrics(entry);
    setStatus('');
  } catch (err) {
    setStatus(
      `could not load ${label} -- run \`bulletgen preview\` to build it (${err.message})`,
      true
    );
  }
}

// Both dropdowns land here: `finish` supplies the metal names and `hull` the
// plastic ones, and the two sets do not overlap, so the merge is a spread
// rather than a decision.
function applyPalette() {
  viewer.setPalette({
    ...catalogue.finishes[state.finish],
    ...catalogue.hulls[state.hull],
    ...catalogue.materials,
  });
  // Unlike the headstamp, the body map carries its background colour, because
  // `map_Kd` replaces a material's diffuse value rather than tinting it. So a
  // colour change is a redraw here, not just a palette write.
  redrawMarking();
}

// What the model on screen measures. Every figure here was computed by Python
// at bundle time and is only formatted -- deliberately, because mass is volume
// times density and both of those live in the spec table. Measuring here would
// be a fifth mirror of Python behaviour to keep in step, for numbers Python can
// simply hand over. See `bulletgen/metrics.py`.
function showMetrics(entry) {
  const el = $('metrics');
  const m = entry && entry.metrics;
  if (!m) {
    el.innerHTML = '';
    return;
  }
  const cartridge = cartridgeOf(state.cartridge) || {};
  // Only the assembled round is comparable with a published overall length; a
  // bare case or a loose projectile is a part of one, and holding it up against
  // the round's figure would read as an error rather than as a category slip.
  const published = state.part === 'round' ? cartridge.overallLength : null;

  const rows = [
    ['length', fmtAgainst(m.lengthMm, published, 'mm')],
    ['width', `${m.widthMm.toFixed(2)} mm`],
    ['mass', `${m.massG.toFixed(2)} g / ${m.massGr.toFixed(0)} gr`],
    ['tris', m.triangles.toLocaleString()],
  ];
  el.innerHTML = rows
    .map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`)
    .join('');
}

// A measured figure, and the published one it should match. The tolerance is
// the same 0.01mm the dimensional tests work to, so a mismatch shown here is a
// mismatch those would fail on.
function fmtAgainst(value, published, unit) {
  const shown = `${value.toFixed(2)} ${unit}`;
  if (!published) return shown;
  const off = Math.abs(value - published) > 0.01;
  const cls = off ? 'off' : 'against';
  return `${shown} <span class="${cls}">/ ${published.toFixed(2)}</span>`;
}

function setStatus(message, isError = false) {
  const el = $('status');
  el.textContent = message;
  // toggle rather than overwrite className, so styling classes on the element
  // survive the first status update. `.status:empty` hides it when cleared.
  el.classList.toggle('error', isError);
}

function option(value, label) {
  const el = document.createElement('option');
  el.value = value;
  el.textContent = label || value;
  return el;
}

function fillSelect(select, values, current) {
  select.replaceChildren(...values.map((v) => option(v)));
  if (values.includes(current)) select.value = current;
  else if (values.length) select.value = values[0];
  return select.value;
}

function refreshProjectiles() {
  const cartridge = cartridgeOf(state.cartridge);
  state.projectile = fillSelect($('projectile'), cartridge.projectiles, state.projectile);
}

// What "Show" offers depends on the cartridge, because a shotshell ships a
// payload and a wad where a metallic round ships a projectile. The list comes
// from the catalogue rather than being written out here twice.
const PART_LABELS = {
  round: 'Assembled round',
  case: 'Case only',
  projectile: 'Projectile only',
  payload: 'Payload only',
  wad: 'Wad only',
};

function refreshParts() {
  const parts = cartridgeOf(state.cartridge).parts || ['round', 'case'];
  const select = $('part');
  select.replaceChildren(...parts.map((p) => option(p, PART_LABELS[p] || p)));
  if (!parts.includes(state.part)) state.part = parts[0];
  select.value = state.part;
  syncProjectileControl();
}

// The projectile picker only means something for parts that carry one. A case
// is identical whatever is loaded into it, which is why it has no such field.
function syncProjectileControl() {
  $('projectile').disabled = state.part === 'case';
}

function bind() {
  $('cartridge').addEventListener('change', (e) => {
    state.cartridge = e.target.value;
    refreshProjectiles();
    refreshParts();
    redrawStamp(); // primer fraction differs per cartridge
    reload();
  });

  for (const [id, key] of [
    ['projectile', 'projectile'],
    ['groove', 'grooveStyle'],
    ['lod', 'lod'],
    ['part', 'part'],
  ]) {
    $(id).addEventListener('change', (e) => {
      state[key] = key === 'lod' ? Number(e.target.value) : e.target.value;
      syncProjectileControl();
      reload();
    });
  }

  $('finish').addEventListener('change', (e) => {
    state.finish = e.target.value;
    applyPalette(); // no reload: finish is only a material colour
  });

  $('hull').addEventListener('change', (e) => {
    state.hull = e.target.value;
    applyPalette(); // likewise: the tube's colour is not its geometry
  });

  for (const [id, key] of [
    ['manufacturer', 'manufacturer'],
    ['calibre', 'calibre'],
    ['year', 'year'],
  ]) {
    $(id).addEventListener('input', (e) => {
      state.stamp[key] = e.target.value;
      redrawStamp();
    });
  }

  // Brand and gauge left blank fall back to the headstamp, the way `#calibre`
  // already falls back to the cartridge -- a maker prints the two things it
  // stamps, so repeating them is noise until you want them different.
  for (const [id, key] of [
    ['marking-brand', 'brand'],
    ['marking-calibre', 'calibre'],
    ['marking-detail', 'detail'],
  ]) {
    $(id).addEventListener('input', (e) => {
      state.marking[key] = e.target.value;
      redrawMarking();
    });
  }

  $('marking-ink').addEventListener('change', (e) => {
    state.marking.inkName = e.target.value;
    state.marking.ink = catalogue.inks[e.target.value];
    redrawMarking();
  });

  $('marking-inkmode').addEventListener('change', (e) => {
    state.marking.inkMode = e.target.value;
    redrawMarking();
  });

  $('marking-sideways').addEventListener('change', (e) => {
    state.marking.sideways = e.target.checked;
    redrawMarking();
  });

  $('marking-fontsize').addEventListener('input', (e) => {
    state.marking.fontSize = Number(e.target.value);
    $('marking-fontsize-value').textContent = state.marking.fontSize.toFixed(3);
    redrawMarking();
  });

  $('marking-ribs').addEventListener('input', (e) => {
    state.marking.ribs = Number(e.target.value);
    $('marking-ribs-value').textContent = String(state.marking.ribs);
    // Crowns-only print with no ribs would silently render solid, and the
    // manifest loader refuses that pairing outright. Follow it here rather than
    // letting the designer produce a block Python will not accept.
    if (!state.marking.ribs && state.marking.inkMode === 'crowns') {
      state.marking.inkMode = 'solid';
      $('marking-inkmode').value = 'solid';
    }
    $('marking-inkmode').disabled = !state.marking.ribs;
    redrawMarking();
  });

  // Browser-only, by design and with the UI saying so: Python cannot reproduce
  // a file that only exists in this tab, so it is never written to the manifest.
  $('marking-logo').addEventListener('change', async (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    try {
      logo = await createImageBitmap(file);
    } catch (err) {
      setStatus(`could not read that image (${err.message})`, true);
      return;
    }
    $('hint-logo').hidden = false;
    $('marking-logo-clear').hidden = false;
    redrawMarking();
  });

  $('marking-logo-clear').addEventListener('click', () => {
    logo = null;
    $('marking-logo').value = '';
    $('hint-logo').hidden = true;
    $('marking-logo-clear').hidden = true;
    redrawMarking();
  });

  $('nato').addEventListener('change', (e) => {
    state.stamp.natoCross = e.target.checked;
    redrawStamp();
  });

  for (const [id, key] of [
    ['radius', 'textRadius'],
    ['fontsize', 'fontSize'],
    ['depth', 'depth'],
  ]) {
    $(id).addEventListener('input', (e) => {
      state.stamp[key] = Number(e.target.value);
      $(`${id}-value`).textContent = Number(e.target.value).toFixed(2);
      redrawStamp();
    });
  }

  $('head-on').addEventListener('click', () => viewer.lookAtHead());
  $('save').addEventListener('click', save);
  $('download').addEventListener('click', download);
  $('full-archive').addEventListener('click', downloadFullSet);

  $('load-variant').addEventListener('change', (e) => {
    const variant = catalogue.variants.find((v) => v.slug === e.target.value);
    if (!variant) return;
    state.grooveStyle = variant.grooveStyle;
    state.finish = variant.finish;
    state.hull = variant.hull || 'red';
    state.stamp = { ...DEFAULTS, ...variant.stamp };
    // The catalogue serves these now; it used to drop them, so loading a
    // shotshell variant silently lost its print and its load scope.
    const m = variant.marking || {};
    state.marking = {
      ...MARKING_DEFAULTS,
      ...m,
      inkName: m.ink || 'white',
      ink: catalogue.inks[m.ink || 'white'],
    };
    $('slug').value = '';
    syncControls();
    redrawStamp();
    applyPalette();
    reload();
  });
}

function syncControls() {
  $('groove').value = state.grooveStyle;
  $('finish').value = state.finish;
  $('hull').value = state.hull;
  $('marking-brand').value = state.marking.brand || '';
  $('marking-calibre').value = state.marking.calibre || '';
  $('marking-detail').value = state.marking.detail || '';
  $('marking-ink').value = state.marking.inkName;
  $('marking-inkmode').value = state.marking.inkMode;
  $('marking-inkmode').disabled = !state.marking.ribs;
  $('marking-sideways').checked = !!state.marking.sideways;
  $('marking-fontsize').value = state.marking.fontSize;
  $('marking-fontsize-value').textContent = state.marking.fontSize.toFixed(3);
  $('marking-ribs').value = state.marking.ribs;
  $('marking-ribs-value').textContent = String(state.marking.ribs);
  $('manufacturer').value = state.stamp.manufacturer || '';
  $('calibre').value = state.stamp.calibre || '';
  $('year').value = state.stamp.year || '';
  $('nato').checked = !!state.stamp.natoCross;
  for (const [id, key] of [
    ['radius', 'textRadius'],
    ['fontsize', 'fontSize'],
    ['depth', 'depth'],
  ]) {
    $(id).value = state.stamp[key];
    $(`${id}-value`).textContent = Number(state.stamp[key]).toFixed(2);
  }
}

function payloadOf() {
  return {
    cartridge: state.cartridge,
    slug: $('slug').value.trim(),
    name: $('variant-name').value.trim() || $('slug').value.trim(),
    groove_style: state.grooveStyle,
    finish: state.finish,
    hull: state.hull,
    cartridges: $('scope-all').checked ? [] : [state.cartridge],
    // Deliberately no `logo`: it exists only in this tab, so writing it would
    // put a field in the manifest that `bulletgen` could never satisfy.
    marking: {
      brand: state.marking.brand,
      calibre: state.marking.calibre,
      detail: state.marking.detail,
      font_size: state.marking.fontSize,
      ink: state.marking.inkName,
      ribs: state.marking.ribs,
      ink_mode: state.marking.inkMode,
      sideways: state.marking.sideways,
    },
    stamp: {
      manufacturer: state.stamp.manufacturer,
      calibre: state.stamp.calibre,
      year: state.stamp.year,
      nato_cross: state.stamp.natoCross,
      text_radius: state.stamp.textRadius,
      font_size: state.stamp.fontSize,
      depth: state.stamp.depth,
    },
  };
}

function offerDownload(blob, name) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

// Everything for the selected cartridge in the current design: both LODs of
// case, projectiles and rounds, the shared primer, and both headstamp maps.
//
// Assembled here rather than on a server, which is what lets the static site
// offer it at all -- and it still matches what is on screen, including an
// unsaved design, because the maps come straight off the canvases you have been
// looking at. What Python contributes is the geometry, already in the bundle,
// and every filename, already in bundle.json. This side substitutes one token.
async function download() {
  const button = $('download');
  button.disabled = true;
  setStatus('building…');
  try {
    const slug = $('slug').value.trim() || UNNAMED;
    validateSlug(slug);
    const name = $('variant-name').value.trim() || slug;

    const { manifest, files } = await bundleFor();

    // The maps come off the canvases you have been looking at, which is what
    // makes the zip match the screen even for a design that was never saved.
    const maps = isEmpty(effectiveStamp())
      ? null
      : { height: await greyscalePngOf(height), normal: await rgbPngOf(normal) };

    const entries = assembleDelivery({
      manifest,
      files,
      finish: state.finish,
      hull: state.hull,
      slug,
      name,
      maps,
      markingNormal:
        manifest.marking && effectiveMarking().ribs > 0
          ? await rgbPngOf(ribs)
          : null,
      marking:
        manifest.marking && !markingIsEmpty(effectiveMarking())
          ? await rgbPngOf(marking)
          : null,
    });

    const archive = archiveName(manifest, slug);
    const bytes = await writeZip(entries);
    offerDownload(new Blob([bytes], { type: 'application/zip' }), archive);
    setStatus(`${archive} — ${(bytes.length / 1024).toFixed(0)} KB`);
  } catch (err) {
    setStatus(err instanceof ManifestError ? err.message : String(err), true);
  } finally {
    button.disabled = false;
  }
}

// How many pieces to have in flight at once. Sequential would take the better
// part of a minute over seventy requests; unbounded would open seventy sockets
// and report progress in one jump at the end.
const FULL_SET_CONCURRENCY = 6;

async function fetchPieces(base, pieces, onProgress) {
  const out = new Array(pieces.length);
  let next = 0;
  let done = 0;

  const worker = async () => {
    for (let i = next++; i < pieces.length; i = next++) {
      const response = await fetch(`${base}/${pieces[i].name}`);
      if (!response.ok) {
        throw new Error(`${pieces[i].name} -- ${response.status}`);
      }
      // Indexed rather than pushed, so the merged archive comes out in the
      // same order however the requests happen to interleave.
      out[i] = await response.arrayBuffer();
      onProgress(++done);
    }
  };

  await Promise.all(
    Array.from({ length: Math.min(FULL_SET_CONCURRENCY, pieces.length) }, worker)
  );
  return out;
}

// The complete published set: every cartridge in every manufacturer variant,
// with the pipeline's own Pillow headstamps rather than this canvas's.
//
// Fetched in pieces and stitched here, because no host will serve a 40 MB file
// in one GET -- dollama answers 413 above about 2.5 MB, and its suggestion of
// a byte range is refused too. `mergeZips` copies the compressed bodies through
// without touching them, so this costs milliseconds rather than a re-deflate.
async function downloadFullSet() {
  const full = catalogue.capabilities?.fullArchive;
  if (!full) return;

  const button = $('full-archive');
  const label = button.textContent;
  button.disabled = true;
  try {
    setStatus('fetching the index…');
    const index = await fetch(`./${full.index}`).then((r) => {
      if (!r.ok) throw new Error(`${full.index} -- ${r.status}`);
      return r.json();
    });

    const base = `./${full.index.replace(/\/[^/]+$/, '')}`;
    const total = index.pieces.length;
    const buffers = await fetchPieces(base, index.pieces, (done) => {
      button.textContent = `Downloading… ${done}/${total}`;
      setStatus(`fetching the complete set — ${done} of ${total} pieces`);
    });

    setStatus('stitching…');
    const bytes = mergeZips(buffers);
    offerDownload(new Blob([bytes], { type: 'application/zip' }), index.archive);
    setStatus(`${index.archive} — ${(bytes.length / 1e6).toFixed(1)} MB`);
  } catch (err) {
    setStatus(String(err), true);
  } finally {
    button.textContent = label;
    button.disabled = false;
  }
}

// Two ways to record a variant, chosen by whether a server is listening.
//
// Served live, this writes manifest.toml and renders the maps with Pillow --
// the authoritative path, unchanged. On the static site there is nothing to
// write to, so it produces the same TOML block for you to paste in yourself.
// The block is not shown on screen. The clipboard is one API call away from
// failing for reasons the page cannot see, so there has to be a fallback you
// can verify -- but the `.toml` download is a better one than a textarea was:
// it is a file rather than a selection, it cannot be half-copied, and it does
// not take up the foot of the rail on every visit that never uses it.
async function save() {
  const slug = $('slug').value.trim();
  if (!slug) {
    setStatus('give the variant a slug first, e.g. "federal"', true);
    return;
  }
  try {
    validateSlug(slug);
  } catch (err) {
    setStatus(err.message, true);
    return;
  }

  if (!catalogue.capabilities?.saveToManifest) return copyBlock(slug);

  setStatus('saving…');
  const response = await fetch('./api/variant', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payloadOf()),
  });
  const result = await response.json();
  if (!response.ok || result.error) {
    setStatus(result.error || 'save failed', true);
    return;
  }
  setStatus(result.message);
  catalogue = await fetch('./catalogue.json').then((r) => r.json());
  fillSelect($('load-variant'), catalogue.variants.map((v) => v.slug), slug);
}

async function copyBlock(slug) {
  let block;
  try {
    block = toTomlBlock(payloadOf());
  } catch (err) {
    setStatus(err.message, true);
    return;
  }

  const target = catalogue.capabilities?.manifest || 'manifest.toml';

  let copied = false;
  try {
    await navigator.clipboard.writeText(block);
    copied = true;
  } catch {
    copied = false; // insecure context, or permission refused
  }

  // The nearest static equivalent of the server's clobber refusal. It only
  // knows about variants that existed when the catalogue was baked, so it warns
  // rather than refuses -- the block is still worth having either way.
  const clash = catalogue.variants.some((v) => v.slug === slug);
  if (clash) {
    setStatus(`${target} already defines "${slug}" — rename it, or merge by hand`, true);
  } else {
    setStatus(
      copied
        ? `copied — paste it into ${target}, then run \`bulletgen\``
        : `could not reach the clipboard — use Download .toml below instead`
    );
  }

  $('toml-download').onclick = () =>
    offerDownload(new Blob([block], { type: 'text/plain' }), `${slug}.toml`);
  $('toml-download').hidden = false;

  // A block you just wrote should be reloadable for the rest of the session,
  // even though nothing was persisted anywhere.
  if (!catalogue.variants.some((v) => v.slug === slug)) {
    const payload = payloadOf();
    catalogue.variants.push({
      slug,
      name: payload.name,
      grooveStyle: payload.groove_style,
      finish: payload.finish,
      cartridges: payload.cartridges,
      stamp: { ...state.stamp },
    });
    fillSelect($('load-variant'), ['', ...catalogue.variants.map((v) => v.slug)], slug);
  }
}

// The Save button means different things in the two modes, so it says so.
function applyCapabilities() {
  const live = !!catalogue.capabilities?.saveToManifest;
  $('save').textContent = live ? 'Save to manifest' : 'Copy manifest block';
  $('hint-local').hidden = !live;
  $('hint-static').hidden = live;

  // The complete set, when the build produced one. Distinct from Download,
  // which gives you one cartridge in the design currently on screen: this is
  // every cartridge in every shipped manufacturer variant, straight from the
  // pipeline, so its headstamps are Pillow's rather than this canvas's.
  const full = catalogue.capabilities?.fullArchive;
  const button = $('full-archive');
  button.hidden = !full;
  if (full) {
    // Say the size up front: this is tens of megabytes and a surprise download
    // that big is worse than a long label.
    button.textContent =
      `Download all ${catalogue.cartridges.length} cartridges ` +
      `(${(full.bytes / 1e6).toFixed(0)} MB)`;
  }
}

async function boot() {
  catalogue = await fetch('./catalogue.json').then((r) => r.json());
  if (catalogue.error) {
    setStatus(catalogue.error, true);
    return;
  }

  // Canvas will happily draw in a fallback face if the webfont has not landed,
  // which is exactly the mismatch the vendored font exists to prevent. Wait for
  // it before the first stamp, not after.
  await fontReady();

  viewer = new Viewer($('view'));
  viewer.setTextures(height, normal, marking, ribs);

  state.cartridge = fillSelect(
    $('cartridge'),
    catalogue.cartridges.map((c) => c.slug),
    state.cartridge,
  );
  refreshProjectiles();
  refreshParts();
  state.grooveStyle = fillSelect($('groove'), catalogue.grooveStyles, state.grooveStyle);
  state.finish = fillSelect($('finish'), Object.keys(catalogue.finishes), state.finish);
  state.hull = fillSelect($('hull'), Object.keys(catalogue.hulls), state.hull);
  state.marking.inkName = fillSelect(
    $('marking-ink'),
    Object.keys(catalogue.inks),
    state.marking.inkName
  );
  state.marking.ink = catalogue.inks[state.marking.inkName];
  fillSelect($('load-variant'), ['', ...catalogue.variants.map((v) => v.slug)], '');

  applyCapabilities();
  bind();
  syncControls();
  redrawStamp();
  applyPalette();
  await reload();
}

boot();
