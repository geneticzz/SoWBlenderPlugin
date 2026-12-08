"""Self-check of sowkit.bc and sowkit.tex.
usage: test_tex.py [game folder]  (or SOW_GAME; the game folder is only read)"""
import os
import struct
import sys

import numpy as np

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
from sowkit import archive, bc, game, tex  # noqa: E402

BC1, BC3, BGRA8 = 71, 77, 87

# Known blocks decode exactly: the all-red DXT1 block, and a BC3 block with an 8-step alpha ramp.
red = struct.pack("<HHI", 0xF800, 0xF800, 0)
assert (bc.decode(BC1, red, 4, 4) == [255, 0, 0, 255]).all()
indices = sum(i % 8 << 3 * i for i in range(16))  # pixel i uses alpha index i % 8
alpha_block = bytes([255, 0]) + indices.to_bytes(6, "little") + struct.pack("<HHI", 0x07E0, 0x07E0, 0)
alpha = bc.decode(BC3, alpha_block, 4, 4)[..., 3].reshape(16)
want = [255, 0] + [round(((7 - i) * 255) / 7) for i in range(1, 7)]
assert all(abs(int(a) - want[i % 8]) <= 1 for i, a in enumerate(alpha)), (alpha, want)
assert (bc.decode(BC3, alpha_block, 4, 4)[..., :3] == [0, 255, 0]).all()

# Round trips stay within what the formats can hold (5:6:5 colour, 8 alpha steps per block).
rng = np.random.default_rng(1)
solid = np.zeros((8, 16, 4), np.uint8)
for i, colour in enumerate([(200, 30, 40), (10, 220, 90), (60, 60, 250), (255, 255, 255)] * 2):
    by, bx = divmod(i, 4)
    solid[by * 4:by * 4 + 4, bx * 4:bx * 4 + 4] = colour + (255,)
for fmt in (BC1, BC3):
    back = bc.decode(fmt, bc.encode(fmt, solid), 16, 8)
    assert np.abs(back.astype(int) - solid).max() <= 8, (fmt, np.abs(back.astype(int) - solid).max())
ramp = np.zeros((64, 64, 4), np.uint8)
ramp[..., 0] = np.arange(64)[None, :] * 4
ramp[..., 1] = 255 - np.arange(64)[:, None] * 4
ramp[..., 2] = 90
ramp[..., 3] = np.arange(64)[None, :] * 4
for fmt in (BC1, BC3):
    back = bc.decode(fmt, bc.encode(fmt, ramp), 64, 64).astype(int)
    error = np.abs(back[..., :3] - ramp[..., :3]).mean()
    assert error < 3, (fmt, error)
assert np.abs(bc.decode(BC3, bc.encode(BC3, ramp), 64, 64)[..., 3].astype(int) - ramp[..., 3]).max() <= 3
noise = rng.integers(0, 256, (32, 32, 4), dtype=np.uint8)
assert bc.decode(BGRA8, bc.encode(BGRA8, noise), 32, 32).tobytes() == noise.tobytes()
assert len(bc.encode(BC1, noise)) == bc.level_size(BC1, 32, 32) == 512
assert bc.level_size(BC3, 2, 1) == 16 and bc.level_size(BGRA8, 2, 1) == 8

# Mip levels: 2x2 averages down to 1x1.
levels = bc.mips(ramp)
assert [lv.shape[:2] for lv in levels] == [(64 >> i, 64 >> i) for i in range(7)]
assert levels[1][0, 0, 0] == round(ramp[0:2, 0:2, 0].mean())
assert [lv.shape[:2] for lv in bc.mips(np.zeros((8, 2, 4), np.uint8))] == [(8, 2), (4, 1), (2, 1), (1, 1)]


def dds_tex(fmt_fourcc, width, height, mips, payload):
    """A TEXR file like the game's: header, path, the full texture's description, then a DDS file."""
    path = b"characters\\x\\y_d.tex"
    head = b"TEXR" + struct.pack("<I", 8) + bytes([3, 3, 0, 4, 1, 0, 0, 0]) + struct.pack("<H", len(path)) + path
    head += bytes([3]) + struct.pack("<HHH", width, height, 1) + bytes([mips, 1]) + struct.pack("<I", BC1) + bytes(10)
    dds = b"DDS " + struct.pack("<7I", 124, 0xA1007, height, width, 0, 0, mips) + bytes(44)
    dds += struct.pack("<II4s5I", 32, 4, fmt_fourcc, 0, 0, 0, 0, 0) + struct.pack("<5I", 0x401008, 0, 0, 0, 0)
    return head + dds + payload


