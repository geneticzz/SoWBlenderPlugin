"""Self-check of sowkit.archive and sowkit.game.
usage: test_archive.py [game folder]  (or the SOW_GAME environment variable)"""
import os
import struct
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
from sowkit import archive, game, skel  # noqa: E402


def ltar(files):
    """An LTAR v4 archive; files are (name, stored bytes, raw size) as the table records them."""
    names = b"".join(name.encode() + b"\0" for name, _, _ in files)
    start = 48 + len(names) + 30 * len(files)
    table, data, name_offset = b"", b"", 0
    for name, stored, size in files:
        table += struct.pack("<IQQQBB", name_offset, start + len(data), len(stored), size, 1, 9)
        name_offset += len(name) + 1
        data += stored
    return struct.pack("<4s5I", b"LTAR", 4, len(names), 0, len(files), 1) + bytes(24) + names + table + data


# A file stored in chunks {u32 stored, u32 raw}; a chunk that did not shrink is kept as is, and chunk
# headers start 4-aligned with filler between.
chunked = struct.pack("<II", 5, 5) + b"hello" + b"XXX" + struct.pack("<II", 4, 4) + b"test"

with tempfile.TemporaryDirectory() as root:
    os.makedirs(os.path.join(root, "x64"))
    with open(os.path.join(root, "A.Arch06"), "wb") as f:
        f.write(ltar([("x.skel", b"old", 3), ("only_a.anix", b"anim", 4), ("two.tex", chunked, 9)]))
    with open(os.path.join(root, "B.Arch06"), "wb") as f:
        f.write(ltar([("X.skel", b"newer", 5)]))
    with open(os.path.join(root, "x64", "default.archcfg"), "w") as f:
        f.write("..\\Game\n\n; file search order is from the bottom up\n..\\A.Arch06\n..\\B.Arch06\n"
                "..\\Missing.Arch06\nB.Arch06\n")

    a = archive.entries(os.path.join(root, "A.Arch06"))
    assert [e.name for e in a] == ["x.skel", "only_a.anix", "two.tex"] and a[2].size == 9, a
    assert archive.read(os.path.join(root, "A.Arch06"), a[2]) == b"hellotest"

    g = game.Game(root)
    assert [os.path.basename(p) for p in g.archives] == ["A.Arch06", "B.Arch06"], g.archives  # missing skipped
    assert g.read("x.skel") == b"newer" and os.path.basename(g.where("X.SKEL")) == "B.Arch06"  # last listed wins
    assert g.read("two.tex") == b"hellotest"
    assert g.find(r"\.anix$") == ["only_a.anix"] and g.find("SKEL") == ["X.skel"]
    try:
        g.read("nothing.mesh")
    except KeyError:
        pass
    else:
        raise AssertionError("read a file that is not in any archive")

    with open(os.path.join(root, "bad.Arch06"), "wb") as f:
        f.write(b"NOPE" + bytes(60))
    try:
        archive.entries(os.path.join(root, "bad.Arch06"))
    except ValueError as error:
        assert "LTAR" in str(error)
    else:
        raise AssertionError("accepted a file that is not an archive")

# The game itself, when its folder is given (nothing in it is written).
folder = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SOW_GAME", "")
if folder and os.path.isfile(os.path.join(folder, "x64", "default.archcfg")):
    g = game.Game(folder)
    assert len(g.files) > 80000, len(g.files)
    holders = [p for p in g.archives if any(e.name.lower() == "player_base.skel" for e in archive.entries(p))]
    assert g.where("player_base.skel") == holders[-1], (g.where("player_base.skel"), holders)
    talion = skel.read(g.read("player_base.skel"))
    assert len(talion.bones) == 128 and len(talion.libraries) == 2768
    assert g.read("player_rangerswordt1_d.tex")[:4] == b"TEXR"
    print("archive.py, game.py: ok (with the game, %d files in %d archives)" % (len(g.files), len(g.archives)))
else:
    print("archive.py, game.py: ok (no game folder given, skipped those checks)")
