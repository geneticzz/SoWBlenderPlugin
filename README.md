# SoW Mod Kit: Shadow of War modding in Blender

One Blender add-on for modding Middle-earth: Shadow of War. It finds and
extracts any of the game's files, lets you change textures, models and
animations in Blender, and puts the changed files back into the game as a
mod. The same code works from the command line.

All of it has been seen working in the game: a changed text file,
recoloured swords, resized swords, and a new execution animation ("Double
Stab", below).

- [What you need](#what-you-need)
- [Install the add-on](#install-the-add-on)
- [The basics: game files and your mod](#the-basics-game-files-and-your-mod)
- [Change a texture](#change-a-texture)
- [Change or replace a model](#change-or-replace-a-model)
- [Make an animation](#make-an-animation)
- [Share a mod](#share-a-mod)
- [Without Blender](#without-blender)
- [Example: a new execution](#example-a-new-execution)
- [Not covered yet](#not-covered-yet)

What we learned about the game's files and code is in
[docs/game-notes.md](docs/game-notes.md).

## What you need

- Shadow of War installed, on Windows. We tested the Steam version.
- Blender 5.2 or newer (we use 5.3).
- For the command line and the tests only: Python 3 with numpy.

The kit unpacks the game's files with the game's own Oodle library
(`x64\oo2core_5_win64.dll`), so it needs the installed game, not just copied
archives.

## Install the add-on

1. Get this repository (clone it, or download it as a ZIP and unpack it).
2. Build the add-on ZIP:

   ```
   python build_addon.py
   ```

   It writes `build/sow_modkit_addon.zip`.
3. In Blender: Edit > Preferences > Add-ons, the arrow menu at the top
   right, Install from Disk. Pick that ZIP and enable "SoW Mod Kit".
4. Open the sidebar of the 3D view (key N) and go to the "SoW Mod Kit" tab.

If you have the standalone Monstey Mesh Publisher add-on, turn it off. The
kit brings its own copy (see [License](#license)). If the standalone one is
on, the kit uses that instead of its own.

## The basics: game files and your mod

Everything starts in two panels of the tab: **Game files** and **Mod**.

### Find and extract a file

1. In **Game files**, set **Game folder** to your Shadow of War folder (the
   one that holds `x64` and the `.arch06` files). It is remembered.
2. Set **Extract to**. The default is a folder next to your `.blend`, so
   save the `.blend` first, or choose a folder.
3. Type part of a file's path into the search field and press **Find**.
   Regular expressions work too. The list shows each file's full game path
   and the archive the game takes it from. At most 500 results are shown.
4. Pick a file and press **Extract**. It is copied to the extract folder
   under its file name. Nothing in the game folder is touched.

Game files have folder paths, for example
`characters\modelcharacters\player\base\player_base.skel`. The same file name
can exist in several folders and several archives. The kit always shows the
copy the game would load.

### Your mod

A mod is a list of game paths, each with a local file that replaces it.

1. Pick a file in **Game files** and press **Add to mod** (panel **Mod**).
   The file is extracted and appears in the mod list. The local copy is
   what goes into the game: change it, or point the entry at another file.
   The texture, model and animation buttons below add their results to this
   list by themselves.
2. Close the game.
3. Press **Install**. The kit writes all files of the list into one archive,
   `SoWModKit.Arch06`, in the game folder, and adds the line
   `..\SoWModKit.Arch06` at the end of `x64\default.archcfg`. The game reads
   that list from the bottom up, so your files win over the game's.
4. Start the game.

Things to know:

- **Install replaces your whole earlier mod.** The archive is written new
  from the list each time. What is not in the list is no longer in the game.
- The mod list is stored in the `.blend`. Save it.
- **Uninstall** removes the archive and the line. The first Install also
  saves the original list as `x64\default.archcfg.modkit-backup`.
- Install and Uninstall refuse while the game runs. The running game keeps
  the archive index it read at start.
- While a mod is installed, the kit sees your files as the game's files (it
  shows what the game would load). Uninstall to get the originals back.
- If Steam repairs the game's files, `default.archcfg` is restored and the
  mod stops loading. Press Install again.
- Test a mod by loading a save, not only in the main menu. A broken file can
  pass the menu and hang the loading screen.

## Change a texture

1. In **Game files**, find the texture. Diffuse textures end in `_d.tex`,
   for example search `rangerswordt1_d`. Pick the `.tex`.
2. In **Textures**, press **Open texture**. The kit builds the image at the
   largest size the game has (the game keeps bigger versions in `.tex0` and
   `.texuhd` files next to the `.tex`), saves it as a PNG in the extract
   folder and selects it.
3. Paint it in Blender's image editor, or edit the PNG in another program
   and reload it in Blender. Keep the size.
4. Press **Texture to mod**. The kit encodes the image back into every file
   of that texture, with new mip levels, and adds them to the mod.
5. Close the game, press **Install**, start the game.

Works for BC1 (DXT1), BC3 (DXT5) and BGRA8 textures. Others are refused
with a message.

## Change or replace a model

Models go through Monstey Mesh Publisher, which the kit bundles. Its panels
are in the same tab, below the kit's own.

**Edit a game model (same vertices and faces):**

1. In **Game files**, find the model, for example `rangerswordt1.mesh`.
2. In **Models**, press **Open model**. The model and its rig appear.
3. Edit it: move vertices, scale it, change UVs. Do not add or delete
   vertices, and do not rename the bones.
4. Press **Model to mod**, then Install.

**Put your own model in place of a game model:**

1. Open the game model you want to replace, as above.
2. Bring in your model and fit it in the Monstey panels: import your `.glb`,
   choose which part of the original it replaces, transfer the weights, add
   cloth if needed. Monstey's own guide explains each step:
   [blender_addon/sow_modkit/monstey/README.md](blender_addon/sow_modkit/monstey/README.md).
3. Press **Model to mod**, then Install.

An opened model that you did not change comes back out byte for byte as the
game's file. The bones of an opened model are named `Bone_HK_000` and so on.
Leave those names: Monstey treats renamed bones as an edit and rebuilds the
model.

## Make an animation

Animations live in libraries (`.anix`), many clips per file. A character
plays a clip by name. Which libraries a character may use is listed in its
skeleton (`.skel`): Talion's is `player_base.skel`, the orcs' is
`orc_base.skel`.

The kit adds your clip to a library the skeleton already lists and keeps
all of that library's own clips. That way nothing else has to change.

### 1. Get a rig

1. In **Game files**, find the body model and press **Open model** (panel
   **Models**):
   - Talion: `player_body_talion.mesh`
   - an orc: `orc_buff_body001.mesh`
2. Find the skeleton (`player_base.skel` or `orc_base.skel`) and press
   **Extract**. It lands in the **Skeleton** field at the top of the tab.
3. Click the rig to make it the active object. Open model names it "Monstey
   Native Rig".

The Skeleton field must always be the skeleton of the rig you are working
on. With Talion and an orc in one scene, switch it when you switch rigs.
Leave the extracted `.mesh` where it is: the kit reads from it which bone of
the rig is which bone of the skeleton.

### 2. Start from a game clip

Starting from a clip of the game is the easy way: you get the timing, the
starting pose and the events for free.

1. Find a library, for example `pl_sync_chordkill_front.anix` (Talion's
   front executions), and press **Extract**. It lands in the **Library**
   field of the **Animation** panel.
2. Choose a **Clip** and press **Import clip**. The clip is now an action on
   the rig. The scene is set to 30 fps and to the clip's frame range.
3. Change the animation, or animate from scratch with the usual Blender
   tools. Constraints and IK are fine: the kit exports the final pose of
   every frame.

Events (the kill, sounds, blood, ragdoll) are pose markers on the action.
Imported clips bring theirs along. The victim of an execution dies on the
attacker clip's `APPLYDAMAGE` event. Move a marker to move its event. To see
or add them, open the Action Editor and turn on Marker > Show Pose Markers.

### 3. Put the clip into the game

1. Set the scene's frame range to your animation.
2. Make the rig the active object. Check the Skeleton field.
3. In **Animation**, type a **Clip name**: letters, digits and `_`, at most
   47 characters, and not a name the library already has.
4. In **Game files**, pick the library the clip should go into (the same
   `.anix` you imported from is a good choice).
5. Press **Clip into game library**. The kit adds your clip to that library
   and puts the library into the mod.
6. Close the game, press **Install**.

To change a clip you added before, take a new name. Or start over: press
Uninstall, remove the library from the mod list, and add your clips again.

(**Export library** writes a library of its own instead. The game only
loads libraries that a skeleton lists, and the kit does not edit skeletons
yet, so use Clip into game library for anything that should play.)

### 4. Make the game play it

A new clip sits in the game unused until something asks for it by name.

For **executions** that something is the GENMem Shadow of War mod menu (by
GENETICZZ2K), in a build that has "Your own" on its Finishers page. With
the game closed, edit `x64\plugins\ShadowOfWar_NemesisFinishers.txt`:

```
Finishers 1
only 0
custom GEN_PL_Bip_Sync_InstaKill_F_DoubleStab GEN_Bip_PL_Sync_InstaKill_F_DoubleStab
GEN_PL_Bip_Sync_InstaKill_F_DoubleStab
```

- `custom <attacker clip> <victim clip>` tells the mod about your pair. It
  then shows on the Finishers page under "Your own".
- A line with just the attacker clip's name switches the pair on, like its
  toggle on that page.
- With `only 1` instead of `only 0`, a situation where you picked something
  plays only your picks.
- The attacker clip's name decides the situation. `_KD_` in the name means
  the enemy lies on the ground, otherwise he stands. The last single letter
  between underscores is the side: `_F_` front, `_B_` back, `_L_` left,
  `_R_` right. No letter means front. A standing enemy only has front and
  back.

Start the game, load a save and look into the newest log in
`x64\plugins\logs`. `Your own pair ...: both clips found, playable` means
the game has both clips.

For **other animations** (attacks, idles, walking) there is no way in yet:
see [Not covered yet](#not-covered-yet).

### Paired moves

An execution is two clips that belong together: one for Talion in a
library of his, one for the orc in a library of the orcs. Both are made in
one shared space. The victim's root bone (`Null`) is at the origin and
Talion starts in front of him, 87.5 cm away. So:

- Open both bodies in one scene and leave both rigs at the world origin.
- Import both clips of a game pair, for example
  `PL_Bip_Sync_InstaKill_F_BellyStab` from `pl_sync_chordkill_front.anix`
  and `Bip_PL_Sync_InstaKill_F_BellyStab` from `orc_sync_chordkill.anix`.
  They line up by themselves.
- Animate both, then add each clip to its own library (section 3, once per
  rig, with the right skeleton each time).

### Limits of animating in Blender

- A rig has the bones of its body model. Talion's body has all 128 bones of
  his skeleton. The orc body has 76 of 100: the weapon, shield, sheath and
  camera bones and a bone called `attach` are missing. A clip made on it
  leaves those in their rest position (a weapon keeps its place in the
  hand). Game clips do animate some of them. We have not tested in game
  what that costs. The script route below keeps every bone.
- Libraries with clips in codecs the kit cannot decode (AV01, CAF4 and the
  UA*/US* families) cannot be extended. The kit says so and writes nothing.

## Share a mod

Your mod is one file: `SoWModKit.Arch06` in the game folder. To give it to
someone:

1. They copy `SoWModKit.Arch06` into their Shadow of War folder.
2. They open `x64\default.archcfg` in a text editor (after keeping a copy)
   and add this as the last line, with no spaces after it:

   ```
   ..\SoWModKit.Arch06
   ```

To take it out again, they delete the line and the file. A new execution
also needs the lines for the Finishers file (above).

The kit keeps one archive under that one name, so two kit mods cannot be
installed side by side. Put both mods' files into one mod list instead.

## Without Blender

The `sowkit` folder is plain Python. Run scripts from the repository folder.

```python
from sowkit import game, install

g = game.Game(r"<game folder>")              # what the game would load
own = game.Game(r"<game folder>", mod=False) # the game without your mod

path = g.find(r"\\player_base\.skel$")[0]
data = own.read(path)                        # the file's bytes

install.install(r"<game folder>", {path: data})  # a mod of one file
install.uninstall(r"<game folder>")
```

`sowkit.tex` and `sowkit.bc` read and write textures, `sowkit.skel`,
`sowkit.anix` and `sowkit.pose` skeletons and animations. `anix.extend`
adds clips to a library the way the Blender button does. The tests and the
example below show each of them in use.

## Example: a new execution

`examples/double_stab.py` builds "Double Stab" from the motion of the game's
BellyStab pair, entirely in Python: Talion grabs the orc, stabs him, shoves
him, stabs him again, then finishes him. The orc falls. Both clips share one
new timeline with crossfaded cuts, the events follow the motion, and the two
clips go into the libraries the skeletons already list. The script checks
itself: the blade passes 10 cm from the orc's belly at both stabs, as in
BellyStab's own stab.

```
python -I examples/double_stab.py <game folder> [output folder]
```

![Double Stab, side and front](examples/double_stab_sheet.jpg)

It plays in the game (confirmed 2026-12-08), hooked up with the Finishers
file shown above. Because it works on the game's own tracks, it keeps every
bone, also the ones the orc's body model lacks.

## Parts

- `sowkit/archive.py` reads and writes the game's archives (`.arch06`,
  LTAR 4), laid out exactly like the game's.
- `sowkit/install.py` installs and removes a mod.
- `sowkit/game.py` indexes every archive `x64\default.archcfg` lists. For a
  path found in several archives, the last one listed wins.
- `sowkit/tex.py` reads and writes textures (`.tex`, `.tex0`, `.texuhd`).
  `sowkit/bc.py` decodes and encodes BC1, BC3 and BGRA8.
- `sowkit/skel.py` reads a skeleton: its bones and the libraries it lists.
- `sowkit/anix.py` reads and writes animation libraries (ANIX version 44).
  It is our own code, written from the community specification at
  https://github.com/LordMonstey/sow-anix-format (text under CC BY 4.0).
- `sowkit/pose.py` evaluates a clip at a time and gives every bone's
  position in the world.
- `blender_addon/sow_modkit` is the Blender add-on. `rigbones.py` in it
  matches a rig's bones to a skeleton's.
- `blender_addon/sow_modkit/monstey` is Monstey Mesh Publisher 0.2.0 by
  Monstey, unchanged (every file matches its release manifest).
- `build_addon.py` packs all of it into `build/sow_modkit_addon.zip`.

## Tests

Plain Python, no test framework:

```
python -I tests/test_skel.py    [folder with extracted game files]
python -I tests/test_anix.py    [folder]
python -I tests/test_pose.py    [folder]
python -I tests/test_writer.py  [folder]
python -I tests/test_archive.py [game folder]
python -I tests/test_install.py [game folder]
python -I tests/test_tex.py     [game folder]
python -I tests/test_addon.py   <path to blender.exe> [game folder]
```

Without the optional argument they check files they make themselves. With
it they also check the game's own files, read only. `test_install.py`
rebuilds every game archive in a temporary folder and compares the layout.
`test_addon.py` builds the add-on ZIP and runs it in a background Blender,
apart from any Blender you have open. With the game folder it also opens
Talion's and an orc's body, puts a game clip on each and writes it back.

## License

GPL-3.0 (see `LICENSE`). The kit bundles Monstey Mesh Publisher by Monstey:
its Blender add-on is GPL-3.0 (`blender_addon/sow_modkit/monstey/LICENSE.txt`),
its converter engine MIT (`.../monstey/engine/LICENSE-MIT.txt`). Thanks to
Monstey for the model work and for the animation format specification.

## Not covered yet

- Animations from other sources (Mixamo, motion capture, other games). They
  are made for other skeletons and have to be moved onto the game's rigs
  first (retargeting). The kit has no tool for that.
- Replacing a clip the game already has. The kit only adds clips under new
  names.
- Making the game play new clips that are not executions.
- New libraries of your own. They would have to be listed in a skeleton.
- Textures in other formats (BC4, BC5, BC6H, BC7, R16), cube maps, texture
  arrays, and changing a texture's size.
