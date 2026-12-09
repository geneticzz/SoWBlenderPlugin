"""SoW Mod Kit: Shadow of War game files into and out of Blender."""
import os
import re
import sys

import bpy

bl_info = {
    "name": "SoW Mod Kit",
    "author": "GENMem; bundles Monstey Mesh Publisher by Monstey",
    "version": (0, 1, 0),
    "blender": (5, 2, 0),
    "location": "View3D > Sidebar > SoW Mod Kit",
    "description": "Shadow of War modding: game files, textures, models, animation clips, and installing it all "
                   "as a mod",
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


def _root(context):
    root = bpy.path.abspath(context.preferences.addons[__name__].preferences.game_folder)
    if not root:
        raise ValueError("set the game folder first")
    return root


def _game(context):
    """The game's file index, built once per game folder and rebuilt when default.archcfg changes."""
    from sowkit import game
    root = _root(context)
    stamp = os.path.getmtime(os.path.join(root, "x64", "default.archcfg"))
    cached = _games.get(root)
    if not cached or cached[0] != stamp:
        _games[root] = (stamp, game.Game(root))  # ponytail: a game update while Blender runs needs a restart
    return _games[root][1]


def _work_folder(context):
    s = context.scene.sow_modkit
    if s.work_folder.startswith("//") and not bpy.data.filepath:
        raise ValueError("save the .blend first, or choose a folder to extract to")
    return bpy.path.abspath(s.work_folder)


def _base(path):
    return os.path.basename(path.replace("\\", "/"))  # a game path's file name: never a path out of a folder


def _companions(context, path):
    """A .tex and the larger levels the game keeps apart (.tex0, .texuhd) as (path, Texture), smallest
    first. A companion that is not the same image a power of two larger is left out (stale game files)."""
    from sowkit import tex
    g = _game(context)
    base = tex.read(g.read(path))
    found = [(path, base)]
    for end in ("0", "uhd"):
        if (path + end).lower() in g.files:
            other = tex.read(g.read(path + end))
            if tex.consistent(base, other):
                found.append((path + end, other))
    return found


def _mod_set(s, path, source):
    for item in s.mod_files:
        if item.name.lower() == path.lower():
            item.source = source
            return
    item = s.mod_files.add()
    item.name, item.source = path, source


def _extract(context, path, keep=False):
    """Copies a game file into the extract folder under its base name and returns the local path.
    keep: leave a local copy that is already there (it may hold the user's changes)."""
    folder = _work_folder(context)
    target = os.path.join(folder, _base(path))
    if not (keep and os.path.isfile(target)):
        data = _game(context).read(path)
        os.makedirs(folder, exist_ok=True)
        with open(target, "wb") as f:
            f.write(data)
    return target


class SowKitFile(bpy.types.PropertyGroup):
    archive: bpy.props.StringProperty()


class SowKitModFile(bpy.types.PropertyGroup):
    source: bpy.props.StringProperty(name="Local file", subtype="FILE_PATH", options=_RELATIVE,
                                     description="The file that goes into the game in place of this game path")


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
    mod_files: bpy.props.CollectionProperty(type=SowKitModFile)
    mod_index: bpy.props.IntProperty()
    texture_image: bpy.props.PointerProperty(type=bpy.types.Image, name="Texture",
                                             description="An image opened from a game texture")
    model_path: bpy.props.StringProperty(name="Model", description="The game path of the model opened last")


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
                names = []
            if not names:  # a pasted game path: "\b" in "orcs\bodies" is a word boundary to a pattern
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
        try:
            target = _extract(context, path)
        except (OSError, ValueError, KeyError) as error:
            self.report({"ERROR"}, "%s: %s" % (path, error))
            return {"CANCELLED"}
        field = {".skel": "skeleton_path", ".anix": "library_path"}.get(os.path.splitext(target)[1].lower())
        if field:
            setattr(s, field, target)
        self.report({"INFO"}, "%s: %d bytes" % (target, os.path.getsize(target)))
        return {"FINISHED"}


class SOWKIT_OT_mod_add(bpy.types.Operator):
    bl_idname = "sow_modkit.mod_add"
    bl_label = "Add to mod"
    bl_description = "Put the chosen game file into the mod as a local copy you can change (extracted if needed)"

    @classmethod
    def poll(cls, context):
        s = context.scene.sow_modkit
        return 0 <= s.result_index < len(s.results)

    def execute(self, context):
        s = context.scene.sow_modkit
        path = s.results[s.result_index].name
        if any(item.name.lower() == path.lower() for item in s.mod_files):
            self.report({"INFO"}, "%s is in the mod already" % path)
            return {"FINISHED"}
        try:
            target = _extract(context, path, keep=True)
        except (OSError, ValueError, KeyError) as error:
            self.report({"ERROR"}, "%s: %s" % (path, error))
            return {"CANCELLED"}
        _mod_set(s, path, target)
        s.mod_index = len(s.mod_files) - 1
        return {"FINISHED"}


class SOWKIT_OT_open_texture(bpy.types.Operator):
    bl_idname = "sow_modkit.open_texture"
    bl_label = "Open texture"
    bl_description = ("Open the chosen .tex as an image at its largest size (from the .tex0 or .texuhd when the "
                      "game has them), saved as PNG next to the extracted files")

    @classmethod
    def poll(cls, context):
        s = context.scene.sow_modkit
        return 0 <= s.result_index < len(s.results) and s.results[s.result_index].name.lower().endswith(".tex")

    def execute(self, context):
        import numpy as np
        from sowkit import bc, tex
        s = context.scene.sow_modkit
        path = s.results[s.result_index].name
        try:
            largest = _companions(context, path)[-1][1]
            rgba = bc.decode(largest.fmt, largest.levels[0], largest.width, largest.height)
            png = os.path.splitext(_extract(context, path))[0] + ".png"
        except (OSError, ValueError, KeyError) as error:
            self.report({"ERROR"}, "%s: %s" % (path, error))
            return {"CANCELLED"}
        name = os.path.splitext(os.path.basename(png))[0]
        image = bpy.data.images.get(name)
        if image is None or tuple(image.size) != (largest.width, largest.height):
            image = bpy.data.images.new(name, largest.width, largest.height, alpha=True)
        image.colorspace_settings.name = "sRGB" if name.lower().endswith("_d") else "Non-Color"
        image.pixels.foreach_set((np.flipud(rgba).astype(np.float32) / 255).ravel())
        image.filepath_raw = png
        image.file_format = "PNG"
        image.save()
        image["sow_texture"] = path
        s.texture_image = image
        self.report({"INFO"}, "%s: %dx%d %s" % (name, largest.width, largest.height, bc.FORMATS[largest.fmt]))
        return {"FINISHED"}


class SOWKIT_OT_texture_to_mod(bpy.types.Operator):
    bl_idname = "sow_modkit.texture_to_mod"
    bl_label = "Texture to mod"
    bl_description = ("Encode the image into the game texture and its larger companions (their sizes and format, "
                      "new mip levels), write them to the extract folder's mod folder and put them into the mod")

    @classmethod
    def poll(cls, context):
        image = context.scene.sow_modkit.texture_image
        return image is not None and "sow_texture" in image

    def execute(self, context):
        import numpy as np
        from sowkit import bc, tex
        s = context.scene.sow_modkit
        image = s.texture_image
        path = image["sow_texture"]
        width, height = image.size
        pixels = np.empty(width * height * 4, np.float32)
        image.pixels.foreach_get(pixels)
        chain = bc.mips(np.flipud(np.clip(np.rint(pixels.reshape(height, width, 4) * 255), 0, 255).astype(np.uint8)))
        level_of = {(level.shape[1], level.shape[0]): i for i, level in enumerate(chain)}
        written = []
        try:
            folder = os.path.join(_work_folder(context), "mod")
            for name, t in _companions(context, path):
                start = level_of.get((t.width, t.height))
                if start is None or start + len(t.levels) > len(chain):
                    raise ValueError("%s needs an image of %dx%d or a power of two larger; this one is %dx%d"
                                     % (_base(name), t.width, t.height, width, height))
                t.levels = [bc.encode(t.fmt, chain[start + i]) for i in range(len(t.levels))]
                os.makedirs(folder, exist_ok=True)
                target = os.path.join(folder, _base(name))
                with open(target, "wb") as f:
                    f.write(tex.write(t))
                _mod_set(s, name, target)
                written.append(_base(name))
        except (OSError, ValueError, KeyError) as error:
            self.report({"ERROR"}, "Texture to mod: %s" % error)
            return {"CANCELLED"}
        self.report({"INFO"}, "Into the mod: " + ", ".join(written))
        return {"FINISHED"}


class SOWKIT_OT_mod_remove(bpy.types.Operator):
    bl_idname = "sow_modkit.mod_remove"
    bl_label = "Remove"
    bl_description = "Take the chosen file out of the mod (the local copy stays on disk)"

    @classmethod
    def poll(cls, context):
        s = context.scene.sow_modkit
        return 0 <= s.mod_index < len(s.mod_files)

    def execute(self, context):
        s = context.scene.sow_modkit
        s.mod_files.remove(s.mod_index)
        s.mod_index = min(s.mod_index, len(s.mod_files) - 1)
        return {"FINISHED"}


def _close_the_game(error):
    return " (close the game first)" if isinstance(error, PermissionError) else ""


class SOWKIT_OT_mod_install(bpy.types.Operator):
    bl_idname = "sow_modkit.mod_install"
    bl_label = "Install"
    bl_description = ("Write the mod's files into SoWModKit.Arch06 in the game folder and list it last in "
                      "x64\\default.archcfg (the list is backed up the first time)")

    @classmethod
    def poll(cls, context):
        return len(context.scene.sow_modkit.mod_files) > 0

    def execute(self, context):
        from sowkit import install
        files = {}
        try:
            for item in context.scene.sow_modkit.mod_files:
                with open(bpy.path.abspath(item.source), "rb") as f:
                    files[item.name] = f.read()
            install.install(_root(context), files)
        except (OSError, ValueError) as error:
            self.report({"ERROR"}, "Install: %s%s" % (error, _close_the_game(error)))
            return {"CANCELLED"}
        self.report({"INFO"}, "Installed %d files into %s" % (len(files), install.ARCHIVE))
        return {"FINISHED"}


class SOWKIT_OT_mod_uninstall(bpy.types.Operator):
    bl_idname = "sow_modkit.mod_uninstall"
    bl_label = "Uninstall"
    bl_description = "Take the mod's line out of x64\\default.archcfg and remove SoWModKit.Arch06"

    def execute(self, context):
        from sowkit import install
        try:
            install.uninstall(_root(context))
        except (OSError, ValueError) as error:
            self.report({"ERROR"}, "Uninstall: %s%s" % (error, _close_the_game(error)))
            return {"CANCELLED"}
        self.report({"INFO"}, "Uninstalled")
        return {"FINISHED"}


class SOWKIT_OT_clip_into_library(bpy.types.Operator):
    bl_idname = "sow_modkit.clip_into_library"
    bl_label = "Clip into game library"
    bl_description = ("Add the active rig's animation (scene frame range) as a new clip to the game library chosen "
                      "in Game files, keeping all of the library's own clips, and put the library into the mod")

    @classmethod
    def poll(cls, context):
        s = context.scene.sow_modkit
        return (_armature(context) is not None and 0 <= s.result_index < len(s.results)
                and s.results[s.result_index].name.lower().endswith(".anix"))

    def execute(self, context):
        from . import exporter
        from sowkit import anix, skel
        s = context.scene.sow_modkit
        path = s.results[s.result_index].name
        earlier = next((item for item in s.mod_files if item.name.lower() == path.lower()), None)
        try:
            skeleton = skel.read(open(bpy.path.abspath(s.skeleton_path), "rb").read())
            clip = exporter.export_clip(_armature(context), skeleton, s.clip_name, context.scene.frame_start,
                                        context.scene.frame_end)
            if earlier is not None and os.path.isfile(bpy.path.abspath(earlier.source)):
                with open(bpy.path.abspath(earlier.source), "rb") as f:  # the mod's copy: earlier clips stay
                    library = f.read()
            else:
                library = _game(context).read(path)
            data = anix.extend(library, skeleton, [clip])
            folder = os.path.join(_work_folder(context), "mod")
            os.makedirs(folder, exist_ok=True)
            target = os.path.join(folder, _base(path))
            with open(target, "wb") as f:
                f.write(data)
        except (OSError, ValueError, KeyError) as error:
            self.report({"ERROR"}, "Clip into game library: %s" % error)
            return {"CANCELLED"}
        _mod_set(s, path, target)
        self.report({"INFO"}, "%s added to %s, which is in the mod now" % (clip.name, _base(path)))
        return {"FINISHED"}


class SOWKIT_OT_open_model(bpy.types.Operator):
    bl_idname = "sow_modkit.open_model"
    bl_label = "Open model"
    bl_description = "Import the chosen .mesh and its rig through Monstey Mesh Publisher"

    @classmethod
    def poll(cls, context):
        s = context.scene.sow_modkit
        return (hasattr(context.scene, "monstey_publisher") and 0 <= s.result_index < len(s.results)
                and s.results[s.result_index].name.lower().endswith(".mesh"))

    def execute(self, context):
        s = context.scene.sow_modkit
        path = s.results[s.result_index].name
        try:
            local = _extract(context, path)
        except (OSError, ValueError, KeyError) as error:
            self.report({"ERROR"}, "%s: %s" % (path, error))
            return {"CANCELLED"}
        monstey = context.scene.monstey_publisher
        monstey.template_path = local
        # Without its .skel: Monstey's bind check refuses some of the game's own skeletons over rounding noise.
        # The bones keep Monstey's names; renamed bones (and vertex groups) make Monstey rebuild the model.
        monstey.skeleton_path = ""
        if bpy.ops.monstey_mesh.import_native() != {"FINISHED"} or monstey.native_rig is None:
            self.report({"ERROR"}, "Monstey could not import %s (see its Report panel)" % _base(path))
            return {"CANCELLED"}
        s.model_path = path
        self.report({"INFO"}, "%s: %d bones" % (_base(path), len(monstey.native_rig.data.bones)))
        return {"FINISHED"}


class SOWKIT_OT_model_to_mod(bpy.types.Operator):
    bl_idname = "sow_modkit.model_to_mod"
    bl_label = "Model to mod"
    bl_description = ("Write the model as the game's .mesh into the extract folder's mod folder and add it to the "
                      "mod: a custom model set in Monstey's Model step through Monstey's publish, otherwise the "
                      "imported original (with your edits) through Monstey's native export")

    @classmethod
    def poll(cls, context):
        monstey = getattr(context.scene, "monstey_publisher", None)
        return bool(context.scene.sow_modkit.model_path and monstey and monstey.native_collection)

    def execute(self, context):
        s = context.scene.sow_modkit
        custom = context.scene.monstey_publisher.custom_object is not None
        try:
            folder = os.path.join(_work_folder(context), "mod")
            target = os.path.join(folder, _base(s.model_path))
            os.makedirs(folder, exist_ok=True)
            if os.path.exists(target):
                os.remove(target)  # our own earlier output; Monstey never overwrites a file
        except (OSError, ValueError) as error:
            self.report({"ERROR"}, "Model to mod: %s" % error)
            return {"CANCELLED"}
        export = bpy.ops.export_scene.monstey_sow_mesh if custom else bpy.ops.export_scene.monstey_sow_native_mesh
        if export(filepath=target) != {"FINISHED"} or not os.path.isfile(target):
            self.report({"ERROR"}, "Monstey could not write %s (see its Report panel)" % _base(target))
            return {"CANCELLED"}
        _mod_set(s, s.model_path, target)
        self.report({"INFO"}, "%s into the mod (%s)" % (_base(target), "custom model" if custom else "original"))
        return {"FINISHED"}


class SOWKIT_UL_files(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row()
        row.label(text=item.name)
        row.label(text=item.archive)


class SOWKIT_UL_mod(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row()
        row.label(text=item.name)
        row.prop(item, "source", text="")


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
        box.label(text="Or add it to a game library picked in Game files:")
        box.operator("sow_modkit.clip_into_library", icon="ADD")


class SOWKIT_PT_textures(bpy.types.Panel):
    bl_label = "Textures"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SoW Mod Kit"
    bl_parent_id = "SOWKIT_PT_main"

    def draw(self, context):
        s = context.scene.sow_modkit
        layout = self.layout
        layout.operator("sow_modkit.open_texture", icon="IMAGE_DATA")
        layout.prop(s, "texture_image")
        if s.texture_image is not None and "sow_texture" in s.texture_image:
            layout.label(text=s.texture_image["sow_texture"])
        layout.operator("sow_modkit.texture_to_mod", icon="EXPORT")


class SOWKIT_PT_models(bpy.types.Panel):
    bl_label = "Models"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SoW Mod Kit"
    bl_parent_id = "SOWKIT_PT_main"

    def draw(self, context):
        s = context.scene.sow_modkit
        layout = self.layout
        if not hasattr(context.scene, "monstey_publisher"):
            layout.label(text="Monstey Mesh Publisher is not registered", icon="ERROR")
            return
        layout.operator("sow_modkit.open_model", icon="MESH_DATA")
        if s.model_path:
            layout.label(text=s.model_path)
        layout.label(text="Fit, weight and add cloth in the Monstey panels below", icon="INFO")
        layout.operator("sow_modkit.model_to_mod", icon="EXPORT")
        if _monstey is None:
            layout.label(text="Using your standalone Monstey add-on", icon="INFO")


class SOWKIT_PT_mod(bpy.types.Panel):
    bl_label = "Mod"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SoW Mod Kit"
    bl_parent_id = "SOWKIT_PT_main"

    def draw(self, context):
        from sowkit import install
        s = context.scene.sow_modkit
        layout = self.layout
        layout.template_list("SOWKIT_UL_mod", "", s, "mod_files", s, "mod_index", rows=4)
        row = layout.row(align=True)
        row.operator("sow_modkit.mod_add", icon="ADD")
        row.operator("sow_modkit.mod_remove", icon="REMOVE")
        row = layout.row(align=True)
        row.operator("sow_modkit.mod_install", icon="CHECKMARK")
        row.operator("sow_modkit.mod_uninstall", icon="X")
        try:
            state = "Installed in the game" if install.installed(_root(context)) else "Not installed"
        except (OSError, ValueError):
            state = "Set the game folder (Game files)"
        layout.label(text=state, icon="INFO")


_classes = (SowKitPreferences, SowKitFile, SowKitModFile, SowKitSettings, SOWKIT_OT_import_clip,
            SOWKIT_OT_export_clip, SOWKIT_OT_find_files, SOWKIT_OT_extract_file, SOWKIT_OT_mod_add,
            SOWKIT_OT_mod_remove, SOWKIT_OT_mod_install, SOWKIT_OT_mod_uninstall, SOWKIT_OT_open_texture,
            SOWKIT_OT_texture_to_mod, SOWKIT_OT_clip_into_library, SOWKIT_OT_open_model, SOWKIT_OT_model_to_mod,
            SOWKIT_UL_files, SOWKIT_UL_mod,
            SOWKIT_PT_main, SOWKIT_PT_files, SOWKIT_PT_animation, SOWKIT_PT_textures, SOWKIT_PT_models,
            SOWKIT_PT_mod)

_monstey = None  # the bundled Monstey Mesh Publisher, when the kit registered it


def _register_monstey():
    """The bundled Monstey Mesh Publisher (sow_modkit/monstey, unchanged), shown in the kit's tab. Its own
    preferences are left out (they would sit on the kit's). A standalone Monstey that is already on is used
    instead; one enabled after the kit refuses to register twice."""
    global _monstey
    if hasattr(bpy.types.Scene, "monstey_publisher"):
        return
    from . import monstey
    from .monstey import runtime, ui
    runtime.Monstey_CLASSES = tuple(cls for cls in runtime.Monstey_CLASSES
                                    if not issubclass(cls, bpy.types.AddonPreferences))
    for cls in vars(ui).values():
        if isinstance(cls, type) and issubclass(cls, bpy.types.Panel) and hasattr(cls, "bl_category"):
            cls.bl_category = "SoW Mod Kit"
    monstey.register()
    _monstey = monstey


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.sow_modkit = bpy.props.PointerProperty(type=SowKitSettings)
    _register_monstey()


def unregister():
    global _monstey
    if _monstey is not None:
        _monstey.unregister()
        _monstey = None
    del bpy.types.Scene.sow_modkit
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
