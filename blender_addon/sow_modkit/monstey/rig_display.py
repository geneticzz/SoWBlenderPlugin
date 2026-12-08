"""Readable native rig controls without changing bind matrices or skin indices.

Native joint coordinate axes need not point at the next joint. Custom pose-bone
shapes connect actual rest pivots while the original armature remains intact.
"""

from __future__ import annotations

import bpy
from mathutils import Vector

Monstey_BODY = {
    "Pelvis",
    "Torso_Base",
    "Torso",
    "Upper_Torso",
    "Spine4_joint",
    "Neck",
    "Head",
}
Monstey_BODY.update(
    side + "_" + part
    for side in ("L", "R")
    for part in ("Shoulder", "Armu", "Arml", "Hand", "Legu", "Legl", "Foot", "Toe")
)
Monstey_FINGERS = {
    f"{side}_{finger}{joint}"
    for side in ("L", "R")
    for finger in ("Thumb", "Index", "Middle", "Ring", "Pinky")
    for joint in (1, 2, 3)
}


def Monstey_Name(bone):
    return str(bone.get("Monstey_native_name", bone.name))


def Monstey_Roles(rig):
    names = {Monstey_Name(bone) for bone in rig.data.bones}
    human = {"Pelvis", "Torso", "L_Armu", "R_Armu", "L_Legu", "R_Legu"}.issubset(names)
    weighted = set(rig.get("Monstey_weighted_hk", []))
    generic = {
        bone.name
        for bone in rig.data.bones
        if bone.get("Monstey_native_hk_index") in weighted
    }
    for name in list(generic):
        parent = rig.data.bones[name].parent
        while parent:
            generic.add(parent.name)
            parent = parent.parent
    roles = {}
    for bone in rig.data.bones:
        name = Monstey_Name(bone)
        if human:
            role = (
                "FINGERS"
                if name in Monstey_FINGERS
                else "BODY"
                if name in Monstey_BODY
                else "HELPER"
            )
        else:
            role = "BODY" if not generic or bone.name in generic else "HELPER"
        roles[bone.name] = role
    return roles


def Monstey_Endpoints(bone, roles):
    """Return bone-local display endpoints using actual child joint origins."""
    inverse = bone.matrix_local.inverted()
    targets = [
        child.head_local.copy()
        for child in bone.children
        if roles[child.name] != "HELPER"
    ]
    targets = [p for p in targets if (p - bone.head_local).length > 1e-5]
    if not targets and bone.parent and roles[bone.name] != "HELPER":
        direction = bone.head_local - bone.parent.head_local
        if direction.length > 1e-5:
            length = min(0.045, direction.length * 0.55)
            targets = [bone.head_local + direction.normalized() * length]
    return [tuple(inverse @ target) for target in targets]


def Monstey_WidgetGeometry(endpoints):
    vertices, edges = [], []
    for endpoint in endpoints:
        target = Vector(endpoint)
        length = target.length
        if length <= 1e-5:
            continue
        direction = target / length
        axis = Vector((1, 0, 0)) if abs(direction.x) < 0.85 else Vector((0, 0, 1))
        u = direction.cross(axis).normalized() * min(0.012, length * 0.08)
        v = direction.cross(u).normalized() * u.length
        center = target * 0.22
        offset = len(vertices)
        vertices.extend(
            [
                tuple(Vector()),
                tuple(center + u),
                tuple(center + v),
                tuple(center - u),
                tuple(center - v),
                tuple(target),
            ]
        )
        edges.extend(
            (offset + a, offset + b)
            for a, b in (
                (0, 1),
                (0, 2),
                (0, 3),
                (0, 4),
                (1, 2),
                (2, 3),
                (3, 4),
                (4, 1),
                (1, 5),
                (2, 5),
                (3, 5),
                (4, 5),
            )
        )
    if not vertices:
        radius = 0.008
        vertices = [
            (radius, 0, 0),
            (-radius, 0, 0),
            (0, radius, 0),
            (0, -radius, 0),
            (0, 0, radius),
            (0, 0, -radius),
        ]
        edges = [
            (a, b)
            for a, b in (
                (0, 2),
                (2, 1),
                (1, 3),
                (3, 0),
                (0, 4),
                (1, 4),
                (2, 4),
                (3, 4),
                (0, 5),
                (1, 5),
                (2, 5),
                (3, 5),
            )
        ]
    return vertices, edges


def Monstey_Apply(rig, mode="ANATOMICAL", show_helpers=False):
    if rig is None or rig.type != "ARMATURE":
        return {"mode": mode, "visible": 0, "helpers": 0}
    if mode not in {"ANATOMICAL", "NATIVE_AXES"}:
        raise ValueError("Unknown native rig display mode")
    roles = Monstey_Roles(rig)
    collection_name = rig.get("Monstey_widget_collection", "")
    collection = bpy.data.collections.get(collection_name)
    created_collection = False
    created = []
    snapshots = [
        (
            bone,
            bone.hide,
            rig.pose.bones[bone.name].custom_shape,
            rig.pose.bones[bone.name].use_custom_shape_bone_size,
        )
        for bone in rig.data.bones
    ]
    try:
        if mode == "ANATOMICAL" and collection is None:
            collection = bpy.data.collections.new("Monstey Rig Widgets")
            bpy.context.scene.collection.children.link(collection)
            collection.hide_render = True
            collection.hide_viewport = True
            rig["Monstey_widget_collection"] = collection.name
            created_collection = True
        for bone in rig.data.bones:
            pose = rig.pose.bones[bone.name]
            role = roles[bone.name]
            bone.hide = role == "HELPER" and not show_helpers
            if mode == "NATIVE_AXES":
                pose.custom_shape = None
                continue
            shape = bpy.data.objects.get(str(bone.get("Monstey_widget_object", "")))
            if shape is None:
                ends = [] if role == "HELPER" else Monstey_Endpoints(bone, roles)
                vertices, edges = Monstey_WidgetGeometry(ends)
                mesh = bpy.data.meshes.new("Monstey joint display")
                shape = bpy.data.objects.new("MNS widget " + bone.name, mesh)
                created.append((bone, shape, mesh))
                collection.objects.link(shape)
                mesh.from_pydata(vertices, edges, [])
                mesh.update()
                shape.hide_render = True
                shape.hide_select = True
                shape["Monstey_rig_widget"] = True
                bone["Monstey_widget_object"] = shape.name
            pose.custom_shape = shape
            pose.use_custom_shape_bone_size = False
        rig.show_in_front = True
        return {
            "mode": mode,
            "visible": sum(not bone.hide for bone in rig.data.bones),
            "helpers": sum(role == "HELPER" for role in roles.values()),
            "fingers": sum(role == "FINGERS" for role in roles.values()),
            "native_bind_matrices_changed": False,
        }
    except BaseException:
        for bone, hidden, shape, scaled in snapshots:
            bone.hide = hidden
            pose = rig.pose.bones[bone.name]
            pose.custom_shape = shape
            pose.use_custom_shape_bone_size = scaled
        for bone, shape, mesh in reversed(created):
            if "Monstey_widget_object" in bone:
                del bone["Monstey_widget_object"]
            bpy.data.objects.remove(shape, do_unlink=True)
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        if created_collection:
            bpy.data.collections.remove(collection)
            if "Monstey_widget_collection" in rig:
                del rig["Monstey_widget_collection"]
        raise


def Monstey_Update(settings, context):
    Monstey_Apply(settings.native_rig, settings.rig_display, settings.show_rig_helpers)
    if context.screen:
        for area in context.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()
