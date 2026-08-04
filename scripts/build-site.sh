#!/usr/bin/env bash
#
# Regenerate the parts of site/ that are too large to commit.
#
# site/ itself is in version control -- the page, the stylesheet, the modules,
# the vendored three.js and font -- so a fresh clone already has something that
# looks like the designer. What it does not have is site/models/: 85 MB of zip
# across 130 files, which git would carry forever because zips do not delta and
# every rebuild rewrites all of them.
#
# So this is the one step between `git clone` and a servable site. It is
# idempotent, it bootstraps its own virtualenv, and it refuses to finish quietly
# if it produced something no host will serve.
#
#   ./scripts/build-site.sh              regenerate site/
#   ./scripts/build-site.sh --serve      ...and serve it on localhost:8000

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VENV="$ROOT/.venv"
PY="$VENV/bin/python"

say() { printf '\033[1m%s\033[0m\n' "$*"; }

# -- 1. a working interpreter ------------------------------------------------
#
# Created here rather than assumed, because the machine that serves the site is
# not necessarily the machine the models were designed on -- which is the whole
# reason this script exists.

if [ ! -x "$PY" ]; then
  say "no virtualenv -- creating one"
  python3 -m venv "$VENV"
fi

# `-e` because the package reads its spec tables from the source tree. Quiet
# unless something goes wrong, since this runs on every rebuild.
if ! "$PY" -c 'import bulletgen' >/dev/null 2>&1; then
  say "installing bulletgen and its dependencies"
  "$PY" -m pip install --quiet --upgrade pip
  "$PY" -m pip install --quiet -e "$ROOT[dev]"
fi

# -- 2. build ----------------------------------------------------------------

say "building site/"
"$PY" -m bulletgen site

# -- 3. refuse to ship something unservable ----------------------------------
#
# `bulletgen site` already fails on an oversized file. This repeats the check
# against the tree on disk rather than trusting that, because the failure it
# guards against -- a host returning 413 for a file that looks fine locally --
# cost a deployed download button that had never once worked, and the whole
# point of a deploy script is that it is the last thing to look.

say "checking every file is small enough to serve"
"$PY" - <<'PYCHECK'
import os
import sys

from bulletgen.site import MAX_SERVED_BYTES

over = []
total = 0
count = 0
for directory, _, files in os.walk("site"):
    for name in files:
        path = os.path.join(directory, name)
        size = os.path.getsize(path)
        total += size
        count += 1
        if size > MAX_SERVED_BYTES:
            over.append((path, size))

if over:
    print(f"\n  {len(over)} file(s) exceed the {MAX_SERVED_BYTES / 1048576:.1f} MB a host will serve:")
    for path, size in sorted(over, key=lambda p: -p[1]):
        print(f"    {size / 1048576:6.2f} MB  {path}")
    sys.exit(1)

print(f"  {count} files, {total / 1048576:.1f} MB, largest well under "
      f"{MAX_SERVED_BYTES / 1048576:.1f} MB -- all servable")
PYCHECK

# -- 4. what to do with it ---------------------------------------------------

say "done"
cat <<'NEXT'

  serve it locally     python3 -m http.server --directory site
  host it on dollama   dollama host add ./site --name bulletgen --public

  site/models/ is gitignored and rebuilt by this script; everything else in
  site/ is committed, so only run `git add site/` after changing the designer.
NEXT

if [ "${1:-}" = "--serve" ]; then
  say "serving on http://127.0.0.1:8000"
  exec python3 -m http.server 8000 --directory "$ROOT/site"
fi
