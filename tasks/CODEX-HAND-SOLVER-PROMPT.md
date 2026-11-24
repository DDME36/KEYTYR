# งาน Codex: ทดสอบและพัฒนาระบบมือบนโมเดล Blender ใหม่

Workspace: `C:/Users/satay/Desktop/PIANO`

ใบงานนี้ใช้กับ Claude Code ได้เช่นกัน อ่าน `tasks/CLAUDE-WORK-OWNERSHIP.md` เพื่อแยกไฟล์ที่รับผิดชอบจาก Codex

ใช้โมเดลมือ Blender version 2 ที่มีอยู่แล้วเพื่อพัฒนาการเล่น MIDI ให้เป็นธรรมชาติและตรวจการชน งานนี้เป็นการลงมือทำและวัดผลบนเครื่อง ไม่ใช่เขียนแผนอย่างเดียว เริ่มจาก calibration และ fixture สั้นก่อนต่อเข้า player หลัก เก็บตัวเล่นเดิมให้ยังเปิดได้ระหว่างพัฒนา

## อ่านก่อนเริ่ม

1. `handoff-bundle/hand-workshop/BLENDER-V2.md`
2. `tasks/hand-motion-brief.md` สำหรับ contract และความรับผิดชอบ
3. `tasks/hand-motion-research.md` สำหรับตัวเลือกเทคนิคและข้อจำกัด
4. `handoff-bundle/hand-workshop/index.html` สำหรับการใช้ rest quaternion และการวางคีย์บอร์ดใหม่
5. `handoff-bundle/character-piano/index.html` กับ `handoff-bundle/piano-hands/` สำหรับ MIDI timing, fingering และเสียงที่มีอยู่แล้ว

เมื่อเอกสารเก่าพูดถึงโมเดลเดิม ให้ใช้ไฟล์ Blender v2 ด้านล่างเป็นโมเดลหลักของงานนี้ โมเดลเดิมใช้เทียบผลเท่านั้น

## โมเดลและพิกัดที่ใช้

- Native model: `handoff-bundle/hand-workshop/blender-v2/piano-hands-v2.blend`
- Web model: `handoff-bundle/hand-workshop/blender-v2/hands-v2.glb`
- Rig manifest: `handoff-bundle/hand-workshop/blender-v2/hands-v2.rig.json`
- Previous geometry check: `handoff-bundle/hand-workshop/blender-v2/verification.json`
- ชื่อกระดูกขึ้นต้น `Piano_L_` / `Piano_R_` รวม 34 bones ไม่ใช่ `CC_Base_*`
- หน่วยเป็นเมตร เวลาเป็นวินาที Quaternion `[x,y,z,w]` ใช้ local rest rotation ของโมเดลประกอบกับ delta ห้ามเขียน rotation ใหม่จาก identity ทับ rest pose
- GLB ใช้ Y-up, +X เสียงต่ำไปสูง, +Z เข้าหาผู้เล่น วัด rest transforms จาก GLB จริง
- หน้า workshop เพิ่ม scene offset ให้มือ โดยเริ่ม Y = 0.052 เมตร และ Z = 0.060 เมตร ค่า slider เปลี่ยน Y ได้ ต้องจัดพิกัด solver/renderer ให้ตรงกันและไม่บวก offset ซ้ำ
- ใช้ `handoff-bundle/hand-workshop/keyboard-layout.json` เป็น layout/geometry กลางของคีย์ใหม่ 88 คีย์ เว็บ workshop โหลดไฟล์นี้จริงแล้ว ไม่ต้องคัดสูตรสร้างคีย์ซ้ำ ไม่ผสม bounding boxes ของเปียโนเก่าใน `calibration/reference-keyboard.json` โดยไม่แปลงและตรวจใหม่
- โมเดลปรับจาก MakeHuman CC0; เก็บ provenance เดิมไว้ ไม่ใช่โมเดล Concert Creator และไม่ได้ปั้นใหม่ทุก vertex

## สภาพเครื่องและ dependency ที่ตรวจแล้ว

วันที่ 8 พฤศจิกายน 2026: CPU Intel Core i5-10400F, 6 cores/12 logical processors; GPU NVIDIA RTX 2070 SUPER, VRAM 8192 MiB โดย `nvidia-smi` มองเห็น GPU ได้ ข้อนี้ไม่ได้ยืนยันว่า PyTorch CUDA หรือ Cycles GPU ถูกตั้งค่าพร้อมแล้ว

