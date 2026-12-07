"""Self-check of sowkit.archive and sowkit.game.
usage: test_archive.py [game folder]  (or the SOW_GAME environment variable)"""
import os
import struct
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
from sowkit import archive, game, skel  # noqa: E402

NONE = 0xFFFFFFFF


def ltar(files):
    """An LTAR v4 archive laid out like the game's; files are (path, stored bytes, raw size). Each folder's
    files follow each other in the file table, folders in the order they first appear."""
    folders = []
    for path, _, _ in files:
        if path.rpartition("\\")[0] not in folders:
            folders.append(path.rpartition("\\")[0])
    ordered = [f for folder in folders for f in files if f[0].rpartition("\\")[0] == folder]
    names, offsets = b"\0", {"": 0}  # the root folder's empty name sits at 0, as in the game's archives
    for text in folders + [f[0].rpartition("\\")[2] for f in ordered]:
        if text not in offsets:
            offsets[text] = len(names)
            names += text.encode() + b"\0"
    counts = [sum(1 for f in ordered if f[0].rpartition("\\")[0] == folder) for folder in folders]
    folder_table = b"".join(struct.pack("<4I", offsets[folder], NONE, NONE, count)
                            for folder, count in zip(folders, counts))
    start = 48 + len(names) + 30 * len(ordered) + len(folder_table)
    table, data = b"", b""
    for path, stored, size in ordered:
        table += struct.pack("<IQQQBB", offsets[path.rpartition("\\")[2]], start + len(data), len(stored), size, 1, 9)
        data += stored
    header = struct.pack("<4s5I", b"LTAR", 4, len(names), len(folders), len(ordered), 1) + bytes(24)
    return header + names + table + folder_table + data


# A file stored in chunks {u32 stored, u32 raw}; a chunk that did not shrink is kept as is, and chunk
# headers start 4-aligned with filler between.
chunked = struct.pack("<II", 5, 5) + b"hello" + b"XXX" + struct.pack("<II", 4, 4) + b"test"

with tempfile.TemporaryDirectory() as root:
    os.makedirs(os.path.join(root, "x64"))
    with open(os.path.join(root, "A.Arch06"), "wb") as f:
        f.write(ltar([("characters\\x\\x.skel", b"old", 3), ("anims\\only_a.anix", b"anim", 4),
                      ("two.tex", chunked, 9), ("anims\\b\\x.skel", b"other", 5)]))
    with open(os.path.join(root, "B.Arch06"), "wb") as f:
        f.write(ltar([("CHARACTERS\\X\\X.skel", b"newer", 5)]))
    with open(os.path.join(root, "x64", "default.archcfg"), "w") as f:
        f.write("..\\Game\n\n; file search order is from the bottom up\n..\\A.Arch06\n..\\B.Arch06\n"
                "..\\Missing.Arch06\nB.Arch06\n")

    a = archive.entries(os.path.join(root, "A.Arch06"))
    assert [e.path for e in a] == ["characters\\x\\x.skel", "anims\\only_a.anix", "two.tex", "anims\\b\\x.skel"], a
    assert [e.name for e in a] == ["x.skel", "only_a.anix", "two.tex", "x.skel"] and a[2].size == 9, a
    assert archive.read(os.path.join(root, "A.Arch06"), a[2]) == b"hellotest"

    g = game.Game(root)
    assert [os.path.basename(p) for p in g.archives] == ["A.Arch06", "B.Arch06"], g.archives  # missing skipped
    assert g.read("characters\\x\\x.skel") == b"newer"  # the last archive listed wins, case does not matter
    assert os.path.basename(g.where("Characters\\X\\x.SKEL")) == "B.Arch06"
    assert g.read("anims\\b\\x.skel") == b"other"  # same base name in another folder is another file
    assert g.read("two.tex") == b"hellotest"
    assert g.find(r"\.anix$") == ["anims\\only_a.anix"]
    assert g.find("SKEL") == ["anims\\b\\x.skel", "CHARACTERS\\X\\X.skel"], g.find("SKEL")
    try:
        g.read("x.skel")
    except KeyError:
        pass
    else:
        raise AssertionError("found a file by its base name alone")

    for bad, why in ((b"NOPE" + bytes(60), "LTAR"), (None, "folder")):
        if bad is None:  # the folders claim one file more than the table holds
            bad = bytearray(ltar([("one.tex", b"1", 1)]))
            names_size = struct.unpack_from("<I", bad, 8)[0]
            struct.pack_into("<I", bad, 48 + names_size + 30 + 12, 2)
        with open(os.path.join(root, "bad.Arch06"), "wb") as f:
            f.write(bad)
        try:
            archive.entries(os.path.join(root, "bad.Arch06"))
        except ValueError as error:
            assert why in str(error), (why, error)
        else:
            raise AssertionError("accepted a damaged archive: " + why)

# The game itself, when its folder is given (nothing in it is written).
folder = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SOW_GAME", "")
if folder and os.path.isfile(os.path.join(folder, "x64", "default.archcfg")):
    g = game.Game(folder)
    assert len(g.files) > 400000, len(g.files)
    player = "characters\\modelcharacters\\player\\base\\player_base.skel"
    holders = [p for p in g.archives if any(e.path.lower() == player for e in archive.entries(p))]
    assert g.where(player) == holders[-1], (g.where(player), holders)
    talion = skel.read(g.read(player))
    assert len(talion.bones) == 128 and len(talion.libraries) == 2768
    sword = g.find(r"\\player_rangerswordt1_d\.tex$")
    assert len(sword) == 1 and g.read(sword[0])[:4] == b"TEXR", sword
    print("archive.py, game.py: ok (with the game, %d files in %d archives)" % (len(g.files), len(g.archives)))
else:
    print("archive.py, game.py: ok (no game folder given, skipped those checks)")
