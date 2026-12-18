"""Background 6-stage Natural re-bake worker triggered by the interactive MIDI Studio UI."""
from __future__ import annotations

import argparse
from collections import deque
import json
import math
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
SOLVER_DIR = ROOT / 'handoff-bundle/hand-solver'
OUT_DIR = SOLVER_DIR / 'runs-generator/out-hthesia'
TIMING_FILE = ROOT / 'external/runs/build-timing.json'
OVERLAP = 120
STATUS_LOCK = threading.Lock()

DEFAULT_TIMING = {
    'GPU': {'startup': 19.0, 'plan': 1.6, 'refine': 8.5, 'travel': 0.5, 'contacts': 4.0},
    'CPU': {'startup': 20.0, 'plan': 10.0, 'refine': 92.0, 'travel': 2.0, 'contacts': 4.5},
}
STAGE_OVERHEAD = {'plan': 9.0, 'refine': 3.0, 'travel': 3.5, 'contacts': 3.5}


def load_timing_profile(device: str) -> dict[str, float]:
    dev = 'CPU' if str(device).upper() == 'CPU' else 'GPU'
    base = dict(DEFAULT_TIMING[dev])
    if TIMING_FILE.is_file():
        try:
            raw = json.loads(TIMING_FILE.read_text(encoding='utf-8'))
            saved = raw.get(dev)
            if isinstance(saved, dict):
                for k in base:
                    v = saved.get(k)
                    if isinstance(v, (int, float)) and 0.1 <= float(v) <= 600.0:
                        base[k] = float(v)
        except Exception:
            pass
    return base


def update_timing_profile(device: str, frames: int, measured_per_1k: dict[str, float]) -> None:
    if frames < 1800:
        return
    dev = 'CPU' if str(device).upper() == 'CPU' else 'GPU'
    try:
        raw = json.loads(TIMING_FILE.read_text(encoding='utf-8')) if TIMING_FILE.is_file() else {}
        if not isinstance(raw, dict):
            raw = {}
    except Exception:
        raw = {}
    cur = load_timing_profile(dev)
    for k, val in measured_per_1k.items():
        if k in cur and isinstance(val, (int, float)) and val > 0.05:
            clamped = min(600.0, max(0.1, float(val)))
            if k == 'contacts':
                # A single song with many arrival repairs can cost 20x more
                # per frame. Keep its cost from dominating unrelated songs.
                history = raw.get('contactHistory')
                if not isinstance(history, dict):
                    history = raw['contactHistory'] = {}
                previous = history.get(dev)
                if not isinstance(previous, list):
                    previous = []
                samples = [v for v in previous if isinstance(v, (int, float)) and 0.1 <= v <= 600]
                history[dev] = samples[-4:] + [round(clamped, 3)]
                # Pad a cold start only for prediction, never save synthetic samples.
                recent = history[dev]
                if len(recent) < 3:
                    recent = (recent + [cur[k], DEFAULT_TIMING[dev][k]])[:3]
                cur[k] = round(median(recent), 2)
            else:
                cur[k] = round(0.65 * clamped + 0.35 * cur[k], 2)
    raw[dev] = cur
    raw['lastDevice'] = dev
    raw['updatedAt'] = round(time.time(), 2)
    TIMING_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = TIMING_FILE.with_name(f'.build-timing-{os.getpid()}.tmp')
    tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding='utf-8')
    for _ in range(5):
        try:
            tmp.replace(TIMING_FILE)
            return
        except PermissionError:
            time.sleep(0.02)
    try:
        tmp.unlink(missing_ok=True)
    except OSError:
        pass


def estimate_midi_frames(midi_path: Path) -> int:
    try:
        import mido
        dur = float(mido.MidiFile(str(midi_path)).length or 0.0)
        if dur > 0.2:
            return max(60, round(dur * 60.0))
    except Exception:
        pass
    try:
        import pretty_midi
        dur = float(pretty_midi.PrettyMIDI(str(midi_path)).get_end_time() or 0.0)
        if dur > 0.2:
            return max(60, round(dur * 60.0))
    except Exception:
        pass
    return 3600


