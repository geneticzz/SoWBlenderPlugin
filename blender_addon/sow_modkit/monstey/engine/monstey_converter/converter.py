"""Shared inspection, preparation and transactional export operations."""

from __future__ import annotations
import hashlib
import json
import math
import os
import shutil
import struct
import tempfile
from pathlib import Path
import numpy as np
from .gltf import (
    Monstey_GLB,
    Monstey_Error,
    Monstey_Check,
    Monstey_Index,
    Monstey_Number,
)
from .native_mesh import (
    Monstey_ReadMesh,
    Monstey_ReadParts,
    Monstey_BuildMesh,
    Monstey_ValidateNativeAllocations,
)


def Monstey_File(path):
    p = Path(path).resolve()
    Monstey_Check(p.is_file(), "Input file does not exist", "NOT_FOUND")
    Monstey_Check(
        p.stat().st_size <= 512 * 1024 * 1024, "Input exceeds 512 MiB", "LIMIT_EXCEEDED"
    )
    return p


def Monstey_Kind(path):
    with Path(path).open("rb") as f:
        magic = f.read(4)
    if magic == b"glTF":
        return "GLB2"
    if magic == b"MMSH":
        return "MMSH17"
    raise Monstey_Error("UNSUPPORTED_FORMAT", "Expected a GLB2 or native MMSH17 mesh")


def Monstey_Inspect(path):
    p = Monstey_File(path)
    kind = Monstey_Kind(p)
    if kind == "GLB2":
        glb = Monstey_GLB(p)
        prims = [
            {k: x[k] for k in ("index", "name", "vertices", "triangles", "material")}
            for x in glb.primitives
        ]
        joints = set()
        for skin in glb.doc.get("skins", []):
            for joint in skin.get("joints", []):
                Monstey_Index(glb.doc.get("nodes", []), joint, "skin joint")
                joints.add(joint)
        return dict(
            type=kind,
            path=str(p),
            vertices=glb.total_vertices,
            triangles=glb.total_triangles,
            materials=len(glb.doc.get("materials", [])),
            bones=len(joints),
            containers=[],
            primitives=prims,
            material_details=[
                dict(index=i, name=str(m.get("name", f"Material_{i}")))
                for i, m in enumerate(glb.doc.get("materials", []))
            ],
            images=len(glb.doc.get("images", [])),
            units="metres",
            warnings=glb.warnings,
        )
    native = Monstey_ReadMesh(p)
    parts = Monstey_ReadParts(native)
    allocation = Monstey_ValidateNativeAllocations(native)
    rows = [
        dict(
            index=i,
            vertices=sum(len(x["POSITION"]) for x in group),
            triangles=sum(len(x["INDICES"]) for x in group),
        )
        for i, group in enumerate(parts)
    ]
    return dict(
        type=kind,
        path=str(p),
        vertices=sum(x["vertices"] for x in rows),
        triangles=sum(x["triangles"] for x in rows),
        materials=struct.unpack_from("<I", native["desc_prefix"], 4)[0],
        bones=native["fields"][16],
        containers=rows,
        primitives=[],
        units="centimetres",
        warnings=[
            "Template material bindings are preserved; native material files are external."
        ],
        native_allocation=allocation,
    )


def Monstey_Unit(v, fallback=None):
    norms = np.linalg.norm(v, axis=1)
    good = norms > 1e-12
    result = np.zeros_like(v, dtype=np.float64)
    result[good] = v[good] / norms[good, None]
    if fallback is not None:
        result[~good] = fallback[~good]
    Monstey_Check(np.isfinite(result).all(), "Nonfinite tangent frame")
    return result, ~good


def Monstey_FallbackTangent(normals):
    axis = np.zeros_like(normals)
    axis[np.arange(len(axis)), np.argmin(abs(normals), axis=1)] = 1
    return Monstey_Unit(np.cross(axis, normals))[0]


