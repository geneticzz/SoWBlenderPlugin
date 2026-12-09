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
- [Finding things](#finding-things): skeletons, bodies, weapons, textures,
  animation libraries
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
3. Type what you are looking for into the search field and press **Find**,
   for example `player_base.skel`. The list shows each file's full game path
   and the archive the game takes it from. At most 500 results are shown.
4. Pick a file and press **Extract**. It is copied to the extract folder
   under its file name. Nothing in the game folder is touched.

Game files have folder paths, for example
`characters\modelcharacters\player\base\player_base.skel`. The same file name
can exist in several folders and several archives. The kit always shows the
copy the game would load.

What to type to find a skeleton, a body, a weapon, a texture or an animation
library is in [Finding things](#finding-things).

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

## Finding things

### How the search works

The search looks at every file's full game path and ignores upper and lower
case. You can type:

- part of a name: `player_base.skel`
- a folder, typed or pasted with its backslashes: `orcs\bodies`
- a pattern: `.` stands for any one character, `.*` for any run of
  characters, `$` for the end of the path. `orcs.bodies.*mesh$` finds every
  `.mesh` below `orcs\bodies`.

Read the full path before you pick. `orc_sync_chordkill.anix`, for example,
finds two files, and one of them belongs to another character
(`blade\blade_sync_chord\bl_orc_sync_chordkill.anix`).

### What is there

The game has about 425,000 files. Most of them are packed bundles (`.bndl`,
`.embb`), which the kit does not open. What the kit works on:

| Kind | Ending | Files | Search for all |
|---|---|---|---|
| Models | `.mesh` | 348 | `.mesh$` |
| Skeletons | `.skel` | 381 | `.skel$` |
| Animation libraries | `.anix` | 1,666 | `.anix$` |
| Textures | `.tex` | 14,147 | `.tex$` |

Not every model of the game is there as a file of its own. Talion has 10
armors and 9 cloaks as `.mesh`, not every set. What the search does not
find, the kit cannot change.

The folders:

```
characters\modelcharacters\<who>\       bodies, heads, armor, cloaks; the skeleton in base\
characters\modelweapons\<who>\<kind>\   weapons: 1h_sword, 1h_dagger, 1h_blunt, 2h_ranged (bows), shields
characters\animationcharacters\<who>\   animation libraries
interface\                              menus; the credits are interface\bundles\credits\credits_1.cred
```

`<who>` is `player` (Talion), `orcs`, `ologhai`, `eltariel`, `gondorians`
and so on. The names differ a little between models and animations (models
`ologhai`, animations `olog`). The animation folders `player_dcbl` and
`player_dcbr` belong to the two story expansions (Eltariel and Baranor).

### Skeletons

A character's skeleton is the `..._base.skel` in the `base` folder of its
models. Search `_base.skel` to see all 21 of them.

| Character | Search | Path | Bones |
|---|---|---|---|
| Talion | `player_base.skel` | `characters\modelcharacters\player\base\player_base.skel` | 128 |
| Orcs | `orc_base.skel` | `characters\modelcharacters\orcs\base\orc_base.skel` | 100 |

The same list has `ologhai_base`, `eltariel_base`, `goblin_base`,
`nazgul_base`, `troll_base`, `warg_base`, `balrog_base`, `fellbeast_base`
and `gondorian_soldier_base`. Only Talion's and the orcs' have been through
the kit's animation tools.

Two things that mislead:

- The Talion you play uses `player_base.skel`. There is also a
  `talion_base.skel`. We have not used it.
- Most of the 381 `.skel` files are small ones next to a weapon, a cloak or
  a head. They belong to that piece. For animations you want the `_base`
  one.

### Bodies to animate on

Search `player\bodies` or `orcs\bodies` and pick a `.mesh`. These fit their
skeleton:

| Body | Path below `characters\modelcharacters\` | Bones of the skeleton |
|---|---|---|
| Talion | `player\bodies\body_talion\player_body_talion.mesh` | 128 of 128 |
| Dark Talion | `player\bodies\body_darktalion\player_body_darktalion.mesh` | 128 of 128 |
| Celebrimbor | `player\bodies\body_celebrimbor\player_body_celebrimbor_pc.mesh` | 128 of 128 |
| Orc, `buff` build | `orcs\bodies\body001\orc_buff_body001.mesh` | 76 of 100 |
| Orc, `slim` build | `orcs\bodies\body001\orc_slim_body001.mesh` | 76 of 100 |
| Orc, `stk` build | `orcs\bodies\body001\orc_stk_body001v2.mesh` | 76 of 100 |

The `..._lod.mesh` files next to them are low-detail versions.
`playergraft_eltarielcele_body.mesh` in Celebrimbor's folder does not fit
`player_base.skel` (9 of its 98 bones are not in it).

### Weapons, armor and other models

| What | Search | Found |
|---|---|---|
| Talion's weapons | `modelweapons.player.*mesh$` | 43 |
| Swords, all characters | `1h_sword.*mesh$` | 30 |
| Talion's armor | `player.armor.*mesh$` | 10 |
| Talion's cloaks | `player.cloaks.*mesh$` | 9 |
| Orc parts: bodies, heads, armor, hair | `modelcharacters.orcs.*mesh$` | 183 |

A model's name is its set plus a variant: `player_rangerswordt1.mesh`,
`player_rangerswordt2.mesh`.

### A model's textures

A model's files sit together in one folder under one name. Search the name
without its ending, for example `rangerswordt1`, and you get the `.mesh`,
its material (`.mat`), its own small `.skel` and its textures:

- `..._d.tex` is the colour.
- `..._n.tex` is the normal map.
- `..._s.tex` and `..._m.tex` are further maps of the material. We have not
  worked out what each one does.

A texture comes as up to three files: the `.tex`, and bigger versions of the
same image in `.tex0` and `.texuhd`. Always pick the `.tex`. The kit takes
care of the other two.

Some textures are not named after the model. The orc bodies' textures, for
example, start with `orc_body001_`, whichever build the body is. Where a
model has a `.mat` file, that names the exact textures: extract it and open
it in a text editor. It is a binary file, but the texture paths in it are
readable. Talion's body folder holds no textures and no `.mat` at all. We
have not looked up where his are.

### Animation libraries

Talion's libraries are in `characters\animationcharacters\player\`, the
orcs' in `characters\animationcharacters\orcs\`. Paste one of the two paths
into the search. The folder names below them say what is inside:

| Folder | Libraries | What |
|---|---|---|
| `player\pl_combat` | 53 | fighting |
| `player\pl_movement` | 27 | moving around |
| `player\pl_ranged` | 13 | the bow |
| `player\pl_sync_chord` | 10 | executions |
| `player\pl_sync_stealth` | 6 | stealth kills |
| `orcs\orc_sync_chord` | 17 | the orcs' side of executions, and orcs killing each other |

`sync` in a name means a paired move: two characters, one clip each.

To see the clips of a library, press **Extract** on it and open the **Clip**
list in the **Animation** panel.

Talion's executions, in `player\pl_sync_chord\`:

| Library | Clips | Enemy |
|---|---|---|
| `pl_sync_chordkill_front.anix` | 14 | standing, from the front |
| `pl_sync_chordkill_back.anix` | 8 | standing, from behind |
| `pl_sync_chordkill_grnd.anix` | 16 | on the ground |
| `pl_sync_chordkill_brutal.anix` | 13 | brutal executions |
| `pl_sync_chordkill_fatal.anix` | 12 | clips named `Fatal...` |
| `pl_sync_chordkill_fatal_grnd.anix` | 11 | the same, on the ground |
| `pl_sync_chordkill_resist.anix` | 13 | the enemy resists |
| `pl_sync_chordkill_immune.anix` | 9 | the enemy is immune |
| `pl_sync_instakill_bow.anix` | 7 | with the bow |

The orc's half of each execution is in `orcs\orc_sync_chord\`:
`orc_sync_chordkill.anix` (23 clips, front and back),
`orc_sync_chordkill_grnd.anix` (16), `..._brutal.anix` (13),
`..._fatal.anix` (13) and `..._fatal_grnd.anix` (11). Files ending in
`_dcbl` or `_dcbr` belong to the expansions.

The two clips of a pair have the same name with the first two parts
swapped: `PL_Bip_Sync_InstaKill_F_BellyStab` is Talion's,
`Bip_PL_Sync_InstaKill_F_BellyStab` the orc's. 71 of Talion's 90 execution
clips have a partner named exactly like that. In these names `_F_` is from
the front, `_B_` from behind and `_Gr_` on the ground.

To find the library of a clip you only know by name, use the short script
in [Without Blender](#without-blender).

### Which library can take a new clip

Two things have to be true:

1. **The character's skeleton lists the library.** Talion's lists every
   library in `animationcharacters\player\` except one. The orcs' lists only
   92 of the 905 in `animationcharacters\orcs\`: almost nothing in
   `orc_presentations` is on it. Stay out of that folder.
2. **The kit can rewrite it.** It can for 136 of Talion's 171 listed
   libraries and for 63 of the orcs' 92. All ten in `pl_sync_chord` work,
   and 15 of the 17 in `orc_sync_chord` (not `orc_sync_chordkill_fatal.anix`
   and `orc_sync_chordkill_fatal_dcbl.anix`). When it cannot, **Clip into
   game library** says why and changes nothing.

Seen working in the game: `pl_sync_chordkill_front.anix` and
`orc_sync_chordkill.anix`.

## Change a texture

1. In **Game files**, search the model's name, for example `rangerswordt1`,
   and pick its colour texture, `player_rangerswordt1_d.tex` (see
   [A model's textures](#a-models-textures)).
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

1. In **Game files**, find the model, for example search
   `rangerswordt1.mesh` (see
   [Weapons, armor and other models](#weapons-armor-and-other-models) for
   more searches).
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

1. In **Game files**, search the body model, pick it and press **Open
   model** (panel **Models**):
   - Talion: search `player_body_talion.mesh`
   - an orc: search `orc_buff_body001.mesh`

   Other bodies that work are listed in
   [Bodies to animate on](#bodies-to-animate-on).
2. Search the skeleton, pick it and press **Extract**. It lands in the
   **Skeleton** field at the top of the tab.
   - Talion: search `player_base.skel`
   - an orc: search `orc_base.skel`

   Each of these four searches finds exactly one file.
3. Click the rig to make it the active object. Open model names it "Monstey
   Native Rig".

The Skeleton field must always be the skeleton of the rig you are working
on. With Talion and an orc in one scene, switch it when you switch rigs.
Leave the extracted `.mesh` where it is: the kit reads from it which bone of
the rig is which bone of the skeleton.

### 2. Start from a game clip

Starting from a clip of the game is the easy way: you get the timing, the
starting pose and the events for free.

1. Search a library, pick it and press **Extract**. It lands in the
   **Library** field of the **Animation** panel. For Talion's front
   executions search `player\pl_sync_chord` and pick
   `pl_sync_chordkill_front.anix`. For the orcs' side search
   `orcs\orc_sync_chord` and pick `orc_sync_chordkill.anix`.
   [Animation libraries](#animation-libraries) lists what else there is.
2. Choose a **Clip**, for example `PL_Bip_Sync_InstaKill_F_BellyStab`, and
   press **Import clip**. The clip is now an action on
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
4. In **Game files**, pick the library the clip should go into. The same
   `.anix` you imported from is a good choice. Not every library works:
   see [Which library can take a new clip](#which-library-can-take-a-new-clip).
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
  back. Careful: the game's own ground clips say `_Gr_`, but this file
  wants `_KD_`. So name a ground execution like
  `GEN_PL_Bip_Sync_InstaKill_KD_F_MyMove`.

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

Which library holds a clip, when you only know part of the clip's name:

```python
from sowkit import anix, game, skel

g = game.Game(r"<game folder>", mod=False)
talion = skel.read(g.read(r"characters\modelcharacters\player\base\player_base.skel"))
for library in talion.libraries:          # every library the skeleton lists
    if library.lower() in g.files:        # ... that exists as a file
        for clip in anix.read(g.read(library)).clips:
            if "bellystab" in clip.name.lower():
                print(clip.name, library)
```

It prints, among others,
`PL_Bip_Sync_InstaKill_F_BellyStab characters\animationcharacters\player\pl_sync_chord\pl_sync_chordkill_front.anix`.
With `orc_base.skel` in place of `player_base.skel` you search the orcs'
libraries. To check whether a skeleton lists one library, test
`r"<library path in lower case>" in [name.lower() for name in talion.libraries]`.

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
