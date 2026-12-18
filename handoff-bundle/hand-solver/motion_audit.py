"""Shared measurement, runtime-identity, and invariance helpers for KEYTYR solver audits.

Separates measurement correctness from motion-engine tuning:
  - extract_ulnar_metrics(): real wrist_dev ulnar max & excess from dofNames + dofs (never silent 0).
  - capture_runtime_profile(): verifies commit, resolved motion_profile flags, and motion metadata.
  - check_note_and_assignment_invariance(): verifies MIDI notes, soundEnd, pedals, and fingering stay identical.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

import forearm_pass
import motion_profile

ROOT = Path(__file__).resolve().parents[2]


def git_head_info(repo: Path = ROOT) -> dict:
    """Return {'commit': short_sha, 'branch': branch, 'dirty': bool} or explicit missing status."""
    try:
        sha = subprocess.check_output(['git', 'rev-parse', '--short', 'HEAD'], cwd=str(repo), text=True).strip()
        br = subprocess.check_output(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], cwd=str(repo), text=True).strip()
        st = subprocess.check_output(['git', 'status', '--porcelain'], cwd=str(repo), text=True).strip()
        return {'commit': sha, 'branch': br, 'dirty': bool(st)}
    except Exception as exc:
        return {'commit': None, 'branch': None, 'dirty': None, 'status': 'missing', 'reason': str(exc)}


def extract_ulnar_metrics(motion: dict, *, cap_deg: float | None = None) -> dict:
    """Compute true wrist ulnar deviation (deg) from metadata.dofNames and hands[side].dofs.

    Sign matches forearm_pass.ulnar_dev_bounds(): ulnar is +wrist_dev for R, -wrist_dev for L.
    Never silently returns 0.0 when fields are missing; reports {'status': 'missing', 'reason': ...}.
    """
    meta = motion.get('metadata') if isinstance(motion, dict) else None
    if not isinstance(meta, dict):
        return {'status': 'missing', 'reason': 'metadata missing'}
    dof_names = meta.get('dofNames')
    if not isinstance(dof_names, list) or 'wrist_dev' not in dof_names:
        return {'status': 'missing', 'reason': 'metadata.dofNames missing wrist_dev'}
    dev_idx = dof_names.index('wrist_dev')
    hands = motion.get('hands')
    if not isinstance(hands, dict):
        return {'status': 'missing', 'reason': 'hands dict missing'}

    if cap_deg is None:
        eng = str(meta.get('handEngine') or motion_profile.ENGINE).lower()
        cap_deg = forearm_pass.ULNAR_DEV_CLASSIC_DEG if eng in ('classic', 'lookahead') else forearm_pass.ULNAR_DEV_V2_DEG
    cap_deg = float(cap_deg)

    t0 = float(motion.get('t0', 0.0))
    step = float(motion.get('step', 1.0 / 60.0))
    out = {'status': 'ok', 'capDeg': cap_deg, 'sides': {}}
    max_all = None
    exc_all = None
    for side in ('L', 'R'):
        hd = hands.get(side)
        if not isinstance(hd, dict) or 'dofs' not in hd or not hd['dofs']:
            out['sides'][side] = {'status': 'missing', 'reason': f'hands[{side}].dofs missing or empty'}
            out['status'] = 'partial'
            continue
        arr = np.asarray(hd['dofs'], dtype=float)
        if arr.ndim != 2 or arr.shape[1] <= dev_idx:
            out['sides'][side] = {'status': 'missing', 'reason': f'hands[{side}].dofs shape {arr.shape} lacks col {dev_idx}'}
            out['status'] = 'partial'
            continue
        dev_deg = np.rad2deg(arr[:, dev_idx])
        ulnar = dev_deg if side == 'R' else -dev_deg
        imax = int(np.argmax(ulnar))
        umax = float(ulnar[imax])
        rmax = float((-ulnar).max())
        exc = max(0.0, umax - cap_deg)
        out['sides'][side] = {
            'status': 'ok',
            'ulnarMaxDeg': round(umax, 3),
            'ulnarExcessDeg': round(exc, 3),
            'radialMaxDeg': round(rmax, 3),
            'peakFrame': imax,
            'peakTime': round(t0 + imax * step, 4),
            'framesOverCap': int((ulnar > cap_deg + 1e-6).sum()),
        }
        max_all = umax if max_all is None else max(max_all, umax)
        exc_all = exc if exc_all is None else max(exc_all, exc)
    if max_all is None:
        return {'status': 'missing', 'reason': 'no valid hand dofs found', 'sides': out['sides']}
    out['ulnarMaxDeg'] = round(max_all, 3)
    out['ulnarExcessDeg'] = round(exc_all, 3)
    return out


def capture_runtime_profile(motion: dict | None = None, *, expected_engine: str | None = None, expected_style: str | None = None) -> dict:
    """Snapshot resolved process profile, git HEAD, and assert against expected engine/style and motion metadata."""
    prof = motion_profile.as_dict()
    if expected_engine is not None and prof['ENGINE'] != expected_engine:
        raise AssertionError(f"Expected motion_profile.ENGINE={expected_engine!r}, got {prof['ENGINE']!r}")
    if expected_style is not None and prof['PERFORMANCE_STYLE'] != expected_style:
        raise AssertionError(f"Expected PERFORMANCE_STYLE={expected_style!r}, got {prof['PERFORMANCE_STYLE']!r}")
    meta_summary = None
    if motion is not None:
        meta = motion.get('metadata') or {}
        m_eng = meta.get('handEngine')
        m_sty = meta.get('performanceStyle')
        if expected_engine is not None and m_eng != expected_engine:
            raise AssertionError(f"Expected motion metadata.handEngine={expected_engine!r}, got {m_eng!r}")
        if expected_style is not None and m_sty is not None and m_sty != expected_style:
            raise AssertionError(f"Expected motion metadata.performanceStyle={expected_style!r}, got {m_sty!r}")
        meta_summary = {
            'handEngine': m_eng,
            'performanceStyle': m_sty,
            'gitCommit': meta.get('gitCommit'),
        }
    return {
        'git': git_head_info(),
        'engine': prof['ENGINE'],
        'style': prof['PERFORMANCE_STYLE'],
        'playV2': bool(prof.get('PLAY_V2')),
        'playV3': bool(prof.get('PLAY_V3')),
        'playV4': bool(prof.get('PLAY_V4')),
        'playV41': bool(prof.get('PLAY_V41', False)),
        'expTokens': list(prof.get('EXP_TOKENS', ())),
        'profile': prof,
        'motionMetadata': meta_summary,
    }


def check_note_and_assignment_invariance(m_ref: dict, m_cand: dict, *, tol_s: float = 1e-5) -> dict:
    """Verify MIDI notes, soundEnd, pedals, and hand/finger assignments match identically between two takes."""
    diffs = []
    n_ref = m_ref.get('notes', [])
    n_cand = m_cand.get('notes', [])
    if len(n_ref) != len(n_cand):
        diffs.append(f'noteCount {len(n_ref)} != {len(n_cand)}')
    else:
        for a, b in zip(n_ref, n_cand):
            if a.get('id') != b.get('id') or a.get('pitch') != b.get('pitch'):
                diffs.append(f"note mismatch {a.get('id')}/{a.get('pitch')} vs {b.get('id')}/{b.get('pitch')}")
                break
            if abs(float(a['on']) - float(b['on'])) > tol_s or abs(float(a['off']) - float(b['off'])) > tol_s:
                diffs.append(f"note timing mismatch on {a.get('id')}: ({a['on']},{a['off']}) vs ({b['on']},{b['off']})")
                break
            if abs(float(a.get('velocity', 0.0)) - float(b.get('velocity', 0.0))) > 1e-4:
                diffs.append(f"note velocity mismatch on {a.get('id')}")
                break

    se_ref = m_ref.get('soundEnd') or {}
    se_cand = m_cand.get('soundEnd') or {}
    if set(se_ref.keys()) != set(se_cand.keys()):
        diffs.append(f'soundEnd keys differ ({len(se_ref)} vs {len(se_cand)})')
    else:
        for k in se_ref:
            if abs(float(se_ref[k]) - float(se_cand[k])) > tol_s:
                diffs.append(f'soundEnd[{k}] {se_ref[k]} != {se_cand[k]}')
                break

    a_ref = m_ref.get('assignments') or {}
    a_cand = m_cand.get('assignments') or {}
    if set(a_ref.keys()) != set(a_cand.keys()):
        diffs.append(f'assignments keys differ ({len(a_ref)} vs {len(a_cand)})')
    else:
        for k in a_ref:
            ra, rb = a_ref[k], a_cand[k]
            if ra.get('hand') != rb.get('hand') or ra.get('finger') != rb.get('finger'):
                diffs.append(f"assignment[{k}] ({ra.get('hand')},{ra.get('finger')}) != ({rb.get('hand')},{rb.get('finger')})")
                break

    p_ref = m_ref.get('pedals') or []
    p_cand = m_cand.get('pedals') or []
    if len(p_ref) != len(p_cand):
        diffs.append(f'pedalCount {len(p_ref)} != {len(p_cand)}')
    else:
        for pa, pb in zip(p_ref, p_cand):
            if pa.get('controller') != pb.get('controller') or pa.get('value') != pb.get('value') or abs(float(pa.get('t', 0)) - float(pb.get('t', 0))) > tol_s:
                diffs.append(f'pedal mismatch {pa} vs {pb}')
                break

    return {
        'ok': len(diffs) == 0,
        'noteCount': len(n_cand),
        'pedalCount': len(p_cand),
        'diffs': diffs,
    }
