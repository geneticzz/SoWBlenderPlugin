"""The packaged add-on registers in a real Blender, separate from any open one.
usage: test_addon.py <blender.exe> [game folder]  (the game folder is only read)"""
import json
import os
import subprocess
import sys
import tempfile
import zipfile

here = os.path.dirname(os.path.abspath(__file__))
blender = sys.argv[1]

PROBE = r'''
import json, math, os, struct, sys, warnings
import addon_utils
import bpy
root, work, real_game = (sys.argv[sys.argv.index("--") + 1:] + [""])[:3]
sys.path.insert(0, root)
addon_utils.enable("sow_modkit", default_set=True)
import sow_modkit
from sowkit import anix
# The bundled Monstey Mesh Publisher: registered inside the kit, its panels in the kit's tab.
monstey_panels = [c for c in bpy.types.Panel.__subclasses__() if getattr(c, "bl_idname", "").startswith("MONSTEY_PT")]
s = bpy.context.scene.sow_modkit
props = s.bl_rna.properties
paths = ("skeleton_path", "library_path", "export_path", "work_folder")
with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter("always")
    for name in paths:
        setattr(s, name, "//x")
report = {
    "name": sow_modkit.bl_info["name"],
    "addon_file": sow_modkit.__file__,
    "sowkit_file": anix.__file__,
    "operators": [hasattr(bpy.ops.sow_modkit, n) for n in ("import_clip", "export_clip", "find_files", "extract_file",
                                                            "mod_add", "mod_remove", "mod_install", "mod_uninstall",
                                                            "open_texture", "texture_to_mod", "open_model",
                                                            "model_to_mod", "clip_into_library")],
    "monstey": [hasattr(bpy.ops.monstey_mesh, "import_native"), sow_modkit._monstey is not None,
                sorted({c.bl_category for c in monstey_panels if c.is_registered}),
                os.path.normcase(sys.modules["sow_modkit.monstey"].__file__).startswith(os.path.normcase(root))],
    "relative": [props[n].is_path_supports_blend_relative for n in paths],
    "output": props["export_path"].is_path_output,
    "warnings": [str(w.message) for w in caught],
    "panels": [c.bl_label for c in sow_modkit._classes if issubclass(c, bpy.types.Panel)],
}

# A game folder with one archive, as x64\default.archcfg lists it.
from sowkit import bc
import numpy as np


def texr(width, height, mips, colour):
    """A small BC1 texture file as the game writes them: TEXR header, DDS header, mip levels."""
    head = b"TEXR" + struct.pack("<I", 8) + bytes([4, 4, 0, 5, 1, 0, 0, 0]) + struct.pack("<H", 4) + b"x.tx"
    head += bytes([3]) + struct.pack("<HHH", 16, 16, 1) + bytes([5, 1]) + struct.pack("<I", 71) + bytes(10)
    head += b"DDS " + struct.pack("<7I", 124, 0xA1007, height, width, 0, 0, mips) + bytes(44)
    head += struct.pack("<II4s5I", 32, 4, b"DXT1", 0, 0, 0, 0, 0) + struct.pack("<5I", 0x401008, 0, 0, 0, 0)
    image = np.zeros((height, width, 4), np.uint8)
    image[...] = colour
    return head + b"".join(bc.encode(71, level) for level in bc.mips(image, mips))


game = os.path.join(work, "game")
os.makedirs(os.path.join(game, "x64"))
files = [("kit_base.skel", b"SKELDATA"), ("kit_clips.anix", b"ANIXDATA"),  # all in folder characters\kit
         ("kit_d.tex", texr(8, 8, 4, (0, 0, 255, 255))), ("kit_d.tex0", texr(16, 16, 2, (0, 0, 255, 255))),
         ("kit_d.texuhd", texr(32, 16, 1, (0, 255, 0, 255)))]  # another aspect: a stale file to leave alone
names = b"\0characters\\kit\0" + b"".join(n.encode() + b"\0" for n, _ in files)
folders = struct.pack("<4I", 1, 0xFFFFFFFF, 0xFFFFFFFF, len(files))
start = 48 + len(names) + 30 * len(files) + len(folders)
table, data, at = b"", b"", len(b"\0characters\\kit\0")
for n, payload in files:
    table += struct.pack("<IQQQBB", at, start + len(data), len(payload), len(payload), 1, 9)
    at += len(n) + 1
    data += payload
with open(os.path.join(game, "Kit.Arch06"), "wb") as f:
    f.write(struct.pack("<4s5I", b"LTAR", 4, len(names), 1, len(files), 1) + bytes(24) + names + table + folders
            + data)

# A second archive with a real two-bone skeleton and a real library of one clip, for animation work.
from sowkit import anix as sowanix, archive as sowarchive, skel as sowskel


def skel_file(bones):
    strings, offsets = b"\0", {}
    for name, _, _, _ in bones:
        offsets[name] = len(strings)
        strings += name.encode() + b"\0"
    head = struct.pack("<4s17I6f", b"SKEL", 17, 64, len(strings), 0, len(bones), 0, 0, 1, 0, len(bones),
                       *([0] * 7), -40, -104, -40, 40, 104, 40)
    records = b"".join(struct.pack("<IB3f4fI", offsets[n], 1, *t, *r, c) for n, c, t, r in bones)
    return head + struct.pack("<I", 1) + bytes(14) + struct.pack("<I", 0xDCDCFF00) + strings + records + b"rest"


anim_skel = skel_file([("Null", 1, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0)),
                       ("Pelvis", 0, (0.0, 95.0, 0.0), (0.0, 0.0, 0.0, 1.0))])
anim_lib = sowanix.write("characters\\kitanim\\anim_lib.anix", sowskel.read(anim_skel), [sowanix.NewClip(
    "Kit_Original", 1000, {"Pelvis": [(0, (0.0, 0.0, 0.0, 1.0)), (1000, (0.0, 0.38268, 0.0, 0.92388))]}, {},
    [(500, "APPLYDAMAGE;")])])
sowarchive.write(os.path.join(game, "Anim.Arch06"), {"characters\\kitanim\\anim_base.skel": anim_skel,
                                                     "characters\\kitanim\\anim_lib.anix": anim_lib})
with open(os.path.join(game, "x64", "default.archcfg"), "w") as f:
    f.write("..\\Kit.Arch06\n..\\Anim.Arch06\n")

bpy.context.preferences.addons["sow_modkit"].preferences.game_folder = game
s.work_folder = os.path.join(work, "extracted")
s.search = "kit_"
report["find"] = list(bpy.ops.sow_modkit.find_files())
report["results"] = [(r.name, r.archive) for r in s.results]
found = [r.name for r in s.results]
for name, field in (("characters\\kit\\kit_base.skel", "skeleton_path"),
                    ("characters\\kit\\kit_clips.anix", "library_path")):
    s.result_index = found.index(name)
    bpy.ops.sow_modkit.extract_file()
    target = bpy.path.abspath(getattr(s, field))
    report[field] = [os.path.basename(target), open(target, "rb").read().decode()]

# A mod: add the skeleton, change the local copy, install, read it back through the game's archive list.
from sowkit import game as sowgame
s.result_index = found.index("characters\\kit\\kit_base.skel")
report["mod_add"] = list(bpy.ops.sow_modkit.mod_add())
report["mod_files"] = [(m.name, os.path.basename(bpy.path.abspath(m.source))) for m in s.mod_files]
with open(bpy.path.abspath(s.mod_files[0].source), "wb") as f:
    f.write(b"MODDED")
report["mod_install"] = list(bpy.ops.sow_modkit.mod_install())
report["after_install"] = sowgame.Game(game).read("characters\\kit\\kit_base.skel").decode()
report["mod_uninstall"] = list(bpy.ops.sow_modkit.mod_uninstall())
report["after_uninstall"] = sowgame.Game(game).read("characters\\kit\\kit_base.skel").decode()
report["list_restored"] = (open(os.path.join(game, "x64", "default.archcfg")).read()
                           == "..\\Kit.Arch06\n..\\Anim.Arch06\n")

# A game path pasted into the search field finds its file, though "\a" means something else to a search pattern.
s.search = "kitanim\\anim_base"
bpy.ops.sow_modkit.find_files()
report["find_path"] = [r.name for r in s.results]

# A clip into a game library: the active rig's animation added to the chosen library, the library into the mod.
s.search = "anim_"
bpy.ops.sow_modkit.find_files()
found_anim = [r.name for r in s.results]
s.result_index = found_anim.index("characters\\kitanim\\anim_base.skel")
bpy.ops.sow_modkit.extract_file()  # the skeleton field
s.result_index = found_anim.index("characters\\kitanim\\anim_lib.anix")
armature = bpy.data.armatures.new("KitRig")
rig_object = bpy.data.objects.new("KitRig", armature)
bpy.context.scene.collection.objects.link(rig_object)
bpy.context.view_layer.objects.active = rig_object
bpy.ops.object.mode_set(mode="EDIT")
null_bone = armature.edit_bones.new("Null")
null_bone.head, null_bone.tail = (0, 0, 0), (0, 0, 0.1)
pelvis_bone = armature.edit_bones.new("Pelvis")
pelvis_bone.head, pelvis_bone.tail, pelvis_bone.parent = (0, 0, 0.95), (0, 0, 1.05), null_bone
bpy.ops.object.mode_set(mode="OBJECT")
pelvis = rig_object.pose.bones["Pelvis"]
pelvis.rotation_mode = "QUATERNION"
for frame, angle in ((0, 0.0), (30, 0.6)):
    pelvis.rotation_quaternion = (math.cos(angle / 2), 0.0, 0.0, math.sin(angle / 2))
    pelvis.keyframe_insert("rotation_quaternion", frame=frame)
bpy.context.scene.frame_start, bpy.context.scene.frame_end = 0, 30
s.clip_name = "GEN_Kit_Clip"
s.mod_files.clear()
report["clip_into_library"] = list(bpy.ops.sow_modkit.clip_into_library())
entry = [m for m in s.mod_files if m.name == "characters\\kitanim\\anim_lib.anix"]
extended = sowanix.read(open(bpy.path.abspath(entry[0].source), "rb").read()) if entry else None
report["extended"] = [[c.name for c in extended.clips], extended.path,
                      sowanix.decode(extended, extended.clip("Kit_Original")).events] if extended else None

# A texture: open it (the largest level, from the .tex0), paint it red, put it into the mod, install.
from sowkit import tex as sowtex
s.search = "kit_"
bpy.ops.sow_modkit.find_files()
s.result_index = found.index("characters\\kit\\kit_d.tex")
report["open_texture"] = list(bpy.ops.sow_modkit.open_texture())
image = s.texture_image
pixels = np.empty(len(image.pixels), np.float32)
image.pixels.foreach_get(pixels)
report["image"] = [image.name, list(image.size), image.colorspace_settings.name, image.get("sow_texture"),
                   os.path.isfile(bpy.path.abspath(image.filepath_raw)), [round(float(v), 3) for v in pixels[:4]]]
pixels[:] = np.tile([1.0, 0.0, 0.0, 1.0], len(pixels) // 4)
image.pixels.foreach_set(pixels)
s.mod_files.clear()
report["texture_to_mod"] = list(bpy.ops.sow_modkit.texture_to_mod())
report["texture_mod"] = sorted(m.name for m in s.mod_files)
bpy.ops.sow_modkit.mod_install()
installed = sowgame.Game(game)
report["red"] = []
for name in ("characters\\kit\\kit_d.tex", "characters\\kit\\kit_d.tex0"):
    t = sowtex.read(installed.read(name))
    report["red"].append([[int(v) for v in bc.decode(71, level, max(1, t.width >> i), max(1, t.height >> i))[0, 0]]
                          for i, level in enumerate(t.levels)])
bpy.ops.sow_modkit.mod_uninstall()

# A model from the real game, when its folder is given: open it through Monstey and put it into the mod
# unchanged; the file must come out byte for byte as the game's. The bones keep Monstey's names: renamed
# bones (and with them the vertex groups) make Monstey treat the model as edited and rebuild it.
if real_game:
    from sowkit import game as sowgame2
    bpy.context.preferences.addons["sow_modkit"].preferences.game_folder = real_game
    real = sowgame2.Game(real_game)
    mesh = "characters\\modelweapons\\player\\1h_sword\\rangersword\\player_rangerswordt1.mesh"
    s.search = "\\\\player_rangerswordt1\\.mesh$"
    bpy.ops.sow_modkit.find_files()
    s.result_index = [r.name for r in s.results].index(mesh)
    s.mod_files.clear()
    report["open_model"] = list(bpy.ops.sow_modkit.open_model())
    rig = bpy.context.scene.monstey_publisher.native_rig
    report["model_bones"] = [all(b.name.startswith("Bone_HK_") for b in rig.data.bones), len(rig.data.bones)]
    report["model_to_mod"] = list(bpy.ops.sow_modkit.model_to_mod())
    entry = [m for m in s.mod_files if m.name == mesh]
    report["model_mod"] = [len(entry), open(bpy.path.abspath(entry[0].source), "rb").read() == real.read(mesh)
                           if entry else None]

    # An animation on a rig straight from Open model (its bones keep Monstey's names): a game clip put on
    # it moves the body, and written back into the library it is the same motion.
    from sowkit import pose as sowpose, skel as sowskel2
    s.mod_files.clear()
    report["bodies"] = []
    for body, skeleton_file, library_file, clip_name in (
            ("player_body_talion", "player_base", "pl_sync_chordkill_front", "PL_Bip_Sync_InstaKill_F_BellyStab"),
            ("orc_buff_body001", "orc_base", "orc_sync_chordkill", "Bip_PL_Sync_InstaKill_F_BellyStab")):
        wanted = {}
        for key, pattern in (("body", body + "\\.mesh$"), ("skel", skeleton_file + "\\.skel$"),
                             ("library", library_file + "\\.anix$")):
            s.search = "\\\\" + pattern
            bpy.ops.sow_modkit.find_files()
            s.result_index = 0
            wanted[key] = s.results[0].name
            if key == "body":
                bpy.ops.sow_modkit.open_model()
            else:
                bpy.ops.sow_modkit.extract_file()
        body_rig = bpy.context.scene.monstey_publisher.native_rig
        bpy.context.view_layer.objects.active = body_rig
        s.clip = clip_name
        imported = list(bpy.ops.sow_modkit.import_clip())
        bpy.context.scene.frame_set(9)
        posed = sum(1 for b in body_rig.pose.bones
                    if abs(b.rotation_quaternion.w) < 0.99999 or b.location.length > 1e-4)
        s.clip_name = "GEN_Round_Trip"
        written = list(bpy.ops.sow_modkit.clip_into_library())
        entry = [m for m in s.mod_files if m.name == wanted["library"]]
        worst = 99.0
        if entry:
            bones = sowskel2.read(real.read(wanted["skel"]))
            new_library = sowanix.read(open(bpy.path.abspath(entry[0].source), "rb").read())
            old_library = sowanix.read(real.read(wanted["library"]))
            figure = sowpose.Rig(bones)
            old_tracks = sowpose.tracks(old_library, old_library.clip(clip_name), bones)
            new_tracks = sowpose.tracks(new_library, new_library.clip("GEN_Round_Trip"), bones)
            # The bones the body model has: Talion's all 128, the orc's 76 of 100 (no weapon, shield, sheath,
            # camera or attach bones; a clip made on that rig leaves those at their bind pose).
            have = set(sow_modkit.rigbones.game_names(body_rig, bones))
            worst = 0.0
            for tick in (0, 300, 1933, 3100):
                old_pose = figure.globals(sowpose.at(old_tracks, tick))
                new_pose = figure.globals(sowpose.at(new_tracks, tick))
                worst = max([worst] + [math.dist(old_pose[n][1], new_pose[n][1]) for n in have])
        report["bodies"].append([body, imported, posed, written, worst, len(have), len(bones.bones)])

addon_utils.disable("sow_modkit", default_set=True)
report["unregistered"] = not hasattr(bpy.types.Scene, "sow_modkit") and not hasattr(bpy.types.Scene, "monstey_publisher")

# Next to a standalone Monstey (enabled first): the kit uses it and registers no second copy.
import shutil
shutil.copytree(os.path.join(root, "sow_modkit", "monstey"), os.path.join(root, "monstey_mesh_publisher"))
addon_utils.enable("monstey_mesh_publisher", default_set=True)
standalone = hasattr(bpy.types.Scene, "monstey_publisher")
addon_utils.enable("sow_modkit", default_set=True)
report["coexist"] = [standalone, sys.modules["sow_modkit"]._monstey is None,
                     hasattr(bpy.ops.sow_modkit, "open_model"), bpy.types.MONSTEY_PT_publisher.bl_category]
addon_utils.disable("sow_modkit", default_set=True)
report["coexist_standalone_kept"] = hasattr(bpy.types.Scene, "monstey_publisher")
addon_utils.disable("monstey_mesh_publisher", default_set=True)
print("PROBE " + json.dumps(report))
'''

