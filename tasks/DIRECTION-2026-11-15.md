# Direction change for the hand motion (2026-11-15)

**Decision pending from the user** (options A/B/C below). Context: the procedural generator in `handoff-bundle/hand-solver/gen/generate.py` reaches only 62/207 notes within 1.5 mm on the first 60 s of a real song (Titanic, piano track), hands overlap 46 mm, 567 ms/note. The user judged further tuning not worth it.

## Why ours struggles
It treats the rigid v7 rig and its joint limits as hard truth and *searches* the wrist (pattern search, multi-start, 300 random restarts) so that every finger can reach its key. When no wrist fits, fingertips miss by 2-10 mm; every fix adds constants; the search is slow.

## How `external/3D-piano-animator` (Hand-thesia 3D) does it (read from `hands.py`, `blender/hands_rig.py`, `docs/ARCHITECTURE.md`; not run yet)
1. **Fingertips first.** Each finger has its own timeline: press (`PRESS_T` 35 ms), hold, release lift (`RELEASE_T` 0.12 s), linger over the key (`LINGER_T` 0.06 s), travel to the next key in `TRAVEL_SHARE` 0.6 of the free time, prepared height `PREP`, final strike `STRIKE_T` 0.12 s. Contact spot per key from velocity and finger (`WHITE_DEPTH_IN`, `BLACK_DEPTH_IN`).
2. **Wrist = one weighted rigid fit per frame (no search).** Targets: keys pressed now (weight 1), key just released (fading over `RELEASE_HOLD_T` 0.25 s), next key (fading in over `ANTIC_T` 0.4 s); per-finger weights `FIT_WEIGHT` {1: .35, 2-4: 1, 5: 1.6}; yaw prior toward the forearm's natural turn (`YAW_PRIOR`). Then a few Gauss-Newton steps (`GN_ITERS` 8) with soft limits (`SOFT_K` 1 vs `LIMIT_K` 400): out-of-range fingers first turn the hand (wrist deviation -26..8 deg), then slide it.
3. **Smoothing and speed limit:** hand averaged over +-70 ms (`HAND_SMOOTH_T`), solved on a 120 Hz grid; a top travel speed limits hand and fingertips; held keys are re-pinned (`KEY_FIX_*`) after smoothing so held fingers stay on their keys.
4. **Idle hand** stays clear of the playing hand (`IDLE_CLEAR_SPAN` 0.8 hand spans, looks 0.5 s ahead, drifts back slowly) - this is what our Titanic run lacks (46 mm overlap).
5. **Limits are soft and the hand is scaled:** splay limits per finger, reach range per finger; the 3D rig then bends each finger to put its tip exactly on the animated tip and lifts tips by the measured pad sink (2.4-3.3 mm, thumb ~8 mm). Contact is ~1 mm by construction (README claim, not verified).
6. **Fingering/hand split** are far more developed (figures: scales, arpeggios, octaves, trills, repeated notes; travel-speed limit; PIG-benchmarked weights; Hanon book agreement ~78%).

## Options
- **A. Rewrite our generator in this style** (fingertip timelines -> weighted wrist fit with anticipation -> finger IK with soft limits/scaling -> smoothing + re-pin), keep keyboard v2, v7 rig, viewer, fixtures, metrics. Our own code; most work.
- **B. Use 3D-piano-animator as the motion source** (`export3d.py` -> 27 points per hand per frame) and retarget onto our v7 rig. Fastest way to see if the approach works on Titanic. Needs `pygame` (download, user approval pending) and running outside code. Repo has **no LICENSE**: fine for local evaluation, ask the author before redistributing.
- **C. Use `external/concert-creator-ai` as the whole app** (browser, MIDI/audio -> video). Also no LICENSE.

Claude's recommendation: B first to measure, then decide between using it (with permission) and A.

## Option B measured (2026-11-15, user approved installing pygame into .venv-audio and running the project)
- `external/3D-piano-animator/export3d.py` on Titanic 0-60 s (it keeps PIANO1 and drops SLOWSTRINS/PANFLUIT/SWEEPPAD by itself): **34 s total** (fingering of the whole 1319-note piece plus 3601 frames at 60 fps) vs our 117 s solve + 217 s check.
- `external/runs/measure.py` on `external/runs/titanic-60s.json`: 207/207 fingertip points inside their key area at the strike, 207/207 keys pressed >= 40 % of travel. Bones are rigid (segment lengths constant to 0.0-0.5 mm), so this is a real articulated hand, not a stretched one. Caveat: the metric is the skeleton tip point inside the key rectangle (more lenient than ours: skin vertex to a chosen spot within 1.5 mm).
- Hands: closest left/right skeleton points 0.9 mm, 103 of 601 sampled frames closer than 20 mm (hands side by side, e.g. t=32 s in `external/runs/shot-32.png`: adjacent, not overlapping by eye). Our run at the same moment overlapped 46 mm.
- By eye (their 2D top view, `shot-12.png`, `shot-32.png`): natural hand shapes, sensible fingering numbers.

## Retarget onto v7, first attempt (`handoff-bundle/hand-solver/retarget_hthesia.py`, output `runs-generator/out-hthesia/titanic-60s-ht`)
- Per frame: wrist orientation from their palm (wrist centre -> middle knuckle, index -> little knuckle), wrist placed so our middle knuckle sits on theirs, our 3-DOF finger IK puts each pad vertex on their fingertip, wrist slides by the residual of fingers on keys. Pressing fingertips are moved into our key's contact region on its surface (their keys are 13 % shorter; their white-key spot 8-11 mm from the front edge is outside our 12-50 mm region). Fixed a sign bug in the slide (err = target - tip).
- Our metrics: 9/207 within 1.5 mm, median 4.8 mm, p90 11.8 mm, 122 never reach the key bottom, hand-hand 56 mm (our v7 mesh is much bulkier than their stick skeleton). Retarget 124 s for 60 s.
- By eye: side view at 12 s plausible; top view at 32 s both hands look clenched (fingers heavily curled): matching only fingertips with our longer fingers forces the curl.
- Next: retarget joint angles (their per-joint flexion/splay applied to our joints, then slide the wrist so tips land) instead of tip positions; scale their hand to v7 first; align our note timing with their press/release (their fingers lift up to 0.22 s before note-off, our metric expects the hold to note-off).

## Retarget with copied joint angles (`--mode angles`, default; output `runs-generator/out-hthesia/titanic-60s-ht-angles`)
- Fingers 2-5: their abduction / MCP / PIP angles (measured in their palm frame) matched on our rig by Gauss-Newton; thumb still by fingertip IK; wrist slides so fingers on keys land; pressing fingers get a 3-iteration IK correction. 203 s for 60 s.
- Our metrics: 12/207 within 1.5 mm, median 6.5 mm, p90 18.6 mm, 94 never reach key bottom, hand-hand 60 mm.
- By eye: clearly more natural than the tip-only retarget (curved fingers instead of fists, top view at 32 s; side view at 12 s good). Numbers are worse because their fingers lift up to 0.22 s before note-off and touch spots/heights differ from our keyboard; our metric checks the whole hold to note-off on the mesh.

## Pressing fixed (same output name, `titanic-60s-ht-angles`)
- Cause of "presses don't land": the keys move on OUR schedule (touch..release), the fingers followed THEIR press/release (they lift up to 0.22 s early). Now a finger is pinned to its key for our whole touch..release window (`down` built from `sch.finger`), landing IK raised to 12 iterations (`PRESS_IK_ITERS`), thumb included, and a thumb holding a key weighs 4x in the wrist slide (`THUMB_W`; it was fully straightened and still 2-7 mm short).
- Our metrics: 72/207 within 1.5 mm (ours 62), median 2.6 mm (ours 2.9), **p90 7.2 mm** (ours 10), max 45 mm, hand-hand 53 mm (ours 46; v7 bulk), retarget 154-200 s for 60 s (not optimised).
- Remaining: thumbs (still the largest misses), hand-hand clearance for v7's thickness, speed of the retarget (per-frame Python Gauss-Newton).

