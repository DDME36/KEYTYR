# KEYTYR V6 — Unified Biomechanical Pipeline Implementation Plan

> **For agentic workers:** Implementing inline task-by-task in strict experimental order per user approval and `external/runs/v6-review/V6-BUILDER-TH.md`. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Build opt-in `--engine v6` (Unified Biomechanical Hand-Motion Engine) with contact-anchored FK-verified planning, 3-route black-key avoidance, lean 10-term CUDA-Graph GPU refinement, and pairwise collision-verified Stage 3 finishing, verified step-by-step via controlled experiments, unit/regression tests, multi-song dev + locked held-out benchmarks, and live KEYTYR Studio `1×` Blind A/B review.

**Architecture:** Three cohesive V6 modules (`hand_anatomy.py`, `v6_planner.py`, `v6_losses.py`) + isolated `FINGERING_V6` rules + shared pairwise diagnostic/guard utilities (`v6_audit.py`), wired cleanly behind `ENGINE == 'v6'` while keeping `DEFAULT_ENGINE = 'v2'` and all legacy engines (`classic`..`v5`) untouched and bit-reproducible.

**Tech Stack:** Python 3, NumPy, SciPy (`PchipInterpolator`, sparse linear algebra), PyTorch + CUDA Graphs (`.venv-gpu`), KEYTYR Studio (`serve-viewer.py`, `keytyr-app.mjs`, `studio.html`, Natural 7 GLB).

**Specs:**
- `docs/superpowers/specs/2026-12-20-v6-unified-hand-motion-design.md`
- `external/runs/v6-review/V6-BUILDER-TH.md` (supersedes any conflicting lines in base spec)
- Immutable pre-edit snapshot: `external/runs/v6-dev/pre_v6_snapshot.json`

## Global Constraints
- `DEFAULT_ENGINE` MUST remain `'v2'`; V6 is strictly opt-in (`--engine v6` / `KEYTYR_HAND_ENGINE=v6`).
- NEVER modify Natural 7 GLB mesh, keyboard geometry, or MIDI audio timing (`soundStart`/`soundEnd`).
- NEVER delete working-tree V5.1 hunks in `gpu_refine.py`; preserve V5.1 bit-reproducibility on the same tree.
- Compare engines on identical untouched source MIDIs with Auto-fix OFF; evaluate the 3 locked unseen held-out songs (`unseen_sparkle`, `unseen_aot_call_of_silence`, `unseen_jaychou_dandelion`) ONLY at the final gate.
- All velocity/angular caps in V6 expressed in per-second units using `dt`.
- Never claim `1×` visual improvement from numbers alone; verify visually in Studio at `1×` with Blind A/B.

## Review Focus (Top 5 Silent Failure Modes Pinned by Tests)
1. **Left-hand signed pitch bug (`-pitch % 12`) in `fingering.trans()`** → pinned in `test_v6_fingering_musicality_regressions` on BOTH L and R hands.
2. **Legacy `KEYTYR_TOUCH` / `--touch` / `KEYTYR_EXP` / `_crossing_roll_wave` leaking into V6** → pinned in `test_v6_strict_isolation_and_invalid_options`.
3. **Overlapping legato (`next_touch < off`, 72% of River RH) & sub-frame intervals crashing or forcing wrist drift** → pinned in `test_v6_event_timeline_and_overlapping_contacts`.
4. **Idle finger hitting ANOTHER finger's currently-pressed key masked by whole-hand `active_keys`** → pinned in `test_pairwise_contact_rights_catches_idle_hit_on_active_key`.
5. **CUDA Graph capture breaking or diverging from Eager across `refresh_every` & `EXACT_FULL`, or false early-stop when `rel_drop < 0`** → pinned in `test_v6_cuda_graph_eager_parity_and_early_stop`.

---

### Task 1: Diagnostic Audit Harness & Stage-3 Attribution (`press_depth` vs `damp_held_sway`)

**Files:**
- Create: `handoff-bundle/hand-solver/v6_audit.py`
- Create: `external/runs/v6-dev/run_stage3_isolation.py`
- Test: `handoff-bundle/hand-solver/test_v6_audit.py`

