# KEYTYR: สรุปทั้งโปรเจกต์ในไฟล์เดียว

อัปเดต 2026-12-15 (อัปเดตสรุปล่าสุดทับส่วนที่เปลี่ยนจาก 2026-11-26) อ่านไฟล์นี้ก่อนไฟล์อื่น ถ้าข้อมูลขัดกัน ให้ถือไฟล์นี้ร่วมกับ `tasks/hand-lab-next.md` (งานล่าสุด ธ.ค. 2026) และ `tasks/MASTER-PLAN-LOG.md` (บันทึกงานรายวัน พ.ย. 2026) เป็นหลัก

KEYTYR คือแอปฟรีโอเพนซอร์ส ผู้ใช้อัปโหลดไฟล์ MIDI แล้วมือ 3 มิติเล่นเพลงนั้นบนเปียโน พร้อมเสียง โน้ตตก เอฟเฟกต์ และอัดเป็นวิดีโอ MP4 ได้ จัดทำโดย Zentyr

---

## 1. เปิดใช้ยังไง

| อยากทำอะไร | ใช้อะไร |
|---|---|
| เปิดแอปตัวเต็มบนเครื่องนี้ | ดับเบิลคลิก `handoff-bundle/KEYTYR.exe` เปิดเซิร์ฟเวอร์และหน้าต่างแอปให้เอง ปิดหน้าต่างแล้วเซิร์ฟเวอร์ปิดตาม |
| เปิดแบบนักพัฒนา | เซิร์ฟเวอร์ `handoff-bundle/serve-viewer.py` (ต้องใช้ Python ใน `.venv-audio`) แล้วเปิด `http://127.0.0.1:8000/handoff-bundle/hand-solver/studio-app.html` เติม `?dev` ท้ายลิงก์เพื่อเห็นส่วนทดสอบ |
| แจกให้คนอื่นเล่น | `desktop/out/KEYTYR-1.0.0-win-x64.zip` (375 MB) คือแอปฉบับเล่นอย่างเดียว เล่นเพลงในคลัง เล่นสด และอัดวิดีโอได้ แต่สร้างท่ามือจาก MIDI ใหม่ไม่ได้ เพราะต้องใช้ Python และการ์ดจอ NVIDIA |

---

## 2. ของจริง: ส่วนที่แอปใช้งาน

ห้ามลบหรือย้ายส่วนนี้ ถ้าจะแก้ ให้แก้ที่ตัวต้นทาง

### หน้าแอป (ทุกไฟล์อยู่ใน `handoff-bundle/hand-solver/`)
- หน้าหลัก: `studio-app.html` สไตล์อยู่ใน `styles/`
- ตัวแอป: `keytyr-*.mjs` แบ่งตามหน้าที่ ดังนี้
  - `keytyr-app.mjs` ตัวแอป
  - `keytyr-settings.mjs` การตั้งค่า
  - `keytyr-i18n.mjs` ภาษาไทยและอังกฤษ
  - `keytyr-camera.mjs` กล้องอัตโนมัติ
  - `keytyr-export.mjs` และ `keytyr-offline-video.mjs` สำหรับอัดวิดีโอ (ตัวหลังวาดทีละเฟรมแล้วเขียนเป็น MP4)
  - `keytyr-live.mjs`, `keytyr-vkb.mjs`, `keytyr-midi-rec.mjs` สำหรับเล่นสดและอัด MIDI
  - `keytyr-select.mjs` เมนูเลือก
  - `keytyr-queue-clock.mjs` นาฬิกานับเวลาและ ETA ของคิวสร้างมือฝั่งหน้าเว็บ
- ฉาก 3 มิติ: `stage-engine.mjs`
- เอฟเฟกต์และโน้ต:
  - `falling-notes.mjs`, `note-*.mjs`, `effect-*.mjs`
  - `cinematic-bloom.mjs`, `strike-line.mjs`, `water-keys.mjs`, `lagoon-grand.mjs`
- เปียโนและมือ:
  - `key-models.mjs`, `key-finishes.mjs`
  - `hand-appearance.mjs`, `performance-hands.mjs`, `anime-hand.mjs`, `pencil-hands.mjs`
  - `motion-player.mjs`, `natural2-contact.mjs`
  - `studio-*.mjs`
