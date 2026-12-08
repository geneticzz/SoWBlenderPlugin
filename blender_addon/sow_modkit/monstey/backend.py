"""Load only bundled project code or an explicitly selected development engine."""

import importlib
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace

Monstey_DEVELOPMENT_ENGINE = None
Monstey_CACHE = {}


def Monstey_Load(context=None):
    package = __package__
    bundled = Path(__file__).resolve().parent / "engine/monstey_converter"
    if bundled.is_dir():
        name = package + ".engine.monstey_converter"
    else:
        location = Monstey_DEVELOPMENT_ENGINE
        if context is not None:
            entry = context.preferences.addons.get(package.split(".")[0])
            if entry and entry.preferences.engine_directory:
                import bpy

                location = bpy.path.abspath(entry.preferences.engine_directory)
        if not location:
            raise ValueError(
                "Bundled converter is missing. Install the complete add-on ZIP, or set an explicit development engine folder in Add-on Preferences."
            )
        directory = Path(location).expanduser().resolve()
        if directory.name != "monstey_converter":
            directory = directory / "monstey_converter"
        init = directory / "__init__.py"
        if not init.is_file() or not (directory / "converter.py").is_file():
            raise ValueError(
                "Development folder must contain the project monstey_converter package."
            )
        name = package + "._development_converter"
        old = sys.modules.get(name)
        if old is not None and Path(old.__file__).resolve() != init:
            raise ValueError(
                "The development engine changed. Restart Blender before loading a different engine folder."
            )
        if old is None:
            spec = importlib.util.spec_from_file_location(
                name, init, submodule_search_locations=[str(directory)]
            )
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            try:
                spec.loader.exec_module(module)
            except BaseException:
                sys.modules.pop(name, None)
                raise
    if name not in Monstey_CACHE:
        converter = importlib.import_module(name + ".converter")
        cli = importlib.import_module(name + ".cli")
        gltf = importlib.import_module(name + ".gltf")
        native = importlib.import_module(name + ".native_mesh")
        cloth = importlib.import_module(name + ".native_cloth")
        Monstey_CACHE[name] = SimpleNamespace(
            package=name,
            converter=converter,
            cli=cli,
            gltf=gltf,
            native=native,
            cloth=cloth,
        )
    return Monstey_CACHE[name]


def Monstey_LoadRig(backend):
    return importlib.import_module(backend.package + ".native_rig")
