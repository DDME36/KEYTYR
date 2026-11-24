# Concert Creator - scene summary (Unity 2021.1.15f1, IL2CPP, Windows 64-bit)

Counts come from the game's scene files. No coordinates have been read yet.

| Scene file | Objects | What it seems to hold |
|---|---|---|
| level0 | 3,406 GameObjects, 2,855 UI rectangles, 30 canvases, 14 cameras | Menus and UI (purchase, file browser, VR buttons, retail demo) |
| level1 | 1,690 GameObjects, 110 lights, 89 skinned meshes | A lit room or stage with characters |
| level2 | 2,054 GameObjects, 1,341 meshes, 50 animators | A set or hall |
| level3 | 2,195 GameObjects, 1,577 meshes, 261 animators | A room with a piano (hammers, dampers, strings, sofa, door, ceiling lights, carpet, wall photos) |
| level4 | 435 GameObjects, 9 lights, 74 animators | A smaller scene |

Other data: sharedassets0-4 (models, textures), resources.assets, and about 13,000 code types in the IL2CPP metadata.

Positions live in each object's Transform (or RectTransform for UI). Reading them needs a dedicated Unity scene reader, e.g. AssetRipper or UABEA.
Only use it if you have the rights to the game's content.