Python environment `.venv-model` มี NumPy 2.5.4 และ SciPy 1.18.1 ใช้ interpreter `.venv-model/Scripts/python.exe` ได้เลย ใน environment นี้ยังไม่มี Numba, PyTorch, MuJoCo หรือ Mink ไม่ต้องติดตั้งชุดใหญ่เพื่อเริ่มทดสอบ และไม่แก้ `.venv-audio` ที่ใช้ระบบเสียง

แนวทางแรก: CPU + NumPy/SciPy สำหรับ forward kinematics, constrained fitting และตัววัด ใช้ analytic pose/IK เป็นค่าเริ่ม จากนั้น `scipy.optimize.least_squares(method='trf', bounds=...)` เป็นตัวทดลองแก้หลายจุดสัมผัส ใช้ warm start และแก้เป็นช่วงที่มี overlap พร้อมตรวจความต่อเนื่อง

least-squares มี variable bounds แต่ collision penalty ไม่ใช่ hard collision guarantee ต้องตรวจคำตอบจริง หากข้อจำกัดการชนหรือหลาย contact คุมไม่ได้ ให้ทดลอง [Mink](https://github.com/kevinzakka/mink) แยก environment แล้วเทียบ fixture เดิมก่อนเลือกเป็น dependency หลัก

GPU ใช้แสดงภาพ/เรนเดอร์ได้ งาน optimizer ของมือคู่เล็ก ๆ ให้เริ่ม CPU และวัดก่อน ถ้ามีเหตุผลต้องฝึก/infer neural model หรือทำ batch จำนวนมาก จึงประเมิน PyTorch CUDA แยก ห้ามสรุปว่าเร็วกว่าโดยไม่มีตัวเลข รวมเวลาส่งข้อมูลและช่วงเริ่มต้นด้วย

## ลำดับทำงาน

### 1. ตรวจและปรับ calibration

- ตรวจ parent hierarchy, rest pose, แกน/เครื่องหมาย L/R, thumb CMC/MCP/IP, finger lengths และ world transforms เทียบ Blender กับ GLB
- pad offsets, collision radii และ joint bounds ใน manifest ยังเป็นค่าเริ่มต้น ต้อง fit/ตรวจบน mesh ไม่อ้างว่าเป็นค่าทางกายวิภาคที่ผ่านแล้ว
- ตรวจว่าจุด pad อยู่บนผิวด้านสัมผัสจริง ประเมินทั้งผิว skin หลัง deform และจุดปลายกระดูก แยกผลวัดสองแบบ
- ตรวจชนกับคีย์ดำที่อยู่ติดกัน ตัวเปียโน ฝ่ามือ และอีกมือ ไม่ตรวจเฉพาะคีย์ที่เล่น เริ่ม capsule/box สำหรับคัดคู่ใกล้ แล้วตรวจผิวที่เกี่ยวข้องในกรณีจำเป็น

### 2. ทดลองการเล่นจาก MIDI

- ใช้ note IDs คงที่ แยก note-on/off จาก pedal-extended sound duration และเคารพมือ/นิ้วที่ผู้ใช้ล็อกไว้
- เริ่ม fixture โน้ตขาว/ดำเดี่ยว, โน้ตซ้ำ, คอร์ด, สเกลขึ้นลง/ลอดนิ้วโป้ง, octave, jump และโน้ตยาวซ้อนโน้ตสั้น รวมกรณีเอื้อมไม่ถึง
- รักษา MIDI timing และเสียงต้นฉบับ ห้ามทำให้ผ่านด้วยการลบโน้ต ยืดนิ้ว หรือเปลี่ยนจังหวะเงียบ ๆ เมื่อเอื้อมไม่ถึงให้แจ้งสถานะ
- กำหนด note-on เป็นจังหวะถึงท่ากดที่ทำให้เกิดเสียง จัด approach/press ก่อนหน้านั้น เป้าหมายต้องตามผิวคีย์ที่เคลื่อน ไม่ใช่อ้างผิว rest ตลอด
- sample motion แบบ stateless ใช้ simulation step คงที่ เริ่มทดลอง 1/120 วินาทีแล้วตรวจการเคลื่อนเร็วด้วย step เล็กลงหรือ swept check การดูที่ 120 Hz อย่างเดียวไม่รับรองว่าไม่มีทะลุระหว่างเฟรม

### 3. วัดและแสดงผลจริง

- บันทึก contact error เป็นมม., contact timing error เป็นมิลลิวินาที, joint-limit violations, penetration ที่รุนแรงที่สุดและช่วงเวลา แยก proxy collision กับผลตรวจ mesh
- วัด angular velocity/acceleration/jerk และดูคลิปช้า รอยต่อช่วงและหลัง seek ต้องไม่กระตุกหรือเปลี่ยนท่าเพราะประวัติการเล่น
- เก็บเวลาของ fingering, IK, collision, bake และ playback sampling แยกกัน ใช้ `time.perf_counter()` ระบุจำนวนโน้ต ระยะเพลง fixture การ warm-up และเวอร์ชัน dependency
- ทดสอบทั้งโน้ตเดี่ยวและคอร์ด ไม่ใช้ผล 1,000 โน้ตเดี่ยวแทนทุกเพลง รายงาน memory peak เมื่อคำนวณทั้งเพลง
- มีคลิปหรือหน้าเว็บเปิดดูโมเดลใหม่เล่น fixture ได้ พร้อมข้อมูล trace ที่ตรวจซ้ำได้ แล้วค่อยต่อเข้า character-piano player ผ่าน adapter

### 4. รักษาความเร็วขณะใช้งาน

- bake/cache ท่าที่คำนวณแล้ว โดยผูกกับ MIDI, solver, rig และ keyboard revision ไม่ optimize ทั้งเพลงใน render loop
- ใช้ array operations, precomputed transforms และ Jacobian ที่เหมาะกับงานเมื่อ profiling ชี้ว่าคุ้ม ก่อนเพิ่ม GPU framework
- อย่าแบ่งเฟรมต่อเนื่องไปหลาย core แบบไม่มีเงื่อนไขเชื่อม เพราะท่าหนึ่งพึ่งผลก่อนหน้า ใช้หน้าต่างที่มี overlap และตรวจขอบหน้าต่าง
- ตอน playback ให้เว็บ sample pose ที่เวลาเพลง ใช้ GPU วาดภาพตามปกติ ไม่เรียก Blender render เพื่อวัดตัว solver ทุกเฟรม
- `hand-workshop/preview.test.cjs` ใช้ Edge headless พร้อม SwiftShader เพื่อทดสอบการทำงาน ผลนั้นไม่ใช่ benchmark RTX 2070 SUPER ต้องวัด hardware rendering แยกและบันทึก renderer/device ที่ใช้จริง

## ขอบเขตไฟล์และผลส่งมอบ

ใช้ `handoff-bundle/hand-solver/` สำหรับ solver/adapter และ fixture ของงานนี้ แยกตัวทดลอง Python จาก UI นำ math/helper ที่มีอยู่มาใช้ ไม่ต้องเขียน quaternion library ใหม่ทั้งหมด ก่อนแก้ source โมเดลหรือระบบเสียง ให้อธิบายหลักฐานว่าทำไมงาน solver จำเป็นต้องแตะส่วนดังกล่าว

ส่งผลที่รันได้: คำสั่งทดสอบ, หน้าเว็บ/คลิป fixture, calibration ที่อัปเดตพร้อมที่มาค่า, ตารางความแม่นยำ/การชน/ความลื่น/เวลา, รายการที่ยังไม่ผ่าน และไฟล์ที่แก้ การผ่านโครงสร้าง 34 bones หรือการที่ภาพดูขยับได้ ยังไม่ใช่การผ่านความเป็นธรรมชาติหรือการชน

## คำสั่งตรวจฐานที่มีอยู่

```powershell
& 'C:/Program Files/Blender Foundation/Blender 5.2/blender.exe' --background handoff-bundle/hand-workshop/blender-v2/piano-hands-v2.blend --python-exit-code 1 --python handoff-bundle/hand-workshop/verify-blender.py
node handoff-bundle/hand-workshop/preview.test.cjs
```

ตัวตรวจสองตัวนี้ผ่านแล้วในงานสร้างโมเดล แต่ยังไม่มี MIDI/contact solver ใหม่ให้ตรวจ งานนี้ต้องเพิ่มหลักฐานส่วนดังกล่าวเอง

## แหล่งอ้างอิงเครื่องมือ

- [SciPy least_squares](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.least_squares.html): nonlinear least-squares และ variable bounds ไม่ใช่ระบบกันชนสำเร็จรูป
- [Mink](https://github.com/kevinzakka/mink): differential IK, joint/velocity limits และ collision avoidance สำหรับทดลองเมื่อจำเป็น
- [PyTorch CUDA semantics](https://docs.pytorch.org/docs/stable/notes/cuda.html): การใช้ CUDA tensors/device และข้อควรตรวจเมื่อทำ GPU workloads ไม่มีการทดสอบ PyTorch CUDA ในเครื่องนี้จากการเตรียมใบงาน
