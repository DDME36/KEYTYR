# How Concert Creator seems to work (from names, strings and files; nothing was run)

Confidence: "seen" = found as a name or string in the files. "guess" = my reading of those names.

## 1. What came from the server
- Song files: seen, a storage address `https://thepianoapp.nyc3.digitaloceanspaces.com/ARPianist/`. Code names: `DownloadSong`, `DownloadSongForCaching`, `SongData`, `OtherSongData`, `SongsTable`, `LoadSong`. Strings: `SongsTable.mtb`, `InitialPose.mtb`, `midievents.mid`. Guess: a song = a MIDI file + hand data, downloaded and cached locally.
- Settings: seen, `RemoteConfig`, `GetRemoteConfig` (Firebase Remote Config), plus the message "servers down message".
- Accounts, database, functions, storage, analytics, crash reports: seen, Firebase (Auth, Database, Functions, Storage, Analytics, Crashlytics). Offline, these cannot work. Their addresses are not in the files, only the client code.
- Ownership check: seen, Oculus entitlement check and Unity/Google/Oculus purchases (`HasPurchase`, `GetPurchaseInfo`).
- Other: terms page `concertcreator.ai/eula`.
- Not on the server (guess): the piano, room and character models, note sounds and UI. They are all inside the game files.

## 2. How the hands move (the part you asked about)
Seen, in the player scene: `NextNoteManager`, `Go2NextNote`, `Go2NextNoteSameHand`, `LerpToNextNote`, `HandPose`, `HandPoseId`, `HandAdjustments`, `PerSongHandAdjuster`, `CharacterHandAdjuster` (with CC and RM variants for two character rigs), `DetachedHandAdjuster`, `MocapFrame`, `MocapGlobalShifter`, `MocapDiskBuffer`, `LongMocapLoad`, `MergeMocapFloatArrays`, `MocapMIDIHandGuesser`, plus `Noise.mtb` (random small motion) and `InitialPose.mtb` (starting pose).
Guess, in order:
1. Read the song's MIDI notes (which key, when, how long).
2. `NextNoteManager` finds the next note for each hand.
3. `MocapMIDIHandGuesser` picks a hand pose for it, from recorded finger positions (mocap) for 5-finger positions near that key.
4. The hand slides (`Lerp`) from the current pose to the next one before the note time. `MocapGlobalShifter` moves the pose to the right place on the keyboard.
5. `PerSongHandAdjuster` and `HandAdjustments` fix problem spots per song. `Noise` adds slight human shake.
6. Piano key animations (`KeyDown` / `KeyUp` / `PedalDown`, in extracted/AnimationClip) play when notes sound.
Not known: the exact pose numbers and the picking rules. They are in `enc.mtb`-style encrypted/packed data and in compiled code (GameAssembly.dll).

## 3. Other mechanisms found
- Real MIDI keyboard input (library `com.foriero.midiunified`), practice mode, MIDI recording and export.
- Two TensorFlow Lite neural-network files in StreamingAssets/Models: `F1024` (input 1024 numbers -> 256) and `PD` (input 12x256 -> 704 numbers). The shapes look like turning audio into notes (guess). Not used for hand motion as far as the names show.
- 40 interface languages in `LanguageFiles/*.mtb`; VR via Oculus/SteamVR/OpenXR (hand tracking too).
- Scenes: level0 menus/UI, level1 player, level2-4 other stages.
