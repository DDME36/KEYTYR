# Piano hand realism checklist

Things a real pianist's hands do, what we got wrong, and how each is checked. Neither the numbers nor a single
screenshot caught most of these; the user spotted them by eye. Review this list against the viewer
(slow playback, top + side + close views) before calling any revision natural.

Owner: S = solver (hand-solver/), M = model/rig (Codex), K = keyboard data (Codex), R = renderer (Codex).

## Found so far

| # | Real hands | What we had | Owner | Status | How checked |
|---|---|---|---|---|---|
| 1 | Finger pad stays on the spot it touched while a key is held | hand slid while holding; then the calm pass slid pads 3+ mm along the key surface just before the press (27/107 Big Ass notes) | S | landing fixed 2026-11-21 (calm off from the touch, `LAND_EASE_S`); held drift still >3 mm on 0-6 notes per window | `slip_trace.py` (held drift, on-surface swipe) |
| 2 | Fingers stay apart, middle does not squeeze the index | fingers crossed / squeezed | S | fixed | finger-finger proxy = 0 |
| 3 | Middle and ring do not splay sideways | splayed (weak abduction pull) | S | fixed | viewer top view |
| 4 | Block chords use chord shapes (1-3-5, 1-2-5, 1-2-3-5); thumb may sit on black keys | melodic rules gave 1-2-3, 2-3-4 | S | fixed | `chord-shapes` 25/25 |
| 5 | A finger fits between two black keys | 10 mm gap, fingertips 11-16 mm | K | fixed in keyboard v2 (14.9/18.7 mm) | chord-mixed contact |
| 6 | Thumb plays on its side, nearly straight | thumb hooked down onto its tip | S+M | improved | thumb IP angle in report, viewer |
| 7 | Nails on the back of the finger | nails on the pad side (v2) | M | fixed v3+ | nail direction check in calibrate |
| 8 | Thumb is rotated ~90 deg from the fingers; flexing folds it toward the little finger | thumb was a flat sixth finger, flexed downward | M | fixed v7 | `verify-thumb-v7.py`, flex direction test |
| 9 | Relaxed thumb rests beside the hand, forward along the keys, visible from above | straight and stiff; then tucked under the index | S | fixed (pose D: CMC -8, MCP/IP 5/5, abd 5, roll 10) | viewer top + side |
| 10 | Released finger lifts at note-off before moving to another key | dragged through a black key (13 ms gap) | S | fixed | octave proxy pen |
| 11 | Hand lifts in an arc for jumps | swept low, warped 126 mm in one frame | S | fixed | jump proxy pen |
| 12 | Free thumb stays above the key plane | hung below the keys toward the player | S | fixed | case penetration |
| 13 | Fingertip skin does not sink into the key | 2-4 mm (finger ran ahead of the key on its smoothstep) | S | fixed (< 2 mm) | mesh pad compression |
| 14 | Pianist sits centred near middle C; elbows beside the body, below the shoulders; forearm points from elbow to keys | no shoulder/elbow: forearm swings freely about the wrist ("arm drags"); forearm climbed 27 deg up to the keys, elbow 64 mm below them ("piano looks too high") | S | improved 2026-11-21: 6-8 deg (arm2: `ARM_PITCH_DEG` -13, `WRIST_FLEX_DEG` -14), wrist +8 mm; target ~6 | forearm tilt from FK (`forearm_angle.py`), viewer side view |
| 15 | Knuckles, joint creases, nail fold | flat joints, plate nails | M | improving (v4-v7 correctives) | viewer close-ups |
| 16 | Skin looks soft (subsurface light) | web render is flat/hard | R | open: choose final renderer first | compare web vs Cycles frame |
| 17 | Thumb-index web is a deep thin fold | thick, stretched like a webbed foot when the thumb opens | M | open | viewer thumb-side view |
| 18 | Back of hand shows tendons, varied skin tone | very smooth, uniform | M | open | viewer top close |

| 19 | Hand travels to the first chord early and smoothly | waits at home, then rushes in (wrist 2.5 m/s, 256 m/s^2 just before the first chord in chord-white) | S | open | `smoothness.wristAccMS2` in reports |
| 20 | A free hand waits near its next notes during a long gap | My Heart 283-290 s: left wrist ran 28 cm past its next notes, off the low end of the keyboard (x -0.63 m, 97 frames), then came back; already in the take before the rest pose (-0.666 m). Only case in the 7 library songs (others < 3 cm) | S | fixed 2026-11-26: rest_pose.keep_in_span (wrist stays within the gap's end positions + 3 cm); My Heart 0 frames off the keys, note metrics identical | gap-detour scan: wrist x beyond the span of its positions at the gap's two ends; studio grand view |
| 21 | Light from a pressed key only tints the skin | the key glow under the hand (`handUnderGlow`, 13 x depth, full within 2.6 cm) burns the thumb-index web white when the thumb's key is down; with the glow off the skin is natural | R | fixed 2026-11-26: stage-engine SKIN_GLOW 0.3 (keys keep the full glow) | studio side view, glow on vs off at BigAss 61.2 s |

## Not checked yet (likely to be wrong next)

- Wrist height and flatness while playing: wrist neither collapsed below the keys nor arched high. (2026-11-21 side view: arch looks right after the forearm change.)
- Per-finger curvature: little finger often collapses at DIP (hyperextension); pianists keep it curved. (Checked 2026-11-21, full Boyd v7: no DIP below -2 deg on any pressing finger; DIP at least 6 deg.)
- Finger fan: the fingers sit nearly parallel (f2..f5 abduction fan ~3.5 deg right, ~7 left, brief convergence 4-6 deg); a relaxed hand fans a little more. Widening rest abduction is queued as an experiment.
- Idle fingers: hover a few mm over their keys, not lifted high or lying on neighbouring keys.
- Finger coupling: ring finger moves partly with the middle finger; fully independent motion looks robotic.
- Anticipation: hand shape forms before the chord lands; thumb starts moving under before it is needed.
- Legato: next finger presses before the previous releases on slurred passages.
- Dynamics: loud notes come from higher lift and arm weight, soft notes from close to the key.
- Torso lean and upper-arm abduction for notes far from the seat.
- Crossing hands and hands sharing the middle register.
- Timing look: fingers should not all move with the same curve shape (identical easing reads as mechanical).

## How to review a revision

1. Run `run.py` (or the affected fixtures) and open `viewer.html`.
2. For each fixture: 0.25x and 0.1x playback; top, side, close views; scrub through every note-on.
3. Use `window.handSolverViewer.setPose(...)` / `view(...)` to compare candidate rest or natural poses side by side.
4. Add anything new to the table above with owner and the check that would have caught it.
