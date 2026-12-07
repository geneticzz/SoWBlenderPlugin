"""SoW Mod Kit: Shadow of War game files into and out of Blender."""
import os
import re
import sys

import bpy

bl_info = {
    "name": "SoW Mod Kit",
    "author": "GENMem",
    "version": (0, 3, 0),
    "blender": (5, 1, 0),
    "location": "View3D > Sidebar > SoW Mod Kit",
    "description": "Shadow of War modding: game files, animation clips (.anix) onto rigs and back into game "
                   "libraries",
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
_MAX_RESULTS = 500
_games = {}


class SowKitPreferences(bpy.types.AddonPreferences):
    bl_idname = __name__
    game_folder: bpy.props.StringProperty(name="Game folder", subtype="DIR_PATH",
                                          description="The Shadow of War folder (holds x64 and the .arch06 files)")

    def draw(self, context):
        self.layout.prop(self, "game_folder")


def _game(context):
    """The game's file index, built once per game folder and rebuilt when default.archcfg changes."""
    from sowkit import game
    root = bpy.path.abspath(context.preferences.addons[__name__].preferences.game_folder)
    if not root:
        raise ValueError("set the game folder first")
    stamp = os.path.getmtime(os.path.join(root, "x64", "default.archcfg"))
    cached = _games.get(root)
    if not cached or cached[0] != stamp:
        _games[root] = (stamp, game.Game(root))  # ponytail: a game update while Blender runs needs a restart
    return _games[root][1]


class SowKitFile(bpy.types.PropertyGroup):
    archive: bpy.props.StringProperty()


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
    search: bpy.props.StringProperty(name="Find", description="Part of a file name, or a regular expression")
    results: bpy.props.CollectionProperty(type=SowKitFile)
    result_index: bpy.props.IntProperty()
    work_folder: bpy.props.StringProperty(name="Extract to", subtype="DIR_PATH", default="//sow_game_files/",
                                          options=_RELATIVE)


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


class SOWKIT_OT_find_files(bpy.types.Operator):
    bl_idname = "sow_modkit.find_files"
    bl_label = "Find"
    bl_description = "List the game's files whose name matches (the copy the game uses)"

    def execute(self, context):
        s = context.scene.sow_modkit
        try:
            g = _game(context)
            try:
                names = g.find(s.search)
            except re.error:
                names = g.find(re.escape(s.search))
        except (OSError, ValueError) as error:
            self.report({"ERROR"}, "Game files: %s" % error)
            return {"CANCELLED"}
        s.results.clear()
        for name in names[:_MAX_RESULTS]:
            item = s.results.add()
            item.name = name
            item.archive = os.path.basename(g.where(name))
        s.result_index = 0
        shown = " (first %d shown)" % _MAX_RESULTS if len(names) > _MAX_RESULTS else ""
        self.report({"INFO"}, "%d files%s" % (len(names), shown))
        return {"FINISHED"}


class SOWKIT_OT_extract_file(bpy.types.Operator):
    bl_idname = "sow_modkit.extract_file"
    bl_label = "Extract"
    bl_description = "Copy the chosen file out of the game's archives; a skeleton or library also goes into its field"

    @classmethod
    def poll(cls, context):
        s = context.scene.sow_modkit
        return 0 <= s.result_index < len(s.results)

    def execute(self, context):
        s = context.scene.sow_modkit
        path = s.results[s.result_index].name
        name = os.path.basename(path.replace("\\", "/"))  # saved by base name: never a path out of the folder
        if s.work_folder.startswith("//") and not bpy.data.filepath:
            self.report({"ERROR"}, "Save the .blend first, or choose a folder to extract to")
            return {"CANCELLED"}
        folder = bpy.path.abspath(s.work_folder)
        target = os.path.join(folder, name)
        try:
            data = _game(context).read(path)
            os.makedirs(folder, exist_ok=True)
            with open(target, "wb") as f:
                f.write(data)
        except (OSError, ValueError, KeyError) as error:
            self.report({"ERROR"}, "%s: %s" % (name, error))
            return {"CANCELLED"}
        field = {".skel": "skeleton_path", ".anix": "library_path"}.get(os.path.splitext(name)[1].lower())
        if field:
            setattr(s, field, target)
        self.report({"INFO"}, "%s: %d bytes to %s" % (name, len(data), folder))
        return {"FINISHED"}


class SOWKIT_UL_files(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row()
        row.label(text=item.name)
        row.label(text=item.archive)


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


class SOWKIT_PT_files(bpy.types.Panel):
    bl_label = "Game files"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SoW Mod Kit"
    bl_parent_id = "SOWKIT_PT_main"

    def draw(self, context):
        s = context.scene.sow_modkit
        layout = self.layout
        layout.prop(context.preferences.addons[__name__].preferences, "game_folder")
        row = layout.row(align=True)
        row.prop(s, "search", text="")
        row.operator("sow_modkit.find_files", icon="VIEWZOOM")
        layout.template_list("SOWKIT_UL_files", "", s, "results", s, "result_index", rows=6)
        layout.prop(s, "work_folder")
        layout.operator("sow_modkit.extract_file", icon="IMPORT")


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


_classes = (SowKitPreferences, SowKitFile, SowKitSettings, SOWKIT_OT_import_clip, SOWKIT_OT_export_clip,
            SOWKIT_OT_find_files, SOWKIT_OT_extract_file, SOWKIT_UL_files, SOWKIT_PT_main, SOWKIT_PT_files,
            SOWKIT_PT_animation)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.sow_modkit = bpy.props.PointerProperty(type=SowKitSettings)


def unregister():
    del bpy.types.Scene.sow_modkit
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