- หน้าแก้โน้ต (แท็บ "แก้โน้ต"): `studio.html` และ `viewer.html`
- เสียงเปียโน: `handoff-bundle/piano-audio/` (ใช้เสียง Salamander Grand Piano สัญญาอนุญาต CC BY 3.0)
- ฟอนต์: `handoff-bundle/fonts/` (Kanit และ Sarabun สัญญาอนุญาต OFL)
- โลโก้: `handoff-bundle/brand/`
  - โลโก้ที่แอปใช้อยู่คือ `keytyr-upright.svg` / `.png` เป็นตัว K ที่สร้างจากคีย์เปียโน มีคีย์สีทองกดลง 1 คีย์
  - ชุดใหม่ใน `brand/generated-2026-11-26/` ทำด้วย gpt-image เมื่อ 2026-11-26 นำมาใช้แล้ว 2 อย่าง (ยังไม่ได้เปิดดูในแอป)
    - ไอคอนแอป: `keytyr-app-icon-256.png` ใช้บนแท็บเบราว์เซอร์ และ `launcher/keytyr.ico` ใช้กับ `KEYTYR.exe` (สร้างใหม่แล้ว) และแอปเดสก์ท็อปเมื่อสร้าง zip ครั้งถัดไป
    - ภาพพื้นหลังหน้าแรก: `keytyr-welcome-art.webp` (29 KB) แทนแสงฟุ้งวงกลมเดิม
    - ไฟล์ภาพต้นฉบับทั้งหมด:
    - `keytyr-app-icon.png` ไอคอนแอปแบบสี่เหลี่ยมมุมมน
    - `keytyr-wordmark.png` โลโก้คู่กับชื่อ KEYTYR by Zentyr
    - `keytyr-welcome-art.png` ภาพพื้นหลังหน้าแรก
    - `keytyr-mark-flat.png` ตัว K อย่างเดียว
  - ไอคอนปุ่มในแอปเป็น SVG เส้นที่เขียนไว้ในหน้าเว็บโดยตรง ไม่ได้ใช้ React หรือไลบรารีไอคอนใด ๆ
- เครดิตและสัญญาอนุญาต: `CREDITS-AND-LICENSES.md` และหน้า "เครดิต" ในแอป

### มือ 3 มิติ (โฟลเดอร์ `handoff-bundle/hand-workshop/blender-v8/`)
- มือแบบสมจริงที่เลือกได้ในแอป
  - Natural 4 เป็นค่าเริ่มต้น: `hands-natural4.glb`
  - Natural 2: `hands-natural2.glb`
  - ตัวเลือกเสริมเพิ่มเติม (ธ.ค. 2026): Natural 5 (`hands-natural5.glb`, สร้างจาก `build-natural5.py`) และ Natural 6 (`hands-natural6.glb`, สร้างจาก `build-natural6.py`)
- ถ้าสร้างไฟล์มือใหม่ ให้รัน `tasks/pack-hand-glb.py` ต่อเพื่อบีบ morph target แบบ sparse (สคริปต์จะข้ามไฟล์ที่บีบแล้วให้เอง)
- ฐานของมือมาจาก MakeHuman ซึ่งเป็น CC0

### สมองท่ามือ (เปลี่ยน MIDI เป็นท่ามือ ต้องใช้การ์ดจอ NVIDIA)
- โปรไฟล์ค่าเริ่มต้น (`hand-solver/motion_profile.py`, 2026-12-15): `KEYTYR_HAND_ENGINE=classic` (`KEYTYR_TOUCH=off`) ส่วนชุดทดลองเดือน ธ.ค. เปิดด้วย `KEYTYR_HAND_ENGINE=lookahead` (`touch=natural`)
- ปุ่ม "สร้างมือ" ในแอปเรียก `tasks/run-studio-rebake.py` ซึ่งรันไปป์ไลน์รวมในโปรเซสเดียว `tasks/run-own-pipeline.py` ตามลำดับนี้
  1. `hand-solver/own_gen.py` วางแผนนิ้วและท่ามือ ใช้ `fingering.py` เลือกนิ้ว (รวมโน้ตซ้ำซ้อน `midi_io.piano_strikes`)
  2. `gpu_refine.py` เกลาท่าให้เนียนบนการ์ดจอ ค่าเริ่มต้น **420 รอบ** (`REFINE_ITERS`, รองรับ CUDA Graph)
  3. `travel_shape.py` ปรับเส้นทาง ลดการแกว่ง และกันชนบน GPU
  4. `tasks/refine-natural-contacts.py` ทำให้ปลายนิ้วกดตรงคีย์และลดการไหลตอนค้าง
  5. `rest_pose.py` ให้มือพักก่อนและหลังเล่น และเก็บมือที่ว่างไว้ใกล้คีย์
  6. `forearm_pass.py` เอียงแขนตามมือที่เอื้อมไป และ `hand_expression.py` เติมจังหวะวลี (เมื่อเปิด `--touch`)
