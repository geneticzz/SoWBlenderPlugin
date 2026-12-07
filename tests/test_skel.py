"""Self-check of sowkit.skel. usage: test_skel.py [folder with extracted .skel files]"""
import os
import struct
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
from sowkit import skel  # noqa: E402


def build(bones, libraries, tables=1):
    """A SKEL 17 file: bones are (name, children, translation, rotation) in depth-first order."""
    strings = b"\0"
    offsets = {}
    for name in [b[0] for b in bones] + libraries:
        offsets[name] = len(strings)
        strings += name.encode() + b"\0"
    header = struct.pack("<4s17I6f", b"SKEL", 17, 64, len(strings), 0, len(bones), 0, len(libraries), tables,
                         0, len(bones), *([0] * 7), -40, -104, -40, 40, 104, 40)
    table = b"".join(struct.pack("<I", 1) + bytes(14) for _ in range(tables))
    records = b"".join(struct.pack("<IB3f4fI", offsets[name], 1, *t, *r, children)
                       for name, children, t, r in bones)
    return header + table + struct.pack("<I", 0xDCDCFF00) + strings + records + b"rest"


identity = (0.0, 0.0, 0.0, 1.0)
data = build([("Null", 2, (0, 0, 0), identity), ("Pelvis", 1, (0, 95.5, 0), (0, 0.7071068, 0, 0.7071068)),
              ("Spine", 0, (0, 10, 0), identity), ("Hand", 0, (30, 0, 0), identity)],
             ["characters\\a\\x.anix", "characters\\b\\y.anix"])
s = skel.read(data)
assert [b.name for b in s.bones] == ["Null", "Pelvis", "Spine", "Hand"]
assert [b.parent for b in s.bones] == [-1, 0, 1, 0]
assert s.bones[1].translation == (0.0, 95.5, 0.0)
assert abs(s.bones[1].rotation[1] - 0.7071068) < 1e-6 and s.bones[1].active
assert s.libraries == ["characters\\a\\x.anix", "characters\\b\\y.anix"]
assert s.index("Spine") == 2

# Damaged files are refused with a reason, never read past their end.
for bad, why in ((data[:50], "truncated"), (b"SKEL" + struct.pack("<I", 16) + data[8:], "version"),
                 (build([("Null", 2, (0, 0, 0), identity), ("Pelvis", 0, (0, 0, 0), identity)], []), "children")):
    try:
        skel.read(bad)
    except ValueError as error:
        assert why in str(error), (why, error)
    else:
        raise AssertionError("accepted a damaged file: " + why)

# The game's own skeletons, when they are extracted (not part of the repo).
folder = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "..", "..", "..", "..", ".tmp", "sow_assets")
player = os.path.join(folder, "player_base.skel")
if os.path.exists(player):
    talion = skel.read(open(player, "rb").read())
    assert len(talion.bones) == 128 and [b.name for b in talion.bones[:3]] == ["Null", "pNull", "Pelvis"]
    assert len(talion.libraries) == 2768, len(talion.libraries)
    assert "characters\\animationcharacters\\player\\pl_goldenpath\\pl_mounted_carnun.anix" in talion.libraries
    body = skel.read(open(os.path.join(folder, "player_body_talion.skel"), "rb").read())
    assert [b.name for b in body.bones] == [b.name for b in talion.bones]
    orc = skel.read(open(os.path.join(folder, "orc_base.skel"), "rb").read())
    assert len(orc.bones) == 100 and len(orc.libraries) == 3363
    print("skel.py: ok (with the game's skeletons)")
else:
    print("skel.py: ok (game skeletons not extracted, skipped those checks)")
