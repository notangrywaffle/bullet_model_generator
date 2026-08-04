// A zip reader and writer, in about as little code as the format allows.
//
// The designer needs both halves: it *reads* the bundle Python built, and it
// *writes* the delivery archive the user downloads. Vendoring a zip library for
// that would be a third of a megabyte for two well-specified structures, so
// this implements them directly on top of the platform's own deflate --
// `CompressionStream('deflate-raw')`, which is exactly the raw stream zip
// stores (method 8). Chrome 80+, Safari 16.4+, Firefox 113+.
//
// Deliberately not supported, because nothing here needs them and a silent
// half-implementation is worse than a clear refusal: zip64, encryption,
// multi-disk archives, and data descriptors (sizes are always known before a
// header is written, since everything is in memory).
//
// DOM-free, so `tests/test_zip_parity.py` can run it under node and check the
// containers against Python's `zipfile` in both directions.

const LOCAL_SIG = 0x04034b50;
const CENTRAL_SIG = 0x02014b50;
const EOCD_SIG = 0x06054b50;

const STORED = 0;
const DEFLATED = 8;

// Bit 11 declares the name is UTF-8 rather than the ancient CP437 default.
const FLAG_UTF8 = 0x0800;

// 1980-01-01 00:00:00 in DOS format -- the earliest the format can express.
// Fixed rather than "now" so an archive is a pure function of its contents:
// the same design downloaded twice gives the same bytes.
const DOS_DATE = (1 << 5) | 1;
const DOS_TIME = 0;

const MAX_ENTRIES = 0xffff;
const MAX_BYTES = 0xffffffff;

const encoder = new TextEncoder();
const decoder = new TextDecoder();

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let i = 0; i < 256; i += 1) {
    let c = i;
    for (let bit = 0; bit < 8; bit += 1) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }
    table[i] = c >>> 0;
  }
  return table;
})();

