"""Blender properties and core operators for the Mesh Publisher workflow."""

import json
import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy_extras.io_utils import ExportHelper
from . import binding, cloth, importer, publisher, rig_display

Monstey_DRAW_HANDLE = None
Monstey_DRAW_CACHE = {}
Monstey_REGISTERED_CLASSES = []
Monstey_SCENE_REGISTERED = False
Monstey_MENU_REGISTERED = False


def Monstey_References(settings, context):
    collection = settings.native_collection
    if collection:
        for obj in collection.all_objects:
            if obj.type == "MESH":
                obj.hide_set(not settings.original_visible)
                obj.color = (0.05, 0.8, 1.0, 1.0)
                obj.display_type = "WIRE" if settings.original_cyan else "SOLID"
                obj.show_in_front = settings.original_cyan
    Monstey_DRAW_CACHE.clear()
    if context and context.screen:
        for area in context.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def Monstey_DrawReferences():
    settings = getattr(bpy.context.scene, "monstey_publisher", None)
    if (
        not settings
        or not settings.original_visible
        or not settings.original_cyan
        or not settings.native_collection
    ):
        return
    import gpu
    from gpu_extras.batch import batch_for_shader

    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    old_blend = gpu.state.blend_get()
    old_depth = gpu.state.depth_test_get()
    gpu.state.blend_set("ALPHA")
    gpu.state.depth_test_set("NONE")
    try:
        for obj in settings.native_collection.all_objects:
            if obj.type != "MESH" or obj.hide_get():
                continue
            key = (
                obj.as_pointer(),
                obj.data.as_pointer(),
                len(obj.data.vertices),
                len(obj.data.edges),
                tuple(v for row in obj.matrix_world for v in row),
            )
            cached = Monstey_DRAW_CACHE.get(obj.as_pointer())
            if cached is None or cached[0] != key:
                stride = max(1, (len(obj.data.edges) + 99999) // 100000)
                points = [
                    obj.matrix_world @ obj.data.vertices[i].co
                    for edge in list(obj.data.edges)[::stride]
                    for i in edge.vertices
                ]
                Monstey_DRAW_CACHE[obj.as_pointer()] = (
                    key,
                    batch_for_shader(shader, "LINES", {"pos": points}),
                )
            shader.bind()
            shader.uniform_float("color", (0.05, 0.8, 1.0, 0.45))
            Monstey_DRAW_CACHE[obj.as_pointer()][1].draw(shader)
    finally:
        gpu.state.depth_test_set(old_depth)
        gpu.state.blend_set(old_blend)


class Monstey_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__.split(".")[0]
    engine_directory: StringProperty(
        name="Development engine folder",
        subtype="DIR_PATH",
        description="Optional trusted source folder containing monstey_converter. The complete add-on ZIP includes its engine.",
    )

    def draw(self, context):
        self.layout.label(
            text="The complete add-on ZIP includes the shared converter engine."
        )
        self.layout.prop(self, "engine_directory")


class Monstey_Settings(bpy.types.PropertyGroup):
    template_path: StringProperty(name="Original native mesh", subtype="FILE_PATH")
    skeleton_path: StringProperty(
        name="Matching SKEL names (optional)", subtype="FILE_PATH"
    )
    custom_path: StringProperty(name="Custom GLB model", subtype="FILE_PATH")
    output_path: StringProperty(name="New native mesh", subtype="FILE_PATH")
    mapping_file: StringProperty(name="Explicit mapping JSON", subtype="FILE_PATH")
    native_rig: PointerProperty(
        name="Native armature",
        type=bpy.types.Object,
        poll=lambda self, obj: obj.type == "ARMATURE",
    )
    rig_display: EnumProperty(
        name="Rig display",
        items=[
            (
                "ANATOMICAL",
                "Joint chains",
                "Connect real joint origins without changing native bind transforms",
            ),
            (
                "NATIVE_AXES",
                "Native axes",
                "Inspect the original native coordinate frames",
            ),
        ],
        default="ANATOMICAL",
        update=rig_display.Monstey_Update,
    )
    show_rig_helpers: BoolProperty(
        name="Show helper bones",
        default=False,
        description="Show attachment, cloth and deformation helpers in addition to body and finger controls",
        update=rig_display.Monstey_Update,
    )
    native_donor: PointerProperty(
        name="Original weight donor",
        type=bpy.types.Object,
        poll=lambda self, obj: obj.type == "MESH",
    )
    custom_object: PointerProperty(
        name="Custom mesh",
        type=bpy.types.Object,
        poll=lambda self, obj: obj.type == "MESH",
    )
    native_collection: PointerProperty(type=bpy.types.Collection)
    custom_collection: PointerProperty(type=bpy.types.Collection)
    binding: EnumProperty(
        name="Bone binding",
        items=[
            ("RIGID", "Rigid bone", "One explicit native HK bone for the whole object"),
            (
                "AUTO_NATIVE",
                "Imported native rig",
                "Match exported bone names to preserved native HK indices",
            ),
            (
                "MAPPED_NAMES",
                "Bone-name JSON",
                "JSON maps current Blender bone names to native HK indices",
            ),
            (
                "MAPPED_INDICES",
                "Exported-index JSON",
                "Indices refer to the exact exported glTF skin joint table",
            ),
        ],
        default="RIGID",
    )
    apply_modifiers: BoolProperty(
        name="Evaluate mesh modifiers",
        description="Export evaluated non-armature modifiers without applying them to the scene",
        default=True,
    )
    scale: FloatProperty(
        name="Meters to native scale", default=100.0, min=0.000001, max=1000000.0
    )
    container_index: IntProperty(
        name="Destination container", default=0, min=0, max=65535
    )
    container_count: IntProperty(default=0, min=0)
    rigid_bone: IntProperty(name="Native HK bone", default=0, min=0, max=65535)
    rotation_x: FloatProperty(name="Rotate X (degrees)", default=0.0)
    rotation_y: FloatProperty(name="Rotate Y (degrees)", default=0.0)
    rotation_z: FloatProperty(name="Rotate Z (degrees)", default=0.0)
    original_visible: BoolProperty(
        name="Original visible", default=True, update=Monstey_References
    )
    original_cyan: BoolProperty(
        name="Cyan reference overlay", default=True, update=Monstey_References
    )
    transfer_max_influences: IntProperty(
        name="Maximum transferred influences", min=1, max=4, default=4
    )
    step: EnumProperty(
        name="Step",
        items=[
            ("ORIGINAL", "Original", "Inspect and import the native model"),
            ("MODEL", "Model", "Import the custom model"),
            ("ALIGN", "Align", "Align, bind and weight the custom model"),
            (
                "CLOTH",
                "Cloth",
                "Build a physical cloth that drives native cloth bones",
            ),
            ("EXPORT", "Export", "Validate and publish a new native mesh"),
        ],
        default="ORIGINAL",
    )
    cloth_info: StringProperty(default="")
    cloth_slot: IntProperty(
        name="Replaced cloth",
        default=-1,
        min=-1,
        max=127,
        description="Cloth record of the SKEL that receives the new cloth. -1: the first native vertex cloth, else the template",
    )
    cloth_template_slot: IntProperty(
        name="Template bone cloth",
        default=-1,
        min=-1,
        max=127,
        description="Native bone cloth (a belt) whose settings and types are reused. -1: the first one",
    )
    cloth_collision_skel: StringProperty(
        name="Extra collision SKEL",
        subtype="FILE_PATH",
        description="Optional SKEL of the same skeleton (for example the matching cloak) that lends its body capsules",
    )
    cloth_sim_object: PointerProperty(
        name="Simulation mesh",
        type=bpy.types.Object,
        poll=lambda self, obj: obj.type == "MESH",
    )
    cloth_target_particles: IntProperty(
        name="Particle budget", default=120, min=12, max=1024
    )
    cloth_bones: StringProperty(name="Driven bones", default="")
    cloth_preset: EnumProperty(
        name="Feel",
        items=[
            ("CAPE", "Cape", "Native cloak values: 7 kg, damping 0.75, 6 substeps"),
            ("SKIRT", "Skirt", "Heavier, livelier skirt or loincloth"),
            ("LIGHT", "Light", "Silk, scarf, ribbons"),
            ("HEAVY", "Heavy", "Leather, fur, thick coat"),
        ],
        default="CAPE",
        update=cloth.Monstey_ApplyPreset,
    )
    cloth_mass: FloatProperty(name="Mass (kg)", default=7.0, min=0.1, max=500.0)
    cloth_damping: FloatProperty(
        name="Damping per second", default=0.75, min=0.0, max=50.0
    )
    cloth_substeps: IntProperty(name="Substeps", default=6, min=1, max=16)
    cloth_bend: FloatProperty(name="Bending", default=0.06, min=0.0, max=10.0)
    cloth_use_bend: BoolProperty(name="Bending constraints", default=True)
    cloth_show_advanced: BoolProperty(name="Advanced", default=False)
    template_info: StringProperty(default="")
    template_fingerprint: StringProperty(default="")
    last_status: StringProperty(default="Choose the original native model to begin.")
    last_report_json: StringProperty(default="")


def Monstey_Operation(operator, context, callback):
    settings = context.scene.monstey_publisher
    try:
        result = callback(settings)
        settings.last_report_json = json.dumps(
            result, ensure_ascii=True, allow_nan=False
        )
        operation = result.get("operation", "Completed").replace("_", " ")
        if result.get("message"):
            message = str(result["message"])
        elif "vertices" in result:
            message = (
                operation.capitalize()
                + ": "
                + str(result["vertices"])
                + " vertices, "
                + str(result["triangles"])
                + " triangles."
            )
        else:
            message = operation.capitalize() + " completed."
        settings.last_status = message
        severity = "WARNING" if result.get("weights_complete") is False else "INFO"
        operator.report({severity}, message)
        return {"FINISHED"}
    except Exception as error:
        code = getattr(error, "code", type(error).__name__)
        settings.last_report_json = json.dumps(
            dict(ok=False, error=dict(code=code, message=str(error))), ensure_ascii=True
        )
        settings.last_status = str(error)
        operator.report({"ERROR"}, str(error))
        return {"CANCELLED"}


class Monstey_InspectTemplate(bpy.types.Operator):
    bl_idname = "monstey_mesh.inspect_template"
    bl_label = "Inspect original mesh"
    bl_description = (
        "Read real native containers, skeleton size and allocation constraints"
    )

    def execute(self, context):
        return Monstey_Operation(
            self,
            context,
            lambda s: dict(
                publisher.Monstey_Inspect(context, s), operation="inspect_original"
            ),
        )


class Monstey_ImportNative(bpy.types.Operator):
    bl_idname = "monstey_mesh.import_native"
    bl_label = "Import original and rig"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        def action(settings):
            publisher.Monstey_Inspect(context, settings)
            result = importer.Monstey_ImportNative(context, settings)
            Monstey_References(settings, context)
            settings.step = "MODEL"
            return result

        return Monstey_Operation(self, context, action)


class Monstey_ImportCustom(bpy.types.Operator):
    bl_idname = "monstey_mesh.import_custom"
    bl_label = "Import custom GLB"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        def action(settings):
            result = importer.Monstey_ImportCustom(context, settings)
            settings.step = "ALIGN"
            return result

        return Monstey_Operation(self, context, action)


class Monstey_BindCustom(bpy.types.Operator):
    bl_idname = "monstey_mesh.bind_custom"
    bl_label = "Bind to native rig"
    bl_description = "Attach the chosen native armature while keeping existing weights and world placement"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return Monstey_Operation(
            self, context, lambda s: binding.Monstey_Bind(context, s)
        )


class Monstey_TransferWeights(bpy.types.Operator):
    bl_idname = "monstey_mesh.transfer_weights"
    bl_label = "Transfer donor weights"
    bl_description = "Explicit nearest rest-surface transfer from the original donor; review fingers and joints after transfer"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return Monstey_Operation(
            self, context, lambda s: binding.Monstey_Transfer(context, s)
        )


class Monstey_ToggleOriginal(bpy.types.Operator):
    bl_idname = "monstey_mesh.toggle_original"
    bl_label = "Toggle original reference"

    def execute(self, context):
        s = context.scene.monstey_publisher
        s.original_visible = not s.original_visible
        return {"FINISHED"}


class Monstey_FocusModels(bpy.types.Operator):
    bl_idname = "monstey_mesh.focus_models"
    bl_label = "Frame original and custom"

    def execute(self, context):
        settings = context.scene.monstey_publisher
        objects = []
        for collection in (settings.native_collection, settings.custom_collection):
            if collection:
                objects.extend(
                    o
                    for o in collection.all_objects
                    if o.type == "MESH" and not o.hide_get()
                )
        if not objects:
            self.report({"ERROR"}, "Import or show a model first.")
            return {"CANCELLED"}
        area = (
            next((a for a in context.screen.areas if a.type == "VIEW_3D"), None)
            if context.screen
            else None
        )
        if not area:
            self.report({"ERROR"}, "Open a 3D View to frame the models.")
            return {"CANCELLED"}
        region = next(r for r in area.regions if r.type == "WINDOW")
        with publisher.Monstey_PreserveSelection(context):
            for obj in context.view_layer.objects:
                obj.select_set(False)
            for obj in objects:
                obj.select_set(True)
            context.view_layer.objects.active = objects[0]
            with context.temp_override(area=area, region=region):
                bpy.ops.view3d.view_selected(use_all_regions=False)
        return {"FINISHED"}


class Monstey_Preflight(bpy.types.Operator):
    bl_idname = "monstey_mesh.preflight"
    bl_label = "Validate selected model"
    bl_description = "Export the selection to a temporary GLB and run the complete native writer without publishing files"

    def execute(self, context):
        return Monstey_Operation(
            self, context, lambda s: publisher.Monstey_Publish(context, s, True)
        )


class Monstey_Publish(bpy.types.Operator):
    bl_idname = "monstey_mesh.publish"
    bl_label = "Publish native mesh"

    def execute(self, context):
        return Monstey_Operation(
            self, context, lambda s: publisher.Monstey_Publish(context, s, False)
        )


class Monstey_ExportJointTable(bpy.types.Operator, ExportHelper):
    bl_idname = "monstey_mesh.export_joint_table"
    bl_label = "Export current joint table"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context):
        return Monstey_Operation(
            self,
            context,
            lambda s: publisher.Monstey_SaveJointTable(context, s, self.filepath),
        )


