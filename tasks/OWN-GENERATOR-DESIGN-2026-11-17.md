# Our own hand-motion generator: design (2026-11-17)

Decision by the user: build on our own code only. No Hand-thesia motion, no FurElise motion, no PianoMotion10M, no MUSIC.
The file is `handoff-bundle/hand-solver/own_gen.py`. Progress and numbers go to `tasks/DIRECTION-2026-11-15.md`.

## Why this can work now when the first generator did not

The first own generator (`gen/generate.py`, 2026-11-11...15) solved each frame by itself with inverse kinematics.
On Titanic 60 s it reached 62 of 207 notes and the hands overlapped 46 mm.
Since then we built and measured four things that change the picture:

1. **A whole-song GPU optimizer** (`gpu_refine.py`): contact, penetration, collisions, limits and smoothness for every
   frame of both hands at once. It turned 51/207 into 202/207.
2. **A position-based fit** (`fit_points.py`): give it points where the hand should be and it finds the pose in about
   half a minute, 1-4 mm from the targets.
3. **A wrist path planner** (`hand_path.py`): minimum-jerk path through positions at strikes.
4. **Numbers for how pianists move** (`ruler/style_targets.json`): fingertip angle 43 deg, wrist 36 mm above the tip,
   lift before a strike 5.5 mm, tip over its key 0.32 s before the strike, final descent 0.08 s.

Lesson from the failed experiments: every time a later step had to drag fingers far (wrong fingers, a hand placed a key
away), the result was a mess. So the plan below makes the targets right first, and leaves the optimizer only millimetres.

## The method: choreograph points, then fit the hand to them

We do not write rules for joint angles. We write where the wrist and the five fingertips should be at every moment
("choreography"), in the same space as the keys. The fit and the optimizer turn that into a pose.

```
MIDI notes
  1 hand split + fingering          fingering.py (ours)            + crossing repair
  2 hand positions                  where the wrist must be at each strike so the assigned fingers sit over their keys
  3 wrist path                      hand_path minimum-jerk solve through those positions
  4 fingertip choreography          per finger: rest with the hand -> glide over the next key -> press -> hold -> lift -> rest
  5 fit                             GPU fit of the v7 rig to wrist + fingertip targets, with a natural-pose prior
  6 contact and collisions          gpu_refine (exact contact, no penetration, no hand/finger overlap, smoothness)
  7 check                           metrics + ruler + the user's eye
```

## Components, in detail

### 1. Hand split and fingering
- `fingering.plan_fingering`: beam search over cost terms (span between fingers, hand travel, thumb under, same finger
  on two keys, held notes). Then `retarget_hthesia.fix_crossings` (our code) repairs non-thumb crossings.
- Known weak spots: the split is decided per chord near middle C; no look-ahead for hand travel between chords.
- Later improvement: add the hand-position cost of step 2 to the fingering search, so fingering and hand position are
  chosen together.

### 2. Hand positions
- Each finger has a comfortable fingertip position relative to the wrist, taken from our rig's own home pose (curved
  playing hand). No outside data.
- For a strike group (notes of one hand struck together) the preferred wrist position is the one that puts the assigned
  fingers over their keys: the mean of (contact spot - comfortable offset) over the group's fingers. Black keys pull
  the hand in, white keys let it sit back, with no special rule.
- Coverage: the position at a strike is blended with the needs of the strikes within about a quarter second before and
  after, limited to what the fingers can reach (25 mm sideways, 15 mm in depth). The hand then settles where it can
  play a short passage without moving, as a pianist's does, and the fingers do the small moves.
- Later improvement: explicit "hand positions" by dynamic programming (fewest moves for the whole song).

### 3. Wrist path
- `hand_path._solve`: minimum jerk + a small speed penalty through the strike positions. It starts a move as early as
  it can and spreads it over the free time.
- Height: the wrist sits at the height the home pose needs for pads on the keys, so the 36 mm wrist height comes from
  the rig, and the style rule in `gpu_refine` keeps it there.

### 4. Fingertip choreography
One number per finger and frame, the attachment `a` (0 = resting with the hand, 1 = on its key), drives everything:
- `a` rises with a smooth ramp before the touch. The ramp is long when there is time (up to 0.35 s), so the tip is over
  its key early (ruler: 0.32 s) and does not dart. It stays 1 until note-off and falls over 0.25 s.
- Sideways and depth position = blend of the rest position (wrist + comfortable offset) and the contact spot.
- Height = low hover above the key (4 mm) until the touch, then down with the key over the press time, up after the
  release. No high lift (ruler: 5.5 mm).
