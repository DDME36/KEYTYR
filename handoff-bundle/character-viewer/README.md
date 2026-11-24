# Character viewer + finger solver

Loads one exported character (`../extracted/Characters/4315_CC_Base_Body.glb`, 78 bones) and drives its finger bones with `../finger-sim/solver.js`.

Double-click `start-viewer.bat` in `handoff-bundle`, then open `http://127.0.0.1:8000/handoff-bundle/character-viewer/`. The page loads the original model from the adjacent `extracted` folder.

- Sliders curl each finger on both hands; the demo button plays a 1-2-3-4-5 scale.
- Checked in a headless browser: with bend axis z (default) both hands close into a clean fist. Axis x twists the hand instead, so the axis menu is there for other rigs.
- Uses bone names `CC_Base_{L|R}_{Thumb|Index|Mid|Ring|Pinky}{1-3}`.
- `vendor/` is three.js r170 (MIT, license included). Another model: add `?model=../extracted/Characters/<file>.glb`.
- Not done: wrist/arm movement, materials, linking to the piano page.
