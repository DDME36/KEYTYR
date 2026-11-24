# เทคนิคที่ใช้ช่วยระบบมือเปียโน

ตรวจแหล่งต้นทางวันที่ 8 พฤศจิกายน 2026 ข้อเสนอด้านล่างยังไม่ได้ติดตั้งหรือ benchmark ไลบรารี/โมเดลภายนอกในแอปนี้

## ข้อเสนอสำหรับรุ่นแรก

เริ่มจาก fingering ที่มองโน้ตล่วงหน้า แล้วสร้าง motion โดยใช้จุดสัมผัสคีย์เป็นเป้าหมายร่วมกับขอบเขตข้อต่อและการชน คำนวณล่วงหน้าและ cache สำหรับเว็บ แนวทางนี้ไม่ต้องฝึกโมเดลใหม่หรือมี cloud service และเปิดให้แก้นิ้วรายโน้ตได้

งานแบ่งเป็นสามปัญหา: เลือกมือ/นิ้ว, สร้างท่า/เส้นทางที่ทำได้จริง, และ retarget/skin โมเดล อย่าใช้โมเดลมือสวยขึ้นเป็นหลักฐานว่าแก้สองปัญหาแรกแล้ว การใช้ optimizer ที่ละเอียดขึ้นอาจช้ากว่าเดิมแต่ให้ข้อจำกัดดีขึ้น ต้องวัดความเร็วและคุณภาพแยกกัน

## งานและโค้ดที่พบ

