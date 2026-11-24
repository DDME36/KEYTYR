# What the server probably held, and whether it needed heavy computing

## What is certain (seen in the app's files)
- The request has separate switches: `handClassification` (which hand), `fingerClassification` (which finger), `useFingerSequencer`, `humanization` + `humanizerThreshold` ("Duration Humanizer Aggressiveness" slider), `predictionSpeed`, `outputSpeed`, `transpose`, `leadingSilence`, `trailingSilence`. The client also has `skipFingering`, so fingering is a separate, optional step.
- Input types: live MIDI, AI notes, audio samples, audio file, web link.
- Output: a song file with MIDI + sound + marker motion (`NDAnimation`, 240 frames/s, many markers, compressed). The app only plays it back and fits it to the character.
- Edits (`isSongEdit`, `ServerRebuildAniamtion`) are sent back to the server to rebuild the motion, so the motion was not made on the device.
- On the device there are only small models: two TensorFlow Lite files (1024-sample audio frames, 12x256 spectrogram) that look like live pitch detection from a microphone, and one 5 MB model. None of them is the finger model.

## What is a guess
- Heavy part: turning audio/links into notes. A neural transcription model needs a GPU; that alone explains a server.
- Fingering and hand pose do NOT need heavy computing. This is a known light problem: for each note chain, pick the finger that gives the lowest "effort" (stretch, crossing, jumps, weak fingers). A dynamic program over a few thousand notes runs in milliseconds on a CPU. A small trained model can replace the effort rules, but the rules already give good results.
- The nice look probably comes from marker-style motion data (the format is motion capture), meaning the poses were likely built from real pianist recordings or a pose library, then blended and smoothed (`Lerp`, noise, relaxation of the idle hand), not from physics.
- "Humanizer" = small random time and length changes on the notes so the hands do not look robotic.

## Why earlier attempts may have failed (common causes, not known for your case)
1. Taking only the nearest white key for each finger gives hands that jump or cross. Fix: choose fingers by a cost over the whole phrase, not note by note.
2. Moving the wrist at the note time looks jerky. Fix: start moving before the note (look-ahead), ease in and out, and keep the wrist smooth while fingers move quickly.
3. No hand split rules: chords and fast passages need a hand assignment (pitch, range, previous hand position).
4. Idle hand frozen or twitching. Fix: relax it toward a neutral pose.
5. Fingers drawn straight to the key point without bend limits look broken. Fix: use IK with joint limits (3 joints x 5 fingers per hand on the CC skeleton).

## Proposed order for your own version
1. MIDI in (no audio transcription at first: take MIDI files or a MIDI keyboard).
2. Hand split + fingering by cost (dynamic programming).
3. Wrist path with look-ahead and smoothing.
4. Finger IK + joint limits, idle-hand relaxation, small humanizing noise.
5. Only later: audio to notes with an open transcription model.
