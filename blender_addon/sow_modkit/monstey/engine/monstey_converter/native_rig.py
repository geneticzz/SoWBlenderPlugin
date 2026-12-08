"""Bounded native rig import for MMSH17 with optional matching SKEL17 names.

Mesh bone records store global bind transforms in centimetres, not parent-local
transforms. Mesh skin palettes address Havok sibling-block order. Source records
and SKEL names use source/preorder order, so the explicit permutation matters.
This module reads templates only. It never generates a native skeleton.
"""

from __future__ import annotations
import hashlib
import math
import struct
from pathlib import Path
import numpy as np
from .gltf import Monstey_Check
from .native_mesh import Monstey_ReadMesh

Monstey_MAX_FILE = 512 * 1024 * 1024


def Monstey_Raw(path, kind):
    p = Path(path).resolve()
    Monstey_Check(p.is_file(), kind + " file does not exist", "NOT_FOUND")
    Monstey_Check(
        p.stat().st_size <= Monstey_MAX_FILE,
        kind + " exceeds 512 MiB",
        "LIMIT_EXCEEDED",
    )
    return p, p.read_bytes()


def Monstey_Quaternion(q):
    values = np.array(q, dtype=np.float64)
    norm = np.linalg.norm(values)
    Monstey_Check(
        np.isfinite(values).all() and norm > 1e-8 and abs(norm - 1) < 1e-3,
        "Native bind quaternion is invalid",
    )
    x, y, z, w = values / norm
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def Monstey_ReadSkel(path):
    """Read only the bounded name and37-byte bone records of native SKEL17."""
    p, raw = Monstey_Raw(path, "SKEL")
    Monstey_Check(len(raw) >= 96, "Truncated SKEL header")
    h = struct.unpack_from("<4s17I6f", raw)
    Monstey_Check(h[:2] == (b"SKEL", 17), "Expected SKEL version 17")
    count = h[10]
    Monstey_Check(0 < count <= 256, "SKEL bone count outside MMSH palette limits")
    at = 96
    Monstey_Check(
        h[8] <= (len(raw) - 96) // 4, "SKEL animation table count exceeds file"
    )
    for _ in range(h[8]):
        Monstey_Check(at + 4 <= len(raw), "Truncated SKEL prefix table")
        n = struct.unpack_from("<I", raw, at)[0]
        at += 4
        Monstey_Check(
            n <= (len(raw) - at) // 14, "SKEL prefix record extent exceeds file"
        )
        at += 14 * n
    Monstey_Check(
        at + 4 <= len(raw) and struct.unpack_from("<I", raw, at)[0] == 0xDCDCFF00,
        "Missing SKEL string marker",
    )
    strings = at + 4
    end = strings + h[3]
    Monstey_Check(
        strings <= end <= len(raw) and count <= (len(raw) - end) // 37,
        "SKEL strings/bones exceed file",
    )
    at = end
    rows = []
    stack = []
    for i in range(count):
        offset, active, *values = struct.unpack_from("<IB3f4fI", raw, at)
        at += 37
        Monstey_Check(offset < h[3], "SKEL name offset outside string table")
        start = strings + offset
        stop = raw.find(b"\0", start, end)
        Monstey_Check(stop >= start, "Unterminated SKEL bone name")
        try:
            name = raw[start:stop].decode("utf-8")
        except UnicodeError as error:
            raise ValueError("Invalid UTF-8 SKEL bone name") from error
        Monstey_Check(name and "\x00" not in name, "Empty native bone name")
        translation = values[:3]
        quaternion = values[3:7]
        children = values[7]
        Monstey_Check(
            active in (0, 1) and children <= count - i - 1,
            "Invalid SKEL activity or child count",
        )
        Monstey_Check(
            all(math.isfinite(x) for x in translation + quaternion),
            "Nonfinite SKEL bind transform",
        )
        Monstey_Quaternion(quaternion)
        while stack and stack[-1][1] == 0:
            stack.pop()
        parent = stack[-1][0] if stack else -1
        if stack:
            stack[-1][1] -= 1
        rows.append(
            dict(
                source_index=i,
                name=name,
                active=bool(active),
                translation_cm=translation,
                quaternion_xyzw=quaternion,
                child_count=children,
                parent_source_index=parent,
            )
        )
        if children:
            stack.append([i, children])
    Monstey_Check(
        all(remaining == 0 for _, remaining in stack),
        "SKEL hierarchy ends before all children are present",
    )
    return dict(
        type="SKEL17", path=str(p), sha256=hashlib.sha256(raw).hexdigest(), bones=rows
    )


