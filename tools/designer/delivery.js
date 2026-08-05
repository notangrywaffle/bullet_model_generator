// Turning a bundle into a delivery set.
//
// This is the part of the download that has to be *right*: the zip a user
// unpacks into Blender should be indistinguishable from one `bulletgen`
// generated, filename for filename and byte for byte, apart from the two
// headstamp maps that were rasterised here rather than by Pillow.
//
// It is deliberately DOM-free and takes its PNGs as bytes, so
// `tests/test_delivery_parity.py` can run it under node and diff the result
// against an actual delivery build. Without that split the only way to check
// this would be to look at a downloaded zip by hand.
//
// The transformation itself is small, because Python did the hard part:
//
//   * names arrive as templates carrying `{variant}` and are substituted, never
//     constructed -- there is no naming logic on this side at all;
//   * MTL text arrives ready-made, one set per finish and hull colour;
//   * geometry arrives unchanged, needing one line rewritten.

export const TOKEN = '{variant}';
export const TOKEN_NAME = '{variantName}';

const decoder = new TextDecoder();

/**
 * Build the entry list for a delivery archive.
 *
 * `files` is the bundle's `Map` of name to bytes, `maps` the two rendered
 * headstamp PNGs (omit for a cartridge with no headstamp, e.g. rimfire), and
 * `marking` the one rendered body map (omit for anything that is not a
 * shotshell -- a metallic case has no printed side).
 */
export function assembleDelivery({
  manifest,
  files,
  finish,
  hull,
  slug,
  name,
  maps,
  marking,
  markingNormal,
}) {
  const mtls = manifest.mtl[finish]?.[hull];
  if (!mtls) {
    throw new Error(
      `bundle carries no MTL for finish "${finish}" with hull "${hull}"`
    );
  }

  const entries = [];
  for (const entry of manifest.entries) {
    const stem = entry.stem.replaceAll(TOKEN, slug);
    const source = files.get(entry.source);
    if (!source) throw new Error(`bundle is missing ${entry.source}`);

    // The OBJ names its MTL on exactly one line and nowhere else -- `o` groups
    // come from the spec slug and `usemtl` names are semantic. Rewriting that
    // line wholesale from the stem we already hold cannot mismatch the file we
    // are about to write beside it.
    entries.push({
      name: `${stem}.obj`,
      data: decoder.decode(source).replace(/^mtllib .*$/m, `mtllib ${stem}.mtl`),
    });

    let mtl = mtls[entry.stem].replaceAll(TOKEN, slug);
    // No stamp means no map to point at. Deleting the matched line keeps this
    // side ignorant of where the line goes; appending one would not.
    if (!maps) mtl = mtl.replace(/^bump .*\n/m, '');
    // Same reasoning for the printed band: deleting the matched line keeps
    // this side ignorant of where the line goes, where appending one would
    // have to know.
    if (!marking) mtl = mtl.replace(/^map_Kd .*\n/m, '');
    // And the ribs. Baked unconditionally into the bundle because whether a
    // given variant has any is a property of the variant, not of the bundle,
    // and one bundle serves every variant of its cartridge.
    if (!markingNormal) mtl = mtl.replace(/^norm .*\n/m, '');
    entries.push({ name: `${stem}.mtl`, data: mtl });
  }

  if (maps) {
    entries.push({
      name: manifest.headstamp.height.replaceAll(TOKEN, slug),
      data: maps.height,
    });
    entries.push({
      name: manifest.headstamp.normal.replaceAll(TOKEN, slug),
      data: maps.normal,
    });
  }

  // The two hull maps are independent: a ribbed hull with nothing printed on it
  // still ships its relief, and a printed hull with no ribs still ships its
  // ink. Tying them together would make the ribs vanish the moment somebody
  // cleared the last line of text.
  if (marking && manifest.marking) {
    entries.push({
      name: manifest.marking.map.replaceAll(TOKEN, slug),
      data: marking,
    });
  }
  if (markingNormal && manifest.marking) {
    entries.push({
      name: manifest.marking.normal.replaceAll(TOKEN, slug),
      data: markingNormal,
    });
  }

  entries.push({
    name: 'README.txt',
    data: manifest.readme.replaceAll(TOKEN_NAME, name),
  });
  return entries;
}

/** The archive's own filename, which is also a template. */
export function archiveName(manifest, slug) {
  return manifest.archive.replaceAll(TOKEN, slug);
}
