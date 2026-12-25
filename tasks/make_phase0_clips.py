r"""Generate 7 deterministic synthetic piano technique MIDIs + locked Phase 0 manifest.

Run with .venv-audio (which has `mido`):
  .\.venv-audio\Scripts\python.exe -B tasks\make_phase0_clips.py

Writes:
  tasks/phase0_clips/syn_*.mid   (7 deterministic synthetic clips)
  tasks/scoreboard_clips.json    (9 clips total: 7 synthetic + River excerpt + titanic_hard; SHA-256 locked)

Does NOT touch external/corpus/heldout/ or any outside motion dataset.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import mido

ROOT = Path(__file__).resolve().parents[1]
CLIP_DIR = ROOT / "tasks" / "phase0_clips"
MANIFEST = ROOT / "tasks" / "scoreboard_clips.json"
TPB = 480
BPM = 120
TEMPO = mido.bpm2tempo(BPM)  # 500,000 us/beat -> 0.5 s/beat


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for ch in iter(lambda: f.read(65536), b""):
            h.update(ch)
    return h.hexdigest()


def write_midi(path: Path, events: list[tuple[float, float, int, int, int]], *, pedals: list[tuple[float, int]] = ()) -> dict:
    """Write a Type-1 MIDI file from (t_on_s, t_off_s, pitch, velocity_1_127, channel)."""
    mid = mido.MidiFile(type=1, ticks_per_beat=TPB)
    meta_tr = mido.MidiTrack()
    meta_tr.append(mido.MetaMessage("set_tempo", tempo=TEMPO, time=0))
    meta_tr.append(mido.MetaMessage("end_of_track", time=0))
    mid.tracks.append(meta_tr)

    raw_msgs = []
    for t_on, t_off, pitch, vel, ch in events:
        on_tick = int(round(mido.second2tick(t_on, TPB, TEMPO)))
        off_tick = int(round(mido.second2tick(t_off, TPB, TEMPO)))
        assert off_tick > on_tick, (t_on, t_off, pitch)
        raw_msgs.append((on_tick, 1, mido.Message("note_on", note=int(pitch), velocity=int(vel), channel=int(ch), time=0)))
        raw_msgs.append((off_tick, 0, mido.Message("note_off", note=int(pitch), velocity=0, channel=int(ch), time=0)))
    for t_p, val in pedals:
        p_tick = int(round(mido.second2tick(t_p, TPB, TEMPO)))
        raw_msgs.append((p_tick, 2, mido.Message("control_change", control=64, value=int(val), channel=0, time=0)))

    raw_msgs.sort(key=lambda x: (x[0], x[1]))
    tr = mido.MidiTrack()
    prev = 0
    for tick, _, msg in raw_msgs:
        msg.time = tick - prev
        prev = tick
        tr.append(msg)
    tr.append(mido.MetaMessage("end_of_track", time=0))
    mid.tracks.append(tr)

    path.parent.mkdir(parents=True, exist_ok=True)
    mid.save(str(path))
    dur = max(e[1] for e in events)
    return {
        "noteCount": len(events),
        "pedalCount": len(pedals),
        "durationS": round(float(dur), 3),
    }


def make_slow_legato() -> list[tuple[float, float, int, int, int]]:
    """Overlapping legato cantabile melody (RH) + sustained bass/tenor intervals (LH), mixed white/black."""
    evs = []
    # RH expressive line with deliberate 60-90 ms legato overlap
    rh = [
        (0.40, 1.38, 64, 62), (1.30, 2.18, 68, 70), (2.10, 2.98, 71, 76), (2.90, 3.88, 73, 82),
        (3.80, 4.78, 71, 74), (4.70, 5.58, 69, 68), (5.50, 6.48, 68, 62), (6.40, 7.60, 64, 56),
    ]
    for a, b, p, v in rh:
        evs.append((a, b, p, v, 0))
    # LH slow legato fifths/thirds
    lh = [
        (0.40, 2.18, 45, 52), (0.40, 2.18, 52, 50),
        (2.10, 3.88, 49, 56), (2.10, 3.88, 56, 54),
        (3.80, 5.58, 47, 54), (3.80, 5.58, 54, 52),
        (5.50, 7.60, 40, 48), (5.50, 7.60, 47, 46),
    ]
    for a, b, p, v in lh:
        evs.append((a, b, p, v, 0))
    return evs


def make_scale_thumb_under() -> list[tuple[float, float, int, int, int]]:
    """2-octave ascending & descending scales forcing thumb-under and finger-over in BOTH hands (C major then G major)."""
    evs = []
    c_maj_up = [60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77, 79, 81, 83, 84]
    c_maj = c_maj_up + c_maj_up[-2::-1]
    t = 0.35
    step = 0.115
    for i, p in enumerate(c_maj):
        vel = 72 + 12 * (i % 4 == 0)
        evs.append((t, t + step * 1.08, p, vel, 0))
        evs.append((t, t + step * 1.08, p - 24, vel - 8, 0))  # parallel LH 2 octaves below
        t += step
    # Brief pause, then G major (F# black key crossing!)
    t += 0.30
    g_maj_up = [55, 57, 59, 60, 62, 64, 66, 67, 69, 71, 72, 74, 76, 78, 79]
    g_maj = g_maj_up + g_maj_up[-2::-1]
    for i, p in enumerate(g_maj):
        vel = 74 + 10 * (i % 4 == 0)
        evs.append((t, t + step * 1.06, p, vel, 0))
        t += step
    return evs


def make_fast_arpeggio() -> list[tuple[float, float, int, int, int]]:
    """Rapid broken-chord arpeggios across 2 octaves (both hands, mixed white & black keys)."""
    evs = []
    patterns = [
        [60, 64, 67, 72, 76, 79, 84, 79, 76, 72, 67, 64],  # C maj
        [61, 64, 68, 73, 76, 80, 85, 80, 76, 73, 68, 64],  # C# min
        [62, 66, 69, 74, 78, 81, 86, 81, 78, 74, 69, 66],  # D maj
    ]
    t = 0.30
    step = 0.092
    for rep in range(2):
        for pat in patterns:
            for j, p in enumerate(pat):
                v = 68 + 18 * (j in (0, 6))
                evs.append((t, t + step * 1.15, p, v, 0))
                if j % 3 == 0:
                    evs.append((t, t + step * 2.8, p - 24, 60, 0))
                t += step
    return evs


def make_octaves() -> list[tuple[float, float, int, int, int]]:
    """Simultaneous & broken octaves across white and black keys (both hands)."""
    evs = []
    prog = [60, 62, 63, 65, 67, 68, 70, 72, 70, 67, 63, 60]
    t = 0.35
    for i, root in enumerate(prog):
        v = 84 + 14 * (i % 4 == 0)
        evs.append((t, t + 0.20, root, v, 0))
        evs.append((t, t + 0.20, root + 12, v, 0))
        evs.append((t, t + 0.22, root - 24, v - 10, 0))
        evs.append((t, t + 0.22, root - 12, v - 10, 0))
        t += 0.28
    # Broken octaves (quick alternation)
    t += 0.20
    for root in [61, 64, 66, 68, 71, 73]:
        for _ in range(2):
            evs.append((t, t + 0.11, root, 76, 0))
            evs.append((t + 0.12, t + 0.23, root + 12, 82, 0))
            t += 0.24
    return evs


def make_repeated_notes() -> list[tuple[float, float, int, int, int]]:
    """Same-key repeated notes (moderate + rapid + black-key repeats + LH bass pulse)."""
    evs = []
    t = 0.35
    # Moderate white-key repeats (E4)
    for v in [60, 68, 76, 84, 72, 64]:
        evs.append((t, t + 0.14, 64, v, 0))
        t += 0.24
    # Fast white-key repeats (A4)
    t += 0.18
    for i in range(12):
        evs.append((t, t + 0.065, 69, 64 + (i % 4) * 9, 0))
        t += 0.115
    # Fast black-key repeats (G#4)
    t += 0.18
    for i in range(10):
        evs.append((t, t + 0.070, 68, 66 + (i % 3) * 10, 0))
        t += 0.130
    # Rapid octave-apart LH repeat pulse
    t_lh = 0.35
    for i in range(16):
        evs.append((t_lh, t_lh + 0.16, 45, 58 + (i % 2) * 10, 0))
        t_lh += 0.30
    return evs


def make_chords() -> list[tuple[float, float, int, int, int]]:
    """3- and 4-note chords spanning compact, black-key, wide, and dynamic pp->ff contrasts."""
    evs = []
    seq = [
        (0.35, 1.05, [48, 55], [60, 64, 67], 50),         # C maj pp
        (1.15, 1.85, [45, 52], [61, 64, 69], 74),         # A maj mf (black key inner)
        (1.95, 2.65, [46, 53], [62, 65, 70, 74], 96),     # Bb maj7 f (4-note)
        (2.75, 3.45, [44, 51], [63, 68, 72, 75], 112),    # Ab maj ff
        (3.55, 4.15, [42, 49, 54], [61, 66, 70, 73], 82), # F# maj (all black)
        (4.25, 4.85, [40, 47], [64, 67, 71, 76], 64),     # E min wide octave
        (4.95, 5.65, [43, 50], [62, 67, 71, 74], 46),     # G maj pp
        (5.75, 6.75, [36, 43, 48], [60, 64, 67, 72], 108),# C maj ff resolve
    ]
    for a, b, lh, rh, v in seq:
        for p in lh:
            evs.append((a, b, p, max(35, v - 10), 0))
        for p in rh:
            evs.append((a, b, p, v, 0))
    return evs


def make_large_leaps() -> list[tuple[float, float, int, int, int]]:
    """Large 12-24 semitone leaps in both hands with clean rests and rapid landings."""
    evs = []
    rh_leaps = [
        (0.35, 0.72, [60, 64], 76),
        (0.95, 1.32, [79, 83], 88),   # +19 st
        (1.55, 1.92, [65, 69], 72),   # -14 st
        (2.15, 2.52, [84, 88], 96),   # +19 st
        (2.75, 3.12, [61, 68], 84),   # -23 st to black keys
        (3.35, 3.72, [80, 85], 92),   # +19 st black keys
        (3.95, 4.32, [62, 67], 78),
        (4.55, 4.92, [86], 94),       # +24 st
        (5.15, 6.10, [60, 64, 67], 70),
    ]
    lh_leaps = [
        (0.35, 0.72, [36], 82),
        (0.95, 1.32, [55, 59], 70),   # +19 st
        (1.55, 1.92, [34], 84),       # -21 st black key
        (2.15, 2.52, [53, 58], 72),   # +19 st
        (2.75, 3.12, [37], 86),       # -16 st black key
        (3.35, 3.72, [56, 61], 74),   # +19 st
        (3.95, 4.32, [31], 88),       # -25 st
        (4.55, 4.92, [50, 55], 76),
        (5.15, 6.10, [36, 48], 78),
    ]
    for a, b, ps, v in rh_leaps + lh_leaps:
        for p in ps:
            evs.append((a, b, p, v, 0))
    return evs


def main() -> None:
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    builders = [
        ("syn_slow_legato", "Slow legato (overlapping cantabile, mixed white/black)", make_slow_legato),
        ("syn_scale_thumb_under", "Scale with thumb-under (C major + G major, L+R)", make_scale_thumb_under),
        ("syn_fast_arpeggio", "Fast arpeggio (2-octave broken chords, mixed keys)", make_fast_arpeggio),
        ("syn_octaves", "Octaves (parallel + broken, white/black)", make_octaves),
        ("syn_repeated_notes", "Repeated notes (moderate + rapid white/black)", make_repeated_notes),
        ("syn_chords", "Chords (3-4 note, black-key, wide, pp->ff)", make_chords),
        ("syn_large_leaps", "Large leaps (14-25 st both hands)", make_large_leaps),
    ]
    clips = []
    for cid, desc, fn in builders:
        path = CLIP_DIR / f"{cid}.mid"
        evs = fn()
        info = write_midi(path, evs)
        clips.append({
            "id": cid,
            "kind": "synthetic",
            "description": desc,
            "path": path.relative_to(ROOT).as_posix(),
            "start": 0.0,
            "end": round(info["durationS"] + 0.5, 2),
            "sha256": sha256_file(path),
            **info,
        })

    # Add 2 real excerpts (KEEP external/corpus/heldout/ strictly untouched!)
    real_specs = [
        ("real_river_excerpt", "River Flows in You excerpt (00:38..00:46, incl. 00:42.2)", "external/runs/studio-edits/_src/River_flows_in_you.mid", 38.0, 46.0),
        ("real_titanic_hard", "Titanic excerpt (full 0..12.5s, wide chords & leaps)", "external/runs/natural-round3-check/titanic-excerpt.mid", 0.0, 12.5),
    ]
    for cid, desc, rel, t0, t1 in real_specs:
        p = ROOT / rel
        assert p.is_file(), f"Missing real clip: {p}"
        clips.append({
            "id": cid,
            "kind": "real_dev",
            "description": desc,
            "path": rel,
            "start": t0,
            "end": t1,
            "sha256": sha256_file(p),
        })

    manifest = {
        "version": 1,
        "heldoutPolicy": "external/corpus/heldout/ kept strictly untouched for final validation",
        "referenceDataPolicy": "No outside motion datasets or style_targets.json read (commercial-clean)",
        "rig": "v8",
        "renderModel": "natural7",
        "clips": clips,
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Wrote {len(builders)} synthetic MIDIs + {MANIFEST.relative_to(ROOT).as_posix()} ({len(clips)} clips total)")
    for c in clips:
        print(f"  {c['id']:22s} [{c['start']:4.1f}..{c['end']:4.1f}s] sha256={c['sha256'][:12]} notes={c.get('noteCount', '?')}")


if __name__ == "__main__":
    main()
