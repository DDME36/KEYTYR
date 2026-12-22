# KEYTYR V6 — Unified Biomechanical Hand-Motion Engine Design

- **Date:** 2026-12-20
- **Branch:** `exp/hand-animation-v4.1` (experimental opt-in `--engine v6`; `DEFAULT_ENGINE` remains `'v2'`)
- **Status:** Approved with Orchestrator Amendments (`external/runs/v6-review/V6-BUILDER-TH.md` supersedes any conflicting lines below; see Section 9)
- **Primary Reference Audit:** `studio-river-flows-in-you-v51.motion.json` (`1,095` notes, `12,791` frames, `03:33.2`), plus multi-song benchmark suite (Titanic, Fujii, Schubert, Liszt, Conan, Mozart, Only Monday)

---

## 1. Intent & Why

### Problem Statement
Despite five iterative generations (`classic` → `v2` → `v3` → `v4` → `v4.1` → `v5`), watching full real piano songs at **`1×` normal speed** in KEYTYR Studio (Natural 7) still exposes glaring robotic artifacts:

1. **Rapid 6.5 Hz hand tremor / release slingshot** (e.g., *River Flows in You* `01:13.7`, `v_x: +157 → -49 → +130 mm/s`, `v_z: +270 → -34 → +56 mm/s`, and `189` LH / `147` RH wrist whiplash events across the song).
2. **Fingers whipping in a U-turn around black-key front noses** (e.g., `00:42.2`, right index `f2` curled to `MCP 52°`, `f2_abd: +4.3° → +22.9°`, `DIP2 X: 35 → 38 → 58 mm` in 33 ms; `67` LH / `104` RH abduction whip events whole-song).
3. **Unmusical fingering triggering extreme kinematics** (`61` single-note LH thumbs on black keys, `G#5(1)→E5(1)→B4(1)→G#4(1)` 4-thumb descending run forcing a `-35 mm` Z plunge, and `A5(1)→G#5(5, BK)` at `02:52.2` forcing a `-689 mm/s` teleport).
4. **Late-stage collision regression & reversion seams**: Stage 2a (`travel_shape`) blindly overwrites `7,808` wrist and `25,582` finger frames → Stage 2b (`guard_collisions`) reverts `1,077` frames and blends `1,826` frames → Stage 3a (`press_depth`) allows `+3.5 mm` neighbor penetration on a single-frame check, **more than doubling `>2 mm` penetrations from `207 → 480` frames (+132%)**.

### Verified Root Causes (Measured on Codebase)
1. **Unreachable Asymmetric Reach Lie (`natural_plan.py:40-52`):** V5 assumed symmetric `COMFORT_DEPTH_M = (18–25 mm deeper, 20–25 mm shallower)`. Actual v8 FK sweeps (wrist fixed, 5–95% comfort) show human fingers can curl shallower (`+9.9..+23.9 mm`), **but can only extend `-3.0..-4.6 mm` deeper (`-Z`)**! On `G#4(1, BK)` at `01:13.5`, `v5_tw` sat `15.6 mm` right and `13.8 mm` shallower than physically reachable; releasing `G#4` fired the wrist back at `+316 mm/s`.
2. **Missing Hold-End Knots & Zero-Velocity Stop-Start (`natural_plan.py:839-890`):** V5 placed knots only at `t_on` (never `t_off`) and interpolated with `10u³ - 15u⁴ + 6u⁵` (`v = 0` at every single strike). In *River Flows in You*, **`280 / 668` RH groups (42%)** drifted `>10 mm` (up to `109.0 mm`) *during* active holds, creating spring-loaded snaps on release and choppy stop-start runs.
3. **Collision-Blind Stage 1a → Local-Minimum Stage 1b (`own_gen.py:1235-1533`):** `choreograph()` and `_fit_chunk()` ignore black keys completely. At `00:42.2`, Stage 1a initialized `f2` inside `G#4`'s left wall (`X = 44.8, Y = 14.1 mm`); `gpu_refine` (`W_keys = 50`) ejected `f2` into the left slot (`G4`), trapping Adam on the wrong side of `G#4`. Confirmed empirically: local anti-whip penalties alone failed to escape the `W = 50` barrier.
4. **5-Generation Stacked Loss Soup (`motion_profile.py:99-184`, `gpu_refine.py:2180-2663`):** Enabling `v5` simultaneously activates `BIOMECH`, `V2`, `V3`, `V4`, `V4.1`, and `V5` (25+ competing terms pulling the same wrist and finger DOFs, including V4 dramatic circles/rebounds fighting V5 calm compact planning + `air_leap` quintic overwrites at `gpu_refine.py:1439`).
5. **Post-Pass Overwrite & Unchecked `press_depth` (`travel_shape.py:245-305`, `refine-natural-contacts.py:294-307`):** `travel_shape` doesn't clamp X-axis `a0_ax`, overwrites Stage 1b without collision checks, triggers 1,077-frame `guard_collisions` reverts, and `press_depth` (`ext_limit = max(ext_limit, 0.0035)`) breaks collisions after `guard_collisions` finishes.

---

## 2. Goals, Non-Goals, Anti-Goals & Constraints

### Goals
- **Human-like 1× realism on arbitrary 2-hand piano MIDI:** Smooth, calm, effortless hand flow (**Calm Core + Musical Scaling** — builder/designer call approved by user) where fingers stay close to the keys on normal/fast passages and open into wrist breath, weight transfer, and supple phrasing strictly on musical phrase breaks, leaps, and accented chords.
- **Zero systemic conflicts:** Single owner per degree of freedom; every stage respects earlier invariants and never breaks collisions or introduces blend seams.
- **Anatomical honesty & organic contact:** Respect real v8 bone reach, anti-scissor 3D ordering, octave canopy lock, tendon coupling, multi-archetype contextual rests (`REST_V5`), and real pianist **soft skin-graze tolerance** (accepting light `0.0–0.8 mm` idle brushing against black-key crowns/flanks so fingers stay relaxed rather than panic-whipping, while strictly blocking solid clipping `>1.5 mm` and wrong-key contact).
- **Measurable elimination of all 4 user-reported failure classes:**
  - `00:42.2`: `f2` stays on `A4` side or steps cleanly over `G#4` (no U-turn whip, `MCP < 38°`, `|Δabd| < 2.2°/fr`).
  - `01:13.7`: smooth exit after `G#4` (no `1-1-1-1` thumb-on-BK plunge, no 6.5 Hz velocity reversal).
  - `02:45.4`: zero index-middle scissor crossing preserved.
  - `02:52.2`: natural descending fingering (`A5(1)→G#5(2/3)`, never `G#5(5)`), no `-689 mm/s` teleport.
  - Whole-song *River Flows in You*: wrist whiplash events cut by **≥ 70%**, finger abduction whips cut by **≥ 75%**, post-polish `framesOver2Mm` stays `≤ after_gpu_refine + 5%` (never doubling!).

### Non-Goals
- No neural network / AI model training.
- No Natural 7 mesh deformation, finger shrinking, or keyboard geometry modification.
- No MIDI sound/timing alteration (audio `soundStart`/`soundEnd` and note-on timestamps remain exact).
- No change to `DEFAULT_ENGINE` (`'v2'` stays default until user reviews V6 visually in Studio at `1×`).
- No Blender Cycles cinematic renderer changes.
- No modifications to `classic`, `v2`, `v3`, `v4`, `v4.1`, or `v5` behavior (kept frozen for A/B baselines and rollback).

