"""Template-preserving MMSH v17 skinned mesh writer.
POSITION = SoW centimetres; JOINTS = target HK transform-order indices.
UVs and COLOR0 bytes are native, without flipping or channel conversion.
No SKEL, cloth, material, archive, or game file is authored by this module.
"""

from __future__ import annotations
import copy
import hashlib
import struct
from pathlib import Path
import numpy as np

Monstey_TYPES = {
    1: ("<f4", 2),
    2: ("<f4", 3),
    3: ("<f4", 4),
    4: ("u1", 4),
    9: ("<i2", 2),
    12: ("<f2", 4),
}
Monstey_SEMANTICS = {
    0: "POSITION",
    1: "NORMAL",
    2: "TANGENT",
    3: "BINORMAL",
    4: "UV",
    5: "COLOR",
    6: "WEIGHTS_RAW_U8",
    7: "PALETTE_INDICES",
}


def Monstey_Require(condition, message):
    if not condition:
        raise ValueError(message)


def Monstey_ReadMesh(path):
    """Read bounded native sections, retaining unknown bytes for exact roundtrip."""
    blob = path if isinstance(path, bytes) else Path(path).read_bytes()
    Monstey_Require(len(blob) >= 20, "Truncated MMSH header")
    magic, version, ds, ins, das = struct.unpack_from("<4s4I", blob)
    Monstey_Require(magic == b"MMSH" and version == 17, "Expected MMSH v17")
    Monstey_Require(20 + ds + ins + das == len(blob), "Invalid file extent")
    desc, info, data = (
        blob[20 : 20 + ds],
        blob[20 + ds : 20 + ds + ins],
        blob[20 + ds + ins :],
    )
    Monstey_Require(
        len(desc) >= 12 and len(info) >= 72 and len(data) >= 4, "Truncated section"
    )
    tag, nm, nc = struct.unpack_from("<3I", desc)
    Monstey_Require(tag == 0xEBAEC3FA and nc > 0, "Invalid description")
    dp = 12 + nm * 8
    Monstey_Require(dp + nc * 12 == len(desc), "Invalid description size")
    sizes = [
        list(struct.unpack_from("<" + "I" * nc, desc, dp + k * nc * 4))
        for k in range(3)
    ]
    h = list(struct.unpack_from("<18I", info))
    Monstey_Require(h[0] == 0x1A1541BC and h[3] == nc, "Invalid information section")
    at = 72 + h[1] * 4 + h[2] * 16
    pe = at
    Monstey_Require(at + nc * 48 + h[4] * 40 <= len(info), "Metadata outside section")
    lods = [list(struct.unpack_from("<4I16H", info, at + i * 48)) for i in range(nc)]
    at += nc * 48
    meshes = [list(struct.unpack_from("<10I", info, at + i * 40)) for i in range(h[4])]
    at += h[4] * 40
    ls = at
    Monstey_Require(
        at + 4 <= len(info) and struct.unpack_from("<I", info, at)[0] == 0x8E3E068E,
        "Missing LOD section",
    )
    at += 4 + h[6] * 4 + h[7] * 8 + h[8] * 8
    le = at
    Monstey_Require(
        at + 4 <= len(info) and struct.unpack_from("<I", info, at)[0] == 0x37D749A6,
        "Missing layout section",
    )
    at += 4
    layouts = []
    for _ in range(h[9]):
        Monstey_Require(at + 4 <= len(info), "Truncated layout")
        count = struct.unpack_from("<I", info, at)[0]
        at += 4
        Monstey_Require(
            0 < count <= 64 and at + count * 4 <= len(info), "Invalid attributes"
        )
        layout = [tuple(info[at + i * 4 : at + i * 4 + 4]) for i in range(count)]
        Monstey_Require(
            all(a[0] in (0, 1) and a[1] in Monstey_TYPES for a in layout),
            "Unsupported storage type",
        )
        layouts.append(layout)
        at += count * 4
    bones = info[at:]
    Monstey_Require(
        len(bones) == 4 + h[16] * 40
        and struct.unpack_from("<I", bones)[0] == 0x93D9A424,
        "Invalid bone section",
    )
    Monstey_Require(
        0 < h[16] <= 256 and h[17] == h[16] * 40, "Unsupported skeleton size"
    )
    Monstey_Require(
        sum(lod[3] for lod in lods) == len(meshes), "Submesh count mismatch"
    )
    Monstey_Require(
        struct.unpack_from("<I", data)[0] == 0x95DBDB69
        and 4 + sum(map(sum, sizes)) == len(data),
        "Invalid data size",
    )
    buffers = [[], [], []]
    at = 4
    for k in range(3):
        for size in sizes[k]:
            buffers[k].append(data[at : at + size])
            at += size
    mi = 0
    for ci, lod in enumerate(lods):
        Monstey_Require(
            lod[:3] == [s[ci] for s in sizes], "Descriptor/info sizes disagree"
        )
        used = [0, 0, 0]
        nv = ni = 0
        for m in meshes[mi : mi + lod[3]]:
            Monstey_Require(
                m[9] < len(layouts) and m[2] > 0 and m[4] % 3 == 0 and m[6] <= 256,
                "Invalid submesh",
            )
            stride = sum(
                np.dtype(Monstey_TYPES[a[1]][0]).itemsize * Monstey_TYPES[a[1]][1]
                for a in layouts[m[9]]
            )
            Monstey_Require(
                m[0] == used[0] and m[1] == nv and m[3] == ni and m[5] == used[2],
                "Non-contiguous native offsets unsupported",
            )
            lengths = [m[2] * stride, m[4] * 2, m[6]]
            Monstey_Require(
                all(used[k] + lengths[k] <= sizes[k][ci] for k in range(3)),
                "Submesh range outside stream",
            )
            faces = np.frombuffer(buffers[1][ci], "<u2", m[4], used[1])
            Monstey_Require(
                not faces.size or int(faces.max()) < m[2], "Invalid face index"
            )
            palette = np.frombuffer(buffers[2][ci], "u1", m[6], used[2])
            Monstey_Require(
                not palette.size or int(palette.max()) < h[16], "Invalid skeleton index"
            )
            used = [used[k] + lengths[k] for k in range(3)]
            nv += m[2]
            ni += m[4]
        Monstey_Require(used == [s[ci] for s in sizes], "Unconsumed stream bytes")
        mi += lod[3]
    return dict(
        source_sha256=hashlib.sha256(blob).hexdigest(),
        desc_prefix=desc[:dp],
        fields=h,
        info_prefix=info[72:pe],
        lods=lods,
        meshes=meshes,
        lod_section=info[ls:le],
        layouts=layouts,
        bones=bones,
        buffers=buffers,
        containers=nc,
    )


