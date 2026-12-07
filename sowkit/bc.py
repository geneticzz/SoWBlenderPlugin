"""Block compression the game's character and weapon textures use: BC1 (DXT1,
DXGI 71) and BC3 (DXT5, DXGI 77), plus plain BGRA8 (DXGI 87). Images are numpy
uint8 arrays shaped (height, width, 4), RGBA, top row first.

The encoder puts each 4x4 block's two end colours on the block's main colour
axis (principal axis) and picks the nearest of the four palette colours per
pixel. BC1 is written opaque (four-colour blocks).
"""
import numpy as np

BC1, BC3, BGRA8 = 71, 77, 87
FORMATS = {BC1: "BC1 (DXT1)", BC3: "BC3 (DXT5)", BGRA8: "BGRA8"}
_BLOCK = {BC1: 8, BC3: 16}
_CHUNK = 32768  # blocks per encoding step, to bound memory on 4K textures
_PIXEL = np.arange(16)


def level_size(fmt, width, height):
    if fmt == BGRA8:
        return width * height * 4
    return max(1, (width + 3) // 4) * max(1, (height + 3) // 4) * _BLOCK[fmt]


def _rgb565(c):
    r, g, b = (c >> 11) & 31, (c >> 5) & 63, c & 31
    return np.stack([(r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)], -1)


def _palette(c0, c1, four):
    """The four colours a block can use (RGBA, int32), as a decoder builds them."""
    p0, p1 = _rgb565(c0), _rgb565(c1)
    four = four | (c0 > c1)  # BC3 colour blocks always have four colours
    pal = np.empty((len(c0), 4, 4), np.int32)
    pal[:, :, 3] = 255
    pal[:, 0, :3], pal[:, 1, :3] = p0, p1
    pal[:, 2, :3] = np.where(four[:, None], (2 * p0 + p1) // 3, (p0 + p1) // 2)
    pal[:, 3, :3] = np.where(four[:, None], (p0 + 2 * p1) // 3, 0)
    pal[:, 3, 3] = np.where(four, 255, 0)
    return pal


def _alpha_palette(a0, a1):
    k = np.arange(1, 7)
    eight = (a0 > a1)[:, None]
    steps8 = ((7 - k) * a0[:, None] + k * a1[:, None] + 3) // 7
    steps6 = ((5 - k[:4]) * a0[:, None] + k[:4] * a1[:, None] + 2) // 5
    six = np.concatenate([steps6, np.zeros((len(a0), 1), np.int32), np.full((len(a0), 1), 255, np.int32)], 1)
    return np.concatenate([a0[:, None], a1[:, None], np.where(eight, steps8, six)], 1)


def _colour_blocks(raw, four):
    c0 = raw[:, 0].astype(np.int32) | raw[:, 1].astype(np.int32) << 8
    c1 = raw[:, 2].astype(np.int32) | raw[:, 3].astype(np.int32) << 8
    bits = raw[:, 4:8].copy().view("<u4")[:, 0].astype(np.int64)
    index = (bits[:, None] >> (2 * _PIXEL)) & 3
    return np.take_along_axis(_palette(c0, c1, np.full(len(raw), four)), index[:, :, None], 1)


def _alpha_blocks(raw):
    a0, a1 = raw[:, 0].astype(np.int32), raw[:, 1].astype(np.int32)
    bits = np.zeros(len(raw), np.uint64)
    for k in range(6):
        bits |= raw[:, 2 + k].astype(np.uint64) << np.uint64(8 * k)
    index = ((bits[:, None] >> (3 * _PIXEL).astype(np.uint64)) & np.uint64(7)).astype(np.int64)
    return np.take_along_axis(_alpha_palette(a0, a1), index, 1)


def decode(fmt, data, width, height):
    size = level_size(fmt, width, height)
    if len(data) < size:
        raise ValueError("texture level holds %d bytes, needs %d" % (len(data), size))
    if fmt == BGRA8:
        return np.frombuffer(data, np.uint8, size).reshape(height, width, 4)[..., [2, 1, 0, 3]].copy()
    bw, bh = max(1, (width + 3) // 4), max(1, (height + 3) // 4)
    raw = np.frombuffer(data, np.uint8, size).reshape(-1, _BLOCK[fmt])
    if fmt == BC1:
        pixels = _colour_blocks(raw, False)
    else:
        pixels = _colour_blocks(raw[:, 8:], True)
        pixels[:, :, 3] = _alpha_blocks(raw[:, :8])
    image = pixels.reshape(bh, bw, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(bh * 4, bw * 4, 4)
    return image[:height, :width].astype(np.uint8)


def _encode_colour(px):
    """px: (n, 16, 3) float32 -> (n, 8) uint8 colour blocks."""
    mean = px.mean(1)
    d = px - mean[:, None]
    cov = np.einsum("nki,nkj->nij", d, d)
    axis = np.ones((len(px), 3), np.float32)
    for _ in range(8):  # power iteration towards the main axis
        axis = np.einsum("nij,nj->ni", cov, axis)
        norm = np.linalg.norm(axis, axis=1, keepdims=True)
        axis = np.where(norm > 1e-6, axis / np.maximum(norm, 1e-6), 0.57735)
    t = np.einsum("nki,ni->nk", d, axis)
    ends = [np.clip(mean + axis * t.max(1)[:, None], 0, 255), np.clip(mean + axis * t.min(1)[:, None], 0, 255)]
    c0, c1 = [((np.rint(e[:, 0] * 31 / 255).astype(np.int32) << 11) | (np.rint(e[:, 1] * 63 / 255).astype(np.int32) << 5)
               | np.rint(e[:, 2] * 31 / 255).astype(np.int32)) for e in ends]
    c0, c1 = np.maximum(c0, c1), np.minimum(c0, c1)  # c0 > c1 keeps four colours
    pal = _palette(c0, c1, np.ones(len(px), bool))[:, :, :3].astype(np.float32)
    index = ((px[:, :, None, :] - pal[:, None, :, :]) ** 2).sum(-1).argmin(-1)
    index[c0 == c1] = 0  # one colour only: never the transparent fourth entry
    bits = (index.astype(np.uint32) << (2 * _PIXEL).astype(np.uint32)).sum(1).astype("<u4")
    out = np.empty((len(px), 8), np.uint8)
    out[:, 0], out[:, 1], out[:, 2], out[:, 3] = c0 & 255, c0 >> 8, c1 & 255, c1 >> 8
    out[:, 4:8] = bits.view(np.uint8).reshape(-1, 4)
    return out


def _encode_alpha(a):
    """a: (n, 16) int32 -> (n, 8) uint8 alpha blocks (eight-step mode)."""
    a0, a1 = a.max(1), a.min(1)
    index = np.abs(a[:, :, None] - _alpha_palette(a0, a1)[:, None, :]).argmin(-1)
    index[a0 == a1] = 0
    bits = (index.astype(np.uint64) << (3 * _PIXEL).astype(np.uint64)).sum(1)
    out = np.empty((len(a), 8), np.uint8)
    out[:, 0], out[:, 1] = a0, a1
    for k in range(6):
        out[:, 2 + k] = (bits >> np.uint64(8 * k)) & np.uint64(255)
    return out


def encode(fmt, rgba):
    height, width = rgba.shape[:2]
    if fmt == BGRA8:
        return np.ascontiguousarray(rgba[..., [2, 1, 0, 3]]).tobytes()
    bh, bw = max(1, (height + 3) // 4), max(1, (width + 3) // 4)
    padded = np.pad(rgba, ((0, bh * 4 - height), (0, bw * 4 - width), (0, 0)), mode="edge")
    blocks = padded.reshape(bh, 4, bw, 4, 4).transpose(0, 2, 1, 3, 4).reshape(-1, 16, 4)
    out = []
    for at in range(0, len(blocks), _CHUNK):
        part = blocks[at:at + _CHUNK]
        colour = _encode_colour(part[:, :, :3].astype(np.float32))
        out.append(colour if fmt == BC1 else np.concatenate([_encode_alpha(part[:, :, 3].astype(np.int32)), colour], 1))
    return np.concatenate(out).tobytes()


def mips(rgba, count=None):
    """The mip levels of an image, top first: each the 2x2 average of the one above, down to 1x1."""
    levels = [rgba]
    while levels[-1].shape[0] > 1 or levels[-1].shape[1] > 1:
        if count is not None and len(levels) == count:
            break
        h, w = levels[-1].shape[:2]
        nh, nw = max(1, h // 2), max(1, w // 2)
        levels.append(np.rint(levels[-1].reshape(nh, h // nh, nw, w // nw, 4).mean(axis=(1, 3))).astype(np.uint8))
    return levels[:count] if count else levels
