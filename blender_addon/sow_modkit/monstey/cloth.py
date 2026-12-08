"""Bone-driven cloth for a custom model: simulation mesh, driven bones, weights, SKEL.

The cloth is a Havok simulation stored in the native SKEL. Its particles come
from a low simulation mesh; it drives free skeleton bones (made inactive in the
SKEL), and the custom model is weighted on those bones. Every non-geometric
setting comes from a native bone cloth of the same SKEL. Nothing is installed
and no source file is overwritten.
"""

import hashlib
import json
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from . import backend, rig_display
from .publisher import Monstey_HK_PROPERTY, Monstey_Path, Monstey_PreserveSelection

Monstey_PIN_GROUP = "MNS_Pin"
Monstey_SIM_PROPERTY = "Monstey_cloth_sim"
Monstey_COLLECTION = "Monstey Cloth"
Monstey_CLOTH_WORDS = (
    "cloth",
    "cape",
    "cloak",
    "skirt",
    "loin",
    "belt",
    "tail",
    "robe",
    "scarf",
    "tabard",
    "coat",
    "hood",
    "flap",
)
Monstey_BONE_REACH = 0.25
Monstey_BLEND_LENGTH = 0.15
Monstey_MAX_DRIVEN = 32
Monstey_PRESETS = {
    "CAPE": dict(total_mass=7.0, damping=0.75, substeps=6, bend_stiffness=0.06),
    "SKIRT": dict(total_mass=15.0, damping=0.25, substeps=3, bend_stiffness=0.13),
    "LIGHT": dict(total_mass=3.0, damping=0.5, substeps=6, bend_stiffness=0.03),
    "HEAVY": dict(total_mass=15.0, damping=1.0, substeps=6, bend_stiffness=0.44),
}


def Monstey_Engine(context):
    engine = backend.Monstey_Load(context)
    if getattr(engine, "cloth", None) is None:
        raise ValueError("The bundled converter has no cloth module. Reinstall the complete add-on ZIP.")
    return engine


def Monstey_ApplyPreset(settings, context=None):
    values = Monstey_PRESETS.get(settings.cloth_preset)
    if values:
        settings.cloth_mass = values["total_mass"]
        settings.cloth_damping = values["damping"]
        settings.cloth_substeps = values["substeps"]
        settings.cloth_bend = values["bend_stiffness"]


def Monstey_Info(settings):
    try:
        value = json.loads(settings.cloth_info or "{}")
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        return {}


def Monstey_SkelBytes(settings):
    path = Monstey_Path(settings.skeleton_path, "Native SKEL")
    if not path.is_file():
        raise ValueError("Choose the extracted native .skel of the original model in Original.")
    return path, path.read_bytes()


def Monstey_Read(context, settings):
    engine = Monstey_Engine(context)
    path, raw = Monstey_SkelBytes(settings)
    info = engine.cloth.Monstey_InspectClothSkel(raw)
    info["path"] = str(path)
    settings.cloth_info = json.dumps(info, ensure_ascii=True, allow_nan=False)
    if settings.cloth_slot >= len(info["slots"]):
        settings.cloth_slot = -1
    if settings.cloth_template_slot >= len(info["slots"]):
        settings.cloth_template_slot = -1
    if info["default_template"] is None:
        message = "This SKEL has no native bone cloth to use as template. Choose another SKEL of the same skeleton."
    else:
        message = (
            "Read "
            + str(len(info["slots"]))
            + " cloths. Template: "
            + info["slots"][info["default_template"]]["name"]
            + "."
        )
    return dict(info, operation="read_cloths", message=message)


def Monstey_Slots(settings):
    """(replaced slot, template slot) with the defaults of the last SKEL reading."""
    info = Monstey_Info(settings)
    if not info.get("slots"):
        raise ValueError("Read the cloths of the native SKEL first.")
    slot = settings.cloth_slot if settings.cloth_slot >= 0 else info["default_replace"]
    template = (
        settings.cloth_template_slot
        if settings.cloth_template_slot >= 0
        else info["default_template"]
    )
    if template is None:
        raise ValueError("This SKEL has no native bone cloth to use as template.")
    return info, slot, template


