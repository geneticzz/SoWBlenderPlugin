"""Poses: a clip's tracks evaluated at a time and composed into global
transforms (game space, centimetres, quaternions x y z w).

A clip stores each bone's rotation and translation relative to its parent,
as absolute values (not offsets from the bind pose); a .skel stores the bind
pose globally. A bone without a track keeps its bind pose relative to its
parent, as the engine's bind fallback does (specification section 7).
"""
import bisect
import math

from sowkit import anix

IDENTITY = (0.0, 0.0, 0.0, 1.0)
ORIGIN = (0.0, 0.0, 0.0)


def multiply(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def inverse(q):
    return (-q[0], -q[1], -q[2], q[3])


def rotate(q, v):
    x, y, z, _ = multiply(multiply(q, (v[0], v[1], v[2], 0.0)), inverse(q))
    return (x, y, z)


def _nlerp(a, b, f):
    if sum(x * y for x, y in zip(a, b)) < 0:
        b = tuple(-x for x in b)
    q = tuple(x + (y - x) * f for x, y in zip(a, b))
    n = math.sqrt(sum(x * x for x in q))
    return tuple(x / n for x in q)


def sample(keys, tick):
    """A track's value at a tick: clamped at its ends, linear between keys (nlerp for rotations)."""
    ticks = [t for t, _ in keys]
    i = bisect.bisect_right(ticks, tick)
    if i == 0:
        return keys[0][1]
    if i == len(keys):
        return keys[-1][1]
    (t0, a), (t1, b) = keys[i - 1], keys[i]
    f = (tick - t0) / (t1 - t0)
    if len(a) == 4:
        return _nlerp(a, b, f)
    return tuple(x + (y - x) * f for x, y in zip(a, b))


class Rig:
    """A skeleton's hierarchy and its bind pose relative to each parent."""

    def __init__(self, skeleton):
        self.bones = skeleton.bones
        self.bind_local = []
        for bone in self.bones:
            if bone.parent < 0:
                self.bind_local.append((bone.rotation, bone.translation))
                continue
            parent = self.bones[bone.parent]
            back = inverse(parent.rotation)
            offset = tuple(x - y for x, y in zip(bone.translation, parent.translation))
            self.bind_local.append((multiply(back, bone.rotation), rotate(back, offset)))

    def globals(self, local):
        """name -> (rotation, translation) relative to the parent (either may be None) -> global."""
        out = []
        for i, bone in enumerate(self.bones):
            rotation, translation = self.bind_local[i]
            given = local.get(bone.name)
            if given is not None:
                rotation = given[0] if given[0] is not None else rotation
                translation = given[1] if given[1] is not None else translation
            pr, pt = out[bone.parent] if bone.parent >= 0 else (IDENTITY, ORIGIN)
            out.append((multiply(pr, rotation), tuple(x + y for x, y in zip(pt, rotate(pr, translation)))))
        return {bone.name: transform for bone, transform in zip(self.bones, out)}


def tracks(library, clip, skeleton):
    """A clip's keys by bone name: name -> (rotation keys or None, translation keys or None)."""
    animation = anix.decode(library, clip)
    names = {anix.name_hash(bone.name): bone.name for bone in skeleton.bones}
    out = {}
    for table, slot in ((animation.rotations, 0), (animation.positions, 1)):
        for channel, keys in table.items():
            name = names.get(library.channels[channel][1])
            if name is not None:
                entry = out.setdefault(name, [None, None])
                entry[slot] = keys
    return out


def at(tracks_, tick):
    """Every track's value at a tick, for Rig.globals."""
    return {name: tuple(sample(keys, tick) if keys else None for keys in pair) for name, pair in tracks_.items()}
