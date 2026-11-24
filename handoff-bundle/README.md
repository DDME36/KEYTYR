# Project map

Two kinds of things live in this folder.

## A. Our own new code (safe to build on and share)
| Folder / file | What it is | Open / run |
|---|---|---|
| `piano-hands/` | New piano visualizer: MIDI in, hand and finger choice, moving hands, sound | open `index.html` |
| `finger-sim/` | Finger test page (limits, tendon links, spacing, smoothing, with on/off switches) | open `index.html` |
| `character-piano/` | The 3D character plays the demo or MIDI files with piano samples | see its README (needs the local server and extracted assets) |
| `character-viewer/` | 3D character with real finger bones driven by the same solver | see its README (needs a local server) |
| `UnityFingers/` | The same finger solver in C# plus a Unity bone driver (not yet run inside Unity) | `Tests/` runs with dotnet |
| `natural_fingers.py` | First Python version of the solver | `python natural_fingers.py` |
| `start-viewer.bat` | Starts a small local server and opens the 3D page (the two 3D pages need it) | double-click |
| `run-tests.bat` | Runs all the checks above | double-click |

## B. Study material taken from the original app (do not publish)
| Folder / file | What it is |
|---|---|
| `CONCERT-CREATOR-ANALYSIS.md` | Everything found, how the parts connect, what is still unknown |
| `HAND-PIPELINE.md`, `SERVER-ANALYSIS.md`, `HOW-IT-WORKS.md`, `MODELS-AND-SCRIPTS.md`, `HAND-MOVEMENT-NOTES.md`, `SCENE-SUMMARY.md` | Detailed notes behind it (the analysis file is the up-to-date one) |
| `extracted/` | Textures, meshes, clips, sounds, character `.glb` files with bones, code names |
| `inventory/`, `layout-export/` | Lists of every object and every position in the original scenes |
| `export_*.py`, `extract_all.py`, `dump_outline.py`, `make_catalog.py` | The scripts that made the above |

The original game files (`Concert Creator.exe`, `Concert Creator_Data`, `GameAssembly.dll` ...) were not changed.
Leftover build folders `UnityFingers/Tests/bin` and `obj` can be deleted by hand.
Rights: the material in part B belongs to the original makers. Publish only part A.