def Monstey_NativeAllocationInfo(mesh):
    """Mirror native draw and attribute allocations, including disabled connections.

    Engine RVA 4B9015 allocates connectionCount * info+20 draw records.
    RVA 4B9399 replaces container indices from the descriptor's second array;
    RVA 4B9608/4B960D skips every negative mapped index before dereferencing a
    container. Disabled connections retain their original signed descriptor.
    info+40 allocates all four-byte attribute declarations across all layouts.
    """
    h = mesh["fields"]
    material_count = struct.unpack_from("<I", mesh["desc_prefix"], 4)[0]
    Monstey_Require(
        h[2] <= material_count, "Native connection map exceeds descriptor entries"
    )
    mapped = list(
        struct.unpack_from(
            "<" + "i" * h[2], mesh["desc_prefix"], 12 + material_count * 4
        )
    )
    Monstey_Require(
        all(i < 0 or i < len(mesh["lods"]) for i in mapped),
        "Native draw map references an invalid active container",
    )
    counts = [mesh["lods"][i][3] if i >= 0 else 0 for i in mapped]
    draw_capacity = h[2] * h[5]
    attribute_count = sum(len(layout) for layout in mesh["layouts"])
    Monstey_Require(
        draw_capacity <= 0xFFFFFFFF // 128,
        "Native draw allocation exceeds 32-bit byte extent",
    )
    Monstey_Require(
        h[10] <= 0xFFFFFFFF // 4 and attribute_count <= 0xFFFFFFFF // 4,
        "Native attribute allocation exceeds 32-bit byte extent",
    )
    return dict(
        connection_count=h[2],
        descriptor_container_map=mapped,
        disabled_connection_indices=[
            index for index, container in enumerate(mapped) if container < 0
        ],
        referenced_container_submesh_counts=counts,
        declared_max_submeshes_per_connection=h[5],
        required_max_submeshes_per_connection=max(counts, default=0),
        allocated_draw_records=draw_capacity,
        required_draw_records=sum(counts),
        draw_record_bytes=128,
        allocated_draw_bytes=draw_capacity * 128,
        required_draw_bytes=sum(counts) * 128,
        declared_attribute_count=h[10],
        required_attribute_count=attribute_count,
        allocated_attribute_bytes=h[10] * 4,
        required_attribute_bytes=attribute_count * 4,
        draw_allocation_safe=draw_capacity >= sum(counts)
        and h[5] >= max(counts, default=0),
        attribute_allocation_safe=h[10] >= attribute_count,
    )


