// Headstamp layout, mirroring bulletgen/stamp.py.
//
// The Python module is authoritative. This exists so the designer can redraw on
// every keystroke, which the pipeline cannot do; anything the two disagree about
// is a bug HERE, not there. Keep the maths below a line-for-line echo of
// render_height() -- if it starts to drift into being "the nicer version", the
// preview stops predicting what actually gets generated.

export const SURFACE = 255;

export const DEFAULTS = {
  manufacturer: '',
  calibre: '',
  year: '',
  natoCross: false,
  textRadius: 0.70,
  fontSize: 0.11,
  depth: 0.75,
};

// The one face both rasterisers use. A zip downloaded from the static site
// carries maps drawn by *this* canvas, so if Pillow and the browser resolved
// different fonts the same design would ship different letterforms depending on
// which side drew it. `bulletgen/stamp.py` puts the identical file first in its
// own candidate list. The private family name avoids colliding with a copy of
// Arimo the visitor happens to have installed, which could be a different cut.
export const STAMP_FONT = 'Bulletgen Stamp';

const FONT_STACK = `"${STAMP_FONT}", "Arial Bold", Arial, Helvetica, sans-serif`;

// Canvas does not wait for a webfont: draw before it has loaded and the text
// silently comes out in the fallback, which is the exact mismatch the vendored
// face exists to prevent. Await this once before the first render.
export async function fontReady(probePx = 64) {
  if (typeof document === 'undefined' || !document.fonts) return false;
  try {
    await document.fonts.load(`bold ${probePx}px "${STAMP_FONT}"`);
    return document.fonts.check(`bold ${probePx}px "${STAMP_FONT}"`);
  } catch {
    return false;
  }
}

export function isEmpty(spec) {
  return !(spec.manufacturer || spec.calibre || spec.year || spec.natoCross);
}

function glyphWidths(ctx, text) {
  return Array.from(text, (ch) => ctx.measureText(ch).width);
}

// Draw one string along a circular arc centred on `centreDeg`, measured
// clockwise from twelve o'clock.
//
// `inward` flips each glyph so text along the bottom of the head reads the
// right way up when the case is turned round, which is how real headstamps are
// laid out. Flipping also reverses which way along the arc runs, so the string
// is walked backwards to come out reading forwards.
function drawArcText(ctx, text, radius, centreDeg, inward, size) {
  if (!text || radius <= 0) return;
  const centre = size / 2;
  const widths = glyphWidths(ctx, text);
  const total = widths.reduce((a, b) => a + b, 0);

  // Arc length converts straight to angle, so letter spacing stays even.
  const spanDeg = (total / radius) * (180 / Math.PI);
  let cursor = -spanDeg / 2;

  let glyphs = Array.from(text, (ch, i) => [ch, widths[i]]);
  if (inward) glyphs = glyphs.reverse();

  for (const [ch, width] of glyphs) {
    const step = (width / radius) * (180 / Math.PI);
    const angle = cursor + step / 2;
    cursor += step;

    ctx.save();
    ctx.translate(centre, centre);
    ctx.rotate(((centreDeg + angle) * Math.PI) / 180);
    ctx.translate(0, -radius);
    if (inward) ctx.rotate(Math.PI);
    ctx.fillText(ch, 0, 0);
    ctx.restore();
  }
}

function drawNatoCross(ctx, radius, fontPx, size) {
  const centre = size / 2;
  const cx = centre + radius;
  const cy = centre;
  const arm = fontPx * 0.42;
  const bar = Math.max(2, fontPx * 0.16);
  ctx.fillRect(cx - arm, cy - bar / 2, arm * 2, bar);
  ctx.fillRect(cx - bar / 2, cy - arm, bar, arm * 2);
}

// Render the height map. White is the case surface, darker is deeper, because
// the letters are impressed rather than raised.
export function renderHeight(canvas, spec, primerFraction = 0) {
  const size = canvas.width;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });

  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, size, size);
  if (isEmpty(spec)) return layoutOf(spec, size, primerFraction);

  const layout = layoutOf(spec, size, primerFraction);
  const value = Math.round(SURFACE * (1 - clamp(spec.depth, 0, 1)));
  ctx.fillStyle = `rgb(${value},${value},${value})`;
  ctx.font = `bold ${layout.fontPx}px ${FONT_STACK}`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'alphabetic';

  if (spec.manufacturer) {
    drawArcText(ctx, spec.manufacturer, layout.textRadius, 0, false, size);
  }
  if (spec.calibre) {
    drawArcText(ctx, spec.calibre, layout.textRadius, 180, true, size);
  }
  if (spec.year) {
    drawArcText(ctx, spec.year, layout.textRadius, 270, false, size);
  }
  if (spec.natoCross) {
    drawNatoCross(ctx, layout.textRadius, layout.fontPx, size);
  }
  return layout;
}

function clamp(value, low, high) {
  return Math.min(Math.max(value, low), high);
}

// Everything legible has to live in the annulus between the primer and the rim.
// Fit the text to that band rather than trusting the requested values: a stamp
// inside the primer is invisible on a loaded round, and one past the rim falls
// off the model. Glyphs drawn inward extend toward the centre from their
// baseline, which is why the inner limit allows a whole font size.
export function layoutOf(spec, size, primerFraction) {
  const headRadius = size / 2;
  const primerRadius = headRadius * primerFraction;
  const annulus = headRadius - primerRadius;

  const fontPx = Math.max(6, Math.floor(Math.min(size * spec.fontSize, annulus * 0.45)));
  const innerLimit = primerRadius + fontPx;
  const outerLimit = headRadius - fontPx * 0.75;
  const textRadius = clamp(headRadius * spec.textRadius, innerLimit, outerLimit);

  return { headRadius, primerRadius, fontPx, textRadius };
}

// Derive a tangent-space normal map from the height, by the same Sobel the
// Python side uses. Doing it here rather than faking relief means the preview
// shows the actual embossing that will ship.
export function renderNormal(heightCanvas, normalCanvas, strength = 2.5) {
  const size = heightCanvas.width;
  const src = heightCanvas
    .getContext('2d', { willReadFrequently: true })
    .getImageData(0, 0, size, size).data;

  const ctx = normalCanvas.getContext('2d');
  const out = ctx.createImageData(size, size);

  const at = (x, y) => {
    const cx = clamp(x, 0, size - 1);
    const cy = clamp(y, 0, size - 1);
    return src[(cy * size + cx) * 4] / 255;
  };

  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const gx =
        at(x + 1, y - 1) + 2 * at(x + 1, y) + at(x + 1, y + 1) -
        at(x - 1, y - 1) - 2 * at(x - 1, y) - at(x - 1, y + 1);
      const gy =
        at(x - 1, y + 1) + 2 * at(x, y + 1) + at(x + 1, y + 1) -
        at(x - 1, y - 1) - 2 * at(x, y - 1) - at(x + 1, y - 1);

      const nx = -gx * strength;
      const ny = -gy * strength;
      const len = Math.hypot(nx, ny, 1);
      const i = (y * size + x) * 4;
      out.data[i] = ((nx / len) * 0.5 + 0.5) * 255;
      out.data[i + 1] = ((ny / len) * 0.5 + 0.5) * 255;
      out.data[i + 2] = ((1 / len) * 0.5 + 0.5) * 255;
      out.data[i + 3] = 255;
    }
  }
  ctx.putImageData(out, 0, 0);
}