with tempfile.TemporaryDirectory() as work:
    archive = os.path.join(work, "addon.zip")
    subprocess.run([sys.executable, "-I", os.path.join(here, "..", "build_addon.py"), archive], check=True,
                   stdout=subprocess.DEVNULL)
    root = os.path.join(work, "addons")
    zipfile.ZipFile(archive).extractall(root)
    probe = os.path.join(work, "probe.py")
    with open(probe, "w") as f:
        f.write(PROBE)
    real_game = sys.argv[2] if len(sys.argv) > 2 else ""
    run = subprocess.run([blender, "--background", "--factory-startup", "--python-exit-code", "1",
                          "--python", probe, "--", root, work, real_game], capture_output=True, text=True,
                         timeout=600)
    lines = [line for line in run.stdout.splitlines() if line.startswith("PROBE ")]
    assert run.returncode == 0 and lines, run.stdout[-2000:] + run.stderr[-2000:]
    report = json.loads(lines[-1][6:])

inside = os.path.normcase(os.path.join(root, "sow_modkit"))
assert report["name"] == "SoW Mod Kit", report
assert os.path.normcase(report["addon_file"]).startswith(inside), report
assert os.path.normcase(report["sowkit_file"]).startswith(inside), report  # its own copy, not the repo's
assert report["operators"] == [True] * 13, report
assert report["monstey"] == [True, True, ["SoW Mod Kit"], True], report  # bundled, in the kit's tab
assert report["relative"] == [True, True, True, True] and report["output"] and not report["warnings"], report
assert report["panels"] == ["SoW Mod Kit", "Game files", "Animation", "Textures", "Models", "Mod"], report
assert report["find"] == ["FINISHED"], report
assert sorted(report["results"]) == [["characters\\kit\\kit_base.skel", "Kit.Arch06"],
                                     ["characters\\kit\\kit_clips.anix", "Kit.Arch06"],
                                     ["characters\\kit\\kit_d.tex", "Kit.Arch06"],
                                     ["characters\\kit\\kit_d.tex0", "Kit.Arch06"],
                                     ["characters\\kit\\kit_d.texuhd", "Kit.Arch06"]], report
