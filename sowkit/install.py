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


class GameRunning(OSError):
    """The game of this folder is running. It keeps the archive index it read at start, so replacing the
    archive now (Windows allows it) would make it read the new file at the old positions."""


def game_running(root):
    """Whether x64\\ShadowOfWar.exe of this game folder is running (Windows)."""
    if os.name != "nt":
        return False
    import ctypes
    import ctypes.wintypes as wt

    class Entry(ctypes.Structure):  # PROCESSENTRY32W
        _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                    ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                    ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", wt.LONG), ("dwFlags", wt.DWORD),
                    ("szExeFile", wt.WCHAR * 260)]

    exe = os.path.normcase(os.path.abspath(os.path.join(root, "x64", "ShadowOfWar.exe")))
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
    k32.OpenProcess.restype = wt.HANDLE
    snapshot = k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    entry = Entry()
    entry.dwSize = ctypes.sizeof(entry)
    found = False
    more = k32.Process32FirstW(snapshot, ctypes.byref(entry))
    while more and not found:
        if entry.szExeFile.lower() == "shadowofwar.exe":
            process = k32.OpenProcess(0x1000, False, entry.th32ProcessID)  # QUERY_LIMITED_INFORMATION
            if process:
                buffer = ctypes.create_unicode_buffer(1024)
                size = wt.DWORD(len(buffer))
                if k32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
                    found = os.path.normcase(buffer.value) == exe
                k32.CloseHandle(process)
        more = k32.Process32NextW(snapshot, ctypes.byref(entry))
    k32.CloseHandle(snapshot)
    return found


def _refuse_while_running(root):
    if game_running(root):
        raise GameRunning("close the game first: it is running from %s" % root)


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
    """files: {game path: bytes}. Replaces an earlier install of ours. Refused while the game runs."""
    _refuse_while_running(root)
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
    _refuse_while_running(root)
    listed = _list(root)
    with open(listed, "rb") as f:
        lines = f.read().splitlines(keepends=True)
    _replace(listed, b"".join(line for line in lines if not _ours(line)))
    target = os.path.join(root, ARCHIVE)
    if os.path.exists(target):
        os.remove(target)
