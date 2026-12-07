"""Shadow of War textures: <name>.tex, with larger mip levels in <name>.tex0
(HighMip archives) and <name>.texuhd (UHD pack) when the texture has them.

Each file is a TEXR header followed by a plain DDS file holding that file's
mip levels. The header: "TEXR", u32 version 8, u8 log2 width and u8 log2
height of the full texture, u8, u8 full mip count, 4 bytes, u16 length and the
path of the largest companion file, then a description of the full texture
(u16 width, u16 height, u16 depth, u8 mips, u8, u32 DXGI format, ...).
The kit keeps the header and the DDS header as they are and only exchanges
mip level data of the same size and format.
"""
import struct
from dataclasses import dataclass

from sowkit import bc

_CUBE_OR_VOLUME = 0x200 | 0x200000  # DDS caps2


class Unsupported(ValueError):
    """A texture the kit cannot read yet: BC4/BC5/BC6H/BC7, 16-bit, cube maps, arrays, volumes."""


@dataclass
class Texture:
    head: bytes  # TEXR header and DDS header, kept as they are
    fmt: int  # DXGI format
    width: int  # of this file's largest level
    height: int
    levels: list  # bytes per mip level, largest first


def _need(ok, why):
    if not ok:
        raise ValueError("TEX: " + why)


def _sizes(fmt, width, height, count):
    return [bc.level_size(fmt, max(1, width >> i), max(1, height >> i)) for i in range(count)]


def read(data):
    _need(data[:4] == b"TEXR" and len(data) >= 18, "not a TEXR file")
    _need(struct.unpack_from("<I", data, 4)[0] == 8, "expected TEXR version 8")
    path_length = struct.unpack_from("<H", data, 16)[0]
    at = data.find(b"DDS ", 18 + path_length)
    _need(at > 0 and len(data) >= at + 128, "no DDS image inside")
    height, width = struct.unpack_from("<II", data, at + 12)
    mips = max(1, struct.unpack_from("<I", data, at + 28)[0])
    flags, fourcc, bits, rmask, gmask, bmask = struct.unpack_from("<I4s4I", data, at + 80)
    caps2 = struct.unpack_from("<I", data, at + 112)[0]
    start = at + 128
    fmt = None
    if fourcc == b"DXT1":
        fmt = bc.BC1
    elif fourcc == b"DXT5":
        fmt = bc.BC3
    elif fourcc == b"DX10":
        fmt, arrays = struct.unpack_from("<I8xI", data, start)
        start += 20
        if arrays > 1:
            raise Unsupported("TEX: texture arrays are not supported yet")
    elif flags & 0x40 and bits == 32 and (rmask, gmask, bmask) == (0xFF0000, 0xFF00, 0xFF):
        fmt = bc.BGRA8
    if caps2 & _CUBE_OR_VOLUME:
        raise Unsupported("TEX: cube maps and volume textures are not supported yet")
    if fmt not in bc.FORMATS:
        raise Unsupported("TEX: this pixel format is not supported yet (DXGI %s)" % fmt)
    sizes = _sizes(fmt, width, height, mips)
    _need(len(data) - start == sum(sizes), "level sizes do not add up to the file")
    levels = []
    for size in sizes:
        levels.append(data[start:start + size])
        start += size
    return Texture(data[:start - sum(sizes)], fmt, width, height, levels)


def consistent(base, other):
    """Whether a .tex0/.texuhd holds larger levels of the same image as the .tex: same format and aspect,
    a power of two larger. Some game files are not (a stale .tex0 of another size); the kit leaves those."""
    scale = other.width // base.width if base.width else 0
    return (other.fmt == base.fmt and scale >= 2 and scale & (scale - 1) == 0
            and (other.width, other.height) == (base.width * scale, base.height * scale))


def write(texture):
    for i, (level, size) in enumerate(zip(texture.levels, _sizes(texture.fmt, texture.width, texture.height,
                                                                     len(texture.levels)))):
        _need(len(level) == size, "level %d holds %d bytes, needs %d" % (i, len(level), size))
    return texture.head + b"".join(texture.levels)