def Monstey_ValidateNativeAllocations(mesh):
    info = Monstey_NativeAllocationInfo(mesh)
    for part in mesh["meshes"]:
        Monstey_Require(
            1 <= part[2] <= 65535,
            "Native engine reads vertex count as UINT16; maximum is 65535",
        )
        Monstey_Require(
            0 <= part[6] <= 255,
            "Native engine reads palette count as UINT8; maximum is 255",
        )
        Monstey_Require(
            0 <= part[9] <= 255,
            "Native engine reads layout index as UINT8; maximum is 255",
        )
    Monstey_Require(
        info["draw_allocation_safe"],
        "Native draw allocation is smaller than rebuilt submesh writes",
    )
    Monstey_Require(
        info["attribute_allocation_safe"],
        "Native attribute allocation is smaller than rebuilt layout declarations",
    )
    return info


def Monstey_RebuildNativeAllocations(mesh):
    """Recompute allocation metadata after changing submeshes or layouts."""
    before = Monstey_NativeAllocationInfo(mesh)
    mesh["fields"][5] = max(
        mesh["fields"][5], before["required_max_submeshes_per_connection"]
    )
    mesh["fields"][10] = before["required_attribute_count"]
    after = Monstey_ValidateNativeAllocations(mesh)
    return dict(before=before, after=after)


def Monstey_SerializeMesh(mesh):
    """A pristine read/serialize roundtrip preserves every source byte."""
    h = mesh["fields"].copy()
    h[4], h[9] = len(mesh["meshes"]), len(mesh["layouts"])
    sizes = [[len(b) for b in section] for section in mesh["buffers"]]
    desc = mesh["desc_prefix"] + b"".join(
        struct.pack("<" + "I" * len(a), *a) for a in sizes
    )
    layouts = struct.pack("<I", 0x37D749A6)
    for layout in mesh["layouts"]:
        layouts += struct.pack("<I", len(layout)) + bytes(x for a in layout for x in a)
    info = (
        struct.pack("<18I", *h)
        + mesh["info_prefix"]
        + b"".join(struct.pack("<4I16H", *a) for a in mesh["lods"])
        + b"".join(struct.pack("<10I", *a) for a in mesh["meshes"])
        + mesh["lod_section"]
        + layouts
        + mesh["bones"]
    )
    data = struct.pack("<I", 0x95DBDB69) + b"".join(
        b for section in mesh["buffers"] for b in section
    )
    return (
        struct.pack("<4s4I", b"MMSH", 17, len(desc), len(info), len(data))
        + desc
        + info
        + data
    )


