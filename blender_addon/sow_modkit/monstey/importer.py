"""Native reference geometry and rest rig, with explicit coordinate conversion."""

import hashlib
import numpy as np
import bpy
from mathutils import Matrix, Vector
from . import backend, rig_display
from .publisher import Monstey_HK_PROPERTY, Monstey_Path, Monstey_PreserveSelection

Monstey_C = Matrix(((0.01, 0, 0, 0), (0, 0, -0.01, 0), (0, 0.01, 0, 0), (0, 0, 0, 1)))
Monstey_B = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))


def Monstey_ImportNative(context, settings):
    engine = backend.Monstey_Load(context)
    mesh_path = Monstey_Path(settings.template_path, "Native mesh")
    skel = (
        Monstey_Path(settings.skeleton_path, "Native SKEL")
        if settings.skeleton_path
        else None
    )
    rig_data = backend.Monstey_LoadRig(engine).Monstey_ReadRig(mesh_path, skel)
    native = engine.native.Monstey_ReadMesh(mesh_path)
    engine.native.Monstey_ValidateNativeAllocations(native)
    parts = engine.native.Monstey_ReadParts(native)
    bones = rig_data["bones"]
    if not bones:
        raise ValueError("The native reference has no qualified rest bones.")
    made_objects = []
    made_data = []
    collection = bpy.data.collections.new("Monstey Original")
    context.scene.collection.children.link(collection)
    try:
        armature = bpy.data.armatures.new("Monstey Native Rest Rig")
        made_data.append(armature)
        rig = bpy.data.objects.new("Monstey Native Rig", armature)
        made_objects.append(rig)
        collection.objects.link(rig)
        rig.show_in_front = True
        rig["Monstey_native_template"] = str(mesh_path)
        rig["Monstey_native_template_sha256"] = hashlib.sha256(
            mesh_path.read_bytes()
        ).hexdigest()
        rig["Monstey_native_reference"] = True
        with Monstey_PreserveSelection(context):
            for obj in context.view_layer.objects:
                obj.select_set(False)
            rig.select_set(True)
            context.view_layer.objects.active = rig
            bpy.ops.object.mode_set(mode="EDIT")
            by_index = {}
            for bone in bones:
                matrix = (
                    Monstey_C @ Matrix(bone["global_bind_cm"]) @ Monstey_C.inverted()
                )
                edit = armature.edit_bones.new(bone["name"])
                edit.head = matrix.translation
                edit.tail = matrix.translation + Vector((0, 0.1, 0))
                edit.matrix = matrix
                distances = [
                    (
                        (
                            Monstey_C
                            @ Matrix(child["global_bind_cm"])
                            @ Monstey_C.inverted()
                        ).translation
                        - matrix.translation
                    ).length
                    for child in bones
                    if child["parent_hk_index"] == bone["hk_index"]
                ]
                edit.length = max(
                    0.025, min((d for d in distances if d > 0.001), default=0.1)
                )
                edit.use_connect = False
                edit[Monstey_HK_PROPERTY] = bone["hk_index"]
                edit["Monstey_native_source_index"] = bone["source_index"]
                edit["Monstey_native_name"] = bone.get("native_name") or bone["name"]
                by_index[bone["hk_index"]] = edit
            for bone in bones:
                parent = bone["parent_hk_index"]
                if parent is not None and parent >= 0:
                    by_index[bone["hk_index"]].parent = by_index[parent]
                    by_index[bone["hk_index"]].use_connect = False
            bpy.ops.object.mode_set(mode="OBJECT")
        names = {bone[Monstey_HK_PROPERTY]: bone.name for bone in armature.bones}
        mesh_objects = []
        degenerate_faces = []
        for container_index, group in enumerate(parts):
            if not group:
                continue
            positions = []
            triangles = []
            normals = []
            native_normals = []
            tangents = []
            bitangents = []
            blend_indices = []
            blend_weights = []
            uvs = {}
            colors = []
            influences = []
            uv_names = sorted(
                {key for part in group for key in part if key.startswith("UV")}
            )
            for key in uv_names:
                uvs[key] = []
            for part in group:
                offset = len(positions)
                pos = part["POSITION"]
                positions.extend([tuple(Monstey_B @ Vector(v[:3]) * 0.01) for v in pos])
                triangles.extend(
                    tuple(int(v) + offset for v in face) for face in part["INDICES"]
                )
                normals.extend(
                    tuple((Monstey_B @ Vector(v[:3])).normalized())
                    for v in part["NORMAL"]
                )
                for key in uv_names:
                    channel = part.get(key)
                    uvs[key].extend(
                        [(float(v[0]), 1.0 - float(v[1])) for v in channel]
                        if channel is not None
                        else [(0.0, 0.0)] * len(pos)
                    )
                native_normals.extend(
                    (float(v[0]), -float(v[2]), float(v[1])) for v in part["NORMAL"]
                )
                tangents.extend(
                    (float(v[0]), -float(v[2]), float(v[1])) for v in part["TANGENT"]
                )
                bitangents.extend(
                    (float(v[0]), -float(v[2]), float(v[1])) for v in part["BINORMAL"]
                )
                blend_indices.extend(
                    tuple(int(x) for x in row) for row in part["JOINTS"]
                )
                blend_weights.extend(
                    tuple(int(x) / 255.0 for x in row) for row in part["WEIGHTS_U8"]
                )
                source_colors = part.get("COLOR0")
                colors.extend(
                    [tuple(float(x) / 255 for x in row) for row in source_colors]
                    if source_colors is not None
                    else [(1.0, 1.0, 1.0, 1.0)] * len(pos)
                )
                for joints, weights in zip(part["JOINTS"], part["WEIGHTS_U8"]):
                    record = {}
                    for hk, weight in zip(joints, weights):
                        if int(weight):
                            if int(hk) not in names:
                                raise ValueError(
                                    "Native vertex refers to an absent HK bone."
                                )
                            record[int(hk)] = (
                                record.get(int(hk), 0.0) + int(weight) / 255.0
                            )
                    influences.append(record)
            triangle_positions = np.asarray(positions, dtype=float)[
                np.asarray(triangles, dtype=np.int64)
            ]
            cross = np.cross(
                triangle_positions[:, 1] - triangle_positions[:, 0],
                triangle_positions[:, 2] - triangle_positions[:, 0],
            )
            flat = np.nonzero(np.sum(cross * cross, axis=1) <= 1e-20)[0]
            if len(flat):
                degenerate_faces.append(
                    dict(
                        container=container_index,
                        count=int(len(flat)),
                        first_triangle_indices=flat[:32].tolist(),
                    )
                )
            mesh = bpy.data.meshes.new("Original container " + str(container_index))
            made_data.append(mesh)
            mesh.from_pydata(positions, [], triangles)
            mesh.update()
            for polygon in mesh.polygons:
                polygon.use_smooth = True
            mesh.normals_split_custom_set_from_vertices(normals)
            for key, channel in uvs.items():
                layer = mesh.uv_layers.new(name=key)
                for loop in mesh.loops:
                    layer.data[loop.index].uv = channel[loop.vertex_index]
            # Preserve native channels independently of Blender's normal encoding.
            # These fields also survive save/load and expose exact source values.
            for name, values in (
                ("MNS_NORMAL", native_normals),
                ("MNS_TANGENT", tangents),
                ("MNS_BITANGENT", bitangents),
            ):
                attribute = mesh.attributes.new(
                    name=name, type="FLOAT_VECTOR", domain="POINT"
                )
                attribute.data.foreach_set(
                    "vector", np.asarray(values, dtype=np.float32).reshape(-1)
                )
            for slot in range(4):
                index = mesh.attributes.new(
                    name=f"MNS_BLEND_INDEX_{slot}", type="INT", domain="POINT"
                )
                index.data.foreach_set(
                    "value", np.asarray(blend_indices, dtype=np.int32)[:, slot]
                )
                weight = mesh.attributes.new(
                    name=f"MNS_BLEND_WEIGHT_{slot}", type="FLOAT", domain="POINT"
                )
                weight.data.foreach_set(
                    "value", np.asarray(blend_weights, dtype=np.float32)[:, slot]
                )
            color = mesh.color_attributes.new(
                name="COLOR0", type="FLOAT_COLOR", domain="CORNER"
            )
            for loop in mesh.loops:
                color.data[loop.index].color = colors[loop.vertex_index]
            mesh.color_attributes.active_color = color
            obj = bpy.data.objects.new(
                "Original container " + str(container_index), mesh
            )
            made_objects.append(obj)
            collection.objects.link(obj)
            obj.color = (0.05, 0.8, 1.0, 1.0)
            obj["Monstey_native_reference"] = True
            obj["Monstey_role"] = "original"
            obj["Monstey_native_container"] = container_index
            obj["Monstey_native_template"] = str(mesh_path)
            obj["Monstey_reference_display"] = "SOLID"
            for hk, name in names.items():
                obj.vertex_groups.new(name=name)
            for vertex, record in enumerate(influences):
                for hk, weight in record.items():
                    obj.vertex_groups[names[hk]].add([vertex], weight, "REPLACE")
            modifier = obj.modifiers.new("Monstey Native Rig", "ARMATURE")
            modifier.object = rig
            obj.parent = rig
            obj.matrix_parent_inverse = Matrix.Identity(4)
            mesh_objects.append(obj)
        from .native_io import Monstey_Capture
        import json

        for obj in mesh_objects:
            obj["Monstey_native_channel_baseline"] = json.dumps(
                Monstey_Capture(obj), separators=(",", ":")
            )
        settings.native_rig = rig
        settings.native_donor = mesh_objects[0] if mesh_objects else None
        settings.native_collection = collection
        settings.binding = "AUTO_NATIVE"
        settings.container_count = native["containers"]
        settings.original_visible = True
        used_hk = set()
        for group in parts:
            for part in group:
                used_hk.update(
                    map(int, np.unique(part["JOINTS"][part["WEIGHTS_U8"] > 0]))
                )
        rig["Monstey_weighted_hk"] = sorted(used_hk)
        display = rig_display.Monstey_Apply(
            rig, settings.rig_display, settings.show_rig_helpers
        )
        warnings = list(rig_data.get("warnings", []))
        warnings.append(
            "Blender re-encodes display normals. Direct native export preserves stored source vectors when unedited; replacement export uses Blender normals."
        )
        if degenerate_faces:
            count = sum(row["count"] for row in degenerate_faces)
            warnings.append(
                str(count)
                + " native zero-area triangles were preserved. Their Blender preview/replacement normals may differ; the direct native path retains the stored source channels."
            )
        return dict(
            operation="import_native",
            objects=[obj.name for obj in mesh_objects],
            rig=rig.name,
            bones=len(bones),
            containers=native["containers"],
            warnings=warnings,
            rig_display=display,
            normals_reencoded_by_blender=True,
            degenerate_faces=degenerate_faces,
            faces_removed=False,
            coordinate_conversion="(x, -z, y) / 100; rest matrices C * M * inverse(C); UV (u, 1-v)",
            hk_indices_preserved=True,
            native_sources_modified=False,
            runtime_verified=False,
        )
    except BaseException:
        active = context.view_layer.objects.active
        if active in made_objects and active.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for obj in reversed(made_objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        for data in reversed(made_data):
            if data.users == 0:
                if isinstance(data, bpy.types.Mesh):
                    bpy.data.meshes.remove(data)
                else:
                    bpy.data.armatures.remove(data)
        bpy.data.collections.remove(collection)
        raise


def Monstey_ImportCustom(context, settings):
    import addon_utils

    addon_utils.enable("io_scene_gltf2", default_set=False, persistent=False)
    path = Monstey_Path(settings.custom_path, "Custom GLB")
    if path.suffix.lower() != ".glb" or not path.is_file():
        raise ValueError("Choose a binary glTF .glb custom model.")
    before = set(bpy.data.objects)
    try:
        with Monstey_PreserveSelection(context):
            result = bpy.ops.import_scene.gltf(
                filepath=str(path), import_pack_images=True
            )
            if result != {"FINISHED"}:
                raise ValueError("Official glTF importer did not finish.")
        made = [obj for obj in bpy.data.objects if obj not in before]
        meshes = [obj for obj in made if obj.type == "MESH"]
        if not meshes:
            raise ValueError("The GLB contains no mesh objects.")
        collection = bpy.data.collections.new("Monstey Custom")
        context.scene.collection.children.link(collection)
        for obj in made:
            collection.objects.link(obj)
            for old in list(obj.users_collection):
                if old != collection:
                    old.objects.unlink(obj)
            obj["Monstey_custom_model"] = True
            obj["Monstey_role"] = "custom"
        settings.custom_collection = collection
        settings.custom_object = meshes[0]
        for obj in context.view_layer.objects:
            obj.select_set(False)
        for obj in meshes:
            obj.select_set(True)
        context.view_layer.objects.active = meshes[0]
        return dict(
            operation="import_custom",
            objects=[o.name for o in meshes],
            source=str(path),
            original_kept=True,
        )
    except BaseException:
        for obj in [obj for obj in bpy.data.objects if obj not in before]:
            bpy.data.objects.remove(obj, do_unlink=True)
        raise
