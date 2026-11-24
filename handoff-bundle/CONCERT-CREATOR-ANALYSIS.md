# Concert Creator: สรุปทั้งหมดที่แกะได้ และจุดเชื่อมโยง (ไฟล์เดียว)

ระดับความมั่นใจ: **[เห็น]** = พบตรงๆ ในไฟล์ · **[เดา]** = ตีความจากชื่อ/โครงสร้าง ยังไม่ได้พิสูจน์ · **[ไม่รู้]** = หาไม่ได้จากไฟล์ที่มี
ไม่ได้รันตัวแอปต้นฉบับเลย ทุกอย่างมาจากการอ่านไฟล์เท่านั้น

---

## 1. แอปคืออะไร
- แอปวิชวลไลเซอร์เปียโน: มีมือตัวละครเล่นตามเพลง, โน้ตตก, คีย์บอร์ด, VR/AR [เห็น: PianoAvatar, PianoRollScroller, ARKeyboardHighlight, Oculus/SteamVR/OpenXR]
- ทำด้วย **Unity 2021.1.15f1**, Windows 64-bit, คอมไพล์แบบ **IL2CPP** (โค้ด C# กลายเป็นโค้ดเครื่องใน `GameAssembly.dll`) [เห็น]
- เซิร์ฟเวอร์ปิดแล้ว; หน้าแรกบอกให้โหลดเวอร์ชันใหม่ที่ไม่มีแล้ว (ยังหาจุดตรวจเวอร์ชันในไฟล์ไม่เจอ [ไม่รู้])

## 2. โครงสร้างไฟล์ในเครื่อง
| ส่วน | เนื้อหา |
|---|---|
| `level0` | เมนู/UI: 3,406 วัตถุ, 2,855 RectTransform, 30 canvas (Purchase, SimpleFileBrowser, VR, RetailDemo ฯลฯ) |
| `level1` | ฉากผู้เล่น: 1,690 วัตถุ, 110 ไฟ, 89 skinned mesh, ตัวละครหลายตัว, HandConstructor / PerSongHandAdjuster / MocapMIDIHandGuesser / HandColliders |
| `level2` | ฉาก/ห้อง: 2,054 วัตถุ, 1,341 mesh |
| `level3` | ห้องเปียโน: 2,195 วัตถุ (ค้อน แดมเปอร์ สาย โซฟา ประตู ไฟเพดาน พรม) |
| `level4` | ฉากเล็ก: 435 วัตถุ |
| `sharedassets0-4`, `resources.assets`, `globalgamemanagers*` | โมเดล รูป เสียง แอนิเมชัน (รวม 12 ไฟล์ข้อมูล) |
| `StreamingAssets` | `Artworks/*.jpg` (ปกเพลง), `LanguageFiles/*.mtb` (40 ภาษา), `Noise.mtb`, `enc.mtb` (เข้ารหัส), `Models/F1024`, `Models/PD` (TensorFlow Lite), `google-services-desktop.json` |
| `il2cpp_data/Metadata/global-metadata.dat` | ชื่อคลาส/ฟิลด์/เมธอด/สตริง (ไม่มีตรรกะ) |

## 3. สิ่งที่ดึงออกมาแล้ว (ในโฟลเดอร์โปรเจกต์)
| ที่อยู่ | จำนวน | หมายเหตุ |
|---|---|---|
| `layout-export/level0-4.csv` | ทุก Transform/RectTransform (2,175+ ต่อฉาก) | ตำแหน่ง/หมุน/สเกล/พ่อ-ลูก; UI มี anchor, size, pivot. ค่าเป็น local ต้องไล่ตาม `parent_id` |
| `inventory/*.csv` + `SUMMARY.csv` | วัตถุทุกชิ้นใน 12 ไฟล์ข้อมูล | ชนิด ชื่อ ขนาด |
| `extracted/Texture2D` | 1,025 PNG (ดึงไม่ได้ 26) | 26 ที่พลาดน่าจะเป็นรูปแบบบีบอัดที่ตัวอ่านไม่รองรับ |
| `extracted/Mesh` | 990 OBJ ทั้งหมด (~3.1 ล้านสามเหลี่ยม) | OBJ ไม่เก็บน้ำหนักกระดูก/blendshape. สถิติต่อชิ้น: `extracted/MESH_STATS.csv` |
| `extracted/AnimationClip` | 127 JSON | คีย์/แป้นเหยียบ/ปุ่มคอนโทรลเลอร์ — **ไม่มีคลิปท่ามือ** |
| `extracted/audio` | 239 ไฟล์ FSB5 | เสียงโน้ตเปียโน/เครื่องดนตรี (ต้องใช้ตัวแปลง FMOD) |
| `extracted/TextAsset` | 4 ไฟล์ | |
| `extracted/CATALOG.md` | สารบัญจัดหมวดจากชื่อไฟล์ (เดา) | |
| `extracted/code_names.txt` | ~88,750 ชื่อ | |
| `extracted/string_literals.txt` | สตริงทั้งหมดในแอป | URL, ข้อความ error ฯลฯ |
| `extracted/assembly_csharp_outline.txt` | 2,977 คลาสของแอปเอง + ชื่อฟิลด์/เมธอด/พารามิเตอร์ | ไม่มีชนิดข้อมูล ไม่มีตรรกะ ไม่มีค่าตัวเลข |
| `extracted/MonoBehaviour_Data_1229.bin` | โมเดล Barracuda ~5 MB (input `conv2d_6_input`) | หน้าที่ไม่ทราบ [เดา: งานภาพ/ตรวจจับ] |
| `extracted/Characters` | 71 ไฟล์ .glb: ชิ้นส่วนตัวละครมีกระดูกและค่าถ่วงน้ำหนัก | ไม่มีวัสดุ/ผิวสี; ตั้งให้ตัวยืนตรงหันหน้า +z; ท่าเป็นท่าผูกกระดูกจากข้อมูลโมเดล; ไม่มีข้อต่อท่อนแขน (หน้า 3 มิติสร้างเองตอนโหลด) |
ตัวช่วยที่ใช้ดึง (เพิ่ม `export_characters.py`): `export_layout.py`, `export_inventory.py`, `export_data.py`, `extract_all.py` (ใช้ UnityPy), `dump_outline.py`, `make_catalog.py`

## 4. โมเดลและโครงกระดูก
- ตัวละครใช้โครงกระดูก **Reallusion Character Creator ("CC_Base")**: 148 ชื่อกระดูก/ปลาย ต่อ 1 ตัวเต็ม, ในฉาก level1 มี 32 rig [เห็น]
- มือ 1 ข้าง: ข้อมือ + 5 นิ้ว × 3 ข้อ (Thumb1-3, Index1-3, Mid1-3, Ring1-3, Pinky1-3 + ปลาย `_end`) + กระดูก twist ของแขน [เห็น]
- จำนวนสามเหลี่ยม (CC_Base_Body): ~7.8k / 17.6k / 24.6k / 28.1k; มือล้วน (SkinnedHand) ~7.1k; หัว 12–14k; ผม 7–26k; สูท ~62k; ชุดเดรส ~59k; รองเท้า 3–5k; ตัวเปียโน 4–22k; ชิ้นหนักสุด 349k [เห็น]
- ยังไม่ได้ส่งออกแบบมีกระดูก (FBX/glTF) — ต้องใช้ AssetRipper (ยังไม่ได้ติดตั้ง)

## 5. เซิร์ฟเวอร์: ใช้ทำอะไร (จุดเชื่อมกับภายนอก)
| ส่วน | หลักฐาน |
|---|---|
| สร้างเพลง/ท่ามือ | `ServerRequestManager` (SendFileSongRequest / SendLinkSongRequest / SendLocalFileRequest / RecordingComplete / DownloadSong / ServerRebuildAniamtion), `ServerRequest`, `ServerResponse`, `SongResponse`, `AISongInfo`, `AILoadingLoop` [เห็นชื่อ] |
| ชนิดข้อมูลเข้า | `RequestContentType`: live MIDI, AI notes, audio samples, audio file, web link [เห็น] |
| ตัวเลือกคำขอ | transpose, handClassification, fingerClassification, useFingerSequencer, humanization, humanizerThreshold, predictionSpeed, outputSpeed, leadingSilence, trailingSilence, customPadding, unlimitedLength, isSongEdit, customDurations [เห็น] |
| ที่เก็บไฟล์เพลง | `https://thepianoapp.nyc3.digitaloceanspaces.com/ARPianist/` (DigitalOcean Spaces) [เห็นสตริง; ไม่ได้ลองเชื่อมต่อ] |
| ตั้งค่าระยะไกล | `RemoteConfig`, `GetRemoteConfig`, ข้อความ "servers down message" [เห็น] |
| บัญชี/ข้อมูล | Firebase: Auth, Database, Functions, Storage, Analytics, Crashlytics, Messaging, Dynamic Links [เห็นชื่อคลาส] — ที่อยู่โปรเจกต์ไม่อยู่ในไฟล์ |
| การซื้อ/สิทธิ์ | Oculus entitlement check, Unity IAP, Google Billing, `HasPurchase`/`GetPurchaseInfo`, EULA `concertcreator.ai/eula` [เห็น] |
| ที่เซิร์ฟเวอร์ทำจริง | ถอดเสียงเป็นโน้ต → เลือกมือ/นิ้ว → ทำ humanize → สร้างข้อมูลมือ (mocap) [เดา จากชื่อตัวเลือกในคำขอ] |
| ไม่ต้องใช้เซิร์ฟเวอร์ | โมเดล เสียงโน้ต UI ภาษา (อยู่ในเครื่อง) [เห็น] |

## 6. ท่อการขยับมือ (ลำดับการเชื่อมโยง)
```
คำขอผู้ใช้ (เสียง/ลิงก์/MIDI)
   -> [เซิร์ฟเวอร์] ถอดโน้ต -> มือ/นิ้ว -> humanize -> ข้อมูลมาร์กเกอร์ NDAnimation   [เดา]
   -> ดาวน์โหลด/แคช (DownloadSong, SongsTable.mtb, midievents.mid, SoundTrack, MXL/SVG score)
   -> PlayProgressChanged (240 fps + MIDI tick)
   -> NextNoteManager (songInput/userInput, handState, guidingState, LerpToNextNote)
   -> NDAnimation markers (array3D, fps, frameCount, markerCount; บีบอัดโดย NDCompressor; MocapDiskBuffer/LongMocapLoad)
   -> MocapGlobalShifter (เลื่อนเป็นเซนติเมตร)
   -> HandAdjustments -> PerSongHandAdjuster -> CharacterHandAdjuster(CC/RM) / DetachedHandAdjuster / HandRelaxer
        (characterToAlgoJoints = ตารางกระดูกตัวละคร <-> จุดอัลกอริทึม)
   -> CharacterHandAnimator(CC/RPM) / DetachedHandAnimator  (compensation ของนิ้ว)  + InitialPose + Noise
   -> กระดูก CC_Base_L/R_Thumb…Pinky
   -> HandCollider / FingerHighlighter / คีย์เปียโนเล่นคลิป KeyDown, KeyUp, PedalDown
```
โค้ดทุกขั้นเรียงเป็นห่วงโซ่ `ApplyEffect(tg)` ที่แก้ชุด transform เป้าหมายชุดเดียวกัน [เห็นชื่อเมธอด]
ยังไม่รู้: จำนวนมาร์กเกอร์ต่อมือ, ตารางจับคู่กระดูก, ค่า compensation/ค่าปรับเริ่มต้น (อยู่ในโค้ดเครื่องและค่าที่เก็บในฉาก ยังไม่ได้ถอด) [ไม่รู้]
ข้อมูลท่ามือของเพลงต่างๆ มากับไฟล์เพลงจากเซิร์ฟเวอร์ — ในเครื่องนี้ไม่มี [เห็นว่าไม่มีคลิปท่ามือ]

## 7. ส่วนอื่นที่พบ
- อินพุต MIDI จริง (`com.foriero.midiunified`), โหมดฝึก (PracticeModeToggle), บันทึก/ส่งออก MIDI
- ตรวจคีย์บอร์ด/AR: KeyboardPoseEstimator, KeyboardPoseGenerator, PointsPoseEstimator, KeyboardDetectionML
- โมเดล TFLite 2 ไฟล์: `F1024` (อินพุต 1024 ตัวเลข → 256), `PD` (อินพุต 12×256×1 → 704) ดูเหมือนตรวจระดับเสียงจากไมค์ [เดา]
- Oculus hand tracking (`HandState`, `HandFinger`, FingerTipPokeTool), VR UI (CurvedUI)
- 40 ภาษา, เสียงปากกา/Wit.ai voice SDK, Mixed Reality Capture

## 8. ที่เราสร้างขึ้นใหม่ (ของเราเอง ไม่ใช้ของเดิม)
| โฟลเดอร์ | ทำอะไร | ทดสอบ |
|---|---|---|
| `natural_fingers.py` | ตัวแก้นิ้ว: จำกัดองศา, DIP ตาม PIP 2/3, เอ็นดึงนิ้วข้างๆ (นิ้วนางผูกแน่นสุด), กันนิ้วซ้อน ≥ 4°, หน่วงแบบ critically damped | assert ในไฟล์ |
| `UnityFingers/` | พอร์ตเป็น C# (`FingerSolver.cs`) + `FingerDriver.cs` ใส่กระดูก CC_Base ใน Unity | `dotnet run` ผ่าน; ส่วน Unity ยังไม่ได้รันใน Unity |
| `finger-sim/` | หน้าเว็บจำลองนิ้ว มีสวิตช์เปิด/ปิดแต่ละขั้น | `node solver.test.js` |
| `piano-hands/` | แอปเว็บเวอร์ชันใหม่: เล่น MIDI, เลือกมือ/นิ้วด้วย Viterbi, ข้อมือเดินล่วงหน้า, ใช้ตัวแก้นิ้วข้างต้น (ตรรกะมืออยู่ใน `hands.js` ใช้ร่วมกับหน้า 3 มิติ) | `node tests.js` (นิ้วสเกล 12312345 / 54321321, คอร์ด 135) |
| `character-viewer/`, `character-piano/` | หน้า 3 มิติ: ตัวละครที่ส่งออก (`extracted/Characters/*.glb`) ขยับนิ้วตามตัวแก้นิ้ว และเล่นเพลงตัวอย่างด้วยแขน 2 ท่อน (IK) | ต้องเปิดผ่าน `start-viewer.bat`; ตรวจด้วยภาพจากเบราว์เซอร์ ไม่ได้ลองเสียง/เล่นต่อเนื่อง |

## 9. คำถามที่ยังเปิดอยู่
1. กฎ/โมเดลที่เซิร์ฟเวอร์ใช้เลือกนิ้วและสร้างท่ามือ (เซิร์ฟเวอร์ปิดแล้ว)
2. รูปแบบไฟล์เพลงที่ดาวน์โหลด (ชื่อ `.mtb`/`enc.mtb` เข้ารหัสหรือบีบอัด ยังอ่านไม่ได้)
3. จุดตรวจเวอร์ชันที่ทำให้แอปไม่ยอมเปิด
4. หน้าที่จริงของโมเดล AI 3 ไฟล์
5. น้ำหนักกระดูก/blendshape ของตัวละคร (ต้องส่งออก FBX/glTF)
6. ถอดโค้ดควบคุมมือจากโค้ดเครื่อง (ต้อง Ghidra + ตัวกู้ชื่อ IL2CPP; ข้อมูลชื่ออยู่ใน `assembly_csharp_outline.txt` แล้ว)

## 10. เรื่องลิขสิทธิ์
ข้อมูลที่แกะมาเป็นของผู้สร้างแอปเดิม ใช้เป็นข้อมูลอ้างอิงศึกษาได้ แต่ถ้าจะเผยแพร่โอเพนซอร์ส ให้เผยแพร่เฉพาะสิ่งที่เขียนเอง (โฟลเดอร์ในข้อ 8) และใช้โมเดล เสียง รูปของตัวเองหรือที่ให้ใช้ฟรี อย่าเผยแพร่ไฟล์ใน `extracted/`, `inventory/`, `layout-export/`