def Monstey_ReadParts(mesh):
    """Decode native channels, recovering logical weights and target HK joints."""
    result = []
    mi = 0
    for ci, lod in enumerate(mesh["lods"]):
        parts = []
        for _ in range(lod[3]):
            m = mesh["meshes"][mi]
            mi += 1
            nv, cursor, a = m[2], m[0], {}
            for bi in (0, 1):
                attrs = [v for v in mesh["layouts"][m[9]] if v[0] == bi]
                stride = sum(
                    np.dtype(Monstey_TYPES[v[1]][0]).itemsize * Monstey_TYPES[v[1]][1]
                    for v in attrs
                )
                offset = 0
                for _, typ, attr, channel in attrs:
                    Monstey_Require(attr in Monstey_SEMANTICS, "Unsupported semantic")
                    dtype, width = Monstey_TYPES[typ]
                    name = Monstey_SEMANTICS[attr] + (
                        str(channel) if attr in (4, 5) else ""
                    )
                    values = np.ndarray(
                        (nv, width),
                        dtype=dtype,
                        buffer=mesh["buffers"][0][ci],
                        offset=cursor + offset,
                        strides=(stride, np.dtype(dtype).itemsize),
                    ).copy()
                    if attr == 0:
                        values = values[:, :3].astype(np.float32)
                    elif attr == 4 and typ == 9:
                        values = values.astype(np.float32) / np.float32(32767)
                    a[name] = values
                    offset += np.dtype(dtype).itemsize * width
                cursor += nv * stride
            a["INDICES"] = (
                np.frombuffer(mesh["buffers"][1][ci], "<u2", m[4], m[3] * 2)
                .copy()
                .reshape(-1, 3)
            )
            palette = np.frombuffer(mesh["buffers"][2][ci], "u1", m[6], m[5]).copy()
            if "PALETTE_INDICES" in a:
                Monstey_Require(
                    a["PALETTE_INDICES"].max() < len(palette), "Invalid palette slot"
                )
                a["JOINTS"] = palette[a.pop("PALETTE_INDICES")]
                a["WEIGHTS_U8"] = a.pop("WEIGHTS_RAW_U8")[:, [2, 1, 0, 3]]
            parts.append(a)
        result.append(parts)
    return result


def Monstey_WeightsU8(a, n):
    if "WEIGHTS_U8" in a:
        w = np.asarray(a["WEIGHTS_U8"])
        Monstey_Require(
            w.shape == (n, 4)
            and np.isfinite(w).all()
            and np.equal(w, np.floor(w)).all()
            and np.all((w >= 0) & (w <= 255))
            and np.all(w.sum(1) == 255),
            "Invalid logical WEIGHTS_U8",
        )
        return w.astype(np.uint8)
    w = np.asarray(a["WEIGHTS"], dtype=np.float64)
    Monstey_Require(
        w.shape == (n, 4)
        and np.isfinite(w).all()
        and np.all(w >= 0)
        and np.max(abs(w.sum(1) - 1)) <= 1e-4,
        "WEIGHTS must be normalized N x 4",
    )
    scaled = w / w.sum(1)[:, None] * 255
    q = np.floor(scaled).astype(np.int64)
    remainder = 255 - q.sum(1)
    order = np.argsort(-(scaled - q), axis=1, kind="stable")
    for slot in range(4):
        rows = np.flatnonzero(remainder > slot)
        q[rows, order[rows, slot]] += 1
    return q.astype(np.uint8)