### Anti-Goals (Instant Failure Even If Numbers Pass)
- Visible wrist tremor or micro-shaking at `1×` speed.
- Finger U-turn whipping around black keys or scissoring across neighbors.
- Inner fingers (`2–4`) drooping into keys during wide octaves.
- Robotic identical pullback on every mid-song pause.
- "Technically accurate but looks rigid/identical to V2 at `1×`."

### Hard Technical Constraints
- GPU CUDA Graph capture MUST stay active (no per-iteration CPU↔GPU copies, no Python list indexing inside `_run_step`, full 3:30 bake target **≤ 5 minutes** on current RTX GPU — ideally **faster** than V5.1's `5m24s` because V6 computes 10 lean loss terms instead of 25+!).
- All existing test suites (`test_engine_classic.py`, `test_engine_v2.py`, `test_engine_v3.py`, `test_engine_v4.py`, `test_engine_v41.py`, `test_engine_v5.py`, `test_slot_plan.py`, `test_own_gen_travel.py`, `test_restrike_engines.py`) MUST continue passing 100%.
- Working-tree cleanup: revert **only the 6 specific ineffective local anti-whip hunks** currently uncommitted in `gpu_refine.py` (exact line map in Section 5.6; **NEVER `git checkout` the file** since V5 & V5.1 are also uncommitted on top of `HEAD bb58806`), preserving verified V5.1 `ANTI_SCISSOR_V5`, `OCTAVE_LOCK_V5`, `SOFT_BK_GRAZE_V5`, `REST_V5`, and `slot_plan.py` anatomical clipping.

---

## 3. Approaches Considered (and Chosen Architecture)

### Top-Level Approaches
1. **Approach A — V5.2 Targeted Stabilization:** Patch the 6 bugs in place on top of V5. Fastest, lowest initial diff, *but* keeps 25+ competing V2/V3/V4/V4.1/V5 loss terms and the Stage-2 overwrite/revert war.
2. **Approach B — V6 Unified Biomechanical Pipeline (CHOSEN by user):** Clean opt-in `--engine v6` profile decoupling from legacy V2–V4 loss soup, giving each DOF a single owner across a collision-aware, FK-calibrated 3-stage pipeline. Reuses proven GPU FK/SDF, CUDA graph loop, `rest_pose` V5, and `forearm_pass`.
3. **Approach C — Full Rigid-Body Torque Physics Simulator (Rejected):** Unstable on fast 16th-note runs, high calibration risk, discards proven 99.9% GPU SDF contact accuracy.

### Structural Shapes Evaluated for Approach B (Design-Twice)
- **Shape 1 (Rejected): Inline `if PLAY_V6:` branches inside `gpu_refine.py` (3,037 lines) and `own_gen.py` (2,025 lines).**
  - Fails gstack's **Split Ownership**, **Two Ways To Do One Task**, and **Hand-Synced List** red flags; makes `gpu_refine.py` even harder to maintain or reason about.
- **Shape 2 (CHOSEN): Two Deep V6 Domain Modules (`v6_planner.py` + `v6_losses.py`) + Shared Anatomical Constants (`hand_anatomy.py`) + Surgical V6 Hooks.**
  - **Interface Depth Argument:** Hides all V6 musical analysis, FK reach calibration, hold-pinned wrist splines, 3D black-key routing, and 10-term loss physics behind **two single-function entrypoints** (`plan_v6(...)` and `compute_v6_losses(...)`), while reusing `gpu_refine`'s CUDA Graph engine and leaving `classic`..`v5` frozen!

#### 8-Red-Flag Screening of Shape 2
| Red Flag | Status in V5 | Fix in V6 Shape 2 |
|---|---|---|
| 1. Shallow module | `natural_plan.py` leaks 20+ dict keys directly into `own_gen` & `gpu_refine` | `V6Plan` typed dataclass with fixed contract & `.slice(a, b)` method |
| 2. Information leakage | `gpu_refine` re-derives phrasing & slot geometry already computed earlier | `V6Plan` passes precomputed key-local corridors, phrase energies & masks |
| 3. Temporal decomposition | Stage 1a blind → Stage 1b trapped → Stage 2a blind → Stage 2b reverts | Stage 1a is collision- & FK-aware; Stage 2b blind overwrite removed in V6 |
| 4. Pass-through method | `_slice_v5` duplicated in `own_gen.py` & `gpu_refine.py` | Single `V6Plan.slice(a, b)` method |
| 5. Split ownership | 5 stages mutate wrist XYZ & finger curl | One owner per stage (see Ownership Table below) |
| 6. Two ways to do one task | 4 phrase analyzers; GPU smoothing + `travel_shape` smoothing | 1 phrase analyzer in `v6_planner`; 1 C² smoothness kernel in `v6_losses` |
| 7. Importable internals | Helpers imported cross-module ad hoc | Explicit `__all__` in `hand_anatomy.py`, `v6_planner.py`, `v6_losses.py` |
| 8. Hand-synced list | `PLAY_ABD_DEG` / `REST_ABD_DEG` / `ANAT_ABD` copied across 3 files | Single source in `hand_anatomy.py` imported by V6 planner, losses & `slot_plan` |

---

## 4. V6 System Architecture & Single-Owner Data Flow

```
MIDI / Notes Source
       │
       ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ STAGE 0 — Musical Fingering & Note Plan (fingering.py [FINGERING_V6])   │
│  Owner of: hand split, finger 1..5 assignments, physical early_release  │
│  V6 rules:                                                              │
│   • Single-note thumb-on-BK penalty 2.8 → 7.5 (chords remain 0.3)       │
│   • Same-finger hop penalty stays ≥4.5 up to 0.85s when other f fits    │
│   • Forbid inverted 5-below-1 single-note transitions (+22.0, <0.55s)   │
└────────────────────────────────────┬────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ STAGE 1 — Unified Biomechanical Pre-IK Plan (v6_planner.plan_v6)        │
│  Owner of: musical phrasing, FK reach boxes, hold-pinned wrist spline,  │
│            homotopy-safe 3D fingertip routes, contextual finger targets │
│                                                                         │
│  1.1 calibrate_fk_reach(hs, home)                                       │
│      Sweeps real rig FK (both L & R) → exact asymmetric reach envelope: │
│      e.g. v8 f1: X[-14.6,+19.5], Z[-3.0,+9.9] mm (NO telescoping lie!)  │
│  1.2 Unified Phrase & Articulation Analyzer (Calm Core + Musical Scale) │
│      One analyzer → energy, legato, staccato, phrase_pos, chord_weight, │
│      crossing_in/out, octave_lock_mask                                  │
│  1.3 Fast 2-Pass Coupled Viterbi DP + Hold-Pinned Continuous Wrist      │
│      • Pass A: fast per-hand Viterbi DP in NumPy (~15 ms/hand) with     │
│        candidates strictly inside asymmetric FK reach box               │
│      • Pass B: detect L/R crowding/crossing intervals, resolve lateral  │
│        + over-under vertical separation jointly, re-run local DP only   │
│        on conflicting spans (< 0.25 s total CPU — no 196×196 blowup!)   │
│      • Knots at BOTH t_on AND t_off (when hold ≥ 0.06s) → 0 hold drift! │
│      • Monotone PCHIP / C¹ continuous-velocity spline on fast runs      │
│      • Wrist breath/arc ONLY on true phrase breaks, leaps >60mm, chords │
│  1.4 Homotopy-Safe 3D Finger Routing (replaces blind choreograph in V6) │
│      • Every non-pressing / approaching / crossing fingertip checks     │
│        black-key AABBs BEFORE _fit_chunk                                │
│      • Crossing or black-adjacent approach → routed cleanly ABOVE       │
│        bk_top + pad_c + 5mm OR laterally on target white-key side       │
│      • Guarantees Stage 2 iter-0 NEVER starts inside a black-key wall!  │
│  1.5 Stage 1a GPU Fit & Handoff                                         │
│      • own_gen._fit_chunk(v6_slice=...) consumes V6Plan directly        │
│        (skips choreograph(), separate(), and legacy V2/V4 extra_waves)  │
│      • Attaches d['_v6_plan'] = V6_PLANS → retarget_hthesia forwards    │
│        v6_plan into gpu_refine.refine(..., v6_plan=v6_plan)             │
└────────────────────────────────────┬────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ STAGE 2 — Lean GPU Whole-Trajectory Solver (gpu_refine + v6_losses.py)  │
│  Owner of: coupled 29-DOF final playing trajectory (contact + collision │
│            + anatomy + smoothness solved simultaneously in one pass)    │
│                                                                         │
│  • Reuses gpu_refine CUDA Graph loop, TorchHand, active-set culling,    │
│    bounded independent DIP (dip_free=True, ±14°), L/R hands separation, │
│    and chunked window stitching (CHUNK auto-sized by VRAM, OVERLAP=60)  │
│  • Skips legacy V2/V3/V4/V5 loss soup AND skips pre-iter-0 mutators     │
│    that destroy Stage 1 routes: FREE_SIGMA blur, calm_ref wrist         │
│    overwrite, air_leap quintic overwrite, and slant_masks/realign_m!    │
│  • Runs exactly 10 orthogonal physical loss terms (Section 5.4)         │
└────────────────────────────────────┬────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ STAGE 3 — Non-Destructive Finishing (run-own-pipeline.py [V6 route])    │
│  Owner of: contact-preserving micro-polish, rest gaps, forearm tilt     │
│                                                                         │
│  • SKIPS blind shape_travel overwrite & guard_collisions revert war!    │
│    (Still emits [PIPELINE_STAGE 2] log for Studio UI & runs _light_audit│
│    so baseline + solveInfo['anchors'] stay valid for Stage 3!)          │
│  • Keeps collision-checked repair_large + damp_held_sway                │
│  • press_depth (strict_collision=True): per-frame active_keys_kf across │
│    FULL [a..b] window; ext_limit = ext_before + 0.3 mm (never +3.5 mm!) │
│  • rest_pose (REST_V2 + REST_V5): 5 archetypes + C¹ early hover         │
│    (strictly outside busy ± MARGIN_S; bit-identical on contacts)        │
│  • forearm_pass (TORSO_SWAY + ULNAR_CAP_V2): seated elbow yaw + 19° cap │
│    (exact hand-frame preservation, finger move < 0.05 mm)               │
│  • slot_plan (parameterized V6 mode): min_pen_mm=0.80, max_delta_deg=2, │
│    check_whip=True + hand_anatomy.ANAT_ABD clipping                     │
│  • Single vectorized quaternion bake + full GPU penetration/motion audit│
└─────────────────────────────────────────────────────────────────────────┘
```

### Strict Ownership Contract (Who May Mutate What)
| State / DOF | Sole Owner in V6 | Downstream Mutation Allowed? |
|---|---|---|
| Hand & finger assignments | `fingering.py` (`FINGERING_V6`) | Never mutated downstream |
| Musical phrasing & articulation | `v6_planner.py` | Read-only via `V6Plan` |
| Playing wrist XYZ + roll/flex/dev (`busy ± MARGIN_S`) | `v6_planner` (target) → `v6_losses` (coupled solve) | `forearm_pass` changes forearm yaw + compensates wrist roll/flex/dev keeping exact hand world frame `R_w` (`< 0.05 mm` tip drift); `travel_shape` does **NOT** overwrite |
| Playing finger joints (`busy`) | `v6_planner` (homotopy init + targets) → `v6_losses` | Only strict collision-checked `press_depth` & bounded `slot_plan` (`<= 2°` max delta) |
| Idle gap poses (`outside busy ± MARGIN_S`) | `rest_pose.py` (`REST_V5`) | `forearm_pass` only |
| Anatomical bounds (`ANAT_ABD_DEG`, `PAIR_MIN_DEG`) | `hand_anatomy.py` | Read-only everywhere |

---

## 5. Detailed Component Specifications

### 5.0 Engine Profile & Flag Decoupling Contract (`motion_profile.py` + Prep/Schedule Guards)
Because `classic..v5` use manual engine enumeration (`is_v2`, `is_v3`, ...), V6 **decouples cleanly** without breaking shared non-loss hygiene subsystems:
- Add `'v6'` to `VALID_ENGINES` (keep `DEFAULT_ENGINE = 'v2'`). Update `handoff-bundle/serve-viewer.py:1102` to validate against `motion_profile.VALID_ENGINES` instead of a hardcoded tuple (unblocking both `'v5'` and `'v6'` in Studio).
- Under `ENGINE == 'v6'`:
  - `IS_V6 = True`, `PLAY_V6 = True` (overridable via `playv6` / `noplayv6`), `FINGERING_V6 = True` (`fingeringv6` / `nofingeringv6`).
  - **All legacy stacked loss flags stay `False`:** `IS_V2 = IS_V3 = IS_V4 = IS_V41 = IS_V5 = False`, `PLAY_V2 = PLAY_V3 = PLAY_V4 = PLAY_V41 = PLAY_V5 = False`, `ATTACK_DYN_V4 = False`, `UNIFIED_ARTIC_V41 = False`.
  - **Shared non-loss biomechanics flags explicitly enabled for `is_v6`:**
    - `REST_V2 = True` AND `REST_V5 = True` (required because `rest_pose.py` reads `BREATH_M`, `BREATH_DEG`, `_breath_wave()` from `REST_V2` even inside `_apply_rest_v5_side`!).
    - `TORSO_SWAY = True` and `ULNAR_CAP_V2 = True` (`forearm_pass.py` 19° ulnar cap, matching `motion_audit.py:51`).
    - `SPLAY_CAP_V2 = True` (v8 anatomical abduction & MCP `[-2°, 54°]` joint box bounds).
    - `BAKED_SUSTAIN_MODE = 'auto'` (sustain-pedal detection on transcribed MIDIs).
  - **Non-loss prep modules updated from `PLAY_V2` → `(PLAY_V2 or PLAY_V6)`:**
    - `fingering.py:207, 460` (retains V2 stretch/tendon costs & unreachable-hold `letgo`).
    - `midi_note_plan.py:656, 664, 706, 734` (retains octave-restrike & duplicate-pitch separation, wide chord separation, and baked-sustain hold trim).
    - `own_gen.py:139-149, 235, 251-252, 309, 334, 394` (retains v8 play abduction, slot depth cap, and sustain-aware `early_release`).
  - **`solver.py` Schedule contract for V6:**
    - Unconditionally enable the wide-leap `touch` overlap guard at `solver.py:190` for `UNIFIED_ARTIC_V41 or PLAY_V6` (prevents impossible simultaneous stretch across `>= 10 st` leaps).
    - Keep `ATTACK_DYN_V4 = False` in V6.0 (clean velocity-scaled linear `press_time` `0.03..0.07s`, `TAU_RELEASE = 0.04s`, zero duplicate phrase analyzer; V6.0 is style-independent with Calm Core + Musical Scaling).

### 5.1 Shared Anatomical Single Source of Truth (`hand_anatomy.py`)
Exports immutable canonical V6 constants derived from v8 rig calibration (zero hand-synced duplicates across V6 modules; legacy V1–V5 constants remain untouched in place for bit-identical regression safety):
- `PLAY_PITCH_DEG = -18.5`, `PLAY_WFLEX_DEG = -12.0`, `PLAY_ROLL_DEG = 9.5`, `PLAY_YAW_DEG`, `PLAY_DEV_DEG`, `PLAY_FLEX_DEG`
- `PLAY_ABD_DEG` (v8 relaxed parallel fingers compensating `16.3° / 9.4° / 10.6°` zero-pose fan) and `REST_ABD_DEG`
- `ANAT_ABD_LO_DEG`, `ANAT_ABD_HI_DEG` (per-side lateral abduction limits, also imported by `slot_plan.py`)
- `PAIR_MIN_DEG = (-12.5, -6.8, -7.8)` and `PAIR_CAP_DEG = (12.5, 12.5, 22.0)` (anti-scissor floor & max splay)
- `OCTAVE_CANOPY_DEG = {'mcp': (10.5, 10.5, 11.5), 'pip': (14.0, 14.5, 16.0), 'dip': (8.0, 8.5, 9.5)}`
- `TENDON_COUPLE_25` (canonical V6 asymmetric juncturae tendinum matrix, strongest on 3–4 and 4–5)
- `make_play_home(hs) -> np.ndarray`: returns the canonical playing-posture 29-DOF vector (matching `own_gen.py:1877-1886`), ensuring `calibrate_fk_reach` always sweeps around true playing posture rather than neutral flat `HandSolver.home`.
- `calibrate_fk_reach(hs, home_pose=None) -> dict[int, tuple[float, float, float, float]]`:
  Deterministic seeded sweep (`seed=0`, 300 samples/finger, ~15 ms CPU once per hand, wrist fixed at `home_pose or make_play_home(hs)`) over explicit **playing-comfort joint intervals** (NOT pathological full rig limits):
  - `f2..f5`: `abd ∈ clip(home_abd ± 8°, ANAT_ABD_LO, ANAT_ABD_HI)`, `MCP ∈ [6°, 36°]`, `PIP ∈ [14°, 38°]`, `DIP = RATIO[f] * PIP`.
  - `f1 (Thumb)`: `abd ∈ [-4°, 14°]`, `CMC ∈ [-10°, 14°]`, `MCP ∈ [4°, 22°]`, `IP = RATIO[0] * MCP`, `thumb_roll ∈ home[28] ± 8°`.
  - Returns 5–95% comfortable `(dx_toward_thumb, dx_toward_pinky, dz_deeper_neg, dz_shallower_pos)` in metres around `home_pose` (verified on v8 L & R: `dz_deeper_neg ∈ [-6, -2] mm`, `dz_shallower_pos ∈ [+8, +26] mm`).

### 5.2 Musical Fingering (`fingering.py` — `FINGERING_V6`)
Gated strictly by `motion_profile.FINGERING_V6` (`True` only when `ENGINE == 'v6'`), while retaining V2 stretch/tendon guards via `v2 = motion_profile.PLAY_V2 or motion_profile.PLAY_V6` (`fingering.py:207, 460`):
1. **Single-note thumb-on-black-key (`own()`):**
   - Block chord (`len(f) >= 3` or `wide_dyad`): unchanged (`0.3`).
   - Single note (`not chord`): `f[i] == 1 and is_black(p)` cost increases **`2.8 → 7.5`**, and `f[i] == 5 and is_black(p)` increases **`0.8 → 1.6`**.
2. **Prevent lazy same-finger descending/ascending hops (`trans()`):**
   - **Critical LH sign guard:** Because `trans(a, b)` receives signed hand-space pitches `hps = [m * pitch]` where `m = -1` for LH, black-key checks MUST use **`is_black(abs(yp))`** (in Python `(-68) % 12 == 4`, which would falsely classify LH `G#4` as white!).
   - For `xf == yf` and `d != 0` (`1 <= abs(d) <= 12`): change `slow` decay window from `(gap - 0.3) / 0.7` (minimum `0.15`) to `(gap - 0.55) / 0.85` (minimum `0.30`) with base cost `5.5 * slow` plus `+3.0` when `xf == 1 and is_black(abs(yp))`, so a `0.50–0.70s` arpeggio (`G#5→E5→B4→G#4`) prefers natural multi-finger shapes instead of `1-1-1-1`.
3. **Smoothly block inverted `5`-below-`1` single-note transitions (`trans()`):**
   - In `trans()` crossing branch (`(d > 0 and yf < xf) or (d < 0 and yf > xf)`): when `5 in (xf, yf)`, use a continuous smooth ramp **`1.5 + 26.5 * five_fade`** (where `five_fade = 1 - clip((gap - 0.15) / 0.50, 0, 1)` decays smoothly over `[0.15s, 0.65s]`, zero cliff discontinuity) — eliminating `A5(1)→G#5(5, BK)` at `02:52.2`.

### 5.3 Unified Planner (`v6_planner.py`)
Entrypoint: `plan_v6(sch, kb, H, times, vel) -> dict[str, V6Plan]` (returns `{'L': V6Plan, 'R': V6Plan}`; each `V6Plan` exposes `.slice(a, b)` for chunked GPU windows and `.stats` for `metadata['v6Plan']`).
1. **Fast 2-Pass Coupled Viterbi DP + Hold-Pinned Knot Construction (Kills 42% Hold-Drift Slingshot):**
   - *Pass A:* Independent vectorized NumPy Viterbi DP per hand (~15 ms/hand) over feasible candidate poses `(wx, wz, roll, wflex)` strictly inside `calibrate_fk_reach(hs, play_home)`.
   - *Pass B:* Detect any L/R crowding/crossing intervals (`wx_L + ext_L >= wx_R + ext_R - margin`), resolve lateral & vertical over-under separation jointly, and re-run local DP only on conflicting spans (total CPU `< 0.25 s`, avoiding Cartesian `O(S²)` blowup).
   - For each strike group `g` with DP-chosen `(wx, wy, wz, roll, wflex, wdev)`:
     - Emit knot at `t_on`.
     - If `g.t_off - g.t_on >= 0.060` AND `g_next.t_on - g.t_off >= 0.030` (and no overlapping earlier-ending group collides within `0.020s`): emit a **hold-end knot at `t_off - 0.015`** carrying the same comfortable wrist `(wx, wz)` (allowing at most gentle `<= 4 mm` lead toward `g_next` when held `> 0.35s`!).
     - **Strict Monotonicity Guard:** Deduplicate/merge any knots closer than `0.015s` before spline evaluation so PCHIP NEVER receives non-monotonic timestamps.
2. **Continuous-Velocity Wrist Spline (Kills Stop-Start Runs):**
   - Replace zero-endpoint-velocity `10u³ - 15u⁴ + 6u⁵` between consecutive in-phrase knots with **SciPy `PchipInterpolator`** (shape-preserving, zero overshoot, continuous C¹ velocity through smooth ascending/descending scales and arpeggios!).
   - At true phrase breaks (`gap_air > 0.35s`), insert a calm dwell knot `t_move_start = max(t_off + 0.04, t_next - min(0.45, 0.60 * gap_air))` so the hand rests/hovers calmly then moves purposefully into the next phrase instead of drifting for 2 seconds.
   - **Calm Core + Musical Scaling for Y / Wrist Flex / DIP Bias:**
     - Normal/fast single notes (`vel < 0.65`, `gap_air < 0.12s`): keep wrist calm (`±3–5 mm` subtle yield, no exaggerated vertical bobbing).
     - Loud chords / accents (`n_strike >= 2` or `vel > 0.72`): cushioned downward arm-weight sink (`-6..-12 mm`, peaking `+25 ms` post-onset) + coupled supple wrist flexion.
     - True airborne leaps (`dx > 55 mm` and `gap_air > 0.04s`): **single** smooth asymmetric ballistic arc (`min(34 mm, 5 + 110 * dx)`) — never double-stacked with `travel_shape`!
     - Supplies bounded contextual `dip_bias` (flatter pads on soft legato/black-key landings, slightly curved tips on brisk strikes) for Stage 2's `dip_free=True` parameterization.
3. **Homotopy-Safe 3D Finger Routing & Handoff (Kills `00:42.2` U-Turn Whip):**
   - Replaces `choreograph()` and `separate()` in `own_gen.py` when `PLAY_V6`.
   - Compute exact world AABB of all 36 black keys (`x_lo, x_hi, z_front, y_top`) from `kb`.
   - For every finger `f ∈ {2..5}` on every frame `i` where finger `f` is NOT pressing/holding (`own[i, f-1] < 0`):
     - Check if planned tip `(x, y, z)` enters a black-key flank zone (`z < bk_front + 0.012` and within `±6 mm` of any black key `k_b` X-extent, OR segment between previous key `k_prev` and next key `k_next` crosses a black key).
     - **Case A (Approaching / Crossing over a black key `k_b` to a key on the other side, or transitioning between slots):** Raise `tips[i, f-1, 1] = max(tips[i, f-1, 1], bk_top + pad_c[f-1] + 0.0055)` over the approach/crossing window `[t_start .. touch - 0.035]`, descending cleanly onto the target white key only once laterally aligned over the target slot!
     - **Case B (Idle finger adjacent to a black key while nearby keys are held, e.g. `f2` between `E4(1)` and `C#5(5)` with upcoming `A4`):** Bias idle tip X softly toward its upcoming/previous key side (`±6 mm` clear of the black-key wall) AND keep `Y >= bk_top + pad_c[f-1] + 0.002` whenever `z < bk_front + 0.010` — so `_fit_chunk` NEVER initializes `f2` buried inside `G#4`'s left wall!
   - `own_gen._fit_chunk(..., v6_slice=...)` fits directly to `V6Plan` wrist/tips/roll/wflex (skipping legacy `extra_waves`), keeps `fitTipErrOnKeyMm` strict (`W_ON = 4.0`, `W_REST = 0.08`, `tipOffSpotAtStrikeMaxMm == 0.0`), attaches `d['_v6_plan'] = V6_PLANS`, and `retarget_hthesia.py` forwards `v6_plan` to `gpu_refine.refine(..., v6_plan=v6_plan)` and logs `metadata['v6Plan']`.

### 5.4 Lean 10-Term GPU Solver (`v6_losses.py` & `gpu_refine.py` Integration Contract)
Called inside `gpu_refine._refine_window()` when `PLAY_V6` is active. Exact integration contract:
- **CUDA Graph & `_run_step` interface:** All static tensors preallocated outside the loop (`pip_idx_t`, `dip_idx_t`, `oct_*`, `pair_*`, `v6_*`). `compute_v6_losses(...) -> (side_total, side_parts)` returns **pre-weighted** scalar `side_total` plus `side_parts` dict exposing canonical early-stopping & logging keys (`'contact'`, `'keys'`, `'body'`, `'fingers'`, plus `'hold_roll'`, `'own_key_pad'`, `'anatomy'`, `'wrist'`, `'character'`, `'continuity'`, `'prior'`) so `gpu_refine.py:2904-2905` early stopping and `EngineProgress` regexes work unchanged without touching `W[k]`! Two-hand L/R `hands` separation (`W=60`, 30-iter ramp) reuses the shared post-side `Lh` block cleanly (`gpu_refine.py:2712-2755`).
- **Active-set metadata:** Populate `slot_black` when `or PLAY_V6` (`gpu_refine.py:634`) and return **`a_free_pt`** alongside `a_free_bk` in `build_key_active` so Term 4 distinguishes idle lateral brush from pressing contacts.
- **Pre-iter-0 `Xs_init` preservation (CRITICAL):** Under `PLAY_V6`, **skip** the legacy pre-iter-0 mutators that would wipe out Stage 1's homotopy-safe routes and hold-pinned wrist spline:
  1. Skip `FREE_SIGMA = 10.0` Gaussian blur (`gpu_refine.py:1402-1405`).
  2. Skip `calm_ref` wrist-Y / orientation overwrite (`gpu_refine.py:1426-1438`).
  3. Skip `air_leap` quintic overwrite (`gpu_refine.py:1439-1461`).
  4. Skip `slant_masks` / `realign_m` (`gpu_refine.py:1524-1564`).
- **Bounded independent DIP:** Enable `dip_free=True` (±14° around `RATIO * PIP`) in V6 using `_full_x_side` with `V6Plan.dip_bias`.

| # | Term | Weight | Physical Role & Exact Design |
|---|---|---|---|
| 1 | `contact` | `10.0` | Lowest pad point on moving key contact region (`touch..off`), strike emphasis `4.5×` on `first_on`, thumb `3.5×`, wide pinky `2.4×`. |
| 2 | `hold_roll` | `28.0` | **Organic pianist hold:** zero penalty for `<= 0.55 mm` micro-roll on sustained holds (`N >= 6`), firm quadratic wall above `0.85 mm` & hard cap above `1.4 mm`; strict `<= 0.45 mm` on short holds (`N <= 5`). Eliminates concrete-rigid wrist locking while preserving `<= 1.5 mm` hold fidelity! |
| 3 | `own_key_pad` | `90.0` | Prevents depressing pad deeper than `OWN_KEY_ALLOW_MM (0.20 mm)` below own key surface. |
| 4 | `keys` (`keys_soft_solid`) | `45.0` | **2-tier collision (60 Hz + 120 Hz mid-frames):**<br>• *Idle fingertips on black-key top crowns* (`a_free_bk` & `loc_y - r >= top_y - 1.8 mm`): soft graze margin `0.0 mm`, low weight `0.20×` for `0..0.6 mm` touch, steep wall (`2.5×`) above `0.6 mm` solid clipping.<br>• *Idle fingers on black-key side walls & non-own white keys* (`a_free_pt`): gentle `0.35 mm` skin tolerance on idle lateral brush, strict wall (`W=45 + 2.5× solid`) beyond `0.45 mm`.<br>• *Pressing fingers*: keep proven `press_m` on wide spheres & thumb (`-2.5 mm` thumb spheres, `-1.8 mm` thumb tips, `-1.5 mm` f2–5 spheres so wide flat thumbs never get pushed off their own key), while enforcing strict `0.0 mm` margin on pressing f2–5 fingertips against adjacent black-key walls. |
| 5 | `body` + `hands` + `fingers` | `body:200`, `hands:60`, `fingers:36` | Piano case clearance (`2.5 mm`), shared two-hand L/R sphere separation (`5.0 mm`, 60+120 Hz), intra-hand finger sphere separation (`3.0 mm`, 60+120 Hz). |
| 6 | `anatomy` (`anatomy_order`) | `1.0` (internal scales) | Anti-scissor 3D palm-local ordering (`PIP >= 13 mm`, `DIP >= 11.5 mm`, `tip >= 10.5 mm`), `d_abd` bounds `[pair_min, pair_cap]` from `hand_anatomy`, non-crossing thumb tuck guard, distal steepness cap (`68°/76°/86°`), knuckle hyperextension guard (`MCP >= 1°`), idle MCP `[7°, 28°]` & non-pressing `MCP <= 40°`. |
| 7 | `wrist` (`wrist_manifold`) | `1.0` | **SINGLE unified wrist tracker** pulling `(wx, wy, wz, roll, wflex, wdev)` smoothly toward `V6Plan` (already FK-feasible & hold-pinned!), scaled down during wide spans (`span >= 9 st`), plus seated forearm yaw alignment & elbow pitch neutrality. **Zero competing V2/V4 sink/phrasing terms; zero `air_leap` overwrite!** |
| 8 | `character` (`finger_character`) | `1.0` | Functional MCP/PIP/DIP strike targets + inter-note shape memory + asymmetric `TENDON_COUPLE_25` spillover + `OCTAVE_CANOPY` lock on simultaneous & rapid broken octaves (`<= 0.30s`) + thumb contextual pose + `restrike_lift (120.0)` on same-key repeats + subtle lateral pre-aim `ready` (slot-gated so it never drags through walls). |
| 9 | `continuity` | `acc:0.55`, `jerk:1.35`, `vel:0.015`, `wspeed:15.0`, `fspeed:2.5` | Built-in C²/C³ smoothness + wrist speed cap (`6.5 mm/fr`), forearm angular rate caps (`yaw/pitch/dev <= 0.9°/fr`, `roll <= 2.4°/fr`, `wflex <= 3.0°/fr`), and progressive abduction anti-whip ceiling (`> 1.6°/fr` soft, `> 2.6°/fr` hard) — **so Stage 2 needs NO destructive `travel_shape` smoothing pass!** |
| 10 | `prior` | `0.003–0.025` | Gentle anchor to collision-free Stage 1a init (`wprior` tiny so physical terms govern cleanly). |

### 5.5 Non-Destructive Stage 3 Finishing (`run-own-pipeline.py`, `refine-natural-contacts.py`, `slot_plan.py`)
1. **Skip `shape_travel` & `guard_collisions` cleanly in `v6` (`tasks/run-own-pipeline.py:87-122`):**
   - Still emit `print('[PIPELINE_STAGE 2] travel_shape (skipped for v6)', flush=True)` so `tasks/run-studio-rebake.py:538-551` advances Studio's 3-step UI and records `s1_end` cleanly.
   - Record `stage_pen['after_own_gen']`, set `m['metadata']['travelShape'] = {'source': args.name + '-own', 'skippedForV6': True, 'reason': 'unified_in_stage1_and_stage2'}`, and **still run `baseline = TW['_light_audit'](m, poses, hs, sch, kb)`** (required to populate `baseline` for `repair_large` and `m['hands'][s]['solveInfo']['anchors']` for `damp_held_sway`!).
   - Keep collision-checked `repair_large` and `damp_held_sway` active in V6 Stage 3.
2. **Harden `press_depth()` in `tasks/refine-natural-contacts.py:269-310`:**
   - Add parameter `strict_collision=False` (set `True` when `motion_profile.PLAY_V6`; keeps legacy engines bit-identical):
     - Replace `ext_limit = max(ext_limit, 0.0035)` with `ext_limit = ext_before + 0.0003` (at most `+0.3 mm` delta — NEVER `+3.5 mm`!).
     - Pre-index `all_events` per side and compute **per-frame `active_keys_kf = {o['key'] for o in all_events if o['touch'] - 0.01 <= times[kf] <= o['end'] + 0.01}`** across sampled window frames `[a..b]` (every 2nd frame + `i_on` + `j_off - 1`), so other fingers' active keys during a 1–3 s hold are never miscounted as external collisions!
     - Reject any nudge if `max(ext_after_list) > max(ext_before_list) + 0.0003` OR any frame has `ext_after_kf > ext_before_kf + 0.0003`.
3. **Retain verified Stage 3 passes & parameterize `slot_plan.py`:**
   - `rest_pose.apply_rest_pose()` (`REST_V2 + REST_V5` enabled in `v6` — 5 cohesive archetypes + early lateral hover anticipation).
   - `forearm_pass.apply_forearm()` (`TORSO_SWAY + ULNAR_CAP_V2` — torso sway + 19° ulnar cap, zero fingertip drift).
   - `slot_plan.plan_slots(poses, hs, sch, kb, *, min_pen_mm=0.50, max_delta_deg=None, check_whip=False)`: add `or motion_profile.PLAY_V6` at `run-own-pipeline.py:139`; V6 passes `(min_pen_mm=0.80, max_delta_deg=2.0, check_whip=True)` and imports `ANAT_ABD` from `hand_anatomy.py`, while legacy callers & `test_slot_plan.py` keep exact default `(0.50, [2,3,5,3], False)`.

### 5.6 Exact Working-Tree Cleanup Map (Before Implementing V6)
Because `HEAD` is `bb58806` (V4.1) and V5/V5.1 are also uncommitted in `gpu_refine.py`, revert **ONLY these 6 surgical hunks** in `handoff-bundle/hand-solver/gpu_refine.py` (never `git checkout` the file):
1. Lines `842-850`, `912`, `919-924`: remove `near_reuse` / `eff_win_s = max(lift_win_s, 0.44)` / `pw_i = 0.28 * ...` tweak.
2. Line `1380`: remove `data[s]['not_press_25']` (unused outside hunk 5).
3. Lines `2008-2020`, `2026-2029`: remove `cross_over_w` step-over override in `L['lift']`.
4. Lines `2175-2176`: restore `aim_gate = (1.0 - behind_bk * (1.0 - above_bk)).detach()` (remove `aim_floor = 0.35`).
5. Lines `2405`, `2411`: remove `+ 18.0 * (d['not_press_25'] * torch.relu(mcp_25 - 38.0).pow(2)).sum()` (keep lines `2404, 2406-2410`!).
6. Lines `2629-2637`: remove `ANTI_SCISSOR_V5` abduction speed & 3-frame swing penalty block.

*Preserved 100% untouched:* verified V5.1 `ANTI_SCISSOR_V5` core (`329, 1651-1653, 2382-2404, 2406-2410, 2596-2607`), `OCTAVE_LOCK_V5`, `SOFT_BK_GRAZE_V5`, `REST_V5`, and `slot_plan.py:172-177`.

---

## 6. Failure Modes, Edge Cases & Performance Budget

| Failure Mode / Edge Case | Trigger | V6 Handling & Invariant |
|---|---|---|
| **CUDA Graph capture break** | Python list indexing or CPU sync inside `compute_v6_losses` | All index tensors preallocated on `dev`; zero `.item()` / `.cpu()` inside `_run_step`; unit test runs CUDA graph capture on 120 frames. |
| **PCHIP non-monotonic knots** | Rapid trill / grace notes (`t_off ≈ t_on` or `ioi < 15 ms`) | Knot builder strictly merges/sorts knots with `dt >= 0.015s` before `PchipInterpolator`; fallback to linear if `< 2` knots. |
| **Empty FK reach box (wide 10th+ chord)** | Simultaneous span exceeds single-hand comfort | Symmetrically relax around weighted centroid, reduce `wrist_manifold` stiffness to `0.20`, let `contact` + `anatomy_order` solve cleanly without NaN. |
| **Silent / single-hand / 1-note MIDI** | Track has 0 or 1 note in L or R | `plan_v6` returns `active=False` cleanly; `v6_losses` handles `len(si) == 0` / `nf < 4` with zero-valued tensors. |
| **Long-song VRAM & chunk seam (> 5,400 fr)** | 3–6 minute song | `V6Plan.slice(a, b)` slices all per-frame tensors cleanly; overlapping 60-frame quiet-seam cross-fade tested against unchunked clip. |
| **Working-tree / legacy regression** | Changing shared files (`fingering.py`, `gpu_refine.py`, `run-own-pipeline.py`) | Every V6 change is strictly gated on `ENGINE == 'v6'` (or `FINGERING_V6`); all 7+ legacy test suites run unchanged and must pass 100%. |

### Performance Budget (Measured Baseline vs V6 Target)
- **Stage 1 (`plan_v6` + `_fit_chunk`):** FK calibration ~30 ms + DP/routing ~0.5 s + GPU `_fit_chunk` ~20 s (comparable to V5.1).
- **Stage 2 (`gpu_refine` with `v6_losses`):** 10 orthogonal terms vs 25+ terms in V5.1 → expected **~15–25% faster per iteration** and faster convergence (target **~3.5–4.5 min** total for full 3:33 song on RTX GPU, vs `5m24s` in V5.1).
- **Stage 3:** Skipping `shape_travel` + `guard_collisions` saves ~15–25 s of GPU/CPU post-processing per full song.

---

## 7. Verification & Acceptance Test Plan

### A. Automated Unit & Contract Tests (`handoff-bundle/hand-solver/test_engine_v6.py`)
Every proposed test protects a concrete invariant:
1. **`test_v6_profile_isolation_and_default`**
   - *Value:* `protects=DEFAULT_ENGINE stays 'v2', v6 disables legacy loss flags (PLAY_V2..PLAY_V5=False) while keeping shared non-loss biomechanics (REST_V2, REST_V5, TORSO_SWAY, ULNAR_CAP_V2, SPLAY_CAP_V2, BAKED_SUSTAIN_MODE='auto'), and serve-viewer allows 'v6'; fails_when=a legacy loss flag leaks into v6 or a non-loss biomech flag drops to classic; why_new=guards the 6-subsystem decoupling contract; seam=none; no_claim=visual quality`
2. **`test_fk_reach_calibration_asymmetry`**
   - *Value:* `protects=v8 FK reach box reflects real bone asymmetry (deeper -Z <= 6mm, shallower +Z >= 8mm); fails_when=hardcoded symmetric telescoping reach returns; why_new=prevents the 01:13.7 slingshot root cause; seam=none; no_claim=full-song smoothness`
3. **`test_hold_pinned_wrist_zero_drift_and_monotonic_knots`**
   - *Value:* `protects=wrist target stays pinned across [t_on..t_off] (drift <= 5mm on holds) AND trills/0ms chords never crash PCHIP; fails_when=t_off knots dropped or duplicate timestamps reach PCHIP; why_new=directly guards the 280/668 hold-drift bug; seam=none; no_claim=post-GPU contact error`
4. **`test_v6_fingering_musicality_regressions`**
   - *Value:* `protects=descending arpeggio G#5-E5-B4-G#4 avoids 1-1-1-1 thumb-on-BK on BOTH L and R hands (catching signed-pitch is_black(abs(yp)) bugs), A5->G#5 avoids 1->5 inversion, chords still allow thumb-on-BK, and wide-leap touch overlap guard fires in V6; fails_when=fingering weights, LH sign check, or solver.py:190 guard regress; why_new=synthetic regression for 01:13.7, 02:52.2, and Schubert wide leap; seam=none; no_claim=unseen song musicality`
5. **`test_homotopy_safe_black_key_routing`**
   - *Value:* `protects=Stage 1a fingertip routing never places non-pressing f2 buried inside G#4 left wall during E4-C#5->A4; fails_when=black-key AABB clearance breaks; why_new=directly guards 00:42.2 U-turn root cause; seam=none; no_claim=GPU solver convergence`
6. **`test_v6_cuda_graph_and_chunk_parity`**
   - *Value:* `protects=v6_losses captures in CUDA Graph without eager fallback and chunked stitching introduces no seam spike; fails_when=CPU sync or dynamic indexing enters compute_v6_losses; why_new=guards V5.1 CUDAGraph regression class; seam=none; no_claim=long-song VRAM ceiling`
7. **`test_strict_press_depth_never_breaks_collisions`**
   - *Value:* `protects=press_depth(strict_collision=True) never adds >0.3mm external penetration across full [a..b] window; fails_when=single-frame check or 3.5mm ext_limit returns; why_new=guards the 207->480 Stage-3 regression; seam=none; no_claim=contact accuracy trade-off`

### B. Full Regression Suite (Zero Breakage Gate)
Run all existing suites: `test_engine_classic.py`, `test_engine_v2.py`, `test_engine_v3.py`, `test_engine_v4.py`, `test_engine_v41.py`, `test_engine_v5.py`, `test_slot_plan.py`, `test_own_gen_travel.py`, `test_restrike_engines.py`.

### C. End-to-End Quantitative & Visual Verification (KEYTYR Studio at `1×`)
1. Bake full **`River Flows in You`** with `--engine v6` (`studio-river-flows-in-you-v6.motion.json`) and compare apples-to-apples against `studio-river-flows-in-you-v51.motion.json`:
   - Strike contact `<= 3.0 mm`, hold accuracy `<= 3.0 mm` (must stay `>= 99.5%`).
   - Wrist whiplash events (target **≥ 70% reduction** from `189 L / 147 R`).
   - Finger abduction whip events (target **≥ 75% reduction** from `67 L / 104 R`).
   - `stagePenetration` `framesOver2Mm` after `contact_polish` (must NOT jump like `207 → 480`).
   - Finger crossing frames (`<= 10` maintained).
   - Bake wall time (target `<= 5m24s`).
2. Cross-song generalization check (short clips `10–15s` on at least 2 distinct styles: e.g., **Mozart / Schubert** + **Detective Conan / Only Monday**) to prove zero overfitting to *River Flows in You*.
3. Live visual inspection in **KEYTYR Studio** at `1×` (Top View, Pianist POV, Side View, Finger Detail) focusing specifically on `00:42.2`, `01:13.7`, `02:04.1`, `02:45.4`, `02:52.2`, plus mid-song rests!

---

## 8. Explicit Design Calls & Open Items for Builder / User Check

### Calls Made by Designer (User Handed Over "The How" — Available for Override Before Approval)
- **Movement character:** Calm Core + Musical Scaling (`v6` baseline; style-independent in V6.0 with `ATTACK_DYN_V4 = False` and wide-leap `touch` overlap guard ON — `soft`/`classical`/`bold` styles can be layered in V6.1 once V6.0 passes 1× visual review).
- **Soft-graze & pressing contact margins:** Idle black-key top/flank grazing up to `0.6–0.8 mm` lightly tolerated; solid clipping `> 0.8 mm` strictly penalized; wide pressing spheres/thumb keep proven `press_m` (`-1.5..-2.5 mm`) so thumb never gets pushed off its own key while pressing f2–5 fingertips stay strict `0.0 mm` against black walls.
- **Bounded independent DIP:** Enabled (`dip_free=True`, ±14° around `RATIO * PIP`) guided by `V6Plan.dip_bias`.
- **Stage 3 contact polishers:** Keep collision-checked `repair_large` and `damp_held_sway` alongside hardened `press_depth(strict_collision=True)` and parameterized `slot_plan(min_pen_mm=0.80, max_delta_deg=2.0, check_whip=True)`.
- **Module layout:** Shape 2 (`hand_anatomy.py` + `v6_planner.py` + `v6_losses.py`), leaving `classic`..`v5` frozen and `DEFAULT_ENGINE = 'v2'`.
- **Working-tree cleanup:** Surgically revert only the 6 ineffective local anti-whip hunks in `gpu_refine.py` (Section 5.6) before building V6 so V5.1 stays clean.
- **Left to Builder:** Exact internal helper names, numerical tuning within `±20%` on loss weights if empirical clip benchmarks show better 1× visual feel while meeting all quantitative gates, and exact synthetic test fixture builders.

---

## 9. Orchestrator Superseding Amendments (`V6-BUILDER-TH.md`)

The following rules from `external/runs/v6-review/V6-BUILDER-TH.md` take precedence over any conflicting wording in Sections 1–8:

1. **Snapshot & V5.1 Integrity (supersedes Section 5.6 working-tree deletion):**
   - Immutable pre-edit snapshot recorded at `external/runs/v6-dev/pre_v6_snapshot.json` (105 files + 8 dev MIDIs + **3 locked unseen held-out MIDIs** before any edits).
   - **Do NOT delete the 6 hunks by line number in working-tree `gpu_refine.py`!** Preserve V5.1 working-tree behavior untouched so V5.1 remains reproducible bit-for-bit on the same tree.
2. **End-to-End Engine Plumbing & Isolation:**
   - Single engine allowlist (`motion_profile.VALID_ENGINES`) shared by `serve-viewer.py`, `run-own-pipeline.py`, `keytyr-app.mjs`, and `studio.html`.
   - Validate `handEngine` / `performanceStyle` **before** creating any MIDI/status files on disk; include `handEngine` in full-song queue dedup (`keytyr-app.mjs`), trial/full/edit/batch payloads, and fixture metadata.
   - Verify V6 ignores `KEYTYR_TOUCH`, `--touch` (fail loudly if non-`'off'` passed to V6), legacy `KEYTYR_EXP` overrides (fail loudly on unsupported tokens), `_crossing_roll_wave`, and any `BIOMECH`-gated legacy decorations.
   - Primary engine comparisons run on **identical untouched source MIDIs with Auto-fix OFF** (separate UI Auto-fix check if tested).
3. **Contact-Anchored & FK-Verified Feasible-Manifold Planning (supersedes naive `t_off` wrist-pinning):**
   - Partition time by **all finger event boundaries** (`touch`, `on`, `physical off`, `end`) and weight-bearing finger-set transitions — NOT just `t_on` groups (in River RH, `483/667` transitions have `next_touch < off`, so both overlapping contacts must be respected jointly!).
   - Anchor the **touching fingerpad** on the **moving/rotating key frame**; allow wrist & finger joints to roll/transfer weight cleanly. Minimize excess wrist drift *outside the FK-feasible manifold* rather than rigid `wrist drift <= 5 mm` everywhere! Preserve hand shape across notes when reachable; do not snap back to home between notes or lock wrist Y constant.
   - Use 5–95% FK reach box as a **comfort prior**; verify candidate `(x, y, z, roll, flex, dev)` + active holds with **real FK/IK** on both L & R; keep **Top-K (`K=3`)** candidates on difficult/high-cost regions. If a finger set has NO feasible pose, feed back to Stage 0 (`fingering.py`) on a short local window with before/after context (bounded retries, logged reasons) — never just relax wrist weights to cheat past an impossible pose!
   - **Finger-led vs wrist-compensation split:** Test FK at the current wrist pose for the next note first; if comfortably reachable, let MCP/PIP/DIP + weight transfer play it; only start gradual wrist compensation before release when approaching reach limits.
   - Express all speed/angular caps in **per-second units using `dt`** (scaled by distance, available time, and held-finger load). Scale chord weight sink by phrase-relative loudness and chord density (NOT `-6..-12 mm` blindly on every dyad), summing overlapping impulses and capping by remaining joint travel.
4. **3-Route Pre-Optimization Black-Key Routing & Post-`_fit_chunk` Re-Verification:**
   - Per free interval (`prev_release → next_touch`), score **3 explicit routes** — (1) `stay_in_slot`, (2) `withdraw_front`, (3) `step_over` — by distance, available time, joint speed, swept clearance, held-finger disturbance, plus **route-switch hysteresis**.
   - Check **thumb, pad, and all phalanges** (AABB broadphase → exact moving key-frame distance). Guard short windows (`< 35 ms`) and held neighbors against 1-frame pop-ups.
   - **Re-check fitted poses AFTER `_fit_chunk` and BEFORE GPU iter 0**; if a fitted finger crossed to the wrong side of a black key, re-route before launching the GPU optimizer!
5. **Every-Stage Diagnostic Contract, Pairwise Contact Rights & True-Unit Early Stopping:**
   - Track `framesOver2Mm` **born vs resolved** by `(frame, hand, finger, key)` across EVERY stage (`after_gpu`, `after_chunk_stitch`, `after_repair_large`, `after_press_depth`, `after_damp_held_sway`, `after_rest`, `after_forearm`, `after_expression`, `after_slot_plan`, `after_bake`).
   - Replace whole-hand `active_keys` exclusion with **pairwise `(finger, key, interval, surface)` rights** so an idle finger hitting another finger's pressed key is NEVER ignored! Enforce both absolute ceiling AND cumulative delta vs frozen `after_gpu` across full modified windows + borders + risk mid-frames; reject entire window (or smooth bounded sub-window) — never 1-frame revert!
   - Decouple GPU gradient loss from **physical-unit metrics (mm)** for early stopping (`rel_drop < 0` NEVER stops early!). Verify real CUDA Graph capture/replay across `refresh_every` & `EXACT_FULL` and compare Graph vs Eager numerically on a small clip.
   - Run real skinned Natural 7 **mesh penetration** checks on high-risk windows and forced mid-chord/mid-hold/mid-black-key chunk seams.
6. **Strict Experimental Sequence:**
   - Step 1: Snapshot + diagnostic harness + isolate `press_depth` vs `damp_held_sway` on identical input (zero legacy change).
   - Step 2: Exp A (`V6 Fingering only` on V5.1 solver) → Exp B (locked fingering + `V6 Planner & 3-Route`) → Exp C (`Full V6` + single-factor ablations).
   - Step 3: River full bake (re-timed against V5.1 on same idle GPU) + Studio `1×` Natural 7 Blind A/B (free camera, synced time/POV, separate answer key).
   - Step 4: Dev suite (`titanic_hard`, `fujii`, `mozart`, `liszt`, `schubert`, `conan`, `onlymonday`) + **3 locked unseen held-out songs** (`unseen_sparkle`, `unseen_aot_call_of_silence`, `unseen_jaychou_dandelion`) evaluated ONLY at the final gate!
