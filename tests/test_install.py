"""Self-check of sowkit.archive.write and sowkit.install.
usage: test_install.py [game folder]  (or SOW_GAME; the game folder is only read)"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
from sowkit import archive, game, install  # noqa: E402

NONE = 0xFFFFFFFF


def layout(path):
    """An archive's folders as (name, first child, next sibling, file count) and its file paths in table order."""
    with open(path, "rb") as f:
        _, _, names_size, folders, files, _ = struct.unpack_from("<4s5I", f.read(48))
        names = f.read(names_size)
        f.read(30 * files)
        table = [struct.unpack("<4I", f.read(16)) for _ in range(folders)]
    text = lambda at: names[at:names.index(0, at)].decode()  # noqa: E731
    return [(text(n), c, s, k) for n, c, s, k in table], [e.path for e in archive.entries(path)]


def padded_to_the_end(path, limit=None):
    """How the game reads a file (ArchiveChunk_Read): (-pos) & 3 padding after every chunk, the last one too.
    Returns the paths whose stored size does not end exactly there (the game would read past them and hang)."""
    wrong = []
    with open(path, "rb") as f:
        for e in archive.entries(path)[:limit]:
            if e.stored == e.size:
                continue
            f.seek(e.offset)
            blob = f.read(e.stored)
            at = total = 0
            while total < e.size:
                stored, raw = struct.unpack_from("<II", blob, at)
                total += raw
                at += 8 + stored
                at += -at & 3
            if at != e.stored:
                wrong.append(e.path)
    return wrong


big = bytes(range(256)) * 700  # 179,200 bytes: three 64 KiB chunks
files = {"characters\\b\\Zed.tex": b"z", "characters\\b\\alpha.tex": b"a", "characters\\a\\x.skel": big,
         "top.txt": b"top", "anims\\b\\x.skel": b"other", "empty.bin": b""}

