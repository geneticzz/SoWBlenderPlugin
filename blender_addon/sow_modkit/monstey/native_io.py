"""Lossless native reference roundtrip and explicit channel editing without glTF."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from . import backend

Monstey_BASELINE = "Monstey_native_channel_baseline"
Monstey_FRAME_STAMP = "Monstey_native_frame_stamp"
Monstey_B = np.array(((1, 0, 0), (0, 0, -1), (0, 1, 0)), dtype=float)
Monstey_VECTOR_ATTRIBUTES = {
    "NORMAL": "MNS_NORMAL",
    "TANGENT": "MNS_TANGENT",
    "BITANGENT": "MNS_BITANGENT",
}


def Monstey_Digest(value):
    if isinstance(value, np.ndarray):
        data = str(value.shape).encode() + str(value.dtype).encode() + value.tobytes()
    else:
        data = json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    return hashlib.sha256(data).hexdigest()


def Monstey_Foreach(items, key, width, dtype=np.float32):
    array = np.empty(len(items) * width, dtype=dtype)
    items.foreach_get(key, array)
    return array.reshape(len(items), width)


def Monstey_Attribute(mesh, name, required=True):
    attr = mesh.attributes.get(name)
    if attr is None:
        if required:
            raise ValueError("Native channel attribute is missing: " + name)
        return None
    expected_type = (
        "INT"
        if name.startswith("MNS_BLEND_INDEX_")
        else "FLOAT"
        if name.startswith("MNS_BLEND_WEIGHT_")
        else "FLOAT_VECTOR"
    )
    if attr.data_type != expected_type:
        raise ValueError(
            "Native channel requires " + expected_type + " storage: " + name
        )
    if attr.domain not in {"POINT", "CORNER"}:
        raise ValueError("Native channel requires POINT or CORNER domain: " + name)
    if attr.data_type == "FLOAT_VECTOR":
        data = Monstey_Foreach(attr.data, "vector", 3)
    elif attr.data_type == "INT":
        data = Monstey_Foreach(attr.data, "value", 1, np.int32)
    elif attr.data_type == "FLOAT":
        data = Monstey_Foreach(attr.data, "value", 1)
    else:
        raise ValueError("Unsupported native channel attribute storage: " + name)
    return attr.domain, data


def Monstey_Capture(obj):
    """Return JSON-safe signatures of the editable rest data, never the posed mesh."""
    mesh = obj.data
    channels = {"POSITION": Monstey_Digest(Monstey_Foreach(mesh.vertices, "co", 3))}
    for channel, name in Monstey_VECTOR_ATTRIBUTES.items():
        attr = Monstey_Attribute(mesh, name, required=False)
        channels[channel] = None if attr is None else [attr[0], Monstey_Digest(attr[1])]
    for channel, prefix in (
        ("BLENDINDICES", "MNS_BLEND_INDEX_"),
        ("BLENDWEIGHTS", "MNS_BLEND_WEIGHT_"),
    ):
        rows = []
        for slot in range(4):
            attr = Monstey_Attribute(mesh, prefix + str(slot), required=False)
            rows.append(None if attr is None else [attr[0], Monstey_Digest(attr[1])])
        channels[channel] = rows
    channels["UVS"] = {
        layer.name: Monstey_Digest(Monstey_Foreach(layer.data, "uv", 2))
        for layer in mesh.uv_layers
    }
    color = mesh.color_attributes.get("COLOR0")
    channels["COLOR"] = (
        None
        if color is None
        else [
            color.domain,
            color.data_type,
            Monstey_Digest(Monstey_Foreach(color.data, "color", 4)),
        ]
    )
    groups = hashlib.sha256(json.dumps([g.name for g in obj.vertex_groups]).encode())
    for vertex in mesh.vertices:
        rows = sorted((g.group, float(g.weight)) for g in vertex.groups)
        groups.update(json.dumps(rows, separators=(",", ":")).encode())
        groups.update(b";")
    topology = dict(
        loop_vertices=Monstey_Digest(
            Monstey_Foreach(mesh.loops, "vertex_index", 1, np.int32)
        ),
        polygon_sizes=Monstey_Digest(
            Monstey_Foreach(mesh.polygons, "loop_total", 1, np.int32)
        ),
        vertices=len(mesh.vertices),
        loops=len(mesh.loops),
        polygons=len(mesh.polygons),
    )
    return dict(
        schema="Monstey_NativeChannelCapture_1",
        channels=channels,
        topology=topology,
        corner_normals=Monstey_Digest(
            Monstey_Foreach(mesh.corner_normals, "vector", 3)
        ),
        vertex_groups=groups.hexdigest(),
        world_matrix=Monstey_Digest(np.array(obj.matrix_world, dtype=np.float64)),
        modifiers=[
            dict(
                name=m.name, type=m.type, viewport=m.show_viewport, render=m.show_render
            )
            for m in obj.modifiers
            if m.type != "ARMATURE"
        ],
    )


def Monstey_FrameDependencies(capture):
    return Monstey_Digest(
        {key: capture[key] for key in ("topology", "corner_normals", "world_matrix")}
        | {key: capture["channels"][key] for key in ("POSITION", "UVS", "NORMAL")}
    )


def Monstey_SetVector(mesh, name, values):
    current = mesh.attributes.get(name)
    if current is not None:
        mesh.attributes.remove(current)
    attr = mesh.attributes.new(name=name, type="FLOAT_VECTOR", domain="CORNER")
    attr.data.foreach_set("vector", np.asarray(values, dtype=np.float32).reshape(-1))


def Monstey_RebuildFrame(obj):
    """Explicitly replace T/B from current geometry, UV0 and authored normals."""
    import bpy

    engine = backend.Monstey_Load(bpy.context)
    mesh = obj.data
    if any(len(p.vertices) != 3 for p in mesh.polygons):
        raise ValueError(
            "Triangulate the edited mesh explicitly before updating its tangent frame."
        )
    layer = mesh.uv_layers.get("UV0")
    if layer is None:
        raise ValueError("UV0 is required to update the tangent frame.")
    capture = Monstey_Capture(obj)
    baseline = json.loads(obj[Monstey_BASELINE]) if Monstey_BASELINE in obj else None
    indices = Monstey_Foreach(mesh.loops, "vertex_index", 1, np.int32).reshape(-1)
    positions = Monstey_Foreach(mesh.vertices, "co", 3)[indices]
    if baseline and capture["corner_normals"] == baseline["corner_normals"]:
        domain, normals = Monstey_Attribute(mesh, "MNS_NORMAL")
        normals = normals[indices] if domain == "POINT" else normals
    else:
        normals = Monstey_Foreach(mesh.corner_normals, "vector", 3)
    uv = Monstey_Foreach(layer.data, "uv", 2).astype(float)
    uv[:, 1] = 1 - uv[:, 1]
    faces = np.arange(len(indices)).reshape(-1, 3)
    lengths = np.linalg.norm(normals, axis=1)
    if not np.isfinite(normals).all() or np.any(lengths < 1e-12):
        raise ValueError(
            "Cannot calculate a tangent frame from invalid or zero normals."
        )
    unit = normals / lengths[:, None]
    tangent, bitangent, degenerate = engine.converter.Monstey_GeneratedTangents(
        positions, faces, unit, uv
    )
    Monstey_SetVector(mesh, "MNS_TANGENT", tangent)
    Monstey_SetVector(mesh, "MNS_BITANGENT", bitangent)
    obj[Monstey_FRAME_STAMP] = Monstey_FrameDependencies(Monstey_Capture(obj))
    return dict(
        operation="rebuild_native_tangent_frame",
        corners=len(indices),
        degenerate_uv_triangles=degenerate,
        explicit=True,
    )


def Monstey_GroupWeights(obj, rig, count):
    names = {bone.name: bone.get("Monstey_native_hk_index") for bone in rig.data.bones}
    joint = np.zeros((count, 4), dtype=np.uint16)
    weight = np.zeros((count, 4), dtype=float)
    for vertex in obj.data.vertices:
        record = {}
        for group in vertex.groups:
            name = obj.vertex_groups[group.group].name
            if name not in names or group.weight <= 1e-12:
                continue
            hk = names[name]
            if type(hk) is not int:
                raise ValueError("Missing native HK index for bone " + name)
            record[hk] = record.get(hk, 0.0) + group.weight
        if not 1 <= len(record) <= 4:
            raise ValueError(
                "Each native vertex requires one to four native bone influences; vertex "
                + str(vertex.index)
            )
        total = sum(record.values())
        for slot, (hk, amount) in enumerate(sorted(record.items())):
            joint[vertex.index, slot] = hk
            weight[vertex.index, slot] = amount / total
    return joint, weight


def Monstey_EditedParts(obj, rig, original_parts, baseline, current, engine):
    mesh = obj.data
    changed = {
        key
        for key, value in current["channels"].items()
        if value != baseline["channels"].get(key)
    }
    groups_changed = current["vertex_groups"] != baseline["vertex_groups"]
    normals_changed = current["corner_normals"] != baseline["corner_normals"]
    transformed = current["world_matrix"] != baseline["world_matrix"]
    if current["topology"] != baseline["topology"]:
        raise ValueError(
            "Native draw topology changed. This native roundtrip preserves existing draw/material assignments; use a prepared replacement container for new topology."
        )
    if groups_changed and changed & {"BLENDINDICES", "BLENDWEIGHTS"}:
        raise ValueError(
            "Both vertex groups and native blend attributes changed. Choose one weight authoring representation before exporting."
        )
    frame_dirty = (
        bool(changed & {"POSITION", "UVS", "NORMAL"}) or normals_changed or transformed
    )
    frame_authored = {"TANGENT", "BITANGENT"}.issubset(changed)
    frame_updated = obj.get(Monstey_FRAME_STAMP) == Monstey_FrameDependencies(current)
    if frame_dirty and not frame_authored and not frame_updated:
        raise ValueError(
            "Geometry, UVs or normals changed: update tangent frame explicitly before native export."
        )
    channel_keys = set().union(*(part.keys() for part in original_parts)) - {"INDICES"}
    original = {}
    for key in channel_keys:
        chunks = []
        for part in original_parts:
            if key in part:
                chunks.append(part[key])
            elif key.startswith("UV"):
                chunks.append(np.zeros((len(part["POSITION"]), 2), dtype=np.float32))
            elif key == "COLOR0":
                chunks.append(np.full((len(part["POSITION"]), 4), 255, dtype=np.uint8))
            else:
                raise ValueError("Native draw lacks required channel " + key)
        original[key] = np.concatenate(chunks)
    count = len(mesh.vertices)
    if count != len(original["POSITION"]):
        raise ValueError(
            "Native vertex count changed; source channel correspondence is unavailable."
        )
    for name in Monstey_VECTOR_ATTRIBUTES.values():
        Monstey_Attribute(mesh, name)
    world = np.array(obj.matrix_world, dtype=float)
    linear = world[:3, :3]
    if not np.isfinite(world).all() or abs(np.linalg.det(linear)) < 1e-12:
        raise ValueError("Native object transform must be finite and invertible.")
    positions = original["POSITION"].copy()
    if "POSITION" in changed or transformed:
        authored_positions = Monstey_Foreach(mesh.vertices, "co", 3)
        positions = (authored_positions @ linear.T + world[:3, 3]) @ Monstey_B * 100
        if not transformed:
            imported_positions = (
                original["POSITION"].astype(np.float32) @ Monstey_B.astype(np.float32).T
            ) * np.float32(0.01)
            untouched = np.all(authored_positions == imported_positions, axis=1)
            positions[untouched] = original["POSITION"][untouched]
    attributes = {}
    for key, name in Monstey_VECTOR_ATTRIBUTES.items():
        if key == "NORMAL" and normals_changed:
            attributes[key] = (
                "CORNER",
                Monstey_Foreach(mesh.corner_normals, "vector", 3),
            )
        elif key in changed:
            attributes[key] = Monstey_Attribute(mesh, name)
        else:
            attributes[key] = (
                "NATIVE",
                original["BINORMAL" if key == "BITANGENT" else key],
            )
    uv_names = sorted(
        (key for key in original if key.startswith("UV")), key=lambda x: int(x[2:])
    )
    if set(current["channels"]["UVS"]) != set(uv_names):
        raise ValueError(
            "Native UV channels were added or removed; preserve the native UV channel set."
        )
    uvs = {}
    for key in uv_names:
        if current["channels"]["UVS"][key] == baseline["channels"]["UVS"][key]:
            uvs[key] = ("NATIVE", original[key])
        else:
            authored_uv = Monstey_Foreach(mesh.uv_layers[key].data, "uv", 2)
            loop_ids = Monstey_Foreach(mesh.loops, "vertex_index", 1, np.int32).reshape(
                -1
            )
            imported_uv = original[key][loop_ids].astype(float)
            imported_uv[:, 1] = 1 - imported_uv[:, 1]
            untouched = np.all(authored_uv == imported_uv.astype(np.float32), axis=1)
            values = authored_uv.astype(float)
            values[:, 1] = 1 - values[:, 1]
            values[untouched] = original[key][loop_ids[untouched]]
            uvs[key] = ("CORNER", values)
    if "COLOR" in changed:
        color = mesh.color_attributes.get("COLOR0")
        if color is None or color.domain not in {"POINT", "CORNER"}:
            raise ValueError(
                "Native COLOR0 must remain a POINT or CORNER color attribute."
            )
        colors = Monstey_Foreach(color.data, "color", 4)
        if not np.isfinite(colors).all() or np.any((colors < 0) | (colors > 1)):
            raise ValueError("Native COLOR0 edits must be finite values in [0,1].")
        colors = (color.domain, np.rint(colors * 255).astype(np.uint8))
    else:
        colors = ("NATIVE", original.get("COLOR0", np.full((count, 4), 255, np.uint8)))
    joints, weights = original["JOINTS"], original["WEIGHTS_U8"]
    if groups_changed:
        joints, wf = Monstey_GroupWeights(obj, rig, count)
        weights = engine.native.Monstey_WeightsU8({"WEIGHTS": wf}, count)
    elif changed & {"BLENDINDICES", "BLENDWEIGHTS"}:
        slots_j = [
            Monstey_Attribute(mesh, "MNS_BLEND_INDEX_" + str(i)) for i in range(4)
        ]
        slots_w = [
            Monstey_Attribute(mesh, "MNS_BLEND_WEIGHT_" + str(i)) for i in range(4)
        ]
        if any(domain != "POINT" for domain, _ in slots_j + slots_w):
            raise ValueError(
                "Native blend index and weight attributes require POINT domain."
            )
        joints = np.concatenate([v for _, v in slots_j], axis=1)
        wf = np.concatenate([v for _, v in slots_w], axis=1).astype(float)
        weights = engine.native.Monstey_WeightsU8({"WEIGHTS": wf}, count)
    loop_vertices = Monstey_Foreach(mesh.loops, "vertex_index", 1, np.int32).reshape(-1)
    first_loop = {}
    for i, vertex in enumerate(loop_vertices):
        first_loop.setdefault(int(vertex), i)

    def sample(channel, vertex, loop, fallback=None):
        domain, values = channel
        if domain == "CORNER":
            if loop is None:
                if fallback is None:
                    raise ValueError(
                        "An unreferenced vertex has no source channel fallback."
                    )
                return fallback[vertex]
            return values[loop]
        return values[vertex]

    def vector(key, vertex, loop):
        domain, values = attributes[key]
        if domain == "CORNER" and loop is None:
            domain = "NATIVE"
            values = original["BINORMAL" if key == "BITANGENT" else key]
        value = sample((domain, values), vertex, loop).astype(float)
        if domain == "NATIVE":
            if not transformed:
                return value
            value = value @ Monstey_B.T
        if transformed:
            value = value @ (np.linalg.inv(linear) if key == "NORMAL" else linear.T)
            length = np.linalg.norm(value)
            if not np.isfinite(length) or length < 1e-12:
                raise ValueError("Invalid native direction after object transform.")
            value /= length
        return value @ Monstey_B

    def record(vertex, loop):
        return dict(
            POSITION=positions[vertex],
            NORMAL=vector("NORMAL", vertex, loop),
            TANGENT=vector("TANGENT", vertex, loop),
            BINORMAL=vector("BITANGENT", vertex, loop),
            COLOR0=sample(colors, vertex, loop, original.get("COLOR0")),
            JOINTS=joints[vertex],
            WEIGHTS_U8=weights[vertex],
            **{
                key: sample(value, vertex, loop, original[key])
                for key, value in uvs.items()
            },
        )

    replacements = []
    vertex_offset = loop_offset = 0
    for part in original_parts:
        vertex_count = len(part["POSITION"])
        rows = [
            record(v, first_loop.get(v))
            for v in range(vertex_offset, vertex_offset + vertex_count)
        ]
        keys = list(rows[0])

        def rowkey(row):
            return b"".join(
                np.asarray(row[key], dtype=np.float64).tobytes() for key in keys
            )

        lookup = {(vertex_offset + i, rowkey(row)): i for i, row in enumerate(rows)}
        faces = []
        for face in part["INDICES"]:
            output_face = []
            for _ in range(3):
                vertex = int(loop_vertices[loop_offset])
                row = record(vertex, loop_offset)
                key = (vertex, rowkey(row))
                if key not in lookup:
                    lookup[key] = len(rows)
                    rows.append(row)
                output_face.append(lookup[key])
                loop_offset += 1
            if np.linalg.det(linear) < 0:
                output_face[1], output_face[2] = output_face[2], output_face[1]
            faces.append(output_face)
        arrays = {key: np.asarray([row[key] for row in rows]) for key in keys}
        arrays["INDICES"] = np.asarray(faces, dtype=np.int64)
        for channel in ("TANGENT", "BINORMAL"):
            invalid = np.flatnonzero(~np.isfinite(arrays[channel]).all(axis=1))
            if len(invalid):
                raise ValueError(
                    "Native "
                    + channel
                    + " contains nonfinite vectors in the edited container at vertices "
                    + ", ".join(map(str, invalid[:8]))
                    + ". Update tangent frame explicitly before export; unchanged native files can still roundtrip byte-exact."
                )
        replacements.append(arrays)
        vertex_offset += vertex_count
    return replacements, dict(
        changed_channels=sorted(changed),
        vertex_groups_edited=groups_changed,
        corner_normals_edited=normals_changed,
        object_transform_edited=transformed,
        tangent_frame_explicitly_updated=frame_updated or frame_authored,
        weight_quantization="Largest remainder to UINT8 sum255 when edited; original bytes when unchanged",
    )


def Monstey_ExportNative(context, settings, output):
    from .publisher import (
        Monstey_Path,
        Monstey_PreserveSelection,
        Monstey_ValidateNativeRig,
    )
    from .binding import Monstey_RequireWeighted

    context.view_layer.update()
    engine = backend.Monstey_Load(context)
    template = Monstey_Path(settings.template_path, "Native template")
    target = Monstey_Path(str(output), "Native output")
    if target == template or target.suffix.lower() != ".mesh":
        raise ValueError(
            "Choose a new .mesh output, distinct from the native template."
        )
    collection = settings.native_collection
    rig = settings.native_rig
    if collection is None or rig is None:
        raise ValueError("Import the native model and rig before native export.")
    skeleton = (
        Monstey_Path(settings.skeleton_path, "Native skeleton")
        if settings.skeleton_path
        else None
    )
    rig_validation = Monstey_ValidateNativeRig(engine, [rig], template, skeleton)
    raw = template.read_bytes()
    if hashlib.sha256(raw).hexdigest() != rig["Monstey_native_template_sha256"]:
        raise ValueError(
            "The native source changed after import; reimport the current source."
        )
    native = engine.native.Monstey_ReadMesh(template)
    parts = engine.native.Monstey_ReadParts(native)
    references = [
        obj
        for obj in collection.all_objects
        if obj.type == "MESH" and obj.get("Monstey_native_reference")
    ]
    by_container = {}
    for obj in references:
        ci = obj.get("Monstey_native_container")
        if (
            type(ci) is not int
            or ci in by_container
            or not 0 <= ci < native["containers"]
        ):
            raise ValueError("Invalid or duplicated native container object.")
        if Path(obj.get("Monstey_native_template", "")).resolve() != template:
            raise ValueError("A native container belongs to a different template.")
        by_container[ci] = obj
    expected = {ci for ci, group in enumerate(parts) if group}
    if set(by_container) != expected:
        raise ValueError(
            "A native container was deleted or duplicated; source draw correspondence is incomplete."
        )
    replacements = {}
    channels = []
    with Monstey_PreserveSelection(context):
        for ci, obj in sorted(by_container.items()):
            if Monstey_BASELINE not in obj:
                raise ValueError(
                    "Native channel baseline is missing. Reimport the source using this add-on version."
                )
            baseline = json.loads(obj[Monstey_BASELINE])
            current = Monstey_Capture(obj)
            if current["modifiers"]:
                raise ValueError(
                    "Native export does not silently evaluate extra modifiers. Apply them to an editable copy first: "
                    + obj.name
                )
            if current["topology"] != baseline["topology"]:
                raise ValueError(
                    "Native draw topology changed. Native IO preserves existing draw/material assignments; use the replacement workflow for new topology."
                )
            Monstey_RequireWeighted(context, [obj], evaluated=False)
            if current == baseline:
                channels.append(
                    dict(container=ci, mode="original_bytes", changed_channels=[])
                )
                continue
            rebuilt, change = Monstey_EditedParts(
                obj, rig, parts[ci], baseline, current, engine
            )
            replacements[ci] = rebuilt
            channels.append(dict(container=ci, mode="edited_channels", **change))
    if replacements:
        encoded, build = engine.native.Monstey_BuildMesh(
            template, replacements, preserve_zero_weight_joints=True
        )
    else:
        encoded, build = raw, None
    report = dict(
        schema="Monstey_NativeRoundtrip_1",
        operation="export_native",
        source=str(template),
        output=str(target),
        source_sha256=hashlib.sha256(raw).hexdigest(),
        output_sha256=hashlib.sha256(encoded).hexdigest(),
        byte_exact_no_edit=not replacements,
        edited_containers=sorted(replacements),
        channels=channels,
        native_rig_validation=rig_validation,
        native_build=build,
        source_modified=False,
        gltf_intermediate=False,
        runtime_verified=False,
    )
    if template.read_bytes() != raw:
        raise ValueError(
            "Native source changed during export; no output was published."
        )
    engine.converter.Monstey_AtomicFiles(
        [
            (target, encoded),
            (
                Path(str(target) + ".report.json"),
                (json.dumps(report, indent=2, allow_nan=False) + "\n").encode(),
            ),
        ]
    )
    return report
