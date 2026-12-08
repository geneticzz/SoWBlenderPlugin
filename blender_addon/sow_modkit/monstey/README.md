# Blender workflow

Monstey Mesh Publisher keeps the original game model beside the custom model while you align, bind and publish it. The workflow lives in the **Monstey** tab of the 3D View sidebar and has five stages: **Original**, **Model**, **Align**, **Cloth** (optional) and **Export**.

The add-on contains the same conversion engine as the command-line tool. Native model editing exports directly from the preserved native data. Custom model replacement uses Blender's official glTF importer/exporter as temporary interchange. Neither workflow installs files into a game directory.

## Install

Install the complete add-on ZIP through Blender's add-on preferences, enable **Monstey Mesh Publisher**, and open the 3D View sidebar. The packaged ZIP includes the engine. A separate Python installation is not required for the Blender workflow.

For development, use the add-on preference for an explicit engine directory. That directory must contain this project's `monstey_converter` package. Do not point it at a game or model folder.

The current validation environment is **Blender 5.2.2 LTS**. Required official glTF exporter options are checked before publishing; an incompatible exporter produces an actionable error.

## 1. Original

1. Choose an original Shadow of War **MMSH17 `.mesh`** template.
2. Optionally choose its matching native **`.skel`**.
3. Click **Inspect** to read the actual containers and bone count.
4. Click **Import original** to create the native reference geometry and rest rig.

The `.mesh` supplies native bind data and bone indices. A qualified matching `.skel` adds bone names and hierarchy. The importer converts native Y-up centimetres into Blender Z-up metres and preserves native HK indices on the imported bones.

The original is a comparison reference. **Cyan reference** and **Show original** affect its viewport presentation, not the source files. The cyan display is not a recreation of the game's native shader or textures.

For rigid props, inspecting a template and selecting a rigid bone is sufficient; a full character weight-transfer workflow is not mandatory.

### Native model editing and export

To edit a native model without replacing its topology, use **Export native model (.mesh)** in Original, Export, or **File > Export > Monstey native model (.mesh)**. This writes **every imported native container**, regardless of custom-model selection. The file chooser uses a new output path and leaves the replacement output setting unchanged.

The native path keeps these eight channel families:

| Data | Editable Blender storage |
|---|---|
| Position | Mesh vertices, converted from native centimetres to Blender metres |
| Normal | Preserved `MNS_NORMAL` vector attribute; explicit normal edits are detected |
| Tangent | `MNS_TANGENT` vector attribute |
| Bitangent | `MNS_BITANGENT` vector attribute |
| Color | `COLOR0` color attribute |
| UV | Imported UV layers such as `UV0` |
| Blend indices | `MNS_BLEND_INDEX_0` through `_3`, retaining native HK indices |
| Blend weights | `MNS_BLEND_WEIGHT_0` through `_3`, with bone vertex groups available for weight editing |

An unchanged imported model exports byte-for-byte identical to its original native file. Explicit channel edits rebuild the changed data while preserving the other native channels, material bindings, skeleton, draw associations and unaffected containers. Pose Mode is a preview; it does not bake a posed body into the native rest geometry.

After editing geometry, UVs or normals, explicitly select the imported native mesh and use **Recalculate tangent frame** when a new tangent/bitangent frame is needed. This is a deliberate data change, not an automatic shading adjustment. The operator writes corner data so UV seams can retain separate directions. It restores the prior editing mode after calculation. Review the resulting normals and shading before exporting.

The direct native path requires the original topology and container correspondence. It rejects deleted/duplicated containers, topology changes, modified rest rigs, stale tangent frames and unapplied extra modifiers instead of discarding unsupported data. Changed vertex weights must still be valid. Use the **custom replacement** workflow below when adding/removing vertices or faces or importing a different model. That path supports new geometry but does not promise a byte-exact native roundtrip.


## 2. Model

1. Choose the custom **`.glb`** and click **Import custom model**.
2. Select the active custom mesh.
3. Choose the **Original container** that this export will replace.
4. Choose the **Original weight donor** explicitly when transferring weights.

The official importer keeps the custom model's Blender materials and packed images. Use Blender's Material Preview to inspect that source appearance. The add-on does not replace the custom material nodes to make the original cyan.

Part mapping is explicit: **one target container per export**. Other template containers remain intact. This version does not automatically pair every original and custom part, adjust body proportions, or assign native shaders from GLB PBR materials.

If a model contains several parts or material regions, select the compatible part for the current native container. Preflight reports incompatible source material combinations instead of silently replacing native material bindings.

## 3. Align and bind

Use **Original**, **Model**, or **Both** to compare visibility. **Frame both** and **Focus selected** frame real scene objects. The **Move**, **Rotate**, and **Scale** buttons select the custom meshes and activate Blender's standard transform tools.

