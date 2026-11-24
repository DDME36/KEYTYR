# แบ่งงานระหว่าง Claude Code กับ Codex

## สิ่งที่ให้ Claude เริ่มทำ

อ่าน `CODEX-HAND-SOLVER-PROMPT.md` ได้เลย ชื่อไฟล์เป็น Codex แต่ขอบเขตงานนี้ใช้กับ Claude Code ได้เช่นกัน ใช้มือ Blender v2 เป็นโมเดลหลัก เริ่มด้วย calibration และการเล่น MIDI fixture บน CPU + NumPy/SciPy แล้วส่ง motion และรายงานผลกลับมาให้ต่อหน้าเว็บ

Claude ดูแล `handoff-bundle/hand-solver/` รวม algorithm, fixture, trace, benchmark และ calibration overlay ของ solver ใช้ไฟล์โมเดล/rig manifest เป็นข้อมูลเข้า ไม่เขียนทับ asset ต้นทางเพื่อให้ผลทดสอบผ่าน หากพบปัญหารูปทรงหรือ skin weights ให้รายงานจุดและท่าที่เกิดเพื่อแก้เป็น rig revision ใหม่ร่วมกัน

## สิ่งที่ Codex ดูแลระหว่างนั้น

- ข้อมูลคีย์บอร์ดกลางและฉาก workshop, UI, เสียง/pedal และเส้นทางส่งออกวิดีโอ
- โมเดล Blender/GLB ต้นทางและ rig manifest แต่คง revision v2 ไว้ระหว่าง Claude ทดลอง หากจำเป็นต้องเปลี่ยนต้องแจ้งและ invalidate motion cache
- การนำ motion ที่ Claude ส่งมาทดลองกับ renderer และตรวจภาพหลังมี output contract ที่รันได้

การต่อ solver เข้าหน้าเว็บเป็นขั้นหลังมี fixture ผ่าน ไม่ถือว่าทำเสร็จจากการเพิ่มไฟล์เอกสารหรือโมเดลเปิดได้

## ข้อมูลกลางที่เตรียมให้แล้ว

`handoff-bundle/hand-workshop/keyboard-layout.json` คือข้อมูลคีย์ใหม่ 88 คีย์ชุดเดียวกับที่เว็บ workshop โหลดจริง ใช้ได้จาก Python และ JavaScript มี rest/down matrices, geometry/collision boxes, contact regions, hinge pivots, travel และ scene offset ของมือ

ค่า travel/pivot เป็นค่าที่ออกแบบสำหรับต้นแบบนี้ ไม่ใช่ค่าที่วัดจากเปียโนจริง White keys เป็นกล่องเต็ม ไม่มี notch ด้านหลัง โมเดลการชนตรงกับกล่องในฉากทดลอง ไม่ใช่รูปทรงเปียโนเก่าหรือเปียโนจริงทุกแบบ

สร้างข้อมูลซ้ำด้วย `python handoff-bundle/build-keyboard-layout.py` ตัวสร้างตรวจ 52 white/36 black, ลำดับคีย์ต่ำไปสูง และระยะยุบที่ปลายหน้า 9/7 มม. แล้ว ตอนนี้เว็บขยับคีย์ตาม MIDI ด้วย descriptor นี้ได้ แต่ยังไม่ได้ต่อการเคลื่อนไหวมือจาก solver

## ส่วนเสียงและ export ที่ Codex ทำเพิ่ม

`handoff-bundle/piano-audio/` มีเสียง Salamander ที่เก็บในเครื่อง พร้อม MIDI playback, sustain แยก channel, WAV และ MP4/WebM แบบทีละเฟรม ส่วน UI อยู่ใน `hand-workshop/index.html` กับ `piano-audio/workshop-audio.mjs` ไม่ได้แก้ไฟล์ภายใน `hand-solver/`

`piano-hands/midi.js` เพิ่ม channel ใน `parseMidiPerformance` แล้ว ส่วน `parseMidi` แบบเดิมยังคืนรูปแบบเดิม ไม่มีการเปลี่ยนเวลา MIDI

