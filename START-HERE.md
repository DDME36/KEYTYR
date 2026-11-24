# START HERE — project map (written 2026-11-15)

Goal: upload a MIDI → two hands play it on a keyboard (top view, local, exportable). Plan and live progress: `tasks/MASTER-PLAN.md` and `tasks/MASTER-PLAN-LOG.md` (newest entry first).

## What to read, in order
-3. **Standard engine (2026-11-20)**: every MIDI upload in the app (KEYTYR, `hand-solver/studio-app.html`) runs OUR engine:
    `own_gen.py` -> `tasks/travel-weight.py` (calm fingers, steady holds, collision guard) -> `tasks/refine-natural-contacts.py`
    (`tasks/run-studio-rebake.py --engine own`, the default). Measure changes on 8 songs with `tasks/standard-bench.py TAG --calm`;
    full check of any take: `hand-solver/eval_take.py NAME`. Hand-thesia (`--engine handthesia`) is local-only (no licence).
-2. `tasks/OWN-GENERATOR-DESIGN-2026-11-17.md` — **current direction (2026-11-17)**: our own generator `hand-solver/own_gen.py` (no outside motion). Results in `tasks/DIRECTION-2026-11-15.md`, last sections.
-1. `tasks/ARCHITECTURE-REPORT-2026-11-16.md` — analysis and the new direction (real motion source + position fit + light contact fix); in Thai.
0. `tasks/NEXT-PLAN-2026-11-15.md` — **the current plan**: state, open problems, work packages P0-P7, targets, lessons.
1. `tasks/MASTER-PLAN-LOG.md` — what was done last, results, next steps (**newest = top**).
2. `tasks/MASTER-PLAN.md` — goals S1–S6, formulas, thresholds, work packages.
3. `tasks/CLAUDE-WORK-OWNERSHIP.md` — who owns what (Claude: `hand-solver/`; Codex: rig/GLB, keyboard data, workshop UI, audio, export).

## Current (use these)
| What | Where | Made by |
|---|---|---|
| Procedural hand-motion generator (the current approach) | `handoff-bundle/hand-solver/gen/generate.py` (+ `motion.py` hook, `fingering.py`, `midi_io.py`, `run_midi.py`) | Claude (step G clearance code: Codex) |
| Fixtures (22 test passages) and runner | `hand-solver/fixtures.py`, `run.py`; gate table `check.py` | Claude / Codex (`check.py`) |
| Rig, FK, metrics, keyboard | `hand-solver/rig.py`, `metrics.py`, `keyboard.py`, `solver.py` | Claude |
| Hand model v7 + keyboard layout v2 | `handoff-bundle/hand-workshop/blender-v7/`, `keyboard-layout-v2.json` | Codex |
| Viewer for solver output | `hand-solver/viewer.html` (`?out=runs-generator/out-gen-v15&fixture=chord-white`; server: launch config `piano-viewer`, port 8000) | Claude/Codex |
| Latest generator results (all 22 fixtures) | `hand-solver/runs-generator/out-gen-v15/` | Claude |
| First real song (Titanic, first 60 s) | `hand-solver/runs-generator/out-midi/titanic-60s.*` | Claude |

## Generator run history (`hand-solver/runs-generator/`, all Claude, oldest → newest)
`out-gen` (first run) → `out-gen-reach-search` → `out-gen-fast` (speed-ups) → `out-gen-v2` … `out-gen-v15` (each version = one change, described in the log entry of the same day). Named variants (`-ms`, `-pitch`, `-mixed`, `-fc6`, `-fc8`, `-free-finger`, `-gap-*`, `-idle-lift`, `-release-lift`, `-batch-fk`, `-plan-check`) are single experiments; `*-run.log` are their console logs. Only `out-gen-v15` and `out-midi` matter now; the rest can be deleted when disk space is needed.

## Old (optimizer approach, 2026-11-08 … 11-11; kept for reference, do not build on)
- `hand-solver/solver.py` optimizer path, `out/` (baseline results the old viewer showed), `out-trajectory-qp*`, `out-replay*`, `out-bounded-smooth*`, `out-regression-*`, `out-stage-diagnostic-v1`, `out-travel*`, `out-anticipation`, `out-scale-smooth-review`, `out-trial`; scripts `trajectory-*.py`, `trial-*.py`, `resume-*.py`, `finish-*.py`, `replay-slip*.py`, `compare-replay*.py`, `summarize-stage-diagnostic*.py`, `stability.py`; docs `CODEX-CONTINUATION.md`, `EXPERIMENTS-2026-11-11.md`, `NEXT-EXPERIMENT-PLAN.md`, `EXPERIMENT-MANIFEST-2026-11-11.json`, `review-2026-11-11/`. Made by Codex (some by Claude). Not moved because the viewer's `?qp` modes and those scripts use these paths.
- `tasks/archive-trials/` — 9 wrist/pose trial scripts (Codex). `tasks/logs/` — console logs of Codex's step-G runs (`PROCEDURAL-*.log`).
- `tasks/QUOTA-PAUSE-2026-11-11.md`, `tasks/GOAL-QUOTA-POLICY.md`, `tasks/claude-consultation.*`, `tasks/plan.md`, `tasks/todo.md`, `tasks/hand-motion-*.md` — older planning notes; superseded by `MASTER-PLAN*.md`.

## Other parts of the project (not touched by the hand solver)
`handoff-bundle/hand-workshop/` (web workshop, models v2…v7, audio phrases) · `piano-audio/`, `piano-hands/`, `character-*`, `finger-sim/`, `UnityPreview/`, `extracted/` (game assets) · `build-blender-hands*.py` (rig builders v1…v7; v7 is current) · `HANDOFF.md`, `handoff-bundle/*.md` (hand-over docs from 11-07…11-11: `LATEST-HAND.md` for the rig, `CURRENT-STATUS.md`/`HANDOFF.md` describe the older optimizer state).

## Not done yet (short)
Real-song quality (Titanic 60 s: 62/207 notes within 1.5 mm, hands overlap 46 mm), speed (≈70–570 ms/note vs 40), glissando, full-song run, eye check of all fixtures, wiring generator output into `hand-workshop`.

- GPU trajectory refine (Claude, hand-solver): `handoff-bundle/hand-solver/gpu_refine.py`, used by `retarget_hthesia.py --refine` (needs `.venv-gpu`, torch CUDA). Results and numbers: `tasks/DIRECTION-2026-11-15.md`.

- Diagnostics for the GPU refine: `handoff-bundle/hand-solver/diag/` (`ref_eval.py`, `tipdiag.py`, `crossings.py`, `hf.py`).