def Monstey_NormalizePart(arrays, bone_count):
    a = {k: np.asarray(v) for k, v in arrays.items()}
    Monstey_Require(
        "POSITION" in a and a["POSITION"].ndim == 2 and a["POSITION"].shape[1] == 3,
        "POSITION must be N x 3 cm",
    )
    n = len(a["POSITION"])
    Monstey_Require(n > 0, "No vertices")
    for key in ("POSITION", "NORMAL", "TANGENT", "BINORMAL", "UV0"):
        width = 2 if key == "UV0" else 3
        Monstey_Require(
            key in a and a[key].shape == (n, width) and np.isfinite(a[key]).all(),
            "Missing/invalid " + key,
        )
        a[key] = a[key].astype("<f4")
        Monstey_Require(np.isfinite(a[key]).all(), key + " exceeds float32 range")
    uvs = sorted(
        (k for k in a if k.startswith("UV") and k[2:].isdigit()),
        key=lambda k: int(k[2:]),
    )
    Monstey_Require(
        [int(k[2:]) for k in uvs] == list(range(len(uvs))) and len(uvs) <= 8,
        "Invalid UV channel sequence",
    )
    for key in uvs:
        Monstey_Require(
            a[key].shape == (n, 2) and np.isfinite(a[key]).all(), "Invalid " + key
        )
        a[key] = a[key].astype("<f4")
    j = a.get("JOINTS")
    Monstey_Require(
        j is not None
        and j.shape == (n, 4)
        and np.isfinite(j).all()
        and np.equal(j, np.floor(j)).all()
        and np.all((j >= 0) & (j < bone_count)),
        "Invalid target HK JOINTS",
    )
    a["JOINTS"] = j.astype(np.uint16)
    a["WEIGHTS_U8"] = Monstey_WeightsU8(a, n)
    faces = a.get("INDICES")
    Monstey_Require(
        faces is not None
        and faces.ndim == 2
        and faces.shape[1] == 3
        and np.isfinite(faces).all()
        and np.equal(faces, np.floor(faces)).all()
        and np.all((faces >= 0) & (faces < n)),
        "Invalid triangle INDICES",
    )
    a["INDICES"] = faces.astype(np.int64)
    colour = a.get("COLOR0", a.get("SOURCE_COLOR0", np.full((n, 4), 255, np.uint8)))
    Monstey_Require(
        colour.shape == (n, 4)
        and np.isfinite(colour).all()
        and np.equal(colour, np.floor(colour)).all()
        and np.all((colour >= 0) & (colour <= 255)),
        "COLOR0 must be native UINT8",
    )
    a["COLOR0"] = colour.astype(np.uint8)
    return {
        k: a[k]
        for k in [
            "POSITION",
            "NORMAL",
            "TANGENT",
            "BINORMAL",
            "COLOR0",
            "JOINTS",
            "WEIGHTS_U8",
            "INDICES",
        ]
        + uvs
    }


def Monstey_SplitPart(a, max_vertices=65535):
    """Preserve all triangles, channels and unreferenced vertices when splitting."""
    Monstey_Require(3 <= max_vertices <= 65535, "Invalid U16 vertex limit")
    n = len(a["POSITION"])
    if n <= max_vertices and len(a["INDICES"]) <= 65535:
        return [(a, np.arange(n, dtype=np.int64))]
    groups, mapping, original, faces = [], {}, [], []
    referenced = np.zeros(n, dtype=bool)

    def flush():
        nonlocal mapping, original, faces
        if original:
            ids = np.array(original, dtype=np.int64)
            chunk = {k: v[ids].copy() for k, v in a.items() if k != "INDICES"}
            chunk["INDICES"] = np.array(faces, dtype=np.int64).reshape(-1, 3)
            groups.append((chunk, ids))
        mapping, original, faces = {}, [], []

    for face in a["INDICES"]:
        if (
            len(faces) >= 65535
            or len(mapping) + sum(index not in mapping for index in set(map(int, face)))
            > max_vertices
        ):
            flush()
        local = []
        for index in map(int, face):
            referenced[index] = True
            if index not in mapping:
                mapping[index] = len(original)
                original.append(index)
            local.append(mapping[index])
        faces.append(local)
    for index in np.flatnonzero(~referenced):
        if len(original) == max_vertices:
            flush()
        mapping[int(index)] = len(original)
        original.append(int(index))
    flush()
    return groups