- A resting finger moves only with the hand. Its own motion is zero, which is the calm the user asked for.
- Later improvements: slight dip of neighbours when a finger presses (tendon coupling), small overlap in timing between
  fingers, wrist rotation that follows sideways travel.

### 5. Fit
- Variables: all 29 values per hand and frame. Targets: wrist (weight 1), five pad centres (weight 0.3 at rest up to 4
  on the key), a prior to the home pose (keeps the curve of the fingers natural where the targets do not decide), and
  an acceleration term.
- This replaces the per-frame angle copying that was 20-28 mm off.

### 6. Contact and collisions
- `gpu_refine` as it is: exact pad contact in the key's contact region, key and body penetration, finger-finger and
  hand-hand distance, joint limits, smoothness, the three style limits from the ruler (tip angle, wrist height, lift),
  calm free fingers, wrist speed limit.
- Expected: it moves the pose by millimetres only. If it moves it by centimetres, the choreography is wrong and must be
  fixed there, not with a new penalty.

### 7. Check
- `metrics.evaluate` (contact, timing, penetration), `diag/tipdiag.py`, `diag/wrist_stats.py`, `ruler/measure_ours.py`.
- Reference to beat by eye: `titanic-60s-v7size-gpu3` (the user's best so far).

## What counts as ours
- All code in `hand-solver/` except what reads outside projects (`retarget_hthesia.py`'s export reader, `for_elise_*`,
  `retrieve.py`, `pm/`).
- The ruler numbers are measurements of FurElise recordings. They are used as constants (five numbers). If even that
  must go, they can be replaced by values from piano teaching texts or by the user's own taste, and the code does not
  change.
- The first test takes its notes (pitch, time, velocity) from `external/runs/titanic-60s-v7size.json`, which is the
  user's MIDI as that export wrote it. Hand and finger come from our `fingering.py`.

## Risks, stated plainly
- Hand-made choreography can look mechanical: every strike is the same shape. The later improvements under 4 are
  where naturalness will be won or lost, and only the eye check can judge it.
- Our fingering has not been compared with a pianist's on this song. Bad fingering makes bad hand positions.
- "As good as trained systems" is a goal, not a promise.

---

# Version 2 of the design (2026-11-17, evening): style from a profile

The user asked to look at four sources and find a new path that is ours. What each source is and what we may take:

| Source | What it is | Licence (checked 2026-11-17) | What we take |
|---|---|---|---|
| `V9011N/pygame-piano-animator` (Hand-thesia 2D) | Rule-based MIDI -> hand split, fingering, hand animation | none: all rights with the author | Ideas only, from its design notes. No code. |
| `mrbobbrick/3D-piano-animator` (Hand-thesia 3D) | Blender renderer on top of the 2D app; made the motion behind gpu3 | none | Ideas only. gpu3 is the eye reference and a measured profile. |
| `joonhyungbae/skypiano` (code) | The pipeline that built the SKY-Piano dataset (sync, fingering labels from mocap) | MIT | Nothing needed now. Its fingering labeller works on mocap, not on MIDI. |
| `SKY-Piano/SKY-Piano` (data) | 11 h, 19 pianists, optical mocap of hands at 120 Hz, MIDI, fingering | CC BY-NC-ND 4.0, access by request (name, affiliation, intended use; reviewed on Mondays) | Not downloaded. Only the user can apply. If granted it is the best ruler there is (measured, not estimated; scales and arpeggios by 19 people), under the same rule as FurElise: numbers only, never data in the project. |

## What Hand-thesia's notes teach (ideas, in our words)

Their history is the same road we are on: hands called "spiders" -> rounder hand; twitchy -> one smoothing window and eased
fingertips; notes missed -> let go early against every chord struck while a key is held. The ideas worth having:

1. A key is played along a range of its length, not at one point; a white key is struck further in while the hand is
   among the black keys, so the hand does not pump in and out. (Ours: `choose_spots`.)
2. Louder notes are struck from higher, and each note a little differently. (Ours: `LIFT_*`.)
3. A held key is let go when the next chord cannot be reached with it, and before the same finger's next note.
   (Ours: `early_release`.)
4. Idle fingers are alive: they dip a little with a pressing neighbour and drift slowly; the hand is never quite
   still. (Ours: `NEIGHBOUR` for sideways; dip and drift not written yet.)
5. Nothing moves faster than a person can: a strike is delayed or a key released rather than the hand teleporting.
   (Ours: wrist path by minimum jerk; no strike delay yet.)

## What is new in our method (not in any of the four)

1. **Whole-song optimisation on the GPU.** Hand-thesia solves one moment at a time and smooths afterwards. We write
   targets for the whole song, fit all frames together, then enforce contact and collisions for every frame of both
   hands at once on real skin geometry of the v7 hands. Their fix list is mostly about damage done by per-moment solving.
2. **Style from a measured profile.** `diag/style_profile.py` measures any motion on about thirty numbers (lift, fall time,
   fingertip angle, strike depth on white and black keys, wrist height and bounce, how much idle fingers move, hand
   width, joint angles, forearm tip and roll). The generator's constants are set so its profile matches a reference:
   gpu3 (the user's eye), pianists (FurElise ruler), later SKY-Piano if access is granted. The plan + fit step takes
   half a minute, so the constants can be tuned by a search instead of by hand (next step: `tune.py`, a black-box search
   over about ten constants against the profile).
3. **Variety on purpose.** The first profile showed the real fault of v1-v3: every strike had the same shape (lift
   8-11 mm, fingertip angle 40-52 deg) where gpu3 varies (9-30 mm, 39-76 deg). Three limits added to `gpu_refine` after
   gpu3 were squeezing everything into one shape; own_gen runs switch them off and set style in the choreography.

## Pipeline now

```
MIDI -> split + fingering -> early release -> strike spots along each key -> hand positions (with held fingers)
     -> wrist path (minimum jerk) -> keep the two hands apart -> fingertip choreography (lift by loudness, falling strike,
        neighbours follow) -> GPU fit with posture priors -> gpu_refine (contact, collisions, smoothness; style limits off)
     -> metrics + profile against the reference + the user's eye
```

---

# Version 3 (2026-11-20): our engine is the standard for every MIDI upload

The user chose (when asked) that every upload in KEYTYR uses our own engine, so the free app can ship. The old path seeded
from Hand-thesia's export stays local-only (`run-studio-rebake.py --engine handthesia`).

## Pipeline the app runs (`tasks/run-studio-rebake.py`, default `--engine own`)
```
MIDI -> own_gen.py --rig v8 --anatomical --hold-lock --calm-arm --natural-hand --articulate
          split + fingering (fingering.py), early release, strike spots, lazy hand positions, wrist path with arcs,
          fingertip choreography, GPU fit, gpu_refine (contacts, collisions, stillness while holding)
     -> tasks/travel-weight.py --no-release      finger calming (approach, release, free) + per-finger collision guard
     -> tasks/refine-natural-contacts.py         gross-miss repair, press depth, held-wrist sway
```

## What changed for "natural, smooth, weighted, no shake while holding"
Measured with `ruler/leaps.py` (pianists from FurElise, numbers only) and `tasks/standard-bench.py` (8 song windows).
1. **Travel planned up front** (`own_gen.early_release`, `plan_wrist`): under the sustain pedal a key is let go early
   enough for a pianist-like trip (`pianist_travel_s`: 0.61 s for 89 mm), for moves from 30 mm; a key let go well before
   the next strike pins the hand there, so the trip after it is its own interval.
2. **Arcs at pianist height**: 10 mm per 100 mm, +15 per 100 beyond 150 mm, at most 50 mm, added after the resting-height
   clip (which had flattened leaps to at most 9 mm).
3. **Hands kept apart in the split** (`fingering._settle_split`): a note is not given to a hand when the other hand plays
   within 3 semitones of it on the inner side at the same moment and could take it.
4. **Stillness while holding** (`gpu_refine` term `grip_calm`, own engine only): on frames where the hand holds keys and
   is not striking or letting go, the arm and wrist (values 0-7) are kept from accelerating; the solver keeps the held
   pads pinned at the same time, so the held fingers do not need to wobble.
5. **Calm fingers** (`travel_shape.calm_free_fingers`): >4 Hz part removed from each finger while free and while it swings
   onto its key (easing to zero at the press, so it lands where the solver put it) and back in across the release; then
   `guard_collisions` puts back only the finger (or the arm) whose edit made a key or the other hand collide deeper.
6. Tried and set aside: editing finished takes for travel (only 7% of moves happen with all fingers up), pedal early
   release on a finished take (fingers then cut through keys), and re-aiming held fingers after smoothing the arm
   (`hold_calm.py`, optional `--hold-calm`: it added finger jitter).
