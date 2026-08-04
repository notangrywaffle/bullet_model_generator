"""The zip container the designer reads and writes.

`tools/designer/zip.js` implements the format directly rather than vendoring a
library. That is a good trade at this size, but it means the archive the user
downloads is only as correct as this file, and a subtly malformed zip is the
kind of thing that opens fine in one tool and fails in another -- which for a
game-asset pipeline means it fails in Blender, at the worst moment.

So this checks the container against Python's `zipfile` in both directions:
what the designer writes must be readable, and what the bundle builder writes
must be parseable by the designer.
"""

import base64
import hashlib
import io
import zipfile

import pytest

from .nodeprobe import requires_node, run

pytestmark = requires_node

# Chosen for the corners a hand-rolled implementation gets wrong: text that
# deflates enormously, bytes that do not deflate at all (so the writer must
# fall back to stored), an empty member, a non-ASCII name needing the UTF-8
# flag, a nested path, and enough members to make the central directory real.
ENTRIES = {
    "bundle.json": b'{"cartridge": "9x19"}',
    "compressible.obj": b"v 1.000000 2.000000 3.000000\n" * 500,
    # Genuinely high-entropy, so deflate cannot help and the writer has to fall
    # back to stored. A linear sequence looks random and compresses 13x.
    "incompressible.bin": b"".join(
        hashlib.sha256(str(i).encode()).digest() for i in range(128)
    ),
    "empty.txt": b"",
    "9x19_headstamp_café.png": b"\x89PNG\r\n\x1a\n" + bytes(range(256)),
    "nested/dir/primer_small_lod0.obj": b"o primer\nv 0 0 0\n",
}


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


READ_PROBE = """
import { readZip } from './zip.js';
const b64 = JSON.parse(process.argv[2]);
const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
const got = await readZip(bytes.buffer);
const out = {};
for (const [name, data] of got) {
  out[name] = Buffer.from(data).toString('base64');
}
console.log(JSON.stringify(out));
"""


@pytest.mark.parametrize("method", [zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED])
def test_the_designer_reads_what_python_writes(method):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as archive:
        for name, data in ENTRIES.items():
            archive.writestr(name, data)

    got = run(READ_PROBE, base64.b64encode(buffer.getvalue()).decode("ascii"))

    assert sorted(got) == sorted(ENTRIES), "the designer saw a different member list"
    for name, data in ENTRIES.items():
        assert _digest(base64.b64decode(got[name])) == _digest(data), (
            f"{name} came back different -- a bundle read this way would put "
            f"corrupt geometry into the download"
        )


WRITE_PROBE = """
import { writeZip } from './zip.js';
const entries = JSON.parse(process.argv[2]).map(([name, b64]) => ({
  name,
  data: Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)),
}));
console.log(JSON.stringify(Buffer.from(await writeZip(entries)).toString('base64')));
"""


def test_python_reads_what_the_designer_writes():
    payload = [
        [name, base64.b64encode(data).decode("ascii")] for name, data in ENTRIES.items()
    ]
    raw = base64.b64decode(run(WRITE_PROBE, payload))

    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        assert archive.testzip() is None, "a member failed its CRC check"
        assert sorted(archive.namelist()) == sorted(ENTRIES)
        for name, data in ENTRIES.items():
            assert archive.read(name) == data, f"{name} did not survive the round trip"


def test_incompressible_members_are_stored_rather_than_inflated():
    """Deflating random bytes makes them bigger; the writer must notice."""
    payload = [
        ["incompressible.bin", base64.b64encode(ENTRIES["incompressible.bin"]).decode()],
        ["compressible.obj", base64.b64encode(ENTRIES["compressible.obj"]).decode()],
    ]
    raw = base64.b64decode(run(WRITE_PROBE, payload))

    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        noise = archive.getinfo("incompressible.bin")
        text = archive.getinfo("compressible.obj")
        assert noise.compress_type == zipfile.ZIP_STORED
        assert noise.compress_size == noise.file_size
        assert text.compress_type == zipfile.ZIP_DEFLATED
        assert text.compress_size < text.file_size / 10


def test_archives_are_reproducible():
    """Same design twice, same bytes -- so a rebuild is not a spurious diff."""
    payload = [["a.txt", base64.b64encode(b"hello").decode("ascii")]]
    assert run(WRITE_PROBE, payload) == run(WRITE_PROBE, payload)
