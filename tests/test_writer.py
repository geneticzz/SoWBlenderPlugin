"""Self-check of sowkit.anix writing: what it writes reads back the same.
usage: test_writer.py [folder with extracted .skel and .anix files]"""
import math
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
from sowkit import anix, pose, skel  # noqa: E402


def close(a, b, tolerance):
    return all(abs(x - y) <= tolerance for x, y in zip(a, b))


def same_rotation(a, b, tolerance):
    return close(a, b, tolerance) or close(a, tuple(-x for x in b), tolerance)


def unit(*q):
    n = math.sqrt(sum(v * v for v in q))
    return tuple(v / n for v in q)


# Quaternions survive packing within the 13-bit step, whatever their sign.
samples = [unit(0.1, 0.2, 0.3, 0.9), unit(-0.7, 0.1, 0.0, 0.7), unit(0.5, 0.5, 0.5, 0.5), unit(0, 0, -1, 0),
           unit(0.6, -0.6, 0.3, -0.3), (0.0, 0.0, 0.0, 1.0), unit(1e-4, 0.7071, 0.7071, 1e-4)]
for q in samples:
    back = anix.decode_row(anix.encode_row([q]), 1)[0]
    assert same_rotation(back, q, 5e-4), (q, back)

# A clip long enough for two segments, events at its start, middle and end.
bones = [skel.Bone("Null", -1, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), True),
         skel.Bone("Pelvis", 0, (0.0, 95.0, 0.0), unit(0.5, -0.5, -0.5, 0.5), True),
         skel.Bone("Hand", 1, (40.0, 140.0, 5.0), unit(0.1, 0.2, 0.3, 0.9), True)]
skeleton = skel.Skeleton(bones, [])
duration = 6633  # 200 frames
grid = [math.floor(k * 100 / 3) for k in range(round(duration * 0.03) + 1)]
rotations = {"Pelvis": [(t, unit(math.sin(t / 900), 0.3, math.cos(t / 700), 1.0)) for t in grid],
             "Hand": [(t, unit(0.2, math.sin(t / 400), 0.1, 0.8)) for t in grid]}
positions = {"Null": [(t, (t / 100, 0.0, -t / 50)) for t in grid], "Pelvis": [(t, (0.0, -10 + t / 1000, 0.0)) for t in grid]}
events = [(0, "BGA;"), (1933, "APPLYDAMAGE; STOP_ALIGN;"), (1933, "MeleeFX ImpactSA;"), (duration, "EGA;")]
new = anix.NewClip("GEN_Test_Finisher", duration, rotations, positions, events)
path = "characters\\animationcharacters\\gen\\gen_test.anix"
data = anix.write(path, skeleton, [new], segment_frames=150)
library = anix.read(data)  # checks the header sizes and the footer totals
assert library.path == path and [c.name for c in library.clips] == ["bind", "GEN_Test_Finisher"]
clip = library.clip("GEN_Test_Finisher")
assert clip.duration == duration and len(clip.segments) == 2
assert all(a.last == b.first for a, b in zip(clip.segments, clip.segments[1:]))
assert all(s.length < 65536 and s.offset % 16 == 0 for s in clip.segments)
tracks = pose.tracks(library, clip, skeleton)
for name, keys in rotations.items():
    for tick, q in keys:
        assert same_rotation(pose.sample(tracks[name][0], tick), q, 5e-4), (name, tick)
for name, keys in positions.items():
    for tick, v in keys:
        assert close(pose.sample(tracks[name][1], tick), v, 1e-4), (name, tick)
assert anix.decode(library, clip).events == events
assert close(clip.root_end[:3], positions["Null"][-1][1], 1e-4)
assert [m & 0xFFFFFF for m in clip.footer.markers] == [0, 1933, 1933, duration]
bind = pose.Rig(skeleton).globals(pose.at(pose.tracks(library, library.clip("bind"), skeleton), 0))
# Globals carry the parents' 13-bit rotation steps over their lever arms (natives: 0.04 cm).
assert all(close(bind[b.name][1], b.translation, 0.05) and same_rotation(bind[b.name][0], b.rotation, 5e-4)
           for b in bones)


