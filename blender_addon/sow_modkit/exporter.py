"""Blender armature animation out to the game's clips and libraries.

Each frame's evaluated pose (constraints and IK included) in world space is
turned back into the game's space and made relative to the parents of the
game skeleton. Bones the armature lacks keep their bind pose. Events are the
action's pose markers; markers that came from an import get their full text
back from the action's "sow_events".
"""
import json
import math

import bpy
from mathutils import Matrix

from sowkit import anix, pose, skel

from . import rigbones

AXES = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))
CM = 0.01


def to_game(matrix):
    location, rotation, _ = matrix.decompose()
    r = (AXES.transposed() @ rotation.to_matrix() @ AXES).to_quaternion()
    t = AXES.transposed() @ location / CM
    return (r.x, r.y, r.z, r.w), (t.x, t.y, t.z)


def tick_of(frame):
    return math.floor(frame * 100 / 3)


def _same_rotation(a, b, tolerance):
    return min(max(abs(x - y) for x, y in zip(a, b)), max(abs(x + y) for x, y in zip(a, b))) <= tolerance


def events_of(action, start_frame):
    full = [tuple(e) for e in json.loads(action.get("sow_events", "[]"))]
    out = []
    for marker in sorted(action.pose_markers, key=lambda m: m.frame):
        tick = tick_of(marker.frame - start_frame)
        text = next((t for k, t in full if k == tick and t.startswith(marker.name)), marker.name)
        out.append((tick, text))
    return out


def export_clip(armature, skeleton, name, start_frame, end_frame):
    """The armature's animation from start_frame to end_frame as a clip for `skeleton`."""
    scene = bpy.context.scene
    rig = pose.Rig(skeleton)
    rig_bone = rigbones.game_names(armature, skeleton)
    present = set(rig_bone)
    rotations = {b.name: [] for b in skeleton.bones if b.name in present}
    positions = {b.name: [] for b in skeleton.bones if b.name in present}
    previous_frame = scene.frame_current
    for frame in range(start_frame, end_frame + 1):
        scene.frame_set(frame)
        tick = tick_of(frame - start_frame)
        world = {}
        for i, bone in enumerate(skeleton.bones):
            if bone.name in present:
                world[bone.name] = to_game(armature.matrix_world @ armature.pose.bones[rig_bone[bone.name]].matrix)
            else:
                pr, pt = world[skeleton.bones[bone.parent].name] if bone.parent >= 0 else (pose.IDENTITY, pose.ORIGIN)
                lr, lt = rig.bind_local[i]
                world[bone.name] = (pose.multiply(pr, lr), tuple(a + b for a, b in zip(pt, pose.rotate(pr, lt))))
            if bone.name not in present:
                continue
            gr, gt = world[bone.name]
            if bone.parent >= 0:
                pr, pt = world[skeleton.bones[bone.parent].name]
                back = pose.inverse(pr)
                lr = pose.multiply(back, gr)
                lt = pose.rotate(back, tuple(a - b for a, b in zip(gt, pt)))
            else:
                lr, lt = gr, gt
            rotations[bone.name].append((tick, lr))
            positions[bone.name].append((tick, lt))
    scene.frame_set(previous_frame)
    # Tracks that never leave the bind pose are left out, the game falls back to it.
    for i, bone in enumerate(skeleton.bones):
        rest_r, rest_t = rig.bind_local[i]
        if bone.name in rotations and all(_same_rotation(q, rest_r, 1e-4) for _, q in rotations[bone.name]):
            del rotations[bone.name]
        if bone.name in positions and all(max(abs(a - b) for a, b in zip(v, rest_t)) < 5e-3
                                          for _, v in positions[bone.name]):
            del positions[bone.name]
    action = armature.animation_data.action if armature.animation_data else None
    events = events_of(action, start_frame) if action else []
    return anix.NewClip(name, tick_of(end_frame - start_frame), rotations, positions, events)


def write_library(file_path, library_path, skeleton_path, clips):
    """Write `clips` as a library the game knows as `library_path`; returns its size in bytes."""
    skeleton = skel.read(open(skeleton_path, "rb").read())
    data = anix.write(library_path, skeleton, clips)
    with open(file_path, "wb") as out:
        out.write(data)
    return len(data)
