# KEYTYR

Turn a MIDI file into a piano video: falling notes, a 3D piano and 3D hands that really play it, with sound.
Or play live from a MIDI piano or your computer keyboard. Free and runs on your own computer. Made by Zentyr.

เปลี่ยนไฟล์ MIDI เป็นวิดีโอเปียโน มีโน้ตตก เปียโน 3 มิติ และมือ 3 มิติที่เล่นจริงพร้อมเสียง หรือเล่นสดจากเปียโน MIDI
หรือแป้นพิมพ์คอม ใช้ฟรี ทำงานในเครื่องของคุณเอง จัดทำโดย Zentyr

---

## ภาษาไทย

### มี 2 แบบ
| แบบ | ทำอะไรได้ | เครื่องที่ต้องใช้ |
|---|---|---|
| **KEYTYR Player** (zip สำหรับแจก) | เล่นเพลงในคลัง เล่นสด อัดวิดีโอ MP4 | Windows 64 บิต |
| **KEYTYR Studio** (โฟลเดอร์นี้) | ทุกอย่างของ Player และสร้างมือให้ไฟล์ MIDI ใหม่ แก้โน้ต | Windows, Python 3, การ์ดจอ NVIDIA สำหรับสร้างมือ |

### เปิดใช้
- **Player:** แตกไฟล์ zip แล้วเปิด `KEYTYR.exe`
- **Studio:** ดับเบิลคลิก `handoff-bundle/KEYTYR.exe` โปรแกรมเปิดเซิร์ฟเวอร์และหน้าต่างแอปให้เอง ปิดหน้าต่างแล้วทุกอย่างปิดตาม

### ใช้ครั้งแรก
แอปจะถามว่าจะ "เล่นเปียโนสด" หรือ "ทำวิดีโอจากไฟล์ MIDI" แล้วจะแสดงวิธีใช้สั้น ๆ ให้หนึ่งครั้ง
ถ้าอยากดูอีก ให้กดปุ่ม **?** ด้านบน ทำวิดีโอมี 4 ขั้นตอน
1. **เปิดไฟล์ MIDI…** เลือกไฟล์ .mid
2. **สร้างมือ** แอปคิดท่ามือให้ ใช้เวลาหลายนาที จะลองท่อนสั้นก่อนก็ได้
3. **สีและเอฟเฟกต์** เลือกสีโน้ต ฉาก เอฟเฟกต์ และกล้อง
4. **ส่งออก** เลือก "สร้างวิดีโอทั้งเพลง" แล้วได้ไฟล์ MP4 พร้อมเสียง ความละเอียดสูงสุด 4K 60 fps

ปุ่มลัด
- Space เล่นหรือหยุด
- ← → ถอยหรือเดินหน้า 1 วินาที
- 1 กับ 2 สลับโหมด
- Esc ปิดเมนู

ตอนเล่นสดใช้แป้นพิมพ์คอมแถว Z–M และ Q–P ลูกศรขึ้นลงเลื่อนช่วงเสียง

---

## English

### Two editions
| Edition | What it does | Needs |
|---|---|---|
| **KEYTYR Player** (shared zip) | Plays library songs, live piano, records MP4 video | Windows 64-bit |
| **KEYTYR Studio** (this folder) | Everything in Player, plus generating hands for new MIDI files and editing notes | Windows, Python 3, an NVIDIA GPU for generating hands |

### Open it
- **Player:** unzip and run `KEYTYR.exe`.
- **Studio:** double-click `handoff-bundle/KEYTYR.exe`. It starts the local server and opens the app window; closing the window stops everything.

### First use
Choose **Play live** or **Make a video from a MIDI file**. A short guide opens once; the **?** button opens it again.
Making a video: **Open MIDI file…** → **Generate hands** (a few minutes; try a short part first) → **Colours & effects** →
**Export** → "Make the whole-song video". You get an MP4 with sound, up to 4K 60 fps.
Shortcuts: Space play/pause, ← → one second, 1 / 2 switch mode, Esc close menus. Live: computer-keyboard rows Z–M and Q–P,
Up/Down shift the octave.

---

## For developers / สำหรับนักพัฒนา

Start with [KEYTYR-STATUS.md](KEYTYR-STATUS.md): which files are the real app, tests, experiments and old work, and what is left.
Daily history: [tasks/MASTER-PLAN-LOG.md](tasks/MASTER-PLAN-LOG.md).

Set up Studio from source:
1. Python environment for the server: `python -m venv .venv-audio` then
   `.venv-audio\Scripts\pip install -r handoff-bundle/requirements-audio.txt mido pretty_midi`.
2. Python environment for building hands (NVIDIA GPU): `python -m venv .venv-gpu` then
   `.venv-gpu\Scripts\pip install -r requirements-gpu.txt -r handoff-bundle/hand-solver/requirements-solver.txt --extra-index-url https://download.pytorch.org/whl/cu128`.
3. Piano sound (about 30 MB, downloaded once from the Salamander Grand Piano repository):
   `python handoff-bundle/prepare-piano-samples.py`.
4. Run `handoff-bundle/KEYTYR.exe`, or the server `handoff-bundle/serve-viewer.py` and open
   `http://127.0.0.1:8000/handoff-bundle/hand-solver/studio-app.html`.
5. Run fast unit checks (Node + Python, no heavy GPU bake): `powershell -ExecutionPolicy Bypass -File tasks/run-tests.ps1`.

Build the Player zip: in `desktop/`, `npm install` once. Put the fixture stems you want to ship in
`desktop/songs-manifest.json` (copy `desktop/songs-manifest.example.json`) so copyrighted or duplicate takes are not
bundled by accident, then run `npm run package` (or `npm run package:personal` for a private build with all local
songs; output in `desktop/out/`).

How hands are made: `tasks/run-studio-rebake.py` runs our own engine (`handoff-bundle/hand-solver/own_gen.py`, a GPU
refinement in `gpu_refine.py`, then contact, rest-pose, forearm and optional expression passes). No outside motion data
or models are used.

## Credits / เครดิต

Piano sound: Salamander Grand Piano v3 by Alexander Holm (CC BY 3.0). 3D: three.js (MIT). Offline MP4 export in the main
app uses a built-in WebCodecs muxer (`keytyr-offline-video.mjs`); the workshop audio/video helper
(`handoff-bundle/piano-audio/video.mjs`) uses MediaBunny (MPL-2.0). Fonts: Kanit and Sarabun by Cadson Demak
(SIL OFL 1.1). Hand model base: MakeHuman (CC0), reshaped by Zentyr.
Full list: [CREDITS-AND-LICENSES.md](CREDITS-AND-LICENSES.md). KEYTYR's own licence has not been chosen yet.
