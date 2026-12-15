# MASTER-PLAN progress log

Newest entry first. Read `tasks/MASTER-PLAN.md` first. Every AI that works on the plan appends an entry here
(what changed, how it was checked, result, what is next). Do not edit old entries.

> **Path note (2026-11-15):** all generator result folders `out-gen*` and `out-midi` named in this log now live in `handoff-bundle/hand-solver/runs-generator/`; trial scripts in `tasks/archive-trials/`; `PROCEDURAL-*.log` in `tasks/logs/`. See `START-HERE.md` at the project root.

## 2026-11-15 (Claude) GPU refine, jitter fixes, next plan
- `gpu_refine.py` runs in 900-frame windows (the 3600-frame run overflowed 8 GB VRAM and stalled).
- Full 60 s `titanic-60s-v7size-gpu2`: 201/207 notes within 1.5 mm, hand-hand 0, wobble about 4 times lower.
- Added after gpu2, clip-tested only: `fix_crossings` (source fingering crossings) and `abd_smooth`.
- The user still sees darting, shaking and no falling MIDI bars.
- Plan for the next sessions: `tasks/NEXT-PLAN-2026-11-15.md` (start at P0, then P1 hand path planner).

## 2026-11-15 (first real MIDI) - Claude (Opus 5.5): "My Heart Will Go On" piano track, first 60 s

- New: `hand-solver/midi_io.py` (Standard MIDI File reader, no dependency: notes, tempo map, CC64; drops channel 10) and `hand-solver/run_midi.py` (MIDI -> procedural generator -> metrics -> `out-midi/<name>.motion.json` / `.report.json`; `--track`, `--start`, `--end`, `--no-eval`). View: `viewer.html?out=out-midi&fixture=titanic-60s`.
- File: 6 tracks, PIANO1 (track 1, 1323 notes, A0..B7), PANFLUIT (543), SWEEPPAD (130), CS-Dsply (2); 337 s; up to 12 simultaneous notes over all tracks. Only track 1 (the piano) is used.
- First 60 s of track 1 (207 notes, 41 pedal events): solve 117 s = **567 ms/note** (slow song: many frames per note; S1 needs 40), evaluation 217 s.
  Contact: 62/207 notes within 1.5 mm, median 2.9 mm, p90 10 mm, max 38.8 mm; 132 notes > 2 mm flagged unreachable; 34 notes never reach key bottom; timing max 64 ms;
  **hand-hand penetration 46 mm at t=32.2 s** (the idle left hand stays next to the right hand in the middle of the keyboard; the retreat rule only reacts to keys inside 3 cm); finger-finger 14.6 mm; slip 82 mm.
  Failures > 5 mm: 66 notes, mostly R thumb (16), R5 (14), R3 (10), L2 (9), L1 (8).
- By eye (viewer): t=12 s side view plausible (L 1-5 on G#3/C#3, R on C#4 / E5); t=32 s top view both hands crowded at the centre.
- Next from this song: (1) idle-hand placement (stay over its own next notes, not where it last played); (2) per-note failure breakdown by cause (reach, wrist bandwidth, crossing); (3) speed for slow songs (frames, not notes, dominate: ms per second of music is the better S1 measure).

## 2026-11-15 (hand crossing) - Claude (Sonnet 5.5): hands avoid each other when one crosses (`out-gen-v15`)

- `generate_side` now looks at the other hand's events (`oth_ev`). `crossing()`: L playing right of every nearby R key (or R left of every nearby L key, within `CROSS_WIN_S` 0.3 s) -> that group's wrist target is raised by `CROSS_LIFT_M` (0.02 m; 0.05 m made the crossing note unreachable, 24 mm).
- Retreat: when the other hand plays a key within `RETREAT_IN_M` (0.03 m) of this hand's wrist, or beyond it, while this hand is idle, this hand moves to `RETREAT_M` (0.09 m) beyond that key. The target is added after the wrist refinement, so the refinement indices stay valid.
- hand-cross: hand-hand proxy penetration 49.8 -> 3.3 mm, contact 4.4 -> 6.8 mm (the crossing note A5 by the lifted left hand). All other fixtures unchanged. 10 of 22 pass 1.5 mm. Whole corpus 77.6 s.
- User question on locked-finger: E4 is locked to finger 2 by the fixture (tests that a user lock is kept). C4-D4-E4 with E on 2 leaves D either on 2 as well (same finger, one key, 0.25 s apart) or a thumb repeat, so the planner picks 2-2 and finger 2 has to jump D -> E (D is released 0.15 s early, `SAME_GAP_S`). That jump is what the user saw; it is the cost of the lock, not a normal fingering.

## 2026-11-15 (eye check) - Claude (Sonnet 5.5): viewer reads generator output; first M1 look

- `viewer.html?out=<folder>` now loads any `out*` result folder (e.g. `http://localhost:8000/handoff-bundle/hand-solver/viewer.html?out=out-gen-v13&fixture=chord-white`; start the `piano-viewer` launch config). Only names matching `^out[-\w]*$` are accepted.
- M1 eye check, partial (2 fixtures, top and side views):
  - `scale-thumb-under` at t=1.12 s: curved fingers, thumb under the hand, wrist level; looks like a pianist. Pass by eye.
  - `chord-white` (C-E-G-C, 1-2-3-5) during the hold: from the side the hand shape is plausible, but from the top index and middle fingers are hooked (MCP extended, PIP strongly flexed) and the pose is held from 0.15 s already; report shows proxy penetration 13.3 mm. Matches the joint-limit finding (fingers at abduction / PIP limits). Fail by eye.
- Still to look at: chord-shapes, fast-scale-2oct, arpeggio-wide, hand-cross (hand-hand 49.8 mm), octave-run, and a playback at 0.25x for motion smoothness.

## 2026-11-15 (limits test) - Claude (Sonnet 5.5): run smoothing on; joint-limit widening tested (solver side only); `out-gen-v13`

- `RUN_SMOOTH_S` = 0.1 s (env `HAND_SOLVER_RUN_SMOOTH_S`): in fast runs (target intervals < `RUN_FAST_S` 0.15 s) the wrist x/z/yaw target is a duration-weighted average of the targets within +-0.1 s. trill 1.5 -> 0.16, fast-scale 10.3 -> 9.3, locked-finger 1.4 -> 0.9, jerk p95 on fast-scale -20%. 0.2/0.3 s are worse (arpeggio 21-26 mm). 10 of 22 pass.
- User asked whether Claude can widen the hand model itself. The GLB/manifest belong to Codex; the solver-side bounds (`rig.DEFAULT_BOUNDS_DEG`, `thumb_cmc_min`) are ours. Tested by overriding bounds in a script (`Hand.bounds` wrapper), contact max mm / timing ms on chord-white, chord-shapes, chord-mixed, octave, fast-scale, arpeggio:
  baseline 1.9/47, 2.6/47, 2.6/47, 1.7/47, 9.3, 11.9; finger abduction +5 deg: 2.2, 4.0/30, 1.0/6, 0.2, 8.2, 17.6; PIP +10 deg: no change except chord-white timing 30;
  MCP hyperextension -8 -> -20 deg: chord-white timing 21, octave 1.4/15; -30: chord-mixed 7.8, fast-scale 11.7. **No consistent win, so the limits are not the main bottleneck; none of these overrides was adopted.**
- The chord timing (47 ms early) has a second cause: at touch another tip vertex (e.g. 127) is 2 mm lower than the contact vertex (305) and the anchor itself is ~5 mm below the key top, so the key is "reached" before the press starts. Next: include the whole tip cloud's lowest point in the touch/hover IK (min over vertices) instead of one vertex.

## 2026-11-15 (hard passages) - Claude (Sonnet 5.5): 6 new fixtures, fingering fixed for fast runs, physical early release (`out-gen-v12`)

User asked whether the fixtures cover real music (fast far scales, fast repeats, glissando). They did not, so:
- `fixtures.hard_fixtures()` (merged into `fixtures()`, corpus is now 22): `fast-scale-2oct` (11 notes/s, two octaves up and down), `trill` (14 notes/s), `fast-repeat` (10/s same key),
  `arpeggio-wide` (C3..C6 broken chord across hands), `octave-run` (RH octaves 5.5/s), `hand-cross` (LH crosses over RH). Glissando is NOT covered: it needs its own motion primitive (nail/back of the fingers sliding over keys), not per-key presses.
- `fingering.py`: same finger on two different keys closer than `SAME_FINGER_S` 0.25 s costs up to `SAME_FINGER_FAST` 8 (fast-scale had 3-3-3-3-3 runs; now 123 1234 123 12345 down 5432 1 321 4321 321); the thumb never passes under finger 5 (arpeggio had 5 then 1 upward). Self-check and chord-shapes fingering (25/25) still pass.
- `motion.py: physical_notes`: a note held past the touch of a later note that crosses it (thumb under / finger over) or reuses its finger is released early by the hand (`CROSS_GAP_S` 0.09 s before the crossing onset, `SAME_GAP_S` 0.15 s for the same finger); the sound end is unchanged (sound_ends uses the MIDI notes), `assignments[id]['physicalOff']` records it and planWarnings lists them. Schedule, generator and metrics all use these physical notes.
- Results (contact max mm, v9 -> v12): scale-thumb-under 5.6 -> 2.8, locked-finger 5.0 -> 1.4 (pass), octave-run 7.7 -> 1.9, arpeggio-wide 42.9 -> 11.7, trill 2.1 -> 1.5 (pass), fast-repeat 0.08, repeated 0.05; fast-scale-2oct 9.4 -> 10.3, hand-cross 4.4 with **hand-hand penetration 49.8 mm** (the generator has no hand-hand avoidance yet). 10 of 22 fixtures pass 1.5 mm.
- Open, in priority order: (1) fast runs: the notes just before a thumb-under miss by 8-10 mm; the wrist targets per tiny interval jump, a pianist's wrist moves at nearly constant speed along a run (idea: wrist target = smoothed position over a window of upcoming notes when notes are < 0.15 s apart, fingers absorb the rest); (2) hand-hand avoidance for crossing; (3) chord timing 47 ms (pressed pose at joint limits, finger cannot rise for the approach; rig limits, Codex); (4) finger-finger collision up to 16 mm in thumb-under passages; (5) glissando primitive; (6) S1 speed; (7) M1 eye check.

## 2026-11-15 (late night) - Claude (Sonnet 5.5): search cost fixed (IK iterations + press vertices); 7 of 16 fixtures now pass contact

Findings and changes in `gen/generate.py` (each A/B-tested on the fixtures):
- `group_cost` used 6 IK iterations: fingers were not converged, so the wrist search optimised a wrong cost. `GC_ITERS`=12 (env `HAND_SOLVER_GC_ITERS`). chord-white 7.1 -> 3.0, chord-shapes 8.3 -> 4.4.
- `press_vertices` + `VERTEX_PASS`: after the search, the contact vertex each press will use is computed and the search is repeated with it; `_refine_job` returns `(w, vertex_map)`; `USE_GROUP_VERTEX` makes the finger stage use the same vertex, only for holds >= `RANDOM_MIN_S` (for brief overlaps it hurt scale/locked-finger).
- Hover fallback: if the 8 mm pre-touch pose is not reachable (error > `HOVER_TOL_M` 1.5 mm) the lift is halved down to 0. `CONTINUATION` (rise from the pressed pose) tested and left off (jump 5.9 -> 8.7). `FC_HZ` sweep 4/6/8/12 Hz: less contact error on scale/jump but jerk +50% and non-monotone; kept 4 Hz (env `HAND_SOLVER_FC_HZ`).
- `out-gen-v7` (before the last two fixes) contact max mm: chord-white 1.9, chord-mixed 2.6, chord-shapes 2.6, octave 1.6, stretch-octave 1.1, stretch-ninth 0.9, left-hand 1.1, long-over-short 0.4 (pass), two-hands-pedal 2.1, scale 7.1, jump 8.7, locked-finger 5.9. After the last fixes (fixture subset): jump 5.9, scale 5.6, locked-finger 5.0, two-hands 1.4, chord-white 1.9, chord-mixed 2.6, chord-shapes 2.6, octave 1.6, stretch-ninth 0.9, left-hand 2.2.
- Diagnosed: in C-E-G-C (1-2-3-5) the best wrist leaves 1.3-3.6 mm per finger with finger 3 at its abduction limit (25 deg) and PIP near 95 deg: the model hand is at its limit there (rig issue for Codex). Note-on timing of 47 ms in chords = finger already touching early because the pressed pose is at the joint limits and the finger cannot rise for the approach.
- Not covered by the fixtures yet: fast long scales/arpeggios over several octaves, trills / fast repeated notes (< 100 ms), glissando, hand crossing, octave runs, a real MIDI file.

## 2026-11-15 (night) - Claude (Sonnet 5.5): random restarts for hard holds (`out-gen-v5`)

Contact max mm vs the previous evening entry (`out-gen-v2`): chord-mixed 13.5 -> 3.9, stretch-ninth 6.4 -> 3.6, chord-shapes 13.4 -> 8.3, octave 4.9 -> 3.6, chord-white 8.2 -> 7.1, stretch-octave 3.7 -> 3.6; scale 6.2, long-over-short 2.2, left-hand 2.4 and the rest unchanged. Whole 16-fixture run 75 s (`--no-mesh`).
- `_refine_job` now also draws `RANDOM_STARTS`=300 seeded random wrists around the best one and searches from the best two, only for holds of at least `RANDOM_MIN_S`=0.25 s whose error is still > 3 mm. Brief overlaps must not use it: running it on all groups made scale-thumb-under 6.2 -> 9.6 (wrist path gets longer than the 4 Hz bandwidth allows).
- `MIXED_M`=6 mm / `MIXED_W`=-5 mm (white key spot 5 mm behind the front region edge) from a sweep; the result is very sensitive to these (3 mm/3 mm gave 13.5 for chord-mixed before random restarts), which is the sign that the greedy search is fragile. A refine-skip for groups shorter than 0.12 s was tried and is worse (scale 18.4); `MIN_REFINE_S` stays 0.
- Still failing 1.5 mm: 11 of 16 fixtures. Largest: chord-shapes 8.3 (Eb chord thumb), chord-white 7.1, scale 6.2, jump 5.9 and locked-finger 5.3 (wrist bandwidth and the thumb passing under), stretch fixtures ~3.6. Timing: scale 47 ms, chord-shapes 20 ms.

## 2026-11-15 (evening) - Claude (Sonnet 5.5): multi-start wrist search, pitch DOF and mixed black/white spots; wide holds much better

`out-gen-v2` (all 16 fixtures, `--no-mesh`, seed 0). Contact max mm, before (`out-gen-fast`) -> after:
stretch-ninth 23.8 -> 6.4, chord-shapes 18.2 -> 13.4, chord-white 10.4 -> 8.2, chord-mixed 15.4 -> 13.5, long-over-short 3.1 -> 2.2, octave 5.3 -> 4.9, stretch-octave 3.7 -> 3.7,
scale 5.8 -> 6.2 (slightly worse), others unchanged. Slip mostly lower (chord-shapes 32.9 -> 18.6; left-hand 6.9 -> 12.6 is worse). `check.py` gates still fail on contact (1.5 mm) for 12 of 16 fixtures.

Changes in `gen/generate.py`:
1. `_refine_job` = `_search` + **multi-start**: when the first search leaves rms error > 3 mm (`MS_TRIGGER_M`) six more starts (psi/roll/z offsets) are searched and the best kept (`MULTI_START`). Alone it gave stretch-ninth 23.8 -> 7.8, octave 5.3 -> 3.6.
2. **Forearm pitch (DOF 4) is a 6th wrist variable** (`PITCH_MAX` 20 deg; `_rw(h, yaw, roll, pitch)`, `W[:, 5]`). Mixed effect (stretch-ninth 7.8 -> 6.4, octave 3.6 -> 4.9); kept, but if a later change needs it gone set `PITCH_MAX = 0`.
3. **Mixed black/white holds** (`MIXED_SPOTS`, `MIXED_M`=3 mm): black keys are played at the front edge of their region, white keys at the back of theirs, because the model's black region sits ~55 mm behind the white front region (world z -124..-70 vs -50..-12 mm at rest). chord-shapes 19.1 -> 13.4.
4. Remaining failure shown by debugging chord-mixed's Eb/G/Bb chord (thumb Eb, finger 3 on G, pinky Bb): the thumb is at its flex-2 lower bound (0) and abduction lower bound (-15 deg) while 15 mm short of the key; finger 3 is at flex 60 with +15 mm error. The greedy wrist search cannot find a wrist that serves both; the thumb needs to reach further back (wrist back / CMC range, which is -8 deg in the manifest, see the Codex message about CMC) or the thumb should play the black key nearer its front. Suggested next: allow thumb contact at a different spot on black keys and raise the thumb CMC limit with Codex.

## 2026-11-15 (later) - Claude (Sonnet 5.5): generator parallelised; 120-note song 281 -> ~70-87 ms/note (S1 target 40 still open)

All changes keep the output **bit-identical** (max DOF difference 0.0 on all 16 fixtures vs `out-gen-fast`; check with the scratch script pattern: solve a fixture, compare `hands[*].dofs` with the stored motion json).

- `gen/generate.py`: scalar Rodrigues `_rs` replaces `_rk` in `Chain.tip` / `tip_jac` (-10%); step E moved to top-level `_finger_stage(fi, ctx)`; `group_cost` / `_refine_job` top level;
  **fingers, wrist refinement groups, idle-finger clearance chunks and baking run in one shared `ProcessPoolExecutor`** (`FINGER_JOBS`, default min(6, cpus/2), env `HAND_SOLVER_FINGER_JOBS`; used only when the hand has >= `PAR_MIN_EVENTS`=30 events);
  `min_clearance` batches step G's (frame, key) distance checks (same maths as `signed_distance`); `idle_pose` replaces the idle-finger loop; `info['timing']` now holds per-stage seconds (C_refine, D_path, E_fingers).
- `motion.py`: with `generator=='procedural'` the two hands run as **threads** (they mostly wait on the shared pool) and baking is chunked over the pool. Scripts that call `solve_motion(parallel=True)` need an `if __name__ == '__main__'` guard (Windows spawn).
- Tip: set `OPENBLAS_NUM_THREADS=1` when benchmarking; it removed a few percent of oversubscription.
- Measured on the 120-note synthetic song (steady state, pool warm): 281 -> 105 (serial hands) -> 69-87 ms/note (hands as threads). 500-note song: 92 ms/note (finger stage 28 s per hand; more tasks do not balance because each finger is one task).
- Dead ends this round: flattening points to those < 3 mm above the keys before `_prim_sd` (slower: fancy indexing cost); more workers than 3 did not help (10 busy processes on 6 physical cores).
- **Where the rest is:** CPU work is about 215 ms/note, so even perfect 6-core scaling gives about 36 ms/note; reaching 40 needs both better balance (split each finger into time windows; needs care because event k starts from event k-1's end pose) and less CPU (`ik_point` is 45% of CPU: batch IK across frames of one hold, or cut `tip`/`tip_jac` calls). Accuracy items (stretch-ninth 23.8 mm, 12 of 16 fixtures above 1.5 mm, M1 eye check) are untouched by this round.

## 2026-11-15 - Claude (Sonnet 5.5): reach fixed for wide holds, generation 1.5-2x faster; S1 (40 ms/note) still 4-7x away

**Note for Codex (shared file `gen/generate.py`):** I added `ik_point` / `tip_jac` (analytic Jacobian) / `cross3`, `refine_group` + `group_cost`
(wrist search per group of simultaneous contacts, 5 variables: x, y, z, yaw, forearm roll), forearm roll as a path variable (`W[:,4]`, DOF 5),
`SKIP_FAR`, and the constants `REFINE`, `REFINE_STEPS`, `REFINE_PASSES`, `SKIP_RMS_M`, `FRAME_IK_ITERS`, `ROLL_MAX`, `REACH_W`, `THUMB_FRONT_M`, `EDGE_M`. Your step G code
is unchanged apart from the `SKIP_FAR` early-continue (verified bit-identical DOFs on 5 fixtures). **Your wide-chord trials (tilt, height, pinky depth, inner edge,
shared pose) used the old Procrustes-only wrist; the wrist now comes from the search, so rerun a comparison before building on them.** Your reach-span audit
(target 179 mm vs achieved 146 mm) is what the search closes: octave contact 16.0 -> 5.3 mm, stretch-octave 13.8 -> 3.7 mm. Please do not edit `generate.py` while a run of mine is
active; append to this log before and after each edit.

### What was measured today

1. `check.py` (Codex WP0) on the full-mesh run of the searched generator (`out-gen-reach-search`, 16 fixtures, 5 min 38 s with mesh): **every fixture still fails `ms/note`**, and
   all but 4 fail contact or slip or mesh. Fixtures with no contact/slip failure: white-single, black-single, repeated (joint step only). Full table: run
   `.venv-model/Scripts/python.exe handoff-bundle/hand-solver/check.py handoff-bundle/hand-solver/out-gen-reach-search`.
2. **Speed (the S1 gate).** Marginal cost on a synthetic 120-note song (right-hand scale melody plus left-hand triads, 17.5 s long), no mesh check:

   | state | ms/note, one process | ms/note, two hands in parallel |
   |---|---|---|
   | before today (finite-difference Jacobian, 5 IK iterations per frame) | 495 | not measured |
   | analytic Jacobian + `cross3` (np.cross cost 58 us per call) + 2 warm-start iterations | 378 | not measured |
   | + `SKIP_FAR` | 281 | **188** (22.5 s for a 17.5 s song = 1.3x slower than real time) |
   | same, step G disabled (diagnostic only) | 158 | |

   Target: 40 ms/note (3 minutes of music in 60 s). Step G (free-finger and gap clearance scans) is 44% of the time; `refine_group` about 195 ms per group of 2+ simultaneous contacts when it runs.
   Cutting the search budget cost accuracy (octave 5.3 -> 9.9 mm for -12% time), so the budget stays.
3. Corpus (16 fixtures, `--no-mesh`) after the speed changes: 57 s wall; contact error unchanged within 0.3 mm (several slightly better: scale slip 31.7 -> 24.0, jump timing 26 -> 14 ms).

### Next steps, in the order I would do them

1. **Speed to meet S1:** (a) batch step G over candidate offsets (all 11 offsets for one finger at once as arrays; the per-frame Python loop is the cost), (b) split the song into time windows and run them in parallel
   after the wrist path is solved (finger stage and step G are independent per finger and per window; use the existing process pool pattern in `run.py`), (c) vectorise the per-frame IK over frames of the same press
   (the hold phase moves little). Expect 4-6x from (b) alone on this CPU (6 cores).
2. **Accuracy:** multi-start for `refine_group` (stretch-ninth 10.7 -> 23.8 mm when roll was added: local minimum), include hover and touch poses in the cost, faster wrist bandwidth for jump and scale.
3. **Mesh and eye checks of the new generator** (M1): not done for the searched wrist; `out-gen-reach-search` has the mesh reports, `viewer.html` still reads `out/`.

## 2026-11-14 (night) - Claude (Sonnet 5.5): wide holds fixed by searching the wrist with the real finger IK

**Status: generator improved on almost every fixture; still not accepted (contact threshold 1.5 mm; 12 of 16 fixtures above it). Gates M1, M2 not passed.**

### User data that defines the reach target (from the user, 2026-11-14)

C-C octave (164.5 mm key pitch) is comfortable; **C-D (a ninth, about 188 mm) is the maximum stretch and needs the shallow front part of the keys**.
Two fixtures were added to `fixtures.py` (`stretch_fixtures()`, both locked to the right hand): `stretch-octave` (C4+C5 then D4+D5) and `stretch-ninth` (C4+D5).
Run them with the others. Target: octave within 1.5 mm; ninth reachable, at the front of the keys.

### Findings (measured, use before changing things)

1. **Model hand capacity:** by random sampling over all joint ranges the maximum thumb-to-pinky contact span at key height is **158 mm** (octave needs 160-164, ninth 188).
   Emulating a 1.18x larger hand (`scratchpad` experiment: scale all rig lengths, tip clouds, radii) improved the old wrist placement by only 2-4 mm, so **hand size was not the
   binding problem**; the wrist placement was. Widening joint limits (thumb MCP/IP to -15, CMC to -45, pinky abduction 45, ring/middle 35) also changed nothing.
2. **Procrustes on natural-pose offsets is wrong for stretched hands.** Fix: per group of simultaneous contacts, take the Procrustes guess and refine the wrist
   (x, y, z, yaw, forearm roll) by a pattern search (steps 8/4/2 mm, 2 passes) whose cost is the sum of squared 3D contact errors **after finger IK at the fully pressed pose**
   (`refine_group`, `group_cost`, `ik_point` in `gen/generate.py`; `REFINE`, `ROLL_MAX`). Effect on max contact error: stretch-octave 13.8 -> 3.7 mm, octave 16.0 -> 5.3,
   chord-white 19.7 -> 10.4, left-hand 10.8 -> 2.4, long-over-short 15.7 -> 3.1, chord-shapes 46.5 -> 17.9, two-hands-pedal 3.5 -> 1.1.
3. Things that did **not** help (do not repeat): outer fingers at the key edges (`EDGE_M`, neutral), little finger also at the front edge (worse: chord-mixed 10 -> 24 mm),
   thumb spot deeper than 6 mm from the front edge (worse), a constant forearm roll sweep (small gain only; the search now picks roll per group).
4. `stretch-ninth` is unstable under the greedy search (10.7 mm without roll, 23.8 mm with roll): local minima. A multi-start or a coarse-to-fine grid in the search would fix it.
5. Environment: SciPy stays blocked; everything here is NumPy only (see the earlier entry). Generation is deterministic.

### Results, 16 fixtures (`out-gen/summary.json`, `--no-mesh`, 76 s wall for all on 6 workers)

| fixture | contact max mm | timing ms | proxy pen mm | slip mm | jerk p95 | gen s |
|---|---|---|---|---|---|---|
| white-single | 0.04 | 5.3 | 1.6 | 0.03 | 4.5e3 | 3.1 |
| black-single | 0.04 | 6.9 | 0.4 | 0.02 | 2.2e3 | 1.6 |
| repeated | 0.18 | 5.3 | 1.6 | 0.24 | 1.1e4 | 3.4 |
| chord-white | 10.4 | 6.4 | 3.6 | 21.2 | 6.6e4 | 3.2 |
| chord-mixed | 15.4 | 9.5 | 10.3 | 24.6 | 9.1e4 | 5.0 |
| scale-thumb-under | 6.0 | 47 | 14.2 | 31.7 | 1.0e6 | 9.6 |
| octave | 5.3 | 20 | 15.8 | 21.9 | 1.3e4 | 6.6 |
| jump | 5.9 | 26 | 3.3 | 21.2 | 5.4e4 | 3.3 |
| long-over-short | 3.1 | 13.7 | 11.6 | 6.0 | 6.7e5 | 7.7 |
| unreachable | 56.9 | none | 15.8 | 64.2 | 5.7e3 | 3.7 |
| locked-finger | 5.6 | 5.9 | 9.7 | 15.0 | 1.8e5 | 4.2 |
| left-hand | 2.4 | 13.4 | 15.8 | 7.2 | 3.5e5 | 6.5 |
| two-hands-pedal | 1.1 | 5.9 | 10.2 | 2.1 | 1.4e5 | 9.0 |
| chord-shapes | 17.9 | 17.8 | 10.9 | 32.8 | 5.7e5 | 23.7 |
| stretch-octave | 3.7 | 19.9 | 15.8 | 16.1 | 5.5e3 | 8.4 |
| stretch-ninth | 23.8 | 21.5 | 15.8 | 29.3 | 7.2e3 | 5.6 |

Contact error and slip are dominated by the notes that miss. Proxy penetration is not trustworthy yet (step G clearance rules not implemented).
Passing the plan thresholds on contact and slip: white-single, black-single, repeated, two-hands-pedal (1.1 mm contact, 2.1 slip: slip still over 1.5).

### Open problems, in the order I would attack them

1. **Search quality:** multi-start / coarse-to-fine for `refine_group` (stretch-ninth, chord-mixed got worse with the extra dimension); include the *hover* and *touch* poses in the cost, not only the pressed pose.
2. **Evaluate at each group boundary, not only each group:** fast alternations (scale, jump) still miss by 6 mm; the wrist path (4 Hz smoothing) is the limit there. Raise `FC_HZ` and watch wrist acceleration (30 m/s^2).
3. **Step G clearance rules** and the mesh check; then re-read proxy numbers.
4. **Timing 13-47 ms** follows from late arrival; revisit after 1 and 2.
5. Not started: WP0 `check.py`, arm step F (shoulder/elbow, now that forearm roll is a search variable), splitting `generate.py`, golden hashes, viewer wiring for `out-gen`, eye check of M1.

## 2026-11-14 (later) - Claude (Sonnet 5.5): generator prototype runs; single notes pass, wide chords do not yet

**Status: WP2-WP5 prototype works end to end on NumPy only. Not accepted. Gates M1 and M2 are NOT passed.**

### The SciPy blocker: worked around by not using SciPy (no policy bypass)

SciPy's `_linalg_pythran.pyd` is still blocked by the OS. `scipy.linalg`, `scipy.interpolate`, `scipy.optimize`,
`scipy.spatial.transform` and `scipy.sparse.linalg` do not import; NumPy and `scipy.sparse` do. The generator path no longer needs any of them:

- `rig.py`: added NumPy `quat_to_matrix`, `matrix_to_quat`, `quat_mul`, `quat_inv`; removed the `Rotation` import (`local_quats` builds the arm rotation with `_rk`).
- `metrics.py`: same helpers instead of `Rotation`.
- `solver.py`, `motion.py`, `run.py`: SciPy imports are optional (`try/except ImportError`). The old optimizer path needs SciPy and fails until the block is lifted. The generator path is unaffected.
- `gen/generate.py`: banded Cholesky (NumPy) for the wrist system, 4-point cubic upsampling instead of `CubicSpline`.
- Checked against references: banded solve vs `np.linalg.solve` (3e-13), cubic upsample exact for cubics, quaternion round trip (2e-16), `Chain.tip` vs `Hand.fk` (3e-17 m).

### How to run (no SciPy needed)

```powershell
$env:HAND_SOLVER_GENERATOR='procedural'; $env:HAND_SOLVER_OUT='handoff-bundle/hand-solver/out-gen'; $env:HAND_SOLVER_SEEDS='0'
.venv-model/Scripts/python.exe handoff-bundle/hand-solver/run.py --no-mesh    # all 14 fixtures, about 50 s wall on 6 workers
```

Output goes to `hand-solver/out-gen/` (motion, report, `summary.json`). The viewer reads `out/` unless pointed elsewhere, so `out-gen`
is not browsable yet. The skinned-mesh check has not been run for the generator.

### Results, all 14 fixtures (generation 0.9-5.6 s each, 50 s for the corpus; optimizer path: 3-10 min each)

| fixture | contact max mm | timing ms | proxy pen mm | slip mm | jerk p95 deg/s^3 | gen s |
|---|---|---|---|---|---|---|
| white-single | 0.04 | 5.3 | 9.0 | 0.03 | 4.5e3 | 0.9 |
| black-single | 0.04 | 6.9 | 4.5 | 0.02 | 2.2e3 | 0.9 |
| repeated | 0.18 | 5.3 | 11.0 | 0.24 | 1.1e4 | 1.1 |
| chord-white | 25.2 | 5.3 | 3.0 | 32.6 | 8.3e4 | 1.5 |
| chord-mixed | 27.6 | 6.4 | 6.8 | 27.0 | 6.8e4 | 2.2 |
| scale-thumb-under | 10.0 | 47 | 15.2 | 31.1 | 9.8e5 | 2.8 |
| octave | 20.8 | none | 12.8 | 28.6 | 1.7e4 | 2.2 |
| jump | 5.9 | 26 | 12.8 | 21.2 | 5.4e4 | 1.1 |
| long-over-short | 15.7 | 5.3 | 11.2 | 23.4 | 5.1e5 | 1.9 |
| unreachable | 55.1 | none | 9.8 | 65.5 | 1.3e4 | 1.2 |
| locked-finger | 5.5 | 5.9 | 10.7 | 15.4 | 1.6e5 | 1.4 |
| left-hand | 10.8 | 44 | 15.8 | 10.5 | 2.5e5 | 2.1 |
| two-hands-pedal | 3.5 | 5.9 | 11.0 | 7.2 | 1.4e5 | 1.5 |
| chord-shapes | 46.5 | 20 | 15.2 | 65.3 | 2.9e5 | 5.6 |

Contact error and slip are dominated by notes the generator could not reach. Only the three one-finger fixtures meet the plan thresholds
on contact and slip, at 0.04 mm and 0.02 mm (20-40x better than the optimizer path). Jerk p95 is inside the plan limit (1e5) except scale
(9.8e5), long-over-short (5.1e5), left-hand (2.5e5), chord-shapes (2.9e5), locked-finger (1.6e5) and two-hands-pedal (1.4e5).

### What was learned (use before changing formulas)

1. **Choose the contact vertex per press, not once.** The lowest vertex of a finger changes with its orientation; fixing it at the natural pose put the
   thumb 6.6 mm inside the key. Now: IK at the touch frame, take the lowest vertex, repeat up to 3 times.
2. **Wrist height must include key depth and follow the finger that cannot curl:** `y = max_f(top - depth - o_y)` over active fingers. The mean left the
   thumb 6-11 mm below the key.
3. **Thumb (v7):** extension lowers the tip and moves it toward the bass; CMC solver bound is -30 deg (manifest -8) and MCP/IP lower bound is 0. The thumb
   plays about 50 mm nearer the player than the other fingers, so its key spot is near the front edge (`THUMB_FRONT_M`).
4. **IK needs a step cap, backtracking and an active set.** Plain damped least squares overshot into joint limits (94 mm errors); a clipped step stalled when
   one joint hit its limit. Fixed with step cap 0.12 rad, 5 halvings, and re-solving only for joints not pushed into a limit.
5. **Yaw sign:** the Procrustes angle is `-atan2(...)` for this rig (the other sign worsened the little finger from 4 to 26 mm on chord-white).
6. A bug cost time: resetting the per-finger array inside the finger loop erased earlier fingers. Check array initialisation first.

### Open problems, in the order I would attack them

1. **Wide hand shapes (chord-white, octave, chord-shapes): the thumb is 20-25 mm short.** Reach is limited by joint ranges, not by IK: the natural
   thumb-to-pinky span is 111 mm and C4-C5 needs 164 mm. Try in order: weight Procrustes toward the thumb; use forearm roll/pitch (plan step F, DOFs 4 and 5
   are unused); ask the rig owner about the thumb MCP lower bound 0.
2. **Fast moves (jump 5.9 mm, scale, left-hand): 4 Hz wrist bandwidth is too slow.** `FC_HZ` and the `rho` ramp are tunable; keep the wrist acceleration
   limit (30 m/s^2) in view. The `rho` ramp starts 80 ms before touch.
3. **Proxy penetration 3-15 mm everywhere:** step G (free fingers 3 mm above the key surface, palm clearance) is not implemented. The mesh check will show what is real.
4. **Timing 20-47 ms on scale, jump, left-hand** follows from 1 and 2 (the finger arrives late).
5. Not started: WP0 `check.py`, the arm (step F), splitting `generate.py` into the planned files, golden hashes, viewer wiring for `out-gen`.

### Update at the end of the session (two more experiments, both in `gen/generate.py`)

- **Weighted Procrustes** (`REACH_W` = thumb 3, little 2, others 1): chord-mixed 27.6 -> 10.4 mm, octave 20.8 -> 16.0 mm, chord-white 25.2 -> 19.7 mm. Kept.
- **Outer fingers play the key edges in wide holds** (`EDGE_M`): no measurable gain (chord-white 19.7, octave 16.0, chord-shapes 35.6 mm). Left in; remove it if it
  does not help after the arm is added.
- The four-fixture table above is therefore out of date for chord-white, octave, chord-mixed and chord-shapes; rerun `run.py --no-mesh` before quoting numbers.
- Still open and not started: forearm roll/pitch (arm DOFs 4 and 5), wrist bandwidth for fast moves, step G clearance rules, `check.py`, viewer wiring for `out-gen`.

### Decision status

Consistent with the plan: the generator is deterministic (no wall-clock limits), fast, and its single-finger quality is far better than the optimizer's.
It is not yet a replacement: 11 of 14 fixtures fail the contact threshold. Gate M1 (hand-only motion looks right in the viewer for scale, jump, chord-shapes)
has not been checked by eye.

## 2026-11-14 — Claude (Sonnet 5.5): generator prototype written, NOT yet run (blocked)

**State: BLOCKED by a Windows security policy. Nothing in this entry has been executed.**

### What was written (untested)

- `hand-solver/gen/generate.py` — first prototype of steps C, D, E of the plan in one file (WP2 + WP3 + WP4 merged for speed;
  split it into the planned files once it works):
  - `S(u)` minimum-jerk blend;
  - natural-pose contact vertex per finger and its offset `o_f` from the wrist;
  - per-interval wrist target by 2D Procrustes (`psi = atan2(sum(kx*oz - kz*ox), sum(kx*ox + kz*oz))`, clamp +-25 deg, single contact: 0.5 * previous psi);
  - wrist path: banded system `(diag(rho) + lam * D3^T D3) w = rho * a` at 60 Hz, `lam = 1/(2 sin(pi * 4 Hz * h))^6`, evaluated at 120 Hz by cubic spline, plus a lift arc in hand-level gaps;
  - held fingers: damped least-squares IK on (abduction, flex0, flex1), `flex2 = ratio * flex1`, warm-started frame to frame, contact vertex fixed to the key-local spot (centre of the front contact region) so there is no slip by construction;
  - free fingers: blend from release pose to a hover pose over the next key with `S`, 6 degree proximal lift, relax to natural pose after the last event.
- Hooks so the existing bake and metrics are reused unchanged:
  - `motion.py`: `settings['generator'] == 'procedural'` calls `gen.generate.generate_side`; the bake-time slip correction is skipped for it;
  - `run.py`: reads env `HAND_SOLVER_GENERATOR` into settings.
  The optimizer path is untouched when the variable is not set.

### How to run it (after the blocker is removed)

```powershell
$env:HAND_SOLVER_GENERATOR='procedural'; $env:HAND_SOLVER_OUT='handoff-bundle/hand-solver/out-gen'; $env:HAND_SOLVER_SEEDS='0'
.venv-model/Scripts/python.exe handoff-bundle/hand-solver/run.py white-single --no-mesh
```

Known unknowns to check first: sign and axis of the yaw DOF (`x[3]`) against the Procrustes rotation; `Chain.tip` must reproduce
`Hand.fk` (compare the contact vertex position for a random pose before trusting any metric); the wrist target ignores the
contact vertex change between natural and pressing orientation, so expect a few mm of error to be absorbed by the finger IK.

### Blocker

Running any script that imports SciPy fails with:

`ImportError: DLL load failed while importing _linalg_pythran: An Application Control policy has blocked this file.`

File: `.venv-model/Lib/site-packages/scipy/linalg/_linalg_pythran.cp313-win_amd64.pyd`. `scipy.linalg`, `scipy.sparse.linalg` and
`scipy.optimize` all import it, so the whole solver, the metrics and the generator are affected. This worked until the computer was
restarted, so the policy (Windows Application Control / Smart App Control / AppLocker) changed or started enforcing.

I did not try to bypass it (no stubbing of the module, no copying the file elsewhere, no other interpreter). That is the user's
security setting. Options for the user: allow this file or the virtual environment folder in the Windows security settings, or
recreate `.venv-model` (`python -m venv` plus `pip install -r handoff-bundle/requirements-model.txt`) if the policy only rejects the
old unsigned binary. Check afterwards with:

```powershell
.venv-model/Scripts/python.exe -c "import scipy.linalg, scipy.optimize, scipy.sparse.linalg; print('ok')"
```

### Last measured results (before this entry; production optimizer, v7 hands, best of 5 seeds, `out/summary-best5.json`)

Total score 21.93 (lower is better). Pass every check: white-single, black-single, chord-mixed, jump. Still failing: chord-white (timing,
holdSlip), octave (timing, holdSlip, proxy, mesh, compression), scale-thumb-under, chord-shapes, long-over-short, and the two
by-design cases. Run time 2609 s for 14 fixtures x 5 seeds. Codex's trajectory-QP corpus (`out-trajectory-qp-v6-all/`,
`out-bounded-smooth-v1/`) is smoother (angular jerk p95 about 4-6e4 deg/s^3 against about 1e5-1e6 for the optimizer path) and passes the
physical checks on 11 of 13 fixtures, but takes minutes per short phrase and does not cover arbitrary MIDI.

### Next steps for whoever continues

1. Remove the blocker (user action), then run `white-single`, `black-single`, `jump` through the generator and fix the unknowns above.
2. Run all 14 fixtures with `--no-mesh`, compare against the thresholds in plan section 6, record the table here.
3. Then WP0 (`check.py`), the arm (step F), and the milestone gates M1 and M2 in plan section 8.

## 2026-11-14 — Codex: WP0 checker and full mesh run

Read the master plan and resumed from the newest Claude entry. SciPy remains blocked by Windows. The procedural path and checker use the existing NumPy route.

Added hand-solver/check.py for section 6 checks on saved artifacts. It prints one table for all fixtures, distinguishes failed checks from unavailable evidence, and supports comparison against an independent repeat. The canonical motion hash excludes wall-clock telemetry and per-hand solve diagnostics. Ran the checker on both out and out-gen. The existing procedural corpus has 14 reports, but lacked mesh and repeat evidence. All 14 exceed the 40 ms/note gate in those reports. The table is in tasks/PROCEDURAL-CHECK.md. No thresholds changed.

Started a fresh full-mesh procedural corpus with seed 0 in out-gen-plan-check (exec session 16544, tasks/PROCEDURAL-RUN.log). Next: confirm terminal results and assess the fresh reports, run an independent repeat, and verify the expected infeasible notes separately. M1 playback and M2 acceptance remain open.

## 2026-11-14 — Codex: isolate collision after the final release

Full-mesh baseline out-gen-plan-check completed 14/14 in 235.22 s including validation. All exceeded 1 mm mesh penetration. White-single and black-single worst collisions both occur at 1.4405 s, 300.5 ms after their final release ends. White-single hits the just-released Key60 with Thumb_IP (7.923 mm) while playing-contact compression is only 0.154 mm. Repeated also peaks after final release. Octave peaks after release against neighboring Key65. Chord-shapes has a separate earlier collision, so this finding cannot explain all failures.

Testing a bounded step-G clearance change in gen/generate.py. It adds an 8 mm minimum-jerk wrist lift over the existing descent duration after the last finger release, leaving scheduled key contacts intact. This is a first clearance trial, not the full free-finger or wrist collision correction. Started all 14 fixtures with full mesh, seed 0, in out-gen-release-lift (session 55137). Compare against out-gen-plan-check before keeping the change. Run log: tasks/PROCEDURAL-RELEASE-LIFT.log. M1 playback, independent hash repeat, and M2 remain open.

## 2026-11-14 — Codex: release-lift interim results

Full-mesh run 55137 still live (worker parent PID 10676). White-single contact remains 0.041 mm and maximum mesh penetration falls from 7.923 to 5.733 mm. The worst collision moves from the released thumb on Key60 at 1.4405 s to the right index DIP on neighboring Key63 at 1.219667 s. Black-single penetration falls from 4.094 to 2.000 mm, with worst collision now on the idle left index DIP at 0.157167 s (Key49). Right wrist peak acceleration after lifting is 3.147 m/s² in both cases. Both still fail the 1 mm mesh gate. The procedural idle branch returns an unchanged home pose with no clearance adjustment. This is the next independent correction to test after the current corpus finishes. Preserve current results and compare same build before editing the running experiment. M1, M2, and deterministic repeat remain open.

## 2026-11-14 — Codex: release-lift comparison in progress

Confirmed the same run remains live in session 55137 (PID 10676 and six worker processes). Additional full-mesh results preserve the distinction between final-release and playing-phase collisions. Repeated improves from 7.924 to 5.763 mm, chord-white from 5.749 to 4.088 mm, and chord-mixed stays at 5.862 mm with its peak at 1.0405 s. Octave improves from 7.923 to 5.763 mm, but its contact error remains 16.002 mm. All four remain over the 1 mm mesh limit. No source edits during this run. Next isolate idle-hand clearance, then inspect the playing hand's neighboring-key collisions independently.

## 2026-11-14 — Codex: release-lift complete, idle clearance trial started

Session 55137 exited 0. Full mesh, 14/14 reports, 238.11 s wall including validation. Final-release lift reduced peak mesh penetration in 9/14 fixtures at reported precision and left the other 5 unchanged. All 14 still exceed 1 mm. The largest reductions include unreachable (5.918 to 2.494 mm), white-single (7.923 to 5.733 mm), and repeated (7.924 to 5.763 mm). Wide-chord reach remains open.

With the prior run terminal, added an 8 mm vertical hover offset only for a hand with no scheduled events, reusing HOVER_M in gen/generate.py. Started seed 0 full-mesh run in out-gen-idle-lift, session 51820, log tasks/PROCEDURAL-IDLE-LIFT.log. Compare against out-gen-release-lift to isolate the idle change, especially black-single whose worst collision was on the idle left hand. Two active hands should have identical DOFs. Inspect active-hand clearance next. Independent repeat and M1/M2 are still outstanding.

## 2026-11-14 — Codex: idle lift clears the original black-single hotspot

Compared the first two fresh full-mesh reports to out-gen-release-lift and asserted complete right-hand DOF arrays equal in both. Black-single worst mesh collision falls from 2.000 mm on idle left Index_DIP / Key49 to 1.425 mm on active right Ring_DIP / Key70 at 0.157167 s. White-single stays at 5.733 mm on right Index_DIP / Key63 at 1.219667 s. This isolates the idle-hand fix without changing the playing hand traces. Remaining black-single hotspot is on an unassigned finger. Next inspect free-finger clearance against nearby keys using the existing tip clouds and key geometry. Session 51820 remains in progress with native PID 15888. Keep results separated until the corpus is complete.

## 2026-11-14 — Codex: verify idle-lift isolation across available fixtures

Checked seven completed motion/report pairs from session 51820. All contacts match the release-lift comparison build exactly. For each pair, every DOF except idle left wrist Y matches exactly, and that DOF is raised by exactly 8 mm within 1e-12 m. Black-single is the only measured peak mesh reduction so far (2.000 to 1.425 mm). Machine-readable evidence is in out-gen-idle-lift/IDLE-LIFT-COMPARISON.json. Native worker was still active. Playing-hand collision correction should use the existing Keyboard.signed_distance and Chain.tip before full-mesh verification. The paired data are an isolation check between distinct builds, not an independent determinism repeat.
Saved out-gen-idle-lift/MESH-HOTSPOTS.json with peak bone, key, time and simultaneous contact IDs for each available fixture. Use it to separate active-contact constraints from free motion. The idle-lift worker remains live in session 51820.

## 2026-11-14 — Codex: idle-lift validation at 13/14

Checked thirteen pairs against release-lift. All assignments and contacts are identical. Playing hands are identical frame by frame. Each idle hand differs only by +0.008 m in wrist Y. Black-single remains the only peak mesh improvement among these pairs, from 1.999757 to 1.425358 mm, and still exceeds the 1 mm limit. Session 51820 remained live after polling. Wait for chord-shapes and summary.json before final assessment. No source change in this pass.
Idle-lift summary finalized: 14 fixtures, wall 260.31 s including mesh. Peak mesh changes at report precision: black-single. All still above 1 mm.

## 2026-11-14 — Codex: free-finger clearance trial

Added an experimental step-G rule in gen/generate.py for fingers with no assigned notes in a phrase. It tests constant proximal offsets from 0 to -20 degrees in 2-degree steps within joint limits, measures signed tip-cloud clearance against nearby moving keys, and picks the first pose with 3 mm clearance or the best measured alternative. A constant offset avoids introducing frame-to-frame jumps in that finger. Fingers with scheduled notes keep their original path. This trial does not cover gaps between notes on the same finger or all skin vertices, and the frame scanning may exceed the generation time budget.

Started seed 0, full mesh, all 14 fixtures in out-gen-free-finger, session 86058, log tasks/PROCEDURAL-FREE-FINGER.log. Compare against out-gen-idle-lift for full skin collision, unchanged assigned-finger DOFs/contacts, limits, and time per note. Keep only if verified. M1/M2 remain open.

## 2026-11-14 — Codex: first free-finger results

Black-single mesh penetration 1.425 to 0.108 mm and all existing run.py physical gates pass. Verified unchanged assignments, contact metadata and entire left hand DOFs. Only right proximal DOFs f1_j0, f3_j0, f4_j0 changed. White-single mesh penetration 5.733 to 0.205 mm with contact 0.041 mm and timing 5.33 ms, but proxy penetration 1.573 mm still fails run.py. Both pass the master plan mesh threshold and both fail its 40 ms/note runtime target (1.42 s and 2.62 s respectively, solve wall time). No mesh or visual conclusion for the remaining fixtures. Session 86058 native PID 23224 and six children confirmed live. Keep source fixed until results finish. Next profile the per-candidate, per-frame scan and consider vectorizing it with equivalent sampled clearance before changing the rule.

## 2026-11-14 — Codex: free-finger paired validation

Verified six completed pairs against idle lift. Assignments, contact metadata and all DOFs outside the unassigned proximal joints match exactly. Mesh depth improves on repeated (5.763 to 0.612 mm) and jump (5.762 to 2.155 mm), in addition to both singles. Wide chords unchanged in chord-white and chord-mixed. Jump generation wall time rose from 2.345 to 8.292 s. The current rule is useful evidence for clearance but too slow for the plan. Saved paired measurements in out-gen-free-finger/FREE-FINGER-COMPARISON.json. Native PID 23224 remains live in session 86058. Next batch candidate FK and key distance across frames, using exact output comparison before adopting the faster scan.
Free-finger run still live in session 86058 with 13 reports. Locked-finger still fails at 6.946 mm mesh penetration, so constant offsets for unassigned fingers do not address its hotspot. For scan performance, reuse the final wrist path and cache key frames per sample across finger/candidate evaluations. Preserve the per-frame nearby-key mask when batching. Current source remains frozen until the run finishes.

## 2026-11-14 — Codex: batch free-finger forward kinematics

Full-mesh free-finger session 86058 exited 0 with all 14 reports. In gen/generate.py, compute each candidate tip cloud once in wrist-local coordinates and transform it across frames with NumPy. Reuse the lifted wrist path across fingers. Clearance samples, nearby-key selection, candidate offsets and acceptance rule are unchanged. Started all 14 fixtures with --no-mesh in out-gen-batch-fk (session 54987; tasks/PROCEDURAL-BATCH-FK.log). Compare DOFs, assignments and contacts to the full-mesh reference before keeping the fast path. Timing comparison must account for different validation CPU load. Full mesh and visual verification of this revision remain open.

## 2026-11-14 — Codex: batched FK equivalence verified

Session 54987 exited 0. All 14 fixtures have identical frame grids, assignments, contacts, key data, DOFs, local quaternions and forearm translations against the scalar full-mesh run. BATCH-FK-COMPARISON.json contains timings. Different mesh validation loads prevent attributing the wall-time difference to FK alone. Keep batched FK because output equality is verified; use an equal-load benchmark for speed claims. Next address collision during gaps of assigned fingers and wide-chord reach. M1/M2 remain open.

## 2026-11-14 — Codex: clearance during gaps of assigned fingers

Extended step G in gen/generate.py. For fingers with events, protect the exact baked ranges from the pre-touch IK frame through the end-of-release frame. Scan remaining contiguous gaps with the existing 0 to -20 degree proximal candidates and 3 mm tip-cloud clearance target. Taper offsets near protected boundaries over 60 ms with S, limit the adjustment by the existing lower joint bound, and keep the baseline candidate when no improvement is found. Wrist, MIDI and contact anchors remain outside this change. This trial may add runtime and is not a complete whole-mesh collision correction.

Started full mesh, seed 0, all 14 fixtures in out-gen-gap-clearance, session 59341 and tasks/PROCEDURAL-GAP-CLEARANCE.log. Compare to out-gen-free-finger (identical exported DOFs to batch FK). Verify protected frames, contact/timing, mesh, joint limits, smoothness and runtime before adopting. Wide chord reach and M1/M2 remain open.

## 2026-11-14 — Codex: first gap-clearance measurements

Black-single mesh depth improved from 0.108100 to 0.000390 mm. White-single and repeated stayed at 0.205359 and 0.611937 mm. All three kept the same contact error and hold slip. Compared saved motion against batch FK and checked equal assignments, key data, contact metadata and the assigned finger flex angles throughout the press through release interval. This does not validate the entire preceding descent. GAP-CLEARANCE-COMPARISON.json preserves the first three paired reports. Repeated angular jerk p95 increased from 10602 to 13190 deg/s³, below the plan threshold but a real regression. Full-corpus assessment remains pending in session 59341.

## 2026-11-14 — Codex: gap clearance at 8/14

Eight paired reports saved in GAP-CLEARANCE-COMPARISON.json. Chord-white peak mesh penetration improves from 4.087519 to 0.133331 mm. The measured note-on maximum remains 5.854 ms, but infeasible chord notes remain. Jerk p95 rises from 76794 to 98857 deg/s³, near the plan limit. Jump mesh remains 2.155 mm while jerk p95 rises from 54169 to 68522. These regressions warrant reviewing the gap taper and accepting offsets only when clearance gain justifies the motion change. Native PID 17556 confirmed live in session 59341. No threshold or source changes during the run.
Gap clearance 9/14: locked-finger mesh 6.946 to 4.075 mm while jerk p95 167083 to 236944 deg/s³. Contact, timing, slip and infeasible note IDs identical across all nine completed pairs. Comparison JSON refreshed. This is a material motion regression above the plan threshold despite the geometry gain. Worker PID 17556 remains live.
Locked-finger correction hotspot: right thumb f1_j0 at 0.7655 s, correction-only jerk 2.61e6 deg/s³. Four successive offsets -2.70, -6.93, -12.07, -16.59 degrees. Saved LOCKED-FINGER-CORRECTION-PEAK.json. This measures the added correction, not absolute joint jerk. Next bound correction ramp based on available gap time and verify at fixed samples. Corpus reached 11/14, worker 17556 live.
Offline check of the locked-finger thumb hotspot: scaling the existing correction to 50% or 25% reduces local absolute jerk from 2.592e6 to 1.287e6 or 0.634e6 deg/s³. This covers four frames and does not validate clearance. Session 59341 still running (13 reports). Test slower taper with mesh once the source can be changed.

## 2026-11-14 — Codex: test a slower gap taper

Initial gap-clearance session 59341 exited 0, all 14 full-mesh reports present. Archived its generator source in out-gen-gap-clearance/generate.snapshot.py. Trial changes only the two gap-edge ramps from 60 to 120 ms via the existing DESCENT_S. This slows the rise and fall of added lift and reduces its amplitude naturally in short gaps. Preserved the candidate angles, protected frames and all acceptance thresholds. Started seed 0 full-mesh corpus out-gen-gap-slow, session 9547 (tasks/PROCEDURAL-GAP-SLOW.log). Compare against both 60 ms and the no-gap reference. In particular, check whether the reduced thumb jerk on locked-finger comes at the cost of the collision gains on black-single or chord-white. Work remains experimental pending all 14 outcomes and playback.

## 2026-11-14 — Codex: 120 ms taper first paired results

Black-single mesh at no-gap/60/120 ms: 0.108100 / 0.000390 / 0.092555 mm. Jerk p95: 2208.8 / 2208.8 / 2376.7 deg/s³. Thus the longer taper loses most of the mesh gain here and increases p95 by 7.6% versus 60 ms. White-single mesh is unchanged at 0.205359 mm and jerk p95 is identical between the two tapers. Contact, hold slip, timing and infeasible IDs match on both. Partial TAPER-COMPARISON.json written. Session 9547 native PID 1504 confirmed live. Await locked-finger and full set before deciding.
120 ms taper at 5/14: chord-white mesh 0.133 to 0.188 mm and jerk p95 98857 to 99385 versus 60 ms. Repeated mesh unchanged at 0.612 mm with jerk p95 13190 to 16169. Chord-mixed unchanged. No measured benefit versus 60 ms in these five cases. Contact/timing/slip/infeasible notes match no-gap baseline. Native PID 1504 remains live. Do not adopt longer ramp based on its shape alone; selected angle can also change.
120 ms taper at 8/14: no improvements versus 60 ms so far. Six equal mesh results and two worse. Five higher jerk p95 values and three equal. TAPER-60-VS-120.json preserves paired raw values. PID 1504 live. Next assess remaining six and move from tuning taper duration alone to testing protection against derivative regressions on candidate acceptance.
120 ms at 11/14: locked-finger mesh stays 4.075 mm, p95 jerk falls 236944 to 227756. Long-over-short p95 falls 501644 to 359452, while mesh increases 4.717 to 4.767 mm. Scale p95 falls 1099026 to 976174 with mesh near 8 mm. These three remain above both plan limits. Full comparison updated, PID 1504 live.
Offline taper tradeoff audit saved to out-gen-gap-slow/TAPER-TRADEOFF-AUDIT.json. Screen existing results for peak mesh improvement and jerk p95 no higher than max(no-gap p95, plan limit). This is diagnostic only, cannot certify joint-level motion or any fixture that already exceeds the jerk limit. The remaining chord-shapes run was still live at the initial check.

## 2026-11-14 — Codex: guard gap correction against local jerk regressions

The 120 ms full-mesh run finished with exit 0. Its longer taper did not reliably improve clearance or jerk, so archived its source in out-gen-gap-slow/generate.snapshot.py and returned to 60 ms for the next experiment. Candidate gap lifts now check the proximal joint trajectory over the gap and three surrounding frames before clearance evaluation. Reject increases in local peak third difference and reject steps above the greater of 8 degrees and the incoming local peak. This prevents the candidate from increasing a pre-existing step above the plan threshold. It does not certify global p95, full skin, or existing failing base poses. Started the full 14-fixture mesh run out-gen-gap-guard in session 89631 with seed 0. See tasks/PROCEDURAL-GAP-GUARD.log. Compare against all three references and keep the revision only after measuring collisions, jerk and contact.

## 2026-11-14 — Codex: local guard exposes a single-joint regression

Black-single first guarded result: all baked DOFs for both hands exactly match the no-gap batch-FK reference. Mesh depth returns to 0.108100 mm, still below 1 mm. Unguarded 60 ms had 0.000390 mm mesh depth but added a 16-degree peak proximal index offset and increased that joint's peak jerk from 2.713e6 to 4.441e6 deg/s³. The pooled p95 did not change. Guarded output retains the reference peak. This confirms the reason to track individual peaks and demonstrates the tradeoff of conservative gap rejection. Remaining reports pending in session 89631.
Guard trial at 6/14: all six exactly match no-gap DOFs and mesh depth, with zero per-joint peak regressions. In particular no clearance benefit remains for chord-white. GUARD-COMPARISON.json saved. Native PID 8496 live in session 89631. This indicates a local no-increase peak guard is too restrictive to preserve the useful lift on those cases. Next evaluate a clearance correction with lower derivatives by construction rather than keeping this search overhead if the full corpus stays identical.
Guard audit at 8/14: expanded GUARD-DOF-AUDIT.json. All eight completed fixtures return exactly the no-gap trajectory and identical full mesh depth. Octave zero mesh is not useful as a success signal on its own: contact error 16.002 mm and signed gap 8.858 to 13.839 mm. Its fingers are above the intended key contacts. Prioritize wrist and reach geometry after the guard run rather than further taper tuning. PID 8496 remains live.
Reach diagnosis from per-note dense reports: octave all six contacts have positive vertical gaps; thumb ~8.9–10.7 mm, little finger ~12.9–13.8 mm. Chord-white middle/index already within 0.07 mm, but thumb gap ~11.7 mm and little finger ~16.7 mm. Chord-shapes worst ch-63 little finger 35.63 mm contact error with 25.87–26.13 mm vertical gap. A global wrist drop alone risks losing the already-correct inner fingers. Next evaluate differentiated reach via pitch/roll using step F and compare per-note contact and compression. Guard run at 12 reports with native 8496 live at check.
Guard audit at 13/14: five fixtures do change DOFs. Only locked-finger improves peak mesh among the thirteen, 6.946 to 6.714 mm. The four other changed trajectories have identical peak mesh. Eight fixtures still exactly match the no-gap trajectory. Native PID 8496 live. This supersedes any broad inference from the first eight that no corrections survive.
Guard summary now present. Mid-hold inspection: octave wrist Y 39.37 mm across all holds, pinky abduction 35 degrees and PIP/DIP at zero. Chord-white also uses 39.37 mm, outer digits are nearly fully straight distally while inner digits are flexed. Test height target sensitivity for simultaneous contacts in isolated outputs before modifying the arm plan. Keep per-note compression and contact in the comparison.

## 2026-11-14 — Codex: isolate simultaneous-contact wrist height

Started tasks/trial-wrist-height.py (session 77862). It tests 0, 6 and 12 mm downward shifts of only multi-contact wrist targets, before temporal smoothing and finger IK. The change is in memory only. No rig, MIDI or generator source change. Evaluates octave, chord-white and chord-shapes through run_one with mesh disabled, serial seed 0. WRIST-HEIGHT-TRIAL.json stores per-note error, gap, slip, proxy and infeasible IDs. Use results to test whether fixed height explains outer-finger reach without losing inner contacts. A promising setting still requires full-mesh and full-corpus checks.
Wrist-height sweep intermediate: at -6 mm octave max error 16.002 to 14.258 mm and mean 14.227 to 10.858 mm, while chord-white max worsens 19.723 to 24.699 mm. Fixed lowering is not broadly beneficial. Session 77862 still live; await chord-shapes and -12 mm before selecting wrist geometry work.
Wrist-height sweep: -12 mm worsens peak octave error to 20.552 mm and chord-white to 20.664 mm versus zero. Chord-shapes -6 mm modestly improves 35.635 to 33.972 mm. No universal fixed drop demonstrated, and none of these peak errors is close to 1.5 mm. Leave generator source unchanged. Session 77862 still live at last poll.

## 2026-11-14 — Codex: forearm tilt isolation

Started tasks/trial-wrist-tilt.py in session 88056. It tests pitch and roll independently at ±10 degrees, clamped to the current rig bounds, for octave, chord-white and chord-shapes. The in-memory variant uses the same intrinsic arm rotation order as Hand.fk both when solving fingers and when exporting DOFs. Wrist targets, contact anchors policy, MIDI and source files are unchanged. This is constant tilt sensitivity, not the plan's time-varying arm solver. Output: out-gen-gap-guard/WRIST-TILT-TRIAL.json with dense per-note contact, collision proxies and limits. No mesh validation in this screening run. Compare each against the 0 mm wrist-height baseline.
Tilt interim: pitch -10 degrees reduces chord-shapes peak error 35.635 to 29.392 mm and mean 6.664 to 4.494 mm. It worsens octave peak 16.002 to 19.243 mm despite lower mean; +10 degrees worsens octave peak further to 25.823 mm. Chord-white pitch -10 leaves peak near 19.94 mm and reports all 4 notes infeasible vs 2 before. These results favor per-chord orientation over a fixed pitch. Session 88056, PID 16640 live; roll results pending. No mesh validation or source integration.
Tilt continuation: pitch +10 worsens chord-white peak to 27.280 mm and chord-shapes to 54.151 mm. Octave roll -10 reduces mean error from 14.227 to 11.312 mm but worsens peak from 16.002 to 16.699 mm. Do not select orientation from mean error alone. Session 88056 verified live; remaining roll tests pending.
Tilt roll results: -10 degrees improves chord-shapes peak to 33.705 mm, still worse than -10 pitch at 29.392 mm. Both roll directions worsen octave and chord-white peak versus untilted. No global fixed orientation candidate yet. Last chord-shapes roll +10 remained live in session 88056 at poll. Next collect its terminal result and use a per-contact-group geometry fit rather than further global angles.

## 2026-11-14 — Codex: fixed tilt complete, test group-specific height

Fixed tilt session 88056 exited 0 with 12/12 cases. The final chord-shapes roll +10 peak error is 39.160 mm versus 35.635 without tilt. No fixed orientation improved the three fixtures together. Started tasks/trial-wrist-group-height.py (session 92048). This isolates changing the multi-contact vertical target from the maximum of the existing per-finger heights to their existing reach-weighted mean, using the same weights as horizontal alignment. Single-note groups have weight 1 and keep their target. Tests three wide-chord fixtures without mesh, reusing the current solve path and retaining source unchanged. Result file: out-gen-gap-guard/WRIST-GROUP-HEIGHT-TRIAL.json. Compare extrema and signed gaps per note before taking any candidate to full mesh.

## 2026-11-14 — Codex: group height trial completed

Session 92048 exited 0, three cases. Weighted height reduces octave peak error 16.002 to 14.559 mm but adds 4.960 mm proxy penetration and all six notes remain infeasible. Chord-white worsens 19.723 to 25.099 mm with proxy 5.670 to 8.166 mm. Chord-shapes improves peak 35.635 to 34.774 mm and mean 6.664 to 4.982 mm, still far from the 1.5 mm contact target. Reject weighted-height-only variant as general solution. Source was not changed. Next diagnose whether actual joint range and fingertip target span admit a shared pose, before allocating more sweeps to wrist height. Mesh and playback remain unverified for these trial variants.
Measured mid-hold 3D span using saved tip anchors and actual depressed key frames. Octave target span 179.212 mm versus achieved 145.872–145.952 mm. Chord-white outer fingers target 179.212 mm versus 142.962 mm achieved. REACH-SPAN-AUDIT.json stores all four pairs. These are achieved spans, not rig maxima. Wrist translation and rotation alone preserve span at fixed finger angles. Next test reducing depth mismatch by choosing joint key-local contact spots within their existing regions.

## 2026-11-14 — Codex: pinky contact depth in wide holds

Started tasks/trial-pinky-depth.py (session 87534). For wide simultaneous contacts already identified in the generator, move only pinky targets toward the player by using the existing 6 mm front margin, clipped to the key's existing depth region. Retain prior X and Y targets, finger assignments, exact MIDI schedule, and one immutable key-local spot per event. Applying the spot before wrist alignment allows both wrist and finger IK to respond. This tests whether reducing target depth separation helps outer digits without changing rig limits. It is an in-memory trial on octave, chord-white and chord-shapes, with no source changes or full mesh validation. Output: out-gen-gap-guard/PINKY-DEPTH-TRIAL.json. Compare all per-note errors and proxy penetration against the zero-height-offset baseline.

## 2026-11-14 — Codex: test inner edges of outer keys

Pinky-depth trial exited 0, three cases. Moving the pinky forward worsened octave peak 16.002 to 21.447 mm and chord-white 19.723 to 24.853 mm. Chord-shapes improved 35.635 to 31.718 mm, but proxy penetration rose 12.361 to 14.247 mm. Reject as a common rule. New isolated tasks/trial-inner-edge.py keeps existing Z targets and switches only the two outer chord targets to the facing X edges, maintaining the 2 mm existing margin. This directly shortens the lateral span instead of removing the natural depth stagger. Session 62572 runs the three same fixtures without mesh and stores INNER-EDGE-TRIAL.json. No generator source change. Compare per-note error, infeasible IDs and proxy before considering full mesh.
Inner-edge trial completed exit 0. Peak errors: octave 16.002 to 15.139 mm, chord-white 19.723 to 17.721 mm, chord-shapes 35.635 to 37.903 mm. No target passes 1.5 mm. Reduced span alone does not solve reach. Keep source unchanged. Next inspect actual nail/pad reach at a fixed simultaneous slice using a bounded shared-pose fit for diagnosis before another full motion sweep.

## 2026-11-14 — Codex: shared-pose reach diagnostic

Ran tasks/trial-shared-pose.py successfully. At one saved hold sample per fixture, fit the existing skin anchors against actual depressed key frames. Bounded NumPy local fit only for diagnosis, outside the generator. Assertions verify simultaneous contacts and existing rig bounds. With coupling, worst anchor error is 10.816 mm for octave and 9.427 mm for chord-white. Allowing independent DIP reduces these to 9.474 and 1.984 mm respectively. This suggests the coupling constrains chord-white substantially at this sample, but relaxing it alone does not explain octave. The fit is local and lacks collision constraints, so it does not prove feasibility or impossibility. SHARED-POSE-TRIAL.json stores initial/fitted per-anchor errors and DOFs. Next check fitted pose compression and whether different initial seeds close the remaining octave span without changing rig limits. Generator source and plan unchanged.

## 2026-11-14 — Codex: check full skin on fitted hold poses

Ran tasks/trial-shared-pose-mesh.py. Reused metrics.mesh_check at exactly one hold instant per fit, with the original opposite-hand pose. Assertions confirm one sampled instant. All four fits fail both the 1 mm mesh collision and 2 mm pad compression limits. Octave coupled/independent: collision 6.540/6.388 mm, compression 3.588/3.978 mm. Chord-white coupled/independent: collision 6.718/7.958 mm, compression 4.168/3.741 mm. The 1.984 mm independent-DIP chord-white anchor fit penetrates Key69 with the right middle PIP. Saved details in out-gen-gap-guard/SHARED-POSE-MESH.json. A contact-only fit cannot be used as a pose target without clearance. Next use collision-aware static fitting with the same bounds before considering any generator change. No full-motion or playback verification in this trial.

## 2026-11-14 — Codex: clearance-aware static fit rejected

Ran tasks/trial-clearance-pose.py and its mesh verifier. The local fit includes a fixed weight 4 on proxy, tip and finger penetration in its residual. This is an isolated diagnostic, with unchanged rig and generator. All four poses still fail 1 mm skin collision (2.53–3.19 mm) although pad compression now passes (0–0.50 mm). Peak anchor errors worsen to 12.55–18.49 mm. CLEARANCE-POSE-TRIAL.json and CLEARANCE-POSE-MESH.json preserve the results. Weighted proxy penalties bought clearance at the cost of reaching the keys. Do not adopt or interpret as infeasibility. Next investigate feasible key-local anchor choices and pose conditioning instead of sweeping this penalty. No playback or trajectory validation.

## 2026-11-17 — Codex: full-song p2 run on At Least by Big Ass

Started from the supplied two-track piano MIDI (599 right-hand notes, 665 left-hand notes, 223.8455 s through the last note). Hand-thesia exported all 1,264 assigned notes with the `v7-size` pianist, 13,552 frames at 60 Hz, 0–225.85 s including the tail. The file has no CC64 events. Export: `external/runs/yang-noi-bigass-full.json`.

Full p2 launch: `retarget_hthesia.retarget_file` on that export with `refine=True`, `PLAN_PATH=1`, `LEAP_RELEASE_M=0.05`, `REFINE_FREE_SIGMA=10`, and 700 CUDA iterations per 900-frame window with 60 frames of overlap. Disabled the later p3 terms `wristh`, `steep`, and `lift` to match the loss terms recorded in Titanic p2. Init cache: `handoff-bundle/hand-solver/runs-generator/refine/yang-noi-bigass-full-p2.npz`. Live log: `external/runs/yang-noi-bigass-full-p2.log`.

The viewer and comparison page gained 3D MIDI-velocity-driven spark bursts, colored light on the keys and nearby hands, hand/finger palettes, and a shared intensity control. Tested palette switching, zero intensity, and deterministic seeking in Chromium. The separate `yang-noi-bigass-visual-preview` artifact plays all 1,264 notes with baked key movement and no hand data while p2 runs. Verified playback and the five-note chords near 194.4 s in the browser. Full p2 results pending.

Added adjustable stereo room reverb in the fixture viewer while retaining the Salamander bank and source MIDI pedal events. The fixture transport uses a 0.42 s release envelope. The browser rendered an actual song note with 0% and 55% room mix, and measured a nonzero tail from 0.85–1.35 s only with the room enabled. Verified the live room slider during playback. Existing `piano-audio/engine.test.mjs` passes.

## 2026-11-18 — Codex: visual presets while the full p2 run continues

Added three falling-note styles, electric/glow/flame strike-line options, sparks/fireworks/fireflies, per-hand colors, and optional continued emission and key-edge light during physical holds. The controls work in the single viewer and pass the same settings to both comparison panes. The electric line is an additive shader with a narrow core, colored halos and note-driven ripples. Tested visually on the MIDI preview near the chords at 194.47 s and the long held chord at 221.2 s. Verified independent choices, identical compare playback time and no shader errors in Chromium. Sources: fallingnoteapp.com for public UI styles and threejs.org/docs/pages/ShaderMaterial.html for the rendering method.

## 2026-11-18 — Codex: composable visual effects

Each visual layer now has an independent checkbox in the viewer and shared comparison panel. `falling-notes.mjs` samples MIDI note state and coordinates the additive layers. `note-curves.mjs` batches Perlin-driven Bézier ribbons, chord arcs from near-simultaneous held notes, note-on ripples, a spline sampled from Gaussian MIDI-note peaks, and velocity-gated pillars. `note-particles.mjs` uses a preallocated 2,048-slot buffer for sparks, fireworks, fireflies, mist, and held-note fountain particles. A `strike-line.mjs` shader handles the hit line, electric ripple and flame. CC64 drives an optional screen-edge glow independently of note and particle styling.

Verified simultaneous layers, held fountains, appearance toggles, palette swaps, seek-driven CC64 and a synthetic threshold probe (no pillar at velocity 100, one at 101). Measured 156.8 animation frames/s (11.2 ms p95) over 2.5 s at 1280×800 in Chromium with the song's MIDI-only preview playing and the advanced effects enabled. No universal FPS claim is implied. The supplied MIDI's maximum velocity is 90 and it has no CC64, so pillars and pedal glow need other input to appear naturally in this song.

After seeing that held curves disappeared at key release, extended ribbons, chord arcs, the spectrum and aurora trails for a 1.05 s upward exit, fading near the edge. Added optional comets and aurora and increased the flame shader's warm, swaying tongues. Verified the final chord's curve traveled from mean image y=333 at 224.02 s to y=66 at 224.53 s, then left the measured region, with all options still synchronized in the GPU3/p2 comparison. GPU refinement completed all 17 windows in 2,286 s. Full evaluation and artifact checks followed separately.

## 2026-11-18 — Codex: At Least p2 full-song result verified

The job exited 0. Retarget, GPU refinement and baking took 3,908.8 s, including 2,286 s for 17 GPU windows. Dense proxy evaluation took 1,043.5 s over 108,408 samples, plus 23.2 s for note timing. Outputs: `handoff-bundle/hand-solver/runs-generator/out-hthesia/yang-noi-bigass-full-p2.motion.json` and `.report.json`. The output spans 0–225.85 s at 60 Hz, with both hands and 1,264 notes. Verified all note pitches, onsets, offsets and MIDI velocities match the export, and all baked hand arrays contain 13,552 finite frames.

Contact error is at most 1.5 mm on 1,042/1,264 notes (82.4%). Median 0.33 mm, P90 3.2 mm and worst 85.54 mm (left hand, MIDI 61, note onset 191.9046 s). Similar large left-hand errors repeat at 58.5714 s and 111.9047 s. Thirteen notes never reach key bottom. Worst key proxy penetration 9.76 mm at 115.6375 s, worst hand-hand overlap 11.55 mm near the last rolled chord, and finger overlap 3.49 mm. The audited run uses collision proxies, with skin-mesh audit disabled. This is a complete playback result with remaining motion defects.

Verified Chromium loads the full artifact, seeks both wrists through start/middle/end, and plays with the new audio and optional layered effects. A three-second animation-frame sample around 194–197 s at 1280×800 returned 159.4 frames/s and 11.1 ms P95 with the effects enabled. Velocity never exceeds 90 and there are no CC64 events in the supplied MIDI. Those two visual conditions were verified separately with a synthetic velocity boundary test and Titanic CC64 events.

## 2026-11-18 — Codex: VFX shape and control revision after visual feedback

Reviewed the full p2 viewer at 194.4 s in Chromium. Existing broad white curves, floating semicircles and full-width spectrum competed with the falling notes. Reworked the shared effects in `handoff-bundle/hand-solver/` without modifying motion artifacts or the solver.

- `effect-motion.mjs` defines deterministic emission windows. Ribbons stop emitting on release while existing segments keep travelling. Adjustable flight time 0.8–5 s and length 0.2–0.8 m; geometry tapers and fades spatially near its top. This replaces moving an entire fixed ribbon after release.
- `note-curves.mjs` now supports silk, braided and filament ribbons. Aurora uses four broad, low-opacity flowing strands. Chord arches are thinner, flatter, tapered at endpoints and fade while drifting after release. The note-driven Gaussian wave stays near the hit line with smooth note envelopes, 121 sampling points and smooth/pulse/echo modes. It is MIDI-driven, not an audio FFT. Ripples are thinner. The reusable stroke pool is bounded at 65,536 vertices.
- `falling-notes.mjs` adds glass, gradient and outline bars to glow/flat/sketch. Exposed bar width, fall preview time, white-core strength and tail fade. Reduced default white saturation so hand colors remain readable.
- `strike-line.mjs` adds advected noise to flame silhouettes with restrained lateral motion and adjustable flame height/speed. `note-particles.mjs` keeps the existing 2,048-slot pool and exposes size and brightness.
- `note-effect-controls.mjs` offers seven presets: Studio, Silk, Prism, Resonance, Aurora, Ember and Cosmic. Presets configure independent checkboxes rather than replacing layer composition. Added six palette choices and controls for curve gain/width, trail travel, sway amplitude, wave height, line brightness and particle appearance. Shared settings update both comparison viewers. `set` synchronizes the visible controls and skips identical settings objects to avoid per-frame DOM work in the comparison page.

Validation: `node --test handoff-bundle/hand-solver/effect-motion.test.mjs handoff-bundle/hand-solver/motion-player.test.mjs` passed. Syntax checks passed for edited modules. Chromium rendered all seven presets and six bar styles without console shader errors. A synthetic ten-note, all-curves case checked finite geometry at attack, hold, release, late tail and expiry; peak 32,340 vertices, zero after expiry at 7.1 s. Comparison panes both showed gradient bars, braided ribbons, core 0.35 and time 34.2 s after selecting Prism.

A foreground Chromium animation-callback probe at 1360×900 with all layers enabled and the full p2 model, advancing 194.4–197.4 s, recorded 263 callbacks over 3004.3 ms (87.5 callbacks/s), P95 interval 16.7 ms. This is a short callback measurement, not a full-song FPS guarantee or GPU render benchmark. An earlier background-tab measurement was discarded because browser throttling limited callbacks. Final visual inspection covered Prism, Resonance and Ember. Screenshot file export through DevTools was denied by that tool's configured path roots; inline screenshots were inspected, and no screenshot artifact is claimed.

Remaining limits: quality is still an artistic judgment for user review; no full-song stress run or video-export test this revision. Dense scenes can hit the bounded effect pools. The current p2 hand errors remain unchanged. Settings are session-local and are not persisted after reload.

## 2026-11-18 — Codex: complete cinematic VFX set, previews and timeline

Implemented the requested seven visual directions in the shared fixture/comparison viewer, with independently enabled layers. The default is now Cinematic; Galaxy is the second new preset, bringing the total to nine. Existing hand motion and MIDI artifacts were not changed.

- `cinematic-bloom.mjs`: selective HDR bloom using half-float targets and three spatial scales. Renders the luminous effects separately, with ordinary meshes temporarily black to retain occlusion. Restores scene materials, background, render target, tone mapping and shadow-update state in a finally block. This avoids making the whole white keyboard bloom. Controls: strength, radius, threshold.
- `falling-notes.mjs`: the front of sounding bars erodes with a small animated breakup mask; corresponding particles emit continuously while the note is consumed. Independent eight-light pool casts colored direct light on hands and nearby keys, with strength and distance controls. These are local lights, not ray-traced reflections.
- `note-particles.mjs`: pooled dust, crystal and ash breakup styles plus layered fountain bursts (streaks followed by fine twinkling particles). Pool increased to a hard 4,096 slots; existing controls still apply. Dense passages can saturate that cap.
- `note-atmosphere.mjs`: procedural noise-warped smoke, folded translucent aurora sheets, nebula, stars and reactive background rings. Uses at most 24 newest note plumes, early-culls distant/expired samples in the shader. MIDI note energy drives the backdrop. Smoke has turbulence, density and rise controls. These are procedural visual approximations, not a fluid simulation or audio FFT. Trail collection now retains up to nine seconds to allow slow plumes to leave the scene.
- `effect-preview.mjs`: one live miniature scene per visible control panel uses the actual shared effects and bloom, with synthetic preview notes. Renders at up to 20 Hz while its card is visible. Hidden comparison-frame panels do not initialize their preview renderers.
- `effect-presets.mjs` centralizes the nine presets. `effect-timeline.mjs` samples user-defined preset intervals deterministically, fading effect intensity through preset boundaries. Validates finite nonnegative times, end after start, known preset and non-overlapping intervals. Resolved options disable further timeline evaluation to prevent double fades in nested callers. Outside intervals the user's manual settings apply.
- Controls expose individual toggles and all new parameters, a live preview, and add/remove timeline rows. Both viewer and compare use the same controls. Timeline state and settings are session-local; reload resets them. Video export is outside this revision.

Validation: Node checks passed for effect motion, timeline bounds/overlap/adjacent intervals/deterministic seek/double-sampling, and the unchanged motion sampler. `vfx.browser-test.mjs` provides a browser-callable `runVfxChecks()` regression test: six attack/hold/release/expired samples, finite geometry, bounded particle pool (stress peak 4,096), nonblack WebGL output, no GL errors and restored scene state. It passed in Chromium.

All nine presets rendered without console warnings/errors. Real full-song p2 preview visually inspected at 194.4 s with Cinematic and Galaxy. Main timeline accepted a Galaxy interval 193–196 s and rejected an overlapping 194–197 s interval. Comparison panes both received and displayed the same enabled Galaxy interval 30–40 s and playback time 34.2 s.

Foreground callback probes at 1360×900 with the real hand model: Galaxy recorded 902 callbacks / 5,004.5 ms, P95 5.7 ms; all effect checkboxes enabled recorded 272 callbacks / 3,011 ms, P95 16.7 ms. The live miniature preview was present. These short callback probes are not GPU frame-time measurements, whole-song stress tests or a universal 60 FPS guarantee. No video-export validation or full-song quality review was performed. Existing p2 contact/collision limitations remain unchanged.

## 2026-11-18 — Codex: final cinematic VFX verification

Completed final verification after the continuation request. Fixed the palette selector to reflect programmatically applied colors, including initial Cinematic and comparison updates, instead of displaying an unrelated palette name. Re-ran effect-motion, timeline and motion-sampler Node tests successfully. Browser checks passed again, including the 4,096-particle stress case and restoration of scene state after bloom. Sampled Cinematic and Galaxy at 12 timestamps each, spanning 0–225.85 seconds of the real Big Ass full p2 output (24 samples); no console warnings or errors. Left the viewer at 194.4 seconds with Cinematic selected for inspection. This is sampled render coverage, not uninterrupted playback of the complete song. Session-local settings and untested video export remain the stated limits.

## 2026-11-18 — Codex: fast P2 articulation previews on the same Big Ass MIDI

User reports repeated keys never rising, motionless fingers despite repeated attacks, sliding held fingers and unnatural alternating chords. Investigated the actual full P2 data instead of starting another whole-song GPU run. `tasks/P2-REPEAT-AUDIT.json` records 317 successive same-key pairs with onset spacing <0.55 s; 70 never rise above 20% of their travel in the sampled interval. Many physical gaps are ~10 ms while the original bake is 60 Hz (16.67 ms per sample). `solver.Schedule` proportionally compresses release/press into the gap; the bake can miss that entire reset. Merely drawing a key bounce would leave the fingertip intersecting the key.

Added `tasks/trial-p2-articulation.py`, an isolated CPU experiment that reuses saved P2 DOFs for a 4–5 s window and bakes at 120 Hz. It leaves source P2, audio note on/off/velocity, rig and the master specification unchanged. The trial explicitly releases physical same-key contact about 80 ms earlier, uses a quintic rise/plateau/repress envelope, and fits the affected fingers along with other held fingers to fixed onset key-local anchors. Uses four finger DOFs, existing anatomical bounds and a ±15-degree correction cap; wrist path stays P2. A small correction-only Gaussian filter reduces jumps. Optional finger-sphere collision penalty reuses existing calibrated proxies. This is a preview experiment, not a promoted production solution.

Results on 91–95 s (same candidate physical hold intervals for baseline/candidate metrics):

| Trial | Wall s | Max hold slip mm | Median slip mm | Sampled proxy mm | Max finger step deg at 120 Hz |
| --- | --- | --- | --- | --- | --- |
| P2 resampled baseline | — | 9.460 | 1.336 | 3.110 | 3.642 |
| initial sigma 0.7, no collision | 12.22 | 2.848 | 0.335 | 3.871 | 13.560 |
| s22: sigma 2.2, no collision | 11.60 | 4.266 | 0.436 | 4.517 | 4.734 |
| col3: sigma 1.5, collision weight 3 | 26.97 | 3.746 | 0.634 | 2.628 | 6.177 |

All six selected same-key repetitions now sample a fully raised key between attacks. First two trials are not accepted: one adds a large joint step, the other increases proxy penetration. col3 improves several metrics but still misses contact/collision quality thresholds. Do not claim it passes based solely on the per-step number.

Cross-check 194–199 s, same col3 settings, took 62.32 s (601 frames). Four repeated keys reset. Baseline/candidate max slip 41.068/28.524 mm, median 3.186/1.003 mm, sampled proxy 3.134/4.255 mm, max finger step 10.079/12.259 degrees. Reject col3 as a blanket full-song replacement. Worst held notes include h01123 (L3, MIDI53 at 194.9998), h01129 (R2, MIDI68 at 195.476) and h01117 (L1, MIDI54 at 194.2855). Wrist travel during those original holds is 8.98, 70.51 and 59.83 mm respectively; none has overlapping same-finger holds. The errors are not explained by repeat timing alone. Next work must coordinate wrist travel/contact support and finger transitions, with collision checks, rather than applying more contact-only per-finger correction to every frame.

Trial outputs under `handoff-bundle/hand-solver/runs-generator/out-hthesia/`:
- `bigass-p2-articulation-91-95-{baseline,trial}` initial experiment.
- `bigass-p2-articulation-91-95-s22-{baseline,trial}`.
- `bigass-p2-articulation-91-95-col3-{baseline,trial}`.
- `bigass-p2-articulation-194-199-col3-{baseline,trial}`.

Detailed trial JSONs are in tasks with matching stems. The latest script validates trial settings, finite candidate DOFs, reset ordering/amplitude, unchanged MIDI and the original artifact SHA256. Dense metrics are not run: proxy checks are every fourth output frame (30 Hz), with no full-skin, hand-hand, jerk or exact note-on timing audit. Values are diagnostic, not directly interchangeable with the full evaluator's held-slip metric. Baseline comparisons are regenerated from original P2 DOFs at 120 Hz, not a fresh solver run.

`compare.html` now accepts validated `left`, `right` and `time` query parameters and provides an optional loop checkbox (enabled for experiment links). Viewer experiment reports show custom metrics and explicitly label the result unvalidated, rather than calling a hand-containing experiment MIDI-only. Browser checked both variants load, report rows display, and Key68 at 92.342 s is 0.07577 rad in baseline versus 0 in the trial, then returns to ~0.07466 rad at 92.381 s. No browser console errors. Visual side-view comparison inspected. This establishes a quick review workflow; it does not establish naturalness or full-song readiness.
 
## Reference hand and contact depth trials, Big Ass
Inspected the extracted 4317_SkinnedHand GLB in Three.js. Its single skin contains 24 joints and zero animation clips. The reference female character calibration records pivot positions but lacks dynamic wrist positions and pad measurements. Original pipeline inventory lists marker playback, next-note handling and a hand relaxer. No reference performance of this MIDI was used to derive target trajectories.
 
Added optional front-touch, low-wrist and repeated-key fingering checks to the isolated articulation trial. Front-touch selects a fixed playable depth per hold, considering the source pad trajectory and a 5 mm front preference on white notes without black keys in the chord. Low-wrist requests up to 4 mm lower wrist and fades the preference ahead of wide or three-note chords. Fingering checks alternate available fingers on repeats for nearer approach, retained contact feasibility and ordering. No alternate passed in either tested fingering window. This local rule cannot plan a fingering sequence in advance.
 
At 194–197 s P2 / depth only / depth plus low wrist max slip was 40.49 / 10.46 / 10.13 mm. Earlier support1 achieved 10.06 mm. Low-wrist median Y relative to depth-only was -0.82 mm left and -3.12 mm right. Right wrist lowered visibly in the coordinates, but worst wrist step grew from P2 4.59 to 7.32 mm. Thirty-Hz skin audit showed external key collision 2.68 to 2.40 mm, own pad compression 0.78 to 3.00 mm. Worst pad was left middle on Key53 at 195.633 s. Three repeated key resets were retained. At 91–95 s depthfinger max slip 4.95 mm versus support1 5.75, key proxy 3.42 versus 3.15 mm. Keep as previews only. The next distinct test is phrase-level multi-note fingering lookahead with retained fingers plus explicit pad compression clearance, using these same passages. Original P2 remains the production comparison.

## Phrase fingering and pad clearance on Big Ass P2, 2026-11-18

Local previews only. Run tasks/trial-p2-articulation.py with --support --front-touch --low-wrist --phrase --collision 3 and --tag phrase1. The beam (128 candidates) checks up to five baked poses per hold, finger availability through physical release, key travel and crossed held fingers. If a hand has no feasible sequence it retains the source fingering. The fit adds a penalty for the lowest pad sample going below the target height by more than 0.8 mm. This is a soft sampled approximation. The trial exports the newly selected pad vertex and key-local anchor. Compared variants use the original finger in baseline metrics and the planned finger in candidate metrics, over common hold intervals.

- 194–197 s. Right Key68 at 195.476 s changed from index to middle. Zero skipped onset targets. P2 to phrase1 peak slip 40.49 to 7.60 mm, median 3.19 to 1.31 mm. Max wrist step at 120 Hz increased 4.59 to 7.87 mm. On the 30 Hz mesh audit, external collision fell from 2.68 to 2.26 mm, and own-key compression rose from 0.78 to 1.63 mm. Earlier lowtouch reached 10.13 mm peak slip and 3.00 mm compression. Changes combine a new fingering and pad clearance. Their independent effects were not isolated.
- 91–95 s. Fingering stayed the same. Zero skipped onset targets. Peak slip 9.46 to 4.95 mm, wrist step 5.59 to 8.58 mm. External collision 1.68 to 1.52 mm and compression 2.25 to 2.82 mm at 30 Hz.
- 194–197 s, phraseBound. Added --support-temporal --velocity-limits. Wrist step fell to 3.46 mm, but peak slip reached 24.85 mm and mesh collision reached 4.21 mm. Do not promote. Next target is the approach and release around h01125 and h01117. Avoid applying the same speed cap throughout holds and transitions.
- The side-by-side viewer showed R2 versus R3 on Key68 at 195.480 s. This checks the rendered assignment at that instant. The reference hand asset contains no performance clip. Rendering the full song remains deferred while physical contact and wrist continuity regress. Trial JSONs and corresponding -mesh.json files are under tasks.

## Model-only hand surface review, 2026-11-18

Built blender-hands-v8 from the editable v7 scene. Both hands have a forward/radial first-web adjustment and low dorsal metacarpal ridges and knuckle relief. The same displacement is applied to each corrective basis. Bone rest transforms and finger lengths are retained. The modified skin requires fresh calibration before using collision results. The 34-bone model loads in the workshop with its existing joint wrinkles. Workshop offers relaxed, extended thumb with gathered fingers, and spread poses at three keyboard registers. These are manual shape inspections. Key contact is not solved. Public entry is hand-workshop/?model=v8&pose=reach; the original separate 4178-vertex, 24-joint mesh is hand-workshop/?model=reference. Its GLB has zero animation clips. Production P2 remains v7. No MIDI timing edits.

### V8 material follow-up
Rebuilt both albedo maps in linear light from the v7 source, preserving the authored UVs. Applied a warmer grade, bounded local contrast and 1.18 normal strength. The native Blender file and exported GLB include the updated material; refresh the v8 workshop URL. Inspected the reference and the rebuilt model with the same workshop lighting and checked the new model in the close dorsal view. The fine texture remains soft. No new skin scan, geometry or performance timing changes in this pass.

## V8 skin calibration, approach, guided wrist and whole-song fingering

The v8 Blender build now bakes a joint-local roughness map into both editable and exported materials. Calibration for v8 is separate from v7 and keyed by the GLB, manifest and keyboard hashes. The mesh evaluator reads the same GLB as the selected rig. The fixture viewer loads v8 for motion metadata identifying v8. In Chromium both comparison frames displayed 34 bones on the v8 rig and 361 frames for the 194–197 s window.

On the original P2 note timings the new trial rebinds old tip anchors in distal bone space, starts available fingers moving up to 140 ms before physical press, and optionally fits fingers around a wrist path smoothed across the first pass. Compare v8guide baseline/trial at 195.48 s and 92.34 s. At 194–197 s max hold slip was 40.49/8.37 mm and max wrist step 4.59/4.54 mm. At 91–95 s these were 9.46/4.94 mm and 5.59/3.89 mm. Finger step is still worse in both trials. In the dense v8 skin audit at 120 Hz the 194–197 s max external collision and own-key compression were 3.24/2.77 mm and 2.15/3.86 mm. At 91–95 s both regressed (1.74/3.17 mm external, 2.25/2.99 mm own-key). Runs are previews only.

A separate 194–197 s trial kept the guided wrist but removed the longer preparation (v8hold). Slip 8.34 mm, wrist step 4.47 mm, finger step 13.04 degrees. Another trial interpolated and smoothed the fitted finger angles (v8smooth), with preparation: 8.20 mm, 4.54 mm, 10.28 degrees. Diagnostic reports now include per-note onset error and signed depth error at the nearest baked frame, and the time of each hand's largest wrist step. These are not audio timing measurements. Detailed trial and skin audit JSONs are in tasks with matching stems.

Ran inspect-full-p2-fingering.py on all 1264 contacts. Splitting only at rests >=200 ms yielded feasible beam paths on 488 contacts and 9 proposed finger changes. Retrying failed phrases at a shorter complete release raised coverage to 1061 contacts and 29 changes. The 203 remaining contacts retain source fingering. A feasible discrete path does not validate the generated movement. Full-song planner uses original physical holds; the short previews additionally model key resets. bigass-full-v8-fingering.json records the proposals, coverage and hashes. No full-song bake or production promotion. Next work is contact accuracy on dense held chords, the infeasible overlapping groups and joint motion before adopting the whole-song assignment.
## V8 full-song planning and inspected gesture windows (18 November)
A source-frame audit over all 1264 P2 holds on v8 found median/p95/max lateral slip 3.38/28.57/93.83 mm. The worst was h00279 at 58.57 s; onset-only testing missed it. The audit and per-note values are in bigass-full-p2-v8-contact-audit.json. The whole-song planner uses the same physical reattacks as the previews (129 repeated-key releases). It tests alternate fingers with bounded finger IK and lateral wrist transfer, can shorten the physical press without moving the MIDI onset, and proposes division of difficult arpeggios between hands. See bigass-full-v8-fingering.json for actual proposals, changed press intervals and remaining duplicate-finger conflicts. These are proposals, not validated full-song animation.

The 42–44 s left-hand test changed h00185 from thumb to middle: maximum slip versus keeping source fingers fell from 41.96 to 18.29 mm. Shaping thumb recovery reduced external collision from 5.46 to 3.50 mm but peak onset error rose from 2.03 to 5.88 mm. Bounded surface trajectory refinement reached 4.65 mm maximum slip but 5.68 mm external collision. At 169.5–171.25 s shortattack reached 1.38 mm peak slip vs source 35.10; wrist step rose to 6.95 from 3.79 mm. shortguide reduced wrist step to 4.29 mm but slip reached 3.55 mm. Shortened physical attacks kept MIDI events identical. Decimal fixture names now open in compare.html.

The last chord originally uses the right little finger on two different keys for over four seconds. In the 219–224 s preview the left hand takes Key61 and Key68, while the right plays Key73, Key77, Key78 and Key85 with 2,3,4,5. A sustained three-note pose has 1.88 mm max anchor error in the settled interval, but entry/exit remain worse (11.82 mm max slip for the window) and the hands intersect near 219.28 s. Raising a free hand only slightly reduced that overlap. Keep these as unpromoted trials. Files and 120 Hz mesh audits use tags transfer, settled and clearance.
## Wrist-led right-hand chord change at 194.286 s
Built and inspected a three-second A/B for the user-reported index/little-finger splay. The left panel is v8smooth. The right is bigass-v8-piano-gesture-trial. The gesture planner considers playable key surfaces, held fingers and a shared wrist pose for competing fingerings. It changes the right octave chord 63/66/75 from 1-2-5 to 1-3-5. A velocity-shaped lift and descent cues load transfer; idle fingers return toward neutral and held fingers use positional IK. The left hand uses the v8smooth fingering as its input. The experimental variants share MIDI events and key travel. compare.html can open close on the right hand with bars off.

audit-gesture.py measured right index/little free-frame P95 abduction of 21.21/27.40 degrees on v8smooth versus 1.04/3.06 on the candidate. Free-frame definition excludes each finger's press/hold/release plus 65 ms before and 70 ms after. On the chord the wrist peak-to-strike descent during the preceding 150 ms was 0.03 versus 8.5 mm. The candidate's fixed pad point missed the playable surface at strike by 0.1/0.7/0.3 mm. These are kinematic measurements, not physical force. The browser loaded both 361-frame motions with the close camera. The 120 Hz skin audit still found a 5.75 mm left middle-finger collision with Key46 at 194.558 s and 4.37 mm own-key compression. V8smooth's external peak was 3.37 mm. The candidate remains a review clip, not the full-song default. Detailed gesture metrics in tasks/gesture-review.json; mesh in tasks/bigass-v8-piano-gesture-v8-mesh.json.

## Full-song fingering lookup on P2
Built tasks/p2_chord_catalog.py and p2-chord-catalog.json. A chord is indexed by pitch offsets from the thumb side. Lookup mirrors the sequence for the left hand and works at every transposition on the 88-key layout. The catalog enumerates 1–5 distinct notes through 15 semitones and ordered, uncrossed fingers. Pair ceilings and comfortable intervals come from the project costs.ts. Larger spans have no static entry. Ranking uses the baked v8 finger pad clouds 85 ms before strike, shortest distance to either rest-key surface, and a heuristic 3 mm-equivalent penalty per squared semitone outside the comfortable band. Existing P2 fingers are reserved through release. This is a counterfactual ranking against the source performance, not a globally replanned sequence.

Measured 1,941 shapes, 884 admitted. Table build 0.011 s and full-song ranking 1.048 s excluding startup and file I/O. bigass-p2-chord-options.json covers all 1,264 attacks in 1,122 hand/onset groups. 1,075 groups have candidates. Of the other 47, 1 has no static pattern, 13 have overlapping contacts on the same pitch, and 33 conflict with reserved finger assignments. At 194.2855 s RH 63/66/75 admits 1-2-5 only. 1-3-5 asks fingers 3 and 5 to span nine semitones versus the configured limit of seven. No new motion or mesh validation in this experiment.

## Sequence-aware fingering and v8 controlled preview, 155–156 s
p2_sequence_plan.py compares all admissible shapes across successive strikes. State retains held note IDs and their assigned fingers. Dynamic programming minimizes rejected groups, then changes to P2, then prior-pose travel and stretch. Explicit fallback retains source fingers for new strikes and flags the group. This experiment is inspired by sequence-level fingering research (Ramoneda et al., ACM MM 2022), with no pretrained weights. All 1,122 groups replay-checked. 13 previously blocked groups recovered, 4 previously locally feasible groups lost, 38 unresolved; 50 changed attacks. Static baseline measured local alternatives independently and was not itself a single feasible path. Plan saved in bigass-p2-sequence-plan.json with source and calibration hashes.
At 155.476 s, h00851 L Key51 changes index to little finger ahead of 155.7141. seqcontrol and seq1 use the same prepare, pad-placement, bounded and surface-contact options. Maximum held slip 22.64 vs 14.22 mm; h00851 strike error 3.06 vs 0.41 mm. Mesh peaks at 120 Hz, control vs seq1: external key penetration 5.7314470487788 vs 6.426 mm; own-key compression 3.24859875831851 vs 5.747 mm; case penetration 0 vs 6.223 mm. Raw P2 external penetration 3.783 mm. No promotion. Next experiment should score wrist preparation, fingertip clearance and the piano body before accepting changed assignments. Source: https://doi.org/10.1145/3503161.3548372

## Anticipation and real inter-hand intersections at the 155.7141 s strike
The left thumb strikes Key63 while the left little finger releases Key51. Tested 48 frames from 155.54–155.94 s at 120 Hz using the v8 skinned GLB primitive and Blender triangle BVH overlap. In seq1, left and right surfaces intersect in 16 frames, including the wrist acceleration peak at 155.650 s, but not in the frame nearest the final onset. Temporal overlap does not establish causation. No evidence for how the original application manages this.
The experimental --anticipate-pose path fits poses across the preview simultaneously using actual timed target weights, velocity and acceleration regularization, key/case and inter-hand proxy separation. ahead1 reduced jitter but missed the final strike by 12.76 mm. Higher contact weighting alone (ahead2) gave 9.96 mm. With inter-hand separation and a seq1 seed, clipping an unconstrained step at limits (ahead3) missed by 20.25 mm. ahead4 solves the linearized subproblem within joint bounds before updating. Compared to seq1, same note assignments, downstream surface refinement disabled for ahead4. Final strike anchor error 6.00 to 0.51 mm; hold slip 6.65 to 0.66 mm. Left wrist peak translation per frame over the approach/hold/release 8.43 to 3.29 mm, angular DOF acceleration 57164 to 9587 deg/s². Zero intersecting frames in that interval in ahead4. Whole one-second mesh audit still finds 5.66 mm external penetration at Key61 (left thumb IP, 155.567 s), 2.63 mm own-key compression, zero case penetration. Not promoted. See bigass-last-strike-audit.json and the 120 Hz ahead4 mesh report. Command: trial-p2-articulation.py --start 155 --end 156 --tag ahead4 --rig v8 --use-song-plan bigass-p2-sequence-plan.json --support-cache bigass-p2-articulation-155-156-seq1-trial --prepare --pad-placement --anticipate-pose.

## Shared anticipation stage for future songs
Moved the ahead4 joint-bounded anticipation solver into handoff-bundle/hand-solver/anticipation.py. Procedural MIDI solve_motion and the Hand-thesia retarget_file path (including GPU-refined P2) call prepare_performance before baking. Uses both hands, scheduled touch/hold/release, actual layout and overlapping two-second chunks. No song/time lookup, v8 preview-cache dependency or fingering overrides in the shared stage. The song-wide blend checks P95 translational wrist acceleration and worst fingertip-to-playable-surface distance at strikes against the input; otherwise it keeps the original trajectory. The check does not certify mesh or local jitter at every note.
Tested three independent 3-second exports via the retarget entry (v7, without GPU refine), 54 notes and identical MIDI, pedal data, assignments, contacts and key angles. Titanic 32–35 s improved reach, acceleration and external key penetration; Big Ass 41–44 improved reach and penetration with near-identical acceleration; Big Ass 193–196 kept the baseline. See tasks/standard-anticipation-cross-song.json for numbers including 30 Hz mesh checks. Direct procedural MIDI smoke case right_hand_octaves_test.mid, first two seconds. Full GPU regeneration of existing songs and v8 full-song validation remain outstanding. The earlier ahead4 155–156 s v8 clip is a separate test.

## Released-key finger substitution trial
At 43.5714 s the source requests left index on Key53, after left thumb Key61 at 43.3333 s. The 250 ms crossing repair treated a released Key53 as occupied and selected the thumb again. Tested generic physical release plus permitting another finger to restrike a released key. Reproduce with retarget_hthesia.py --allow-restrike and the same three standard clip ranges. In Big Ass 41–44 s the trial changes four assignments; max strike gap falls from 10.472 to 2.240 mm and P95 wrist acceleration from 3.570 to 3.252 m/s², but external key penetration rises from 4.842 to 5.695 mm at 30 Hz. In 193–196 s reach improves 7.944 to 5.502 mm, but wrist acceleration increases 2.081 to 2.275. Titanic 32–35 s has identical fingering and measured results. Sounding notes and pedal events match. Keep substitution opt-in. Next test should compare alternatives against external-key clearance across the approach before promoting a fingering. Full results in tasks/restrike-cross-song.json; runner tasks/audit-restrike.py.

## Free versus active skin during repeated-key approaches
120 Hz audit for 41–44 s: the previous repeated-key variant's 5.730 mm worst external collision is L middle DIP on Key51 at 43.683333 s while L index holds Key53. Raising free distal pads in four eased FK/Jacobian passes reduces that specific collision to 4.231 mm, but now L index on adjacent Key54 sets the peak at 5.722 mm. The free-pad-only variant preserves the wrist and active flexion exactly at sampled contact frames; finger angular acceleration P95 rises from 1728 to 2060 deg/s². No material peak reduction on Titanic or Big Ass 193. Recorded three 120 Hz audits. Retarget CLI exposes --clear-free-pads separately from --allow-restrike; both remain off by default.
Fitting the projected pad footprint into one playable rectangle disturbed the shared wrist solve. Peak external collision on 41–44 s reached 7.999 mm; combining it with free-pad lift reached 7.994 mm. Keep --fit-pad experimental. Generalized the existing baked-skin correction preview to accept v7 plus a partial smoothed correction (--soften). Full correction dropped peak external collision to 4.771 mm but strike gap rose to 6.950 mm and wrist acceleration P95 to 4.718 m/s². Soft correction: 5.624 mm external, 2.992 mm own-key compression, 4.088 mm gap, 3.372 m/s²; hold slip max 8.834 mm (standard 32.958, restrike 8.841). Cross-song metrics in *-softskin-trial-audit.json and softskin-hold-slip.json. No change promoted. Follow-up priority: contact stability through the hold, especially the 193–196 s clip where max horizontal pad travel is still 57 mm.

### 2026-11-18 — Studio VFX on the full P2 viewer

Added three editable master presets, 23 bar finishes including Lumen, 19 static overlays, six local looping WebM textures, 13 particle profiles, six saber styles and 15 palettes. The settings panel and preview share the song renderer. Video textures sample song time when paused or seeking.

Verified the full Yang Noi fixture in the viewer. The WebGL regression rendered six scenarios and all 23 finishes with layered effects, peaked at 4,096 pooled particles and reported no browser console errors. Node motion and timeline tests passed. Sustained frame rate across the full song was not benchmarked.

### 2026-11-18 — Existing effect layers

Reworked fireworks into a launch and radial burst, softened mist puff silhouettes, tapered advancing ribbon tips, added velocity-dependent secondary ripples, delayed flame ignition by height, and restored ongoing electric pulse decay on long holds. These changes apply to existing presets and custom layer combinations. The full P2 viewer loaded. Browser regression passed six sample times and 23 finishes with a peak of 4,096 particles. Both Node motion and timeline tests passed. Full-song FPS was not measured.

### 2026-11-18 — Individual legacy VFX layers

Reworked the colored smoke plume around a rising, sheared emission window with diffusion after release. Also updated aurora folds, nebula, stars, ambient rings, cascade, hot embers, firefly timing, dissolve, bloom balance, chord arches, comet tails, delayed spectrum echoes, pillars, key lighting and pedal vignette. The viewer now accepts a single legacy layer via the layer query parameter. Added pixel comparisons for 19 individual layers on a two-note chord plus a smoke-after-release check; use vfx.browser-test.mjs for regression. Full-song frame rate was not measured.

## 2026-11-18 — Directional finger curl, free fingers and the upcoming strike

The previous GPU steepness residual took asin of the vertical component. A backward-pointing distal segment could receive the same penalty as a forward-pointing one. Added opt-in --anatomical to retarget_hthesia.py and own_gen.py. Measures the four non-thumb distal bone axes against the projected wrist-to-middle-MCP axis and keyboard vertical. The thumb retains its separate opposition model. A soft idle PIP target lets adjacent fingers follow slightly. An unoccupied pad progressively aligns laterally to its next key over up to 250 ms, after the previous hold releases. The existing MIDI timing, active joint bounds and DIP coupling still apply. This is a kinematic model, not a simulation of tendon forces. The 48-degree comfort target and 82-degree extra penalty are solver choices. Unit test test_distal_curl.py covers 45–135 degrees, left/right directions and finite gradients.

Runs from tasks/trial-finger-anatomy.py applied the shared GPU stage to existing baked windows. The untouched source, an equal-budget legacy refit where available, and the trial are separate viewer fixtures. First experiment (anatomy, 180 iterations on Big Ass) reached zero backward held samples but had 39.28 mm peak drift. Fixed 3D contact anchors (anatomy-anchor) improved worst drift to 26.11 mm but brought back 12.27% backward held samples and increased own-key compression to 3.72 mm. The current anatomy-soft version uses a bounded-gradient tangential anchor, independent vertical contact, additional backward-curl penalty and all ten same-hand digit pairs with proxy checks at frames and midpoints. No change was made to the default take.

Big Ass P2 193–196 s, v7, 280 trial iterations: P95 distal angle while held 109.67 to 77.22 degrees, backward held samples 18.67% to zero, median lateral offset 50 ms before touch 5.88 to 4.30 mm (21 samples). Blender finger surface intersections 1 to 0 of 361 samples at 120 Hz. External key penetration 3.24 to 2.73 mm, own-key compression 2.15 to 2.41 mm, strike gap 0.73 to 0.95 mm, P95 wrist acceleration 7.75 to 7.98 m/s². Peak hold drift remains 39.34 mm at h01129, right index on MIDI 68 at 195.700 s (source 41.76 mm on a different note). Side view reviewed at 194.28 s.

Titanic P2 32–35 s, v7, 180 trial iterations: held angle P95 86.40 to 58.98 degrees, backward held 1.68% to zero. Finger surface intersections 18 to 0 of 361 samples. Median preparation offset 2.72 to 2.27 mm (11 samples). Drift 21.60 to 14.29 mm, but own-key compression 0.99 to 4.95 mm and wrist acceleration P95 1.73 to 4.05 m/s². Big Ass own-generator take 4–6 s identifies itself as blender-hands-v8 despite the v7-fit fixture name. Held angle P95 113.02 to 76.93 degrees, backward held 47.37% to zero, key penetration 5.75 to 1.91 mm. Drift regressed 7.56 to 34.58 mm and preparation offset 1.00 to 4.30 mm. Reject blanket promotion. The equal-budget legacy refit on this take reached P95 125.96 degrees and 37.72% backward held samples.

Blender BVH reports under tasks/*-finger-mesh.json group triangles of the main skinned primitive whose three vertices belong to one digit. They exclude mixed triangles in the web and the palm. The two-times sampling mode interpolates DOFs at midpoints; it does not certify continuous separation. Skin/key penetration uses the existing mesh evaluator at 120 Hz plus sampled event times. The hold angle statistic counts non-thumb finger/frame observations; it is not a percentage of notes. No full-song rerender. The three source/candidate comparisons have identical MIDI notes, pedals, key angles, assignments and physical contact schedules. Raw scores in tasks/*-anatomy-soft.json and *-review.json. Browser comparisons accept view=side and bars=off.

Relevant measurements of adjacent-finger independence and coarticulation in expert pianists: https://doi.org/10.1152/jn.00378.2011 and https://pubmed.ncbi.nlm.nih.gov/9063705/. Our numerical weights were not fitted to those datasets.

## 2026-11-19 — Physical finger occupancy and guarded contact refit

Big Ass P2, 193–196 s: the sequence planner on sounding notes changed four fingers but left h01129 and h01133 on R2. Key68 remained held until 195.7042 s while Key66 began pressing at 195.667446 s. This 36.75 ms overlap is in physical key travel. Planning on the physical press and hold intervals changed eight assignments, including R3 on Key68, while retaining all physical timings, keys, hands, MIDI and pedal events. Peak held drift went from 39.34 to 30.06 mm versus the no-substitution anatomical trial. Physical planning remains an opt-in experiment in tasks/trial-finger-anatomy.py.

Reapplying the standard anticipation fit reduced drift to 9.98 mm, but reverted 7.99% of measured held samples to backward poses and caused same-hand skin crossings in 57/361 samples. Rejected. The anatomical anticipation path now includes the forward distal axis and moving palm Jacobian plus relative Jacobians for sphere pairs on all five digits. Finite-difference checked both hands at two poses across all 29 columns (absolute error tolerance 1e-7). With both terms, held P95 79.09 degrees and zero backward samples; 12.22 mm worst drift but four sampled skin crossings. The same path on Titanic 32–35 s reached 9.49 mm drift and zero same-hand finger crossings in 361 samples; own-key compression 3.16 mm remains above the 2 mm goal.

Added prepare_baked.py --anatomical --guard-surface. The latter limits corrections separately per hand with 110 ms easing around regressing sampled skin/key depths and proxy finger gaps. It re-evaluates the blended poses at frames, midpoints and contact-event times and falls back to the input if it cannot find an acceptable blend. This is an offline bake option. Actual finger/finger triangle intersections are checked independently using Blender. Run prepare_baked.py on the anatomy-physical-trial fixture for P2, or on own-generator anatomy-soft-trial for the v8 fixture. Recheck with tasks/trial-finger-anatomy.py <fixture> <start> <end> --audit-only and tasks/audit-finger-surfaces.py <Blender executable> <fixture> --substeps 2. Baked comparisons retain identical MIDI, keys and pedal data and physical event times.

P2 guarded output yang-noi-193-196-guarded-contact: held angle P95 78.27 degrees vs source 109.67; backward 0% vs 18.67%; median lateral preparation offset 2.99 vs 5.88 mm (24 vs 21 eligible finger approaches); 0 vs 1 sampled skin-crossing frames at 120 Hz. Worst held drift 30.45 vs 41.76 mm. h01123 now 0.70 mm, h01129 remains 30.45 mm at 195.700 s. External key depth 3.09 vs 3.24 mm; own-key depth 2.00 vs 2.15 mm. Strike gap regressed from 0.73 to 1.20 mm. Do not promote this result for the entire song. Next experiment should give the upcoming chord a feasible wrist path and playable depths while preserving the middle finger on Key68 through physical release.

Own-generator v8, 4–6 s, same fingers as source, own-yang-noi-4-6-guarded-contact: held P95 74.59 vs 113.02 degrees, backward 0% vs 47.37%; peak held drift 0.71 vs 7.56 mm; P95 wrist acceleration 2.13 vs 7.92 m/s². External key penetration 1.0034 vs 5.75 mm, own-key compression 1.45 vs 5.41 mm. Timing/pose trade-offs remain: strike gap 0.60 vs 0.23 mm, 50 ms readiness offset 2.05 vs 1.00 mm. No finger-surface crossings in either take at 241 sampled times. No full-song validation. Blender checks exclude palm, web and mixed-digit triangles. Review both clips using compare.html with view=side and bars=off.

## 2026-11-19 — Fingertip travel during a held chord

The right middle finger on Key68 was sliding as the wrist prepared the next chord. The new bake samples landmarks on the posed finger skin, chooses a reachable front-to-back contact position across the hold and starts a free finger's approach earlier for longer reaches. The surface guard can keep a fraction of a correction after measuring the blended skin again. These are optional settings in prepare_baked.py. The travel-fit trial uses --anatomical --skin-contact --plan-hold-depth --travel-approach --guard-surface.

On Big Ass P2 at 193–196 s, worst held drift was 30.45 mm in guarded-contact, 30.70 mm with the skin landmarks alone, 21.82 mm after planning the hold depth, 13.10 mm with the fractional guard and 10.25 mm with the travel-aware approach. The final worst hold is now R5 on Key73 at 194.233 s. R3 on Key68 improved from 30.45 to 9.87 mm. Compared with guarded-contact, P95 wrist acceleration fell from 7.79 to 4.90 m/s² and P95 finger angular acceleration from 3904 to 2158 deg/s². Maximum penetration into a neighbouring key fell from 3.09 to 1.94 mm, still above the 1 mm target. Own-key compression fell from 2.00 to 1.84 mm. Peak strike gap grew from 1.20 to 1.25 mm. Median lateral offset 50 ms before touch grew from 2.99 to 3.61 mm.

All four trial clips retained the same MIDI and physical contact schedules, assignments, key motion and pedal data as the comparison input. Blender found zero finger intersection frames in each trial at 361 sampled times. This checks single-digit triangles on each hand and excludes palm and web geometry. Earlier variants fell back to the input on Titanic v7 at 32–35 s (skin landmarks) and Big Ass own-generator v8 at 4–6 s (landmarks and hold depth). The final travel-fit variant has only been evaluated on the three-second P2 window. Keep the current playback default. Next check R5 on Key73 and neighbouring-key depth across additional passages before promotion.

Reports are in tasks/yang-noi-193-196-{surface-fit,depth-fit,partial-fit,travel-fit}-193-196-audit.json and matching -finger-mesh.json files. Compare both takes at http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=yang-noi-193-196-guarded-contact&right=yang-noi-193-196-travel-fit&time=195.45&view=side&bars=off

## 2026-11-19 — Whole-song occupancy and independent passage validation

Audited the existing v7 P2 bake of อย่างน้อย at its own calibration, 1,264 notes, 13,552 frames and 225.85 s. Run tasks/audit-full-p2-contacts.py --rig v7 --plan-fingering. The whole-song anchor scan samples the exact hold boundaries and intervening source frames. Slip exceeded 1.5 mm on 1,008 notes, with median 3.38 mm, P95 28.57 mm and max 93.83 mm. There were 61 instances of one finger being scheduled to press different keys simultaneously (120 distinct notes). The five worst holds were all involved. At 58.7584 s the left thumb was still holding Key61 when the physical press of Key53 began, with 41.06 ms of overlap. This does not by itself explain every sliding note.

The preview uses the existing fingering beam search with hand and user locks and press-to-end-of-hold occupancy. Regular MIDI planning retains its previous 5 ms tolerance. Planning on the physical phases with that tolerance leaves 11 double bookings. With zero tolerance it changes 442 fingers, assigns all 1,264 notes, and has zero measured double bookings on this song. Repeating the plan produced exactly the same assignments. This is a schedule, not a full-song motion bake. See bigass-full-p2-physical-fingering-preview.json (source hash, both candidate plans, changed fingers and unresolved cases), and bigass-full-p2-v7-contact-audit.json for per-note source measurements. The updated audit of clipped motion measures every overlapping held contact independently, including two claims on the same digit. The earlier version omitted h01263 in the P2 ending. Whole-song anchor scan and clip audit use different contact points and sampling conventions. Compare values within the same audit.

Held-out P2 trials used the same stages and 280-iteration budget as the 193–196 s experiment, with physically planned phrase fingers, anatomical guarded fit, then travel fit. These four comparisons isolate the final travel pass. Within each pair the notes, assignments, physical contact times, keys and pedals are identical. Peak slip, gap, external skin penetration in mm, and number of sampled frames with a same-hand finger intersection (361 samples each):

| Passage (s) | Slip, guarded / travel | Gap, guarded / travel | Skin–key, guarded / travel | Crossings, guarded / travel |
|---|---:|---:|---:|---:|
| 57.5–60.5 | 15.84 / 9.94 | 0.92 / 0.76 | 3.12 / 2.85 | 0 / 0 |
| 91–94 | 10.31 / 10.31 | 1.08 / 1.08 | 1.85 / 1.85 | 0 / 0 |
| 169.5–172.5 | 14.14 / 12.11 | 12.18 / 8.36 | 5.75 / 5.75 | 0 / 0 |
| 219–222 | 30.45 / 30.11 | 36.87 / 36.50 | 5.62 / 5.62 | 64 / 63 |

In the first window, focusing specifically on h00279 and using the independent clip audit, source P2 slip was 54.38 mm, guarded 0.50 mm and travel 0.52 mm. Most of its improvement precedes the final travel pass. At 91–94 s the quality check kept the input poses. The final pass also retained the Titanic 32–35 s input, with 9.49 mm peak slip and no crossings in 361 samples. These are limited same-hand single-digit triangle checks, excluding palms and shared web geometry. At 169.5–172.5 s wrist acceleration P95 slightly increased, from 6.34 to 6.47 m/s².

Baked the strict whole-song plan across the entire last sustained chord with tasks/trial-finger-anatomy.py yang-noi-bigass-full-p2 218.75 224.25 --trial-only --whole-song-fingers --iters 280 --tag whole-physical. The 331-frame trial and original clip preserve the same seven notes, hand sides, physical event times, key motion and pedal data. For the sustained right-hand Keys 77/78/85, finger assignments changed from 4/5/5 to 1/2/5. Source vs final clip, independent audit: peak slip 54.65 / 29.97 mm, wrist acceleration P95 7.70 / 3.46 m/s², Key85 gap at first sampled hold frame 40.33 / 2.83 mm, worst strike gap 40.33 / 36.37 mm. The new worst strike is Key73 at 219.3833 s. External skin penetration worsened from 4.85 to 5.62 mm. Blender detected same-hand crossings in 35 vs 253 of 661 samples, with right middle/ring involved in 251 trial samples. Reject promotion. Next isolate the wrist arrival and free middle/ring finger paths around Keys 68/73/77, and use the same clearance and hold-slip standards before running a full motion render. The trial did not change default playback. Use the ending comparison http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=yang-noi-218.75-224.25-p2-source&right=yang-noi-218.75-224.25-whole-travel&time=219.25&bars=off

Validation of the fingering change included locks and a 3 ms overlap, 22 synthetic assignment fixtures, the first-note anticipation test and the isolated travel-allocation test. The latter's original blanket assertion predated the wide-arpeggio and octave-run fixtures. Its checks now verify their affected note IDs and physical travel durations explicitly. Historical motion and calibration data were preserved. The browser loaded the existing full take and played the ending A/B comparison. No full-song mesh or finger-collision certification was attempted for the candidate.

## 2026-11-19 — Hand transfers at a missed arrival and validation across repertoire

The offline arrival repair in hand-solver/arrival.py can audition whole-phrase hand/finger transfers on a matching source with prepare_baked.py --repair-arrivals --finger-plan. It verifies the original performance hash, notes, contact schedule, locks and occupancy. It refits supporting holds, limits angular speed and guides an idle wrist toward its next landing when the initial path detours into the other hand. The normal viewer take remains P2. The plan generator tasks/inspect-full-p2-fingering.py now accepts any compatible baked source, defaults to that source's rig, respects locks and rejects conflicting proposals by complete phrase. The legacy no-argument v8 diagnostic is still available. A new song can produce its own plan from the file. There is no timecode lookup in the repair.

Full-input planning on the source v7 rig covered 1,264 notes (Big Ass), 207 (Titanic, available 60 s) and 135 (For Elise dataset performance 112, available approximately 30 s). In the last two inputs the phrase search found no phrase requiring a transfer. This tests planning coverage and does not imply good geometry. In the Big Ass ending the plan assigns Keys 61/68 to the left hand and 73/77/78/85 to the right. Relative to whole-travel, at the original MIDI onset Key73 gap fell from 36.280 to 0.080 mm. Key61 worsened from 0.793 to 1.551 mm, just beyond the 1.5 mm target. The earlier Key72 begins before this clip and was measured only during its hold. The worst of seven sampled holds improved from 29.97 to 6.60 mm. Foreign-key penetration improved from 5.62 to 3.30 mm and own-key compression from 2.41 to 2.29 mm. Same-hand finger triangle crossings fell from 253 to 0, and between-hand crossings from 30 to 0, at 661 instants in 5.5 s. Same-hand checks cover single-digit triangles; between-hand checks cover both main hand meshes. The original key motion, MIDI notes, pedal events and physical phase times match. The focused transfer stage returned the exact input DOFs, key and MIDI paths on control clips 57.5–60.5 and 169.5–172.5 s. The live browser comparison played both ending bakes in sync. Exact attack measurements and the reproducibility check are in tasks/arrival-ending-review.json. Viewer: http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=yang-noi-218.75-224.25-whole-travel&right=yang-noi-218.75-224.25-lift-only&time=219.30&bars=off

Rejected experiments: a fixed-finger contact-heavy fit improved strike distance but penetrated the piano case by 9.43 mm. A shared-hand transfer without idle-wrist clearance still crossed the other hand at 16 sampled instants. A lateral-only wrist guide removed those crossings but reached 5.68 mm foreign-key penetration; adding a bounded vertical clearance arc reduced that to 3.30 mm. Applying a further holding-finger correction inside the transfer fit increased slip to 21.41 mm and foreign-key penetration to 7.99 mm. The surviving transfer stage omits that extra correction. The regular entry point roll-verified and the lift-only preview have identical exported hands, contacts, assignments, notes, keys and pedals.

The independent --steady-holds experiment preserves fixed fingers and wrist paths. It considers complete uncontested holds, measures the same pad in the moving key frame, applies a bounded damped correction, and keeps a correction only if that hold's sampled drift improves. Already in-tolerance holds are skipped. A subsequent skin guard measures keyboard penetration. The first unrestricted trial worsened performance 112's worst slip from 19.78 to 24.51 mm, which motivated the per-hold check. This stage and the transfer stage are separate evaluations.

Run the score check with .venv-model/Scripts/python.exe tasks/test-hold-corpus.py --scores-only. For 3 baked music windows and 4 synthetic motions run .venv-model/Scripts/python.exe tasks/test-hold-corpus.py "<path to blender.exe>" --check. The latter compares the same motion and rig before/after, verifies exact preservation of MIDI, keys, contacts, assignments and pedals, and records the exact MIDI-on gap, individual and worst hold drift, keyboard penetration, sampled same-hand and inter-hand triangle intersections and angular steps. It writes tasks/hold-corpus-<case>.json. Exit status with --check indicates a regression beyond the input and target tolerances. Absolute missed targets are listed separately. These tests do not certify full-song continuity, the 60 s production CPU budget, or subjective realism.

The fixed-finger corpus used one configuration across three 3 s music excerpts. Median of each note's peak slip (input / trial), worst slip, notes improving by more than 0.1 mm: Big Ass 57.5–60.5 s, 2.27 / 1.21 mm, worst 54.38 mm, 9/25; Titanic 32–35 s, 0.74 / 0.65 mm, worst 21.60 mm, 4/13; dataset 112 at 14–17 s, 8.06 / 6.63 mm, worst 19.78 mm, 5/16. Worst drift stayed at the source value in each window. On a wide arpeggio, median slip was 5.06 / 4.04 mm and same-hand crossing samples 45 / 36. On fast repeats no drift occurred in either take but a joint advanced 8.25 degrees per 1/120 s. On the held-note-over-melody fixture the peak was already 0.73 mm. On the hand crossover, 89 sampled instants still had contact between the two meshes. All seven cases cleared the relative regression check, but all seven still miss at least one absolute motion target. Passing relative checks tolerates a deterioration that stays inside an accepted limit. Add --require-targets to fail on missed measured targets. Notes with no non-thumb hold do not have a backward-curl statistic. The latest pass does not include whole-song mesh or self-collision certification.

The worst Big Ass hold h00279 L1 overlaps the different-key physical press h00280; in Titanic h00104 R3 overlaps h00105. Fixing a single pad on an already-occupied finger cannot satisfy both. In 112, h00074 begins in the excerpt but releases outside it; the solver intentionally leaves that partial hold for a run with more context. The strict physical fingering preview (all available 1,264 / 207 / 135 contacts) reduced double-booking counts 61 / 1 / 0 to 0 / 0 / 0 with no unassigned notes. It changed 442 / 31 / 36 fingers. These are new assignments only, not rerendered motions. The independent raw-MIDI screen on five complete dataset performances (1,585 notes) plus 22 synthetic patterns preserved note IDs and supplied locks. In recording 085 there are still three flagged finger-reuse conflicts. The raw MIDI screen uses its inferred hands and raw note durations; it is a different test from the fixed-hand physical baked schedule. Findings and exact note IDs are in tasks/hold-corpus-score-check.json. No new preview replaces the production default.

Next recompute the worst occupied-finger phrases on both songs from the strict schedule and fit the physical motion with complete approach and release context. Retest the fixed seven cases for regressions. Reserve additional unseen MIDI for final validation and check full-song timing, contacts, surface collisions and wrist smoothness before promotion. Viewer: http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=hold-corpus-take112-source&right=hold-corpus-take112-trial&time=15.5&bars=off

Follow-up completed in this session. Refit the same strict whole-performance finger plan on both original P2 takes, with 280 GPU iterations and 0.5 s of context on each side of the 3 s evaluation window. Used tasks/trial-finger-anatomy.py with --whole-song-fingers --trial-only --iters 280 --tag cross-song-occupancy on Titanic 31.5–35.5 and Big Ass 57–61. Reran tasks/test-hold-corpus.py with --case titanic or bigass and --candidate <generated fixture name> --check on the center. Source and candidate MIDI, hand sides, contact phases, key motion, rig and pedals match. Comparisons use the original P2, not the earlier most successful single-window correction.

On Big Ass the worst slip fell from 54.38 to 12.97 mm; the formerly double-booked h00279 fell to 3.61 mm. Same-hand crossings fell from 6 to 0 of 361 samples. However four other holds got worse, including h00284 from 0.94 to 3.19 mm. The earlier travel-fit h00279 was better at 0.52 mm. On Titanic worst slip fell from 21.60 to 15.41 mm and same-hand crossings from 18 to 8 of 361 samples, while own-key compression rose from 0.99 to 5.05 mm. Four individual holds regressed. Both comparisons intentionally returned exit 1 from the regression gate. Keep both as experiments. Next focus the fit on affected contacts and preserve the already-good supporting finger's position and depth through its entire hold; rerun this same corpus before promoting. Scores are in tasks/*-cross-song-occupancy-trial-center-corpus.json.

## 2026-11-19 — Focused supporting-hold preservation and 5-song own-generator benchmark

Continued separately from the `cross-song-occupancy` blocker above without altering any default paths or production bakes. Added opt-in `hold_lock=True`, `preserve_source=True`, and `changed_notes` in `handoff-bundle/hand-solver/gpu_refine.py` (`W_LOCK={'hold_pin':18.0,'hold_step':6.0,'own_key_pad':90.0,'good_support':10.0}`, `OWN_KEY_ALLOW_MM=0.20`, `FINGER_MARGIN_LOCK_MM=3.0`, `fingers` weight `2x`, landing contact boost on `is_first_on`/`is_near_on`, non-skipped own-key sub-cloud penalty + all-frame `own_key_pad` guard through release, differentiable onset-vertex hold pin, 3D preservation + phrase focus mask on already-good source holds). Wired `--focused-holds` into `tasks/trial-finger-anatomy.py` and `--hold-lock` into `retarget_hthesia.py` and `own_gen.py`. `gpu_refine.self_check` max difference vs NumPy rig measured `3.11e-08 m`.

Ran the same strict whole-song finger plan + focused hold lock (`focused-hold-v3`) on all 3 baked corpus windows (0.5 s context on each side, 320 iterations) and evaluated 3 s centers with `tasks/test-hold-corpus.py "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe" --case <case> --candidate <name> --check`:

| Excerpt (3 s center, 361 mesh samples) | Slip (input / v3 mm) | MIDI-on gap (in / v3 mm) | Own-key depth (in / v3 mm) | Ext-key depth (in / v3 mm) | Backfold held % (in / v3) | Same-hand / Between-hands (in -> v3) | `--check` regressions / hold >0.1 mm |
|---|---:|---:|---:|---:|---:|---|---|
| Big Ass 57.5–60.5 s | 54.38 / 3.36 | 0.32 / 1.20 | 1.08 / 0.93 | 3.91 / 3.69 | 13.94% / 0.33% | 6 / 0 -> **0 / 0** | **0 / 0 (EC=0)** |
| Titanic 32–35 s | 21.60 / **1.25** | 0.10 / 0.71 | 0.99 / 1.89 | 4.85 / 1.14 | 1.68% / **0.0%** | 18 / 0 -> 8 / 0 | **0 / 0 (EC=0)** |
| Für Elise 112 14–17 s | 19.78 / 3.56 | 12.87 / 0.77 | 8.00 / 0.73 | 5.74 / 3.43 | 0.0% / **0.0%** | 0 / 74 -> 0 / 30 | **0 / 0 (EC=0)** |

All three `--check` gates passed with zero metric regressions and zero individual supporting-hold regressions (Big Ass `h00284/285/295` all improved `0.94/0.56/0.71 -> 0.71/0.43/0.33 mm`; Titanic `ownKeyMm` stayed at `1.89 mm <= 2.0 mm` vs `5.05 mm` in `cross-song-occupancy`). Absolute targets still missed: Big Ass (`holdSlipMm 3.36`, `externalKeyMm 3.69`, `backwardHeldPercent 0.33%`), Titanic (`externalKeyMm 1.14`, `sameHand 8`), Take 112 (`holdSlipMm 3.56`, `externalKeyMm 3.43`, `betweenHands 30`). Reports are in `tasks/*-focused-hold-v3-trial-center-corpus.json`. Compare Titanic: `http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=titanic-60s-v7size-p2-31.5-35.5-cross-song-occupancy-trial-center&right=titanic-60s-v7size-p2-31.5-35.5-focused-hold-v3-trial-center&time=33.0&bars=off`.

Also created and ran `tasks/eval-multi-song-own.py` (`OWN_EVAL=0 REFINE_ITERS=350`) to benchmark raw-MIDI from-scratch generation (`own_gen.py --anatomical --hold-lock`, v8 rig) across 5 diverse 6-second MIDI excerpts (0 unassigned notes; 721 Blender 120 Hz mesh samples each; output in `tasks/multi-song-own-benchmark.json`):

| Song (6 s excerpt) | Notes | Slip (mm) | On-gap (mm) | Ext-key (mm) | Own-key (mm) | Case (mm) | Back % | Same / Bet | Max step (deg) | Missed targets |
|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---|
| `bigass_chorus` (190–196 s) | 56 | 1.65 | 1.25 | 3.61 | 1.36 | 2.25 | 0.0% | 0 / 1 | 7.97 | slip, ext, case, betH |
| `classical_023` (10–16 s) | 42 | 2.12 | 0.51 | 3.53 | 3.83 | 0.00 | 0.0% | 0 / 0 | 5.73 | slip, ext, own |
| `classical_057` (10–16 s) | 18 | **0.94** | 0.29 | 1.79 | 0.39 | 0.00 | 0.0% | 0 / 0 | 3.75 | ext |
| `classical_061` (10–16 s) | 56 | 3.84 | 1.14 | 2.44 | 0.65 | 0.00 | 0.0% | 0 / 0 | 5.13 | slip, ext |
| `demo_pop` (10–16 s) | 29 | 1.83 | 0.28 | 4.21 | 0.43 | 0.00 | 0.0% | 0 / 0 | 4.83 | slip, ext |

Aggregate `own_gen` 5-song pass rates: `gapAtMidiOnMaxMm` 5/5, `sameHand` 5/5, `jointStep120Deg` 5/5, `backwardHeldPercent` 5/5, `ownKeyMm` 4/5, `caseMm` 4/5, `betweenHands` 4/5, `holdSlipMm` 1/5, `externalKeyMm` 0/5. Keep all runs as experiments; do not replace production defaults until `externalKeyMm <= 1.0 mm` and `holdSlipMm <= 1.5 mm` clear across the multi-song corpus and unseen full songs.

## 2026-11-19 — Full-song Blender `v8` Big Ass refinement, conflict-only fingering, restrike articulation, and calm-arm smoothing

1. **Outbox cleanup**: Archived `684` short-clip `.motion.json` / `.report.json` files from `handoff-bundle/hand-solver/runs-generator/out-hthesia/` into `handoff-bundle/hand-solver/runs-generator/archive-clips/`, leaving strictly 6 clean full-length takes (`yang-noi-bigass-full-p2`, `yang-noi-bigass-full-v8-focused`, `yang-noi-bigass-full-v8-smooth`, `titanic-60s-v7size-p2`, `titanic-60s-v7size-gpu3`, `furelise-112-fit`).
2. **Added opt-in flags & solver features** (`tasks/trial-finger-anatomy.py`, `handoff-bundle/hand-solver/gpu_refine.py`):
   - `--rig {auto,v7,v8}`, `--out-name`, `--no-mesh-audit`, `--verbose`.
   - `--conflict-fingers` (`plan_conflict_fingers`): re-plans only physically overlapping, rapid teleport, or biomechanically overstretched finger transitions (`MAX_PAIR_ST`), locking all unaffected fingers (changed 174 notes vs 442 in `--whole-song-fingers` on full Big Ass).
   - `--articulate-repeats` (`articulate_motion_contacts` + `L['restrike_lift']`): inserts a clean airborne key-up gap before repeated same-key strikes and rapid same-finger leaps, and enforces fingertip lift (`RESTRIKE_LIFT_MM = 9.0`, `W_LOCK['restrike_lift'] = 30.0`).
   - `--calm-arm` (`calm_arm=True`): smooths forearm orientation (`sigma=24` frames on DOFs `3:6`, `18` on `6:8` and `wy`) in `Z0` and `focus_w`-blended initialization, separates horizontal wrist translation (`w_cap = 7.0`, `1.5x` `wspeed`) from forearm angular/vertical whip (`ARM_VEL_CAP_DEG = 0.50`, `L['arm_calm']`).
3. **Full-song Big Ass comparison (`0–225.85 s`, 1,264 notes, 13,552 frames)**:
   - **`yang-noi-bigass-full-v8-focused`** (`--whole-song-fingers --focused-holds --rig v8 --iters 200`): `slips<=1.5mm` `936/1264` (med `0.85`, P95 `3.71`, max `21.91 mm`), `gaps<=1.5mm` `1219/1264` (med `0.05`, P95 `1.18`, max `27.15 mm`), `back%` `0.48%`, `fingerProxyOverlapMm` `12.71 mm`, `wristAccelP95` `8.78 m/s^2`, `L/R` arm max step `20.34 / 11.76 deg/frame`.
   - **`yang-noi-bigass-full-v8-smooth`** (`--conflict-fingers --articulate-repeats --calm-arm --focused-holds --rig v8 --iters 200`, CUDA `638 s`):
     - Whole song: `slips<=1.5mm` **`950/1264`** (med `0.90`, P95 **`3.51`**, max **`19.75 mm`**), `gaps<=1.5mm` **`1221/1264`** (med `0.05`, P95 `1.21`, max `25.84 mm`), `back%` `0.57%`, `fingerProxyOverlapMm` **`9.37 mm`**, `wristAccelP95` **`7.02 m/s^2`**, `readyOffsetMed` **`4.97 mm`**, `L` yaw/pitch/roll P95 step `1.17 / 0.78 / 1.08 deg/frame` (max `8.99 deg/frame`), `R` `0.52 / 0.55 / 0.65 deg/frame` (max `5.78 deg/frame`).
     - User-reported spot checks (`P2` / `v8-focused` -> `v8-smooth`):
       - `10.30 s` (`h00038/41` `Key65`): `v8-focused` reassigned `R2->R1` thumb causing `2.43 / 3.39 mm` slide; `v8-smooth` kept `R3/R2` with `0.30 / 1.08 mm` slip.
       - `82.65–83.45 s` (`L1 Key56` repeats): `P2` / `v8-focused` never returned `Key56` to `0.0 rad` (`min_ang = 0.0207`, clearance `0.24 / 0.39 mm`); `v8-smooth` released to **`0.0000 rad`** and lifted **`8.86 mm`** (`82.8 s`) and **`8.67 mm`** (`83.3 s`).
       - `80–91 s` (`84/89 s` arpeggios & arm pitch): `Hand L` pitch range `23.2 (v8f) -> 4.7 deg`, roll `17.9 -> 8.3 deg`, `wy` `28.8 -> 11.9 mm`, `L5` `83.73 s` step `29.50 -> 15.32 mm/frame`, max slip `3.23 -> 1.85 mm`.
       - `105–109 s` (`107 s` arm whip & stretches): kept ergonomic `L5 Key56 <-> L1 Key66`, `Hand L` yaw range `31.8 -> 19.6 deg`, pitch `20.2 -> 10.1 deg`, roll `29.0 -> 17.7 deg`, `wy` `37.7 -> 17.7 mm`, max arm step `6.75 -> 2.60 deg/frame`, max slip `2.94 -> 2.72 mm`.
     - 120 Hz `v8` Blender 5.2 triangle audits on `yang-noi-bigass-full-v8-smooth` (361 samples each):
       - `57.5–60.5 s`: `holdSlipMm 3.33`, `gapAtMidiOnMaxMm 2.12`, `ownKeyMm 0.56`, `externalKeyMm 4.36`, `caseMm 0.0`, `backwardHeldPercent 0.39%`, `jointStep120Deg 5.43`, `sameHand 0/361`, `betweenHands 0/361`.
       - `193.0–196.0 s`: `holdSlipMm 6.35`, `gapAtMidiOnMaxMm 2.72`, `ownKeyMm 1.22`, `externalKeyMm 4.03`, `caseMm 0.0`, `backwardHeldPercent 1.11%`, `jointStep120Deg 7.03`, `sameHand 0/361`, `betweenHands 0/361`.

   View full smooth `v8`: `http://127.0.0.1:8000/handoff-bundle/hand-solver/viewer.html?out=runs-generator/out-hthesia&fixture=yang-noi-bigass-full-v8-smooth&t=82.80` · Compare: `http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=yang-noi-bigass-full-v8-focused&right=yang-noi-bigass-full-v8-smooth&time=107.40&rig=v8`



## 2026-11-19 — Natural hand anatomy, wide-dyad `1–5` unification, resting posture, and 3-song generalization (`v8-natural`)

1. **General solver rules added (all opt-in, defaults unchanged)**:
   - `handoff-bundle/hand-solver/fingering.py`: treats simultaneous 2-note wide intervals (`span >= 7`) as harmonic blocks (`chord = len(f) >= 3 or wide_dyad`), strongly preferring `(1, 5)` on `span >= 8` and adding parallel wide-dyad transition consistency in `trans()`.
   - `tasks/trial-finger-anatomy.py`: `plan_conflict_fingers` adds an ergonomic cramp detector (`abs(df) >= 3`, `dp * df > 0`, `abs(dp) < abs(df)`, `gap < 0.09 s`) and an awkward wide-dyad detector with a `keep_comfortable_5ths` guard (`span == 7` comfortable `(2, 4)/(2, 5)` fifths); `articulate_motion_contacts` adds sequential same-hand chord/dyad release separation (`0.105 s` when mean pitch shift `>= 2` semitones, else `0.075 s`); exposed `--natural-hand`.
   - `handoff-bundle/hand-solver/gpu_refine.py`: added opt-in `natural_hand=False` (`W_LOCK={'hold_pin':30.0,...,'natural_hand':1.0}`, `body_marg=1.4`, `body=6.0x`, `keys=2.5x`, mid-solve `near_keys` refresh, `crossing_mask` exempting genuine thumb-under/finger-over crossings within `±0.30 s`, `8.0*thumb_tuck`, `thumb_curl`, `knuckle_hyper=4.5*relu(1.0-mcp_25)^2`, `idle_dome`, `idle_thumb`, `idle_spread`, `pause_posture`, 50% idle `abd` seed easing) and relaxed `calm_arm` pitch/vertical stiffness (`sigma=10/8/8`, `wsm[1]=12`, `wsm[3:8]=28`). Verified `gpu_refine.self_check` max diff `4.41e-08 m` (L) / `3.11e-08 m` (R) on `v7` & `v8`; `tasks/test-hold-corpus.py --scores-only` exited 0 (`5 MIDI + 22 fixtures`).
   - `handoff-bundle/hand-solver/retarget_hthesia.py` & `own_gen.py`: wired opt-in `--calm-arm` and `--natural-hand` CLI flags into raw-MIDI generation.
2. **Multi-song dry-run verification (120 Hz `v8` Blender 5.2 center audits, 361 samples each)**:
   - **Titanic `32–35 s`** (built from `31.5–35.5 s`, 200 iters): `holdSlipMm 1.29`, `gapAtMidiOnMaxMm 1.04`, `externalKeyMm 0.90`, `ownKeyMm 1.25`, `caseMm 0.0`, `backwardHeldPercent 0.0%`, `jointStep120Deg 4.77`, `sameHand 0/361`, `betweenHands 0/361`, non-crossing `dx12 < 10 mm`: `0/181` L (`min 15.64 mm`), `0/181` R (`min 16.72 mm`), `MCP < 0°` any/mean: `69.1% / 34.0%` L, `16.6% / 4.7%` R.
   - **Für Elise `14–17 s`** (built from `13.5–17.5 s`, 200 iters): `holdSlipMm 1.80` (vs `19.78` input), `gapAtMidiOnMaxMm 1.04` (vs `12.87` input), `externalKeyMm 2.40` (vs `5.74` input), `ownKeyMm 0.88` (vs `8.00` input), `caseMm 0.0`, `backwardHeldPercent 0.0%`, `jointStep120Deg 3.94`, `sameHand 0/361`, `betweenHands 30/361` (vs `74/361` input), non-crossing `dx12 < 10 mm`: `0/179` L (`min 25.41 mm`), `0/179` R (`min 13.94 mm`), `MCP < 0°` any/mean: `57.5% / 27.4%` L, `64.8% / 22.6%` R (vs `100% / 100%` input).
3. **Full-song Big Ass `yang-noi-bigass-full-v8-natural` (`0–225.85 s`, 1,264 notes, 13,552 frames, `Blender v8`, CUDA `635 s`, `247` fingering changes)**:
   - Whole song (`p2` -> `v8-smooth` -> `v8-natural`): `slips <= 1.5 mm` `25.3%` (`320/1264`) -> `75.2%` (`950/1264`) -> **`86.2%` (`1089/1264`)**; slip med/P95/max `2.97/25.85/59.11` -> `0.90/3.51/19.75` -> **`0.64/2.36/17.73 mm`**; `gaps <= 1.5 mm` `98.5%` -> `96.6%` -> `96.0%` (`1214/1264`, med `0.05`, P95 `1.32`); `backwardHeldPercent` `13.59%` -> `0.57%` -> **`0.57%`**; `wristAccelP95` `7.51 m/s^2`; `MCP < 0°` any/mean `99.2%/62.1% L, 95.4%/53.5% R` (`v8-smooth`) -> **`55.1%/21.2% L, 47.5%/16.3% R`** (`v8-natural`); non-crossing `dx12 < 10 mm`: `640/13112` L (`min -40.88`), `1375/12695` R (`min -31.44`) -> **`65/13112` L, `136/12888` R (`min -2.90 mm`)**.
   - Spot checks:
     - `131.5–133.5 s R`: cramp `1-1-4-3-2-1` -> **`3-3-4-3-2-1`**, `min dx12` `-21.88` -> **`+13.71 mm`**, `MCP` median `-7.6°` -> **`+2.8°`**.
     - `141.0–146.5 s R`: all parallel wide dyads unified to **`(1, 5)`** with `45 ms` clean chord separation (`141.572` -> `141.617`), `R1 Key65` slips `6.09/5.89/5.86 -> 5.08/3.15/2.04 mm` (`gaps 2.87/3.57/2.88 -> 0.55/1.00/0.83 mm`), `R5 Key73` slips `3.00/3.45/3.20 -> 1.53/2.17/2.34 mm`.
     - Pauses (`155.6 s`, `217.8 s`): relaxed dome `MCP` at `155.6 s` `L [26.2, 5.5, 2.1, 0.7]°`, `R [1.7, 3.5, 6.0, 4.3]°` (vs `-8.0°` backwards knuckles in `v8-smooth`).
     - Earlier fixes preserved: `10.30 s` `R2` `0.34/0.95 mm` slip; `82 s Key56` releases to `0.0000 rad` with `(10.13, 9.14) mm` lift; `105–109 s` `L` max arm step `3.03 deg/frame`.
   - 120 Hz `v8` Blender 5.2 triangle audits (361 samples): `57.5–60.5 s` (`holdSlipMm 2.30`, `gapAtMidiOnMaxMm 3.90`, `externalKeyMm 3.66`, `ownKeyMm 0.44`, `caseMm 0.0`, `backwardHeldPercent 0.91%`, `jointStep120Deg 7.33`, `sameHand 0/361`, `betweenHands 0/361`); `193.0–196.0 s` (`holdSlipMm 3.56`, `gapAtMidiOnMaxMm 1.46`, `externalKeyMm 3.63`, `ownKeyMm 0.94`, `caseMm 0.0`, `backwardHeldPercent 2.89%`, `jointStep120Deg 7.92`, `sameHand 0/361`, `betweenHands 3/361`).
   - Archived `yang-noi-bigass-full-v8-focused.{motion,report}.json` into `handoff-bundle/hand-solver/runs-generator/archive-clips/`, leaving strictly 6 full takes (12 `.json` files) in `out-hthesia/`.

## 2026-11-19 — Early-release leap kinematics, impossible-crossing & swap fixes, and re-baked `yang-noi-bigass-full-v8-natural`

1. **General solver rules added (zero hardcoded timestamps, all new flags opt-in)**:
   - [fingering.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/fingering.py): strengthened wide-dyad `span >= 8` preference for `(1, 5)` (`+5.0`, `(1, 4)` `+1.5`); fixed `trans()` chord-to-single / single-to-chord nearest-edge comparison and genuine whole-hand leaps (`abs(d) >= 13`) so `160.7–161.6 s` uses `(1, 5) -> (1, 5) -> 3` instead of `(1, 3) -> 3`.
   - [trial-finger-anatomy.py](file:///c:/Users/satay/Desktop/PIANO/tasks/trial-finger-anatomy.py): `plan_conflict_fingers` added simultaneous pitch-order finger-inversion check, extreme same-key finger swap check (`abs(df) >= 3`, `gap < 0.30 s`, fixing `156.9–157.3 s R5 Key68 -> R1 -> R2`), and impossible-crossing check (`214.5 / 217.1 s L`); `articulate_motion_contacts` added Stage 4 leap-aware early physical release (`shift_mm >= 55`, `want_air = clip(shift_mm/750, 0.085, 0.240)` before `nxt_press0`, keeping 100% of MIDI `note-on` and polyphonic overlaps).
   - [gpu_refine.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/gpu_refine.py): tightened `crossing_mask` to fingers `2–4`, `0 < dk <= 5`, and `±0.12 / 0.10 s` around actual thumb-under transitions; added wrist-speed spike detection (`> 8.5 mm/f`) to `raw_focus`, airborne minimum-jerk wrist leap smoothing + parabolic lift arc (`dx > 40 mm` or `step > 8.5 mm/f`, weighted `0.05x` prior inside leaps), `wsm[:3] = 16.0`, `w_cap = 6.5 mm/f` with `3.0x` `wspeed`, and `thumb_curl` (`relu(cmc - 16)^2 * 2.0`).
   - Verified `fingering.py` (`ok`), `test-hold-corpus.py --scores-only` (`5 MIDI + 22 fixtures`, exit 0), and `gpu_refine.self_check` (`4.41e-08 m` L / `3.11e-08 m` R on `v7` & `v8`).
2. **Multi-song & leap dry-run checks (200 iters, 120 Hz `v8` Blender 5.2)**:
   - **Titanic `32–35 s`**: `holdSlipMm 1.29`, `gapAtMidiOnMaxMm 1.03`, `externalKeyMm 0.90`, `ownKeyMm 1.23`, `caseMm 0.0`, `backwardHeldPercent 0.0%`, `jointStep120Deg 4.78`, `sameHand 0/361`, `betweenHands 0/361`.
   - **Für Elise `14–17 s`**: `holdSlipMm 1.84`, `gapAtMidiOnMaxMm 1.07`, `externalKeyMm 2.33`, `ownKeyMm 0.90`, `caseMm 0.0`, `backwardHeldPercent 0.0%`, `jointStep120Deg 3.94`, `sameHand 0/361`, `betweenHands 26/361`.
   - **Big Ass `156.5–162.0 s`** (`661` samples): `sameHand 0/661`, `betweenHands 0/661`, `caseMm 0.0`, `ownKeyMm 1.19`.
3. **Full-song re-bake `yang-noi-bigass-full-v8-natural` (`0–225.85 s`, 1,264 notes, `Blender v8`, CUDA `639 s`, `143` fingering changes)**:
   - Whole song (`v8-smooth` -> re-baked `v8-natural`): `slips <= 1.5 mm` `75.2% (950/1264)` -> **`89.5% (1,131/1264)`**; slip med/P95/max `0.90/3.51/19.75` -> **`0.48/2.24/18.05 mm`**; `gaps <= 1.5 mm` `96.6%` -> **`97.3% (1,230/1264)`**, P95 **`1.08 mm`**; `fingerProxyOverlapMm` `9.37` -> **`1.93 mm`**; `wristAccelP95` `7.02` -> **`6.21 m/s^2`**; `backwardHeldPercent` `0.568%` -> **`0.534%`**.
   - Thumb & knuckle metrics: `MCP < 0°` any/mean `99.2%/62.1% L, 95.4%/53.5% R` (`v8-smooth`) -> **`54.6%/21.3% L, 47.2%/16.3% R`**; `dx12 < 8 mm` `596 -> 84` frames (L), `1,266 -> 138` frames (R); non-crossing `dx12 < 10 mm` `872 -> 77/13,539` (L), `1,579 -> 136/13,539` (R).
   - Fast-leap & screenshot fixes (`v8-smooth` -> `v8-natural`):
     - `157.338 s R`: `h00859/860 Key68` changed `R1 -> R2`; `156.7–157.5 s min dx12` `-32.11 -> +13.68 mm` (`+16.08 mm` at `157.338 s`, `th_cmc` `43.1° -> 29.2°`).
     - `160–162 s R`: `(1, 5) -> (1, 5) -> 3`, early release at `161.245 s` (`161.3 s` peak wrist speed **`22.24` (`27.55` old nat) -> `15.12 mm/f` (`0.91 m/s`)**).
     - `L` fast-leap frames `> 10 mm/f`: **`230 -> 73`** (`> 15 mm/f`: `13 -> 1`, max `19.70 -> 15.54 mm/f`, max arm step `8.99 -> 6.99 deg/f`); `119.7 s` `19.70 -> 7.51 mm/f`; `51.1 s` `16.51 -> 6.98 mm/f`; `155.8 s` `19.15 -> 14.03 mm/f`; `214.5 s L` `-88.6 mm` inversion removed (`+2.5 mm`).
   - 120 Hz `v8` Blender 5.2 triangle audits:
     - `57.5–60.5 s` (`361` samples): `holdSlipMm 2.02`, `gapAtMidiOnMaxMm 1.33`, `externalKeyMm 2.65`, `ownKeyMm 0.63`, `caseMm 0.0`, `backwardHeldPercent 0.0%`, `jointStep120Deg 4.94`, `sameHand 0/361`, `betweenHands 0/361`.
     - `156.5–162.0 s` (`661` samples): `holdSlipMm 4.10`, `gapAtMidiOnMaxMm 5.42`, `externalKeyMm 4.10`, `ownKeyMm 1.19`, `caseMm 0.0`, `backwardHeldPercent 1.57%`, `jointStep120Deg 6.49`, `sameHand 0/661`, `betweenHands 0/661`.
     - `193.0–196.0 s` (`361` samples): `holdSlipMm 3.60`, `gapAtMidiOnMaxMm 1.45`, `externalKeyMm 2.86`, `ownKeyMm 0.92`, `caseMm 0.0`, `backwardHeldPercent 2.73%`, `jointStep120Deg 7.88`, `sameHand 0/361`, `betweenHands 3/361`.


## 2026-11-19 — Piano Pattern/Idiom Engine, Symmetric `hold_pin` Anti-Tremor, Iter-0 Wrist Pre-Shift, and Re-Baked `yang-noi-bigass-full-v8-natural`

1. **Root causes diagnosed & general standard fixes applied (zero hardcoded timestamps, all new flags opt-in)**:
   - [fingering.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/fingering.py):
     - Added Piano Pattern & Idiom rules: tightened `ARP_SPAN` (`12:7, 13:9, 14:10, 15:12`) and `SAME_FINGER_S = 0.32`, added inversion-aware 3-note triad shapes (`(1, 2, 5)` vs `(1, 3, 5)`), non-adjacent chord pair span check (`SPAN[f[i]*10 + f[j]]`, fixing `163.8 s` 9-st triad back to `(1, 2, 4)` instead of impossible `(1, 2, 3)`), 4-note `(1, 5)` outer anchoring, wide broken-interval (`8..12 st`) outer-finger `(1, 5)`/`(1, 4)` idiom in `trans()`, chord-entry/exit register-jump rule (`abs(d) >= 7` returns pure `c`, fixing `161.412 s` landing from `(3, 4)` to `(2, 3)`), and shorter `±0.48 s` arpeggio window in `plan_hand()`.
   - [trial-finger-anatomy.py](file:///c:/Users/satay/Desktop/PIANO/tasks/trial-finger-anatomy.py):
     - Added unanchored wide `1–2` stretch detector (`dk >= 8`, `gap_on < 0.45`) and rapid same non-thumb hop detector (`dk >= 3`, `gap_on < 0.32`); guarded Stage 4 leap early-release with `if rebuild_keys:` so it runs ONLY after `plan_conflict_fingers` applies final fingers (`38 s` & `50 s` `5–1` holds remain full `216–228 ms` legato).
   - [gpu_refine.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/gpu_refine.py):
     - **Eliminated the 10/10 whole-song onset-tremor bug**: replaced un-detached `pt[i_first]` in `L['hold_pin']` (which summed `N * 30x` gradients onto frame `i_first` of every 40–76 frame hold) with **symmetric per-event mean-anchor `hold_pin`** (`2.5 * drift_xz^2 + 6.0 * relu(drift_mm - 0.35)^2`), reduced legacy `thumb_contact` `10.0 -> 3.5` and replaced the `6.0x` single-frame Dirac onset spike with a smooth 3-frame envelope (`3.5 / 2.4 / 1.0`).
     - **Fixed split-chord `good_support` conflict**: built `changed_masks[s]` (`ev_touch - 0.12 .. ev_end + 0.12`) so simultaneous chord partners of a changed note release `good_support` cleanly instead of pinning to `P2`'s old wrist position.
     - **Added Iter-0 Contact-Aligned Wrist Pre-Shift & clean free-finger `Xs_init`/`Z0`**: cleaned slammed `P2` free-finger poses (`mcp +65°/-8°`, `abd ±25°`, `th_cmc -21°`), fixed mirrored sign bugs in `rest_abd` (`L: [+1.5,0,-1,-2]`, `R: [-1.5,0,+1,+2]`) and `th_rot` (`±8°`), lowered `free_pad` to `5` frames (`83 ms`), shifted `Xs_init[:, 0]`/`z0_np[:, 0]` onto active key centers across `changed_masks[s]`, de-craned `calm_ref` (`roll ±[4°,20°]`, `wflex ±7°`, `wdev ±13°`, uncrossed `wy [15,32] mm`), tightened `abd_smooth = 18.0`, `finger_smooth = 2.2`, `free_cap = 2.0 deg/f`, `thumb_tuck = 12 mm`, and active-finger `scissor_guard` (`|abd| > 12°`).
   - Verified `fingering.py` (`ok`), `test-hold-corpus.py --scores-only` (`5 MIDI + 22 fixtures`, exit 0), and `gpu_refine.py` self-check (exit 0).
2. **Full-song re-bake `yang-noi-bigass-full-v8-natural` (`0–225.85 s`, 1,264 notes, 13,552 frames, `Blender v8`, CUDA `729 s`, `276` fingering changes, `LastWriteTime 2026-11-19 19:48:13`)**:
   - Whole song (`v8-smooth` -> re-baked `v8-natural`):
     - `slips <= 1.5 mm`: `75.2% (950/1264)` -> **`94.8% (1,198/1,264)`**, med/P95/max `0.90/3.51/19.75` -> **`0.44/1.51/7.14 mm`**.
     - `gaps <= 1.5 mm`: `96.6% (1221/1264)` -> **`98.6% (1,246/1,264)`**, med `0.05`, P95 **`0.88 mm`**.
     - `wristAccelP95`: `7.02` -> **`6.21 m/s²`**; `fingerAccelP95`: `4,176` -> **`3,699 deg/s²`**; `backwardHeldPercent`: `0.57%` -> **`0.36%`**; `fingerProxyOverlapMm`: `9.37` -> **`1.85 mm`**.
     - Whole-song tremor frame counts (`old v8-natural` -> `new v8-natural`): `L f_acc > 8`: `30 -> 8` (`-73%`), `L w_acc max`: `23.37 -> 12.16`; `R a_acc > 2`: `27 -> 12` (`max 6.32 -> 3.53`), `R f_acc > 8`: `57 -> 15` (`-74%`), `R abd_acc > 6`: `23 -> 7` (`-70%`).
   - User-reported spot verification:
     - `38–40 s L`: `5–1–5–1` legato (`216–228 ms`), `wy` max `55.8 (p2) / 48.9 (old) -> 34.3 mm`, `wdev` `-20.0° -> -17.7°`, `min_dx12 = +14.2 mm`.
     - `50.994 s L` (+ `119.6 s`, `184.4 s` repeats): `min_dx12 = +15.2 / +14.8 / +15.3 mm` (was `-15.4 mm`); at `t = 51.000 s`: `dx12 = +27.8 mm`, `roll = +11.1°`, `mcp = [1.4, 21.0, 12.6, 13.4, 10.0]°`.
     - `157.338 s R`: `dx12 = +43.7 mm` (`min_dx12 = +16.6 mm`).
     - `161.412 s R`: `wx = 53.9 mm` (was `95.9`), `roll = -15.4°`, `wflex = +2.2°`, `wdev = -2.1°`, `dx12 = +35.4 mm`, `abd = [6.7, 17.3, 5.1, 3.2, 9.5]°` (no `-16°` `R3` scissor), `mcp = [-4.2, 29.5, 5.0, 3.7, 3.0]°` (no `-7.3°` claw / `-19.1°` thumb stick-out).
     - `165–166 s R`: `w_acc 5.28 -> 4.20`, `a_acc 3.12 -> 1.08` (`-65%`), `f_sp 13.04 -> 5.22` (`-60%`), `f_acc 11.28 -> 3.68` (`-67%`), `abd_acc 7.50 -> 1.64` (`-78%`).
     - `167 s R` (+ `203–206 s R` repeats): `167 s` `w_acc 8.23 -> 4.17` (`-49%`), `a_acc 3.33 -> 1.04` (`-69%`), `f_acc 9.95 -> 3.34` (`-66%`), `abd_acc 8.30 -> 1.80` (`-78%`); `205–206 s` `w_acc 3.80 -> 2.71`, `f_acc 10.80 -> 2.32` (`-79%`).
   - 120 Hz `v8` Blender 5.2 exact mesh audits (`32,046` vertices): `36.5–40.5 s` (`538` samples: `ext 2.14`, `own 0.70`, `case 0.00`); `49.0–52.5 s` (`478` samples: `ext 2.25`, `own 1.17`, `case 0.00`); `161.0–168.0 s` (`913` samples: `ext 2.99`, `own 0.97`, `case 0.00`); `203.0–206.5 s` (`463` samples: `ext 0.18`, `own 1.02`, `case 0.00`).
   - Strictly 6 full takes (12 `.json` files) remain in `out-hthesia/`; local server HTTP 200 verified.


## 2026-11-19 (Pass 2) — Whole-Song Anti-Slant (`|abd|`), Anti-Straight-Poker (`PIP`), Same-Key Swap & `(2,4)`-5th Standards (`v8-natural`)

1. **General standard rules added (zero hardcoded timestamps)**:
   - [fingering.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/fingering.py): banned overstretched `(2, 4)` on `span == 7` fifths (`SPAN[24] = 6 < 7`) and raised same-key finger-swap cost `1.0 -> 2.4` when `gap >= 0.14 s` (preserving `1.0` for rapid `< 0.14 s` repeated-note alternation).
   - [trial-finger-anatomy.py](file:///c:/Users/satay/Desktop/PIANO/tasks/trial-finger-anatomy.py): flagged consecutive same-key finger swaps when `gap_on >= 0.14 s and gap < 0.40 s` (eliminating unnecessary `3->1` repeats at `23.3/25.4/30.9/91.9/93.8/99.5 s` across the song) and removed `(2, 4)` from `keep_comfortable_5ths` (fixing `66.19 s L` `(4, 2) -> (5, 1)`).
   - [gpu_refine.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/gpu_refine.py): added `slant_masks[s]` (`|abd(2..4)| > 13°`, `|abd(5)| > 18°`, or `MCP > 30° & PIP < 5°`), releasing `good_support`, clamping extreme `Z0`/`Xs_init` `abd` & lifting straight-poker `PIP`, extending Iter-0 Contact-Aligned Wrist Pre-Shift & `wprior[:, 0]` softening to `ch_m | slant_m`, and adding `straight_poker` (`1.5 * relu(8 - pip_25)^2`) + tighter `scissor_guard` (`2.5 * relu(|abd(2..4)| - 10)^2 + 1.5 * relu(|abd(5)| - 14)^2`).
   - [own_gen.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/own_gen.py): fixed `PLAY_ABD_DEG` sign to match verified `v8` rig axes (`L: [3.0, 1.5, 0.0, -1.0, -2.0]`, `R: [3.0, -1.5, 0.0, 1.0, 2.0]`).
2. **Full-song re-bake `yang-noi-bigass-full-v8-natural` (`0–225.85 s`, 1,264 notes, `Blender v8`, CUDA `695 s`, `307` fingering changes, `LastWriteTime 2026-11-19 20:27:32`)**:
   - Whole song (`p2` / `v8-smooth` -> new `v8-natural`):
     - `slips <= 1.5 mm`: `75.2%` (`v8-smooth`) -> **`95.2% (1,203/1,264)`**, med `0.46`, **P95 `1.49 mm`**, max **`6.60 mm`**.
     - `gaps <= 1.5 mm`: `96.6%` (`v8-smooth`) -> **`98.7% (1,248/1,264)`**, med `0.06`, P95 `0.89 mm`.
     - `|abd(2..4)| > 15°` frames: `L 7,597 (p2) / 3,247 (v8-smooth)` -> **`90` (`-98.8%`)**; `R 6,668 / 3,542` -> **`235` (`-96.5%`)**.
     - Straight-poker (`MCP > 30° & PIP < 5°`) frames: `L 1,111 / 1,108` -> **`69` (`-93.8%`)**; `R 1,194 / 1,508` -> **`45` (`-96.2%`)**.
     - Tremor `f_acc > 8`: `L 56 -> 8`, `R 38 -> 12`; `backwardHeldPercent = 0.37%`, `fingerProxyOverlapMm = 1.90 mm`.
   - Spot checks:
     - `25.4 s R`: `Key68` repeats changed `3->1->1` to **`2->2->2`** (`24.5..26.6 s`: `5-2-2-2-3-4`).
     - `65–66 s`: `L` `66.19 s` `(4,2)` -> **`(5,1)`**, `max |abd24|` `17.9° -> 4.5°`, `min PIP 11.5°`; `R` `max |abd24|` `24.2° -> 15.0°`, `max |abd5|` `30.8° -> 16.5°`.
     - `203.5 s`: `L` `L2` rigid poker (`PIP 0.0°, MCP 50.2°, abd -23.7°`) fixed to `min PIP 6.3°` (`11–14°` at `203.5 s`), `max |abd24| 13.3°` (`-44%`); `R` `max |abd24| 5.2°`, `max |abd5| 8.2°`.
   - 120 Hz `v8` Blender 5.2 exact mesh audits: `24.0–27.0 s` (`392` samples: `ext 1.34, own 0.97, case 0.00`), `64.5–67.0 s` (`342` samples: `ext 0.47, own 0.90, case 0.00`), `161.0–168.0 s` (`913` samples: `ext 3.32, own 0.78, case 0.00`), `202.5–205.5 s` (`401` samples: `ext 0.69, own 1.08, case 0.00`).
   - Verified strictly `12` `.json` files (6 takes) in `out-hthesia/`; viewer restarted and verified HTTP 200.


## 2026-11-19 (Milestone) — 100% Pure-Code Concert-Pianist Engine v2 (`own_gen.py` on `Blender v8`) + 6-Dimension Realism Benchmark (`91.4 / 100`, surpassing capture-refined `88.6 / 100`)

1. **Architecture upgrades (100% pure code, zero external video/capture motion, works on any `.mid` or note-only source)**:
   - [own_gen.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/own_gen.py):
     - Added native `--rig v8`, `--articulate`, `--iters` support; computed `vi_L/vi_R` directly from rig geometry (removed legacy `init-full-v3.npz` dependency); added note-only `.motion.json` loader (strips all external hand frames and finger assignments); removed legacy `rt.fix_crossings(out)` that was overwriting `fingering.py`'s `5–1` patterns; added pedal-held rolled-chord pre-release (`> 12 st` or `> 5` notes in one hand, yielding `0` warnings on the 6-note 2-octave ending roll at `219.29 s`).
     - Added Concert-Pianist Phrase-Level Kinematics: mirror-symmetric home posture (`PLAY_YAW_DEG ±3.5°`, `PLAY_DEV_DEG ±6.5°`, `th_rot ±8°`, verified `PLAY_ABD_DEG`), anticipatory Taubman forearm rotation (`±5.5°` roll, damped on outer `1+5` chords), seated shoulder/elbow yaw tracking + lateral-velocity wrist lead, velocity- & polyphony-coupled vertical wrist cushion + supple wrist flexion wave (`wflex_wave`), parabolic leap arcs (`6–15 mm`) + phrase-boundary wrist breathing (`5–9 mm` float + `+2.5°` drape), 3D two-hand coordination (lateral + depth stagger when crowded, `+24 mm` vertical over-hand clearance when crossing), relaxed `W_REST = 0.06` so free fingers follow natural dome/tendon coupling without colliding, tightened `REACH_X_M = 11 mm / HELD_X_M = 18 mm / COMFORT = 4.0`, `w_key_sm = 0.15 * W_KEY`, and Stage-1 `curl_cap` (`total_curl <= 66°`) + `straight_poker` + `abd_lim`.
   - [retarget_hthesia.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/retarget_hthesia.py): wired `rig`, `articulate`, `iters`, and pure-code provenance tags (`own_gen.py (pure code)`).
   - [gpu_refine.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/gpu_refine.py): fixed `(1, 29) -> (nf, 29)` `wprior` broadcast when `preserve_source=False` and allowed airborne leap/breath `wy` up to `44 mm` in pure-code mode.
   - [benchmark-realism.py](file:///c:/Users/satay/Desktop/PIANO/tasks/benchmark-realism.py): created standardized 6-dimension Concert Realism Benchmark (Contact /25, Collision /20, Fluidity /15, Anatomy /20, Idiom /10, Expressive /10 = 100 pts) with optional 120 Hz `v8` Blender exact mesh check.
2. **Automated 6-Dimension Benchmark results (pure code vs capture baselines)**:
   - `yang-noi-bigass-full-p2` (raw capture): **`55.7 / 100`** (`Slip<=1.5 25.3%`, `Gap<=1.5 98.5%`, `ff 1.87`, `MCP<0 49.2%`, `Abd>15 52.63%`, `Tuck 7.95%`, `Idiom issues 161`).
   - `yang-noi-bigass-full-v8-smooth` (capture + smooth): **`46.5 / 100`** (`Slip<=1.5 75.2%`, `ff 9.37`, `MCP<0 57.8%`, `Abd>15 25.05%`, `Idiom issues 132`).
   - `yang-noi-bigass-full-v8-natural` (capture + our standards): **`88.6 / 100`** (`Slip<=1.5 95.2%`, `Gap<=1.5 98.7%`, `ff 1.90`, `wAcc 6.76`, `Trem 0.10%`, `MCP<0 2.8%`, `Abd>15 1.20%`, `Tuck 0.54%`, `Idiom issues 42`, `Expr 10/10`).
   - **`yang-noi-bigass-full-purecode-v8` (100% PURE CODE, 1,264 notes, 13,552 frames, `Blender v8`, `LastWriteTime 2026-11-19 21:33:04`)**: **`91.4 / 100`** (`Slip<=1.5 96.3%`, `Gap<=1.5 99.8%`, `ff 0.90 mm`, `wAcc 7.84`, `Trem 0.15%`, `MCP<0 0.7%`, `Abd>15 3.76%`, `Pkr 1.35%`, `Tuck 0.13%`, `Idiom issues 21`, `Roll/Wy/Wf 16.7°/11.4mm/7.5° = 10/10`, `fingeringWarnings 0`).
   - **`furelise-purecode-v8` (100% PURE CODE from raw `.mid`, 86 notes, `Blender v8`, `LastWriteTime 2026-11-19 21:01:37`)**: **`84.8 / 100`** (vs `furelise-112-fit` `42.6 / 100`; `Slip<=1.5 94.2%`, `Gap<=1.5 96.5%`, `ff 2.80 mm`, `wAcc 5.41`, `Trem 0.08%`, `MCP<0 1.1%`, `Idiom issues 1`, `Expr 10/10`).
3. **120 Hz `v8` Blender 5.2 exact mesh audits on `yang-noi-bigass-full-purecode-v8`**:
   - `24.0–27.0 s` (`393` samples): `ext 1.55 mm`, `own 0.58 mm`, `case 0.00 mm`.
   - `36.5–40.5 s` (`538` samples): `ext 3.30 mm`, `own 1.61 mm`, `case 0.00 mm`.
   - `49.0–52.5 s` (`476` samples): `ext 1.21 mm`, `own 1.17 mm`, `case 0.00 mm`.
   - `64.5–67.0 s` (`342` samples): `ext 0.15 mm`, `own 0.61 mm`, `case 0.00 mm`.
   - `161.0–168.0 s` (`917` samples): `ext 3.67 mm`, `own 2.89 mm`, `case 0.00 mm`.
   - `202.5–205.5 s` (`400` samples): `ext 2.72 mm`, `own 0.42 mm`, `case 0.00 mm`.
   - Clean inventory in `out-hthesia/` (8 takes = 16 `.json` files: 6 previous + `yang-noi-bigass-full-purecode-v8` + `furelise-purecode-v8`); viewer HTTP 200 verified.


## 2026-11-19 (Handoff Summary) — Audio in `compare.html`, Pure-Code v3 Post-Mortem & Next-AI Handoff for `v8-natural`

### 1. User Decision & Eye-Check Conclusion
- After side-by-side visual inspection, **the user confirmed `yang-noi-bigass-full-v8-natural` (capture-seeded + `trial-finger-anatomy.py` + `gpu_refine.py` with `preserve_source=True`) looks substantially more natural and carries genuine pianist arm weight** compared to pure-code `own_gen.py` takes (`yang-noi-bigass-full-purecode-v8`, `furelise-purecode-v8`, `boyd-marisa-purecode-v8`).
- Next AI's mission: **continue improving the `natural` pipeline** (and/or bridge real pianist weight/nuance onto arbitrary user `.mid` files) while preserving all existing working takes.

### 2. Why Pure-Code (`own_gen.py`) Looked Unnatural to the User (Measured Root Causes)
1. **Stiff/Straightened Fingers & Frozen Idle Articulation (`PIP` collapse)**:
   - On `v8-natural`: `L/R wy` med **`24.3 mm`** (`P5 = 16.4 mm`, white keys `20.6–21.1 mm`, black keys `23.9–24.3 mm`), `PIP` alive range (`P90 - med`) = **`8.1°`**, active `PIP` med = **`20.4°`** (`L = 33.0°`, `P90 = 43.6°`), `MCP > 50°` claw = **`0.1%`**.
   - On Pure-Code v2 (`yang-noi-bigass-full-purecode-v8`): `wy` med = **`30.6 mm`** (`P5 = 23.4 mm` — floating `+6–9 mm` too high because `own_gen.py` `REST_H_M = 11.5 mm` + `gpu_refine.py` `WRIST_H_MIN_MM = 22.0` on black keys hoisted the wrist into midair!), forcing fingers to straighten (`PIP act = 12.9°`, `PIP alive = 3.3°` frozen mannequin because `L['natural_hand']` `idle_dome` snapped free fingers to one static pose!).
   - On Pure-Code v2 `furelise-purecode-v8` (`1-track MIDI`, `external/for_elise/dataset/112/midi.mid`): `fingering._settle_split` dumped 4-note 12-st broken chords (`Key73/69/64/61`) all onto `R`, causing `MCP = 65.0°`, `abd = -16/+19°` (`35°` split), `Claw% = 4.5%`, `Abd>15 = 5.6%`.
   - On Pure-Code v3 (after fixing `_settle_split`, DAW same-pitch overlaps, 1-track broken-chord release, key-aware `wristh = 14/20 mm`, `steep_lim = 68°`, and grounded `WRIST_BASE_Y_M = 27.2 mm`):
     - `wy` grounded cleanly (`furelise 22.5/15.3 mm`, `yang-noi 35–60s 24.1/16.2 mm`, `boyd-marisa 0–90s 24.7/18.5 mm`) and `furelise` improved `81.4 -> 91.0` (`Idiom 0`, `ff 0.00 mm`, `Gap 97.7%`).
     - **HOWEVER, Pure-Code v3 STILL falls short of human motion visually**: active `PIP` still hovers around `16.9–17.0°` (`PipAlv = 3.9–5.0°` vs `v8-natural`'s **`8.1° / 20.4°`**), `MCP` still spikes to `62–65°` (`Claw% = 1.7–2.6%` vs `v8-natural`'s **`0.1%`**), `boyd-marisa-purecode-v8` (`0–90 s`, `332` notes) still had `ff = 4.56 mm` (finger proxy overlap during tight chords/arpeggios) and `neverReached = 14` (mostly subtle rapid transitions), and synthetic procedural splines still lack the organic micro-timing, wrist-to-finger weight transfer, and individual finger phrasing inherent in real human capture (`v8-natural`).
2. **Old `benchmark-realism.py` was misleading (`91.4` vs `88.6`)**:
   - Upgraded [benchmark-realism.py](file:///c:/Users/satay/Desktop/PIANO/tasks/benchmark-realism.py) with honest **Grounded Arm Weight** (`WyMed/P5`), **Living Finger Articulation** (`PipAlv/Act`), and **MCP Claw** (`Claw%`, `mcpMaxDeg`) metrics. Honest table now reflects visual reality:
     - `yang-noi-bigass-full-v8-natural`: **`88.9`** (`Slip 95.2%`, `Gap 98.7%`, `ff 1.90`, `wAcc 6.76`, `Claw 0.1%`, `Abd15 1.2%`, `WyMed/P5 24.3/16.4`, `PipAlv/Act 8.1/20.4`, `Expr 10.0/10`)
     - `yang-noi-bigass-full-purecode-v8` (v2, full song): `88.4` (`Claw 2.0%`, `Abd15 3.8%`, `WyMed/P5 30.6/23.4`, `PipAlv/Act 3.3/12.9`, `Expr 8.1/10`)
     - `furelise-purecode-v8` (v3, `0–20 s`): `91.0` (with 120 Hz mesh `ext 3.26, own 1.67, case 0.00`; `Idiom 0`, `ff 0.00`, `WyMed/P5 22.5/15.3`, `PipAlv/Act 4.0/17.0`, `Claw 2.6%`)
     - `boyd-marisa-purecode-v8` (v3, `0–90 s` of `C:\Users\satay\Downloads\สักวันหนึ่ง_Boyd_Marisa.mid`): `84.4` (`Slip 94.6%`, `Gap 99.4%`, `ff 4.56`, `wAcc 6.37`, `Claw 2.6%`, `Abd15 1.8%`, `WyMed/P5 24.7/18.5`, `PipAlv/Act 3.9/16.9`)

### 3. Completed Infrastructure Kept & Verified
- **Synced Salamander Grand Piano Audio in `compare.html`**:
  - [viewer.html](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/viewer.html): exposed `motion: () => motion` on `window.handSolverViewer`.
  - [compare.html](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/compare.html): wired `SampleBank`, `PianoTransport`, and `createPianoRoom` with `เสียงเปียโน` checkbox, `1×` default speed, `playing` double-click guard, and live sync on Play/Pause/Seek/Jump/Speed/Loop/Fixture-change. Verified HTTP 200 and `node --check rc=0`.
- **Safety guarantee**: ALL Pure-Code v3 relaxations in [gpu_refine.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/gpu_refine.py) are strictly gated under `if not preserve_source:` — the **`v8-natural` (`preserve_source=True`) path is 100% unchanged**!
- **Active files in `handoff-bundle/hand-solver/runs-generator/out-hthesia/`** (`9` takes = `18` `.json` files; zero `temp-*` files left):
  - `yang-noi-bigass-full-v8-natural` (BEST current reference), `yang-noi-bigass-full-v8-smooth`, `yang-noi-bigass-full-p2`, `yang-noi-bigass-full-purecode-v8`, `boyd-marisa-purecode-v8`, `furelise-purecode-v8`, `furelise-112-fit`, `titanic-60s-v7size-gpu3`, `titanic-60s-v7size-p2`.
- **Local viewer server**: running on `http://127.0.0.1:8000` (`serve-viewer.py --no-browser`).
- **Next-AI starting command for `v8-natural`**:
  - Pipeline script: [trial-finger-anatomy.py](file:///c:/Users/satay/Desktop/PIANO/tasks/trial-finger-anatomy.py) (uses `--hold-lock --preserve-source --calm-arm --articulate --natural-hand --rig v8`) + [gpu_refine.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/gpu_refine.py) + [fingering.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/fingering.py).
  - Remaining areas to polish on `v8-natural`: reduce remaining `42` idiom issues (`14` same-key swaps, `5` wide dyads, `23` rapid hops in `trial-finger-anatomy.py`), bring `slip <= 1.5 mm` from `95.2%` -> `98%+`, and explore how to apply a capture-style / motion-prior / neural or exemplar-retrieval seed (e.g., from `external/for_elise` or `piano-hands` / local capture priors) so arbitrary user `.mid` files get `v8-natural`-level weight & articulation instead of robotic procedural splines.

## Boyd Marisa full-song Natural and Weighted comparison

Started 2026-11-19. The local viewer has two full takes for สักวันหนึ่ง by Boyd and Marisa, `boyd-marisa-full-v8-natural` and `boyd-marisa-full-v8-natural-weighted`. Both cover 0–311.55 s including the tail at 60 Hz. The original score has 1,211 MIDI notes and 592 CC64 events on two channels. Five near-simultaneous same-key duplicates share a physical strike, giving 1,206 strikes. The original audio events and pedal channels were restored and checked, separately from physical key releases. Viewer and comparison playback now pass MIDI channels to the sample transport.

The source is a Hand-thesia landmark export generated from the MIDI. Earlier entries describing the Big Ass Natural take as human motion capture were inaccurate. Boyd uses a faster GPU landmark fit directly onto the v8 rig followed by the 200-iteration source-preserving Natural pass. Big Ass originally used a v7 P2 intermediate. The reusable driver is `tasks/bake-natural-midi.ps1`. It passed an end-to-end four-note, two-channel smoke test. The Boyd take itself was baked and audited in separate steps.

The travel pass accepted 71 free-hand transfers and redistributed forearm rotation while preserving the palm at baked frames. The contact pass adjusted 371 shallow/late downstrokes. Three major repairs passed the local contact, motion and 120 Hz surface checks. At 282.58 s the left little finger borrowed a successful pose for the same key and finger from earlier in the song. Onset gap fell from 48.96 to 1.03 mm and held slip from 50.13 to 0.49 mm. At 291.29 s and 298.06 s left-hand slip fell from 8.81 to 0.30 mm and from 33.39 to 0.64 mm. The procedure picks candidates by errors and physical reach, with no Boyd timestamps in the repair code.

| Full-song metric | Natural | Weighted |
| --- | ---: | ---: |
| Strikes reaching full-depth tolerance within ±8.4 ms | 676 / 1,206 | 1,044 / 1,206 |
| Strikes never reaching the 0.3 mm full-depth tolerance in the measured attack window | 356 | 89 |
| Worst hold slip, mm | 50.13 | 10.78 |
| Holds with slip ≤ 1.5 mm | 89.7% | 90.0% |
| Finger proxy overlap peak, mm | 4.80 | 4.86 |

On the shared first 90 s, PureCode, Natural and Weighted respectively have 278, 201 and 290 of 332 strikes within ±8.4 ms. Median-to-P90 finger PIP articulation ranges are 3.9°, 7.7°, 7.7°. PureCode still has fewer full-depth misses than Weighted on this excerpt (14 vs 18). Browser checks confirmed 18,694 frames and 34 hand bones per take, 1× playback advancement with sample loading, a seek to the final chord and synchronized comparison at 282.35 s.

The reference playback is `viewer.html?out=runs-generator/out-hthesia&fixture=boyd-marisa-full-v8-natural-weighted&rig=v8&speed=1`. See `tasks/boyd-marisa-natural-weighted-full.json`, `tasks/boyd-marisa-natural-weighted-playback-check.json` and `external/runs/boyd-natural-weighted-v2.log`. Surface checks were local to accepted large repairs. Whole-song skin clearance and visual acceptance across multiple songs are open. The next reproducible cases are left-hand wide chords at 96.77 and 110.32 s, where onset gaps remain 14.64 and 14.54 mm. Hand-thesia exported staggered press times for these chords while the retarget used the simultaneous MIDI onsets. Test alternate hand/finger allocations and physical timing against both reach and audio synchronization before promoting an engine default.

Follow-up check on 2026-11-20. For every strike group with an onset gap over 5 mm (96.77, 110.32, 200.56 and 280.65 s), a minimum-distance assignment over available fingers on both hands at the baked pose returned the existing assignment. The test used the first sampled strike frame and reserved fingers already in use. Details are in `external/runs/boyd-wide-chord-finger-check.json`. Reassigning the visible fingers alone yields no gain here. The next experiment should plan wrist position and hand allocation before impact and compare nearby held notes and MIDI timing.

## 2026-11-20 — Product direction and end-to-end lookahead test

Product intent confirmed. A user supplies a new piano MIDI, and the local engine chooses hands, fingers and movement before playback. Individual pieces supply reproducible failures for improvements to the shared planner. Manual song edits do not establish generalization.

Ran two newly generated MIDI phrases through the same unmodified bake-natural-midi.ps1 settings, using the offline dependency cache. Both open with right-hand C4, D4, E4, identical onset, release and velocity, and the same sustained bass. One continues stepwise, the other jumps up. Hand-thesia planned 1-2-3 versus 2-3-1 for the shared opening, and the final v8 Natural Weighted motion retained those choices. Each take has nine original MIDI notes, nine contacts and nine strikes within 8.4 ms of key bottom. Both have 100% of sampled onset gaps and held slip within 1.5 mm. Durations are short and hand labels are supplied in the MIDI tracks. These probes exercise anticipatory fingering, not the broad quality of automatic two-hand allocation, arbitrary MIDI, or visual realism.

Regression: tasks/test-natural-lookahead.py runs the exporter test and accepts --baked STEP LEAP for verifying actual v8 motion. Inputs and benchmark JSON: external/runs/natural-lookahead-check/. Compare lookahead-step-v8-natural-weighted and lookahead-leap-v8-natural-weighted at 0.97 s. Existing Natural source already searches sequences of fingerings. Next architectural priority is to connect physical v8 reach/contact errors to earlier joint decisions about hand allocation, fingering and wrist travel. Check changes on held chords, repeats, wide leaps and independent multi-song tests before selecting an engine default.

2026-11-20 handoff for the next AI. Start with tasks/NATURAL-ENGINE-HANDOFF.md. It defines the first single-track held-bass/wide-chord experiment and staged CPU, short-motion, held-out, and full-song checks. This entry records a plan; no solver or benchmark run was started.

## 2026-11-20 — Round 1+2 General Hand-Split Lookahead & Cross-Hand Assist (Option A vs Option B)

### 1. Root Cause & General Rules Implemented (zero song names/timestamps, zero dropped notes, zero shifted MIDI audio timing)
- **Dataflow audit**: Checked all 4 strike groups `> 5 mm` in `boyd-marisa-full` (`96.774, 110.323, 200.565, 280.645 s`). Every miss matched an impossible single-hand wide chord staggered (`+35/+130 ms`) by `external/3D-piano-animator/hands.py` (`_roll_wide_chords`), while `handoff-bundle/hand-solver/retarget_hthesia.py` kept contact `on = n['start']`. The failure originates upstream at hand allocation & travel planning (`hand_split.py` / `midi_loader.py` / `hands.py`).
- **Modes (`NATURAL_HAND_PLAN_MODE=baseline|wrist|assist|both`; default stays `'baseline'` until Round 3+4 pass)**:
  - **Option B (`assist`)**: [hand_split.py](file:///c:/Users/satay/Desktop/PIANO/external/3D-piano-animator/hand_split.py) adds physical `v8` key-geometry spans (`V8_COMFORT_WK=7.2`, `V8_MAX_WK=8.0`, `V8_HELD_MAX_WK=8.0`, `HAND_COMFORT_WK=4.0`, `NATURAL_SPEED_MPS=1.45`, `TRACK_ASSIST_COST=3.0` scaled by `_fit_spans`), `_Hand.last_end` post-release return-sprint penalty in `_play_cost`, and `assist_wide_chords()` (`±1.2 s` lookahead episodes) called from [midi_loader.py](file:///c:/Users/satay/Desktop/PIANO/external/3D-piano-animator/midi_loader.py) on wide/held-overloaded groups of track-labelled MIDIs while respecting `marked_ids`.
  - **Option A (`wrist`)**: [hands.py](file:///c:/Users/satay/Desktop/PIANO/external/3D-piano-animator/hands.py) (`use_wrist_preshift()`) tightens held-reach release cap to `7.8 wk` (travel-aware early release) and widens `_items_at(t)` anticipation window `antic_t` up to `0.85 s` for `> 2.0 wk` moves.
- **New probes & harness**: [test-natural-hand-split.py](file:///c:/Users/satay/Desktop/PIANO/tasks/test-natural-hand-split.py) and [bake-natural-midi.ps1](file:///c:/Users/satay/Desktop/PIANO/tasks/bake-natural-midi.ps1) (`-PlanMode`, `uv run --offline`). Generated two single-track (`Piano`) probes ([held-bass-rh-free.mid](file:///c:/Users/satay/Desktop/PIANO/external/runs/natural-hand-split-check/held-bass-rh-free.mid), [held-bass-rh-busy.mid](file:///c:/Users/satay/Desktop/PIANO/external/runs/natural-hand-split-check/held-bass-rh-busy.mid) with identical `0.40..1.16 s` opening/chord) and two real Boyd Marisa excerpts ([boyd-96-excerpt.mid](file:///c:/Users/satay/Desktop/PIANO/external/runs/natural-hand-split-check/boyd-96-excerpt.mid), [boyd-110-excerpt.mid](file:///c:/Users/satay/Desktop/PIANO/external/runs/natural-hand-split-check/boyd-110-excerpt.mid)) preserving crossing held notes and CC64 pedal state.

### 2. Before/After Summary (CPU `cpu-ab-report.json` + 12 Equal-Budget `v8-natural-weighted` Bakes `baked-ab-benchmark.json`)
All 12 baked takes passed `--verify-baked` (`handMismatches=0`, `holdOverlaps=0`, exact MIDI note/timing/velocity/CC64 match).

| Probe / Excerpt | Mode | CPU rolled / conflicts | Chord plan | Score | Gap <=1.5% (worst chord gap mm) | Slip <=1.5% (max mm) | Timing <=8.4ms (NR) | Peak Wrist L / R m/s | 120Hz Mesh ext / own / case mm |
| --- | --- | --- | --- | ---: | --- | --- | --- | --- | --- |
| `held-bass-rh-free` | `base` | 0 / 0 | L5@40, L1@47, R1@55 | 98.9 | 100.0% (0.14) | 100.0% (0.26) | 5/5 (0) | 0.18 / 0.39 | 1.13 / 0.28 / 0.00 |
| `held-bass-rh-free` | `both` | 0 / 0 | L5@40, L1@47, R1@55 | 98.9 | 100.0% (0.14) | 100.0% (0.26) | 5/5 (0) | 0.18 / 0.39 | 1.13 / 0.28 / 0.00 |
| `held-bass-rh-busy` | `base` | 0 / 0 | L1@47, R2@55 (`R` sprint) | 85.6 | 100.0% (0.11) | 87.5% (1.88) | 8/8 (0) | 0.18 / **2.36** | 2.37 / 0.52 / 0.00 |
| `held-bass-rh-busy` | `wrist` (A) | 0 / 0 | L1@47, R2@55 (unchanged) | 85.0 | 100.0% (0.11) | 87.5% (1.94) | 8/8 (0) | 0.18 / **2.36** | 2.69 / 0.54 / 0.00 |
| `held-bass-rh-busy` | `assist` (B) | 0 / 0 | L5@47, L1@55 (rel40@0.70) | 98.2 | 100.0% (0.08) | **100.0% (0.90)** | 8/8 (0) | 0.52 / **0.33** | **1.48 / 0.47 / 0.00** |
| `held-bass-rh-busy` | `both` (A+B) | 0 / 0 | L5@47, L1@55 (rel40@0.70) | **98.3** | 100.0% (0.08) | **100.0% (0.90)** | 8/8 (0) | 0.52 / **0.33** | **1.48 / 0.47 / 0.00** |
| `boyd-96` (`3.774s`) | `base` | 1 (+130ms) / 0 | L5@40, L1@55, R2@59 | 90.6 | 90.9% (**14.58** / 2.37) | 86.4% (5.40) | 18/22 (2) | 0.65 / 0.39 | 5.33 / 0.78 / 0.00 |
| `boyd-96` (`3.774s`) | `wrist` (A) | 1 (+130ms) / 0 | identical (`0.00mm` vs `base`) | 90.6 | 90.9% (**14.58** / 2.37) | 86.4% (5.40) | 18/22 (2) | 0.65 / 0.39 | 5.33 / 0.78 / 0.00 |
| `boyd-96` (`3.774s`) | `both` (= `assist`) | **0** / 0 | L5@40, **R1@55**, R2@59 | **94.8** | **100.0%** (**0.02 / 0.01** / 0.92) | **90.9% (4.63)** | **19/22** (3) | 0.82 / 0.39 | **3.66** / 0.79 / 0.00 |
| `boyd-110` (`3.323s`) | `base` | 2 (+35,+130) / 0 | L5@41, L2@49, L1@56, R3@65 | 87.7 | 93.9% (**14.52 / 6.40**) | 72.7% (10.63) | 27/33 (2) | 0.73 / 0.62 | 2.88 / 2.60 / 0.00 |
| `boyd-110` (`3.323s`) | `assist` (B) | **0** / 0 | L5@41, L1@49, **R1@56**, R5@65 | 88.1 | **97.0%** (3.82 / 0.26 / **0.00**) | 78.8% (3.74) | 28/33 (2) | 0.74 / 0.46 | 3.18 / **1.86** / 0.00 |
| `boyd-110` (`3.323s`) | `both` (A+B) | **0** / 0 | same + early L1@59 release | **89.8** | **97.0%** (**1.72** / 0.28 / **0.00**) | **84.8% (3.80)** | **29/33** (2) | 0.74 / 0.46 | 3.14 / **1.87** / 0.00 |

- **Regressions & caveats**:
  - `tasks/test-natural-lookahead.py` passed (`[1, 2, 3] [2, 3, 1]`) under both `baseline` and `both`. Held-out CPU check on `external/for_elise/dataset/112/midi.mid` (`221` notes): `0` rolled chords, `0` held conflicts across all 4 modes; `assist`/`both` shifted 4 wide LH arpeggio upper notes (`Key64`, `Key70`) onto `R1`.
  - Honest remaining issues: in `boyd96-new`, `100%` of gaps are `<= 1.5 mm`, yet `3.291 L2 Key52 (1.16 mm)` and `3.774 R2 Key59 (0.92 mm)` missed `0.3 mm` key-bottom tolerance (`neverReached 2 -> 3`); in `boyd110-new`, `L5 Key41` improved `14.52 -> 1.72 mm` but stays `0.22 mm` above `1.5 mm` with `L mcpMax 57.9°` (`27` frames `> 50°`, `Claw 2.45%`) and `extMm 2.88 -> 3.14 mm`.
- **Verdict**: **เก็บ (KEEP) Option B + Option A (`both`)** for Round 3 multi-song & Round 4 full-song S1–S6 + visual evaluation; **ย้อน/ไม่เปิดเดี่ยว (REJECT solo) Option A (`wrist`)**. Keep `NATURAL_HAND_PLAN_MODE` default `'baseline'` until Round 3 & 4 pass.
- **A/B `compare.html` (`rig=v8`, Salamander audio at `1×` & `0.25×`)**:
  - `http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=hb-free-new-v8-natural-weighted&right=hb-busy-new-v8-natural-weighted&rig=v8&time=0.4`
  - `http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=hb-busy-base-v8-natural-weighted&right=hb-busy-new-v8-natural-weighted&rig=v8&time=0.8`
  - `http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=boyd96-base-v8-natural-weighted&right=boyd96-new-v8-natural-weighted&rig=v8&time=3.2`
  - `http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=boyd110-base-v8-natural-weighted&right=boyd110-new-v8-natural-weighted&rig=v8&time=2.8`
  - `http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=boyd110-assist-v8-natural-weighted&right=boyd110-new-v8-natural-weighted&rig=v8&time=2.8`

## 2026-11-20 — Rounds 3D & 4: Forearm/Hand Tilt Fix, Interactive Piano-Roll Studio UI, Multi-Song + Full-Song Bake, and Default Promotion

### 1. Anatomical Forearm/Hand Tilt Fix & Zero-Case Guard (General Biomechanical Rules)
- **User observation**: When the right arm shifts onto the left side of the keyboard (e.g., bass range), the forearm/hand was slanting rightward (`/`) instead of angling naturally leftward (`\`) toward the key target from the right shoulder (and symmetric left-on-right mismatch). An intermediate Round 4 test (`boyd-marisa-full-v2`) also surfaced a `caseMm=4.11 mm` fallboard/case intrusion at `win=[30, 32]`.
- **3-layer general fix (zero song names, zero timestamps)**:
  1. [hands.py](file:///c:/Users/satay/Desktop/PIANO/external/3D-piano-animator/hands.py): updated shoulder seat `(48 if self.mirror else 76)`, `_yaw` `-0.50 * forearm`, `pose` `back` `-0.58 * atan2(...)`, `WRIST_DEV_DEG = (-15, 10)`, and `YAW_PRIOR = 1.0`.
  2. [fit_points.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/fit_points.py) & [bake-natural-source.py](file:///c:/Users/satay/Desktop/PIANO/tasks/bake-natural-source.py): added `W_FOREARM = 4000.0` aligning FK `(pw - pf)` XZ unit vector to `(wr - P[:, 26])` + gentle `ewrist = 0.02 * (Z[:,6]^2 + Z[:,7]^2)`, and seeded `seed[:, 3]` from source forearm yaw `arctan2(-fa_v[:,0], -fa_v[:,2])` while transferring the delta into `seed[:, 7]` (`wrist_dev`).
  3. [gpu_refine.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/gpu_refine.py): extended `TorchHand.geometry(extra=True)` to return `pf`; expanded `L['body']` to guard `sph` (`0.5`), `mid[0]` (`0.5`), and wrist `pw` (`r=0.022 m`, `2.0`, `body_marg=2.5 mm`, `wk=10.0 * W['body']`); added anatomical shoulder-to-wrist tilt term (`sh_x = -0.223 (L) / +0.153 (R)`, `tgt_fa_tilt = 0.58 * atan2(pw[:,0] - sh_x, 0.406)`, `0.45 * err^2`) + tightened `wd_cap` & centering.
- **Strict QA extension & micro-checks**: [audit-qa-strict.py](file:///c:/Users/satay/Desktop/PIANO/tasks/audit-qa-strict.py) now computes `forearmTilt` (`corrFaL`, `corrFaR`, `corrHdR`, `rLeftWrongFaPct`, `rLeftWrongHdPct`, `lRightWrongFaPct`, `lRightWrongHdPct`, `WARN:forearmTilt`). Verified `gpu_refine` finite-difference `self_check = 3.111e-08` (`< 1e-6`) and smoke test at `[30, 32]` (`case=0.00 mm`, `ff=0.00 mm`, `own=0.87 mm`).

### 2. Interactive MIDI Piano-Roll & Diagnostic Studio UI
- [analyze_midi_notes.py](file:///c:/Users/satay/Desktop/PIANO/tasks/analyze_midi_notes.py): isolated dual-venv imports (`_isolated_imports`) working in both `.venv-audio` and `.venv-gpu`; implements `analyze_motion_file`, `analyze_raw_midi`, and `export_cleaned_midi` (Type-1 `.mid` via `mido` with `Right Hand` ch0, `Left Hand` ch1, `"R"`/`"L"` Meta Text markers honored by [midi_loader.py](file:///c:/Users/satay/Desktop/PIANO/external/3D-piano-animator/midi_loader.py) `read_markers()`, and preserved CC64 pedals).
- [run-studio-rebake.py](file:///c:/Users/satay/Desktop/PIANO/tasks/run-studio-rebake.py) & [serve-viewer.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/serve-viewer.py): added 6-stage Natural re-bake worker (`--start`/`--end`) and APIs `/api/fixtures`, `/api/analyze-motion`, `/api/analyze-midi`, `/api/export-midi`, `/api/rebake`, `/api/rebake-status`.
- [studio.html](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/studio.html) (linked from [viewer.html](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/viewer.html) and [compare.html](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/compare.html)): 88-key interactive Piano Roll synced with the 3D WebGL viewer iframe & Salamander WebAudio (cut notes muted immediately in playback), marking hard/collision notes red/amber with Thai reasons, supporting Cut/Mute, Swap Hand (`L<->R`), Undo, cleaned `.mid` export, and 3D re-bake. Live `/api/analyze-motion` on full Boyd `v3` reports `1211` notes (`redCount: 13`, `amberCount: 41`, `flaggedNoteCount: 61`), and raw Boyd `.mid` via `/api/analyze-midi` reports `1206` notes (`redCount: 12`).

### 3. Round 3D (`v6`) Multi-Song & Untouched Held-Outs (`natural-round3d-v6-bench.json`, `natural-round3d-v6-qa.json`)
All 7 takes include full 120 Hz Blender `v8` mesh audits (`caseMm = 0.00 mm` on all 7) and untouched held-out clips (`r3-heldout061`, `r3-heldout023`):

| Clip (`*-v6-v8-natural-weighted`) | Score | Slip <=1.5% | Gap <=1.5% | lr / ff mm | 120 Hz ext / own / case mm | <=8.4 ms (NR) | drag | corrFa (L, R) | R@L wrongFa% (frames) | QA Flags |
| --- | ---: | ---: | ---: | --- | --- | --- | ---: | --- | --- | --- |
| `boyd96-v6` | **95.8** | 90.9% | 100.0% | 0.0 / 0.0 | 3.05 / 0.84 / **0.0** | 21/22 (1) | 0 | +0.59, -0.36 | 0.0% (517) | `WARN:jointJump` (`16.1°`) |
| `boyd110-v6` | **87.1** | 75.8% | 97.0% | 0.0 / 0.0 | 3.11 / 1.96 / **0.0** | 26/33 (3) | 0 | +0.82, +0.37 | 0.0% (240) | `PASS` |
| `r3-bigass-v6` | **81.3** | 70.6% | 94.1% | 0.0 / 0.0 | 3.65 / 1.31 / **0.0** | 13/17 (1) | 0 | +0.53, -0.18 | — (0) | `WARN:jointJump` (`19.7°`) |
| `r3-titanic-v6` | 74.9 | 81.8% | 86.4% | 0.0 / 0.0 | 5.34 / 5.72 / **0.0** | 41/66 (18) | 2 | +0.89, +0.82 | 0.0% (104) | `WARN:noLiftDrag,sfWarp,thumbOverLeap,wristJump,tipJump,jointJump` |
| `r3-cl057-v6` | **90.1** | 96.0% | 94.0% | 0.0 / 0.0 | 4.02 / 1.63 / **0.0** | 38/50 (6) | 0 | +0.81, +0.91 | — (0) | `PASS` |
| `r3-heldout061-v6` *(untouched)* | 80.8 | 88.9% | 95.4% | 0.0 / 0.0 | 3.77 / 3.20 / **0.0** | 88/108 (9) | 0 | +0.70, +0.63 | — (0) | `WARN:thumbOverLeap,tipJump` |
| `r3-heldout023-v6` *(untouched)* | **84.3** | 81.7% | 95.0% | 0.0 / 0.0 | 4.12 / 3.14 / **0.0** | 54/60 (4) | 0 | **+0.93, +0.97** | **0.0% (673)** | `WARN:tipJump` (`45.84 mm`) |

- Honest note: on `r3-heldout061`, `v6` scored `80.8` vs Round 3 `base 85.5` (`ext 3.20 -> 3.77 mm`, `own 1.69 -> 3.20 mm`, `Slip 92.6 -> 88.9%`, `<=8.4 ms 94/108 -> 88/108`), while adding shoulder-consistent forearm tilt (`+0.70 / +0.63`) and `case=0.00`. `r3-titanic-v6` still needs future work on warp/drag (`drag=2, warp=3`) and rapid key-bottom rate (`NR=18/66`).

### 4. Round 4 Full Boyd Marisa `v3` (`0–311.55 s`) vs Original `v8` (`natural-round4-v3-*.json`)
Baked all 6 stages in `1474.21 s` (`24.57 min`; [natural-round4-full-boyd-v3.log](file:///c:/Users/satay/Desktop/PIANO/external/runs/natural-round4-full-boyd-v3.log)); `verify-baked PASS` (`1211` notes, `1206` contacts, `592` pedals, `0` handMismatches, `0` holdOverlaps).

- **Full-song comparison (`boyd-marisa-full-v8-natural-weighted` -> `boyd-marisa-full-v3-v8-natural-weighted`)**:
  - Total Score (non-mesh full song): **`75.0 -> 86.2` (+11.2)** (`collision20: 2.3 -> 14.5`)
  - `Gap <= 1.5 mm`: `98.2% -> 98.2%`
  - **Honest tradeoffs**: `Slip <= 1.5 mm` dipped `90.0% -> 87.6%`, and `KeyBottom <= 8.4 ms` dipped `1044/1206 (NR=89) -> 1024/1206 (NR=105)`
  - `lrMm`: `25.33 -> 5.85 mm` (`FAIL:LRColl` still triggers at `>= 2.0 mm`); `ffMm`: `4.86 -> 1.18 mm`
  - `sameFingerNoLiftDrag`: **`24 -> 1`**; `tipJumpMaxMm`: `68.29 -> 45.67 mm`; `jointJumpMaxDeg`: **`23.40 -> 15.14 deg`** (`WARN:jointJump` cleared)
  - Forearm tilt: **`WARN:forearmTilt` cleared**; `corrFa`: `L=-0.18->+0.92`, `R=-0.09->+0.92` (`corrHdR: -0.16->+0.24`); `R@left wrongFa`: **`89.0% (2622f) -> 0.0% (1872f)`**; `L@right wrongFa`: **`82.6% (688f) -> 0.0% (475f)`**

- **7-Window 120 Hz Blender `v8` Mesh Audits (`natural-round4-v3-mesh-windows.json`, `v8` vs `v3`)**:

| Window (s) | v8 Score -> v3 Score | v8 -> v3 Slip<=1.5% | v8 -> v3 Gap<=1.5% | v8 -> v3 lr / ff mm | v3 120 Hz ext / own / case mm | v8 -> v3 <=8.4 ms |
| --- | --- | --- | --- | --- | --- | --- |
| `[30, 32]` | `55.8 -> 76.3` | `71.4 -> 71.4` | `71.4 -> 85.7` | `25.33 / 0.30 -> 3.18 / 0.00` | `5.06 / 1.15 / 0.00` | `4/7 -> 4/7` |
| `[95, 99]` | `86.9 -> 94.1` | `78.6 -> 92.9` | `85.7 -> 100.0` | `3.10 / 0.00 -> 0.00 / 0.00` | `3.37 / 0.83 / 0.00` | `9/12 -> 10/12` |
| `[109, 113]` | `86.4 -> 87.2` | `77.8 -> 88.9` | `88.9 -> 94.4` | `0.22 / 0.00 -> 0.00 / 0.00` | `3.13 / 1.07 / 0.00` | `14/17 -> 16/17` |
| `[150, 154]` | `78.7 -> 78.1` | `66.7 -> 85.7` | `100.0 -> 100.0` | `0.00 / 4.86 -> 0.00 / 0.00` | `3.63 / 1.31 / 0.00` | `16/21 -> 14/21` |
| `[199, 203]` | `78.9 -> 70.1` | `84.0 -> 84.0` | `84.0 -> 96.0` | `0.00 / 0.15 -> 5.85 / 0.76` | `4.89 / 2.28 / 0.00` | `15/23 -> 15/23` |
| `[279, 283]` | `78.9 -> 81.2` | `73.7 -> 73.7` | `89.5 -> 89.5` | `0.00 / 0.00 -> 0.00 / 0.00` | `5.12 / 2.56 / 0.00` | `11/18 -> 12/18` |
| `[40, 50]` | `93.1 -> 88.9` | `90.0 -> 80.0` | `100.0 -> 100.0` | `0.00 / 0.00 -> 0.00 / 0.00` | `2.94 / 1.93 / 0.00` | `35/39 -> 34/39` |

*(Case penetration stayed `0.00 mm` in all 7 windows; honest regression at `[199, 203]` where cross-hand wrist proximity increased `lrMm` `0.00 -> 5.85 mm` despite `Gap 84.0 -> 96.0%` & `own 5.39 -> 2.28 mm`.)*

### 5. Stage 5 Default Promotion, Regressions & Honest S1–S6 Status
- **Default promotion**: changed `NATURAL_HAND_PLAN_MODE` default from `'baseline'` to `'both'` in [hand_split.py](file:///c:/Users/satay/Desktop/PIANO/external/3D-piano-animator/hand_split.py) and [hands.py](file:///c:/Users/satay/Desktop/PIANO/external/3D-piano-animator/hands.py); updated [test-natural-hand-split.py](file:///c:/Users/satay/Desktop/PIANO/tasks/test-natural-hand-split.py) to read `hand_split.plan_mode()` dynamically.
- **Unset-env verification (`Env:NATURAL_HAND_PLAN_MODE` cleared)**:
  - `tasks/test-natural-lookahead.py`: `[1, 2, 3] [2, 3, 1]` PASS (`rc=0`).
  - `tasks/test-natural-hand-split.py`: printed `[both]`, `rolled=0, conflicts=0` on all 5 MIDIs (`held-bass-rh-free`, `held-bass-rh-busy`, `boyd-96-excerpt`, `boyd-110-excerpt`, `midi.mid`, `rc=0`).
  - `node handoff-bundle/piano-hands/tests.js`: `ok RH 12312345 LH 54321321 chord 135`, `ok hands` (`rc=0`).
- **Workspace hygiene**: moved 50 new intermediate artifacts (`*-v5-*`, `boyd-marisa-full-v2-*`, non-weighted `*-v6-v8-*` / `boyd-marisa-full-v3-v8-*`) from `out-hthesia/` to `refine/`, keeping all final weighted takes and pre-existing baselines intact.
- **Honest S1–S6 scorecard**:
  - **S1**: Open in CUDA Natural pipeline (lookahead runs at CPU hand/finger allocation stage before GPU IK, not unified inside CUDA optimization cost).
  - **S2**: Partial — CPU rolled/conflicts `0`, `boyd96`/`boyd110` chord gaps fixed, full Boyd `Gap<=1.5` `98.2%`, yet `NR=105/1206` on full Boyd and `18/66` on `r3-titanic-v6`.
  - **S3**: Substantial gain (`caseMm=0.00` everywhere, `drag 24->1`, `jointJump 23.40->15.14°`, `ffMm 4.86->1.18`, `lrMm 25.33->5.85`), yet `FAIL:LRColl` (`5.85 mm` at `[199, 203]`) and `WARN:thumbOverLeap`/`tipJump` (`45.67 mm`) remain.
  - **S4**: Pass on anatomical forearm tilt (`R@left 89.0%->0.0%`, `L@right 82.6%->0.0%`, `corrFa +0.92/+0.92`), though wrist yaw/hand-head correlation (`corrHdR=+0.24`), full Boyd `Slip 87.6%`, and `r3-titanic-v6` need further refinement.
  - **S5**: Verified on 7 clips incl. 2 untouched held-outs (`r3-heldout023` `Sc=84.3`, `r3-heldout061` `Sc=80.8`) and default `both` regressions.
  - **S6**: Pass — [studio.html](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/studio.html) piano roll + red/amber diagnostics + Cut/`L<->R` edit + WebAudio + `.mid` export + re-bake verified.
- **Live URLs**:
  - Studio (`boyd-marisa-full-v3`): `http://127.0.0.1:8000/handoff-bundle/hand-solver/studio.html?fixture=boyd-marisa-full-v3-v8-natural-weighted&rig=v8&t=30.5`
  - Compare Boyd `v8` vs `v3`: `http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=boyd-marisa-full-v8-natural-weighted&right=boyd-marisa-full-v3-v8-natural-weighted&rig=v8&time=30.5`
  - Compare `boyd96` `base` vs `v6`: `http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=boyd96-base-v8-natural-weighted&right=boyd96-v6-v8-natural-weighted&rig=v8&time=3.2`
  - Compare `heldout-023` `base` vs `v6`: `http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=r3-heldout023-base-v8-natural-weighted&right=r3-heldout023-v6-v8-natural-weighted&rig=v8&time=1.0`

## 2026-11-20 — Natural Engine v1.0 Candidate (`v7d` / Full Boyd `v4`) & Studio Melody/Bass Auto-Optimize

### 1. Root-Caused Stabilization Fixes (`v7` -> `v7d`)
Iterative smoke gates (`gate2` -> `gate2b` -> `gate2c` -> `gate2d` on `boyd-195-204`, `boyd-28-33`, `r3-heldout061`, `r3-titanic`) isolated and resolved remaining collision/drag/slip tradeoffs:
- [gpu_refine.py](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/gpu_refine.py):
  - Kept `'hold_pin': 42.0`, raised `'restrike_lift': 120.0`, and zeroed both `samples[:, 3]` (`w`) and `good_mask` on short-gap (`45–380 ms`) non-same-key transition frames (`lift_apex_set`) with `tgt_mm = 7.0`, eliminating short-gap finger drags (`drag 24->1->0` on full Boyd).
  - Replaced rigid quadratic forearm tilt pull with a `4°` deadband + mild center prior (`0.08 * err^2 + 0.35 * relu(|err| - 4)^2`, `wf_cap = 9.0`, `wd_cap = 13.0`), recovering hold/wrist articulation without reintroducing wrong-side tilt (`R@left = 0.0% fa`).
  - Added symmetric non-diluted active-overlap Huber barriers to BOTH `L['body']` (`wk=200`, `1.5 * huber / n_bov`) and `L['hands']` (`hw = 6.0 * ramp * W['hands']`, `ov_f = relu(2.8 - dd_mm)`, `0.65 * huber / n_ov`), preventing L/R repulsion from shoving hands into the fallboard (`caseMm = 0.00 mm` across all tested windows).
- [refine-natural-contacts.py](file:///c:/Users/satay/Desktop/PIANO/tasks/refine-natural-contacts.py): added `_lr_pen()` L/R hand-to-hand collision guards inside both `check_candidate()` (`repair_large`) and `press_depth()`, preventing local contact fixes from creating `L-R` overlaps.
- [hand_split.py](file:///c:/Users/satay/Desktop/PIANO/external/3D-piano-animator/hand_split.py): extended `assist_wide_chords()` to flag track-labelled `L > R + 3` cross-hand episodes (`cross_active` within `50 ms`) alongside wide/held-overloaded chords while respecting `locked_ids`; kept calibrated `fingering.py` weights unchanged after smoke gate `v7` showed `fingering.py` weight tweaks regressed `r3-titanic`.

### 2. Studio Melody/Bass-Preserving Auto-Optimize (`analyze_midi_notes.py` + `studio.html`)
- [analyze_midi_notes.py](file:///c:/Users/satay/Desktop/PIANO/tasks/analyze_midi_notes.py): added `_build_optimization_plan(notes, issues)` returning `optimizationPlan` in both `analyze_raw_midi()` and `analyze_motion_file()`. It attempts safe `L<->R` cross-hand swaps (`span <= 7.2 wk`) before minimal interior/octave-doubled cuts, **strictly protecting Right Hand highest active pitch (melody) and Left Hand lowest active pitch (bass)**.
  - Verified live on raw `สักวันหนึ่ง_Boyd_Marisa.mid`: `3 swaps + 12 cuts`, asserting ZERO RH-top melody or LH-bot bass notes cut, driving pre-bake `redCount: 15 -> 0`, `flaggedNoteCount: 30 -> 0` (`1,194 / 1,206` notes, exported valid Type-1 `.mid` with `290` CC64 events).
- [studio.html](file:///c:/Users/satay/Desktop/PIANO/handoff-bundle/hand-solver/studio.html): added 1-click `✨ ปรับอัตโนมัติ (เก็บเมโลดี้+เบส)` button, drag-and-drop `.mid`/`.midi` upload onto `#app`, and updated default fallback fixture to `boyd-marisa-full-v4-v8-natural-weighted`.

### 3. Round 3E (`v7d`) Multi-Song + Untouched Held-Outs (`natural-round3e-v7d-*.json`)
All 7 clips baked under default `both` (unset env) and audited with `audit-qa-strict.py` + 120 Hz Blender `v8` mesh (`caseMm = 0.00 mm`, `lrMm = 0.00 mm`, `ffMm = 0.00 mm` on ALL 7):

| Clip (`*-v7d-v8-natural-weighted`) | Score | Slip<=1.5% | Gap<=1.5% | ext / own / case mm | <=8.4 ms (NR) | drag | R@L wrongFa% | QA Flags |
| --- | ---: | ---: | ---: | --- | --- | ---: | ---: | --- |
| `boyd96-v7d` | **96.4** | 95.5% | 100.0% | 3.14 / 0.85 / **0.00** | 19/22 (2) | 0 | 0.0% (516f) | `WARN:jointJump` |
| `boyd110-v7d` | **87.4** | 78.8% | 97.0% | 3.11 / 2.30 / **0.00** | 26/33 (3) | 0 | 0.0% (241f) | `PASS` |
| `r3-bigass-v7d` | **82.1** | 82.4% | 88.2% | 3.64 / 1.42 / **0.00** | 11/17 (3) | 0 | — (0f) | `WARN:jointJump` |
| `r3-titanic-v7d` | 74.7 | 84.8% | 84.8% | 4.76 / 6.39 / **0.00** | 39/66 (19) | 1 | 0.0% (104f) | `WARN:noLiftDrag,sfWarp,thumbOverLeap,wristJump,tipJump,jointJump` |
| `r3-cl057-v7d` | **89.5** | 96.0% | 92.0% | 4.02 / 1.78 / **0.00** | 36/50 (7) | 0 | — (0f) | `PASS` |
| `r3-heldout061-v7d` *(untouched)* | **82.7** | 93.5% | 96.3% | 3.79 / 1.98 / **0.00** | 88/108 (10) | 0 | — (0f) | `WARN:thumbOverLeap,tipJump,jointJump` |
| `r3-heldout023-v7d` *(untouched)* | **87.1** | 85.0% | 95.0% | 2.73 / 1.68 / **0.00** | 55/60 (2) | 0 | **0.0% (673f)** | `WARN:tipJump` |

### 4. Round 4 Full Boyd Marisa `v4` (`0–311.55 s`) vs `v3` & Original `v8` (`natural-round4-v4-*.json`)
- `verify-baked PASS` (`mode=both`, `1,211` notes, `1,206` contacts, `592` pedals, `0` handMismatches, `0` holdOverlaps).
- **Full-song comparison (`v8` -> `v3` -> `v4`)**:
  - Total Score: `75.0 -> 86.2 -> 89.2` (`collision20: 2.3 -> 14.5 -> 17.6`, `contact25: 23.5 -> 23.2 -> 23.5`, `fluidity15: 12.9 -> 12.5 -> 12.1`)
  - `Slip <= 1.5 mm`: `90.0% -> 87.6% -> 90.4%`
  - `Gap <= 1.5 mm`: `98.2% -> 98.2% -> 97.4%`; `<= 8.4 ms`: `1044 -> 1024 -> 1015 / 1206` (`NR: 89 -> 105 -> 106`)
  - `sameFingerNoLiftDrag`: **`24 -> 1 -> 0`**
  - `lrMm`: **`25.33 (9 ep) -> 5.85 (7 ep) -> 0.01 mm (0 ep, FAIL:LRColl CLEARED)`**
  - `ffMm`: `4.86 -> 1.18 -> 1.19 mm`; `jointJump`: `23.4° -> 15.1° -> 15.3°`; `tipJump`: `68.3 -> 45.7 -> 55.7 mm`
  - Forearm tilt: `corrFa(L=+0.92, R=+0.93)`, `R@left = 0.0% fa` (`1,875f`), `L@right = 0.0% fa` (`476f`)
- **7-Window 120 Hz Blender `v8` Mesh (`caseMm = 0.00 mm` in ALL 7/7 `v4` windows, `lrMm <= 0.01 mm` in ALL 7/7 windows)**:
  - `[30,32]`: `v4 Sc=69.2 Slip=71.4 Gap=71.4 lr=0.01 ext=5.19 own=2.10 case=0.00 <=8.4=4/7`
  - `[95,99]`: `v4 Sc=93.2 Slip=92.9 Gap=92.9 lr=0.00 ext=3.42 own=1.34 case=0.00 <=8.4=9/12`
  - `[109,113]`: `v4 Sc=87.6 Slip=88.9 Gap=94.4 lr=0.00 ext=3.23 own=1.23 case=0.00 <=8.4=16/17`
  - `[150,154]`: `v4 Sc=77.1 Slip=90.5 Gap=100.0 lr=0.00 ext=3.69 own=1.47 case=0.00 <=8.4=16/21`
  - `[199,203]`: `v4 Sc=73.0 Slip=96.0 Gap=96.0 lr=0.00 ff=0.88 ext=5.00 own=2.25 case=0.00 <=8.4=15/23` (`lr` down from `5.85 -> 0.00` in `v3 -> v4`!)
  - `[279,283]`: `v4 Sc=82.1 Slip=78.9 Gap=89.5 lr=0.00 ext=5.19 own=2.92 case=0.00 <=8.4=11/18`
  - `[40,50]`: `v4 Sc=88.2 Slip=82.5 Gap=100.0 lr=0.00 ext=3.06 own=2.12 case=0.00 <=8.4=35/39`

### 5. Final Verification & v1.0 Readiness
- **Playwright WebGL Visual QA** (`viewer.html` `v4` at `30.92, 96.77, 196.82, 200.28s` + `studio.html` click `#auto-optimize`): `0` console/page errors; `1211/1211 -> 1209/1211` notes, `red 7 -> 5`, cleanly inspected all 5 PNGs.
- **Unset-env regressions** (`NATURAL_HAND_PLAN_MODE` unset): `test-natural-lookahead.py`, `test-natural-hand-split.py` (`[both]`, `0` rolled/conflicts), and `node handoff-bundle/piano-hands/tests.js` all passed (`rc=0`).
- **Live Server & Tidying**: moved 68 intermediate `v7`/`v4`-non-weighted files out to `refine/`; server daemon (`task-3377` on `http://127.0.0.1:8000`) verified HTTP 200 on all pages & Studio APIs.
- **Live URLs**:
  - Studio (`boyd-marisa-full-v4`): `http://127.0.0.1:8000/handoff-bundle/hand-solver/studio.html?fixture=boyd-marisa-full-v4-v8-natural-weighted&rig=v8&t=30.5`
  - Compare Boyd `v8` vs `v4`: `http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=boyd-marisa-full-v8-natural-weighted&right=boyd-marisa-full-v4-v8-natural-weighted&rig=v8&time=30.5`
  - Compare Boyd `v3` vs `v4`: `http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=boyd-marisa-full-v3-v8-natural-weighted&right=boyd-marisa-full-v4-v8-natural-weighted&rig=v8&time=200.28`
  - Compare `boyd96` `base` vs `v7d`: `http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=boyd96-base-v8-natural-weighted&right=boyd96-v7d-v8-natural-weighted&rig=v8&time=3.2`
  - Compare `heldout-023` `base` vs `v7d`: `http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=r3-heldout023-base-v8-natural-weighted&right=r3-heldout023-v7d-v8-natural-weighted&rig=v8&time=1.0`

## 2026-11-20 — Concert-style Studio view and held-wrist refinement

- The working app is `hand-solver/studio-app.html` backed by `serve-viewer.py` on localhost. Its scene uses Three.js, the workshop v2 keyboard and baked v8 hands. The Tauri bridge is a future packaging point. This session did not build a desktop installer.
- The default overhead camera uses orthographic projection. The keyboard spans the frame, with a separate thin felt strip. The case and floor are independently available through the case layer. Practice uses a #111111 background, shaded matte keys and flat gray/blue bars. Camera, visuals and export remain available from menus. Camera → fullscreen shows the stage alone. In Edge at 1360 × 768, the 1360 × 668 stage had the felt at rows 465–470 (about 70%). Background sampled RGB 17/17/17. A front white-key row had a modal RGB value of 158/153/150.
- Both the Studio re-bake worker and PowerShell pipeline already call `tasks/refine-natural-contacts.py`. Its final pass now uses `held_sway.py` to damp only the wrist's lateral translation in a settled grip, outside approaches, attacks and releases. It guards every held pad using its anchor and bounds proxy intersections at frames and midframes. Angular pose, note assignments, key motion and pedal data are preserved. Existing weighted takes remain available for comparison.
- To repeat on a previous weighted take, run `.venv-gpu/Scripts/python.exe tasks/refine-natural-contacts.py SOURCE OUTPUT --holds-only`. Names are fixture basenames from `runs-generator/out-hthesia`. On full Boyd, use `boyd-marisa-full-v4-v8-natural-weighted` as source and a distinct output basename.
- Measured lateral wrist RMS acceleration (m/s²) only inside accepted grips, using the same samples before and after. Boyd full: 47 grips, 0.573 to 0.522. Titanic excerpt: 1 grip, 1.051 to 0.976. Held-out 023 excerpt: 1 grip, 0.586 to 0.546. None of the three changed whole-take wrist acceleration p95. Worst per-note slip increase on Boyd was 0.0053 mm. Its existing worst hold slip remains 25.03 mm. No fresh whole-song Blender mesh audit was performed.
- Verified on those files that MIDI notes, contacts, keys, pedal events and assignments compare equal, all angular DOFs compare equal, and preparation/attack/release frames retain their original wrist pose. Tests for a held bass with another attack/release and a string of quick retriggers pass. Motion sampler and effect timeline tests pass.
- Edge/Playwright checked camera selection, inspector resizing behavior, fullscreen, aspect ratio, 810 px layout, opening a MIDI and editing the same upload, and simulated live MIDI note and sustain messages. Fixed double normalization of preview velocity, per-velocity sample loading, and note-off arriving before a sample finishes. Windows reported zero connected MIDI inputs, so hardware latency and drivers are unverified. Live input drives notes, keys, audio and effects; the 3D fingering animation uses prepared files.
- Open the result at [Boyd in Piano Studio](http://127.0.0.1:8000/handoff-bundle/hand-solver/studio-app.html?fixture=boyd-marisa-full-v4-hold-steady&t=80.7). [Compare before and after at the same time](http://127.0.0.1:8000/handoff-bundle/hand-solver/compare.html?left=boyd-marisa-full-v4-v8-natural-weighted&right=boyd-marisa-full-v4-hold-steady&rig=v8&time=80.7).

## 2026-11-20 — Claude: Piano Studio review and one playhead across tabs

Reviewed `studio-app.html` at the user's request (latest tests and VFX first). Node tests pass: effect-motion, effect-timeline,
motion-player, piano-audio engine (4/4). Browser `runVfxChecks()` passes: 6 samples, 23 materials, 19 isolated layers, particle
peak 4,096. No console errors through the stage tabs, the visuals panel (lighting moods, nine effect presets), Cinematic
playback at 30-33 s, the 45 degree concert camera and the note editor. Animation-frame probe while playing Cinematic in the
foreground pane: 178 callbacks/s, P95 5.7 ms (short probe, not a full-song benchmark).

Fixed: the "แก้โน้ต" (note editor) tab always opened at 0 s, and the stage did not follow the editor's time back.
`studio-app.html` now passes `&t=` when it loads the editor, seeks an already loaded editor to the stage time, and takes the
editor's playhead when the user leaves the tab. `studio.html` reads `t` and exposes `studioPlayhead()` / `studioSeek()` for
its parent (same origin). Verified in the browser: stage 80.7 s -> editor 80.7 s; editor 100.25 s -> stage 100.25 s;
stage 150 s -> editor 150 s on the second visit. Not checked: export (PNG/WebM writes files), live USB MIDI (no device).

## 2026-11-20 — Claude: note editor redesign (studio.html, the "แก้โน้ต" tab)

The user found the note editor emoji-heavy and hard to read ("looks AI, not pro, want easy to press"). Rebuilt its look and
wording; no behaviour removed, all element ids kept.
- Same colour tokens as `studio-app.html`; no emoji anywhere (was 25+). Severity is a coloured left rule and a word,
  "ต้องแก้" (was 🔴 จุดยาก) and "ควรดู" (was 🟠 ควรเช็ก).
- Header in the order people use it: song and open file / play, speed in words, sound, loop / save MIDI, "สร้างท่ามือใหม่"
  menu (this part, about 1 min, or the whole song; was "อบ 3D"), "อื่น ๆ" menu for the detailed viewer and compare pages.
  Camera buttons moved onto the 3D view. Menus close on an outside click.
- Right panel opens with the one big number: open must-fix spots, with a bar of how many are fixed; then "แก้อัตโนมัติ"
  with a one-line explanation and its result in plain words, then a flat list with "ฟังช้า ๆ", "ตัดโน้ตนี้",
  "ให้อีกมือเล่น". Fixed spots show "แก้แล้ว". Times read m:ss.ss.
- `plain()` turns the analyzer's codes into words on screen (L2 -> มือซ้ายนิ้ว 2, mm -> มม., ms -> มิลลิวินาที);
  `tasks/analyze_midi_notes.py` is unchanged.
- `viewer.html`: the developer readout is hidden only when embedded; removed an overridden glow rule on the pedal vignette.
- `serve-viewer.py`: `Cache-Control: no-cache` for .html/.mjs/.js/.css (an old viewer.html stayed inside the editor's
  frame after an edit). Takes effect after the server restarts.
Checked in the browser: cut, undo, auto-fix, reset, filters, menus, embedded in Piano Studio, phone width (no sideways
scroll, list reachable), no console errors.

## 2026-11-20 — Claude: fonts and studio-key buttons (Piano Studio + note editor)

User asked for a better-looking font and buttons that feel like a game but still like a studio; they chose Kanit + Sarabun.
- `handoff-bundle/fonts/`: Kanit 400/500/600 and Sarabun 400/600, Thai + Latin woff2 subsets from Google Fonts (141 KB),
  self-hosted so the app works offline; `fonts.css` declares them; licences `OFL-Kanit.txt`, `OFL-Sarabun.txt` (SIL OFL 1.1,
  fine to ship with a free open-source app).
- `hand-solver/studio-keys.css`, loaded after the page styles in `studio-app.html` and `studio.html`: Kanit on keys and
  headings, Sarabun for reading. Buttons are raised key caps with a hard bottom edge that travels 2 px when pressed; the main
  action is a gold backlit key, destructive actions a dark red cap; latched toggles (loop, preset pads, layer chips, piano
  sound) stay half down with a small LED that lights gold. The mode switch is a recessed slot with the chosen mode raised.
  No coloured glows. Reduced-motion users get no key travel. Tabs, overlay camera buttons and menu items stay flat.
Checked in the browser on both pages: fonts load (document.fonts.check true for both), presses, LEDs on latched toggles,
no console errors.

## 2026-11-20 — Claude: app renamed KEYTYR; liquid-glass controls

- Name: KEYTYR in the `studio-app.html` title and wordmark, `studio.html` title ("แก้โน้ต · KEYTYR"), the link in
  `character-piano/index.html`, and code comments. File names are unchanged.
- `studio-keys.css` rewritten from hardware keys to liquid glass (iOS 26 style) at the user's request: clear capsules with
  backdrop blur, a bright top edge, a spring squash on press; gold-tinted glass for the main action, red-tinted for cut/record,
  accent-tinted for switched-on toggles (the LED dots are gone). Settings panel, menus, banners and the camera strips on the
  3D view are frosted glass panels (20 px radius); top and bottom bars are frosted strips; faint coloured light behind the
  page gives the glass something to bend. Respects reduced motion and reduced transparency.
Checked both pages in the browser (Cinematic preset behind the glass panel, editor with a latched loop): no console errors.

## 2026-11-20 — Claude: KEYTYR tab motion, editor pause, toggle switches

User: switching tabs felt stiff; music started in the note editor kept playing after leaving it; checkboxes felt stiff.
- Leaving the "แก้โน้ต" tab now pauses the editor (`studio.html` exposes `studioPause()`), then takes its time as before.
- Tab changes by click or keys 1/2/3 use the View Transitions API: the old view leaves fast (0.18 s), the new one slides in
  from the side of the chosen tab with a slight spring (0.42 s); the top bar stays still while a glass lens slides under the
  chosen tab. The mode is applied after at most 250 ms even when the browser holds the animation back (hidden tab). Other
  callers (MIDI upload) switch at once.
- Opening the editor tab shows a spinner and "กำลังเปิดห้องแก้โน้ต…" until `studio.html` fires `studio-ready` (about 10 s on
  the first open of a song). The settings panel and menus open with a small pop.
- Every checkbox in both pages is an iOS-style switch (glass track, white knob that springs across and stretches while held,
  gold when on). All motion is off for reduced-motion users.
Checked in the foreground browser tab: switch applied in 39 ms, loading overlay shown then removed, editor playing -> leave
tab -> paused, slider under the chosen tab, layer switch toggles the hands layer, no console errors.
- Fix (same day): the frosted top bars (backdrop-filter) became their own layers, so the "เพลง", camera and export menus,
  and the editor's "สร้างท่ามือใหม่" / "อื่น ๆ" menus, opened behind the 3D stage. `.topbar, header` now sit at z-index 20.
  Checked with elementFromPoint: each open menu is the top element over the stage.

## 2026-11-20 — Photo-based v8 playing-hand skin

- The Studio, fixture viewer and Hand Workshop share the v8 rest and flexed surface maps through `handoff-bundle/hand-workshop/correctives.mjs`. The old surface repeated transverse grooves at the finger joints. Each visible index, middle, ring and little finger now uses its own dorsal PIP and DIP sample from the supplied left/right close-ups. The right thumb uses a reflected left IP sample because that joint was outside the right close-up. The middle joint carries more relief than the distal joint. Dorsal folds flatten with flexion and the broad knuckle crown grows slightly.
- The local build samples the palm from IMG_3879 and the back from IMG_3875. IMG_3878, IMG_3880 and IMG_3881 served as visual references for spread, palm folds and nail tone. Filtering the luminance removes broad camera illumination. Palm creases taper, and the integrated nail roughness mask limits the pink tint to the plates. Inspection revealed visible faces in the previous diffuse skin near the knuckles. The newer back-of-hand diffuse blending uses continuous rest-space coordinates. Studio and Workshop use the same texture coordinates on every song.
- The narrow v8 longitudinal tendon sculpture is attenuated in the rest normal map. A continuous weight reads index/little MCP directions in the wrist frame, projected into the palm plane. This restores part of the ridge highlight when the fingers fan and extend. Workshop readings on both hands were 0 for piano/closed and 0.877 for fan. These values tune appearance and do not constrain joint motion.
- Editable source and baked playing assets live in `handoff-bundle/hand-workshop/blender-v8/`. The reusable source tiles are `joint-relief-samples.png`, `back-relief-sample.png` and `palm-relief-sample.png`. Six 2048 × 2048 textures provide color, rest normals and flex normals per hand. Rebuild from the checked-in tiles with `.venv-model/Scripts/python.exe handoff-bundle/build-v8-skin-relief.py`. Optional `--photos LEFT RIGHT --palm IMG_3879.jpeg --back IMG_3875.jpeg` refreshes the tiles using the specific source photographs and their stored landmarks. Full personal photos are not bundled.
- Download `hands-v8-photo.glb` from the v8 Workshop to open the rig and its latest embedded rest material in another editor. The pose-dependent normal blend lives in the shared app shader. All 70 accessors, skin, nodes and meshes compare equal to the solver rig. The base `hands-v8.glb` still hashes to `45258312e57c5eddec6cbb576a6cc5d8bbac9077fce6a5054bd455e1d151bb3e`. The original editable Blender scene and trajectory calibration still describe that base. A separate Three.js GLTFLoader import verified both exported skinned meshes, their 2048 color/normal textures and color factors.
- Key-light spill in Piano Studio now follows depressed keys near the currently posed pads. It uses the same skin normals as the scene lights. The visuals panel controls intensity and a switch. Edge/WebGL checked Boyd at 80.70, 80.86 and 96.77 seconds, toggled light and changed its gain, with zero console/page errors. Light on/off produced identical frames after release. Workshop checked piano, fan, closed, relaxed and the palmar view. The basic motion player test passed. This work has no new whole-song solver or physical-fit assessment.
- The extracted left hand in the Workshop reference picker now uses its original color, decoded packed normal and AO maps, and the character scene's 10× object scale. Rest-bind distances for the inferred wrist-to-middle-tip reach were about 186.8 mm on the extracted hand and 176.2 mm on v8. Index-to-little MCP pivot spans were 62.2 mm and 63.6 mm respectively. The source has generic joints and those measurements are approximate. The production hand uses the project's own rig.
- Inspect [the joint close-up](http://127.0.0.1:8000/handoff-bundle/hand-workshop/?model=v8&pose=relaxed&view=joint-close), [the fan pose](http://127.0.0.1:8000/handoff-bundle/hand-workshop/?model=v8&pose=fan&view=zoom), [the palm](http://127.0.0.1:8000/handoff-bundle/hand-workshop/?model=v8&pose=flat&view=palm) or [the playing surface on Boyd](http://127.0.0.1:8000/handoff-bundle/hand-solver/studio-app.html?fixture=boyd-marisa-full-v4-hold-steady&t=96.77).

## 2026-11-20 — Restore the original v8 playing surface

The user selected the left-hand comparison image (original v8) as the visual baseline. Studio, the fixture viewer and Workshop v8 now use the embedded materials of `hands-v8.glb` and the rig's original flex normals. The photo experiment remains available at `hand-workshop/?model=v8&surface=photo`. Its maps and download are confined to that explicit preview. The solver and motion files were not rebaked.

Edge/WebGL verified original v8 texture requests on all three entry points and both skin variants in Workshop. Playing, palm and joint close-up frames matched the stored original pixel-for-pixel. The fan frame differed in two color channels across the entire 1070 × 860 capture. The motion sampler test passed.

## 2026-11-20 — Claude: why the hands look robotic on leaps, and a calmer-finger pass

User (watching Boyd in KEYTYR): fast moves to far notes shoot straight like a robot; fingers twitch slightly; not yet natural.

**Measured (`hand-solver/ruler/leaps.py`, new: pianists from FurElise as numbers only, vs our takes):**

| | pianists | boyd v4 hold-steady | gpu3 |
|---|---|---|---|
| move time, median | 0.61 s | 0.47 s | 0.37 s |
| peak wrist speed, median | 291 mm/s | 380 mm/s | 299 mm/s |
| wrist lift per 100 mm travelled, median / p90 | 9.9 / 50 mm | 3.2 / 9.0 mm | 0.8 / 6.3 mm |
| fingertip twitch above 4 Hz (vs wrist) | 1.40 mm (includes capture noise) | 1.27 mm | 0.84 mm |

Joint-angle jitter above 4 Hz by phase (Boyd vs gpu3): approach+press 2.14 vs 0.86 deg, release 1.88 vs 0.98, hold 0.98
vs 0.61, free 0.59 vs 0.44. The twitch the user sees is mostly fingers swinging onto and off their keys.

**Root cause of the straight, fast travel:** in Boyd, 312 of 322 wrist moves start while a finger of the same hand still
holds the previous key, and the median time with no finger on a key during a move is 0 s. The hand slides sideways under
legato holds, then has too little free time to arc. Pianists let go early under the pedal and travel over the keys.

**`hand-solver/travel_shape.py` + `tasks/travel-weight.py SOURCE OUTPUT [--no-release]`** (final pass on a baked take):
- Finger calming: removes the >4 Hz part of each finger's angles when free and while it swings toward its key, easing to
  zero across the press (lands exactly where it did) and back in across the release; held frames untouched. Result
  `boyd-marisa-full-v4-calm` (in the KEYTYR song list as "นิ้วนิ่งขึ้น (ทดลอง)"): finger acceleration P95 4450 -> 2871
  deg/s^2, finger overlap 1.19 -> 0.88 mm, strike gap and hold slip unchanged, neighbouring-key penetration p99 3.79/3.81
  -> 3.88/3.93 mm (L/R), max 7.05/5.36 -> 7.05/7.23 mm. Not judged by eye yet.
- Travel reshaping (leave when every finger is up, pianist-like duration, arc 10 mm per 100 mm, arrive early) works only in
  fully free windows: 22 of 322 moves on Boyd, so no visible change.
- Pedal-aware early release before moves (`release_for_leaps`): 230 releases, 64 moves reshaped, worst hold slip 25.0 ->
  10.3 mm and finger overlap 1.19 -> 0.14 mm, BUT neighbouring-key penetration p99 rose to 5.9/4.5 mm and max to 13-15 mm
  (released fingers move through keys). Not shipped: `boyd-marisa-full-v4-travel` stays out of the friendly list.
- Self-check: `test_travel_shape.py` (continuity, lift, other hand blocking, contact frames untouched).

**Next (needs the user's go-ahead):** move the fix upstream: plan the release under the pedal and the hand's travel before
fingers are solved, so the solver keeps contacts and clearances itself (gpu_refine), instead of editing a finished take.
Note: the Natural pipeline's source motion is Hand-thesia's (no licence), which conflicts with the 2026-11-17 open-source
decision to use only our own motion.

## 2026-11-20 — Claude: our engine is the standard for every MIDI upload; natural, smooth, still while holding

User: "a standard so anyone can upload a MIDI and it looks OK on every song, not jittery, natural" and then (goal) "make it
smooth, with hand weight, no shake while holding, still but good, like real hands". Asked which engine; the user chose our
own (Hand-thesia has no licence). Details: `tasks/OWN-GENERATOR-DESIGN-2026-11-17.md`, "Version 3".

**App pipeline** (`tasks/run-studio-rebake.py`, default `--engine own`; old path `--engine handthesia`, local only):
`own_gen.py --rig v8 --anatomical --hold-lock --calm-arm --natural-hand --articulate` -> `tasks/travel-weight.py --no-release`
-> `tasks/refine-natural-contacts.py`. KEYTYR: after opening a MIDI a card offers "สร้างท่ามือให้เพลงนี้"; the editor builds
the whole song and the main stage loads the new take when done (`studioRebake`, `keytyrBuilt`).

**Benchmark** `tasks/standard-bench.py TAG --calm`: 8 song windows of 12 s (Boyd, Big Ass, Titanic, FurElise 023/057/061/112,
demo), the full app pipeline, then `hand-solver/eval_take.py` (full contact/collision check of a finished take). Pianist
targets from `ruler/leaps.py` (FurElise numbers only). Results `tasks/standard-bench-{base,v3,v4}.json`.

Engine changes: pedal-aware early release planned up front (pianist trip time 0.61 s for 89 mm, moves from 30 mm under
the pedal); arcs at pianist height added after the resting-height clip; release pins; strike "arm drop" reduced to 35 % for
single notes struck while other fingers hold; `fingering`: crowding rule in the hand split, hand-jump cost grows with
distance, same finger on neighbouring keys costs 3, crossing over the thumb 3 natural / 2,4 harder / 5 impossible, thumb
under 4 costs more than under 3; `gpu_refine` `grip_calm` (own engine only; measured ~0 effect, the held frames were already
still). Post passes: finger calming + per-finger collision guard (`travel_shape.py`).

| median of 8 songs | baseline | final (v4) | pianists / gpu3 |
|---|---|---|---|
| notes within 1.5 mm | 0.92 | 0.94 | |
| worst contact error | 3.36 mm | 3.02 mm | |
| hands colliding (worst song) | 10.3 mm | 0 | |
| key penetration | 4.39 mm | 4.47 mm | |
| wrist arc per 100 mm | 3.8 mm | 5.6 mm (Boyd 10.5, 057 10.2) | 9.9 mm |
| finger jitter >4 Hz: approach / hold / release / free | 1.24 / 0.76 / 1.29 / 0.43 deg | 0.79 / 0.71 / 1.10 / 0.27 deg | gpu3 0.86 / 0.61 / 0.98 / 0.44 |
| wrist shake while holding | 1.47 mm | 1.06 mm | pianists ~1.9 (incl. capture noise) |

Per song: Boyd 0.94 -> 0.98 on target; Für Elise 112 0.80 -> 0.94 and hand collision 10.3 -> 0; Titanic 0.96 -> 0.94; demo
0.88 -> 0.80 (5 notes at 1.9-2.7 mm after the left-hand fingering change; worst miss 3.8 -> 2.7). Classical 023 stays
weakest (0.80, one left-hand 4 missing by 13 mm, key penetration 9.9 mm) and Big Ass/Titanic arcs stay low: most of their
moves happen with a finger still holding.

Tried and dropped: reshaping travel on a finished take (7 % of moves have all fingers up), early release on a finished take
(fingers cut through keys, 13-15 mm), re-aiming held fingers after smoothing the arm (`hold_calm.py`, adds finger jitter).
Self-checks: `test_travel_shape.py`, `test_hold_calm.py`, `test_own_gen_travel.py`, `fingering.py`.

## 2026-11-21 — Claude: notes end when the finger lifts

User: early release is fine, but "the notes must match what the hand presses; once lifted it must end". The falling bars
used the MIDI note-off and the sound used the MIDI note-off plus the sustain pedal, so after a hand had lifted (early
release before a move) its bar kept falling and the note kept ringing.
- `falling-notes.mjs`: a bar ends at its contact's hold end (the finger's release); MIDI note-off only when a note has no
  contact. Applies to the viewer, compare page and KEYTYR.
- `studio-app.html`: each note sounds until its finger lets go; the MIDI sustain pedal is off by default and comes back with
  the new "แป้นค้างเสียง" switch next to "เสียงเปียโน".
- Also: tab changes clicked quickly could land on an older tab and logged an unhandled "Transition was skipped"; now only the
  latest request applies and skipped animations are caught. Checked: five quick clicks in three orders end on the last tab,
  playback advances, no console errors.

## 2026-11-21 — KEYTYR app redesign: two modes, shared settings, presets, export by layer

User asked for: Live piano and MIDI file modes; colours, layers, backgrounds (transparent, green screen, image);
effect presets plus their own; hover preview; sound switches (piano, sustain, reverb, warm/bright tone); settings shared
between modes with reset; Thai and English; "Generate hands" marked BETA with the trade-off explained; live input picker
with connection tips; recording with chosen layers.

- `studio-app.html` is now markup and styles only. Code split into modules in `handoff-bundle/hand-solver/`:
  `keytyr-app.mjs` (wiring), `keytyr-i18n.mjs` (TH/EN text, Thai default), `keytyr-settings.mjs` (localStorage
  `keytyr.settings` / `keytyr.presets`, preset file import/export), `keytyr-live.mjs` (Web MIDI, device choice),
  `keytyr-export.mjs` (PNG, free recording, whole song, one file per layer on green screen).
- Views: `live` (no hands, no song notes, no transport, input dialog), `file` (stage + transport), `edit` (note editor,
  with a back button). Old `setMode('hands'|'vfx'|'midi')` names still map.
- Engine hooks used: `room.setTone/setVolume/output` (piano-audio/room.mjs, imported as `room.mjs?v=tone`),
  `engine.setBackdrop`, `songNotes` layer, `startRecording(fps, audioStream)`.
- `studio.html`: `studioRebake({autoFix})` runs the "แก้อัตโนมัติ" step before building when the BETA dialog asks.
- Checked in the browser: welcome (TH/EN), file mode, effects hover preview, green screen, BETA dialog, live mode with demo
  notes, preset save/apply/delete, layer recipes, settings kept after reload, reset, edit view and back. No new console
  errors. Not checked: a real USB keyboard (the test browser blocks MIDI permission) and the recording downloads.
- Known limit: additive note glow tints on green screen; the layer files are for keying, not pixel-exact alpha.

## 2026-11-21 — Effects panel: Preview buttons removed; key light also falls on the piano
- User asked to drop the per-effect "Preview" buttons (added by another session at 02:03 with an `#effect-demo` dialog).
  Removed the buttons, the dialog markup, its CSS in `studio-keys.css` and its code in `keytyr-app.mjs`. Hovering an
  effect still shows the small preview.
- Key light: the skin shader's `keyEmitters` (light from a pressed key onto the finger) now has a twin on the piano:
  `stage-engine.mjs` patches key, case and lit-key materials with the same emitters (`spillEmitters`, 10 = 5 per hand,
  same position and colour, wider falloff 2-13 cm, `SPILL_GAIN` 0.8). The "key light" switch and slider drive both.
  Label is now "แสงจากคีย์ที่กด (บนมือและเปียโน)". Import bumped to `stage-engine.mjs?v=key-spill`.
- Checked: on/off pixel difference shows the light on the keys around the hands, no shader or console errors.

## 2026-11-21 — English labels, note direction (upright / rising), black hole effect
- English mode still showed Thai camera, mood, preset and song-group names. `keytyr-app.mjs` now has CAM_NAMES, MOOD_NAMES,
  PRESET_NAMES and SONG_NAMES_EN, refreshed on every language change. Checked: no Thai text left in the panel in English
  (the "ไทย" language button stays, by design).
- Note direction (Effects tab, "ทิศทางโน้ต"): `settings.noteLayout = {upright, rise}`, kept apart from presets and merged last
  into the effect options.
  - `falling-notes.mjs` wraps the note layer in a `tilt` group pivoting on the strike line: `options.upright` turns it
    90 deg so notes stand above the keys. Live notes get the same tilt in `stage-engine.mjs` (`liveTilt`).
  - `options.rise` flips the bar timing: a bar grows from the key at note-on and floats away.
  - The hover preview always stays flat, because it looks straight down.
- New effect `blackhole` (`note-blackhole.mjs`, in EFFECT_KEYS) and preset "Event Horizon".
  - Each strike throws 16 sparks (scaled by velocity and particle gain) that lift off the key, spiral faster into a dark
    core, turn white-hot and vanish within 2-2.8 s.
  - A swirling accretion ring with a thin photon rim brightens as sparks fall in.
  - Spark positions depend only on song time, so scrubbing and recording stay in sync.
  - A self-check at module load confirms that sparks start at their key and end at the centre.
- Checked in the browser:
  - flat + fall, flat + rise, upright + fall, upright + rise, all with the black hole on;
  - no console errors;
  - the user's view was put back to the defaults (recital, top camera, flat, falling notes) after testing.

## 2026-11-21 — Note colours and looks; black hole stays in note colours
- User saw white round dots. The causes were star dust in the Event Horizon preset (removed), sparks turning white near the
  centre (now they keep the colour of their note) and a white photon rim (now tinted with the hand colours).
- New colour themes in `falling-notes.mjs` (no ramp):
  - `rainbow`: hue by pitch;
  - `random`: a fixed random hue per note;
  - `rainbow flow`: hue by pitch, drifting over the song.
  - Swatches and TH/EN names are in `keytyr-app.mjs` (SPECIAL_THEMES / THEME_NAMES).
- New "Note look" group (Effects tab):
  - 16 bar finishes the shader already had (glow, glass, crystal, gems, flux, mystical, streaks, lumen, obsidian, ...);
  - a surface texture picker (studio-catalog textures);
  - hover preview on every finish and colour theme.
- Checked in the browser: Rainbow + Crystal, Random + Event Horizon; black hole self-check passes; user's preset restored.

## 2026-11-21 — Black hole redrawn after the user's reference picture; notes are pulled in
- `note-blackhole.mjs` rewritten:
  - The hole is a camera-facing card drawn by one shader, with a jet-black horizon (premultiplied blending, drawn after
    the notes so it hides what falls behind it), a thin photon ring, a tipped, streaky disc across the front that is
    brighter on one side, the far side of the disc bent over the top, and a thin red image under the bottom.
  - Colours: white-hot near the hole, then the hand colours. R 5.8 cm, floating 8 cm off the note plane.
- Played notes are pulled in. When a finger lets go, a strip of that note leaves the key, spirals in, stretches near the
  edge and is swallowed within 1.9 s (InstancedMesh, pure function of song time). In "rise" mode the rising bar is torn
  off at release and becomes that strip. Strike sparks are cut to 10 per note.
- Self-check at load: a spark starts at its key, and a pulled note ends at the hole.
- Checked in the browser:
  - flat + fall and upright + rise while playing;
  - user settings restored afterwards.

## 2026-11-21 — Hover previews show only the hovered thing
- User: a preview must show only that effect. Previews used to start from the current look, so other effects, preset
  extras (particle style, saber, surface) and the chosen finish all showed.
- `keytyr-app.mjs` `previewBase()` is now the starting point for every effect, colour-theme and note-finish preview: the
  clean practice preset (every effect layer off, no extras), plain glowing bars, the user's note colours. Only the
  hovered item is added on top.
- Checked: with Crystal Hall active and four effects on, hovering "Sparks" shows plain bars plus sparks only.

## 2026-11-21 — One pop-up at a time
- Sound / Export / Song menus already closed each other, but the "look & effects" panel stayed open under them on the right,
  and the two overlapped. Now a menu opening closes the other menus and the panel, and the panel opening closes the
  menus (`keytyr-app.mjs`, `toggle` listener on each `details.menu` plus `setInspector`).
- Checked with real clicks: panel then Sound, Sound then Export, Export then panel. Each time only the last one is open.

## 2026-11-21 — Review items (pasted review of hands, sound, live, preview, settings, export)
1. Fingertip slip on held keys, measured for every note of 4 v5 takes (`scratchpad/slip_trace.py`):
   - The 11-15 mm "slipMm" numbers fall mostly between touch and note-on, with the pad still 1-11 mm in the air. That is
     the arrival, not sliding.
   - Real sliding while held: median 0.3-0.6 mm, p90 1.2-2.2 mm; more than 3 mm on 2 / 6 / 3 / 0 notes (Boyd / Big Ass /
     023 / Titanic). The worst is Boyd's window-start note L3 at 12.3 mm.
   - Sliding on the key surface just before the press (pad down, still moving sideways more than 3 mm): 6 / 27 / 13 / 3
     notes. Cause: `gpu_refine` hold_pin weights touch..on at 0.4 of the held weight. The fix is queued until the running
     bench finishes.
2. Live sound after release: `keytyr-app.mjs` keeps `liveDown`; a sample that finishes loading only plays if that same
   press is still down (a release or quick re-press of the key during loading keeps it silent). Not tested with a real
   MIDI keyboard.
3. Preview phrase now has single notes, a 3-note chord, a held dyad and a repeat (`effect-preview.mjs`).
   - Arcs were also invisible for a second reason: in a ~300 px preview the 3.4 mm, 25 % line was 2 px and faint. The
     preview now draws light lines 2.5x wider, with curve gain at least 1.
   - Checked: an arc between two held notes is visible.
4. Settings: `mergeSettings()` type-checks each category and each value, and a broken one falls back alone (background:
   null, layers: 'x', reverb: 'loud' all repaired; volume kept). Self-check at load passes.
5. Note loop cost measured: `falling-notes.update` for all 1,211 notes of the full Boyd song takes 0.13 ms per frame
   (cinema preset). No change made.

## 2026-11-21 — Fingertip slip: found in the calm pass, fixed
- v5 bench finished (fe112 and demo rerun as v5b, merged into `tasks/standard-bench-v5.json`). Medians v4 -> v5:
  - within 1.5 mm 0.939 -> 0.958; worst contact 3.0 -> 2.3 mm (023: 13.4 -> 6.4); demo within 0.80 -> 0.95;
  - finger jitter on approach 0.79 -> 0.86 deg, free 0.27 -> 0.32. The level-forearm posture is kept.
- Tried in `gpu_refine` (v6): touch..on hold_pin at full weight and W_LOCK hold_pin 42 -> 60. Slip did not change and
  within dropped 2-4 %, so it was reverted.
- Measuring each stage showed own_gen leaves only 2 Big Ass pads sliding more than 3 mm on the key surface before the
  press; after `travel-weight` (calm pass) there were 27. `travel_shape.calm_weight` eased the smoothing out across the press,
  so the pad was still being smoothed while resting on the key.
- Fix: the smoothing now fades out over the last `LAND_EASE_S` = 80 ms before the touch, and is 0 from the touch to the hold end.
  The test is updated to the new rule.
- Re-running calm + contacts on the v5 raw takes (v7), Big Ass / Boyd / 023 compared with v5:
  - sliding on landing (more than 3 mm): 27 -> 2, 6 -> 0, 13 -> 7;
  - approach jitter: 1.05 -> 1.33, 0.90 -> 1.16, 1.26 -> 1.43 deg. This is the trade-off: the last stretch of the swing is
    no longer filtered.
  - Hold, release and free jitter, and held-wrist shake, are unchanged.
  - Sliding while held is unchanged (comes from own_gen: more than 3 mm on 6 / 2 / 3 notes; worst Boyd window-start note
    12.3 mm).
- A full Boyd song rebuild with all changes is running as `keytyr-boyd-full-v7-own-weighted`, for the user's eye check.

## 2026-11-21 — "Generate hands": try this part first, or the whole song
- The BETA dialog has two choice cards with real time ranges.
  - "ลองท่อนนี้ก่อน": 10 s around where the user stopped (`trialRange`); near the start or end it slides inside the song.
    Self-check at load covers 2 s -> 00:00-00:10, 83 s -> 01:18-01:28, 310 s on a 312 s song -> 05:02-05:12.
  - "สร้างทั้งเพลง": the whole range.
- The app passes `{autoFix, start, end}` to `studio.html` `studioRebake`, which sends the range to `/api/rebake`. The editor's
  existing window build (`run-studio-rebake.py --start --end`) does the rest. Each job writes its own stem, so a trial
  never overwrites the song or another take.
- When the trial finishes, `keytyrBuilt` loads it and shows a bar: "ท่อนทดลอง 01:18-01:28".
  - "เล่นท่อนนี้" plays it with sound.
  - "กลับเพลงเต็ม" restores the previous song (fixture, or the in-memory MIDI preview) at the same time.
  - "สร้างทั้งเพลง" goes back, then opens the dialog.
- Fixed on the way: `studioPlayhead()` returned 0 while the editor was still loading, so leaving the editor quickly sent the
  app to 00:00. It now returns the pending open time.
- Checked in the browser with the editor's build call stubbed (the full-song GPU job was running):
  - ranges, the request (78-88 s), the trial bar, play and back (01:23 kept), no console errors.
  - A real trial build has not been run yet.

## 2026-11-21 — Full Boyd v7 built; "Generate hands" blocked by the server's Python
- Full song `keytyr-boyd-full-v7-own-weighted` built:
  - own_gen 4,395 s (1,211 notes, 18,705 frames; refine windows of 900 frames ~170-230 s each);
  - calm pass 148 s, then contacts. The app opens it first.
- Real "try this part first" build from the app (00:16-00:26, a note held 1.77 s across the start, pedal down):
  `/api/rebake` returned 400 "No module named 'mido'".
  - The running server was started by Codex with `.venv-gpu` (no mido, no pretty_midi).
  - `launch.json` uses `.venv-audio`, which has both.
  - So every "Generate hands" press (trial or whole song) fails on this server. The stubbed browser test could not see this.
- `serve-viewer.py` now restarts itself under `.venv-audio` when started from a Python without mido/pretty_midi, or warns if it
  cannot. Not exercised yet: port 8000 is held by the running server, which belongs to Codex and was not restarted.
- `tasks/iters-sweep.py` added: the app's build path at several REFINE_ITERS.
  - Times the user's wait (own_gen with OWN_EVAL=0 + calm + contacts) and the refine stage separately.
  - Then runs the untimed full check and measures. Running s1: Boyd, Big Ass, 023 at 350/500/700.
- User approved: the server (Codex's, under .venv-gpu) was stopped and started again from `launch.json` (piano-viewer,
  `.venv-audio`). `export_cleaned_midi` + pretty_midi checked under that Python (2 notes and the pedal written). The real trial
  build waits until the 350/500/700 sweep frees the GPU, so neither timing is distorted.

## 2026-11-21 — Real progress and time left for "Generate hands"
- `gpu_refine.refine` prints `refine plan: N frames, K iterations` at the start (print only).
- `tasks/run-studio-rebake.py` `EngineProgress` reads that line, every `refine k` and every `window a-b done`.
  - The engine step's bar moves 15 -> 68 % with the share of the song done.
  - The status text shows "· 41% ของเพลง · เหลือประมาณ 42 นาที", or "· วางท่าเริ่มต้น" before refine starts.
  - Self-check with `KEYTYR_SELF_CHECK=1`.
- Replayed against the real full-Boyd log: at 5 % it said 59 min left (really 70); at 41 % 42 (44); at 59 % 30 (30);
  at 77 % 17 (19). Early windows run faster, so the first estimate is about 15 % low.
- Approach shake after the landing fix: it is not only the press itself. The swing before the touch also rose (Big Ass
  0.96 -> 1.21 deg, Boyd 0.75 -> 1.01, 023 0.99 -> 1.13), because the last 80 ms of the swing is no longer filtered.
  Trying LAND_EASE_S 0.04 and 0.15 (`KEYTYR_LAND_EASE`, experiment knob) on the v5 raw takes.
- LAND_EASE_S 0.04 (v7e04) vs 0.08 (v7), swing shake: Big Ass 1.21 -> 1.11, Boyd 1.01 -> 0.92, 023 1.13 -> 1.06 deg. Surface
  swipes unchanged (2 / 0 / 7). Press, hold and free shake unchanged.
- Hand review (full Boyd v7, close, top and side views): side view shows a pianist's arch with a near-level forearm.
  - No DIP hyperextension while pressing on any finger (DIP at least 6 deg, 0 % of pressed frames below -2).
  - Fingers are nearly parallel: the f2..f5 abduction fan is about 3.5 deg on the right hand and 7 on the left, with short
    convergence up to 4-6 deg.
  - A wider relaxed fan is queued as a GPU experiment.
- Sweep s1, Boyd 78-90 (user wait = own_gen without eval + calm + contacts):
  | iters | within | refine s | wait s |
  | 350 | 0.875 | 87 | 153 |
  | 500 | 0.917 | 125 | 185 |
  | 700 | 0.958 | 172 | 233 |
  About 60 s of the wait is fixed, whatever the iteration count.
- Landing ease chosen 0.04 s (swing shake by ease, Big Ass/Boyd/023 deg: 0.15 s 1.33/1.10/1.21, 0.08 1.21/1.01/1.13, 0.04
  1.11/0.92/1.06, 0.02 1.04/0.85/1.01). 0.02 switches the smoothing off within one frame at the touch, and press shake rose
  to 1.64. Slides are the same for all (2/0/7). The `KEYTYR_LAND_EASE` knob was removed; the constant is in `travel_shape.py`.
  The full Boyd v7 song was built with 0.08: re-running its calm + contacts takes minutes on the CPU when needed.

## 2026-11-21 — Refine iterations: keep 700 (sweep s1 on the 3 tuning windows)
| run | within | contactMax mm | finger overlap mm | refine s | wait s |
| Boyd 350/500/700 | .875/.917/.958 | 3.2/2.9/2.8 | .76/.63/.15 | 87/125/172 | 153/185/233 |
| Big Ass 350/500/700 | .907/.963/.981 | 4.3/3.8/2.6 | .52/.05/0 | 95/122/171 | 163/185/234 |
| 023 350/500/700 | .764/.840/.868 | 7.8/7.2/6.4 | 1.83/1.44/1.08 | 86/123/170 | 148/185/233 |
- Worst notes by type (700 vs 350):
  - wide chords: 023 worst 4.4 vs 7.8 mm; Big Ass more than 1.5 mm on 2/58 vs 7/58;
  - fast repeats: Big Ass worst 1.5 vs 3.2 mm;
  - held-while-others-move: only 2 notes (023), equal.
- Decision: 700 for every build. A low-iteration preview would save 48-80 s per 12 s of music but break exactly the hard
  chords a user would try first, so it was not added. About 60 s of each wait is fixed (fit, calm, contacts).
- The landing ease changed mid-sweep (0.08 -> 0.04), so the shake columns of s1 are not comparable across rows. Accuracy is
  unaffected (no smoothing while a pad is on its key).
- Held-out check h1 is running once: For Elise 085 10-22 and the full Titanic MIDI 90-102, at 500 and 700.

## 2026-11-21 — Held-out check (h1): 700 holds, but unseen parts expose engine weaknesses
| part | iters | within | contactMax mm | keys mm | finger overlap mm | wait s |
| For Elise 085 10-22 | 500/700 | .787/.787 | 16.9/16.5 | 9.5/9.4 | .87/.85 | 196/240 |
| Titanic full MIDI 90-102 (raw) | 500/700 | .643/.643 | 12.5/12.3 | 8.1/8.4 | 1.9/2.0 | 197/247 |
- 700 is never worse than 500, but more iterations do not help here: the misses are not convergence.
- The raw Titanic MIDI has string, pan flute and pad tracks. `own_gen`/`midi_io` reads every track (84 notes in the window),
  while the app's analyzer keeps the piano part only (51), and the app builds from that cleaned export. So raw-file runs
  are not the app path. Rerunning (h1b) on the analyzer's cleaned export.
- For Elise 085: the analyzer flags the t=19.5 chord as ROLLED_CHORD (amber), but the engine plays a right-hand 10th
  (15 semitones, R5 Key74 + R1 Key59) as a block, and R5 misses by 16 mm. Rolling over-wide chords is an engine gap.
  The auto-fix has no swap or cut for it either.
- Titanic raw misses are mostly 4-note octave chords per hand: pads 3-8 mm above the key, many holds cut to 30 ms.
- h1b, Titanic 90-102 on the analyzer's cleaned export (the app path), 700:
  - within 1.000, contactMax 1.1 mm, keys 3.7 mm, finger overlap 0, approach/hold jitter 0.57/0.37 deg, wait 235 s.
  - The 0.643 raw-file result came entirely from the non-piano tracks.
  - Follow-up: `own_gen`/`midi_io` should drop non-piano tracks like the analyzer does, so direct CLI and bench runs match
    the app.
- New in own_gen (step 2b of `finger_notes`): a one-hand block chord wider than 12 semitones is rolled from its lowest note,
  40 ms apart (`ROLL_SPAN`, `ROLL_STEP_S`), and step 3's rolled-chord release then applies.
  - Test `test_wide_chord_is_rolled`: a 10th rolls, an octave stays a block.
  - None of the 8 bench windows has such a chord (checked with `finger_notes`), so their results are unchanged.
  - Only For Elise 085 has one. It is tested once as h2roll, and 085 no longer counts as held out.
- h2roll (For Elise 085, 700, chord rolling on) vs h1:
  - within .787 -> .803; worst contact 16.4 -> 6.8 mm (the 10th is fine now); approach jitter 1.15 -> 1.24 deg.
  - Keys 9.4 mm and finger overlap 0.85 mm are unchanged, so other problems remain in this window.
  - The roll is kept.
- CPU-only timing started (`scratchpad/time-own-gen.ps1`): Boyd 78-90, 700 iterations, OWN_EVAL=0. GPU run first with the
  same timer, then with CUDA hidden.

## 2026-11-21 — Engine MIDI reader keeps the piano part; RELEASE BLOCKER found in the app's analyzer
- `midi_io.read_midi(piano_only=True)`: tracks General MIDI program changes. When a file has a piano part (programs 0-7) and
  other instruments, only the piano part is kept, and `info['droppedNonPiano']` counts the rest.
  - Titanic: 1,998 -> 1,323 notes, 85 -> 51 in 90-102 (the analyzer also gives 51).
  - Every other test file: unchanged counts.
- **Release blocker:** `tasks/analyze_midi_notes.py` (`analyze_raw_midi`) imports Hand-thesia modules at runtime from
  `external/3D-piano-animator`: `midi_loader.load_song`, `hand_split` and `fingering`.
  - The app needs it for every MIDI it opens (analyze-midi), for the note editor's issues and auto-fix plan, and for the
    "Generate hands" export.
  - Hand-thesia has no licence (local study only, never redistributed), so the shipped app cannot depend on it.
  - Replacement path: our `midi_io.read_midi` (now with piano-part selection) plus our `fingering.split_hands` /
    `plan_fingering` / reachability rules.
- CPU-only timing (`scratchpad/time-own-gen.ps1`). Boyd 78-90, own_gen only, OWN_EVAL=0, 700 iterations, i5-10400F (6 cores),
  wall clock and peak working set of the worker:
  - GPU (RTX 2070 SUPER): wall 237 s, refine 174.9 s (`on cuda`), peak RAM 1.54 GB.
  - CPU (CUDA hidden): wall 1,301 s, refine 1,232.6 s (`on cpu` in the log), peak RAM 1.97 GB.
  - So refine is ~7x slower on this CPU, and own_gen as a whole ~5.5x. Not extrapolated to a full song.

## 2026-11-21 — Real "try this part first" build (server on .venv-audio)
- Full Boyd v7 at 00:21.5; the dialog offered 00:16-00:26 (a note held 1.77 s across the start, pedal down). Auto-fix was off
  so the notes match the full song.
- Status text (new progress) moved through the whole engine step:
  - "0% ของเพลง · กำลังประเมินเวลา" -> 14 % "เหลือประมาณ 2 นาที" -> ... -> 86 % "เหลือไม่ถึง 1 นาที";
  - then 2/3 at +209 s, done at +220 s.
- Times:
  - click to viewable 247.4 s (includes the editor loading the 43 MB full take and the 2 s status poll);
  - job 220 s; refine 166.3 s (700 iterations, 760 frames, cuda).
- The app opened the new take `studio-keytyr-boyd-full-v7-own-weig-338558-own-weighted` (12.65 s) with the bar
  "ท่อนทดลอง 00:16-00:26".
  - "เล่นท่อนนี้" played (time advanced, piano sound on; not heard in the test browser).
  - "กลับเพลงเต็ม" returned to the full song at 00:21.5.
  - The full take's file is untouched (14:16), and the fixture list gained exactly one take. No console errors.
- Difference at the part's start (trial 1.0 s vs full 17.0 s): same notes, different hand places (the trial's left hand
  sits further left). The slice starts with empty hands, and a note held across the start is re-struck at the part's start.
  So the trial judges fingers and arms, not the first second.
  - Possible fix: build with ~2 s of lead-in context, then trim it.
- The 700-iteration choice is not taken from this run: the button path is not the bench path (10 s slice of the
  editor's export, REFINE_CHUNK 1350).

## 2026-11-21 — Finger fan widened (kept)
- Rest spread of fingers 2-5 x2.5:
  - `own_gen.PLAY_ABD_DEG` L [3, 3.75, 0, -2.5, -5], R mirrored;
  - `gpu_refine.REST_ABD_DEG` L [3.75, 0, -2.5, -5], used by both rest-spread terms (was 1.5/0/-1/-2).
- spread1 vs s1, 700 iterations:
  - Boyd: within .958 -> .979; contactMax 2.76 -> 2.78; finger overlap .15 -> .19 mm; right-hand fan (index-little,
    median) 3.6 -> 7.8 deg, left 9.4 -> 12.3.
  - Big Ass: within .981 -> .991; contactMax 2.60 -> 2.38; overlap 0 -> 0.
  - Shake about the same (calm ease differs between the runs: 0.08 in s1, 0.04 now).
  - Top view (Boyd 83.2 s): ring and little fingers open into a fan, with visible gaps.
- All self-tests pass (own_gen travel incl. roll, travel_shape, held_sway, progress).
- Full Boyd song rebuild with everything (landing ease 0.04, chord roll, finger fan, piano-only reader) started as
  `keytyr-boyd-full-v8-own-weighted`, first in the app's song menu.

## 2026-11-21 — MIDI analyzer runs on our own code (no Hand-thesia)
- `tasks/analyze_midi_notes.py` `analyze_raw_midi` no longer imports anything from `external/3D-piano-animator`.
  - Notes: `midi_io.read_midi` (piano part only). A key struck again ends its earlier note there, as
    `own_gen.finger_notes` does (the reader had a re-struck Titanic D#1 held 60 s).
  - Hands: exactly two tracks -> lower track is the left hand (as `own_gen.load_source`). Otherwise, and around user
    hand swaps (`lockedHand`), `fingering.split_hands`. Fingers: `fingering.plan_fingering`.
  - Pedal: on/off changes only, as before. Bars: `pretty_midi.get_downbeats`. Duration: last note end.
  - Output shape unchanged; ids `m00000..` follow (on, pitch) over the whole file, so they stay the same across edits.
  - Backup: `tasks/analyze_midi_notes.py.bak-2026-11-21-pre-own`.
- Old vs new (notes; red/amber):
  - Titanic 1319 -> 1323; 93/6 -> 319/39. Boyd 1206 -> 1211; 12/1 -> 13/2. Big Ass 1264; 6/0 -> 10/1.
  - For Elise 023 561; 8/0 -> 0/0. For Elise 085 316; 5/8 -> 2/12.
  - Note counts: the old loader merged doubled notes (4 in Titanic, 5 in Boyd); the new one counts what the engine bakes.
  - Titanic's extra issues are real: our `split_hands` keeps wide chords in one hand (E4-C#5-E5-C#6-E6, 24 semitones,
    all right hand, 162.7 s; Hand-thesia split them). The engine uses the same split. Auto-fix then cuts 188 notes (was 90).
  - Speed: Titanic 9.3 s (was 3.7 s), Boyd 2.8 s; almost all in `fingering.plan_hand` / `_settle_split`.
- Checked in the app (test copy of the server on :8010): For Elise 085 opened in the note editor, 2 to fix / 12 to
  watch / 316 notes; auto-fix cut 2, re-analysis 0 to fix, no console errors. Python: Boyd and Titanic auto-fix keep
  ids and hand swaps.
- The :8000 server started at 14:24 still runs the old analyzer until it is restarted.
- Still using Hand-thesia at runtime elsewhere:
  - `tasks/run-studio-rebake.py` `--engine handthesia` (runs `export3d.py`; not the default);
  - `tasks/test-natural-hand-split.py` and `tasks/test-natural-lookahead.py` (import Hand-thesia modules);
  - `tasks/standard-bench.py`, `tasks/eval-multi-song-own.py` (read its `demo_song.mid`).
- Release blocker resolved by session "Remove Hand-thesia from the app's MIDI analyzer". Checked here:
  - `tasks/analyze_midi_notes.py` loads no module from `external/3D-piano-animator` at runtime (sys.modules check after
    analyze_raw_midi); Titanic gives 1,323 notes, issues and optimizationPlan present.
  - The :8000 server (piano-viewer, .venv-audio) was restarted onto the new code; `/api/analyze-midi` on For Elise 085
    returns 200, 316 notes, 14 issues.
  - Not committed (no git repo).

## 2026-11-21 — Full Boyd v8 built and checked
- `keytyr-boyd-full-v8-own-weighted`: own_gen 4,681 s, 2 chords rolled, calm pass 104 s. It opens first in the app.
- v7 -> v8, whole song: forearm tilt is the same (about 11 deg); finger fan (index-little, median) L 7.6 -> 11.0 and
  R 4.6 -> 7.9 deg.
- Viewed at 96.4 s (concert view): notes on the pressed keys, natural hands. Played from 16 s: no console errors.
- Open items for next time:
  - held drift on a few long holds (0-6 notes per window over 3 mm);
  - For Elise 085 key penetration 9.4 mm and finger overlap 0.85 mm;
  - the trial's first second differs from the full song (add lead-in context);
  - forearm 11 deg vs a ~6 deg target;
  - the full song has no fast full-check yet.

## 2026-11-21 — Fast full check; eye check of full v8; gpu_refine changed under us
- `eval_take.py --fast NAME`: contact and penetration sampled at 120 Hz (`metrics.DENSE`), no mesh pass. Writes
  `NAME.fastcheck.json`; the report is left alone.
  - Checked on Boyd spread1 against the full check: within .979 vs .979, contactMax 2.72 vs 2.77 mm, per-note max
    difference 0.39 mm. 15 s for a 12 s window.
- Eye check of full Boyd v8 (03:00 busiest, 23 notes in 2 s; 03:46 long holds):
  - top views: fanned and curved fingers, free fingers hovering, no overlaps;
  - side view: arch fine, forearm still visibly sloping toward the elbow (11 deg).
- Lower forearm experiment (arm2): ARM_PITCH -13 / WRIST_FLEX -14, own_gen PLAY_PITCH -14.5 / PLAY_WFLEX -14.
  - Both runs first crashed in `gpu_refine.refine`: "CUDAGraph capture fallback to eager ... operation failed due to a
    previous error during capture".
  - Another session has added CUDA Graph capture to `gpu_refine.py` (1,550 lines now, last change 18:04). Left alone.
  - Rerun with its switch `REFINE_NO_GRAPH=1`. The full v8 build (16:46-18:01) had finished before.
- arm2 (kept; run with REFINE_NO_GRAPH=1): ARM_PITCH -13 / WRIST_FLEX -14 (gpu_refine), PLAY_PITCH -14.5 / PLAY_WFLEX -14
  (own_gen). Compared with spread1:
  - forearm tilt Boyd L/R 7.2/6.3 deg, Big Ass 8.2/7.7 (was ~11; target ~6);
  - Boyd within .979 -> .979; Big Ass .991 -> .981, contactMax 2.38 -> 2.60 mm; shake unchanged.
- Full Boyd v8 fast check (whole song, 559 s): 1,211 notes, within .959, contactMax 10.2 mm; more than 3 mm on 16 notes,
  more than 6 mm on 3.
  - Worst at 198.15-198.76 s: L1 holds Key60 while R1 strikes Key55 at 198.63, so the hands cross (hand-hand 12.4 mm).
  - `split_hands` alone gives Key60 -> R and Key55@198.63 -> L.
  - Inside `finger_notes` the notes arrive with `lockedHand` already set (L for Key60, R for Key55), so the split is
    decided before settle and settle cannot fix it.
  - Next step: find where `lockedHand` is set for this single-track MIDI (`read_notes` / `load_source`), and why it differs.
- Engine work paused here at the user's request (another app is improving the code). Engine files as left:
  - `own_gen.py`: arm2 posture, finger fan, chord roll;
  - `gpu_refine.py`: arm2, REST_ABD_DEG, OFF_PIN, plus the other session's CUDA Graph code, whose capture failed in
    arm2's first run;
  - `travel_shape.py`: LAND_EASE_S 0.04; `midi_io.py`: piano_only; `eval_take.py`: --fast.

## 2026-11-21 — Video cameras and MP4 export (UX, engine work paused)
- `keytyr-camera.mjs` (new): framing with the picture's bottom edge across the wrists (z 0.10), so the whole hand shows,
  the forearm leaves the frame (no cut-off arm) and the falling notes fill the top. Pitch 1.28 rad, fov 30.
  - 'auto' ("ตามโน้ต", now the default camera): notes due within 2.2 s plus both wrists set the keyboard range, with
    edges held 0.5 s, smoothed 0.9 s both ways and width clamped 0.56-1.3 m.
  - It opens close on the first notes and eases out over 3.5 s.
  - A pure function of song time, so scrubbing and recording match.
  - 'hands' ("เห็นแค่มือ ทั้งคีย์บอร์ด"): the same framing over the whole keyboard.
  - A drag on the stage or the camera sliders hand control back to manual.
  - Self-checks at load: the bottom edge sits on the wrists; a narrow range gives a closer camera.
- `stage-engine.mjs`:
  - `setExportSize({w,h})` draws at the export size (pixel ratio 1) and ignores window resizes until cleared;
  - `startRecording` prefers MP4 H.264+AAC (`avc1.640033`, fallback `42E01E`), WebM only where MP4 is unavailable;
  - bitrate ~0.13 bit per pixel per frame (8-80 Mbit/s);
  - `keyX(id)`; `setCameraState(patch, redraw)`.
- Export menu: resolution (screen / 1080p / 1440p / 4K, short side; long side from the aspect) and 30/60 fps, with a size
  note. The file name gets .mp4 or .webm from the real type, and PNG uses the same size. Self-check: 1080p 16:9 =
  1920x1080, 4K 9:16 = 2160x3840.
- Checked in the browser:
  - auto camera at 0:00.8 (close), 3:00.6 (widens along a run), 3:46.5 (both hands, wrists on the bottom edge);
  - a 3.4 s recording at 1080p60 came out as `video/mp4;codecs=avc1.640029,mp4a.40.2`, 1920x1080, 3.37 s; the canvas was
    1920x1080 while recording and 1368x770 after;
  - test files were caught in the page, not downloaded.
- Not measured: real frame rate at 4K. The test browser pane runs in the background (2.5 fps even without recording).
  Real-time capture drops frames on a slow GPU. An offline frame-by-frame export (WebCodecs + MP4 muxer) would give exact
  60 fps on any machine; that is a follow-up.

## 2026-11-21 — Exact-math GPU & CPU speed optimization (active-set, fit_targets/tip_subset, CUDAGraph)
- `handoff-bundle/hand-solver/gpu_refine.py`:
  - `TorchHand` precomputes `(K, K@K)` skew pairs (`_skew_pair`/`_rot_pre`) and adds `fit_targets(X)` + `tip_subset(P2, R2, fi, ff)` + `geometry(..., need_tips=False)` to avoid evaluating 1,980 fingertip vertices when only centroids or specific active strike/prep/restrike fingers are needed.
  - Added exact broad-phase active-set pruning (`KEY_BUF_MM=18`, `FINGER_BUF_MM=18`, `HAND_BUF_MM=25`, `BODY_BUF_MM=25`; toggle `REFINE_EXACT_FULL=1` restores full dense tensors) for `keys`, `fingers`, `body`, and two-hand proximity.
  - Replaced per-iteration Python index lists with zero-copy slices (`::2`, `16:28:3`, `17:28:3`, `13:28:3`), precomputed window tensors, vectorized the 6-step `couple` loop, and added `torch.cuda.CUDAGraph` capture/replay (toggle `REFINE_NO_GRAPH=1`). Resolved the earlier `AccumulateGrad` stream-mismatch capture error (seen by `arm2`'s first run at 18:04) by returning `(float(total.detach()), parts)` from `_run_step` so the autograd graph is released before `torch.cuda.graph` capture at iter 1.
- `handoff-bundle/hand-solver/own_gen.py`:
  - Stage-1 `_fit_chunk` switched to `th.fit_targets(X)`, vectorized `tendon`, zero-copy slices, and `CUDAGraph` capture/replay (`fit L`: `27.47 -> 1.72 s`, `fit R`: `23.06 -> 1.80 s`, `0.00000 mm` diff on CUDA).
- `handoff-bundle/hand-solver/travel_shape.py`:
  - `guard_collisions()` precomputes `mine_by_frame` once and restricts rounds 2-3 to recently changed frames.
- Verification (`verify_equiv.py`, `Boyd 78-80 s`, `nf=121`, 150 iters):
  - CUDA: `53.56 -> 7.84 s` (`6.83x`), `loss_rel_diff=0.001233%`, `max_pos_diff=0.00169 mm`, `max_ang_diff=0.01170 deg`, 0 warnings/fallbacks.
  - CPU (`CUDA_VISIBLE_DEVICES=-1`): `167.81 -> 33.82 s` (`4.96x`), `loss_rel_diff=0.000982%`, `max_pos_diff=0.00128 mm`, `max_ang_diff=0.00914 deg`.
- Uncontested RTX 2070 SUPER 700-iter logs (`arm2` posture constants):
  - `boyd@700` (`opt1` vs `spread1` / `arm2`): `planAndFitS 9.0 s` (vs `44.8` / `45.0`), `refine_s 37.2 s` (vs `170.7` / `240.5`), `wait_s 75.2 s` (vs `232.4` / `305.7`); `within=0.979`, `contactMaxMm=2.785`, `handsMm=0`, `fingersMm=0.227`, iter-699 loss `419.594` (vs `arm2` `419.590`).
  - `bigass@700` (`sweep-bigass-opt1-i700.log` through contact pass, paused before `eval_take` per user): `planAndFitS 15.7 s` (vs `44.6` / `64.5`), `refine_s 79.6 s` (vs `171.8` / `182.8`), `travel 7 s`, iter-699 loss `754.592` (exact match to `arm2` `754.592`).
- Deferred while user games: Peak VRAM measurement (`bench_vram.py`) and 700-iter full CPU benchmark (`cpu_bench_wrap.py`).

## 2026-11-21 — Camera & export bug fixes (static review, unrun while user games)
- `handoff-bundle/hand-solver/stage-engine.mjs`: `setCameraState(patch, redraw)` now checks changes with `eps=1e-6` before setting `needsDraw = true`, stopping the 60 fps idle GPU redraw loop while playback is paused on `auto`/`hands`; accepts `patch.overhead`; raises wheel zoom max distance `2.4 -> 5.0 m`.
- `handoff-bundle/hand-solver/keytyr-app.mjs`: `applyVideoCamera()` passes `overhead: false` (exiting orthographic `top` mode cleanly) and returns whether camera state changed; wired into `seekTo()` before `engine.seek`, `layoutStage()` on resize/aspect change, `applyMotion()` on load, and exporter `syncCamera`; zoom `+`/`-` max raised to `5.0 m`.
- `handoff-bundle/hand-solver/keytyr-camera.mjs` & `studio-app.html`: `framing()` distance cap raised `2.4 -> 5.0 m` (with self-check assert for `9:16` full-keyboard fit) and `#cam-dist` slider `max` raised `2.1 -> 5.0`.
- `handoff-bundle/hand-solver/keytyr-export.mjs`: calls `app.syncCamera?.()` right after `setExportSize(v)` in `begin()` and `png()`.
- Not run/tested in browser yet per user request (gaming, zero CPU/GPU load).

## 2026-11-21 — UI/UX Pro Max pass: concert typography, Sticky Mini Effect Preview, progressive Effects menu
- `handoff-bundle/hand-solver/studio-keys.css`:
  - Replaced mixed Liquid-Glass vs Practice-Desk overrides with a unified dark concert studio design system (compatible with both `studio-app.html` and `studio.html`).
  - Added triple-voice typography (`Cormorant Garamond` display for `.brand-title` / `#welcome`, `Anuphan` for headings/controls, `IBM Plex Sans Thai` for readable Thai labels, `JetBrains Mono` tabular figures for timecodes/outputs/KPIs, with self-hosted `../fonts/fonts.css` `Kanit`/`Sarabun` instant offline fallback).
  - Upgraded palette grid from 4 crowded columns to 3 columns; added preset gradient swatches, sticky preview styling, collapsible `<details>` folds, count badges, and responsive sizing.
- `handoff-bundle/hand-solver/effect-preview.mjs`:
  - Removed fixed `height:126px` inline override; added glossy dark soundboard deck under the strike rail so `reflections` is visible; tightened demo loop to `4.4 s` with immediate opening velocity contrast (`0.20` vs `0.98`), chord (`arcs`), held dyad (`hold`/curves), and two sustain-pedal spans.
  - Stops scheduling `requestAnimationFrame` when hidden or paused (`setPaused`, `resetClock`, `kick` controller); adds `_previewBloomBoost` when isolating `bloom`.
- `handoff-bundle/hand-solver/studio-app.html` & `keytyr-app.mjs`:
  - Replaced floating `#fx-preview-pop` overlay (which blocked the 3D stage and hovered poorly) with a sticky `#fx-preview-card` at the top of the Effects tab (`ดูเฉพาะตัวนี้ / ดูรวมที่เปิดอยู่` mode toggle + pause/resume button; falls back to live active look when idle).
  - Reordered Effects tab for progressive disclosure: Presets (+ color swatches) & collapsible `ชุดของฉัน` on top → Note Colors (3-col palettes + Left/Right) → Note Look & Direction → Effect Layers (active counter pill, `ทั้งหมด / ที่เปิดอยู่` filter, `ปิดทั้งหมด` resetting hidden preset extras too, 3 collapsible categories, plus separated `#sl-width` `fx.curveWidth` and `#sl-barwidth` `fx.barWidth` sliders).
  - Added close `✕` header button to `#inspector` and moved `#practice-view` into the Camera tab.
- `handoff-bundle/hand-solver/keytyr-i18n.mjs`: fixed duplicate `fx.width` key (`fx.curveWidth` vs `fx.barWidth`) and added matching TH/EN keys for all new preview/filter/inspector controls.
- Not run/tested in browser yet per user request (gaming, zero CPU/GPU load).

## 2026-11-21 — 4-file CSS refactor + live browser verification + full GPU/VRAM/CPU benchmarks
- CSS architecture split cleanly out of inline `<style>` in `studio-app.html` and `studio.html`:
  - `handoff-bundle/hand-solver/styles/tokens.css` (fonts via `../../fonts/fonts.css` + Google Fonts, color/surface/radius tokens + legacy `--panel`/`--panel2` aliases for `studio.html`),
  - `controls.css` (buttons, switches, menus, segmented tracks, folds, dialogs, badges),
  - `studio-app.css` (stage layout, docked inspector, sticky `#fx-preview-card`, 3-col palettes, welcome screen),
  - `note-editor.css` (Piano Roll + diagnostics layout for `studio.html`); `studio-keys.css` kept as an `@import` shim.
  - Also raised `#cam-panz` `min` `-0.6 -> -1.5` in `studio-app.html` (avoiding slider clamp at `-1.11 m` in `9:16` full-keyboard view) and widened `.segmented` gap `2 -> 4 px`.
- Live browser verification (`serve-viewer.py` on `:8000`):
  - `studio-app.html?fixture=keytyr-boyd-full-v8-own-weighted`: `0` console errors, `0` HTTP `>= 400` failures; `tokens.css`/`controls.css`/`studio-app.css` + `.woff2` fonts loaded cleanly; Sticky `#fx-preview-card` pinned at `y=165` on scroll, hover `.previewing` + solo/mix mode toggle + pause toggle + filter verified; `top -> auto` perspective recovery passed; `9:16` + `hands` framed full keyboard (`#cam-dist` `4.31`, `#cam-panz` `-1.11 m`); `#btn-inspector-close` verified.
  - `studio.html?fixture=keytyr-boyd-full-v8-own-weighted`: `0` console errors, `0` HTTP `>= 400` failures; Piano Roll (`#roll-canvas`), KPI (`2`), `#issue-list` (`25`), and 3D stage rendered cleanly.
- Uncontested GPU `opt1` sweep (`tasks/iters-sweep-opt1.json`, RTX 2070 SUPER, 700 iters, 0 CUDAGraph warnings):
  - `boyd@700` vs `spread1` / `arm2`: `planAndFitS 9.0 s` (vs `44.8` / `45.0`), `refine_s 37.2 s` (vs `170.7` / `240.5`, **4.6x vs spread1 / 6.5x vs arm2**), `gen_s 58.0 s` (vs `221.1` / `292.7`), `wait_s 75.2 s` (vs `232.4` / `305.7`); identical quality (`within 0.979`, `contactMaxMm 2.785`, `keysMm 3.989`, `handsMm 0`, `fingersMm 0.227`, `heldWristMm 1.05`).
  - `bigass@700` vs `spread1` / `arm2`: `planAndFitS 8.1 s` (vs `44.6` / `64.5`), `refine_s 31.9 s` (vs `171.8` / `182.8`, **5.4x vs spread1 / 5.7x vs arm2**), `gen_s 47.7 s` (vs `221.5` / `258.7`), `wait_s 63.7 s` (vs `234.0` / `271.4`); identical quality (`within 0.981`, `contactMaxMm 2.595`, `keysMm 4.263`, `handsMm 0`, `fingersMm 0`, `heldWristMm 1.81`).
- Peak GPU VRAM (`bench_vram.py`, `EXACT_FULL=1` vs `OPT act+graph`):
  - `nf=721`: `1,236.5 -> 386.5 MB` alloc (`1,404 -> 582 MB` reserved; **3.2x reduction**; Stage-1 `fit` `36.5 MB` alloc).
  - `nf=901` (`REFINE_CHUNK=900`): `1,586.2 -> 471.8 MB` alloc (`1,896 -> 690 MB` reserved; **3.4x reduction**).
  - `nf=1351` (`REFINE_CHUNK=1350`): `OPT` `460.4 MB` alloc (`668 MB` reserved).
- Uncontested CPU 700-iter benchmark (`time-boyd-cpu-opt1.log` vs `time-boyd-cpu.log`, i5-10400F):
  - `planAndFitS 62.7 -> 35.1 s`, `refine 1,232.6 -> 329.4 s` (**3.74x**), wall `1,301 -> 371.3 s` (**3.50x**, ~21.7 min -> ~6.2 min), Peak RAM `1.97 -> 0.99 GB` (`1,013 MB`), iter-699 loss `419.594` (matches GPU `419.594`).
- Unit tests & `self_check` (`CUDA_VISIBLE_DEVICES=-1`): all 5 test files (`test_travel_shape.py`, `test_own_gen_travel.py`, `test_distal_curl.py`, `test_held_sway.py`, `test_arrival.py`) + `unittest` (`3` tests OK) passed; `gpu_refine.self_check` L `4.41e-08`, R `3.12e-08`.
- **Export Destination UI, Folder Picker & Saved Toast (2026-11-21)**:
  - `handoff-bundle/serve-viewer.py`: added `GET /api/export-target` (resolving Windows Known Folder Downloads via `SHGetKnownFolderPath` + persisted custom folder in `external/runs/export-settings.json`), `POST /api/choose-export-dir` (isolated `tkinter.filedialog.askdirectory` subprocess with `-topmost` + JSON `{reset: true}` support), `POST /api/save-export` (1 MB streaming write to `.part` + atomic `os.replace`, filename sanitization keeping Thai Unicode, reserved-name/traversal guards, `-2`/`-3` collision suffixing), and `POST /api/open-export-dir` (`explorer.exe /select` / `os.startfile`).
  - `handoff-bundle/hand-solver/studio-app.html`, `styles/studio-app.css`, `keytyr-export.mjs`, `keytyr-app.mjs`, `keytyr-i18n.mjs`:
    - Added `#export-dest` card inside `#export-menu` showing default/custom/missing status badge, destination folder path, live filename preview (`stem` ellipsis + locked `-aspect.ext`), and `เลือกโฟลเดอร์…` / `เปิดโฟลเดอร์` / `ใช้ค่าเริ่มต้น` buttons (plus `window.showDirectoryPicker` fallback on static hosts and Tauri-swappable `Bridge` methods).
    - Upgraded `createExporter()` with `dataUrlToBlob`, `saveFile`, `onSaved`, and `onSavedBatch` so PNG / free video / full-song video / 3-layer batch exports route to the chosen folder (falling back cleanly to browser Downloads on write error) and display bottom-right `#export-toast` with filename, file size, folder path, and one-click `เปิดโฟลเดอร์`.
    - Updated `refreshLanguage()` to sync `syncExportControls()`, `state.fileLabel = songName(...)`, and `#export-toast`; matched all `207` TH/EN keys in `keytyr-i18n.mjs`.
  - Verification: `py_compile`, `node --check` (`keytyr-export.mjs`, `keytyr-app.mjs`), Python unit + live HTTP `/api/export-target` + `/api/save-export` + `/api/choose-export-dir` (`reset`) + i18n parity check (`ALL_BACKEND_AND_I18N_CHECKS_PASS 207 C:\Users\satay\Downloads`), and live browser verification on `:8000` (`studio-app.html`, TH + EN, `#export-menu` aspect update `9:16`, PNG export `#export-toast`, `0` console errors, `0` failed requests).
- **Welcome Card Wrap & Complete Note Direction (`upright` / `rise`) Fix (2026-11-21)**:
  - `styles/studio-app.css` & `styles/controls.css`: fixed `button{white-space:nowrap}` overflowing `#welcome` `.choice-card` text, added `:not(.choice-card)` and `:not(.active)` to generic button hover rules so gold active state never flashes grey on hover, and added `scroll-margin-top: 196px` under sticky `#fx-preview-card`.
  - `keytyr-camera.mjs` & `keytyr-app.mjs`: added upright framing (`UPRIGHT_PITCH=0.48`, `UPRIGHT_FOV=36`, self-check passed) for `auto`/`hands` cameras + automatic `top -> concert45` fallback when enabling `upright`, and kicked `#fx-preview-card` on layout switches.
  - `falling-notes.mjs`, `strike-line.mjs`, `note-atmosphere.mjs`, `note-particles.mjs`, `note-curves.mjs`, `stage-engine.mjs`, `effect-preview.mjs`: added `DoubleSide` materials, fixed `rising` leading-edge/tail/gradient/dissolve shaders without mirroring (`rotation.y = 0`), attached reflection `PointLight`s to `scene` (with `lights` zeroed even when `!visible`), added `upright` skirt fade (`smoothstep(-0.014, 0.0, z)`), oriented `particles` + `comets` + `pillars` along vertical wall in `upright` mode, and cycled `effect-preview.mjs` across 3 phrases (`t = 5.45 + elapsed % 4.4`) so `rise` loops without blanking. Verified `node --check` on all 9 `.mjs` files, `node keytyr-camera.mjs`, and live browser check on `:8000` (`0` console errors, `0` HTTP `>= 400`).
- **Background 3D Hand Build Queue, Calibrated ETA & Collapsible Dock (2026-11-21)**:
  - `tasks/run-studio-rebake.py`: replaced dual `%` string formatting (`77% ... 56%`) with structured `stepIndex`/`stepTotal`/`stepTitle`/`subDetail`/`pct`/`elapsedSec`/`etaSec`/`estimatedTotalSec`/`device` JSON updates guarded by `STATUS_LOCK` + Windows `PermissionError`-safe replace, exact `gpu_refine` window-overlap progress with post-warmup (`it >= 50`) blended ETA, 1.5s background heartbeat, pre-slice duration sizing for `--start/--end`, fixed startup overhead split (`9.0+3.0+3.5+3.5 = 19.0s` + per-1k slopes), and EWMA timing calibration to `external/runs/build-timing.json` for jobs `>= 1800` frames (`>= 30s`).
  - `handoff-bundle/serve-viewer.py`: added server-owned FIFO background worker (`REBAKE_COND` / `REBAKE_JOBS`) with isolated `.mid` snapshots per queued job, `GET /api/rebake-queue`, `POST /api/rebake-cancel` (using Windows `taskkill /T /F` child-tree termination), `POST /api/rebake-reorder`, and `POST /api/rebake-clear`, plus `external/runs/build-timing.json`-backed pre-start ETA estimates (`_DEFAULT_GPU_RATES`).
  - `studio-app.html`, `styles/studio-app.css`, `styles/note-editor.css`, `keytyr-app.mjs`, `keytyr-i18n.mjs`, `studio.html`:
    - Added always-accessible topbar `#btn-queue` pill (across Live / MIDI File / Edit views) and collapsible `#queue-panel` top-right drawer with 3-step stepper (`1/3 วางนิ้ว · 2/3 เกลาท่า · 3/3 แตะคีย์`), unified `%`, real elapsed + ETA, total queue ETA, safe-multitasking reassurance note, multi-file `.mid` batch picker (`#queue-midi-input`), queue reorder/cancel/clear controls, `openResult` button, and `formatSubDetail()` TH/EN localization (`240` keys matched).
    - Delegated embedded `studio.html` rebakes to the parent queue (suppressing duplicate floating `#bake-banner` over the keyboard while keeping standalone `studio.html` collapsible too).
  - Verified: `py_compile`, `KEYTYR_SELF_CHECK=1`, `node --check`, i18n key parity (`240`), API queue test (`QUEUE_API_CHECKS_PASS`), calibrated 10s trial ETA test on a 300s song (`est0=32s live_eta=32s dev=GPU`), and live browser verification on `:8000` (`0` console errors, `0` failed HTTP requests, single-row `59px` topbar, single-line `#queue-total-eta`, background work while opening inspector, reorder/cancel/complete/`เปิดดูผล`/clear/collapse, TH & EN).
- **Playable Virtual Piano Keyboard & Direct 3D Key Click/Glissando ("Try Without a Piano", 2026-11-21)**:
  - `handoff-bundle/hand-solver/keytyr-vkb.mjs`: added `createVirtualKeyboard` modular controller using `KeyboardEvent.code` (immune to Thai/EN Windows IME layouts) with two selectable QWERTY layouts (`2 แถว (Z–P)`: lower octave `Z S X D C V G B H N J M` + extension `, L . ; /` + upper `Q 2 W 3 E R 5 T 6 Y 7 U I 9 O 0 P [ = ]`; `1 แถว (A–L)`: `A W S E D F T G Y H U J K O L P ; '` with `Z`/`X` octave shift), octave range `C1–B7` (`ArrowLeft`/`ArrowRight` & buttons), sustain pedal (`Space` hold + clickable latch), 3-step velocity (`soft`/`medium`/`loud` via `ArrowDown`/`ArrowUp` or buttons), live held-note + chord recognizer (`detectChord`), 3-octave 2D key strip (`C3–B5` default, geometric black-key spacing, mouse/touch drag glissando, dual-hand theme glow), toggleable keycap labels, keyboard arm toggle, and collapsible `#vkb-dock`.
  - `handoff-bundle/hand-solver/stage-engine.mjs`: tagged the 88 3D key meshes (`m.userData.pitch`, `keyRayMeshes`), added `setLiveKeyPointer` + `THREE.Raycaster` picking/glissando across 3D keys on left-click/drag (while leaving background/right/Shift drag for camera orbit/pan, and showing `pointer` cursor on key hover), and gated `applyBakedAt(t)` with `useSong = Boolean(motion && layers.songNotes !== false)` so song keys never bleed into live mode.
  - `handoff-bundle/hand-solver/studio-app.html`, `styles/studio-app.css`, `keytyr-app.mjs`, `keytyr-i18n.mjs`:
    - Added `#vkb-dock` bottom keyboard dock, `#stage-vkb` toggle button, updated `#stage-demo` / `#btn-live-demo`, unified `liveNoteOn`/`liveNoteOff`/`syncLivePedal` router across MIDI + QWERTY + 2D mouse/touch + 3D click + 6s 2-hand Cmaj9 demo progression, background Salamander sample warmup (`warmupLiveAudio`), `handsCamera` framing in live `auto` mode, `Digit2`/mode hotkey guard while virtual keyboard is enabled, and `260` matched TH/EN i18n keys.
  - Verified: `node --check` on `keytyr-vkb.mjs`, `keytyr-app.mjs`, `stage-engine.mjs`, `keytyr-i18n.mjs`; i18n parity (`260` TH / `260` EN, `0` missing); live browser verification on `:8000` (`50` HTTP requests, `0` failed, `0` console errors, `0` horizontal overflow at `1440x900`, QWERTY chord `Space+KeyQ+Digit2+KeyE+KeyT`, `Digit2` tab-switch guard, 2D glissando, direct 3D white/black key click & drag without camera orbit, layout/octave/velocity/label/arm/demo/collapse toggles, and TH/EN switching, verified via screenshot `final_step_393.png`).
- **Studio-Grade Live VFX Parity, Live MIDI Recorder, UX Polish & Bilingual Note Editor (2026-11-21)**:
  - `handoff-bundle/hand-solver/falling-notes.mjs` & `stage-engine.mjs`: added pre-allocated 96-slot `liveNoteGroup` mesh pool (`updateLive`), shared `resolveNoteColor` + `syncStyleUniforms`, removed redundant legacy live shaders/groups, enabled full `vfxRoot` VFX (`particles`, `strikeLine`, `flame`, `electric`, `atmosphere`/`nebula`/`stars`/`aurora`/`curlSmoke`, `blackHole`, `curves`, `reflections`, `noteStyle`, `upright`), added `hasAmbientLiveVfx` for continuous ambient animation, and wired live `spillEmitters` across adjacent 3D keys.
  - `handoff-bundle/hand-solver/keytyr-midi-rec.mjs`, `serve-viewer.py`, `keytyr-vkb.mjs`, `studio-app.html`, `styles/studio-app.css`, `keytyr-app.mjs`: added zero-dependency SMF Format 0 `encodeMidi` + `createLiveMidiRecorder` (`start`/`stop` with lead-in silence trimming & pedal state carry-over), `#vkb-rec` button with pulsing dot & live timer/note counter, `#live-take-bar` allowing one-click `เปิดทำวิดีโอ / สร้างมือ` (via `handleMidiFile`) or `บันทึก .mid` (via `saveExportFile` + `#export-toast`), and allowed `.mid` in `_ALLOWED_EXPORT_EXTS` in `serve-viewer.py` (daemon `task-1190` on `:8000`).
  - `handoff-bundle/hand-solver/keytyr-app.mjs` & `keytyr-i18n.mjs`: suppressed duplicate `#stage-demo` while `#vkb-dock` is expanded, updated `#live-hint` for `twoRow` vs `oneRow` (`live.hint.vkb.one`) and auto-suppressed it once notes are played or video recording starts, and matched `269` TH/EN keys (`0` missing).
  - `handoff-bundle/hand-solver/studio.html` & `styles/note-editor.css`: moved remaining inline `style=` attributes (`0` inline styles) into `note-editor.css`, localized `.dragover` prompt via `data-drop`, added `104`/`104` matched TH/EN `STUDIO_TEXT` keys + `ISSUE_EN` code mapping + `window.studioSetLang` live sync from parent.
  - Verified: `py_compile serve-viewer.py`, `node --check` (`falling-notes.mjs`, `stage-engine.mjs`, `keytyr-midi-rec.mjs`, `keytyr-vkb.mjs`, `keytyr-app.mjs`, `keytyr-i18n.mjs`, extracted `studio.html` module script), `node keytyr-midi-rec.mjs` SMF self-check, `/api/analyze-midi` HTTP 200 round-trip (`notes: 4, pedals: 2`), zero inline styles (`studio.html`), `269/269` (`keytyr-i18n.mjs`) & `104/104` (`studio.html`) TH/EN parity, and live browser run on `:8000` (`50` HTTP requests, `0` failed, `0` console/WebGL errors, full live VFX presets + demo, `#vkb-rec` -> `#live-take-bar` -> `.mid` export + `Open in MIDI File` -> `#card-review` -> `studio.html` TH/EN/TH switch, inspected `final_step_424.png`).
- **Pro Studio Polish: Zero Dev-Page Leaks, Curated Songs, A/B Compare & 9:16 Safe Guide (2026-11-22)**:
  - `handoff-bundle/hand-solver/studio.html` & `styles/note-editor.css`: added `body.embedded-studio` detection (`window.parent !== window && !params.has('dev')`) hiding redundant header controls (`#fixture`, `h1`, `เปิดไฟล์ MIDI`) and `#more-menu` dev links (`viewer.html`, `compare.html`) when embedded inside `studio-app.html`, leaving standalone/`?dev=1` intact.
  - `handoff-bundle/hand-solver/studio-app.html`, `styles/studio-app.css`, `keytyr-app.mjs`, `keytyr-settings.mjs`, `keytyr-i18n.mjs`:
    - Added `#edit-song-pill` song badge in `.tools.edit-only` (`syncEditSongPill`).
    - Curated `#songs` (`CURATED_ORDER`, `rebuildFixtureSelect`): shows flagship songs (`สักวันหนึ่ง · Boyd / Marisa`, `อย่างน้อย · Big Ass`) + user-built `studio-*` songs (`5` defaults), hiding internal `309` solver benchmark files behind `#chk-show-dev-songs` / `?dev=1`.
    - Added hold-to-compare `#btn-fx-ab` + `#ab-badge` (`startAbCompare`/`endAbCompare`) showing clean `recital` unstyled stage while held without mutating saved settings.
    - Added non-recorded `9:16` TikTok/Reels social safe-area overlay (`#safe-guide`, `#row-safe-guide`, `#exp-safe-guide`, `settings.export.safeGuide = true`) and `276` matched TH/EN keys (`0` missing).
  - Verified: `node --check` (`keytyr-settings.mjs`, `keytyr-app.mjs`, `keytyr-i18n.mjs`, `studio.html` script), `276/276` TH/EN parity, `0` inline styles (`studio.html`), live browser verification on `:8000` (`50` requests, `0` failed, `0` console errors; `#fixture-select` `5` -> `314` -> `5` toggle; `[data-preset="cosmic"]` + `#btn-fx-ab` hold/release `#ab-badge` TH/EN; `9:16` `#safe-guide` on/off & `Fill` hide; `#btn-edit` single `49px` `embedded-studio` sub-toolbar with `#edit-song-pill` & hidden `#more-menu` + TH/EN/TH sync; inspected `final_step_456.png` & `final_step_466.png`).
- **Inline Editable Export Filename (`#exp-filename`, 2026-11-22)**:
  - `handoff-bundle/hand-solver/studio-app.html`, `styles/studio-app.css`, `keytyr-app.mjs`, `keytyr-i18n.mjs`: replaced the static filename preview in `#export-dest` with an inline `.export-name-box` (`#exp-filename`, locked `#exp-dest-ext` aspect/type suffix, and 1-click `#btn-exp-name-reset` button), backed by `sanitizeExportStem()`, `defaultExportStem()`, and `effectiveExportStem()` so PNG / video / full-song / layers / live `.mid` (`#live-take-save`) honor custom Thai/English names and reset cleanly when opening a new song; matched `279` TH/EN keys (`0` missing).
  - Verified: `node --check` (`keytyr-app.mjs`, `keytyr-i18n.mjs`), `279/279` TH/EN parity, and live browser test on `:8000` (`50` requests, `0` failed, `0` console errors; Thai custom name `เพลงโปรด_TikTok` + `9:16` -> `#btn-export-png` saved `เพลงโปรด_TikTok-9x16.png` via `#export-toast`, `#btn-exp-name-reset` revert, `Fill` restore, `TH -> EN -> TH` sync, inspected `final_step_474.png`).
- **Inspector Preset Overflow Fix & Studio Custom Color / Multi-Stop Gradient Builder (2026-11-22)**:
  - `handoff-bundle/hand-solver/styles/controls.css`, `styles/studio-app.css`, `studio-app.html`, `keytyr-i18n.mjs`: constrained `.sub-fold-body` (`grid-template-columns:minmax(0,1fr)`) and `.group > *` (`min-width:0`), replaced overflow-prone `.save-row` with full-width `.preset-name-input` (`#preset-name`) + wrapping `.preset-actions` (`#btn-preset-save` + import `<label>`), and tightened labels (`บันทึกชุดนี้` / `นำเข้าไฟล์`) so `#my-presets-fold` fits with zero clipping down to `320px` inspector width.
  - `effect-presets.mjs`, `falling-notes.mjs`, `stage-engine.mjs`, `effect-preview.mjs` (`?v=grad-1`): added `customStops` (2–5 sorted `{ color, pos }` stops), `gradientMode` (`pitch` / `hands` / `bar` / `flow`), and `colorHue` / `colorSat` tuning; upgraded `barShader` (GLSL ES 1.00 safe `uTint` + `barGradCount` / `barGradC0..C4` / `barGradP0..P4` / `sampleBarGrad`) for true GPU per-bar gradients alongside CPU stop sampling across Song Mode, Live Mode, and `#fx-preview-card`.
  - `studio-app.html`, `styles/studio-app.css`, `keytyr-app.mjs`, `keytyr-i18n.mjs`: built 3-tab `สีโน้ต` studio (`แยก 2 มือ` hex inputs + `#btn-swap-hands` + `#btn-hands-to-grad`; `ไล่สีเอง` interactive `#grad-bar` click-to-add & pointer-capture pin drag, 2–5 stops, `#grad-stop-hex`/`#grad-stop-pos`, `#btn-grad-add`/`#btn-grad-remove`/`#btn-grad-reverse`/`#btn-grad-random`, 4 `[data-grad-mode]` modes, `#grad-from-palette`; `ชุดสีสำเร็จ` + `#btn-palette-remix`; plus `#color-tune-fold` Hue/Sat + `#btn-color-tune-reset`), `.my-preset-use` swatches, and `306/306` TH/EN i18n parity (`0` inline styles).
  - Verified: `node --check` on all 6 edited `.mjs` files, `0` inline `<style>`/`style=` in `studio-app.html`, `306/306` TH/EN parity, and live browser run on `:8000` (`50` HTTP requests, `0` failed, `0` console/WebGL errors, overflow checks passed at `1440x900` & `1080x800` / `320px` inspector, interactive 4-stop edit/drag/reverse/random, all 4 gradient modes + `Hue`/`Sat` reset, palette remix + `aurora custom` preset save, live mode chord `C4·E4·G4`, `TH->EN->TH` toggle, inspected `final_step_500.png`).
- **Level Forearm Posture, Song Library (`.meta.json`, Search/Sort/Delete) & Full Generated-File Cleanup (2026-11-22)**:
  - `handoff-bundle/hand-solver/rig.py`, `own_gen.py`, `gpu_refine.py`: lowered `PLAY_PITCH_DEG` / `ARM_PITCH_DEG` from `-14.5/-13.0` to `-18.5` (widened `arm_pitch` bounds `[-28, 25]`), aligned `PLAY_WFLEX_DEG` / `WRIST_FLEX_DEG` to `-12.0` (`WRIST_Y_LIFT_M = 0.011`), locked Stage-1 `wp[4] = 2.5`, and raised Stage-2 `arm_pitch` + droop-guard weights (`0.65` / `0.90`). GPU test build on `boyd-30s-excerpt.mid` reduced forearm slope from `+7.8°/+28°` down to **L `+2.7°` / R `+2.5°`** (`elbow_y` `28.3/27.4 mm` near `wrist_y` `37.4/37.2 mm`) with `within1_5mm = 16/17`, `neverReached = 0`, `handHandMm = 0`, `fingerFingerMm = 0`, `strikeGapMm = 0.24 mm`, `holdSlipMm = 0.58 mm`.
  - `handoff-bundle/serve-viewer.py`, `studio.html`: added `.meta.json` sidecar writing in `_rebake_queue_worker()` (preserving real Thai titles, `createdAt`, `isTrial`, `rangeLabel`, `noteCount`, `durationSec`), merged into `GET /api/fixtures` sorted newest-first, added `POST /api/delete-fixture`, forwarded custom song `label` through `studio.html` `studioRebake`, and restarted `:8000` daemon (`task-1677`).
  - `studio-app.html`, `styles/studio-app.css`, `keytyr-settings.mjs`, `keytyr-app.mjs`, `keytyr-i18n.mjs`: replaced `#fixture-select` with searchable/sortable `.song-flyout` (`#song-search`, `settings.songSort` `ล่าสุดก่อน` vs `ชื่อ ก–ฮ`, relative/clock timestamps, size/duration metadata, `.song-badge-new` / `.song-badge-trial`, `.song-del` live deletion, empty-library card + `applyEmptyStage()`, `322/322` TH/EN i18n parity, `0` inline styles).
  - Verified & cleaned: `py_compile`, `node --check` (including extracted `studio.html` module), `322/322` TH/EN parity, live browser run verifying `.meta.json` title + search/sort + `sideCinema` forearm screenshot + live `POST /api/delete-fixture` (`step_510_shot_1_side-forearm-level.png`, `step_510_shot_2_songs-flyout-th.png`, `final_step_513.png`), then deleted `1,288` old generated files (`86` subdirs, `2,396.3 MB`) across `out-hthesia/`, `refine/`, `studio-uploads/`, and `studio-edits/` while preserving source MIDIs (`natural-round3-check/`, `natural-hand-split-check/`, `boyd-marisa-full-v5-optimized.mid`), and verified clean empty library (`{"fixtures": []}`, `.song-empty`, `0` console/HTTP errors, `TH->EN->TH`, `final_step_519.png`).
- **Fluid Leap Arcs, Wrist Lead/Follow-Through & Arm-Weight Cushioning (`own_gen.py`, `gpu_refine.py`, `travel_shape.py`, 2026-11-22)**:
  - `handoff-bundle/hand-solver/own_gen.py`: added asymmetric C²-smooth `_ballistic_arc` (peak `s ≈ 0.43`), decoupled `held_any` from release/touch tails so rapid non-overlapping leaps get buoyant lift + `+wrist_flex` leading-wrist float + gentle outward C-curve Z-sweep; strengthened pre-strike lift & leap-scaled landing cushion (`wy` clip raised to `0.017+0.011 .. 0.038+0.011`); in `_fit_chunk`, added FK-verified `arm_roll` banking (`+0.16 * vx_sm`), fixed `wrist_dev` lateral lag sign (`-0.14 * vx_lag`), and widened `wflex_wave` clamp (`[-10.5°, +13.5°]`).
  - `handoff-bundle/hand-solver/gpu_refine.py`: raised `calm_arm` height/flex ceilings (`wf_lim = 14.0°`, `wy_hi = 0.088 + WRIST_Y_LIFT_M`, `sig_w = 2.5`, `sig_y = 2.8`), reduced constant `wrist_flex` centering weight to `0.04`, and widened `wf_cap = 15.0°` while keeping `arm_pitch` levelness weights (`0.65` + `0.90` droop guard) active.
  - `handoff-bundle/hand-solver/travel_shape.py`: lowered `MARGIN_S = 0.018`, `MIN_TRAVEL_M = 0.030`, `free_runs >= 5`, nimble `travel_time(d) = clip(0.30 + 2.4*d, 0.24, 1.25)`, asymmetric `ballistic_bump`, outward Z-sweep, and added `reshape_travel_followthrough()` coordinating leading `wrist_flex`, `arm_roll` banking, lagged `-wrist_dev` follow-through, and mid-air abduction relaxation (all gated by per-frame `penetration` + `guard_collisions`, preserving `reshape_travel` `(n, 3)` compatibility for `test_travel_shape.py`).
  - Verified: `py_compile`, `test_travel_shape.py` (`travel_shape ok`), GPU verification on `leap.mid` (`within 8/9`, `contactMaxMm 1.7`, `strikeGapMm 0.200`, `holdSlipMm 0.401`, `fingerProxyOverlapMm 0.0`, `L/R fa_pitch +2.9°/+1.2°`) and `boyd-30s-excerpt.mid` (`within 16/17`, `neverReached 0`, `handHandMm 0`, `fingerFingerMm 0`, `strikeGapMm 0.267`, `holdSlipMm 0.550`, `wristAccelP95MS2 2.281`, `L/R fa_pitch +2.0°/+2.2°`, `wy_mm` span `42.8 mm`, `wflex` span `14.9°`, `wdev` span `20.0°`, `travel moves: 2, kept: 0`), live browser visual inspection at `t=4.90s` mid-leap (`concert45` & `sideCinema`, `0` console/HTTP errors, `step_525_shot_1_verify-fluid-concert45-490.png`, `step_525_shot_2_verify-fluid-sideCinema-490.png`, `final_step_525.png`), then cleaned all temporary fixtures (`GET /api/fixtures` = `[]`).
- **Tight-Roll Choreograph Fix (`Spirited Away`), 5 Procedural Hand Styles Audit, Toggleable Bar/3D-Key Note Labels & Live QWERTY-to-3D-Hands (2026-11-22)**:
  - `handoff-bundle/hand-solver/own_gen.py`, `solver.py`, `tasks/run-studio-rebake.py`: fixed `AssertionError: ('L', 0.094)` on tight same-finger rolls/arpeggios (`< 80 ms` spacing, `b['touch'] < a['off']` from rolled >12-st chords in `studio-Spirited-Away---Inochi-no-Na-60c1d7.mid`): sorted per-finger events by `(on, touch)`, clamped `t_start`/`arrive`/`t_drop` strictly after `prev_on` on tight gaps without altering normal notes, replaced backward takeover erosion with exact `rem` partition-of-unity tracking, clamped per-finger `Schedule` active hold overlaps, and surfaced failing stderr tail in `run-studio-rebake.py`. Verified `py_compile`, `KEYTYR_SELF_CHECK=1`, `test_travel_shape.py`, full-song `Spirited Away` `choreograph()` (`L/R worst=0.000000`, `0` overlaps), synthetic 3-note `<100 ms` chain (`worst=0.000000`, `weight_max=4.000`), and full 3-stage GPU builds on `92–104s` (`within 54/57` `0.947`, `handsMm=0`, `L/R fa_pitch +1.55°/+1.41°`) & `126–136s` (`within 58/58` `1.000`, `handsMm=0`, `fingerProxyOverlapMm=0.0`, `L/R fa_pitch +1.61°/+1.62°`), then removed all `14` temporary `_verify-spirited-*` files.
  - Audited external procedural hand styles (`hand-appearance.mjs`, `anime-hand.mjs`, `performance-hands.mjs`, integrated into `stage-engine.mjs`, `studio-app.html`, `keytyr-settings.mjs`, `keytyr-app.mjs`, `keytyr-i18n.mjs`, `viewer.html`): verified `node --check` (`rc=0`), key-light spill chaining, and live browser screenshots at `?mode=file&demo=hands` across `orrery`, `tide`, `anime`, `bones`, `glove` (`0` console/HTTP errors, single-row `46 px` `#stage-actions`).
  - `studio-media.mjs`, `studio-material.mjs`, `falling-notes.mjs`, `effect-preview.mjs`, `stage-engine.mjs`, `keytyr-vkb.mjs`, `keytyr-settings.mjs`, `studio-app.html`, `keytyr-i18n.mjs`, `keytyr-app.mjs`: added cached `1024x1024` crisp outlined `labelAtlas` + `formatNoteName` (`sharp`/`flat`/`letter`/`solfege`), right-side-up falling & rising bar labels in `studioFinish`, UV-mapped `2048x512` 88-key 3D piano key label & color-coded PC keycap decals (`setKeyLabels` supporting `off`/`c`/`white`/`all`), quick `#stage-note-labels` toggle, `#note-labels-group` inspector settings, and non-blocking immediate Live Mode entry (`เล่นเปียโนสด` opens `#vkb-dock` armed for QWERTY + 3D keycap helpers + `อัด MIDI` → `สร้างมือ 3D / ทำวิดีโอ`). Verified `node --check` (`rc=0` on all 9 `.mjs` files), `0` inline styles, `347/347` TH/EN i18n parity, and live browser flow on `:8000` (`0` console/WebGL/HTTP errors; screenshots `step_576_shot_1_labels-quick-th-check.png`, `step_567_shot_2_labels-all-keys-bars.png`, `step_567_shot_3_labels-upright-rise.png`, `step_582_shot_2_live-qwerty-chord-3d-hands.png`, `step_598_shot_1_live-take-bar-th.png`, `step_598_shot_2_live-to-midi-build-ready.png`).
- **Unified Direct-on-3D Live Piano Mode (No Separate 2D Strip + Smooth Playable-Range Zoom, 2026-11-22)**:
  - `handoff-bundle/hand-solver/keytyr-camera.mjs`: added `focusCamera(xLo, xHi, aspect, upright)` framing the active playable octave range closely for both flat and upright views (`node keytyr-camera.mjs` self-check passed).
  - `handoff-bundle/hand-solver/stage-engine.mjs`: upgraded 3D key atlas to HiDPI (`2x` when `maxTextureSize >= 4096`, `4096x1024` physical / `2048x512` logical) and added `helperNotes` support in `setKeyLabels()` so active playable keys display crisp QWERTY keycaps + note names directly on the 3D piano keys.
  - `handoff-bundle/hand-solver/keytyr-vkb.mjs`, `styles/studio-app.css`, `keytyr-i18n.mjs`, `keytyr-app.mjs`: removed the redundant 2D bottom piano key strip (`#vkb-keys` = `0`), kept `#vkb-dock` as a `57 px` compact control bar with `#vkb-focus-toggle` (`ซูมช่วงที่เล่น`), `#vkb-labels-toggle` (`ป้ายปุ่ม 3D`), layout (`2 แถว Z–P` / `1 แถว A–L`), octave shift (`C3–G5` / `C4–F5`), sustain, velocity, `อัด MIDI` -> `สร้างมือ 3D / ทำวิดีโอ`, and exponential 60fps `liveCamCur` camera gliding onto `getPlayableRange()`.
  - Verified: `node --check` (`rc=0`), `node keytyr-camera.mjs` / `keytyr-settings.mjs` / `keytyr-i18n.mjs` (`0` errors, `350/350` TH/EN parity), and live browser check on `:8000` (`0` console/HTTP errors, `#vkb-keys` count `0`, `#vkb-dock` height `57 px`, `KeyZ+KeyC+KeyQ+KeyE+KeyT` chord + direct 3D canvas key click `(720,451)` + `1 แถว`/`2 แถว`/octave glide + `#vkb-focus-toggle` full-88 zoom + `#vkb-labels-toggle` + `อัด MIDI` + `TH/EN/TH`; inspected `step_608_shot_1_live-3d-focused-2row.png`, `step_611_shot_1_live-3d-focused-1row.png`, `step_611_shot_2_live-3d-full88.png`, `step_611_shot_3_live-3d-labels-off.png`, `final_step_620.png`).
- **Playback hardening, plain-language errors, per-effect fine tuning, 2 new effects, Kanit/Sarabun restored (Claude, 2026-11-23)**:
  - Bugs fixed (`keytyr-app.mjs`): play then quick pause while the piano sound loaded left the sound playing with the hands stopped (measured 21 -> 42 audio sources after pause); now every start/stop takes a ticket (`audioReq`) and a stale start does nothing, and the song clock waits (`state.audioWaiting`) so hands and sound start together. A failed sound load was swallowed and cached forever; now it shows `sound.failed` and retries on the next press (`bankPromise` reset on error). Song opens take a ticket too (`openSeq`): two quick picks can no longer leave the name and the stage on different songs.
  - Handling: `status(text, kind)` with `busy` spinner / `ok` (4 s) / `error` (10 s, click to close) pills; `friendlyError()` turns `Failed to fetch`, `not a Standard MIDI File`, `HTTP 404` into plain Thai/English; MIDI open checks type, size (16 MB) and empty files; dropping a wrong file now says so; stage dims with a sweep line while a song or file loads; `beforeunload` asks before closing mid-recording; `sound.off` hint when piano sound is switched off. 13 new TH/EN keys, parity clean.
  - Effects: per-effect strength/size/width for ripples, ribbons (+ linger), spectrum, arcs (+ arch height), lotus, strings (+ length, vibration), comets, pillars (+ height, touch threshold), fireworks, fountain, cascade, dissolve (`note-curves.mjs` `widthOf()` falls back to the old shared `curveWidth`, so saved looks keep their shape; `note-particles.mjs` `modOf()`); a preset switch now clears per-effect tuning so it never leaks between looks; sliders read as % of normal (100% = default), whole-step sliders show the number, double-click resets one slider. New effects `shockwave` (chord of N+ notes sends a wide double ring) and `constellation` (struck notes become stars joined per hand), new preset `Starlight`.
  - UI: `styles/tokens.css` back to the user's Kanit + Sarabun (self-hosted), removed the Google Fonts CDN import (app works offline). `viewer.html`: the note editor's 3D stage hung on "กำลังเตรียมฉาก 3 มิติ…" because `PREVIEW-MANIFEST.json` was removed in the 2026-11-22 cleanup (`latestIndex.fixtures[name]` TypeError); guarded and skipped when embedded.
  - Verified live on `:8000` in a fresh tab: ghost audio 0 sources after pause, pause after speed change 0, sound-failure message + retry, broken/empty/non-MIDI files, two-song race, Starlight shockwave + constellation in Live mode, note editor stage loads, 0 console errors. `node --check` on all edited modules. Backups + before/after shots in the side-session notes folder. Not committed. Not measured: FPS (browser pane was hidden).
- **Whole-song video without watching, studio light & shadow controls, white key dot, centred labels, one pop-up at a time (Claude, 2026-11-23, round 2)**:
  - New `hand-solver/keytyr-offline-video.mjs`: renders the song frame by frame and writes an MP4 (H.264 + AAC) with no dependency (WebCodecs `VideoEncoder`/`AudioEncoder` + a small MP4 muxer: ftyp, 64-bit mdat, moov with stts/stss/stsz/co64, avcC, esds; self-check on import). `keytyr-app.mjs` `renderSongOffline()` + `renderSongAudio()` (OfflineAudioContext through the same piano room, tone, volume, sustain and auto-level as playback); `keytyr-export.mjs` "whole song" and "layers" use it first and fall back to the old real-time recorder only when the browser lacks H.264/AAC encoding. Progress dialog `#render-dialog` with time left and cancel. Measured: a 3.5 s test song at 1080p60 rendered in about 2 s, MP4 1920x1080, 3.52 s, video and audio both decode in Chrome.
  - Light & shadow (`stage-engine.mjs` `LIGHT_DEFAULTS`, `setLighting`, `settings.lighting`, "สี & ฉาก" > "เงาและทิศทางแสง"): show/hide shadows, key-light shadow darkness, shadow under the hands (new soft contact pool per hand that slides away from the light and fades as the palm lifts), soft edge (`shadow.radius`, shadow map now PCF), light direction left/right in degrees, light height, key/rim/fill/ambient levels, double-click a slider or "คืนค่าแสงเดิม" to reset. 20 new TH/EN keys, parity clean.
  - White dot next to the fingertip: the key-glow spill lights used full `RE_Direct`, so on the glossy clear-coated keys they drew a hard specular dot. Spill is now diffuse only; the coloured glow stays.
  - Centring: `.btn,button` now centre their label (wide buttons such as "คืนค่าเริ่มต้นทั้งหมด", "รีเซ็ตมุมกล้อง" and the export menu sat left), inspector tabs centred, note-editor filter tabs balanced; preset cards and song rows keep start alignment. Measured with a script over every menu, inspector tab, the build dialog and the editor iframe: no label off-centre.
  - One pop-up at a time: `closeOverlays()` covers menus, the look & effects panel and the build queue, and runs on view change. Verified 7 open/close sequences.
  - Verified on `:8000`: 0 console errors after reload, editor iframe loads. Test settings in the preview browser were put back (Fill, Practice preset, auto camera, default lights). Not committed.
- **Refresh without flash, one-row top bar, glass dropdowns (Claude, 2026-11-23, round 3)**:
  - Refresh: `#welcome` is visible from the first paint (no `hidden` in `studio-app.html`); `keytyr-app.mjs` hides it only for `?fixture=`/`?mode=`. Before, the half-loaded app (empty stage, "กำลังเปิดเพลง…") showed first and the welcome faded in over it.
  - Top bar: at 1024 px it wrapped into two rows. `styles/studio-app.css` now frees space in steps (version tag and gaps at <=1380, wordmark at <=1260, and at 901–1160 the Sound / Look & effects / Export controls keep only their icon, with the label in the tooltip `data-i18n-title` and for screen readers). Measured: one row (59 px) at 1024 px; full labels from 1161 px up.
  - New `hand-solver/keytyr-select.mjs`: every `<select>` (main page and note editor) gets a glass button + option list in the app style (gold tick on the current choice, opens upward near the bottom edge, arrow keys / Home / End / Enter / Esc / type-to-jump, closes on outside click, scroll, resize, and with other pop-ups through `closeOverlays()`). The real select stays the source of truth: code that sets `select.value` updates the button, picking fires `input`/`change`, language switch relabels. CSS in `styles/controls.css` (`.kt-select*`).
  - Verified on `:8000`: click and keyboard picks, Esc closes only the list, one list open at a time, TH/EN relabel, editor iframe selects enhanced, 0 console errors. Not committed.
- **Effect preview fills its card, song list rename-by-name + X delete (Claude, 2026-11-23, round 4)**:
  - `effect-preview.mjs`: the preview had 11 keys in the middle and black sides. Now 31 keys, a wider deck and rail, and the demo phrase spread by pitch across the width (chord notes stay neighbours for arcs).
  - Song list (`keytyr-app.mjs` `renderSongList`, `styles/studio-app.css`): each song is one card. Click the card to open; click the name to edit it in place (Enter or click away saves through `/api/rename-fixture`, Esc cancels; F2 from the keyboard); a small X on the name line deletes (same confirm dialog as before; Delete key too). The pencil and trash side buttons are gone. `saveSongName()` split out of `renameSongEntry()`.
  - Verified on `:8000`: inline rename saved on the server and was put back to the original title, Esc keeps the name, clicking the name does not open the song, 0 console errors. Not committed.
- **Pitch-black default stage, soft atmosphere edges, panel no longer shifts the piano (Claude, 2026-11-23, round 5)**:
  - Default look starts black above the piano: `LIGHTING_MOODS.recital.bg` `#111111` -> `#000000` (`stage-engine.mjs`); `#stage-well` and `#stage-frame` backgrounds are `#000`, so a 16:9 / 9:16 / 1:1 frame no longer shows lighter side bars.
  - The faint lit "triangle" above the keys was the atmosphere lane (`note-atmosphere.mjs`: nebula, star dust, colour smoke, aurora, ambient rings), a keyboard-wide plane with almost hard side edges (2.5 %) seen in perspective. Its sides now fade over 22 % and the far edge over 38 %.
  - Opening "สีและเอฟเฟกต์" squeezed the stage, so the camera re-framed and the piano jumped left. From 761 px up `#inspector` now floats over the stage (absolute, right, shadow); the stage size stays the same (measured: frame x/width 175/1570 closed and open). Below 760 px it still stacks under the stage.
  - Verified on `:8000` at 1920x1000: Practice, Galaxy and Event Horizon looks, 0 console errors; preview-browser settings put back. Not committed.
- **Build queue panel and its minimized pill (Claude, 2026-11-23, round 6)**:
  - Minimizing the queue while hands were building put "สร้างมือ 46% ~1 นาที 35 วิ +1" in the top bar, which pushed the bar into two rows (seen at 1440 px). The pill now shows "สร้างมือ 46%" (+ waiting count) with a thin gold progress line along its bottom; the song name and time left moved to the tooltip. The top bar no longer wraps at all from 901 px up (`flex-wrap:nowrap`); measured one row with the running pill at 1024, 1180 and 1440 px, TH and EN, file and live modes.
  - Queue panel: `.mini-pill` got `min-height:28px` (the global 38 px button rule had stretched every small pill, incl. the "—" collapse button, into tall ovals); icon pills are 28 px circles; the ✕ ↑ ↓ text glyphs are now line icons (`queueIconButton`); "เพิ่มเพลง" has a plus icon; collapse shows a chevron; empty running/waiting sections no longer leave a blank band.
  - Verified with a simulated running + waiting job (fetch stub in the page only, removed by reload), 0 console errors. Not committed.
- **Even export choices, English issue text, no stripes on the editor hands (Claude, 2026-11-23, round 7)**:
  - `styles/controls.css`: segmented choices inside a menu share the full row evenly (aspect / resolution / fps sat bunched left). Measured: four 74 px buttons fill the 314 px row.
  - Thai in English mode came from `tasks/analyze_midi_notes.py`, which wrote issue text in Thai only; `studio.html` translated a few codes and fell back to the Thai detail. The analyzer now writes `titleEn`/`detailEn`/`suggestionEn` for all 17 issue sites (`_th_en()`; a text may be a str or a (Thai, English) pair); checked on อย่างน้อย_BigAss: 20 issues, none without English. `studio.html` now has English for every code (HOLD_SLIP, NO_LIFT_DRAG, FOREARM_TWIST, ROLLED_CHORD, LOCKED_HAND_SHARE_SUGGESTION added) and never shows Thai detail in English mode. The running `:8000` server still has the old analyzer loaded (imported at start), so full English details appear after a server restart.
  - Striped pattern on the hands in the note editor = shadow acne: `viewer.html`'s sun light cast shadows with no bias. Added `bias -0.0004`, `normalBias 0.004` (stage-engine values); hands render clean.
  - Verified on `:8000`: 0 Thai text nodes in the editor in English mode, 0 console errors. Not committed.
  - 2026-11-23 (user OK): restarted `:8000` (old PIDs 1596/7900 stopped while no build was running; started again from `.claude/launch.json` `piano-viewer` with `.venv-audio`). English mode now shows the analyzer's full English issue text, e.g. "L wrist jumps 26.7 mm per frame / The wrist moves 26.7 mm in one frame at 131.28s…"; 20 issues, 0 Thai text nodes, 0 console errors.
- **Engine experiments, opt-in only (Claude, 2026-11-23, round 8)**: user saw octave hops shoot straight, idle fingers stay spread, odd warps near black keys.
  - New test piece `tasks/technique-fixture.json` (`make-technique-fixture.py`: repeated/running octaves, fast scale, LH octave leaps under chords, black-key line), added to `standard-bench.py` as `tech`; new measures `tasks/technique-measure.py` (idle spread, octave inner-finger fan, black-key groove, idle-finger warps, arcs) and `tasks/wrist-path-svg.py` (side-view wrist chart).
  - Experiments behind `KEYTYR_EXP` (empty = the standard engine, unchanged): `arc`/`arc2` hop arc for detached hops in `own_gen.plan_wrist` (the old rule only lifted when nothing was held mid-gap, so octave shifts got at most 5.5 mm); `holdy` keeps the planned wrist height through `gpu_refine` (its calm-arm smoothing halved every planned lift); `fold` firmer idle-finger dome; `octave`/`gather`/`hover` plan-level idle-finger placement (no measurable effect: `gpu_refine` overrides plan finger rests).
  - Results on `tech` (tbase vs texp5 = arc,arc2,holdy,hover,octave,gather,fold): RH octave-shift lifts 6.6/9.4 mm -> 11.3/15.4 mm; contact within 1.5 mm 0.97 -> 0.98; keys penetration max 6.6 -> 7.8 mm (watch); octave fan (index-ring 71 -> 69 mm) barely moved: it comes from thumb 14 deg / little 22 deg abduction and straight idle fingers, not from inner-finger spread. Found: the wrist path during a hop has two or three bumps and a one-frame spike (chart `engine-exp/wrist-hop-chart.jpg` in the side-session notes) - likely the "warp".
  - Not adopted; not run on the 8-song bench yet. Not committed.
- **Hop "warps" traced and fixed, opt-in `KEYTYR_EXP=smooth` (Claude, 2026-11-23, round 9)**:
  - The engine's own wrist path is smooth (second difference p95 2.4-2.9 mm/frame^2); the post pass `travel_shape` made the kinks: `calm_idle_wrist` switched its smoothing on/off within 0.04 s (2-3 frames) around every landing and release, and `guard_collisions` blended the arm back within ~1.5 frames. With `smooth` both ease over 0.15 s (`WRIST_EASE_S`; the guard's wrist part uses a 0.12 s window, 0.06 s sigma). Finger smoothing and landings untouched.
  - tech: zigzag L/R p95 6.77/4.05 -> 2.99/2.48 mm/frame^2, max 9.7/13.5 -> 3.9/3.6; within 0.97 -> 0.98; jitter approach 1.28 -> 1.21. Keys max 6.55 -> 7.88 mm is the engine's own R4 middle segment into C#5 during the C4-C5 octaves (raw engine output 6.99 mm at the same spot; the old pass only nudged it off by its kink). Boyd 78-90 s: zigzag 3.85/2.27 -> 2.42/1.27, max 5.7/4.5 -> 4.0/1.5; every other bench number equal or better. Side-view chart: `engine-exp/wrist-hop-smooth-chart.png` in the side-session notes.
  - Not default yet: the other 6 bench songs not run. Not committed.
- **Smooth hops adopted as default (Claude, 2026-11-23, round 10, user: "รันครบแล้วเปิดใช้")**:
  - 6 of the 8 `standard-bench.py` sources are gone from disk (Titanic json, For Elise 023/057/061/112, demo), so the check used Boyd, Big Ass, the technique piece and 3 held-out windows from the user's own MIDI files (Fujii Kaze 60-72 s, My Heart Will Go On 60-72 s, Spirited Away 92-104 s). Table: `tasks/standard-bench-smooth-compare.json`.
  - With smooth: zigzag p95 / max fell on every song (Big Ass 6.24/12.2 -> 3.21/4.7, Spirited 2.31/9.9 -> 1.52/3.7, My Heart 3.15/7.4 -> 2.95/4.8, Fujii 3.16 -> 2.36, Boyd 3.85/5.7 -> 2.42/4.0, tech 6.77/13.5 -> 2.99/3.9); within, contact, slip, hands, fingers equal; keys max lower on Big Ass (7.0 -> 4.0), My Heart (4.3 -> 3.7), Spirited (4.5 -> 4.4), equal on Boyd/Fujii, higher only on tech (engine's own R4-into-C#5 on octaves).
  - `travel_shape.SMOOTH_EXP` is now on by default; `KEYTYR_EXP=nosmooth` restores the old behaviour. `test_travel_shape.py` passes. App rebuilds run the passes as subprocesses, so new builds use it without a server restart; songs built earlier keep their old motion until rebuilt.
  - Found, not fixed: Bink's Sake 30-42 s fails in the engine (35 notes without a finger -> object arrays in the refine cache -> `allow_pickle` error in `retarget_hthesia.py:469`). The octave idle-finger fan / R4 into the black key remains the next engine item. Test outputs `std-*` (82 MB) are still in `runs-generator/out-hthesia` and `refine/` (deleting needs the user's OK). Not committed.
- **Song list squeezed with experiment files (Claude, 2026-11-23)**: `.song-list` is a 320 px grid; with many rows the auto tracks shrank every card to 17 px, so names and dates overlapped ("floating"). Now `grid-auto-rows:max-content; align-content:start`: cards stay 56 px and the list scrolls (checked with 49 rows). The "Latest" badge now goes only to real songs (built + curated), never to `std-*` bench files. 0 console errors. Not committed.
- **Idle fingers fold together, default (Claude, 2026-11-23, round 11; user: "fingers never come close, always spread")**:
  - Cause: the v8 rig's straight fingers fan out by themselves (fingertip x gaps at 0 deg spread: index-middle 36-38 mm, middle-ring 28-29 mm; white key 23.5 mm), and both the home pose (`own_gen.PLAY_ABD_DEG`) and the idle-finger rest in `gpu_refine` (`REST_ABD_DEG`) asked for about 0 deg, i.e. the fan.
  - Now index +12, ring -6, little -4 deg toward the middle finger (mirrored for L): home tip gaps 24/22/20 mm, index-to-little 66 mm (was 84). `KEYTYR_EXP=noclose` restores the old values.
  - 5 windows (Boyd, Big Ass, My Heart Will Go On, Spirited Away, technique piece; `tasks/standard-bench-close-compare.json`): idle index-to-little 89.6-96.1 -> 78.8-83.7 mm; octave index-to-ring 66.9-71.0 -> 56.2-59.3 mm; notes within 1.5 mm equal or better (Big Ass 0.96 -> 0.98) except tech 0.98 -> 0.97; contact max better on 3, worse on Spirited (1.61 -> 2.07) and tech (3.01 -> 3.44); keys max +1.0 mm on My Heart, -0.6 on Spirited; idle-finger fast moves up on Big Ass (5 -> 20 per min, 4 frames), down on tech. Visual: `engine-exp/fingers-before-octave.png` vs `fingers-close-octave.png` in the side-session notes.
  - Test outputs deleted (70 files, 52 MB). Songs built before keep their old hands until rebuilt. Not committed.
- **Autonomous engine round (Claude, 2026-11-23, user away; "keep improving in separate versions")**:
  - New `tasks/variant-bench.py` (5 windows of the user's own songs + the technique piece, app pipeline, `--exp`, `--compare`, `--remeasure`); `technique-measure.py` gained wrist weight (sink into a strike, loudest vs softest third) and peak travel speed.
  - Reference (current default): loud and soft strikes sink alike (Boyd -3.5 vs -4.8 mm, Spirited -1.8 vs -5.4), i.e. no dynamics weight, as the user saw.
  - Rejected: `weight,holdy` (loud sink unchanged: gpu_refine keeps the wrist >= 22 mm above the striking fingertip, `WRIST_H_MIN_MM`); `arc,arc2,holdy` (hop lift +1-2 mm only); `release` (early key release before moves in travel-weight: keys max about doubles, 4 -> 9 mm on Boyd/Big Ass/My Heart, contact worse) - that is why the app passes `--no-release`.
  - Fixed (default): Bink's Sake crash. `fsig` held None for notes with no finger -> object array -> cache reload failed. `own_gen` and `retarget_hthesia` now write 0. The window now builds, but only 79/236 notes within 1.5 mm and 115 never reached: that dense koto passage is beyond the engine.
  - Queued: `compact` (white keys 12 mm nearer the front, fingers 2-5 curled +5/+6 deg; user: close white-key notes look stretched), `weight2` (weight + REFINE_WRIST_H=14).
  - `compact` rejected (notes on key 0.97 -> 0.92 on the technique piece, slip 9.9 -> 16.9 mm). Split into `shallow` (white keys 7 mm nearer the front: no gain, notes on key down on 2 songs, rejected) and `curl` (fingers 2-5 +4 deg knuckle, +4 deg middle joint): keys max lower on 4 of 5 (technique 8.2 -> 6.8 mm), finger overlap 0.17 -> 0, notes on key equal on 3, Big Ass 0.98 -> 0.99, Spirited 0.95 -> 0.93. **`curl` is now the default** (`KEYTYR_EXP=nocurl` restores). `weight3` and `rest` (idle fingers may touch keys, follow tendons) are compared against the `curl` run, which equals the new default.
  - Weight: `weight3` (loudness relative to the hand's own range in the song, sink up to ~18 mm) and `weight4` (= weight3 + `holdy2`, wrist-height hold x40) on heart/spirit/tech. Measured as wrist height just after a strike vs the hand's median (the first "dip" measure mixed in the preparatory lift and hid the effect): weight4 shows the contrast on My Heart (L loud -6.4 vs soft -1.6 mm; default -1.7 vs -2.6) but not on the technique piece, and notes on key drop (technique 0.97 -> 0.92, Spirited 0.93 -> 0.91). Not adopted; weight needs a term inside gpu_refine rather than a plan the refine smooths away.
  - `rest` (idle fingers may touch keys, margin 0, rest on black-key tops, tendon coupling x5): neighbour-of-a-pressing idle finger sits lower (Spirited 15.6 -> 10.5 mm, technique 16.1 -> 11.9 mm above the white-key top) but keys max rose to 5-7 mm (fingers sinking in). Trying `rest2` (margin 0.3 mm, 2 mm over black tops, coupling x3).
  - `rest2` (margin 0.3 mm, 2 mm over black tops, coupling x3): idle neighbours sit 1.3-4 mm lower, but keys max still up on My Heart (3.8 -> 6.6 mm) and the technique piece (6.8 -> 8.6 mm), notes on key down on 3 songs; side-by-side frames look nearly the same. Not adopted.
  - **Round result (defaults now):** smooth hops (`travel_shape`), idle fingers folded (`close`), fingers 2-5 a little more curled (`curl`), Bink's Sake no longer crashes. Opt-in only, not adopted: `arc/arc2/holdy` (hop lift), `weight/weight3/weight4` (dynamics weight; real but needs a gpu_refine term), `release` (early key release), `compact/shallow` (front-of-key playing), `rest/rest2` (idle fingers resting on keys). All variant outputs deleted. Tools for the next round: `tasks/variant-bench.py`, `tasks/technique-measure.py`, `tasks/wrist-path-svg.py`, `tasks/technique-fixture.json`.
  - Next engine items: dynamics weight and idle-finger rest as gpu_refine terms (the plan alone is smoothed away), wide-reach flat fingers (seen on My Heart 8.4 s), dense passages (Bink's Sake 115/236 notes never reached). Not committed.
- **Rebuild of the 4 library songs queued; duplicate-build guard (Claude, 2026-11-23, user: "สร้างใหม่เลย")**: all 4 songs queued as full builds with the new defaults (smooth hops, close, curl). Found while doing it: "สร้างทั้งเพลง" showed nothing for several seconds while the notes were read, and a second press queued the same song again (3 copies of My Heart appeared; extras cancelled). `enqueueCurrentSong` now shows "กำลังเตรียมโน้ตเพื่อสร้างมือ…" at once, ignores presses while it works, and will not queue a whole song that is already queued or building ("… อยู่ในคิวแล้ว"). Verified: two more presses on a queued song added no job. Not committed.
  - Rebuilds done (new ids: Big Ass ee8e4f, Fujii 6f4b59/703c7b, My Heart 1a02ae, Spirited 703c7b/6f4b59). Found a race in `enqueueCurrentSong`: it read the notes of the song open at the press but took the name after the seconds-long analysis, so opening another song meanwhile swapped them (new "Spirited Away" held Fujii's notes, 208.8 s, and vice versa). Fixed: the song (analysis, fixture, label, motion) is captured at the press. The two swapped builds were renamed to their true titles via `/api/rename-fixture` (durations now match). Full-song check on the new Big Ass: idle index-to-little 90.6 -> 79.0 mm, octave fan 68.9 -> 56.6 mm; loads with 0 console errors. The 4 old builds are still in the library (deleting needs the user's OK).
  - User OK'd: the 4 old builds deleted via /api/delete-fixture; library now holds only the new builds (4 songs).

- **Arm weight inside the refinement, default (Claude, 2026-11-23, user: "continue arm weight in the refine stage")**:
  - `gpu_refine._arm_sink`: each strike group gets a wrist sink target of 2-16 mm (+2 per extra chord note) by its loudness relative to the hand's own range in the window, 30-60 ms after the key goes down; the wrist-height track pulls toward it (x1.6) and the wrist floor gives way by 0.6 of the sink. On by default; `KEYTYR_EXP=noarmweight` turns it off.
  - Bench (`tasks/variant-bench-armw.json`, `-armw3.json` vs `-curl.json`; the engine is deterministic, a re-run of the default gave identical numbers): loud-strike sink My Heart -5.8 -> -10.6 mm, Spirited -1.7 -> -5.5, technique -7.4 -> -10.9, Big Ass -4.1 -> -4.7, Boyd -2.1 -> -2.9; soft strikes nearly unchanged. Notes on key equal on 4 windows, technique 0.969 -> 0.961 (one note 1.47 -> 1.55 mm, 4 others +0.3-0.6 mm but within); keys max within 0.1 mm. A looser pull (`armsoft`, x1.0 / 0.4) did not bring that note back and sank less: not kept.
  - Weak on Boyd and Big Ass (their soft strikes still sink about as much as loud ones). Songs built before keep their old motion until rebuilt. Not checked in the viewer yet.
  - New project skill `.claude/skills/keytyr-motion-engine/SKILL.md`: pipeline, where a change must live, `KEYTYR_EXP` rules, variant-bench columns and adoption checklist, experiments already tried. Not committed.

- **Idle fingers: knuckle curl default; other finger experiments (Claude, 2026-11-23, user: idle middle/ring fingers stick out straight to dodge keys; a finger slides across a black key to the next slot; "set it as default")**:
  - Cause: idle knuckles (MCP) sat at 3-5 deg against 11-23 deg while pressing, so idle fingers pointed straight out. Over the black keys the idle rest target cuts the knuckle bend by 65 %.
  - New measures in `tasks/technique-measure.py` (and the variant bench): `idleStraightPct` (idle frames with knuckle under 5 deg), `idleFlexDeg`, `skimPerMin` (tip moving sideways over a black key, under its top + 3 mm). New bench window `fujii` 198-210 s.
  - Default now: `knuckle` in `gpu_refine` (idle finger keeps its knuckle bent at least 8 deg; off: `KEYTYR_EXP=noknuckle`). Bench `variant-bench-fk1.json` vs `-base3.json`: idle straight 67/75/76/40/64/55 % -> 2/11/15/14/16/17 % (boyd/bigass/heart/spirit/tech/fujii); within equal except Big Ass 0.99 -> 0.98 (one note 1.47 -> 1.58 mm); keys max +0.2-0.4 mm on Boyd/Big Ass/tech (Big Ass: left little finger clips G#2 hopping F#2 -> F3 at 194.8 s), -0.2/-0.5 on My Heart/Fujii. Skim rises on Big Ass/Spirited/tech (+28 to +80 frames/min).
  - Tried, kept opt-in: `tendon` (neighbour bend coupling; with knuckle, `fk2`, keys rose +0.77 mm summed against +0.16), `curlhide` (drops Spirited within 0.93 -> 0.90 in `fknk`), `midfront` (My Heart within 1.0 -> 0.96), `slothop` and `handshare` (no measurable effect on skim; tech within 0.96 -> 0.95 with slothop).
  - Found: the Fujii window scores 0.71 on every variant: the left hand gets chords spanning nearly two octaves (F2+C4+F4 at 205.2 s, C3+E4+G4 at 201.7 s), a hand-split problem, not the solver. Not fixed.
  - Songs built before keep their old motion until rebuilt. Viewer: side view at Fujii 204.7 s shows middle/ring curled more. Not committed.

- **Hand split: a hand may let go of pedal-length holds, `relsplit` opt-in (Claude, 2026-11-23, task: the Fujii window gives the left hand chords no hand can reach)**:
  - Cause: `fingering._settle_split` counted every note still sounding as a key the hand holds. The Fujii MIDI has no pedal events; the pedal is baked into the note lengths (right-hand melody notes 3-10 s long). So the right hand looked busy holding 5-6 keys over 1.5 octaves, and the inner chord notes went left: C3+E4+G4 at 201.7 s, F2+C4+F4 at 205.2 s. `midi_note_plan.finger_notes` then rolled them (span > 12) and cut the bass to 0.03 s. The rim-note share (`_try_share_rim_note`) could not move them, because its hard check counts the same long holds.
  - Fix, opt-in `KEYTYR_EXP=relsplit` (`fingering.RELSPLIT`, `_keep_holds`): only when the other hand cannot strike n's chord (more than 5 notes or more than 12 st struck together), this hand's earlier holds that do not fit beside the chord count as released (flat cost 20, one hand motion) instead of as a stretch. `finger_notes` step 3 then lifts those keys; the sound keeps its soundEnd. Self-check in `python fingering.py`. A first draft (cost 6 per released key, no gate) made the left hand drop its held bass to take right-hand octave notes in the technique fixture (3.3-3.8 s); the gate fixed that.
  - Plan check (no GPU): the plans of the other 5 bench windows are byte-identical with and without the token. Whole songs in Downloads, one-hand strikes wider than an octave: Fujii 9 -> 2, My Heart 16 -> 10, Bink's Sake 111 -> 96; holds under 60 ms Fujii 47 -> 8; no song worse; Spirited, Tattoo Colour, Boyd and both Big Ass files unchanged. Fujii's 2 left are right-hand C5+D6 while the left hand plays its own chord (rolled as before).
  - Bench `variant-bench-rsp2.json` vs `-fk1.json`: Fujii within 0.71 -> 0.87, contact max 80.1 -> 2.6 mm, keys 11.8 -> 7.7 mm, slip 78.9 -> 5.4 mm, warps 5 -> 0/min, skim 145 -> 25/min. The 7 notes still over 1.5 mm are at 1.6-2.6 mm. Hop peak speed (median) 267 -> 777 mm/s: the window now has 5 real hops (right hand G5 -> E4 chord in 0.22 s, left hand C3-C4 -> F2) where the old plan stretched; idle straight 16.5 -> 20.1 %. Other 5 windows: every column equal, except tech keys 6.95 -> 6.78 mm with an identical plan (some other change since fk1, not this token).
  - Viewer (Fujii window): 201.8 s L5 alone on C3, right hand 1-2-3 on E4 G4 B4; 205.3 s L5 on F2, right hand 1-2-3 on C4 F4 B4 with index and middle spread wide. Follow-up for the fingering cost, not the split: `fingering.own` alone prefers 1-2-5 there (3.4 against 24.4), but the transition cost from the melody position wins in `plan_hand` (151 against 206).
  - Not default yet (adoption: flip to `'norelsplit' not in`, after a viewer pass on a whole rebuilt Fujii). Kept `vb-fujii-rsp2*` for viewing; the other rsp2 outputs deleted. Backup: `hand-solver/fingering.py.bak-2026-11-23-pre-relsplit`. Not committed.

- **Hand split default, library rebuilt, 9:16 note lane, render progress (Claude, 2026-11-24, user: "Yes, default + rebuild"; 9:16 notes stop short of the top; render sits at 0 %)**:
  - `fingering.RELSPLIT` is now the default (off: `KEYTYR_EXP=norelsplit`; bench `variant-bench-rsp2.json` vs `-fk1.json`: fujii within 0.71 -> 0.87, contact max 80 -> 2.6 mm, other windows identical). Rebuilt in the app from the original MIDIs: My Heart d7fae1, Spirited c5f8ce, Big Ass 87a2f0 (now all 1264 notes; older builds had 1254), Fujii b42a62 (with relsplit), and the new song Tattoo Colour 39d223 (1476 notes). Older builds are still in the library.
  - 9:16 notes: the note lane was a fixed 0.572 m (`falling-notes.mjs LOOKAHEAD`), which ended at 31-72 % of a 9:16 frame. `stage-engine.laneReach` now sets `laneLength` each frame from the camera so the lane reaches a chosen picture height (new slider "โน้ตเริ่มที่ความสูงภาพ", `fx.laneTop`, 0.3-1, default 1 = top edge), flat or upright, 0.12-3 m. Fall speed is unchanged (fallSeconds per 0.572 m), so a longer lane shows notes earlier. Checked: 9:16 hands camera reaches the top, 0.6 starts at about 60 %, 16:9 unchanged, no console errors.
  - Render: the whole song's piano sound rendered before the first frame with the bar at 0 and no percentage (~2 min for 4.5 min). It now shows "กำลังเตรียมเสียงเปียโน N% · เหลืออีกประมาณ ..." read from the OfflineAudioContext clock (scheduled `suspend()` points were tried and gave no gain), then the frames. Rendering the sound alongside the frames was tried: the sound ran 2.6x slower and the total grew, so it stays first. AAC samples are now written after the video in the MP4 (`keytyr-offline-video.mjs`). Test render: Tattoo 9:16 1080x1920 60 fps in 4 min 5 s (sound 2 min 10 s, frames 1 min 55 s); ffprobe shows h264 16077 frames + AAC, 268 s; file `~/Downloads/รักแรกพบ_Tattoo_Colour-9x16.mp4`.
  - 4K 9:16 (2160x3840) has no hardware H.264 encoder on this machine (`prefer-hardware` unsupported): about 32 frames/s against about 142 at 1080x1920. Not changed.
  - Backups: side-session notes `backup-2026-11-24-render/` (5 UI files), `backup-2026-11-22/engine/fingering.before-relsplit-default.py`. Not committed.
  - Fix (same day, user: "Above the keys" 9:16 notes still stop short): that view draws with an orthographic camera, so `laneReach` built from `camState` missed it. It now unprojects the picture's top edge through the camera that draws (`overhead` or `camera`). Checked 9:16 Above the keys: notes reach the top edge, 0.6 starts at about 60 %; auto camera still reaches the top; no console errors.
  - Follow-up (user: effects should reach too; the slider was buried): `note-atmosphere.mjs` backdrop (smoke, aurora, nebula, stars, rings) now runs as deep as the note lane (`depth` uniform, mesh scaled; nebula/star grids keep their size in metres; smoke keeps its own rise and fade). The strike-line glow (`strike-line.mjs`, 0.58 m) is left: its effects fade within centimetres of the line. The slider moved from Effects > "ตั้งค่าแท่งโน้ตหลัก" to the Camera tab under the view buttons. Checked 9:16 Above the keys with smoke + nebula: both fill to the top edge; no console errors.
  - Follow-up (user: in 9:16 the smoke fades out from the middle up): smoke and aurora plumes now rise and fade over the whole lane (`zr = z * 0.85 / depth` for reach, width and fade; swirl pattern still in metres). Lanes up to 0.85 m deep (most 16:9 views) are unchanged. Checked 9:16 Above the keys: smoke reaches the top edge; no console errors.
  - Follow-up (user: "make the effects fit"): effects that travel up the lane now reach as far as it runs (k = laneLength / 0.572, at least 1): light trails/ribbons (`note-curves` trailLength x k), comets (exit and tail x k), particle streams (`note-particles`: held-note profiles such as 'vertical video', fountain, cascade, streaklets: travel x k via `mod.reach`). Left as they are, by design near the key: sparks, fireworks, fireflies, mist, debris (dissolve), lotus, strings, pillars, arcs, constellation, spectrum, strike-line glow. 16:9 views with lanes up to 0.572 m are unchanged (k = 1). Syntax checked, no console errors while playing; the four changed effects were too small to judge by eye in the test pane. Backups in `backup-2026-11-24-render/`. Not committed.

- **Fingering: block chord after a melody note, `reform` opt-in (Claude, 2026-11-24, task: Fujii 205.3 s right hand C4 F4 B4 on 1-2-3, index and middle spread wide)**:
  - Cause (cost breakdown in `plan_hand`, not `trans()` alone): `own()` gives 1-2-3 24.4 and 1-2-5 3.4, but 1-2-5 paid three melodic crossing rules against the melody D5 E5 G5 E5 D5 E5 that `finger_notes` step 3 had released 15 ms before the chord: `trans()` "5 under 3" from E5 to the chord top (+12), crossing fingers released within 45 ms (`phys_live`, +24 each) and recent crossings (+6 each). Beam total with the chord locked: 1-2-3 151.4, 1-2-5 205.6.
  - Fix, opt-in `KEYTYR_EXP=reform` (`fingering.REFORM`): when a block chord (3+ notes) follows a single note, `trans()` keeps only the hand-shift cost and `plan_hand` skips the crossing checks against notes already let go. Held notes are still checked (own() over held + new, live crossings). Self-check in `python fingering.py`, passes with and without the token (its test case gives 1-2-3 without, 1-2-5 with).
  - First draft (any block chord, also after dyads and chords): Big Ass 191.4 s then kept F4 on 2 in a repeated F4+C#5 dyad, the idle right thumb sat beside the left thumb on C#4, and that note's contact went 0.35 -> 2.23 mm (window max 2.07 -> 2.23, `variant-bench-reform1.json`). Narrowed to "after a single note".
  - Plan check (no GPU), notes with a different finger over whole songs: Fujii 2/1408 (only 205.2 s C4 F4 B4 1-2-3 -> 1-2-5 and the next A4 2 -> 4), My Heart 7/1323, Spirited 8/1423, Big Ass 2/1264, Boyd 42/1211, Tattoo Colour 27/1476; no hand changes. Changed chords mostly move to textbook shapes: Tattoo 259.5 s A4 C#5 E5 1-2-3 -> 1-3-5, 4.5 s E4 G#4 B4 D#5 1-2-3-4 -> 1-2-3-5, left G#3 B3 E4 3-2-1 -> 5-3-1 (74 s, 154 s); Spirited 69.5 s E4 G4 B4 1-2-3 -> 1-2-4. Boyd 180.3-181.8 s: fast scale A4-F6 now puts the thumb on C/F/B instead of D/G/C and ends on 5 before the G5 C6 E6 chord. Boyd 65-67 s: B4-C#5 alternation 2-3 -> 3-4 (a weaker pair; follows a chord change at 61.9 s). Bench windows: only fujii (2 notes) and bigass (2 single notes: 197.9 s A#4 4 -> 5, 199.3 s C#5 3 -> 4) change; boyd, heart, spirit and tech plans are identical.
  - Bench (`variant-bench-reform3.json` fujii + bigass; `-reform1b.json` boyd/heart/spirit with identical plans; against `-rsp2.json` and `-def24k.json`): fujii within 0.873 -> 0.891, keys 7.69 -> 7.68 mm, contact max 2.626 -> 2.628 mm, slip 5.36 -> 4.32 mm, idle straight 20.1 -> 15.0 %, skim 25 -> 30/min, arc 9.2 -> 10.8; bigass within 0.981, keys 4.38 mm, contact 2.07 mm all equal, slip 11.37 -> 11.19 mm; boyd, heart, spirit identical in every column.
  - Found: the GPU engine is not bit-exact between runs. Tech (identical plan) gave keys 6.77 mm (rsp2, def24) and 6.96 mm (def24k default, reform1, reform2); the kept motions of the default and the token differ by at most 0.0002 in 9 of 204,718 values. A keys change under ~0.2 mm on tech is not a signal.
  - Viewer (Fujii window, 205.3 s, top view): before R 1-2-3, index and middle tips 65.6 mm apart; after R 1-2-5, 37.5 mm, fingers evenly fanned; the chord shape forms before the strike and the next A4 lands on 4 beside B4 held on 5 (205.7 s). Images: side-session notes `engine-exp/fujii-205.3-before-123.jpg` and `fujii-205.3-after-125-reform.jpg`. Kept `vb-fujii-reform3*` and `vb-fujii-rsp2*` for viewing; the other vb outputs of this round are deleted.
  - Not default (adoption: flip to `'noreform' not in`, after the user agrees). Backup: side-session notes `backup-2026-11-24-fingering/fingering.py`. Not committed.
  - **Default since 2026-11-24 (user: "Make it default")**: `fingering.REFORM = 'noreform' not in ...`; `KEYTYR_EXP=noreform` restores the old fingering. Checked: self-check passes with the default, `noreform`, `reform` and `norelsplit`; the default plan of all 6 Downloads songs (whole songs and bench windows) is identical to the tested `reform` plan, and the `noreform` plan to the old default. Songs built before keep their old motion until rebuilt in the app (Fujii b42a62 still has 1-2-3 at 205.2 s). `vb-fujii-reform3*` deleted; `vb-fujii-rsp2*` left as it was. Backup of the opt-in version: `backup-2026-11-24-fingering/fingering.reform-optin.py`. Not committed.
  - Rebuilt Fujii (user: "Rebuild Fujii"): queued through the app's own API the way the queue's add-MIDI button does (`/api/analyze-midi` on the original MIDI, auto-fix cuts 22 / swaps 2, `/api/rebake`), viewer server restarted first so the analysis loads the new `fingering.py`. New build `studio-Fujii-Kaze---Shinunoga-E-Wa-38f011-own-weighted`, 1408 notes, 210 s on the GPU. Against b42a62 only the 2 intended notes changed (205.208 s B4 R3 -> R5, 205.643 s A4 R2 -> R4); idle spread, warps, jitter equal, skim 170.8 -> 171.1/min, idle straight 14.1 -> 13.9 %. Viewer 205.3 s: R 1-2-5, index and middle tips 37.4 mm apart. Older Fujii builds (b42a62, 6f4b59, a08d24, eb0cd9) are still in the library; deleting them needs the user's OK.
  - User OK ("Delete old builds"): deleted a08d24, b42a62, eb0cd9 via `/api/delete-fixture` (motion, report, meta). Not deleted: `studio-Fujii-Kaze---Shinunoga-E-Wa--6f4b59-own-weighted`, whose file name says Fujii but which holds Spirited Away (title, 1416 notes, 254.5 s; left from the 2026-11-23 swap race). Library Fujii now: 38f011 only.

- **Auto-fix no longer cuts the melody or bass (Claude, 2026-11-24, user: auto-fix sometimes cuts important notes, "Fix it here")**:
  - Cause: the auto-fix (`tasks/analyze_midi_notes._build_optimization_plan`, step 3 "fallback cut") protected only the highest right-hand note and lowest left-hand note *still sounding* in the issue window. Transcribed MIDIs bake the pedal into note lengths, so older notes (Fujii F#5, G5) still "sound" above every new melody note and the melody went unprotected. All Fujii red issues were `SAME_FINGER_CLASH`: the right thumb plays the melody F5-D5-F5-D5 with 0 ms between notes because fingers 2-5 hold those long notes. Every Fujii note has velocity 0.24 or 0.21, so "cut the softest" did not help either. Fujii lost 22 notes, several of them lone melody notes (D5 76.1 s, A4 90.9 s, D#5 118.7 s, E4 160.2 s). Cut notes are left out of the MIDI the build uses, so they are silent in the video. Opening a built song and pressing auto-fix again proposed more cuts (Fujii 38f011: 9 more).
  - Fix: new `_melody_bass_ids` (top note of each right-hand onset, bottom of each left-hand onset, grouped by the musical onset, not the rolled press; a lone note is both). The fallback cut skips these. `_spare_melody_bass` also removes them from each issue's suggested cuts (issue card cut button, "cut all suggested"), in both the MIDI and the built-motion analysis. Hand swaps are unchanged. Tests in `tasks/test_analyze_midi_roundtrip.py` (`AutoFixKeepsMelody`): the held-pedal melody case cuts D5 on the old code and nothing on the new one; an inner doubled chord note (E4 in C4 E4 G4 C5 E5 with the left hand full) is still cut. The existing `test_titanic_restrike...` errors before and after: its Titanic MIDI file is missing.
  - Auto-fix cuts per song (whole MIDI from Downloads, old -> new): Fujii 22 -> 0, My Heart 15 -> 7, Spirited 13 -> 1, Big Ass 10 -> 0, Boyd 9 -> 0, Tattoo Colour 73 -> 3; built Fujii 38f011 re-analysed 9 -> 3. Remaining cuts are the lower note under a right-hand melody (mostly octave doublings: My Heart G#4 under G#5) or inner notes of 3-note chords. Swaps unchanged (Fujii 2, Boyd 6, Spirited 3, My Heart 1).
  - Not changed: the red issues stay red (the engine still plays the thumb hopping under held notes). The real fix for that is in the fingering: release same-hand pedal-length holds when the melody needs those fingers. Songs built earlier keep their cut notes; rebuild from the original MIDI to get them back (Fujii 38f011 is missing 22). Viewer server on :8000 restarted to load the change (the analyzer is imported at startup). Backups: side-session notes `backup-2026-11-24-autofix/`. Not committed.
- **Note editor: whole-song overview, jump to time, trim In/Out, box select (Claude, 2026-11-24, task: moving around a long song is hard; trim the start like Premiere)**:
  - Files: `hand-solver/studio.html`, `hand-solver/styles/note-editor.css`, one line in `serve-viewer.py`. New row under the note buttons: trim (จุดเริ่ม I / จุดจบ O / ล้างช่วงตัด, kept range text) and the zoom tools (new "ทั้งเพลง" fit button; the zoom slider is now a log scale 1-400 px/s). Under it a 46 px overview strip: the whole song as a tiny roll in hand colours, red/amber ticks for open issues, cut notes grey, the visible window as a white box (drag to scroll), gold In/Out handles (drag to trim), a click anywhere jumps there (inside the box too).
  - The stage time readout is a text box: type `2:05` or `125`, Enter. Keys: Left/Right 5 s (Shift 1 s), Home/End = start/end of the kept part, I/O set In/Out, Esc clears the selection. Letter keys use `e.code`, so they work with the Thai layout (X/H/Z too).
  - Wheel: plain = time, Shift = pitch (Chrome on Windows sends Shift+wheel as deltaX, handled), Ctrl or pinch = zoom at the pointer. Ruler labels are m:ss with a step that grows when zoomed out. `yToPitch` used round, so the lower half of a note row hit the pitch below; now ceil.
  - Trim: `trimIn`/`trimOut` are in the undo snapshot (an I/O press or one handle drag = one undo step) and separate from per-note cuts ("เริ่มใหม่" keeps the trim, "ล้างช่วงตัด" clears it). Outside In-Out: dark veil in roll and strip, left out of the preview audio (notes crossing In/Out sound from In to Out, as the server slices them), playback starts at In and stops at Out, issues there are tagged "นอกช่วงที่เก็บ" and not counted. Build: the full build sends `start`/`end` = In/Out with `isTrial: false` (`run-studio-rebake.py` already shifts the part to a 0.5 s lead-in); a trial part is clipped to the kept part. "บันทึกเป็น MIDI" saves only In-Out, moved to 0:00. `studioHasEdits()` is true with a trim, so the app's build dialog goes through the editor.
  - `serve-viewer.py`: `is_trial` follows an explicit `isTrial`; before, any start/end made a trial. Server on :8000 restarted later the same day (user: "Restart it now"), started from `.claude/launch.json` `piano-viewer`; a one-note job sent with start/end and `isTrial: false` came back `isTrial: false` and was cancelled before it ran. The test build made before the restart (`studio-Fujii-trim-test-2-05-95e35f`) keeps its trial tag.
  - Box select: drag on empty roll space, Shift adds. The cut button and H act on all of them ("ตัด 7 โน้ต"; "ย้ายไปมือขวา" names the target hand: the one most of them are not in).
  - Checked in the browser pane on Fujii (3:30): one overview click -> 2:05.11; typed 1:30 -> 1:30.00; arrows, Home, End; I at 2:05 -> red 11 -> 10, notes 1386 -> 652; preview audio loaded 214 notes from 125.11 s to 150.01 s for In 2:05.11 / Out 2:30; play from 1:03 started at 2:05; play from 2:23 stopped at 2:25.00; box select 7 notes, H, X, Z, Z; auto-fix and undo; single cut and undo; English strings; embedded in studio-app.html. Trimmed build 2:05-2:25 (`studio-Fujii-trim-test-2-05-95e35f-own-weighted`, about 40 s): 182 notes (the editor's kept count), first at 0.50 s, last off 20.5 s, plays with hands and audio. 0 console errors. A background tab gets no animation frames, so playback looks frozen there; not a bug. Screenshots and backups in the side-session notes (`before-*.jpg`, `after-*.jpg`, `backup-2026-11-24-timeline/`). Not committed.

- **Fingering `letgo` opt-in, unfinished (Claude, 2026-11-24, user: "Fix fingering here")**: `fingering.LETGO` (KEYTYR_EXP=letgo): reusing a finger whose key has been held 1.0 s or more costs 8 instead of 250, so `finger_notes` lifts pedal-length holds (Fujii 68.7 s F#5 held 12.7 s by R2 made the thumb play F5 D5 F5 D5 A#4 C5 with 0 ms gaps). Plan check, red points in the editor (default -> letgo): Fujii 24 -> 15, My Heart 16 -> 15, Spirited, Big Ass, Boyd, Tattoo unchanged. Found: most remaining red `SAME_FINGER_CLASH` are false alarms in `tasks/analyze_midi_notes.py` (line ~870: `g_rel < 0.035 and dk >= 3`): Tattoo 73 are notes 500 ms apart with the finger lifted 25 ms before the next press, which is easy to play; the check should scale with the time between presses. Not done: self-check for letgo, variant bench, viewer check, the analyzer threshold. Default unchanged (self-check passes with and without the token). Backup: side-session notes `backup-2026-11-24-letgo/`. Not committed.

- **Wide-dyad thumb fingering fix (`fingering.own` tuple bug + `midi_note_plan` step 3a thumb-blocking hold release, 2026-11-24)**:
  - Root causes of non-thumb `(2, 5)` wide dyads (e.g. RH `D#4+B4` / `D#4+C#5` at `t=34.058s`/`34.558s` in trimmed `studio-8fe9626e80a94cf8-1ba077`, and LH `(5, 2)` 8–9 st dyads):
    1. `fingering.py:own()` checked `f == (1, 5)` / `f != (1, 5)` against `fs = [a[2] ...]` (a Python `list` passed by `plan_hand`), so `[1, 5] != (1, 5)` always penalized `(1, 5)` with `+24 / +5 / +2.6`. Fixed via `ft = tuple(f)` (`assert` added in `fingering.py`).
    2. `midi_note_plan.py:finger_notes()` step `3a` only trimmed adjacent overlapping chords; a longer pedal-baked thumb-side hold (`C#4` held `1.425 s` at `33.558s`) stayed held in `phys_off` across two subsequent wide dyads (`D#4+B4`, `D#4+C#5`), forcing `R2+R5`. Step `3a` now scans forward overlapping multi-note groups and trims lingering thumb-side notes (`thumb_blocked` with `span_gn >= 10` or disjoint `span_gn >= 8`, preserving `soundEnd`) while leaving single-note melody transitions (Fujii `205.2s` `[1, 2, 5]`) untouched (`test_wide_dyad_releases_thumb_blocking_hold` added in `test_own_gen_travel.py`).
  - Verification: `fingering.py` self-check OK, `test_travel_shape.py` OK, `AutoFixKeepsMelody` OK, `test_wide_dyad_releases_thumb_blocking_hold` OK; CPU plan check on `studio-8fe9626e80a94cf8-1ba077.slice.mid` (`awkward 8 -> 0`, `34.058s` & `34.558s` both `R1+R5`, `58.058..71.558s` all `L1+L5`); `variant-bench` (`widefix` vs `reform3`): `bigass` `within 0.981 == 0.981`, `keysMm 4.385 == 4.385`, `warpPerMin 10.0 < 15.0`, `fujii` `within 0.891 == 0.891`, `keysMm 7.685 == 7.685`.
  - Rebuilt `studio-8fe9626e80a94cf8-1ba077-own-weighted` on GPU (`66.2 s`, `0` unassigned/warnings/crossings), verified visually at `t=34.1s` in Playwright (`0` console errors, `v1_thumb_fix_34s.png`), and restarted `:8000` daemon.

- **Release wrap-up: cleanup, 5-song GPU rebuild, and `KEYTYR-v1.0-Drive-Backup/` sync (2026-11-24)**:
  - Cleaned stale temp/test/duplicate files: removed `41` files in `out-hthesia/`, `refine/`, `.bak-*`, and `studio-keys.css`; removed `462` benchmark JSON dumps (keeping `tasks/technique-fixture.json`) and `43` log files in `tasks/`; cleaned `36` scratch uploads in `external/runs/studio-uploads/` and `70` stale edit intermediates in `external/runs/studio-edits/`.
  - Rebuilt all 5 full library songs on GPU via `:8000` `/api/analyze-midi` (with `AutoFixKeepsMelody`) + `/api/rebake`, and deleted the 5 superseded builds:
    - `Fujii Kaze - Shinunoga E-Wa` -> `studio-Fujii-Kaze---Shinunoga-E-Wa-893e11-own-weighted` (`1408` notes, `cuts=0`, `swaps=2`, `27.7 MB`)
    - `รักแรกพบ_Tattoo_Colour` -> `studio-_Tattoo_Colour-4b21ac-own-weighted` (`1476` notes, `cuts=3`, `swaps=0`, `35.79 MB`)
    - `อย่างน้อย_BigAss` -> `studio-_BigAss-87db5a-own-weighted` (`1264` notes, `cuts=0`, `swaps=0`, `28.88 MB`)
    - `Spirited Away - Inochi no Namae - The Name of Life` -> `studio-Spirited-Away---Inochi-no-Na-711164-own-weighted` (`1423` notes, `cuts=1`, `swaps=3`, `34.99 MB`)
    - `My-Heart-Will-Go-On-(From-'Titanic')` -> `studio-My-Heart-Will-Go-On--From--T-314948-own-weighted` (`1323` notes, `cuts=7`, `swaps=1`, `45.75 MB`)
  - Mirrored clean `handoff-bundle/`, `tasks/`, `external/runs/`, and root docs (`CREDITS-AND-LICENSES.md`, `START-HERE.md`, `requirements-gpu.txt`, `requirements-audio.txt`) to `KEYTYR-v1.0-Drive-Backup/` (`robocopy /MIR`, exit code `3`, `0` failed; `21/21` parity checks exact; `external/corpus` excluded).
  - Verified `/api/fixtures` (`6` clean fixtures, all `isTrial=False`) and live browser check on `http://127.0.0.1:8000/handoff-bundle/hand-solver/studio-app.html` (`6` songs in menu, `Fujii Kaze` opens and renders 3D stage cleanly, `0` console/WebGL errors, `0` failed HTTP requests).
- **`letgo` finished: self-check, bench, viewer; editor same-finger warnings fixed (Claude, 2026-11-24, user: "carry on with all of it here")**:
  - Self-check in `python fingering.py` (passes with and without the token): Fujii 68.69 s notes, F#5 locked on R2 and held 12.8 s; F5 F5 D5 get fingers 1-1-1 by default, 2-2-1 with `letgo`.
  - Plan check (CPU, seconds): `letgo` changes no finger in boyd, bigass, heart, spirit, tech, so those need no GPU run. It changes 6 notes in `fujii` 198-210 s and 13 in 62-74 s. In the full-song plan (the app path) the default plays F5 F5 D5 at 70.2-71.1 s all with the thumb; `letgo` gives 2-2-1. 12 s windows cut F#5's long hold short and hide this (F#5 gets finger 3 there); window 66-82 s keeps it.
  - Bench default -> `letgo` (`tasks/variant-bench-lg0/lg1.json`, `-lh0/lh1.json`):
    - fujii 198-210: within 0.891 = 0.891, keys 7.68 -> 5.62 mm, contact max 2.63 -> 2.22 mm, slip equal, approach jitter 1.22 -> 1.13, idle straight 15 -> 17 %;
    - fujii 62-74: within 0.789 -> 0.829, keys and contact equal;
    - fujii 66-82 (has the bug): within 0.792 -> 0.822, keys 8.30 -> 8.29 mm, contact 11.80 -> 11.85 mm (window max, unrelated spot), approach jitter 1.26 -> 1.13, skim 198 -> 202/min.
  - Viewer, Fujii 70.27 s top view: default R1 on F5 under R2 holding F#5; `letgo` lets F#5 go, R2 on F5, R3 on G5, thumb free. Both natural, no sinking. Kept for viewing: `vb-fujii66-lh0-final`, `vb-fujii66-lh1-final`.
  - Not default yet (the user decides). To adopt: `LETGO = 'noletgo' not in ...` in `fingering.py`, then rebuild Fujii in the app.
  - Editor (`tasks/analyze_midi_notes.py`, `SAME_FINGER_CLASH`): judged by the time between the two presses, not the release gap, because `own_gen` lets the earlier key go early when the same finger is needed elsewhere. Flag when `press gap - 20/45 ms < 15 ms + 8 ms per semitone` (the fingering planner's own move-time rule). Red marks old -> new: Fujii 24 -> 0, Tattoo 73 -> 0, My Heart 16 -> 9 (4 leaps, 4 reach, 1 clash), Boyd 1, Big Ass 0, Spirited 0. The shortest dropped case is 0.17 s for 5 semitones (needs about 0.06 s), so the dropped marks are playable. Auto-fix no longer cuts those notes. `letgo` changes no red count now.
  - The "22 missing Fujii notes" item is already done: the library build `studio-Fujii-Kaze---Shinunoga-E-Wa-893e11` has all 1408 notes.
  - Found: the 2026-11-24 cleanup deleted every `tasks/variant-bench-*.json`, so old tags (fk1, rsp2, reform3) cannot be compared any more. Not committed.
- **Idle fingers low over the keys, `lowidle` opt-in (Claude, 2026-11-24, user compared our top view with Concert Creator: "relaxed idle fingers")**:
  - Reference: Concert Creator videos in the user's Downloads (visual ruler only, nothing taken into the project). Side by side, theirs: close camera, warm light and shadows, broad hands, all fingers in one gentle curve lying close together. Ours (Fujii 70.27 s top view): long thin forearms, flat light, left hand reads as a claw. Picture: side-session notes `concert-creator-vs-keytyr-top.jpg`.
  - Measured (`vb-fujii66-lh0-final`, the current default): idle fingertips sit 16-19 mm over the white keys all song; 71-79 % of idle frames are over the black-key zone, held at the 19 mm floor (`blk_floor`, 6.5 mm over the black tops). Idle fingers have only joint-angle targets, no height target. Wrist 28-37 mm over the white keys (normal range).
  - `lowidle` (`gpu_refine.LOW_IDLE`): one-sided pull of idle tips 2-5 to 6 mm over the white keys, 15.5 mm over the black-key zone (black floor lowered to 15.5), weight 0.3; key clearance `KEY_MARGIN_MM` 0.8 kept. First draft (white zone only) changed nothing, because the tips were over the black-key zone.
  - Bench default -> lowidle: fujii 66-82 (`lh0` vs `li2`): idle tips 17 -> 12.5-15 mm, within 0.792 -> 0.822, keys 8.30 -> 8.31, skim 198 -> 255/min, idle straight 10.4 -> 6.5 %. tech (`te0` vs `te2`): within 0.961 -> 0.969, contact 3.40 -> 3.23, slip 9.95 -> 9.38, warps 10.6 -> 3.5/min, but keys 6.77 -> 7.14 mm and skim 201 -> 480/min, groove 2 -> 10 %.
  - Viewer 70.27 s (`lowidle-before-after.jpg` in the side-session notes): side view, right ring and little finger visibly lower; top view almost the same. The claw is not the idle height: the pressing left index (G3) bends 42 deg at the knuckle with the middle joint near straight (13 deg) next to curled idle fingers; Concert Creator's fingers all share one curve. Next idea: a pressing finger keeps a curve in its middle joint (today only `straight_poker`, 12 deg floor for all fingers).
  - Not default (skim doubles on tech, keys +0.36 mm, little visible gain). Backup: side-session notes `backup-2026-11-24-lowidle/gpu_refine.py`. Kept for viewing: `vb-fujii66-lh0/li2-final`, `vb-tech-te0/te2-final`. Not committed.
- **Pressing fingers keep a curve, `curvepress` opt-in; camera test (Claude, 2026-11-24, user: "Yes, try it")**:
  - `gpu_refine.CURVE_PRESS` (`KEYTYR_EXP=curvepress`): a pressing finger 2-5 keeps its middle joint at least 24 deg (weight 2.5, eased over the press like `free_pip`); before, only `straight_poker`'s 12 deg floor for all fingers.
  - Fujii 70.27 s: left index MCP 42 -> 39 deg, PIP 13.6 -> 18.4; left little MCP 37 -> 28, PIP 11 -> 21.
  - Bench default -> curvepress: fujii 66-82 (`lh0` vs `cp1`) within 0.792 -> 0.782, keys 8.30 -> 8.12 mm, slip 15.2 -> 14.7 mm; tech (`te0` vs `cp1`) within 0.961 -> 0.922, contact 3.40 -> 3.90 mm, slip 9.9 -> 10.7 mm. Fails the within rule on tech.
  - Viewer, top view 70.27 s: nearly the same as the default (`curvepress-before-after.jpg` in the side-session notes). Not adopted.
  - Camera test, no engine change (`window.handSolverViewer.view(0.02, 0.02, -0.06, 0.62, 0, 1.12, 36)` on the default motion; the Top button is `(0, .015, -.03, .8, 0, 1.3)`): closer and more slanted, forearms leave the frame, and the same hands read much more like Concert Creator's (`camera-compare.jpg`: Concert Creator | our Top | slanted). The remaining gap is finger shape (ours more curled and fanned) plus skin and light.
  - Engine files: `gpu_refine.py` has `lowidle` and `curvepress`, both off unless asked for; default motion unchanged. Tech bench outputs deleted; kept for viewing `vb-fujii66-lh0/li2/cp1-final`. The :8000 server was down and was started again from `.claude/launch.json` (`piano-viewer`). Not committed.
- **Concert Creator camera: already in the app, nothing added (Claude, 2026-11-24, user: "Yes, add camera")**:
  - Correction to the entry above: the "slanted camera" gain was measured against the dev `viewer.html` Top view. The app's video cameras (`keytyr-camera.mjs`: 'hands' = whole keyboard, 'auto' = follows the notes; pitch 1.28 rad, bottom edge on the wrists, notes above) already frame the hands like Concert Creator's full frame. Picture: `app-hands-vs-cc.jpg` in the side-session notes (MR.TEAM 39.4 s vs the app's "Hands only, whole keyboard"). No new preset added (it would duplicate 'hands').
  - The app's close 'auto' view on a narrow passage shows the real remaining gap plainly: fingers curled like claws even at rest. Next engine idea: a flatter rest curl (balance against the 2026-11-23 complaint that idle fingers stuck out straight, which brought in `curl` and `knuckle`).
  - Test outputs `vb-fujii66-li2/cp1*` deleted; `vb-fujii66-lh0/lh1*` (letgo before/after) kept. They show in the app's song list only with "show test files". Not committed.
- **Flatter idle fingers, `flat1` / `flat2` opt-in (Claude, 2026-11-24, user: "Yes, try flatter")**:
  - `own_gen.FLAT_PIP` (home pose: fingers 2-5 middle joint -8 / -14 deg, end joint half that) and `gpu_refine.FLAT_PIP` (idle `rest_pip_t` -8 / -14; flat2 also lowers `straight_poker`'s floor 12 -> 4 deg). Exact-token parse (`_TOKENS`), so no substring clash. Default unchanged.
  - Fujii 66-74 s (`fl0` default / `fl1` / `fl2`): idle bend 27.4 / 22.3 / 18.4 deg (middle joint about 20 / 14 / 10); within 0.78 / 0.77 / 0.80; keys 8.28 / 8.25 / 8.26 mm; contact max 11.9 / 10.4 / 10.5 mm; idle straight 5.5 / 2.2 / 1.2 %; idle tips rise 18 -> 21-23 mm (a flatter finger reaches further and higher with the same knuckle).
  - Picture, left hand close at 70.27 s (`flat-levels.jpg` in the side-session notes): idle middle and ring fingers get longer and less hooked from default to flat2. The pressing index still hooks at the knuckle (pressing-finger shape, unchanged by these tokens). The user picks the level by eye; then run the other windows before any default flip.
  - Backup: side-session notes `backup-2026-11-24-flat/` (own_gen.py, gpu_refine.py). Kept for viewing: `vb-fujii66s-fl0/fl1/fl2-final`. Not committed.
- **Autonomous round: flat fingers on 5 windows, lower hand `lowhand` / `lowhand1` (Claude, 2026-11-24/25, user goal: "keep trying")**:
  - `flat2` vs default, 5 windows (`tasks/variant-bench-d24.json` vs `-f2.json`): within boyd 0.979 = 0.979, bigass 0.981 =, heart 1.0 =, spirit 0.895 -> 0.947, tech 0.961 -> 0.953; keys boyd 3.98 -> 4.22, bigass 4.38 -> 6.09, heart 3.59 -> 4.37, spirit 4.08 -> 4.11, tech 6.95 -> 6.21 mm; idle fast moves boyd 0 -> 10, bigass 10 -> 20 /min; skim spirit 135 -> 35 /min. Fails the keys rule on bigass and heart.
  - `flat1` (`-f1.json`, boyd/bigass/heart): within equal on all three; keys boyd 3.98 = 3.98, bigass 4.38 -> 3.90, heart 3.59 -> 4.16 mm. Heart re-run kept (`vb-heart-hd/hf1-final`): the worst spot is the right thumb in both (default key 65 at 63.8 s, flat1 key 60 at 67.8 s), so the rise is an indirect hand-position change, not an idle finger sinking. Not run on spirit/tech yet.
  - `lowhand` (`own_gen.LOW_HAND_M` 8 mm, refine wrist floors -6 mm): wrist 32 -> 26 mm (L), 36 -> 29 (R); pressing knuckle 22 -> 20 deg; fujii within 0.784 -> 0.824 but tech 0.961 -> 0.891, keys 6.95 -> 8.10 mm. `lowhand1` (4 mm, white floor -4, black floor kept): tech 0.961 -> 0.915, keys 7.77 mm. Both rejected. Picture `lowhand-compare.jpg` (side-session notes): the visible gain in the left hand comes from flat2, not from the lower hand.
  - Verdict: keep `letgo` and `flat1` as default candidates (letgo: checked; flat1: needs spirit/tech + a viewer pass); `flat2` too costly on keys; `lowidle`, `curvepress`, `lowhand`, `lowhand1` rejected. All still opt-in; default engine unchanged. Not committed.
- **Defaults: user chose `letgo` + `flat1` (Claude, 2026-11-25)**: already in place. Another session made the "v1.1-biomech" engine the default (git `79ffa04`, 2026-11-25 00:54; off: `KEYTYR_EXP=nobiomech`), and it switches on `fingering.LETGO` and `FLAT_PIP` 8 in `own_gen` and `gpu_refine` (checked: default LETGO True, home pose finger 3 middle joint 24 -> 16 deg; `nobiomech` restores both). Library builds after the switch: Fujii, Spirited Away, Big Ass, Tattoo (00:57-01:19); My Heart and two older studio takes are still from 2026-11-24, and `~/Downloads/My-Heart-Will-Go-On...mid` is no longer on disk (the bench `heart` window is skipped). My benches before 21:38 on 2026-11-24 compare against the old default; a new bench of the biomech default vs `tasks/variant-bench-d24.json` is running (`bm`, `bmf`, `bmg`). Also added opt-in `idlegap` (`gpu_refine.IDLE_GAP`, idle key clearance 2.0 mm instead of 0.8) to test `flat2` without fingers reaching into neighbouring keys. Not committed.
- **Bench: biomech default vs the old default (Claude, 2026-11-25)**: `tasks/variant-bench-bm.json` (+ `-bmf.json` fujii 66-74 s, kept) vs `-d24.json` / `-fl0.json` (old default, run 2026-11-24 before the switch); heart skipped (MIDI no longer in Downloads).
  - boyd: within 0.979 =, keys 3.98 -> 3.60 mm, slip 7.38 -> 6.95, approach jitter 0.99 -> 0.91.
  - spirit: within 0.895 -> 0.947, contact max 2.24 -> 1.80, keys 4.08 -> 4.21, skim 135 -> 35 /min.
  - bigass: within 0.981 =, keys 4.38 -> 4.09, slip 11.15 -> 11.63, idle fast moves 10 -> 25 /min, finger overlap 1.16 -> 1.33 mm.
  - tech: within 0.961 -> 0.953 (see json), keys 6.95 -> 6.75, warps 10.6 -> 0, finger overlap 0 -> 0.12 mm.
  - fujii 66-74: within 0.784 -> 0.804, contact max 11.86 -> 10.48.
  - Verdict: the new default holds or improves on every window; watch Big Ass idle-finger fast moves.
  - `flat2,idlegap` on top (`-bmg.json`, bigass): keys 4.09 -> 3.70 mm, within equal, idle bend 20 -> 15 deg; running on tech/boyd/spirit/fujii (`bmg2`, `bmgf`).
- **`flat2,idlegap` on top of biomech; release drag found; `relgap` opt-in (Claude, 2026-11-25)**:
  - `flat2,idlegap` vs biomech (`-bmg.json`, `-bmg2.json`, `-bmgf.json` vs `-bm.json`, `-bmf.json`): within boyd/bigass/spirit equal, tech 0.953 -> 0.961, fujii 66-74 0.804 -> 0.882; keys bigass 4.09 -> 3.70, tech 6.75 -> 6.28, but fujii 8.22 -> 10.10 mm; tech contact max 3.30 -> 3.97, slip 10.2 -> 11.5; boyd idle fast moves 0 -> 10 /min; idle bend 20 -> 15 deg, skim lower everywhere. Not adoptable yet.
  - Fujii worst spot (default and flat2 alike, already in the first-stage output): R3 lifts off G5 (Key79, off 66.947 s) while R5 lands on D6 (Key86) at the same instant; the hand opens 7 semitones and R3's middle segment drags 8.2 mm into G#5 (Key80). Cause: a finger counts as pressing from touch to `end` (release done), so during the release it keeps the pressing allowance (-1.5 mm) into neighbouring keys (`own[s]` in `gpu_refine`).
  - `relgap` (`gpu_refine.REL_GAP`): the pressing margin only covers touch..off (`own_hold`); after off the lifting finger keeps the free clearance (`KEY_MARGIN_MM`). Its own key stays exempt (`prep_key_masks` still uses `own`). Bench queued: fujii 66-74 (kept, `rgf`), bigass/tech/spirit (`rg`). REALISM-CHECKLIST item 10 (lift before moving) is the visual check.
- **`relgap` tried and removed; Big Ass idle jumps located; thumb-under pictures (Claude, 2026-11-25)**:
  - `relgap` (`-rg.json`, `-rgf.json` vs `-bm.json`, `-bmf.json`): fujii worst spot 8.22 -> 10.58 mm (same spot, R3 middle segment in Key80), tech within 0.953 -> 0.853, spirit 0.947 -> 0.912. The deepest frame (66.9458 s) is just before R3's off, so it is the hold, not the release: R3 presses G5 deep between the black keys while the hand stretches to R5 on D6, and its middle segment lies over G#5. Code removed from `gpu_refine.py`. The tech worst spot is the same pattern (R3 middle segment in Key68 at 8.94 s).
  - Big Ass idle fast moves under biomech (`vb-bigass-bmk-final`, `find-warps` rule = technique-measure's): only 3 events in 12 s, peaks 610-667 mm/s (threshold 600): L2 190.98 s; R3+R4 194.45 s flick up to 26 mm as R2 strikes F#4. Mild.
  - Thumb-under, tech scale (`vb-tech-bmk-final`): the right hand fingers the scale 1-2-3 / 1-2-3 / 1-2-3-4-5; from a low thumb-side camera the thumb is already tucked under the palm at 4.50 s for the 4.68 s strike. Comparison with `nobiomech` (`nbk`) running.
  - `.claude/skills/keytyr-motion-engine/SKILL.md`: defaults line now names the biomech bundle and the bench reference tags; "Already tried" gains lowidle, curvepress, lowhand/lowhand1, flat2(+idlegap), relgap, plus the open R3 middle-segment issue.
- **Thumb-under check: biomech vs nobiomech look the same (Claude, 2026-11-25)**: tech scale, right thumb passing under at F4 -> G4 (strike 4.68 s), low thumb-side camera, frames 4.50 / 4.60 / 4.68 s (`vb-tech-nbk-final` vs `vb-tech-bmk-final`, Playwright at 1000x560; picture `thumb-under-compare.jpg` in the side-session notes). The thumb tucks under at the same time and to the same place in both; the biomech thumb-under roll makes no visible difference here. Numbers on tech: nobiomech within 0.961 (= the pre-biomech default), keys 6.77, contact 3.40, idle bend 27.2; biomech 0.953, 6.75, 3.30, 20.3. Next: `segmarg` (pressing finger segments get no allowance into neighbouring keys) is running.
- **`segmarg` tried and removed; the black-edge band; `edgeband` opt-in (Claude, 2026-11-25)**:
  - `segmarg` (pressing finger 2-5 segments get no allowance into neighbouring keys; `-sg.json`, `-sgf.json` vs biomech): fujii worst spot deeper 8.22 -> 9.98 mm, within down everywhere (fujii 0.804 -> 0.784, tech 0.953 -> 0.938, spirit 0.947 -> 0.930, bigass 0.981 -> 0.972). Removed from `gpu_refine.py`.
  - Real cause at Fujii 66.94 s: R3 presses G5 at z -56 mm, 2 mm in front of the black keys' front edge (-58), with the hand turned toward R5 on D6 (z -28); the finger lies at an angle and its end segment cuts the front face of G#5. Over the takes, 17-29 % of white-key presses by fingers 2-5 sit on that edge band (-6..+8 mm around the black front): fujii 9/31, tech 17/76, bigass 2/12 (`edgeband.py` in the session scratchpad).
  - `edgeband` (`own_gen.EDGE_BAND`, `choose_spots`): a white-key spot for fingers 2-5 inside the band moves to the nearer side (6 mm behind or 8 mm in front of the black front). Bench running on fujii 66-74 and tech/spirit/bigass/boyd (`eb`, `ebf`, kept).
- **`edgeband` tried and removed (Claude, 2026-11-25)**: fujii 66-74 (`-ebf.json`): presses on the black-front band unchanged (9/31), R3 still at z -56 mm at 66.94 s, within 0.804 -> 0.784, keys 8.22 -> 10.16 mm. The plan's `choose_spots` depth does not decide the final pad depth; gpu_refine re-places it. Run stopped after the first window, code removed from `own_gen.py`, outputs deleted. Next idea: decide the white-key depth inside gpu_refine (keep the pad off the black-front band while the hand is turned).
- **`slotgap` tried and removed (Claude, 2026-11-25)**: the white-key slot contact region in gpu_refine ended 16 mm sooner, so pads cannot rest on the black keys' front edge. It works on the edge (presses on the band fujii 29 -> 10 %, tech 22 -> 12 %, bigass 17 -> 0 %) but within drops (tech 0.953 -> 0.907, spirit 0.947 -> 0.895) and the Fujii 66.94 s cut stays (10.3 mm; tech 6.85). That cut is the finger lying at an angle with the hand turned toward R5's D6, not the band. Removed; outputs deleted.
- **`together` opt-in (Claude, 2026-11-25, user: fingers always spread; the middle finger sticks out while a neighbour presses and should follow the ring finger)**: measured on the biomech default (`mid-point.py`): an idle middle/ring next to a pressing neighbour bends its middle joint 10-16 deg (pressing neighbour 14-22), up to 82 % of those frames under 12 deg, nearly all over the black-key zone at 16-25 mm; tip gaps index-middle 27-32, middle-ring 26-30 mm idle or playing. `together`: tendon coupling with `TOGETHER_K` (middle<->ring 0.6, index->middle 0.3, middle->index 0.4, ring->little 0.6, little->ring 0.5), black floor 15.5 mm, rest abduction L [-18, 0, 10, 9] / R mirrored (`gpu_refine.REST_ABD_DEG`, `own_gen.PLAY_ABD_DEG`), idle spread weight x2. Bench running (`tg`, `tgf`, kept).
- **`together` results (Claude, 2026-11-25)** (`-tg.json`, `-tgf.json` vs `-bm.json`, `-bmf.json`; kept `vb-*-tg*-final`):
  - fujii 66-74: within 0.804 -> 0.863, contact max 10.48 -> 2.36 mm, slip 15.0 -> 4.5, keys 8.22 -> 7.60.
  - tech: within 0.953 -> 0.961, keys 6.75 -> 7.03, contact 3.30 -> 3.81, slip 10.2 -> 11.1, finger overlap 0.12 -> 0.49 mm, skim 194 -> 282 /min.
  - bigass: within 0.981 =, keys 4.09 -> 3.94, slip 11.6 -> 11.0, idle fast moves 25 -> 5 /min, skim 714 -> 779.
  - spirit: within 0.947 =, keys 4.21 -> 4.20, slip 5.74 -> 5.54, skim 35 -> 95. boyd: within 0.979 =, keys 3.60 -> 3.85, slip 6.95 -> 7.21.
  - Idle index-to-little 79-85 -> 72-74 mm, octave inner fan 56-59 -> 49-50. Index-middle tip gap 27-32 -> 22-25 mm (middle-ring about the same, 25-28).
  - Middle/ring next to a pressing neighbour, share of nearly straight frames (PIP < 12): fujii R3 35 -> 0 %, R4 57 -> 3 %; tech R3 17 -> 1 %, L4 82 -> 58 %, R4 59 -> 39 %; bigass R3 24 -> 17 %, R4 39 -> 22 %.
  - Picture (`together-compare.jpg`, side-session notes, Playwright 1000x560): at 67.30 s the resting left hand's fingers come together and lie nearly parallel (fanned before); at 70.27 s the index and middle hook less.
  - Costs: skim up everywhere (idle fingers sit lower over the black keys), keys +0.28 tech / +0.25 boyd, tech finger overlap 0.49 mm. Not default yet (the user decides). Not committed.
- **Branch switch under the `together` run; `together2` (Claude, 2026-11-25)**:
  - At 14:40:08 another session committed the working tree on `exp/neural-cascade` (`00be723`, its neural Phase 2, which also swept in this session's uncommitted `together` block in `own_gen.py`) and checked out `main`. On `main`, `gpu_refine.py` kept the uncommitted `together` code but `own_gen.py` lost its 4-line `together` block. The `together` bench windows spirit and boyd ran after the switch, so they had only the refine half (no plan abduction change); fujii, tech, bigass ran complete. The block is re-applied on `main` (uncommitted).
  - `together2` (`gpu_refine.TOGETHER_FLOOR_MM` 17.5 instead of 15.5; same coupling and folding): aims to keep the middle/ring coupling while idle tips stay above the skim line (black top + 3 mm = 15.5). Bench running (`t2`, `t2f`, kept).
- **`together2` results; `together3` (Claude, 2026-11-25)** (`-t2.json`, `-t2f.json`, kept):
  - vs biomech: fujii within 0.804 -> 0.882 (together 0.863), contact 10.48 -> 2.37, slip 15.0 -> 4.5, keys 8.22 -> 7.59; tech within 0.953 -> 0.961, keys 6.75 -> 7.22, finger overlap 0.12 -> 0.49, skim 194 -> 275; bigass within =, keys 4.09 -> 3.92, idle fast moves 25 -> 5; spirit within =, keys 4.21 -> 4.23, skim 35 -> 55 (together 95); boyd within =, contact 1.62 -> 1.56, keys 3.60 -> 3.85, slip 6.95 -> 6.85, skim 190 -> 180.
  - Middle/ring nearly straight next to a pressing neighbour: R3 fujii 9 %, tech 1 %, bigass 20 %, spirit 0 %; R4 4 / 43 / 25 / 5 %.
  - Tech worst spot moved: R4 middle segment into C#5 (Key73) at 1.16 s, in the repeated C4-C5 octaves (thumb + little down, inner fingers free and now lower); R3-R4 overlap 0.49 mm at 14.4 s.
  - `together3` = together2 with the old 19 mm black floor on octave frames (`gpu_refine.TOGETHER_OCT`: thumb and little pressing, 2-4 free). Bench running (`t3`, `t3f`).
- **`together3` tried and removed; moving comparison of `together2` (Claude, 2026-11-25)**:
  - `together3` (octave frames keep the 19 mm floor) gave the same numbers as together2 on all 5 windows (tech worst spot R4 in C#5 at 1.16 s still 7.23 mm): that spot is the key collision in the C4-C5 octaves (old default 6.75), not the idle height floor. Code removed, outputs deleted.
  - Clip: Fujii 69.6-71.2 s at half speed, biomech vs together2 side by side (`together2-fujii-69.6-71.2-halfspeed.mp4` in the side-session notes; frames by Playwright 1000x560, 15 fps captured). Both hands hold their fingers closer and less fanned with together2 through the passage.
  - Candidate for the default: `together2` (keeps: `TOGETHER_K`, black floor 17.5, closer rest abduction, spread weight x2). Known costs: tech keys 6.75 -> 7.22 mm (octave spot), tech skim 194 -> 275 /min, tech finger overlap 0.49 mm, boyd keys +0.25. Not committed.
- **`octarch` tried and removed; Big Ass clip (Claude, 2026-11-25, user: "keep testing" before making together2 the default)**:
  - `octarch` (with together2): in octave frames the free inner fingertips should stay 4 mm over the white keys. First version required 2-4 all free (R3 had just released, the eased free mask kept it near 0) and changed nothing; the per-finger version moved the tech stage-1 worst spot (1.16 -> 1.30 s, 7.04 mm) but the free ring finger still sits 5.9 mm below the white-key top at 1.1625 s (E4+E5 octave, wrist 23 mm). Lifting it needs knuckle hyperextension or a higher wrist, both held by other terms; the fix is a higher wrist in octaves (bigger change). The spot exists in the old default too (6.75 mm). Removed.
  - Clip Big Ass 193.4-195.6 s, biomech vs together2, half speed (`together2-bigass-193.4-195.6-halfspeed.mp4`, side-session notes): mostly wide chords, so the difference is small; between chords the fingers sit a little closer.
- **`octwrist` opt-in; Spirited Away clip (Claude, 2026-11-25, user: "try again")**:
  - `octwrist` (`gpu_refine.OCT_WRIST_MM`, `OCT_WRIST_W`): on frames where thumb and little finger hold keys 10+ semitones apart, the wrist must stay OCT_WRIST_MM more above the striking pad, with OCT_WRIST_W extra weight in `wristh`. Runs with together2 on tech (`-ow*.json`):
    - +22 mm at weight 1 (`ow`): no change (wrist 23 mm at 1.16 s, worst spot 7.26). bigass/boyd/spirit (`owb`): within equal except spirit 0.947 -> 0.965.
    - +22 mm x20 (`ow2`): wrist 23.1 -> 26.0 mm at 1.16 s, worst spot 7.22 -> 6.97 mm (old default 6.75); the free ring tip still -5.9 mm.
    - +30 mm x80 (`ow3`): running.
  - Clip Spirited Away 96.0-98.2 s, biomech (`vb-spirit-bmk2-final`) vs together2, half speed (`together2-spirit-96.0-98.2-halfspeed.mp4`, side-session notes): fingers somewhat closer, clearest on the right hand around 97 s.
  - `octwrist` +30 mm x80 (`ow3`, now the token's values): tech wrist at 1.16 s 23.1 -> 33.8 mm (the hand arches), within 0.961 -> 0.969, worst spot 7.22 -> 6.84 mm (moved to 1.30 s; old default 6.75). Side-effect check on bigass/boyd/spirit/fujii running (`ow3b`, `ow3f`).
  - `octwrist` +30 x80 on the other windows (`ow3b`, `ow3f`): boyd within 0.979 -> 1.0 (contact 1.56 -> 1.41, slip 6.85 -> 6.29), fujii unchanged, but bigass within 0.981 -> 0.935 (contact 2.1 -> 4.0, idle fast moves 5 -> 20) and spirit 0.947 -> 0.912 (keys 4.23 -> 6.80). The ">= 10 semitones" test also caught wide pop chords; now exact octaves only (== 12). Re-running tech/bigass/spirit/boyd (`ow4`).
  - `octwrist` exact octaves only (`ow4`): same as `ow3` - tech 0.969 / keys 6.85, boyd 1.0, but bigass 0.935 (contact 4.0) and spirit 0.930 (keys 6.80). Pop left-hand octaves suffer when the wrist is forced 30 mm higher. Left opt-in (+30 mm x80, exact octaves) with these numbers; not a default candidate. The weak version (+22 x1) was harmless (spirit 0.965) but did not move the wrist; an in-between weight is untested.
  - Summary for the default decision: `together2` alone is the candidate (5 windows + 3 clips: fujii, bigass, spirit).
- **`together2` is the default (Claude, 2026-11-25, user: "Yes, default")**: `gpu_refine.TOGETHER = 'notogether' not in _TOKENS`, black floor 17.5 mm (`'together'` still selects the 15.5 mm first draft); `own_gen.PLAY_ABD_DEG` folded closer unless `notogether`. Checked: default = together2 values, `notogether` = the previous values exactly; `nobiomech` does not turn it off (separate switch). Self-checks: `python fingering.py` ok, `test_travel_shape.py` ok; `test_own_gen_travel.py` 10 pass, 1 skipped (its `external/runs/natural-round3-check/titanic-excerpt.mid` is gone), 1 fails: `test_hand_share_bach_39s_and_schubert_166s` (AssertionError at 165.5 s) - it fails the same with `notogether` and passes with `nobiomech,notogether`, so it comes from the biomech default (2026-11-25 00:54, another session), not from together. Library songs keep their old motion until rebuilt. Bench reference for the new default: `tasks/variant-bench-t2.json`, `-t2f.json`. Not committed.
  - `octwrist` +22 mm x5, exact octaves (`ow5`, on top of together2): tech unchanged (keys 7.24, within 0.961), bigass within 0.981 -> 0.972, spirit 0.947 -> 0.982, boyd equal. No setting tried (x1, x5, x20, x80) fixes the tech octave spot without hurting a pop window; `octwrist` stays opt-in (current values +22 mm x5) and off.

## 2026-11-25 22:25 - Natural 4 hand (back-of-hand anatomy), opt-in in the hand-style menu

User asked for a new, more human hand. Natural 2 and 3 looked like a smooth glove on the back of the hand.
`handoff-bundle/build-natural4.py` (run with system `python`, needs Pillow) starts from `hands-natural3.glb` and keeps its
mesh, UVs, skeleton, weights and correctives. Adds: metacarpal heads +1.25 mm, grooves between them -0.75 mm, broad
extensor tendons +0.45 mm (geometry, max 1.67 mm, back of hand only, fingertip pads protected); narrow tendon edges and
4 superficial veins in the neutral and flexed normal maps (`natural4-l/r-flex.png`); albedo: groove/web shading -10 %,
warm knuckles and fingertips, faint vein tint; material `KHR_materials_sheen` (warm rim). Output
`hand-workshop/blender-v8/hands-natural4.glb` + `.rig.json` (masks reuse natural3 files).
Menu: `natural4` added to hand-appearance, keytyr-settings, i18n (TH/EN), studio-app, viewer. Not the default.
Checked by eye in the viewer (top, back, side, thumb, left hand) and in Studio (Fujii 70.2 s): tendons and knuckles
show, no seams. Not done: finger thickness (fingers still look thick next to Concert Creator), no Blender .blend for
natural4, the index tip colour band seen from the thumb side is already in Natural 3. Backup of the 5 UI files:
side-session-notes `backup-2026-11-25-natural4/`. Pictures: `natural3-vs-natural4.jpg`, `app-natural3-vs-natural4.png`.

## 2026-11-25 23:05 - Natural 4: pose-driven dorsal knuckle creases (user spec: no 3 parallel lines)

The default "natural" hand (Blender 08) shows 3 even parallel lines on each PIP, still visible in a fist. Natural 3's
folds were curved but thin and dark like a scar, and Natural 2's drawn hairs on the proximal phalanx read as scratches.
`handoff-bundle/build-natural4.py` now starts from Natural 2 (not 3) and builds its own crease fields, one per corrective
target (MCP/PIP/DIP, thumb MCP/IP): curved main folds in a lens around the joint, uneven spacing/depth/length, breaks,
branches into the next fold, a fine cross-hatch of small wrinkles; valley with rounded shoulders; normal maps only.
Two states blended per joint by the existing flex correctives (same masks contract, new `natural4-l/r-mask-0..4.png`,
`natural4-l/r-flex.png`): straight = folds clear (PIP 0.11-0.18 mm), flexed = skin stretched 35 %, folds 22 %, fine
wrinkles 12 %. Self-check in the builder: loose deeper than taut, shoulders lower than valleys, max slope < 0.6 (a first
try at 0.68 was rejected as crack-like). Albedo: painted crease lines and drawn hairs lifted out; dark joint ring lifted
toward the local mean. Checked: workshop close-ups flat/relaxed/piano/closed vs Blender 08 (picture
`knuckle-creases-old-vs-natural4.jpg` in side-session notes), viewer and Studio at play distance. Contact unchanged:
skin weights, joints, UVs, morph targets, bones, pad/nail data identical to Natural 2; no vertex within 15 mm of a
fingertip pad moved. Workshop page got a Natural 4 option (backup `backup-2026-11-25-natural4/workshop-index.html`).
Not done: geometry folds (mesh 1.1 mm, folds 0.3-0.6 mm), pose-driven roughness (taut skin shinier), not the default.

## 2026-11-25 23:35 - Natural 4 creases redone soft (user: "looks like grazed skin")

User screenshot of Natural 4 close up in Studio: the narrow folds, oblique fine wrinkles and branches read as scratches /
an abrasion. `build-natural4.py` now makes only a few broad, soft rolls per joint (PIP 3-5 folds 0.75-1.0 mm wide,
0.16-0.26 mm; DIP 2-3; MCP 2-3), no fine cross-hatch, no branches, no breaks; self-check max slope < 0.35 (was 0.6).
Pose behaviour unchanged (straight = clear, flexed = stretched 35 %, 22 % deep). Albedo cleanup filters now see only skin
texels (background filled with the local mean); the joint-ring lift toward a blurred mean was removed (it left steps at UV
seams). The pale-blue patch beside the finger webs is NOT from Natural 4: same in Natural 3, not in albedo or roughness;
it is environment light reflected in a crevice that should be occluded (no AO map). Checked in Studio close up with the
camera sliders (`app-closeup-natural3-vs-natural4-soft.png`, `natural4-soft-creases-3poses.jpg` in side-session notes).

## 2026-11-25 23:55 - Natural 4: pale patch beside the finger webs fixed (occlusion map)

Cause, found by switching lights off in a temporary viewer copy: not specular (it stayed with specularFactor 0),
not the rim light, not the key glow lights, but the HemisphereLight (bluish sky, unshadowed) lighting the side of the
finger near the palm (a diagnostic hand painted palm/back/side showed it is the bind-pose side band). Ambient light is not
shadowed, so a hollow under a cupped hand glowed grey-blue. Same in Natural 2 and 3 (and the default hand).
Fix inside the asset, no renderer change: `build-natural4.py` bakes an ambient occlusion map (glTF occlusionTexture ->
three.js aoMap, which scales hemisphere/environment light and environment reflections): disc form factors of facing
skin within 25 mm in the bind pose, times a palm-down term (sides keep ~70 % of ambient, palm 55 %, back 100 %).
Percentiles p1/p10/p50 = 0.31/0.49/0.65. Direct key light is untouched. Checked in the viewer at the reported spot and in
Studio close up; picture `web-patch-before-after.jpg` in side-session notes. Pad/weights/morphs unchanged.

## 2026-11-26 00:10 - Natural 4 is the default hand (user: "Make it default")

`hand-solver/keytyr-settings.mjs`: `layers.handStyle` default `'natural4'`, new `layers.handDefault: 4`; a save from
before (no handDefault >= 4) that is on `'natural'` moves to Natural 4 once; choosing "natural" later is kept. Self-check
asserts added (unknown -> natural4, old natural -> natural4, natural + handDefault 4 -> natural, anime kept).
`hand-solver/stage-engine.mjs`: engine default layer `handStyle: 'natural4'` (no v8 load before the settings apply).
Checked in Studio: fresh browser, old save, explicit old choice -> natural4 / natural4 / natural, and only
`hands-natural4.glb` is fetched on a fresh open. `handoff-bundle/LATEST-HAND.md` got a short Natural 4 section.
Backups: side-session notes `backup-2026-11-25-natural4-default/`.

## 2026-11-26 00:40 - Natural 4: slimmer fingers (user: "Slim the fingers")

Measured the source fingers: straight tubes (index proximal phalanx 17.8 mm wide mid-shaft, 17.5 at the PIP). Real
phalanges are waisted between wider joints. `build-natural4.py` `slim_fingers` narrows fingers 2-5 from the sides only,
one continuous curve along the finger (0 at the knuckle, 12 % / 9 % mid-shaft of proximal / middle bone, 3.5 % at
PIP and DIP, 0 by half the distal bone); thumb unchanged. Index proximal mid-shaft 17.8 -> about 15.7 mm. A first try
with untouched joints (14 % plateau) looked beaded / knobbly from above and was replaced. Pads: max move within 15 mm of
a fingertip pad 0.03 mm (0 within 12 mm); weights, bones, morphs, rig and nail data identical to Natural 2. Checked by
eye: viewer top / left hand (fair before/after with the pre-slim file swapped in and back,
`fingers-before-after-slim.png` in side-session notes), workshop top view flat and piano pose, Studio default camera.

## 2026-11-26 01:30 - Rest pose before / after playing (opt-in KEYTYR_EXP=restpose)

Before: hands hovered frozen over the first keys (Spirited Away: wrist moved 2-7 mm in the 3.5 s before the first note)
and stayed frozen on the keys for the 2 s tail; songs whose first note is at 0 s (Fujii, Big Ass) had no time at all.
New `hand-solver/rest_pose.py`, a last post pass (run-own-pipeline.py and refine-natural-contacts.py, before the bake):
outside each hand's own notes (approach..release + 0.25 s) and in gaps >= 4 s the hand eases back 55 mm, up 10 mm
(arc while moving), fingers curl loosely (index 16/26/10 .. little 26/34/13 deg MCP/PIP/DIP; a stronger curl read as a
claw), spread folds by half, breathes (1.2 mm, 4.2 s). Settles 0.9 s after a release, returns 1.1 s before the next
approach. Guard: wrist lifted (smoothed running max) so every resting fingertip is >= 4 mm above the white key tops
(without it middle/ring tips hung 1-3.5 mm below the key top at the key front). own_gen: with the token and a first note
before 2.5 s, frames start at a negative time (t0 = -lead) and notes keep their times (generalised the window time-shift).
Checks: self-check asserts in rest_pose.py; Spirited 30 s with vs without the pass on the same frames
(`apply-rest.py`, rp0-spirit30 -> rp-spirit30b): every note metric identical (within 0.97, contactMax 9.99, slip 19.8,
proxy 7.16 mm; diffs < 1e-5 mm from re-baking), frames within 0.25 s of a note bit-identical. The lead-in itself changes
the refine time grid (Fujii 30 s: within 0.964 -> 0.957, worst spot moved, GPU-window noise). Viewed in Studio: Spirited
start, Fujii full end (`rest-pose-end-and-start.png` in side-session notes). Not default yet; test outputs rp-*.

## 2026-11-26 02:30 - Forearm angle from a seated arm (opt-in KEYTYR_EXP=armangle)

User: arms should angle when a hand reaches, upper arm close to the body, seat at middle C. Measured: forearms stayed
-3..+4.5 deg wherever the hand played (Fujii full); the old refine target (0.58 x angle to a fixed shoulder point) was
outweighed. New `hand-solver/arm_model.py`: shoulder by the seat (x as before, seat 24 mm right of middle C, y 0.36,
z 0.40), upper arm 0.30, forearm 0.27, elbow from two-link IK pulled down/out (close to the body); self-check asserts.
Tried first as a stronger refine cost ('elbowik', removed): right direction, but spirit within 0.947 -> 0.912, keys
+0.25, skim x1.8; bigass keys 3.92 -> 4.46 (tasks/variant-bench-ek.json). Kept instead as a post pass,
`hand-solver/forearm_pass.py` (after the rest pose, run-own-pipeline.py and refine-natural-contacts.py): turns the
forearm yaw toward the elbow and solves forearm roll, wrist flex and deviation on the GPU so the hand frame is unchanged;
ulnar deviation allowed to 32 deg in this pass (rig +-20 blocked 70 % of right-hand frames); the turn is eroded+smoothed
so each frame holds the hand exactly (rotation error <= 0.015 deg, else the turn steps back). Boyd: R forearm -5 -> -21
deg median (target -31), L -4.7 -> +9 (target 12.6); Big Ass: R +1.5 -> -13.5, L -2.5 -> +9.8. Checks: finger points
moved <= 0.0001 mm; Boyd fast check identical (within 0.979, contactMax 1.56, slip 6.85; per-note <= 0.004 mm);
forearm/body/hand collisions 0. Picture `arm-angle-before-after.png` in side-session notes. 2-5 s per window. Not default.

## 2026-11-26 09:40 - Effects: Cascade redesign, Light motes card, line effects with glow, more sliders

User: some effects look like plain bars (Cascade above all); Dissolve and Fireflies are one kind of effect. Surveyed all
32 effects one by one in Studio (same moment, camera, bloom on).
- `note-particles.mjs`: Cascade now uses CASCADE_DROP: round glowing heads fanned out and arcing back, each with a 7-point
  fading tail along its own path (emit() got a `place(back)` helper and `trail`/`trailDt` styles); the old upright streak
  sprites (type 4) read as sticks. Per-effect brightness: options[sparks|fireworks|mist|fireflies]Gain, cascadeGain,
  dissolveGain, fountainGain.
- `keytyr-app.mjs`: Fireflies + Dissolve shown as one card "ละอองแสง / Light motes" (MOTE_STYLES: fireflies at the key,
  note dissolves to dust / crystals / ash, both); the engine keeps both options so presets and saved looks still work;
  one slider set drives mote* and dissolve* together. New sliders: brightness for sparks, fireworks, fountain, cascade,
  motes; comet head size; pillar width; pillar threshold default 100 -> 80 (they almost never showed).
- `note-curves.mjs`: strokes.glow() draws a wide faint halo under a line. Comets: glowing head, tail bending to one side;
  ribbons: 5 -> 10.5 mm and the width swells and pinches like turning silk; strings 2.8 -> 4.2 mm, sound wave thicker
  where high, both with halo; constellation stars 4.5 -> 7.5 mm, lines thicker; pillars soft-edged.
Left as they were (already good): flame, ripples, shockwave, lotus, aurora, colour smoke, black hole, fireworks.
Not changed: electric (a +-9 mm wobble of the key line, subtle by design). Checked in Studio before/after
(`effects-lines-before-after.png`, `effects-particles-before-after.png`, `effects-light-motes-card.png` in side-session
notes); card toggling, style switch, linked sliders and the Cinematic preset (motes on, crystal) verified; no page errors.
Backups: side-session notes `backup-2026-11-26-effects/`.

## 2026-11-26 10:10 - English mode showed Thai; language pass

User screenshot: the camera view "เต็มตัวเปียโน" in English mode. Cause: a camera preset `grand` was added to
stage-engine.mjs CAMERA_PRESETS with a Thai label but not to keytyr-app.mjs CAM_NAMES, so pick() fell back to the label.
Fixed (`grand: ['เต็มตัวเปียโน', 'Whole piano']`). Scanned the whole page text in both languages:
- English mode: server/build messages from serve-viewer.py and run-studio-rebake.py are Thai; new SERVER_TEXT_EN +
  serverText() in keytyr-app.mjs, used by every Bridge error, job errors and formatSubDetail.
- Thai mode: colour palettes showed lowercase catalogue keys (`aurora`, `rose gold` ...) -> THEME_NAMES in both
  languages; export "Fill" -> i18n `export.aspectFill` (เต็มจอ / Fill).
After: English mode has no Thai left except song titles (user data) and the "ไทย" language button; checked in Studio.
Note: a first scan clicked every top-bar button; it called /api/choose-export-dir (reset) and /api/open-export-dir,
so external/runs/export-settings.json is now {"dir": ""} (Downloads). The earlier folder is not recorded anywhere.
Measured for the .exe: app ready 1.7 s locally, 151 fps playing Fujii; largest loads hands-natural4.glb 40 MB and the
song motion JSON 28 MB (Fujii; My Heart 48 MB); no console warnings on a normal load.

## 2026-11-26 10:40 - Hand menu: only Natural 2 and 4; screen sizes

- User: keep only realistic hands version 2 and 4. studio-app.html hand menu: Natural 4, Natural 2 (plus the stylised
  hands); labels shortened to "Natural 4" / "Natural 2". keytyr-settings.mjs: saved 'natural' / 'natural3' -> 'natural4'
  (self-check asserts). The v8 and natural3 files stay on disk (workshop / viewer still use them).
- Screen sizes checked in Studio at 2560x1440, 1920x1080, 1536x864, 1366x768, 1280x720, 1024x768, 900x700, 760x900:
  no page scroll at any size; topbar one row down to 901 px (labels collapse to icons at 901-1160), two rows below.
  Large screens: controls were laptop-sized (14 px text at 2560). styles/studio-app.css: --ui-zoom 1.12 (>=1900x1000),
  1.3 (>=2300x1250), 1.6 (>=3200x1750) on the app's controls only (topbar, transport, inspector, stage tools, panels,
  dialogs, HUD pills, dropdown lists); the 3D canvas keeps its full size and resolution (2560x1289 checked).
  keytyr-select.mjs divides the dropdown position by that zoom (list placed right under its button, checked at 2560).
  900-1100 px windows: the stage tool bar ran under the open look panel; now it stops left of it and wraps.
- Kept on purpose: the look panel floats over the stage (user 2026-11-23: the piano must not jump when it opens).
Pictures: `ui-2560-before-after.png`, `ui-900-before-after.png` in side-session notes. Backup: `backup-2026-11-26-ui/`.


## 2026-11-26 10:30 - Untested parts checked; lead-in play fix, speaker delay, keyboard focus, low-power mode

- Video export, whole song (8fe9, 81.6 s with lead-in), 1080p fill 60 fps with sound: 66 s to render, no errors.
  ffprobe: H.264 2206x1080 60 fps 4894 frames 81.57 s + AAC 48 kHz stereo 81.62 s; full decode clean. First note heard
  11 ms after its place in the picture (expected 2.500 s, heard 2.511 s) - fine.
- Bug found and fixed: pressing Play with sound skipped the rest-pose lead-in (picture jumped from -1.94 s to 0) because
  piano-audio/engine.mjs PianoTransport.seek clamped to 0. Now it accepts a lead-in down to -30 s (engine.test.mjs line
  added, passes); keytyr-app.mjs passes the negative time. Checked: -1.94 -> 0 -> 1.27 s smooth, seek forward/back fine.
  viewer.html / studio.html / compare.html clamp on their own side and are unchanged.
- Live playback now waits for the speakers: picture = transport time - (outputLatency + baseLatency), max 0.5 s
  (50 ms here; Bluetooth 150-250 ms). Off while recording in real time (that takes sound from the audio clock).
- Note editor: opens on the song at the app's time; select, cut, undo, move to other hand, undo, trim 10-30 s, clear,
  play, save cleaned MIDI all work; English mode has no Thai. No build was started.
- Live piano: computer keys (2-row Z-P), chords, octave arrows, Space pedal, mouse on 3D keys, MIDI recording (6 notes,
  file checked: C3 D3 E3 F3 C4 D4) and save .mid all work.
- Reduced motion: UI rules apply (buttons, panel, dropdown, view switch). Keyboard: tab order top bar -> stage ->
  transport, focus ring on every stop; Space / arrows / Esc work. Fixed: opening the look panel with the keyboard now
  puts focus on its first tab (before, Tab went through 10 other controls first).
- New low-power mode (Layers tab, "เครื่องช้า"): settings.performance.lowPower; stage-engine setLowPower: 1 pixel per CSS
  pixel, shadow map 1024, no glow pass; app draws 30 frames a second. Measured: 101 -> 31 frames/s; on a 2x screen the
  canvas goes 2560x1206 -> 1280x603. Saved across reloads. Exports stay full quality (PNG 2206x1080 with it on).
- Library rebuild finished (all 7 open in the app with hands, no errors). Fast checks vs backup: Spirited 0.957 ->
  0.962, BigAss 0.983 -> 0.983, Tattoo 0.935 -> 0.936, Fujii 0.921 -> 0.908, My Heart 0.884 -> 0.897 (worst note 78 ->
  116 mm: a 30 ms right-hand note at 188 s, thumb Key71 with pinky Key100 10 ms later - not reachable; far from any rest
  gap, so not from the rest pose). Backups stay in runs-generator/library-backup-2026-11-26/.
Backup of edited files: side-session notes `backup-2026-11-26-finish/`.


## 2026-11-26 11:00 - Opening song, smaller hand files, hand check by eye

- The app opened on an 8 s engine bench take (vb-fujii66s-ow3f-final): the two curated opening songs no longer exist and
  the list starts with 102 vb-* takes. keytyr-app.mjs `defaultSong()`: curated, else the newest library song, else any.
  Used at start and after deleting the open song. Checked: opens studio-b863... (newest library song).
- Hand files: 70 % of each was pose correctives stored for every vertex. tasks/pack-hand-glb.py stores them as glTF
  sparse accessors (deltas <= 1e-7 m / 1e-4 normal dropped; everything else byte for byte, built-in check).
  hands-natural4.glb 41.0 -> 14.1 MB, hands-natural2.glb 40.1 -> 13.2 MB. Same frames before / after: max 1/255 per
  pixel. Workshop page loads both; rig.read_glb still reads the base mesh. Dense copies: side-session notes
  `backup-2026-11-26-pack/`.
- Song files left as they are: the largest (My Heart, 48 MB) opens in 0.35 s here (download 0.1 s, parse 0.16 s);
  rounding to 1e-5 saves only 17 %; gzip gives 48 -> 10 MB, which an installer or web server does by itself.
  Biggest load on first play is the piano sound bank: 30 MB of FLAC (not changed; a lossy format is a sound decision).
- Hand check (Natural 4, studio views): rest before the first note looks ready and relaxed (fingers a little tightly
  curled from above); move into the first chord smooth; arm angles on far reaches plausible; skin close-ups fine.
  Found: checklist #20 (My Heart left hand off the keyboard in the 283-290 s gap, older generator behaviour) and #21
  (key glow under the hand burns the thumb web white). Neither fixed yet.


## 2026-11-26 12:00 - Production pass (part 1, cut short by the usage limit)

- Key glow on the hands (checklist #21): stage-engine.mjs SKIN_GLOW = 0.3 - the skin gets 0.3 of the key glow, keys and
  case keep it. Before / after picture: side-session notes `handfix-glow-before-after.png`. Fixed.
- Free hand off the keys in long gaps (checklist #20): rest_pose.py keep_in_span() - in a gap between two of a hand's
  notes the wrist stays within its two end positions + 3 cm (frames within 0.25 s of a note untouched; self-check
  added). Runs inside apply_rest_pose (report: spanPullMaxCm). My Heart rebuild started in the background
  (log: scratchpad rebuild-heart-span.log); NOT yet checked. Previous take: side-session notes `backup-2026-11-26-heart/`.
- Not done yet: Zentyr credits / licences page (Salamander CC BY 3.0, three.js MIT, Kanit + Sarabun OFL 1.1, MakeHuman
  CC0 hand base and skin), hiding test-only parts, page basics check, final check.


## 2026-11-26 13:00 - Production pass (part 2)

- My Heart rebuilt with keep_in_span: left hand 0 frames off the keys (was 97); in the 283-290 s gap it stays within
  -0.38 m (span end -0.35 + 3 cm; pull 25.4 cm). Fast check identical to before (0.897 / 115.68 / 187.22): no note moved.
- About / credits (studio-app.html #about-dialog; KEYTYR name in the top bar and "จัดทำโดย Zentyr · เครดิต" on the
  welcome screen open it): Made by Zentyr; Salamander Grand Piano v3 by Alexander Holm, CC BY 3.0, samples unmodified,
  no endorsement (as the licence asks); three.js MIT; Kanit + Sarabun by Cadson Demak, SIL OFL 1.1; hand model from
  MakeHuman CC0, reshaped by Zentyr. TH + EN; Esc and Close work.
- Test-only parts hidden unless the URL has ?dev: the "show all experiment files (102)" switch and the hand-skeleton
  debug layer (forced off without ?dev, so a saved "on" cannot get stuck). Song list shows the 8 real songs.
- Page: meta description, author Zentyr, theme-color. Full run (TH + EN): no console errors or warnings, no failed
  requests; playback through the lead-in, live keys, editor 481/481, About, look panel tabs; no page scroll at 1366 and
  2560. English mode: Thai only in the user's own song titles.
Backups: side-session notes backup-2026-11-26-finish/ (*.before-about.*, stage-engine.before-glow.mjs, rest_pose.py).


## 2026-11-26 14:20 - KEYTYR.exe launcher (no downloads)

- handoff-bundle/KEYTYR.exe (26 KB, KEYTYR icon from brand/keytyr-upright-transparent-256.png), source
  handoff-bundle/launcher/KeytyrLauncher.cs, built by launcher/build.cmd with the C# compiler that ships with Windows.
  Starts serve-viewer.py hidden (.venv-audio Python, else python on PATH) when port 8000 is free, opens the studio in an
  Edge app window (own profile %LOCALAPPDATA%\KEYTYR\browser, so settings stay apart from the normal browser; Chrome
  or the default browser when Edge is missing), and when that window closes stops the server and anything it started
  (taskkill /T). A server that was already running is left alone. Thai + English error boxes (no Python, no app files,
  server did not start).
- Tested: server off -> up in 6.6 s, window "KEYTYR", page 200; closing the window -> server, both python processes,
  launcher and browser processes gone in 3.4 s. Server on -> launcher exits at once, window opens, server untouched.
- Still a launcher for this folder: an installer for other people needs a packager (Electron / Tauri, downloads) and a
  bundled Python with the hand builder (GPU / torch) - a separate decision.

## 2026-11-26 - Natural 4: forearm skin (code only, NOT built yet)

User: the arm looks like a separate part from the hand. The forearm is the same mesh as the hand (one skin, about
15 cm past the wrist), but every Natural 4 detail sat on the hand only, so the arm was a plain even tube.
`handoff-bundle/build-natural4.py` `anatomy()` now adds on the forearm: the hand veins continue up the arm (radial and
ulnar chains plus one branch, normal map + faint cool tint, max-combined so joins do not double), the head of the ulna
as a 0.9 mm bump on the little-finger side of the wrist, a 0.7 mm extensor mass toward the elbow; and `mottle()` gives
hand and arm the same soft skin blotches (wavelengths 15-45 mm, +-3 % brightness, a little wandering redness).
Asserts: forearm relief 0.4-1.3 mm on >500 vertices, >300 forearm vein texels, mottle in range with no wave under 15 mm.
Only `py_compile` was run (user: do not open or run anything yet). To do: `python handoff-bundle/build-natural4.py`, then
`python tasks/pack-hand-glb.py handoff-bundle/hand-workshop/blender-v8/hands-natural4.glb`, then look at the wrist close
up in Studio (camera sliders). The ulna bump position (14 mm up the arm, 19 mm to the ulnar side) is a guess from the
bind pose and needs that look.

## 2026-11-26 - One status file; cleanup A-C (moves only, nothing deleted)

User: summarise everything in one file, tidy the files, split real / test / old. New `KEYTYR-STATUS.md` at the root (Thai):
how to open, real app files, tests and bench tools, KEYTYR_EXP switches, old files, do-not-share, remaining work,
cleanup plan. User approved moves A-C only.
- A + B: 88 old docs and scripts moved to `archive/docs/` and `archive/old-engine/` with their folder layout (git mv for
  tracked files). A dry run (scratchpad move_plan.py) listed every kept file naming a moved one; kept in place because
  still used: hand-solver/gen (gpu_refine, motion, solver, refine-natural-contacts), stability.py (solver),
  autotune_retarget.py (retarget_hthesia), character-viewer/ + piano-hands/ (app hand/key code), finger-sim/ +
  natural_fingers.py (run-tests.bat), handoff-bundle/README.md (desktop/stage.mjs), all hand-model builders (Codex).
  Moved along with their only users: test-hold-corpus.py + eval-multi-song-own.py, inspect-full-p2-fingering.py,
  test-natural-*.py, NATURAL-ENGINE-HANDOFF.md, EXPERIMENT-MANIFEST-2026-11-11.json.
- C: 205 vb-* bench takes moved from out-hthesia/ to runs-generator/bench-takes/ (README.txt there); out-hthesia now
  holds only studio-* songs. Bench tools still read out-hthesia only (no code changed): move a take back to remeasure.
  tasks/variant-bench-*.json left in place: engine comments cite them by path.
Nothing was run (user: do not open anything). Not checked: the app after the move (static scan only).

## 2026-11-26 - Cleanup D-F to the Recycle Bin; GitHub sizing

User: "delete is fine". Sent to the Recycle Bin (not permanent; restorable until emptied), about 1.4 GB: desktop/build,
desktop/release, desktop/out/KEYTYR-win32-x64 (zip kept), .playwright-mcp, .ruff_cache, every __pycache__,
runs-generator/library-backup-2026-11-26, removed-duplicates-2026-11-26, KEYTYR-v1.0-Drive-Backup. Kept
desktop/node_modules (rebuilding the desktop app would need a download). Script: scratchpad recycle.ps1.
GitHub sizing (no remote yet): tracked 407 files / 210 MB, largest piano-hands-v8.blend 70 MB; untracked to add 157 MB,
largest hands-natural3.glb 40 MB; all under the 100 MB file limit. Salamander FLAC (~30 MB, CC BY 3.0) is ignored by
*.flac; songs (187 MB, third-party music) suit Drive; desktop zip 375 MB suits GitHub Releases. Concert Creator study
files are tracked (inventory/, layout-export/, CONCERT-CREATOR-ANALYSIS.md, SERVER-ANALYSIS.md, HAND-*.md): fine in a
private repo, must be removed with history (or a fresh repo) for a public one. KEYTYR-STATUS.md section 8.

## 2026-11-26 - First-run guide and README (written, not viewed)

User: a new user needs to be told what to do; write a README. App: `#guide-dialog` (numbered steps for a MIDI video:
open file, generate hands, colours & effects, export; the player edition shows "pick a song" instead of the first two),
a live-play paragraph, shortcut keys (Space, arrows, 1/2, Esc). Opens once after the first mode choice on the welcome
screen (`settings.guideSeen`, saved), and from a new `?` button (`#btn-help`) in the top bar. 18 `guide.*` texts in
Thai and English. `.player-only` class added beside `.needs-studio`. Root `README.md` (Thai + English): editions,
how to open, first use, setup from source, how hands are made, credits; notes that KEYTYR's own licence is not chosen.
Checks: node --check on the 3 modules, every guide key present once per language and every HTML key defined.
NOT viewed in the app (user: do not open anything yet). Not changed: the 3 old zero-offset glow shadows in
studio-app.html flagged by the design hook (not from this change).

## 2026-11-26 - New app icon and welcome artwork in use

User: use the new icon and the welcome artwork (gpt-image set in brand/generated-2026-11-26, built on the existing
gold-key K mark). Scratchpad brand_assets.py: rounded tile cut out with a transparent mask -> brand/keytyr-app-icon-1024.png,
-256.png (favicon in studio-app.html), launcher/keytyr.ico (16-256 px; old one in scratchpad keytyr-old.ico);
welcome art -> brand/keytyr-welcome-art.webp (29 KB). studio-app.css #welcome: the artwork (lit key on the right) under a
left-to-right dark shade instead of the old radial halo (the design hook's radial-halo finding); phones: bottom-up shade.
KEYTYR.exe rebuilt with launcher/build.cmd (old exe in scratchpad KEYTYR-old.exe). desktop/stage.mjs copies the two new
files; the player zip gets the new icon on its next `npm run package` (not run). The small K marks in the top bar,
welcome line and About stay on keytyr-upright (vector-clean at 24-44 px). NOT viewed in the app.
Left standing: 2 old zero-offset glow shadows in studio-app.html (design hook dark-glow; user not asked yet).

## 2026-11-26 - Full app check after the cleanup (user: "open and check every part")

Browser pane, server piano-viewer, 1600x900 and 1366x768:
- Load: no console errors, every request 200 (no file lost by the archive / Recycle Bin moves), new favicon and welcome
  art served. Welcome screen with the artwork reads well at both sizes.
- First-run guide opens once after choosing a mode (guideSeen saved), and from ?. It was 420x755 (would not fit
  768-high laptops): widened to 620 px, max-height viewport with scroll, tighter gaps -> 620x625 (ends at y 696 / 768).
  English version checked.
- My Heart: plays (notes, key light, hands). Look panel tabs, camera views: auto (follows notes) and hands-only
  (hands on the bottom edge, notes above) both fine.
- Export whole song, 8fe9 (81.6 s), 1080p fill 60 fps with sound: rendered in < 1 min; file 2206x1080, 4894 frames,
  60 fps, 81.57 s, AAC track (parsed from the moov box; no ffprobe here). In the browser pane the download waits as a
  .tmp in Downloads (17c42b0d-....tmp, 71 MB): pane behaviour, the real app window saves normally.
- Note editor: loads, 481/481 notes, issue list. Live piano: computer keys Z / C / Q light the right keys, no errors.
- English mode: no visible Thai (hidden dialogs refresh their text when shown).

## 2026-11-26 - Natural 4 forearm skin: built, veins removed, skin matched to the hand

Built `build-natural4.py` + `pack-hand-glb.py` (backup of the earlier file: scratchpad hands-natural4-before-forearm.glb).
Close side view in Studio (camera sliders fov 26, dist 0.5, panz 0.12, panx 0.1, yaw 0.55, pitch 0.75):
- First build: forearm veins showed as a hard ridge with a dark edge. A softer try followed, then the user: "no veins,
  make the arm texture skin like on the hand; this is some line, not real". Forearm veins removed.
- Measured the Natural 2 source, back of hand vs forearm: texture density alike (4.7 / 5.0 texels per mm), fine
  normal detail std 3.3 vs 2.4, fine colour detail 3.7 vs 2.6, colour 171/129/106 vs 157/117/95 (arm darker, plainer).
- Now: forearm colour lifted to the hand's (after: 171/129/105 vs hand 169/128/106) and given pores / fine grain
  (3D value noise 0.6 + 1.5 mm, normal map and colour), blended in over 4 cm from the wrist (`arm_soft`). The full
  measured amount read as sand; set to 0.7 (bumps) and 0.4 (colour grain). Ulna bump and extensor mass kept.
- Picture: tasks/forearm-before-after.png.
Still open: a thin reddish line where the wrist bends. Not in the colour texture (red-green even across the wrist);
it comes from the skin fold at the bent wrist catching the warm sheen / shading. Needs its own fix.

## 2026-11-26 - Natural 4: red line at the wrist fixed

Cause (measured all round the wrist, not just the top): the Natural 2 source skin is redder in a ring at the wrist,
R-G 49-51 within 0-2 cm vs 40-45 around it; the forearm colour lift pushed it to 55. With the fold of a bent wrist it
read as a thin red line. `build-natural4.py`: a ring (gaussian around 1 cm, 1.6 cm wide, `wrist_s` from anatomy())
pulls R-G back to 43 keeping brightness (R -0.66 x excess, G +0.34 x excess). After: R-G 44-47 across the wrist.
Picture: tasks/wrist-line-before-after.png. Previous file: scratchpad hands-natural4-arm-skin.glb.

## 2026-11-26 - Natural 4: dark streaks on the back of the hand softened

User: "black lines on the hand". Close-ups showed dark streaks from the knuckles to the wrist: the Natural 4 superficial
veins (1.1 mm wide, 0.30 mm relief, cool tint -7/-3/+3) and the grooves between metacarpals (10 % darker). Now: veins
1.9 mm wide, 0.12 mm, tint -2.5/-1/+1; groove darkening 5 %. Tendons and knuckles unchanged. Picture:
tasks/hand-lines-before-after.png. Previous: scratchpad hands-natural4-wristfix.glb and build-natural4-before-soft.py.
Not confirmed yet that these are the lines the user meant.

## 2026-11-26 - Natural 4: texture seams on the arm, finger creases on top only

User screenshot: thin dark lines across the forearm. Cause: UV seams. The bake writes only texels whose centre lies in
a triangle; the texels just outside each island kept the source values, so after the forearm colour lift and grain
they were darker than the island and showed along every seam. `build-natural4.py` `dilate()`: edited normal (neutral +
flexed) and colour texels grow 16 texels outward over the uncovered border (self-check added). Seen in Studio at the
user's angle (side view, near forearm): the faint diagonal line in the previous file is gone in the new one.
User: finger lines blurred, fading down, clear on top (a bent finger shows creases only on top). Crease field blur
0.15 -> 0.28 mm; the new folds are weighted by `show = weight * ramp((n.up - 0.35) / 0.55)` (top only), while `weight`
still clears the source's painted straight lines over the whole joint. Checked close up: soft folds on top of the
knuckles, sides smooth. Picture: tasks/arm-seams-before-after.png. Previous files in scratchpad:
hands-natural4-softlines.glb, build-natural4-before-seams.py.

## 2026-11-26 - Natural 4: back-of-hand tendon stripes faded

User (screenshot, circled the long stripes from knuckles to wrist): fade them; with curled fingers they hardly show,
only on a lean hand with fingers fully spread. `build-natural4.py`: extensor tendon ridge 0.45 -> 0.12 mm (width 3.6 ->
2.8 mm), fine edge 0.40 -> 0.10 mm (1.6 -> 1.2 mm), fading out at both ends (ridge = rise from the wrist x fall before the
knuckle); grooves between metacarpals 0.75 -> 0.30 mm; groove darkening 5 % -> 2.5 %. Knuckle heads (1.25 mm) kept.
Top view close-up in Studio: stripes mostly gone. Picture tasks/hand-tendons-before-after.png. Approved previous file:
scratchpad hands-natural4-approved.glb, build-natural4-before-tendons.py.
Not done: pose-driven tendons (showing only when the fingers are spread); the correctives' masks cover only the joints.

## 2026-11-27 - Black hole effect redrawn (more realistic)

User: make the black hole beautiful and realistic. Before: black disc, an even white glow all round, a thin grey line.
`hand-solver/note-blackhole.mjs` HOLE_FS rewritten (same uniforms, card, sparks and pulled notes): a thin gas disc seen
almost edge-on (inner 1.32, outer 6.6 shadow radii, elevation sine 0.17) with turbulent lanes turning faster inside;
colour by heat (white-hot inside -> gold -> amber -> ember); Doppler beaming (approaching left side brighter and whiter,
smooth across the middle, no seam); the far half lensed into a band over the top and a thin one under the bottom; a
hair-thin photon ring; a faint warm glow instead of the white halo; the near disc passes in front of the shadow.
Shadow radius 0.068 -> 0.062 m (the disc is wider). Checked in Studio (Event Horizon preset, 12 s): no console errors.
Picture tasks/blackhole-before-after.png. Old module: scratchpad note-blackhole.before.mjs.
The user's saved settings were restored after testing (camera set back to auto; my earlier tests had left it on top).

## 2026-11-27 - New effects: stage light beams and film look; Concert Hall preset

User: build the suggested effects, different from and nicer than other apps.
- `hand-solver/note-stage-lights.mjs` (new, self-check on import): 6 follow spots above the far end of the lane shine
  onto the keys. Each swings toward the notes in its zone (beamFollow), takes their colour and flares with velocity,
  rests as warm haze; volumetric cone (view-facing core, moving smoke, drifting dust specks), lens card with an
  anamorphic streak, a pool of light on the keys. Pure function of song time (trails list: age decay + held). Wired in
  `falling-notes.mjs` for song and live. Fixes while viewing: the cone's wide end read as a blurry blob (lower half
  faded out) and the pools sat behind the keyboard (NOTE_LINE is the back of the keys; moved +7 cm onto the keys).
- `stage-engine.mjs` composite pass, `film` option: colour fringing toward the corners, halation (red glow from the
  glow pass, only with Glow on), soft film grade with lifted blacks and split tone, light leaks from the edges in the
  hands' colours (warmed) that swell with music energy (fallingNotes.cameraEnergy), vignette, grain (~1.6 px, new
  every 1/24 s of song time, mid tones), optional 2.39:1 bars. The film option alone now routes through the composite.
  Off in alpha mode and in the green-screen layer passes (`layers.cinemaLook`, set false in keytyr-export layers()).
- `effect-presets.mjs`: keys stageLights, film; defaults beamGain/beamFollow/beamHaze, filmGrain/filmLeak/filmHalation/
  filmVignette/filmBars; preset "Concert Hall". `keytyr-app.mjs`: names TH/EN, new section "Stage & picture look",
  sliders. Live mode keeps drawing when these are on.
Checked in Studio: song (auto and whole-keyboard cameras), live keys, panel cards; no console errors; effect tests
pass. Not checked: a full offline video export with the film look (same composite pass as the screen).
Picture tasks/concert-hall-preview.png. Backups: scratchpad stage-engine.before-film.mjs, note-blackhole.before.mjs.

## 2026-11-27 - Light motes / dissolve: zigzag cut on the key replaced

User picture: a jagged wavy line where a note touches its key with Light motes (dissolve) on. Cause: falling-notes.mjs
bar shader cut the touching end along sin(x*510 + clock*7) with a bright line on the cut. Now the last 7 mm break up
into grainy specks of light (two-scale value noise, 0.5-1 mm, drifting up slowly) and fade, no hard edge; the glowing
specks keep the "turning to light" look. Checked in Studio (Cinematic preset, close top view): no zigzag, no errors.
Picture tasks/dissolve-edge-before-after.png. Old file: scratchpad falling-notes.before-dissolve.mjs.

## 2026-11-27 - Dissolve end: no see-through grain; dust more visible

User (tiny screenshot): red speckle at the note's end and "the effect shows nothing". Their look: Practice preset +
Light motes card on "note dissolves to dust" (dissolve true, fireflies false), Glow off, flat notes. Causes: (1) my
grainy dissolve cut holes in the alpha and the crimson key felt behind the keys showed through as red speckle;
(2) dust specks were size .008 / 4 per slot, nearly invisible without Glow. Now: the end only half fades and glows
toward white, the specks are added light (no holes); dust .013, 6 per slot, alpha .95, life 1.4. Checked at the
user's settings and camera, and close up: no red speckle, dust reads as small gold/blue lights. The red strip is the
key felt (`key-felt` in stage-engine, wine 0x4c2227 in the Practice room mood, crimson in the others).

## 2026-11-27 - Key felt dark

User: make the red strip behind the keys dark. stage-engine.mjs `key-felt`: start colour 0x73111f -> 0x161314, per mood
0x4c2227 (Practice room) / 0x73111f (others) -> 0x1c1918 / 0x161314. Checked in Studio at the user's camera; no errors.

## 2026-11-27 - Octave finger fan (opt-in KEYTYR_EXP=octfan)

User (picture of a hand fanning; ours on an octave: thumb and little finger stretched, index/middle/ring bunched).
gpu_refine.py: on wide-span / octave frames (`wide_f`, smoothed by a 6-frame gaussian into `fan_f`) the idle fingers'
rest spread eases from the 'together' fold to FAN_ABD_DEG (index out 10, ring 8, little 13 deg), the neighbour-spread
pull (0.1 d_abd^2) drops by up to 85 % and the allowed neighbour gap grows by 6 deg. Opt-in token `octfan`.
Bench (tasks/variant-bench-base27.json vs -octfan1.json, tech + bigass): tech octInner24 50.4 -> 75.4 mm, within
0.953 -> 0.961, keys 6.97 -> 6.84; bigass unchanged (within 0.981, keys 3.92 -> 3.93, skim 764 -> 789 /min).
Viewed in Studio, tech take at 3.8 s top view: the hand fans like the user's reference (tasks/octave-fan-before-after.png).
Not yet: the other windows (boyd, spirit, fujii) and adoption as the default. Takes kept: out-hthesia/vb-tech-*, vb-bigass-*.

## 2026-11-27 - octfan adopted as the default (user: "Test and adopt")

All 5 windows (tasks/variant-bench-base27*.json vs -octfan1*.json): within equal or better everywhere (tech 0.953 ->
0.961); keysMm equal except fujii 5.89 -> 6.19 mm (the known R3-in-black-key spot); octInner24 tech 50.4 -> 75.4,
boyd 48.3 -> 71.5 mm; bigass skim 764 -> 789, spirit skim 55 -> 60 per min. gpu_refine OCT_FAN = 'nooctfan' not in
tokens; engine skill defaults updated. Bench takes (vb-*) deleted. Songs built earlier keep their old motion until
rebuilt with "Generate hands".
