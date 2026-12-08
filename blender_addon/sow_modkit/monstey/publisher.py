"""Publish Blender selection through the official glTF exporter and shared codec."""

from contextlib import contextmanager
import hashlib
import copy
import struct
import numpy as np
import json
from pathlib import Path
import tempfile
import bpy
from . import backend, binding

Monstey_HK_PROPERTY = "Monstey_native_hk_index"


def Monstey_Path(value, label):
    if not value:
        raise ValueError(label + " is required.")
    return Path(bpy.path.abspath(value)).expanduser().resolve()


@contextmanager
def Monstey_PreserveSelection(context):
    selected = list(context.selected_objects)
    active = context.view_layer.objects.active
    mode = active.mode if active else "OBJECT"
    frame = context.scene.frame_current
    subframe = context.scene.frame_subframe
    try:
        if active and mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        yield
    finally:
        current = context.view_layer.objects.active
        if current and current.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for obj in context.view_layer.objects:
            obj.select_set(False)
        for obj in selected:
            if context.view_layer.objects.get(obj.name) is obj:
                obj.select_set(True)
        if active and context.view_layer.objects.get(active.name) is active:
            context.view_layer.objects.active = active
            if mode != "OBJECT":
                bpy.ops.object.mode_set(mode=mode)
        else:
            context.view_layer.objects.active = None
        if (
            context.scene.frame_current != frame
            or context.scene.frame_subframe != subframe
        ):
            context.scene.frame_set(frame, subframe=subframe)


def Monstey_Selection(context):
    meshes = [obj for obj in context.selected_objects if obj.type == "MESH"]
    if not meshes:
        raise ValueError("Select at least one mesh object to publish.")
    if any(obj.get("Monstey_native_reference") for obj in meshes):
        raise ValueError(
            "Select only custom meshes. The original reference is excluded from publication."
        )
    if any(obj.get("Monstey_cloth_sim") for obj in meshes):
        raise ValueError(
            "A cloth simulation mesh is selected. It is written into the SKEL, not published as a model."
        )
    rigs = set()
    for obj in meshes:
        rig = obj.find_armature()
        if rig:
            rigs.add(rig)
    for rig in rigs:
        if context.view_layer.objects.get(rig.name) is not rig:
            raise ValueError(
                "The associated armature must be in the current view layer."
            )
    return meshes, sorted(rigs, key=lambda obj: obj.name)


def Monstey_Export(context, path, apply_modifiers=True):
    import addon_utils

    addon_utils.enable("io_scene_gltf2", default_set=False, persistent=False)
    meshes, rigs = Monstey_Selection(context)
    parameters = dict(
        filepath=str(path),
        export_format="GLB",
        use_selection=True,
        use_visible=False,
        export_yup=True,
        export_apply=apply_modifiers,
        export_animations=False,
        export_skins=True,
        export_all_influences=True,
        export_influence_nb=8,
        export_rest_position_armature=True,
        export_current_frame=True,
        export_def_bones=False,
        export_leaf_bone=False,
        export_armature_object_remove=True,
        export_hierarchy_flatten_bones=False,
        export_morph=False,
        export_materials="PLACEHOLDER",
        export_image_format="NONE",
        export_texcoords=True,
        export_normals=True,
        export_tangents=False,
        export_vertex_color="ACTIVE",
        export_all_vertex_colors=False,
        export_active_vertex_color_when_no_material=True,
        export_cameras=False,
        export_lights=False,
    )
    properties = bpy.ops.export_scene.gltf.get_rna_type().properties
    missing = set(parameters) - set(properties.keys())
    if missing:
        raise ValueError(
            "This Blender glTF exporter lacks required options: "
            + ", ".join(sorted(missing))
        )
    with Monstey_PreserveSelection(context):
        disabled = []
        try:
            if not apply_modifiers:
                # The glTF exporter still queries evaluated skin data with
                # export_apply=False. Nodes may remove that data even though the
                # exported positions come from the base mesh. Disable only the
                # explicitly excluded modifiers for this export transaction.
                for obj in meshes:
                    for modifier in obj.modifiers:
                        if modifier.type != "ARMATURE":
                            disabled.append(
                                (modifier, modifier.show_viewport, modifier.show_render)
                            )
                            modifier.show_viewport = False
                            modifier.show_render = False
                context.view_layer.update()
            for obj in context.view_layer.objects:
                obj.select_set(False)
            for obj in meshes + rigs:
                obj.select_set(True)
            context.view_layer.objects.active = meshes[0]
            result = bpy.ops.export_scene.gltf(**parameters)
            if result != {"FINISHED"} or not path.is_file():
                raise ValueError(
                    "Official Blender glTF export did not produce a complete GLB."
                )
        finally:
            for modifier, viewport, render in reversed(disabled):
                modifier.show_viewport = viewport
                modifier.show_render = render
            if disabled:
                context.view_layer.update()
    return meshes, rigs, parameters


