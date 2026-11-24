# Reference rig measurements

These JSON files measure the existing local Concert Creator exports. They are not newly authored hand models, and their source-derived measurements remain local study material.

Each file includes its source GLB's SHA-256 so changes to the reference asset can invalidate calibration and motion caches.

Rebuild from the project root:

```powershell
& ./.venv-audio/Scripts/python.exe handoff-bundle/measure-hand-rig.py
```

`reference-hand-rig.json` records both wrist bones, ten finger chains, their parent names, local matrices, positions and twenty pivot-to-pivot lengths. The last joint has no explicit fingertip marker in the GLB. Its length to the contact pad, collision radii, anatomical axes and joint limits are deliberately `null`, not guessed. The browser currently estimates tips from weighted skin vertices; that heuristic is not a calibrated pad or collision surface.

The stored pose precedes the browser's seated retargeting and insertion of virtual forearm pivots. Bone lengths can help build an adapter; copying the exported world pose directly into the running browser will not reproduce the current seated rig.

`reference-keyboard.json` records all 88 keys' local bounds and rest transforms. It also gives a source-to-canonical matrix: +X from bass to treble, +Y up, +Z toward the player. The rotation has determinant +1. This is a proposed solver coordinate conversion, not a change to the currently rendered scene. Bounds are conservative boxes; they do not describe white-key notches or certify collision-free contact. Key travel, pivots and contact regions still need calibration.

Assertions validate the joint chains, finite positive segment lengths, MIDI 21–108 coverage, transform handedness and low-to-high X order. These checks do not validate human anatomy, skin deformation or piano playing quality.