def Monstey_Rig(settings):
    rig = settings.native_rig
    if rig is None or rig.type != "ARMATURE":
        raise ValueError("Import the original model and its SKEL first.")
    return rig


def Monstey_HK(bone):
    value = bone.get(Monstey_HK_PROPERTY)
    if value is None:
        raise ValueError("Bone " + bone.name + " has no native HK index.")
    return int(value)


def Monstey_NativeName(bone):
    return str(bone.get("Monstey_native_name", bone.name))


def Monstey_RigLocal(rig, obj):
    """4x4 numpy matrix from the object's local space to the rig's local space."""
    return np.array(rig.matrix_world.inverted() @ obj.matrix_world, dtype=float)


def Monstey_Points(matrix, coords):
    coords = np.asarray(coords, float).reshape(-1, 3)
    return coords @ matrix[:3, :3].T + matrix[:3, 3]


def Monstey_ToNative(points):
    """Blender rig-local metres (Z up) to native model-space metres (Y up)."""
    p = np.asarray(points, float)
    return np.stack([p[:, 0], p[:, 2], -p[:, 1]], axis=1)


def Monstey_Coordinates(mesh):
    values = np.empty(len(mesh.vertices) * 3, dtype=np.float64)
    mesh.vertices.foreach_get("co", values)
    return values.reshape(-1, 3)


def Monstey_Collection(context):
    collection = bpy.data.collections.get(Monstey_COLLECTION)
    if collection is None:
        collection = bpy.data.collections.new(Monstey_COLLECTION)
        context.scene.collection.children.link(collection)
    elif context.scene.collection.children.get(collection.name) is None:
        context.scene.collection.children.link(collection)
    return collection


def Monstey_CleanBmesh(bm):
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.001)
    bmesh.ops.dissolve_degenerate(bm, dist=1e-5, edges=bm.edges)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")


def Monstey_PinTop(sim, band=0.03):
    """Pin the top band of the simulation mesh (world Z), replacing MNS_Pin."""
    world = Monstey_Points(np.array(sim.matrix_world, dtype=float), Monstey_Coordinates(sim.data))
    if not len(world):
        raise ValueError("The simulation mesh is empty.")
    top = float(world[:, 2].max())
    chosen = [i for i, p in enumerate(world) if p[2] >= top - band]
    group = sim.vertex_groups.get(Monstey_PIN_GROUP) or sim.vertex_groups.new(name=Monstey_PIN_GROUP)
    group.remove(list(range(len(world))))
    group.add(chosen, 1.0, "REPLACE")
    return chosen


