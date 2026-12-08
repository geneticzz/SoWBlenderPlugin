"""Example: a new execution, "Double Stab", built from the motion of the game's BellyStab pair.

Talion grabs the orc and stabs him in the belly, shoves him, stabs him a second time, then finishes him
with BellyStab's last slash; the orc falls. Both clips use the same new timeline, so the pair stays
aligned (the victim's root at the origin, Talion in front), and every cut is a crossfade:

    new frames   BellyStab frames   what happens
    0..21        0..21              grab, stab (frame 9), shove (frame 21)
    22..32       3..13              the second stab (frame 28), crossfaded in over 6 frames
    33..end      50..end            last slash, APPLYDAMAGE (frame 41), the orc dies and falls; 8-frame fade

Events follow their motion. The repeated stab keeps only its sounds and blood effects; the presentation
and voice events of the skipped part are carried over once. The two clips are added to the game's own
libraries (pl_sync_chordkill_front.anix, orc_sync_chordkill.anix), which Talion's and the orcs'
skeletons already list, so no skeleton has to change.

usage: python -I double_stab.py <game folder> [output folder]
The output folder gets both libraries under their base names; without it nothing is written. Either way
the script checks itself (the blade inside the belly at both stabs, one kill, the orc dies, all the
libraries' own clips kept) and exits non-zero when a check fails.
"""
import math
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
from sowkit import anix, game, pose, skel  # noqa: E402

ATTACKER = "GEN_PL_Bip_Sync_InstaKill_F_DoubleStab"
VICTIM = "GEN_Bip_PL_Sync_InstaKill_F_DoubleStab"
SOURCE = ("PL_Bip_Sync_InstaKill_F_BellyStab", "Bip_PL_Sync_InstaKill_F_BellyStab")
LIBRARIES = ("characters\\animationcharacters\\player\\pl_sync_chord\\pl_sync_chordkill_front.anix",
             "characters\\animationcharacters\\orcs\\orc_sync_chord\\orc_sync_chordkill.anix")
SKELETONS = ("characters\\modelcharacters\\player\\base\\player_base.skel",
             "characters\\modelcharacters\\orcs\\base\\orc_base.skel")
# (new first frame, source first frame, source end frame (excluded; None: to the clip's end), fade frames)
SEGMENTS = [(0, 0, 22, 0), (22, 3, 14, 6), (33, 50, None, 8)]
# Events of the skipped part carried over once: (source frame, new frame, only these kinds of token).
CARRIED = ([(31, 32, None), (35, 32, ("EPRESENT",))],
           [(38, 33, ("audio_hook_key",))])
BLADE_CM = 105  # Talion's sword, from its grip (R_Weapon) along the bone's +Y


def ms(frame):
    return frame * 1000 / 30


def tokens(text):
    return [t.strip() for t in text.split(";") if t.strip()]


def keep(text, kinds):
    kept = [t for t in tokens(text) if kinds is None or t.split()[0] in kinds]
    return "; ".join(kept) + ";" if kept else None


def remix(tracks, events, duration, carried):
    """The new clip's keys (30 fps) and events from one source clip, along SEGMENTS."""
    last = duration * 30 / 1000
    new_end = SEGMENTS[-1][0] + (last - SEGMENTS[-1][1])
    frames = list(range(int(new_end) + 1)) + ([new_end] if new_end != int(new_end) else [])

    def source(frame):
        """(source frame of this segment, source frame of the previous one while fading, fade weight)."""
        for i in reversed(range(len(SEGMENTS))):
            start, src, _, fade = SEGMENTS[i]
            if frame >= start:
                now = src + frame - start
                if i and fade and frame < start + fade:
                    p_start, p_src = SEGMENTS[i - 1][:2]
                    w = (frame - start) / fade
                    return now, p_src + frame - p_start, w * w * (3 - 2 * w)
                return now, None, 1.0

    keys = {}
    for name, (rot, pos) in tracks.items():
        r_keys, p_keys = [], []
        for frame in frames:
            now, before, w = source(frame)
            t = round(ms(frame))
            if rot:
                q = pose.sample(rot, ms(now))
                if before is not None:
                    q = pose._nlerp(pose.sample(rot, ms(before)), q, w)
                r_keys.append((t, q))
            if pos:
                v = pose.sample(pos, ms(now))
                if before is not None:
                    b = pose.sample(pos, ms(before))
                    v = tuple(x + (y - x) * w for x, y in zip(b, v))
                p_keys.append((t, v))
        keys[name] = (r_keys or None, p_keys or None)

    out_events = []
    for i, (start, src, src_end, _) in enumerate(SEGMENTS):
        for tick, text in events:
            frame = tick * 30 / 1000
            if src <= frame and (src_end is None or frame < src_end):
                kept = text if i != 1 else keep(text, ("audio_hook_key", "MeleeFX"))
                if kept:
                    out_events.append((round(ms(start + frame - src)), kept))
    for src_frame, new_frame, kinds in carried:
        for tick, text in events:
            if round(tick * 30 / 1000) == src_frame:
                kept = keep(text, kinds)
                if kept:
                    out_events.append((round(ms(new_frame)), kept))
    out_events.sort(key=lambda e: e[0])
    return keys, out_events, round(ms(new_end))