def Monstey_GeneratedNormals(pos, indices):
    face = np.cross(
        pos[indices[:, 1]] - pos[indices[:, 0]], pos[indices[:, 2]] - pos[indices[:, 0]]
    )
    normals = np.zeros_like(pos)
    for k in range(3):
        np.add.at(normals, indices[:, k], face)
    fallback = np.tile([0.0, 1.0, 0.0], (len(pos), 1))
    return Monstey_Unit(normals, fallback)


def Monstey_GeneratedTangents(pos, indices, normals, uv):
    a, b, c = indices.T
    p = pos[b] - pos[a]
    q = pos[c] - pos[a]
    u = uv[b] - uv[a]
    v = uv[c] - uv[a]
    det = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    good = abs(det) > 1e-12
    t = np.zeros_like(p)
    bt = np.zeros_like(q)
    t[good] = (p[good] * v[good, 1, None] - q[good] * u[good, 1, None]) / det[
        good, None
    ]
    bt[good] = (q[good] * u[good, 0, None] - p[good] * v[good, 0, None]) / det[
        good, None
    ]
    tangent = np.zeros_like(pos)
    binormal = np.zeros_like(pos)
    for k in range(3):
        np.add.at(tangent, indices[:, k], t)
        np.add.at(binormal, indices[:, k], bt)
    tangent -= normals * np.sum(normals * tangent, axis=1)[:, None]
    tangent, _ = Monstey_Unit(tangent, Monstey_FallbackTangent(normals))
    sign = np.where(
        np.sum(np.cross(normals, tangent) * binormal, axis=1) < 0, -1.0, 1.0
    )
    return tangent, np.cross(normals, tangent) * sign[:, None], int((~good).sum())


def Monstey_Rotation(x=0, y=0, z=0):
    x, y, z = [math.radians(Monstey_Number(v, "rotation")) for v in (x, y, z)]
    rx = np.array(
        [[1, 0, 0], [0, math.cos(x), -math.sin(x)], [0, math.sin(x), math.cos(x)]]
    )
    ry = np.array(
        [[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]]
    )
    rz = np.array(
        [[math.cos(z), -math.sin(z), 0], [math.sin(z), math.cos(z), 0], [0, 0, 1]]
    )
    return rz @ ry @ rx


def Monstey_Select(glb, primitive):
    if primitive is None:
        return glb.primitives
    return [Monstey_Index(glb.primitives, primitive, "primitive")]


def Monstey_Mapping(path, bone_count):
    Monstey_Check(path is not None, "Mapped binding requires --map", "MAPPING_REQUIRED")
    p = Monstey_File(path)
    Monstey_Check(
        p.stat().st_size <= 1024 * 1024, "Mapping JSON exceeds 1 MiB", "LIMIT_EXCEEDED"
    )
    values = json.loads(p.read_text(encoding="utf-8-sig"))
    Monstey_Check(
        isinstance(values, dict) and values, "Mapping must be a nonempty JSON object"
    )
    mapping = {}
    for key, target in values.items():
        Monstey_Check(
            isinstance(key, str) and key.isdigit() and str(int(key)) == key,
            "Mapping keys must be canonical source joint indices",
        )
        Monstey_Check(
            type(target) is int and 0 <= target < bone_count,
            "Mapped target bone outside native palette",
        )
        mapping[int(key)] = target
    return mapping