ตอนต่อ solver ให้ใช้ quaternions เต็มกับ forearm/root translation ตามผล bake และใช้ key angles ที่ solver คำนวณ ไม่ใช้จังหวะกดตัวอย่างของ UI ทับผล contact solver ตรวจ revision/hash ให้ตรงก่อนนำท่ามาแสดง ตัว export เรียก renderer ด้วยเวลาเพลงที่ระบุแล้ว จึงรองรับการ sample ผล bake โดยไม่ต้องคำนวณ IK ใหม่ทุกเฟรม

## การเริ่มงาน

ผู้ใช้เป็นผู้เปิดงานเขียนกับ Claude Code ใบงานนี้ไม่ได้เริ่ม process ให้ Claude แก้ไฟล์อัตโนมัติ การเรียก Claude ก่อนหน้านี้เป็นการตรวจใบงานแบบอ่านอย่างเดียวเท่านั้น

## Revision ใหม่สำหรับทดสอบ

หน้า workshop โหลด `blender-hands-v3` กับ `workshop-keyboard-v2` แล้ว ส่วน solver เดิมยังอ่านไฟล์เดิมตามค่าตั้งต้น ไฟล์ทั้งสอง revision เดิมเก็บไว้สำหรับเทียบผล

- `handoff-bundle/hand-workshop/blender-v3/hands-v3.glb` และ `hands-v3.rig.json` แก้ winding ผิวและวางเล็บใหม่ทั้งสิบ จุดพักและโครงกระดูกยังตรงกับ v2. ใน `hands[side].fingers["1"].cmcRoll` มี `f1_roll` แกน local Y และขอบเขต ±35° ให้ประกอบเป็น `qRest * qFlex * qAbd * qRoll` หนึ่งครั้ง ใช้ Blender frame 200 และ 240 ดูปลายช่วง
- `handoff-bundle/hand-workshop/keyboard-layout-v2.json` มี `geometry.verticesLocalM` และ `faces` ชุดเดียวกับที่เว็บและ Blender ใช้ คีย์ดำกว้าง 13.3 มม. ที่ฐานและ 9.5 มม. ที่ผิวบน คีย์ขาวเว้าหลังเพื่อเผื่อคีย์ดำขณะกด
- `contactRegions` เป็นรายการสี่เหลี่ยมใน moving-key-local ให้เลือกจุดฉายที่ใกล้ที่สุดจากทุก region ของคีย์ แล้วเลิกเติม rear region จาก overlay เดิม คีย์ขาวมีส่วนหน้าและร่องหลัง คีย์ดำมีส่วนบน
- `collision.type` คือ `boxUnion` (คีย์ขาว) หรือ `taperedBox` (คีย์ดำ) แบบ taper ให้ interpolate ครึ่งความกว้างตาม Y จากฐานถึงด้านบน โดย depth คงที่ ตัวอ่าน box-only ต้องอัปเดตก่อนใช้ revision นี้

เมื่อย้าย solver ให้สร้าง calibration และ motion ใหม่ตาม SHA-256 ของไฟล์ชุดนี้ แล้วรัน chord-shapes และ fixture คีย์ดำอีกครั้ง ตรวจเล็บใน mesh audit ด้วยถ้าจะรับรองการชนของทั้งมือ

## ผิวมือ v4 สำหรับตรวจรูปทรง

หน้า workshop ใช้ `blender-v4/hands-v4.glb` และ `hands-v4.rig.json` แล้ว ผู้ใช้กำลังตรวจรูปทรง ไฟล์ Blender อยู่ที่ `blender-v4/piano-hands-v4.blend` โครงกระดูก ชื่อกระดูก rest transforms ความยาวจาก skeleton และ `cmcRoll` ตรงกับ v3 ตรวจเทียบแล้วทั้งสองมือ

ผิวท่าพักเปลี่ยนสูงสุด 0.856 มม. จากปุ่ม MCP กับ nail bed/fold จึงต้องสร้าง calibration และ motion cache ใหม่ ผิวเป็น mesh ที่ subdivide ไว้ก่อนเพิ่ม morph และใช้สี่ skin influences ที่ normalize แล้ว

