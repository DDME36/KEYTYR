# มือล่าสุดสำหรับ AI ที่จะทำต่อ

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
