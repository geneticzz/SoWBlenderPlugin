"""Havok Cloth stored in Shadow of War SKEL17 files: read, generate and write.

SKEL17 section 4 holds the cloth resources of a skeleton:
    u32 0xDCDCFF04, u32 n, n x u32 name offsets (SKEL string pool),
    n x {u32 0xBEEFFEED, u32 size, TAG0 bytes}, u32 0xDEADDEAD, then u32 0xDCDCFF05.
Each cloth is a Havok 2016.2 tagfile (TAG0, SDK "20160200"). This module reads
and rewrites TAG0 byte-for-byte from its decoded structure, rebuilds a TAG0 from
a named tree (resizing every array), and generates a new "bone" cloth: a
simulation whose particles come from a user mesh and which drives skeleton
bones through hclMeshBoneDeformOperator, using a native bone cloth of the same
skeleton (a belt) as the template for every non-geometric setting.

Coordinates: cloth data use the native model space in metres (SKEL rest poses
are model-space centimetres). Bone indices are Havok transform-order indices,
the order used by MMSH JOINTS. The module never reads or writes game folders;
callers pass bytes and receive bytes.
"""

from __future__ import annotations

import copy
import hashlib
import heapq
import math
import struct

import numpy as np

from .gltf import Monstey_Check, Monstey_Error

Monstey_FF00, Monstey_FF04, Monstey_FF05 = 0xDCDCFF00, 0xDCDCFF04, 0xDCDCFF05
Monstey_RECORD_TAG, Monstey_TERMINAL = 0xBEEFFEED, 0xDEADDEAD
Monstey_TEMPLATE_OPERATORS = [
    "hclObjectSpaceSkinPNOperator",
    "hclMoveParticlesOperator",
    "hclSimulateOperator",
    "hclMeshBoneDeformOperator",
]
Monstey_MAX_PARTICLES = 1024
Monstey_LARGEST_NATIVE_PARTICLES = 454
Monstey_MAX_COLLIDABLES = 32


# ----------------------------------------------------------------------------- TAG0 codec


def Monstey_ReadPacked(b, at):
    x = b[at]
    if not x & 0x80:
        return x, at + 1, 1
    if not x & 0x40:
        return ((x << 8) | b[at + 1]) & 0x3FFF, at + 2, 2
    if not x & 0x20:
        return ((x << 16) | (b[at + 1] << 8) | b[at + 2]) & 0x1FFFFF, at + 3, 3
    return (
        ((x << 24) | (b[at + 1] << 16) | (b[at + 2] << 8) | b[at + 3]) & 0x7FFFFFF,
        at + 4,
        4,
    )


