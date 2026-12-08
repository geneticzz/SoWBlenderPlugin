# Notes on the game's files and code

What we found while building the kit, so nobody has to find it twice. Facts
marked "not checked" or "likely" are open. Function addresses are for the
Steam build of December 2026, image base 0 (as an IDA database rebased to 0
shows them). Other builds (GOG, later patches) move them.

## Archives (.arch06, LTAR 4)

- Header 48 bytes: `"LTAR"`, u32 version 4, u32 name table size, u32 folder
  count, u32 file count, u32 always 1, 24 zero bytes. Then the name table
  (zero-ended strings: file base names and full folder paths, the root
  folder's empty name at offset 0), one 30-byte record per file (u32 name
  offset, u64 data offset, u64 stored size, u64 size, u8, u8 flags), and one
  16-byte record per folder (u32 name offset, u32 first child folder, u32
  next sibling folder, u32 file count; 0xFFFFFFFF for none). The file table
  lists each folder's files together, folders in table order, and the counts
  add up to the file count. Zero bytes may follow before the first file's
  data.
- A file whose stored size equals its size is kept as is. Otherwise its data
  is a run of chunks `{u32 stored, u32 raw, data}`. A chunk is Oodle-compressed
  when stored < raw, kept as is when stored == raw. After every chunk, the
  last one too, come `(-pos) & 3` zero bytes (pos counted from the start of
  the file's data), and the stored size includes them. `ArchiveChunk_Read`
  (0x11DC664) reads them; if a file ends without the last padding, the
  game's stream read (`ArchiveStream_Read`, 0x11DC940) spins forever and the
  loading screen never ends. Every game file follows this rule.
- In the game's archives every file is chunked (all 479,087 records have the
  u8 set to 1 and flags 9). Chunks hold 64 KiB of the file each. Most are
  Oodle Kraken (they start with `8C 06`); some are kept as is, stored ==
  raw (sampled: 1,262 of 63,809 chunks). So the game reads chunks that are
  not compressed, and our writer keeps every chunk as is.
- Oodle comes with the game: `x64\oo2core_5_win64.dll`,
  `OodleLZ_Decompress`. Writing an archive needs no compressor.