- ตัววิเคราะห์ MIDI: `tasks/analyze_midi_notes.py` เป็นโค้ดของเราเอง ไม่ใช้ Hand-thesia แล้ว
- ไฟล์อื่นที่ระบบนี้เรียกใช้ใน `hand-solver/`:
  - `rig.py`, `keyboard.py`, `metrics.py`, `motion.py`, `midi_io.py`, `midi_note_plan.py`
  - `travel_shape.py`, `hold_calm.py`, `held_sway.py`, `arrival.py`, `anticipation.py`, `arm_model.py`
  - `guarded_contact.py`, `free_pad_clearance.py`, `hand_path.py`, `prepare_baked.py`, `calibrate.py`

### เพลงในคลัง
- เพลงของผู้ใช้อยู่ใน `hand-solver/runs-generator/out-hthesia/` มีแต่เพลงจริง (`studio-*`) ขนาดรวม 187 MB
  - ชื่อโฟลเดอร์ out-hthesia เป็นชื่อเก่า แต่เพลงข้างในสร้างด้วยเครื่องยนต์ของเราเองแล้ว
  - เทคทดสอบย้ายออกไปไว้ที่ `runs-generator/bench-takes/` แล้ว ดูหัวข้อ 3

### ตัวเปิดโปรแกรมและแอปเดสก์ท็อป
- `handoff-bundle/KEYTYR.exe` ใช้ได้กับโฟลเดอร์นี้เท่านั้น ซอร์สโค้ดอยู่ใน `handoff-bundle/launcher/`
- `desktop/` คือแอปฉบับเล่นอย่างเดียว ทำด้วย Electron
  - `main.js` และ `stage.mjs` เป็นซอร์สโค้ด
  - `build/`, `out/`, `release/` และ `node_modules/` สร้างใหม่ได้ทุกเมื่อ

---

## 3. ส่วนทดสอบและวัดผล

เก็บไว้ใช้ตอนแก้เครื่องยนต์ ผู้ใช้ทั่วไปไม่เห็นส่วนนี้

| อะไร | ที่ไหน | ใช้ทำอะไร |
|---|---|---|
| ตัววัดเทียบหลายเพลง | `tasks/variant-bench.py` (5 ท่อน), `tasks/standard-bench.py` | ลองค่าใหม่กับค่าเดิม แล้วดูว่านิ้วตรงคีย์ ลื่น หรือชนกันมากขึ้นหรือน้อยลง |
| ตัววัดเทคนิค | `tasks/technique-measure.py` กับ `technique-fixture.json` | วัดเฉพาะท่ายาก ได้แก่ ออกเตฟ สเกล กระโดด และคีย์ดำ |
| ตรวจเทคเดียวแบบเร็ว | `hand-solver/eval_take.py NAME --fast` | ดูตัวเลขคุณภาพของเพลงหนึ่งเพลง |
| วัดเวลาสร้างมือ | `tasks/iters-sweep.py`, `tasks/stress-test-engine.py` | ดูว่าสร้างนานเท่าไร |
| เทียบสไตล์มือ | `tasks/measure-style-ruler.py` | ใช้ For Elise เป็นไม้บรรทัดเท่านั้น ไม่เอาข้อมูลมาใส่ในแอป |
| ชุดทดสอบโค้ด | `tasks/run-tests.ps1` (รันชุดย่อยทั้งหมดทั้ง Node + Python ไม่ใช้ GPU หนัก), `hand-solver/test_*.py`, `*.test.mjs`, `piano-audio/engine.test.mjs`, `tasks/test_rebake_queue.py`, `tasks/test-queue-clock.mjs` | เช็กว่าแก้แล้วไม่พัง (`handoff-bundle/run-tests.bat` เป็นสคริปต์เก่าที่อ้าง Unity) |
| ผลการวัด | `tasks/variant-bench-*.json` (70 ไฟล์) | ผลวัดเก่า ไม่ถูกเก็บเข้า git ยังอยู่ที่เดิม เพราะคอมเมนต์ในโค้ดเครื่องยนต์อ้างชื่อไฟล์พวกนี้เป็นหลักฐาน |
| เทคทดสอบ | `runs-generator/bench-takes/vb-*` (205 ไฟล์, 153 MB) | มือที่สร้างตอนทดสอบ ตัววัดอ่านไฟล์จาก `out-hthesia/` เท่านั้น ถ้าจะวัดเทคเก่าซ้ำ ต้องย้ายกลับไปที่นั่นก่อน (ดู README.txt ในโฟลเดอร์) |

