# Next experiments: identify where rough motion enters the trajectory

Prepared 11 November 2026 after reviewing the external proposal and current source. This is a plan, not a completed experiment or authorization to mark motion quality accepted. The user cleared the previous Goal; no new Goal has been created.

## Evidence and current limits

- The shared j1000 weight trial and uniform objective-scale trial do not establish acceptable natural motion. Both have substantial octave motion regressions despite improved physical verdicts.
- Current scaled-run artifacts include fourteen reports. The comparator has thirteen numeric pairs because the j100 control has no chord-shapes report. A missing control result must not become an inferred pass or improvement.
- Repeated has arm/wrist rotational regressions with zero feasibility repair. Its mechanism cannot be explained by repair alone.
- Octave, chord-mixed and locked-finger have time-limited inner solves and large repairs in the scaled run. L-infinity repair does not directly penalize temporal oscillation, but its causal contribution still needs measurement before/after repair.
- backtrack() checks nonlinear constraint violation, not temporal objective reduction. This permits a physically improving step with worse smoothness. It is not automatically a bug: an infeasible trajectory may require temporary motion-cost increases to recover feasibility.
- COMPLETION.json still says waiting-workers although the recorded workers were absent at the latest inspection. Use process state, actual reports and hashes; do not infer that work is live from this stale status file or silently infer exit codes.

## 1. Instrument the failure, using isolated diagnostic outputs

Use octave and chord-mixed for repair-related failures; repeated as a no-repair control; chord-shapes for repair runtime/failure. This subset diagnoses mechanisms only, never certifies a shared change.

Capture one relevant QP problem per case with enough data for exact replay: sparse A and b, current/reference trajectory, bounds, time grid, UNIT/DOF names, objective parameters, primary LP solution/slack, raw and clipped QP step, repaired step, accepted alpha and adaptive sample times. Record source/input/asset hashes and solver settings. Preserve the fixture's contact schedule and anchors.

Measure the same quantities at current, raw QP, clipped QP, repaired and accepted trajectories: first-tier violation, physical constraint violations after nonlinear evaluation, total and per-DOF temporal cost, per-joint p95/max jerk, wrist/forearm-root motion and wall time. Also retain residuals and solve status. The saved secondaryCost currently describes the QP output, not the repaired/accepted trajectory; compute those costs explicitly.

Decision: identify whether the large motion increase starts in the inner QP, clipping, repair or accepted update. Do not replace repair based only on correlation. Reuse existing checkpoints to reach the failing region rather than repeating raw IK.

## 2. Test one repair change on identical captured problems

Compare the current L-infinity repair with the proposed minimum convex blend toward the existing primary LP solution. Change no objective weights, schedule, physical tolerances or rig. Confirm the LP point is actually within linear/bound tolerances before using it.

Record blend beta, residuals, objective and derivative changes. A beta near one can restore the rough primary LP trajectory; linear feasibility does not prove nonlinear collision freedom or natural motion. Keep the nonlinear checks. Do not claim sub-millisecond runtime without measurement.

Tests: already feasible candidate, one/multiple violated rows, beta approaching one, invalid/inexact LP point, finite bounded output, and preservation of the first-tier bound. Replay identical matrices with recorded iteration budgets and safety time limits. Separate algorithmic quality from a time-limit-induced incomplete answer.

If blending retains severe roughness, reject it and evaluate a repair objective that explicitly includes temporal cost, or an acceptance rule distinguishing feasibility recovery from smoothing. Do not unconditionally reject every motion-cost increase while the trajectory is infeasible.

## 3. Run the winning shared candidate on all fourteen fixtures

Start from original out/ inputs with the same ten-iteration recipe, fixture membership, assets and physical thresholds. Keep experimental output isolated. Use j100 as the common numeric control where it exists; evaluate chord-shapes independently against its absolute criteria and original input since j100 failed.

Acceptance checks:

- Fourteen unambiguous outcomes; all fourteen reports are required before claiming full numerical coverage. Explicit solver failure remains failure.
- Previously passing physical cases retain their passes; assess expected infeasibility separately from playable cases.
- Inspect angular DOFs, wrist and exported forearm-root motion, both p95 and peaks. Distinguish small numerical drift from material regressions and record both. Pooled jerk alone is insufficient.
- New physical passes cannot compensate for a major jerk/arm regression. Repair beta, residuals, timeouts, iteration counts and complete runtime remain visible.
- Preserve MIDI timing, velocity, assignments, rig and anchors for this repair-only candidate.
- Agent reviews playback of every fixture at normal and slow speed, top and side, especially touch/release and note transitions. Playback and metric evidence must both support adoption.

For surprising results from time-limited solves, repeat the affected control/candidate pair under matched resources or replay saved matrices before attributing the difference to the algorithm. Do not promise bitwise equality from wall-limited runs.

## 4. Separate remaining mechanisms into later candidates

1. Per-joint temporal weights: target arm/wrist using DOF names, including wrist_flex and wrist_dev (indices 6 and 7), and assess repeated first. A small named weight sweep is a hypothesis, not anatomical calibration. A selected shared change still needs all fourteen fixtures. If weighting merely shifts the problem, evaluate an explicit forearm-root Cartesian temporal cost.
2. Continuous release constraints: test repeated/scale transitions, expand the lateral contact region according to available travel and the next target, and verify that the final funnel boundary does not introduce a new jump. Do not assume a fixed 15 mm radius fits all jumps.
3. Travel scheduling: integrate the existing tested short same-finger allocation as its own candidate. Preserve MIDI on/off and velocity while updating physical touch phases consistently. Reuse trial-travel.test.py; rerun all fourteen motions. The other thirteen schedules being identical does not guarantee identical time-limited solver outputs.

Keep the finite-difference representation during these experiments. Revisit spline dimension reduction, slack reformulation, row equilibration or another QP method only if the captured problems establish the need. Do not discard near-parallel rows across different contact modes without proving equivalence. Do not add large slack penalties or divide temporal operators by powers of dt without consistent unit/weight analysis.

## Deliverable after each candidate

Save recipe/hash manifest, raw outputs and failures, complete comparison, a brief accept/reject decision, and the next hypothesis. Do not replace main-viewer motions until physical and motion assessment succeeds. No speed or naturalness claim can rest on physical-pass counts alone.