def Monstey_EncodePart(a, preserve_zero_weight_joints=False):
    active = (
        np.ones_like(a["JOINTS"], dtype=bool)
        if preserve_zero_weight_joints
        else a["WEIGHTS_U8"] > 0
    )
    palette = np.unique(a["JOINTS"][active])
    Monstey_Require(0 < len(palette) <= 255, "Native UINT8 palette count overflow")
    Monstey_Require(
        np.all((palette >= 0) & (palette <= 255)),
        "Native HK palette values must fit UINT8",
    )
    slots = np.zeros_like(a["JOINTS"], dtype=np.uint8)
    for index, joint in enumerate(palette):
        slots[(a["JOINTS"] == joint) & active] = index
    uvs = sorted(
        (k for k in a if k.startswith("UV") and k[2:].isdigit()),
        key=lambda k: int(k[2:]),
    )
    layout = [(0, 3, 0, 0), (0, 4, 6, 0), (0, 4, 7, 0)]
    layout += [(1, 1, 4, int(k[2:])) for k in uvs]
    layout += [(1, 2, 1, 0), (1, 2, 2, 0), (1, 2, 3, 0), (1, 4, 5, 0)]
    stream0 = np.empty(
        len(a["POSITION"]), dtype=[("p", "<f4", 4), ("w", "u1", 4), ("j", "u1", 4)]
    )
    stream0["p"][:, :3] = a["POSITION"]
    stream0["p"][:, 3] = 1
    stream0["w"] = a["WEIGHTS_U8"][:, [2, 1, 0, 3]]
    stream0["j"] = slots
    stream1 = np.empty(
        len(a["POSITION"]),
        dtype=[(k, "<f4", 2) for k in uvs]
        + [(k, "<f4", 3) for k in ("NORMAL", "TANGENT", "BINORMAL")]
        + [("COLOR0", "u1", 4)],
    )
    for key in stream1.dtype.names:
        stream1[key] = a[key]
    return (
        layout,
        stream0.tobytes() + stream1.tobytes(),
        a["INDICES"].astype("<u2").tobytes(),
        palette.astype("u1").tobytes(),
    )