### สวิตช์ทดลอง (ตั้งตัวแปร `KEYTYR_EXP` ตอนสร้างมือ)
- ถ้าไม่ตั้งอะไร เครื่องยนต์จะทำงานแบบมาตรฐาน
- ใส่สวิตช์ที่ขึ้นต้นด้วย `no` เพื่อปิดของที่เปิดเป็นค่าเริ่มต้นอยู่แล้ว
  - `nobiomech` ปิดชุดท่าทางแบบชีวกลศาสตร์ (เปิดตั้งแต่ 25 พ.ย.)
  - `noarmangle` ปิดการเอียงแขน
  - `norestpose` ปิดท่าพักมือ
  - `noarmweight` ปิดน้ำหนักแขน
  - `noclose` ปิดการหุบนิ้วที่ไม่ได้ใช้
  - `nocurl`
  - `norelsplit`
  - `noreform`
- สวิตช์ที่ยังเป็นการทดลอง ไม่ได้เปิดเป็นค่าเริ่มต้น: `holdy`, `holdy2`, `fold`, `compact`, `shallow`, `arc`, `rest`, `rest2`, `lowidle` และอื่น ๆ ใน `own_gen.py` กับ `gpu_refine.py`

---

## 4. ของเก่า: แอปไม่ได้ใช้แล้ว เก็บไว้เป็นประวัติ

ย้ายไปไว้ใน `archive/` แล้วเมื่อ 2026-11-26 จำนวน 88 ไฟล์และโฟลเดอร์ โครงโฟลเดอร์ข้างในเหมือนที่เดิม
เช่น `tasks/plan.md` ตอนนี้อยู่ที่ `archive/docs/tasks/plan.md` ถ้าต้องการไฟล์ไหนกลับ ให้ย้ายกลับไปที่เดิมได้เลย

- **`archive/docs/`:** เอกสารเก่าที่ไฟล์นี้แทนแล้ว
  - `START-HERE.md` และ `HANDOFF.md` ทั้งสองที่
  - `CURRENT-STATUS.md`
  - ใน `tasks/`: `plan.md`, `todo.md`, `NEXT-PLAN`, `DIRECTION`, `ARCHITECTURE-REPORT`, `QUOTA-PAUSE`, `NATURAL-ENGINE-HANDOFF`
  - ใน `hand-solver/`: `CODEX-CONTINUATION`, `EXPERIMENTS-2026-11-11` (ทั้ง .md และ .json), `NEXT-EXPERIMENT-PLAN`
- **`archive/old-engine/`:** สคริปต์เครื่องยนต์รุ่นก่อน
  - ใน `tasks/`: `p2_*`, `audit-*`, `trial-*` (ยกเว้น `trial-finger-anatomy.py` ที่ยังใช้), `bake-natural-*`, `refine-natural-travel`, `restore-natural-score`, `shape-baked-gesture`, `test-hold-corpus`, `test-natural-*`, `inspect-full-p2-fingering`, `eval-multi-song-own`
  - ใน `hand-solver/`: `trial-*`, `trajectory-*`, `resume-*`, `finish-*`, `replay-slip`, `compare-replay`, `retrieve`, `fit_points`, `run_midi`, โฟลเดอร์ `neural/` และ `pm/`
- **ยังอยู่ที่เดิม ทั้งที่ดูเหมือนของเก่า เพราะยังมีไฟล์อื่นเรียกใช้:**
  - `hand-solver/gen/`: `gpu_refine`, `motion`, `solver` และ `refine-natural-contacts` เรียกใช้
  - `stability.py`: `solver.py` ใช้
  - `autotune_retarget.py`: ทาง Hand-thesia ใช้
  - `handoff-bundle/character-viewer/` และ `piano-hands/`: โค้ดมือและคีย์ของแอปโหลดไฟล์จากที่นี่
  - `finger-sim/` และ `natural_fingers.py`: `run-tests.bat` ใช้
  - `handoff-bundle/README.md`: แอปเดสก์ท็อปกับหน้าเครดิตอ้างถึง
  - สคริปต์สร้างมือทุกตัว (`build-blender-hands-*`, `build-natural3*`, `apply-cc0-hand-skin.py` และอื่น ๆ): เป็นส่วนงานโมเดลมือของ Codex และ v7 ต่อยอดจากสคริปต์ v4
  - โมเดลมือ `hand-workshop/blender-v3..v8`: หน้า workshop และหน้า viewer ยังเปิดใช้
