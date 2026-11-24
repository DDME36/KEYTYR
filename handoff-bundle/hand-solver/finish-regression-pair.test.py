"""Do not start a replacement corpus from missing, mixed or changed control state."""
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import json
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('supervisor',HERE/'finish-regression-pair.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
with tempfile.TemporaryDirectory() as directory:
    root=Path(directory);module.HERE=root;(root/'out').mkdir()
    (root/'source.py').write_text('frozen');(root/'out/a.motion.json').write_text('input')
    manifest={'sourceHashes':{'source.py':hashlib.sha256(b'frozen').hexdigest()},
              'inputHashes':{'a':hashlib.sha256(b'input').hexdigest()}}
    module.verify_sources(manifest)
    (root/'source.py').write_text('changed')
    try:module.verify_sources(manifest)
    except RuntimeError:pass
    else:raise AssertionError('changed numerical source accepted')
    assert module.attempts(root,['a'])=={'a':'missing'}
    (root/'a.failure.json').write_text('{}');assert module.attempts(root,['a'])=={'a':'solver_failed'}
    (root/'a.report.json').write_text('{}');assert module.attempts(root,['a'])=={'a':'conflicting'}
    target=root/'state.json';target.write_text('{"old":true}')
    original_replace=Path.replace;calls=[]
    def briefly_locked(source,destination):
        calls.append(1)
        if len(calls)<3:raise PermissionError('temporary reader lock')
        return original_replace(source,destination)
    with patch.object(Path,'replace',briefly_locked),patch.object(module.time,'sleep'):
        module.write_json(target,{'new':True})
    assert len(calls)==3 and json.loads(target.read_text())=={'new':True}
    with patch.object(Path,'replace',side_effect=PermissionError('persistent lock')) as replacement,patch.object(module.time,'sleep'):
        try:module.write_json(target,{'lost':True})
        except PermissionError:pass
        else:raise AssertionError('persistent lock must be reported')
        assert replacement.call_count==10
    assert json.loads(target.read_text())=={'new':True},'failed replacement must preserve existing state'
print('PASS: changed source rejected; missing, failed and conflicting attempts remain distinct')