The **Exact object transform** fields edit the active custom object's actual location, rotation and scale. Quaternion objects display WXYZ in Blender; no second undocumented transform system is introduced.

The **Display** control defaults to **Joint chains**. Its pose controls join actual
native joint pivots, including all finger chains. Native game coordinate axes do
not necessarily point toward the next joint, so the controls change only their
presentation. Bind matrices, hierarchy and HK indices remain intact.

**Show helpers** reveals attachments, cloth joints and deformation helpers.
**Native axes** restores the original coordinate-frame display for technical
inspection. Hidden helpers are still available to skinning and native export.

Work from the rest pose:

1. Align the custom model with the cyan native reference.
2. Choose the native armature and donor mesh.
3. Click **Attach custom to native rig** to attach the armature while retaining world placement and existing weights.
4. Use **Transfer donor weights** when geometric weight transfer is appropriate.

Weight transfer samples the nearest donor surface triangle and interpolates its weights. The explicit influence limit controls the retained weights. It does not infer proportions or guarantee a finished character rig.

Inspect shoulders, elbows, knees, fingers and cloth with test poses. A nearest-surface transfer can attach a nearby finger or layer to the wrong surface when parts overlap. Correct those weights in Blender before publishing.

Native reference meshes are excluded from the **Select custom meshes** action. Their presence in the export selection is shown as an actionable error. If you explicitly choose a custom mesh outside the last imported collection, selection and preview use that chosen object. Selecting a member of the imported collection keeps the multipart model workflow.

## 4. Cloth (optional)

The Cloth stage gives one part of the custom model physical cloth: a cape, a skirt, a loincloth, a tail. Shadow of War keeps cloth inside the skeleton file. The add-on generates a new Havok cloth from a low **simulation mesh**, stores it in place of one native cloth record of the skeleton, and lets that cloth drive free **cloth bones** of the skeleton. The custom model is weighted on those bones, so the regular mesh renderer draws it; the cloth only moves the bones.

### Native skeleton

1. Keep the original model's `.skel` in **Native SKEL** (the same file as in Original).
2. Optional: **Extra collisions** takes another `.skel` of the same skeleton, for example the matching cloak, to borrow its body capsules (torso, shoulders).
3. Click **Read cloths**. Each cloth record is listed with its kind:
   * a **bone cloth** drives bones (player armour belts are bone cloths; one of them is the **template**);
   * a **vertex cloth** draws its own mesh (skirts, coat tails). By default the first vertex cloth is **replaced**; its native mesh stops being drawn in game.

Everything the add-on cannot derive from your mesh comes from the template: Havok types, simulation settings, buffers, state. Bending types and capsule shapes the template lacks are grafted from another cloth of the same file, with their native type hashes. A skeleton with no bone cloth cannot be used as is; choose a skeleton of the same rig that has one. **Replaced** and **Template** accept a record number; `-1` keeps the default.

### Simulation mesh

**Create simulation mesh** copies the active custom mesh at rest, merges split vertices, triangulates it and reduces it toward the **Particle budget** (default 120). Every vertex becomes a cloth particle. The copy is placed in the **Monstey Cloth** collection, drawn as an orange wire, and never published as a model.

Its top band (3 cm under the highest point) is pinned in the vertex group `MNS_Pin`. Pinned vertices follow the body; free vertices hang. Paint `MNS_Pin` to pin a collar, a belt line or a shoulder edge instead; **Pin top band** restores the default. Use one surface, without loose vertices; a few hundred particles at most (native cloths go up to 454).

### Driven bones

**Suggest cloth bones** chooses helper bones whose names describe cloth (cloth, cape, skirt, loin, belt, tail...) or that a native cloth drove, within 25 cm of the simulation mesh. Bones driven by a native cloth that you keep are excluded, and a bone is only used with its whole chain of children. **Use selected bones** takes the bones selected on the native rig in Pose Mode instead.

Driven bones become **inactive** in the new skeleton: the animation stops moving them and the cloth moves them. Each bone follows the three simulation triangles nearest to it. Bones close to the cloth give the best result; the report lists each bone's distance and warns beyond 15 cm.

### Feel

| Preset | Starting values |
|---|---|
| Cape | 7 kg, damping 0.75 per second, 6 substeps, bending 0.06 (native hooded cloak values) |
| Skirt | 15 kg, damping 0.25, 3 substeps, bending 0.13 |
| Light | 3 kg, damping 0.5, 6 substeps, bending 0.03 |
| Heavy | 15 kg, damping 1.0, 6 substeps, bending 0.44 |

