"""Shadow of War animation libraries (.anix, ANIX version 44): reading and writing.

Written from the community specification of the format,
https://github.com/LordMonstey/sow-anix-format (text under CC BY 4.0); the
section numbers below are its sections. Times are ticks (milliseconds),
rotations quaternions (x, y, z, w), translations centimetres, game axes (Y up).
"""
import math
import struct
from dataclasses import dataclass, field

CHAR_MAP = bytes.fromhex(
    "0000000000000000000000000000000000000000000000000000000000000000"
    "253a333c3d3e403242434128362737341b1c1d1e1f2021222324313038293935"
    "3b0102030405060708090a0b0c0d0e0f101112131415161718191a2c2a2d3f26"
    "440102030405060708090a0b0c0d0e0f101112131415161718191a2e2b2f4500")


def name_hash(name):
    """The game's case-insensitive 32-bit name hash (section 1)."""
    h = 0
    for c in name.encode("ascii"):
        h = (h * 0x397 + CHAR_MAP[c]) & 0xFFFFFFFF
    return h


ROTATION, POSITION, EVENT_CHANNEL = name_hash("Rotation"), name_hash("Pos"), 0x210C8F5A
TEXT = "latin-1"  # names and events are bytes; a few native events are not UTF-8
LITH, KEYSTRING, BIND = name_hash("LITH"), name_hash("KeyString"), name_hash("bind")
_SQRT2, _SQRT_HALF = math.sqrt(2.0), math.sqrt(0.5)


def _need(ok, why):
    if not ok:
        raise ValueError("ANIX: " + why)


def _align(value, to):
    return (value + to - 1) // to * to