- Order, as the game writes it: the folder table is depth first, sorted by
  folder path *with* its trailing separator (`bundles\dlc4\` before
  `bundles\dlc\`, since `4` < `\`), but each folder's first-child and
  next-sibling links follow plain name order (`dlc`, then `dlc4`). Files are
  sorted by name inside their folder. Our writer rebuilds the folder table
  and file order of all 69 game archives exactly.
- A file's path is its folder's path plus its base name, for example
  `characters\modelcharacters\player\base\player_base.skel`. Base names are
  not unique: 43,493 of them occur in more than one folder (mostly world
  bundles and textures), so files are told apart by path.
- Every patch archive has an `_LC` twin listed right after it, with nearly
  the same files (Patch_DLC4: 2,643 shared names, 2,640 the same size).
- 69 archives, 479,087 records, 424,559 distinct paths. Reading every file
  and folder table takes about a second, so the kit keeps no cache.

## The archive list (x64\default.archcfg)

Read by `ArchCfg_Load` (0x1203BC0) and `ArchCfg_ParseLines` (0x1203A98):

- One entry per line (CR, LF or CRLF). A line starting with `;` is a
  comment. Lines are not trimmed: a trailing space becomes part of the path.
  At most 1023 characters per line.
- Each entry becomes a location (`ArchCfg_AddLocation`, 0x1197464) appended
  to `g_ArchCfgLocations` (0x2A55CB8), so the list order is kept. The file's
  own comment says the search runs from the bottom up: the last archive that
  holds a name wins. Armor mods install by adding their archive at the bottom.
  The kit reads files the same way. Checked in the game (December 2026): an
  archive written by the kit and listed on the last line replaces the game's
  own file (a changed credits file showed up in the game's credits).
- The list also names the loose folder `..\Game` (cinematics, interface,
  sound live there as plain files).
- How the kit installs a mod: its files go into `SoWModKit.Arch06` in the
  game folder, and the line `..\SoWModKit.Arch06` goes at the very bottom of
  the list. The list is copied to `default.archcfg.modkit-backup` the first
  time. Uninstall takes the line out and deletes the archive. A game update
  that rewrites the list drops the line (the mod is then simply off).
- Command line: `-archcfg <file>` replaces `default.archcfg`
  (`ArchCfg_GetPath`, 0x1196FE0). `-arch <file>` mounts one more archive
  before the list is read (`FileSys_Init`, 0x119717C). Where `-arch` ranks
  against the list: not checked.

## Credits (.cred)

- `interface\bundles\credits\credits_1.cred` and `credits_2.cred`: UTF-16 LE
  text with a byte order mark, CRLF lines. A digit at the start of a line is
  a style marker; `2` is the large heading style (a line `2SOW MOD KIT WORKS`
  showed in the heading font).

## Textures (.tex, .tex0, .texuhd)

- A texture is `<name>.tex`, plus, when the game has larger levels,
  `<name>.tex0` (HighMip archives) and `<name>.texuhd` (UHD archives). In the
  game: 14,147 `.tex`, 9,371 `.tex0`, 1,378 `.texuhd` (and `.texa`,
  `.texa0`, `.texauhd` for texture arrays).
- Each file: `"TEXR"`, u32 version 8, u8 log2 width and u8 log2 height of
  the full texture, u8, u8 full mip count, 4 bytes, u16 length and the path
  of the largest companion (the `.tex0` or `.texuhd` when there is one,
  otherwise the file itself), then a description of the full texture: u8 3,
  u16 width, u16 height, u16 depth, u8 mip count, u8, u32 DXGI format, and 10
  bytes not decoded yet. Then a plain DDS file holding the levels this file
  has.
- Example, Talion's ranger sword T1 diffuse: `.tex` 512 x 1024 (11 levels,
  DDS at byte 120), `.tex0` 1024 x 2048 (3 levels); the header says the full
  texture is 1024 x 2048. The `.tex0` starts a level above the `.tex` and
  overlaps it.
- Formats (every 10th `.tex`): R16 (DXGI 56, terrain) 701, BGRA8 (87) 493,
  BC3/DXT5 (77) 113, BC1/DXT1 (71) 75, BC4, BC6H and BC7 one each. Character
  and weapon textures are BC1 (diffuse, masks) and BC3 (normal maps).
- Some `.tex0` do not belong to their `.tex`: the four Rhovanion swords'
  `.tex0` are 1024 x 1024 while the `.tex` is 512 x 1024 and its header says
  1024 x 2048. The kit treats a companion as part of a texture only when it
  is the same image a power of two larger, in the same format, and leaves
  the others alone. Which file the game shows then: not checked.
- Checked in the game (December 2026): Talion's sword textures re-encoded by
  the kit (gold tint, new mip levels in `.tex`, `.tex0` and `.texuhd`) show
  in the world with their detail, and saves load normally.
- The kit exchanges level data of the same size and format and keeps both
  headers as they are. Changing a texture's size would need the header
  fields above rewritten; not done yet.

## Models (.mesh, MMSH 17)

- The kit reads and writes models through the bundled Monstey Mesh
  Publisher. A model imported without its `.skel` and written back through
  Monstey's native export unchanged comes out byte for byte (checked on
  `player_rangerswordt1.mesh`, 114,117 bytes).
- Renaming the imported bones also renames their vertex groups, and Monstey
  then treats the model as edited and rebuilds it (138,750 bytes for the same
  sword). Keep Monstey's bone names (`Bone_HK_nnn`); each bone's `.skel` index
  is in its `Monstey_native_source_index` property.
- A model's skeleton sits next to it with the same name (for example
  `player_rangerswordt1.skel`, 3 bones).
- Checked in the game (December 2026): all 28 of Talion's sword models,
  scaled by 1.3 in Blender and written through Monstey's native export (with
  a recalculated tangent frame), show in the world; the sheathed blade
  sticks out of its unchanged scabbard. Saves load normally.

## Skeletons (.skel, SKEL 17)

- 96-byte header (`<4s17I6f>`: [3] string table size, [7] library count,
  [8] table count, [10] bone count, six floats of bounds), [8] tables of
  `{u32 n, n x 14 bytes}`, the marker `0xDCDCFF00`, the strings (bone names
  and `.anix` paths), then 37-byte bones in depth-first order: u32 name
  offset, u8 active, 3 floats translation, 4 floats rotation (x y z w), u32
  child count.
- The bind pose is global (model space), not relative to the parent.
- The `.anix` paths are the animation libraries the skeleton may play.
  `player_base.skel` lists 2,768, `orc_base.skel` 3,363. The game builds a
  character's animation bank from this list once (`AnimBank_Build`,
  0x65F6BC, through `AnimBank_AddPacks`, 0x57F394) and refuses to add packs
  later. A new library therefore has to be in the list (or added while the
  bank is built).
- Monstey Mesh Publisher rejects `player_body_talion.skel` and
  `player_base.skel` against Talion's mesh: its bind check allows 2e-5, the
  files differ by 7e-5 (one finger) and 0.0007 cm. Rounding noise; import the
  mesh without the `.skel` and name the bones from it afterwards.

## Animations (.anix, ANIX 44)

The public specification (https://github.com/LordMonstey/sow-anix-format)
covers the format. Where the game's own files differ from it:

- Some libraries pad the payload before the metadata.
- Clip names are cut at 47 characters, but the clip directory keeps the hash
  of the full name.
- One benchmark library has no footer (footer offset 0).
- Event text is not always UTF-8; read it as latin-1.

Rules our writer follows that the specification leaves open (read off the
game's files):

- The footer stream header is `{h0..h5, 0, 0 0 0, 0 0 0 1, 0, 0}` (41
  bytes). The stream ends with 12 zero bytes, which h5 counts.
- Footer markers are the clip's STRI events (tag = the library's event
  index) plus 0xFF start and end markers. Footer frames are the 30 fps grid
  (`floor(k * 100 / 3)` ms) merged with the marker times.
- Segment offsets are 16 bit, so every segment stays under 64 KiB.
- The channel table must be sorted the way the game keeps it: groups by
  type hash (Pos 0x00CE66FC, event 0x210C8F5A, Rotation 0x27436396), bone
  hashes ascending inside a group, and Pos and Rotation listing the same
  bones. All 1,664 libraries of the game do this. `Anix_Load` (0x480AEC)
  stores each channel as `{bone hash, type hash}`, one 64-bit key sorted
  that way. A library with the table out of order loads without error, but
  nothing in it plays: both sides of an execution stood in the bind pose,
  the game's own clips of that library too (in game, 2026-12-08). When the
  kit extends a library it keeps the library's own bone list.
- Every library starts with a `bind` clip (hash 0x5CFA71ED) built from the
  skeleton, with a position and a rotation for every listed bone.
- Track values are relative to the parent bone and absolute (not offsets from
  the bind pose). Composing the bind clip along the hierarchy gives the
  skeleton's global bind back (within 0.0001 / 0.04 cm).
- The reader decodes all 1,837 libraries of the game (19,124 clips) without
  error. Codecs the specification does not describe (AV01, CAF4, UA*/US*)
  are skipped.

## Paired moves (executions)

- The two clips of a pair share one space: the victim's root bone (`Null`)
  at the origin, the attacker placed against it (Talion starts 87.5 cm in
  front, z = -87.5).
- The victim dies on the attacker clip's `APPLYDAMAGE` event. Talion's
  execution attack always carries instant-kill damage. Some game clips have
  no such hit and the victim flees or kneels.
- Example `PL_Bip_Sync_InstaKill_F_BellyStab` (in
  `pl_sync_chordkill_front.anix`) with `Bip_PL_Sync_InstaKill_F_BellyStab`
  (in `orc_sync_chordkill.anix`): 3,166 ms, stab at frames 8-9,
  `APPLYDAMAGE` at 1,933 ms (frame 58), the sword passes through at frames
  60-61.
- Both clips must be in the characters' animation sets, or the execution
  freezes. `CombatSync_Setup` (0xFBAC4) checks them through
  `Character_GetAnimSet` (0x190F3C): clip map at `*(set+0x1C0)` -> +80 (null
  means any clip) -> +176 -> map at +48. The map, like the bank's
  (`AnimBank_FindClip`, 0x260548), is 24-byte buckets (hash % count) of
  12-byte entries sorted by hash; the `bind` hash has its own bucket at +48.
- Execution choice is data: an attack's AnimationData names a
  Combat/AttackAnimOverride whose entries hold weighted clip pairs (attacker
  clip name, victim clip name).
- To see which clips a paired move really plays: `SyncAction_Start`
  (0xFB268) calls `SyncAction_Setup` (0xFB668), which calls
  `CombatSync_Setup` from two places (likely one per side). Right after
  its first call, at
  0xFBAE9, RAX points at the clip name; at 0xFBB1A, AL says whether the
  clip was found in the character's set.

## Debugging the running game

- The game patches `ntdll!DbgUiRemoteBreakin` with `ret`, so a debugger
  that attaches gets no initial break and `DebugBreakProcess` does nothing.
  Attaching itself works.
- One of its threads is hidden from debuggers (`ThreadHideFromDebugger`).
  Never put a hardware breakpoint on that thread: a hit nobody handles
  crashes the game. Every other thread takes hardware breakpoints fine
  (28,000 hits in 3 s on `AnimBank_FindClip` without trouble).
- Before detaching, clear the debug registers on every thread (suspend,
  clear, resume) or a later hit crashes the game.

## Blender

- Axes: Blender = (x, -z, y) / 100 of game centimetres, Y up in the game,
  Z up in Blender (the same conversion Monstey uses).
- Talion's weapon bone `R_Weapon` sits exactly at the game's bind. A weapon
  mesh (for example `player_rangerswordt1.mesh`) put on it unchanged is held
  the way the game holds it. The blade runs along the mesh's local +Z, 1.05 m.

## Game functions named so far

| Address | Name | What it does |
|---|---|---|
| 0x119717C | FileSys_Init | mounts `-arch` archives, then reads and mounts the archive list |
| 0x1196FE0 | ArchCfg_GetPath | `default.archcfg` or the `-archcfg` argument |
| 0x1203BC0 | ArchCfg_Load | reads the archive list file |
| 0x1203A98 | ArchCfg_ParseLines | line rules above |
| 0x1197464 | ArchCfg_AddLocation | one location per entry, appended in order |
| 0x11972C8 | ArchCfg_MountInLocations | mounts a name in every location, in list order |
| 0xC34960 | ArchCfg_PrioritySlot | priority slot for a location index |
| 0x2A55CB8 | g_ArchCfgLocations | the location vector |
| 0x11DC5E4 | ArchiveFile_ReadChunks | reads an archived file chunk by chunk |
| 0x11DC664 | ArchiveChunk_Read | one chunk: header, Oodle or plain copy, padding |
| 0x11DC940 | ArchiveStream_Read | copies bytes from the file stream; spins past the end |
| 0x1D938B0 | pOodleLZ_Decompress | the Oodle function the game loads at start |
| 0x819104 | Fatal_Crash | retail assert: crashes on purpose |
| 0x65F6BC | AnimBank_Build | builds a character's animation bank from its skeleton |
| 0x57F394 | AnimBank_AddPacks | one 56-byte record per library (path +32, flag +48) |
| 0x260548 | AnimBank_FindClip | finds a clip by name hash in a bank |
| 0x190F3C | Character_GetAnimSet | a character's animation set |
| 0xFBAC4 | CombatSync_Setup | sets up a paired attack |
| 0xFB268 | SyncAction_Start | starts a paired move |
| 0xFB668 | SyncAction_Setup | prepares a paired move, calls CombatSync_Setup |
| 0x480AEC | Anix_Load | loads an .anix library, channel table as sorted 64-bit keys |
| 0x199CB4 | Skeleton_BuildTrackRequests | a Pos and a Rotation request per skeleton bone |
| 0x6D5B30 | SkeletonMap_Finish | pairs a part skeleton's bones with the base skeleton |