**Advanced** shows mass, damping, substeps and bending. Gravity stays the native value. Masses are spread by area on the free particles; link and bending stiffnesses use the formulas found on native cloths.

### Weights and export

1. **Weight model to cloth** writes the custom model's vertex groups. Near the pins, weights come from the original body donor; further down, they move to the driven bones (blended over 15 cm along the cloth). Arms are mapped to the shoulders on human rigs, so a cape follows the torso rather than the arm swing.
2. **Validate** generates the cloth and the skeleton in memory, re-reads them and reports. Nothing is written.
3. **Export cloth SKEL** writes a new `.skel` and a JSON report beside it. The source skeleton is never overwritten.
4. Publish the model in **Export** with **Imported native rig** binding: the driven bones are part of its weights.

Pack the new `.skel` and `.mesh` with your mod as you would pack any replaced file.

### What the new skeleton contains

* The chosen cloth record holds the generated cloth; every other record is byte-for-byte unchanged.
* The driven bones have their activity flag cleared; no other bone byte changes.
* The generated cloth is a native "Character Bone Deforming Clothing" cloth: particles, pinned particles, masses, standard links, stretch links to the nearest pin along edges, bending hinges, local range (0.10 m plus the distance to the pins along edges), transition, particle skin on body bones, fixed-particle moves, the bone bridge, the BoneList, and native capsules with their native bone and offset (up to 32; capsules that cut the cloth at rest are left out).

Every export re-reads the generated cloth: the TAG0 file rewrites byte-for-byte, arrays and pointed objects carry the native index flags, simulation buffers point at their own simulation, every active type carries its native type hash, the BoneList lists the driven bones, masses are consistent, and at rest the particle skin lands on the particles and the bone bridge reproduces the skeleton's rest poses.

### Cloth limits

* A cloth belongs to its skeleton. If several models share the `.skel`, they all get the new cloth.
* The cloth moves bones; areas far from every driven bone move as a block. Add or choose bones near the cloth for long capes.
* Shadow of War cloth does not collide with floors or walls, and steps at a fixed 10 ms per frame.
* Generated cloths are checked by re-reading, not in game. Test loading, motion and collisions in game.

## 5. Export

The first box exports an edited imported native model through the direct eight-channel path described above. The **Replace with custom geometry** controls below it publish the selected custom meshes through glTF.

Choose a **new** output `.mesh` path and the target container. Existing source/template files are not overwritten.

Binding modes:

| Mode | Meaning |
|---|---|
| Rigid | Bind all converted vertices to the explicit native bone index. Useful for rigid props. |
| Imported native indices (`AUTO_NATIVE`) | Use the HK index properties on the imported native rig. The custom mesh must already be bound and weighted. |
| Mapped names | Read a JSON object mapping exported joint names to native HK indices. |
| Mapped indices | Read an explicit JSON object mapping exported GLB joint-table indices to native HK indices. |

A name map has this shape:

```json
{
  "BoneNameFromYourRig": 12,
  "AnotherBoneName": 13
}
```

An index map has this shape:

```json
{
  "0": 12,
  "1": 13
}
```

Indices refer to the actual exported skin joint table, not Blender vertex-group order. **Export exact joint table** writes that table for the current selection. If the rig changes, export a fresh table. Imported-native or name mapping is easier to maintain when joint order can change.

The default output scale is **100**, converting exported GLB metres to native centimetres. Existing Blender scenes with different unit settings need an explicit scale review. Extra X/Y/Z export rotations are applied in addition to the Blender object transforms.

Click **Select custom meshes only**, then:

- **Preflight** exports the current selection to a temporary GLB, validates the native conversion in memory, and writes no native output mesh.
- **Export native mesh** writes the new `.mesh` and a JSON report beside it.
- **Last report** shows the available result and **Copy JSON report** copies the full diagnostic data.

**Evaluate mesh modifiers** exports the evaluated non-armature modifiers without applying them destructively to the working scene. Exported triangle counts can differ from the base mesh when modifiers are enabled. Shape keys are not exported by this workflow.

The official exporter includes the associated armature, exports the rest position and restores the previous selection, mode and frame after publishing. These operations are not an automatic re-rig.

Attaching a mesh adds its armature connection; it does not create vertex weights. The attachment report counts weighted and unweighted vertices and warns when weights are missing. Mapped publication requires positive deform-bone weights on every exported vertex. Positive weights on a bone whose **Deform** option is disabled are rejected even if the vertex also has valid weights, because that would change the posed result. Unrelated vertex groups used as masks remain allowed. With evaluated modifiers enabled, this check also covers generated vertices. Rigid binding remains an explicit option for unweighted props.

