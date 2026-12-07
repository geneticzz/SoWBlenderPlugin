"""SoW Mod Kit: Shadow of War game files into and out of Blender."""
import os
import sys

import bpy

bl_info = {
    "name": "SoW Mod Kit",
    "author": "GENMem",
    "version": (0, 2, 0),
    "blender": (5, 1, 0),
    "location": "View3D > Sidebar > SoW Mod Kit",
    "description": "Shadow of War modding: animation clips (.anix) onto rigs and back into game libraries",
    "category": "Import-Export",
}

# The packaged add-on carries its own copy of sowkit next to this file.
_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)

_clip_cache = {}


def _clip_items(self, context):
    path = bpy.path.abspath(self.library_path)
    if not os.path.isfile(path):
        return [("", "(choose a library)", "")]
    stamp = os.path.getmtime(path)
    cached = _clip_cache.get(path)
    if not cached or cached[0] != stamp:
        from sowkit import anix
        try:
            names = [c.name for c in anix.read(open(path, "rb").read()).clips if c.name != "bind"]
        except (OSError, ValueError) as error:
            names = []
            print("SoW Mod Kit:", error)
        _clip_cache[path] = (stamp, [(n, n, "") for n in names] or [("", "(no clips)", "")])
    return _clip_cache[path][1]


_RELATIVE = {"PATH_SUPPORTS_BLEND_RELATIVE"}


class SowKitSettings(bpy.types.PropertyGroup):
    skeleton_path: bpy.props.StringProperty(name="Skeleton (.skel)", subtype="FILE_PATH", options=_RELATIVE,
                                            description="The game skeleton the rig stands for, e.g. player_base.skel")
    library_path: bpy.props.StringProperty(name="Library (.anix)", subtype="FILE_PATH", options=_RELATIVE)
    clip: bpy.props.EnumProperty(name="Clip", items=_clip_items)
    export_path: bpy.props.StringProperty(name="Write to", subtype="FILE_PATH", default="//gen_finishers.anix",
                                          options=_RELATIVE | {"OUTPUT_PATH"})
    game_path: bpy.props.StringProperty(
        name="Game path", default="characters\\animationcharacters\\gen\\gen_finishers.anix",
        description="The path the game's skeleton lists this library under")
    clip_name: bpy.props.StringProperty(name="Clip name", default="GEN_Finisher", maxlen=47)


def _armature(context):
    obj = context.active_object
    return obj if obj is not None and obj.type == "ARMATURE" else None


class SOWKIT_OT_import_clip(bpy.types.Operator):
    bl_idname = "sow_modkit.import_clip"
    bl_label = "Import clip"
    bl_description = "Put the chosen clip onto the active armature (bones matched by name)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _armature(context) is not None

    def execute(self, context):
        from . import importer
        s = context.scene.sow_modkit
        try:
            report = importer.import_clip(_armature(context), bpy.path.abspath(s.skeleton_path),
                                          bpy.path.abspath(s.library_path), s.clip)
        except (OSError, ValueError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        context.scene.render.fps, context.scene.render.fps_base = 30, 1
        context.scene.frame_start, context.scene.frame_end = 0, report["frames"] - 1
        self.report({"INFO"}, "%s: %d frames, %d bones, %d events" % (report["clip"], report["frames"],
                                                                      report["bones"], report["events"]))
        return {"FINISHED"}


class SOWKIT_OT_export_clip(bpy.types.Operator):
    bl_idname = "sow_modkit.export_clip"
    bl_label = "Export library"
    bl_description = "Write the active armature's animation (scene frame range) as a .anix library"

    @classmethod
    def poll(cls, context):
        return _armature(context) is not None

    def execute(self, context):
        from . import exporter
        from sowkit import skel
        s = context.scene.sow_modkit
        try:
            skeleton = skel.read(open(bpy.path.abspath(s.skeleton_path), "rb").read())
            clip = exporter.export_clip(_armature(context), skeleton, s.clip_name,
                                        context.scene.frame_start, context.scene.frame_end)
            size = exporter.write_library(bpy.path.abspath(s.export_path), s.game_path,
                                          bpy.path.abspath(s.skeleton_path), [clip])
        except (OSError, ValueError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, "%s: %d ms, %d rotation and %d position tracks, %d events, %d bytes" % (
            clip.name, clip.duration, len(clip.rotations), len(clip.positions), len(clip.events), size))
        return {"FINISHED"}


class SOWKIT_PT_main(bpy.types.Panel):
    bl_label = "SoW Mod Kit"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SoW Mod Kit"

    def draw(self, context):
        layout = self.layout
        layout.prop(context.scene.sow_modkit, "skeleton_path")
        if _armature(context) is None:
            layout.label(text="Select an armature", icon="INFO")


class SOWKIT_PT_animation(bpy.types.Panel):
    bl_label = "Animation"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SoW Mod Kit"
    bl_parent_id = "SOWKIT_PT_main"

    def draw(self, context):
        s = context.scene.sow_modkit
        box = self.layout.box()
        box.label(text="Import", icon="IMPORT")
        box.prop(s, "library_path")
        box.prop(s, "clip")
        box.operator("sow_modkit.import_clip")
        box = self.layout.box()
        box.label(text="Export", icon="EXPORT")
        box.prop(s, "clip_name")
        box.prop(s, "game_path")
        box.prop(s, "export_path")
        box.operator("sow_modkit.export_clip")


_classes = (SowKitSettings, SOWKIT_OT_import_clip, SOWKIT_OT_export_clip, SOWKIT_PT_main, SOWKIT_PT_animation)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.sow_modkit = bpy.props.PointerProperty(type=SowKitSettings)


def unregister():
    del bpy.types.Scene.sow_modkit
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
