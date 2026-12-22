# มือล่าสุดสำหรับ AI ที่จะทำต่อ

## 2026-12-14 · Natural 6 เป็นรุ่นเลือกเพิ่ม

- เลือกในเมนูแบบมือหรือเปิด `hand-workshop/index.html?model=natural6` ค่าเริ่มต้นยังเป็น Natural 4
- สร้างด้วย `python handoff-bundle/build-natural6.py` จาก Natural 5 ใช้ NumPy และ Pillow เพื่ออ่านสีจาก GLB ได้ `hands-natural6.glb` (~21 MB) และ `hands-natural6.rig.json`
- โหนกโคนนิ้วทั้งสี่ลดความสูงทั้งในท่าพักและตอนงอ เก็บจุดสัมผัสเดิมไว้ แอตทริบิวต์ `_PIGMENT` เก็บสีผิวร่วมและน้ำหนักการเกลี่ยตรงรอยต่อ UV ส่วนเฉดเล็บและการตอบสนองเมื่อกดอยู่ใน `hand-workshop/correctives.mjs`
- ใช้โครงกระดูกและระบบแผนที่/shader ร่วมกับ Natural 5 ตรวจใน Studio ด้วย `await (await import('./natural5.browser-test.mjs')).checkNatural6()`

## 2026-12-13 · Natural 5 เป็นรุ่นเลือกเพิ่ม

- เลือกในเมนูแบบมือหรือเปิด `hand-workshop/index.html?model=natural5` ค่าเริ่มต้นยังเป็น Natural 4
- สร้างด้วย `python handoff-bundle/build-natural5.py` จาก Natural 4 ใน `hand-workshop/blender-v8` ใช้แผนที่รอยพับและหน้ากากของ Natural 4 ร่วมกัน
- ปรับผิวรอบข้อมือ โคนนิ้ว และเอ็นหลังมือด้วยตำแหน่งจุดยอดกับรูปทรงตอนงอ คงโครงกระดูก น้ำหนัก และพื้นที่สัมผัสรัศมี 12 มม. รอบจุดแตะคีย์ในท่าพัก
- วัสดุใน `hand-workshop/correctives.mjs` ใช้ `_TISSUE`, `_PLATE` และ `_CREASE` จาก GLB เพื่อแสดงสีเล็บและผิวตามองศานิ้วและช่วงกดคีย์ รายละเอียดเฉพาะของ shader จะเห็นใน KEYTYR
- ทดสอบด้วย `await (await import('./natural5.browser-test.mjs')).checkNatural5()` ในหน้า Studio หรือส่งออบเจ็กต์ที่จับคู่ชื่อเพลงกับ motion เข้าไปเพื่อเทียบทุกเฟรม
- สร้างไฟล์เทียบออฟไลน์ด้วย `python tasks/build-touch-preview.py external/runs/hand-lab-1213 external/runs/natural5/KEYTYR-Natural-5.html --models` โดยสร้างโฟลเดอร์ปลายทางก่อน

## อัปเดต 2026-11-25: มือที่แอปใช้เป็นค่าเริ่มต้นคือ Natural 4

ผู้ใช้สั่งให้ Natural 4 เป็นค่าเริ่มต้น (`handStyle: 'natural4'` ใน `hand-solver/keytyr-settings.mjs` และ `stage-engine.mjs`) ค่าที่บันทึกไว้เป็น `'natural'` แบบเก่าจะย้ายมาเป็น Natural 4 หนึ่งครั้ง (`layers.handDefault: 4`) ถ้าผู้ใช้เลือก "สมจริง" (v8) ทีหลัง ระบบจะเก็บตามที่เลือก

- ไฟล์: `hand-workshop/blender-v8/hands-natural4.glb`, `hands-natural4.rig.json`, `natural4-l/r-flex.png`, `natural4-l/r-mask-0..4.png`
- สร้างด้วย `python handoff-bundle/build-natural4.py` (ต้องมี numpy + Pillow; `.venv-gpu` ไม่มี Pillow) ใช้ Natural 2 เป็นต้นทาง
- โครงกระดูก น้ำหนักผิว UV morph จุดกดปลายนิ้ว และเล็บ เหมือน Natural 2 ทุกค่า จึงไม่ต้องสร้าง calibration หรือ motion ใหม่
- เพิ่ม: ข้อนิ้ว เอ็น และเส้นเลือดบนหลังมือ, รอยพับข้อนิ้วแบบนุ่มที่เปลี่ยนตามมุมงอ (เหยียดแล้วชัด งอแล้วตื้น), AO map (กันแสงฟ้าส่องเข้าง่ามนิ้วเป็นรอยขาว), sheen
- ที่ลองแล้วไม่ดี: รอยย่นเส้นเล็กไขว้กันกับรอยแตกกิ่ง (ดูเหมือนรอยถลอก), รอยลาดชันเกิน 0.35 (ดูเหมือนรอยแตก)
- ยังไม่มีไฟล์ .blend ของ Natural 4 ส่วนรายละเอียดอยู่ใน `tasks/MASTER-PLAN-LOG.md` (2026-11-25)
- 2026-11-26: `hands-natural2.glb` และ `hands-natural4.glb` ถูกบีบด้วย `python tasks/pack-hand-glb.py FILE.glb` (41 -> 14 MB, 40 -> 13 MB): morph corrective เก็บแบบ sparse เฉพาะจุดที่ขยับ ภาพเหมือนเดิม (ต่างไม่เกิน 1/255) ถ้ารัน `build-natural2.py` ใหม่ ไฟล์จะกลับมาใหญ่ ให้รัน pack ซ้ำ ส่วน `build-natural4.py` อ่าน Natural 2 ที่บีบแล้วได้ และผลที่ได้ก็เล็กตามไปเอง

