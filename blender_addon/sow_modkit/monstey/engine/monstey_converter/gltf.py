"""Bounded GLB2 reader. No scripts, network access or external buffer loading."""

from __future__ import annotations
import base64
import json
import math
import struct
from pathlib import Path
import numpy as np


class Monstey_Error(ValueError):
    def __init__(self, code, message, details=None):
        super().__init__(message)
        self.code = code
        self.details = details


def Monstey_Check(condition, message, code="INVALID_INPUT"):
    if not condition:
        raise Monstey_Error(code, message)


def Monstey_Index(items, index, label):
    Monstey_Check(
        type(index) is int and 0 <= index < len(items), "Invalid " + label + " index"
    )
    return items[index]


def Monstey_Number(value, label):
    Monstey_Check(
        type(value) in (int, float) and math.isfinite(value), label + " must be finite"
    )
    return float(value)


def Monstey_Array(value, count, label):
    Monstey_Check(
        isinstance(value, list) and len(value) == count,
        label + " has invalid dimensions",
    )
    return np.array([Monstey_Number(x, label) for x in value], dtype=np.float64)


class Monstey_GLB:
    Monstey_Component = {
        5120: np.dtype("i1"),
        5121: np.dtype("u1"),
        5122: np.dtype("<i2"),
        5123: np.dtype("<u2"),
        5125: np.dtype("<u4"),
        5126: np.dtype("<f4"),
    }
    Monstey_Widths = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}

    def __init__(self, source):
        self.path = Path(source).resolve()
        Monstey_Check(
            self.path.stat().st_size <= 512 * 1024 * 1024,
            "Input exceeds the 512 MiB processing limit",
            "LIMIT_EXCEEDED",
        )
        self.raw = self.path.read_bytes()
        Monstey_Check(len(self.raw) >= 20, "Truncated GLB header")
        magic, version, length = struct.unpack_from("<4sII", self.raw)
        Monstey_Check(
            magic == b"glTF" and version == 2 and length == len(self.raw),
            "Expected complete GLB version 2",
        )
        at = 12
        chunks = []
        while at < len(self.raw):
            Monstey_Check(at + 8 <= len(self.raw), "Truncated GLB chunk header")
            size, kind = struct.unpack_from("<II", self.raw, at)
            at += 8
            Monstey_Check(
                size % 4 == 0 and at + size <= len(self.raw),
                "GLB chunk extent/alignment is invalid",
            )
            chunks.append((kind, self.raw[at : at + size]))
            at += size
        Monstey_Check(
            chunks and chunks[0][0] == 0x4E4F534A, "First GLB chunk must be JSON"
        )
        Monstey_Check(
            sum(k == 0x4E4F534A for k, _ in chunks) == 1
            and sum(k == 0x004E4942 for k, _ in chunks) <= 1,
            "Duplicate GLB chunks",
        )
        try:
            self.doc = json.loads(
                chunks[0][1].decode("utf-8").rstrip(" \t\r\n\x00"),
                parse_constant=lambda _: (_ for _ in ()).throw(
                    ValueError("Nonfinite JSON")
                ),
            )
        except (ValueError, UnicodeError) as e:
            raise Monstey_Error("INVALID_JSON", "Invalid GLB JSON") from e
        Monstey_Check(
            isinstance(self.doc, dict)
            and str(self.doc.get("asset", {}).get("version", "")) == "2.0",
            "GLTF asset.version must be2.0",
        )
        required = self.doc.get("extensionsRequired", [])
        Monstey_Check(
            isinstance(required, list)
            and all(x == "KHR_mesh_quantization" for x in required),
            "Required GLTF extension is unsupported: " + str(required),
            "UNSUPPORTED_FORMAT",
        )
        self.warnings = []
        self.binary = next((data for k, data in chunks if k == 0x004E4942), b"")
        self.buffers = []
        for i, b in enumerate(self.doc.get("buffers", [])):
            Monstey_Check(
                isinstance(b, dict)
                and type(b.get("byteLength")) is int
                and b["byteLength"] >= 0,
                "Invalid buffer length",
            )
            uri = b.get("uri")
            if uri is None:
                Monstey_Check(i == 0, "Only the first GLB buffer can use the BIN chunk")
                data = self.binary
                Monstey_Check(
                    0 <= len(data) - b["byteLength"] <= 3,
                    "BIN and buffer lengths disagree",
                )
            elif isinstance(uri, str) and uri.startswith("data:"):
                try:
                    header, payload = uri.split(",", 1)
                    Monstey_Check(
                        ";base64" in header, "Only base64 data buffers are supported"
                    )
                    data = base64.b64decode(payload, validate=True)
                except (ValueError, TypeError) as e:
                    raise Monstey_Error("INVALID_BUFFER", "Invalid data buffer") from e
            else:
                raise Monstey_Error(
                    "UNSUPPORTED_FORMAT",
                    "External GLTF buffers are unsupported; export an embedded GLB",
                )
            Monstey_Check(len(data) >= b["byteLength"], "Buffer is truncated")
            self.buffers.append(memoryview(data)[: b["byteLength"]])
        self.views = self.doc.get("bufferViews", [])
        self.accessors = self.doc.get("accessors", [])
        Monstey_Check(
            isinstance(self.views, list) and isinstance(self.accessors, list),
            "Invalid accessor tables",
        )
        self.primitives = []
        self.Monstey_Scene()
        Monstey_Check(
            self.primitives,
            "No triangle meshes exist in the selected scene",
            "EMPTY_GEOMETRY",
        )

    def Monstey_View(self, index):
        v = Monstey_Index(self.views, index, "bufferView")
        Monstey_Check(isinstance(v, dict), "Invalid bufferView")
        data = Monstey_Index(self.buffers, v.get("buffer"), "buffer")
        offset = v.get("byteOffset", 0)
        length = v.get("byteLength")
        Monstey_Check(
            type(offset) is int
            and type(length) is int
            and 0 <= offset <= len(data)
            and 0 <= length <= len(data) - offset,
            "BufferView outside buffer",
        )
        Monstey_Check(
            "EXT_meshopt_compression" not in v.get("extensions", {}),
            "Meshopt-compressed buffer unsupported",
            "UNSUPPORTED_FORMAT",
        )
        return v, data[offset : offset + length]

    def Monstey_Accessor(self, index):
        a = Monstey_Index(self.accessors, index, "accessor")
        Monstey_Check(isinstance(a, dict), "Invalid accessor")
        dtype = self.Monstey_Component.get(a.get("componentType"))
        width = self.Monstey_Widths.get(a.get("type"))
        count = a.get("count")
        Monstey_Check(
            dtype is not None and width is not None,
            "Unsupported accessor storage",
            "UNSUPPORTED_FORMAT",
        )
        Monstey_Check(
            type(count) is int and 0 < count <= 8_000_000,
            "Accessor count outside supported bounds",
            "LIMIT_EXCEEDED",
        )
        offset = a.get("byteOffset", 0)
        Monstey_Check(
            type(offset) is int and offset >= 0 and offset % dtype.itemsize == 0,
            "Invalid accessor byte offset",
        )
        size = dtype.itemsize * width
        if "bufferView" in a:
            v, blob = self.Monstey_View(a["bufferView"])
            stride = v.get("byteStride", size)
            Monstey_Check(
                type(stride) is int
                and size <= stride <= 252
                and stride % dtype.itemsize == 0,
                "Invalid accessor stride",
            )
            Monstey_Check(
                offset <= len(blob)
                and (count - 1) * stride + size <= len(blob) - offset,
                "Accessor outside bufferView",
            )
            values = np.ndarray(
                (count, width),
                dtype=dtype,
                buffer=blob,
                offset=offset,
                strides=(stride, dtype.itemsize),
            ).copy()
        else:
            Monstey_Check(offset == 0, "Accessor without bufferView has nonzero offset")
            values = np.zeros((count, width), dtype=dtype)
        if "sparse" in a:
            sparse = a["sparse"]
            n = sparse.get("count")
            Monstey_Check(type(n) is int and 0 < n <= count, "Invalid sparse count")
            ids = sparse.get("indices", {})
            it = self.Monstey_Component.get(ids.get("componentType"))
            Monstey_Check(
                ids.get("componentType") in (5121, 5123, 5125),
                "Invalid sparse index type",
            )
            _, ib = self.Monstey_View(ids.get("bufferView"))
            io = ids.get("byteOffset", 0)
            Monstey_Check(
                type(io) is int
                and io >= 0
                and io % it.itemsize == 0
                and io + n * it.itemsize <= len(ib),
                "Sparse indices outside view",
            )
            ix = np.frombuffer(ib, it, n, io).astype(np.int64)
            Monstey_Check(
                np.all(ix < count) and (np.diff(ix) > 0).all(),
                "Sparse indices must increase and fit accessor",
            )
            vs = sparse.get("values", {})
            _, vb = self.Monstey_View(vs.get("bufferView"))
            vo = vs.get("byteOffset", 0)
            Monstey_Check(
                type(vo) is int
                and vo >= 0
                and vo % dtype.itemsize == 0
                and vo + n * size <= len(vb),
                "Sparse values outside view",
            )
            values[ix] = np.frombuffer(vb, dtype, n * width, vo).reshape(n, width)
        Monstey_Check(np.isfinite(values).all(), "Accessor contains NaN or infinity")
        if a.get("normalized", False):
            Monstey_Check(
                dtype.kind in "iu" and a["componentType"] != 5125,
                "Invalid normalized component type",
            )
            values = values.astype(np.float64) / np.iinfo(dtype).max
            if dtype.kind == "i":
                values = np.maximum(values, -1)
        return values

    def Monstey_Transform(self, node):
        if "matrix" in node:
            Monstey_Check(
                not any(k in node for k in ("translation", "rotation", "scale")),
                "Node cannot combine matrix and TRS",
            )
            m = Monstey_Array(node["matrix"], 16, "matrix").reshape(4, 4, order="F")
        else:
            t = Monstey_Array(node.get("translation", [0, 0, 0]), 3, "translation")
            s = Monstey_Array(node.get("scale", [1, 1, 1]), 3, "scale")
            q = Monstey_Array(node.get("rotation", [0, 0, 0, 1]), 4, "rotation")
            norm = np.linalg.norm(q)
            Monstey_Check(
                norm > 0 and abs(norm - 1) < 1e-3, "Node quaternion must be normalized"
            )
            x, y, z, w = q / norm
            rot = np.array(
                [
                    [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                    [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                    [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
                ]
            )
            m = np.eye(4)
            m[:3, :3] = rot @ np.diag(s)
            m[:3, 3] = t
        Monstey_Check(
            np.allclose(m[3], [0, 0, 0, 1], atol=1e-8), "Node matrix must be affine"
        )
        return m

    def Monstey_ValidateSkins(self, nodes, skins):
        """Validate authored skin metadata without changing the source bind pose."""
        Monstey_Check(isinstance(skins, list), "Invalid skin table", "INVALID_SKIN")
        for skin in skins:
            Monstey_Check(isinstance(skin, dict), "Invalid skin record", "INVALID_SKIN")
            joints = skin.get("joints")
            Monstey_Check(
                isinstance(joints, list) and 0 < len(joints) <= 8_000_000,
                "Skin must contain a bounded, nonempty joint table",
                "INVALID_SKIN",
            )
            seen = set()
            for joint in joints:
                Monstey_Index(nodes, joint, "skin joint")
                Monstey_Check(
                    joint not in seen,
                    "Skin joint nodes must be unique",
                    "INVALID_SKIN",
                )
                seen.add(joint)
            if "skeleton" in skin:
                Monstey_Index(nodes, skin["skeleton"], "skin skeleton")
            if "inverseBindMatrices" not in skin:
                # glTF defines omitted inverse-bind matrices as identity.
                continue
            index = skin["inverseBindMatrices"]
            desc = Monstey_Index(self.accessors, index, "inverse-bind accessor")
            Monstey_Check(
                isinstance(desc, dict)
                and desc.get("type") == "MAT4"
                and desc.get("componentType") == 5126
                and not desc.get("normalized", False),
                "Inverse-bind matrices must use non-normalized FLOAT MAT4 storage",
                "INVALID_SKIN",
            )
            count = desc.get("count")
            Monstey_Check(
                type(count) is int and len(joints) <= count <= 8_000_000,
                "Inverse-bind matrix count must cover every skin joint",
                "INVALID_SKIN",
            )
            # The common reader validates byte extents, sparse data and finiteness.
            # Conversion remains an explicit index mapping, not bind-pose retargeting.
            self.Monstey_Accessor(index)

    def Monstey_Scene(self):
        nodes = self.doc.get("nodes", [])
        meshes = self.doc.get("meshes", [])
        skins = self.doc.get("skins", [])
        self.total_vertices = 0
        self.total_triangles = 0
        Monstey_Check(
            isinstance(nodes, list) and isinstance(meshes, list), "Invalid scene tables"
        )
        parent = {}
        for i, n in enumerate(nodes):
            Monstey_Check(isinstance(n, dict), "Invalid node")
            for c in n.get("children", []):
                Monstey_Index(nodes, c, "child")
                Monstey_Check(c not in parent, "Node has multiple parents")
                parent[c] = i
        self.Monstey_ValidateSkins(nodes, skins)
        scenes = self.doc.get("scenes", [])
        if scenes:
            roots = Monstey_Index(scenes, self.doc.get("scene", 0), "scene").get(
                "nodes", []
            )
        else:
            roots = [i for i in range(len(nodes)) if i not in parent]

        def emit(mesh_id, node_id, world, skin_id):
            mesh = Monstey_Index(meshes, mesh_id, "mesh")
            Monstey_Check(
                abs(np.linalg.det(world[:3, :3])) > 1e-14, "Singular mesh transform"
            )
            for pi, primitive in enumerate(mesh.get("primitives", [])):
                Monstey_Check(
                    primitive.get("mode", 4) == 4,
                    "Only TRIANGLES mode is supported",
                    "UNSUPPORTED_FORMAT",
                )
                Monstey_Check(
                    "KHR_draco_mesh_compression" not in primitive.get("extensions", {}),
                    "Draco compression unsupported",
                    "UNSUPPORTED_FORMAT",
                )
                Monstey_Check(
                    not primitive.get("targets"),
                    "Morph targets must be baked before conversion",
                    "UNSUPPORTED_FORMAT",
                )
                attributes = primitive.get("attributes", {})
                Monstey_Check("POSITION" in attributes, "Primitive lacks POSITION")
                pos = self.Monstey_Accessor(attributes["POSITION"])
                Monstey_Check(pos.shape[1] == 3, "POSITION must be VEC3")
                if "indices" in primitive:
                    ai = Monstey_Index(self.accessors, primitive["indices"], "indices")
                    Monstey_Check(
                        ai.get("componentType") in (5121, 5123, 5125)
                        and ai.get("type") == "SCALAR"
                        and not ai.get("normalized"),
                        "Invalid index accessor",
                    )
                    indices = (
                        self.Monstey_Accessor(primitive["indices"])
                        .reshape(-1)
                        .astype(np.int64)
                    )
                else:
                    indices = np.arange(len(pos), dtype=np.int64)
                Monstey_Check(
                    len(indices) > 0
                    and len(indices) % 3 == 0
                    and indices.min() >= 0
                    and indices.max() < len(pos),
                    "Invalid triangle index extent",
                )
                mat = primitive.get("material")
                if mat is not None:
                    Monstey_Index(self.doc.get("materials", []), mat, "material")
                if skin_id is not None:
                    Monstey_Index(skins, skin_id, "skin")
                self.total_vertices += len(pos)
                self.total_triangles += len(indices) // 3
                Monstey_Check(
                    self.total_vertices <= 8_000_000
                    and self.total_triangles <= 8_000_000,
                    "Instanced scene exceeds geometry limits",
                    "LIMIT_EXCEEDED",
                )
                self.primitives.append(
                    dict(
                        index=len(self.primitives),
                        name=str(mesh.get("name", f"Mesh_{mesh_id}")) + f" / {pi}",
                        node=node_id,
                        mesh=mesh_id,
                        primitive=pi,
                        vertices=len(pos),
                        triangles=len(indices) // 3,
                        material=mat,
                        attributes=attributes,
                        positions=pos.astype(np.float64),
                        indices=indices.reshape(-1, 3),
                        world=world.copy(),
                        skin=skin_id,
                    )
                )

        visited = set()
        active = set()

        def visit(i, world, depth):
            Monstey_Check(
                depth <= 128, "Node hierarchy exceeds 128 levels", "LIMIT_EXCEEDED"
            )
            Monstey_Check(i not in active, "Scene node cycle")
            Monstey_Check(i not in visited, "Scene references the same node twice")
            n = Monstey_Index(nodes, i, "node")
            visited.add(i)
            active.add(i)
            world = world @ self.Monstey_Transform(n)
            if "mesh" in n:
                emit(n["mesh"], i, world, n.get("skin"))
            for child in n.get("children", []):
                visit(child, world, depth + 1)
            active.remove(i)

        for i in roots:
            visit(i, np.eye(4), 0)
        if not nodes:
            self.warnings.append(
                "No scene nodes: mesh-only asset is interpreted at identity transform."
            )
            for i in range(len(meshes)):
                emit(i, None, np.eye(4), None)
        if nodes and not roots:
            raise Monstey_Error("INVALID_SCENE", "Scene graph has no root nodes")
        if self.doc.get("animations"):
            self.warnings.append(
                "Animation tracks are not converted; static node transforms are used."
            )

    def Monstey_Textures(self):
        rows = []
        for i, image in enumerate(self.doc.get("images", [])):
            mime = image.get("mimeType")
            data = None
            if "bufferView" in image:
                _, data = self.Monstey_View(image["bufferView"])
                data = bytes(data)
            elif isinstance(image.get("uri"), str) and image["uri"].startswith("data:"):
                try:
                    header, payload = image["uri"].split(",", 1)
                    Monstey_Check(";base64" in header, "Image URI must use base64")
                    mime = mime or header[5:].split(";")[0]
                    data = base64.b64decode(payload, validate=True)
                except (ValueError, TypeError) as e:
                    raise Monstey_Error(
                        "INVALID_IMAGE", "Invalid embedded image"
                    ) from e
            if data is not None:
                extension = {
                    "image/png": ".png",
                    "image/jpeg": ".jpg",
                    "image/webp": ".webp",
                    "image/ktx2": ".ktx2",
                }.get(mime, ".bin")
                rows.append(
                    dict(
                        index=i,
                        name=f"image_{i:03d}" + extension,
                        mime_type=mime,
                        data=data,
                    )
                )
        return rows
