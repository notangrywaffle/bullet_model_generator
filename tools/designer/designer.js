// Controls, state, and the save round-trip.

import { Viewer } from './viewer.js';
import { DEFAULTS, layoutOf, renderHeight, renderNormal } from './stamp.js';

const TEXTURE_SIZE = 512;

const state = {
  cartridge: null,
  part: 'round',
  projectile: null,
  grooveStyle: 'radiused',
  finish: 'brass',
  lod: 0,
  stamp: { ...DEFAULTS, manufacturer: 'FEDERAL' },
};

let catalogue = null;
let viewer = null;
const height = document.createElement('canvas');
const normal = document.createElement('canvas');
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

// Redraw the stamp and push it to the GPU. Called on every keystroke, which is
// the whole point of the tool -- you cannot judge arc spacing from a TOML file.
function redrawStamp() {
  const layout = renderHeight(height, effectiveStamp(), primerFraction());
  renderNormal(height, normal, 2.5);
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

function modelUrl() {
  const c = state.cartridge;
  const lod = `lod${state.lod}`;
  if (state.part === 'case') {
    return `/models/${c}_case_${state.grooveStyle}_${lod}.obj`;
  }
  return `/models/${c}_round_${state.projectile}_${state.grooveStyle}_${lod}.obj`;
}

async function reload() {
  const url = modelUrl();
  setStatus(`loading ${url.split('/').pop()}`);
  try {
    await viewer.load(url);
    setStatus('');
  } catch (err) {
    setStatus(`could not load ${url.split('/').pop()} -- run \`bulletgen preview\` to build it`, true);
  }
}

function applyFinish() {
  viewer.setPalette({
    ...catalogue.finishes[state.finish],
    ...catalogue.materials,
  });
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

function bind() {
  $('cartridge').addEventListener('change', (e) => {
    state.cartridge = e.target.value;
    refreshProjectiles();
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
      $('projectile').disabled = state.part === 'case';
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

// Everything for the selected cartridge in the current design: both LODs of
// case, projectiles and rounds, the shared primer, and both headstamp maps.
// Built server-side on demand rather than pulled from the preview set, so the
// zip matches what is on screen even if the variant has not been saved.
async function download() {
  const button = $('download');
  button.disabled = true;
  setStatus('building…');
  try {
    const response = await fetch('/api/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payloadOf()),
    });
    if (!response.ok) {
      const { error } = await response.json();
      setStatus(error || 'build failed', true);
      return;
    }
    const blob = await response.blob();
    const name =
      (response.headers.get('Content-Disposition') || '').match(/filename="(.+?)"/)?.[1] ||
      `${state.cartridge}.zip`;

    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = name;
    link.click();
    URL.revokeObjectURL(url);
    setStatus(`${name} — ${(blob.size / 1024).toFixed(0)} KB`);
  } catch (err) {
    setStatus(String(err), true);
  } finally {
    button.disabled = false;
  }
}

async function save() {
  const slug = $('slug').value.trim();
  if (!slug) {
    setStatus('give the variant a slug first, e.g. "federal"', true);
    return;
  }
  setStatus('saving…');
  const response = await fetch('/api/variant', {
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
  catalogue = await fetch('/api/catalogue').then((r) => r.json());
  fillSelect($('load-variant'), catalogue.variants.map((v) => v.slug), slug);
}

async function boot() {
  catalogue = await fetch('/api/catalogue').then((r) => r.json());
  if (catalogue.error) {
    setStatus(catalogue.error, true);
    return;
  }

  viewer = new Viewer($('view'));
  viewer.setTextures(height, normal);

  state.cartridge = fillSelect(
    $('cartridge'),
    catalogue.cartridges.map((c) => c.slug),
    state.cartridge,
  );
  refreshProjectiles();
  state.grooveStyle = fillSelect($('groove'), catalogue.grooveStyles, state.grooveStyle);
  state.finish = fillSelect($('finish'), Object.keys(catalogue.finishes), state.finish);
  fillSelect($('load-variant'), ['', ...catalogue.variants.map((v) => v.slug)], '');

  bind();
  syncControls();
  redrawStamp();
  applyFinish();
  await reload();
}

boot();