- **ลิงก์เก่าที่ยังชี้ไปที่เดิม:** เอกสารเก่าบางไฟล์และคอมเมนต์ 1 จุดใน `hand_path.py` ยังเขียนตำแหน่งเดิม ไฟล์พวกนั้นตอนนี้อยู่ใน `archive/` ที่ตำแหน่งเดียวกัน
- **สำเนาสำรอง:**
  - `KEYTYR-v1.0-Drive-Backup/` (505 MB)
  - `runs-generator/library-backup-2026-11-26/` (196 MB)
  - `runs-generator/removed-duplicates-2026-11-26/` (11 MB)

---

## 5. ห้ามแจกต่อ: ใช้ศึกษาในเครื่องเท่านั้น

- `external/3D-piano-animator` (Hand-thesia) และ `external/concert-creator-ai` ไม่มีสัญญาอนุญาต
  - เอาไปแจกไม่ได้
  - ห้ามคัดลอกโค้ดของสองตัวนี้มาใส่ในแอป
  - ทางเลือก `--engine handthesia` กับ `hand-solver/retarget_hthesia.py` ใช้ได้ในเครื่องนี้เท่านั้น
- ข้อมูลที่ดึงมาจาก Concert Creator: `handoff-bundle/inventory/`, `layout-export/`, `CONCERT-CREATOR-ANALYSIS.md`, `HAND-*.md`, `SERVER-ANALYSIS.md`, `SCENE-SUMMARY.md`, `MODELS-AND-SCRIPTS.md`, `HOW-IT-WORKS.md`, `export_*.py`, `extract_all.py`
- ข้อมูลที่ห้ามใช้เชิงการค้า (NC) ห้ามอยู่ในสิ่งที่แจก ได้แก่
  - FurElise ใช้เป็นไม้บรรทัดวัดเท่านั้น
  - SKY-Piano ใช้ส่วนตัวเท่านั้น

---

## 6. งานที่เหลือ

### ทำเสร็จแล้ว แต่ยังไม่ได้ตรวจหรือยังไม่ได้รัน
1. **ผิวแขน:** เสร็จแล้ว 2026-11-26 สร้างไฟล์มือใหม่แล้ว แขนมีสีและผิวละเอียดแบบเดียวกับหลังมือ ไม่มีเส้นเลือด (ผู้ใช้ไม่เอาเส้นเลือดบนแขน)
   - ภาพเทียบก่อนและหลัง: `tasks/forearm-before-after.png`
   - เส้นสีแดงที่ข้อมือ: แก้แล้วเหมือนกัน สาเหตุคือผิวต้นฉบับมีวงสีแดงกว่าปกติตรงข้อมือ ตอนนี้สีเท่ากับผิวรอบ ๆ แล้ว ภาพเทียบ: `tasks/wrist-line-before-after.png`
   - ขีดดำบนหลังมือ (เส้นเลือดและร่องระหว่างกระดูกมือ): ทำให้นุ่มและจางลงแล้ว ภาพเทียบ: `tasks/hand-lines-before-after.png` รอผู้ใช้ยืนยันว่าตรงจุดที่เห็นหรือไม่
   - เส้นบาง ๆ บนแขน (รอยต่อของลายผิว): แก้แล้ว ภาพเทียบ: `tasks/arm-seams-before-after.png`
   - รอยพับข้อนิ้ว: นุ่มขึ้น ชัดเฉพาะด้านบนแล้วจางลงด้านข้าง
   - แถบเอ็นยาวบนหลังมือ: จางลงมากแล้ว ภาพเทียบ: `tasks/hand-tendons-before-after.png`
