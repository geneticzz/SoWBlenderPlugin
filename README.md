# SoW Mod Kit: Shadow of War game files in Blender

One Blender add-on for modding Shadow of War, with the same code usable from
the command line. Today it finds and extracts any of the game's files, puts
changed files back into the game as a mod, and covers animations: it reads
and writes the game's animation libraries (`.anix`, ANIX version 44) and
skeletons (`.skel`, SKEL 17), and moves clips between them and Blender.
Armor and textures come next (see "Not covered yet").

The animation code is our own, written from the community format
specification at https://github.com/LordMonstey/sow-anix-format (spec text
CC BY 4.0).

What we learned about the game's files and code (archive list rules, where
the game's files differ from the specification, paired moves, function
addresses) is in [docs/game-notes.md](docs/game-notes.md).

## Parts

- `sowkit/archive.py` reads the game's archives (`.arch06`, LTAR 4): the
  file list and the files, unpacking compressed chunks with the game's own
  Oodle library (`x64\oo2core_5_win64.dll`). It also writes archives laid
  out exactly like the game's.
- `sowkit/install.py` installs a mod: one archive, `SoWModKit.Arch06`, in the
  game folder, listed last in `x64\default.archcfg` so its files win over
  the game's. The list is backed up the first time; uninstall undoes both.
- `sowkit/game.py` indexes every archive `x64\default.archcfg` lists. The
  game searches that list from the bottom up, so for a path found in several
  archives the last one listed wins; that is the copy the kit uses.
- `sowkit/tex.py` reads and writes textures (`.tex` and the larger levels in
  `.tex0`/`.texuhd`): the TEXR header and DDS header stay as they are, the mip
  levels are exchanged at the same size and format. `tex.consistent` tells
  whether a `.tex0`/`.texuhd` really holds the same image.
- `sowkit/bc.py` decodes and encodes BC1 (DXT1), BC3 (DXT5) and BGRA8 with
  numpy, and builds mip chains.
- `sowkit/skel.py` reads a skeleton: bones with their bind pose (global,
  centimetres, Y up) and the `.anix` libraries the skeleton may play.
- `sowkit/anix.py` reads a library (clips, tracks, events, footer) and
  writes new ones. The writer adds the bind clip from the skeleton, keeps
  every segment under 64 KiB and reads its own output back before returning.
- `sowkit/pose.py` evaluates a clip at a time and composes the bones into
  global transforms. Clips store each bone relative to its parent.
- `blender_addon/sow_modkit` is the Blender add-on (panels and operators).
- `blender_addon/sow_modkit/monstey` is Monstey Mesh Publisher 0.2.0 by
  Monstey, bundled unchanged (every file matches its release manifest). The
  kit registers it in its own tab; it reads and writes models (`.mesh`,
  MMSH 17), fits custom models, transfers weights and builds cloth.
- `build_addon.py` packs the add-on, the bundled Monstey and its own copy of
  `sowkit` into `build/sow_modkit_addon.zip`.

## Getting the game files

