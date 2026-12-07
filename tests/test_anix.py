"""Self-check of sowkit.anix (reading). usage: test_anix.py [folder with extracted .anix files]"""
import math
import os
import struct
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
from sowkit import anix  # noqa: E402

# Name hashes the specification lists.
for name, value in (("Rotation", 0x27436396), ("Pos", 0x00CE66FC), ("LITH", 0x2B99DBC1),
                    ("KeyString", 0xB9010BE0), ("bind", 0x5CFA71ED), ("Null", 0x88BAA7E7)):
    assert anix.name_hash(name) == value, name
assert anix.name_hash("null") == anix.name_hash("NULL")


def quantize(value):
    return round((value + math.sqrt(0.5)) * 8190 / math.sqrt(2))


def slot(q, sign=None):
    """A 42-bit packed quaternion slot (test helper, the omitted component is the largest)."""
    omit = max(range(4), key=lambda i: abs(q[i]))
    rest = [q[i] for i in range(4) if i != omit]
    negative = q[omit] < 0 if sign is None else sign
    a, b, c = (quantize(v) for v in rest)
    return a | b << 13 | c << 26 | (3 - omit) << 39 | int(negative) << 41


FILLER = 4095 | 4095 << 13 | 4095 << 26  # the identity, natives pad rows with it


def row(*slots):
    slots = list(slots) + [FILLER] * (-len(slots) % 3)
    out = b""
    for i in range(0, len(slots), 3):
        word = slots[i] | slots[i + 1] << 42 | slots[i + 2] << 84
        out += word.to_bytes(16, "little")
    return out


def close(a, b, tolerance=2e-3):
    return all(abs(x - y) <= tolerance for x, y in zip(a, b))


def unit(*q):
    n = math.sqrt(sum(v * v for v in q))
    return tuple(v / n for v in q)


# Packed quaternions: the identity filler is the identity, the sign bit
# negates the omitted component, the stored three keep x, y, z, w order.
assert close(anix.decode_row(row(FILLER), 1)[0], (0, 0, 0, 1), 1e-6)
q1, q2 = unit(0.1, 0.2, 0.3, 0.9), unit(0.0, 0.3, -0.9, 0.2)
got = anix.decode_row(row(slot(q1), slot(q2)), 2)
assert close(got[0], q1) and close(got[1], q2), got
flipped = anix.decode_row(row(slot(q1, sign=True)), 1)[0]
assert close(flipped, (q1[0], q1[1], q1[2], -q1[3]))

# AQ03: key times from start and deltas, one packed row per key.
q3 = unit(0.5, 0.5, 0.5, 0.5)
aq03 = struct.pack("<III2H", 100, 166, 2, 0, 66) + row(slot(q1), slot(q2)) + row(slot(q3), slot(q1))
ticks, tracks = anix.decode_aq03(aq03, 2)
assert ticks == [100, 166]
assert close(tracks[0][0], q1) and close(tracks[0][1], q3) and close(tracks[1][1], q1)

# SQ03: one row, constant.
assert close(anix.decode_sq03(row(slot(q2)), 1)[0], q2)

# SV01: x bits 2-11, y 12-21, z 22-31, u / 1022 * 512 - 256.
sv01 = struct.pack("<2I", 511 << 2 | 1022 << 12 | 0 << 22, 0) + bytes(8)
v = anix.decode_sv01(sv01, 2)
assert close(v[0], (0.0, 256.0, -256.0), 1e-4) and close(v[1], (-256.0, -256.0, -256.0), 1e-4)

# UATR: per LITH sample a control index and fraction; the exact layout has
# one control per sample, the last sample at fraction 255.
controls = [(0.0, 1.0, 2.0), (10.0, 0.0, -5.0), (20.0, 100.0, 5.5)]
uatr = (struct.pack("<H", 4) + bytes(2) + bytes([0, 0, 1, 0, 1, 255]) + bytes(2)
        + b"".join(struct.pack("<3f", *c) for c in controls))
samples = anix.decode_uatr(uatr, 1, 3)
assert close(samples[0][0], controls[0], 1e-5) and close(samples[0][1], controls[1], 1e-5)
assert close(samples[0][2], controls[2], 1e-5)

# STRI: events point into the clip's KeyString strings.
keys = b"APPLYDAMAGE\0BCOL\0"
stri = struct.pack("<HHIH", 2, len(keys), 2, 0) + struct.pack("<IHH", 0, 12, 5) + struct.pack("<IHH", 400, 0, 12)
assert anix.decode_stri(stri, keys) == [(0, "BCOL"), (400, "APPLYDAMAGE")]
# Event text is bytes, not always UTF-8 (a native one ends in 0xA0); kept byte for byte.
odd = b"START_SHOULDER;\xa0\0"
stri = struct.pack("<HHIH", 2, len(odd), 1, 0) + struct.pack("<IHH", 33, 0, len(odd))
assert anix.decode_stri(stri, odd) == [(33, "START_SHOULDER;\xa0")]

# The game's libraries, when they are extracted (not part of the repo).
folder = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "..", "..", "..", "..", ".tmp", "sow_assets")
native = os.path.join(folder, "pl_sync_instakill_bow.anix")
if os.path.exists(native):
    library = anix.read(open(native, "rb").read())
    assert library.path.lower().endswith("pl_sync_instakill_bow.anix"), library.path
    assert library.clips and library.clip("bind") is not None
    events = 0
    for clip in library.clips:
        animation = anix.decode(library, clip)
        for keys_ in list(animation.rotations.values()) + list(animation.positions.values()):
            assert keys_ and all(math.isfinite(x) for _, value in keys_ for x in value), clip.name
            # Within the segments (bind has duration 0 and a segment 0-1).
            assert all(clip.segments[0].first <= tick <= clip.segments[-1].last for tick, _ in keys_), clip.name
        events += len(animation.events)
    assert events, "no events in the whole library"
    print("anix.py: ok (with %d clips of %s)" % (len(library.clips), os.path.basename(native)))
else:
    print("anix.py: ok (game libraries not extracted, skipped those checks)")
