# ใบงาน Claude Code: การเลือกนิ้วและการเคลื่อนไหวมือเปียโน

วันที่ 8 พฤศจิกายน 2026

Claude Code ตรวจใบงานแบบ read-only แล้ว ผลอยู่ใน `claude-consultation.md` การแก้สัญญาด้านล่างรวมข้อเสนอที่ Codex ตรวจและเลือกใช้ ยังไม่มีการให้ Claude เขียน solver จากงานนี้

## สถานะและสิ่งที่จะเริ่มทำได้

ผู้ใช้ต้องการแอปเว็บมุมบน แสดงมือสองข้างเล่นตาม MIDI คำนวณและเรนเดอร์บนคอมทั้งหมด งานนี้เริ่มวิจัยและเขียน solver ด้วยโมเดลเดิมได้ ยังไม่มีโมเดลมือใหม่และ adapter ตามสัญญาด้านล่างครบ ห้ามรายงานว่าเชื่อม rig ใหม่หรือกันชนสมบูรณ์ก่อนทดสอบจริง

อัปเดตงานโมเดล: มี anatomical study ใน `handoff-bundle/hand-workshop/blender-v2/` แล้ว อ่าน `handoff-bundle/hand-workshop/BLENDER-V2.md` ก่อนใช้ มีไฟล์ .blend, GLB และ rig JSON สำหรับทดสอบ โมเดลนี้ปรับจาก MakeHuman CC0 ไม่ใช่ Concert Creator ยังไม่ได้ต่อกับ MIDI player และ pad/collision/limits ยังต้อง calibrate ข้อความสถานะเดิมด้านบนหมายถึงยังไม่มี rig ใหม่ที่พร้อม solve ครบสัญญา

เริ่มด้วยโมเดล `extracted/character-female.glb` ที่หน้าเล่นปัจจุบันใช้อยู่ เก็บโมเดลนี้เป็นข้อมูลอ้างอิงภายใน ไม่ใช้มือแยก `4317_SkinnedHand.glb` แทนโดยไม่ทำ bone map เพราะใช้ชื่อกระดูกต่างกัน

## แบ่งความรับผิดชอบ

| ผู้รับผิดชอบ | งาน | ส่วนที่ไม่แก้ในรอบนี้ |
|---|---|---|
| Codex | ปั้นมือและคีย์บอร์ดใหม่, skeleton/skin weights, ข้อมูล geometry/rig, adapter และฉากตรวจ, UI/เสียง/pedal/export | ไม่จูน solver ทับไฟล์ที่ Claude กำลังทำ |
| Claude Code | fingering planner, wrist/forearm/finger trajectory, constrained IK, collision avoidance, trace/metrics และ fixture ของ solver | ไม่เปลี่ยน mesh, bone lengths, MIDI timing, audio, scene export, หรือ studio UI |
| จุดเชื่อมร่วม | ตกลง schema, หน่วย, แกน และ rig revision ก่อนต่อระบบ | การเปลี่ยนสัญญาข้อมูลต้องอัปเดตเอกสารและ adapter พร้อมกัน |

ไฟล์เดิมที่อ่านก่อนเริ่ม: `handoff-bundle/piano-hands/fingering.js`, `hands.js`, `handoff-bundle/finger-sim/solver.js`, `handoff-bundle/character-piano/index.html` โดยเฉพาะ `calibrateFingers`, `readTipOffsets`, `fitWrist`, `placeArm`, `aimFinger` และ `handoff-bundle/analyze-joints.py`

ข้อมูลที่วัดจาก GLB เดิมอยู่ใน `handoff-bundle/calibration/` อ่าน README ก่อนใช้ มีความยาวระหว่าง joint สองท่อนต่อหนึ่งนิ้วและข้อมูลคีย์ 88 คีย์ ค่า pad, ความหนา, แกนและ joint limits ยังเป็น `null` เพราะยังไม่ได้ calibrate ไม่ใช่ค่า 0 และไม่ใช่ rig พร้อมใช้ครบระบบ