with tempfile.TemporaryDirectory() as root:
    out = os.path.join(root, "Mine.Arch06")
    archive.write(out, files)
    folders, paths = layout(out)
    # Folders: root first, then depth first with each folder's children sorted; files sorted inside each folder.
    assert [f[0] for f in folders] == ["", "anims", "anims\\b", "characters", "characters\\a", "characters\\b"], folders
    assert folders[0][1:] == (1, NONE, 2) and folders[1][1:] == (2, 3, 0) and folders[3][1:] == (4, NONE, 0), folders
    assert folders[4][1:] == (NONE, 5, 1) and folders[5][1:] == (NONE, NONE, 2), folders
    assert paths == ["empty.bin", "top.txt", "anims\\b\\x.skel", "characters\\a\\x.skel", "characters\\b\\alpha.tex",
                     "characters\\b\\Zed.tex"], paths
    entries = {e.path: e for e in archive.entries(out)}
    for name, data in files.items():
        assert archive.read(out, entries[name]) == data, name
    with open(out, "rb") as f:
        f.seek(entries["characters\\a\\x.skel"].offset)
        first = struct.unpack("<II", f.read(8))
    assert first == (65536, 65536) and entries["characters\\a\\x.skel"].flags == 9  # kept as is, like the game's
    assert padded_to_the_end(out) == [], padded_to_the_end(out)  # "top.txt": its chunk ends at 11, padded to 12
    # The game lists folders sorted with their trailing separator ("dlc4\" before "dlc\", '4' < '\'), but
    # links each folder's children in plain name order (first child "dlc", whose next sibling is "dlc4").
    archive.write(out, {"bundles\\dlc\\a.bndl": b"1", "bundles\\dlc4\\b.bndl": b"2"})
    assert layout(out)[0] == [("", 1, NONE, 0), ("bundles", 3, NONE, 0), ("bundles\\dlc4", NONE, NONE, 1),
                              ("bundles\\dlc", NONE, 2, 1)], layout(out)[0]
    for bad in ("..\\escape.tex", "a\\..\\b.tex", "folder\\", ""):
        try:
            archive.write(os.path.join(root, "bad.Arch06"), {bad: b"x"})
        except ValueError:
            pass
        else:
            raise AssertionError("wrote a bad path: %r" % bad)

    # Installing: our archive in the game folder, one line at the bottom of the list, a backup of the list.
    gamedir = os.path.join(root, "game")
    os.makedirs(os.path.join(gamedir, "x64"))
    original = "..\\Game\r\n; file search order is from the bottom up\r\n..\\Base.Arch06\r\n"
    with open(os.path.join(gamedir, "x64", "default.archcfg"), "w", newline="") as f:
        f.write(original)
    archive.write(os.path.join(gamedir, "Base.Arch06"), {"characters\\a\\x.skel": b"game", "keep.txt": b"keep"})
    # While the game of that folder runs (a stand-in: Windows' ping copied as x64\ShadowOfWar.exe), installing
    # and uninstalling are refused: the running game keeps the archive index it read at start.
    if os.name == "nt":
        stand_in = os.path.join(gamedir, "x64", "ShadowOfWar.exe")
        shutil.copyfile(os.path.join(os.environ["SystemRoot"], "System32", "PING.EXE"), stand_in)
        running = subprocess.Popen([stand_in, "-n", "30", "127.0.0.1"], stdout=subprocess.DEVNULL)
        try:
            assert install.game_running(gamedir)
            for action in (lambda: install.install(gamedir, {"a.txt": b"a"}), lambda: install.uninstall(gamedir)):
                try:
                    action()
                except install.GameRunning:
                    pass
                else:
                    raise AssertionError("changed the mod while the game runs")
        finally:
            running.kill()
            running.wait()
        assert not install.game_running(gamedir) and not os.path.exists(os.path.join(gamedir, install.ARCHIVE))
    assert not install.installed(gamedir)
    install.install(gamedir, {"Characters\\A\\x.skel": b"mod"})
    install.install(gamedir, {"Characters\\A\\x.skel": b"mod"})  # a second install replaces, never adds a line
    with open(os.path.join(gamedir, "x64", "default.archcfg"), newline="") as f:
        listed = f.read()
    assert listed == original + install.LINE + "\r\n", repr(listed)
    with open(os.path.join(gamedir, "x64", "default.archcfg" + install.BACKUP), newline="") as f:
        assert f.read() == original
    g = game.Game(gamedir)
    assert install.installed(gamedir) and g.read("characters\\a\\x.skel") == b"mod" and g.read("keep.txt") == b"keep"
    # The game's own files while the mod is installed: what a mod is built from, never its own output.
    assert game.Game(gamedir, mod=False).read("characters\\a\\x.skel") == b"game"
    install.uninstall(gamedir)
    with open(os.path.join(gamedir, "x64", "default.archcfg"), newline="") as f:
        assert f.read() == original
    assert not install.installed(gamedir) and not os.path.exists(os.path.join(gamedir, install.ARCHIVE))
    assert game.Game(gamedir).read("characters\\a\\x.skel") == b"game"

# The game's own layout: rebuilding a real archive from its file list gives the same folder table and order.
folder = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SOW_GAME", "")
if folder and os.path.isfile(os.path.join(folder, "x64", "default.archcfg")):
    checked = 0
    archives = game.Game(folder).archives
    for name in ("Patch_13.Arch06", "HighMip.Arch06"):  # the game's own files follow the padding rule
        assert padded_to_the_end(os.path.join(folder, name), 2000) == [], name
    with tempfile.TemporaryDirectory() as root:
        for real in archives:
            want_folders, want_paths = layout(real)
            out = os.path.join(root, "rebuilt.Arch06")
            archive.write(out, {p: b"" for p in want_paths})
            got_folders, got_paths = layout(out)
            name = os.path.basename(real)
            assert [f[0].lower() for f in got_folders] == [f[0].lower() for f in want_folders], name
            assert [f[1:] for f in got_folders] == [f[1:] for f in want_folders], name
            assert [p.lower() for p in got_paths] == [p.lower() for p in want_paths], name
            checked += len(want_paths)
    print("archive.write, install.py: ok (same layout as all %d game archives, %d files)" % (len(archives), checked))
else:
    print("archive.write, install.py: ok (no game folder given, skipped the comparison with the game)")
