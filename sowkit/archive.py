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
_CHUNK = 0x10000  # the game cuts files into 64 KiB chunks
_NONE = 0xFFFFFFFF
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


def _clean(path):
    parts = path.replace("/", "\\").split("\\")
    _need(all(part not in ("", ".", "..") for part in parts), "bad file path %r" % path)
    return "\\".join(parts)


def _chunks(data):
    """The game's chunk run, every chunk kept as is (stored == raw), which the game reads like its own.
    The game skips (-pos) & 3 padding bytes after every chunk, the last one too (ArchiveChunk_Read
    0x11DC664); a file that ends without it makes the game read past it and hang while loading."""
    out = bytearray()
    for at in range(0, len(data), _CHUNK):
        piece = data[at:at + _CHUNK]
        out += struct.pack("<II", len(piece), len(piece)) + piece
        out += bytes(-len(out) % 4)
    return bytes(out)


def write(path, files):
    """Writes {game path: bytes} as an archive laid out like the game's: folders depth first with each
    folder's children sorted, files sorted inside their folder, names compared without case."""
    paths = {}
    for name, data in files.items():
        clean = _clean(name)
        _need(clean.lower() not in paths, "file path given twice: " + clean)
        paths[clean.lower()] = (clean, bytes(data))
    shown = {"": ""}  # folder key (lower case) -> folder path as first given
    children = {"": set()}
    held = {"": []}
    for key, (clean, _) in paths.items():
        folder = key.rpartition("\\")[0]
        held.setdefault(folder, []).append(key)
        while folder not in shown:  # a new folder: link it and every new parent up to a known one
            shown[folder] = clean[:len(folder)]
            parent = folder.rpartition("\\")[0]
            children.setdefault(folder, set())
            children.setdefault(parent, set()).add(folder)
            held.setdefault(folder, [])
            folder = parent

    def sort(folders):
        # The game lists folders sorted with their separator ("dlc4\" before "dlc\") but links children
        # (first child, next sibling) in plain name order ("dlc" before "dlc4").
        return sorted(folders, key=lambda folder: folder + "\\")

    order = []

    def visit(folder):
        order.append(folder)
        for child in sort(children[folder]):
            visit(child)

    visit("")
    index = {folder: i for i, folder in enumerate(order)}

    names, offsets = bytearray(b"\0"), {"": 0}

    def name_at(text):
        if text not in offsets:
            offsets[text] = len(names)
            names.extend(text.encode("utf-8") + b"\0")
        return offsets[text]

    folder_table = bytearray()
    ordered = []
    for folder in order:
        kids = sorted(children[folder])
        parent = folder.rpartition("\\")[0]
        siblings = sorted(children[parent]) if folder else []
        after = siblings.index(folder) + 1 if folder else 0
        folder_table += _FOLDER.pack(name_at(shown[folder]), index[kids[0]] if kids else _NONE,
                                     index[siblings[after]] if after < len(siblings) else _NONE, len(held[folder]))
        ordered += sorted(held[folder], key=lambda key: key.rpartition("\\")[2])
    blobs = [_chunks(paths[key][1]) for key in ordered]
    file_names = [name_at(paths[key][0].rpartition("\\")[2]) for key in ordered]
    at = _HEADER.size + len(names) + _RECORD.size * len(ordered) + len(folder_table)
    table = bytearray()
    for key, blob, name_offset in zip(ordered, blobs, file_names):
        table += _RECORD.pack(name_offset, at, len(blob), len(paths[key][1]), 1, 9)
        at += len(blob)
    with open(path, "wb") as f:
        f.write(_HEADER.pack(b"LTAR", 4, len(names), len(order), len(ordered), 1))
        f.write(names)
        f.write(table)
        f.write(folder_table)
        for blob in blobs:
            f.write(blob)