`surfaceCorrectives.hands[side].targets` ระบุ morph 14 ตัวต่อมือ ชื่อข้อ แกน local และช่วงมุม คำนวณ `qDelta=inverse(qRest)*qLocal` แล้ว normalize และกลับเครื่องหมายเมื่อ w<0 ใช้มุม flex twist `2*atan2(dot(xyz,axisLocal),w)` จากนั้น `t=clamp((angleDeg-minDeg)/(maxDeg-minDeg),0,1)` และ `weight=t*t*(3-2*t)` เพิ่ม target POSITION ทุกตัวลงใน POSITION พื้นฐานก่อนคูณ LBS matrices ใช้ POSITION และ NORMAL targets แบบ dense จาก GLB จึงอ่านผ่าน accessor เดิมได้

Wrinkle normal maps กับ masks ใช้น้ำหนักเดียวกับ morph ตาม `surfaceCorrectives.hands[side].wrinkle` ส่วนนี้มีผลต่อแสงและไม่ขยับ collision mesh แผ่นเล็บเป็น skinned meshes แยก มีวัสดุเงาและปลายสีอ่อน

การตรวจ `hand-workshop/verify-blender-v4.py` เทียบ CPU morph+LBS จาก GLB กับ Blender ที่เฟรม 1/40/80/120/200/240 ต่างสูงสุดต่ำกว่า 0.001 มม. ตรวจ drivers ตรงกับสูตร ไม่ได้รับรองการชนกับเปียโนหรือความเป็นธรรมชาติของการเล่น MIDI ใน revision ใหม่นี้

## ผิวมือ v5 ที่กำลังตรวจภาพ

Workshop โหลด `blender-v5/hands-v5.glb` และ `hands-v5.rig.json` แล้ว รุ่นนี้เพิ่มรอยพับโค้งใน normal map ท่าพักกับสีใต้รอยพับ แก้สีผิวเป็น sRGB และเทียบโทนกับมืออ้างอิง เพิ่มสันเอ็นหลังมือ และสร้างแผ่นเล็บแบบปิดมีความหนา/โค้งพร้อม UV สีปลายเล็บต่อเนื่อง ขนาดเล็บและตำแหน่งเล็บเปลี่ยน โดยเล็บโป้งยาว 14.5 มม. ตามแผ่นในรุ่นนี้

ผิวท่าพักขยับสูงสุดประมาณ 0.957 มม. เทียบฐาน v3 โครงกระดูกและ `cmcRoll` ยังใช้สัญญาเดิม มี corrective 14 ตัวต่อมือเหมือน v4 ส่วน `nailDesign` ระบุขนาดออกแบบเล็บเพิ่มเติม ใช้ geometry จริงใน GLB สำหรับตรวจชน ต้องสร้าง calibration/cache ใหม่เมื่อรับ revision นี้

สร้างเต็มด้วย Blender รัน `handoff-bundle/build-blender-hands-v5.py` ซึ่งใช้ pipeline ผิวร่วมกับ v4 ตัวตรวจ `verify-blender-v4.py` อ่านชื่อ asset ตามไฟล์ Blender จึงใช้ตรวจ v5 ได้ด้วย สีใน PNG เก็บเป็น sRGB สำหรับ albedo และ Non-Color สำหรับ normals/masks

## ผิวมือ v6 — ยังรอการยอมรับด้านภาพ

Workshop เปลี่ยนเป็น `blender-v6/hands-v6.glb` กับ `hands-v6.rig.json` แล้ว แก้รูปทรงและความเรียบของแผ่นเล็บ เพิ่มรอยพับฝ่ามือ/ข้อนิ้วด้านฝ่ามือ และแยกสีตามบริเวณผิว โครงกระดูก ชื่อกระดูก และสัญญา corrective ยังเดิม รุ่น v5 เก็บไว้ ไม่ได้แก้ไฟล์ solver

สร้างด้วย `build-blender-hands-v6.py` และตรวจด้วย `hand-workshop/verify-blender-v4.py` กับ `hand-workshop/verify-nails.py` ผลอยู่ในโฟลเดอร์รุ่นเดียวกัน การตรวจเล็บวัดผิวกลางแผ่นในท่าพักและ topology แบบปิด โดยยอมให้ขอบนอกอยู่ใต้ nail fold ไม่ใช่ผลตรวจ collision ทุกท่าหรือการเล่น MIDI

