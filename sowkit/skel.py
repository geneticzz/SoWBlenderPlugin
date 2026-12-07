"""Shadow of War skeletons (.skel, SKEL 17): the bones, and the animation
libraries (.anix) the skeleton may play.

Layout: a 96-byte header of u32 fields ([3] string table size, [7] library
count, [8] table count, [10] bone count) and six floats (bounds), [8] tables
of {u32 n, n 14-byte records}, the marker 0xDCDCFF00, the string table (bone
names and library paths), then one 37-byte record per bone in depth-first
order: {u32 name offset, u8 active, f32 translation[3], f32 rotation[4]
(x y z w), u32 child count}. Translations are centimetres in the parent's
space, game axes (Y up).
"""
import struct
from dataclasses import dataclass

MARKER = 0xDCDCFF00
_HEADER = struct.Struct("<4s17I6f")
_BONE = struct.Struct("<IB3f4fI")


@dataclass(frozen=True)
class Bone:
    name: str
    parent: int  # -1 for the root
    translation: tuple  # bind pose
    rotation: tuple  # bind pose
    active: bool


@dataclass(frozen=True)
class Skeleton:
    bones: list
    libraries: list  # .anix paths in file order

    def index(self, name):
        return next(i for i, bone in enumerate(self.bones) if bone.name == name)


def _need(ok, why):
    if not ok:
        raise ValueError("SKEL: " + why)


def read(data):
    _need(len(data) >= _HEADER.size, "truncated header")
    h = _HEADER.unpack_from(data)
    _need(h[0] == b"SKEL" and h[1] == 17, "expected version 17")
    string_size, library_count, tables, count = h[3], h[7], h[8], h[10]
    at = _HEADER.size
    for _ in range(tables):
        _need(at + 4 <= len(data), "truncated table")
        at += 4 + 14 * struct.unpack_from("<I", data, at)[0]
    _need(at + 4 <= len(data), "truncated before the strings")
    _need(struct.unpack_from("<I", data, at)[0] == MARKER, "string marker missing")
    strings = data[at + 4:at + 4 + string_size]
    at += 4 + string_size
    _need(len(strings) == string_size and at + _BONE.size * count <= len(data), "truncated strings or bones")

    bones = []
    open_parents = []  # [index, children still to come]
    for i in range(count):
        name_at, active, *values = _BONE.unpack_from(data, at + _BONE.size * i)
        _need(name_at < string_size, "bone name outside the strings")
        name = strings[name_at:strings.index(b"\0", name_at)].decode("utf-8")
        while open_parents and open_parents[-1][1] == 0:
            open_parents.pop()
        parent = open_parents[-1][0] if open_parents else -1
        if open_parents:
            open_parents[-1][1] -= 1
        bones.append(Bone(name, parent, tuple(values[:3]), tuple(values[3:7]), bool(active)))
        if values[7]:
            open_parents.append([i, values[7]])
    _need(all(left == 0 for _, left in open_parents), "bone children past the last bone")

    libraries = [s.decode("utf-8") for s in strings.split(b"\0") if s.lower().endswith(b".anix")]
    _need(len(libraries) == library_count, "library count does not match the header")
    return Skeleton(bones, libraries)
