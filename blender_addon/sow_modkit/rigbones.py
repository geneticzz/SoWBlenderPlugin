"""Which bone of a Blender rig is which bone of a game skeleton.

Bones named like the skeleton's match by name. A rig made by Models > Open
model keeps Monstey's names (Bone_HK_012: renamed bones would make Monstey
rebuild the model on export), so its bones are matched through the model
file: each bone record there carries the game's hash of the bone's name.
"""
import importlib
import importlib.util
import os
import sys

from sowkit import anix

_ENGINE = __package__ + "._kit_monstey_engine"


def _native_rig():
    """The bundled Monstey converter's rig reader, loaded apart from the add-on's own (or a standalone's)."""
    if _ENGINE not in sys.modules:
        folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "monstey", "engine", "monstey_converter")
        spec = importlib.util.spec_from_file_location(_ENGINE, os.path.join(folder, "__init__.py"),
                                                      submodule_search_locations=[folder])
        module = importlib.util.module_from_spec(spec)
        sys.modules[_ENGINE] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(_ENGINE, None)
            raise
    return importlib.import_module(_ENGINE + ".native_rig")


def game_names(armature, skeleton):
    """{skeleton bone name: the rig's bone name} for every bone of the rig that is a bone of the skeleton."""
    names = {bone.name for bone in skeleton.bones}
    found = {bone.name: bone.name for bone in armature.data.bones if bone.name in names}
    model = armature.get("Monstey_native_template", "")
    if len(found) < len(armature.data.bones) and model and os.path.isfile(model):
        by_hash = {anix.name_hash(name): name for name in names}
        ids = {row["source_index"]: row["bone_id"] for row in _native_rig().Monstey_ReadRig(model)["bones"]}
        for bone in armature.data.bones:
            name = by_hash.get(ids.get(bone.get("Monstey_native_source_index")))
            if name is not None and name not in found:
                found[name] = bone.name
    if not found:
        raise ValueError("no bone of the rig is a bone of this skeleton: open a body model of that skeleton "
                         "(Models > Open model), or name the rig's bones like the skeleton's")
    return found