สี รอยย่น และความสมจริงยังเป็นงานปรับภาพ ผู้ใช้ยังไม่ได้ยอมรับคุณภาพ ไม่ควรตีความว่าการทดสอบผ่านหมายถึงเหมือนอ้างอิงหรือพร้อมแทนโมเดล solver เดิม เมื่อรับรุ่นนี้ต้องอ่าน hash ใหม่และคำนวณ calibration/cache ใหม่

Albedo สุดท้ายของ v6 ใช้ผิว MakeHuman CC0 จาก `source-makehuman/young_lightskinned_female_diffuse.png` โดยถ่าย UV ผ่าน `apply-cc0-hand-skin.py` เก็บที่มาและ SHA-256 ใน `sources.json` และ `skinTextureSource` ของ rig manifest ไม่ใช่ texture ที่วาดใหม่ทั้งหมด และไม่ใช้ pixel จากผิว Concert Creator รายละเอียดนี้เปลี่ยนสีผิวเท่านั้น ไม่เปลี่ยน geometry สำหรับ solver


# Hand workshop: blender-hands-v7

Open http://127.0.0.1:8000/handoff-bundle/hand-workshop/ . The viewer loads v7 and workshop-keyboard-v2. Previous asset revisions remain available.

Thumb bone rest bases now align with the anatomical lateral nail direction (approximately 85-90 degrees of bone roll change). The source thumb skin already faced laterally, so it is not twisted a second time. Flexion approaches the little-finger side. Palmar abduction has its own axis in hands[side].fingers["1"].abduction, with limits [-15,45] degrees. cmcRoll remains [-35,35] degrees relative to the new rest basis. Compose qRest * qFlex * qAbduction * qRoll.

Overlay nail meshes and misplaced beds are removed. Integrated nails use the actual hand surface, a 0.1 mm crown and a roughness mask. Mesh count changes from twelve to two. Palm line normals fade, misplaced thumb-web creases are suppressed, and forearm color variation is reduced. Close-up texture detail remains limited; this is not a claim of photorealism.

Build with handoff-bundle/build-blender-hands-v7.py using Blender. Run hand-workshop/verify-blender-v4.py and verify-thumb-v7.py in the saved v7 scene. Native/GLB deformation matches within 0.001 mm over six poses. Independent CMC/MCP/IP flexion and CMC abduction direction checks pass on both hands. Combined-pose contact and piano collision still require solver recalibration and new motion caches.

Skin uses CC0 MakeHuman young_lightskinned_female_diffuse.png, transferred through original UVs. Source archive, SHA-256 and license records are retained in source-makehuman/. It is third-party artwork, not painted from scratch. No Concert Creator texture pixels are used in authored assets. The separate original-reference option loads the extracted model for comparison only.

The rig retains 34 bones and 14 morph correctives per hand. Apply relative morph positions before linear blend skinning. Use the revision manifest for axes, smoothstep angle ranges, normal-map masks, and the updated thumb pad and nail landmarks. Collision dimensions remain estimates, not measured anatomical calibration.

Local MIDI playback, pedal, WAV and MP4/WebM export remain documented in ../piano-audio/README.md. Current hand poses are inspection poses until solver motion is integrated. Audio/export were not retested for this visual revision.

GLB SHA-256: `754b5c56902987169f4cc2254d6c7013c8696247d1a7928c8d1bf03aa12e8ad9`


## Solver takeover, 11 November 2026

The user authorized Codex to continue editing hand-solver after Claude usage ran out. Before resuming Claude work, read `handoff-bundle/hand-solver/EXPERIMENTS-2026-11-11.md` and the complete `out-replay-safe/COMPARISON.md`. Original out/ motions remain intact. Guarded contact passes improved 4/14 to 6/14, but angular acceleration/jerk regressed; no global production promotion was made. Failed and rejected trials, logs and source/input hashes are preserved.