2. **การทดสอบ `lowidle`:** ให้นิ้วที่ไม่ได้ใช้ลอยต่ำลง ทดสอบที่ Fujii 66-82 วินาที แต่ถูกหยุดกลางทาง จึงยังไม่มีผล
3. **อัดวิดีโอทั้งเพลงแบบวาดทีละเฟรม:** ทดสอบแล้วที่ 1080p 60 fps แต่ยังไม่ได้ลองที่ 4K
3b. **หน้าวิธีใช้ตอนเปิดครั้งแรก:** ตรวจในแอปแล้วเมื่อ 2026-11-26 ทั้งภาษาไทยและอังกฤษ จอ 1600x900 และ 1366x768
   - หน้านี้ขึ้นครั้งเดียวหลังเลือกโหมดในหน้าแรก (`settings.guideSeen`) และเปิดอีกได้จากปุ่ม ? ด้านบน
   - เนื้อหาบอกขั้นตอนทำวิดีโอ วิธีเล่นสด และปุ่มลัด
   - ฉบับ Player จะไม่เห็นขั้นตอน "สร้างมือ"
   - ไฟล์ที่แก้: `studio-app.html` (`#guide-dialog`, `#btn-help`), `keytyr-app.mjs`, `keytyr-i18n.mjs` (`guide.*`), `keytyr-settings.mjs`, `styles/studio-app.css`
   - `README.md` ที่โฟลเดอร์หลักเขียนไว้สำหรับคนที่เจอโปรเจกต์บน GitHub

3c. **เอฟเฟกต์ใหม่ (2026-11-27):** หลุมดำแบบสมจริง, ไฟเวทีตามโน้ต (`note-stage-lights.mjs`), ลุคภาพยนตร์ (ใน `stage-engine.mjs`), พรีเซ็ต Concert Hall ตรวจในแอปแล้ว ยังไม่ได้ลองอัดวิดีโอทั้งเพลงด้วยลุคภาพยนตร์
3d. **อัปเดตคิว เอนจิน GPU ส่งออก 4K และแพ็กเกจ Player (2026-12-15):**
   - แยกโปรไฟล์ `classic` / `lookahead` ใน `motion_profile.py` และรวมโน้ตซ้ำ (`piano_strikes`)
   - ย้าย `Kt` ออกนอกลูป CUDA Graph ใน `gpu_refine.py` แก้ fallback โหมด eager และแคชแฟล็ก `KEYTYR_EXP` นอกลูป
   - เพิ่มความแข็งแรงคิวสร้างมือ: นาฬิกา `keytyr-queue-clock.mjs`, backoff ตอนออฟไลน์, ค่ามัธยฐาน `contacts`, กัน `Popen` ทำ worker ดับ, ผ่อนผัน stale 30 วิช่วงบูต, หยุด worker ตอนปิดเซิร์ฟเวอร์, ใช้ค่า `STAGE_OVERHEAD` ร่วมกัน, รองรับ `REFINE_CHUNK=auto`, และกัน cross-origin `POST` + บล็อกการเสิร์ฟ `.git`/`.venv*` ใน `serve-viewer.py`
   - ส่งออก MP4 (`keytyr-offline-video.mjs`): เพิ่ม H.264 Level 5.2 (`avc1.640034`) สำหรับ 4K 60 fps, เขียน `moov` ไว้ต้นไฟล์ (faststart), รองรับ `ctts` + `edts`/`elst` สำหรับ B-frame, และกันลูป `dequeue` ค้างเมื่อ encoder พังหรือยกเลิก
   - Electron Player: เพิ่ม MIME `.webp` และตรวจ `will-navigate` ด้วย `URL.origin` ใน `desktop/main.js`; เปลี่ยน `desktop/stage.mjs` ให้อ่านรายชื่อเพลงจาก `desktop/songs-manifest.json` (หรือ `--all-songs` สำหรับบิลด์ส่วนตัว) และบีบ `hands-natural5/6.glb` ในชุดส่งออกด้วย
   - เพิ่มสคริปต์รันเทสต์เร็ว `tasks/run-tests.ps1` และเพิ่ม `KEYTYR-Touch-Preview.html` / `KEYTYR-Hand-Lab.html` / `*.slice.mid` ใน `.gitignore`

### ท่ามือที่ยังมีปัญหา
4. My Heart วินาทีที่ 188: โน้ตยาว 30 มิลลิวินาที นิ้วโป้งกับนิ้วก้อยต้องห่างกันเกินกว่ามือคนจะเอื้อมถึง ต้องแก้ตอนเลือกมือหรือเลือกนิ้ว
5. นิ้วไหลเล็กน้อยตอนกดค้างนาน
6. For Elise ท่อน 085 มีนิ้วจมลงในคีย์
7. Boyd วินาทีที่ 198.6 มือสองข้างไขว้กัน สาเหตุคือไฟล์ MIDI แยกมือมาแบบ 2 แทร็ก (ยังไม่ได้ตรวจซ้ำหลังเครื่องยนต์เปลี่ยน)
8. รายการที่ยังเปิดใน `hand-solver/REALISM-CHECKLIST.md`
   - ข้อ 16: ผิวยังดูแข็ง ไม่นุ่มเหมือนแสงลอดผิว
   - ข้อ 17: ง่ามนิ้วโป้งหนาเกิน ดูเหมือนตีนเป็ดตอนกางนิ้ว
   - ข้อ 18 (หลังมือ) และข้อ 19 (มือเคลื่อนไปคอร์ดแรก) น่าจะดีขึ้นแล้วจาก Natural 4 และท่าพักมือ แต่ยังไม่ได้ปิดในรายการ

