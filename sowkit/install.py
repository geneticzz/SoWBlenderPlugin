"""Putting a mod into the game: our files go into one archive next to the
game's own (SoWModKit.Arch06), listed on the last line of x64\\default.archcfg.
The game searches that list from the bottom up, so our files win over the
game's. The list is copied once to default.archcfg.modkit-backup before we
first change it; uninstalling takes our line out again and removes the archive.
"""
import os
import shutil

from sowkit import archive

ARCHIVE = "SoWModKit.Arch06"
LINE = "..\\" + ARCHIVE  # entries are relative to x64; the game does not trim lines
BACKUP = ".modkit-backup"


def _list(root):
    return os.path.join(root, "x64", "default.archcfg")


def _replace(path, data):
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)


def _ours(line):
    return line.rstrip(b"\r\n") == LINE.encode()


def installed(root):
    with open(_list(root), "rb") as f:
        return any(_ours(line) for line in f.read().splitlines(keepends=True))


def install(root, files):
    """files: {game path: bytes}. Replaces an earlier install of ours."""
    target = os.path.join(root, ARCHIVE)
    archive.write(target + ".tmp", files)
    os.replace(target + ".tmp", target)
    listed = _list(root)
    if not os.path.exists(listed + BACKUP):
        shutil.copyfile(listed, listed + BACKUP)
    with open(listed, "rb") as f:
        data = f.read()
    if not any(_ours(line) for line in data.splitlines(keepends=True)):
        newline = b"\r\n" if b"\r\n" in data else b"\n"
        if data and not data.endswith((b"\n", b"\r")):
            data += newline
        _replace(listed, data + LINE.encode() + newline)


def uninstall(root):
    listed = _list(root)
    with open(listed, "rb") as f:
        lines = f.read().splitlines(keepends=True)
    _replace(listed, b"".join(line for line in lines if not _ours(line)))
    target = os.path.join(root, ARCHIVE)
    if os.path.exists(target):
        os.remove(target)
