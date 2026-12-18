"""Serve KEYTYR local web server and background studio API."""

from functools import lru_cache
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from threading import Condition, Lock, Thread
import time
import uuid


ROOT = Path(__file__).resolve().parent.parent
TASKS_DIR = ROOT / 'tasks'
OUT_DIR = ROOT / 'handoff-bundle' / 'hand-solver' / 'runs-generator' / 'out-hthesia'
STUDIO_UPLOADS = ROOT / 'external' / 'runs' / 'studio-uploads'
STUDIO_EDITS = ROOT / 'external' / 'runs' / 'studio-edits'
EXPORT_SETTINGS_FILE = ROOT / 'external' / 'runs' / 'export-settings.json'
TIMING_FILE = ROOT / 'external' / 'runs' / 'build-timing.json'
ADDRESS = ('127.0.0.1', 8000)
PREVIEW = '/handoff-bundle/hand-solver/studio-app.html'
TRANSCRIBE_LOCK = Lock()
MOTION_ANALYSIS_CACHE = {}
REBAKE_COND = Condition()
REBAKE_JOBS = []
REBAKE_ACTIVE_PROC = None
REBAKE_ACTIVE_ID = None
REBAKE_WORKER_STARTED = False
# run-studio-rebake refreshes its status every 1.5 s, even with no solver output.
REBAKE_STALE_SEC = 12
# Allow cold Python/mido/GPU-probe startup before the worker writes its first updatedAt.
REBAKE_STARTUP_GRACE_SEC = 30
_DEFAULT_GPU_RATES = {'startup': 19.0, 'plan': 1.6, 'refine': 8.5, 'travel': 0.5, 'contacts': 4.0}
_BLOCKED_TOP_DIRS = {'.git', '.claude', '.impeccable'}
EXPORT_PICKER_LOCK = Lock()
EXPORT_SAVE_LOCK = Lock()
_SAFE_STEM = re.compile(r'^[a-zA-Z0-9._-]+$')
_ALLOWED_EXPORT_EXTS = {'.mp4', '.webm', '.png', '.mid'}
_WIN_RESERVED_NAMES = {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}
_EXPORT_MAX_BYTES = 4 * 1024 * 1024 * 1024
_EXPORT_CHUNK_BYTES = 1024 * 1024

if str(TASKS_DIR) not in sys.path:
    sys.path.insert(0, str(TASKS_DIR))
# MIDI export (mido) and the "try this part first" slice (pretty_midi) need .venv-audio. Started from another Python
# (.venv-gpu has neither), every "Generate hands" press failed with "No module named 'mido'" (2026-11-21), so switch.
try:
    import mido, pretty_midi  # noqa: E401,F401
except ImportError:
    _audio_py = ROOT / '.venv-audio' / 'Scripts' / 'python.exe'
    if _audio_py.exists() and Path(sys.executable).resolve() != _audio_py.resolve() and not os.environ.get('KEYTYR_SERVER_SWITCHED'):
        print(f'serve-viewer: this Python lacks mido/pretty_midi, restarting under {_audio_py}', flush=True)
        os.environ['KEYTYR_SERVER_SWITCHED'] = '1'
        sys.exit(subprocess.call([str(_audio_py), str(Path(__file__).resolve()), *sys.argv[1:]]))
    print('serve-viewer: WARNING mido/pretty_midi missing: "Generate hands" will fail. Start with .venv-audio.', flush=True)
import analyze_midi_notes as amn  # noqa: E402


import webbrowser