ข้อมูลด้านล่างเป็นของรุ่นเก่า

รุ่นปัจจุบัน: **blender-hands-v7** เก็บไฟล์จริงไว้ในโฟลเดอร์โปรแกรมแล้ว ไม่ใช่ไฟล์ชั่วคราว

## ไฟล์ที่ต้องเปิด

- แก้โมเดลใน Blender: [piano-hands-v7.blend](hand-workshop/blender-v7/piano-hands-v7.blend)
- โมเดลที่หน้าเว็บโหลดจริง: [hands-v7.glb](hand-workshop/blender-v7/hands-v7.glb)
- ข้อมูลกระดูก แกนงอ corrective และ hash: [hands-v7.rig.json](hand-workshop/blender-v7/hands-v7.rig.json)
- โค้ดสร้างรุ่นนี้: [build-blender-hands-v7.py](build-blender-hands-v7.py)
- หน้าดูโมเดล: [hand-workshop/index.html](hand-workshop/index.html)
- ผลตรวจรูปทรง: [verification.json](hand-workshop/blender-v7/verification.json)
- ผลตรวจทิศนิ้วโป้ง: [thumb-verification.json](hand-workshop/blender-v7/thumb-verification.json)

โฟลเดอร์หลักในเครื่อง: `C:\Users\satay\Desktop\PIANO\handoff-bundle`

เปิดเว็บผ่าน `http://127.0.0.1:8000/handoff-bundle/hand-workshop/?rev=7` ขณะรัน `serve-viewer.py` หรือ `start-viewer.bat`

## รายละเอียดที่ AI ต้องรักษา

v7 มีมือสองข้าง รวม 34 กระดูก และ corrective 14 ตัวต่อมือ เล็บเป็นส่วนเดียวกับผิวมือ ไม่มีแผ่นเล็บแยกแล้ว ใช้ roughness map แยกความเงาของเล็บ ส่วนผิวใช้ MakeHuman CC0 เก็บแหล่งที่มาใน `hand-workshop/source-makehuman/` และ manifest ไม่ใช่โมเดลหรือ texture Concert Creator ที่นำมาทำซ้ำโดยตรง

นิ้วโป้งเปลี่ยน rest basis จาก v3-v6 ประมาณ 85–90 องศา เพื่อให้ตรงกับเล็บเดิมที่หันด้านข้าง แกน flex พับเข้าทางนิ้วก้อย แกน abduction แยกออกจากระนาบฝ่ามือ ขอบเขต abduction คือ -15 ถึง +45 องศา ส่วน cmcRoll คือ -35 ถึง +35 องศาเทียบกับ rest pose ใหม่ อ่านค่าจริงจาก manifest และประกอบ `qRest * qFlex * qAbduction * qRoll`

ใช้ relative morph ก่อน linear blend skinning ตามสูตรใน manifest ตรวจชนจากผิวมือจริง GLB ไม่ใช่แผ่นเล็บแยกหรือขนาด proxy ของรุ่นก่อน

ไฟล์ .blend เปิดที่เฟรม 80 สำหรับดูท่างอ เฟรม 1 คือท่าพัก ส่วนเฟรม 40/80/120/200/240 คือท่าตรวจ ต้องส่งออก bind ที่เฟรม 1 ตาม builder

## การสร้างและตรวจ

รัน `build-blender-hands-v7.py` ด้วย Python ภายใน Blender โค้ดนี้ใช้ pipeline `build-blender-hands-v4.py` และ asset รุ่น v3/v6 เป็นข้อมูลต้นทาง จึงต้องเก็บโฟลเดอร์ `handoff-bundle` ทั้งชุด ไม่ใช่คัดลอกเฉพาะ builder ตัวเดียว

รัน `hand-workshop/verify-blender-v4.py` และ `hand-workshop/verify-thumb-v7.py` ภายในไฟล์ Blender รุ่นใหม่ ตรวจเว็บด้วย `node hand-workshop/preview.test.cjs` จากโฟลเดอร์ handoff-bundle ขณะ server พอร์ต 8000 ทำงาน

ผล v7: native Blender เทียบ GLB ต่างสูงสุดต่ำกว่า 0.001 มม. ในหกท่าตรวจ ทิศงอ CMC/MCP/IP และ abduction ผ่านทั้งสองมือ การตรวจนี้ยังไม่รับรองการชนเปียโนทุกท่าหรือความสมจริงระดับอ้างอิง

## ขอบเขตงานและการแก้ครั้งถัดไป

Claude ดูแล `hand-solver/` ตาม [ใบแบ่งงาน](../tasks/CLAUDE-WORK-OWNERSHIP.md) การเปลี่ยนโมเดลไม่ควรเขียนทับ calibration เพื่อให้ทดสอบผ่าน

ถ้าเปลี่ยนผิว กระดูก แกน หรือความหนา ให้สร้าง revision ถัดไป เช่น v8 เก็บ v7 ไว้ อัปเดต GLB/manifest/hash และ path ในหน้าเว็บด้วย แล้วให้ solver สร้าง calibration และ motion cache ใหม่

GLB SHA-256 ของ v7: `754b5c56902987169f4cc2254d6c7013c8696247d1a7928c8d1bf03aa12e8ad9`