def Monstey_MakeSim(context, settings):
    source = settings.custom_object
    if source is None or source.type != "MESH":
        raise ValueError("Choose the custom mesh whose cloth part becomes the simulation mesh.")
    if source.get("Monstey_native_reference") or source.get(Monstey_SIM_PROPERTY):
        raise ValueError("Choose a custom model mesh, not an original or a simulation mesh.")
    if source.mode != "OBJECT":
        raise ValueError("Switch the custom mesh to Object Mode first.")
    target = int(settings.cloth_target_particles)
    mesh = source.data.copy()
    mesh.name = source.name + " cloth sim"
    made = [mesh]
    try:
        mesh.transform(source.matrix_world)
        bm = bmesh.new()
        try:
            bm.from_mesh(mesh)
            Monstey_CleanBmesh(bm)
            bm.to_mesh(mesh)
        finally:
            bm.free()
        obj = bpy.data.objects.new(source.name + " cloth sim", mesh)
        Monstey_Collection(context).objects.link(obj)
        made.append(obj)
        if len(mesh.vertices) > target:
            modifier = obj.modifiers.new("Monstey particle budget", "DECIMATE")
            modifier.decimate_type = "COLLAPSE"
            modifier.ratio = max(0.0001, target / len(mesh.vertices))
            modifier.use_collapse_triangulate = True
            context.view_layer.update()
            evaluated = obj.evaluated_get(context.evaluated_depsgraph_get())
            reduced = bpy.data.meshes.new_from_object(evaluated)
            made.append(reduced)
            obj.modifiers.remove(modifier)
            obj.data = reduced
            bpy.data.meshes.remove(mesh)
            made.remove(mesh)
            mesh = reduced
            mesh.name = source.name + " cloth sim"
            bm = bmesh.new()
            try:
                bm.from_mesh(mesh)
                Monstey_CleanBmesh(bm)
                bm.to_mesh(mesh)
            finally:
                bm.free()
        mesh.materials.clear()
        obj.vertex_groups.clear()
        pins = Monstey_PinTop(obj)
        obj[Monstey_SIM_PROPERTY] = True
        obj["Monstey_role"] = "cloth_sim"
        obj.display_type = "WIRE"
        obj.show_in_front = True
        obj.color = (1.0, 0.55, 0.1, 1.0)
        settings.cloth_sim_object = obj
        components = Monstey_Components(mesh)
        warnings = []
        if components > 1:
            warnings.append(
                str(components)
                + " separate surfaces. A cloth should be one surface; each piece needs its own pins."
            )
        if len(mesh.vertices) > target * 1.25:
            warnings.append("The budget could not be reached; the mesh keeps more particles.")
        return dict(
            operation="make_cloth_simulation_mesh",
            object=obj.name,
            source=source.name,
            particles=len(mesh.vertices),
            triangles=len(mesh.polygons),
            pinned=len(pins),
            surfaces=components,
            warnings=warnings,
            message="Simulation mesh: "
            + str(len(mesh.vertices))
            + " particles, "
            + str(len(pins))
            + " pinned along the top. Paint MNS_Pin to adjust.",
        )
    except BaseException:
        for item in reversed(made):
            if isinstance(item, bpy.types.Object):
                bpy.data.objects.remove(item, do_unlink=True)
            elif item.users == 0:
                bpy.data.meshes.remove(item)
        raise


