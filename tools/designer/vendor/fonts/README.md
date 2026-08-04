# Vendored fonts

Vendored for the same reason three.js is: the designer must work with no build step
and no network. A CDN link would fail silently offline and leave the tool rendering
in a fallback that does not match the design.

Both files are **variable** fonts, latin subset only, pulled from the Google Fonts
css2 API using the `wght@min..max` range form (the discrete `wght@400;500;600` form
returns the same file three times).

| File | Family | Axis | Size |
|---|---|---|---|
| `jetbrains-mono-var.woff2` | JetBrains Mono | `wght` 100–800 | 40 KB |
| `ibm-plex-sans-var.woff2` | IBM Plex Sans | `wght` 100–700 | 39 KB |

One file per family covers every weight, so adding a weight in `designer.css` costs
nothing.

## Licence

Both are SIL Open Font License 1.1 — `OFL.txt` holds the licence body.

- JetBrains Mono — Copyright 2020 The JetBrains Mono Project Authors,
  <https://github.com/JetBrains/JetBrainsMono>
- IBM Plex Sans — Copyright 2017 IBM Corp, <https://github.com/IBM/plex>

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
