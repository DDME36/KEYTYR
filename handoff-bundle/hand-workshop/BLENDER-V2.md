# Blender anatomical hand study, version 2

This page records the frozen baseline for the existing hand solver. The workshop now opens `blender-v3/piano-hands-v3.blend` assets with `keyboard-layout-v2.json`. The build commands below now produce the newer revisions; existing v2 assets and the v1 layout remain at their original paths. See `tasks/CLAUDE-WORK-OWNERSHIP.md` for the new collision and contact data.

Open `blender-v2/piano-hands-v2.blend` in Blender. Frame 1 shows the base pose; frame 40 a relaxed flex test; frame 80 a piano-ready flex test; frame 120 a larger finger curl. These are inspection poses, not MIDI-generated or collision-constrained piano performances. The right hand is selected when the file opens. The editable anatomical quad cage and Subdivision Surface modifier are retained.

The model adapts the MakeHuman hm08 anatomical base mesh and default skin weights, released as CC0. Source files, source URLs, SHA-256 records and original license text are preserved in `source-makehuman/`. See the upstream [asset license](https://github.com/makehumancommunity/makehuman/blob/master/LICENSE.ASSETS.md) and [license summary](https://github.com/makehumancommunity/makehuman/blob/master/LICENSE.md). This is a base-mesh adaptation, not a hand sculpt made entirely from scratch and not a Concert Creator model.

Changes made for this project: isolate and close the partial forearms, orient both hands for the piano camera, build a compact 34-joint rig, map and normalize source weights, add fitted nail surfaces and subtle free edges, create/bake skin color materials, add editable flex tests, construct a new 88-key inspection keyboard and studio lighting, and export the hands plus their rest-frame geometry to GLB/JSON.

The web inspector is `http://127.0.0.1:8000/handoff-bundle/hand-workshop/`. It defaults to the Blender pair. The old procedural model and original Concert Creator hand are separate comparison choices. The current `character-piano` MIDI player still uses its existing character rig; this study has not replaced it.

The inspector reads `keyboard-layout.json` for its new keyboard geometry. The same descriptor supplies Python with key collision boxes, contact regions, rest/down matrices and authored hinge/travel values. Rebuild it using `python handoff-bundle/build-keyboard-layout.py`. Keys now animate with the separate local MIDI/audio player; hand motion is still manual. See `piano-audio/README.md` for playback and frame-based export.

Rebuild using the installed Blender executable, from the project root:

```powershell
& 'C:/Program Files/Blender Foundation/Blender 5.2/blender.exe' --background --factory-startup --python-exit-code 1 --python handoff-bundle/build-blender-hands.py
```

Verify the native rig and exported weights:

```powershell
& 'C:/Program Files/Blender Foundation/Blender 5.2/blender.exe' --background handoff-bundle/hand-workshop/blender-v2/piano-hands-v2.blend --python-exit-code 1 --python handoff-bundle/hand-workshop/verify-blender.py
node handoff-bundle/hand-workshop/preview.test.cjs
```

The native material includes subsurface scattering and micro bump. The GLB carries baked color maps and approximate PBR materials; browser lighting and appearance differ from the Cycles render. The glTF exporter limits influences to the four largest and normalizes them. The verification checks those exported weights explicitly. Finger axes come from the exported rest transforms; animation must compose relative to the rest quaternion, not overwrite it with an identity-based rotation.

`hands-v2.rig.json` includes measured segment lengths from the adapted skeleton. Collision radii, pad offsets and angular bounds remain initial estimates requiring calibration. Thumb opposition, tendon motion, skin creases under bending, self-collision and piano contact still need work. The study demonstrates a better anatomical foundation and editable Blender file; it is not a claim of finished realistic motion.