### ต้องตัดสินใจ
9. **แจกฉบับที่สร้างมือจาก MIDI ได้:** ต้องรวม Python, PyTorch และไดรเวอร์การ์ดจอเข้าไปในตัวติดตั้ง ไฟล์ใหญ่มาก และต้องดาวน์โหลดของเพิ่ม ตอนนี้แจกได้แค่ฉบับเล่นอย่างเดียว
10. **เก็บงานเข้า git:** commit ล่าสุดคือ 25 พ.ย. หลังจากนั้นมีไฟล์ที่แก้แล้วยังไม่ได้ commit 23 ไฟล์ และไฟล์ใหม่อีกหลายไฟล์
11. **ไฟล์ Blender (.blend) ของ Natural 4:** ยังไม่มี ถ้าวันหนึ่งต้องแก้มือในโปรแกรม Blender จะต้องสร้างก่อน
12. **สัญญาอนุญาตของ KEYTYR เอง:** ยังไม่ได้เลือก ถ้าจะเป็นโอเพนซอร์ส ต้องมีไฟล์ LICENSE เช่น MIT หรือ GPL ซึ่งกำหนดว่าคนอื่นเอาโค้ดไปใช้ต่อได้แค่ไหน

---

## 7. การจัดไฟล์

ทำครบทุกข้อแล้วเมื่อ 2026-11-26
- **A-C:** ย้ายไฟล์อย่างเดียว
- **D-F:** ผู้ใช้สั่งให้ลบ ผมส่งทั้งหมดไปที่ถังขยะ (Recycle Bin) ราว 1.4 GB รวม `__pycache__` ทุกโฟลเดอร์ ยังกู้คืนได้จนกว่าจะล้างถังขยะ
- **ยังเก็บไว้:** `desktop/node_modules` (401 MB) เพราะถ้าลบ จะต้องดาวน์โหลดใหม่ถึงจะสร้างแอปเดสก์ท็อปได้ และไฟล์ zip ของแอปใน `desktop/out`

ตารางด้านล่างเป็นแผนเดิม เก็บไว้ให้รู้ว่าแต่ละข้อหมายถึงอะไร

| ข้อ | ทำอะไร | ได้ที่คืน | สถานะหรือความเสี่ยง |
|---|---|---|---|
| A | ย้ายเอกสารเก่าไปไว้ที่ `archive/docs/` | น้อย | ทำแล้ว |
| B | ย้ายสคริปต์เก่าไปไว้ที่ `archive/old-engine/` | น้อย | ทำแล้ว ก่อนย้ายเช็กแล้วว่าไม่มีไฟล์ที่ยังใช้งานเรียกไฟล์ที่ย้าย |
| C | ย้ายเทคทดสอบ `vb-*` ไปไว้ที่ `runs-generator/bench-takes/` | ไม่ได้ที่คืน แต่แยกของจริงออกจากของทดสอบ | ทำแล้ว ไฟล์ผลวัด `variant-bench-*.json` ยังอยู่ที่เดิม (เหตุผลดูหัวข้อ 3) |
| D | ลบไฟล์ที่สร้างใหม่ได้: `desktop/build`, `desktop/release`, โฟลเดอร์ใน `desktop/out` (เก็บ zip ไว้), `.playwright-mcp/`, `__pycache__/`, `.ruff_cache/` | ประมาณ 1.3 GB | ต่ำ เพราะสร้างใหม่ได้ด้วย `npm run package` |
| E | ลบสำเนาสำรอง: `library-backup-2026-11-26` และ `removed-duplicates` | ประมาณ 200 MB | กู้คืนเพลงจากสำรองไม่ได้อีก |
| F | `KEYTYR-v1.0-Drive-Backup/` (505 MB) | | ให้คุณตัดสินใจ เพราะอาจเป็นสำเนาที่อัปขึ้น Drive แล้ว |