def Monstey_WritePacked(v):
    Monstey_Check(0 <= v < 0x8000000, "Packed Havok integer out of range")
    if v < 0x80:
        return bytes([v])
    if v < 0x4000:
        return bytes([0x80 | (v >> 8), v & 0xFF])
    if v < 0x200000:
        return bytes([0xC0 | (v >> 16), (v >> 8) & 0xFF, v & 0xFF])
    return bytes([0xE0 | (v >> 24), (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF])


class Monstey_Stream:
    def __init__(self, b, at=0, end=None):
        self.b, self.at, self.end = b, at, len(b) if end is None else end
        self.non_minimal = 0

    def packed(self):
        Monstey_Check(self.at < self.end, "Truncated packed Havok integer")
        v, self.at, n = Monstey_ReadPacked(self.b, self.at)
        if len(Monstey_WritePacked(v)) != n:
            self.non_minimal += 1
        return v

    def u32(self):
        Monstey_Check(self.at + 4 <= self.end, "Truncated Havok type hash")
        v = struct.unpack_from("<I", self.b, self.at)[0]
        self.at += 4
        return v


def Monstey_Sections(b, at, end):
    """[(signature, flags, content start, end)] of the contiguous sections of b[at:end]."""
    out = []
    while at < end:
        Monstey_Check(at + 8 <= end, "Truncated TAG0 section header")
        word = struct.unpack_from(">I", b, at)[0]
        n = word & 0x3FFFFFFF
        Monstey_Check(n >= 8 and at + n <= end, "TAG0 section outside its parent")
        signature = bytes(b[at + 4 : at + 8])
        Monstey_Check(
            all(65 <= c <= 90 or 48 <= c <= 57 for c in signature),
            "Invalid TAG0 section signature",
        )
        out.append((signature.decode("ascii"), word >> 30, at + 8, at + n))
        at += n
    Monstey_Check(at == end, "TAG0 sections are not contiguous")
    return out


Monstey_CONTAINERS = ("TAG0", "TYPE", "INDX")


def Monstey_SectionBytes(signature, content, flags=None):
    """Section header: flag 1 for a leaf, 0 for a container (native serializer rule)."""
    if flags is None:
        flags = 0 if signature in Monstey_CONTAINERS else 1
    return (
        struct.pack(">I", (flags << 30) | (len(content) + 8))
        + signature.encode("ascii")
        + content
    )


def Monstey_Pad4(x):
    return x + bytes(-len(x) % 4)


def Monstey_JoinStrings(items):
    return b"".join(x + b"\0" for x in items)


def Monstey_StringTable(blob):
    Monstey_Check(blob.endswith(b"\0") or not blob, "Unterminated TAG0 string table")
    stripped = blob.rstrip(b"\0")
    items = stripped.split(b"\0") if stripped else []
    Monstey_Check(
        len(Monstey_Pad4(Monstey_JoinStrings(items))) == len(blob),
        "Invalid TAG0 string table padding",
    )
    return items


(
    Monstey_KIND_VOID,
    Monstey_KIND_INVALID,
    Monstey_KIND_BOOL,
    Monstey_KIND_STRING,
    Monstey_KIND_INT,
    Monstey_KIND_FLOAT,
    Monstey_KIND_POINTER,
    Monstey_KIND_CLASS,
    Monstey_KIND_ARRAY,
) = range(9)
Monstey_KIND_TUPLE = 0x28
(
    Monstey_F_SUBTYPE,
    Monstey_F_POINTER,
    Monstey_F_VERSION,
    Monstey_F_SIZE,
    Monstey_F_ABSTRACT,
    Monstey_F_MEMBERS,
    Monstey_F_INTERFACES,
    Monstey_F_UNKNOWN,
) = (1, 2, 4, 8, 16, 32, 64, 128)


class Monstey_HavokType:
    __slots__ = (
        "index",
        "name",
        "templates",
        "parent",
        "flags",
        "subtype",
        "pointee",
        "version",
        "size",
        "alignment",
        "abstract",
        "members",
        "interfaces",
        "hash",
        "has_body",
    )

    def __init__(self, index):
        self.index = index
        self.name = 0
        self.templates = []  # [(string index, value)]
        self.parent = 0
        self.flags = 0
        self.subtype = 0
        self.pointee = 0
        self.version = 0
        self.size = 0
        self.alignment = 0
        self.abstract = 0
        self.members = []  # [(field name index, flags, offset, type)]
        self.interfaces = []
        self.hash = None
        self.has_body = False


class Monstey_Tag0:
    """A decoded TAG0 file. to_bytes() rewrites it from the decoded values only."""

    def __init__(self, b):
        b = bytes(b)
        self.read_size = len(b)
        self._simple_cache = {}
        self._mask_cache = {}
        head = Monstey_Sections(b, 0, len(b))
        Monstey_Check(len(head) == 1 and head[0][0] == "TAG0", "Not a TAG0 file")
        root = Monstey_Sections(b, head[0][2], head[0][3])
        self.order = [s[0] for s in root]
        Monstey_Check(
            self.order == ["SDKV", "DATA", "TYPE", "INDX"], "Unexpected TAG0 sections"
        )
        flags = {"TAG0": head[0][1]}
        for s in root:
            flags[s[0]] = s[1]
        self.sdkv = b[root[0][2] : root[0][3]]
        data = b[root[1][2] : root[1][3]]
        self._read_types(b, root[2], flags)
        self._read_index(b, root[3], flags)
        self._read_objects(data)
        for key, value in flags.items():
            Monstey_Check(
                value == (0 if key in Monstey_CONTAINERS else 1),
                "Unexpected TAG0 section flag",
            )

    # ............................................................. TYPE
    def _read_types(self, b, t, flags):
        sub = Monstey_Sections(b, t[2], t[3])
        Monstey_Check(
            [s[0] for s in sub] == ["TPTR", "TSTR", "TNA1", "FSTR", "TBDY", "THSH", "TPAD"],
            "Unexpected TAG0 TYPE subsections",
        )
        for s in sub:
            flags[s[0]] = s[1]
        tptr, tstr, tna1, fstr, tbdy, thsh, tpad = sub
        self.tstr = Monstey_StringTable(b[tstr[2] : tstr[3]])
        self.fstr = Monstey_StringTable(b[fstr[2] : fstr[3]])
        Monstey_Check(tpad[3] == tpad[2], "TAG0 TPAD is not empty")
        self.non_minimal = 0
        f = Monstey_Stream(b, tna1[2], tna1[3])
        n = f.packed()
        Monstey_Check(n >= 1, "TAG0 type table is empty")
        self.types = [None] + [Monstey_HavokType(i) for i in range(1, n)]
        for item in self.types[1:]:
            item.name = f.packed()
            item.templates = [(f.packed(), f.packed()) for _ in range(f.packed())]
            Monstey_Check(item.name < len(self.tstr), "Type name outside TSTR")
        Monstey_Check(
            tna1[3] - f.at < 4 and not any(b[f.at : tna1[3]]), "Invalid TNA1 padding"
        )
        Monstey_Check(
            b[tptr[2] : tptr[3]] == bytes(8 * len(self.types)),
            "TAG0 TPTR must hold eight zero bytes per type",
        )
        self.non_minimal += f.non_minimal
        f = Monstey_Stream(b, tbdy[2], tbdy[3])
        self.body_order = []
        while f.at < tbdy[3]:
            if f.at + 4 > tbdy[3] and not any(b[f.at : tbdy[3]]):
                break
            i = f.packed()
            Monstey_Check(0 < i < len(self.types), "Invalid type index in TBDY")
            self.body_order.append(i)
            item = self.types[i]
            Monstey_Check(not item.has_body, "Type described twice in TBDY")
            item.has_body = True
            item.parent = f.packed()
            item.flags = fl = f.packed()
            if fl & Monstey_F_SUBTYPE:
                item.subtype = f.packed()
            if fl & Monstey_F_POINTER and (item.subtype & 0xF) >= 6:
                item.pointee = f.packed()
            if fl & Monstey_F_VERSION:
                item.version = f.packed()
            if fl & Monstey_F_SIZE:
                item.size = f.packed()
                item.alignment = f.packed()
            if fl & Monstey_F_ABSTRACT:
                item.abstract = f.packed()
            if fl & Monstey_F_MEMBERS:
                item.members = [
                    (f.packed(), f.packed(), f.packed(), f.packed())
                    for _ in range(f.packed())
                ]
            if fl & Monstey_F_INTERFACES:
                item.interfaces = [(f.packed(), f.packed()) for _ in range(f.packed())]
            Monstey_Check(not fl & Monstey_F_UNKNOWN, "Unknown Havok type flag 0x80")
        self.non_minimal += f.non_minimal
        f = Monstey_Stream(b, thsh[2], thsh[3])
        self.hash_order = []
        for _ in range(f.packed()):
            i = f.packed()
            Monstey_Check(0 < i < len(self.types), "Invalid type index in THSH")
            self.types[i].hash = f.u32()
            self.hash_order.append(i)
        Monstey_Check(
            thsh[3] - f.at < 4 and not any(b[f.at : thsh[3]]), "Invalid THSH padding"
        )
        self.non_minimal += f.non_minimal
        for item in self.types[1:]:
            Monstey_Check(
                item.parent < len(self.types)
                and item.pointee < len(self.types)
                and all(m[3] < len(self.types) and m[0] < len(self.fstr) for m in item.members),
                "Havok type reference outside the type table",
            )

    # ............................................................. INDX
    def _read_index(self, b, t, flags):
        sub = Monstey_Sections(b, t[2], t[3])
        Monstey_Check([s[0] for s in sub] == ["ITEM", "PTCH"], "Unexpected TAG0 INDX")
        for s in sub:
            flags[s[0]] = s[1]
        item, patch = sub
        Monstey_Check((item[3] - item[2]) % 12 == 0, "TAG0 ITEM size is not 12n")
        self.raw_items = [
            struct.unpack_from("<3I", b, a) for a in range(item[2], item[3], 12)
        ]
        self.patches = []
        a = patch[2]
        while a < patch[3]:
            Monstey_Check(a + 8 <= patch[3], "Truncated TAG0 PTCH")
            ti, n = struct.unpack_from("<2I", b, a)
            Monstey_Check(a + 8 + 4 * n <= patch[3], "Truncated TAG0 PTCH")
            self.patches.append((ti, list(struct.unpack_from("<%dI" % n, b, a + 8))))
            a += 8 + 4 * n
        Monstey_Check(a == patch[3], "Truncated TAG0 PTCH")

    # ............................................................. type access
    def base(self, ti):
        item = self.types[ti]
        seen = 0
        while not item.flags & Monstey_F_SUBTYPE:
            Monstey_Check(item.parent and seen < 64, "Havok type without subtype")
            item = self.types[item.parent]
            seen += 1
        return item

    def size_of(self, ti):
        item = self.types[ti]
        seen = 0
        while not item.flags & Monstey_F_SIZE:
            Monstey_Check(item.parent and seen < 64, "Havok type without size")
            item = self.types[item.parent]
            seen += 1
        return item.size

    def alignment_of(self, ti):
        item = self.types[ti]
        while not item.flags & Monstey_F_SIZE:
            item = self.types[item.parent]
        return item.alignment

    def members_of(self, ti):
        chain = []
        item = self.types[ti]
        while item is not None:
            chain.append(item)
            Monstey_Check(len(chain) < 64, "Havok type parent cycle")
            item = self.types[item.parent] if item.parent else None
        out = []
        for item in reversed(chain):
            out.extend(item.members)
        return out

    def type_name(self, ti):
        return self.tstr[self.types[ti].name].decode("utf-8") if ti else "(null)"

    def field_name(self, i):
        return self.fstr[i].decode("utf-8")

    # ............................................................. DATA -> values
    def is_simple(self, ti):
        """True when the type holds no reference: its elements are kept as typed bytes."""
        if ti in self._simple_cache:
            return self._simple_cache[ti]
        b_ = self.base(ti)
        kind = b_.subtype & 0xFF
        if kind in (Monstey_KIND_POINTER, Monstey_KIND_ARRAY, Monstey_KIND_STRING):
            result = False
        elif kind == Monstey_KIND_CLASS:
            result = all(self.is_simple(m[3]) for m in self.members_of(ti))
        elif kind == Monstey_KIND_TUPLE:
            result = self.is_simple(b_.pointee)
        else:
            result = True
        self._simple_cache[ti] = result
        return result

    def mask(self, ti):
        """Bytes of an element covered by a decoded value (1) or padding (0)."""
        if ti not in self._mask_cache:
            saved = getattr(self, "_covered", None)
            self._covered = bytearray(self.size_of(ti))
            self._value(bytes(self.size_of(ti)), ti, 0)
            self._mask_cache[ti] = bytes(self._covered)
            self._covered = saved
        return self._mask_cache[ti]

    def _read_objects(self, data):
        self.data_size = len(data)
        self._covered = bytearray(len(data))
        Monstey_Check(
            self.raw_items and self.raw_items[0] == (0, 0, 0), "TAG0 object 0 is not null"
        )
        self.objects = [None]
        for word, offset, n in self.raw_items[1:]:
            ti, fl = word & 0xFFFFFF, word >> 24
            Monstey_Check(0 < ti < len(self.types), "TAG0 object type outside table")
            size = self.size_of(ti)
            Monstey_Check(offset + n * size <= len(data), "TAG0 object outside DATA")
            if self.is_simple(ti):
                m = self.mask(ti)
                self._covered[offset : offset + n * size] = m * n
                self.objects.append(
                    dict(type=ti, flags=fl, n=n, raw=bytes(data[offset : offset + n * size]))
                )
            else:
                values = [self._value(data, ti, offset + k * size) for k in range(n)]
                self.objects.append(dict(type=ti, flags=fl, n=n, values=values))
        d_ = np.frombuffer(data, np.uint8)
        c_ = np.frombuffer(bytes(self._covered), np.uint8)
        self.uncovered_data_bytes = int(np.count_nonzero((d_ != 0) & (c_ == 0)))
        del self._covered

    def element(self, i, k):
        o = self.objects[i]
        if "values" in o:
            return o["values"][k]
        size = self.size_of(o["type"])
        saved = getattr(self, "_covered", None)
        self._covered = bytearray(len(o["raw"]))
        v = self._value(o["raw"], o["type"], k * size)
        self._covered = saved
        return v

    def _mark(self, a, n):
        self._covered[a : a + n] = b"\1" * n

    def _value(self, d, ti, a):
        b_ = self.base(ti)
        kind = b_.subtype & 0xFF
        size = self.size_of(ti)
        if kind in (Monstey_KIND_BOOL, Monstey_KIND_INT):
            Monstey_Check(size in (1, 2, 4, 8), "Invalid Havok integer size")
            self._mark(a, size)
            return int.from_bytes(d[a : a + size], "little")
        if kind == Monstey_KIND_FLOAT:
            Monstey_Check(size in (2, 4, 8), "Invalid Havok real size")
            self._mark(a, size)
            return int.from_bytes(d[a : a + size], "little")
        if kind in (Monstey_KIND_POINTER, Monstey_KIND_ARRAY, Monstey_KIND_STRING):
            self._mark(a, 4)
            return ("@", struct.unpack_from("<I", d, a)[0])
        if kind == Monstey_KIND_CLASS:
            return [self._value(d, m[3], a + m[2]) for m in self.members_of(ti)]
        if kind == Monstey_KIND_TUPLE:
            n = b_.subtype >> 8
            e = self.size_of(b_.pointee)
            return [self._value(d, b_.pointee, a + k * e) for k in range(n)]
        if kind in (Monstey_KIND_VOID, Monstey_KIND_INVALID):
            return None
        raise Monstey_Error("Unknown Havok type kind " + hex(b_.subtype))

    # ............................................................. values -> DATA
    def _write_value(self, out, ti, a, v, cases):
        b_ = self.base(ti)
        kind = b_.subtype & 0xFF
        size = self.size_of(ti)
        if kind in (Monstey_KIND_BOOL, Monstey_KIND_INT, Monstey_KIND_FLOAT):
            out[a : a + size] = v.to_bytes(size, "little")
        elif kind in (Monstey_KIND_POINTER, Monstey_KIND_ARRAY, Monstey_KIND_STRING):
            struct.pack_into("<I", out, a, v[1])
            if v[1]:
                cases.append((a, v[1], ti))
        elif kind == Monstey_KIND_CLASS:
            for m, x in zip(self.members_of(ti), v):
                self._write_value(out, m[3], a + m[2], x, cases)
        elif kind == Monstey_KIND_TUPLE:
            e = self.size_of(b_.pointee)
            for k, x in enumerate(v):
                self._write_value(out, b_.pointee, a + k * e, x, cases)

    def _references(self, ti, v, out):
        b_ = self.base(ti)
        kind = b_.subtype & 0xFF
        if kind in (Monstey_KIND_POINTER, Monstey_KIND_ARRAY, Monstey_KIND_STRING):
            if v[1]:
                out.append((v[1], kind))
        elif kind == Monstey_KIND_CLASS:
            for m, x in zip(self.members_of(ti), v):
                self._references(m[3], x, out)
        elif kind == Monstey_KIND_TUPLE:
            for x in v:
                self._references(b_.pointee, x, out)

    def layout(self):
        """DATA offsets following the native writer: pointed objects (flag 0x10) by
        number, each followed by the arrays and strings (0x20) it owns; a pointed
        object aligned on its type, an array on 16, a string on 2; end on 16."""
        n = len(self.objects)
        parent, reference_kind = [0] * n, [0] * n
        for i in range(1, n):
            o = self.objects[i]
            refs = []
            for v in o.get("values", ()):
                self._references(o["type"], v, refs)
            for c, kind in refs:
                Monstey_Check(0 < c < n, "TAG0 reference outside the object table")
                if not parent[c]:
                    parent[c], reference_kind[c] = i, kind
        owned = {}
        for i in range(1, n):
            if self.objects[i]["flags"] == 0x20:
                h = i
                steps = 0
                while self.objects[h]["flags"] == 0x20:
                    Monstey_Check(parent[h] and steps < n, "TAG0 array without owner")
                    h = parent[h]
                    steps += 1
                owned.setdefault(h, []).append(i)
        order = []
        for i in range(1, n):
            if self.objects[i]["flags"] != 0x20:
                order.append(i)
                order.extend(owned.get(i, []))
        Monstey_Check(len(order) == n - 1, "TAG0 objects outside the layout order")
        offsets, a = [0] * n, 0
        for i in order:
            o = self.objects[i]
            if o["flags"] == 0x20:
                align = 2 if reference_kind[i] == Monstey_KIND_STRING else 16
            else:
                align = max(1, self.alignment_of(o["type"]))
            a = (a + align - 1) // align * align
            offsets[i] = a
            a += o["n"] * self.size_of(o["type"])
        return offsets, (a + 15) & ~15

    def data_bytes(self):
        offsets, end = self.layout()
        out = bytearray(end)
        cases = []
        for offset, o in zip(offsets[1:], self.objects[1:]):
            size = self.size_of(o["type"])
            if "raw" in o:
                out[offset : offset + len(o["raw"])] = o["raw"]
                continue
            for k, v in enumerate(o["values"]):
                self._write_value(out, o["type"], offset + k * size, v, cases)
        return bytes(out), offsets, cases

    @staticmethod
    def patch_rule(cases):
        by_type = {}
        for a, _, ti in cases:
            by_type.setdefault(ti, []).append(a)
        return [(ti, sorted(by_type[ti])) for ti in sorted(by_type)]

    def type_bytes(self):
        tna1 = Monstey_WritePacked(len(self.types))
        for item in self.types[1:]:
            tna1 += Monstey_WritePacked(item.name) + Monstey_WritePacked(
                len(item.templates)
            )
            for a, v in item.templates:
                tna1 += Monstey_WritePacked(a) + Monstey_WritePacked(v)
        body = b""
        for i in self.body_order:
            body += Monstey_WritePacked(i)
            item = self.types[i]
            fl = item.flags
            body += Monstey_WritePacked(item.parent) + Monstey_WritePacked(fl)
            if fl & Monstey_F_SUBTYPE:
                body += Monstey_WritePacked(item.subtype)
            if fl & Monstey_F_POINTER and (item.subtype & 0xF) >= 6:
                body += Monstey_WritePacked(item.pointee)
            if fl & Monstey_F_VERSION:
                body += Monstey_WritePacked(item.version)
            if fl & Monstey_F_SIZE:
                body += Monstey_WritePacked(item.size) + Monstey_WritePacked(
                    item.alignment
                )
            if fl & Monstey_F_ABSTRACT:
                body += Monstey_WritePacked(item.abstract)
            if fl & Monstey_F_MEMBERS:
                body += Monstey_WritePacked(len(item.members))
                for m in item.members:
                    body += b"".join(Monstey_WritePacked(x) for x in m)
            if fl & Monstey_F_INTERFACES:
                body += Monstey_WritePacked(len(item.interfaces))
                for a, v in item.interfaces:
                    body += Monstey_WritePacked(a) + Monstey_WritePacked(v)
        hashes = Monstey_WritePacked(len(self.hash_order))
        for i in self.hash_order:
            hashes += Monstey_WritePacked(i) + struct.pack("<I", self.types[i].hash)
        S = Monstey_SectionBytes
        return S(
            "TYPE",
            S("TPTR", bytes(8 * len(self.types)))
            + S("TSTR", Monstey_Pad4(Monstey_JoinStrings(self.tstr)))
            + S("TNA1", Monstey_Pad4(tna1))
            + S("FSTR", Monstey_Pad4(Monstey_JoinStrings(self.fstr)))
            + S("TBDY", Monstey_Pad4(body))
            + S("THSH", Monstey_Pad4(hashes))
            + S("TPAD", b""),
        )

    def to_bytes(self):
        data, offsets, cases = self.data_bytes()
        items = b"".join(
            struct.pack("<3I", 0, 0, 0)
            if i == 0
            else struct.pack("<3I", (o["flags"] << 24) | o["type"], offsets[i], o["n"])
            for i, o in enumerate(self.objects)
        )
        patches = b"".join(
            struct.pack("<2I", ti, len(lst)) + struct.pack("<%dI" % len(lst), *lst)
            for ti, lst in self.patch_rule(cases)
        )
        S = Monstey_SectionBytes
        body = (
            S("SDKV", self.sdkv)
            + S("DATA", data)
            + self.type_bytes()
            + S("INDX", S("ITEM", items) + S("PTCH", patches))
        )
        return S("TAG0", body)

    def string(self, i):
        if not i:
            return None
        o = self.objects[i]
        raw = o["raw"] if "raw" in o else bytes(o["values"])
        return raw.rstrip(b"\0").decode("utf-8", "replace")


def Monstey_ParseTag0(blob, label="Cloth"):
    """Parse TAG0 bytes; malformed input raises Monstey_Error, never IndexError."""
    try:
        return Monstey_Tag0(blob)
    except Monstey_Error:
        raise
    except (IndexError, struct.error, ValueError, KeyError, RecursionError) as error:
        raise Monstey_Error(label + " is not a readable Havok TAG0: " + str(error)) from error


# ----------------------------------------------------------------------------- named tree


def Monstey_Tree(t):
    """TAG0 -> named tree: class = dict (+ '__type__' for a pointed object), array =
    list, pointer = the pointed dict (shared when several pointers target it),
    string = str (('bytes', raw) when not plain text), real = float (('bits', n)
    for NaN), integer = int."""
    memo = {}

    def obj(i):
        if i in memo:
            return memo[i]
        o = t.objects[i]
        name = t.type_name(o["type"])
        if o["flags"] == 0x10:
            Monstey_Check(o["n"] == 1, "Pointed TAG0 object with several elements")
            node = {"__type__": name}
            memo[i] = node
            node.update(value(o["type"], t.element(i, 0)))
            return node
        return [value(o["type"], t.element(i, k)) for k in range(o["n"])]

    def value(ti, v):
        b_ = t.base(ti)
        kind = b_.subtype & 0xFF
        if kind == Monstey_KIND_CLASS:
            return {t.field_name(m[0]): value(m[3], x) for m, x in zip(t.members_of(ti), v)}
        if kind == Monstey_KIND_TUPLE:
            return [value(b_.pointee, x) for x in v]
        if kind == Monstey_KIND_FLOAT:
            size = t.size_of(ti)
            Monstey_Check(size in (2, 4), "Unsupported Havok double in cloth data")
            f = struct.unpack("<f", struct.pack("<I", v if size == 4 else v << 16))[0]
            if math.isnan(f):
                return ("bits", v)
            return f
        if kind == Monstey_KIND_STRING:
            if not v[1]:
                return None
            o = t.objects[v[1]]
            raw = o["raw"] if "raw" in o else bytes(o["values"])
            s = raw[:-1]
            if raw.endswith(b"\0") and b"\0" not in s:
                try:
                    return s.decode("utf-8")
                except UnicodeDecodeError:
                    pass
            return ("bytes", raw)
        if kind == Monstey_KIND_POINTER:
            return obj(v[1]) if v[1] else None
        if kind == Monstey_KIND_ARRAY:
            return obj(v[1]) if v[1] else []
        return v

    return obj(1)


class Monstey_Ref(list):
    """['@', number] filled after numbering."""


def Monstey_Half(bits):
    """hkHalf16 = high 16 bits of a float, rounded (a value read from a file is exact)."""
    return ((bits + 0x8000) >> 16) & 0xFFFF if bits & 0xFFFF else bits >> 16


def Monstey_Build(template, root):
    """New TAG0 with the template's types and objects rebuilt from the tree.

    Numbering follows the native writer: pointed objects (0x10) are expanded in
    number order; expanding numbers its direct references in field order,
    pointers and arrays first and then strings, column by column; arrays (0x20)
    created by an object are expanded at once, breadth first."""
    t = copy.copy(template)
    t.objects = [None]
    t._simple_cache = {}
    t._mask_cache = {}
    names = {}
    for i in range(1, len(t.types)):
        names.setdefault(t.type_name(i), []).append(i)
    Monstey_Check("char" in names, "Template TAG0 has no char type")
    char = names["char"][0]

    def class_type(name):
        found = [i for i in names.get(name, []) if t.types[i].has_body or t.types[i].parent]
        Monstey_Check(found, "Type absent from the template cloth: " + str(name))
        return found[0]

    numbers = {}
    pending = {}

    def new(ti, flags, elements):
        k = len(t.objects)
        t.objects.append(dict(type=ti, flags=flags, n=len(elements)))
        pending[k] = (ti, elements)
        return k

    def point(node):
        if id(node) in numbers:
            return numbers[id(node)]
        Monstey_Check(isinstance(node, dict) and "__type__" in node, "Invalid pointed node")
        k = new(class_type(node["__type__"]), 0x10, [node])
        numbers[id(node)] = k
        return k

    def internal(ti, v, refs, strings, path=()):
        b_ = t.base(ti)
        kind = b_.subtype & 0xFF
        size = t.size_of(ti)
        if kind == Monstey_KIND_CLASS:
            members = t.members_of(ti)
            return [
                internal(
                    m[3],
                    v.get(t.field_name(m[0])) if isinstance(v, dict) else None,
                    refs,
                    strings,
                    path + (j,),
                )
                for j, m in enumerate(members)
            ]
        if kind == Monstey_KIND_TUPLE:
            n = b_.subtype >> 8
            Monstey_Check(v is not None and len(v) == n, "Fixed tuple of %d expected" % n)
            return [
                internal(b_.pointee, x, refs, strings, path + (j,)) for j, x in enumerate(v)
            ]
        if kind == Monstey_KIND_FLOAT:
            if isinstance(v, tuple):
                return v[1]
            bits = struct.unpack("<I", struct.pack("<f", 0.0 if v is None else float(v)))[0]
            return bits if size == 4 else Monstey_Half(bits)
        if kind in (Monstey_KIND_BOOL, Monstey_KIND_INT):
            return int(v or 0) % (1 << (8 * size))
        r = Monstey_Ref(["@", 0])
        if kind == Monstey_KIND_STRING:
            if v is not None:
                strings.append((path, len(strings), r, v))
            return r
        if kind == Monstey_KIND_POINTER:
            if v is not None:
                refs.append((path, len(refs), r, "p", v, None))
            return r
        if kind == Monstey_KIND_ARRAY:
            if v is not None and len(v):
                refs.append((path, len(refs), r, "a", v, b_.pointee))
            return r
        if kind in (Monstey_KIND_VOID, Monstey_KIND_INVALID):
            return None
        raise Monstey_Error("Unknown Havok type kind " + hex(b_.subtype))

    def expand(k):
        ti, elements = pending.pop(k)
        refs, strings, values = [], [], []
        for j, e in enumerate(elements):
            before_r, before_s = len(refs), len(strings)
            values.append(internal(ti, e, refs, strings))
            refs[before_r:] = [(c, j, q, *x) for c, q, *x in refs[before_r:]]
            strings[before_s:] = [(c, j, q, *x) for c, q, *x in strings[before_s:]]
        refs.sort(key=lambda x: (x[0], x[1], x[2]))
        strings.sort(key=lambda x: (x[0], x[1], x[2]))
        created = []
        for _, _, _, r, kind, v, te in refs:
            if kind == "p":
                r[1] = point(v)
            else:
                r[1] = new(te, 0x20, list(v))
                created.append(r[1])
        for _, _, _, r, s in strings:
            raw = s[1] if isinstance(s, tuple) else s.encode("utf-8") + b"\0"
            r[1] = new(char, 0x20, list(raw))
            t.objects[r[1]]["raw"] = bytes(raw)
            pending.pop(r[1])
        o = t.objects[k]
        if t.is_simple(ti):
            size = t.size_of(ti)
            out = bytearray(size * len(values))
            for j, v in enumerate(values):
                t._write_value(out, ti, j * size, v, [])
            o["raw"] = bytes(out)
        else:
            o["values"] = values
        return created

    point(root)
    i = 1
    while i < len(t.objects):
        if i in pending:
            queue = [i]
            while queue:
                queue.extend(expand(queue.pop(0)))
        i += 1
    Monstey_Check(not pending, "TAG0 objects left unexpanded")
    return t


def Monstey_TypeKey(t, ti):
    if not ti:
        return None
    item = t.types[ti]
    params = []
    for a, v in item.templates:
        name = t.tstr[a].decode()
        params.append((name, Monstey_TypeKey(t, v) if name.startswith("t") else v))
    return (t.tstr[item.name].decode(), tuple(params))


def Monstey_GraftTypes(t, donor, type_names):
    """Add the named types of another TAG0 (parents, member types, pointees,
    template parameters, THSH hashes); a type already present is reused."""
    existing = {Monstey_TypeKey(t, i): i for i in range(1, len(t.types))}
    done = {}
    added = []

    def type_string(b):
        if b not in t.tstr:
            t.tstr.append(b)
        return t.tstr.index(b)

    def field_string(b):
        if b not in t.fstr:
            t.fstr.append(b)
        return t.fstr.index(b)

    def graft(di):
        if not di:
            return 0
        if di in done:
            return done[di]
        key = Monstey_TypeKey(donor, di)
        if key in existing:
            done[di] = existing[key]
            return done[di]
        d = donor.types[di]
        n = Monstey_HavokType(len(t.types))
        t.types.append(n)
        done[di] = n.index
        existing[key] = n.index
        added.append(donor.type_name(di))
        n.name = type_string(donor.tstr[d.name])
        n.templates = []
        for a, v in d.templates:
            name = donor.tstr[a]
            n.templates.append(
                (type_string(name), graft(v) if name.decode().startswith("t") else v)
            )
        n.parent = graft(d.parent)
        n.flags, n.subtype, n.version = d.flags, d.subtype, d.version
        n.pointee = graft(d.pointee)
        n.size, n.alignment, n.abstract = d.size, d.alignment, d.abstract
        n.members = [
            (field_string(donor.fstr[m[0]]), m[1], m[2], graft(m[3])) for m in d.members
        ]
        n.interfaces = [(graft(a), v) for a, v in d.interfaces]
        n.hash, n.has_body = d.hash, d.has_body
        if d.has_body:
            t.body_order.append(n.index)
        if di in donor.hash_order:
            t.hash_order.append(n.index)
        return n.index

    for name in type_names:
        found = [i for i in range(1, len(donor.types)) if donor.type_name(i) == name]
        Monstey_Check(found, "Type " + name + " is absent from the donor cloth")
        graft(found[0])
    t._simple_cache = {}
    t._mask_cache = {}
    return added


def Monstey_HasType(t, name):
    return any(t.type_name(i) == name for i in range(1, len(t.types)))


Monstey_READ_CACHE = {}


def Monstey_ReadOnlyTag0(blob):
    """Parse a donor or inspected cloth once; callers must not modify the result."""
    key = hashlib.sha256(bytes(blob)).hexdigest()
    if key not in Monstey_READ_CACHE:
        if len(Monstey_READ_CACHE) >= 16:
            Monstey_READ_CACHE.pop(next(iter(Monstey_READ_CACHE)))
        Monstey_READ_CACHE[key] = Monstey_ParseTag0(blob)
    return Monstey_READ_CACHE[key]


def Monstey_ActiveTypes(t):
    """Types the file activates: object types (ITEM) and reference field types (PTCH)."""
    _, _, cases = t.data_bytes()
    active = {o["type"] for o in t.objects[1:]}
    active.update(ti for _, _, ti in cases)
    return active


def Monstey_TypeLayout(t, ti):
    item = t.types[ti]

    def key(x):
        return Monstey_TypeKey(t, x) if x else None

    return (
        Monstey_TypeKey(t, ti),
        key(item.parent),
        item.flags,
        item.subtype,
        key(item.pointee),
        item.version,
        item.size,
        item.alignment,
        item.abstract,
        tuple((t.field_name(m[0]), m[1], m[2], key(m[3])) for m in item.members),
        tuple((key(a), v) for a, v in item.interfaces),
    )


def Monstey_CompleteHashes(t, donors):
    """Give every active type its THSH hash, copied from a donor type with the same
    name, template parameters and layout. Every native cloth covers all of its
    active types; a type no native donor covers is refused rather than guessed."""
    missing = [ti for ti in sorted(Monstey_ActiveTypes(t)) if not t.types[ti].hash]
    if not missing:
        return []
    table = {}
    for donor in donors:
        for i in range(1, len(donor.types)):
            if donor.types[i].hash:
                table.setdefault(Monstey_TypeLayout(donor, i), donor.types[i].hash)
    added = []
    for ti in missing:
        h = table.get(Monstey_TypeLayout(t, ti))
        Monstey_Check(
            h is not None,
            "No native cloth of this SKEL provides the type hash of " + t.type_name(ti),
        )
        t.types[ti].hash = h
        if ti not in t.hash_order:
            t.hash_order.append(ti)
        added.append(t.type_name(ti))
    return added


# ----------------------------------------------------------------------------- SKEL17


def Monstey_SkelLayout(b):
    """Header, string pool and 37-byte bone records of SKEL17 (exact positions)."""
    Monstey_Check(len(b) >= 96, "Truncated SKEL header")
    h = struct.unpack_from("<4s17I6f", b)
    Monstey_Check(h[0] == b"SKEL" and h[1] == 17, "Expected SKEL version 17")
    at = 96
    Monstey_Check(h[8] <= (len(b) - 96) // 4, "SKEL prefix table count exceeds file")
    for _ in range(h[8]):
        Monstey_Check(at + 4 <= len(b), "Truncated SKEL prefix table")
        n = struct.unpack_from("<I", b, at)[0]
        Monstey_Check(n <= (len(b) - at - 4) // 14, "SKEL prefix record exceeds file")
        at += 4 + 14 * n
    Monstey_Check(
        at + 4 <= len(b) and struct.unpack_from("<I", b, at)[0] == Monstey_FF00,
        "Missing SKEL string marker",
    )
    pool = at + 4
    pool_end = pool + h[3]
    count = h[10]
    Monstey_Check(
        0 < count <= 1024 and pool_end + 37 * count <= len(b),
        "SKEL strings or bones exceed file",
    )
    return dict(header=h, pool=pool, pool_end=pool_end, bones_at=pool_end, count=count)


def Monstey_SkeletonHavok(b):
    """Bones in Havok transform order: names, model-space rest matrices (metres),
    parents, activity flags and SKEL record offsets."""
    lay = Monstey_SkelLayout(b)
    names, parents, rest, active, records, stack = [], [], [], [], [], []
    for i in range(lay["count"]):
        at = lay["bones_at"] + 37 * i
        offset, flag = struct.unpack_from("<IB", b, at)
        tr = struct.unpack_from("<3f", b, at + 5)
        q = struct.unpack_from("<4f", b, at + 17)
        children = struct.unpack_from("<I", b, at + 33)[0]
        Monstey_Check(offset < lay["pool_end"] - lay["pool"], "SKEL bone name outside pool")
        Monstey_Check(
            all(math.isfinite(x) for x in tr + q) and flag in (0, 1),
            "Invalid SKEL bone record",
        )
        while stack and stack[-1][1] == 0:
            stack.pop()
        parents.append(stack[-1][0] if stack else -1)
        if stack:
            stack[-1][1] -= 1
        if children:
            stack.append([i, children])
        start = lay["pool"] + offset
        stop = b.find(b"\0", start, lay["pool_end"])
        Monstey_Check(stop >= start, "Unterminated SKEL bone name")
        names.append(b[start:stop].decode("utf-8", "replace"))
        x, y, z, w = q
        m = np.eye(4)
        m[:3, :3] = [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
        m[:3, 3] = np.array(tr) / 100.0
        rest.append(m)
        active.append(flag)
        records.append(at)
    Monstey_Check(all(r == 0 for _, r in stack), "SKEL hierarchy is incomplete")
    children = {i: [] for i in range(-1, len(names))}
    for i, p in enumerate(parents):
        children[p].append(i)
    order = list(children[-1])
    pending = list(children[-1])
    # Sibling blocks: roots, then the children of each bone, recursively (depth first).
    def walk(i):
        order.extend(children[i])
        for c in children[i]:
            walk(c)

    for r in pending:
        walk(r)
    Monstey_Check(sorted(order) == list(range(len(names))), "SKEL hierarchy is cyclic")
    position = {source: hk for hk, source in enumerate(order)}
    return dict(
        names=[names[i] for i in order],
        rest=np.array([rest[i] for i in order]),
        parents=[position[parents[i]] if parents[i] >= 0 else -1 for i in order],
        active=[active[i] for i in order],
        record_offsets=[records[i] for i in order],
        hk_to_source=order,
        count=len(names),
    )


class Monstey_SkelCloth:
    """Section 4 of a SKEL17: names and cloth TAG0 blobs; everything else is kept."""

    def __init__(self, b):
        b = bytes(b)
        lay = Monstey_SkelLayout(b)
        self.pool = (lay["pool"], lay["pool_end"])
        search = lay["bones_at"] + 37 * lay["count"]
        marker = struct.pack("<I", Monstey_FF04)
        found = None
        while True:
            at = b.find(marker, search)
            if at < 0:
                break
            try:
                found = self._parse(b, at)
                break
            except (Monstey_Error, struct.error, IndexError):
                search = at + 1
        Monstey_Check(found is not None, "This SKEL has no cloth section (0xDCDCFF04)")
        self.before, self.names, self.blobs, self.after = found

    @staticmethod
    def _parse(b, at):
        start = at
        at += 4
        n = struct.unpack_from("<I", b, at)[0]
        Monstey_Check(n <= 128, "Too many SKEL cloth records")
        names = list(struct.unpack_from("<%dI" % n, b, at + 4))
        at += 4 + 4 * n
        blobs = []
        for _ in range(n):
            tag, size = struct.unpack_from("<2I", b, at)
            Monstey_Check(tag == Monstey_RECORD_TAG, "Invalid SKEL cloth record tag")
            Monstey_Check(at + 8 + size <= len(b), "SKEL cloth record exceeds file")
            blobs.append(b[at + 8 : at + 8 + size])
            at += 8 + size
        Monstey_Check(
            struct.unpack_from("<I", b, at)[0] == Monstey_TERMINAL,
            "Missing SKEL cloth terminator",
        )
        Monstey_Check(
            struct.unpack_from("<I", b, at + 4)[0] == Monstey_FF05,
            "Missing SKEL section after cloths",
        )
        return b[:start], names, blobs, b[at + 4 :]

    def name(self, i, raw):
        a, end = self.pool
        start = a + self.names[i]
        stop = raw.find(b"\0", start, end)
        Monstey_Check(stop >= start, "Cloth name outside the SKEL string pool")
        return raw[start:stop].decode("utf-8", "replace")

    def to_bytes(self):
        parts = [
            self.before,
            struct.pack("<2I", Monstey_FF04, len(self.blobs)),
            struct.pack("<%dI" % len(self.names), *self.names),
        ]
        for blob in self.blobs:
            parts.append(struct.pack("<2I", Monstey_RECORD_TAG, len(blob)) + blob)
        parts.append(struct.pack("<I", Monstey_TERMINAL))
        parts.append(self.after)
        return b"".join(parts)


# ----------------------------------------------------------------------------- formulas


def Monstey_Edges(tri):
    seen, out = set(), []
    for a, b, c in tri:
        for i, j in ((a, b), (b, c), (c, a)):
            k = (min(i, j), max(i, j))
            if k not in seen:
                seen.add(k)
                out.append(k)
    return np.array(out, int).reshape(-1, 2)


def Monstey_Hinges(tri):
    """(A, B, C, D): A and B are the opposite tips of two triangles, CD their common edge."""
    by_edge = {}
    for a, b, c in tri:
        for i, j, o in ((a, b, c), (b, c, a), (c, a, b)):
            by_edge.setdefault((min(i, j), max(i, j)), []).append((i, j, o))
    out = []
    for lst in by_edge.values():
        if len(lst) == 2:
            out.append((lst[0][2], lst[1][2], lst[1][0], lst[1][1]))
    return np.array(out, int).reshape(-1, 4)


def Monstey_VertexAreas(x, tri):
    a = x[tri[:, 1]] - x[tri[:, 0]]
    b = x[tri[:, 2]] - x[tri[:, 0]]
    area = 0.5 * np.linalg.norm(np.cross(a, b), axis=1)
    out = np.zeros(len(x))
    for k in range(3):
        np.add.at(out, tri[:, k], area / 3)
    return out


def Monstey_Masses(x, tri, pins, total_mass):
    """Uniform density by area on free particles (sum = total); pinned: 0 and 0."""
    area = Monstey_VertexAreas(x, tri)
    free = np.ones(len(x), bool)
    free[pins] = False
    m = np.where(free, area, 0.0)
    Monstey_Check(m.sum() > 0, "Free cloth particles have no triangle area")
    m *= total_mass / m.sum()
    w = np.where(m > 0, 1.0 / np.where(m > 0, m, 1), 0.0)
    return m, w


def Monstey_Lengths(x, ab):
    return np.linalg.norm(x[ab[:, 0]] - x[ab[:, 1]], axis=1)


def Monstey_LinkStiffness(k, w, ab):
    ws = w[ab[:, 0]] + w[ab[:, 1]]
    return np.where(ws > 0, k / np.where(ws > 0, ws, 1), 0.0)


def Monstey_Geodesic(x, tri, pins):
    """Distance along edges to the nearest pinned particle, and that particle."""
    n = len(x)
    neighbours = [[] for _ in range(n)]
    for i, j in Monstey_Edges(tri):
        d = float(np.linalg.norm(x[i] - x[j]))
        neighbours[i].append((j, d))
        neighbours[j].append((i, d))
    dist = np.full(n, np.inf)
    source = np.full(n, -1)
    heap = []
    for f in pins:
        dist[f] = 0.0
        source[f] = f
        heapq.heappush(heap, (0.0, int(f)))
    while heap:
        d, i = heapq.heappop(heap)
        if d > dist[i]:
            continue
        for j, length in neighbours[i]:
            if d + length < dist[j]:
                dist[j] = d + length
                source[j] = source[i]
                heapq.heappush(heap, (d + length, j))
    return dist, source


def Monstey_StretchLinks(x, tri, pins):
    """Fixed particle A to free particle B, A = nearest pin along edges."""
    _, source = Monstey_Geodesic(x, tri, pins)
    fixed = set(int(f) for f in pins)
    return np.array(
        [(source[i], i) for i in range(len(x)) if i not in fixed and source[i] >= 0], int
    ).reshape(-1, 2)


def Monstey_Height(P, U, V):
    u = V - U
    return np.linalg.norm(np.cross(u, P - U), axis=1) / np.linalg.norm(u, axis=1)


def Monstey_BendWeights(x, q):
    """Normalised cotangent weights (1 - s, s, -(1 - t), -t) of hinges (A, B, C, D)."""
    A, B, C, D = (x[q[:, k]] for k in range(4))
    hA, hB = Monstey_Height(A, C, D), Monstey_Height(B, C, D)
    hC, hD = Monstey_Height(C, A, B), Monstey_Height(D, A, B)
    s = hA / np.where(hA + hB > 0, hA + hB, 1)
    t = hC / np.where(hC + hD > 0, hC + hD, 1)
    return np.c_[1 - s, s, -(1 - t), -t]


def Monstey_BendStiffness(k, w, q, weights):
    den = np.einsum("lk,lk->l", weights * weights, w[q])
    return np.where(den > 0, -k / np.where(den > 0, den, 1), 0.0)


def Monstey_HalfFromFloat(f):
    return struct.unpack("<I", struct.pack("<f", f))[0] >> 16


def Monstey_FloatFromHalf(h):
    return struct.unpack("<f", struct.pack("<I", h << 16))[0]


def Monstey_PackVector(v):
    """Vector -> 4 x int16 (x, y, z, scale): component = int16 x 2^e, scale stored
    as hkHalf16(2^e / 65536), e minimal with max|v| / 2^e <= 32767."""
    m = float(np.abs(v).max())
    e = -60 if m == 0 else int(np.ceil(np.log2(m / 32767.0)))
    while np.abs(np.round(np.asarray(v) / 2.0**e)).max() > 32767:
        e += 1
    ints = np.round(np.asarray(v, float) / 2.0**e).astype(int)
    return [
        int(ints[0]) & 0xFFFF,
        int(ints[1]) & 0xFFFF,
        int(ints[2]) & 0xFFFF,
        Monstey_HalfFromFloat(2.0**e / 65536.0),
    ]


def Monstey_UnpackVector(values):
    v = np.array(values[:3], np.int64)
    v = np.where(v >= 32768, v - 65536, v)
    return v * Monstey_FloatFromHalf(values[3]) * 65536.0


def Monstey_TriangleFrame(p):
    """Unnormalised frame (centre, A - centre, B - centre, cross product), columns."""
    centre = p.mean(0)
    a, b = p[0] - centre, p[1] - centre
    frame = np.eye(4)
    frame[:3, 0], frame[:3, 1], frame[:3, 2], frame[:3, 3] = a, b, np.cross(a, b), centre
    return frame


def Monstey_Columns(m16):
    return np.array(m16, float).reshape(4, 4).T


def Monstey_ToColumns(M):
    return [float(v) for v in np.asarray(M, float).T.reshape(16)]


def Monstey_Bits(indices, count=128):
    words = [0] * ((count + 31) // 32)
    for i in indices:
        words[i >> 5] |= 1 << (i & 31)
    return words


def Monstey_BitIndices(words):
    return [k * 32 + b for k, m in enumerate(words) for b in range(32) if m >> b & 1]


# ----------------------------------------------------------------------------- deformer

Monstey_BLOCK_KIND = {
    0: "fourBlendEntries",
    1: "threeBlendEntries",
    2: "twoBlendEntries",
    3: "oneBlendEntries",
    7: "sixBlendEntries",
}
Monstey_BLOCK_WIDTH = {0: 4, 1: 3, 2: 2, 3: 1, 7: 6}
Monstey_BLOCK_CONTROL = {n: c for c, n in Monstey_BLOCK_WIDTH.items()}
Monstey_BLOCK_EMPTY = [
    "eightBlendEntries",
    "sevenBlendEntries",
    "sixBlendEntries",
    "fiveBlendEntries",
]
Monstey_BLOCK_USED = ["fourBlendEntries", "threeBlendEntries", "twoBlendEntries", "oneBlendEntries"]
Monstey_LOCAL_FIELDS = {
    "P": ["localPosition"],
    "PN": ["localPosition", "localNormal"],
    "PNT": ["localPosition", "localNormal", "localTangent"],
    "PNTB": ["localPosition", "localNormal", "localTangent", "localBiTangent"],
}


def Monstey_LocalKey(op):
    for k in ("localPNTBs", "localPNTs", "localPNs", "localPs"):
        if k in op:
            return k, k[len("local") : -1]
    return None, None


def Monstey_DecodeDeformer(op):
    """Operator (named tree) -> vertices {v: (bones, weights)}, packed locals, block order."""
    od = op["objectSpaceDeformer"]
    key, kind = Monstey_LocalKey(op)
    local_blocks = op.get(key) or []
    counters = {c: 0 for c in Monstey_BLOCK_KIND}
    vertices, locals_, order = {}, {}, []
    for k, control in enumerate(od["controlBytes"]):
        Monstey_Check(control in Monstey_BLOCK_KIND, "Unknown deformer control byte")
        block = od[Monstey_BLOCK_KIND[control]][counters[control]]
        counters[control] += 1
        width = Monstey_BLOCK_WIDTH[control]
        bones = np.array(block["boneIndices"]).reshape(16, width)
        weights = (
            np.array(block["boneWeights"]).reshape(16, width) if "boneWeights" in block else None
        )
        seen = []
        for j, v in enumerate(block["vertexIndices"]):
            if v in vertices:
                continue
            vertices[v] = (bones[j].tolist(), weights[j].tolist() if weights is not None else [255])
            if k < len(local_blocks):
                locals_[v] = {
                    c: list(local_blocks[k][c][j]["values"]) for c in Monstey_LOCAL_FIELDS[kind]
                }
            seen.append(v)
        order.append((control, seen))
    return dict(
        vertices=vertices,
        locals=locals_,
        order=order,
        start=od["startVertexIndex"],
        end=od["endVertexIndex"],
        partial=od["partialWrite"],
        kind=kind,
    )


def Monstey_ArrangeBlocks(vertices):
    """Blocks of at most 16 vertices with the same influence count, by vertex index;
    a full block is emitted at once; partial blocks last (one, two, three, four)."""
    current = {c: [] for c in Monstey_BLOCK_KIND}
    blocks = []
    for v in sorted(vertices):
        control = Monstey_BLOCK_CONTROL[len(vertices[v][0])]
        current[control].append(v)
        if len(current[control]) == 16:
            blocks.append((control, current[control]))
            current[control] = []
    for control in (3, 2, 1, 0, 7):
        if current[control]:
            blocks.append((control, current[control]))
    return blocks


def Monstey_EncodeDeformer(vertices, locals_, kind, partial=None, buffer_vertices=None, blocks=None):
    """vertices {v: (bones, byte weights summing to 255)}, locals {v: {field: vector}}."""
    if blocks is None:
        blocks = Monstey_ArrangeBlocks(vertices)
    od = {k: [] for k in Monstey_BLOCK_EMPTY + Monstey_BLOCK_USED}
    od["controlBytes"] = []
    local_blocks = []
    fields = Monstey_LOCAL_FIELDS[kind]
    for control, vs in blocks:
        width = Monstey_BLOCK_WIDTH[control]
        vs16 = list(vs) + [vs[-1]] * (16 - len(vs))
        block = {
            "vertexIndices": vs16,
            "boneIndices": [int(b) for v in vs16 for b in vertices[v][0]],
        }
        if width > 1:
            block["boneWeights"] = [int(p) for v in vs16 for p in vertices[v][1]]
        od[Monstey_BLOCK_KIND[control]].append(block)
        od["controlBytes"].append(control)
        if locals_ is not None:
            lb = {}
            for c in fields:
                lb[c] = [{"values": Monstey_PackLocal(locals_[v][c])} for v in vs16]
            local_blocks.append(lb)
    every = sorted(vertices)
    od["startVertexIndex"] = every[0]
    od["endVertexIndex"] = every[-1]
    if partial is None:
        partial = int(buffer_vertices is not None and every != list(range(buffer_vertices)))
    od["partialWrite"] = int(partial)
    return od, local_blocks


def Monstey_PackLocal(vec):
    vec = list(vec)
    if len(vec) == 4 and all(isinstance(x, (int, np.integer)) for x in vec):
        return [int(x) for x in vec]
    return Monstey_PackVector(np.array(vec[:3], float))


def Monstey_ByteWeights(w):
    """Real weights -> bytes summing to 255 (largest remainders), in the given order."""
    w = np.maximum(np.asarray(w, float), 0)
    w = w / w.sum() * 255.0
    b = np.floor(w).astype(int)
    rest = 255 - b.sum()
    for i in np.argsort(-(w - b), kind="stable")[:rest]:
        b[i] += 1
    return b.tolist()


def Monstey_ApplyDeformer(decoded, matrices):
    """Evaluate like the engine: vertex = sum_k w_k M[bone_k] @ (local position, 1)."""
    out = {}
    for v, (bones, weights) in decoded["vertices"].items():
        p = Monstey_UnpackVector(decoded["locals"][v]["localPosition"])
        w = np.array(weights, float) / 255.0
        if len(bones) == 1:
            w = np.array([1.0])
        acc = np.zeros(3)
        for b, wk in zip(bones, w):
            M = matrices[b]
            acc += wk * (M[:3, :3] @ p + M[:3, 3])
        out[v] = acc
    return out


# ----------------------------------------------------------------------------- generator

Monstey_DEFAULT_SETTINGS = dict(
    total_mass=7.0,
    radius=0.0125,
    friction=0.0,
    link_stiffness=1.0,
    stretch_stiffness=1.0,
    bend_stiffness=0.06,
    damping=0.75,
    substeps=6,
    bend=True,
)


def Monstey_TransformUsage(access, read=(), written=(), count=128, both=False, read_second=None):
    trackers = access["transformSetUsage"]["perComponentTransformTrackers"]
    trackers[0]["read"]["storage"]["words"] = Monstey_Bits(read, count)
    trackers[0]["readBeforeWrite"]["storage"]["words"] = Monstey_Bits(read, count)
    trackers[0]["written"]["storage"]["words"] = Monstey_Bits(written, count)
    second = read if both else (read_second or [])
    trackers[1]["read"]["storage"]["words"] = Monstey_Bits(second, count)
    trackers[1]["readBeforeWrite"]["storage"]["words"] = Monstey_Bits(second, count)
    trackers[1]["written"]["storage"]["words"] = Monstey_Bits([], count)
    for k in range(2):
        for c in ("read", "readBeforeWrite", "written"):
            trackers[k][c]["storage"]["numBits"] = count


def Monstey_Normals(x, tri):
    n = np.zeros_like(x)
    fn = np.cross(x[tri[:, 1]] - x[tri[:, 0]], x[tri[:, 2]] - x[tri[:, 0]])
    for k in range(3):
        np.add.at(n, tri[:, k], fn)
    length = np.linalg.norm(n, axis=1)
    Monstey_Check(np.all(length > 1e-12), "A cloth particle has no oriented triangle area")
    return n / length[:, None]


def Monstey_TemplateParts(tree):
    container = tree["namedVariants"][0]["variant"]
    extra = tree["namedVariants"][1]["variant"]
    Monstey_Check(
        isinstance(container, dict) and container.get("__type__") == "hclClothContainer",
        "Template cloth has no hclClothContainer",
    )
    Monstey_Check(
        isinstance(extra, dict)
        and extra.get("__type__") == "CExtraHavokData"
        and extra.get("StringTables"),
        "Template cloth has no BoneList table",
    )
    Monstey_Check(len(container["clothDatas"]) == 1, "Template must hold one cloth data")
    cloth = container["clothDatas"][0]
    Monstey_Check(
        [o["__type__"] for o in cloth["operators"]] == Monstey_TEMPLATE_OPERATORS
        and len(cloth["simClothDatas"]) == 1
        and cloth["simClothDatas"][0]["simClothPoses"],
        "Template is not a native bone cloth (skin, move, simulate, bone deform)",
    )
    sets = {c["__type__"] for c in cloth["simClothDatas"][0]["staticConstraintSets"]}
    for name in (
        "hclStandardLinkConstraintSet",
        "hclLocalRangeConstraintSet",
        "hclTransitionConstraintSet",
        "hclStretchLinkConstraintSet",
    ):
        Monstey_Check(name in sets, "Template cloth lacks " + name)
    return container, extra, cloth


def Monstey_GenerateCloth(
    template_blob,
    x,
    tri,
    pins,
    skin,
    driven,
    skeleton,
    settings=None,
    collidables=None,
    bend_donor_blob=None,
    shape_donors=(),
    max_distance=None,
    buffer_name="Monstey_cloth_sim",
    hash_donors=(),
    complete_hashes=True,
):
    """Generate a bone cloth.

    x: (n, 3) model-space metres; tri: (T, 3); pins: pinned particle indices;
    skin: per particle [(Havok bone index, real weight)] at rest; driven: Havok
    indices of the bones written by the cloth (BoneList, in that order);
    skeleton: Monstey_SkeletonHavok result; collidables: [dict(collidable=<tree
    dict>, bone=hk index, offset=16 floats)] where a collidable dict may come from
    another cloth tree (its shape type is grafted from shape_donors); max_distance:
    per-particle local range or None (0.10 m + distance along edges to a pin).
    Returns (Monstey_Tag0, report)."""
    s = dict(Monstey_DEFAULT_SETTINGS, **(settings or {}))
    x = np.asarray(x, float)
    tri = np.asarray(tri, int)
    n, T = len(x), len(tri)
    Monstey_Check(x.ndim == 2 and x.shape[1] == 3 and np.isfinite(x).all(), "Invalid particles")
    Monstey_Check(3 <= n <= Monstey_MAX_PARTICLES, "Cloth particle count outside 3..1024")
    Monstey_Check(
        tri.ndim == 2 and tri.shape[1] == 3 and T > 0 and tri.min() >= 0 and tri.max() < n,
        "Invalid cloth triangles",
    )
    Monstey_Check(
        len(np.unique(tri)) == n, "Every cloth particle must belong to a triangle"
    )
    pins = sorted(set(int(f) for f in pins))
    Monstey_Check(pins and all(0 <= f < n for f in pins), "Pin at least one particle")
    Monstey_Check(len(pins) < n, "At least one cloth particle must stay free")
    Monstey_Check(len(skin) == n, "Every particle needs body skin weights")
    nt = skeleton["count"]
    driven = [int(b) for b in driven]
    Monstey_Check(driven and len(set(driven)) == len(driven), "Choose distinct driven bones")
    Monstey_Check(all(0 <= b < nt for b in driven), "Driven bone outside the skeleton")
    names = skeleton["names"]
    Monstey_Check(
        len({names[b] for b in driven}) == len(driven)
        and all(names.count(names[b]) == 1 for b in driven),
        "Driven bone names must be unique in the skeleton (the engine finds them by name)",
    )
    t = Monstey_ParseTag0(template_blob, "Template cloth")
    report = dict(particles=n, triangles=T, pinned=len(pins), grafted_types=[])
    if s["bend"]:
        if not Monstey_HasType(t, "hclBendStiffnessConstraintSet"):
            Monstey_Check(bend_donor_blob is not None, "Bending needs a donor cloth")
            donor = Monstey_ReadOnlyTag0(bend_donor_blob)
            report["grafted_types"] += Monstey_GraftTypes(
                t, donor, ["hclBendStiffnessConstraintSet"]
            )
    collidables = list(collidables or [])
    for entry in collidables:
        shape = entry["collidable"].get("shape") or {}
        shape_type = shape.get("__type__")
        Monstey_Check(shape_type, "Collidable without a shape")
        if not Monstey_HasType(t, shape_type):
            donors = [Monstey_ReadOnlyTag0(blob) for blob in shape_donors]
            donor = next((d for d in donors if Monstey_HasType(d, shape_type)), None)
            Monstey_Check(donor is not None, "No donor carries the shape type " + shape_type)
            report["grafted_types"] += Monstey_GraftTypes(t, donor, [shape_type])
    tree = Monstey_Tree(t)
    container, extra, cloth = Monstey_TemplateParts(tree)
    sim = cloth["simClothDatas"][0]
    Monstey_Check(len(cloth["transformSetDefinitions"]) >= 2, "Template needs two transform sets")
    count = cloth["transformSetDefinitions"][0]["numTransforms"]
    Monstey_Check(
        count == nt,
        "Template cloth declares %d transforms but the skeleton has %d bones" % (count, nt),
    )
    free = np.ones(n, bool)
    free[pins] = False

    # particles
    m, w = Monstey_Masses(x, tri, pins, s["total_mass"])
    sim["particleDatas"] = [
        dict(mass=float(m[i]), invMass=float(w[i]), radius=s["radius"], friction=s["friction"])
        for i in range(n)
    ]
    sim["fixedParticles"] = pins
    sim["simClothPoses"][0]["positions"] = [[float(v) for v in p] + [1.0] for p in x]
    sim["triangleIndices"] = [int(v) for v in tri.reshape(-1)]
    sim["triangleFlips"] = [0] * ((T + 7) // 8)
    sim["perParticlePinchDetectionEnabledFlags"] = [0] * n
    sim["totalMass"] = float(m.sum())
    sim["maxParticleRadius"] = s["radius"]
    sim["simulationInfo"]["globalDampingPerSecond"] = s["damping"]

    # collidables: native pairs (bone, offset)
    Monstey_Check(len(collidables) <= Monstey_MAX_COLLIDABLES, "At most 32 collidables")
    pinching = sim["collidablePinchingDatas"]
    Monstey_Check(pinching, "Template cloth has no collidable pinching data")
    chosen, bones, offsets = [], [], []
    for entry in collidables:
        c = entry["collidable"]
        Monstey_Check(
            all(c.get("name") != other.get("name") for other in chosen),
            "Two collidables share the name " + str(c.get("name")),
        )
        chosen.append(c)
        bones.append(int(entry["bone"]))
        Monstey_Check(0 <= bones[-1] < nt, "Collidable bone outside the skeleton")
        offsets.append([float(v) for v in entry["offset"]])
    # The container inventory is exactly what the simulation uses (natives may
    # list unused ones; a template collidable reused here keeps its content).
    container["collidables"] = list(chosen)
    sim["perInstanceCollidables"] = chosen
    sim["collidableTransformMap"]["transformIndices"] = bones
    sim["collidableTransformMap"]["offsets"] = offsets
    sim["collidablePinchingDatas"] = [copy.deepcopy(pinching[0]) for _ in chosen]
    sim["staticCollisionMasks"] = [
        0 if not free[i] else (1 << len(chosen)) - 1 for i in range(n)
    ]
    report["collidables"] = [
        dict(name=c.get("name"), shape=c["shape"]["__type__"], bone=names[b])
        for c, b in zip(chosen, bones)
    ]

    # constraints
    by_type = {c["__type__"]: c for c in sim["staticConstraintSets"]}
    sets = []
    standard = by_type["hclStandardLinkConstraintSet"]
    E = np.array([e for e in Monstey_Edges(tri) if free[e[0]] or free[e[1]]], int)
    rest = Monstey_Lengths(x, E)
    stiff = Monstey_LinkStiffness(s["link_stiffness"], w, E)
    standard["links"] = [
        dict(particleA=int(a), particleB=int(b), restLength=float(r), stiffness=float(k))
        for (a, b), r, k in zip(E, rest, stiff)
    ]
    sets.append(standard)
    local_range = by_type["hclLocalRangeConstraintSet"]
    template_local = local_range["localConstraints"][0]
    if max_distance is None:
        geodesic, _ = Monstey_Geodesic(x, tri, pins)
        Monstey_Check(np.isfinite(geodesic).all(), "Every particle must be connected to a pin")
        max_distance = 0.10 + geodesic
    max_distance = np.asarray(max_distance, float)
    local_range["localConstraints"] = [
        dict(
            particleIndex=i,
            referenceVertex=i,
            maximumDistance=float(max_distance[i]),
            maxNormalDistance=template_local["maxNormalDistance"],
            minNormalDistance=template_local["minNormalDistance"],
        )
        for i in range(n)
        if free[i]
    ]
    local_range["referenceMeshBufferIdx"] = 0
    sets.append(local_range)
    transition = by_type["hclTransitionConstraintSet"]
    d0 = transition["perParticleData"][0]
    transition["perParticleData"] = [
        dict(
            particleIndex=i,
            referenceVertex=i,
            toAnimDelay=d0["toAnimDelay"],
            toSimDelay=d0["toSimDelay"],
            toSimMaxDistance=d0["toSimMaxDistance"],
        )
        for i in range(n)
    ]
    transition["referenceMeshBufferIdx"] = 0
    sets.append(transition)
    stretch = by_type["hclStretchLinkConstraintSet"]
    S = Monstey_StretchLinks(x, tri, pins)
    stretch["links"] = [
        dict(particleA=int(a), particleB=int(b), restLength=float(r), stiffness=s["stretch_stiffness"])
        for (a, b), r in zip(S, Monstey_Lengths(x, S))
    ]
    sets.append(stretch)
    execution = [1, 0, 0, 0]
    if s["bend"]:
        H = np.array([h for h in Monstey_Hinges(tri) if free[h[0]] or free[h[1]]], int).reshape(-1, 4)
        P = Monstey_BendWeights(x, H)
        bs = Monstey_BendStiffness(s["bend_stiffness"], w, H, P)
        sets.append(
            {
                "__type__": "hclBendStiffnessConstraintSet",
                "name": "BendStiffness Constraint",
                "type": 0,
                "maxRestPoseHeightSq": 0.0,
                "clampBendStiffness": 0,
                "useRestPoseConfig": 0,
                "links": [
                    dict(
                        weightA=float(p[0]),
                        weightB=float(p[1]),
                        weightC=float(p[2]),
                        weightD=float(p[3]),
                        bendStiffness=float(k),
                        restCurvature=0.0,
                        particleA=int(h[0]),
                        particleB=int(h[1]),
                        particleC=int(h[2]),
                        particleD=int(h[3]),
                    )
                    for h, p, k in zip(H, P, bs)
                ],
            }
        )
        execution.append(4)
        report["bend_links"] = len(H)
    execution += [3, -1, 2]
    sim["staticConstraintSets"] = sets
    report.update(standard_links=len(E), stretch_links=len(S), local_range=int(free.sum()))

    # particle skin (buffer 0, one vertex per particle)
    skin_bones = sorted({int(b) for row in skin for b, _ in row})
    Monstey_Check(all(0 <= b < nt for b in skin_bones), "Skin bone outside the skeleton")
    local_bone = {b: k for k, b in enumerate(skin_bones)}
    normals = Monstey_Normals(x, tri)
    vertices, locals_ = {}, {}
    for i in range(n):
        row = [(int(b), p) for b, p in skin[i] if p > 0]
        Monstey_Check(row, "Particle %d has no positive skin weight" % i)
        row.sort(key=lambda z: -z[1])
        Monstey_Check(len(row) <= 4, "At most four skin influences per particle")
        vertices[i] = (
            [local_bone[b] for b, _ in row],
            Monstey_ByteWeights([p for _, p in row]) if len(row) > 1 else [255],
        )
        locals_[i] = {"localPosition": x[i], "localNormal": normals[i]}
    od, packed = Monstey_EncodeDeformer(vertices, locals_, "PN", partial=0)
    ops = cloth["operators"]
    skin_op = ops[0]
    skin_op["transformSubset"] = skin_bones
    skin_op["boneFromSkinMeshTransforms"] = [
        Monstey_ToColumns(np.linalg.inv(skeleton["rest"][b])) for b in skin_bones
    ]
    skin_op["objectSpaceDeformer"] = od
    skin_op["localPNs"] = packed
    skin_op["localUnpackedPNs"] = []
    skin_op["outputBufferIndex"] = 0
    Monstey_TransformUsage(skin_op["usedTransformSets"][0], read=skin_bones, count=nt)
    buffers = cloth["bufferDefinitions"]
    buffers[0]["numVertices"] = n
    buffers[0]["name"] = buffer_name
    buffers[1]["numVertices"] = n
    buffers[1]["numTriangles"] = T

    # move fixed particles, simulate
    ops[1]["vertexParticlePairs"] = [dict(vertexIndex=i, particleIndex=i) for i in pins]
    simulate = ops[2]
    simulate["simulateOpConfigs"][0]["constraintExecution"] = execution
    simulate["simulateOpConfigs"][0]["subSteps"] = int(s["substeps"])
    collision_bones = sorted(set(bones))
    Monstey_TransformUsage(simulate["usedTransformSets"][0], read=collision_bones, count=nt, both=True)

    # bone bridge: each driven bone follows its three nearest triangles
    bridge = ops[3]
    pairs, starts = [], [0] * (nt + 1)
    centres = x[tri].mean(1)
    per_bone = {}
    for b in driven:
        Rb = skeleton["rest"][b]
        d = np.linalg.norm(centres - Rb[:3, 3], axis=1)
        nearest = np.argsort(d)[:3]
        pw = 1.0 / np.maximum(d[nearest], 1e-4)
        pw /= pw.sum()
        per_bone[b] = sorted([(float(p), int(k)) for p, k in zip(pw, nearest)], reverse=True)
    k = 0
    for b in range(nt):
        starts[b] = k
        for p, ti in per_bone.get(b, []):
            L = np.linalg.inv(Monstey_TriangleFrame(x[tri[ti]])) @ skeleton["rest"][b]
            pairs.append(dict(localBoneTransform=Monstey_ToColumns(L), weight=p, triangleIndex=ti))
            k += 1
    starts[nt] = k
    bridge["triangleBonePairs"] = pairs
    bridge["triangleBoneStartForBone"] = starts
    Monstey_TransformUsage(bridge["usedTransformSets"][0], written=driven, count=nt)
    extra["StringTables"][0]["Data"] = [names[b] for b in driven]
    report["driven_bones"] = [names[b] for b in driven]
    report["bone_distance_to_cloth_m"] = {
        names[b]: float(np.min(np.linalg.norm(x - skeleton["rest"][b][:3, 3], axis=1))) for b in driven
    }
    report["skin_bones"] = [names[b] for b in skin_bones]

    # state
    state = cloth["clothStateDatas"][0]
    a0 = [u for u in state["usedTransformSets"] if u["transformSetIndex"] == 0]
    a1 = [u for u in state["usedTransformSets"] if u["transformSetIndex"] == 1]
    Monstey_Check(a0 and a1, "Template cloth state lacks transform set usage")
    Monstey_TransformUsage(
        a0[0], read=sorted(set(skin_bones) | set(collision_bones)), count=nt, read_second=collision_bones
    )
    Monstey_TransformUsage(a1[0], written=driven, count=nt)
    report["settings"] = {k: s[k] for k in sorted(s)}
    report["constraint_execution"] = execution
    built = Monstey_Build(t, tree)
    report["completed_type_hashes"] = []
    if complete_hashes:
        donors = [Monstey_ReadOnlyTag0(blob) for blob in hash_donors]
        report["completed_type_hashes"] = Monstey_CompleteHashes(built, donors)
    return built, report


# ----------------------------------------------------------------------------- inspection


def Monstey_ClothSummary(blob):
    t = Monstey_ReadOnlyTag0(blob)
    tree = Monstey_Tree(t)
    variants = {v.get("name"): v.get("variant") for v in tree.get("namedVariants", [])}
    container = next(
        (v for v in variants.values() if isinstance(v, dict) and v.get("__type__") == "hclClothContainer"),
        None,
    )
    Monstey_Check(container is not None, "Cloth has no hclClothContainer")
    extra = next(
        (v for v in variants.values() if isinstance(v, dict) and v.get("__type__") == "CExtraHavokData"),
        None,
    )
    bonelist = []
    if extra and extra.get("StringTables"):
        bonelist = [x for x in (extra["StringTables"][0].get("Data") or []) if isinstance(x, str)]
    datas = []
    for cd in container["clothDatas"]:
        ops = [o["__type__"] for o in cd["operators"]]
        datas.append(
            dict(
                name=cd.get("name"),
                operators=ops,
                particles=[len(sim["particleDatas"]) for sim in cd["simClothDatas"]],
                transforms=[d["numTransforms"] for d in cd["transformSetDefinitions"]],
            )
        )
    is_template = len(datas) == 1 and datas[0]["operators"] == Monstey_TEMPLATE_OPERATORS
    drives_bones = any("hclMeshBoneDeformOperator" in d["operators"] for d in datas)
    return dict(
        sha256=hashlib.sha256(blob).hexdigest(),
        bytes=len(blob),
        cloth_datas=datas,
        bonelist=bonelist,
        kind="bone" if drives_bones else "vertex",
        bone_template=is_template,
        has_bend_type=Monstey_HasType(t, "hclBendStiffnessConstraintSet"),
        collidables=[c.get("name") for c in container["collidables"]],
        types=len(t.types) - 1,
        roundtrip_exact=t.to_bytes() == bytes(blob),
    )


def Monstey_InspectClothSkel(skel):
    """Every cloth slot of a SKEL17 with its role for cloth generation."""
    raw = bytes(skel)
    section = Monstey_SkelCloth(raw)
    skeleton = Monstey_SkeletonHavok(raw)
    slots = []
    for i, blob in enumerate(section.blobs):
        summary = Monstey_ClothSummary(blob)
        summary.update(index=i, name=section.name(i, raw))
        slots.append(summary)
    templates = [
        s["index"]
        for s in slots
        if s["bone_template"] and all(t == skeleton["count"] for d in s["cloth_datas"] for t in d["transforms"])
    ]
    vertex = [s["index"] for s in slots if s["kind"] == "vertex"]
    return dict(
        sha256=hashlib.sha256(raw).hexdigest(),
        bones=skeleton["count"],
        slots=slots,
        template_slots=templates,
        default_template=templates[0] if templates else None,
        default_replace=vertex[0] if vertex else (templates[0] if templates else None),
        bend_donor_slots=[s["index"] for s in slots if s["has_bend_type"]],
    )


# ----------------------------------------------------------------------------- collidables


def Monstey_ShapeSegment(shape):
    """(start, end, start radius, end radius) of a capsule in collidable space."""
    kind = shape.get("__type__")
    if kind == "hclCapsuleShape":
        r = float(shape["radius"])
        return np.array(shape["start"][:3]), np.array(shape["end"][:3]), r, r
    if kind == "hclTaperedCapsuleShape":
        return (
            np.array(shape["small"][:3]),
            np.array(shape["big"][:3]),
            float(shape["smallRadius"]),
            float(shape["bigRadius"]),
        )
    return None


def Monstey_SegmentDistance(points, a, b):
    ab = b - a
    length2 = float(ab @ ab)
    u = np.clip(((points - a) @ ab) / length2, 0, 1) if length2 > 1e-20 else np.zeros(len(points))
    closest = a + u[:, None] * ab
    return np.linalg.norm(points - closest, axis=1), u


def Monstey_NativeCollidables(sources, skeleton):
    """Collidables of native cloths with their native bone and offset.

    sources: [(cloth blob, source skeleton)]; bones are matched by name and must
    share their rest pose with the target skeleton. The cloth with the most
    simulated collidables comes first, so one authored set stays consistent; a
    name already taken (case-insensitive) is skipped."""
    parsed = []
    for order, (blob, source_skeleton) in enumerate(sources):
        tree = Monstey_Tree(Monstey_ReadOnlyTag0(blob))
        container = tree["namedVariants"][0]["variant"]
        if not isinstance(container, dict) or "clothDatas" not in container:
            continue
        sims = [sim for cd in container["clothDatas"] for sim in cd["simClothDatas"]]
        used = sum(len(sim["perInstanceCollidables"]) for sim in sims)
        parsed.append((-used, order, blob, source_skeleton, sims))
    parsed.sort(key=lambda z: (z[0], z[1]))
    found, seen = [], set()
    for _, _, blob, source_skeleton, sims in parsed:
        for sim in sims:
            mapping = sim["collidableTransformMap"]
            for c, bone, offset in zip(
                sim["perInstanceCollidables"], mapping["transformIndices"], mapping["offsets"]
            ):
                name = c.get("name")
                key = str(name).casefold()
                if key in seen or Monstey_ShapeSegment(c.get("shape") or {}) is None:
                    continue
                bone_name = source_skeleton["names"][bone]
                if bone_name not in skeleton["names"]:
                    continue
                target = skeleton["names"].index(bone_name)
                if not np.allclose(
                    skeleton["rest"][target], source_skeleton["rest"][bone], atol=1e-4
                ):
                    continue
                seen.add(key)
                found.append(dict(collidable=c, bone=target, offset=list(offset), name=name, source=blob))
    return found


def Monstey_SelectCollidables(candidates, skeleton, x, free, particle_radius, reach=0.30):
    """Keep capsules within reach of the cloth that do not cut it at rest (max 32)."""
    kept, rejected = [], []
    points = np.asarray(x, float)[np.asarray(free, bool)]
    for entry in candidates:
        a, b, ra, rb = Monstey_ShapeSegment(entry["collidable"]["shape"])
        M = skeleton["rest"][entry["bone"]] @ Monstey_Columns(entry["offset"])
        wa = M[:3, :3] @ a + M[:3, 3]
        wb = M[:3, :3] @ b + M[:3, 3]
        distance, u = Monstey_SegmentDistance(points, wa, wb)
        clearance = distance - (ra + (rb - ra) * u) - particle_radius
        nearest = float(clearance.min()) if len(clearance) else float("inf")
        record = dict(name=entry["name"], bone=skeleton["names"][entry["bone"]], clearance_m=nearest)
        if nearest < -0.005:
            rejected.append(dict(record, reason="cuts the cloth at rest"))
        elif nearest > reach:
            rejected.append(dict(record, reason="farther than %.2f m" % reach))
        else:
            kept.append((nearest, entry, record))
    kept.sort(key=lambda z: z[0])
    for _, _, record in kept[Monstey_MAX_COLLIDABLES:]:
        rejected.append(dict(record, reason="beyond the 32 nearest"))
    kept = kept[:Monstey_MAX_COLLIDABLES]
    return [entry for _, entry, _ in kept], [record for _, _, record in kept], rejected


# ----------------------------------------------------------------------------- verification


def Monstey_VerifyCloth(blob, skeleton, driven, x, pins):
    """Re-read a generated cloth and check it as the engine uses it."""
    checks = []

    def check(name, ok, detail=None):
        checks.append(dict(name=name, passed=bool(ok), detail=detail))

    t = Monstey_ParseTag0(blob, "Generated cloth")
    check("TAG0 rewrites byte-for-byte", t.to_bytes() == bytes(blob))
    check("No undecoded DATA bytes", t.uncovered_data_bytes == 0, t.uncovered_data_bytes)
    unhashed = [t.type_name(ti) for ti in sorted(Monstey_ActiveTypes(t)) if not t.types[ti].hash]
    check("Every active type has its THSH hash, as in every native cloth", not unhashed, unhashed[:8])
    kinds = {}
    for i in range(1, len(t.objects)):
        o = t.objects[i]
        for v in o.get("values", ()):
            refs = []
            t._references(o["type"], v, refs)
            for target, kind in refs:
                kinds.setdefault(target, set()).add(kind)
    bad_flags = [
        i
        for i, ks in kinds.items()
        if (ks & {Monstey_KIND_ARRAY, Monstey_KIND_STRING} and t.objects[i]["flags"] != 0x20)
        or (Monstey_KIND_POINTER in ks and t.objects[i]["flags"] != 0x10)
    ]
    check("ITEM flags: arrays 0x20, pointed objects 0x10", not bad_flags, bad_flags[:8])
    tree = Monstey_Tree(t)
    container, extra, cloth = Monstey_TemplateParts(tree)
    sim = cloth["simClothDatas"][0]
    check(
        "Transform count equals skeleton bones",
        all(d["numTransforms"] == skeleton["count"] for d in cloth["transformSetDefinitions"]),
    )
    sims = len(cloth["simClothDatas"])
    check(
        "Simulation buffers point at their own simulation (subType)",
        all(b["subType"] < sims for b in cloth["bufferDefinitions"] if b["type"] == 1),
    )
    names = skeleton["names"]
    table = extra["StringTables"][0]
    check(
        "BoneList lists the driven bones",
        table.get("desc") == "BoneList" and list(table["Data"]) == [names[b] for b in driven],
        table.get("desc"),
    )
    masses = np.array([p["mass"] for p in sim["particleDatas"]])
    inverse = np.array([p["invMass"] for p in sim["particleDatas"]])
    free = np.ones(len(masses), bool)
    free[list(sim["fixedParticles"])] = False
    check(
        "Masses: free m x 1/m = 1, pinned 0, sum = total",
        np.allclose(masses[free] * inverse[free], 1, atol=1e-5)
        and not masses[~free].any()
        and not inverse[~free].any()
        and abs(masses.sum() - sim["totalMass"]) <= 1e-4 * max(1.0, sim["totalMass"]),
    )
    check("Pinned particles as requested", list(sim["fixedParticles"]) == sorted(set(pins)))
    positions = np.array(sim["simClothPoses"][0]["positions"])[:, :3]
    check("Rest pose equals the simulation mesh", np.allclose(positions, x, atol=1e-6))
    skin_op = cloth["operators"][0]
    decoded = Monstey_DecodeDeformer(skin_op)
    matrices = {
        k: skeleton["rest"][b] @ Monstey_Columns(skin_op["boneFromSkinMeshTransforms"][k])
        for k, b in enumerate(skin_op["transformSubset"])
    }
    skinned = Monstey_ApplyDeformer(decoded, matrices)
    error = max(float(np.linalg.norm(skinned[i] - positions[i])) for i in range(len(positions)))
    check("Particle skin at rest lands on the particles", error <= 2e-4, error)
    bridge = cloth["operators"][3]
    tri = np.array(sim["triangleIndices"]).reshape(-1, 3)
    starts = bridge["triangleBoneStartForBone"]
    worst = 0.0
    for b in driven:
        M = np.zeros((4, 4))
        for pair in bridge["triangleBonePairs"][starts[b] : starts[b + 1]]:
            frame = Monstey_TriangleFrame(positions[tri[pair["triangleIndex"]]])
            M += pair["weight"] * frame @ Monstey_Columns(pair["localBoneTransform"])
        worst = max(worst, float(np.abs(M - skeleton["rest"][b]).max()))
    check("Bone bridge at rest equals the SKEL rest pose", worst <= 1e-4, worst)
    written = Monstey_BitIndices(
        bridge["usedTransformSets"][0]["transformSetUsage"]["perComponentTransformTrackers"][0][
            "written"
        ]["storage"]["words"]
    )
    check("Bridge writes exactly the driven bones", sorted(written) == sorted(driven))
    links = sim["staticConstraintSets"][0]["links"]
    lengths = [abs(l["restLength"] - np.linalg.norm(positions[l["particleA"]] - positions[l["particleB"]])) for l in links]
    check("Link rest lengths match the rest pose", max(lengths, default=0) <= 1e-5)
    return dict(passed=all(c["passed"] for c in checks), checks=checks)


# ----------------------------------------------------------------------------- SKEL writer


def Monstey_WriteClothSkel(skel, slot, cloth_blob, driven, skeleton=None):
    """Replace one cloth record and make the driven bones inactive. Returns (bytes, report)."""
    raw = bytes(skel)
    skeleton = skeleton or Monstey_SkeletonHavok(raw)
    section = Monstey_SkelCloth(raw)
    Monstey_Check(0 <= slot < len(section.blobs), "Cloth slot outside the SKEL")
    driven_set = set(driven)
    for b in range(skeleton["count"]):
        p = skeleton["parents"][b]
        Monstey_Check(
            not (p in driven_set and b not in driven_set),
            "Driven bone " + (skeleton["names"][p] if p >= 0 else "?") + " has an animated child "
            + skeleton["names"][b],
        )
    old_blobs = list(section.blobs)
    section.blobs[slot] = bytes(cloth_blob)
    out = bytearray(section.to_bytes())
    flipped = []
    for b in driven:
        at = skeleton["record_offsets"][b] + 4
        Monstey_Check(out[at] in (0, 1), "Invalid SKEL activity byte")
        if out[at] == 1:
            out[at] = 0
            flipped.append(skeleton["names"][b])
    out = bytes(out)
    again = Monstey_SkelCloth(out)
    check_skeleton = Monstey_SkeletonHavok(out)
    Monstey_Check(again.blobs[slot] == bytes(cloth_blob), "Written cloth record differs")
    Monstey_Check(
        all(again.blobs[i] == old_blobs[i] for i in range(len(old_blobs)) if i != slot),
        "Another cloth record changed",
    )
    Monstey_Check(again.names == section.names, "Cloth names changed")
    before = section.before
    differences = [i for i in range(len(before)) if raw[i] != out[i]]
    Monstey_Check(
        len(differences) == len(flipped)
        and all(raw[i] == 1 and out[i] == 0 for i in differences),
        "Bytes before the cloth section changed beyond activity flags",
    )
    Monstey_Check(raw.endswith(section.after) and out.endswith(section.after), "SKEL tail changed")
    Monstey_Check(
        check_skeleton["names"] == skeleton["names"]
        and np.allclose(check_skeleton["rest"], skeleton["rest"])
        and all(check_skeleton["active"][b] == 0 for b in driven),
        "SKEL bones changed beyond activity flags",
    )
    return out, dict(
        source_sha256=hashlib.sha256(raw).hexdigest(),
        output_sha256=hashlib.sha256(out).hexdigest(),
        bytes=len(out),
        slot=slot,
        slot_name=section.name(slot, raw),
        replaced_cloth_sha256=hashlib.sha256(old_blobs[slot]).hexdigest(),
        cloth_sha256=hashlib.sha256(cloth_blob).hexdigest(),
        inactivated_bones=flipped,
        already_inactive=[skeleton["names"][b] for b in driven if skeleton["names"][b] not in flipped],
        other_cloth_records_byte_exact=True,
        bytes_before_section_changed=len(differences),
    )


def Monstey_BuildClothSkel(
    skel,
    x,
    tri,
    pins,
    skin,
    driven,
    settings=None,
    slot=None,
    template_slot=None,
    collision_skels=(),
):
    """Complete request: template, donors and collidables from the given SKEL
    files, generation, verification and the new SKEL bytes."""
    raw = bytes(skel)
    info = Monstey_InspectClothSkel(raw)
    skeleton = Monstey_SkeletonHavok(raw)
    section = Monstey_SkelCloth(raw)
    template_slot = info["default_template"] if template_slot is None else int(template_slot)
    Monstey_Check(
        template_slot is not None and template_slot in info["template_slots"],
        "This SKEL has no native bone cloth (a belt) to use as the template",
    )
    slot = info["default_replace"] if slot is None else int(slot)
    Monstey_Check(slot is not None and 0 <= slot < len(section.blobs), "Choose a cloth slot")
    s = dict(Monstey_DEFAULT_SETTINGS, **(settings or {}))
    sources = [(section.blobs[template_slot], skeleton)]
    sources += [(blob, skeleton) for i, blob in enumerate(section.blobs) if i != template_slot]
    for extra in collision_skels:
        extra = bytes(extra)
        extra_skeleton = Monstey_SkeletonHavok(extra)
        sources += [(blob, extra_skeleton) for blob in Monstey_SkelCloth(extra).blobs]
    x = np.asarray(x, float)
    free = np.ones(len(x), bool)
    free[list(pins)] = False
    candidates = Monstey_NativeCollidables(sources, skeleton)
    chosen, kept, rejected = Monstey_SelectCollidables(
        candidates, skeleton, x, free, s["radius"]
    )
    donor = next(
        (section.blobs[i] for i in info["bend_donor_slots"] if i != template_slot), None
    )
    if donor is None:
        for extra in collision_skels:
            for blob in Monstey_SkelCloth(bytes(extra)).blobs:
                if Monstey_HasType(Monstey_ReadOnlyTag0(blob), "hclBendStiffnessConstraintSet"):
                    donor = blob
                    break
            if donor is not None:
                break
    warnings = []
    if s["bend"] and donor is None:
        s["bend"] = False
        warnings.append("No cloth in the given SKEL files carries bending: generated without bending.")
    t, report = Monstey_GenerateCloth(
        section.blobs[template_slot],
        x,
        tri,
        pins,
        skin,
        driven,
        skeleton,
        settings=s,
        collidables=chosen,
        bend_donor_blob=donor,
        shape_donors=[blob for blob, _ in sources],
        hash_donors=[blob for blob, _ in sources],
    )
    cloth_blob = t.to_bytes()
    verification = Monstey_VerifyCloth(cloth_blob, skeleton, driven, x, pins)
    Monstey_Check(verification["passed"], "Generated cloth failed verification: " + str(
        [c for c in verification["checks"] if not c["passed"]]
    ))
    out, write = Monstey_WriteClothSkel(raw, slot, cloth_blob, driven, skeleton)
    far = {k: v for k, v in report["bone_distance_to_cloth_m"].items() if v > 0.15}
    if far:
        warnings.append(
            "Driven bones far from the cloth amplify motion errors: "
            + ", ".join("%s %.2f m" % kv for kv in sorted(far.items()))
        )
    if len(x) > Monstey_LARGEST_NATIVE_PARTICLES:
        warnings.append("More particles than the largest native cloth (454).")
    replaced = info["slots"][slot]
    if replaced["kind"] == "vertex":
        warnings.append(
            "The replaced native cloth '" + replaced["name"] + "' drew its own mesh; that mesh disappears."
        )
    if slot == template_slot:
        warnings.append("The native bone cloth used as template is replaced; its bones stop moving.")
    return out, dict(
        operation="build_cloth_skel",
        skel=write,
        template_slot=template_slot,
        template_name=info["slots"][template_slot]["name"],
        replaced_slot=slot,
        replaced_name=replaced["name"],
        replaced_kind=replaced["kind"],
        bend_donor=hashlib.sha256(donor).hexdigest() if (donor is not None and s["bend"]) else None,
        generation=report,
        collidables_kept=kept,
        collidables_rejected=rejected,
        verification=verification,
        warnings=warnings,
        runtime_verified=False,
    )