def _default_downloads_dir() -> Path:
    if sys.platform == 'win32':
        class _GUID(ctypes.Structure):
            _fields_ = [
                ('Data1', ctypes.c_ulong),
                ('Data2', ctypes.c_ushort),
                ('Data3', ctypes.c_ushort),
                ('Data4', ctypes.c_ubyte * 8),
            ]

        fid = _GUID(0x374DE290, 0x123F, 0x4565, (ctypes.c_ubyte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B))
        path_ptr = ctypes.c_void_p()
        try:
            shget = ctypes.windll.shell32.SHGetKnownFolderPath
            shget.argtypes = [ctypes.POINTER(_GUID), ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            shget.restype = ctypes.c_long
            rc = shget(ctypes.byref(fid), 0, None, ctypes.byref(path_ptr))
            if rc == 0 and path_ptr.value:
                return Path(ctypes.wstring_at(path_ptr.value))
        except Exception:
            pass
        finally:
            if path_ptr.value:
                try:
                    ctypes.windll.ole32.CoTaskMemFree(path_ptr)
                except Exception:
                    pass
    return Path.home() / 'Downloads'


def _load_export_dir() -> str:
    if not EXPORT_SETTINGS_FILE.is_file():
        return ''
    try:
        data = json.loads(EXPORT_SETTINGS_FILE.read_text(encoding='utf-8'))
        return str(data.get('dir') or '').strip()
    except Exception:
        return ''


def _save_export_dir(dir_str: str) -> None:
    EXPORT_SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = EXPORT_SETTINGS_FILE.with_name(f'.export-settings-{uuid.uuid4().hex[:8]}.tmp')
    tmp_path.write_text(json.dumps({'dir': dir_str}, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp_path, EXPORT_SETTINGS_FILE)


def _export_target_payload() -> dict:
    saved = _load_export_dir()
    downloads_path = _default_downloads_dir()
    downloads = str(downloads_path)
    if saved:
        missing = not Path(saved).is_dir()
        return {
            'mode': 'folder',
            'dir': saved,
            'resolvedDir': saved,
            'defaultDownloads': downloads,
            'missing': missing,
            'canChoose': True,
            'canOpen': (not missing) or downloads_path.is_dir(),
        }
    return {
        'mode': 'browser',
        'dir': '',
        'resolvedDir': downloads,
        'defaultDownloads': downloads,
        'missing': False,
        'canChoose': True,
        'canOpen': downloads_path.is_dir(),
    }


def _sanitize_export_filename(raw: str) -> str:
    name = Path(str(raw or '').replace('\\', '/')).name
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '_', name).strip(' .')
    p = Path(cleaned)
    stem = p.stem.strip(' .')
    ext = p.suffix.lower()
    if ext not in _ALLOWED_EXPORT_EXTS or not stem:
        raise ValueError('Invalid export filename')
    if stem.upper() in _WIN_RESERVED_NAMES:
        stem = f'keytyr-{stem}'
    stem = stem[:120].rstrip(' .')
    if not stem:
        raise ValueError('Invalid export filename')
    return f'{stem}{ext}'


def _unique_export_path(folder: Path, filename: str) -> Path:
    cand = folder / filename
    if not cand.exists():
        return cand
    p = Path(filename)
    stem, ext = p.stem, p.suffix
    for i in range(2, 10000):
        numbered = folder / f'{stem}-{i}{ext}'
        if not numbered.exists():
            return numbered
    raise OSError('Too many exported files with the same name')


def _pick_folder_dialog(initial_dir: str, title: str) -> str:
    script = (
        'import sys, tkinter as tk\n'
        'from tkinter import filedialog\n'
        'init_dir, title = sys.argv[1], sys.argv[2]\n'
        'root = tk.Tk()\n'
        'root.withdraw()\n'
        'try:\n'
        '    root.attributes("-topmost", True)\n'
        'except Exception:\n'
        '    pass\n'
        'root.lift()\n'
        'root.focus_force()\n'
        'chosen = filedialog.askdirectory(parent=root, initialdir=init_dir or None, title=title or "Choose export folder", mustexist=True)\n'
        'root.destroy()\n'
        'if chosen:\n'
        '    sys.stdout.write(chosen)\n'
    )
    init = initial_dir if initial_dir and Path(initial_dir).is_dir() else ''
    proc = subprocess.run(
        [sys.executable, '-c', script, init, title or 'Choose export folder'],
        env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=300,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    if proc.returncode != 0:
        err = (proc.stderr or '').strip()
        raise RuntimeError(err or f'Folder picker exited with code {proc.returncode}')
    return proc.stdout.strip()


def _open_in_file_manager(folder: Path, filename: str = '') -> None:
    target = None
    if filename:
        try:
            safe_name = _sanitize_export_filename(filename)
            cand = folder / safe_name
            if cand.is_file():
                target = cand
        except ValueError:
            target = None
    if sys.platform == 'win32':
        if target is not None and '"' not in str(target):
            subprocess.Popen(f'explorer.exe /select,"{target}"')
        else:
            os.startfile(str(folder))
    elif sys.platform == 'darwin':
        subprocess.Popen(['open', '-R', str(target)] if target is not None else ['open', str(folder)])
    else:
        subprocess.Popen(['xdg-open', str(folder)])


def _estimate_job_seconds(duration_s: float) -> int:
    prof = dict(_DEFAULT_GPU_RATES)
    if TIMING_FILE.is_file():
        try:
            raw = json.loads(TIMING_FILE.read_text(encoding='utf-8'))
            dev = raw.get('lastDevice') or 'GPU'
            saved = raw.get(dev)
            if isinstance(saved, dict):
                for k in prof:
                    v = saved.get(k)
                    if isinstance(v, (int, float)) and 0.1 <= float(v) <= 600.0:
                        prof[k] = float(v)
        except Exception:
            pass
    frames = max(60, round(max(1.0, float(duration_s or 60.0)) * 60.0))
    rate_sum = prof['plan'] + prof['refine'] + prof['travel'] + prof['contacts']
    return max(5, round(prof['startup'] + (frames / 1000.0) * rate_sum))


def _kill_process_tree(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        if sys.platform == 'win32':
            subprocess.run(
                ['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                capture_output=True, timeout=10,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        else:
            proc.terminate()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _fixture_meta_path(stem: str) -> Path:
    return OUT_DIR / f'{stem}.meta.json'


def _read_fixture_meta(stem: str) -> dict:
    mp = _fixture_meta_path(stem)
    if not mp.is_file():
        return {}
    try:
        data = json.loads(mp.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_fixture_meta(stem: str, payload: dict) -> None:
    try:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        mp = _fixture_meta_path(stem)
        tmp = mp.with_name(f'.{stem}.{os.getpid()}.meta.tmp')
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(mp)
    except Exception:
        pass


def _read_status_safe(sp: Path):
    if not sp.is_file():
        return None
    for _ in range(3):
        try:
            return json.loads(sp.read_text(encoding='utf-8'))
        except (PermissionError, json.JSONDecodeError, OSError):
            time.sleep(0.02)
    return None


def _merge_live_job(job: dict) -> dict:
    out = {k: v for k, v in job.items() if k not in ('cmd', 'statusPath')}
    if job['status'] == 'running':
        sr = _read_status_safe(Path(job['statusPath']))
        now = time.time()
        started = job.get('startedAt') or now
        sampled = started
        has_heartbeat = isinstance(sr, dict) and bool(sr.get('updatedAt'))
        if has_heartbeat:
            sampled = sr['updatedAt']
            for k in (
                'stepIndex', 'stepTotal', 'stepTitle', 'stage', 'subDetail', 'etaSec',
                'pct', 'estimatedTotalSec', 'device', 'frames', 'logTail',
            ):
                if k in sr and (sr[k] is not None or k == 'etaSec'):
                    out[k] = sr[k]
        age = max(0, now - sampled)
        out['elapsedSec'] = max(0, int(now - started))
        stale_limit = REBAKE_STALE_SEC if has_heartbeat else REBAKE_STARTUP_GRACE_SEC
        out['stale'] = age >= stale_limit
        eta = out.get('etaSec')
        out['etaSec'] = None if out['stale'] or eta is None or eta <= age else round(eta - age)
    elif job['status'] == 'done':
        out['pct'] = 100
        out['etaSec'] = 0
        out['stepIndex'] = out.get('stepTotal', 3)
    return out


def _queue_payload_locked() -> dict:
    jobs = [_merge_live_job(j) for j in REBAKE_JOBS]
    counts = {'running': 0, 'queued': 0, 'done': 0, 'error': 0, 'cancelled': 0}
    total_eta = 0
    estimating = False
    for j in jobs:
        st = j.get('status')
        if st in counts:
            counts[st] += 1
        if st == 'running':
            eta = j.get('etaSec')
            estimating = not eta
            total_eta += int(eta or 0)
        elif st == 'queued':
            total_eta += int(j.get('estimatedTotalSec') or 0)
    return {
        'activeId': REBAKE_ACTIVE_ID,
        'hasActive': bool(counts['running'] or counts['queued']),
        'counts': counts,
        'totalEtaSec': None if estimating else total_eta,
        'jobs': jobs,
    }


def _rebake_queue_worker():
    global REBAKE_ACTIVE_PROC, REBAKE_ACTIVE_ID
    while True:
        with REBAKE_COND:
            nxt = next((j for j in REBAKE_JOBS if j['status'] == 'queued'), None)
            while nxt is None:
                REBAKE_COND.wait()
                nxt = next((j for j in REBAKE_JOBS if j['status'] == 'queued'), None)
            nxt['status'] = 'running'
            nxt['startedAt'] = time.time()
            nxt['pct'] = 2
            nxt['stepIndex'] = 1
            nxt['stepTotal'] = 3
            nxt['stage'] = nxt['stepTitle'] = 'วางนิ้วและจัดท่ามือ'
            nxt['subDetail'] = 'กำลังเริ่มต้น…'
            REBAKE_ACTIVE_ID = nxt['id']
            cmd = list(nxt['cmd'])
            status_path = Path(nxt['statusPath'])
            try:
                proc = subprocess.Popen(
                    cmd, cwd=ROOT,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
            except Exception as exc:
                REBAKE_ACTIVE_ID = None
                nxt['status'] = 'error'
                nxt['etaSec'] = None
                nxt['finishedAt'] = time.time()
                nxt['elapsedSec'] = 0
                nxt['error'] = f'ไม่สามารถเริ่มตัวสร้างท่ามือได้: {exc}'
                REBAKE_COND.notify_all()
                continue
            REBAKE_ACTIVE_PROC = proc

        rc = proc.wait()
        sr = _read_status_safe(status_path) or {}
        with REBAKE_COND:
            REBAKE_ACTIVE_PROC = None
            REBAKE_ACTIVE_ID = None
            nxt['finishedAt'] = time.time()
            nxt['elapsedSec'] = max(0, round(nxt['finishedAt'] - (nxt.get('startedAt') or nxt['finishedAt'])))
            for k in ('stepIndex', 'stepTotal', 'stepTitle', 'stage', 'subDetail', 'device', 'frames', 'logTail'):
                if k in sr and sr[k] is not None:
                    nxt[k] = sr[k]
            if nxt.get('cancelRequested'):
                nxt['status'] = 'cancelled'
                nxt['etaSec'] = None
                nxt['subDetail'] = 'ยกเลิกโดยผู้ใช้'
            elif rc == 0 and sr.get('fixture'):
                nxt['status'] = 'done'
                nxt['pct'] = 100
                nxt['etaSec'] = 0
                nxt['fixture'] = sr['fixture']
                nxt['stage'] = nxt['stepTitle'] = 'สร้างท่ามือเสร็จแล้ว'
                nxt['subDetail'] = ''
                _write_fixture_meta(sr['fixture'], {
                    'title': nxt.get('label') or nxt.get('name') or sr['fixture'],
                    'isTrial': bool(nxt.get('isTrial')),
                    'rangeLabel': nxt.get('rangeLabel') or '',
                    'createdAt': round(nxt['finishedAt'], 1),
                    'noteCount': nxt.get('noteCount'),
                    'durationSec': nxt.get('durationSec'),
                })
            else:
                nxt['status'] = 'error'
                nxt['etaSec'] = None
                nxt['error'] = sr.get('error') or f'Exit code {rc}'
            finished = [j for j in REBAKE_JOBS if j['status'] in ('done', 'error', 'cancelled')]
            if len(finished) > 40:
                drop_ids = {j['id'] for j in finished[:-40]}
                REBAKE_JOBS[:] = [j for j in REBAKE_JOBS if j['id'] not in drop_ids]
            REBAKE_COND.notify_all()


def _ensure_rebake_worker():
    global REBAKE_WORKER_STARTED
    if not REBAKE_WORKER_STARTED:
        REBAKE_WORKER_STARTED = True
        Thread(target=_rebake_queue_worker, name='keytyr-rebake-queue', daemon=True).start()


class ViewerHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def end_headers(self):
        # pages and scripts change often while we work on them; without this the browser kept an old viewer.html
        # inside the editor's frame after an edit. The browser still revalidates with Last-Modified (304, no re-send).
        if self.path.split('?')[0].endswith(('.html', '.mjs', '.js', '.css')):
            self.send_header('Cache-Control', 'no-cache')
        super().end_headers()

    def _send_json(self, status, data):
        payload = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        parsed = urlsplit(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == '/api/fixtures':
            files = []
            if OUT_DIR.is_dir():
                for p in OUT_DIR.glob('*.motion.json'):
                    st = p.stat()
                    stem = p.name.removesuffix('.motion.json')
                    meta = _read_fixture_meta(stem)
                    created = meta.get('createdAt')
                    created_at = round(float(created), 1) if isinstance(created, (int, float)) else round(st.st_mtime, 1)
                    files.append({
                        'name': stem,
                        'title': str(meta.get('title') or ''),
                        'mtime': round(st.st_mtime, 1),
                        'createdAt': created_at,
                        'sizeMB': round(st.st_size / (1024 * 1024), 2),
                        'isTrial': bool(meta.get('isTrial')),
                        'rangeLabel': str(meta.get('rangeLabel') or ''),
                        'noteCount': meta.get('noteCount'),
                        'durationSec': meta.get('durationSec'),
                    })
            files.sort(key=lambda x: (-x['createdAt'], -x['mtime'], x['name']))
            self._send_json(200, {'fixtures': files})
            return

        if path == '/api/analyze-motion':
            name = (qs.get('fixture') or [''])[0]
            if not name or not _SAFE_STEM.fullmatch(name):
                self._send_json(400, {'error': 'Invalid fixture name'})
                return
            mp = OUT_DIR / f'{name}.motion.json'
            if not mp.is_file():
                self._send_json(404, {'error': f'Fixture not found: {name}'})
                return
            try:
                key = (name, mp.stat().st_mtime_ns)
                res = MOTION_ANALYSIS_CACHE.get(key)
                if res is None:
                    res = amn.analyze_motion_file(mp)
                    if len(MOTION_ANALYSIS_CACHE) > 24:
                        MOTION_ANALYSIS_CACHE.clear()
                    MOTION_ANALYSIS_CACHE[key] = res
                self._send_json(200, res)
            except Exception as error:
                self.log_error('analyze-motion failed for %s: %s', name, error)
                self._send_json(500, {'error': str(error)})
            return

        if path == '/api/rebake-queue':
            with REBAKE_COND:
                payload = _queue_payload_locked()
            self._send_json(200, payload)
            return

        if path == '/api/rebake-status':
            job_id = (qs.get('job') or [''])[0]
            if not job_id or not _SAFE_STEM.fullmatch(job_id):
                self._send_json(400, {'error': 'Invalid job id'})
                return
            with REBAKE_COND:
                match = next((j for j in REBAKE_JOBS if j['id'] == job_id), None)
                live = _merge_live_job(match) if match is not None else None
            if live is not None:
                self._send_json(200, live)
                return
            sp = STUDIO_EDITS / f'{job_id}.status.json'
            sr = _read_status_safe(sp)
            if sr is None:
                self._send_json(404, {'error': 'Job not found'})
                return
            self._send_json(200, sr)
            return

        if path == '/api/export-target':
            self._send_json(200, _export_target_payload())
            return

        if self._is_blocked_static_path(path):
            self.send_error(403)
            return

        return super().do_GET()

    def do_HEAD(self):
        if self._is_blocked_static_path(urlsplit(self.path).path):
            self.send_error(403)
            return
        return super().do_HEAD()

    @staticmethod
    def _is_blocked_static_path(url_path: str) -> bool:
        parts = [p for p in unquote(url_path).replace('\\', '/').split('/') if p]
        if not parts:
            return False
        top = parts[0].lower()
        return top in _BLOCKED_TOP_DIRS or top.startswith('.venv') or '.git' in (p.lower() for p in parts)

    def _is_same_origin(self) -> bool:
        port = self.server.server_address[1] if getattr(self, 'server', None) else ADDRESS[1]
        allowed_hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
        allowed_origins = {f'http://127.0.0.1:{port}', f'http://localhost:{port}'}
        if port == 80:
            allowed_hosts.update({'127.0.0.1', 'localhost'})
            allowed_origins.update({'http://127.0.0.1', 'http://localhost'})
        host = (self.headers.get('Host') or '').strip().lower()
        if host and host not in allowed_hosts:
            return False
        origin = (self.headers.get('Origin') or '').strip().lower()
        if origin and origin not in allowed_origins:
            return False
        fetch_site = (self.headers.get('Sec-Fetch-Site') or '').strip().lower()
        if fetch_site and fetch_site not in ('same-origin', 'none'):
            return False
        return True

    def _read_optional_json(self, max_bytes=8192):
        size = int(self.headers.get('Content-Length', '0') or '0')
        if size == 0:
            return {}
        if not 0 <= size <= max_bytes:
            raise ValueError('Request size invalid')
        raw = self.rfile.read(size).decode('utf-8')
        return json.loads(raw) if raw.strip() else {}

    def do_POST(self):
        if not self._is_same_origin():
            self._send_json(403, {'error': 'Forbidden origin'})
            return
        parsed = urlsplit(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == '/api/choose-export-dir':
            picked = False
            try:
                req = self._read_optional_json(8192)
                if req.get('reset') or ('dir' in req and req.get('dir') == ''):
                    _save_export_dir('')
                    self._send_json(200, {**_export_target_payload(), 'cancelled': False})
                    return
                picked = EXPORT_PICKER_LOCK.acquire(blocking=False)
                if not picked:
                    self._send_json(409, {'error': 'หน้าต่างเลือกโฟลเดอร์เปิดอยู่แล้ว', 'busy': True})
                    return
                saved = _load_export_dir()
                dl = _default_downloads_dir()
                if saved and Path(saved).is_dir():
                    initial = saved
                elif dl.is_dir():
                    initial = str(dl)
                else:
                    initial = str(Path.home())
                title = str(req.get('title') or 'Choose export folder')[:80]
                chosen = _pick_folder_dialog(initial, title)
                if not chosen:
                    self._send_json(200, {**_export_target_payload(), 'cancelled': True})
                    return
                chosen_path = Path(chosen).resolve()
                if not chosen_path.is_dir():
                    raise ValueError('Selected path is not a folder')
                _save_export_dir(str(chosen_path))
                self._send_json(200, {**_export_target_payload(), 'cancelled': False})
            except Exception as error:
                self.log_error('choose-export-dir failed: %s', error)
                self._send_json(400, {'error': str(error)})
            finally:
                if picked:
                    EXPORT_PICKER_LOCK.release()
            return

        if path == '/api/save-export':
            tmp_path = None
            try:
                saved = _load_export_dir()
                target_dir = Path(saved) if saved else None
                if not target_dir or not target_dir.is_dir():
                    raise ValueError('ยังไม่ได้เลือกโฟลเดอร์ปลายทาง หรือโฟลเดอร์ไม่มีอยู่แล้ว')
                raw_name = (qs.get('filename') or [''])[0]
                safe_name = _sanitize_export_filename(raw_name)
                size = int(self.headers.get('Content-Length', '0') or '0')
                if not 1 <= size <= _EXPORT_MAX_BYTES:
                    raise ValueError('Export file size invalid')
                tmp_path = target_dir / f'.keytyr-tmp-{uuid.uuid4().hex[:12]}.part'
                remaining = size
                written = 0
                with tmp_path.open('wb') as f:
                    while remaining > 0:
                        chunk = self.rfile.read(min(_EXPORT_CHUNK_BYTES, remaining))
                        if not chunk:
                            raise IOError('Upload incomplete')
                        f.write(chunk)
                        written += len(chunk)
                        remaining -= len(chunk)
                with EXPORT_SAVE_LOCK:
                    final_path = _unique_export_path(target_dir, safe_name)
                    os.replace(tmp_path, final_path)
                    tmp_path = None
                self._send_json(200, {
                    'ok': True,
                    'filename': final_path.name,
                    'path': str(final_path),
                    'dir': str(target_dir),
                    'sizeBytes': written,
                })
            except Exception as error:
                self.log_error('save-export failed: %s', error)
                self._send_json(400, {'error': str(error)})
            finally:
                if tmp_path is not None and tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass
            return

        if path == '/api/open-export-dir':
            try:
                req = self._read_optional_json(4096)
                saved = _load_export_dir()
                folder = Path(saved) if saved and Path(saved).is_dir() else _default_downloads_dir()
                if not folder.is_dir():
                    self._send_json(404, {'error': 'ไม่พบโฟลเดอร์ปลายทาง'})
                    return
                _open_in_file_manager(folder, str(req.get('filename') or ''))
                self._send_json(200, {'ok': True, 'dir': str(folder)})
            except Exception as error:
                self.log_error('open-export-dir failed: %s', error)
                self._send_json(400, {'error': str(error)})
            return

        if path == '/api/analyze-midi':
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 1 <= size <= 10 * 1024 * 1024:
                    raise ValueError('ขนาดไฟล์ MIDI ต้องไม่เกิน 10 MB')
                body = self.rfile.read(size)
                ctype = (self.headers.get('Content-Type') or '').lower()
                STUDIO_UPLOADS.mkdir(parents=True, exist_ok=True)
                if 'application/json' in ctype:
                    req = json.loads(body.decode('utf-8'))
                    uid = str(req.get('uploadId', ''))
                    if not re.fullmatch(r'[a-f0-9]{12,32}', uid):
                        raise ValueError('Invalid uploadId')
                    mid_path = STUDIO_UPLOADS / f'{uid}.mid'
                    if not mid_path.is_file():
                        raise ValueError('ไม่พบไฟล์ MIDI ที่อัปโหลดไว้ กรุณาเปิดไฟล์ใหม่')
                    muted = set(req.get('mutedIds') or ())
                    overrides = req.get('handOverrides') or {}
                    res = amn.analyze_raw_midi(mid_path, muted_ids=muted, hand_overrides=overrides)
                    res['uploadId'] = uid
                else:
                    uid = uuid.uuid4().hex[:16]
                    mid_path = STUDIO_UPLOADS / f'{uid}.mid'
                    mid_path.write_bytes(body)
                    res = amn.analyze_raw_midi(mid_path)
                    res['uploadId'] = uid
                self._send_json(200, res)
            except Exception as error:
                self.log_error('analyze-midi failed: %s', error)
                self._send_json(400, {'error': str(error)})
            return

        if path == '/api/export-midi':
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 2 <= size <= 24 * 1024 * 1024:
                    raise ValueError('Request size invalid')
                req = json.loads(self.rfile.read(size).decode('utf-8'))
                raw_mid = amn.export_cleaned_midi(
                    req.get('notes') or [],
                    req.get('pedals') or [],
                    set(req.get('mutedIds') or ()),
                    req.get('handOverrides') or {},
                )
                fname = re.sub(r'[^a-zA-Z0-9._-]+', '_', str(req.get('filename') or 'cleaned-piano.mid'))
                if not fname.lower().endswith('.mid'):
                    fname += '.mid'
                self.send_response(200)
                self.send_header('Content-Type', 'audio/midi')
                self.send_header('Content-Disposition', f'attachment; filename="{fname}"')
                self.send_header('Content-Length', str(len(raw_mid)))
                self.end_headers()
                self.wfile.write(raw_mid)
            except Exception as error:
                self.log_error('export-midi failed: %s', error)
                self._send_json(400, {'error': str(error)})
            return

        if path == '/api/rebake':
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 2 <= size <= 24 * 1024 * 1024:
                    raise ValueError('Request size invalid')
                req = json.loads(self.rfile.read(size).decode('utf-8'))
                raw_name = str(req.get('name') or 'studio-edit')
                base_name = re.sub(r'[^a-zA-Z0-9_-]+', '-', raw_name).strip('-')[:28] or 'studio-edit'
                job_id = f'studio-{base_name}-{uuid.uuid4().hex[:6]}'
                STUDIO_EDITS.mkdir(parents=True, exist_ok=True)
                mid_path = STUDIO_EDITS / f'{job_id}.mid'
                status_path = STUDIO_EDITS / f'{job_id}.status.json'
                notes = req.get('notes') or []
                amn.export_cleaned_midi(
                    notes,
                    req.get('pedals') or [],
                    set(req.get('mutedIds') or ()),
                    req.get('handOverrides') or {},
                    out_path=mid_path,
                )
                # the note editor sends start/end with isTrial false for a song trimmed with In/Out: that is a full build
                is_trial = bool(req['isTrial']) if 'isTrial' in req else (req.get('start') is not None and req.get('end') is not None)
                has_range = req.get('start') is not None and req.get('end') is not None and float(req['end']) > float(req['start'])
                duration_s = (float(req['end']) - float(req['start'])) if has_range else max([float(n.get('off', 0) or 0) for n in notes] or [10.0])
                est_sec = _estimate_job_seconds(duration_s)
                cmd = [
                    sys.executable, str(TASKS_DIR / 'run-studio-rebake.py'),
                    str(mid_path), job_id, str(status_path),
                ]
                if has_range:
                    cmd += ['--start', str(float(req['start'])), '--end', str(float(req['end']))]
                req_eng = str(req.get('handEngine') or '').strip().lower()
                req_sty = str(req.get('performanceStyle') or '').strip().lower()
                if req_eng:
                    if req_eng not in ('classic', 'v2', 'v3', 'v4', 'v4.1', 'lookahead'):
                        raise ValueError(f'Invalid handEngine: {req_eng!r}')
                    cmd += ['--hand-engine', req_eng]
                if req_sty:
                    if req_sty not in ('soft', 'classical', 'bold'):
                        raise ValueError(f'Invalid performanceStyle: {req_sty!r}')
                    cmd += ['--style', req_sty]
                label = str(req.get('label') or req.get('name') or base_name).strip()[:80] or base_name
                range_label = str(req.get('rangeLabel') or '').strip()[:32]
                status_path.write_text(json.dumps({
                    'stage': 'รอคิว', 'stepIndex': 0, 'stepTotal': 3, 'stepTitle': 'รอคิว',
                    'subDetail': '', 'pct': 0, 'done': False, 'fixture': None,
                    'error': None, 'estimatedTotalSec': est_sec, 'etaSec': est_sec, 'logTail': '',
                }, ensure_ascii=False), encoding='utf-8')
                job = {
                    'id': job_id,
                    'name': raw_name,
                    'label': label,
                    'isTrial': is_trial,
                    'rangeLabel': range_label,
                    'noteCount': len(notes),
                    'durationSec': round(duration_s, 1),
                    'estimatedTotalSec': est_sec,
                    'etaSec': est_sec,
                    'elapsedSec': 0,
                    'status': 'queued',
                    'stepIndex': 0,
                    'stepTotal': 3,
                    'stepTitle': 'รอคิว',
                    'stage': 'รอคิว',
                    'subDetail': '',
                    'pct': 0,
                    'fixture': None,
                    'error': None,
                    'cancelRequested': False,
                    'createdAt': time.time(),
                    'startedAt': None,
                    'finishedAt': None,
                    'cmd': cmd,
                    'statusPath': str(status_path),
                }
                with REBAKE_COND:
                    queue_pos = 1 + sum(1 for j in REBAKE_JOBS if j['status'] in ('running', 'queued'))
                    REBAKE_JOBS.append(job)
                    _ensure_rebake_worker()
                    REBAKE_COND.notify_all()
                    job_view = _merge_live_job(job)
                self._send_json(200, {
                    'jobId': job_id,
                    'statusUrl': f'/api/rebake-status?job={job_id}',
                    'queuePosition': queue_pos,
                    'job': job_view,
                })
            except Exception as error:
                self.log_error('rebake failed: %s', error)
                self._send_json(400, {'error': str(error)})
            return

        if path == '/api/rebake-cancel':
            try:
                req = self._read_optional_json(4096)
                job_id = str(req.get('jobId') or '')
                proc_to_kill = None
                with REBAKE_COND:
                    job = next((j for j in REBAKE_JOBS if j['id'] == job_id), None)
                    if job is None:
                        self._send_json(404, {'error': 'Job not found'})
                        return
                    if job['status'] == 'queued':
                        job['status'] = 'cancelled'
                        job['finishedAt'] = time.time()
                        job['etaSec'] = None
                        job['subDetail'] = 'ยกเลิกโดยผู้ใช้'
                    elif job['status'] == 'running':
                        job['cancelRequested'] = True
                        proc_to_kill = REBAKE_ACTIVE_PROC
                if proc_to_kill is not None:
                    _kill_process_tree(proc_to_kill)
                deadline = time.monotonic() + 1.5
                with REBAKE_COND:
                    while job['status'] == 'running' and time.monotonic() < deadline:
                        REBAKE_COND.wait(timeout=0.15)
                    payload = _queue_payload_locked()
                self._send_json(200, payload)
            except Exception as error:
                self.log_error('rebake-cancel failed: %s', error)
                self._send_json(400, {'error': str(error)})
            return

        if path == '/api/rebake-reorder':
            try:
                req = self._read_optional_json(4096)
                job_id = str(req.get('jobId') or '')
                direction = str(req.get('direction') or '')
                if direction not in ('up', 'down'):
                    raise ValueError('Invalid direction')
                with REBAKE_COND:
                    q_idx = [i for i, j in enumerate(REBAKE_JOBS) if j['status'] == 'queued']
                    pos = next((k for k, idx in enumerate(q_idx) if REBAKE_JOBS[idx]['id'] == job_id), None)
                    if pos is not None:
                        target_pos = pos - 1 if direction == 'up' else pos + 1
                        if 0 <= target_pos < len(q_idx):
                            a, b = q_idx[pos], q_idx[target_pos]
                            REBAKE_JOBS[a], REBAKE_JOBS[b] = REBAKE_JOBS[b], REBAKE_JOBS[a]
                    payload = _queue_payload_locked()
                self._send_json(200, payload)
            except Exception as error:
                self.log_error('rebake-reorder failed: %s', error)
                self._send_json(400, {'error': str(error)})
            return

        if path == '/api/rebake-clear':
            try:
                req = self._read_optional_json(4096)
                only_id = str(req.get('jobId') or '')
                terminal = {'done', 'error', 'cancelled'}
                with REBAKE_COND:
                    if only_id:
                        REBAKE_JOBS[:] = [j for j in REBAKE_JOBS if not (j['id'] == only_id and j['status'] in terminal)]
                    else:
                        REBAKE_JOBS[:] = [j for j in REBAKE_JOBS if j['status'] not in terminal]
                    payload = _queue_payload_locked()
                self._send_json(200, payload)
            except Exception as error:
                self.log_error('rebake-clear failed: %s', error)
                self._send_json(400, {'error': str(error)})
            return

        if path == '/api/delete-fixture':
            try:
                req = self._read_optional_json(4096)
                name = str(req.get('name') or '').strip()
                if not name or not _SAFE_STEM.fullmatch(name) or '..' in name or name.startswith('.'):
                    raise ValueError('Invalid fixture name')
                motion_path = OUT_DIR / f'{name}.motion.json'
                if not motion_path.is_file():
                    self._send_json(404, {'error': f'Fixture not found: {name}'})
                    return
                for ext in ('.motion.json', '.report.json', '.meta.json', '.fastcheck.json'):
                    cand = OUT_DIR / f'{name}{ext}'
                    if cand.is_file():
                        cand.unlink()
                refine_root = ROOT / 'handoff-bundle' / 'hand-solver' / 'runs-generator' / 'refine'
                for suffix in ('-own-weighted', '-v8-natural-weighted'):
                    if name.startswith('studio-') and name.endswith(suffix):
                        base_stem = name.removesuffix(suffix)
                        if base_stem and _SAFE_STEM.fullmatch(base_stem):
                            rdir = refine_root / base_stem
                            if rdir.is_dir() and rdir.parent == refine_root:
                                shutil.rmtree(rdir, ignore_errors=True)
                        break
                for k in [k for k in list(MOTION_ANALYSIS_CACHE.keys()) if k[0] == name]:
                    MOTION_ANALYSIS_CACHE.pop(k, None)
                self._send_json(200, {'ok': True, 'name': name})
            except Exception as error:
                self.log_error('delete-fixture failed: %s', error)
                self._send_json(400, {'error': str(error)})
            return

        if path == '/api/rename-fixture':
            try:
                req = self._read_optional_json(4096)
                name = str(req.get('name') or '').strip()
                if not name or not _SAFE_STEM.fullmatch(name) or '..' in name or name.startswith('.'):
                    raise ValueError('Invalid fixture name')
                if not (OUT_DIR / f'{name}.motion.json').is_file():
                    self._send_json(404, {'error': f'Fixture not found: {name}'})
                    return
                title = str(req.get('title') or '').strip()[:80]
                if not title:
                    raise ValueError('กรุณาใส่ชื่อเพลง')
                meta = _read_fixture_meta(name)
                meta['title'] = title
                _write_fixture_meta(name, meta)
                self._send_json(200, {'ok': True, 'name': name, 'title': title})
            except Exception as error:
                self.log_error('rename-fixture failed: %s', error)
                self._send_json(400, {'error': str(error)})
            return

        if path != '/transcribe':
            self.send_error(404)
            return
        result, status = {}, 200
        locked = False
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 44 <= size <= 24 * 1024 * 1024:
                raise ValueError('ไฟล์เสียงใหญ่เกินขนาดที่รองรับ')
            locked = TRANSCRIBE_LOCK.acquire(blocking=False)
            if not locked:
                raise ValueError('กำลังแปลงเสียงอีกไฟล์ รอให้เสร็จก่อน')
            python = ROOT / '.venv-audio' / 'Scripts' / 'python.exe'
            if not python.is_file():
                raise ValueError('ยังไม่ได้ติดตั้ง Basic Pitch ใน .venv-audio')
            with tempfile.TemporaryDirectory(prefix='piano-transcribe-') as folder:
                wav = Path(folder) / 'input.wav'
                wav.write_bytes(self.rfile.read(size))
                worker = subprocess.run([str(python), str(ROOT / 'handoff-bundle' / 'transcribe-audio.py'), str(wav)],
                                        capture_output=True, timeout=300, creationflags=subprocess.CREATE_NO_WINDOW)
                if worker.returncode:
                    self.log_error('Transcription failed: %s', worker.stderr.decode('utf-8', errors='replace')[-1500:])
                    raise ValueError('แปลงเสียงไม่ได้ ตรวจว่าไฟล์มีเสียงเครื่องดนตรีที่ชัดเจน')
                result = json.loads(worker.stdout)
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            status, result = 400, {'error': str(error)}
        finally:
            if locked:
                TRANSCRIBE_LOCK.release()
        self._send_json(status, result)


if __name__ == '__main__':
    url = f'http://{ADDRESS[0]}:{ADDRESS[1]}{PREVIEW}'
    ThreadingHTTPServer.request_queue_size = 64
    with ThreadingHTTPServer(ADDRESS, ViewerHandler) as server:
        print(f'Open {url}\nPress Ctrl+C to stop.', flush=True)
        if '--no-browser' not in sys.argv:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            with REBAKE_COND:
                proc = REBAKE_ACTIVE_PROC
            _kill_process_tree(proc)