def Monstey_Binding(glb, primitive, mode, bone, bone_count, mapping, warnings):
    n = primitive["vertices"]
    if mode == "rigid":
        Monstey_Check(
            type(bone) is int and 0 <= bone < bone_count, "Rigid bone outside template"
        )
        joints = np.full((n, 4), bone, dtype=np.uint16)
        weights = np.zeros((n, 4))
        weights[:, 0] = 1
        return joints, weights
    Monstey_Check(mode == "mapped", "Unknown binding mode")
    Monstey_Check(
        primitive["skin"] is not None,
        "Mapped binding requires a skin on every selected primitive",
        "MISSING_SKIN",
    )
    skin = glb.doc["skins"][primitive["skin"]]
    sj = skin.get("joints", [])
    Monstey_Check(isinstance(sj, list) and sj, "Skin has no joints")
    for node in sj:
        Monstey_Index(glb.doc.get("nodes", []), node, "skin joint")
    attrs = primitive["attributes"]
    js = []
    ws = []
    for suffix in ("0", "1"):
        jkey, wkey = "JOINTS_" + suffix, "WEIGHTS_" + suffix
        if jkey not in attrs and wkey not in attrs:
            continue
        Monstey_Check(jkey in attrs and wkey in attrs, "Incomplete skin attributes")
        desc = glb.accessors[attrs[jkey]]
        Monstey_Check(
            desc.get("componentType") in (5121, 5123) and not desc.get("normalized"),
            "Invalid joint component storage",
        )
        j = glb.Monstey_Accessor(attrs[jkey])
        w = glb.Monstey_Accessor(attrs[wkey])
        Monstey_Check(
            j.shape == (n, 4) and w.shape == (n, 4), "Skin attributes must be N x4"
        )
        Monstey_Check(
            (j >= 0).all() and (j < len(sj)).all() and (w >= 0).all(),
            "Skin index or weight outside range",
        )
        js.append(j.astype(np.int64))
        ws.append(w.astype(np.float64))
    Monstey_Check(js, "Mapped source lacks JOINTS_0/WEIGHTS_0", "MISSING_SKIN")
    all_j = np.concatenate(js, axis=1)
    all_w = np.concatenate(ws, axis=1)
    out_j = np.zeros((n, 4), dtype=np.uint16)
    out_w = np.zeros((n, 4))
    # Coalesce duplicate influences before enforcing the native four-weight limit.
    for vi in range(n):
        totals = {}
        for j, w in zip(all_j[vi], all_w[vi]):
            if w > 1e-12:
                Monstey_Check(
                    int(j) in mapping,
                    "Mapping is missing weighted source joint " + str(j),
                    "INCOMPLETE_MAPPING",
                )
                target = mapping[int(j)]
                totals[target] = totals.get(target, 0) + float(w)
        Monstey_Check(
            0 < len(totals) <= 4,
            "Each vertex must have 1 to 4 mapped influences; bake/prune weights explicitly",
            "TOO_MANY_INFLUENCES",
        )
        total = sum(totals.values())
        for k, (j, w) in enumerate(sorted(totals.items())):
            out_j[vi, k] = j
            out_w[vi, k] = w / total
    warnings.append(
        "Mapped binding uses the supplied joint-index map only. Source and target bind poses must already be aligned; no automatic rigging or bind-pose retargeting is performed."
    )
    return out_j, out_w