A successful preflight describes the selection at that moment. Export validates the current selection and current weights again; changing the mesh after preflight does not bypass validation. Mapped export rejects multiple active Armature modifiers and the Armature **Preserve Volume** option: those Blender deformation modes cannot be represented by the same single native linear skin. Disable them explicitly and review the changed test poses before exporting.

## What the native file contains

The converted geometry uses the template's native skeleton and material bindings. GLB/Blender materials can be inspected in Blender, but the publisher does **not** generate corresponding native textures or shaders. An attractive source PBR preview is therefore not a guarantee of identical in-game shading.

### Custom normal fidelity

Blender re-encodes normals used for its preview and glTF interchange. In the custom
replacement path those normals are not guaranteed to remain bit-exact, even when
positions, UVs, weights and triangle counts round-trip correctly. The direct native
path retains separately stored source channels and exports an unedited source
byte-for-byte; it does not replace those values with the preview normals.
Native zero-area triangles can affect reconstructed normals at neighboring
vertices, including corners on otherwise valid faces. The workflow does not
automatically delete those triangles.

In one local native Talion validation, all 26,026 triangles were retained.
Four corners adjacent to zero-area faces had large normal differences, while
additional corners had smaller differences. Treat this as a known shading
limitation to inspect on the model, not as a reason to silently remove geometry.

The custom GLB material preview remains source PBR in Blender. The cyan original
is only a reference overlay. Neither is a promise of the native game's final
shader appearance.

The output is a native mesh resource. Repacking a game archive, installing a mod, adding world resources, or changing gameplay is outside this publisher.

## Useful diagnostics

| Message or symptom | Next action |
|---|---|
| Original reference meshes selected | Click Select custom meshes only. |
| No compatible armature for mapped binding | Import the native rig, attach the custom mesh, and supply weights. |
| Armature attached; weights still needed | Transfer or paint deform weights, then inspect test poses. |
| Positive weights on non-deforming bones | Correct those weights or enable Deform on the intended bones. |
| Mapping contains unknown names | Export the current joint table and correct the map. |
| More than eight source influences | Prune the weights explicitly, then preflight again. |
| Missing UV layer | Add or unwrap UVs on the custom mesh. |
| Container outside the inspected template | Inspect the template and choose a valid container. |
| Output already exists | Choose a new filename. |
| Converter package missing | Reinstall the complete add-on ZIP or correct the explicit development engine directory. |
| This SKEL has no cloth section | The skeleton carries no cloth; choose a skeleton that already has one. |
| No native bone cloth to use as template | Choose a skeleton of the same rig that carries a bone cloth (a belt). |
| No free cloth bone lies within 25 cm | Select bones in Pose Mode and use Use selected bones, or move the simulation mesh closer. |
| Driven bone has an animated child | Select the whole bone chain. |
| Part of the simulation mesh is not connected to a pinned vertex | Pin every separate piece, or join the pieces. |
| No native cloth of this SKEL provides the type hash | The skeleton's cloths do not cover a needed Havok type; use a skeleton whose cloths do, or add Extra collisions from the same rig. |
| A cloth simulation mesh is selected | Select custom meshes only; the simulation mesh lives in the SKEL. |

Keep the JSON report when reporting an issue. It records the source/template identities, conversion choices and validation results.

## Validation

The UI was registered and unregistered in real headless Blender 5.2.2. An injected failure at the third UI class also verified partial-registration rollback, unrelated-class preservation and repeatable teardown. All four stages were exercised with empty and populated scenes, every binding mode and Euler/quaternion/axis-angle transforms. The test checked actual Blender RNA properties, operator identifiers and icons, selection filtering, visibility changes and preservation of custom material nodes.

Native operator validation covers real imports, byte-exact unedited export, geometry edits with explicit tangent recalculation, all-container export without custom selection, mode restoration, existing-output rejection and rollback when registration of a new operator fails.

A separate real-workflow regression currently passes 64 checks covering zero/partial/foreign weights, disabled deform bones, mask groups, evaluated Solidify and Geometry Nodes output, selection after changing the explicit custom object, material preservation, stale preflight rejection, and exporter failure rollback. It runs actual glTF/native preflight on valid meshes and verifies invalid rigs are rejected before the exporter. The injected exporter error is intentional and confirms modifier flags, mode, selection and frame restoration.

Cloth validation runs the TAG0 codec, type grafting and hash completion, cloth formulas, deformer blocks and SKEL cloth sections on authored synthetic data. The Cloth panel is drawn empty and populated in the UI test. The generator itself needs a native template cloth, so it is qualified outside the repository on the user's own extracted files: the codec rewrites native cloths byte-for-byte, and a complete Cloth stage run on a player armour writes a skeleton whose cloth passes the checks listed above.

This validation uses original synthetic data and does not operate the user's desktop. It does not claim that every possible model or game installation has been tested.
