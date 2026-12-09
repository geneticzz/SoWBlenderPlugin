"""Game clips onto Blender armatures.

The armatures are the ones Monstey Mesh Publisher imports (rest pose
C * M * inverse(C), C = (x, -z, y) / 100). Each 30 fps frame of the clip
becomes a keyframe; rigbones.py says which rig bone is which game bone.
"""
import json
import math

import bpy
from mathutils import Matrix, Quaternion, Vector

from sowkit import anix, pose, skel

from . import rigbones

AXES = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))  # game (Y up) -> Blender (Z up)
CM = 0.01
MARKER_NAME = 63  # Blender's marker names are short; the full text stays in the action


def to_blender(rotation, translation):
    q = Quaternion((rotation[3], rotation[0], rotation[1], rotation[2]))
    r = AXES @ q.to_matrix() @ AXES.transposed()
    return Matrix.Translation(AXES @ Vector(translation) * CM) @ r.to_4x4()


def frame_ticks(duration):
    """The clip's 30 fps grid (specification section 6)."""
    return [math.floor(k * 100 / 3) for k in range(round(duration * 0.03) + 1)]


def import_clip(armature, skeleton_path, library_path, clip_name, start_frame=0):
    skeleton = skel.read(open(skeleton_path, "rb").read())
    library = anix.read(open(library_path, "rb").read())
    clip = library.clip(clip_name)
    if clip is None:
        raise ValueError("%s is not in %s" % (clip_name, library.path))
    rig = pose.Rig(skeleton)
    tracks = pose.tracks(library, clip, skeleton)
    events = anix.decode(library, clip).events

    action = bpy.data.actions.new(clip.name)
    armature.animation_data_create().action = action
    game_of = {rig_name: name for name, rig_name in rigbones.game_names(armature, skeleton).items()}
    bones = [b for b in armature.pose.bones if b.name in game_of]
    for b in bones:
        if b.parent and b.parent.name not in game_of:
            raise ValueError("%s hangs on %s, which is not a bone of the skeleton" % (b.name, b.parent.name))
    rest = {b.name: b.bone.matrix_local for b in bones}
    rest_relative = {b.name: (rest[b.parent.name].inverted() @ rest[b.name] if b.parent else rest[b.name])
                     for b in bones}
    for b in bones:
        b.rotation_mode = "QUATERNION"
    previous = {}
    ticks = frame_ticks(clip.duration)
    for k, tick in enumerate(ticks):
        world = {name: to_blender(*transform) for name, transform in rig.globals(pose.at(tracks, tick)).items()}
        for b in bones:
            mine = world[game_of[b.name]]
            relative = world[game_of[b.parent.name]].inverted() @ mine if b.parent else mine
            location, rotation, _ = (rest_relative[b.name].inverted() @ relative).decompose()
            if b.name in previous and previous[b.name].dot(rotation) < 0:
                rotation.negate()  # keep keys continuous, Blender interpolates componentwise
            previous[b.name] = rotation
            b.location, b.rotation_quaternion = location, rotation
            b.keyframe_insert("location", frame=start_frame + k)
            b.keyframe_insert("rotation_quaternion", frame=start_frame + k)

    action["sow_clip"] = clip.name
    action["sow_library"] = library.path
    action["sow_duration_ms"] = clip.duration
    action["sow_events"] = json.dumps(events)
    for tick, text in events:
        marker = action.pose_markers.new(text[:MARKER_NAME])
        marker.frame = start_frame + round(tick * 0.03)
    return dict(clip=clip.name, frames=len(ticks), bones=len(bones), events=len(events),
                missing=sorted(set(tracks) - set(game_of.values())))