## Retarget v2: smoothing, ramps, free-finger lift, hand separation, finger coupling, sound (`titanic-60s-ht-v2`)
- `retarget_angles`: pass 1 per frame (palm orientation, copied finger angles, wrist slide with ramped weights), wrist path Gaussian-smoothed (`SMOOTH_FRAMES` 3 = 50 ms), finger pull onto keys ramps over `RAMP_S` 0.25 s (0.08 s looked like a snap), pass 2 lands pressing fingers, 3-frame median on finger DOFs.
- `lift_free_fingers`: fingers not on their way to / holding a key keep `CLEAR_M` 2 mm from all keys (collision spheres of all segments + tip skin); MCP extension up to 30 deg, spread +-6 frames and smoothed; where that is not enough the whole hand is raised (`RAISE_WRIST`). Piano-body penetration 9.2 -> 0 mm.
- Hand separation: wrists kept `MIN_SEP_M` 0.13 m apart (each hand half the shortfall, from the source wrist paths). Hand-hand 51.6 -> 35.9 mm.
- `couple`: middle/ring and ring/little bends differ by at most `COUPLE_DEG` 25 deg when one of the pair is free; middle-finger sideways turn limited to 8 deg (user: middle finger twisted against the ring finger; they share a tendon). Pressing pad kept 6 mm inside the key's side edges.
- Viewer plays sound from `motion.notes` (velocity) and `motion.pedals` through `piano-audio/engine.mjs` (Salamander), synced to the audio clock; 0.1x is silent.
- Numbers v2: 46/207 within 1.5 mm, median 3.6 mm, p90 10.8 mm; wrist step p99 7 mm/frame (was 21-26); joint step p99 12-15 deg/frame (source itself 7-11). Remaining worst: L finger 3 into key 57 (pressing finger's own segments into a neighbour key, 14.8 mm), hands 36 mm at 35.3 s.
- Root cause of the remaining hand contact: the source hand split was made for its thin skeleton; a real fix is a size-aware hand split/fingering (ours or theirs) - not a retarget tweak.

## Retarget v3 (`titanic-60s-ht-v3`): ring-finger pops, raise cap, early release
- User (screenshot): ring finger sometimes pops straight / shakes; ring finger assigned to a key it cannot reach.
- Coupling now continuous (weight = 1 - pull onto key, no on/off switch), final finger-DOF Gaussian sigma 1.2 frames (`FINGER_SMOOTH`), hand raise for free-finger clearance capped at 12 mm (`RAISE_MAX_M`). Finger step p99 12-15 -> 8.3 deg/frame, max 70 -> 22 (ring max 10-11 deg/frame).
- Keys are now held only while the source finger holds them (their `release`, up to 1.41 s before note-off, pedal keeps the sound); audio keeps MIDI note-off (`motion.notes` = sound list). Max miss 83 -> 65 mm, slip 93 -> 64 mm.
- Numbers: 39/207 within 1.5 mm, median 3.5 mm, p90 10.2 mm, hand-hand 36 mm.
- Not fixable in the retarget: notes the source fingering gives to a finger our v7 hand cannot reach (their skeleton spans more: thumb-ring/thumb-little octaves). Needs re-fingering with v7's reach (size-aware fingering / hand split), same root cause as the remaining hand contact.

## Re-planned for v7's hand size + forearm split (`titanic-60s-v7size`)
- `external/runs/make_pianist.py` creates and activates a Hand-thesia pianist "v7 size" (their `pianists/v7-size.json`): finger bones from our v7 rig, clamped to their 70-135 % range -> span 7.09 white keys (16.7 cm, an octave; default 8 = a ninth). Their hand split and fingering scale with it: on Titanic 0-60 s, 33 of 207 fingers and 7 hands changed. Export `external/runs/titanic-60s-v7size.json`.
- Retarget of that export: 51/207 within 1.5 mm (39 before), median 2.8 mm, max 48 mm (65), key penetration 11.7 mm (14.8).
- The remaining 62 mm "hand-hand" contact was the two forearm-end spheres meeting near the body centre (our rig turned the forearm with the hand). `split_forearm`: forearm follows the source forearm direction (at most `FOREARM_DEV_MAX_DEG` 18 deg from the hand), wrist flex/deviation (DOF 6, 7) keep the hand rotation (worst change 0.08 in a rotation-matrix entry). Hand-hand 62 -> 13.4 mm.

## Auto-tuner (`handoff-bundle/hand-solver/autotune_retarget.py`)
- `retarget_hthesia.py` is now a library: `set_params(dict)` overrides the tunable constants (`TUNABLE`), `retarget_file(export, name, out, do_eval, start, end)` returns (motion, report, ctx); the CLI gained `--start/--end/--params best.json`.
- Tuner: 3 clips of the export (8-22 s, 28-42 s, 44-58 s) retargeted and judged by `metrics.evaluate` in parallel; one score per trial (lower is better):
  `10*(1-share within 1.5 mm) + 0.5*median + 0.1*p90 + 0.2*max(keyPen-1,0) + 0.2*bodyPen + 0.2*max(hands-2,0) + 0.1*max(fingers-2,0) + 0.5*max(fingerStepP99-10,0) + 1.0*max(wristStepP99-6,0)` (mm, deg/frame, mm/frame).
  Search: trial 0 = current constants, then 16 random samples over `SPACE` (12 knobs), then Gaussian perturbations (15 % of range) around the best. Log `runs-generator/autotune/trials.jsonl`, best `runs-generator/autotune/best.json`. About 2 min per trial on this PC.
- Baseline clip 8-22 s with current constants: score 18.5 (24 % within 1.5 mm, median 3.2 mm, key penetration 8.8 mm, finger step p99 10.9 deg/frame, wrist step p99 12.1 mm/frame).
- First run started 2026-11-15: 40 trials on `external/runs/titanic-60s-v7size.json`.
- Result (40 trials): best score 16.0 (trial 39) vs 18.1 for the current constants on the same 3 clips: 30 % within 1.5 mm (24 %), median 2.9 mm (3.1), key penetration 9.4 mm (10.2). A small gain: the constants are not the bottleneck, the per-stage structure of the retarget is (each stage undoes the previous one). Not applied; superseded by the GPU refinement below.

## GPU whole-trajectory refinement (`handoff-bundle/hand-solver/gpu_refine.py`, 2026-11-15)
- Environment: `.venv-gpu` (uv, Python 3.13, torch 2.11.0+cu128, numpy, scipy); GPU RTX 2070 SUPER 8 GB. Run the retarget with `.venv-gpu/Scripts/python.exe retarget_hthesia.py <export> --name <n> --refine [--init-cache x.npz]`.
- `TorchHand`: batched PyTorch copy of `rig.Hand.fk` and `HandSolver.geometry` (72 proxy spheres, tip clouds); `self_check` matches NumPy to 4e-8 m.
- All frames of both hands are the variables (mm / deg units); Adam, cosine learning rate, joint limits by projection. One loss: contact (lowest pad point of each pressing finger on its key's contact region, key moving on our schedule, touch..off then fading to end), slip, key penetration (spheres + tip sub-cloud, at frames and half-frames; a fast hand passed a black-key corner between two clear frames), piano body, hand-hand (3 mm), finger-finger, middle/ring/little coupling, joint acceleration and velocity, prior to the retargeted source motion (keeps the style).
- Pressing fingers may rest up to `PRESS_MARGIN_MM` 2.5 mm on a neighbour key: the thumb plays on its side across the next white key, and with a strict margin the optimiser lifted every thumb 5-6 mm off its key (all thumb flex joints at their limits, the thumb body over the neighbour key). 1 mm still left thumbs 2-3 mm high.
- `retarget_file(..., refine=True, init_cache=path)`: the unrefined DOF frames are cached so refinement experiments skip the slow per-frame retarget.
- Clip 8-22 s (49 notes), same metrics as the tuner: score 18.5 -> 7.4; within 1.5 mm 24 % -> 86 %; median 3.2 -> 0.27 mm; p90 8.4 -> 1.6 mm; key penetration 8.8 -> 3.1 mm (pressing thumb side on the neighbour key); finger-finger 5.2 -> 0 mm; finger step p99 10.9 -> 7.3 deg/frame. Wrist step p99 stays 11 mm/frame (the source's own hand shifts). 400 iterations ~60-70 s on the GPU for 14 s of music (both hands).

### GPU refine, full 60 s Titanic (2026-11-15)
- The first run tried all 3600 frames at once: it overflowed 8 GB VRAM at the iteration-200 near-key refresh, Windows spilled to system RAM, and it stalled for over 1 h. Fix: `gpu_refine.refine` now runs windows of `CHUNK`=900 frames (env `REFINE_CHUNK`) with 60-frame linear cross-fades.
- Run: `retarget_hthesia.py ../../external/runs/titanic-60s-v7size.json --name titanic-60s-v7size-gpu --refine --init-cache runs-generator/refine/init-full.npz`. The GPU part takes 381 s; the whole run takes about 10 min with the cached init.
- Baseline -> GPU:
  - within 1.5 mm: 51/207 -> 198/207
  - median contact error: 2.8 -> 0.27 mm
  - max contact error: 48 -> 21.5 mm
  - key penetration (proxy): 11.7 -> 7.0 mm
  - hand-hand: 13.4 -> 0 mm
  - finger-finger: 14.5 -> 6.8 mm
  - finger step p99: 9.6 -> 6.9 deg/frame
  - wrist step p99: 10.3 -> 10.8 mm/frame
- Open: finger-finger 6.8 mm (it was 0 on the 8-22 s clip; check whether it sits at a window seam), max contact 21.5 mm, and the eye/sound check in the viewer.

### GPU refine v2: jitter fix (2026-11-15)
- User eye check of `titanic-60s-v7size-gpu`:
  - jitter and swaying;
  - when the middle finger presses, the ring finger gets pushed;
  - poses arrive too fast.
- The fingertip diagnostic confirmed the GPU step added visible wobble (direction reversed twice within 4 frames): about 0.1-0.18/s per finger, versus 0 in the init. The diagnostic is in the scratchpad (`tipdiag.py`).
- Wrist-rotation tremor went 0.12 -> 0.35 deg rms.
- With coupling at 25 deg, the free little finger was dragged level with or below the pressing ring finger.
- Fix in `gpu_refine.py`:
  - jerk term `W.jerk=1`;
  - wrist acc/jerk ×5 (`W.wrist_smooth`);
  - `COUPLE_DEG` 25 -> 35;
  - `ITERS` 400 -> 700.
- Clip 8-22 sweep (settings A-G): G gave 98% within 1.5 mm and 0 wobble.
- Full 60 s (`titanic-60s-v7size-gpu2`, 16 min with the cached init):
  - within 1.5 mm: 201/207
  - median contact error: 0.37 mm
  - max contact error: 24.7 mm
  - key penetration: 5.7 mm
  - hand-hand: 0 mm
  - wobble: 0-0.05/s per finger (was 0.08-0.18/s)
- Open:
  - finger-finger penetration is still 6.8 mm;
  - left hand: the free little finger is still level with the pressing ring finger (p10 0 mm);
  - free fingers move up to about 13 mm/frame (this comes from the source);
  - Hand-thesia fingering has same-finger jumps after 125 s (outside the 60 s run).

### P0 done: full 60 s with fix_crossings + abd_smooth (`titanic-60s-v7size-gpu3`, 2026-11-15)
- Run time: 45 min (init recompute about 28 min plus refine about 11 min). This is more than the 30 min expected. The init cache is `runs-generator/refine/init-full-v3.npz`, which stores the fingering signature.
- `fix_crossings` moved 74 notes over the whole export and 5 in the first 60 s.

| Measure | gpu2 | gpu3 |
|---|---|---|
| Notes within 1.5 mm | 201/207 | 202/207 |
| Worst contact error | 24.7 mm | 15.3 mm |
| Finger-finger overlap | 6.8 mm (34.21 s) | 5.7 mm (34.28 s) |
| Key penetration | 5.7 mm (47.5 s) | 6.2 mm (34.72 s) |
| Wobble per finger | 0-0.05/s | 0-0.03/s |
| Right ring sway | 1.61 mm | 1.53 mm |

- The sway change is small: `abd_smooth` alone does not stop the source's sideways swing.
- The neighbour-drag numbers for gpu2 in this run used the new fingering, so they are not comparable.
- 34 s is still the worst spot: finger overlap and key penetration both sit there. P3 covers it (sphere-level print).
- The browser pane was too small for an eye check, so the user has to check it.

### P1: whole-song wrist path planner (`hand_path.py`, run `titanic-60s-v7size-p1`, 2026-11-15)

**Method.** Wrist x and z (DOF 0 and 2) follow a minimum-jerk path, computed per axis with one sparse solve. Settings:
- The wrist is pinned to the source wrist at every note strike, `W_KEY` 100.
- A speed penalty `W_VEL` 1e-2 stops the wobble between strikes.
- The first and last frames are pinned.
- No pull while a note is held (`W_HOLD` 0).

`retarget_hthesia.PLAN_PATH` (on by default) applies the path before `gpu_refine`. That step then holds the wrist with `path_w` 0.05 and weights thumb contact by `thumb_contact` 10.

**Tried and dropped:**
- Bands of allowed wrist positions with hard/soft walls (an active-set QP). Chords made the fixed finger offsets conflict, sticky walls caused 38-98 mm/frame jumps, and the switching active set did not converge.
- Resting the wrist at the strike position while a note is held. Titanic is legato, so no time was left to move (41 mm/frame).
- Any pull to the source wrist during holds. It brings back the source sway: reversals went from 0.43 to 1.0 per second.
- Weight scaling bug, caught by the self-check: `W_FREE` 1e-4 dominated the jerk term in mm units, so the plan just followed the source.

**Plan alone vs source (60 s):**
- Left hand x: p99 10.2 -> 6.2 mm/frame, max 14.8 -> 8.9.
- Right hand x: p99 7.4 -> 5.1, max 13.6 -> 10.3.
- z p99: 3.3/3.9 -> 1.5/2.0 (L/R).
- Direction reversals: 1.4 -> 0.4-0.6 per second.
- Strikes are exactly on the source.

**Clip 8-22 s:** the plan alone left a thumb lifting 2-3 mm off held keys (84% within 1.5 mm). With `thumb_contact` 10 it is 100% within 1.5 mm, wrist p99 8.0 (12.1 before), and key penetration 4.5 mm (3.6 before).

**Full 60 s, gpu3 -> p1 (11.5 min with the cached init):**

| Measure | gpu3 | p1 |
|---|---|---|
| Notes within 1.5 mm | 202/207 | 200/207 |
| Never reached | 5 | 0 |
| Worst contact error | 15.3 mm | 20.1 mm |
| Wrist x p99, L | 10.0 mm/frame | 7.1 |
| Wrist x p99, R | 7.0 mm/frame | 5.7 |
| Frames above 10 mm/frame, L | 35 | 20 |
| Frames above 10 mm/frame, R | 10 | 5 |
| Wrist x reversals, L | 1.38/s | 1.00/s |
| Wrist x reversals, R | 1.20/s | 0.93/s |
| Free fingertip speed | -- | 0.5-3 mm/frame lower |
| Finger-finger overlap | 5.7 mm | 5.8 mm (34.3 s) |
| Key penetration | 6.2 mm | 6.6 mm (46.3 s) |

**Open:**
- `gpu_refine` brings back fast wrist moves at the big left-hand leaps (46.5, 54.2 at 20 mm/frame, 58.3 s) and right 15.25 s, where the plan had at most 10 mm/frame. The contact loss pulls the hand to the next key early. P3 speed limits, or a lower contact weight before `on`, should address this.
- Wrist p99 target (< 6 mm/frame) is met for the right hand but not the left (7.1).
- The user has not checked it by eye yet.
- Diagnostics: `diag/path_check.py` (plan only, seconds), `diag/wrist_stats.py` (finished runs).

### P1b: leaps (`titanic-60s-v7size-p1b`, 2026-11-15)
- Cause of the fast leaps after P1: during the hold before a leap the pressing finger pins the hand, the refined wrist lags the plan, then it races 18-20 mm/frame after the release (L 54.2 s, R 15.25 s).
- Fix 1, in `gpu_refine`: wrist speed above `WRIST_CAP_MM` 8 is penalized (`W.wspeed` 5). Alone: max 20.4 -> 16.2 mm/frame.
- Fix 2, in `retarget_hthesia`: when the planned wrist moves more than `LEAP_RELEASE_M` 0.05 from its strike position during a hold, the key is released early, at most `LEAP_EARLY_MAX_S` 0.15 s. The sound length is unchanged. This affects about 25 of 207 notes. Without the 0.15 s limit, some notes were cut by 0.5-1.5 s, because the plan drifts during long holds.

Full 60 s, p1 -> p1b:

| Measure | p1 | p1b |
|---|---|---|
| Notes within 1.5 mm | 200/207 | 202/207 |
| Worst contact error | 20.1 mm | 11.2 mm |
| Wrist x max, L | 20.4 mm/frame | 15.0 |
| Wrist x max, R | 17.7 mm/frame | 13.1 |
| Wrist x p99, L / R | 7.1 / 5.7 | 7.0 / 5.8 |
| Key penetration | 6.6 mm | 6.2 mm |
| Finger-finger overlap | 5.8 mm | 5.8 mm (34.3 s) |

- The leap at 54.2 s is near the limit of the music (more than 110 mm in about 0.3 s).
- Open:
  - the plan ignores held notes (`W_HOLD` 0), so it drifts during long holds; a reach-aware plan is the proper fix;
  - 34 s finger overlap (P3);
  - the user's eye check.

### Ablation: do the collision rules shake the free fingers? (clip 8-22 s, 2026-11-16)
User hypothesis: the no-collision rules fight the pressing motion and drag or shake the free ring/middle fingers.

Each rule was switched off or weakened in turn: `W.fingers=0`, `COUPLE_DEG=90`, `W.keys=2`, `W.hands=0`.

Result: free-finger sway, free fingertip speed, neighbour drag and joint tremor are unchanged to within 0.1 in every run.
- `W.keys=2` changed tremor by 0.60 -> 0.55 deg, at the cost of 10 mm key penetration.
- `W.fingers=0` gave 7.8 mm finger overlap and no calmer fingers.

So these rules are not the cause on this clip. The free-finger motion is the source's own, and the refine keeps it through the prior. Next: calm the free fingers directly, with a smoothed target while a finger is not pressing and a fingertip speed limit (P3).

### Free-finger calming (`titanic-60s-v7size-p2`, 2026-11-16)
In `gpu_refine`, a finger that is not pressing (more than `FREE_PAD` 10 frames from any touch..end) is treated in two ways:
- It starts from the source pose blurred with `FREE_SIGMA` 10 frames. The prior holds it there.
- Its joint speed above `FREE_CAP_DEG` 3 deg/frame is penalized (`W.fspeed` 2).

Full 60 s, p1b -> p2 (run time 27 min; the machine was slower this time):

| Measure | p1b | p2 |
|---|---|---|
| Notes within 1.5 mm | 202/207 | 203/207 |
| Finger-finger overlap | 5.8 mm | 0.4 mm (the 34 s fault is gone) |
| Free-finger sway, ring | 1.6 mm | 0.9-1.0 mm |
| Free-finger sway, middle | 1.2-1.3 mm | 0.7-0.9 mm |
| Free-finger sway, thumb | 3.1-3.4 mm | 2.2-2.3 mm |
| Wrist x p99 (L / R) | 7.0 / 5.8 | 6.9 / 5.8 |
| Key penetration | 6.2 mm | 6.2 mm (34.7 s) |

- Free fingertip world speed did not change (7-14 mm/frame). It is mostly hand travel.
- The free little finger still sits level with the pressing ring finger: left hand p10 -1.3 mm, right hand p10 dropped from 2.5 to 0.3 mm.
- Open: key penetration 6.2 mm at 34.7 s, the little-finger drag, and the user's eye check.

### User eye check of `titanic-60s-v7size-p2` (2026-11-16)
The user reported three faults. Measured with `diag/spots.py`:

1. **16 s, left hand: a finger presses with the nail** (the screenshot shows a hooked finger, tip vertical).
   - The distal segment's angle from the key surface at the strike, fingers 2-5: median 60 deg, p90 72-75, max 83.
   - It is the same in the retargeted init, so it comes from the retarget, not the refine.
   - 16 of 50 left-hand strikes and 34 of 85 right-hand strikes are above 65 deg.
   - This is systematic. Nothing in the losses asks for a pad contact angle. Fix: a contact-angle term (target about 30-45 deg).
2. **37-38 s, left hand "darts faster than a human".**
   - The wrist is not fast there: max 7.3 mm/frame, no step above 8.
   - So the darting is in the fingers (chord of fingers 1+4 at 37.48, finger 2 again at 38.00). Fingertip speed there was not measured yet.
3. **52-53 s, left index sways "as if it just remembered it must press" (strike at 52.26).**
   - The approach starts too late. A finger counts as free until `FREE_PAD` 10 frames before touch, and the ramp is 0.25 s.
   - It needs an earlier, calmer approach.

### Ruler from real pianists (FurElise), 2026-11-16

**Decision by the user.** The project will be free and open source, with credit. FurElise (CC BY-NC 4.0) is used as a ruler only: we measure statistics and set our rules from them. No data and nothing trained on it goes into the project. Full use of FurElise is the fallback if the ruler is not enough. MUSIC (xupei0610) was dropped: it needs per-piece training on a server GPU, and its motion data is FurElise.

**What exists (`hand-solver/ruler/`):**
- `fetch_for_elise.py`: HTTP range reads of single files out of the 47 GB zip.
- `safe_pickle.py`: a loader that only allows NumPy arrays.
- `measure.py`: writes `style_targets.json`.
- `measure_ours.py <name>`: the same definitions on our motion.
- Data is in `external/for_elise/` (349 MB, pieces 023, 057, 061, 085, 112, four pianists). Never redistribute it.

**Pianists (975 strikes) vs `titanic-60s-v7size-p2` (203 strikes), 10/50/90 percentiles:**

| Measure | Pianists | Ours (p2) |
|---|---|---|
| Fingertip steepness, fingers 2-5 (deg) | 21 / 43 / 62 | 38 / 62 / 76 |
| Wrist above the striking tip (mm) | 16 / 36 / 53 | 14 / 24 / 34 |
| Tip lift before the strike (mm) | 0 / 5.5 / 30 | 11 / 19 / 28 |
| Final descent time (s) | 0.02 / 0.08 / 0.18 | 0.08 / 0.17 / 0.28 |
| Tip over its key before the strike (s) | 0.08 / 0.32 / 1.38 | 0.10 / 0.25 / 1.28 |
| Wrist step p99 (mm/frame) | 10.5 (5.5-18.4 per hand) | 6.4 |
| Tip speed relative to wrist, p99 (mm/frame) | 13-17 | 7-8 |

**Reading:**
1. Our wrist is about 12 mm too low and the fingertips land about 20 deg too steep. This is the nail press the user saw. The low wrist is the likely cause.
2. Our fingers lift about 19 mm before every strike. Pianists mostly strike from near the key (median 5.5 mm). Ours looks like hammering, and the long descent (0.17 s against 0.08 s) follows from it.
3. Our wrist and fingers are not faster than real ones. They are slower. The "darting" the user sees is not a speed-limit problem; it is more likely abrupt starts and the high lift. The 6 mm/frame wrist target in NEXT-PLAN was stricter than real playing.

**Caveats:** five short pieces, not the same music as Titanic; mocap noise; the key position is fitted (physical slope 13.7 mm per key, offset from a histogram); onset alignment is rough (the p10 of peak descent is about 0).

### Style rules from the ruler (`titanic-60s-v7size-p3`, 2026-11-16)

**What was added to `gpu_refine`.** Three penalties on contact samples of fingers 2-5 and on the frames just before touch:
- Wrist above the striking pad: at least `WRIST_H_MIN_MM` 30 (`W.wristh` 2).
- Distal segment steepness: at most `STEEP_MAX_DEG` 50 (`W.steep` 0.5).
- Fingertip above its key top in the 0.25 s before touch: at most `LIFT_CAP_MM` 3 (`W.lift` 5).

`TorchHand.geometry(extra=True)` now also returns the wrist position and the distal frames.

**Clip 8-22.** With a 10 mm lift cap, the lift barely changed. The ruler measures the lift to the strike, so it includes key travel. Pianists press from the key.

**Full 60 s, p2 -> p3 (13 min with the cached init).** Ruler medians are shown, with pianist values in brackets where they exist.

| Measure | p2 | p3 |
|---|---|---|
| Fingertip steepness, fingers 2-5 [43] | 62 deg | 50 deg (p90 76 -> 51: no nail presses left) |
| Wrist above the striking tip [36] | 24 mm | 33 mm |
| Lift before the strike [5.5] | 19 mm | 9.6 mm (the rest is about key travel) |
| Final descent time [0.08] | 0.17 s | 0.08 s |
| Notes within 1.5 mm | 203/207 | 203/207 |
| Never reached | 0 | 3 |
| Finger-finger overlap | 0.4 mm | 0.2 mm |
| Wrist step p99 | 6.4 | 6.5 mm/frame |

**Worse in p3:**
- Key penetration is 6.2 -> 8.5 mm (47.5 s).
- Free-finger sway is 10-25% higher.
- Left-hand neighbour drag got worse: right little finger p10 0.3 -> -4.9 mm.

These are the cost of fingers curling to the new angle. Next: check 47.5 s and the little-finger drag, then the user's eye check.

### Change of direction: real pianist motion as the source (2026-11-16)
The user saw `titanic-60s-v7size-p3`, still found it bad, and chose to use FurElise motion itself. This makes the project non-commercial, with credit.

**First test:** `for_elise_export.py <piece> <start> <end> <out.json>` converts a FurElise piece to the export format of `retarget_hthesia.py`:
- 21 joints -> the 27-point layout;
- keyboard frame fitted as in `ruler/measure.py`;
- notes and fingers from `pressed_keys` plus the nearest low fingertip;
- depth and height aligned to our Titanic export.

**Run:** `PLAN_PATH=0 REFINE_FREE_SIGMA=0 retarget_hthesia.py ../../external/runs/furelise-112.json --name furelise-112 --refine`. This is piece 112 (Schumann, Kinderszenen 4), 5-35 s, 135 notes; the run took 13 min.

**Result:** 111/135 notes within 1.5 mm, contact p90 5.9 mm, hand-hand overlap 11.4 mm, finger-finger 3.0 mm.

**Caveats:**
- 56 of 217 presses in the piece had no fingertip within 9 mm of the fitted key, so the keyboard fit is rough.
- `fix_crossings` moved 14 notes, which suggests finger assignment errors, not real crossings.
- The data has no forearm, so one is placed behind the hand.

**Purpose:** see whether real motion looks natural on the v7 rig. If it does, the source was the problem. If not, our retarget is. Waiting for the user's eye check.

### POC-1: real pianist motion on v7 with a position fit (2026-11-16)

**What was wrong with the old retarget.** On `furelise-112`, the angle-copy retarget left our fingertips 20-28 mm (median per finger) from the pianist's fingertips. The refine then dragged fingers to keys, and the user found the result worse than the Titanic runs.

**The new fit.** `fit_points.py <export> <init cache> <out cache>` fits all DOFs to the source joint positions on the GPU (tips weight 4, joints 1, wrist 1, small acc term; 400 Adam iterations). Tip error is 1-4 mm, in 32-39 s for 1799 frames x 2 hands.

**Placement fix.** `for_elise_export.py` gained `DEPTH_FIX` 0.020 and `HEIGHT_FIX` 0.007. Before, striking tips sat 9 mm below our key tops and 20 mm past the white-key contact region.

**Two runs to compare:**

| Run | What it is | Result |
|---|---|---|
| `furelise-112-fit` | Pure fit, no contact step | The user's eye check: "good, OK", with some fingers missing keys and slight sway in places. Contact p50 12.6 mm, as expected with no contact step. |
| `furelise-112-real` | `diag/run_real.py`: fit + refine with the style rules, free-finger calming, speed caps and coupling off, and prior 0.05 | 110/135 within 1.5 mm, p50 0.34, p90 6.4, never reached 4, hand-hand 0, finger-finger 3.1 mm. Refine time 7 min. |

In `furelise-112-real` the refine moved the wrist by a median of 3-8 mm (p90 24-33 mm) and the finger joints by a median of 3-5 deg from the fitted pose.

**Conclusion.** The retarget was the main fault. POC-1 passes by eye.

**Open:**
- 25 missed notes. The likely cause is note/finger assignment from the rough keyboard fit: 56 of 217 presses had no tip within 9 mm.
- The large wrist moves at p90, from hand separation or wrong targets.
- The sway the user saw. Its times are not known yet.

### POC-1, corrected keyboard placement (2026-11-16)

**User eye check of the first pair:** `furelise-112-fit` was good ("some fingers miss, slight sway"). `furelise-112-real` was worse ("messy, fingers collide, fingers cross over to press").

**Cause.** The keyboard placement was guessed from fingertip statistics, so wrong fingers were assigned to notes and the contact step dragged them.

**Fix in `for_elise_export.py`.** The dataset's own 88 key meshes give the placement: `external/for_elise/piano_meshes`, with data (X, Y, Z) = mesh (x, -z, y), from their `vis.js`. Fingers are assigned by the key rectangle. 213 of 217 presses now have a tip within 3 mm of the right key (197 exactly over it).

**A second error found on the way.** `kb.region_*` are key-local. Reading them as world values put the hands 104 mm too near the player and 8 mm too high. Our white key fronts are at world z = 0 and the tops at y = 0; the export asserts this.

**Results with the correct placement:**
- `furelise-112-fit` (pure fit): tips 1-4 mm from the source, contact p50 6.3 mm, never reached 18.
- `furelise-112-real2` (fit + light contact fix): the refine now moves the wrist by a median of 2 mm (p90 7-8 mm; before 3-8 mm and 24-33 mm) and the finger joints by 3 deg (p90 5-7 deg).
- `furelise-112-real2` metrics: 134/135 within 1.5 mm, contact p50 0.23, p90 0.42, max 2.1 mm, never reached 0, hand-hand 0, finger-finger 0.2 mm, timing max 12 ms. This is the best run so far on every measure. It is waiting for the user's eye check.

### M1: position fit applied to the Hand-thesia Titanic source (`titanic-60s-fit`, 2026-11-16)
The user confirmed that `furelise-112-real2` looks good. So the same recipe (fit_points + `diag/run_real.py`, style rules off) was run on the Titanic Hand-thesia export.

**Fit:** tips 0.7-2.9 mm from the source in 32 s. The thumb base joint is 17 mm off, because their thumb point 0 is not our thumb base.

**Result against p3 and the pianist ruler:**

| Measure | Pianists | p3 (style rules) | titanic-60s-fit (faithful) |
|---|---|---|---|
| Notes within 1.5 mm | — | 203/207 | 180/207 (never reached 25) |
| Fingertip steepness, median | 43 deg | 50 | 74 |
| Lift before the strike, median | 5.5 mm | 9.6 | 22 |
| Wrist step p99 (L / R) | 10.5 | 6.9 / 6.0 | 11.5 / 8.5 |
| Wrist x reversals per second | — | 0.93 | 1.65 |
| Free-finger sway | — | lower | 20-50% higher |

**Reading.** A faithful copy of the Hand-thesia motion is less natural than p3: steep nail presses, high lifts, more sway. Those traits are in the Hand-thesia source itself. The earlier style rules were hiding them. Real pianist motion, fitted the same way, gave 134/135 and passed the eye check.

**Conclusion.** The source must change to real motion. The next step is POC-2: retrieval from FurElise for a new MIDI.

### Viewer: falling note bars, key glow, Concert camera (2026-11-16)
The user showed a Concert Creator screenshot as the target look: a top-down view from behind the player, bars coloured per finger, glowing keys.

Changes in `hand-solver/viewer.html`:
- A bar per contact lies on a flat plane behind the keys (key line z = -0.15, height 13 mm) and slides toward the keys at 0.22 m per second of music, showing 2.6 s ahead. Its front edge reaches the key line at the note's start. Its length is the sounding duration (`motion.notes` off time when present).
- Colours per finger: thumb red, index yellow, middle green, ring blue, little purple. The pressed key glows in its finger's colour.
- A "Falling notes" checkbox (on by default) switches both off.
- A "Concert" camera button: target (0, 0, -0.2), pitch 1.38, distance 1.25.

Checked in the browser on `furelise-112-real2` at t = 8 s: bars, glow and camera render with no console errors.

Not done:
- Hand letters (L/R) on the bars and the bloom/halo effect of the reference.
- The same feature in the workshop UI, which is Codex's.

The user also asked why our fingers look more curled than in the reference. That is the real pianists' curl (about 43 deg tip angle), seen from the top. A "finger extension" style slider was offered; nothing is built yet.

### POC-2: retrieval from a 5-piece FurElise library for Titanic (2026-11-16) — poor
**What was built.** `retrieve.py` does per-hand group matching (finger set, hand shape, key colour, time and distance to neighbours), a Viterbi choice that prefers consecutive library groups, natural-speed playback around each strike, a shift along the keys, and a late cross-fade (`FADE_S` 0.25). `diag/make_start.py` gives `fit_points.py` a cold start (56 s for 60 s of music).

**Result.**
- Left hand: 80 groups -> 48 passages. Right hand: 102 -> 74. The same finger set was found for 167 of 182 groups. The median shift is 7-12 cm.
- Stitched motion: contact p50 29-34 mm.
- After the contact fix: 142-149 of 207 notes within 1.5 mm, hand-hand 12-15 mm, wrist reversals 2.5-2.8 per second.
- The user's eye check: much worse than before. `gpu3` is still the best Titanic run by eye (better than p1-p3).

**Not diagnosed.** Whether the tips leave the keys at the strike or during the hold: Titanic holds are longer (0.39 s against 0.25 s) and there is no time-warp. The hands are retrieved independently.

### PianoMotion10M: facts read from the repo (2026-11-16), for the plan the user asked for
- `infer.py` reads dataset items. The input is 16 kHz audio through HuBERT. The output at 30 fps, per hand, is 3 position values ("guide", scaled by [1.5, 1.5, 25]) plus 48 MANO pose values (global rotation + 15 joints, axis-angle), smoothed with a Savitzky-Golay filter. There is no MIDI input, no keyboard frame and no contact constraint.
- Requirements: Python 3.10, torch 2.1.2 + cu118, transformers, librosa, smplx, chumpy. mamba is optional (the `tf2` checkpoints are transformers). nvdiffrast and aistplusplus are for rendering and evaluation only. MANO_RIGHT.pkl comes from mano.is.tue.mpg.de (registration, non-commercial licence).
- Checkpoints: `diffusion_posiguide_hubertbase_tf2` 1.5 GB, `hubertlarge_tf2` 3.0 GB, plus HuBERT base or large from Hugging Face.
- Licences: code Apache-2.0; weights have none stated; dataset CC BY-NC-ND 4.0.

### PianoMotion10M first run (2026-11-16)

**Setup.** The user approved the install and about 5 GB of downloads.
- `.venv-pm`: Python 3.10, torch 2.1.2 + cu118, transformers 4.40.2, numpy 1.23.5. `chumpy` failed to build under uv, so `smplx` and `chumpy` are not installed yet. They are needed only for MANO forward kinematics.
- Code: `external/PianoMotion10M` (cloned, unchanged).
- Weights: `logs/diffusion_posiguide_hubertbase_tf2` (1.5 GB) and `checkpoints/hubert-base-ls960` (378 MB).

**Our scripts (`hand-solver/pm/`).**
- `render_audio.py`: notes -> 16 kHz WAV from the Salamander samples.
- `run_pm.py`: their model on our audio, in 8 s windows with 2 s cross-fades and DDIM.

Three workarounds live in `run_pm.py`, not in their files:
- a stub `mamba_ssm` module, because their modules import it at the top;
- a replacement for `Wav2Vec2Processor`, because hubert-base ships no tokenizer;
- a `set_xcond` call before `ddim_sample`, because their DDIM path omits it.

**Titanic 60 s:** 41 s on the RTX 2070 SUPER with 100 DDIM steps, peak VRAM 1.56 GB. All checkpoint keys matched.

**Position check against what we know:**

| Check | Right hand | Left hand |
|---|---|---|
| Model x vs the Hand-thesia wrist x, correlation | 0.76 | -0.49 (the sign suggests a mirrored convention) |
| Residual after a linear fit, p50 / p90 | 32 / 70 mm | 42 / 100 mm |
| Range of travel, model / Hand-thesia | 251 / 326 mm | 164 / 332 mm |

**Reading.** The model follows the music roughly, but its hand position is off by 3-10 cm. That is too coarse to put fingers on keys. The positions must come from MIDI, and the model can supply the hand pose only.

**Not checked yet:** finger pose quality. It needs MANO_RIGHT.pkl, which the user must download after registering.
- 2026-11-16, prepared while the user fetches MANO:
  - `chumpy` and `smplx` are now installed in `.venv-pm` (pip with `--no-build-isolation`).
  - `pm/mano_fk.py` is written. It turns the model output into 21 joints per hand (right model for both hands, left mirrored in x, as in their `datasets/show.py`; fingertips from MANO vertices 744/320/443/554/671).
  - It is untested until `external/PianoMotion10M/mano/MANO_RIGHT.pkl` exists.
  - Their frame: camera at the origin looking along +z, x along the image, y down the image. A bird's-eye video, so depth z is the height axis and is noisy.

### MUSIC (xupei0610/music) re-read at the user's request (2026-11-17)
The user asked to drop PianoMotion10M (it needs MANO registration) and try MUSIC instead. Facts from the README:
- The high-level piano policy is piece-specific. `main.py cfg/joint.py --note <piece>` trains 25,000 epochs per piece. Their figures are for one NVIDIA L40S with 2048 environments: about 1.6-1.9 s per network update and 4.4 GiB of PyTorch memory, not counting the simulator.
- Pretrained policies exist for 15 pieces only. A policy file plays the note file of the same name.
- Requirements: Python 3.12, PyTorch 2.14.1 ("CUDA 13 build on Linux"), MuJoCo 3.14, MuJoCo Warp, NVIDIA Warp. The reference motions (8.7 GB, from FurElise) are needed for evaluation as well as training. The native MuJoCo CPU backend runs the viewer.
- Output is a physics simulation of their own hand model. Reported note F1 is 0.98 (joint-driven) and 0.89-0.91 (muscle-driven) on those 15 pieces.

Assessment: a new MIDI needs a full reinforcement-learning run per song. On an RTX 2070 SUPER 8 GB that is likely days, and Windows support is not stated. It is not a path to "upload any MIDI". Nothing was installed or deleted.

### Our own generator, first version (`own_gen.py`, 2026-11-17)
The user asked for a method built on our own code only. Design: `tasks/OWN-GENERATOR-DESIGN-2026-11-17.md`. In short: choreograph the wrist and the five pad centres, fit the rig to them on the GPU, then run `gpu_refine`.

**Fingering fixes (`fingering.py`), found through the first clip run:**
- `trans`: the stretch and crossing costs now fade with the time between onsets (full at 0.15 s, none at 0.5 s). Before, a leap with 0.6 s to spare cost 37, the search reused finger 3, and the E-B-E octave arpeggio got 3-4-5 with the E held. Now it gets 1-3-5.
- `_settle_split`: a note between pitch 48 and 76 goes to the hand whose notes within 0.35 s keep a span of 12 or less. Before, the right thumb got a C#4 alternating with E5.
- Titanic 60 s against the Hand-thesia fingering (used as a yardstick only): same hand 183 -> 194 of 207, same hand and finger 131 -> 146. The widest span sounding together is 12 semitones in both hands.

**Choreography fix:** a later note of the same finger now takes over from the earlier one. Before, the old note's tail pulled the pad 3.2 mm off the new key, and the built-in self-check (pad over its key within 2 mm at every strike) stopped the full run.

**Clip 8-22 s (`own-clip8`):** 49/49 within 1.5 mm, max 1.1 mm, hand-hand 0, finger-finger 0, key penetration 3.1 mm, wrist max 4.2 / 8.6 mm/frame. Plan + fit took 34 s.

**Full 60 s (`own-titanic-60s`):** plan + fit 31 s, refine 11 min.

| Measure | gpu3 (Hand-thesia source) | own-titanic-60s |
|---|---|---|
| Notes within 1.5 mm | 202/207 | 197/207 |
| Worst contact error | 15.3 mm | 47.7 mm (L2 Key47 at 45.2 s) |
| Hand-hand overlap | 0 | 13.1 mm (30.5 s) |
| Finger-finger overlap | 5.7 mm | 3.8 mm |
| Key penetration | 6.2 mm | 11.9 mm (52.5 s) |
| Body penetration | 0 | 8.6 mm (50.8 s) |
| Wrist x p99 (L / R) | 10.0 / 7.0 | 5.9 / 5.9 mm/frame |
| Wrist x max (L / R) | 20.3 / 16.4 | 8.8 / 8.6 mm/frame |

**Ruler medians (pianists in brackets):** tip steepness 50 deg [43], wrist above tip 41 mm [36], lift 9.4 mm [5.5], descent 0.08 s [0.08], tip over its key before the strike 0.15 s [0.32].

**Open:**
- The failures at 30.5, 45.2 and 50-53 s, not diagnosed yet.
- The refine moves finger joints 8-12 deg from the fitted pose (clip figure), which is more than the design intends.
- The tip arrives over its key late (0.15 s).
- The user's eye check.

### 2026-11-17 (later): own generator v2, after the user's verdict "gpu3 is much better"

**The three failing spots, diagnosed (`diag/own_spots.py` prints our fingering around given times):**
- 45.2 s: L5 held E2 while L2 and L1 played B2 and E3 (an octave). Held notes were not part of the hand position, so the
  hand moved to the new keys and could not reach. Fix: held fingers now pull the group's hand position (weight 0.5), and a
  held note lets go of its key (the sound keeps its length) when a new strike needs the hand more than 65 mm further
  (`early_release`). 30 mm was too strict: it let go of a plain 5-2-1 octave chord at 12 s.
- 30.5 s: nothing kept the two planned wrists apart. Fix: `separate()` keeps the home-pose outlines 15 mm apart sideways,
  spread smoothly over about 0.3 s.
- 50-53 s: same reach problem as 45.2 s (L5 E3 held under 5-2-1 to D#4).
- Clip 26-56 s with these fixes only: 101/105 within 1.5 mm, worst 15.0 mm (was 47.7), hand-hand 0 (was 13.1), finger-finger 0.

**What the eye comparison with gpu3 showed (same time, same camera):** our fingers fanned to the abduction limit (+-25 deg),
the knuckles bent backwards (-8 deg) with the middle joints at 50-57 deg (a claw), and the hand neither tipped nor rolled
(gpu3 median: forearm pitch 11 deg, roll 13 deg). At 12 s our hands were bunched into fists where gpu3 spread the left hand
over a held octave chord, because the 30 mm early release had let go of those notes.

**Fixes in `own_gen.py`:** fit prior on spreading 0.08 (was 0.01), on turning the hand 0.05 (was 0.3), a penalty on
backward knuckles; playing posture pitch 10 deg, roll 12 deg (two constants chosen by eye); resting fingers follow a
neighbour's sideways reach by 0.45 per finger apart; release back to rest in 0.12 s (0.25 s kept the hand stretched across
leaps); coverage 15 mm sideways (25 mm made the fingers reach instead of the hand moving).
After these, the fit-only clip at 12 s looks close to gpu3 at the same moment (my eye check, not the user's yet).

**Full 60 s, v2 (`own-titanic-60s-v2`, all fixes above):** 196/207, worst 45.9 mm (still 45.2 s), hand-hand 0, finger-finger
1.1 mm, body 0, key penetration 9.5 mm (2.76 s, L4 Key51). The 45.2 s and 30.6 s misses had a second cause: the same finger
had its next note 0.02-0.03 s after the held one ended (L2 B2 -> E3, 71 mm; R3 E4 -> F#4), and the glide to the next key
left the held key early. Fix: a held note now lets go at least LEAD_MIN_S + 0.03 s before the same finger's next note.

**Full 60 s, v3 (`own-titanic-60s-v3`):** plan + fit 32 s, total about 13 min.

| Measure | gpu3 | own v1 | own v3 |
|---|---|---|---|
| Notes within 1.5 mm | 202/207 | 197/207 | 198/207 |
| Worst contact error | 15.3 mm | 47.7 mm | **3.4 mm** |
| Note-on timing max | 59 ms | 59 ms | **15 ms** |
| Hand-hand overlap | 0 | 13.1 mm | 0 |
| Finger-finger overlap | 5.7 mm | 3.8 mm | 1.1 mm |
| Key penetration | 6.2 mm | 11.9 mm | 9.5 mm (2.76 s) |
| Body penetration | 0 | 8.6 mm | 0 |
| Wrist x p99 (L / R) | 10.0 / 7.0 | 5.9 / 5.9 | 6.9 / 6.2 mm/frame |
| Wrist x max (L / R) | 20.3 / 16.4 | 8.8 / 8.6 | 9.8 / 9.4 mm/frame |

Ruler medians v3 (pianists in brackets): tip steepness 50 deg [43], thumb 21 deg [30], wrist above tip 30 mm [36],
lift 9.8 mm [5.5], descent 0.08 s [0.08], tip over its key before the strike 0.15 s [0.32].

**Open:** the user's eye check of v2/v3 against gpu3; key penetration 9.5 mm at 2.76 s; lift 9.8 mm is higher than
pianists' 5.5; the tip arrives over its key late (0.15 s vs 0.32 s).

### 2026-11-17 (evening): own generator v4, style from a profile

The user found v3 still "strange" and asked to study four sources (Hand-thesia 2D and 3D, the skypiano code, the SKY-Piano
data) and build our own. Source review and the method are in `tasks/OWN-GENERATOR-DESIGN-2026-11-17.md`, "Version 2".
Nothing was downloaded; SKY-Piano is CC BY-NC-ND with access by request, which only the user can apply for.

**New tool `diag/style_profile.py <motion> [<motion> ...]`:** about thirty style numbers from each motion's own fingering
(its `contacts` list), side by side. `ruler/measure_ours.py` assumes the Hand-thesia fingering, so it misreads own_gen runs.

**What the profile showed (gpu3 vs v3):** v3 struck every note the same way: lift 8-11 mm (gpu3 9-30), fingertip angle
40-52 deg (gpu3 39-76), fall 0.1 s (gpu3 0.2), black keys struck 25 mm in from their front (gpu3 13), wrist rising at
strikes (+1.8 mm; gpu3 0). The three style limits in `gpu_refine` (steep, wristh, lift), added after gpu3, caused the
squeeze.

**v4 changes in `own_gen.py`:** lift 10-22 mm by MIDI velocity with 20 % note-to-note variety; the pad falls onto the key
over 0.16 s with growing speed; strike spots chosen along each key (`choose_spots`: black keys 16 mm from their front,
white keys slide in toward where the hand is); the three style limits off for own_gen runs (`STYLE_RULES_OFF`).

| Measure | gpu3 | own v3 | own v4 |
|---|---|---|---|
| Notes within 1.5 mm | 202/207 | 198/207 | **206/207** |
| Worst contact error | 15.3 mm | 3.4 mm | 4.4 mm |
| Note-on timing max | 59 ms | 15 ms | **8 ms** |
| Finger-finger overlap | 5.7 mm | 1.1 mm | 0.8 mm |
| Key penetration | 6.2 mm | 9.5 mm | 7.8 mm (53.7 s) |
| Hand-hand, body | 0, 0 | 0, 0 | 0, 0 |
| Wrist x p99 (L / R) | 10.0 / 7.0 | 6.9 / 6.2 | 6.6 / 6.0 mm/frame |
| Lift before strike (10/50/90) | 8.7 / 17.8 / 30.3 | 7.9 / 10.0 / 10.8 | 13.1 / 20.8 / 28.4 mm |
| Fingertip angle 2-5 | 39 / 63 / 76 | 40 / 50 / 52 | 43 / 62 / 77 deg |
| Black-key strike depth (median) | 13.3 | 24.6 | 13.4 mm |
| Idle finger own motion (median) | 1.5 | 2.1 | 1.5 mm/frame |

**Still different from gpu3 in the profile:** the wrist hardly moves up and down (height 20-26 mm, gpu3 13-31; step p90
0.4 vs 0.9 mm/frame); the wrist bends sideways less (R deviation median 2 deg, gpu3 10); the hand is wider (114 vs 101 mm
thumb to little finger); middle joints straighter (34 vs 42 deg).

**Open:** the user's eye check of v4; `tune.py` (search over the generator's constants against the profile).

### 2026-11-17 (night): v5-v6 after the user's eye check of v4

User's report on v4: 20-22 s the hand jerks back and forth instead of going straight; 25 s left hand plays E2-B2-E3 with
4-1 then crosses to 3 (they would play 5-2-1); the sound cuts off (no pedal); 34 s the middle finger is not prepared and
swings in hard; asked whether the strike weight (loudness) can be controlled.

Causes and fixes:
- Jerk at 20 s: the wrist plan left while fingers still held keys, and it put the hand at the mean of the fingers'
  places for every group (right hand moved 40 mm at 19.7 s with finger 5 on the same key). Now `plan_wrist` gives every
  group a RANGE of hand positions (each finger reaches its key from up to 22 mm off its comfortable place, 40 mm for a
  finger already holding), the hand moves as little as the ranges allow (moves cost ~ d^2 / T^3, near strikes hold the
  hand far harder than distant ones), and a note held over 0.3 s pins the hand at its release.
- Fingering at 25 s: crossings cost almost nothing when there was time, and reusing a finger kept a fixed cost. Now a
  crossing always costs at least 1.5 (with time a pianist moves the hand instead), reusing a finger fades from 0.3 s to
  1 s. The beam search also keeps only one history per state (last fingers + held keys); before, all 64 beams could end
  on the same finger and lose a choice that pays two notes later (44 s: A4-B4-C#5-E5 got 3-1-3-5, now 1-2-3-5).
  Titanic: crossings L 1, R 2 (were 1 and 3); 25 s is 5-2-1.
- Sound: own_gen dropped the source pedals; they are passed through now (49 sustain events in 60 s).
- 34 s: a finger starts toward its next key up to 0.6 s ahead (was 0.35), is over the key at its lift height 0.12 s
  before the fall, and in busy passages (strikes under 0.6 s apart) lifts down to 45 % of the full lift.
- Loudness: MIDI velocity sets both the sound and the lift (8-18 mm). Not yet a user setting.
- v5's first run produced NaN: the switched-off 'steep' term still sent gradients (asin at 90 deg, times weight 0).
  `gpu_refine` now skips terms with weight 0, clamps the asin input, and stops at once on a non-finite loss;
  `solver.evaluate` no longer crashes when no key is near.
- `diag/profile.py` renamed `diag/style_profile.py` (the old name shadowed Python's `profile` module and broke torch).

| Measure | gpu3 | v4 | v5 | v6 |
|---|---|---|---|---|
| Notes within 1.5 mm | 202/207 | 206/207 | 207/207 | **207/207** |
| Worst contact error | 15.3 mm | 4.4 | 1.2 | 1.3 mm |
| Key penetration | 6.2 mm | 7.8 | 3.8 | 3.8 mm |
| Finger-finger | 5.7 mm | 0.8 | 0.7 | **0** |
| Wrist x max (L / R) | 20.3 / 16.4 | 9.6 / 9.0 | 9.4 / 13.3 | 7.7 / 13.3 mm/frame |
| Tip over key before strike (median) | 0.2 s | 0.2 | 0.4 | 0.4 s |

Left wrist 19.4-21.0 s (mm): v4 -165 -167 -166 -213 -224 ... (47 mm in 0.2 s), v6 -163 -161 -162 -166 -186 -198 -210
-224 -241 (even travel). The right hand's 13.3 mm/frame is the leap at 9.3 s (B4 to an E5-E6 octave in 0.5 s).
Open: the user's eye check of v6; a loudness setting.