## ข้อมูลกายภาพที่ต้องมี

ตำแหน่งกระดูกอย่างเดียวไม่พอ ต้องมี rest pose, parent hierarchy, local axes, ความยาวแต่ละท่อน, ขอบเขตมุม, จุดสัมผัสใต้ปลายนิ้ว, ความหนาฝ่ามือ/นิ้ว และรูปทรงคีย์ การเปลี่ยนความยาวหรือความหนาทำให้ท่าเดิมที่เคยแตะคีย์พอดีกลายเป็นเอื้อมไม่ถึงหรือทะลุ

นิ้วโป้งต้องมี CMC, MCP และ IP พร้อมแกนที่ต่างจากนิ้วอื่น นิ้วชี้ถึงก้อยใช้ MCP, PIP, DIP และจุด tip/pad ที่ไม่ใช่ joint เพิ่ม มีการควบคุมข้อมือและท่อนแขนที่เห็นในภาพ ระบุข้อต่อที่เป็นตัวควบคุมกับกระดูก twist ที่ใช้เปลี่ยนผิวให้ชัดเจน

รัศมี collision, joint limits และท่าที่มองว่าเป็นธรรมชาติต้องตรวจบนโมเดล ไม่คัดค่าของโมเดลอื่นมาเป็นความจริงทางกายวิภาคของมือใหม่

## สัญญาข้อมูลที่เสนอ รุ่น 1

เป็นข้อกำหนดสำหรับงานใหม่ ไม่ใช่ API ที่เชื่อมแล้วในแอปปัจจุบัน

- หน่วย: เมตร วินาที เรเดียน Quaternion เป็น `[x,y,z,w]`, matrix เป็น column-major, right-handed
- พิกัดฉากกลาง: +X จากเสียงต่ำไปสูง, +Y ขึ้น, +Z เข้าหาผู้เล่น ขอบหน้าคีย์อยู่ใกล้ผู้เล่น ต้นแบบเดิมต้องผ่าน transform ก่อนใช้ convention นี้
- ไม่เปลี่ยนความยาวกระดูกระหว่าง solve กำหนด scale ครั้งเดียวตอน calibration และบันทึก rig revision
- นิ้วมีเลข 1–5 จากโป้งถึงก้อยเหมือนกันทั้งสองมือ ด้านมือเป็น `L` หรือ `R` ไม่ใช้เลขนิ้วแบบติดลบใน API
- ตรวจ convention ด้วยคีย์ 21 มี X ต่ำสุด คีย์ 108 มี X สูงสุด และขอบหน้าคีย์มี Z มากกว่าด้านหลัง ข้อมูลวัดเดิมมี transform ที่ rotation determinant +1
- แยก map มือ L/R ชัดเจน อย่าใช้การเปลี่ยนเครื่องหมาย quaternion เป็นการ mirror มือ เพราะ q กับ -q คือ rotation เดียวกัน หาก mirror mesh ต้องแปลง frames/axes และทดสอบ chirality ด้วย
- joint quaternion เป็น local rotation เต็มเทียบ parent ตาม glTF; root transform อยู่ในพิกัดฉากกลาง ใน Three.js ใช้ world = parentWorld * local และระบุลำดับ compose สำหรับ twist/control bones ใน rig manifest

### ข้อมูลเข้า

