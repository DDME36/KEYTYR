# Hand workshop: blender-hands-v7

## Solver continuation checkpoint, 11 November 2026

User review: visible shake is not accepted. Work is refocused on motion smoothness before arbitrary-MIDI expansion. “Pass” in existing reports refers to contact/timing/collision/limits/seek checks and does not certify naturalness. See the latest continuation for the reported legacy replay thumb jump, current QP comparison, explicit viewer warnings and active scale review.

The main workshop now supports six cached hand/audio phrases through “เพลงสั้นพร้อมท่ามือ”. Hands and baked key hinges follow the audio score clock, including video export. Source hashes are checked; changing songs clears cached hands and restores manual posing. Browser pose/seek/stale-source checks, audio regression and a 720p cached-hand export passed. Arbitrary imported MIDI still has audio/keys only. Fresh full-corpus QP finished with 13 reports (11 passing) and one solver error; checkpoint recovery is in progress. See the current continuation for exact jobs and failed experiments.

Latest QP status: [CODEX-CONTINUATION.md](hand-solver/CODEX-CONTINUATION.md). Six selected variants (chord-white, chord-mixed, left-hand, octave, locked-finger, chord-shapes) pass all existing verdicts with lower temporal acceleration/jerk than baseline. Locked-finger changes its physical touch/press ramp while preserving MIDI on/off/velocity and assigned finger. Each preview file records its source; this is not one uniform full-corpus release. The experimental preview is `hand-solver/viewer.html?qp&fixture=chord-white`; its browser playback/seek/error checks pass. The independent full fourteen-fixture run is still in progress in `hand-solver/out-trajectory-qp-v6-all/`. Do not substitute the pilot count for a full-corpus result or interpret selected stills as approval of natural motion. The guarded replay description below is historical.

Codex is continuing Claude's solver work at the user's request. Read [the experiment ledger](hand-solver/EXPERIMENTS-2026-11-11.md) and [the full guarded comparison](hand-solver/out-replay-safe/COMPARISON.md). All fourteen guarded replay fixtures were checked: six pass all existing contact/collision/timing checks versus four in the baseline, with no previously passing verdict becoming failing. However angular acceleration/jerk worsen substantially, so this is an isolated contact-quality experiment, not a natural-motion production release. Original production motions remain in `hand-solver/out/`. Early-first-note anticipation was tested separately and rejected for its collision/slip/acceleration tradeoff.

Open http://127.0.0.1:8000/handoff-bundle/hand-workshop/ . The viewer loads v7 and workshop-keyboard-v2. Previous asset revisions remain available.

Thumb bone rest bases now align with the anatomical lateral nail direction (approximately 85-90 degrees of bone roll change). The source thumb skin already faced laterally, so it is not twisted a second time. Flexion approaches the little-finger side. Palmar abduction has its own axis in hands[side].fingers["1"].abduction, with limits [-15,45] degrees. cmcRoll remains [-35,35] degrees relative to the new rest basis. Compose qRest * qFlex * qAbduction * qRoll.

Overlay nail meshes and misplaced beds are removed. Integrated nails use the actual hand surface, a 0.1 mm crown and a roughness mask. Mesh count changes from twelve to two. Palm line normals fade, misplaced thumb-web creases are suppressed, and forearm color variation is reduced. Close-up texture detail remains limited; this is not a claim of photorealism.

Build with handoff-bundle/build-blender-hands-v7.py using Blender. Run hand-workshop/verify-blender-v4.py and verify-thumb-v7.py in the saved v7 scene. Native/GLB deformation matches within 0.001 mm over six poses. Independent CMC/MCP/IP flexion and CMC abduction direction checks pass on both hands. Combined-pose contact and piano collision still require solver recalibration and new motion caches.

Skin uses CC0 MakeHuman young_lightskinned_female_diffuse.png, transferred through original UVs. Source archive, SHA-256 and license records are retained in source-makehuman/. It is third-party artwork, not painted from scratch. No Concert Creator texture pixels are used in authored assets. The separate original-reference option loads the extracted model for comparison only.

The rig retains 34 bones and 14 morph correctives per hand. Apply relative morph positions before linear blend skinning. Use the revision manifest for axes, smoothstep angle ranges, normal-map masks, and the updated thumb pad and nail landmarks. Collision dimensions remain estimates, not measured anatomical calibration.

