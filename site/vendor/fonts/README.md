# Vendored fonts

Vendored for the same reason three.js is: the designer must work with no build step
and no network. A CDN link would fail silently offline and leave the tool rendering
in a fallback that does not match the design.

The two woff2 files are **variable** fonts, latin subset only, pulled from the Google
Fonts css2 API using the `wght@min..max` range form (the discrete `wght@400;500;600`
form returns the same file three times).

| File | Family | Axis | Size | Used for |
|---|---|---|---|---|
| `jetbrains-mono-var.woff2` | JetBrains Mono | `wght` 100–800 | 40 KB | UI |
| `ibm-plex-sans-var.woff2` | IBM Plex Sans | `wght` 100–700 | 39 KB | UI |
| `arimo-bold.ttf` | Arimo, Bold | static 700 | 309 KB | headstamps |

One file per family covers every weight, so adding a UI weight in `designer.css`
costs nothing.

## Why `arimo-bold.ttf` is the odd one out

It is not a UI font, and the two things that make it different are both deliberate.

**It is a `.ttf`, not a woff2**, because `bulletgen/stamp.py` loads the same file
through Pillow, and Pillow cannot read woff2. One shared file is the entire point:
a zip downloaded from the static site carries headstamp maps rasterised by the
browser, so if the two sides resolved different fonts the same design would ship
different letterforms depending on which one drew it. `FONT_CANDIDATES` in
`stamp.py` names this file first and `stamp.js` names it first in `FONT_STACK`.

**It is not subsetted**, which is why it is 309 KB against the others' 40. Google's
css2 API will subset to an exact glyph set with `&text=`, and that would cut it to a
few kilobytes — but a visitor can type anything into the manufacturer field, and a
character outside the subset would fall back to a different face and reintroduce
precisely the mismatch this font exists to prevent. Full charset is the robust
choice; subsetting to, say, Latin-1 plus punctuation would be a reasonable future
trade if site size ever matters.

It is declared with `font-display: block` rather than `swap`, because a stamp that
renders in the fallback for a moment is a stamp in the wrong typeface. `stamp.js`
exports `fontReady()`, which must be awaited before the first render — canvas does
not wait for a webfont and will silently draw in the fallback if you let it.

## Licence

All three are SIL Open Font License 1.1 — `OFL.txt` holds the licence body.

- JetBrains Mono — Copyright 2020 The JetBrains Mono Project Authors,
  <https://github.com/JetBrains/JetBrainsMono>
- IBM Plex Sans — Copyright 2017 IBM Corp, <https://github.com/IBM/plex>
- Arimo — Copyright 2020 The Arimo Project Authors,
  <https://github.com/googlefonts/arimo>

## Why JetBrains Mono

The design system being matched is liapool.dev, whose `--font-mono` stack is
`'CommitMono', 'JetBrains Mono', 'SF Mono', monospace`. The Commit Mono stylesheet
it links (`cdn.jsdelivr.net/npm/commit-mono@1.143`) 404s — no such package exists on
npm — so the live site actually renders in JetBrains Mono. This matches what the site
looks like, not what its CSS asks for.

## Refreshing

```sh
curl -A "Mozilla/5.0 ... Chrome/120 ..." \
  "https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@100..800&display=swap"
```

and take the `@font-face` block whose `unicode-range` contains `U+0000-00FF`. A bare
curl without a desktop User-Agent gets `.ttf` instead of `.woff2`.
