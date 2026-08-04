"""The designer's PNG encoder, read back by Pillow.

`canvas.toBlob()` would have been one line, but it only emits RGBA, and the
headstamp height map is deliberately single channel -- that is what keeps head
textures cheap as the cartridge list grows, and it is the one part of the
"store the head as a height map" decision that a downloaded zip could quietly
throw away.

So the designer encodes PNGs itself, and this checks the result against the
library that reads them at the other end. A hand-rolled encoder that produced
*almost* valid files would be found by an artist, in Blender, later.
"""

import base64
import io

import pytest

from .nodeprobe import requires_node, run

pytestmark = requires_node

PIL = pytest.importorskip("PIL.Image")

PROBE = """
import { encodePng } from './png.js';
const cases = JSON.parse(process.argv[2]);
const out = [];
for (const [width, height, channels, seed] of cases) {
  const data = new Uint8Array(width * height * channels);
  // A deterministic gradient with a bit of structure, so a row or column that
  // came out transposed would show up as a mismatch rather than as noise.
  for (let i = 0; i < data.length; i += 1) data[i] = (i * 7 + seed) % 256;
  out.push(Buffer.from(await encodePng(width, height, data, channels)).toString('base64'));
}
console.log(JSON.stringify(out));
"""

# Non-square and odd sizes on purpose: a stride bug survives square inputs.
CASES = [
    (8, 8, 1, 0),
    (16, 4, 1, 31),
    (5, 7, 1, 99),
    (8, 8, 3, 0),
    (13, 3, 3, 17),
    (512, 512, 1, 3),  # the real texture size
]


def _expected(width, height, channels, seed):
    return bytes((i * 7 + seed) % 256 for i in range(width * height * channels))


def test_pillow_reads_what_the_designer_encodes():
    encoded = run(PROBE, CASES)
    assert len(encoded) == len(CASES)

    for (width, height, channels, seed), b64 in zip(CASES, encoded):
        image = PIL.open(io.BytesIO(base64.b64decode(b64)))
        label = f"{width}x{height}x{channels}"

        assert image.size == (width, height), f"{label} came back the wrong size"
        assert image.mode == ("L" if channels == 1 else "RGB"), (
            f"{label} decoded as {image.mode}: a height map that is not single "
            f"channel gives up the memory saving the whole approach rests on"
        )
        assert image.tobytes() == _expected(width, height, channels, seed), (
            f"{label} pixels differ"
        )


def test_the_height_map_matches_the_mode_pillow_writes():
    """The pipeline saves height as 'L' and normal as 'RGB'; so must this."""
    from bulletgen.stamp import StampSpec, render

    height, normal = render(StampSpec(manufacturer="TESTCO"), size=64)
    assert (height.mode, normal.mode) == ("L", "RGB")

    encoded = run(PROBE, [(64, 64, 1, 0), (64, 64, 3, 0)])
    modes = [PIL.open(io.BytesIO(base64.b64decode(b))).mode for b in encoded]
    assert modes == [height.mode, normal.mode]


def test_an_unsupported_channel_count_is_refused():
    probe = """
    import { encodePng } from './png.js';
    const out = [];
    for (const channels of [0, 2, 4]) {
      try { await encodePng(2, 2, new Uint8Array(2 * 2 * channels), channels); out.push(false); }
      catch { out.push(true); }
    }
    console.log(JSON.stringify(out));
    """
    assert run(probe) == [True, True, True]