# 5.1 Packed quaternions: three 42-bit slots per 16-byte word.
def decode_row(data, count, at=0):
    out = []
    for word_at in range(at, at + _align(count, 3) // 3 * 16, 16):
        word = int.from_bytes(data[word_at:word_at + 16], "little")
        for i in range(3):
            if len(out) == count:
                break
            s = word >> (42 * i)
            stored = [(s >> shift & 0x1FFF) / 8190 * _SQRT2 - _SQRT_HALF for shift in (0, 13, 26)]
            omitted = math.sqrt(max(0.0, 1.0 - sum(v * v for v in stored)))
            if s >> 41 & 1:
                omitted = -omitted
            stored.insert(3 - (s >> 39 & 3), omitted)
            out.append(tuple(stored))
    return out


def _row_size(count):
    return _align(count, 3) // 3 * 16


# 5.3 AQ03: start, end, key count, deltas, then one packed row per key.
def decode_aq03(block, count):
    start, end, keys = struct.unpack_from("<3I", block)
    deltas = struct.unpack_from("<%dH" % keys, block, 12)
    ticks, tick = [], start
    for delta in deltas:
        tick += delta
        ticks.append(tick)
    rows_at = _align(12 + 2 * keys, 16)
    rows = [decode_row(block, count, rows_at + k * _row_size(count)) for k in range(keys)]
    return ticks, [[rows[k][t] for k in range(keys)] for t in range(count)]


# 5.2 SQ03: one packed row, constant over the segment.
def decode_sq03(block, count):
    return decode_row(block, count)


# 5.4 SV01: one u32 per track, 10 bits per axis.
def decode_sv01(block, count):
    out = []
    for (u,) in struct.iter_unpack("<I", block[:4 * count]):
        out.append(tuple((u >> shift & 0x3FF) / 1022 * 512 - 256 for shift in (2, 12, 22)))
    return out


# 5.5 UATR: per track, a (control index, fraction) pair per LITH sample, then
# the control points; a sample's value lies between two controls.
def decode_uatr(block, count, samples):
    starts = list(struct.unpack_from("<%dH" % count, block)) + [len(block)]
    out = []
    for t in range(count):
        pairs = block[starts[t]:starts[t] + 2 * samples]
        controls_at = _align(starts[t] + 2 * samples, 4)
        controls = [struct.unpack_from("<3f", block, controls_at + 12 * n)
                    for n in range((starts[t + 1] - controls_at) // 12)]
        values = []
        for i in range(samples):
            index, fraction = pairs[2 * i], pairs[2 * i + 1] / 255
            low = controls[index]
            high = controls[min(index + 1, len(controls) - 1)]
            values.append(tuple(a + (b - a) * fraction for a, b in zip(low, high)))
        out.append(values)
    return out


# 5.6 STRI: events on the timeline, their text in the clip's KeyString extra.
def decode_stri(block, keystring):
    _, _, count, _ = struct.unpack_from("<HHIH", block)
    events = []
    for tick, offset, length in struct.iter_unpack("<IHH", block[10:10 + 8 * count]):
        events.append((tick, keystring[offset:offset + length - 1].decode(TEXT)))
    return events


@dataclass
class Segment:
    offset: int  # in the payload
    length: int
    first: int
    last: int


@dataclass
class FooterRecord:
    extents: tuple
    name_offset: int
    unknown: tuple
    flag: int
    frames: int
    marks: list
    markers: list  # (event tag << 24) | tick, tag 0xFF: no event


@dataclass
class Clip:
    name: str  # at most 47 characters; longer native names are cut, their hash is not
    hash: int  # the directory's
    flags: int
    duration: int
    root_start: tuple  # Null position xyz + rotation xyzw at the first key
    root_end: tuple
    unknown: int
    codecs: list  # FourCCs
    tracks: list  # (codec index, channel index)
    segments: list
    extras: dict  # hash -> raw bytes
    footer: FooterRecord = None


@dataclass
class Library:
    data: bytes
    path: str
    channels: list  # (type hash, bone hash)
    clips: list
    payload_offset: int
    footer_header: tuple
    event_strings: list

    def clip(self, name):
        wanted = name_hash(name)
        return next((c for c in self.clips if c.hash == wanted), None)


@dataclass
class Animation:
    rotations: dict = field(default_factory=dict)  # channel index -> [(tick, quaternion)]
    positions: dict = field(default_factory=dict)  # channel index -> [(tick, xyz)]
    events: list = field(default_factory=list)  # (tick, text)
    skipped: set = field(default_factory=set)  # codecs not decoded


# 3.3 Clip descriptor.
def _descriptor(data, at, end, clip_hash):
    name = data[at:at + 48].split(b"\0")[0].decode(TEXT)
    _, flags, segment_count, extra_count, codec_count, track_count = struct.unpack_from("<6H", data, at + 48)
    root_start = struct.unpack_from("<7f", data, at + 60)
    root_end = struct.unpack_from("<7f", data, at + 88)
    unknown, duration = struct.unpack_from("<2I", data, at + 116)
    p = at + 124
    codecs = [data[p + 4 * i:p + 4 * i + 4].decode(TEXT) for i in range(codec_count)]
    p += 4 * codec_count
    codec_index = data[p:p + track_count]
    p = at + _align(p + track_count - at, 4)
    channel_index = struct.unpack_from("<%dH" % track_count, data, p)
    p = at + _align(p + 2 * track_count - at, 4)
    segments = [Segment(*struct.unpack_from("<4I", data, p + 16 * i)) for i in range(segment_count)]
    p += 16 * segment_count
    table = [struct.unpack_from("<2I", data, p + 8 * i) for i in range(extra_count)]
    starts = sorted(at + offset for _, offset in table) + [end]
    extras = {h: data[at + offset:min(s for s in starts if s > at + offset)] for h, offset in table}
    return Clip(name, clip_hash, flags, duration, root_start, root_end, unknown, codecs,
                list(zip(codec_index, channel_index)), segments, extras)


def read(data):
    _need(len(data) >= 48 and data[:4] == b"ANIX", "not an ANIX file")
    (_, version, _, file_size, channel_count, channel_at, payload_at, payload_size, meta_at,
     meta_size, _, _) = struct.unpack_from("<4s11I", data)
    _need(version == 44, "expected version 44, got %d" % version)
    # A few natives pad the payload to 4 before the metadata.
    _need(file_size == len(data) and meta_at + meta_size == len(data) and payload_at + payload_size <= meta_at,
          "header sizes do not match the file")

    channels, at = [], channel_at  # 2.2
    while len(channels) < channel_count:
        type_hash, n = struct.unpack_from("<2I", data, at)
        channels += [(type_hash, bone) for bone in struct.unpack_from("<%dI" % n, data, at + 8)]
        at += 8 + 4 * n

    dir_at, clip_count, _, footer_at = struct.unpack_from("<4I", data, meta_at)  # 3.1
    directory = [struct.unpack_from("<2I", data, meta_at + dir_at + 8 * i) for i in range(clip_count)]
    has_footer = footer_at != 0  # one benchmark prototype has none
    starts = sorted(meta_at + offset for _, offset in directory) + [meta_at + footer_at if has_footer else len(data)]
    clips = []
    for clip_hash, offset in directory:  # 3.2
        at = meta_at + offset
        clips.append(_descriptor(data, at, min(s for s in starts if s > at), clip_hash))
    if not has_footer:
        return Library(data, "", channels, clips, payload_at, None, [])

    footer = meta_at + footer_at  # 6
    h = struct.unpack_from("<6I", data, footer)
    body = footer + 24
    path = data[body:data.index(b"\0", body)].decode(TEXT)
    event_strings = [s.decode(TEXT) for s in data[body + h[4]:body + h[0]].split(b"\0")[:-1]]
    at = body + h[0] + 41
    frames = events = markers = 0
    for clip in clips:
        extents = struct.unpack_from("<3f", data, at)
        name_offset, u1, u2, u3, flag, frame_count, n = struct.unpack_from("<7I", data, at + 12)
        marks = list(struct.unpack_from("<%dI" % n, data, at + 40))
        tags = list(struct.unpack_from("<%dI" % n, data, at + 40 + 4 * n))
        clip.footer = FooterRecord(extents, name_offset, (u1, u2, u3), flag, frame_count, marks, tags)
        at += 40 + 8 * n
        frames, markers = frames + frame_count, markers + n
        events += sum(1 for tag in tags if tag >> 24 != 0xFF)
    _need((frames, events, markers) == (h[1], h[2], h[3]), "footer totals do not match its records")
    return Library(data, path, channels, clips, payload_at, h, event_strings)


def decode(library, clip):
    """Every track's keys over the whole clip (section 4: segments, blocks, LITH)."""
    data, out = library.data, Animation()
    by_codec = [[channel for codec, channel in clip.tracks if codec == i] for i in range(len(clip.codecs))]
    keystring = clip.extras.get(KEYSTRING, b"")

    def add(table, channel, tick, value):
        keys = table.setdefault(channel, [])
        if not keys or keys[-1][0] != tick:
            keys.append((tick, value))

    for number, segment in enumerate(clip.segments):
        base = library.payload_offset + segment.offset
        seg = data[base:base + segment.length]
        extra_count = struct.unpack_from("<I", seg)[0]
        codec_at = struct.unpack_from("<%dH" % len(clip.codecs), seg, 4)
        extra_at = struct.unpack_from("<%dH" % extra_count, seg, 4 + 2 * len(clip.codecs))
        hashes_at = _align(4 + 2 * (len(clip.codecs) + extra_count), 4)
        hashes = struct.unpack_from("<%dI" % extra_count, seg, hashes_at)
        lith = []
        for extra_hash, offset in zip(hashes, extra_at):
            if extra_hash == LITH:
                samples = struct.unpack_from("<I", seg, offset)[0]
                lith = list(struct.unpack_from("<%dI" % samples, seg, offset + 12))
        bounds = sorted(set(codec_at) | set(extra_at)) + [len(seg)]
        for i, codec in enumerate(clip.codecs):
            start = codec_at[i]
            block = seg[start:min(b for b in bounds if b > start)]
            channels = by_codec[i]
            if codec == "AQ03":
                ticks, tracks = decode_aq03(block, len(channels))
                for channel, values in zip(channels, tracks):
                    for tick, value in zip(ticks, values):
                        add(out.rotations, channel, tick, value)
            elif codec in ("SQ03", "SV01"):
                values = decode_sq03(block, len(channels)) if codec == "SQ03" else decode_sv01(block, len(channels))
                table = out.rotations if codec == "SQ03" else out.positions
                for channel, value in zip(channels, values):
                    add(table, channel, segment.first, value)
                    add(table, channel, segment.last, value)
            elif codec == "UATR":
                _need(lith, "UATR without a LITH time table in " + clip.name)
                for channel, values in zip(channels, decode_uatr(block, len(channels), len(lith))):
                    for tick, value in zip(lith, values):
                        add(out.positions, channel, tick, value)
            elif codec == "STRI":
                if number == 0:  # every segment repeats the whole event list
                    out.events += decode_stri(block, keystring)
            else:
                out.skipped.add(codec)
    return out


# Writing (section 8's checklist). Rotations go out as AQ03, translations as
# UATR with one control per sample, events as STRI; every clip is cut into
# segments of at most segment_frames 30 fps frames.

_FILLER = 4095 | 4095 << 13 | 4095 << 26  # the identity, for spare slots


def _slot(q):
    n = math.sqrt(sum(x * x for x in q))
    q = tuple(x / n for x in q)
    omit = max(range(4), key=lambda i: abs(q[i]))
    if q[omit] < 0:
        q = tuple(-x for x in q)
    units = [min(8190, max(0, round((q[i] + _SQRT_HALF) * 8190 / _SQRT2))) for i in range(4) if i != omit]
    # The engine decodes without clamping and asserts on NaN (section 5.1).
    _need(sum((u / 8190 * _SQRT2 - _SQRT_HALF) ** 2 for u in units) < 1.0 - 1e-6, "quaternion would decode to NaN")
    return units[0] | units[1] << 13 | units[2] << 26 | (3 - omit) << 39


def encode_row(quaternions):
    slots = [_slot(q) for q in quaternions]
    slots += [_FILLER] * (-len(slots) % 3)
    return b"".join((slots[i] | slots[i + 1] << 42 | slots[i + 2] << 84).to_bytes(16, "little")
                    for i in range(0, len(slots), 3))


@dataclass
class NewClip:
    name: str  # at most 47 characters
    duration: int  # ms
    rotations: dict  # bone name -> [(tick, quaternion)] relative to the parent
    positions: dict  # bone name -> [(tick, xyz)] relative to the parent, cm
    events: list  # (tick, text)


def _grid(duration):
    ticks = [k * 100 // 3 for k in range(duration * 3 // 100 + 1)]  # the 30 fps frames inside the clip
    if ticks[-1] != duration:
        ticks.append(duration)
    return ticks if len(ticks) > 1 else [0, 1]  # natives: bind has duration 0, one segment 0-1


def _aq03(ticks, tracks):
    deltas = [0] + [b - a for a, b in zip(ticks, ticks[1:])]
    head = struct.pack("<3I", ticks[0], ticks[-1], len(ticks)) + struct.pack("<%dH" % len(ticks), *deltas)
    head += bytes(-len(head) % 16)
    return head + b"".join(encode_row([track[k] for track in tracks]) for k in range(len(ticks)))


def _uatr(tracks):
    samples = len(tracks[0])
    pairs = b"".join(bytes((i, 0)) for i in range(samples - 1)) + bytes((samples - 2, 255))
    pairs += bytes(-len(pairs) % 4)
    table_size = _align(2 * len(tracks), 4)
    track_size = len(pairs) + 12 * samples
    starts = [table_size + t * track_size for t in range(len(tracks))]
    out = struct.pack("<%dH" % len(tracks), *starts) + bytes(table_size - 2 * len(tracks))
    for values in tracks:
        out += pairs + b"".join(struct.pack("<3f", *v) for v in values)
    return out


def _stri(events, places, keystring_size):
    out = struct.pack("<HHIH", 2, keystring_size, len(events), 0)
    out += b"".join(struct.pack("<IHH", tick, *places[text]) for tick, text in events)
    return out + bytes(-len(out) % 4)


def _segment(codecs, blocks, ticks):
    head = _align(4 + 2 * (len(codecs) + 1), 4) + 4
    out = bytearray(head)
    offsets = []
    for codec, block in zip(codecs, blocks):
        out += bytes(-len(out) % (16 if codec in ("AQ03", "SQ03", "SV01") else 4))
        offsets.append(len(out))
        out += block
    out += bytes(-len(out) % 4)
    lith = len(out)
    out += struct.pack("<3I", len(ticks), 0, 0) + struct.pack("<%dI" % len(ticks), *ticks)
    out += bytes(-len(out) % 16)
    _need(len(out) < 65536, "a segment is over 64 KiB; write fewer frames per segment")
    struct.pack_into("<I", out, 0, 1)
    struct.pack_into("<%dH" % (len(codecs) + 1), out, 4, *offsets, lith)
    struct.pack_into("<I", out, head - 4, LITH)
    return bytes(out)


def write(path, skeleton, clips, segment_frames=150, listed=()):
    """A library at `path` (as a .skel lists it) with a bind clip from the skeleton, then `clips`. Its channel
    table lists the bones the clips move or turn, and `listed` (bone names) besides."""
    from sowkit import pose
    _need(2 <= segment_frames <= 256, "segment_frames must be 2..256 (UATR control index is a byte)")
    for clip in clips:
        _need(len(clip.name.encode(TEXT)) <= 47, "clip names hold at most 47 characters: " + clip.name)
    order = [bone.name for bone in skeleton.bones]
    for clip in clips:
        unknown = (set(clip.rotations) | set(clip.positions)) - set(order)
        _need(not unknown, "bones not in the skeleton: " + ", ".join(sorted(unknown)))
    _need(not set(listed) - set(order), "listed bones not in the skeleton: " + ", ".join(sorted(set(listed) - set(order))))
    rig = pose.Rig(skeleton)
    # Like every game library: one bone list for positions and rotations, sorted by name hash, and the
    # groups by type hash (Pos, event, Rotation). The game finds channels by those hashes; out of order
    # it found none and played the bind pose.
    used = set(listed) | {n for c in clips for n in list(c.rotations) + list(c.positions)}
    bones = sorted((n for n in order if n in used), key=name_hash)
    bind_local = dict(zip(order, rig.bind_local))
    bind = NewClip("bind", 0, {n: [(0, bind_local[n][0])] for n in bones},
                   {n: [(0, bind_local[n][1])] for n in bones}, [])
    clips = [bind] + list(clips)

    groups = [(POSITION, bones), (ROTATION, bones)]
    if any(c.events for c in clips):
        groups.append((EVENT_CHANNEL, ["Null"]))
    groups = sorted((g for g in groups if g[1]), key=lambda g: g[0])
    channel_table = b"".join(struct.pack("<2I", t, len(names)) + struct.pack("<%dI" % len(names),
                                                                           *map(name_hash, names))
                             for t, names in groups)
    channel_of, at = {}, 0
    for kind, names in groups:
        channel_of.update({(kind, n): at + i for i, n in enumerate(names)})
        at += len(names)
    rotation_channel = {n: channel_of[ROTATION, n] for n in bones}
    position_channel = {n: channel_of[POSITION, n] for n in bones}
    event_channel = channel_of.get((EVENT_CHANNEL, "Null"))
    channel_count = at
    rotated = moved = bones

    event_strings = []
    for clip in clips:
        for _, text in clip.events:
            if text not in event_strings:
                event_strings.append(text)
    _need(len(event_strings) <= 255, "a library holds at most 255 distinct event strings")

    payload = bytearray()
    descriptors = []
    records = []
    for clip in clips:
        ticks = _grid(clip.duration)
        events = sorted(clip.events, key=lambda e: e[0])
        rotations = [n for n in rotated if n in clip.rotations]
        positions = [n for n in moved if n in clip.positions]
        codecs, tracks = [], []
        if events:
            tracks.append((len(codecs), event_channel))
            codecs.append("STRI")
        if positions:
            tracks += [(len(codecs), position_channel[n]) for n in positions]
            codecs.append("UATR")
        if rotations:
            tracks += [(len(codecs), rotation_channel[n]) for n in rotations]
            codecs.append("AQ03")
        keystring, places = b"", {}
        for _, text in events:
            if text not in places:
                raw = text.encode(TEXT) + b"\0"
                places[text] = (len(keystring), len(raw))
                keystring += raw
        rotation_values = [[pose.sample(clip.rotations[n], t) for t in ticks] for n in rotations]
        position_values = [[pose.sample(clip.positions[n], t) for t in ticks] for n in positions]
        # Offsets in a segment are u16: as many frames as fit in about 60 KB.
        per_frame = (_row_size(len(rotations)) + 2 if rotations else 0) + 14 * len(positions) + 4
        fixed = 512 + 8 * len(events) + 2 * len(positions) + _row_size(len(rotations))
        frames = max(2, min(segment_frames, (60000 - fixed) // per_frame))

        segments = []
        start = 0
        while start < len(ticks) - 1:
            end = min(start + frames - 1, len(ticks) - 1)
            span = slice(start, end + 1)
            blocks = []
            for codec in codecs:
                if codec == "STRI":
                    blocks.append(_stri(events, places, len(keystring)))
                elif codec == "UATR":
                    blocks.append(_uatr([values[span] for values in position_values]))
                else:
                    blocks.append(_aq03(ticks[span], [values[span] for values in rotation_values]))
            payload += bytes(-len(payload) % 16)
            data = _segment(codecs, blocks, ticks[span])
            segments.append((len(payload), len(data), ticks[start], ticks[end]))
            payload += data
            start = end

        def root(t):
            r = pose.sample(clip.rotations["Null"], t) if "Null" in clip.rotations else (0.0, 0.0, 0.0, 1.0)
            p = pose.sample(clip.positions["Null"], t) if "Null" in clip.positions else (0.0, 0.0, 0.0)
            return tuple(p) + tuple(r)

        extras = [(KEYSTRING, keystring)] if keystring else []
        d = bytearray(clip.name.encode(TEXT).ljust(48, b"\0"))
        d += struct.pack("<6H", 124 + 16 * len(segments) + 8 * len(extras), 0, len(segments), len(extras),
                         len(codecs), len(tracks))
        d += struct.pack("<7f", *root(ticks[0])) + struct.pack("<7f", *root(ticks[-1]))
        d += struct.pack("<2I", 0, clip.duration)
        d += "".join(codecs).encode(TEXT) + bytes(c for c, _ in tracks)
        d += bytes(-len(d) % 4)
        d += struct.pack("<%dH" % len(tracks), *(ch for _, ch in tracks))
        d += bytes(-len(d) % 4)
        d += b"".join(struct.pack("<4I", *s) for s in segments)
        table = len(d)
        d += bytes(8 * len(extras))
        for i, (extra_hash, extra) in enumerate(extras):
            struct.pack_into("<2I", d, table + 8 * i, extra_hash, len(d))
            d += extra
        d += bytes(-len(d) % 16)
        descriptors.append(bytes(d))

        markers = [(tick, event_strings.index(text)) for tick, text in events]
        if not markers or markers[0][0] != 0:
            markers.insert(0, (0, 0xFF))
        if markers[-1][0] != ticks[-1]:
            markers.append((ticks[-1], 0xFF))
        merged = sorted(set(ticks) | {t for t, _ in markers})
        records.append((clip.name, (0.0, 0.0, 0.0) if clip is bind else (40.0, 104.0, 40.0), len(merged),
                        [merged.index(t) for t, _ in markers], [tag << 24 | t for t, tag in markers]))

    names = path.encode(TEXT) + b"\0"
    name_at = []
    for clip in clips:
        name_at.append(len(names))
        names += clip.name.encode(TEXT) + b"\0"
    strings = b"".join(s.encode(TEXT) + b"\0" for s in event_strings)
    stream_at = len(names) + len(strings)
    stream = struct.pack("<IB3f4fII", stream_at - 5, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0)
    for (_, extents, frames, marks, markers), at in zip(records, name_at):
        stream += struct.pack("<3f7I", *extents, at, 0, 0, 0, 0, frames, len(markers))
        stream += struct.pack("<%dI" % len(marks), *marks) + struct.pack("<%dI" % len(markers), *markers)
    stream += bytes(12)
    totals = (sum(r[2] for r in records), sum(1 for r in records for m in r[4] if m >> 24 != 0xFF),
              sum(len(r[4]) for r in records))
    footer = struct.pack("<6I", stream_at, *totals, len(names), len(stream)) + names + strings + stream

    meta = bytearray(struct.pack("<4I", 16, len(clips), 0, 0))
    meta += bytes(8 * len(clips))
    meta += bytes(-len(meta) % 16)
    for i, (clip, d) in enumerate(zip(clips, descriptors)):
        struct.pack_into("<2I", meta, 16 + 8 * i, name_hash(clip.name), len(meta))
        meta += d
    struct.pack_into("<I", meta, 12, len(meta))
    meta += footer

    payload += bytes(-len(payload) % 16)
    payload_at = _align(48 + len(channel_table), 16)
    meta_at = payload_at + len(payload)
    out = struct.pack("<4s11I", b"ANIX", 44, 48, meta_at + len(meta), channel_count, 48, payload_at, len(payload),
                      meta_at, len(meta), 1, 1)
    out += channel_table + bytes(payload_at - 48 - len(channel_table)) + payload + meta
    read(out)  # what we write must read back (sizes, footer totals)
    return out


def clips_of(library, skeleton):
    """A library's clips (all but bind) as NewClips by bone name, to be written again. Refuses what the kit
    cannot carry over as it is: codecs it does not decode, names cut at 47 characters, bones the skeleton
    does not have, and clip settings the writer does not keep (flags, the descriptor's unknown field)."""
    names = {name_hash(bone.name): bone.name for bone in skeleton.bones}
    out = []
    for clip in library.clips:
        if clip.hash == BIND:
            continue
        _need(clip.hash == name_hash(clip.name), clip.name + ": the name is cut, the full name is not known")
        _need((clip.flags, clip.unknown) == (0, 0), clip.name + ": clip settings the writer does not keep")
        animation = decode(library, clip)
        _need(not animation.skipped, clip.name + ": codecs not decoded: " + ", ".join(sorted(animation.skipped)))
        tables = []
        for table in (animation.rotations, animation.positions):
            by_name = {}
            for channel, keys in table.items():
                bone = library.channels[channel][1]
                _need(bone in names, clip.name + ": a bone the skeleton does not have")
                by_name[names[bone]] = keys
            tables.append(by_name)
        out.append(NewClip(clip.name, clip.duration, tables[0], tables[1], animation.events))
    return out


def extend(data, skeleton, clips):
    """The library `data` with `clips` added after its own, under its own game path. Its clips are decoded
    and written again (within the codec's precision); a new clip may not reuse a name the library has."""
    library = read(data)
    own = clips_of(library, skeleton)
    taken = {clip.hash for clip in library.clips}
    for clip in clips:
        _need(name_hash(clip.name) not in taken, clip.name + ": the library has a clip of that name already")
    names = {name_hash(bone.name): bone.name for bone in skeleton.bones}
    kept = {bone for kind, bone in library.channels if kind in (ROTATION, POSITION)}
    _need(kept <= set(names), "the library lists bones the skeleton does not have")
    return write(library.path, skeleton, own + list(clips), listed=[names[bone] for bone in kept])