def Monstey_Part(
    glb, primitive, scale, rotation, binding, bone, bone_count, mapping, warnings
):
    matrix = primitive["world"]
    a = rotation @ matrix[:3, :3] * scale
    t = rotation @ matrix[:3, 3] * scale
    pos = primitive["positions"] @ a.T + t
    indices = primitive["indices"].copy()
    n = len(pos)
    attrs = primitive["attributes"]
    Monstey_Check(
        np.isfinite(pos).all() and (abs(pos) <= np.finfo(np.float32).max).all(),
        "Transformed position outside float32 range",
    )
    if np.linalg.det(a) < 0:
        indices = indices[:, [0, 2, 1]]
    generated, bad = Monstey_GeneratedNormals(pos, indices)
    if "NORMAL" in attrs:
        normal = glb.Monstey_Accessor(attrs["NORMAL"])
        Monstey_Check(normal.shape == (n, 3), "NORMAL must be N x3")
        normal, bad = Monstey_Unit(normal @ np.linalg.inv(a), generated)
    else:
        normal = generated
        warnings.append(
            "Missing normals were generated from the transformed triangle surface."
        )
    if bad.any():
        warnings.append(
            str(int(bad.sum()))
            + " vertices had unusable normals; geometric/fallback normals were used."
        )
    uvs = {}
    for channel in range(8):
        key = "TEXCOORD_" + str(channel)
        if key in attrs:
            uv = glb.Monstey_Accessor(attrs[key])
            Monstey_Check(uv.shape == (n, 2), "TEXCOORD must be N x2")
            uvs["UV" + str(channel)] = uv.astype(np.float64)
    if not uvs:
        uvs["UV0"] = np.zeros((n, 2))
        warnings.append(
            "Source has no UV0; native texture appearance needs authored UV coordinates."
        )
    Monstey_Check(
        set(uvs) == {"UV" + str(i) for i in range(len(uvs))},
        "UV channels must be contiguous from UV0",
    )
    if "TANGENT" in attrs:
        tangent = glb.Monstey_Accessor(attrs["TANGENT"])
        Monstey_Check(
            tangent.shape == (n, 4) and np.allclose(abs(tangent[:, 3]), 1, atol=1e-5),
            "TANGENT must contain N x4 directions with handedness +/-1",
        )
        tx = tangent[:, :3] @ a.T
        tx -= normal * np.sum(tx * normal, axis=1)[:, None]
        tx, _ = Monstey_Unit(tx, Monstey_FallbackTangent(normal))
        bt = np.cross(normal, tx) * tangent[:, 3, None] * np.sign(np.linalg.det(a))
    else:
        tx, bt, deg = Monstey_GeneratedTangents(pos, indices, normal, uvs["UV0"])
        if deg:
            warnings.append(
                str(deg)
                + " triangles have degenerate UVs; stable tangent fallbacks were used."
            )
    color = np.ones((n, 4))
    if "COLOR_0" in attrs:
        c = glb.Monstey_Accessor(attrs["COLOR_0"])
        Monstey_Check(
            c.shape in ((n, 3), (n, 4)) and (c >= 0).all() and (c <= 1).all(),
            "COLOR_0 must contain normalized RGB/RGBA",
        )
        color[:, : c.shape[1]] = c
    joints, weights = Monstey_Binding(
        glb, primitive, binding, bone, bone_count, mapping, warnings
    )
    return dict(
        POSITION=pos,
        NORMAL=normal,
        TANGENT=tx,
        BINORMAL=bt,
        COLOR0=np.rint(color * 255).astype(np.uint8),
        JOINTS=joints,
        WEIGHTS=weights,
        INDICES=indices,
        **uvs,
    )


def Monstey_Target(output, source, template):
    p = Path(output).resolve()
    report = p.with_name(p.name + ".report.json")
    Monstey_Check(
        p not in (source, template) and report not in (source, template),
        "Output cannot replace a source file",
        "SOURCE_CONFLICT",
    )
    Monstey_Check(
        not p.exists() and not report.exists(),
        "Output or report already exists",
        "OUTPUT_EXISTS",
    )
    return p, report


