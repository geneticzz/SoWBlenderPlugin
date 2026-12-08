"""Explicit rig attachment and geometric weight transfer, never auto proportions."""

import math
from mathutils.bvhtree import BVHTree


def Monstey_Targets(context, settings):
    rig = settings.native_rig
    if rig is None or rig.type != "ARMATURE":
        raise ValueError("Import or choose a native armature first.")
    targets = [
        o
        for o in context.selected_objects
        if o.type == "MESH"
        and o != settings.native_donor
        and not o.get("Monstey_cloth_sim")
    ]
    if not targets and settings.custom_object:
        targets = [settings.custom_object]
    if not targets:
        raise ValueError("Select the custom mesh to bind or transfer weights.")
    if any(o.get("Monstey_native_reference") for o in targets):
        raise ValueError("Choose custom meshes rather than the original reference.")
    for obj in targets:
        if obj.mode != "OBJECT":
            raise ValueError(
                "Switch the custom mesh to Object Mode before editing its binding."
            )
        modifiers = [m for m in obj.modifiers if m.type == "ARMATURE"]
        if any(m.object not in (None, rig) for m in modifiers):
            raise ValueError(
                "Custom mesh has another armature. Remove that binding explicitly before attaching the native rig."
            )
    return rig, targets


def Monstey_WeightCoverage(context, meshes, rig=None, evaluated=False):
    """Count real positive deform-bone weights before the glTF exporter.

    Unrelated vertex groups do not count as skin weights. Evaluated data includes
    generated vertices when modifiers are enabled, without applying scene edits.
    """
    reports = []
    graph = context.evaluated_depsgraph_get() if evaluated else None
    for obj in meshes:
        armature = rig or obj.find_armature()
        all_names = (
            set(armature.data.bones.keys())
            if armature and armature.type == "ARMATURE"
            else set()
        )
        names = (
            {bone.name for bone in armature.data.bones if bone.use_deform}
            if armature and armature.type == "ARMATURE"
            else set()
        )
        groups = {group.index: group.name for group in obj.vertex_groups}
        native_groups = {index for index, name in groups.items() if name in names}
        disabled_groups = {
            index for index, name in groups.items() if name in all_names - names
        }
        owner = obj.evaluated_get(graph) if evaluated else None
        data = (
            owner.to_mesh(preserve_all_data_layers=True, depsgraph=graph)
            if owner
            else obj.data
        )
        weighted = 0
        missing = []
        ignored = set()
        disabled_names = set()
        disabled_vertices = 0
        disabled_influences = 0
        disabled_indices = []
        try:
            for vertex in data.vertices:
                total = 0.0
                uses_disabled = False
                for entry in vertex.groups:
                    if not math.isfinite(entry.weight):
                        raise ValueError(
                            "Non-finite vertex weight on "
                            + obj.name
                            + ", vertex "
                            + str(vertex.index)
                        )
                    if entry.weight <= 0.0:
                        continue
                    if entry.group in native_groups:
                        total += entry.weight
                    elif entry.group in disabled_groups:
                        uses_disabled = True
                        disabled_influences += 1
                        disabled_names.add(groups[entry.group])
                    else:
                        ignored.add(groups.get(entry.group, "<unknown group>"))
                if uses_disabled:
                    disabled_vertices += 1
                    if len(disabled_indices) < 16:
                        disabled_indices.append(vertex.index)
                if total > 0.0:
                    weighted += 1
                elif len(missing) < 16:
                    missing.append(vertex.index)
            count = len(data.vertices)
            reports.append(
                dict(
                    object=obj.name,
                    vertices=count,
                    weighted_vertices=weighted,
                    unweighted_vertices=count - weighted,
                    first_unweighted_indices=missing,
                    ignored_non_deform_groups=sorted(ignored),
                    non_deforming_bones=sorted(disabled_names),
                    non_deforming_bone_vertices=disabled_vertices,
                    non_deforming_bone_influences=disabled_influences,
                    first_non_deforming_bone_indices=disabled_indices,
                    armature=armature.name if armature else None,
                    evaluated_modifiers=bool(evaluated),
                    weights_complete=count > 0
                    and weighted == count
                    and disabled_vertices == 0,
                )
            )
        finally:
            if owner:
                owner.to_mesh_clear()
    return dict(
        meshes=reports,
        vertices=sum(row["vertices"] for row in reports),
        weighted_vertices=sum(row["weighted_vertices"] for row in reports),
        unweighted_vertices=sum(row["unweighted_vertices"] for row in reports),
        non_deforming_bone_vertices=sum(
            row["non_deforming_bone_vertices"] for row in reports
        ),
        non_deforming_bone_influences=sum(
            row["non_deforming_bone_influences"] for row in reports
        ),
        weights_complete=bool(reports)
        and all(row["weights_complete"] for row in reports),
        evaluated_modifiers=bool(evaluated),
    )


