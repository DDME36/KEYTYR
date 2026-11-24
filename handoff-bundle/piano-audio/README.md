# Local piano audio and frame-based video export

Open `http://127.0.0.1:8000/handoff-bundle/hand-workshop/` with the local server running. Use **เล่น MIDI** at the top of the right panel for playback, or **ส่งออกวิดีโอ** for export. The keyboard follows physical note duration and the sustain indicator follows CC64. Hand poses remain manual until the separate motion solver is connected.

## Sound source

Salamander Grand Piano v3 by Alexander Holm, [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). Source: [sfzinstruments/SalamanderGrandPiano](https://github.com/sfzinstruments/SalamanderGrandPiano), pinned commit `3382bf9496bba2486f5ab0de55a264d1dfc38404`.

The local selection has 30 roots from A0 to C8, velocity layers 4/9/14, and two pedal noises: 92 FLAC files, about 138.7 MB. Other pitches use the nearest root with pitch shifting. Velocity selects the nearest recorded layer and also changes gain. This is a custom sample player, not the complete upstream SFZ engine or all 16 layers.

`bank.json` records source and sample hashes. `salamander/` contains the original license, README and attribution. Samples are unmodified. Exported WAV contains RIFF INFO credit; exported video contains author/license metadata. Retain the source credit when sharing included samples or derived exports.

Install the bank once on another machine with:

```powershell
python handoff-bundle/prepare-piano-samples.py
```

The downloader verifies every sample against its pinned Git blob identity and writes the bank manifest after all files are ready. The default workshop then uses only local audio, model, texture and JavaScript files. Concert Creator samples are not used by this player.

## Playback

`engine.mjs` is independent of the hand solver. Input notes are `{id?,t,dur,pitch,vel,channel?}`; pedals are `{t,channel?,value}` or `{t,channel?,down}`. `compilePerformance` keeps physical `off` separate from pedal-extended `soundEnd`. CC64 0–63 is off; 64–127 is on. Channels are independent. An unclosed pedal is released at the end of the supplied song.

Decoded samples are shared by voices and loaded on demand with bounded concurrency. The live voice cap is 96. Repeated pitches can have separate IDs. Pedal-up releases previously lifted notes, while a note still physically held keeps sounding. Natural sample decay continues during sustain.

Playback uses the Web Audio clock, supports pause/seek/speed/volume, and resumes sustained samples from their elapsed position after seeking. Speed changes timing without changing sample pitch. Seeking to the end stops. WAV is rendered offline as stereo 44.1 kHz, 16-bit PCM with attribution metadata.

Current limits: no half-pedal, sostenuto, soft pedal, repedal catch, full string resonance, release-noise mapping or physical piano simulation. A sample eventually ends. This is a piano player, not a multi-instrument MIDI synthesizer. Background-tab timing and physical MIDI hardware have not been measured for this new engine.

## Video

The UI offers 720p/1080p, 30/60 fps, and automatic/MP4/WebM. Range inputs use song time; an empty end includes the release tail. Frames are rendered at explicit timestamps, not captured from live screen playback. Audio is pre-rendered, trimmed to the same range and padded to the last frame boundary. Container duration can include small codec padding.

Export locks camera/pose controls and restores the renderer afterward. **บันทึกตรงลงดิสก์**, where available, uses a native file picker and streams data to the selected file. Cancellation aborts the writer rather than committing a partial stream. Otherwise output is assembled in memory and downloaded; larger files need more memory. No account, credit or clip-count quota is implemented.

MP4 uses AVC/AAC; WebM uses VP9 or VP8 with Opus. Availability is checked on the current browser. Encoding implementation is chosen by the browser; these functional checks do not establish hardware acceleration or RTX performance.

Mediabunny 1.65.2 is vendored locally without modifications. Its MPL-2.0 license and npm package integrity/source record are in `vendor/`. No runtime CDN is used.

## Verification

```powershell
node handoff-bundle/piano-audio/engine.test.mjs
node handoff-bundle/piano-audio/browser.test.cjs
node handoff-bundle/piano-audio/video.test.cjs
```

- Unit checks: sustain channels, held repeated notes, CC64 threshold, velocity layers, end seeking, MIDI API compatibility and WAV samples/metadata.
- Edge audio checks: FLAC decoding, audible output, released keys under sustain, pause/seek, native two-channel MIDI import, unchanged initial waveform at changed speed, attributed WAV decoding and actual download.
- Video checks: 24 frames at 30 fps, decoded changing images and non-silent audio, cancellation without file commit, streamed AVC/AAC MP4, and a real 720p workshop export.
- Both browser checks intercept page HTTP(S), allow only `127.0.0.1:8000`, block other origins, and assert no external requests were attempted. The computer's network connection stays enabled for other work.
- The original character player's playback checks passed after adding `channel` to `parseMidiPerformance`. The legacy `parseMidi` notes-only output is preserved.

`examples/piano-video.mp4` is an actual 1280×720 export with 60 video frames, audio and approximately 2.02 seconds of container duration. Its hands use an inspection pose. Metadata is recorded beside it.

These checks do not certify full-length 1080p/60 output, the native save dialog, physical MIDI latency or natural hand motion. Browser tests use SwiftShader and do not benchmark the GPU.