sizes = [bc.level_size(BC1, 8 >> i, 8 >> i) for i in range(4)]  # 8x8 down to 1x1
payload = (bytes(range(256)) * 2)[:sum(sizes)]
data = dds_tex(b"DXT1", 8, 8, 4, payload)
t = tex.read(data)
assert (t.fmt, t.width, t.height) == (BC1, 8, 8) and [len(lv) for lv in t.levels] == sizes
assert tex.write(t) == data  # unchanged levels give the same file
t.levels[0] = red * 4
assert tex.write(t)[:len(data) - len(payload)] == data[:len(data) - len(payload)]  # header kept as is
for bad, why in ((data[:-1], "level sizes"), (b"TEXX" + data[4:], "TEXR")):
    try:
        tex.read(bad)
    except ValueError as error:
        assert why in str(error), (why, error)
    else:
        raise AssertionError("accepted a damaged texture: " + why)
t.levels[1] = b"short"
try:
    tex.write(t)
except ValueError:
    pass
else:
    raise AssertionError("wrote a level of the wrong size")

# A .tex0/.texuhd belongs to a .tex only as the same image, a power of two larger, in the same format.
base = tex.Texture(b"", BC1, 512, 1024, [])
assert tex.consistent(base, tex.Texture(b"", BC1, 1024, 2048, []))
assert tex.consistent(base, tex.Texture(b"", BC1, 2048, 4096, []))
assert not tex.consistent(base, tex.Texture(b"", BC1, 1024, 1024, []))  # another aspect: a stale file
assert not tex.consistent(base, tex.Texture(b"", BC1, 1536, 3072, []))  # not a power of two
assert not tex.consistent(base, tex.Texture(b"", BC3, 1024, 2048, []))  # another format
assert not tex.consistent(base, tex.Texture(b"", BC1, 512, 1024, []))  # not larger

# The game's textures, when the game folder is given.
folder = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SOW_GAME", "")
if folder and os.path.isfile(os.path.join(folder, "x64", "default.archcfg")):
    g = game.Game(folder, mod=False)
    textures = sorted(p for p in g.files if p.endswith(".tex"))
    read = 0
    for path in textures[::15]:
        try:
            t = tex.read(g.read(path))
        except tex.Unsupported:
            continue
        read += 1
    sword = "characters\\modelweapons\\player\\1h_sword\\rangersword\\player_rangerswordt1_d"

    def from_archive(name, path):
        holder = next(a for a in g.archives if os.path.basename(a).lower() == name.lower())
        return archive.read(holder, next(e for e in archive.entries(holder) if e.path.lower() == path), g.oodle)

    # The .tex that wins (Patch_DLC3_LC) is the image of Patch_01's .tex0 (mean difference 2.2, mip blur);
    # the .tex0 that wins (HighMip) is another image (19.5), so the decoders are checked on the first pair.
    low, high = tex.read(g.read(sword + ".tex")), tex.read(from_archive("Patch_01_LC.Arch06", sword + ".tex0"))
    assert (low.width, low.height, high.width, high.height) == (512, 1024, 1024, 2048)
    small = bc.decode(BC1, low.levels[0], 512, 1024).astype(float)
    big = bc.decode(BC1, high.levels[0], 1024, 2048).astype(float)
    shrunk = big.reshape(1024, 2, 512, 2, 4).mean(axis=(1, 3))
    assert np.abs(small - shrunk)[..., :3].mean() < 6, np.abs(small - shrunk)[..., :3].mean()  # same image
    again = bc.decode(BC1, bc.encode(BC1, small.astype(np.uint8)), 512, 1024).astype(float)
    assert np.abs(again - small)[..., :3].mean() < 3, np.abs(again - small)[..., :3].mean()
    assert tex.consistent(low, high)
    stale = g.find(r"\\player_rhovanionswordt3_d\.tex0?$")
    stale_low, stale_high = (tex.read(g.read(p)) for p in sorted(stale))
    assert not tex.consistent(stale_low, stale_high), (stale_low.width, stale_low.height, stale_high.width)
    print("bc.py, tex.py: ok (with the game: %d textures split into levels, sword checked)" % read)
else:
    print("bc.py, tex.py: ok (no game folder given, skipped the game's textures)")
