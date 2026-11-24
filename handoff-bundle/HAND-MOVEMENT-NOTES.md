# How the hands seem to move in Concert Creator

Read from object names and code names only. No code was run, so everything below is an inference.

## What exists in the player scene (level1)
- A character rig named `CC_Base_L_Hand` / `CC_Base_R_Hand` (Character Creator skeleton), with many copies for different characters.
- Helper objects: `HandConstructor`, `PerSongHandAdjuster`, `MocapMIDIHandGuesser`, `HandColliders` (left and right), and `Hands` / `LeftHand` / `SkinnedHand` for the VR hand model.
- The game's code has `PianoAvatar`, `PianoHelpers`, `PianoPlacer`, `PianoRollScroller`, `HandsActiveChecker`, `HandsShadow`, and the strings `AvatarLHand`, `AvatarRHand`, `CharacterHand`, `Hand Clap`.
- VR hand tracking comes from the Oculus SDK (`HandState`, `HandFinger`, `OVRControllerHands`, `FingerTipPokeTool`).

## Likely idea (not proven)
1. The song is a MIDI file, so the game knows which key is pressed and when.
2. `MocapMIDIHandGuesser` probably decides which hand and finger plays each note, using motion-capture data (mocap) as a base.
3. `PerSongHandAdjuster` probably fixes the hand positions song by song.
4. The pose is applied to the hand bones of the rig above. The `HandColliders` probably check which key a hand touches.
5. The online server was probably only for songs, accounts and purchases. Hand movement seems to be computed locally, so it should work without the server. This is not confirmed.

## To confirm
- Read the animation clips and the settings of those helper components. That needs a Unity asset reader such as AssetRipper.
- Bone positions for every hand and finger are in `layout-export/level1.csv`.