Local MIDI playback, pedal, WAV and MP4/WebM export remain documented in ../piano-audio/README.md. Five selected cached phrases now animate hands with the local audio transport and exact baked key angles. Other MIDI imports still play audio/keys only. Workshop, audio and cached-hand video-export checks passed; see the latest solver experiment ledger.

## Historical status

# Current local preview, 8 November 2026

The hand workshop defaults to `blender-hands-v6` and `workshop-keyboard-v2`. Open `hand-workshop/blender-v6/piano-hands-v6.blend` for the native study. V6 revises the nail plates, adds palmar creases and regional skin color, and improves underside inspection lighting. It retains 14 joint-volume targets per hand and dynamic wrinkle normals. Both 17-bone skeletons and CMC roll match v3. `verification.json` records native/GLB deformation checks; `nail-verification.json` records rest-pose plate seating and topology checks. Visual parity with the reference has not been achieved or approved. Solver recalibration against this surface remains pending. See `tasks/CLAUDE-WORK-OWNERSHIP.md` for revision and collision contracts.

V6's final albedo uses the separately sourced CC0 MakeHuman skin, transferred through original UVs by `apply-cc0-hand-skin.py`. This is not newly painted-from-scratch artwork. The archive member, license record and SHA-256 are retained in `hand-workshop/source-makehuman/`; no Concert Creator texture pixels are used. Close-up detail remains limited by the source texture resolution.

The hand workshop now also has a separate local Salamander engine: three recorded velocity layers, independent CC64 channels, moving keys, MIDI import, pause/seek/speed/volume, attributed WAV export and frame-based MP4/WebM export. The bank and runtime libraries are local. Frame/audio export, cancellation and internet-isolated browser operation were checked in Edge. See `piano-audio/README.md` for credits and limits. A real 720p/60-frame MP4 example is in `piano-audio/examples/`. Hands in these exports remain inspection poses until Claude's solver is integrated. No hand-solver files were edited for this work.

Run `start-viewer.bat`, then open `http://127.0.0.1:8000/handoff-bundle/character-piano/`. The lower-right studio panel contains the scene/character selectors and production tools.

Implemented and checked in Edge

- Six complete character exports with original material slots, shared skeletons, seated retargeting, and a three-scene selector for Baroque, Neo Piano, and Mechanical Room.
- MIDI file playback, sustain audio, original piano samples, individual Baroque hammers and dampers, pedal/ankle animation, overhead and first-person MIDI views, timeline scrubbing, and A–B repetition.
- CSV-style note editing and transposition with input validation, plus MIDI export.
- WebM canvas capture with an Opus audio track, and JSON export of joint quaternions, frame timing, and fingertip-to-key errors.
- Local Basic Pitch audio-to-notes transcription, checked with a three-second C4 audio fixture. Audio is processed on this computer. The model can split sustained notes and produce false or missing notes.
- Web MIDI input with note-on/off, sustain, device changes, and export of the recorded performance. Tested with simulated MIDI messages. Physical-keyboard latency is unmeasured.

Remaining limitations

- Hand posing is generated by our own solver. Some reaches and transitions still look unnatural, and there is no complete collision solver. The original application's server-generated hand trajectories are absent.
- Clothing can clip at joints. The web materials approximate Unity's custom shaders. The Baroque mechanisms have more complete animation than the other two environments.
- The UnityPreview project has a glTF scene viewer and an import check, but verification stopped before compilation because this machine reported `No valid Unity Editor license found. Please activate your license.` Browser music playback and the latest solver have not been ported into that viewer.

Validation commands from the project root

```powershell
node handoff-bundle/piano-hands/tests.js
node handoff-bundle/finger-sim/solver.test.js
python handoff-bundle/natural_fingers.py
node handoff-bundle/character-piano/playback.test.cjs
node handoff-bundle/character-piano/library.test.cjs
node handoff-bundle/character-piano/studio.test.cjs
python handoff-bundle/analyze-joints.py <joint-trace.json>
```

The browser tests require the preview server. The studio check also requires the audio environment described in `character-piano/README.md`. `export-preview-stage.py` rebuilds both the stages and complete character library from the original installed data. Original-derived assets remain local study material.
