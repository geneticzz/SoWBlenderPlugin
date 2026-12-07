"""Packs the Blender add-on with its own copy of sowkit.
usage: build_addon.py [output zip]  (default: build/sow_modkit_addon.zip next to this script)"""
import os
import sys
import zipfile

here = os.path.dirname(os.path.abspath(__file__))
out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "build", "sow_modkit_addon.zip")
os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for folder, prefix in ((os.path.join(here, "blender_addon", "sow_modkit"), "sow_modkit"),
                           (os.path.join(here, "sowkit"), "sow_modkit/sowkit")):
        for name in sorted(os.listdir(folder)):
            if name.endswith(".py"):
                z.write(os.path.join(folder, name), prefix + "/" + name)
    names = z.namelist()
print(os.path.abspath(out), len(names), "files")