def channel_groups(library):
    """[(type hash, [bone hashes])] in file order."""
    groups = []
    for kind, bone in library.channels:
        if not groups or groups[-1][0] != kind:
            groups.append((kind, []))
        groups[-1][1].append(bone)
    return groups


def native_channel_table(library):
    """Every one of the game's 1,664 libraries: groups by ascending type hash (Pos, event, Rotation), bones
    ascending within a group, Pos and Rotation listing the same bones. Without that the game plays
    nothing of the library: both sides of an execution stood in the bind pose (user test 2026-12-08)."""
    groups = channel_groups(library)
    kinds = [kind for kind, _ in groups]
    by_kind = dict(groups)
    return (kinds == sorted(kinds) and len(set(kinds)) == len(kinds)
            and all(b == sorted(b) for b in by_kind.values())
            and by_kind.get(anix.POSITION) == by_kind.get(anix.ROTATION))


assert native_channel_table(library), channel_groups(library)
listed = set(dict(channel_groups(library))[anix.ROTATION])
assert listed == {anix.name_hash(b.name) for b in bones}  # Null and Pelvis move, Pelvis and Hand turn: all listed
bind_tracks = library.clip("bind").tracks
assert len(bind_tracks) == 2 * len(listed)  # like the natives' bind: every listed bone, position and rotation
# A whole body animated (130 bones, all moving) still fits: the segments get
# shorter to stay under 64 KiB instead of overflowing.
chain = [skel.Bone("B%d" % i, i - 1, (0.0, 10.0 * i, 0.0), (0.0, 0.0, 0.0, 1.0), True) for i in range(130)]
body = skel.Skeleton(chain, [])
moving = anix.NewClip("GEN_Whole_Body", duration,
                      {b.name: [(t, unit(0.1, math.sin(t / 300 + i), 0.2, 1.0)) for t in grid] for i, b in enumerate(chain)},
                      {b.name: [(t, (i, t / 100, 0.0)) for t in grid] for i, b in enumerate(chain)}, [])
whole = anix.read(anix.write(path, body, [moving]))
segments = whole.clip("GEN_Whole_Body").segments
assert len(segments) > 2 and all(s.length < 65536 for s in segments)
again = pose.tracks(whole, whole.clip("GEN_Whole_Body"), body)
assert all(same_rotation(pose.sample(again[b.name][0], t), q, 5e-4)
           for b in chain[::13] for t, q in moving.rotations[b.name][::17])

# A duration whose frame count rounds up (1017 ms = 30.51 frames) keeps its frames inside the clip.
odd = anix.read(anix.write(path, skeleton, [anix.NewClip("GEN_Odd", 1017, {"Hand": rotations["Hand"][:32]}, {}, [])]))
assert odd.clip("GEN_Odd").duration == 1017 and odd.clip("GEN_Odd").segments[-1].last == 1017

# Names longer than the descriptor holds are refused, not cut.
try:
    anix.write(path, skeleton, [anix.NewClip("N" * 48, 100, {}, {}, [])])
except ValueError as error:
    assert "47" in str(error)
else:
    raise AssertionError("accepted a clip name over 47 characters")



def same_clip(old_library, old_clip, new_library, new_clip, skeleton):
    """Every track at every 30 fps frame within the codec's precision, and the same events."""
    old = pose.tracks(old_library, old_clip, skeleton)
    new = pose.tracks(new_library, new_clip, skeleton)
    if set(old) != set(new):
        return False
    for tick in [math.floor(k * 100 / 3) for k in range(round(old_clip.duration * 0.03) + 1)]:
        for name, (rot, pos) in old.items():
            if rot and not same_rotation(pose.sample(new[name][0], tick), pose.sample(rot, tick), 1e-3):
                return False
            if pos and not close(pose.sample(new[name][1], tick), pose.sample(pos, tick), 1e-3):
                return False
    return anix.decode(old_library, old_clip).events == anix.decode(new_library, new_clip).events


