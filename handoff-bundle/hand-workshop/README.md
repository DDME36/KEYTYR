# Hand workshop: blender-hands-v7

Open http://127.0.0.1:8000/handoff-bundle/hand-workshop/ . The viewer loads v7 and workshop-keyboard-v2. Previous asset revisions remain available.

Six short phrases now play the selected verified hand motion, exact baked key angles and local Salamander audio on the same score clock. Select “เพลงสั้นพร้อมท่ามือ”, then use the normal play, seek, speed and export controls. Manual bone controls are disabled while a cached phrase is active; replacing the song clears the cache and restores the manual pose. Other MIDI files still play audio/keys only; arbitrary-song hand solving is not integrated. The cached loader checks GLB, rig and keyboard hashes before playback.

`preview.test.cjs` verifies all six phrases against their saved bone rotations, seek determinism, song replacement and stale-model rejection. Audio regression and a 720p workshop video export with cached locked-finger motion pass. Source fixtures/audio notes are matched to the solver input hashes in `hand-solver/out-trajectory-qp-preview/performances.json`. The individual selected motion sources are recorded in PREVIEW-MANIFEST.json; this is not a uniform full-corpus solver release.

Thumb bone rest bases now align with the anatomical lateral nail direction (approximately 85-90 degrees of bone roll change). The source thumb skin already faced laterally, so it is not twisted a second time. Flexion approaches the little-finger side. Palmar abduction has its own axis in hands[side].fingers["1"].abduction, with limits [-15,45] degrees. cmcRoll remains [-35,35] degrees relative to the new rest basis. Compose qRest * qFlex * qAbduction * qRoll.

Overlay nail meshes and misplaced beds are removed. Integrated nails use the actual hand surface, a 0.1 mm crown and a roughness mask. Mesh count changes from twelve to two. Palm line normals fade, misplaced thumb-web creases are suppressed, and forearm color variation is reduced. Close-up texture detail remains limited; this is not a claim of photorealism.

Build with handoff-bundle/build-blender-hands-v7.py using Blender. Run hand-workshop/verify-blender-v4.py and verify-thumb-v7.py in the saved v7 scene. Native/GLB deformation matches within 0.001 mm over six poses. Independent CMC/MCP/IP flexion and CMC abduction direction checks pass on both hands. Combined-pose contact and piano collision still require solver recalibration and new motion caches.

Skin uses CC0 MakeHuman young_lightskinned_female_diffuse.png, transferred through original UVs. Source archive, SHA-256 and license records are retained in source-makehuman/. It is third-party artwork, not painted from scratch. No Concert Creator texture pixels are used in authored assets. The separate original-reference option loads the extracted model for comparison only.

The rig retains 34 bones and 14 morph correctives per hand. Apply relative morph positions before linear blend skinning. Use the revision manifest for axes, smoothstep angle ranges, normal-map masks, and the updated thumb pad and nail landmarks. Collision dimensions remain estimates, not measured anatomical calibration.

Local MIDI playback, pedal, WAV and MP4/WebM export remain documented in ../piano-audio/README.md. Five selected cached phrases now animate hands with the local audio transport and exact baked key angles. Other MIDI imports still play audio/keys only. Workshop, audio and cached-hand video-export checks passed; see the latest solver experiment ledger.
