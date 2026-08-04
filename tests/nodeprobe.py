"""Running a designer module under node, to diff it against Python.

Three JavaScript modules mirror Python behaviour, and each is checked by
running the real JS rather than by reading its source. The mechanics are the
same every time, so they live here:

* The probe is written **into the designer directory**, so a relative
  `./stamp.js` import resolves with no `package.json` and no build step.
* `.mjs`, so node parses it as a module.
* Deleted afterwards whatever happens -- a stray probe in a source tree that
  the site build copies wholesale would end up deployed.

The only constraint this puts on the JS is that the module under test must be
DOM-free. `layoutOf`, `toTomlBlock` and the zip codec all are; the canvas
renderers are not, and are checked by their output instead.
"""

import json
import os
import shutil
import subprocess

import pytest

DESIGNER = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "designer"
)
NODE = shutil.which("node")

#: Import into a test module as `pytestmark` to skip the file without node.
requires_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def run(script: str, payload=None, name: str = "_parity_probe.mjs"):
    """Run a probe and return its stdout parsed as JSON.

    `payload` is passed as `process.argv[2]`, JSON-encoded, which keeps the
    probe a fixed string and the varying part data.
    """
    path = os.path.join(DESIGNER, name)
    try:
        with open(path, "w", encoding="utf-8") as stream:
            stream.write(script)
        result = subprocess.run(
            [NODE, path, json.dumps(payload if payload is not None else [])],
            cwd=DESIGNER,
            capture_output=True,
            text=True,
            timeout=60,
        )
    finally:
        if os.path.exists(path):
            os.remove(path)

    if result.returncode != 0:
        pytest.fail(f"node probe failed:\n{result.stderr}")
    return json.loads(result.stdout)
