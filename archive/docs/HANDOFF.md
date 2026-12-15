# HANDOFF: everything known so far (for the next AI / developer)

The main `handoff-bundle/hand-workshop/` now plays six cached hand/key phrases with local piano audio, synchronized seek/speed and tested video export. Other MIDI files still have audio/keys only. Source-hash checks reject stale hand/keyboard calibration. Current solver recovery state and quota policy are in CODEX-CONTINUATION.md and tasks/GOAL-QUOTA-POLICY.md.

Latest solver continuation: read [CODEX-CONTINUATION.md](handoff-bundle/hand-solver/CODEX-CONTINUATION.md) and [EXPERIMENTS-2026-11-11.md](handoff-bundle/hand-solver/EXPERIMENTS-2026-11-11.md). Five selected passing variants with lower acceleration/jerk are in `out-trajectory-qp-preview/`: three earlier pilots, octave polish and the locked-finger travel/press trial. Per-file provenance is in PREVIEW-MANIFEST.json. Current code is QP 0.7 with smaller nonlinear backtracking; those selected results used earlier frozen code. The fresh-baseline fourteen-fixture run in `out-trajectory-qp-v6-all/` is still incomplete. Earlier guarded replay passed 6/14 but worsened temporal roughness. No experimental output has replaced production motions.

Latest editable hand: **blender-hands-v7**. Start with [LATEST-HAND.md](handoff-bundle/LATEST-HAND.md) for the Blender file, runtime GLB, rig contract, build dependencies and checks.

Current implementation and verification status is in `handoff-bundle/CURRENT-STATUS.md`. The sections below describe the earlier investigation and prototype.

Read this file first. It is self-contained. Longer detail: `CONCERT-CREATOR-ANALYSIS.md` (findings) and `README.md` (folder map).
Confidence tags: [seen] found directly in files, [guess] inferred from names, [unknown] not findable from the files we have.

## 1. Who and what
- The user is a non-programmer who writes Thai. Reply in Thai, plain words, no jargon.
- Goal: make their OWN open-source piano visualizer ("piano-roll + a character whose hands play", like the app *Concert Creator*), after earlier attempts in Unreal failed (slow rendering, jittery/overlapping/unnatural fingers). They moved to Unity.
- The original app (Concert Creator, installed in this folder) is discontinued; its server is closed and it refuses to start ("download the new version"). The user said they will not break licences and will later rebuild their own models. Rule for everything: **study material from the original is for reference only; never publish it.** Only the "A" folders in `README.md` are publishable.
- The working folder is the original install folder itself: `C:\Users\satay\AppData\Local\Programs\Concert Creator`. Original files (`Concert Creator.exe`, `Concert Creator_Data`, `GameAssembly.dll`, ...) were never modified. Craft Anything keeps its own records here (`craft.json`, `investigation.cany`, `checks`, `capture`, ...): leave them alone.

