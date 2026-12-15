"""Resume interrupted corpus into a separate directory."""
import importlib.util
import json
from pathlib import Path

root = Path(__file__).resolve().parent
def load(name):
    spec = importlib.util.spec_from_file_location(name, root / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

trial = load('trial-bounded-smooth')
read_checkpoint = load('resume-qp').read_checkpoint
source = root / 'out-bounded-smooth-v1'
manifest = json.loads((source / 'RUN-MANIFEST.json').read_text())
for name, digest in manifest['sourceHashes'].items():
    assert trial.hashlib.sha256((root / name).read_bytes()).hexdigest() == digest
original = trial.core.refine

def resume(hs, times, initial, iterations, checkpoint=None):
    saved = source / checkpoint.name
    if not saved.exists():
        return original(hs, times, initial, iterations, checkpoint)
    state = read_checkpoint(saved, times, initial.shape)
    remaining = iterations - state['trace'][-1]['iteration'] - 1
    assert 0 <= remaining < iterations
    print('RESUMED', saved.name, 'remaining', remaining, flush=True)
    return original(hs, times, initial, remaining, checkpoint, resume=state)

trial.core.refine = resume
pending = [n for n in manifest['names'] if not any((source / (n + ext)).exists() for ext in ('.report.json', '.failure.json'))]
trial.run(root / 'out-bounded-smooth-resumed', pending, manifest['iterations'])