def Monstey_Components(mesh):
    parent = list(range(len(mesh.vertices)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for edge in mesh.edges:
        a, b = find(edge.vertices[0]), find(edge.vertices[1])
        if a != b:
            parent[a] = b
    return len({find(i) for i in range(len(mesh.vertices))})


def Monstey_SimData(settings):
    """Simulation particles in rig-local Blender space, triangles and pins."""
    sim = settings.cloth_sim_object
    if sim is None or sim.type != "MESH":
        raise ValueError("Create or choose the cloth simulation mesh first.")
    if sim.mode != "OBJECT":
        raise ValueError("Switch the simulation mesh to Object Mode first.")
    rig = Monstey_Rig(settings)
    mesh = sim.data
    mesh.calc_loop_triangles()
    local = Monstey_Points(Monstey_RigLocal(rig, sim), Monstey_Coordinates(mesh))
    triangles = np.array([tuple(t.vertices) for t in mesh.loop_triangles], dtype=np.int64).reshape(-1, 3)
    if not len(triangles):
        raise ValueError("The simulation mesh has no faces.")
    used = np.zeros(len(local), bool)
    used[triangles.reshape(-1)] = True
    if not used.all():
        raise ValueError(
            str(int((~used).sum())) + " simulation vertices belong to no face. Delete loose vertices."
        )
    group = sim.vertex_groups.get(Monstey_PIN_GROUP)
    if group is None:
        raise ValueError("Pin the simulation mesh first (vertex group MNS_Pin).")
    pins = [
        v.index
        for v in mesh.vertices
        for g in v.groups
        if g.group == group.index and g.weight >= 0.5
    ]
    if not pins:
        raise ValueError("No vertex is pinned. Assign the top of the cloth to MNS_Pin.")
    if len(pins) == len(local):
        raise ValueError("Every vertex is pinned; leave the hanging part free.")
    return sim, local, triangles, sorted(set(pins))


def Monstey_DrivenBones(settings):
    rig = Monstey_Rig(settings)
    by_hk = {Monstey_HK(bone): bone for bone in rig.data.bones}
    driven = []
    for part in (settings.cloth_bones or "").split(","):
        part = part.strip()
        if not part:
            continue
        hk = int(part)
        if hk not in by_hk:
            raise ValueError("A driven bone is absent from the native rig. Suggest bones again.")
        driven.append(hk)
    if not driven:
        raise ValueError("Choose the bones the cloth will drive (Suggest cloth bones).")
    return rig, by_hk, driven


def Monstey_KeptBoneLists(info, slot):
    return {
        name
        for s in info.get("slots", [])
        if s["index"] != slot
        for name in s.get("bonelist", [])
    }


def Monstey_Suggest(context, settings):
    rig = Monstey_Rig(settings)
    info, slot, _ = Monstey_Slots(settings)
    sim, local, triangles, _ = Monstey_SimData(settings)
    roles = rig_display.Monstey_Roles(rig)
    kept = Monstey_KeptBoneLists(info, slot)
    native_lists = {name for s in info["slots"] for name in s.get("bonelist", [])}
    names = {bone.name: Monstey_NativeName(bone) for bone in rig.data.bones}
    counts = {}
    for name in names.values():
        counts[name] = counts.get(name, 0) + 1
    candidates = {
        bone.name
        for bone in rig.data.bones
        if roles.get(bone.name) == "HELPER"
        and names[bone.name] not in kept
        and counts[names[bone.name]] == 1
        and (
            names[bone.name] in native_lists
            or any(word in names[bone.name].lower() for word in Monstey_CLOTH_WORDS)
        )
    }
    changed = True
    while changed:
        changed = False
        for name in list(candidates):
            bone = rig.data.bones[name]
            if any(child.name not in candidates for child in bone.children_recursive):
                candidates.discard(name)
                changed = True
    tree = BVHTree.FromPolygons(
        [Vector(p) for p in local], [tuple(int(i) for i in t) for t in triangles], all_triangles=True
    )
    scored = []
    for name in candidates:
        bone = rig.data.bones[name]
        _, _, _, distance = tree.find_nearest(Vector(bone.head_local))
        if distance is not None and distance <= Monstey_BONE_REACH:
            scored.append((distance, name))
    scored.sort()
    scored = scored[:Monstey_MAX_DRIVEN]
    if not scored:
        raise ValueError(
            "No free cloth bone lies within 25 cm of the simulation mesh. Select bones in Pose Mode and use Use selected bones."
        )
    settings.cloth_bones = ",".join(str(Monstey_HK(rig.data.bones[name])) for _, name in scored)
    Monstey_SelectBones(rig, {name for _, name in scored})
    return dict(
        operation="suggest_cloth_bones",
        bones=[dict(name=names[name], distance_m=round(d, 4)) for d, name in scored],
        excluded_driven_by_kept_cloths=sorted(kept),
        message="Suggested " + str(len(scored)) + " cloth bones near the simulation mesh.",
    )


def Monstey_BoneSelected(rig, bone):
    pose = rig.pose.bones.get(bone.name) if rig.pose else None
    if pose is not None and hasattr(pose, "select"):
        return bool(pose.select)
    return bool(getattr(bone, "select", False))


def Monstey_SelectBones(rig, names):
    for bone in rig.data.bones:
        pose = rig.pose.bones.get(bone.name) if rig.pose else None
        if pose is not None and hasattr(pose, "select"):
            pose.select = bone.name in names
        elif hasattr(bone, "select"):
            bone.select = bone.name in names


def Monstey_UseSelected(context, settings):
    rig = Monstey_Rig(settings)
    selected = [bone for bone in rig.data.bones if Monstey_BoneSelected(rig, bone)]
    if not selected:
        raise ValueError("Select the bones to drive on the native rig (Pose Mode), then try again.")
    names = [Monstey_NativeName(b) for b in rig.data.bones]
    for bone in selected:
        if names.count(Monstey_NativeName(bone)) != 1:
            raise ValueError("Bone " + bone.name + " has a duplicated native name and cannot be driven.")
    chosen = {bone.name for bone in selected}
    for bone in selected:
        for child in bone.children_recursive:
            if child.name not in chosen:
                raise ValueError(
                    "Bone " + bone.name + " has the animated child " + child.name + "; select the whole chain."
                )
    settings.cloth_bones = ",".join(str(Monstey_HK(bone)) for bone in selected)
    return dict(
        operation="use_selected_cloth_bones",
        bones=[Monstey_NativeName(b) for b in selected],
        message="The cloth will drive " + str(len(selected)) + " selected bones.",
    )


def Monstey_DonorWeights(settings, rig, points_local, excluded):
    """Body weights at rig-local points from the native donor surface, excluding the
    given bones (their weight moves to their nearest non-excluded ancestor)."""
    donor = settings.native_donor
    if donor is None or donor.type != "MESH" or not donor.get("Monstey_native_reference"):
        raise ValueError("Choose an imported original mesh as the weight donor (Align step).")
    donor.data.calc_loop_triangles()
    positions = Monstey_Points(Monstey_RigLocal(rig, donor), Monstey_Coordinates(donor.data))
    faces = [tuple(t.vertices) for t in donor.data.loop_triangles]
    if not faces:
        raise ValueError("The weight donor has no triangles.")
    bones = rig.data.bones
    group_bone = {g.index: bones.get(g.name) for g in donor.vertex_groups if bones.get(g.name)}

    def substitute(bone):
        steps = 0
        while bone is not None and bone.name in excluded and steps < 256:
            bone = bone.parent
            steps += 1
        return bone

    source = []
    for vertex in donor.data.vertices:
        record = {}
        for g in vertex.groups:
            bone = group_bone.get(g.group)
            if bone is None or g.weight <= 1e-8:
                continue
            bone = substitute(bone)
            if bone is not None:
                record[bone.name] = record.get(bone.name, 0.0) + g.weight
        source.append(record)
    tree = BVHTree.FromPolygons([Vector(p) for p in positions], faces, all_triangles=True)
    from .binding import Monstey_Barycentric

    out = []
    for point in points_local:
        closest, _, index, _ = tree.find_nearest(Vector(point))
        if index is None:
            raise ValueError("No donor surface found near the cloth.")
        face = faces[index]
        factors = Monstey_Barycentric(closest, *(Vector(positions[i]) for i in face))
        weights = {}
        for factor, vertex in zip(factors, face):
            for name, weight in source[vertex].items():
                weights[name] = weights.get(name, 0.0) + factor * weight
        chosen = sorted(
            ((n, w) for n, w in weights.items() if w > 1e-6), key=lambda z: (-z[1], z[0])
        )[:4]
        total = sum(w for _, w in chosen)
        if total <= 0:
            raise ValueError("The donor surface near the cloth has no body weights.")
        out.append({n: w / total for n, w in chosen})
    return out


def Monstey_ExcludedBones(rig, info, slot, driven):
    """Bones whose body weight moves to an ancestor for the cloth: the driven bones,
    bones of kept native cloths, and on a human rig the arms below the shoulders
    (a cape or skirt follows the shoulders and torso, not the arm swing)."""
    kept = Monstey_KeptBoneLists(info, slot)
    excluded = {bone.name for bone in rig.data.bones if Monstey_HK(bone) in set(driven)}
    excluded |= {bone.name for bone in rig.data.bones if Monstey_NativeName(bone) in kept}
    names = {Monstey_NativeName(bone): bone for bone in rig.data.bones}
    if {"Pelvis", "Torso", "L_Armu", "R_Armu"}.issubset(names):
        for shoulder in ("L_Shoulder", "R_Shoulder"):
            if shoulder in names:
                excluded |= {child.name for child in names[shoulder].children_recursive}
    return excluded


def Monstey_Request(context, settings):
    engine = Monstey_Engine(context)
    _, raw = Monstey_SkelBytes(settings)
    info, slot, template = Monstey_Slots(settings)
    rig, by_hk, driven = Monstey_DrivenBones(settings)
    sim, local, triangles, pins = Monstey_SimData(settings)
    excluded = Monstey_ExcludedBones(rig, info, slot, driven)
    body = Monstey_DonorWeights(settings, rig, local, excluded)
    hk_of = {bone.name: Monstey_HK(bone) for bone in rig.data.bones}
    skin = [[(hk_of[name], weight) for name, weight in record.items()] for record in body]
    extra = []
    if settings.cloth_collision_skel:
        path = Monstey_Path(settings.cloth_collision_skel, "Collision SKEL")
        if not path.is_file():
            raise ValueError("The extra collision SKEL does not exist.")
        extra.append(path.read_bytes())
    request = dict(
        skel=raw,
        x=Monstey_ToNative(local),
        tri=triangles,
        pins=pins,
        skin=skin,
        driven=driven,
        settings=dict(
            total_mass=float(settings.cloth_mass),
            damping=float(settings.cloth_damping),
            substeps=int(settings.cloth_substeps),
            bend_stiffness=float(settings.cloth_bend),
            bend=bool(settings.cloth_use_bend),
        ),
        slot=slot,
        template_slot=template,
        collision_skels=extra,
    )
    return engine, request, sim


def Monstey_Build(context, settings):
    engine, request, sim = Monstey_Request(context, settings)
    out, report = engine.cloth.Monstey_BuildClothSkel(**request)
    report["simulation_object"] = sim.name
    return engine, out, report


def Monstey_Validate(context, settings):
    _, out, report = Monstey_Build(context, settings)
    report["operation"] = "validate_cloth"
    report["files_written"] = False
    report["message"] = (
        "Cloth valid: "
        + str(report["generation"]["particles"])
        + " particles drive "
        + str(len(report["generation"]["driven_bones"]))
        + " bones; "
        + str(len(report["collidables_kept"]))
        + " collision capsules. Nothing written."
    )
    return report


def Monstey_Export(context, settings, output):
    engine, out, report = Monstey_Build(context, settings)
    path = Path(bpy.path.abspath(output)).expanduser().resolve()
    if path.suffix.lower() != ".skel":
        raise ValueError("Choose a .skel output filename.")
    source = Monstey_Path(settings.skeleton_path, "Native SKEL")
    report_path = path.with_name(path.name + ".report.json")
    if path == source or report_path == source:
        raise ValueError("The output cannot replace the source SKEL.")
    if path.exists() or report_path.exists():
        raise ValueError("Output or report already exists. Choose a new filename.")
    report.update(
        operation="export_cloth_skel",
        output=str(path),
        report=str(report_path),
        files_written=True,
        message="Cloth SKEL written: "
        + path.name
        + ". Export the model weights through the native mesh export.",
    )
    data = (json.dumps(report, indent=2, ensure_ascii=True, allow_nan=False) + "\n").encode()
    engine.converter.Monstey_AtomicFiles([(report_path, data), (path, out)])
    return report


def Monstey_WeightModel(context, settings):
    """Pinned region follows the body, the hanging region follows the driven bones."""
    engine = Monstey_Engine(context)
    info, slot, _ = Monstey_Slots(settings)
    rig, by_hk, driven = Monstey_DrivenBones(settings)
    sim, local, triangles, pins = Monstey_SimData(settings)
    targets = Monstey_Targets(context, settings)
    excluded = Monstey_ExcludedBones(rig, info, slot, driven)
    geodesic, _ = engine.cloth.Monstey_Geodesic(Monstey_ToNative(local), triangles, pins)
    if not np.isfinite(geodesic).all():
        raise ValueError("Part of the simulation mesh is not connected to a pinned vertex.")
    freedom = np.clip(geodesic / Monstey_BLEND_LENGTH, 0.0, 1.0)
    freedom = freedom * freedom * (3.0 - 2.0 * freedom)
    centres = local[triangles].mean(axis=1)
    anchors, anchor_names = [], []
    for hk in driven:
        bone = by_hk[hk]
        d = np.linalg.norm(centres - np.array(bone.head_local), axis=1)
        nearest = np.argsort(d)[:3]
        weight = 1.0 / np.maximum(d[nearest], 1e-4)
        weight /= weight.sum()
        anchors.append((centres[nearest] * weight[:, None]).sum(axis=0))
        anchor_names.append(bone.name)
    anchors = np.array(anchors)
    sim_tree = BVHTree.FromPolygons(
        [Vector(p) for p in local], [tuple(int(i) for i in t) for t in triangles], all_triangles=True
    )
    from .binding import Monstey_Barycentric, Monstey_Bind

    planned, farthest = [], 0.0
    for obj in targets:
        points = Monstey_Points(Monstey_RigLocal(rig, obj), Monstey_Coordinates(obj.data))
        body = Monstey_DonorWeights(settings, rig, points, excluded)
        records = []
        for point, body_weights in zip(points, body):
            closest, _, index, _ = sim_tree.find_nearest(Vector(point))
            face = triangles[index]
            factors = Monstey_Barycentric(closest, *(Vector(local[i]) for i in face))
            f = float(sum(k * freedom[i] for k, i in zip(factors, face)))
            d = np.linalg.norm(anchors - point, axis=1)
            nearest = np.argsort(d)[: min(3, len(anchors))]
            farthest = max(farthest, float(d[nearest[0]]))
            shepard = 1.0 / np.maximum(d[nearest], 1e-3) ** 2
            shepard /= shepard.sum()
            weights = {name: (1.0 - f) * w for name, w in body_weights.items()}
            for k, s in zip(nearest, shepard):
                weights[anchor_names[k]] = weights.get(anchor_names[k], 0.0) + f * float(s)
            chosen = sorted(
                ((n, w) for n, w in weights.items() if w > 1e-4), key=lambda z: (-z[1], z[0])
            )[:4]
            total = sum(w for _, w in chosen)
            records.append([(n, w / total) for n, w in chosen])
        planned.append((obj, records))
    names = set(rig.data.bones.keys())
    for obj, records in planned:
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        everyone = list(range(len(obj.data.vertices)))
        for name in names:
            group = obj.vertex_groups.get(name)
            if group:
                group.remove(everyone)
        for vertex, record in enumerate(records):
            for name, weight in record:
                group = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
                group.add([vertex], weight, "REPLACE")
    with Monstey_PreserveSelection(context):
        for obj in context.view_layer.objects:
            obj.select_set(False)
        for obj, _ in planned:
            obj.select_set(True)
        context.view_layer.objects.active = planned[0][0]
        Monstey_Bind(context, settings)
    warnings = []
    if farthest > 0.25:
        warnings.append(
            "Some vertices are %.2f m from the nearest driven bone anchor; that part moves as a block." % farthest
        )
    return dict(
        operation="weight_model_to_cloth",
        objects=[obj.name for obj, _ in planned],
        driven_bones=[Monstey_NativeName(by_hk[hk]) for hk in driven],
        blend_length_m=Monstey_BLEND_LENGTH,
        farthest_anchor_m=round(farthest, 4),
        warnings=warnings,
        message="Weighted "
        + str(sum(len(r) for _, r in planned))
        + " vertices: pinned top on the body, hanging part on "
        + str(len(driven))
        + " cloth bones.",
    )


def Monstey_Targets(context, settings):
    """Custom model meshes: the chosen one and its imported collection."""
    collection = settings.custom_collection
    objects = list(collection.all_objects) if collection else []
    if settings.custom_object and settings.custom_object not in objects:
        objects = [settings.custom_object]
    targets = [
        obj
        for obj in objects
        if obj.type == "MESH"
        and not obj.get("Monstey_native_reference")
        and not obj.get(Monstey_SIM_PROPERTY)
        and context.view_layer.objects.get(obj.name) is obj
    ]
    if not targets:
        raise ValueError("Import a custom model first.")
    for obj in targets:
        if obj.mode != "OBJECT":
            raise ValueError("Switch the custom mesh to Object Mode first.")
    return targets
