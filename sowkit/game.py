"""The game's files: every archive x64\\default.archcfg lists, in its order
("file search order is from the bottom up", so a later archive wins), indexed
by full path (folder\\name; the same base name in two folders is two files).
Paths compare without case. The loose folder the list also names (..\\Game) is
searched last by the game and holds no models or animations, so it is left out.
"""
import os
import re

from sowkit import archive


class Game:
    def __init__(self, root, mod=True):
        """mod=False leaves the kit's installed archive out: the game's own files, to build a mod from."""
        from sowkit import install
        x64 = os.path.join(root, "x64")
        with open(os.path.join(x64, "default.archcfg"), encoding="utf-8", errors="replace") as f:
            listed = [line.strip() for line in f]
        self.archives = []
        for line in listed:
            if line.startswith(";") or not line.lower().endswith(".arch06"):
                continue
            if not mod and os.path.basename(line).lower() == install.ARCHIVE.lower():
                continue
            path = os.path.normpath(os.path.join(x64, line))
            if os.path.isfile(path) and path not in self.archives:
                self.archives.append(path)
        self.files = {}
        for path in self.archives:
            for entry in archive.entries(path):
                self.files[entry.path.lower()] = (path, entry)
        dll = os.path.join(x64, "oo2core_5_win64.dll")
        self.oodle = dll if os.path.isfile(dll) else None

    def find(self, pattern):
        rx = re.compile(pattern, re.I)
        return sorted((entry.path for _, entry in self.files.values() if rx.search(entry.path)), key=str.lower)

    def where(self, path):
        return self.files[path.lower()][0]

    def read(self, path):
        holder, entry = self.files[path.lower()]
        return archive.read(holder, entry, self.oodle)