| แหล่งต้นทาง | สิ่งที่ช่วยได้ | ข้อจำกัดต่อโครงการนี้ |
|---|---|---|
| [Statistical Learning and Estimation of Piano Fingering](https://statpianofingering.github.io/demo.html), 2020 | มี implementation HMM หลายอันดับและ chord HMM สำหรับเปรียบเทียบ fingering | เป็นงานก่อน CC ปิด ไม่ใช่เทคนิคเพิ่งเกิด ตรวจ README/เงื่อนไขก่อนใช้ code/data และไม่แก้ joint motion ให้เอง |
| [SciPy least_squares](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.least_squares.html) | nonlinear least-squares พร้อม variable bounds ใช้ทำ reference optimizer สำหรับหลายจุดสัมผัสและความต่อเนื่อง | ไม่รองรับข้อจำกัดการชนทั่วไปเป็น hard constraint โดยอัตโนมัติ ต้องออกแบบ residual และตรวจ penetration แยก มี SciPy 1.15.3 / NumPy 2.2.6 อยู่ใน `.venv-audio` แล้ว |
| [Mink](https://github.com/kevinzakka/mink) / [Pink](https://github.com/pink-kinematics/pink) | differential IK แบบหลาย task มี joint/velocity limits; Mink มี collision avoidance limits | เป็นเครื่องมือหุ่นยนต์ ไม่ใช่ piano fingering สำเร็จรูป ต้องสร้าง rig/geometry และทดสอบการเล่นกับ model คน เป็นตัวเลือกทดลอง local Python ไม่ใช่ JS ที่โยนลงเว็บได้ทันที ทั้งสอง repo แสดง Apache-2.0 แต่ dependencies ต้องตรวจแยก |
| [PianoMotion10M](https://github.com/agnJason/PianoMotion10M), ICLR 2025 | มี code, checkpoint และข้อมูล hand motion สำหรับศึกษา/ทดลองการสร้างท่าจากเสียงเปียโน | audio-conditioned pipeline ไม่ใช่ MIDI-to-rig ของเราสำเร็จรูป ต้อง retarget และบังคับ contact เอง โค้ด repo Apache-2.0 ไม่ได้แปลว่าสิทธิ์ข้อมูล/weights/MANO รวมอยู่ด้วย |
| [S2C](https://github.com/monkek123King/S2C), ACM MM 2025 | diffusion ที่แยกการสร้างสองมือแล้วประสานกัน มี code และ checkpoint | ต้องเตรียม PyTorch และ MANO รวมถึง mapping โมเดล ไม่ใช่ทางลัดที่รับประกันเร็วหรือแตะคีย์ตรง repo ระบุ MIT ต้องตรวจองค์ประกอบอื่นแยก |
| [Tipiano](https://arxiv.org/abs/2604.09692), preprint เมษายน 2026 | ยึด fingertip/fingering เป็นโครงหลัก แล้วหาข้อมือและข้อต่อ เป็นแนวคิดตรงกับ MIDI + contact ของเรา | หน้าบทความและหน้าโครงการต่าง revision ของ pipeline ต้องแยกผลที่ทราบ fingering จริงกับ MIDI-only ยังไม่ยืนยันชุด code/weights พร้อมใช้และสิทธิ์ครบ จึงใช้เป็นแนววิจัยก่อน ไม่ยกคะแนนใน paper มาเป็นผลของเรา |
| [RoboPianist](https://github.com/google-research/robopianist), CoRL 2023 | benchmark มือหุ่นยนต์เล่นเปียโนด้วย MuJoCo และ RL ใช้ศึกษาการสัมผัสและการประเมิน | ไม่ใช่มนุษย์เคลื่อนไหวเพื่อภาพวิดีโอโดยตรง มีงานฝึก/แปลงเพิ่ม และ repository ถูก archive 6 มกราคม 2026 ไม่เหมาะเป็นฐานเว็บรุ่นแรก |
| [Hand-thesia](https://github.com/V9011N/pygame-piano-animator) | ตัวอย่าง Python มุมบน มี beam-search fingering, procedural IK และการแก้ fingering ตาม README | ผู้เขียนระบุฟังก์ชันเอง ยังไม่ได้รันหรือตรวจคุณภาพเราเอง และยังไม่พบ license ของ code ชัดในหน้า repo ที่ตรวจ จึงไม่คัดลอก/รวม code เป็นส่วนของแอปจากการสำรวจนี้ |

MANO เป็นคนละส่วนกับ code งานวิจัย หน้า [MANO](https://mano.is.tue.mpg.de/) ระบุการลงทะเบียนและเงื่อนไขการใช้โมเดลเพื่อการวิจัย ต้องตรวจสิทธิ์สำหรับผลิตภัณฑ์ก่อนเลือก dependency ไม่จำเป็นต้องใช้ MANO เพื่อสร้างมือของเราเอง

## วิธีทำให้เร็วขึ้นที่ควรทดลอง

1. แก้เฉพาะช่วงโน้ตที่เปลี่ยนและบริเวณข้างเคียง เก็บ cache โดยผูกกับ MIDI, rig และ keyboard revision
2. จำกัดจำนวน fingering candidates ด้วยเงื่อนไขเอื้อมและโน้ตที่ยังค้างก่อนเข้า DP/beam search ประเมินผลเสียจากการ prune ไม่สมมติว่า beam กว้างขึ้นจะคุ้มเสมอ
3. ใช้ analytic IK/pose template เป็นค่าเริ่ม และ warm-start ด้วยผลก่อนหน้า แล้ว optimize เฉพาะ DOF ที่จำเป็น
4. ตรวจชนเฉพาะคีย์และคู่ชิ้นส่วนที่อยู่ใกล้ ใช้ capsule/box ที่ fit แล้วก่อนตรวจ mesh ละเอียด ต้องรวมคีย์ดำข้างนิ้วแม้ไม่ได้เล่น
5. ทำเป็นช่วงพร้อม overlap/ตรวจรอยต่อ ใช้ sparse Jacobian หรือ Jacobian ที่คำนวณเองเมื่อ profiling ชี้ว่าคุ้ม
6. แยกการคำนวณจาก renderer ใช้ Web Worker สำหรับ JS หรือ local Python แล้ว bake ผลครั้งเดียว ตอน preview/export sample pose ที่เวลาแน่นอน

GPU/โมเดล diffusion อาจช่วยบางขั้น แต่ไม่ใช่ข้อสรุปว่าทั้งงานเร็วกว่า CPU และไม่จำเป็นต้องมี ML ในรุ่นแรก

## ตัวเลขฐานที่วัดบนเครื่องนี้

Node v26.13.0 เรียก `Fingering.plan(notes, false)` เท่านั้น สร้างโน้ตเดี่ยววนสเกล `[60,62,64,65,67,69,71,72,71,69,67,65,64,62]` ระยะ onset 0.125 วินาที duration 0.1 วินาที velocity 0.8 warm-up หนึ่งรอบ วัด 7 รอบแล้วใช้ median

| จำนวนโน้ต | median |
|---|---:|
| 100 | 0.967 ms |
| 1,000 | 4.789 ms |
| 10,000 | 34.708 ms |

ตัวเลขนี้ไม่รวม MIDI parser, polyphonic worst case, การแยกมือ, IK, collision, skinning, เสียง หรือ render และไม่ใช่ผลเปรียบเทียบกับไลบรารีข้างบน บอกได้เพียงว่า planner แบบง่ายปัจจุบันเร็วใน fixture นี้ ยังไม่ใช่หลักฐานว่าระบบใหม่มีความสมจริงหรือประสิทธิภาพดีแล้ว

ก่อนเปลี่ยน solver ให้เก็บเวลาแต่ละขั้น contact error, penetration, joint bounds และคลิปของ fixture เดียวกัน แยก “พัฒนาง่ายขึ้น” “คำนวณเร็วขึ้น” และ “ท่าดีขึ้น” เป็นคนละผลวัด
