# Control scripts and models

## Are the hand scripts available?
No source code. The game was built with IL2CPP, so the C# became machine code in `GameAssembly.dll`. What we have:
- Names only: classes, methods and fields (`extracted/code_names.txt`), for example `NextNoteManager`, `LerpToNextNote`, `HandPose`, `HandAdjustments`, `PerSongHandAdjuster`, `CharacterHandAdjusterCC`, `MocapMIDIHandGuesser`, `MocapGlobalShifter`.
- The settings saved on those components in the scenes (inside the level files, not yet decoded).
- To get the logic: read the machine code of those methods (Ghidra with an IL2CPP name-restoring tool such as Il2CppDumper). That gives readable C#-like outlines, not the original.
- Hand poses are not Unity animation clips: none of the 127 clips is a finger/hand pose (they are piano keys, pedals, controller buttons). The poses are therefore in mocap data loaded at run time (`InitialPose.mtb`, `Noise.mtb`, per-song data from the server), which we do not have for songs.

## Do we have all the models?
- Meshes: all 990 are extracted (`extracted/Mesh`), 3.1 million triangles in total. Counts per mesh: `extracted/MESH_STATS.csv`.
  - Character bodies (`CC_Base_Body`): about 7.8k, 17.6k, 24.6k and 28.1k triangles. Hands only (`SkinnedHand`): 7.1k. Heads: 12k to 14k. Hair 7k to 26k. Suit 62k, dress 59k, shoes 3k to 5k.
  - Piano body variants 4k to 22k; the heaviest mesh is a 349k-triangle combined piece.
- Skeleton: the character rig is the Reallusion Character Creator ("CC_Base") skeleton, 148 named bones/tips in one full rig (listed in `layout-export/level1.csv`).
  - Per hand: wrist + 5 fingers x 3 joints (Thumb1-3, Index1-3, Mid1-3, Ring1-3, Pinky1-3, each with an end tip) = 16 joints with the wrist. Plus forearm and upper-arm twist bones.
  - The scene contains 32 rigs (different characters and copies).
- Not in the OBJ files: bone weights, bone lists and blendshapes (OBJ cannot hold them), and the materials/textures link. To keep those, export as FBX/glTF with AssetRipper. This is not done yet.
- Neural network files: `StreamingAssets/Models/F1024`, `PD` (TensorFlow Lite) and a 5 MB Barracuda model inside the game data (`MonoBehaviour_Data_1229.bin`, input named `conv2d_6_input`). Their purpose is a guess.
