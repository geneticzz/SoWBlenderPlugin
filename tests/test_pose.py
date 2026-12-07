"""Self-check of sowkit.pose. usage: test_pose.py [folder with extracted .skel and .anix files]"""
import math
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
from sowkit import anix, pose, skel  # noqa: E402


def close(a, b, tolerance=1e-6):
    return all(abs(x - y) <= tolerance for x, y in zip(a, b))


def same_rotation(a, b, tolerance=1e-6):
    return close(a, b, tolerance) or close(a, tuple(-x for x in b), tolerance)


half = math.sqrt(0.5)
yaw90 = (0.0, half, 0.0, half)  # 90 degrees about Y (up)

# Evaluating keys: clamped at the ends, linear for positions, nlerp along
# the shorter way for rotations (the engine flips the upper key, 5.3).
positions = [(0, (0.0, 0.0, 0.0)), (100, (10.0, 20.0, -4.0))]
assert close(pose.sample(positions, 50), (5.0, 10.0, -2.0))
assert close(pose.sample(positions, -5), (0.0, 0.0, 0.0)) and close(pose.sample(positions, 500), (10.0, 20.0, -4.0))
rotations = [(0, (0.0, 0.0, 0.0, 1.0)), (100, (0.0, -half, 0.0, -half))]  # yaw90, stored negated
assert same_rotation(pose.sample(rotations, 50), (0.0, math.sin(math.pi / 8), 0.0, math.cos(math.pi / 8)), 1e-6)

# Composing: a child's global transform is its parent's times its local one.
assert same_rotation(pose.multiply(yaw90, yaw90), (0.0, 1.0, 0.0, 0.0))
assert close(pose.rotate(yaw90, (1.0, 0.0, 0.0)), (0.0, 0.0, -1.0))
bones = [skel.Bone("Null", -1, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), True),
         skel.Bone("Arm", 0, (0.0, 100.0, 0.0), (0.0, 0.0, 0.0, 1.0), True),
         skel.Bone("Hand", 1, (50.0, 100.0, 0.0), (0.0, 0.0, 0.0, 1.0), True)]
rig = pose.Rig(skel.Skeleton(bones, []))
local = {"Null": ((0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 30.0)), "Arm": (yaw90, (0.0, 100.0, 0.0))}
glob = rig.globals(local)  # Hand has no track: it keeps its bind offset from Arm
assert close(glob["Null"][1], (0.0, 0.0, 30.0)) and same_rotation(glob["Arm"][0], yaw90)
assert close(glob["Arm"][1], (0.0, 100.0, 30.0))
assert close(glob["Hand"][1], (0.0, 100.0, -20.0), 1e-5) and same_rotation(glob["Hand"][0], yaw90)
bind = rig.globals({})
assert all(close(bind[b.name][1], b.translation, 1e-5) for b in bones)

# The game's files: every library's bind clip, composed, is the skeleton's bind pose.
folder = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "..", "..", "..", "..", ".tmp", "sow_assets")
pairs = (("pl_sync_chordkill_front.anix", "player_base.skel"), ("orc_sync_chordkill.anix", "orc_base.skel"))
if all(os.path.exists(os.path.join(folder, n)) for pair in pairs for n in pair):
    for library_name, skeleton_name in pairs:
        library = anix.read(open(os.path.join(folder, library_name), "rb").read())
        skeleton = skel.read(open(os.path.join(folder, skeleton_name), "rb").read())
        rig = pose.Rig(skeleton)
        tracks = pose.tracks(library, library.clip("bind"), skeleton)
        glob = rig.globals(pose.at(tracks, 0))
        for bone in skeleton.bones:
            assert same_rotation(glob[bone.name][0], bone.rotation, 2e-3), bone.name
            assert close(glob[bone.name][1], bone.translation, 0.1), bone.name
    print("pose.py: ok (bind clips match the skeletons)")
else:
    print("pose.py: ok (game files not extracted, skipped those checks)")