def Monstey_Prepare(args):
    source = Monstey_File(args.input)
    template = Monstey_File(args.template)
    Monstey_Check(Monstey_Kind(source) == "GLB2", "Conversion input must be GLB2")
    Monstey_Check(Monstey_Kind(template) == "MMSH17", "Template must be MMSH17")
    output, report_path = Monstey_Target(args.output, source, template)
    glb = Monstey_GLB(source)
    native = Monstey_ReadMesh(template)
    Monstey_ValidateNativeAllocations(native)
    Monstey_Check(
        type(args.container) is int and 0 <= args.container < native["containers"],
        "Target container outside template",
    )
    scale = Monstey_Number(args.scale, "scale")
    Monstey_Check(scale > 0, "Scale must be positive")
    selected = Monstey_Select(glb, args.primitive)
    warnings = list(glb.warnings)
    mapping = (
        Monstey_Mapping(args.map, native["fields"][16])
        if args.binding == "mapped"
        else {}
    )
    if args.binding == "mapped":
        skins = [
            tuple(glb.doc["skins"][p["skin"]]["joints"])
            for p in selected
            if p["skin"] is not None
        ]
        Monstey_Check(
            not skins or all(x == skins[0] for x in skins),
            "Selected primitives use incompatible joint tables; convert them separately",
            "AMBIGUOUS_MAPPING",
        )
    rotation = Monstey_Rotation(args.rotate_x, args.rotate_y, args.rotate_z)
    parts = [
        Monstey_Part(
            glb,
            p,
            scale,
            rotation,
            args.binding,
            args.bone,
            native["fields"][16],
            mapping,
            warnings,
        )
        for p in selected
    ]
    if len({p["material"] for p in selected}) > 1:
        warnings.append(
            "Multiple source materials map to one target container. Its native material binding is retained for every imported primitive."
        )
    warnings.append(
        "GLB PBR textures and materials are not converted to native MAT/TEXR. The output uses the template container material."
    )
    warnings.append(
        "Native bones are preserved. Geometry alignment, skeleton bounds, shader compatibility and in-game behavior still need verification."
    )
    encoded, native_report = Monstey_BuildMesh(template, {args.container: parts})
    texdir = Path(args.extract_textures).resolve() if args.extract_textures else None
    if texdir:
        Monstey_Check(
            not texdir.exists() and texdir != output and texdir != report_path,
            "Texture output folder already exists or conflicts with output",
            "OUTPUT_EXISTS",
        )
    textures = glb.Monstey_Textures() if texdir else []
    report = dict(
        type="MMSH17",
        operation=args.command,
        input=str(source),
        input_sha256=hashlib.sha256(glb.raw).hexdigest(),
        template=str(template),
        output=str(output),
        report_path=str(report_path),
        vertices=sum(len(x["POSITION"]) for x in parts),
        triangles=sum(len(x["INDICES"]) for x in parts),
        materials=struct.unpack_from("<I", native["desc_prefix"], 4)[0],
        bones=native["fields"][16],
        container=args.container,
        selected_primitives=[p["index"] for p in selected],
        binding=args.binding,
        rigid_bone=args.bone if args.binding == "rigid" else None,
        mapping=mapping,
        scale=scale,
        units="GLB metres multiplied by scale; native output centimetres at scale 100",
        rotation_degrees_xyz=[args.rotate_x, args.rotate_y, args.rotate_z],
        rotation_order="Z * Y * X",
        warnings=list(dict.fromkeys(warnings)),
        bytes=len(encoded),
        output_sha256=hashlib.sha256(encoded).hexdigest(),
        native=native_report,
        textures_exported=[
            dict(
                index=x["index"],
                path=str(texdir / x["name"]),
                bytes=len(x["data"]),
                sha256=hashlib.sha256(x["data"]).hexdigest(),
                mime_type=x["mime_type"],
            )
            for x in textures
        ],
        native_material_conversion=False,
        bind_pose_retargeted=False,
        runtime_verified=False,
    )
    return encoded, report, output, report_path, texdir, textures


def Monstey_AtomicFiles(files):
    """Publish same-filesystem staged files without replacing existing targets."""
    staged = []
    published = []
    try:
        for dest, data in files:
            dest = Path(dest)
            Monstey_Check(not dest.exists(), "Output already exists", "OUTPUT_EXISTS")
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(
                prefix=".monstey-", suffix=".tmp", dir=dest.parent
            )
            temp = Path(name)
            staged.append((temp, dest))
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
        for temp, dest in staged:
            # Windows rename is atomic and refuses existing targets, including on
            # volumes without hard-link support. POSIX rename would overwrite.
            if os.name == "nt":
                os.rename(temp, dest)
            else:
                os.link(temp, dest)
            published.append(dest)
    except BaseException:
        for dest in reversed(published):
            dest.unlink(missing_ok=True)
        raise
    finally:
        for temp, _ in staged:
            temp.unlink(missing_ok=True)