# Extending a library: its own clips come back as they were, the new one is added under the library's path.
extra = anix.NewClip("GEN_Extra", 1000, {"Hand": [(0, unit(0.1, 0.2, 0.3, 0.9)), (1000, unit(0.3, 0.2, 0.1, 0.9))]},
                     {}, [(500, "APPLYDAMAGE;")])
extended = anix.read(anix.extend(data, skeleton, [extra]))
assert extended.path == path and [c.name for c in extended.clips] == ["bind", "GEN_Test_Finisher", "GEN_Extra"]
assert same_clip(library, library.clip("GEN_Test_Finisher"), extended, extended.clip("GEN_Test_Finisher"), skeleton)
assert anix.decode(extended, extended.clip("GEN_Extra")).events == [(500, "APPLYDAMAGE;")]
try:
    anix.extend(data, skeleton, [anix.NewClip("GEN_Test_Finisher", 100, {}, {}, [])])
except ValueError as error:
    assert "already" in str(error), error
else:
    raise AssertionError("added a clip whose name the library has already")

# A native clip written again reads back as the original.
folder = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "..", "..", "..", "..", ".tmp", "sow_assets")
names = ("player_base.skel", "pl_sync_chordkill_front.anix")
if all(os.path.exists(os.path.join(folder, n)) for n in names):
    talion = skel.read(open(os.path.join(folder, names[0]), "rb").read())
    native = anix.read(open(os.path.join(folder, names[1]), "rb").read())
    original = native.clip("PL_Bip_Sync_InstaKill_F_BellyStab")
    keys = pose.tracks(native, original, talion)
    copy = anix.NewClip("GEN_BellyStab_Copy", original.duration,
                        {n: k[0] for n, k in keys.items() if k[0]}, {n: k[1] for n, k in keys.items() if k[1]},
                        anix.decode(native, original).events)
    library = anix.read(anix.write(path, talion, [copy]))
    again = pose.tracks(library, library.clip("GEN_BellyStab_Copy"), talion)
    ticks = [math.floor(k * 100 / 3) for k in range(round(original.duration * 0.03) + 1)]
    for name, (rot, pos) in keys.items():
        for tick in ticks:
            if rot:
                assert same_rotation(pose.sample(again[name][0], tick), pose.sample(rot, tick), 1e-3), (name, tick)
            if pos:
                assert close(pose.sample(again[name][1], tick), pose.sample(pos, tick), 1e-3), (name, tick)
    assert anix.decode(library, library.clip("GEN_BellyStab_Copy")).events == anix.decode(native, original).events
    # Both BellyStab libraries extended: every clip they had comes back as it was.
    kept = 0
    for library_name, skeleton_name in (("pl_sync_chordkill_front.anix", "player_base.skel"),
                                        ("orc_sync_chordkill.anix", "orc_base.skel")):
        bones = skel.read(open(os.path.join(folder, skeleton_name), "rb").read())
        old = anix.read(open(os.path.join(folder, library_name), "rb").read())
        new = anix.read(anix.extend(old.data, bones, [anix.NewClip("GEN_Extra", 1000, {}, {}, [])]))
        assert new.path == old.path and [c.name for c in new.clips] == [c.name for c in old.clips] + ["GEN_Extra"]
        assert native_channel_table(new) and channel_groups(new) == channel_groups(old), library_name
        for clip in old.clips[1:]:
            assert same_clip(old, clip, new, new.clip(clip.name), bones), (library_name, clip.name)
            kept += 1
    print("writer: ok (BellyStab written again matches the original; %d clips kept when extending)" % kept)
else:
    print("writer: ok (game files not extracted, skipped the native round trip)")