def Monstey_FixBakedMirrors(path, meshes, engine):
    """Repair the qualified Blender 5.2.2 skinned-mirror export defect.

    Provenance comes from the selected Blender objects and exported mesh-node
    names. Artistic normals are never used to decide whether to reverse faces.
    Each corrected node gets private index accessors, so shared data stay intact.
    """
    reflected = {
        obj.name
        for obj in meshes
        if obj.find_armature() is not None
        and obj.matrix_world.to_3x3().determinant() < 0
    }
    if not reflected:
        return []
    if tuple(bpy.app.version) != (5, 2, 2):
        raise ValueError(
            "Skinned mirror export is qualified for Blender 5.2.2. Apply the negative scale explicitly before export on other versions."
        )
    glb = engine.gltf.Monstey_GLB(path)
    doc = copy.deepcopy(glb.doc)
    if len(doc.get("buffers", [])) != 1 or doc["buffers"][0].get("uri"):
        raise ValueError(
            "Reflected skinned export requires a single embedded Blender buffer."
        )
    binary = bytearray(glb.buffers[0])
    corrections = []
    for name in sorted(reflected):
        nodes = [
            (i, node)
            for i, node in enumerate(doc.get("nodes", []))
            if node.get("name") == name and "mesh" in node and "skin" in node
        ]
        if len(nodes) != 1:
            raise ValueError(
                "Cannot uniquely associate reflected Blender object with its exported skin: "
                + name
            )
        node_id, node = nodes[0]
        parts = [part for part in glb.primitives if part["node"] == node_id]
        if not parts:
            raise ValueError(
                "Reflected source has no exported triangle primitives: " + name
            )
        determinants = [float(np.linalg.det(part["world"][:3, :3])) for part in parts]
        if all(value < 0 for value in determinants):
            continue  # The regular converter handles an unbaked reflection.
        if not all(value > 0 for value in determinants):
            raise ValueError("Ambiguous reflection transforms in " + name)
        replacement = copy.deepcopy(doc["meshes"][node["mesh"]])
        count = 0
        for part in parts:
            indices = part["indices"][:, [0, 2, 1]].astype("<u4").reshape(-1)
            binary.extend(bytes((-len(binary)) % 4))
            offset = len(binary)
            payload = indices.tobytes()
            binary.extend(payload)
            view = len(doc["bufferViews"])
            doc["bufferViews"].append(
                {
                    "buffer": 0,
                    "byteOffset": offset,
                    "byteLength": len(payload),
                    "target": 34963,
                }
            )
            accessor = len(doc["accessors"])
            doc["accessors"].append(
                {
                    "bufferView": view,
                    "byteOffset": 0,
                    "componentType": 5125,
                    "count": len(indices),
                    "type": "SCALAR",
                }
            )
            replacement["primitives"][part["primitive"]]["indices"] = accessor
            count += len(indices) // 3
        node["mesh"] = len(doc["meshes"])
        doc["meshes"].append(replacement)
        corrections.append(
            {
                "object": name,
                "triangles": count,
                "reason": "Blender 5.2.2 baked a skinned reflection without reversing triangle winding",
            }
        )
    if corrections:
        doc["buffers"][0]["byteLength"] = len(binary)
        text = json.dumps(
            doc, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode()
        text += b" " * ((-len(text)) % 4)
        binary.extend(bytes((-len(binary)) % 4))
        encoded = (
            struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(binary))
            + struct.pack("<II", len(text), 0x4E4F534A)
            + text
            + struct.pack("<II", len(binary), 0x004E4942)
            + binary
        )
        path.write_bytes(
            encoded
        )  # This is the private temporary export, never the source.
        engine.gltf.Monstey_GLB(path)
    return corrections


