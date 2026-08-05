// The two pieces of `bulletgen` the browser genuinely has to reimplement.
//
// Everything else the designer needs, Python bakes: filenames arrive as
// templates in `bundle.json`, MTL text arrives ready-made, colours arrive in
// the catalogue. These two cannot, because both act on state that only exists
// in the page:
//
//   * `validateSlug` -- the visitor types the slug, so it has to be rejected
//     here, before anything is built. Mirrors `naming.validate_slug`, which is
//     a validator rather than a constructor; `naming.py` explicitly permits
//     mirroring that and not the name-building around it.
//   * `toTomlBlock` -- the block describes an unsaved design. On the static
//     site there is no server to ask.
//
// Both are diffed against Python in `tests/test_toml_parity.py`. Python stays
// authoritative: a disagreement is a bug here.
//
// DOM-free on purpose, so that test can run it under node.

// Lowercase alphanumerics, hyphen-separated. Mirrors `_SLUG_RE` in naming.py.
// Rejects uppercase (macOS is case-insensitive, Linux is not), spaces,
// underscores (the field separator) and a leading dot (which hides the file).
export const SLUG_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

// Mirrors `StampSpec`'s defaults. `to_toml_block` omits a field that still
// holds its default, so these decide what the block does *not* say.
export const STAMP_DEFAULTS = {
  text_radius: 0.7,
  font_size: 0.11,
  depth: 0.75,
};

// Mirrors `materials.DEFAULT_HULL`. Same omit-at-default rule: a metallic
// variant has no hull at all, so writing `hull = "red"` on every one of them
// would bury the field on the few that mean it.
export const HULL_DEFAULT = 'red';

// Mirrors `MarkingSpec`'s defaults, in the snake_case shape `payloadOf()` sends.
export const MARKING_DEFAULTS = {
  font_size: 0.13,
  ink: 'white',
  ink_mode: 'solid',
};

// The tolerance Python compares with, so that a slider left untouched omits its
// field rather than writing back a float that merely looks like the default.
const EPSILON = 1e-9;

export class ManifestError extends Error {}

/**
 * Check a slug is filename-safe. Returns it unchanged.
 *
 * Like the Python side this deliberately does not sanitise: turning
 * `Acme Corp` into `acme-corp` here would be a second slugify algorithm, and
 * the whole naming scheme rests on there not being one.
 */
export function validateSlug(slug, field = 'slug') {
  if (typeof slug !== 'string' || !SLUG_RE.test(slug)) {
    throw new ManifestError(
      `${field} "${slug}" is not filename-safe: expected lowercase ` +
        `alphanumerics separated by hyphens, e.g. "federal" or "lc-12"`
    );
  }
  return slug;
}

// TOML basic strings would need escaping, and neither side does any. Rejecting
// is honest where escaping-on-one-side-only would silently produce a manifest
// that no longer parses. Mirrors the same check in `variants.to_toml_block`.
function quotable(value, field) {
  if (typeof value === 'string' && (value.includes('"') || value.includes('\\'))) {
    throw new ManifestError(
      `${field} must not contain a quote or a backslash: TOML would need ` +
        `escaping, and the manifest is meant to stay hand-editable`
    );
  }
  return value;
}

// Python writes these with `%.3f`. `toFixed` agrees on every value a slider can
// produce; `test_toml_parity.py` pins that across the awkward ones.
const fixed = (value) => value.toFixed(3);

/**
 * Serialise a variant to the TOML block that belongs in manifest.toml.
 *
 * Mirrors `variants.to_toml_block`, including which fields are left out. The
 * omissions are the whole point: a block that spelled out every default would
 * bury the two or three fields a manufacturer actually differs in.
 *
 * Takes the snake_case shape `payloadOf()` produces, not the camelCase the
 * catalogue serves. Convert once, at the call site.
 */
export function toTomlBlock(variant) {
  const slug = validateSlug(variant.slug);
  const stamp = variant.stamp || {};

  const lines = [
    `[variants.${slug}]`,
    `name = "${quotable(variant.name, 'name')}"`,
    `groove_style = "${variant.groove_style}"`,
    `finish = "${variant.finish}"`,
  ];

  if (variant.hull && variant.hull !== HULL_DEFAULT) {
    lines.push(`hull = "${variant.hull}"`);
  }

  const cartridges = variant.cartridges || [];
  if (cartridges.length) {
    lines.push(`cartridges = [${cartridges.map((c) => `"${c}"`).join(', ')}]`);
  }

  // A shotshell variant scopes itself to the loads whose colour it matches, and
  // a block that dropped this would silently widen a flare variant to every
  // load in the cartridge. It was being dropped.
  const projectiles = variant.projectiles || [];
  if (projectiles.length) {
    lines.push(`projectiles = [${projectiles.map((p) => `"${p}"`).join(', ')}]`);
  }

  const fields = [`manufacturer = "${quotable(stamp.manufacturer, 'manufacturer')}"`];
  if (stamp.calibre) fields.push(`calibre = "${quotable(stamp.calibre, 'calibre')}"`);
  if (stamp.year) fields.push(`year = "${quotable(stamp.year, 'year')}"`);
  if (stamp.nato_cross) fields.push('nato_cross = true');

  for (const key of ['text_radius', 'font_size', 'depth']) {
    const value = stamp[key];
    if (value !== undefined && Math.abs(value - STAMP_DEFAULTS[key]) > EPSILON) {
      fields.push(`${key} = ${fixed(value)}`);
    }
  }

  lines.push(`stamp = { ${fields.join(', ')} }`);

  // Same omit-at-default rule, and the whole block goes when every field is
  // default -- which is every metallic variant, so this costs them nothing.
  // No `logo`: it exists only in the browser, so writing it would put a field
  // in the manifest that `bulletgen` could never satisfy.
  const marking = variant.marking || {};
  const markingFields = [];
  for (const key of ['brand', 'calibre', 'detail']) {
    if (marking[key]) markingFields.push(`${key} = "${quotable(marking[key], key)}"`);
  }
  if (
    marking.font_size !== undefined &&
    Math.abs(marking.font_size - MARKING_DEFAULTS.font_size) > EPSILON
  ) {
    markingFields.push(`font_size = ${fixed(marking.font_size)}`);
  }
  if (marking.ink && marking.ink !== MARKING_DEFAULTS.ink) {
    markingFields.push(`ink = "${marking.ink}"`);
  }
  if (marking.ribs) markingFields.push(`ribs = ${marking.ribs}`);
  if (marking.ink_mode && marking.ink_mode !== MARKING_DEFAULTS.ink_mode) {
    markingFields.push(`ink_mode = "${marking.ink_mode}"`);
  }
  if (marking.sideways) markingFields.push('sideways = true');
  if (markingFields.length) {
    lines.push(`marking = { ${markingFields.join(', ')} }`);
  }

  return `${lines.join('\n')}\n`;
}