def clip_from(name, keys, events, duration):
    return anix.NewClip(name, duration, {n: k[0] for n, k in keys.items() if k[0]},
                        {n: k[1] for n, k in keys.items() if k[1]}, events)


def blade_gap(talion_globals, orc_globals):
    """How far the blade passes from the orc's belly (Torso_Base), in cm."""
    rotation, grip = talion_globals["R_Weapon"]
    direction = pose.rotate(rotation, (0.0, 1.0, 0.0))
    belly = orc_globals["Torso_Base"][1]
    along = max(0.0, min(BLADE_CM, sum((b - g) * d for b, g, d in zip(belly, grip, direction))))
    return math.dist([g + d * along for g, d in zip(grip, direction)], belly)


def build(root):
    g = game.Game(root, mod=False)  # from the game's own libraries, also when an earlier build is installed
    skeletons = [skel.read(g.read(path)) for path in SKELETONS]
    libraries = [anix.read(g.read(path)) for path in LIBRARIES]
    clips, sources = [], []
    for library, name, skeleton, carried, new_name in zip(libraries, SOURCE, skeletons, CARRIED, (ATTACKER, VICTIM)):
        clip = library.clip(name)
        tracks = pose.tracks(library, clip, skeleton)
        sources.append((library, clip, tracks))
        keys, events, duration = remix(tracks, anix.decode(library, clip).events, clip.duration, carried)
        clips.append(clip_from(new_name, keys, events, duration))
    out = {path: anix.extend(library.data, skeleton, [clip])
           for path, library, skeleton, clip in zip(LIBRARIES, libraries, skeletons, clips)}
    return out, clips, sources, skeletons


def check(out, clips, sources, skeletons):
    """The checks the docstring promises; returns a short report, raises AssertionError on a failure."""
    report = []
    rigs = [pose.Rig(s) for s in skeletons]
    written = [anix.read(out[path]) for path in LIBRARIES]
    for library, (old, _, _), clip in zip(written, sources, clips):
        assert [c.name for c in library.clips] == [c.name for c in old.clips] + [clip.name], library.path
    new_tracks = [pose.tracks(lib, lib.clip(c.name), s) for lib, c, s in zip(written, clips, skeletons)]
    reference = blade_gap(rigs[0].globals(pose.at(sources[0][2], ms(9))),
                          rigs[1].globals(pose.at(sources[1][2], ms(9))))
    for frame in (9, 28):
        gap = blade_gap(rigs[0].globals(pose.at(new_tracks[0], ms(frame))),
                        rigs[1].globals(pose.at(new_tracks[1], ms(frame))))
        report.append("stab at frame %d: blade %.1f cm from the belly (BellyStab's own stab: %.1f cm)" % (
            frame, gap, reference))
        assert gap < max(20.0, reference + 5.0), report[-1]
    attacker_events = anix.decode(written[0], written[0].clip(ATTACKER)).events
    victim_events = anix.decode(written[1], written[1].clip(VICTIM)).events
    kills = [t for t, text in attacker_events if "APPLYDAMAGE" in tokens(text)]
    assert len(kills) == 1, kills
    assert any("vx_Death" in text for _, text in victim_events)
    assert any("ALLOWRAGDOLL" in text for _, text in victim_events)
    assert sum("BPRESENT" in t for _, t in attacker_events) == 1
    assert sum("DELAYRAGDOLL" in t for _, t in victim_events) == 1
    report.append("kill (APPLYDAMAGE) at %d ms of %d; the orc's clip %d ms" % (
        kills[0], clips[0].duration, clips[1].duration))
    return report


if __name__ == "__main__":
    folder = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SOW_GAME", "")
    if not folder or not os.path.isfile(os.path.join(folder, "x64", "default.archcfg")):
        print("double_stab: no game folder given, nothing to build")
        sys.exit(0)
    built, new_clips, origin, bones = build(folder)
    for line in check(built, new_clips, origin, bones):
        print("double_stab:", line)
    if len(sys.argv) > 2:
        os.makedirs(sys.argv[2], exist_ok=True)
        for game_path, data in built.items():
            with open(os.path.join(sys.argv[2], game_path.rsplit("\\", 1)[1]), "wb") as f:
                f.write(data)
        print("double_stab: both libraries written to", sys.argv[2])
    print("double_stab: ok")
