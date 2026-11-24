# Piano Hands

A piano visualizer with two playing hands, written from scratch (no material from the original app).
Open `index.html` in a browser. Press Play for the built-in demo, or load a `.mid` file.

- `midi.js` reads MIDI files. `fingering.js` splits hands (middle C by default) and picks fingers for the whole phrase.
- Hand motion: wrist moves ahead of the next notes, finger joints come from `../finger-sim/solver.js` (limits, tendon links, spacing, smoothing).
- Tests: `node tests.js` (MIDI timing, textbook fingerings 12312345 / 54321321, triad 135).
- Known limits: hand split is a fixed pitch line; chords over 5 notes lose the extra notes in the hand motion (they still sound); the view is top-down 2D.
