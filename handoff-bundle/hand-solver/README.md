# hand-solver: Blender v7 hands playing MIDI fixtures

Latest continuation: [CODEX-CONTINUATION.md](CODEX-CONTINUATION.md), [experiment ledger](EXPERIMENTS-2026-11-11.md). Six selected QP/travel/window variants pass all existing checks with lower acceleration/jerk; their individual sources and physical schedule changes are recorded in `out-trajectory-qp-preview/PREVIEW-MANIFEST.json`. The fresh-baseline full-corpus run is still in progress in `out-trajectory-qp-v6-all/`; its comparison explicitly marks partial coverage. Earlier guarded replay passed six of fourteen but worsened temporal roughness. Production out/ remains unchanged. Review the ledger before repeating earlier trials.

Current code and calibration use `blender-hands-v7`. See `CODEX-CONTINUATION.md` for the 10 November takeover, the completed 60 Hz experiment, and isolated replay checks. Historical result tables below are not the latest `out/summary.json`.

Solver, fixtures, traces and calibration overlay for the hand system (Claude-owned per
`tasks/CLAUDE-WORK-OWNERSHIP.md`). Inputs: `hand-workshop/blender-v3/hands-v3.glb` + `hands-v3.rig.json`
(revision `blender-hands-v3`) and `hand-workshop/keyboard-layout-v2.json` (`workshop-keyboard-v2`).
v2 / v1 files remain for comparison; earlier v2 findings are kept below where they explain a change.
No source asset, audio or UI file was changed. CPU only: NumPy 2.5.4 / SciPy 1.18.1 in `.venv-model`.

**Status: prototype. Not a passing solver yet.** See results and open issues below.

## Run

```powershell
# calibration overlay (rebuilds automatically when GLB/rig/keyboard hashes or bounds change)
.venv-model/Scripts/python.exe handoff-bundle/hand-solver/calibrate.py
# Blender vs GLB check (writes out/blender-rest.json, then rerun calibrate.py)
& 'C:/Program Files/Blender Foundation/Blender 5.2/blender.exe' --background handoff-bundle/hand-workshop/blender-v3/piano-hands-v3.blend --python-exit-code 1 --python handoff-bundle/hand-solver/blender_dump.py
# fingering self-check
.venv-model/Scripts/python.exe handoff-bundle/hand-solver/fingering.py
# all fixtures (about 60 min) or named ones; --no-mesh skips the skinned-mesh check
.venv-model/Scripts/python.exe handoff-bundle/hand-solver/run.py
.venv-model/Scripts/python.exe handoff-bundle/hand-solver/run.py jump chord-white
# robustness: same fixture from perturbed start poses (0.2 mm / 0.2 deg), results in out/stability.json
.venv-model/Scripts/python.exe handoff-bundle/hand-solver/stability.py octave chord-white --seeds 0 1 2 3
```

Viewer (needs the local server, `file://` cannot fetch): http://127.0.0.1:8000/handoff-bundle/hand-solver/viewer.html

## Files

| file | role |
|---|---|
| `rig.py` | GLB reader, 29-DOF hand model (incl. thumb `f1_roll` from manifest `cmcRoll`), batched FK. Rotations = rest x flex x abd x roll. |
| `keyboard.py` | keyboard descriptor: hinge frames, contactRegions (nearest of up to two), box / boxUnion / taperedBox signed distance |
| `calibrate.py` | calibration overlay from the skin (writes `calibration-overlay.json`) |
| `fingering.py` | planFingering: validation, hand split, beam-search fingering (costs ported from piano-hands/fingering.js) |
| `solver.py` | schedule, keyframe IK, joint trajectory smoothing |
| `motion.py` | solveMotion, bake, sampleMotion (stateless), motion JSON contract |
| `metrics.py` | dense checks: contact, note-on timing, limits, proxy + skinned-mesh penetration, slip, smoothness |
| `fixtures.py`, `run.py` | 14 fixtures with stable note IDs (chord-shapes carries expected fingers); runner writes `out/<name>.motion.json`, `.report.json`, `summary.json` |
| `stability.py` | reruns fixtures from perturbed start poses and reports the spread |
| `trial_keyboard.py` | solver-only trial layout with black keys at standard offsets (`HAND_SOLVER_LAYOUT`, outputs to `out-trial/`, viewer `?trial`) |
| `viewer.html` | loads GLB + keyboard + baked motion, samples by time, moves keys |

## Calibration findings (calibration-overlay.json)