1. `notes`: `id`, `pitch`, `on`, `off`, `velocity`, `channel` และ optional `lockedHand`, `lockedFinger` โดย note ID ต้องไม่ชนกันแม้ pitch/time เท่ากัน ตรวจว่าตัวเลข finite, 21 <= pitch <= 108, off > on >= 0, 0 < velocity <= 1, channel เป็นจำนวนเต็ม 0–15 นิ้วที่ล็อกต้องมีมือที่ระบุชัดเจน
2. `pedals`: event เวลา/channel/value ดิบ ใช้แยกจากการกดคีย์ ห้ามเอา `soundEnd` มาแทน `off`
3. `keyboard`: key ID/pitch, key-local geometry, rest transform, pivot/axis และระยะหรือมุมกด, contact region, collision geometry ของคีย์ขาว/ดำและตัวเปียโน ต้องวัดผิวคีย์หลังขยับด้วย
4. `rig`: revision, หน่วย/scale, skeleton rest transforms และ parent IDs, รายการ DOF พร้อมแกน local และ limits, finger joint map, fingertip pad offset/normal/radius ใน frame ของ distal joint, collision primitives ที่ fit กับ mesh และคู่ที่อนุญาตให้สัมผัสกัน
5. `settings`: solver mode/seed, simulation step ที่กำหนด, เวลาเตรียมก่อนโน้ตแรก และงบเวลาคำนวณ ผู้เรียกเป็นผู้ระบุค่า ไม่ผูกกับ fps ของ renderer

### ข้อมูลออก

- `assignments`: note ID -> hand/finger และเหตุผลหรือสถานะกรณีล็อกแล้วทำไม่ได้ ห้ามตัดโน้ตหรือสลับมือเงียบ ๆ
- `motion`: trajectory ที่ sample ณ เวลาใดก็ได้ พร้อมเวลาเริ่ม/จบ; per frame มี wrist/root transforms, joint-local quaternions และ forearm twist ที่จำเป็น ระบุชัดว่าค่าต่างจาก rest poseหรือเป็น local rotation เต็ม แนะนำส่ง local rotation เต็ม
- `contacts`: note ID, hand/finger, key ID, contact phase และจุดสัมผัสที่ใช้วัด แยก approach, press, hold, release
- `diagnostics`: contact error, signed surface gap/penetration, joint-limit violations, infeasible cases และเวลาคำนวณแต่ละขั้น
- `metadata`: rig/keyboard revision, settings/seed, source MIDI identity และเวอร์ชัน solver เพื่อใช้ cache และทำซ้ำ

ขอบเขตฟังก์ชัน: `planFingering(input)` คืน assignments และ warnings; `solveMotion(input, assignments)` คืน motion และ diagnostics; `sampleMotion(motion, time)` คืน pose โดยไม่มีเสียงหรือการเขียน DOM ชื่อฟังก์ชันเป็นข้อเสนอ ต้องทำ adapter ก่อนเรียกจากหน้าเล่นเดิม

Codex เป็นผู้แปลง MIDI และสร้าง note IDs คงที่ให้ solver; Claude ตรวจ IDs และคืนผลด้วย ID เดิม ค่าเวลาใน motion รวมช่วงเตรียมก่อนเวลา 0 ได้ หาก export มี lead-in ต้องเลื่อนภาพและเสียงเท่ากันโดยไม่แก้เวลา MIDI ต้นฉบับ

### เวลา contact และการ sample

- สำหรับรุ่นแรกกำหนด `on` เป็นเวลาที่คีย์ถึงท่ากดที่ทำให้เกิดเสียง เป้าหมายต้องอ้างผิวคีย์ที่ขยับแล้ว จึงเริ่ม press ก่อน `on` ไม่เริ่มกดหลังเสียงออก approach/press/hold/release ต้องระบุขอบเขตเวลาในผลลัพธ์
- contact ระบุจุดใน key-local frame พร้อมพื้นที่ที่ยอมให้เลื่อนได้ หากย้ายข้อมือขณะค้างโน้ตต้องรักษาจุดสัมผัสหรือจำกัดการเลื่อน ไม่ปล่อยให้ tip ลื่นออกจากคีย์
- นิ้วสลับบนคีย์เดิมและ repeated pitch ต้องแยก note IDs และช่วงสัมผัส พร้อมตรวจว่าขยับนิ้วจริงโดยไม่ทำเสียงซ้ำหรือโน้ตหาย
- `sampleMotion(t)` ต้องเป็น stateless และให้ผลเดียวกันเมื่อ seek หรือเล่นต่อเนื่อง ห้ามใช้ low-pass filter ที่สะสมตามเฟรมแสดงผล
- Quaternion interpolation ใช้ slerp/nlerp พร้อม normalization และ hemisphere continuity; ตรวจตำแหน่งและความเร็วที่รอยต่อช่วง หลีกเลี่ยงการ smooth หลังแก้ contact แล้วทำให้หลุดเป้า ต้อง project/solve ซ้ำเมื่อจำเป็น

