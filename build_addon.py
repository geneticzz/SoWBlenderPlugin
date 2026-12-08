"""Packs the Blender add-on (with the bundled Monstey Mesh Publisher in sow_modkit/monstey) and its own
copy of sowkit.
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
        for directory, subfolders, names in os.walk(folder):
            subfolders[:] = sorted(d for d in subfolders if d != "__pycache__")
            for name in sorted(names):
                if name.endswith(".pyc"):
                    continue
                path = os.path.join(directory, name)
                z.write(path, prefix + "/" + os.path.relpath(path, folder).replace(os.sep, "/"))
    names = z.namelist()
print(os.path.abspath(out), len(names), "files")