- v3 and v2 (same values): Blender .blend vs GLB, frame 1: joint heads within 0.00006 mm, orientations within 0.03 deg (exporter re-axes bones by a constant -90 deg about X). The .blend armatures already sit at handSceneTranslationM (0, 0.052, 0.060).
- GLB bind pose equals the rest node pose (max 3e-7). L/R rest skeletons mirror exactly across X.
- Manifest `padOffsetDistalLocal` sits 6-13 mm from the skin pad and 1-2 mm outside the skin. The solver instead uses the tip skin itself: vertices with distal-bone weight >= 0.95 (so skinning is exact there), last 14 mm of the finger; contact = lowest of those points along the key normal.
- Capsule radii fitted as the 90th percentile vertex distance per bone: e.g. thumb proximal 15.6 mm, index 9.7/9.1/7.4 mm (manifest: 9/7.5/6). Palm 20.1 mm.
- v2 nails sat on the pad side of the fingers (index nail at local z -6.5 mm, the downward side at rest); v3 fixes this (nails face up). The mesh audit now includes the nail surfaces.
- Bounds: thumb roll from manifest `cmcRoll` (+-35 deg); finger flex from the manifest (design values). Abduction widened to +-25 deg (thumb +-40) because +-15/+-30 could not reach C4-E4-G4-C5 with 1-2-3-5. **Still estimates; need anatomical review.**

## Method

1. Fingering: beam search over onset groups; state carries held notes, user locks are kept, more than 5 notes in a hand or locked-finger conflicts are reported (never dropped).
2. Schedule: note-on = key fully down. Press ramp 30-70 ms before on (velocity), release 40 ms after off. Repeated keys shrink both ramps so the key rises between strikes. Pedal never moves note-off; `soundEnd` is reported separately.
3. Keyframes at phase boundaries and lift/approach points; least_squares (trf, bounds, sparse Jacobian, tol 1e-5) over 29 DOFs per hand. Keyframes with a finger on a key are solved from two starts (warm, neutral hand) and the lower total cost in a shared context wins. A finger moving to a different key leaves at note-off (>= 50 ms of free travel). White keys prefer their front region; the rear notch between black keys costs a little more. Residuals: tip contact on the moving key surface, held skin point locked at touch (0.5 mm), thumb contacts with its radial half, proxy collision with nearby keys/case, finger-finger, free fingers above the key-top plane, approach pull ramping in, hand arc during jumps, natural pose/abduction terms.
4. Joint trajectory solve over all knots (phase times + 30 Hz) with integrated squared acceleration, then a 1/240 s dense check adds knots where the curve between knots collides (2 rounds).
5. Bake at 1/120 s. The page interpolates frames (nlerp); seek gives the same pose as continuous play.
6. Hands are solved in two processes; time is never split across processes.

Motion JSON: `hands.<L|R>.bones` (17 names), `forearmTranslationM` (inside the rig root), `localRotations` (full local quaternions [x,y,z,w]), `rootTranslationM` (apply once to both rig roots), `keys.anglesRad` (hinge about key-local +X at motion.pivotLocalM), `assignments`, `contacts` (approach/press/hold/release per note), `soundEnd`, `diagnostics`, `metadata` (rig/keyboard revision, source hashes, solver version).

## Results (latest full run, v7 hands + keyboard v2, best of 3 start seeds)

Thresholds were set before the fixtures ran: contact 1 mm, note-on 8.4 ms (one 120 Hz frame), proxy 0.5 mm, mesh collision 1 mm (skin incl. integrated nails, corrective morphs applied), pad compression 2 mm, hold slip 1 mm. Each fixture is solved from 3 start seeds (`HAND_SOLVER_SEEDS`, default 0,1,2) and the run with the lowest score (sum of normalised threshold excesses, `run.py score()`) is kept. 1649 s wall with 6 parallel workers; deterministic (rerun reproduced every number, total score 27.11).