def Monstey_JointTables(glb, rigs):
    indices_by_name = {}
    for rig in rigs:
        for bone in rig.data.bones:
            if Monstey_HK_PROPERTY in bone:
                value = bone[Monstey_HK_PROPERTY]
                if type(value) is not int or value < 0:
                    raise ValueError("Invalid native HK bone property on " + bone.name)
                if bone.name in indices_by_name and indices_by_name[bone.name] != value:
                    raise ValueError(
                        "Two armatures have conflicting native indices for " + bone.name
                    )
                indices_by_name[bone.name] = value
    tables = []
    for index, skin in enumerate(glb.doc.get("skins", [])):
        joints = []
        for joint_index, node_index in enumerate(skin["joints"]):
            node = glb.doc["nodes"][node_index]
            name = node.get("name", "")
            joints.append(
                dict(
                    index=joint_index,
                    node=node_index,
                    name=name,
                    native_hk_index=indices_by_name.get(name),
                )
            )
        tables.append(dict(skin=index, joints=joints))
    return tables


def Monstey_Mapping(glb, rigs, settings, path):
    tables = Monstey_JointTables(glb, rigs)
    for primitive in glb.primitives:
        for key in primitive["attributes"]:
            if (
                key.startswith(("JOINTS_", "WEIGHTS_"))
                and int(key.rsplit("_", 1)[1]) > 1
            ):
                raise ValueError(
                    "More than eight exported source influences are not supported. Prune weights explicitly before publishing."
                )
    if settings.binding == "RIGID":
        return None, tables
    if not tables:
        raise ValueError(
            "Mapped publishing needs a mesh bound to an armature. Bind or weight the custom mesh first."
        )
    joint_nodes = [
        tuple(glb.doc["skins"][primitive["skin"]]["joints"])
        for primitive in glb.primitives
        if primitive["skin"] is not None
    ]
    if not joint_nodes or any(row != joint_nodes[0] for row in joint_nodes):
        raise ValueError("Publish one compatible armature and joint table at a time.")
    table = next(
        row
        for row in tables
        if tuple(glb.doc["skins"][row["skin"]]["joints"]) == joint_nodes[0]
    )
    if settings.binding == "AUTO_NATIVE":
        mapping = {
            str(j["index"]): j["native_hk_index"]
            for j in table["joints"]
            if j["native_hk_index"] is not None
        }
        if not mapping:
            raise ValueError(
                "The armature has no native HK indices. Import the native rig or choose an explicit mapping JSON."
            )
    else:
        mapping_file = Monstey_Path(settings.mapping_file, "Mapping JSON")
        if mapping_file.stat().st_size > 1024 * 1024:
            raise ValueError("Mapping JSON exceeds 1 MiB.")
        supplied = json.loads(mapping_file.read_text(encoding="utf-8-sig"))
        if not isinstance(supplied, dict) or not supplied:
            raise ValueError("Mapping JSON must be a nonempty object.")
        if settings.binding == "MAPPED_NAMES":
            names = [j["name"] for j in table["joints"]]
            if len(names) != len(set(names)):
                raise ValueError(
                    "Exported skin has duplicate names; use an exact exported index mapping instead."
                )
            unknown = set(supplied) - set(names)
            if unknown:
                raise ValueError(
                    "Mapping has names not present in the exported skin: "
                    + ", ".join(sorted(unknown))
                )
            mapping = {
                str(j["index"]): supplied[j["name"]]
                for j in table["joints"]
                if j["name"] in supplied
            }
        else:
            mapping = supplied
    path.write_text(json.dumps(mapping, indent=2), encoding="utf-8")
    return path, tables


