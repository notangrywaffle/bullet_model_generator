// A minimal PNG encoder, for the two headstamp maps in a download.
//
// `canvas.toBlob()` would be one line, but it only ever emits RGBA. The
// headstamp height map is deliberately **single channel** -- an impressed stamp
// is uniform brass, so there is no albedo to store, and that decision is what
// keeps head textures cheap enough to grow with the cartridge list. Shipping a
// 32-bit PNG where the pipeline ships an 8-bit one would quietly give that up,
// and would make a downloaded zip structurally different from a generated one
// rather than merely differing in antialiasing.
//
// So: greyscale for the height, RGB for the normal, matching Pillow's `L` and
// `RGB` modes exactly.
//
// Small because PNG's happy path is small -- one IDAT, filter type 0 on every
// scanline, no interlacing. `CompressionStream('deflate')` emits zlib-wrapped
// deflate, which is precisely what IDAT wants (the zip code next door wants the
// raw form instead, hence `deflate-raw` there).

import { crc32 } from './zip.js';

const SIGNATURE = Uint8Array.of(137, 80, 78, 71, 13, 10, 26, 10);

const GREY = 0;
const RGB = 2;

const COLOUR_TYPES = { 1: GREY, 3: RGB };

function chunk(type, body) {
  const out = new Uint8Array(12 + body.length);
  const view = new DataView(out.buffer);
  view.setUint32(0, body.length);
  out.set(new TextEncoder().encode(type), 4);
  out.set(body, 8);
  // The CRC covers the type and the body, but not the length.
  view.setUint32(8 + body.length, crc32(out.subarray(4, 8 + body.length)));
  return out;
}

function header(width, height, channels) {
  const body = new Uint8Array(13);
  const view = new DataView(body.buffer);
  view.setUint32(0, width);
  view.setUint32(4, height);
  body[8] = 8; // bit depth
  body[9] = COLOUR_TYPES[channels];
  body[10] = 0; // deflate
  body[11] = 0; // adaptive filtering
  body[12] = 0; // no interlace
  return chunk('IHDR', body);
}

async function zlib(bytes) {
  const stream = new Blob([bytes]).stream().pipeThrough(new CompressionStream('deflate'));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

/**
 * Encode raw samples as a PNG.
 *
 * `data` is tightly packed, `width * height * channels` bytes. Only 1 (grey)
 * and 3 (RGB) channels are supported, because those are the two the headstamp
 * maps use and an unused branch is an untested one.
 */
export async function encodePng(width, height, data, channels) {
  // `in` rather than a truthiness check: greyscale's colour type is 0, which is
  // falsy, so the obvious version rejects exactly the case this exists for.
  if (!(channels in COLOUR_TYPES)) {
    throw new Error(`unsupported channel count ${channels}, expected 1 or 3`);
  }
  const stride = width * channels;
  if (data.length !== stride * height) {
    throw new Error(
      `expected ${stride * height} bytes for ${width}x${height}x${channels}, got ${data.length}`
    );
  }

  // Every scanline carries a leading filter byte. Type 0 (none) keeps this
  // honest and costs little: the source is flat text on a flat field, which
  // deflate handles well without prediction.
  const raw = new Uint8Array((stride + 1) * height);
  for (let y = 0; y < height; y += 1) {
    raw[y * (stride + 1)] = 0;
    raw.set(data.subarray(y * stride, (y + 1) * stride), y * (stride + 1) + 1);
  }

  const idat = chunk('IDAT', await zlib(raw));
  const ihdr = header(width, height, channels);
  const iend = chunk('IEND', new Uint8Array(0));

  const out = new Uint8Array(
    SIGNATURE.length + ihdr.length + idat.length + iend.length
  );
  let at = 0;
  for (const part of [SIGNATURE, ihdr, idat, iend]) {
    out.set(part, at);
    at += part.length;
  }
  return out;
}

/** The red channel of a canvas, as a single-channel map. */
export async function greyscalePngOf(canvas) {
  const size = canvas.width;
  const { data } = canvas
    .getContext('2d', { willReadFrequently: true })
    .getImageData(0, 0, size, canvas.height);

  const grey = new Uint8Array(size * canvas.height);
  for (let i = 0; i < grey.length; i += 1) grey[i] = data[i * 4];
  return encodePng(size, canvas.height, grey, 1);
}

/** A canvas as RGB, dropping the alpha the normal map does not use. */
export async function rgbPngOf(canvas) {
  const size = canvas.width;
  const { data } = canvas
    .getContext('2d', { willReadFrequently: true })
    .getImageData(0, 0, size, canvas.height);

  const rgb = new Uint8Array(size * canvas.height * 3);
  for (let i = 0; i < size * canvas.height; i += 1) {
    rgb[i * 3] = data[i * 4];
    rgb[i * 3 + 1] = data[i * 4 + 1];
    rgb[i * 3 + 2] = data[i * 4 + 2];
  }
  return encodePng(size, canvas.height, rgb, 3);
}