def Monstey_BuildMesh(template_path, replacements, preserve_zero_weight_joints=False):
    """Replace complete containers, retaining native material/group connections.

    The native parser uses container UINT16 quotas for one-part containers only.
    At RVA4B96CC, multi-part containers instead get 16 per-draw UINT16 quotas
    equal to each part.indexCount/3 (RVA4B96D7--4B971F). Bounded container quotas
    therefore do not cap the sum of several independently bounded draws.
    """
    native = Monstey_ReadMesh(template_path)
    mesh = copy.deepcopy(native)
    replacements = {int(k): v for k, v in replacements.items()}
    Monstey_Require(
        all(0 <= k < mesh["containers"] for k in replacements),
        "Container outside template",
    )
    new_meshes, records, old_index = [], [], 0
    for ci, lod in enumerate(native["lods"]):
        old_parts = native["meshes"][old_index : old_index + lod[3]]
        old_index += lod[3]
        if ci not in replacements:
            new_meshes.extend(copy.deepcopy(old_parts))
            continue
        Monstey_Require(
            isinstance(replacements[ci], (list, tuple)), "Replacement must be a list"
        )
        Monstey_Require(old_parts, "Target container needs a native draw binding")
        if not replacements[ci]:
            mesh["buffers"][1][ci] = bytes(len(native["buffers"][1][ci]))
            new_meshes.extend(copy.deepcopy(old_parts))
            records.append(
                dict(
                    container=ci,
                    hidden=True,
                    method="Every native triangle has indices 0,0,0; no format/layout/count change",
                    triangles=len(native["buffers"][1][ci]) // 6,
                    vertices_skin_palette_metadata_preserved=True,
                    zero_area_for_all_poses=True,
                )
            )
            continue
        chunks, counts = [], []
        for source_index, arrays in enumerate(replacements[ci]):
            a = Monstey_NormalizePart(arrays, mesh["fields"][16])
            counts.append(
                dict(vertices=len(a["POSITION"]), triangles=len(a["INDICES"]))
            )
            chunks.extend((source_index, c, ids) for c, ids in Monstey_SplitPart(a))
        triangles = sum(len(c["INDICES"]) for _, c, _ in chunks)
        Monstey_Require(1 <= len(chunks) <= 255, "Native LOD draw-count is UINT8")
        Monstey_Require(
            all(len(c["INDICES"]) <= 65535 for _, c, _ in chunks),
            "Each native draw triangle quota must fit UINT16; partition source faces",
        )
        Monstey_Require(
            len(chunks) > 1 or triangles <= 65535,
            "Single-part container quota exceeds UINT16",
        )
        vb, ib, pb = bytearray(), bytearray(), bytearray()
        nv = ni = 0
        cr = []
        for source_index, a, ids in chunks:
            layout, v, f, p = Monstey_EncodePart(
                a, preserve_zero_weight_joints=preserve_zero_weight_joints
            )
            if layout not in mesh["layouts"]:
                mesh["layouts"].append(layout)
            m = old_parts[min(source_index, len(old_parts) - 1)].copy()
            m[:7] = [
                len(vb),
                nv,
                len(a["POSITION"]),
                ni,
                a["INDICES"].size,
                len(pb),
                len(p),
            ]
            m[9] = mesh["layouts"].index(layout)
            new_meshes.append(m)
            cr.append(
                dict(
                    source_part=source_index,
                    vertices=m[2],
                    triangles=m[4] // 3,
                    palette=list(p),
                    layout=m[9],
                    source_vertex_ids_sha256=hashlib.sha256(
                        ids.astype("<u4").tobytes()
                    ).hexdigest(),
                )
            )
            vb.extend(v)
            ib.extend(f)
            pb.extend(p)
            nv += m[2]
            ni += m[4]
        for k, value in enumerate((vb, ib, pb)):
            mesh["buffers"][k][ci] = bytes(value)
        face_counts = [0 if value == 0 else min(triangles, 65535) for value in lod[4:]]
        mesh["lods"][ci] = [len(vb), len(ib), len(pb), len(chunks)] + face_counts
        records.append(
            dict(
                container=ci,
                original_submeshes=lod[3],
                source_parts=counts,
                output_chunks=cr,
                triangles=triangles,
                face_counts=face_counts,
                native_draw_quota_source="per-part indexCount/3 for multi-part; container quotas for single-part",
                container_quotas_clamped=triangles > 65535,
                full_geometry_at_active_steps=True,
            )
        )
    mesh["meshes"] = new_meshes
    allocation_validation = Monstey_RebuildNativeAllocations(mesh)
    allocation = allocation_validation["after"]
    Monstey_Require(
        all(c <= 255 for c in allocation["referenced_container_submesh_counts"]),
        "Native LOD draw-count is UINT8",
    )
    Monstey_Require(
        allocation["required_draw_records"] <= 65535, "Native LOD draw-start is UINT16"
    )
    encoded = Monstey_SerializeMesh(mesh)
    decoded = Monstey_ReadMesh(encoded)
    Monstey_Require(
        Monstey_SerializeMesh(decoded) == encoded, "Serialization readback mismatch"
    )
    Monstey_Require(
        decoded["bones"] == native["bones"]
        and decoded["info_prefix"] == native["info_prefix"]
        and decoded["lod_section"] == native["lod_section"],
        "Native bindings changed",
    )
    report = dict(
        template_sha256=native["source_sha256"],
        output_sha256=hashlib.sha256(encoded).hexdigest(),
        bytes=len(encoded),
        bone_count=decoded["fields"][16],
        records=records,
        native_allocation_validation=allocation_validation,
        native_bones_groups_connections_lod_settings_preserved=True,
        untouched_containers_byte_exact=[
            ci for ci in range(mesh["containers"]) if ci not in replacements
        ],
        position_format="New geometry uses native FLOAT32 centimetres; retained and hidden containers preserve original layouts",
        weight_format="UINT8 BGRA; logical order 2,1,0,3",
        zero_weight_joint_indices_preserved=bool(preserve_zero_weight_joints),
        limitations=[
            "Native sphere/SKEL AABB/cloth operators need separate fit qualification.",
            "All new parts within a container share its existing material/connection.",
            "Structural/native-buffer readback is not runtime validation.",
        ],
    )

    return encoded, report