## วิธีเริ่มที่แนะนำ

1. ใช้ planner แบบกฎกับ DP/beam search เป็น baseline ที่ตรวจสอบได้ ของเดิมมี Viterbi แล้ว ไม่ต้องเปลี่ยนชื่อเทคนิคแล้วถือว่าเป็นของใหม่ เพิ่มการคำนึงถึงโน้ตที่ยังกดค้าง ความกว้างมือ คีย์ดำ การเปลี่ยนนิ้วบนคีย์เดิม และคำสั่งล็อกจากผู้ใช้
2. วางจุดสัมผัสบนผิวคีย์ก่อน แล้วหาข้อมือและข้อต่อที่ทำได้ ใช้ analytic IK เป็น initial guess จากนั้นแก้หลายจุดสัมผัสร่วมกัน ไม่ solve แต่ละนิ้วจนข้อมือหรือฝ่ามือขัดกัน
3. เพิ่มข้อจำกัดข้อต่อและการชนในคำตอบสุดท้าย ไม่ใช่มี limits ในท่าพักแล้วปล่อย IK เขียนทับ ใช้ collision proxies กับ keys ที่อาจชน ก่อนตรวจ mesh ละเอียดในกรณีจำเป็น
4. คำนวณล่วงหน้าเป็นช่วง ใช้ผลก่อนหน้าเป็นค่าเริ่ม และตรวจความต่อเนื่องบริเวณรอยต่อช่วง สร้างท่า anticipatory ก่อนโน้ตกระโดดและ thumb-under
5. ทำแนวทาง CPU ที่เล็กก่อน นำ SciPy ที่ติดตั้งแล้วมาเป็นตัวเทียบการ optimize ได้ ถ้าข้อจำกัดเกินกว่าจะควบคุมได้จึงทดลอง Mink/MuJoCo แยก environment ไม่ติดตั้งเพิ่มทับ `.venv-audio`
6. smooth โดยรักษาจุดสัมผัสและตรวจการชนหลัง interpolation ใช้ผล bake/cache ตอนเล่นเว็บ ไม่เรียก optimizer ทั้งเพลงในทุกเฟรม

least-squares ที่ใส่ penetration เป็น penalty ยังไม่รับรอง collision-free ต้องตรวจคำตอบและรายงานกรณีผิดข้อจำกัด การ clamp มุมหลัง solve อาจทำให้ปลายนิ้วหลุดคีย์ ต้องตรวจซ้ำ

## รอบส่งงาน

### รอบ A: โครงสร้างและหลักฐานการทำงาน

- งานใหม่อยู่ใน `handoff-bundle/hand-solver/` และ fixture ของตัวเอง ให้ Codex เป็นผู้ต่อเข้าหน้าเล่น ยังไม่แก้ฟังก์ชันเดิมใน `index.html` แข่งกัน
- ไม่มี WebGL/DOM/audio dependency ใน solver แต่ใช้ math helper ที่มีอยู่หรือ math จาก Three.js ที่โครงการใช้แล้วได้ ไม่ต้องเขียน quaternion/vector library ใหม่เพียงเพื่อเลี่ยง renderer dependency
- แผนที่ rig/แกนและชุดข้อมูลคีย์ที่ใช้จริง พร้อมรายการข้อมูลที่ยังขาด
- เล่นโน้ตเดี่ยว คอร์ด และท่า idle จากโมเดลเดิมผ่านฟังก์ชันที่แยกจาก renderer
- fixture และผลเวลา baseline โดยไม่แก้เสียง/UI

