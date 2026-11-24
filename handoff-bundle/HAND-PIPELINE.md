# Hand pipeline of the piano visualizer app (from class, field and method names)

Source of this: `extracted/assembly_csharp_outline.txt` = every class of the app's own code (2,977 types) with field names and method names (parameter names too). It has no field types, no code bodies and no numbers. Anything below about behaviour is a reading of those names.

## The big picture: the SERVER made the hands
1. The user sends a request (`ServerRequestManager.SendFileSongRequest / SendLinkSongRequest / SendLocalFileRequest`, `RecordingComplete`). `RequestContentType` = live MIDI recording, AI notes, audio samples, audio file, web link.
2. The request (`ServerRequest`) carries options: `transpose`, `handClassification`, `fingerClassification`, `useFingerSequencer`, `humanization`, `humanizerThreshold`, `predictionSpeed`, `outputSpeed`, `leadingSilence`, `trailingSilence`, `customPadding`, `unlimitedLength`, `isSongEdit`, `customDurations`.
   Reading: the server turned audio/links into notes, decided which hand and which finger plays each note, made the timing look human, and produced the hand motion.
3. The app downloads the result (`DownloadSong`, `DownloadResponse`, `SongResponse{requestID, success, isLibraryDownload}`), shows progress (`AILoadingLoop`), and caches it. `AISongInfo` keeps songName, duration, requestID, requestParams. After an edit, `ServerRebuildAniamtion` asks the server to rebuild the hand animation.
4. So the hand motion for a song = data the server produced. It is not computed on the phone/PC. Offline, only songs already cached on disk work; no cache is in this install.

## What a downloaded song contains (guess from names)
- MIDI notes (`midievents.mid`, `masterFile`), the soundtrack (`SoundTrack`: audio clips), score (`MXLScoreFile`, `SVGScoreFile`), lyrics (`SongLyrics`).
- Hand motion as marker data: `NDAnimation` { `array3D` (frames x markers x 3 numbers), `fps`, `frameCount`, `markerCount`, `maxFrame`, duration }, packed by `NDCompressor` (`Comrpress`, `MergeMocapFloatArrays`), stored in `MocapDiskBuffer`, loaded by `LongMocapLoad`. An older format: `NDAnimationLegacy` (`neutralHands`, `compressedMocap`).
- The progress object `PlayProgressChanged` counts time in 240 frames per second (`lowFrame240`, `partialFrame240`) plus MIDI ticks.

## On the device, per frame
1. `PlayProgressChanged` -> `NextNoteManager` (fields: `songInput`, `userInput`, `handState`, `guidingState`, `tweenStartTick`, `nextNoteLerpProgress`, `leftOff/rightOff`). In practice mode it waits for the player's note (`NoteOn/NoteOff`, `LerpToNextNote`, `JumpPlayerToTick`).
2. `NDAnimation` markers -> `MocapGlobalShifter` (`globalShiftCentiMetres`, moves everything by a few centimetres).
3. Hand adjusters change the markers to fit the character and keyboard: `HandAdjustments` (`yShift`, `uniformScale`, `scale`, `adjustments`, `SwapScaleXZ`), `PerSongHandAdjuster` (saved per song, `saveOnSeek`), `CharacterHandAdjuster` with `CC` and `RM` versions (`characterToAlgoJoints`: a table from the character's bones to the marker/algorithm joints), `DetachedHandAdjuster` (floating hands), `HandRelaxer` (`inactiveJoints`, relaxes the hand that is not playing).
4. Animators write the joints: `CharacterHandAnimator` (+`CC`, +`RPM` for Ready Player Me avatars; `leftFingersCompensation`, `rightFingersCompensation`, `thumbCompensation`, `fingerCompensation` fix finger bend differences), `DetachedHandAnimator` (`SetWrists`, `GetComputeTransforms`, `ApplyComputeTransforms`), `InitialPose` (`Store`, `Apply`, `GetDefault`; starting pose in `InitialPose.mtb`).
5. `HandCollider` (+ `HandCombinations`: left, right, both) handles touch on the on-screen keys; `FingerHighlighter` colours the finger.
6. Keys and pedals play clips KeyDown/KeyUp/PedalDown... on the piano model.
Everything above shares one idea: `ApplyEffect(tg)`, a chain where each step edits the same set of target transforms (`tg`) before they are applied.

## Still unknown
- Number of markers per hand and how they map to bones (the `characterToAlgoJoints` tables are filled in at start-up, in compiled code).
- The server's method (a trained model is the likely answer, given "AI", `predictionSpeed`, `humanization`). The server is closed, so it cannot be probed.
- Numbers of the compensation fields and the default adjustments (stored in scene components; not decoded yet).

## What you would need to remake it
1. Notes -> hand/finger assignment (rules or a model).
2. Hand/finger + key position -> wrist and finger joint targets (CC-skeleton: wrist + 3 joints x 5 fingers per hand).
3. Smooth motion between notes, with human variation and relaxation of the idle hand.
4. Per-character fix-ups (scale, finger compensation).