## 2. The original app in one page
- Unity 2021.1.15f1, Windows 64, IL2CPP (C# compiled to `GameAssembly.dll`; only names remain in `il2cpp_data/Metadata/global-metadata.dat`). [seen]
- Scenes: `level0` menus/UI (30 canvases), `level1` player stage with characters (110 lights, 32 CC rigs), `level2` room, `level3` piano room, `level4` small scene. Assets in `sharedassets0-4.assets`, `resources.assets`, `globalgamemanagers*`. [seen]
- `StreamingAssets`: `Artworks/*.jpg`, `LanguageFiles/*.mtb` (40 languages), `Noise.mtb`, `enc.mtb` (encrypted/packed, unread), `Models/F1024` + `Models/PD` (TensorFlow Lite; F1024 in [1,1024] out [1,1,256]; PD in [1,12,256,1]+[1] out [704]; probably pitch detection from a microphone) [guess], `google-services-desktop.json`. A 5 MB Barracuda model sits in `sharedassets0.assets` (input `conv2d_6_input`), purpose unknown. [unknown]
- Characters: Reallusion Character Creator skeleton (`CC_Base_*`, 148 named nodes per rig; per hand: wrist + 5 fingers x 3 joints + `_end` tips). [seen]
- Libraries: Oculus/Meta SDK (VR, hand tracking, entitlement, IAP), SteamVR/OpenXR, Firebase (Auth, Database, Functions, Storage, RemoteConfig, Analytics, Crashlytics), Unity IAP, MIDIUnified (`com.foriero.midiunified`), CurvedUI, Barracuda, TensorFlow Lite. [seen]

## 3. Server dependence [mostly seen names, behaviour guessed]
- Client class `ServerRequestManager` sends song requests (`SendFileSongRequest`, `SendLinkSongRequest`, `SendLocalFileRequest`, `RecordingComplete`), downloads results (`DownloadSong`, `DownloadResponse`, `DownloadSongForCaching`), asks to rebuild hand animation after edits (`ServerRebuildAniamtion`). `ServerRequest` fields: transpose, contentType (live MIDI / AI notes / audio samples / audio file / web link), handClassification, fingerClassification, useFingerSequencer, humanization, humanizerThreshold, predictionSpeed, outputSpeed, leadingSilence, trailingSilence, customPadding, unlimitedLength, isSongEdit, customDurations.
- Song storage address in the strings: `https://thepianoapp.nyc3.digitaloceanspaces.com/ARPianist/` (never contacted by us). RemoteConfig + Firebase for settings/accounts. Terms page `concertcreator.ai/eula`.
- So: the **server produced the hand motion** (transcription -> hand/finger choice -> humanize -> marker data). The device only plays it back [guess from names]. We have no song files and no server.

## 4. How hands move on the device [names seen, order guessed]
```
PlayProgressChanged (240 fps + MIDI ticks)
 -> NextNoteManager (songInput/userInput, handState, guidingState, LerpToNextNote)
 -> NDAnimation markers (array3D, fps, frameCount, markerCount; NDCompressor; MocapDiskBuffer/LongMocapLoad)
 -> MocapGlobalShifter -> HandAdjustments -> PerSongHandAdjuster
 -> CharacterHandAdjuster(CC/RM) / DetachedHandAdjuster / HandRelaxer   (characterToAlgoJoints table)
 -> CharacterHandAnimator(CC/RPM) / DetachedHandAnimator  (+ InitialPose, Noise)
 -> bones CC_Base_{L|R}_{Thumb|Index|Mid|Ring|Pinky}{1-3}
```
Every step is an `ApplyEffect(tg)` on one shared set of target transforms. No hand pose is stored as an Unity AnimationClip (the 127 clips are keys, pedals and controller buttons). Unknown: marker count and mapping tables, compensation numbers. Full class/field/method names: `extracted/assembly_csharp_outline.txt`.

## 5. What we extracted (all under this folder) and how to regenerate
| Output | Tool | Notes |
|---|---|---|
| `layout-export/level0-4.csv` | `python export_layout.py` | every Transform/RectTransform: local pos/rot/scale, parent_id; UI anchors/size/pivot. Own parser of Unity serialized format v22 (no type trees) |
| `inventory/*.csv`, `SUMMARY.csv` | `python export_inventory.py` | every object of the 12 data files |
| `extracted/audio/*.fsb` (239) | `python export_data.py` | FMOD FSB5 note samples; also writes `code_names.txt` (88,750 names) |
| `extracted/Texture2D` (1,025 PNG; 26 failed), `Mesh` (990 OBJ), `AnimationClip` (127 JSON), `TextAsset` (4) | `python extract_all.py` (needs `pip install UnityPy`) | ~920 MB total. OBJ has no skin weights |
| `extracted/Characters/*.glb` (71) | `python export_characters.py` | skinned parts with skeleton + weights; see section 8 |
| `extracted/assembly_csharp_outline.txt` | `python dump_outline.py` | 2,977 classes; metadata v27 struct sizes: typedef 0x58, method 0x20, field/param 12; names only |
| `extracted/string_literals.txt` | inline script (see below) | all string literals |
| `extracted/CATALOG.md`, `MESH_STATS.csv` | `python make_catalog.py` | grouping by file-name words (rough); triangle/vertex counts per mesh |
String literals were written with: header ints at offsets 8..24 (literal table offset/size, data offset/size), entries of 8 bytes (length, index) into the data block.

## 6. Our new code (publishable) and how to run
| Part | What | Run / test |
|---|---|---|
| `finger-sim/solver.js` (+ `natural_fingers.py`, `UnityFingers/FingerSolver.cs`) | finger solver: joint limits (MCP -10..90, PIP 0..110, DIP 0..80), DIP = 2/3 PIP (shared tendon), neighbour coupling (ring most tied: ring->middle .30, ring->pinky .20, middle->ring .25 ...), min 4 degrees between neighbouring fingers, critically damped smoothing (omega 16-18, speed cap 900 deg/s) | `node finger-sim/solver.test.js`; `python natural_fingers.py`; `dotnet run --project UnityFingers/Tests/Tests.csproj` |
| `piano-hands/midi.js` | MIDI file reader (format 0/1, tempo map, running status) | `node piano-hands/tests.js` |
| `piano-hands/fingering.js` | hand split (middle C) + fingering by Viterbi over onsets: chord spread, span limits, thumb-under/over-thumb costs, weak-finger and black-key costs | tests: RH scale -> 12312345, LH scale -> 54321321, C-E-G -> 135 |
| `piano-hands/hands.js` | shared hand logic in "white-key units": wrist spring (omega 14) moving ahead of next notes, per-finger press/hover/idle, finger side angle aimed at the key; demo piece | `node piano-hands/tests.js` ("ok hands") |
| `piano-hands/index.html` | 2D visualizer: falling notes, keyboard, hands, WebAudio triangle synth, MIDI file input | open directly in a browser |
| `character-viewer/`, `character-piano/` | three.js r170 (vendored, MIT) pages: finger bones driven by the solver; full 3D character playing the demo with two-bone arm IK | **must be served**: double-click `start-viewer.bat` (python http.server on 8000), page `http://localhost:8000/character-piano/` |
| `UnityFingers/FingerDriver.cs` | Unity MonoBehaviour applying the solver to `CC_Base_*` bones (flex axis Z, spread axis Y, left hand inverted) | **never run in Unity** |
| `run-tests.bat` | all checks (Node, Python, C#) | last run: ALL OK |
Verification method used for the 3D pages: Microsoft Edge headless screenshots, e.g.
`msedge.exe --headless=new --enable-unsafe-swiftshader --allow-file-access-from-files --virtual-time-budget=12000 --screenshot=out.png --window-size=1100,700 "file:///.../character-piano/index.html?t=9.3"` (`?t=` sets song time). Sound and live playback were not tested.

## 7. Why the user's earlier attempts looked bad, and what addresses it
Jitter -> smoothing (jerk cut ~95% in the test). Overlapping fingers -> minimum gap + clamped side angles. "No tendons" -> DIP/PIP link + coupling. Odd angles -> hard joint limits. Finger choice jumping -> whole-phrase cost minimisation. Robotic timing -> look-ahead wrist, relaxation of idle fingers. All numbers are generic human values (estimates), not taken from the original.

## 8. Technical lessons (save time)
- Unity serialized file v22 header: big-endian u32 fields at 0..; version at byte 8 (22); then endian byte at 16; metadata size u32 @20, file size i64 @24, data offset i64 @32; unity version string at 48. Object table: align 4, path_id i64, byte_start i64, size u32, type index i32. No type tree in these files, so UnityPy is used for typed reads.
- IL2CPP metadata v27: header ints; typedef size 0x58 (16 ints + 8 u16 + bitfield + token); method 0x20 (6 ints + 4 u16); strings at header index 6 (offset,size).
- Skinned mesh export: Unity `bindpose` = bone.worldToLocal x renderer.localToWorld, scene rigs may be posed (seated), so the skeleton is rebuilt in bind pose as inverse(bindpose); missing parents (Upperarm, Thigh) are rebuilt from twist/share bone children (their local rotation is not animated); x is mirrored (Unity left-handed -> glTF); mesh space is not always upright (some rigs lie on their back), so everything is rotated so the character stands facing +z using Pelvis/Head/Clavicles. Self-check: world(bone) x inverse bind = identity (error ~1e-15 on all 71).
- Exported body skin has no Upperarm/Forearm joints; `character-piano` creates a forearm pivot at `CC_Base_*_ElbowShareBone` at load.
- three.js pages cannot be opened as `file://` (module scripts and model fetch are blocked): shows a dark page. That is why `start-viewer.bat` exists.
- Tool environment quirks: some long shell commands/heredocs were refused by the sandbox (use the file Write/Edit tools instead); deleting files was refused (leftover `UnityFingers/Tests/bin` and `obj` can be removed by hand); downloading third-party tools (Il2CppDumper via `gh`) was refused.
- Installed here: Python 3.13 (+ UnityPy, tflite, pygltflib, numpy), Node 26, Edge, Unity Hub with Editor 6000.6.8f1 (bundled .NET SDK 8 at `C:\Program Files\Unity\Hub\Editor\6000.6.8f1\Editor\Data\DotNetSdk\dotnet.exe`), Ghidra 12.1.4 under Craft Anything's engine folder (not used yet), Rust. No Il2CppDumper, no AssetRipper.

## 9. Known limits of our version
Top-down 2D hands in `piano-hands`; fixed pitch split for hands; chords over 5 notes lose extra notes in the motion; 3D character stands (no bench), unclothed mannequin, no face/skin textures, keyboard is plain boxes, no collision checks, no wrist/arm smoothing beyond the spring; Unity driver unverified; only a built-in demo song and user MIDI files; no audio-to-notes.

## 10. Suggested next steps (priority order)
1. Run `start-viewer.bat`, listen/watch `character-piano` with real MIDI files; fix what looks wrong (user feedback loop).
2. Port to Unity: copy `FingerSolver.cs`, `FingerDriver.cs`, port `fingering.js` + `hands.js` to C#; test flex/spread axes on the user's own rig.
3. Add a bench and clothes (the other exported `.glb` parts share the same skeleton), better wrist/forearm twist, elbow hint tuning.
4. Replace all original-derived assets with the user's own models, sounds, textures before any release.
5. Optional: decompile `NextNoteManager` and the hand adjusters from `GameAssembly.dll` (Ghidra + an IL2CPP name restorer) to compare rules and numbers; export FBX/glTF with AssetRipper for materials.
6. Optional: audio-to-notes using an open transcription model.

## 11. Command cheat sheet (run from the project folder)
```
node finger-sim/solver.test.js
node piano-hands/tests.js
python natural_fingers.py
"C:\Program Files\Unity\Hub\Editor\6000.6.8f1\Editor\Data\DotNetSdk\dotnet.exe" run --project UnityFingers\Tests\Tests.csproj
run-tests.bat                      (all of the above)
start-viewer.bat                   (server + opens the 3D page)
python export_layout.py ; python export_inventory.py ; python export_data.py ; python extract_all.py ; python export_characters.py ; python dump_outline.py ; python make_catalog.py
```
Also bundled: `handoff-bundle.zip` = this file + all notes + all scripts + all our code + the text/CSV findings (no heavy assets). The heavy extracted assets (textures, meshes, audio, characters, ~1 GB) stay in `extracted/` and can be regenerated with the commands above.
