"""Monstey Mesh Publisher, native-reference model workflow for Blender."""

from . import runtime

bl_info = {
    "name": "Monstey Mesh Publisher",
    "author": "Monstey",
    "version": (0, 2, 0),
    "blender": (5, 2, 0),
    "location": "View3D > Sidebar > Monstey, File > Export",
    "description": "Import a native reference and rig, align a custom model, add bone-driven cloth, and publish a validated SoW mesh and skeleton",
    "category": "Import-Export",
}


def register():
    from . import ui

    runtime.register()
    try:
        ui.register()
    except BaseException as error:
        for cleanup in (ui.unregister, runtime.unregister):
            try:
                cleanup()
            except BaseException as cleanup_error:
                error.add_note("Registration rollback: " + str(cleanup_error))
        raise


def unregister():
    from . import ui

    failures = []
    for cleanup in (ui.unregister, runtime.unregister):
        try:
            cleanup()
        except BaseException as error:
            failures.append(error)
    if failures:
        for error in failures[1:]:
            failures[0].add_note("Additional cleanup failure: " + str(error))
        raise failures[0]