Files in the archives have folder paths, like
`characters\modelcharacters\player\base\player_base.skel`. In Blender, the
"Game files" panel does it: set the game folder once (it is kept in the
add-on's preferences), type part of a path or a regular expression, press
Find, pick a file and press Extract. It is saved under its base name;
skeletons and animation libraries land in their fields right away. The list
shows which archive the game takes each file from. Nothing in the game folder
is written.

From Python:

```python
from sowkit import game
g = game.Game(r"<game folder>")
path = g.find(r"\\player_base\.skel$")[0]  # 'characters\\modelcharacters\\player\\base\\player_base.skel'
open("player_base.skel", "wb").write(g.read(path))
```

Talion's skeleton is `player_base.skel`, orcs use `orc_base.skel`.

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
   library. It takes the scene frame range of the selected rig. Or pick one
   of the game's libraries (`.anix`) in "Game files" and press Clip into
   game library: the clip is added to that library, all its own clips kept,
   and the library goes into the mod. A library the skeleton already lists
   needs no skeleton change; clips added one after another stay together.

5. Textures: pick a `.tex` in "Game files" and press Open texture. The kit
   builds an image at the largest size the game has (from the `.tex0` or
   `.texuhd` when they belong to it), saves it as PNG next to the extracted
   files and selects it. Paint it in Blender, or edit the PNG elsewhere and
   reload it, keeping its size. Texture to mod encodes it back into every
   file of the texture (new mip levels, same sizes and format), writes them
   to the extract folder's `mod` folder and adds them to the mod.
6. Models: pick a `.mesh` in "Game files" and press Open model. Monstey
   imports it with its rig (without its `.skel`; the bones keep Monstey's
   names, since renamed bones make Monstey rebuild the model). Edit it, or
   bring in your own model and fit and weight it in the Monstey Mesh
   Publisher panels of the same tab. Model to mod writes the `.mesh` through
   Monstey (your own model through its publish, otherwise the original with
   your edits through its native export; unchanged, that gives the game's
   file byte for byte) and adds it to the mod. Remove a standalone Monstey
   add-on; if it is on, the kit uses it instead of its bundled copy.
7. Mod: pick a file in "Game files" and press Add to mod. Its local copy
   (in the extract folder) is what goes into the game; change it, or point
   the entry at another file, for example an exported library. Install
   writes the mod into the game, Uninstall takes it out again. Close the
   game before either: the kit refuses while that folder's game runs, since
   the running game keeps the archive index it read at start.

A paired move is two clips in one space: the victim's root (`Null`) at the
origin, the attacker's placed against it. Import or animate both rigs at the
world origin. The victim dies on the attacker's `APPLYDAMAGE` event.

## Example: a new execution

`examples/double_stab.py` builds "Double Stab", a new paired execution, from
the motion of the game's BellyStab pair: Talion grabs the orc, stabs him,
shoves him, stabs him again, then finishes him; the orc falls. Both clips
share one new timeline with crossfaded cuts, the events (kill, blood,
sounds, death, ragdoll) follow their motion, and the two clips are added to
the game libraries the skeletons already list (`anix.extend`), so no
skeleton changes. The script checks itself: the blade passes 10 cm from the
orc's belly at both stabs, as in BellyStab's own stab.

```
python -I examples/double_stab.py <game folder> [output folder]
```

![Double Stab, side and front](examples/double_stab_sheet.jpg)

New clips only play when an execution list names them. The game's lists
are data, so something has to add the pair: the GENMem Shadow of War mod
does it with a `custom <attacker clip> <victim clip>` line on its
Finishers page. Status (2026-12-08): the first in-game try started the
execution but both characters stood in the bind pose. The writer had the
library's channel table out of the order the game keeps it in (see
docs/game-notes.md). Fixed and rebuilt: Double Stab plays in game
(confirmed 2026-12-08).

## Tests

Plain Python, no test framework:

```
python -I tests/test_skel.py   [folder with extracted game files]
python -I tests/test_anix.py   [folder]
python -I tests/test_pose.py   [folder]
python -I tests/test_writer.py [folder]
python -I tests/test_archive.py [game folder]
python -I tests/test_install.py [game folder]
python -I tests/test_tex.py     [game folder]
python -I tests/test_addon.py  <path to blender.exe>
```

The first four check synthetic files, and the game's own files when the
folder holds them (`player_base.skel`, `orc_base.skel`,
`pl_sync_chordkill_front.anix`, ...). `test_archive.py` and
`test_install.py` read the game's archives when given the game folder
(`test_install.py` rebuilds all of them in a temporary folder and compares
the layout); they never write into it. `test_addon.py` builds the add-on ZIP
and registers it in a background Blender, apart from any Blender you have
open, and runs find, extract and install on a small fake game folder.

## License

GPL-3.0 (see `LICENSE`). The kit bundles Monstey Mesh Publisher by Monstey:
its Blender add-on is GPL-3.0 (`blender_addon/sow_modkit/monstey/LICENSE.txt`),
its converter engine MIT (`.../monstey/engine/LICENSE-MIT.txt`). Thanks to
Monstey for the model work.

## Not covered yet

- Textures in other formats (BC4, BC5, BC6H, BC7, R16), cube maps, texture
  arrays, and changing a texture's size.
- Animations from other sources (Mixamo FBX) onto the game's rigs.
- Codecs the specification does not describe (AV01, CAF4, UA*/US* families):
  their tracks are skipped on import.
