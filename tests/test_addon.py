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
import json, sys, warnings
import bpy
root = sys.argv[sys.argv.index("--") + 1]
sys.path.insert(0, root)
import sow_modkit
sow_modkit.register()
from sowkit import anix
s = bpy.context.scene.sow_modkit
props = s.bl_rna.properties
with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter("always")
    for name in ("skeleton_path", "library_path", "export_path"):
        setattr(s, name, "//x")
report = {
    "name": sow_modkit.bl_info["name"],
    "addon_file": sow_modkit.__file__,
    "sowkit_file": anix.__file__,
    "operators": [hasattr(bpy.ops.sow_modkit, n) for n in ("import_clip", "export_clip")],
    "relative": [props[n].is_path_supports_blend_relative for n in ("skeleton_path", "library_path", "export_path")],
    "output": props["export_path"].is_path_output,
    "warnings": [str(w.message) for w in caught],
    "panels": sorted(c.bl_label for c in sow_modkit._classes if issubclass(c, bpy.types.Panel)),
}
sow_modkit.unregister()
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
                          "--python", probe, "--", root], capture_output=True, text=True, timeout=300)
    lines = [line for line in run.stdout.splitlines() if line.startswith("PROBE ")]
    assert run.returncode == 0 and lines, run.stdout[-2000:] + run.stderr[-2000:]
    report = json.loads(lines[-1][6:])

inside = os.path.normcase(os.path.join(root, "sow_modkit"))
assert report["name"] == "SoW Mod Kit", report
assert os.path.normcase(report["addon_file"]).startswith(inside), report
assert os.path.normcase(report["sowkit_file"]).startswith(inside), report  # its own copy, not the repo's
assert report["operators"] == [True, True], report
assert report["relative"] == [True, True, True] and report["output"] and not report["warnings"], report
assert report["panels"] == ["Animation", "SoW Mod Kit"], report
assert report["unregistered"], report
print("addon: ok (registered in Blender)")