### รอบ B: ท่าที่ยากและการชน

- สเกลขึ้นลง/ลอดนิ้วโป้ง, repeated note/chord, mixed black-white chord, octave, jump, crossing hands, โน้ตยาวซ้อนโน้ตสั้น และกรณีเอื้อมไม่ถึง
- ข้อจำกัดที่ทดสอบได้ พร้อมภาพมุมบน/ด้านข้างและ trace
- คืนผลเดียวกันเมื่อเล่นตรงจากต้นเพลงหรือ seek ไปเวลานั้น โดยไม่ขึ้นกับสถานะ loop ของ renderer

### รอบ C: ปรับเข้ามือใหม่

- ใช้ rig revision ใหม่จาก Codex แทนการคัด quaternion เดิมมาตรง ๆ
- reuse fingering และจังหวะที่ยังเหมาะสม แต่ solve contact/wrist/joints ใหม่ตามสัดส่วน; หากมือเล็กลงต้อง re-plan นิ้วหรือแจ้งเอื้อมไม่ถึง
- ทดสอบการชนและ skin deformation ใหม่ก่อนยืนยันคุณภาพ

## เกณฑ์ตรวจ

ตรวจ frame data ที่เวลาแน่นอน ใช้โน้ตชุดเดิมและกล้องเดียวกัน เปรียบเทียบขนาดมือเดิมกับมือใหม่ วัด contact error (มม.), note-contact timing (มิลลิวินาที), joint bounds, penetration, angular velocity/acceleration/jerk และเวลาคำนวณ แยกค่าปลายนิ้วจากการทะลุผิว ไม่ใช้ตัวเลขที่วัดจากคนละ rig มาเทียบตรง ๆ

เริ่มด้วย dt = 1/120 วินาทีเป็นค่าทดสอบที่เสนอ ทดสอบซ้ำด้วย step เล็กลงสำหรับการข้ามนิ้ว/การกระโดด ไม่ถือว่า 120 Hz รับรองว่าไม่มี tunneling ค่า joint limits และ tolerance ให้แสดงที่มาและเหตุผล ไม่ปรับ threshold เพื่อซ่อนอาการ

MIDI ต้องไม่เปลี่ยน note-on/off เพื่อทำให้ท่าเล่นง่ายขึ้น การเปลี่ยน fingering ของผู้ใช้ต้องถูกเก็บไว้ เพลงที่เกินความสามารถให้รายงานแทนการยืดกระดูก ลบโน้ต หรือกดคีย์ผิด

## คำสั่งเริ่มงานที่ผู้ใช้ส่งให้ Claude Code ได้

> อ่าน tasks/hand-motion-brief.md, tasks/hand-motion-research.md และ tasks/plan.md ใน workspace นี้ก่อน เริ่มเฉพาะรอบ A ของระบบมือ ใช้ character-female.glb เดิมเป็น rig ทดลองและทำโมดูลที่ไม่ผูกกับ renderer รักษา MIDI timing และแยก note-off จาก sustain ตรวจข้อมูล calibration ที่มี ถ้าขาด pad offsets/แกน/ขอบเขต ให้รายงานเป็นรายการก่อนจูนค่าถาวร ห้ามแก้ asset เดิม ระบบเสียง studio หรือ export ทำ fixture และบันทึกผลวัดก่อน/หลัง พร้อมระบุไฟล์ที่เปลี่ยนและวิธีรันทดสอบ อย่าอ้างว่าแก้ความเป็นธรรมชาติหรือ collision ครบจากภาพตัวอย่างเดียว

Codex เรียก Claude Code ให้ตรวจใบงานแบบ read-only แล้ว แต่ยังไม่ได้ให้เขียนหรือแก้ไฟล์ระบบมือ อ่านผลและข้อสังเกตการตรวจของ Codex ใน `claude-consultation.md` ก่อนเริ่มรอบ A