export function crc32(bytes) {
  let crc = 0xffffffff;
  for (let i = 0; i < bytes.length; i += 1) {
    crc = CRC_TABLE[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

async function through(bytes, transform) {
  const stream = new Blob([bytes]).stream().pipeThrough(transform);
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

const deflateRaw = (bytes) => through(bytes, new CompressionStream('deflate-raw'));
const inflateRaw = (bytes) => through(bytes, new DecompressionStream('deflate-raw'));

class ZipError extends Error {}

// -- reading --------------------------------------------------------------

function findEocd(view) {
  // The EOCD is last, but a trailing comment can push it back by up to 64 KB.
  // Scan backwards for the signature rather than assuming it sits at the end.
  const start = Math.max(0, view.byteLength - 22 - 0xffff);
  for (let at = view.byteLength - 22; at >= start; at -= 1) {
    if (view.getUint32(at, true) === EOCD_SIG) return at;
  }
  throw new ZipError('not a zip file: no end-of-central-directory record');
}

/**
 * Walk an archive's central directory, yielding each entry with its body still
 * compressed. Directory entries (trailing `/`) are skipped.
 *
 * Shared by `readZip`, which inflates what comes out, and `mergeZips`, which
 * deliberately does not.
 */
function* centralEntries(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const eocd = findEocd(view);
  const count = view.getUint16(eocd + 10, true);
  let at = view.getUint32(eocd + 16, true);

  for (let i = 0; i < count; i += 1) {
    if (view.getUint32(at, true) !== CENTRAL_SIG) {
      throw new ZipError(`central directory entry ${i} has a bad signature`);
    }
    const method = view.getUint16(at + 10, true);
    const crc = view.getUint32(at + 16, true);
    const compressedSize = view.getUint32(at + 20, true);
    const size = view.getUint32(at + 24, true);
    const nameLength = view.getUint16(at + 28, true);
    const extraLength = view.getUint16(at + 30, true);
    const commentLength = view.getUint16(at + 32, true);
    const localAt = view.getUint32(at + 42, true);
    const nameBytes = bytes.subarray(at + 46, at + 46 + nameLength);
    const name = decoder.decode(nameBytes);

    if (view.getUint32(localAt, true) !== LOCAL_SIG) {
      throw new ZipError(`${name} has a bad local header`);
    }
    // The local header's own name and extra lengths can differ from the
    // central directory's, so the data offset must come from the local one.
    const localName = view.getUint16(localAt + 26, true);
    const localExtra = view.getUint16(localAt + 28, true);
    const from = localAt + 30 + localName + localExtra;

    if (!name.endsWith('/')) {
      yield {
        name,
        nameBytes,
        method,
        crc,
        size,
        body: bytes.subarray(from, from + compressedSize),
      };
    }
    at += 46 + nameLength + extraLength + commentLength;
  }
}

/**
 * Parse an archive into a Map of entry name to its bytes.
 *
 * Directory entries (trailing `/`) are skipped -- bundles are flat, and a
 * caller iterating the map should never have to filter them out.
 */
export async function readZip(buffer) {
  const out = new Map();
  for (const entry of centralEntries(new Uint8Array(buffer))) {
    if (entry.method === STORED) out.set(entry.name, entry.body.slice());
    else if (entry.method === DEFLATED) {
      out.set(entry.name, await inflateRaw(entry.body));
    } else {
      throw new ZipError(`${entry.name} uses unsupported compression ${entry.method}`);
    }
  }
  return out;
}

export const readZipText = async (buffer) => {
  const out = new Map();
  for (const [name, bytes] of await readZip(buffer)) {
    out.set(name, decoder.decode(bytes));
  }
  return out;
};

// -- writing --------------------------------------------------------------

/**
 * Lay out local headers, bodies, one central directory and an EOCD.
 *
 * Takes bodies that are *already* in their final form -- compressed or stored,
 * with their CRC and uncompressed size known. That is what lets `mergeZips`
 * reuse this without ever inflating anything: to the layout, an entry freshly
 * deflated by `writeZip` and one lifted out of an existing archive are the
 * same thing.
 */
function assemble(prepared) {
  if (prepared.length > MAX_ENTRIES) {
    throw new ZipError(
      `${prepared.length} entries exceeds the ${MAX_ENTRIES} a non-zip64 archive can hold`
    );
  }

  const localSize = prepared.reduce(
    (n, e) => n + 30 + e.nameBytes.length + e.body.length,
    0
  );
  const centralSize = prepared.reduce((n, e) => n + 46 + e.nameBytes.length, 0);
  if (localSize + centralSize + 22 > MAX_BYTES) {
    throw new ZipError('archive exceeds 4 GB and would need zip64');
  }

  const out = new Uint8Array(localSize + centralSize + 22);
  const view = new DataView(out.buffer);
  let at = 0;

  for (const entry of prepared) {
    entry.offset = at;
    view.setUint32(at, LOCAL_SIG, true);
    view.setUint16(at + 4, 20, true); // version needed
    view.setUint16(at + 6, FLAG_UTF8, true);
    view.setUint16(at + 8, entry.method, true);
    view.setUint16(at + 10, DOS_TIME, true);
    view.setUint16(at + 12, DOS_DATE, true);
    view.setUint32(at + 14, entry.crc, true);
    view.setUint32(at + 18, entry.body.length, true);
    view.setUint32(at + 22, entry.size, true);
    view.setUint16(at + 26, entry.nameBytes.length, true);
    view.setUint16(at + 28, 0, true); // no extra field
    out.set(entry.nameBytes, at + 30);
    out.set(entry.body, at + 30 + entry.nameBytes.length);
    at += 30 + entry.nameBytes.length + entry.body.length;
  }

  const centralAt = at;
  for (const entry of prepared) {
    view.setUint32(at, CENTRAL_SIG, true);
    view.setUint16(at + 4, 20, true); // version made by
    view.setUint16(at + 6, 20, true); // version needed
    view.setUint16(at + 8, FLAG_UTF8, true);
    view.setUint16(at + 10, entry.method, true);
    view.setUint16(at + 12, DOS_TIME, true);
    view.setUint16(at + 14, DOS_DATE, true);
    view.setUint32(at + 16, entry.crc, true);
    view.setUint32(at + 20, entry.body.length, true);
    view.setUint32(at + 24, entry.size, true);
    view.setUint16(at + 28, entry.nameBytes.length, true);
    view.setUint16(at + 30, 0, true); // extra
    view.setUint16(at + 32, 0, true); // comment
    view.setUint16(at + 34, 0, true); // disk number
    view.setUint16(at + 36, 0, true); // internal attributes
    view.setUint32(at + 38, 0, true); // external attributes
    view.setUint32(at + 42, entry.offset, true);
    out.set(entry.nameBytes, at + 46);
    at += 46 + entry.nameBytes.length;
  }

  view.setUint32(at, EOCD_SIG, true);
  view.setUint16(at + 4, 0, true); // this disk
  view.setUint16(at + 6, 0, true); // disk with the central directory
  view.setUint16(at + 8, prepared.length, true);
  view.setUint16(at + 10, prepared.length, true);
  view.setUint32(at + 12, at - centralAt, true);
  view.setUint32(at + 16, centralAt, true);
  view.setUint16(at + 20, 0, true); // no comment

  return out;
}

/**
 * Build an archive from `[{ name, data }]`, where data is a Uint8Array or a
 * string. Returns the bytes.
 */
export async function writeZip(entries) {
  const prepared = [];
  for (const entry of entries) {
    const data =
      typeof entry.data === 'string' ? encoder.encode(entry.data) : entry.data;

    if (data.length > MAX_BYTES) {
      throw new ZipError(`${entry.name} is too large for a non-zip64 archive`);
    }

    // Compressing incompressible data makes it bigger; store it instead. Small
    // PNGs are the common case here, and they are already deflated.
    const deflated = await deflateRaw(data);
    const stored = deflated.length >= data.length;

    prepared.push({
      nameBytes: encoder.encode(entry.name),
      body: stored ? data : deflated,
      method: stored ? STORED : DEFLATED,
      crc: crc32(data),
      size: data.length,
    });
  }
  return assemble(prepared);
}

/**
 * Concatenate several archives into one, without recompressing anything.
 *
 * The complete model set is served as ~70 pieces because the host refuses a
 * single file that large, so the browser has to put it back together. Reading
 * each piece and rewriting it would mean inflating and re-deflating 40 MB --
 * slow, and a lot of memory held at once, for a result identical to the input.
 * The bodies are already DEFLATE streams, so they are copied through untouched
 * and only the offsets are rebuilt.
 *
 * Synchronous, precisely because there is no compression to await.
 */
export function mergeZips(buffers) {
  const prepared = [];
  const seen = new Set();

  for (const buffer of buffers) {
    const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
    for (const entry of centralEntries(bytes)) {
      // The pieces partition the set, so a name in two of them means the split
      // is wrong and the merged archive would carry a silent duplicate.
      if (seen.has(entry.name)) {
        throw new ZipError(`${entry.name} appears in more than one piece`);
      }
      seen.add(entry.name);
      prepared.push(entry);
    }
  }
  return assemble(prepared);
}