def Monstey_Inspect(context, settings):
    engine = backend.Monstey_Load(context)
    template = Monstey_Path(settings.template_path, "Native template")
    result = engine.converter.Monstey_Inspect(template)
    if result["type"] != "MMSH17":
        raise ValueError("The template must be an MMSH v17 native .mesh file.")
    settings.container_count = len(result["containers"])
    settings.template_info = json.dumps(result, ensure_ascii=True)
    settings.template_fingerprint = hashlib.sha256(template.read_bytes()).hexdigest()
    return result


def Monstey_ValidateNativeRig(engine, rigs, template, skeleton_path=None):
    from mathutils import Matrix
    from .importer import Monstey_C

    if len(rigs) != 1:
        raise ValueError(
            "Automatic native mapping needs exactly one imported native armature."
        )
    rig = rigs[0]
    fingerprint = hashlib.sha256(template.read_bytes()).hexdigest()
    if rig.get("Monstey_native_template_sha256") != fingerprint:
        raise ValueError(
            "The native rig belongs to a different template. Import the selected template rig before publishing."
        )
    if (
        max(
            abs(rig.matrix_world[i][j] - float(i == j))
            for i in range(4)
            for j in range(4)
        )
        > 1e-6
    ):
        raise ValueError(
            "The native armature object transform changed. Align the custom model to the unchanged native rig instead."
        )
    expected = backend.Monstey_LoadRig(engine).Monstey_ReadRig(template, skeleton_path)
    bones = {}
    for bone in rig.data.bones:
        if Monstey_HK_PROPERTY not in bone:
            continue
        hk = bone[Monstey_HK_PROPERTY]
        if type(hk) is not int or hk in bones:
            raise ValueError(
                "Duplicate or invalid native HK index on bone " + bone.name
            )
        bones[hk] = bone
    if set(bones) != {bone["hk_index"] for bone in expected["bones"]}:
        raise ValueError(
            "Native rig bones were added, removed or lost their HK indices. Reimport the original rig."
        )
    for native in expected["bones"]:
        bone = bones[native["hk_index"]]
        matrix = Monstey_C @ Matrix(native["global_bind_cm"]) @ Monstey_C.inverted()
        error = max(
            abs(bone.matrix_local[i][j] - matrix[i][j])
            for i in range(4)
            for j in range(4)
        )
        if error > 5e-5:
            raise ValueError(
                "Rest transform changed on bone "
                + bone.name
                + ". Restore the native rest rig; Pose Mode is allowed, silent bind-pose retargeting is not."
            )
        parent = bone.parent.get(Monstey_HK_PROPERTY) if bone.parent else None
        expected_parent = native["parent_hk_index"]
        if expected_parent is not None and expected_parent < 0:
            expected_parent = None
        if parent != expected_parent:
            raise ValueError("Native parent hierarchy changed on bone " + bone.name)
    return dict(
        template_sha256=fingerprint,
        bones_checked=len(bones),
        rest_transforms_preserved=True,
        hierarchy_preserved=True,
        rig_world_identity=True,
    )


