# Hand motion handoff

For Claude Code's assigned scope, rig requirements, motion interface, and staged acceptance checks, start with [the detailed brief](../tasks/hand-motion-brief.md). [Research notes](../tasks/hand-motion-research.md) distinguish reusable IK tools from research motion models and record a narrow fingering baseline. A new hand mesh needs recalibration and contact solving; copying the old quaternions alone is not sufficient.

The web-first rebuild plan and proposed solver contract are in [tasks/plan.md](../tasks/plan.md), with acceptance checks in [tasks/todo.md](../tasks/todo.md). These are planned interfaces, not implemented APIs. Agree on units, key collision geometry, and the new hand rig before replacing the current solver. Keep physical note-off separate from pedal-extended sound duration. The existing trace uses actual frame timing; fixed-step motion sampling remains planned work.

The preview and MIDI player are assembled in `character-piano/index.html`. Run `start-viewer.bat`, then use `?view=first-person` or `?view=roll`. Append `&t=<seconds>` to inspect a fixed point in the demo. The studio panel now exports joint traces, and `analyze-joints.py` measures them with Python. See `CURRENT-STATUS.md` for the complete feature and verification status. The extracted assets stay local.

## Current motion

- `piano-hands/fingering.js` assigns fingers and divides wide chords between the hands. `piano-hands/hands.js` supplies per-finger approach, press, and release cues. The 3D page uses `fitWrist`, `placeArm`, `fingerPoint`, and `aimFinger` to pose the rig.
- The preview defaults to `character-female.glb`, a complete body/outfit export with the original material slots. It supports five other complete rigs. The separate `4317_SkinnedHand.glb` uses `joint1`–`joint24`; it needs a verified joint map before retargeting. The source application's per-song hand trajectories are unavailable in the extracted data.
- `natural_fingers.py` checks the generic finger solver. It does not measure the skinned 3D rig or contact with keys.

## Python measurement plan

1. Capture the actual browser rig at a fixed 120 Hz, including song time, assigned pitch, key top, fingertip point, and local quaternions. Record shoulder, elbow, forearm twist, wrist, and all finger joints for both sides. Compare the same traces before and after each change.
2. Measure fingertip alignment at note-on, signed height above or below the key during the hold, and contact timing relative to MIDI. Report median, 95th percentile, and worst case in millimetres or milliseconds. A point at the target does not guarantee the mesh clears the key.
3. Compute joint angular velocity, acceleration, and jerk from quaternion differences with consistent quaternion signs. Check joint limits and count overlaps between fingers and between fingers and keys. Review playback video for visible snaps and awkward wrist turns.
4. Cover isolated white and black keys, repeated notes, scales with thumb crossings, mixed chords, octave spans, and wide jumps. Include `[48, 60, 64, 67]`, `[43, 59, 62, 67]`, and `[49, 61, 65, 70]` as comparison chords. Measure sustained audio separately from physical key presses when using CC64.
