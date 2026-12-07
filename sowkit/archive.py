"""Shadow of War archives (.arch06, LTAR version 4): the file list and the files.

Layout: a 48-byte header {char[4] "LTAR", u32 version 4, u32 name table size,
u32 folder count, u32 file count, u32 1, 24 zero bytes}, the name table
(zero-ended strings: file base names and full folder paths, the root folder's
empty name at 0), one 30-byte record per file {u32 name offset, u64 data
offset, u64 stored size, u64 size, u8, u8 flags}, then one 16-byte record per
folder {u32 name offset, u32 first child, u32 next sibling, u32 file count}.
The file table lists each folder's files together, folders in table order.
Zero bytes may follow before the data. A file whose stored size equals its
size is kept as is; otherwise its data is a run of chunks {u32 stored, u32 raw,
data}, Oodle-compressed unless stored == raw, each chunk header 4-aligned.
"""
import ctypes
import struct
from collections import namedtuple

Entry = namedtuple("Entry", "name path offset stored size flags")
_HEADER = struct.Struct("<4s5I24x")
_RECORD = struct.Struct("<IQQQBB")
_FOLDER = struct.Struct("<4I")
_oodle = {}


def _need(ok, why):
    if not ok:
        raise ValueError("LTAR: " + why)


def entries(path):
    with open(path, "rb") as f:
        head = f.read(_HEADER.size)
        _need(len(head) == _HEADER.size, "truncated header")
        magic, version, names_size, folder_count, count, _ = _HEADER.unpack(head)
        _need(magic == b"LTAR" and version == 4, "expected version 4")
        names = f.read(names_size)
        table = f.read(_RECORD.size * count)
        folder_table = f.read(_FOLDER.size * folder_count)
    _need(len(names) == names_size and len(table) == _RECORD.size * count, "truncated file table")
    _need(len(folder_table) == _FOLDER.size * folder_count, "truncated folder table")

    def text(at):
        _need(at < names_size, "name outside the name table")
        return names[at:names.index(b"\0", at)].decode("utf-8", "replace")

    folders = [_FOLDER.unpack_from(folder_table, i * _FOLDER.size) for i in range(folder_count)]
    _need(sum(folder[3] for folder in folders) == count, "folder file counts do not match the file count")
    out = []
    for folder_name_at, _child, _sibling, files in folders:
        folder = text(folder_name_at)
        for _ in range(files):
            name_at, offset, stored, size, _one, flags = _RECORD.unpack_from(table, len(out) * _RECORD.size)
            name = text(name_at)
            out.append(Entry(name, folder + "\\" + name if folder else name, offset, stored, size, flags))
    return out


def _decompress(dll, data, size):
    fn = _oodle.get(dll)
    if fn is None:
        fn = ctypes.WinDLL(dll).OodleLZ_Decompress
        fn.restype = ctypes.c_ssize_t
        fn.argtypes = [ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_int,
                       ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_void_p,
                       ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_int]
        _oodle[dll] = fn
    dst = ctypes.create_string_buffer(size)
    got = fn(ctypes.create_string_buffer(data, len(data)), len(data), dst, size, 0, 0, 0, None, 0, None, None,
             None, 0, 3)
    _need(got == size, "Oodle could not unpack a chunk")
    return dst.raw[:size]


def read(path, entry, oodle=None):
    """A file's bytes. oodle: the game's oo2core_5_win64.dll, needed only for compressed chunks."""
    with open(path, "rb") as f:
        f.seek(entry.offset)
        blob = f.read(entry.stored)
    _need(len(blob) == entry.stored, "truncated data of " + entry.name)
    if entry.stored == entry.size:
        return blob
    out = bytearray()
    at = 0
    while len(out) < entry.size:
        _need(at + 8 <= len(blob), "truncated chunk in " + entry.name)
        stored, raw = struct.unpack_from("<II", blob, at)
        chunk = blob[at + 8:at + 8 + stored]
        at = (at + 8 + stored + 3) & ~3
        if stored < raw:
            _need(oodle is not None, entry.name + " is compressed and the Oodle library was not found")
            out += _decompress(oodle, chunk, raw)
        else:
            out += chunk
    _need(len(out) == entry.size, "size mismatch in " + entry.name)
    return bytes(out)