---

## 8. เก็บไว้ที่ไหน: GitHub หรือ Google Drive

ตัวเลขวัดเมื่อ 2026-11-26 ตอนนั้นโปรเจกต์ยังไม่ได้เชื่อมกับ GitHub (git ไม่มี remote)

GitHub รับไฟล์ได้ไฟล์ละไม่เกิน 100 MB (ไฟล์เกิน 50 MB จะขึ้นคำเตือน) และทั้งคลังไม่ควรเกิน 1-5 GB

| อะไร | ขนาด | เก็บที่ไหน |
|---|---|---|
| โค้ดทั้งหมด มือ 3 มิติ เอกสาร (ไฟล์ที่ git เก็บอยู่ 407 ไฟล์) | 210 MB ไฟล์ใหญ่สุดคือ `piano-hands-v8.blend` 70 MB | GitHub ได้ |
| ไฟล์ใหม่ที่ยังไม่ได้ commit: มือ Natural 2/3/4, .blend, แอปเดสก์ท็อป, ตัวเปิดโปรแกรม | 157 MB ใหญ่สุด 40 MB | GitHub ได้ |
| เสียงเปียโน Salamander (`piano-audio/salamander/*.flac`) | ประมาณ 30 MB | GitHub ได้ (CC BY 3.0 แจกต่อได้) แต่ตอนนี้ถูกตั้งให้ git ข้าม ต้องลบบรรทัด `*.flac` ใน `.gitignore` ก่อน |
| เพลงในคลัง (`out-hthesia/studio-*`) | 187 MB ไฟล์ใหญ่สุด 48 MB | Google Drive เพราะเป็นเพลงที่มีลิขสิทธิ์ของคนอื่น และไฟล์ใหญ่ |
| แอปเดสก์ท็อป zip | 375 MB | หน้า Releases ของ GitHub (รับได้ไฟล์ละไม่เกิน 2 GB และไม่ทำให้คลังหนัก) หรือ Google Drive |
| `.venv-*`, `desktop/node_modules`, `external/` | ใหญ่ | ไม่ต้องเก็บ เพราะติดตั้งใหม่ได้ ส่วน `external/` ไม่มีสัญญาอนุญาต ห้ามอัปโหลด |

**ถ้าจะตั้งคลังเป็นสาธารณะ (public):** ใน git ตอนนี้มีไฟล์ที่ได้มาจาก Concert Creator ได้แก่ `handoff-bundle/inventory/`, `layout-export/`, `CONCERT-CREATOR-ANALYSIS.md`, `SERVER-ANALYSIS.md` และเอกสาร `HAND-*.md`
- ต้องเอาไฟล์พวกนี้ออก ทั้งจากไฟล์ปัจจุบันและจากประวัติ commit เก่า
- ทางที่ง่ายกว่าคือเริ่มคลัง public ใหม่โดยไม่เอาประวัติเดิมไปด้วย

**ถ้าเป็นคลังส่วนตัว (private):** เก็บทั้งหมดได้ GitHub ให้ใช้คลัง private ฟรี

---

## 9. กติกาที่ต้องรักษา

- ตอบผู้ใช้เป็นภาษาไทย ใช้คำง่าย สายตาของผู้ใช้เป็นตัวตัดสินสุดท้าย
- ถามก่อนทุกครั้งที่จะดาวน์โหลด หรือรันโค้ดจากภายนอก ห้ามกรอกรหัสผ่านหรือกดยอมรับเงื่อนไขแทนผู้ใช้
- ห้ามมีข้อมูลหรือโมเดลที่ห้ามใช้เชิงการค้าในสิ่งที่แจก เพราะผู้ใช้คนอื่นอาจนำวิดีโอไปหารายได้
- ทุกครั้งที่แก้เครื่องยนต์ ให้วัดผลด้วย `variant-bench.py` หลายเพลง ไม่ใช่เพลงเดียว และตรวจกับท่อนที่ไม่เคยใช้จูนอย่างน้อยหนึ่งครั้ง
- แบ่งงาน: Claude ดูแล `hand-solver/` ส่วน Codex ดูแลโมเดลมือ ข้อมูลคีย์บอร์ด เสียง และ export
  - ห้ามเขียนทับไฟล์ของอีกฝ่ายเพื่อให้การทดสอบผ่าน
  - รายละเอียดอยู่ใน `tasks/CLAUDE-WORK-OWNERSHIP.md`