| fixture | notes | best seed score | contact max mm | note-on max ms | proxy pen mm | mesh collision mm | pad compression mm | hold slip mm | unreachable | failed |
|---|---|---|---|---|---|---|---|---|---|---|
| white-single | 1 | 0.11 | 0.11 | 3.8 | 0.00 | 0.00 | 0.95 | 0.35 | - | pass |
| black-single | 1 | 0.04 | 0.04 | 6.4 | 0.00 | 0.00 | 0.93 | 0.50 | - | pass |
| repeated | 4 | 0.26 | 0.23 | 3.8 | 0.67 | 0.66 | 0.98 | 0.36 | - | proxyCollision |
| chord-white | 4 | 2.31 | 0.59 | 18.6 | 1.40 | 0.59 | 1.23 | 1.33 | - | timing, holdSlip, proxyCollision |
| chord-mixed | 6 | 0.63 | 0.63 | 5.3 | 0.44 | 0.48 | 0.97 | 0.71 | - | timing |
| scale-thumb-under | 15 | 1.09 | 0.78 | 6.4 | 0.79 | 0.84 | 1.22 | 1.26 | - | holdSlip, proxyCollision |
| octave | 6 | 3.33 | 1.10 | 10.0 | 2.29 | 1.41 | 1.77 | 2.27 | - | contact, timing, holdSlip, proxyCollision, meshCollision |
| jump | 2 | 0.18 | 0.18 | 3.2 | 0.00 | 0.00 | 1.83 | 0.87 | - | pass |
| long-over-short | 6 | 0.64 | 0.49 | 5.8 | 1.23 | 0.00 | 1.55 | 1.01 | - | holdSlip, proxyCollision |
| unreachable | 2 | 1.56 | 32.02 | - | 2.80 | 1.10 | 0.00 | 0.00 | ur-00, ur-01 | timing, proxyCollision, meshCollision |
| locked-finger | 5 | 11.52 | 3.68 | 6.9 | 2.89 | 2.56 | 0.97 | 10.13 | lf-01 | contact, holdSlip, proxyCollision, meshCollision |
| left-hand | 8 | 0.89 | 0.66 | 4.8 | 0.18 | 0.00 | 1.17 | 1.23 | - | holdSlip |
| two-hands-pedal | 5 | 0.64 | 0.26 | 6.4 | 0.00 | 0.00 | 1.05 | 1.38 | - | holdSlip |
| chord-shapes | 25 | 3.90 | 2.44 | 5.8 | 3.81 | 2.98 | 1.38 | 1.58 | ch-63 | contact, timing, holdSlip, proxyCollision, meshCollision |

Pass every check: white-single, black-single, jump. Skin collision <= 1 mm in 11 of 14 (octave 1.41, chord-shapes 2.98; locked-finger and unreachable are infeasible by design and reported). Remaining failures are mostly hold slip of 1.0-1.4 mm and note-on timing on chords.

What changed to get here (each measured; see git-less history in this README's open issues):
- relaxed thumb pose from viewer renders; solver overrides: thumb CMC extension -30 (manifest -8), little-finger abduction +-35, forearm roll +-45;
- contact and collision weights 10; finger proxy radii at ~p70 of the skin distance (p90 capsules pushed fingers off chord keys while the skin cleared);
- key-centre preference across the key (pads no longer land at a black key's edge and roll off);
- collision-only dense knots, each solved before the joint solve; hold-slip correction on baked frames (wrist shift + one damped step per held finger);
- best-of-3 start seeds per fixture; residual 1.8x faster; fixtures in parallel processes.

Tried and reverted (made the full-run score worse): hard per-finger contact inside the optimizer (octave 6 mm, 3-5x slower); slip-triggered dense knots (485 knots, joint solve stalled); re-anchoring on the final curve (chord-mixed 20 mm); a 10 ms slip-correction ramp; two slip-correction steps (no change); wider finger abduction +-30/+-40 (score 27.1 -> 30.9); solving every grid knot before the joint solve (worse and slower); thinner proxy clearance 0.5 mm; contact weight alone at 10.

Stability (stability.py, 4 start seeds): octave contact 0.28-0.41 mm, proxy 0.23-0.71 mm (was 1.5-3.5 / 4.7-7.3 mm before dual-start + early release); chord-white contact 0.70-0.84 mm (was 1.0-3.2 mm).

What holds: no joint-limit violations, no finger-finger or hand-hand overlap, no case contact, skinned-mesh (incl. nails) collision <= 1 mm in 13 of 14 fixtures (locked-finger 1.05 mm), unreachable notes reported not stretched, locks kept, seek deterministic, black-key chords reach their keys on keyboard v2.

## Open issues

- **Plateau.** About ten single-parameter changes in a row each fixed some fixtures and broke others. The current pipeline (sequential keyframe least-squares -> joint smoothing with weighted penalties -> bake-time slip correction) is sensitive to start poses and weight balance. Getting chord-white, octave and chord-shapes to pass needs a structural change, not more tuning. Candidates, in order: (1) analytic Jacobian so the joint solve can afford tight convergence and more knots; (2) prioritised IK (contact as an equality constraint solved in the null space of naturalness, e.g. a small QP per frame) instead of weights; (3) a learned or data-driven pose prior for the hand shape, with this optimizer kept for contact.
- Hold slip 1.0-1.4 mm on most multi-note fixtures; note-on timing on chords (fingers reach the key bottom late).
- Speed: 50-600 s per short fixture per seed; whole songs need the analytic Jacobian / windowing first.
- Hand rushes into the first chord (wrist up to 256 m/s^2); see REALISM-CHECKLIST.md item 19.
- Arm/elbow/seat model not implemented (checklist item 14); hands are seated at C3/C5.
- For Codex: thumb CMC lower flex limit -8 in the v7 manifest is too tight (solver uses -30, renders still human).
- Tapered black-key distance is approximate outside the slanted face (< 0.3 mm here). Not connected to character-piano yet.