assert report["skeleton_path"] == ["kit_base.skel", "SKELDATA"], report  # extracted and put where it is used
assert report["library_path"] == ["kit_clips.anix", "ANIXDATA"], report
assert report["mod_add"] == ["FINISHED"] and report["mod_files"] == [["characters\\kit\\kit_base.skel",
                                                                      "kit_base.skel"]], report
assert report["mod_install"] == ["FINISHED"] and report["after_install"] == "MODDED", report  # ours wins
assert report["mod_uninstall"] == ["FINISHED"] and report["after_uninstall"] == "SKELDATA", report
assert report["list_restored"], report
assert report["find_path"] == ["characters\\kitanim\\anim_base.skel"], report["find_path"]
assert report["clip_into_library"] == ["FINISHED"], report
assert report["extended"] == [["bind", "Kit_Original", "GEN_Kit_Clip"], "characters\\kitanim\\anim_lib.anix",
                              [[500, "APPLYDAMAGE;"]]], report  # the library's own clip kept, the new one added
assert report["open_texture"] == ["FINISHED"], report
assert report["image"] == ["kit_d", [16, 16], "sRGB", "characters\\kit\\kit_d.tex", True, [0.0, 0.0, 1.0, 1.0]], report
assert report["texture_to_mod"] == ["FINISHED"], report
assert report["texture_mod"] == ["characters\\kit\\kit_d.tex", "characters\\kit\\kit_d.tex0"], report
assert report["red"] == [[[255, 0, 0, 255]] * 4, [[255, 0, 0, 255]] * 2], report  # every level of both files
assert report["unregistered"], report
assert report["coexist"] == [True, True, True, "Monstey"] and report["coexist_standalone_kept"], report
if real_game:
    assert report["open_model"] == ["FINISHED"] and report["model_bones"] == [True, 3], report  # names kept
    assert report["model_to_mod"] == ["FINISHED"] and report["model_mod"] == [1, True], report  # byte for byte
    for body, imported, posed, written, worst, have, of in report["bodies"]:
        assert imported == ["FINISHED"] and posed > 40, report["bodies"]  # the body moves
        assert written == ["FINISHED"] and worst < 0.5, report["bodies"]  # and comes back the same motion
    assert [b[5:] for b in report["bodies"]] == [[128, 128], [76, 100]], report["bodies"]
    print("addon: ok (registered in Blender; a game model opened and written back unchanged; BellyStab put on "
          "Talion's and an orc's body and written back within %.2f cm)" % max(b[4] for b in report["bodies"]))
else:
    print("addon: ok (registered in Blender; no game folder given, skipped the game model)")
