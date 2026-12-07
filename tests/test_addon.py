"""The packaged add-on registers in a real Blender, separate from any open one.
usage: test_addon.py <blender.exe>"""
import json
import os
import subprocess
import sys
import tempfile
import zipfile

here = os.path.dirname(os.path.abspath(__file__))
blender = sys.argv[1]

PROBE = r'''
import json, os, struct, sys, warnings
import addon_utils
import bpy
root, work = sys.argv[sys.argv.index("--") + 1:][:2]
sys.path.insert(0, root)
addon_utils.enable("sow_modkit", default_set=True)
import sow_modkit
from sowkit import anix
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
                                                            "mod_add", "mod_remove", "mod_install", "mod_uninstall")],
    "relative": [props[n].is_path_supports_blend_relative for n in paths],
    "output": props["export_path"].is_path_output,
    "warnings": [str(w.message) for w in caught],
    "panels": [c.bl_label for c in sow_modkit._classes if issubclass(c, bpy.types.Panel)],
}

# A game folder with one archive, as x64\default.archcfg lists it.
game = os.path.join(work, "game")
os.makedirs(os.path.join(game, "x64"))
files = [("kit_base.skel", b"SKELDATA"), ("kit_clips.anix", b"ANIXDATA")]  # both in folder characters\kit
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
with open(os.path.join(game, "x64", "default.archcfg"), "w") as f:
    f.write("..\\Kit.Arch06\n")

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
report["list_restored"] = open(os.path.join(game, "x64", "default.archcfg")).read() == "..\\Kit.Arch06\n"

addon_utils.disable("sow_modkit", default_set=True)
report["unregistered"] = not hasattr(bpy.types.Scene, "sow_modkit")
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
    run = subprocess.run([blender, "--background", "--factory-startup", "--python-exit-code", "1",
                          "--python", probe, "--", root, work], capture_output=True, text=True, timeout=300)
    lines = [line for line in run.stdout.splitlines() if line.startswith("PROBE ")]
    assert run.returncode == 0 and lines, run.stdout[-2000:] + run.stderr[-2000:]
    report = json.loads(lines[-1][6:])

inside = os.path.normcase(os.path.join(root, "sow_modkit"))
assert report["name"] == "SoW Mod Kit", report
assert os.path.normcase(report["addon_file"]).startswith(inside), report
assert os.path.normcase(report["sowkit_file"]).startswith(inside), report  # its own copy, not the repo's
assert report["operators"] == [True] * 8, report
assert report["relative"] == [True, True, True, True] and report["output"] and not report["warnings"], report
assert report["panels"] == ["SoW Mod Kit", "Game files", "Animation", "Mod"], report
assert report["find"] == ["FINISHED"], report
assert sorted(report["results"]) == [["characters\\kit\\kit_base.skel", "Kit.Arch06"],
                                     ["characters\\kit\\kit_clips.anix", "Kit.Arch06"]], report
assert report["skeleton_path"] == ["kit_base.skel", "SKELDATA"], report  # extracted and put where it is used
assert report["library_path"] == ["kit_clips.anix", "ANIXDATA"], report
assert report["mod_add"] == ["FINISHED"] and report["mod_files"] == [["characters\\kit\\kit_base.skel",
                                                                      "kit_base.skel"]], report
assert report["mod_install"] == ["FINISHED"] and report["after_install"] == "MODDED", report  # ours wins
assert report["mod_uninstall"] == ["FINISHED"] and report["after_uninstall"] == "SKELDATA", report
assert report["list_restored"], report
assert report["unregistered"], report
print("addon: ok (registered in Blender)")
