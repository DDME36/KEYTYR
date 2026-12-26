# Priority 6: Learned Motion Prior Plan (Commercial-Clean)

> Status: Design only — no model training has been started and no outside motion dataset is read or bundled in the main pipeline.

## Constraints
- **Commercial-clean requirement**: do not use CC BY-NC datasets (e.g., FürElise) or unverified scraped video datasets in the main pipeline or training weights.
- **No contact regression**: any learned prior sits **before** or **inside** the Stage 1/2 loss (`own_gen.py` → `gpu_refine.py`), never replacing the deterministic contact, collision, or `forearm_pass` solvers.
- **Default safety**: `DEFAULT_ENGINE='v2'` and any future learned-prior switch remains opt-in (`'0'`) until validated on held-out songs and blind 3-angle human review.

## Recommended Clean Data Strategy
1. Record a small, consented, single-owner or licensed studio set of **real pianist hand+arm motion** (overhead + side cameras or glove/optical mocap synced to MIDI key events) covering the same technique categories as `tasks/scoreboard_clips.json`: slow legato, scales with thumb-under, arpeggios, octaves, repeated notes, chords, and large leaps.
2. Include **shoulder and elbow markers** (or synchronized side/front RGB-D) so the prior trains the full kinematic chain (`torso → shoulder → elbow → forearm → wrist → fingers`), matching `arm_planner.py`.

## Proposed Hybrid Architecture
1. **Inputs (music-derived only)**: note onset/offset/pitch/velocity, hand & finger assignment, sustain pedal (CC64), inter-note gaps, chord span, and phrase position over a sliding `±1.5 s` window.
2. **Stage A — Low-DOF Full-Arm Synergy Prior (lightweight first step)**:
   - PCA / VAE finger-and-wrist synergies (e.g., 8–12 components per hand) + smooth temporal residual CNN predicting `Δ(torso_shift, elbow_pull, arm_yaw, arm_pitch, arm_roll, wrist_flex, wrist_dev, f1..f5 rest/prep curls)`.
   - Plugs directly into `own_gen.py` as the Stage-1 initialization (`home_frame`) and a soft `prior` regularizer in `gpu_refine.py` — **not** hard targets.
3. **Stage B — Contact & Collision Solve (unchanged deterministic core)**:
   - `gpu_refine.py` enforces contact, slip, own-key compression, finger-finger separation, and black-key clearance, followed by `travel_shape`, `forearm_pass`, and `slot_plan`.

## Acceptance Gate Before Merging
- Measured on untouched `external/corpus/heldout/` with 120 Hz mesh audit: no increase in `missT`, `missG`, `px>3`, or `meshCol`.
- Blind 3-angle A/B judging (`TOP | SIDE | LOW FRONT`, `1×`, `0.5×`, `0.25×`) against `comb` / `arm_planner`.
- Latency within the current bake budget (`≤ 45 s` per 10 s clip on RTX 2070 SUPER).
