# Claude Code read-only consultation

No implementation or edits were requested or performed by Claude in this consultation.

## Codex follow-up

The consultation completed; the CLI used `claude-sonnet-5-5` according to its response metadata. Its answer below is preserved as received. The temporary console print failed on a Windows character encoding after both response files had been saved; the saved JSON was validated as a successful response. No second model run was needed.

Accepted and added to the brief: explicit L/R chirality, quaternion frames, pad normal/radius, moving key-local contacts, ownership of note IDs, stateless seek, interpolation continuity, and a separate module for Claude's first implementation.

Adjustments to Claude's suggestions:

- Press must be prepared before MIDI note-on and reach the sound-trigger pose at note-on. Starting the entire press after note-on would delay visible contact relative to audio.
- A renderer-free solver can reuse existing Three.js math without creating a WebGL renderer. Writing new vector/quaternion utilities is not a requirement.
- Research dependencies differ: RoboPianist uses simulated robot hands/MuJoCo rather than requiring MANO. PianoMotion10M/S2C and Tipiano have different inputs and pipelines. The grouped research paragraph below is not an assertion that every project shares all those dependencies.
- Round A proves integration and timing only. Unmeasured joint/collision data must remain explicitly unchecked; naturalness and collision claims require later calibration and tests.

## Claude response

**Nothing has been implemented in this consultation. I used Read and Grep only and made no edits or commands. Nothing below was benchmarked.**

**1. Bootstrapping and what a new rig must measure**
- The existing rig can bootstrap solver work. Use `character-female.glb` for plumbing: fixtures, note-to-contact flow, trajectory sampling, trace and metrics, and round-trip tests of the data contract.
- It cannot validate comfort, collision, joint limits or skin quality. The calibration README says pad offsets, collision radii, axes and limits are `null`.
- The current tip is a heuristic. `readTipOffsets` averages the top 10% of vertices along the bone axis, falling back to 0.9 times the last bone's length.
- `index.html:500` scales the neutral z by 0.83 or 0.85. That is a hand-tuned fudge, so don't treat it as a measurement.
- The stored pose is pre-retarget, with no virtual forearm pivots. Only bone lengths transfer.
- A new rig must provide:
  - Per-DOF local axes, sign convention and limits, with provenance for each.
  - Explicit tip and pad points: an offset in the distal frame, plus a pad normal and pad radius.
  - Capsule radii per phalanx and palm, and the allowed contact pairs.
  - The wrist and forearm chain with twist bones. Say which are control DOFs and which are skin-only.
  - Thumb CMC, MCP and IP axes.
  - Key geometry: pivot, axis, travel, and a contact region (white-key notches, black-key tops). The README says the 88 bounds are conservative boxes.
  - A rig revision hash.

**2. Technical mistakes and missing contract points**
- **Axes.** The brief says "+Z toward the player", with the key front edge near the player. The README's source-to-canonical matrix is also marked proposed. Add the following:
  - A convention test: key 21 has the lowest x, and the front edge has the largest z.
  - Per-hand mirroring. The code uses `inv = L ? -1 : 1` and a shared `FA`/`SA`. State whether the L rig is a mirrored copy or a separate chirality, and how the quaternion sign is handled.
  - Whether `[x,y,z,w]` quaternions apply to the parent's frame, and the order in which twist composes.
  - The finger-axis definition. The existing code derives it as `position.normalize().applyQuaternion(inv(q))`, which assumes the bone points along its child.
- **Contacts.** The contract lacks these points:
  - Which key surface point counts. It should be a key-local point with an allowed region.
  - Whether press depth means the key surface moves down. Contact then becomes a time-varying target rather than a static one.
  - Phase boundaries as times. Suggested defaults: approach ends at `on − pre`, press runs from `on` to the bottom of travel, hold runs until `off`, and release runs after `off`.
  - What happens to a finger that is held while the hand moves. The contact must stay fixed or sliding is bounded.
  - Same-key repeats and finger substitution on one key.
  - Pedal-independent release.
  - The existing code uses smoothstep timings (`t−0.18` to `t−0.045`, release `end` to `end+0.085`) that are hard-coded and tied to the renderer's `now`. These must become explicit parameters.
- **Interpolation.** Specify these points:
  - Interpolate quaternions with slerp/nlerp, and keep them hemisphere-continuous. Keep the shortest-path sign.
  - Don't smooth joint angles after solving contacts, because that moves the tips off the keys. Re-project or re-solve the contact frames, or interpolate in a representation where contacts are constraints.
  - Make `sampleMotion(t)` stateless. The current `wristPosition[side].lerp(goal, 1 − exp(−24 dt))` is a stateful low-pass filter. It depends on frame rate and on seek history, which breaks the brief's requirement for identical seek results.
  - Define the keyframe/spline type and its C1 continuity at chunk seams.
- **Smaller gaps.**
  - The rig has no explicit hand-to-hand collision, so crossing hands is untested.
  - The brief doesn't say who owns the conversion from MIDI to note IDs.
  - Cache keys should include the solver version.

**3. Proposed first scope for the solver owner (Round A)**
- Write a renderer-free module, e.g. `hand-solver/` with `planFingering`, `solveMotion` and `sampleMotion`. It would use plain arrays and typed arrays only, and take no THREE.js dependency (own quaternion and vector utilities).
- Include the following:
  - A schema validator for the inputs, which fails loudly.
  - A lift of the existing Viterbi planner behind the `assignments` contract, with a locked-finger infeasibility status rather than silent changes.
  - A two-bone analytic IK per finger, replacing `aimFinger`, with a wrist-fitting pass that is a pure function of time.
  - Phase and contact output.
  - A diagnostics emitter that reports contact error, reach violations and per-stage timing.
- Fixtures: a single note, a chord, a scale, and idle, as JSON golden files, plus a seek-equals-play test.
- Leave penetration and joint-limit values as `null`/unchecked, flagged in diagnostics. Don't invent limits.
- Deliver a list of the missing calibration data, as the brief requires.

**4. Libraries versus learned models**
- **Practical, reusable ideas.**
  - The existing DP/beam/Viterbi planner, plus the HMM fingering work as a comparison. Check its license first.
  - SciPy `least_squares` as an offline reference for joint multi-contact solving. It handles bounds only; collisions must be penalty residuals plus a post-check.
  - Mink/MuJoCo only as an optional experiment in a separate environment.
  - For web delivery, write a small hand-rolled Gauss-Newton or damped least-squares solver in JS, baked in a Worker.
- **Research only.** PianoMotion10M, S2C, Tipiano and RoboPianist need MANO or PyTorch, are audio-conditioned or RL-based, and don't give hard contacts. Use them for inspiration only. Their licensing for data and weights (including MANO) needs checking separately. I made no claims about their speed or quality.