def Monstey_RequireWeighted(context, meshes, evaluated=False):
    for obj in meshes:
        active = [
            modifier
            for modifier in obj.modifiers
            if modifier.type == "ARMATURE"
            and modifier.object
            and modifier.show_viewport
        ]
        if len(active) > 1:
            raise ValueError(
                obj.name + ": mapped export supports one active Armature modifier. "
                "Multiple skin evaluations cannot be represented by the native linear skin. "
                "Disable or remove duplicate modifiers explicitly."
            )
        if any(modifier.use_deform_preserve_volume for modifier in active):
            raise ValueError(
                obj.name
                + ": Armature Preserve Volume uses dual-quaternion deformation, "
                "which cannot be preserved in this native linear-skin export. "
                "Disable Preserve Volume explicitly and review the resulting poses."
            )
    report = Monstey_WeightCoverage(context, meshes, evaluated=evaluated)
    invalid = [row for row in report["meshes"] if not row["weights_complete"]]
    if invalid:
        failures = []
        for row in invalid:
            reasons = []
            if not row["vertices"]:
                reasons.append("no exportable vertices")
            elif row["unweighted_vertices"]:
                reasons.append(
                    str(row["unweighted_vertices"])
                    + "/"
                    + str(row["vertices"])
                    + " vertices have no deform-bone weights"
                )
            if row["non_deforming_bone_vertices"]:
                reasons.append(
                    str(row["non_deforming_bone_vertices"])
                    + " vertices have positive weights on non-deforming bones: "
                    + ", ".join(row["non_deforming_bones"])
                )
            failures.append(row["object"] + ": " + ", ".join(reasons))
        details = "; ".join(failures)
        raise ValueError(
            "Mapped export needs complete deform weights. "
            + details
            + ". Correct weights or enable the intended bones' Deform setting before publishing, or explicitly choose Rigid binding."
        )
    return report


def Monstey_Bind(context, settings):
    rig, targets = Monstey_Targets(context, settings)
    coverage = Monstey_WeightCoverage(context, targets, rig=rig)
    for obj in targets:
        world = obj.matrix_world.copy()
        modifier = next((m for m in obj.modifiers if m.type == "ARMATURE"), None)
        if modifier is None:
            modifier = obj.modifiers.new("Monstey Native Rig", "ARMATURE")
        modifier.object = rig
        obj.parent = rig
        obj.matrix_world = world
    settings.binding = "AUTO_NATIVE"
    if not coverage["vertices"]:
        message = (
            "Armature attached. Add geometry and deform weights before publishing."
        )
    elif coverage["non_deforming_bone_vertices"]:
        message = (
            "Armature attached; "
            + str(coverage["non_deforming_bone_vertices"])
            + " vertices use non-deforming bones. Correct these weights or enable bone deformation before publishing."
        )
    elif not coverage["weights_complete"]:
        message = (
            "Armature attached; weights still needed for "
            + str(coverage["unweighted_vertices"])
            + "/"
            + str(coverage["vertices"])
            + " vertices."
        )
    else:
        message = (
            "Armature attached. All "
            + str(coverage["vertices"])
            + " vertices have deform weights; test poses and run preflight."
        )
    return dict(
        operation="bind_custom",
        rig=rig.name,
        objects=[o.name for o in targets],
        existing_weights_preserved=True,
        automatic_rigging=False,
        weight_coverage=coverage,
        weights_complete=coverage["weights_complete"],
        warnings=[] if coverage["weights_complete"] else [message],
        message=message,
    )


