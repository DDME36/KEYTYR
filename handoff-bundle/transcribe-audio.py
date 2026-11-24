"""Transcribe a local WAV with Spotify Basic Pitch using its ONNX model."""

import contextlib
import json
from pathlib import Path
import sys
import wave


def transcribe(filename):
    with wave.open(str(filename)) as audio:
        if audio.getnframes() / audio.getframerate() > 120 or audio.getnchannels() != 1:
            raise ValueError('Use mono WAV audio of at most 120 seconds')
    with contextlib.redirect_stdout(sys.stderr):
        from basic_pitch.inference import predict
        from basic_pitch import ICASSP_2022_MODEL_PATH

        _, _, events = predict(str(filename), ICASSP_2022_MODEL_PATH, minimum_note_length=80)
    notes = [{'t': float(start), 'dur': float(end-start), 'pitch': int(pitch), 'vel': float(velocity)}
             for start, end, pitch, velocity, _ in events if 21 <= pitch <= 108]
    return {'notes': sorted(notes, key=lambda note: (note['t'], note['pitch']))}


if __name__ == '__main__':
    print(json.dumps(transcribe(Path(sys.argv[1]))))