def Monstey_ReadRig(mesh_path, skel_path=None):
    """Return native global bind matrices and the exact source-to-HK permutation."""
    p, raw = Monstey_Raw(mesh_path, "MMSH")
    mesh = Monstey_ReadMesh(raw)
    count = mesh["fields"][16]
    rows = []
    children = {i: [] for i in range(-1, count)}
    Monstey_Check(len(mesh["bones"]) == 4 + count * 40, "Native bone extent mismatch")
    for i in range(count):
        bone_id, parent, child_count, *values = struct.unpack_from(
            "<IhH3f4ff", mesh["bones"], 4 + 40 * i
        )
        translation = values[:3]
        quaternion = values[3:7]
        scale = values[7]
        Monstey_Check(
            -1 <= parent < count and parent != i, "Native bone parent outside hierarchy"
        )
        Monstey_Check(child_count <= count - 1, "Native child count outside hierarchy")
        Monstey_Check(
            all(math.isfinite(x) for x in translation + quaternion + [scale]),
            "Nonfinite native bind transform",
        )
        Monstey_Check(scale > 0, "Native bind scale must be positive")
        Monstey_Quaternion(quaternion)
        rows.append(
            dict(
                source_index=i,
                bone_id=bone_id,
                parent_source_index=parent,
                child_count=child_count,
                translation_cm=translation,
                quaternion_xyzw=quaternion,
                scale=scale,
            )
        )
        children[parent].append(i)
    roots = children[-1]
    Monstey_Check(roots, "Native rig has no root")
    order = list(roots)
    visited = set()
    active = set()

    def walk(i):
        Monstey_Check(i not in active, "Native bone hierarchy contains a cycle")
        Monstey_Check(i not in visited, "Native hierarchy repeats a bone")
        active.add(i)
        visited.add(i)
        Monstey_Check(
            len(children[i]) == rows[i]["child_count"],
            "Native child counts disagree with parent records",
        )
        order.extend(children[i])
        for child in children[i]:
            walk(child)
        active.remove(i)

    for i in roots:
        walk(i)
    Monstey_Check(
        sorted(order) == list(range(count)) and len(visited) == count,
        "Native hierarchy contains disconnected or cyclic bones",
    )
    source_to_hk = [0] * count
    for hk, i in enumerate(order):
        source_to_hk[i] = hk
    skel = Monstey_ReadSkel(skel_path) if skel_path else None
    max_translation_error = 0.0
    max_rotation_error = 0.0
    warnings = []
    if skel:
        Monstey_Check(
            len(skel["bones"]) == count,
            "SKEL and MMSH bone counts do not match",
            "RIG_MISMATCH",
        )
        for source, named in zip(rows, skel["bones"]):
            Monstey_Check(
                source["parent_source_index"] == named["parent_source_index"]
                and source["child_count"] == named["child_count"],
                "SKEL and MMSH parent/child hierarchies differ",
                "RIG_MISMATCH",
            )
            delta = max(
                abs(a - b)
                for a, b in zip(source["translation_cm"], named["translation_cm"])
            )
            rotation = min(
                max(
                    abs(a - b)
                    for a, b in zip(source["quaternion_xyzw"], named["quaternion_xyzw"])
                ),
                max(
                    abs(a + b)
                    for a, b in zip(source["quaternion_xyzw"], named["quaternion_xyzw"])
                ),
            )
            max_translation_error = max(max_translation_error, delta)
            max_rotation_error = max(max_rotation_error, rotation)
            Monstey_Check(
                delta <= 2e-5 and rotation <= 2e-5,
                "SKEL and MMSH bind transforms do not match",
                "RIG_MISMATCH",
            )
    else:
        warnings.append(
            "No SKEL supplied: generated names identify native HK indices; transforms and hierarchy still come from MMSH."
        )
    bones = []
    names = set()
    for hk, i in enumerate(order):
        source = rows[i]
        native_name = skel["bones"][i]["name"] if skel else None
        name = native_name or f"Bone_HK_{hk:03d}"
        if name in names:
            warnings.append(
                "Duplicate SKEL names receive an HK suffix; native_name preserves the exact source string."
            )
            name = name + f"__HK_{hk:03d}"
        Monstey_Check(
            name not in names, "Native bone names cannot be uniquely represented"
        )
        names.add(name)
        matrix = np.eye(4)
        matrix[:3, :3] = Monstey_Quaternion(source["quaternion_xyzw"]) * source["scale"]
        matrix[:3, 3] = source["translation_cm"]
        inverse = np.linalg.inv(matrix)
        Monstey_Check(
            np.isfinite(matrix).all() and np.isfinite(inverse).all(),
            "Native bind matrix is singular or nonfinite",
        )
        parent = source["parent_source_index"]
        bones.append(
            dict(
                hk_index=hk,
                **source,
                name=name,
                native_name=native_name,
                parent_hk_index=source_to_hk[parent] if parent >= 0 else -1,
                global_bind_cm=matrix.tolist(),
                inverse_bind_cm=inverse.tolist(),
            )
        )
    return dict(
        type="MMSH17_NATIVE_RIG",
        mesh_path=str(p),
        mesh_sha256=hashlib.sha256(raw).hexdigest(),
        skel_path=skel["path"] if skel else None,
        skel_sha256=skel["sha256"] if skel else None,
        bones=bones,
        bone_count=count,
        hk_to_source=order,
        source_to_hk=source_to_hk,
        units="centimetres",
        coordinate_system="native Y-up; quaternion XYZW",
        joint_index_space="Havok sibling-block indices, directly matching Monstey_ReadParts JOINTS",
        bind_space="global model-space transforms, not parent-local",
        hk_order="All roots, then immediate children in source order, then recurse each child",
        skel_matching_verified=skel is not None,
        max_skel_translation_error_cm=max_translation_error,
        max_skel_rotation_component_error=max_rotation_error,
        warnings=list(dict.fromkeys(warnings)),
        runtime_verified=False,
    )
