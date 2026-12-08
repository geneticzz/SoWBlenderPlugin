"""Four-stage Blender workflow UI. Geometry/rig/conversion stay in core modules.

This module owns panels and viewport interaction operators only. It adds no Scene
properties, does not write game resources, and never replaces custom materials.
"""

import json
import textwrap
import bpy
from bpy.props import EnumProperty

Monstey_CATEGORY = "Monstey"


def Monstey_Settings(context):
    return getattr(context.scene, "monstey_publisher", None)


def Monstey_Text(layout, message, icon="NONE", width=44):
    lines = textwrap.wrap(str(message), width=width, break_long_words=False) or [""]
    for index, line in enumerate(lines):
        layout.label(text=line, icon=icon if index == 0 else "NONE")


def Monstey_Info(settings):
    try:
        value = json.loads(settings.template_info or "{}")
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def Monstey_CustomScope(context, settings):
    """Honor an explicitly chosen mesh outside the last imported collection."""
    collection = getattr(settings, "custom_collection", None)
    imported = list(collection.all_objects) if collection else []
    chosen = settings.custom_object
    objects = [chosen] if chosen and chosen not in imported else imported or [chosen]
    return [
        obj
        for obj in objects
        if obj
        and not obj.get("Monstey_native_reference")
        and not obj.get("Monstey_cloth_sim")
        and context.view_layer.objects.get(obj.name) is obj
    ]


def Monstey_CustomObjects(context, settings):
    return [obj for obj in Monstey_CustomScope(context, settings) if obj.type == "MESH"]


def Monstey_SelectedCustom(context):
    selected = [obj for obj in context.selected_objects if obj.type == "MESH"]
    originals = [obj for obj in selected if obj.get("Monstey_native_reference")]
    return selected, originals


def Monstey_ExportIssues(context, settings):
    """Cheap UI checks only. The codec preflight validates all vertex influences."""
    issues = []
    if not settings.template_path:
        issues.append("Choose a native .mesh template in Original.")
    if not settings.output_path:
        issues.append("Choose a new output .mesh filename.")
    if (
        settings.container_count
        and settings.container_index >= settings.container_count
    ):
        issues.append("Target container is outside the inspected template.")
    selected, originals = Monstey_SelectedCustom(context)
    if not selected:
        issues.append("Select the custom mesh objects to export.")
    if originals:
        issues.append(
            "Original reference meshes are selected. Select custom meshes only."
        )
    if any(obj.get("Monstey_cloth_sim") for obj in selected):
        issues.append(
            "A cloth simulation mesh is selected. Select custom meshes only."
        )
    if settings.binding != "RIGID":
        if not any(obj.find_armature() for obj in selected if obj not in originals):
            issues.append("Bind and weight the custom model before mapped export.")
        if (
            settings.binding in {"MAPPED_NAMES", "MAPPED_INDICES"}
            and not settings.mapping_file
        ):
            issues.append("Choose the explicit mapping JSON for this binding mode.")
    return issues


def Monstey_SelectCustom(context):
    settings = Monstey_Settings(context)
    objects = Monstey_CustomObjects(context, settings)
    if not objects:
        raise ValueError("Import a custom model or choose a custom mesh first.")
    active = context.view_layer.objects.active
    if active and active.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for obj in context.view_layer.objects:
        obj.select_set(False)
    for obj in objects:
        obj.hide_set(False)
        obj.select_set(True)
    preferred = settings.custom_object
    context.view_layer.objects.active = (
        preferred if preferred in objects else objects[0]
    )
    return objects