def Monstey_Convert(args):
    encoded, report, output, report_path, texdir, textures = Monstey_Prepare(args)
    if args.command == "preflight":
        report["preflight_passed"] = True
        report["files_written"] = False
        return report
    files = [
        (
            report_path,
            (
                json.dumps(report, indent=2, ensure_ascii=True, allow_nan=False) + "\n"
            ).encode(),
        ),
        (output, encoded),
    ]
    texture_stage = None
    texture_published = False
    try:
        if texdir:
            texdir.parent.mkdir(parents=True, exist_ok=True)
            texture_stage = Path(
                tempfile.mkdtemp(prefix=".monstey-textures-", dir=texdir.parent)
            )
            for t in textures:
                (texture_stage / t["name"]).write_bytes(t["data"])
            # Windows rename is atomic and fails for an existing directory; reserve on other OS.
            Monstey_Check(
                not texdir.exists(), "Texture output already exists", "OUTPUT_EXISTS"
            )
            os.rename(texture_stage, texdir)
            texture_published = True
            texture_stage = None
        Monstey_AtomicFiles(files)
    except BaseException:
        if texture_published:
            shutil.rmtree(texdir)
        raise
    finally:
        if texture_stage is not None:
            shutil.rmtree(texture_stage)
    report["files_written"] = True
    return report


def Monstey_Preview(args):
    source = Monstey_File(args.input)
    kind = Monstey_Kind(source)
    output = Path(args.output).resolve()
    Monstey_Check(source != output, "Preview cannot replace input", "SOURCE_CONFLICT")
    groups = []
    if kind == "GLB2":
        glb = Monstey_GLB(source)
        scale = 100.0 if args.scale is None else Monstey_Number(args.scale, "scale")
        rot = Monstey_Rotation(args.rotate_x, args.rotate_y, args.rotate_z)
        for p in Monstey_Select(glb, args.primitive):
            m = p["world"]
            pos = (p["positions"] @ m[:3, :3].T + m[:3, 3]) @ rot.T * scale
            idx = p["indices"].copy()
            if np.linalg.det(m[:3, :3]) < 0:
                idx = idx[:, [0, 2, 1]]
            groups.append((pos, idx))
    else:
        parts = Monstey_ReadParts(Monstey_ReadMesh(source))
        selected = (
            parts
            if args.container is None
            else [Monstey_Index(parts, args.container, "container")]
        )
        for group in selected:
            for p in group:
                groups.append((p["POSITION"], p["INDICES"]))
    pos = []
    idx = []
    offset = 0
    for vertices, faces in groups:
        pos.append(vertices)
        idx.append(faces.astype(np.int64) + offset)
        offset += len(vertices)
    pos = np.concatenate(pos)
    idx = np.concatenate(idx)
    original = len(idx)
    limit = 150_000
    if len(idx) > limit:
        idx = idx[np.linspace(0, len(idx) - 1, limit, dtype=np.int64)]
    used, inverse = np.unique(idx, return_inverse=True)
    pos = pos[used]
    Monstey_Check(np.isfinite(pos).all(), "Preview geometry is nonfinite")
    payload = dict(
        positions=pos.reshape(-1).tolist(),
        indices=inverse.reshape(-1).tolist(),
        units="centimetres",
        sampled=original > limit,
        original_triangles=original,
    )
    Monstey_AtomicFiles(
        [
            (
                output,
                (
                    json.dumps(payload, separators=(",", ":"), allow_nan=False) + "\n"
                ).encode(),
            )
        ]
    )
    return dict(
        type=kind,
        preview_path=str(output),
        vertices=len(pos),
        triangles=len(idx),
        original_triangles=original,
        sampled=original > limit,
        warnings=[
            "Preview samples triangles for display; conversion retains all source triangles."
        ]
        if original > limit
        else [],
    )
