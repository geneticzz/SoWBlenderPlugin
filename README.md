# SoW Mod Kit: Shadow of War game files in Blender

One Blender add-on for modding Shadow of War, with the same code usable from
the command line. Today it covers animations: it reads and writes the game's
animation libraries (`.anix`, ANIX version 44) and skeletons (`.skel`,
SKEL 17), and moves clips between them and Blender. Armor, textures and
installing a mod into the game come next (see "Not covered yet").

The animation code is our own, written from the community format
specification at https://github.com/LordMonstey/sow-anix-format (spec text
CC BY 4.0).

## Parts

- `sowkit/skel.py` reads a skeleton: bones with their bind pose (global,
  centimetres, Y up) and the `.anix` libraries the skeleton may play.
- `sowkit/anix.py` reads a library (clips, tracks, events, footer) and
  writes new ones. The writer adds the bind clip from the skeleton, keeps
  every segment under 64 KiB and reads its own output back before returning.
- `sowkit/pose.py` evaluates a clip at a time and composes the bones into
  global transforms. Clips store each bone relative to its parent.
- `blender_addon/sow_modkit` is the Blender add-on (panel, import, export).
- `build_addon.py` packs the add-on with its own copy of `sowkit` into
  `build/sow_modkit_addon.zip`.

## Getting the game files

The archives (`.arch06`) store files by base name. Extracting them is not in
the kit yet (it is the next step); until then use an LTAR extractor such as
`ltar_extract.py` from the GENMem project:

```
python -I ltar_extract.py Patch_DLC4.arch06 list "^player_base\.skel$"
python -I ltar_extract.py Patch_DLC4.arch06 get <row> <out file>
```

Most libraries are in `Patch_DLC3.arch06`; later patches carry newer copies,
take the newest. Talion's skeleton is `player_base.skel`, orcs use
`orc_base.skel`. Rigs with meshes come from Monstey Mesh Publisher (import
the `.mesh` without its `.skel`, then name the bones from the `.skel`).

## In Blender

1. Install `build/sow_modkit_addon.zip` (Preferences > Add-ons > Install from
   Disk) and open the "SoW Mod Kit" tab in the 3D view's sidebar. Remove the
   older "SoW Anim" add-on if you had it.
2. Set the skeleton the selected rig stands for.
3. Animation, Import: choose a library, pick a clip, press Import clip. The
   scene goes to 30 fps; events become pose markers, their full text stays in
   the action.
4. Animation, Export: set a clip name (47 characters at most), the game path
   the library will be listed under and the file to write, then Export
   library. It takes the scene frame range of the selected rig.

A paired move is two clips in one space: the victim's root (`Null`) at the
origin, the attacker's placed against it. Import or animate both rigs at the
world origin. The victim dies on the attacker's `APPLYDAMAGE` event.

## Tests

Plain Python, no test framework:

```
python -I tests/test_skel.py   [folder with extracted game files]
python -I tests/test_anix.py   [folder]
python -I tests/test_pose.py   [folder]
python -I tests/test_writer.py [folder]
python -I tests/test_addon.py  <path to blender.exe>
```

The first four check synthetic files, and the game's own files when the
folder holds them (`player_base.skel`, `orc_base.skel`,
`pl_sync_chordkill_front.anix`, ...). `test_addon.py` builds the add-on ZIP
and registers it in a background Blender, apart from any Blender you have
open.

## License

GPL-3.0 (see `LICENSE`). The kit will bundle code from Monstey Mesh
Publisher, whose Blender add-on is GPL-3.0.

## Not covered yet

- Finding and extracting game files from inside Blender.
- Installing a mod into the game (our own archive listed in
  `x64\default.archcfg`).
- Textures (`.tex` = a TEXR header around a DDS; the sharpest mips are
  `.tex0` files in `HighMip.Arch06`).
- Armor and other meshes (`.mesh`, MMSH 17).
- Animations from other sources (Mixamo FBX) onto the game's rigs.
- Codecs the specification does not describe (AV01, CAF4, UA*/US* families):
  their tracks are skipped on import.