class Monstey_ExportNative(bpy.types.Operator, ExportHelper):
    bl_idname = "export_scene.monstey_sow_mesh"
    bl_label = "Monstey SoW Mesh"
    filename_ext = ".mesh"
    filter_glob: StringProperty(default="*.mesh", options={"HIDDEN"})

    def draw(self, context):
        s = context.scene.monstey_publisher
        for key in ("template_path", "container_index", "binding"):
            self.layout.prop(s, key)
        if s.binding == "RIGID":
            self.layout.prop(s, "rigid_bone")
        elif s.binding != "AUTO_NATIVE":
            self.layout.prop(s, "mapping_file")
        self.layout.prop(s, "scale")

    def execute(self, context):
        context.scene.monstey_publisher.output_path = self.filepath
        return Monstey_Operation(
            self, context, lambda s: publisher.Monstey_Publish(context, s, False)
        )


class Monstey_ExportNativeModel(bpy.types.Operator, ExportHelper):
    bl_idname = "export_scene.monstey_sow_native_mesh"
    bl_label = "Export native model (.mesh)"
    bl_description = "Export every imported native container with its original channel data and fixed topology, without glTF"
    filename_ext = ".mesh"
    filter_glob: StringProperty(default="*.mesh", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        settings = getattr(context.scene, "monstey_publisher", None)
        collection = settings.native_collection if settings else None
        return bool(
            collection and any(obj.type == "MESH" for obj in collection.all_objects)
        )

    def draw(self, context):
        self.layout.label(text="All imported native containers", icon="MESH_DATA")
        self.layout.label(text="Fixed topology; eight native channel families")
        self.layout.label(text="No glTF or custom-model selection required")

    def execute(self, context):
        def export(settings):
            from . import native_io

            result = native_io.Monstey_ExportNative(context, settings, self.filepath)
            result["message"] = (
                "Native model exported without data changes."
                if result.get("byte_exact_no_edit")
                else "Native model exported with explicit channel edits."
            )
            return result

        return Monstey_Operation(self, context, export)


class Monstey_RecalculateFrame(bpy.types.Operator):
    bl_idname = "monstey_mesh.recalculate_tangent_frame"
    bl_label = "Recalculate tangent frame"
    bl_description = "Explicitly rebuild tangent and bitangent data on selected imported native meshes from their current geometry and UVs"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        selected = [obj for obj in context.selected_objects if obj.type == "MESH"]
        return bool(selected) and all(
            obj.get("Monstey_native_reference") for obj in selected
        )

    def execute(self, context):
        def rebuild(settings):
            from . import native_io

            meshes = [obj for obj in context.selected_objects if obj.type == "MESH"]
            if not meshes or any(
                not obj.get("Monstey_native_reference") for obj in meshes
            ):
                raise ValueError(
                    "Select only imported native meshes before recalculating their tangent frame."
                )
            with publisher.Monstey_PreserveSelection(context):
                reports = [
                    dict(native_io.Monstey_RebuildFrame(obj), object=obj.name)
                    for obj in meshes
                ]
            return dict(
                operation="rebuild_native_tangent_frame",
                objects=reports,
                explicit=True,
                message="Recalculated tangent and bitangent data for "
                + str(len(meshes))
                + " native meshes. Review shading before export.",
            )

        return Monstey_Operation(self, context, rebuild)


class Monstey_ClothRead(bpy.types.Operator):
    bl_idname = "monstey_mesh.cloth_read"
    bl_label = "Read cloths"
    bl_description = "List the cloth records of the native SKEL and choose the template and the replaced record"

    def execute(self, context):
        return Monstey_Operation(self, context, lambda s: cloth.Monstey_Read(context, s))


class Monstey_ClothMakeSim(bpy.types.Operator):
    bl_idname = "monstey_mesh.cloth_make_sim"
    bl_label = "Create simulation mesh"
    bl_description = "Copy the active custom mesh into a low triangle mesh whose vertices become cloth particles, and pin its top band"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return Monstey_Operation(self, context, lambda s: cloth.Monstey_MakeSim(context, s))


class Monstey_ClothPinTop(bpy.types.Operator):
    bl_idname = "monstey_mesh.cloth_pin_top"
    bl_label = "Pin top band"
    bl_description = "Replace the MNS_Pin group by the top 3 cm of the simulation mesh"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        settings = getattr(context.scene, "monstey_publisher", None)
        return bool(settings and settings.cloth_sim_object)

    def execute(self, context):
        def pin(settings):
            chosen = cloth.Monstey_PinTop(settings.cloth_sim_object)
            return dict(
                operation="pin_cloth_top",
                pinned=len(chosen),
                message="Pinned " + str(len(chosen)) + " vertices along the top.",
            )

        return Monstey_Operation(self, context, pin)


class Monstey_ClothSuggestBones(bpy.types.Operator):
    bl_idname = "monstey_mesh.cloth_suggest_bones"
    bl_label = "Suggest cloth bones"
    bl_description = "Choose free native cloth bones near the simulation mesh; bones driven by kept native cloths are excluded"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return Monstey_Operation(self, context, lambda s: cloth.Monstey_Suggest(context, s))


class Monstey_ClothUseSelectedBones(bpy.types.Operator):
    bl_idname = "monstey_mesh.cloth_use_selected_bones"
    bl_label = "Use selected bones"
    bl_description = "Drive the bones selected on the native rig (whole chains only)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return Monstey_Operation(self, context, lambda s: cloth.Monstey_UseSelected(context, s))


class Monstey_ClothWeightModel(bpy.types.Operator):
    bl_idname = "monstey_mesh.cloth_weight_model"
    bl_label = "Weight model to cloth"
    bl_description = "Write weights: the pinned top follows the body donor, the hanging part follows the driven cloth bones"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return Monstey_Operation(self, context, lambda s: cloth.Monstey_WeightModel(context, s))


class Monstey_ClothValidate(bpy.types.Operator):
    bl_idname = "monstey_mesh.cloth_validate"
    bl_label = "Validate cloth"
    bl_description = "Generate the cloth and the SKEL in memory, re-read them and report; nothing is written"

    def execute(self, context):
        return Monstey_Operation(self, context, lambda s: cloth.Monstey_Validate(context, s))


class Monstey_ClothExport(bpy.types.Operator, ExportHelper):
    bl_idname = "export_scene.monstey_sow_cloth_skel"
    bl_label = "Export cloth SKEL (.skel)"
    bl_description = "Write a new SKEL with the generated cloth and inactive driven bones, and a JSON report beside it"
    filename_ext = ".skel"
    filter_glob: StringProperty(default="*.skel", options={"HIDDEN"})

    def draw(self, context):
        self.layout.label(text="New SKEL with the generated cloth", icon="MOD_CLOTH")
        self.layout.label(text="The source SKEL is never overwritten")

    def execute(self, context):
        return Monstey_Operation(
            self, context, lambda s: cloth.Monstey_Export(context, s, self.filepath)
        )


Monstey_CLASSES = (
    Monstey_Preferences,
    Monstey_Settings,
    Monstey_InspectTemplate,
    Monstey_ImportNative,
    Monstey_ImportCustom,
    Monstey_BindCustom,
    Monstey_TransferWeights,
    Monstey_ToggleOriginal,
    Monstey_FocusModels,
    Monstey_Preflight,
    Monstey_Publish,
    Monstey_ExportJointTable,
    Monstey_ExportNative,
    Monstey_ExportNativeModel,
    Monstey_RecalculateFrame,
    Monstey_ClothRead,
    Monstey_ClothMakeSim,
    Monstey_ClothPinTop,
    Monstey_ClothSuggestBones,
    Monstey_ClothUseSelectedBones,
    Monstey_ClothWeightModel,
    Monstey_ClothValidate,
    Monstey_ClothExport,
)


def Monstey_ExportMenu(self, context):
    self.layout.operator(
        Monstey_ExportNativeModel.bl_idname, text="Monstey native model (.mesh)"
    )
    self.layout.operator(
        Monstey_ExportNative.bl_idname, text="Monstey replacement model (.mesh)"
    )
    self.layout.operator(
        Monstey_ClothExport.bl_idname, text="Monstey cloth skeleton (.skel)"
    )


def register():
    global Monstey_DRAW_HANDLE, Monstey_SCENE_REGISTERED, Monstey_MENU_REGISTERED
    if Monstey_REGISTERED_CLASSES or hasattr(bpy.types.Scene, "monstey_publisher"):
        raise RuntimeError("Monstey Mesh Publisher is already registered.")
    try:
        for cls in Monstey_CLASSES:
            bpy.utils.register_class(cls)
            Monstey_REGISTERED_CLASSES.append(cls)
        bpy.types.Scene.monstey_publisher = PointerProperty(type=Monstey_Settings)
        Monstey_SCENE_REGISTERED = True
        bpy.types.TOPBAR_MT_file_export.append(Monstey_ExportMenu)
        Monstey_MENU_REGISTERED = True
        if not bpy.app.background:
            Monstey_DRAW_HANDLE = bpy.types.SpaceView3D.draw_handler_add(
                Monstey_DrawReferences, (), "WINDOW", "POST_VIEW"
            )
    except BaseException as error:
        try:
            unregister()
        except BaseException as cleanup_error:
            error.add_note("Registration rollback: " + str(cleanup_error))
        raise


def unregister():
    global Monstey_DRAW_HANDLE, Monstey_SCENE_REGISTERED, Monstey_MENU_REGISTERED
    failures = []
    if Monstey_DRAW_HANDLE is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(Monstey_DRAW_HANDLE, "WINDOW")
            Monstey_DRAW_HANDLE = None
        except BaseException as error:
            failures.append(error)
    Monstey_DRAW_CACHE.clear()
    if Monstey_MENU_REGISTERED:
        try:
            bpy.types.TOPBAR_MT_file_export.remove(Monstey_ExportMenu)
            Monstey_MENU_REGISTERED = False
        except BaseException as error:
            failures.append(error)
    if Monstey_SCENE_REGISTERED:
        try:
            if hasattr(bpy.types.Scene, "monstey_publisher"):
                del bpy.types.Scene.monstey_publisher
            Monstey_SCENE_REGISTERED = False
        except BaseException as error:
            failures.append(error)
    for cls in reversed(Monstey_REGISTERED_CLASSES.copy()):
        try:
            if cls.is_registered:
                bpy.utils.unregister_class(cls)
            Monstey_REGISTERED_CLASSES.remove(cls)
        except BaseException as error:
            failures.append(error)
    if failures:
        for error in failures[1:]:
            failures[0].add_note("Additional cleanup failure: " + str(error))
        raise failures[0]
