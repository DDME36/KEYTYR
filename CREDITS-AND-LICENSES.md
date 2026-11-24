# KEYTYR v1.0 — Credits, Licenses & Environment Restore Guide

## IP & Asset Cleanliness Status

All runtime code, 3D rendering, hand motion generation, keyboard layout, and UI in **KEYTYR v1.0** run 100% locally using self-owned code and open-source / permissively licensed assets.  
Third-party extracted game files (`extracted/`, `UnityPreview/`, `character-piano/`), non-commercial research datasets (`PianoMotion10M`, `for_elise`), external solver forks (`3D-piano-animator`), and legacy `/piano-samples/` decoder routes have been removed.

---

## Included Open-Source Assets & Attributions

### 1. Piano Audio Samples — Salamander Grand Piano v3
- **Author:** Alexander Holm
- **License:** [Creative Commons Attribution 3.0 Unported (CC BY 3.0)](https://creativecommons.org/licenses/by/3.0/)
- **Source:** [sfzinstruments/SalamanderGrandPiano](https://github.com/sfzinstruments/SalamanderGrandPiano) (commit `3382bf9496bba2486f5ab0de55a264d1dfc38404`)
- **Local files:** `handoff-bundle/piano-audio/salamander/`, `handoff-bundle/piano-audio/bank.json`, `handoff-bundle/piano-audio/salamander/LICENSE`, `handoff-bundle/piano-audio/salamander/UPSTREAM-README.md`
- **Usage notes:** 90 FLAC note samples (30 roots A0–C8 across velocity layers 4, 9, 14) + 2 pedal noise samples, played via KEYTYR's native Web Audio engine (`handoff-bundle/piano-audio/engine.mjs`). Allowed for personal and commercial use with attribution (also automatically embedded in exported WAV/MP4 metadata).

### 2. 3D Rendering Engine — Three.js (r170)
- **License:** MIT License
- **Local files:** `handoff-bundle/character-viewer/vendor/`

### 3. Video Container Muxer — MediaBunny (v1.65.2)
- **License:** Mozilla Public License 2.0 (MPL-2.0)
- **Source:** `https://github.com/Vanilagy/mediabunny.git`
- **Local files:** `handoff-bundle/piano-audio/vendor/mediabunny-1.65.2.mjs`, `LICENSE-mediabunny`, `mediabunny-source.json`

### 4. 3D Hand Mesh & Base Skin Texture (`blender-v8`)
- **Base anatomy & skin source:** MakeHuman System Assets (`young_lightskinned_female_diffuse.png`, `base.obj`, `default.mhskel`)
- **License:** CC0 1.0 Universal (Public Domain) — [MakeHuman System Assets](https://static.makehumancommunity.org/assets/assetpacks/makehuman_system_assets.html)
- **Local files:** `handoff-bundle/hand-workshop/blender-v8/`

---

## Restoring Python Environments on a New Computer

The Google Drive backup omits `.venv-audio/` (~467 MB) and `.venv-gpu/` (~4.6 GB) to keep backup size compact. On a new Windows machine with Python 3.12 installed:

### 1. Server & MIDI/Audio Environment (`.venv-audio`)
```powershell
python -m venv .venv-audio
.\.venv-audio\Scripts\python.exe -m pip install -r handoff-bundle\requirements-audio.txt mido==1.3.3 pretty_midi==0.2.11.post0
```

### 2. GPU Hand Motion Solver Environment (`.venv-gpu`)
Install PyTorch with CUDA matching your NVIDIA driver (`cu128` used in `requirements-gpu.txt`) and solver dependencies:
```powershell
python -m venv .venv-gpu
.\.venv-gpu\Scripts\python.exe -m pip install -r requirements-gpu.txt --extra-index-url https://download.pytorch.org/whl/cu128
```

### 3. Starting KEYTYR
Double-click `handoff-bundle\start-viewer.bat` (or run `.\.venv-audio\Scripts\python.exe handoff-bundle\serve-viewer.py`) and open:
- `http://127.0.0.1:8000/handoff-bundle/hand-solver/studio-app.html`
