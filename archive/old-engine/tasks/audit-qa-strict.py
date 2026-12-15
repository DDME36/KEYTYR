"""Strict, zero-mercy QA audit for baked hand motion (.motion.json).

Directly catches all 4 severe visual/physical defects without masking them behind averages or P95:
  1. DOUBLE_KEY: same-finger key overlaps and same-finger no-lift drags across distinct keys
  2. TELEPORT_WARP: 1-frame wrist / fingertip / joint jumps + same-finger rapid warps
  3. PENETRATION: L-vs-R collision episodes, finger-vs-finger overlap, wrist crossover, optional 120Hz mesh
  4. WEIRD_FINGERING: non-thumb crossing, extreme inter-finger stretch, awkward thumb-over leaps, idiom/posture
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import sys

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
SOLVER = ROOT / 'handoff-bundle/hand-solver'
OUT_DIR = SOLVER / 'runs-generator/out-hthesia'
sys.path.insert(0, str(SOLVER))

from metrics import mesh_check  # noqa: E402
from prepare_baked import BakedSchedule, HandSolver, Keyboard, load_hands, load_overlay  # noqa: E402
import gpu_refine  # noqa: E402


def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tfa = _load_mod('tfa', ROOT / 'tasks/trial-finger-anatomy.py')
br = _load_mod('br', ROOT / 'tasks/benchmark-realism.py')

# Maximum comfortable semitone span between simultaneous/held finger pairs on one hand
ADJ_MAX_ST = {
    (1, 2): 10, (2, 3): 6, (3, 4): 5, (4, 5): 6,
    (1, 3): 12, (2, 4): 8, (3, 5): 8, (1, 4): 14, (2, 5): 11, (1, 5): 15,
}


def resolve_path(arg: str) -> Path:
    p = Path(arg)
    if p.exists():
        return p
    p2 = OUT_DIR / (arg if arg.endswith('.motion.json') else f'{arg}.motion.json')
    if p2.exists():
        return p2
    raise FileNotFoundError(f'Motion file not found: {arg}')


def audit_take(path: Path, run_mesh: bool = False, window: tuple[float, float] | None = None) -> dict:
    raw = path.read_bytes()
    m = json.loads(raw)
    if window:
        m = tfa.window(m, *window)
    rig_rev = m.get('metadata', {}).get('rigRevision', 'blender-hands-v8')
    rig_ver = rig_rev.rsplit('-', 1)[1] if '-' in rig_rev else 'v8'
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, rig_ver)
    ov = load_overlay(hands)
    sch = BakedSchedule(m)
    hs = {s: HandSolver(hands[s], kb, sch, ov) for s in ('L', 'R')}
    poses = {s: np.array(m['hands'][s]['dofs'], float) for s in ('L', 'R')}
    dev = 'cuda' if torch.cuda.is_available() else 'cpu'
    dt = float(m['step'])
    t0 = float(m['t0'])
    nf = int(m['frameCount'])
    times = t0 + dt * np.arange(nf)

    def rest_top_y(pitch: int) -> float:
        ki = kb.index(pitch)
        _, o = kb.frame(ki, 0.0)
        return float(o[1] + kb.region_lo[ki, 1])

    sf_overlap = []
    sf_no_lift = []
    sf_warp = []
    weird_cross = []
    weird_stretch = []
    awkward_thumb_over = []
    cs_all = sorted(m['contacts'], key=lambda x: (x['phases']['hold'][0], int(x['keyId'][3:])))

    for s in ('L', 'R'):
        sgn = -1 if s == 'L' else 1
        cs = [c for c in cs_all if c['hand'] == s]
        by_f = {f: [] for f in range(1, 6)}
        for c in cs:
            by_f[c['finger']].append(c)
        for f, fl in by_f.items():
            for a, b in zip(fl, fl[1:]):
                ka, kb_id = int(a['keyId'][3:]), int(b['keyId'][3:])
                if ka == kb_id:
                    continue
                ah0, ah1 = a['phases']['hold']
                bh0, bh1 = b['phases']['hold']
                if ah1 > bh0 + 1e-4:
                    sf_overlap.append({
                        'hand': s, 'finger': f, 'keyA': ka, 'keyB': kb_id,
                        't': round(bh0, 3), 'overlapMs': round((ah1 - bh0) * 1000.0, 1),
                    })
                    continue
                gap = bh0 - ah1
                dk = abs(kb_id - ka)
                if (gap < 0.04 and dk >= 2) or (gap < 0.08 and dk >= 5):
                    sf_warp.append({
                        'hand': s, 'finger': f, 'keyA': ka, 'keyB': kb_id,
                        't': round(bh0, 3), 'gapMs': round(gap * 1000.0, 1), 'semitones': dk,
                    })
                if gap < 0.40:
                    i0 = max(0, int(round((ah1 - t0) / dt)))
                    i1 = min(nf - 1, int(round((bh0 - t0) / dt)))
                    if i1 >= i0:
                        ref_y = max(rest_top_y(ka), rest_top_y(kb_id))
                        max_clear = -1e9
                        for fi in range(i0, i1 + 1):
                            fk = hands[s].fk(poses[s][fi])
                            tip_y = (fk['p'][f - 1, 2] + hs[s].tips[f - 1] @ fk['R'][f - 1, 2].T)[:, 1].min()
                            max_clear = max(max_clear, float(tip_y - ref_y) * 1000.0)
                        if max_clear < 1.5:
                            sf_no_lift.append({
                                'hand': s, 'finger': f, 'keyA': ka, 'keyB': kb_id,
                                't': round(bh0, 3), 'gapMs': round(gap * 1000.0, 1),
                                'maxClearMm': round(max_clear, 2),
                            })
        for i in range(len(cs)):
            a = cs[i]
            ah0, ah1 = a['phases']['hold']
            ka, fa = int(a['keyId'][3:]), a['finger']
            for j in range(i + 1, len(cs)):
                b = cs[j]
                bh0, _ = b['phases']['hold']
                if bh0 > ah1 - 0.005:
                    break
                kb_id, fb = int(b['keyId'][3:]), b['finger']
                if fa == fb or ka == kb_id:
                    continue
                if (fa < fb) != (sgn * ka < sgn * kb_id) and 1 not in (fa, fb):
                    weird_cross.append({'hand': s, 't': round(bh0, 3), 'pair': f'{fa}@{ka},{fb}@{kb_id}'})
                lo_f, hi_f = (fa, fb) if fa < fb else (fb, fa)
                st = abs(kb_id - ka)
                if st > ADJ_MAX_ST[(lo_f, hi_f)]:
                    weird_stretch.append({'hand': s, 't': round(bh0, 3), 'pair': f'{fa}@{ka}-{fb}@{kb_id}', 'semitones': st})
        for a, b in zip(cs, cs[1:]):
            ka, kb_id = int(a['keyId'][3:]), int(b['keyId'][3:])
            fa, fb = a['finger'], b['finger']
            gap = b['phases']['hold'][0] - a['phases']['hold'][1]
            rev_dir = (-sgn) * (kb_id - ka)
            if fa == 1 and fb >= 3 and rev_dir >= 4 and -0.05 <= gap <= 0.20:
                awkward_thumb_over.append({
                    'hand': s, 't': round(b['phases']['hold'][0], 3),
                    'move': f'{fa}@{ka}->{fb}@{kb_id}', 'gapMs': round(gap * 1000.0, 1),
                })

    w_jump_mm, w_jump_t, w_jump_s = 0.0, 0.0, ''
    tip_jump_mm, tip_jump_t, tip_jump_info = 0.0, 0.0, ''
    joint_jump_deg, joint_jump_t, joint_jump_s = 0.0, 0.0, ''
    sph_chunks = {'L': [], 'R': []}
    kin_stats = {}
    tilt_stats = {}

    for s in ('L', 'R'):
        X = poses[s]
        dw = np.linalg.norm(np.diff(X[:, :3], axis=0), axis=1) * 1000.0
        wi = int(dw.argmax())
        if float(dw[wi]) > w_jump_mm:
            w_jump_mm, w_jump_t, w_jump_s = float(dw[wi]), float(times[wi + 1]), s
        dj = np.rad2deg(np.abs(np.diff(X[:, 3:], axis=0)).max(axis=1))
        ji = int(dj.argmax())
        if float(dj[ji]) > joint_jump_deg:
            joint_jump_deg, joint_jump_t, joint_jump_s = float(dj[ji]), float(times[ji + 1]), s

        th = gpu_refine.TorchHand(hs[s], dev)
        tips_all = []
        fa_chunks, hd_chunks = [], []
        sgn = -1.0 if s == 'L' else 1.0
        dx12_chunks = []
        with torch.no_grad():
            for i in range(0, nf, 1000):
                Xt = torch.tensor(X[i:i + 1000], dtype=torch.float32, device=dev)
                sph, tips, _ = th.geometry(Xt)
                _, pf_c, _, pw_c, _, J_c = th.fk(Xt)
                v_fa = pw_c - pf_c
                v_hd = J_c[:, 2, 2] - pw_c
                fa_chunks.append(torch.rad2deg(torch.atan2(v_fa[:, 0], (-v_fa[:, 2]).clamp_min(1e-4))).cpu().numpy())
                hd_chunks.append(torch.rad2deg(torch.atan2(v_hd[:, 0], (-v_hd[:, 2]).clamp_min(1e-4))).cpu().numpy())
                sph_chunks[s].append(sph)
                tips_all.append(tips.mean(dim=2).cpu().numpy())
                dx12_chunks.append((sgn * (tips[:, 1].mean(1)[:, 0] - tips[:, 0].mean(1)[:, 0]).cpu().numpy()) * 1000.0)
        fa_deg = np.concatenate(fa_chunks)
        hd_deg = np.concatenate(hd_chunks)
        wx_mm = X[:, 0] * 1000.0
        corr_fa = float(np.corrcoef(wx_mm, fa_deg)[0, 1]) if np.std(wx_mm) > 1.0 and np.std(fa_deg) > 0.1 else 0.0
        corr_hd = float(np.corrcoef(wx_mm, hd_deg)[0, 1]) if np.std(wx_mm) > 1.0 and np.std(hd_deg) > 0.1 else 0.0
        if s == 'R':
            m_side = wx_mm < -30.0
            wrong_fa_pct = float(100.0 * (fa_deg[m_side] > 2.0).mean()) if m_side.any() else 0.0
            wrong_hd_pct = float(100.0 * (hd_deg[m_side] > 8.0).mean()) if m_side.any() else 0.0
        else:
            m_side = wx_mm > 30.0
            wrong_fa_pct = float(100.0 * (fa_deg[m_side] < -2.0).mean()) if m_side.any() else 0.0
            wrong_hd_pct = float(100.0 * (hd_deg[m_side] < -8.0).mean()) if m_side.any() else 0.0
        tilt_stats[s] = {
            'corrFa': round(corr_fa, 2),
            'corrHd': round(corr_hd, 2),
            'wrongFaPct': round(wrong_fa_pct, 1),
            'wrongHdPct': round(wrong_hd_pct, 1),
            'oppSideFrames': int(m_side.sum()),
        }
        tips_np = np.concatenate(tips_all, axis=0)
        dtip = np.linalg.norm(np.diff(tips_np, axis=0), axis=2) * 1000.0
        ti, fi = np.unravel_index(dtip.argmax(), dtip.shape)
        if float(dtip[ti, fi]) > tip_jump_mm:
            tip_jump_mm = float(dtip[ti, fi])
            tip_jump_t = float(times[ti + 1])
            tip_jump_info = f'{s}{fi + 1}'

        dx12 = np.concatenate(dx12_chunks)
        cross = np.zeros(nf, bool)
        t_evs = sch.finger[s][1]
        o_evs = [eb for fb in (2, 3, 4) for eb in sch.finger[s][fb]]
        for ea in t_evs:
            for eb in o_evs:
                dk = sgn * (ea['key'] - eb['key'])
                if not (0 < dk <= 5):
                    continue
                if -0.05 <= eb['touch'] - ea['end'] <= 0.14:
                    tm = 0.5 * (ea['end'] + eb['touch'])
                    cross[(times >= tm - 0.12) & (times <= tm + 0.10)] = True
                elif -0.05 <= ea['touch'] - eb['end'] <= 0.14:
                    tm = 0.5 * (eb['end'] + ea['touch'])
                    cross[(times >= tm - 0.12) & (times <= tm + 0.10)] = True
        nc = ~cross
        mcp = np.rad2deg(X[:, [16, 19, 22, 25]])
        pip = np.rad2deg(X[:, [17, 20, 23, 26]])
        abd24 = np.abs(np.rad2deg(X[:, 9:12])).max(1)
        kin_stats[s] = {
            'mcpMaxDeg': float(mcp.max()),
            'abdGt15Pct': float(100.0 * (abd24 > 15.0).mean()),
            'tuckPct': float(100.0 * (dx12[nc] < 10.0).mean()) if nc.any() else 0.0,
            'pokerPct': float(100.0 * (((mcp > 30.0) & (pip < 5.0)).any(1)).mean()),
        }

    rL = torch.tensor(hs['L'].sph_r, dtype=torch.float32, device=dev)
    rR = torch.tensor(hs['R'].sph_r, dtype=torch.float32, device=dev)
    rsum = rL[:, None] + rR[None, :]
    lr_mm, lr_t = 0.0, 0.0
    lr_hits = []
    with torch.no_grad():
        for ci, (sL, sR) in enumerate(zip(sph_chunks['L'], sph_chunks['R'])):
            d = torch.cdist(sL, sR) - rsum[None]
            pen = (-d).amax(dim=(1, 2)).cpu().numpy() * 1000.0
            for k, v in enumerate(pen):
                tf = float(times[ci * 1000 + k])
                if float(v) > lr_mm:
                    lr_mm, lr_t = float(v), tf
                if v > 2.0:
                    lr_hits.append((tf, float(v)))
    lr_episodes = []
    for tf, v in lr_hits:
        if not lr_episodes or tf - lr_episodes[-1]['end'] > 0.5:
            lr_episodes.append({'start': round(tf, 2), 'end': round(tf, 2), 'peakMm': round(v, 2), 'atT': round(tf, 2)})
        else:
            lr_episodes[-1]['end'] = round(tf, 2)
            if v > lr_episodes[-1]['peakMm']:
                lr_episodes[-1]['peakMm'] = round(v, 2)
                lr_episodes[-1]['atT'] = round(tf, 2)

    wx_diff = poses['L'][:, 0] - poses['R'][:, 0]
    wcross_pct = float(100.0 * (wx_diff > 0.0).mean())
    wcross_max_mm = float(max(0.0, wx_diff.max()) * 1000.0)

    an = tfa.audit(m, poses, hs, sch, kb, run_mesh=False)
    ff_mm = float(an['fingerProxyOverlapMm'])
    idiom = br.idiom_audit(m)

    mesh_summary = None
    if run_mesh:
        mw = json.loads(raw)
        if window:
            mw = tfa.window(mw, *window)
        mp = {s: np.array(h['dofs'], float) for s, h in mw['hands'].items()}
        mesh_res = mesh_check(dict(mw, _dofs=mp), dict(schedule=BakedSchedule(mw), kb=kb, hands=hands), None, 1 / 120)
        mesh_summary = {
            'ext': mesh_res['collision'],
            'own': mesh_res['contactCompression'],
            'case': mesh_res['case'],
            'samples': mesh_res['samples'],
        }

    flags = []
    if sf_overlap:
        flags.append('FAIL:sfOverlap')
    if weird_cross:
        flags.append('FAIL:nonThumbCross')
    if wcross_pct > 0.0:
        flags.append('FAIL:wristCross')
    if sf_no_lift:
        flags.append('WARN:noLiftDrag')
    if sf_warp:
        flags.append('WARN:sfWarp')
    if weird_stretch:
        flags.append('WARN:extremeStretch')
    if awkward_thumb_over:
        flags.append('WARN:thumbOverLeap')
    if w_jump_mm > 25.0:
        flags.append('WARN:wristJump')
    if tip_jump_mm > 35.0:
        flags.append('WARN:tipJump')
    if joint_jump_deg > 16.0:
        flags.append('WARN:jointJump')
    if lr_mm > 1.0:
        flags.append('FAIL:LRColl' if lr_mm > 3.0 else 'WARN:LRColl')
    if ff_mm > 0.5:
        flags.append('WARN:ffOverlap')
    if tilt_stats['R']['wrongFaPct'] > 10.0 or tilt_stats['L']['wrongFaPct'] > 10.0:
        flags.append('WARN:forearmTilt')
    if not flags:
        flags = ['PASS']

    inspect_ts = []
    cand_ts = []
    for x in sf_overlap[:2] + sf_no_lift[:2] + sf_warp[:2] + awkward_thumb_over[:2]:
        cand_ts.append((10.0, x['t'], 'contact_defect'))
    for e in lr_episodes[:2]:
        cand_ts.append((e['peakMm'], e['atT'], f"LR={e['peakMm']:.1f}mm"))
    if tip_jump_mm > 20.0:
        cand_ts.append((tip_jump_mm * 0.2, round(tip_jump_t, 2), f'tipJmp={tip_jump_mm:.1f}mm'))
    if w_jump_mm > 15.0:
        cand_ts.append((w_jump_mm * 0.3, round(w_jump_t, 2), f'wJmp={w_jump_mm:.1f}mm'))
    if mesh_summary and mesh_summary['own']['depthMm'] > 2.0:
        cand_ts.append((mesh_summary['own']['depthMm'] * 2.0, round(mesh_summary['own']['t'], 2), f"own={mesh_summary['own']['depthMm']:.2f}mm"))
    if mesh_summary and mesh_summary['ext']['depthMm'] > 2.5:
        cand_ts.append((mesh_summary['ext']['depthMm'] * 2.0, round(mesh_summary['ext']['t'], 2), f"ext={mesh_summary['ext']['depthMm']:.2f}mm"))
    cand_ts.sort(key=lambda x: x[0], reverse=True)
    for _, ts_val, why in cand_ts:
        if all(abs(ts_val - prev['t']) >= 0.4 for prev in inspect_ts):
            inspect_ts.append({'t': round(ts_val, 2), 'reason': why})
        if len(inspect_ts) >= 3:
            break

    return {
        'name': path.stem.replace('.motion', ''),
        'windowSeconds': [round(t0, 3), round(float(times[-1]), 3)],
        'sameFingerOverlap': len(sf_overlap),
        'sameFingerOverlapSamples': sf_overlap[:5],
        'sameFingerNoLiftDrag': len(sf_no_lift),
        'sameFingerNoLiftDragSamples': sf_no_lift[:5],
        'sameFingerRapidWarp': len(sf_warp),
        'sameFingerRapidWarpSamples': sf_warp[:5],
        'wristJumpMaxMm': round(w_jump_mm, 2),
        'wristJumpAt': f'{w_jump_s}@{w_jump_t:.2f}s',
        'tipJumpMaxMm': round(tip_jump_mm, 2),
        'tipJumpAt': f'{tip_jump_info}@{tip_jump_t:.2f}s',
        'jointJumpMaxDeg': round(joint_jump_deg, 2),
        'jointJumpAt': f'{joint_jump_s}@{joint_jump_t:.2f}s',
        'lrMm': round(lr_mm, 2),
        'lrAtT': round(lr_t, 2),
        'lrEpisodesGt2Mm': len(lr_episodes),
        'lrEpisodes': lr_episodes[:8],
        'ffMm': round(ff_mm, 2),
        'wCrossPct': round(wcross_pct, 1),
        'wCrossMaxMm': round(wcross_max_mm, 1),
        'nonThumbCross': len(weird_cross),
        'nonThumbCrossSamples': weird_cross[:5],
        'extremeFingerStretch': len(weird_stretch),
        'extremeFingerStretchSamples': weird_stretch[:5],
        'awkwardThumbOverLeap': len(awkward_thumb_over),
        'awkwardThumbOverLeapSamples': awkward_thumb_over[:5],
        'idiomIssues': idiom['totalIssues'],
        'idiomDetail': idiom,
        'mcpMaxDeg': round(max(kin_stats['L']['mcpMaxDeg'], kin_stats['R']['mcpMaxDeg']), 1),
        'abdGt15Pct': round(0.5 * (kin_stats['L']['abdGt15Pct'] + kin_stats['R']['abdGt15Pct']), 2),
        'thumbTuckPct': round(0.5 * (kin_stats['L']['tuckPct'] + kin_stats['R']['tuckPct']), 2),
        'pokerPct': round(0.5 * (kin_stats['L']['pokerPct'] + kin_stats['R']['pokerPct']), 2),
        'forearmTilt': {
            'corrFaL': tilt_stats['L']['corrFa'],
            'corrFaR': tilt_stats['R']['corrFa'],
            'corrHdR': tilt_stats['R']['corrHd'],
            'rLeftWrongFaPct': tilt_stats['R']['wrongFaPct'],
            'rLeftWrongHdPct': tilt_stats['R']['wrongHdPct'],
            'rLeftFrames': tilt_stats['R']['oppSideFrames'],
            'lRightWrongFaPct': tilt_stats['L']['wrongFaPct'],
            'lRightWrongHdPct': tilt_stats['L']['wrongHdPct'],
            'lRightFrames': tilt_stats['L']['oppSideFrames'],
        },
        'mesh': mesh_summary,
        'flags': flags,
        'topInspectTimestamps': inspect_ts,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('fixtures', nargs='+')
    ap.add_argument('--mesh', action='store_true', help='Also run 120 Hz Blender triangle mesh check')
    ap.add_argument('--window', type=float, nargs=2, metavar=('START', 'END'))
    ap.add_argument('--json-out', '--json', dest='json_out', default=None)
    args = ap.parse_args()

    win = tuple(args.window) if args.window else None
    results = [audit_take(resolve_path(f), run_mesh=args.mesh, window=win) for f in args.fixtures]

    hdr = (
        f"{'Take':36s} | {'sfOv':>4s} {'Drag':>4s} {'sWrp':>4s} | "
        f"{'wJmp':>6s} {'tipJmp':>6s} {'jJmp':>5s} | "
        f"{'lrMm':>5s} {'ep':>2s} {'ffMm':>5s} {'xCr%':>5s} | "
        f"{'xF':>2s} {'st':>2s} {'th':>2s} {'Id':>2s} | Flags"
    )
    print(hdr)
    print('-' * len(hdr))
    for r in results:
        print(
            f"{r['name'][:36]:36s} | {r['sameFingerOverlap']:4d} {r['sameFingerNoLiftDrag']:4d} {r['sameFingerRapidWarp']:4d} | "
            f"{r['wristJumpMaxMm']:5.1f}m {r['tipJumpMaxMm']:5.1f}m {r['jointJumpMaxDeg']:4.1f}d | "
            f"{r['lrMm']:5.2f} {r['lrEpisodesGt2Mm']:2d} {r['ffMm']:5.2f} {r['wCrossPct']:4.1f}% | "
            f"{r['nonThumbCross']:2d} {r['extremeFingerStretch']:2d} {r['awkwardThumbOverLeap']:2d} {r['idiomIssues']:2d} | "
            f"{', '.join(r['flags'])}"
        )
        if r['topInspectTimestamps']:
            pts = ', '.join(f"{x['t']}s({x['reason']})" for x in r['topInspectTimestamps'])
            print(f"    inspect: {pts}")
        ft = r.get('forearmTilt')
        if ft:
            print(f"    forearm: corrFa(L={ft['corrFaL']:+.2f},R={ft['corrFaR']:+.2f}) R@left={ft['rLeftWrongFaPct']:.1f}%fa/{ft['rLeftWrongHdPct']:.1f}%hd({ft['rLeftFrames']}f) L@right={ft['lRightWrongFaPct']:.1f}%fa/{ft['lRightWrongHdPct']:.1f}%hd({ft['lRightFrames']}f)")
        if r['mesh']:
            ex, ow, cs = r['mesh']['ext'], r['mesh']['own'], r['mesh']['case']
            print(f"    mesh120: ext={ex['depthMm']:.2f}mm(@{ex['t']:.2f}s {ex['hand']} k{ex['key']}) own={ow['depthMm']:.2f}mm(@{ow['t']:.2f}s {ow['hand']} k{ow['key']}) case={cs['depthMm']:.2f}mm")
    if args.json_out:
        out_p = Path(args.json_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(results, indent=2), encoding='utf-8')
        print(f"Saved JSON report: {out_p}")


if __name__ == '__main__':
    main()