class Monstey_OT_ui_select_custom(bpy.types.Operator):
    bl_idname = "monstey_mesh.ui_select_custom"
    bl_label = "Select custom meshes"
    bl_description = (
        "Select imported custom meshes and exclude original references from export"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        settings = Monstey_Settings(context)
        return settings is not None and bool(Monstey_CustomObjects(context, settings))

    def execute(self, context):
        try:
            objects = Monstey_SelectCustom(context)
            self.report(
                {"INFO"}, "Selected " + str(len(objects)) + " custom mesh objects."
            )
            return {"FINISHED"}
        except (ValueError, RuntimeError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}


class Monstey_OT_ui_preview_mode(bpy.types.Operator):
    bl_idname = "monstey_mesh.ui_preview_mode"
    bl_label = "Preview models"
    bl_description = (
        "Change viewport visibility only; custom material nodes remain intact"
    )
    bl_options = {"REGISTER", "UNDO"}

    mode: EnumProperty(
        items=[
            ("ORIGINAL", "Original", "Show the original reference"),
            ("MODEL", "Model", "Show custom geometry"),
            ("BOTH", "Both", "Compare original and custom geometry"),
        ],
        default="BOTH",
    )

    @classmethod
    def poll(cls, context):
        return Monstey_Settings(context) is not None

    def execute(self, context):
        settings = Monstey_Settings(context)
        settings.original_visible = self.mode != "MODEL"
        for obj in Monstey_CustomScope(context, settings):
            obj.hide_set(self.mode == "ORIGINAL")
        return {"FINISHED"}


class Monstey_OT_ui_focus_selected(bpy.types.Operator):
    bl_idname = "monstey_mesh.ui_focus_selected"
    bl_label = "Focus selection"
    bl_description = "Frame the selected objects in the current 3D View"

    @classmethod
    def poll(cls, context):
        return (
            context.area is not None
            and context.area.type == "VIEW_3D"
            and bool(context.selected_objects)
        )

    def execute(self, context):
        region = next(
            (region for region in context.area.regions if region.type == "WINDOW"), None
        )
        if region is None:
            self.report({"ERROR"}, "Use this action from a 3D View.")
            return {"CANCELLED"}
        with context.temp_override(region=region):
            bpy.ops.view3d.view_selected(use_all_regions=False)
        return {"FINISHED"}


class Monstey_OT_ui_transform_tool(bpy.types.Operator):
    bl_idname = "monstey_mesh.ui_transform_tool"
    bl_label = "Transform custom model"
    bl_description = (
        "Select custom meshes and activate a standard Blender transform tool"
    )

    tool: EnumProperty(
        items=[
            ("move", "Move", "Move the custom model"),
            ("rotate", "Rotate", "Rotate the custom model"),
            ("scale", "Scale", "Scale the custom model"),
        ],
        default="move",
    )

    @classmethod
    def poll(cls, context):
        settings = Monstey_Settings(context)
        return (
            context.area is not None
            and context.area.type == "VIEW_3D"
            and settings is not None
            and bool(Monstey_CustomObjects(context, settings))
        )

    def execute(self, context):
        try:
            Monstey_SelectCustom(context)
            bpy.ops.wm.tool_set_by_id(name="builtin." + self.tool)
            return {"FINISHED"}
        except (ValueError, RuntimeError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}


class Monstey_OT_ui_copy_report(bpy.types.Operator):
    bl_idname = "monstey_mesh.ui_copy_report"
    bl_label = "Copy report"
    bl_description = "Copy the latest JSON report for debugging or sharing"

    @classmethod
    def poll(cls, context):
        settings = Monstey_Settings(context)
        return settings is not None and bool(settings.last_report_json)

    def execute(self, context):
        context.window_manager.clipboard = Monstey_Settings(context).last_report_json
        self.report({"INFO"}, "JSON report copied.")
        return {"FINISHED"}


class Monstey_PT_publisher(bpy.types.Panel):
    bl_idname = "MONSTEY_PT_publisher"
    bl_label = "Monstey Mesh Publisher"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = Monstey_CATEGORY

    @classmethod
    def poll(cls, context):
        return Monstey_Settings(context) is not None

    def draw(self, context):
        layout = self.layout
        settings = Monstey_Settings(context)
        row = layout.row(align=True)
        row.prop(settings, "step", expand=True)
        box = layout.box()
        original = settings.native_donor is not None
        custom = settings.custom_object is not None
        box.label(
            text="Original reference: " + ("loaded" if original else "not imported"),
            icon="CHECKMARK" if original else "INFO",
        )
        box.label(
            text="Custom model: " + ("loaded" if custom else "not imported"),
            icon="CHECKMARK" if custom else "INFO",
        )
        if settings.last_status:
            Monstey_Text(layout, settings.last_status, icon="INFO")


class Monstey_PT_original(bpy.types.Panel):
    bl_idname = "MONSTEY_PT_original"
    bl_parent_id = "MONSTEY_PT_publisher"
    bl_label = "1. Original"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = Monstey_CATEGORY

    @classmethod
    def poll(cls, context):
        settings = Monstey_Settings(context)
        return settings is not None and settings.step == "ORIGINAL"

    def draw(self, context):
        layout = self.layout
        settings = Monstey_Settings(context)
        layout.use_property_split = True
        layout.prop(settings, "template_path", text="Native mesh")
        layout.prop(settings, "skeleton_path", text="SKEL (optional)")
        row = layout.row(align=True)
        row.operator("monstey_mesh.inspect_template", text="Inspect", icon="VIEWZOOM")
        row.operator(
            "monstey_mesh.import_native", text="Import original", icon="IMPORT"
        )
        info = Monstey_Info(settings)
        if info:
            box = layout.box()
            box.label(text=str(info.get("type", "Native mesh")), icon="MESH_DATA")
            box.label(
                text=str(
                    info.get("containers")
                    and len(info["containers"])
                    or settings.container_count
                )
                + " containers"
            )
            bones = info.get("bones")
            if isinstance(bones, list):
                bones = len(bones)
            if bones is not None:
                box.label(text=str(bones) + " native bones")
        if settings.native_rig:
            layout.prop(settings, "native_rig", text="Reference rig")
            layout.label(
                text=str(len(settings.native_rig.data.bones)) + " rest bones imported",
                icon="ARMATURE_DATA",
            )
        box = layout.box()
        Monstey_Text(
            box,
            "The native mesh supplies the original bind data. A matching SKEL supplies qualified bone names and hierarchy.",
        )
        Monstey_Text(
            box,
            "The cyan reference is a comparison aid, not a recreation of native game materials.",
        )
        row = layout.row(align=True)
        row.prop(settings, "original_visible", text="Show original")
        row.prop(settings, "original_cyan", text="Cyan reference")
        native = layout.box()
        native.label(text="Native data editing", icon="MESH_DATA")
        Monstey_Text(
            native,
            "Position, normal, tangent, bitangent, color, UV, blend indices and blend weights.",
        )
        native.operator(
            "monstey_mesh.recalculate_tangent_frame",
            text="Recalculate tangent frame",
            icon="FILE_REFRESH",
        )
        native.operator(
            "export_scene.monstey_sow_native_mesh",
            text="Export native model (.mesh)",
            icon="EXPORT",
        )
        Monstey_Text(
            native,
            "All imported containers; preserve topology and template bindings. Custom selection is not required.",
        )
        layout.prop(settings, "step", text="Next step")


class Monstey_PT_model(bpy.types.Panel):
    bl_idname = "MONSTEY_PT_model"
    bl_parent_id = "MONSTEY_PT_publisher"
    bl_label = "2. Model"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = Monstey_CATEGORY

    @classmethod
    def poll(cls, context):
        settings = Monstey_Settings(context)
        return settings is not None and settings.step == "MODEL"

    def draw(self, context):
        layout = self.layout
        settings = Monstey_Settings(context)
        layout.use_property_split = True
        layout.prop(settings, "custom_path", text="Custom GLB")
        layout.operator(
            "monstey_mesh.import_custom", text="Import custom model", icon="IMPORT"
        )
        layout.prop(settings, "custom_object", text="Active custom mesh")
        custom = settings.custom_object
        if custom and custom.type == "MESH":
            box = layout.box()
            box.label(
                text=f"{len(custom.data.vertices):,} vertices, {len(custom.data.polygons):,} faces",
                icon="MESH_DATA",
            )
            box.label(
                text=str(len(custom.data.materials)) + " Blender material slots",
                icon="MATERIAL",
            )
            box.label(text=str(len(custom.data.uv_layers)) + " UV layers")
            if not custom.data.uv_layers:
                Monstey_Text(
                    box,
                    "No UV layer found. Add or unwrap UVs before publishing.",
                    icon="ERROR",
                )
        mapping = layout.box()
        mapping.label(text="Explicit part mapping", icon="MOD_DATA_TRANSFER")
        mapping.prop(settings, "container_index", text="Original container")
        mapping.prop(settings, "native_donor", text="Original weight donor")
        if custom:
            Monstey_Text(mapping, "Custom target: " + custom.name)
        Monstey_Text(
            mapping,
            "One target container per export. Other template containers are preserved.",
        )
        layout.operator(
            "monstey_mesh.ui_select_custom",
            text="Select custom meshes",
            icon="RESTRICT_SELECT_OFF",
        )
        Monstey_Text(
            layout,
            "GLB materials and images stay on the Blender custom model. Native export keeps the template material bindings.",
        )
        layout.prop(settings, "step", text="Next step")


class Monstey_PT_align(bpy.types.Panel):
    bl_idname = "MONSTEY_PT_align"
    bl_parent_id = "MONSTEY_PT_publisher"
    bl_label = "3. Align and bind"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = Monstey_CATEGORY

    @classmethod
    def poll(cls, context):
        settings = Monstey_Settings(context)
        return settings is not None and settings.step == "ALIGN"

    def draw(self, context):
        layout = self.layout
        settings = Monstey_Settings(context)
        row = layout.row(align=True)
        for identifier, label in [
            ("ORIGINAL", "Original"),
            ("MODEL", "Model"),
            ("BOTH", "Both"),
        ]:
            row.operator("monstey_mesh.ui_preview_mode", text=label).mode = identifier
        row = layout.row(align=True)
        row.prop(settings, "original_visible", text="Show original")
        row.prop(settings, "original_cyan", text="Cyan reference")
        row = layout.row(align=True)
        row.operator("monstey_mesh.focus_models", text="Frame both", icon="VIEWZOOM")
        row.operator("monstey_mesh.ui_focus_selected", text="Focus selected")
        row = layout.row(align=True)
        for identifier, label, icon in [
            ("move", "Move", "EMPTY_ARROWS"),
            ("rotate", "Rotate", "CON_ROTLIKE"),
            ("scale", "Scale", "CON_SIZELIKE"),
        ]:
            row.operator(
                "monstey_mesh.ui_transform_tool", text=label, icon=icon
            ).tool = identifier
        custom = settings.custom_object
        if custom:
            box = layout.box()
            box.label(text="Exact object transform", icon="OBJECT_ORIGIN")
            box.label(text=custom.name)
            box.prop(custom, "location", text="Location")
            if custom.rotation_mode == "QUATERNION":
                box.prop(custom, "rotation_quaternion", text="Rotation WXYZ")
            elif custom.rotation_mode == "AXIS_ANGLE":
                box.prop(custom, "rotation_axis_angle", text="Axis angle")
            else:
                box.prop(custom, "rotation_euler", text="Rotation")
            box.prop(custom, "scale", text="Scale")
        binding = layout.box()
        binding.label(text="Native rig binding", icon="ARMATURE_DATA")
        binding.prop(settings, "native_rig", text="Armature")
        binding.prop(settings, "native_donor", text="Weight donor")
        binding.operator(
            "monstey_mesh.bind_custom",
            text="Attach custom to native rig",
            icon="MOD_ARMATURE",
        )
        binding.prop(settings, "transfer_max_influences", text="Max influences")
        binding.operator(
            "monstey_mesh.transfer_weights",
            text="Transfer donor weights",
            icon="MOD_DATA_TRANSFER",
        )
        if settings.native_rig:
            binding.prop(settings.native_rig, "show_in_front", text="Rig in front")
            binding.prop(settings, "rig_display", text="Display")
            binding.prop(settings, "show_rig_helpers", text="Show helpers")
        Monstey_Text(
            binding,
            "Weight transfer uses the nearest original surface. Align first, then inspect fingers, joints and cloth with test poses.",
        )
        Monstey_Text(
            layout,
            "Proportions are edited by you. No automatic proportion matching is applied.",
        )
        layout.prop(settings, "step", text="Next step")


def Monstey_ClothInfo(settings):
    try:
        value = json.loads(settings.cloth_info or "{}")
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def Monstey_DrivenNames(settings):
    rig = settings.native_rig
    if not rig or rig.type != "ARMATURE" or not settings.cloth_bones:
        return []
    by_hk = {
        bone.get("Monstey_native_hk_index"): str(
            bone.get("Monstey_native_name", bone.name)
        )
        for bone in rig.data.bones
    }
    names = []
    for part in settings.cloth_bones.split(","):
        try:
            names.append(by_hk.get(int(part), "?"))
        except ValueError:
            names.append("?")
    return names


class Monstey_PT_cloth(bpy.types.Panel):
    bl_idname = "MONSTEY_PT_cloth"
    bl_parent_id = "MONSTEY_PT_publisher"
    bl_label = "4. Cloth"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = Monstey_CATEGORY

    @classmethod
    def poll(cls, context):
        settings = Monstey_Settings(context)
        return settings is not None and settings.step == "CLOTH"

    def draw(self, context):
        layout = self.layout
        settings = Monstey_Settings(context)
        layout.use_property_split = True
        Monstey_Text(
            layout,
            "Optional. A cloth part of the custom model (cape, skirt, tail) swings with physics: the cloth drives free bones of the native skeleton.",
        )
        skel = layout.box()
        skel.label(text="Native skeleton", icon="ARMATURE_DATA")
        skel.prop(settings, "skeleton_path", text="Native SKEL")
        skel.prop(settings, "cloth_collision_skel", text="Extra collisions")
        skel.operator("monstey_mesh.cloth_read", text="Read cloths", icon="VIEWZOOM")
        info = Monstey_ClothInfo(settings)
        slots = info.get("slots") or []
        if slots:
            replace = (
                settings.cloth_slot
                if settings.cloth_slot >= 0
                else info.get("default_replace")
            )
            template = (
                settings.cloth_template_slot
                if settings.cloth_template_slot >= 0
                else info.get("default_template")
            )
            for slot in slots:
                role = []
                if slot["index"] == template:
                    role.append("template")
                if slot["index"] == replace:
                    role.append("replaced")
                kind = "bone cloth" if slot.get("kind") == "bone" else "vertex cloth"
                particles = sum(
                    sum(d.get("particles", [])) for d in slot.get("cloth_datas", [])
                )
                Monstey_Text(
                    skel,
                    str(slot["index"])
                    + ": "
                    + str(slot.get("name"))
                    + ", "
                    + kind
                    + ", "
                    + str(particles)
                    + " particles"
                    + (" (" + ", ".join(role) + ")" if role else ""),
                    icon="MOD_CLOTH" if role else "DOT",
                )
            skel.prop(settings, "cloth_slot", text="Replaced (-1 auto)")
            skel.prop(settings, "cloth_template_slot", text="Template (-1 auto)")
            if replace is not None and 0 <= replace < len(slots):
                if slots[replace].get("kind") == "vertex":
                    Monstey_Text(
                        skel,
                        "The replaced native cloth stops drawing its own mesh in game.",
                        icon="INFO",
                    )
            if template is None:
                Monstey_Text(
                    skel,
                    "No native bone cloth in this SKEL. Choose a SKEL of the same skeleton that has one (most armour SKEL files carry a belt).",
                    icon="ERROR",
                )
        sim = layout.box()
        sim.label(text="Simulation mesh", icon="MESH_GRID")
        sim.prop(settings, "custom_object", text="From custom mesh")
        sim.prop(settings, "cloth_target_particles", text="Particle budget")
        sim.operator(
            "monstey_mesh.cloth_make_sim",
            text="Create simulation mesh",
            icon="MOD_DECIM",
        )
        sim.prop(settings, "cloth_sim_object", text="Simulation mesh")
        if settings.cloth_sim_object and settings.cloth_sim_object.type == "MESH":
            data = settings.cloth_sim_object.data
            group = settings.cloth_sim_object.vertex_groups.get("MNS_Pin")
            sim.label(
                text=f"{len(data.vertices):,} particles, "
                + ("pin group present" if group else "no MNS_Pin group"),
                icon="CHECKMARK" if group else "ERROR",
            )
        sim.operator("monstey_mesh.cloth_pin_top", text="Pin top band", icon="PINNED")
        Monstey_Text(
            sim,
            "Pinned vertices (MNS_Pin) follow the body; paint the group to adjust. One surface, a few hundred vertices at most.",
        )
        bones = layout.box()
        bones.label(text="Driven bones", icon="BONE_DATA")
        row = bones.row(align=True)
        row.operator(
            "monstey_mesh.cloth_suggest_bones", text="Suggest cloth bones", icon="LIGHT"
        )
        row.operator(
            "monstey_mesh.cloth_use_selected_bones",
            text="Use selected bones",
            icon="RESTRICT_SELECT_OFF",
        )
        names = Monstey_DrivenNames(settings)
        if names:
            Monstey_Text(
                bones,
                str(len(names))
                + " bones: "
                + ", ".join(names[:12])
                + (", ..." if len(names) > 12 else ""),
            )
        else:
            bones.label(text="No driven bone chosen", icon="INFO")
        feel = layout.box()
        feel.label(text="Feel", icon="FORCE_WIND")
        feel.row(align=True).prop(settings, "cloth_preset", expand=True)
        feel.prop(settings, "cloth_show_advanced", text="Advanced")
        if settings.cloth_show_advanced:
            feel.prop(settings, "cloth_mass", text="Mass (kg)")
            feel.prop(settings, "cloth_damping", text="Damping")
            feel.prop(settings, "cloth_substeps", text="Substeps")
            feel.prop(settings, "cloth_use_bend", text="Bending")
            if settings.cloth_use_bend:
                feel.prop(settings, "cloth_bend", text="Bend stiffness")
        out = layout.box()
        out.label(text="Weights and export", icon="EXPORT")
        out.operator(
            "monstey_mesh.cloth_weight_model",
            text="Weight model to cloth",
            icon="MOD_VERTEX_WEIGHT",
        )
        row = out.row(align=True)
        row.operator("monstey_mesh.cloth_validate", text="Validate", icon="CHECKMARK")
        row.operator(
            "export_scene.monstey_sow_cloth_skel",
            text="Export cloth SKEL",
            icon="EXPORT",
        )
        Monstey_Text(
            out,
            "Then publish the model in Export with Imported native rig binding. Pack the new .skel and .mesh with your mod.",
        )
        Monstey_Text(
            out,
            "Generated cloths are validated by re-reading, not in game. Test loading, motion and collisions in game.",
            icon="INFO",
        )
        layout.prop(settings, "step", text="Next step")


class Monstey_PT_export(bpy.types.Panel):
    bl_idname = "MONSTEY_PT_export"
    bl_parent_id = "MONSTEY_PT_publisher"
    bl_label = "5. Export"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = Monstey_CATEGORY

    @classmethod
    def poll(cls, context):
        settings = Monstey_Settings(context)
        return settings is not None and settings.step == "EXPORT"

    def draw(self, context):
        layout = self.layout
        settings = Monstey_Settings(context)
        layout.use_property_split = True
        native = layout.box()
        native.label(text="Edit an imported native model", icon="MESH_DATA")
        native.operator(
            "export_scene.monstey_sow_native_mesh",
            text="Export native model (.mesh)",
            icon="EXPORT",
        )
        native.operator(
            "monstey_mesh.recalculate_tangent_frame",
            text="Recalculate tangent frame",
            icon="FILE_REFRESH",
        )
        Monstey_Text(
            native,
            "Fixed topology, all native containers and eight channel families. No glTF conversion.",
        )
        layout.separator()
        layout.label(text="Replace with custom geometry", icon="MOD_MESHDEFORM")
        layout.prop(settings, "output_path", text="Output .mesh")
        layout.prop(settings, "container_index", text="Target container")
        layout.prop(settings, "binding", text="Binding")
        if settings.binding == "RIGID":
            layout.prop(settings, "rigid_bone", text="Native bone index")
        elif settings.binding in {"MAPPED_NAMES", "MAPPED_INDICES"}:
            layout.prop(settings, "mapping_file", text="Mapping JSON")
        else:
            Monstey_Text(
                layout, "Imported native HK bone indices determine the mapping."
            )
        layout.prop(settings, "scale", text="Output scale")
        Monstey_Text(layout, "100 converts exported GLB metres to native centimetres.")
        row = layout.row(align=True)
        row.prop(settings, "rotation_x", text="X")
        row.prop(settings, "rotation_y", text="Y")
        row.prop(settings, "rotation_z", text="Z")
        layout.prop(settings, "apply_modifiers", text="Evaluate mesh modifiers")
        selected, originals = Monstey_SelectedCustom(context)
        box = layout.box()
        box.label(text=str(len(selected)) + " mesh objects selected")
        box.operator(
            "monstey_mesh.ui_select_custom",
            text="Select custom meshes only",
            icon="RESTRICT_SELECT_OFF",
        )
        issues = Monstey_ExportIssues(context, settings)
        if issues:
            for issue in issues:
                Monstey_Text(box, issue, icon="ERROR")
        else:
            Monstey_Text(
                box, "Selection is ready for codec preflight.", icon="CHECKMARK"
            )
        row = layout.row(align=True)
        row.enabled = not issues
        row.operator("monstey_mesh.preflight", text="Preflight", icon="CHECKMARK")
        row.operator("monstey_mesh.publish", text="Export native mesh", icon="EXPORT")
        layout.operator(
            "monstey_mesh.export_joint_table",
            text="Export exact joint table",
            icon="ARMATURE_DATA",
        )
        Monstey_Text(
            layout,
            "Preflight writes no native mesh. Export writes a new .mesh and a JSON report. No game installation is performed.",
        )
        Monstey_Text(
            layout, "Native textures and shaders are not generated by this workflow."
        )


class Monstey_PT_report(bpy.types.Panel):
    bl_idname = "MONSTEY_PT_report"
    bl_parent_id = "MONSTEY_PT_publisher"
    bl_label = "Last report"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = Monstey_CATEGORY
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        settings = Monstey_Settings(context)
        return settings is not None and bool(settings.last_report_json)

    def draw(self, context):
        layout = self.layout
        settings = Monstey_Settings(context)
        try:
            report = json.loads(settings.last_report_json)
        except ValueError:
            report = {}
        if isinstance(report, dict):
            for key in [
                "status",
                "operation",
                "vertices",
                "triangles",
                "binding",
                "output",
                "error",
            ]:
                if key in report:
                    Monstey_Text(
                        layout,
                        key.replace("_", " ").capitalize() + ": " + str(report[key]),
                    )
            for warning in (report.get("warnings") or [])[:8]:
                Monstey_Text(layout, warning, icon="INFO")
        layout.operator(
            "monstey_mesh.ui_copy_report", text="Copy JSON report", icon="COPYDOWN"
        )


Monstey_CLASSES = (
    Monstey_OT_ui_select_custom,
    Monstey_OT_ui_preview_mode,
    Monstey_OT_ui_focus_selected,
    Monstey_OT_ui_transform_tool,
    Monstey_OT_ui_copy_report,
    Monstey_PT_publisher,
    Monstey_PT_original,
    Monstey_PT_model,
    Monstey_PT_align,
    Monstey_PT_cloth,
    Monstey_PT_export,
    Monstey_PT_report,
)


# Track only classes successfully registered by this module instance. A failed
# enable must not remove a pre-existing class owned by another loaded instance.
Monstey_REGISTERED_CLASSES = []


def register():
    if Monstey_REGISTERED_CLASSES:
        raise RuntimeError("Monstey publisher UI is already registered.")
    try:
        for cls in Monstey_CLASSES:
            bpy.utils.register_class(cls)
            Monstey_REGISTERED_CLASSES.append(cls)
    except BaseException as error:
        try:
            unregister()
        except BaseException as cleanup_error:
            error.add_note("UI registration rollback failed: " + repr(cleanup_error))
        raise


def unregister():
    failures = []
    for cls in reversed(tuple(Monstey_REGISTERED_CLASSES)):
        try:
            if "bl_rna" in cls.__dict__:
                bpy.utils.unregister_class(cls)
        except BaseException as error:
            failures.append(error)
        else:
            Monstey_REGISTERED_CLASSES.remove(cls)
    if failures:
        first = failures[0]
        for error in failures[1:]:
            first.add_note("Additional UI teardown failure: " + repr(error))
        raise first