**Interfaces:**
- Produces:
  - `pairwise_penetration_events(m, poses, hs, sch, kb, *, threshold_mm=2.0, check_midframes=True) -> dict` (keyed by `(frame, side, finger, key)` with depth mm & surface class; uses pairwise `(finger, key, interval)` rights so idle fingers hitting another finger's active key ARE detected!)
  - `diff_penetration_events(before_events, after_events) -> dict` (`born`, `resolved`, `persisted`, `max_delta_mm`, per-side/per-finger breakdown)
  - `compute_motion_diagnostics(motion, *, ref_audit_script=True) -> dict` (L/R split, short vs long holds, strike/hold accuracy P50/P95/max, wrist whiplash & jerk, finger abd whip, extreme MCP, crossing frames, `audit_v6_plan.py` parity)
  - `check_risk_windows_mesh(motion, poses, hs, sch, kb, windows) -> dict` (real Natural 7 skinned mesh penetration on risk windows)

- [ ] **Step 1:** Write `test_v6_audit.py` asserting pairwise contact rights catch an idle finger dipping into a neighbor finger's pressed key, and `diff_penetration_events` accurately reports born vs resolved events even when net count is unchanged.
- [ ] **Step 2:** Implement `v6_audit.py` cleanly without modifying any legacy engine outputs.
- [ ] **Step 3:** Run `test_v6_audit.py` and run `external/runs/v6-dev/run_stage3_isolation.py` on identical River V5.1 post-Stage-2 poses to isolate `repair_large`, `press_depth`, and `damp_held_sway` contributions (`framesOver2Mm` born vs resolved), plus reproduce `river-v51.json` with `audit_v6_plan.py`.

---

### Task 2: Opt-In V6 Plumbing, Unified Allowlist & Strict Flag Isolation

**Files:**
- Modify: `handoff-bundle/hand-solver/motion_profile.py`
- Modify: `handoff-bundle/hand-solver/solver.py:190`
- Modify: `handoff-bundle/hand-solver/midi_note_plan.py:656, 664, 706, 734`
- Modify: `handoff-bundle/serve-viewer.py:428, 1080-1155`
- Modify: `handoff-bundle/hand-solver/keytyr-app.mjs:4274-4356`
- Modify: `handoff-bundle/hand-solver/studio.html:595-600, 1112-1142`
- Modify: `tasks/run-own-pipeline.py:60-72`
- Test: `handoff-bundle/hand-solver/test_engine_v6.py` (profile, isolation, Studio payload/validation tests)

**Interfaces:**
- Produces in `motion_profile.py`: `'v6'` in `VALID_ENGINES`, `IS_V6`, `PLAY_V6`, `FINGERING_V6`, `PLANNER_V6`, `ROUTE_V6`, `LOSSES_V6`, `STRICT_STAGE3_V6` (individually toggleable for ablations via `V6_ALLOWED_TOKENS`, failing loudly with `ValueError` on unsupported `KEYTYR_EXP` tokens or non-`'off'` `KEYTYR_TOUCH` under `v6`).
- Ensures `REST_V2`, `REST_V5`, `TORSO_SWAY`, `ULNAR_CAP_V2`, `SPLAY_CAP_V2`, `BAKED_SUSTAIN_MODE='auto'` are ON for `v6` while `PLAY_V2..PLAY_V5`, `ATTACK_DYN_V4`, `UNIFIED_ARTIC_V41` are strictly `False`.
- Validates `handEngine` / `performanceStyle` in `serve-viewer.py` BEFORE creating any files on disk; separates queue dedup & fixture metadata by `handEngine`.

- [ ] **Step 1:** Add profile isolation, invalid-option error, Studio allowlist, and queue-dedup tests to `test_engine_v6.py`.
- [ ] **Step 2:** Implement `motion_profile.py`, `solver.py`, `midi_note_plan.py`, `serve-viewer.py`, `keytyr-app.mjs`, `studio.html`, `run-own-pipeline.py` plumbing.
- [ ] **Step 3:** Run `test_engine_v6.py` + verify all legacy tests (`classic`, `v2`, `v3`, `v4`, `v4.1`, `v5`) pass 100%.

---

### Task 3: Stage 0 — Musical Fingering (`FINGERING_V6`) + Controlled Exp A vs V5.1

**Files:**
- Modify: `handoff-bundle/hand-solver/fingering.py:205-372, 460`
- Test: `handoff-bundle/hand-solver/test_engine_v6.py`
- Run: `external/runs/v6-dev/run_exp_a_fingering.py`

**Interfaces:**
- Produces: `FINGERING_V6` cost rules in `own()` and `trans()` (using `is_black(abs(yp))` for LH sign safety and smooth `five_fade` ramp), plus `refinger_window(notes, side, t_lo, t_hi, forbidden_choices)` helper for Stage 1→Stage 0 infeasible-set feedback!
- Preserves V2 stretch/tendon costs via `PLAY_V2 or PLAY_V6`.

- [ ] **Step 1:** Add synthetic & River-excerpt regression tests (both L and R hands: `G#5-E5-B4-G#4`, `A5->G#5` context at `02:45.4` vs `02:52.2`, chords allowing thumb-on-BK, `refinger_window` retry).
- [ ] **Step 2:** Implement `FINGERING_V6` + `refinger_window` in `fingering.py`.
- [ ] **Step 3:** Run **Exp A** (`V6 Fingering only` on legacy V5.1 solver) on River key windows (`00:39..45s`, `01:10..17s`, `02:42..56s`) and verify `01:13.7` + `02:52.2` improvements without breaking `02:45.4` or chord fingerings.

---

### Task 4: Stage 1 — `hand_anatomy.py` + Contact-Anchored FK-Verified `v6_planner.py` + Controlled Exp B

**Files:**
- Create: `handoff-bundle/hand-solver/hand_anatomy.py`
- Create: `handoff-bundle/hand-solver/v6_planner.py`
- Modify: `handoff-bundle/hand-solver/own_gen.py` (V6 planner hook + `_fit_chunk(v6_slice=...)` + post-`_fit_chunk` black-key homotopy re-check + `d['_v6_plan']` handoff; zero legacy V2/V4 wave injection in V6)
- Modify: `handoff-bundle/hand-solver/retarget_hthesia.py` (`v6_plan` pass-through + `metadata['v6Plan']`)
- Test: `handoff-bundle/hand-solver/test_engine_v6.py`
- Run: `external/runs/v6-dev/run_exp_b_planner.py`

**Interfaces:**
- `hand_anatomy.py`: `make_play_home(hs)`, `calibrate_fk_reach(hs, home_pose=None)`, canonical v8 constants (`PLAY_*`, `ANAT_ABD_*`, `PAIR_MIN/CAP_DEG`, `OCTAVE_CANOPY_DEG`, `TENDON_COUPLE_25`).
- `v6_planner.py`:
  - `V6Plan` dataclass with `.slice(a, b)` and `.stats`.
  - `plan_v6(sch, kb, H, times, vel, *, use_route=True, refinger_cb=None) -> dict[str, V6Plan]`:
    1. Event-timeline segmentation across all `(touch, on, off, end)` boundaries & active finger-set changes using moving key frames.
    2. Finger-led vs wrist-compensation test (check current wrist FK first before moving wrist).
    3. Real FK/IK-verified candidate scoring with Top-K (`K=3`) on high-cost/tight intervals + fast 2-pass L/R crowding/crossing resolution + Stage 0 re-fingering feedback hook when infeasible.
    4. Continuous C¹ `PchipInterpolator` wrist trajectory with time-normalized (`/s`) velocity/jerk guards & phrase-scaled chord weight sink (no blind `-6..-12 mm` on every dyad; overlapping impulses summed and travel-capped).
    5. **3-Route Black-Key Avoidance** per free interval (`stay_in_slot`, `withdraw_front`, `step_over`) with route-switch hysteresis, short-window (`<35 ms`) & held-neighbor guard, checking thumb + pad + all phalanges against moving key frames.
  - `verify_fitted_homotopy(hs, X_fit, v6_plan, kb, sch, times)` — re-checks fitted poses AFTER `_fit_chunk` and BEFORE GPU iter 0, re-routing any wrong-side finger before GPU optimization!

- [ ] **Step 1:** Add unit tests for FK reach asymmetry, overlapping legato event timeline (`next_touch < off`), finger-led vs wrist-compensation, 3-route black-key selection + post-`_fit_chunk` re-check, and Stage 0 infeasibility feedback.
- [ ] **Step 2:** Implement `hand_anatomy.py`, `v6_planner.py`, and surgical V6 hooks in `own_gen.py` & `retarget_hthesia.py`.
- [ ] **Step 3:** Run **Exp B** (locked fingering + V6 Planner & 3-Route vs V5.1 planner on identical fingering) on River key windows (`00:42.2`, `01:13.7`) to verify Stage 1 eliminates the `G#4` homotopy trap and `G#4` slingshot BEFORE Stage 2!

---

### Task 5: Stage 2 & Stage 3 — `v6_losses.py`, CUDA Graph Verification & Pairwise Strict Stage 3

**Files:**
- Create: `handoff-bundle/hand-solver/v6_losses.py`
- Modify: `handoff-bundle/hand-solver/gpu_refine.py` (surgical `PLAY_V6` hook: skip pre-iter-0 `FREE_SIGMA`/`calm_ref`/`air_leap`/`slant_masks`, populate `slot_black` + `a_free_pt`, `dip_free=True`, call `compute_v6_losses`, physical-unit mm early stopping with `rel_drop >= 0` guard, VRAM/graph-fallback telemetry)
- Modify: `tasks/run-own-pipeline.py` (V6 route: emit `[PIPELINE_STAGE 2]` skipped log, keep `_light_audit`, pass `strict_collision=True` & frozen `after_gpu` snapshot to `press_depth`, run per-stage `v6_audit` born/resolved diagnostics, call parameterized `slot_plan`)
- Modify: `tasks/refine-natural-contacts.py` (`strict_collision=True` pairwise per-frame `(finger, key)` rights across full `[a..b]` + borders + risk mid-frames, absolute ceiling + cumulative delta vs frozen `after_gpu` snapshot)
- Modify: `handoff-bundle/hand-solver/slot_plan.py` (parameterize `min_pen_mm=0.50`, `max_delta_deg=None`, `check_whip=False`; import `ANAT_ABD` from `hand_anatomy`)
- Test: `handoff-bundle/hand-solver/test_engine_v6.py`

- [ ] **Step 1:** Write tests for `v6_losses` CUDA Graph vs Eager numerical parity (including `refresh_every` & `EXACT_FULL`), forced mid-chord/mid-hold chunk seam parity, physical-unit early stop (`rel_drop < 0` never stops), and `press_depth(strict_collision=True)` cumulative delta & pairwise guard.
- [ ] **Step 2:** Implement `v6_losses.py`, surgical `gpu_refine.py` V6 branch, `refine-natural-contacts.py`, `slot_plan.py`, and `run-own-pipeline.py` V6 Stage 3 route.
- [ ] **Step 3:** Run full `test_engine_v6.py` + ALL 9 legacy test suites (`classic`, `v2`, `v3`, `v4`, `v4.1`, `v5`, `slot_plan`, `own_gen_travel`, `restrike_engines`).

---

### Task 6: Full Benchmarks, Ablations, Locked Held-Out Gate & Studio `1×` Blind A/B

**Files:**
- Create: `external/runs/v6-dev/run_v6_bench.py`
- Create: `external/runs/v6-dev/V6-REPORT-TH.md`
- Output fixtures in `handoff-bundle/hand-solver/runs-generator/out-hthesia/`: `studio-river-flows-in-you-v6.motion.json`, blind A/B copies, plus dev & held-out clips.

- [ ] **Step 1:** Re-time full River V5.1 on idle GPU (exact same machine) and bake full River V6 (`--engine v6`, Auto-fix OFF); run `audit_v6_plan.py`, `v6_audit.py` (including real N7 mesh check on risk windows `00:42.2`, `01:13.7`, `02:45.4`, `02:52.2`), and single-factor ablations on any uncertain V6 component.
- [ ] **Step 2:** Run 7-song Dev suite (`titanic_hard`, `fujii`, `mozart`, `liszt`, `schubert`, `conan`, `onlymonday`) comparing V5.1 vs V6 on identical MIDIs (Auto-fix OFF).
- [ ] **Step 3:** Run the **3 locked unseen held-out songs** (`unseen_sparkle`, `unseen_aot_call_of_silence`, `unseen_jaychou_dandelion`) ONCE at the final gate — no tuning after seeing results!
- [ ] **Step 4:** Open real KEYTYR Studio (`http://127.0.0.1:8000`) with Natural 7 (distracting VFX off) to inspect River V6 vs V5.1 at `1×`, generate randomized **Blind A/B** Studio links (with answer key saved separately), and write the concise Thai report + full `V6-REPORT-TH.md` covering both wins AND regressions/limitations.