def Monstey_Publish(context, settings, preflight=False):
    context.view_layer.update()
    engine = backend.Monstey_Load(context)
    template = Monstey_Path(settings.template_path, "Native template")
    output = Monstey_Path(settings.output_path, "Output .mesh")
    if output.suffix.lower() != ".mesh":
        raise ValueError("Choose an output filename ending in .mesh.")
    if bpy.data.filepath and output == Path(bpy.data.filepath).resolve():
        raise ValueError("Output cannot replace the Blender project.")
    rig_proof = None
    if settings.binding == "AUTO_NATIVE":
        _, selected_rigs = Monstey_Selection(context)
        skeleton = (
            Monstey_Path(settings.skeleton_path, "Native skeleton")
            if settings.skeleton_path
            else None
        )
        rig_proof = Monstey_ValidateNativeRig(engine, selected_rigs, template, skeleton)
    if settings.binding != "RIGID":
        selected_meshes, _ = Monstey_Selection(context)
        with Monstey_PreserveSelection(context):
            binding.Monstey_RequireWeighted(
                context, selected_meshes, evaluated=settings.apply_modifiers
            )
    with tempfile.TemporaryDirectory(prefix="monstey-publisher-") as folder:
        temporary = Path(folder)
        glb_path = temporary / "selection.glb"
        meshes, rigs, options = Monstey_Export(
            context, glb_path, settings.apply_modifiers
        )
        mirror_corrections = Monstey_FixBakedMirrors(glb_path, meshes, engine)
        glb = engine.gltf.Monstey_GLB(glb_path)
        mapping, tables = Monstey_Mapping(
            glb, rigs, settings, temporary / "mapping.json"
        )
        arguments = [
            "preflight" if preflight else "convert",
            "--input",
            str(glb_path),
            "--template",
            str(template),
            "--output",
            str(output),
            "--container",
            str(settings.container_index),
            "--scale",
            str(settings.scale),
            "--binding",
            "rigid" if settings.binding == "RIGID" else "mapped",
            "--bone",
            str(settings.rigid_bone),
            "--rotate-x",
            str(settings.rotation_x),
            "--rotate-y",
            str(settings.rotation_y),
            "--rotate-z",
            str(settings.rotation_z),
        ]
        if mapping:
            arguments += ["--map", str(mapping)]
        args = engine.cli.Monstey_Arguments(arguments)
        encoded, report, target, report_path, texdir, textures = (
            engine.converter.Monstey_Prepare(args)
        )
        if texdir or textures:
            raise ValueError(
                "Publisher does not implicitly create native materials or textures."
            )
        report["blender_publisher"] = dict(
            version="0.2.0",
            blender=bpy.app.version_string,
            blend_file=bpy.data.filepath or None,
            objects=[obj.name for obj in meshes],
            armatures=[obj.name for obj in rigs],
            joint_tables=tables,
            mapping_mode=settings.binding,
            official_exporter=True,
            exporter_options={k: v for k, v in options.items() if k != "filepath"},
            source_glb_temporary=True,
            object_mode_and_selection_restored=True,
            scene_unit_scale=context.scene.unit_settings.scale_length,
            mirrored_skin_winding_corrections=mirror_corrections,
            tangent_frame="Recomputed from final native-space positions, normals and UV0; Blender glTF tangent export is not used",
            native_materials_preserved=True,
            automatic_rigging=False,
            native_rig_validation=rig_proof,
        )
        report["preflight_passed"] = True
        report["files_written"] = not preflight
        if not preflight:
            engine.converter.Monstey_AtomicFiles(
                [
                    (target, encoded),
                    (
                        report_path,
                        (
                            json.dumps(
                                report, indent=2, ensure_ascii=True, allow_nan=False
                            )
                            + "\n"
                        ).encode(),
                    ),
                ]
            )
        return report


def Monstey_SaveJointTable(context, settings, output):
    destination = Monstey_Path(output, "Joint table output")
    if destination.suffix.lower() != ".json" or destination.exists():
        raise ValueError("Choose a new .json path for the joint table.")
    engine = backend.Monstey_Load(context)
    selected_meshes, selected_rigs = Monstey_Selection(context)
    if selected_rigs:
        with Monstey_PreserveSelection(context):
            binding.Monstey_RequireWeighted(
                context, selected_meshes, evaluated=settings.apply_modifiers
            )
    with tempfile.TemporaryDirectory(prefix="monstey-joints-") as folder:
        source = Path(folder) / "selection.glb"
        meshes, rigs, _ = Monstey_Export(context, source, settings.apply_modifiers)
        glb = engine.gltf.Monstey_GLB(source)
        result = dict(
            schema="Monstey_BlenderJointTables_1",
            objects=[obj.name for obj in meshes],
            tables=Monstey_JointTables(glb, rigs),
            note="Indices refer to this exact official GLB export. Name or imported-native mapping is preferred when the rig can change.",
        )
        engine.converter.Monstey_AtomicFiles(
            [
                (
                    destination,
                    (json.dumps(result, indent=2, ensure_ascii=True) + "\n").encode(),
                )
            ]
        )
        return result