def detect_gpu_available() -> bool:
    try:
        proc = subprocess.run(
            ['nvidia-smi', '-L'],
            capture_output=True, text=True, timeout=3,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        return proc.returncode == 0 and 'GPU' in (proc.stdout or '')
    except Exception:
        return False


def _parse_chunk_env(raw: str | None, default: int = 5400) -> int:
    text = (raw or '').strip()
    if not text or text.lower() == 'auto':
        return default
    try:
        return max(120, int(text))
    except ValueError:
        return default


def estimate_stage_durations(frames: int, device: str, *, profile=None) -> dict[str, float]:
    prof = load_timing_profile(device) if profile is None else profile
    k = max(0.1, frames / 1000.0)
    plan = STAGE_OVERHEAD['plan'] + k * prof['plan']
    refine = STAGE_OVERHEAD['refine'] + k * prof['refine']
    travel = STAGE_OVERHEAD['travel'] + k * prof['travel']
    contacts = STAGE_OVERHEAD['contacts'] + k * prof['contacts']
    return {
        'plan': plan,
        'refine': refine,
        'travel': travel,
        'contacts': contacts,
        'total': plan + refine + travel + contacts,
    }


def write_status(
    status_path: Path, stage: str, pct: int, done: bool = False,
    fixture: str | None = None, error: str | None = None, lines: deque[str] | None = None,
    *, step_index: int = 1, step_total: int = 3, step_title: str | None = None,
    sub_detail: str = '', elapsed_sec: float | None = None, eta_sec: float | None = None,
    estimated_total_sec: float | None = None, device: str | None = None,
    frames: int | None = None, started_at: float | None = None,
) -> None:
    title = step_title or stage
    payload = {
        'stage': title,
        'stepIndex': int(step_index),
        'stepTotal': int(step_total),
        'stepTitle': title,
        'subDetail': sub_detail,
        'pct': int(max(0, min(100, pct))),
        'elapsedSec': None if elapsed_sec is None else max(0, round(elapsed_sec)),
        'etaSec': None if eta_sec is None else max(0, round(eta_sec)),
        'estimatedTotalSec': None if estimated_total_sec is None else max(1, round(estimated_total_sec)),
        'device': device,
        'frames': frames,
        'startedAt': started_at,
        'done': bool(done),
        'fixture': fixture,
        'error': error,
        'logTail': '\n'.join(lines or ()),
        'updatedAt': round(time.time(), 2),
    }
    tmp = status_path.with_suffix('.tmp')
    data = json.dumps(payload, ensure_ascii=False)
    with STATUS_LOCK:
        tmp.write_text(data, encoding='utf-8')
        for _ in range(5):
            try:
                tmp.replace(status_path)
                break
            except PermissionError:
                time.sleep(0.02)


class EngineProgress:
    """own_gen's refine lines -> exact window-weighted progress and warmup-stabilized ETA."""
    PLAN = re.compile(r'refine plan:\s*(\d+)\s*frames,\s*(\d+)\s*iterations(?:,\s*chunk\s*(\d+))?(?:,\s*overlap\s*(\d+))?')
    ITER = re.compile(r'^\s*refine\s+(\d+)\s+loss')
    WINDOW = re.compile(r'window\s+(\d+)-(\d+)\s+done')
    DEVICE = re.compile(r'on\s+(cuda|cpu)\b')

    def __init__(self, chunk: int, overlap: int = OVERLAP):
        self.chunk = max(1, int(chunk))
        self.overlap = max(0, int(overlap))
        self.total: int | None = None
        self.iters: int = 500
        self.windows: list[tuple[int, int]] = []
        self.window_idx: int = 0
        self.done_win_frames: int = 0
        self.total_win_frames: int = 0
        self.it: int = 0
        self.t_plan: float | None = None
        self.t_sample: float | None = None
        self.t_warm: float | None = None
        self.frac_warm: float = 0.0
        self.device: str | None = None

    def feed(self, line: str, now: float) -> None:
        if m := self.DEVICE.search(line):
            self.device = 'GPU' if m[1] == 'cuda' else 'CPU'
        if m := self.PLAN.search(line):
            nf, iters = int(m[1]), int(m[2])
            if m[3]:
                self.chunk = max(1, int(m[3]))
            if m[4]:
                self.overlap = max(0, int(m[4]))
            self.total, self.iters = nf, max(1, iters)
            if nf <= self.chunk + 2 * self.overlap:
                self.windows = [(0, nf)]
            else:
                step = max(1, self.chunk - self.overlap)
                self.windows = []
                for a in range(0, nf - self.overlap, step):
                    b = nf if nf - a <= self.chunk + 2 * self.overlap else min(nf, a + self.chunk)
                    self.windows.append((a, b))
                    if b == nf:
                        break
            self.total_win_frames = max(1, sum(b - a for a, b in self.windows))
            self.window_idx = 0
            self.done_win_frames = 0
            self.it = 0
            self.t_plan = self.t_sample = now
            self.t_warm = None
            self.frac_warm = 0.0
        elif m := self.WINDOW.search(line):
            self.t_sample = now
            self.done_win_frames += int(m[2]) - int(m[1])
            self.window_idx = min(len(self.windows), self.window_idx + 1)
            self.it = 0
        elif m := self.ITER.search(line):
            self.t_sample = now
            self.it = int(m[1])
            f = self.fraction()
            if self.t_warm is None and self.it >= 50 and f is not None and f > 0.0:
                self.t_warm = now
                self.frac_warm = f

    def fraction(self) -> float | None:
        if not self.total or not self.windows:
            return None
        if self.window_idx >= len(self.windows):
            return 1.0
        a, b = self.windows[self.window_idx]
        cur_span = max(0, b - a)
        return min(1.0, (self.done_win_frames + cur_span * min(1.0, self.it / max(1, self.iters))) / self.total_win_frames)

    def sub_detail(self) -> str:
        if not self.windows:
            return 'จัดท่าเริ่มต้น…'
        idx = min(self.window_idx + 1, len(self.windows))
        n = len(self.windows)
        it = self.iters if self.window_idx >= n else min(self.it, self.iters)
        return f'ช่วงที่ {idx}/{n} · รอบ {it}/{self.iters}' if n > 1 else f'รอบ {it}/{self.iters}'

    def seconds_left(self, now: float) -> float | None:
        return self.refine_seconds_left(now, None)

    def refine_seconds_left(self, now: float, prior_refine_s: float | None = None) -> float | None:
        f = self.fraction()
        if f is None or self.t_plan is None:
            return None
        if f >= 0.999:
            return 0.0
        # Measure speed only when the solver reports work. A heartbeat between
        # iteration reports should count down, not infer a slower GPU each time.
        sample = self.t_sample if self.t_sample is not None else now
        age = max(0.0, now - sample)
        live_eta: float | None = None
        if self.t_warm is not None and f > self.frac_warm + 1e-4:
            rate = (f - self.frac_warm) / max(0.05, sample - self.t_warm)
            live_eta = (1.0 - f) / max(1e-6, rate)
        elif f >= 0.04:
            elapsed = max(0.05, sample - self.t_plan)
            live_eta = elapsed * (1.0 - f) / f
        if prior_refine_s is None:
            return None if live_eta is None else max(0.0, live_eta - age)
        prior_eta = max(0.0, prior_refine_s * (1.0 - f))
        if live_eta is None:
            return max(0.0, prior_eta - age)
        w = min(1.0, max(0.0, (f - 0.04) / 0.12))
        return max(0.0, (1.0 - w) * prior_eta + w * live_eta - age)


def time_left_text(seconds: float | None) -> str:
    if seconds is None:
        return 'กำลังประเมินเวลา'
    sec = max(0, round(seconds))
    if sec < 60:
        return 'เหลือไม่ถึง 1 นาที'
    minutes = round(sec / 60)
    return f'เหลือประมาณ {minutes} นาที'


def extract_window_midi(src_midi: Path, dst_midi: Path, win_start: float, win_end: float) -> float:
    """Slice [win_start, win_end] into a self-contained MIDI shifted cleanly to t=0.50s (under .venv-audio)."""
    import pretty_midi
    lead_in = 0.50
    shift = lead_in - win_start
    max_end = lead_in + 0.25
    # Studio hand tracks may share a channel. pretty_midi assigns a new channel per instrument on write.
    sys.path.insert(0, str(SOLVER_DIR))
    try:
        from midi_io import read_midi
    finally:
        sys.path.pop(0)
    notes, pedals, _ = read_midi(src_midi)
    if notes and all(n.get('lockedHand') for n in notes):
        from analyze_midi_notes import export_cleaned_midi
        clipped = []
        for n in notes:
            if n['off'] > win_start and n['on'] < win_end:
                start = max(win_start, n['on']) + shift
                end = max(start + 0.02, min(win_end, n['off']) + shift)
                clipped.append(dict(n, on=start, off=end, hand=n['lockedHand']))
                max_end = max(max_end, end)
        state, changes = {}, []
        for p in pedals:
            if p['t'] < win_start:
                state[p['channel']] = p
            elif p['t'] <= win_end:
                changes.append(dict(p, t=p['t'] + shift))
        carried = [dict(p, t=0) for p in state.values() if p['value']]
        for p in changes:
            state[p['channel']] = p
            max_end = max(max_end, p['t'])
        releases = [dict(p, t=max_end + 0.05, value=0) for p in state.values() if p['value']]
        export_cleaned_midi(clipped, carried + changes + releases, out_path=dst_midi)
        return max_end

    pm_src = pretty_midi.PrettyMIDI(str(src_midi))
    pm_dst = pretty_midi.PrettyMIDI(resolution=480, initial_tempo=120.0)
    for src_inst in pm_src.instruments:
        if src_inst.is_drum or not src_inst.notes:
            continue
        dst_inst = pretty_midi.Instrument(src_inst.program, is_drum=False, name=src_inst.name)
        for n in sorted(src_inst.notes, key=lambda x: (x.start, x.pitch)):
            if n.end > win_start + 1e-4 and n.start < win_end - 1e-4:
                st = max(win_start, n.start) + shift
                en = max(st + 0.04, n.end + shift)
                max_end = max(max_end, en)
                dst_inst.notes.append(pretty_midi.Note(velocity=int(n.velocity), pitch=int(n.pitch), start=st, end=en))
        prior_cc64 = [c for c in src_inst.control_changes if c.number == 64 and c.time < win_start]
        if prior_cc64 and prior_cc64[-1].value >= 64:
            dst_inst.control_changes.append(pretty_midi.ControlChange(number=64, value=int(prior_cc64[-1].value), time=0.0))
        for c in src_inst.control_changes:
            if c.number == 64 and win_start <= c.time <= win_end:
                dst_inst.control_changes.append(pretty_midi.ControlChange(number=64, value=int(c.value), time=c.time + shift))
        pm_dst.instruments.append(dst_inst)
    tail_t = max_end + 0.05
    for dst_inst in pm_dst.instruments:
        if any(c.value >= 64 for c in dst_inst.control_changes):
            dst_inst.control_changes.append(pretty_midi.ControlChange(number=64, value=0, time=tail_t))
    dst_midi.parent.mkdir(parents=True, exist_ok=True)
    pm_dst.write(str(dst_midi))
    return max_end


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('midi', type=Path)
    ap.add_argument('stem')
    ap.add_argument('status', type=Path)
    ap.add_argument('--start', type=float, default=None)
    ap.add_argument('--end', type=float, default=None)
    ap.add_argument('--engine', choices=('own',), default='own',
                    help="own: KEYTYR's native 3-stage natural hand solver")
    ap.add_argument('--hand-engine', default=None,
                    help='Optional KEYTYR_HAND_ENGINE override forwarded to run-own-pipeline.py')
    ap.add_argument('--style', default=None,
                    help='Optional KEYTYR_STYLE override forwarded to run-own-pipeline.py')
    args = ap.parse_args()

    lines: deque[str] = deque(maxlen=40)
    work_midi = args.midi
    job_started_wall = time.time()
    job_started_mono = time.monotonic()
    device = 'GPU' if detect_gpu_available() else 'CPU'
    step_total = 3
    has_slice = args.start is not None and args.end is not None and args.end > args.start
    frames = max(60, round((args.end - args.start) * 60.0)) if has_slice else estimate_midi_frames(work_midi)
    est = estimate_stage_durations(frames, device)
    current_step_idx = 1
    current_step_title = 'วางนิ้วและจัดท่ามือ'
    last_pct = 2

    try:
        if has_slice:
            write_status(
                args.status, current_step_title, 2, lines=lines,
                step_index=1, step_total=step_total, step_title=current_step_title,
                sub_detail='กำลังตัดช่วง MIDI…', elapsed_sec=0,
                eta_sec=est['total'], estimated_total_sec=est['total'],
                device=device, frames=frames, started_at=job_started_wall,
            )
            sliced = args.midi.with_name(f'{args.stem}.slice.mid')
            extract_window_midi(args.midi, sliced, float(args.start), float(args.end))
            work_midi = sliced
            frames = estimate_midi_frames(work_midi)
            est = estimate_stage_durations(frames, device)

        last_pct = 4
        write_status(
            args.status, current_step_title, last_pct, lines=lines,
            step_index=1, step_total=step_total, step_title=current_step_title,
            sub_detail='กำลังเตรียมไฟล์และโมเดล…', elapsed_sec=time.monotonic() - job_started_mono,
            eta_sec=est['total'], estimated_total_sec=est['total'],
            device=device, frames=frames, started_at=job_started_wall,
        )

        env = os.environ.copy()
        env.update({
            'SDL_VIDEODRIVER': 'dummy',
            'SDL_AUDIODRIVER': 'dummy',
            'NATURAL_HAND_PLAN_MODE': 'both',
            'OMP_NUM_THREADS': '2',
            'OPENBLAS_NUM_THREADS': '1',
        })
        if args.hand_engine:
            env['KEYTYR_HAND_ENGINE'] = str(args.hand_engine)
        if args.style:
            env['KEYTYR_STYLE'] = str(args.style)
        py_gpu = str(ROOT / '.venv-gpu/Scripts/python.exe')

        def run_step(
            step_index: int, step_title: str, cmd: list[str], kind: str,
            progress: EngineProgress | None = None, pct_start: int = 4, pct_end: int = 99,
        ) -> tuple[float, float | None, float | None]:
            nonlocal device, est, frames, current_step_idx, current_step_title, last_pct
            current_step_idx = step_index
            current_step_title = step_title
            orig_stage_t0 = time.monotonic()
            stage_t0 = orig_stage_t0
            refine_t0: float | None = None
            s1_end: float | None = None
            s2_end: float | None = None
            cur_kind = kind
            cur_step_idx = step_index
            cur_step_title = step_title
            state_lock = threading.Lock()
            stop_evt = threading.Event()
            lines.append(f'$ {" ".join(str(c) for c in cmd)}')

            def compute_and_write(now: float) -> None:
                nonlocal last_pct
                stage_elapsed = max(0.0, now - stage_t0)
                elapsed = max(0.0, now - job_started_mono)
                sub = ''
                eta: float | None = None
                pct = pct_start

                if cur_kind in ('own_gen', 'own_fused') and progress is not None:
                    if progress.t_plan is None:
                        frac_p = min(0.95, 1.0 - math.exp(-2.2 * stage_elapsed / max(1.0, est['plan'])))
                        pct = round(4 + 12 * frac_p)
                        eta = max(0.0, est['total'] - stage_elapsed)
                        sub = 'จัดท่าเริ่มต้น…'
                    else:
                        f = progress.fraction() or 0.0
                        pct = 16 + round(60 * f)
                        eta_r = progress.refine_seconds_left(now, est['refine']) or 0.0
                        eta = eta_r + est['travel'] + est['contacts']
                        sub = progress.sub_detail()
                elif cur_kind == 'travel':
                    frac_t = min(0.95, 1.0 - math.exp(-2.2 * stage_elapsed / max(1.0, est['travel'])))
                    pct = round(76 + 8 * frac_t)
                    eta = max(0.0, est['travel'] + est['contacts'] - stage_elapsed)
                    sub = 'ปรับจังหวะการเคลื่อนแขนและนิ้ว…'
                elif cur_kind == 'contacts':
                    frac_c = min(0.95, 1.0 - math.exp(-2.2 * stage_elapsed / max(1.0, est['contacts'])))
                    pct = round(84 + 15 * frac_c)
                    eta = max(0.0, est['contacts'] - stage_elapsed)
                    sub = 'จัดจุดสัมผัสคีย์ให้ตรงจังหวะ…'
                else:
                    span = max(1, pct_end - pct_start)
                    frac = min(0.95, 1.0 - math.exp(-1.5 * stage_elapsed / 12.0))
                    pct = round(pct_start + span * frac)
                    sub = 'กำลังประมวลผล…'

                last_pct = max(last_pct, min(99, pct))
                write_status(
                    args.status, cur_step_title, last_pct, lines=lines,
                    step_index=cur_step_idx, step_total=step_total, step_title=cur_step_title,
                    sub_detail=sub, elapsed_sec=elapsed, eta_sec=eta,
                    estimated_total_sec=est['total'], device=device,
                    frames=frames, started_at=job_started_wall,
                )

            def heartbeat() -> None:
                while not stop_evt.wait(1.5):
                    with state_lock:
                        compute_and_write(time.monotonic())

            with state_lock:
                compute_and_write(stage_t0)

            hb = threading.Thread(target=heartbeat, daemon=True)
            hb.start()
            proc = subprocess.Popen(
                [str(c) for c in cmd],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding='utf-8',
                errors='replace',
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            assert proc.stdout is not None
            try:
                for raw in proc.stdout:
                    line = raw.rstrip()
                    if line:
                        now = time.monotonic()
                        with state_lock:
                            lines.append(line)
                            if kind == 'own_fused':
                                if '[PIPELINE_STAGE 2]' in line:
                                    s1_end = now
                                    stage_t0 = now
                                    cur_kind = 'travel'
                                    cur_step_idx = current_step_idx = 2
                                    cur_step_title = current_step_title = 'เกลาจังหวะเคลื่อนมือให้นุ่ม'
                                elif '[PIPELINE_STAGE 3]' in line:
                                    if s1_end is None:
                                        s1_end = now
                                    s2_end = now
                                    stage_t0 = now
                                    cur_kind = 'contacts'
                                    cur_step_idx = current_step_idx = 3
                                    cur_step_title = current_step_title = 'ปรับปลายนิ้วให้แตะคีย์ตรงจังหวะ'
                            if progress is not None:
                                prev_tplan = progress.t_plan
                                prev_dev = progress.device
                                progress.feed(line, now)
                                if prev_tplan is None and progress.t_plan is not None:
                                    refine_t0 = progress.t_plan
                                if progress.total and progress.total != frames:
                                    frames = progress.total
                                    est = estimate_stage_durations(frames, device)
                                if progress.device and progress.device != device:
                                    device = progress.device
                                    est = estimate_stage_durations(frames, device)
                                elif prev_dev != progress.device and progress.device:
                                    device = progress.device
                            compute_and_write(now)
                rc = proc.wait()
            finally:
                stop_evt.set()
                hb.join(timeout=2.0)

            stage_end = time.monotonic()
            if rc != 0:
                detail = next(
                    (ln.strip() for ln in reversed(lines) if ln.strip() and not ln.lstrip().startswith('$ ')),
                    '',
                )
                msg = f'{cur_step_title} failed (exit {rc}): {detail[:160]}' if detail else f'{cur_step_title} failed with exit code {rc}'
                raise RuntimeError(msg)
            stage_dur = max(0.05, stage_end - orig_stage_t0)
            if kind == 'own_fused':
                return (
                    stage_dur,
                    None if refine_t0 is None else max(0.05, refine_t0 - orig_stage_t0),
                    None if (refine_t0 is None or s1_end is None) else max(0.05, s1_end - refine_t0),
                    None if (s1_end is None or s2_end is None) else max(0.05, s2_end - s1_end),
                    None if s2_end is None else max(0.05, stage_end - s2_end),
                )
            if refine_t0 is not None:
                plan_dur = max(0.05, refine_t0 - orig_stage_t0)
                refine_dur = max(0.05, stage_end - refine_t0)
                return stage_dur, plan_dur, refine_dur
            return stage_dur, None, None

        final = f'{args.stem}-own-weighted'
        env['OWN_EVAL'] = '0'                     # the full check runs on the final take, not on every stage
        chunk_n = _parse_chunk_env(env.get('REFINE_CHUNK'))
        pipe_cmd = [
            py_gpu, str(ROOT / 'tasks/run-own-pipeline.py'), str(work_midi), final, '--rig', 'v8',
        ]
        if args.hand_engine:
            pipe_cmd += ['--engine', str(args.hand_engine)]
        if args.style:
            pipe_cmd += ['--style', str(args.style)]
        _, plan_dur, refine_dur, travel_dur, contacts_dur = run_step(1, 'วางนิ้วและจัดท่ามือ', pipe_cmd, kind='own_fused', progress=EngineProgress(chunk_n))
        k = max(0.3, frames / 1000.0)
        measured = {}
        if travel_dur is not None:
            measured['travel'] = max(0.1, travel_dur - STAGE_OVERHEAD['travel']) / k
        if contacts_dur is not None:
            measured['contacts'] = max(0.1, contacts_dur - STAGE_OVERHEAD['contacts']) / k
        if plan_dur is not None:
            measured['plan'] = max(0.1, plan_dur - STAGE_OVERHEAD['plan']) / k
        if refine_dur is not None:
            measured['refine'] = max(0.1, refine_dur - STAGE_OVERHEAD['refine']) / k
        update_timing_profile(device, frames, measured)
        total_elapsed = time.monotonic() - job_started_mono
        write_status(
            args.status, 'สร้างท่ามือเสร็จแล้ว', 100, done=True, fixture=final, lines=lines,
            step_index=3, step_total=3, step_title='สร้างท่ามือเสร็จแล้ว',
            sub_detail='', elapsed_sec=total_elapsed, eta_sec=0,
            estimated_total_sec=est['total'], device=device,
            frames=frames, started_at=job_started_wall,
        )
    except Exception as exc:
        write_status(
            args.status, 'เกิดข้อผิดพลาดระหว่างสร้างท่ามือ 3D', last_pct, done=True, error=str(exc), lines=lines,
            step_index=current_step_idx, step_total=step_total, step_title=current_step_title,
            elapsed_sec=time.monotonic() - job_started_mono, eta_sec=None,
            estimated_total_sec=est['total'], device=device,
            frames=frames, started_at=job_started_wall,
        )
        sys.exit(1)


def _self_check() -> None:
    p = EngineProgress(900)
    assert p.fraction() is None
    p.feed('  refine plan: 1800 frames, 700 iterations', 0.0)
    assert p.windows == [(0, 900), (780, 1800)] and p.total_win_frames == 1920
    p.feed('  refine  30 loss 12.0', 20.0)
    assert p.t_warm is None and abs(p.refine_seconds_left(20.0, 100.0) - 100.0 * (1 - p.fraction())) < 1e-6
    p.feed('  refine  50 loss 10.0', 22.0)
    assert p.t_warm == 22.0
    p.feed('  refine  300 loss 8.0', 60.0)
    expected_f = (900 * 300 / 700) / 1920
    assert abs(p.fraction() - expected_f) < 1e-9
    assert p.sub_detail() == 'ช่วงที่ 1/2 · รอบ 300/700'
    assert abs(p.refine_seconds_left(65.0, 100.0) - (p.refine_seconds_left(60.0, 100.0) - 5)) < 1e-6
    assert p.refine_seconds_left(999.0, 100.0) == 0
    p.feed('  window 0-900 done (140 s)', 140.0)
    assert abs(p.fraction() - 900 / 1920) < 1e-9
    p_single = EngineProgress(1350)
    p_single.feed('  refine plan: 600 frames, 700 iterations', 0.0)
    p_single.feed('  refine  100 loss 5.0', 10.0)
    assert p_single.sub_detail() == 'รอบ 100/700'
    p_single.feed('  window 0-600 done (140 s)', 140.0)
    assert p_single.sub_detail() == 'รอบ 700/700'
    d = estimate_stage_durations(3000, 'GPU')
    assert abs((d['plan'] + d['refine'] + d['travel'] + d['contacts']) - d['total']) < 1e-9
    # The sub-minute target applies to the bundled rates. A real machine may
    # have learned slower rates, especially after a densely layered score.
    assert estimate_stage_durations(600, 'GPU')['total'] < d['total']
    assert estimate_stage_durations(600, 'GPU', profile=DEFAULT_TIMING['GPU'])['total'] < 60.0
    assert _parse_chunk_env('auto') == 5400 and _parse_chunk_env('') == 5400 and _parse_chunk_env('2400') == 2400 and _parse_chunk_env('bad') == 5400
    assert time_left_text(30) == 'เหลือไม่ถึง 1 นาที' and time_left_text(600) == 'เหลือประมาณ 10 นาที'


if os.environ.get('KEYTYR_SELF_CHECK'):
    _self_check(); print('progress self-check ok'); sys.exit(0)

if __name__ == '__main__':
    main()
