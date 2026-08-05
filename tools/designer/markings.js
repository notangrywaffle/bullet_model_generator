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
  ribs: 0,
  inkMode: 'solid',
  sideways: false,
};

// Mirrors `markings.RIB_CROWN`, `RIB_STRENGTH` and `INK_THRESHOLD`.
export const RIB_CROWN = 0.55;
export const RIB_STRENGTH = 1.8;
export const INK_THRESHOLD = 0.5;
// Mirrors `markings.RIB_OCCLUSION`: how far the plastic darkens into a groove.
// Without it a normal map cannot say which of two flat surfaces is the higher
// one, and the print reads as sitting in the troughs.
export const RIB_OCCLUSION = 0.35;

export const INK_SOLID = 'solid';
export const INK_CROWNS = 'crowns';

// Zero-derivative at both ends, which is what gives a rib a flat crown and a
// flat valley with an S-curve between. Mirrors `markings._smoothstep`.
function smoothstep(edge0, edge1, value) {
  if (edge1 === edge0) return 0;
  const t = Math.min(1, Math.max(0, (value - edge0) / (edge1 - edge0)));
  return t * t * (3 - 2 * t);
}

/**
 * Relief at pixel column `x`, 0 in the valley to 1 on the crown.
 *
 * The single source of the rib phase: both the normal map and the ink mask are
 * functions of this, so they cannot fall out of step. Takes a pixel column
 * rather than an angle so Python and this start from the same integer.
 */
export function ribHeight(x, width, ribs, crown = RIB_CROWN) {
  if (ribs <= 0) return 1;
  const t = ((x + 0.5) / width) * ribs;
  // Explicit floor rather than `%`: JavaScript's remainder truncates towards
  // zero and Python's floors, and the two must agree.
  const phase = t - Math.floor(t);
  const distance = Math.abs(phase - 0.5) * 2;
  return 1 - smoothstep(crown, 1, distance);
}

/**
 * One column of the rib normal map, as an encoded RGB triple.
 *
 * A central difference on `ribHeight` rather than the derivative of the
 * smoothstep, so both languages run the identical sequence of float64
 * operations and the encoded bytes come out bit-identical.
 *
 * The sign is the textbook `-dh/du`, matching `stamp.height_to_normal`.
 */
export function ribNormalRgb(
  x,
  width,
  ribs,
  crown = RIB_CROWN,
  strength = RIB_STRENGTH
) {
  if (ribs <= 0) return [128, 128, 255];
  const step = 1 / (4 * width);
  const ahead = ribHeight(x + step * width, width, ribs, crown);
  const behind = ribHeight(x - step * width, width, ribs, crown);
  const nx = (-(ahead - behind) / (2 * step)) * strength;
  const length = Math.sqrt(nx * nx + 1);
  return [
    Math.round(((nx / length) * 0.5 + 0.5) * 255),
    Math.round((0 * 0.5 + 0.5) * 255),
    Math.round(((1 / length) * 0.5 + 0.5) * 255),
  ];
}

/**
 * How much light reaches this column, 1 on a crown down to `1 - occlusion`.
 * The third thing `ribHeight` feeds, so all three share one phase.
 */
export function ribShade(x, width, ribs, crown = RIB_CROWN, occlusion = RIB_OCCLUSION) {
  if (ribs <= 0) return 1;
  return 1 - occlusion * (1 - ribHeight(x, width, ribs, crown));
}

/** Whether print reaches this column: only the crowns take ink. */
export function inkCovers(x, width, ribs, crown = RIB_CROWN) {
  return ribHeight(x, width, ribs, crown) >= INK_THRESHOLD;
}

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
  if (lines.length) {
    // Sideways print is the same layout on a band turned on its side, so the
    // dimensions are swapped and the canvas rotated. `layoutOf` never learns
    // which way up it is, which keeps one layout function and one parity test.
    const drawW = spec.sideways ? height : width;
    const drawH = spec.sideways ? width : height;
    const layout = layoutOf(spec, drawW, drawH, lines.length);

    ctx.save();
    if (spec.sideways) {
      // Clockwise about the centre, matching Pillow's `rotate(-90)`. Canvas y
      // runs down and Pillow's angle runs anticlockwise, so this is the pair of
      // conventions `test_png_parity.py` pins rather than argues about.
      ctx.translate(width / 2, height / 2);
      ctx.rotate(Math.PI / 2);
      ctx.translate(-drawW / 2, -drawH / 2);
    }
    ctx.font = `bold ${layout.fontPx}px ${FONT_STACK}`;
    ctx.fillStyle = spec.ink || DEFAULTS.ink;
    ctx.textAlign = 'center';
    // Baselines come from the layout, so `alphabetic` is the anchor to use --
    // anything else would offset every line by a value Python knows nothing of.
    ctx.textBaseline = 'alphabetic';
    lines.forEach((text, index) => {
      ctx.fillText(text, drawW / 2, layout.firstBaseline + index * layout.lineHeight);
    });
    ctx.restore();
  }

  // Knocked back after the text rather than clipped before it, so the letters
  // are laid out exactly as they would be on a smooth hull. That is also what
  // the real thing does: the roller lays down a whole word and only the raised
  // parts of the tube take it.
  if (spec.inkMode === INK_CROWNS && spec.ribs > 0) {
    ctx.fillStyle = background;
    for (let x = 0; x < width; x += 1) {
      if (!inkCovers(x, width, spec.ribs)) ctx.fillRect(x, 0, 1, height);
    }
  }

  // The grooves, last and over everything -- a groove shadows whatever is in
  // it, so print that reaches down a slope darkens with the plastic rather than
  // glowing out of the shadow. `multiply` is the same operation Python does per
  // channel; see `markings._shade_grooves`.
  if (spec.ribs > 0) {
    ctx.save();
    ctx.globalCompositeOperation = 'multiply';
    for (let x = 0; x < width; x += 1) {
      const shade = ribShade(x, width, spec.ribs);
      if (shade >= 1) continue;
      const level = Math.round(shade * 255);
      ctx.fillStyle = `rgb(${level}, ${level}, ${level})`;
      ctx.fillRect(x, 0, 1, height);
    }
    ctx.restore();
  }
  return canvas;
}

/**
 * Draw the rib relief onto a canvas as a tangent-space normal map.
 *
 * Ribs run the length of the tube, so the map is constant down `v` and one row
 * of columns is the whole of it. Mirrors `markings.render_rib_normal`.
 */
export function renderRibNormal(canvas, ribs, size) {
  const [width, height] = size;
  canvas.width = width;
  canvas.height = height;

  const ctx = canvas.getContext('2d');
  const image = ctx.createImageData(width, height);
  const row = new Uint8ClampedArray(width * 4);
  for (let x = 0; x < width; x += 1) {
    const [r, g, b] = ribNormalRgb(x, width, ribs);
    row[x * 4] = r;
    row[x * 4 + 1] = g;
    row[x * 4 + 2] = b;
    row[x * 4 + 3] = 255;
  }
  for (let y = 0; y < height; y += 1) image.data.set(row, y * width * 4);
  ctx.putImageData(image, 0, 0);
  return canvas;
}
