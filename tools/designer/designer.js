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
  lod: 0,
  stamp: { ...DEFAULTS, manufacturer: 'FEDERAL' },
  // Only the third line: brand and gauge are taken from the stamp, mirroring
  // `variants.marking_for`.
  marking: { ...MARKING_DEFAULTS },
};

let catalogue = null;
let viewer = null;
const height = document.createElement('canvas');
const normal = document.createElement('canvas');
// Sized when the bundle says how, because the band is not square.
const marking = document.createElement('canvas');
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
  return catalogue.finishes[state.finish]?.['hull-print'] || '#8b191b';
}

function redrawMarking() {
  const size = markingSize();
  if (!size) return;
  renderMarking(marking, effectiveMarking(), hullColour(), size);
  viewer.refreshStamp();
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
    redrawMarking();
    const entry = entryFor(manifest);
    if (!entry) throw new Error(`no ${state.part} in this bundle`);
    await viewer.load(entry.source, decoder.decode(files.get(entry.source)));
    setStatus('');
  } catch (err) {
    setStatus(
      `could not load ${label} -- run \`bulletgen preview\` to build it (${err.message})`,
      true
    );
  }
}

function applyFinish() {
  viewer.setPalette({
    ...catalogue.finishes[state.finish],
    ...catalogue.materials,
  });
  // Unlike the headstamp, the body map carries its background colour, because
  // `map_Kd` replaces a material's diffuse value rather than tinting it. So a
  // finish change is a redraw here, not just a colour write.
  redrawMarking();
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
    applyFinish(); // no reload: finish is only a material colour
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

  $('marking-detail').addEventListener('input', (e) => {
    state.marking.detail = e.target.value;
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
    state.stamp = { ...DEFAULTS, ...variant.stamp };
    $('slug').value = '';
    syncControls();
    redrawStamp();
    applyFinish();
    reload();
  });
}

function syncControls() {
  $('groove').value = state.grooveStyle;
  $('finish').value = state.finish;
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
    cartridges: $('scope-all').checked ? [] : [state.cartridge],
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
      slug,
      name,
      maps,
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
// The block is shown as well as copied: the clipboard is one API call away from
// failing for reasons the page cannot see, and a copy you cannot verify is
// worse than a textarea.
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

  const output = $('toml-out');
  output.value = block;
  output.hidden = false;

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
        : `select the block below and copy it into ${target}`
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
  viewer.setTextures(height, normal, marking);

  state.cartridge = fillSelect(
    $('cartridge'),
    catalogue.cartridges.map((c) => c.slug),
    state.cartridge,
  );
  refreshProjectiles();
  refreshParts();
  state.grooveStyle = fillSelect($('groove'), catalogue.grooveStyles, state.grooveStyle);
  state.finish = fillSelect($('finish'), Object.keys(catalogue.finishes), state.finish);
  fillSelect($('load-variant'), ['', ...catalogue.variants.map((v) => v.slug)], '');

  applyCapabilities();
  bind();
  syncControls();
  redrawStamp();
  applyFinish();
  await reload();
}

boot();