def Monstey_Barycentric(point, a, b, c):
    v0, v1, v2 = b - a, c - a, point - a
    aa, ab, bb = v0.dot(v0), v0.dot(v1), v1.dot(v1)
    denominator = aa * bb - ab * ab
    if abs(denominator) < 1e-20:
        distances = [(point - v).length_squared for v in (a, b, c)]
        index = distances.index(min(distances))
        return [float(i == index) for i in range(3)]
    v = (bb * v2.dot(v0) - ab * v2.dot(v1)) / denominator
    w = (aa * v2.dot(v1) - ab * v2.dot(v0)) / denominator
    weights = [max(0.0, min(1.0, x)) for x in (1 - v - w, v, w)]
    total = sum(weights)
    return [x / total for x in weights]


def Monstey_Transfer(context, settings):
    rig, targets = Monstey_Targets(context, settings)
    donor = settings.native_donor
    if donor is None or donor.type != "MESH" or donor in targets:
        raise ValueError("Choose an explicit original mesh as the weight donor.")
    donor.data.calc_loop_triangles()
    positions = [donor.matrix_world @ vertex.co for vertex in donor.data.vertices]
    faces = [tuple(t.vertices) for t in donor.data.loop_triangles]
    if not faces:
        raise ValueError("The weight donor has no triangles.")
    names = set(rig.data.bones.keys())
    group_names = {
        group.index: group.name for group in donor.vertex_groups if group.name in names
    }
    source_weights = [
        {
            group_names[g.group]: g.weight
            for g in vertex.groups
            if g.group in group_names and g.weight > 1e-8
        }
        for vertex in donor.data.vertices
    ]
    tree = BVHTree.FromPolygons(positions, faces, all_triangles=True)
    planned = []
    for obj in targets:
        records = []
        for vertex in obj.data.vertices:
            point = obj.matrix_world @ vertex.co
            closest, _, index, distance = tree.find_nearest(point)
            if index is None:
                raise ValueError("No donor surface found for a custom vertex.")
            face = faces[index]
            factors = Monstey_Barycentric(closest, *(positions[i] for i in face))
            weights = {}
            for factor, source in zip(factors, face):
                for name, weight in source_weights[source].items():
                    weights[name] = weights.get(name, 0.0) + factor * weight
            chosen = sorted(
                ((name, weight) for name, weight in weights.items() if weight > 1e-8),
                key=lambda pair: (-pair[1], pair[0]),
            )[: settings.transfer_max_influences]
            total = sum(weight for _, weight in chosen)
            if total <= 0:
                raise ValueError("The nearest donor surface has no native rig weights.")
            records.append([(name, weight / total) for name, weight in chosen])
        planned.append((obj, records))
    # All geometry and source weights are validated before target groups change.
    for obj, records in planned:
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        for name in names:
            group = obj.vertex_groups.get(name)
            if group:
                group.remove(list(range(len(obj.data.vertices))))
        for vertex, record in enumerate(records):
            for name, weight in record:
                group = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
                group.add([vertex], weight, "REPLACE")
    Monstey_Bind(context, settings)
    return dict(
        operation="transfer_weights",
        donor=donor.name,
        objects=[o.name for o, _ in planned],
        method="Nearest rest-surface triangle, barycentric weights, explicit top influence limit",
        max_influences=settings.transfer_max_influences,
        unrelated_groups_preserved=True,
        proportions_changed=False,
        pose_test_required=True,
    )
