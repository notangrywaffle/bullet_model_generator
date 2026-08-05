// What is printed down the side of a shotshell hull.
//
// The browser's half of `bulletgen/markings.py`, and the fourth and last mirror
// of Python behaviour in this designer. It earns its place on the same test the
// other three pass: the visitor types the text, so it has to redraw as they
// type, and Python cannot bake something that does not exist yet.
//
// Python stays authoritative. `layoutOf` and `mapSize` here are diffed against
// `layout_of` and `map_size` there by `tests/test_marking_parity.py`, because
// the two rasterising text slightly differently is survivable and the two
// disagreeing about *where* it goes is not -- seeing it in the right place is
// the whole point of previewing it.

export const DEFAULT_WIDTH = 512;
export const HEIGHT_QUANTUM = 64;
export const MIN_HEIGHT = 128;

export const DEFAULTS = {
  brand: '',
  calibre: '',
  detail: '',
  fontSize: 0.13,
  ink: '#f5f3ec',
};

const FONT_STACK = `"Bulletgen Stamp", "Arial Bold", Arial, Helvetica, sans-serif`;

export function isEmpty(spec) {
  return !(spec.brand || spec.calibre || spec.detail);
}

export function linesOf(spec) {
  return [spec.brand, spec.calibre, spec.detail].filter(Boolean);
}

/** How many times wider than tall the printed band is. */
export function bandAspect(circumference, height) {
  if (height <= 0) throw new Error('a band with no height cannot be unwrapped');
  return circumference / height;
}

/**
 * Texture dimensions for a band of the given aspect ratio.
 *
 * A tube 50mm tall and 63mm around is not square, and a square texture stretched
 * onto it would set the text visibly taller than it is wide.
 */
export function mapSize(aspect, width = DEFAULT_WIDTH) {
  const raw = aspect > 0 ? width / aspect : width;
  const height = Math.round(raw / HEIGHT_QUANTUM) * HEIGHT_QUANTUM;
  return [width, Math.max(MIN_HEIGHT, height)];
}

/**
 * Stack the lines centrally down the band.
 *
 * Mirrors `markings.layout_of`. Lines are fitted rather than placed where asked:
 * a block taller than the band would run off the tube and onto the crimp, so the
 * font shrinks until it fits.
 */
export function layoutOf(spec, width, height, lineCount) {
  let fontPx = Math.max(8, Math.trunc(height * spec.fontSize));
  let lineHeight = Math.round(fontPx * 1.45);
  if (lineCount) {
    while (lineCount * lineHeight > height * 0.8 && fontPx > 8) {
      fontPx -= 1;
      lineHeight = Math.round(fontPx * 1.45);
    }
  }
  const block = lineHeight * lineCount;
  const firstBaseline = Math.round((height - block) / 2 + fontPx);
  return { width, height, fontPx, lineHeight, firstBaseline };
}

/**
 * Draw the printed band onto a canvas.
 *
 * `background` is the hull's own colour: `map_Kd` replaces a material's diffuse
 * value rather than tinting it, so whatever the ink does not cover has to be
 * the plastic.
 */
export function renderMarking(canvas, spec, background, size) {
  const [width, height] = size;
  canvas.width = width;
  canvas.height = height;

  const ctx = canvas.getContext('2d');
  ctx.fillStyle = background;
  ctx.fillRect(0, 0, width, height);

  const lines = linesOf(spec);
  if (!lines.length) return canvas;

  const layout = layoutOf(spec, width, height, lines.length);
  ctx.font = `bold ${layout.fontPx}px ${FONT_STACK}`;
  ctx.fillStyle = spec.ink || DEFAULTS.ink;
  ctx.textAlign = 'center';
  // Baselines come from the layout, so `alphabetic` is the anchor to use --
  // anything else would offset every line by a value Python knows nothing of.
  ctx.textBaseline = 'alphabetic';

  lines.forEach((text, index) => {
    ctx.fillText(text, width / 2, layout.firstBaseline + index * layout.lineHeight);
  });
  return canvas;
}
