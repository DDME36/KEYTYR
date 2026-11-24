r"""Standardized 6-Dimension Concert-Pianist Realism Benchmark for ANY .motion.json take.

Usage:
  .venv-gpu\Scripts\python.exe tasks\benchmark-realism.py fixture1 [fixture2 ...] [--mesh] [--mesh-window start end]
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
SOLVER = ROOT / 'handoff-bundle/hand-solver'
OUT_DIR = SOLVER / 'runs-generator/out-hthesia'
sys.path.insert(0, str(SOLVER))

from prepare_baked import BakedSchedule, Keyboard, HandSolver, load_hands, load_overlay  # noqa: E402
from metrics import mesh_check, note_on_timing  # noqa: E402
from motion import sample_dofs  # noqa: E402
import gpu_refine  # noqa: E402

_spec = importlib.util.spec_from_file_location('tfa', ROOT / 'tasks/trial-finger-anatomy.py')
tfa = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tfa)


def resolve_path(arg):
    p = Path(arg)
    if p.exists():
        return p
    p2 = OUT_DIR / (arg if arg.endswith('.motion.json') else f'{arg}.motion.json')
    if p2.exists():
        return p2
    raise FileNotFoundError(f'Motion file not found: {arg}')


def idiom_audit(m):
    """Count unidiomatic fingering patterns across both hands (0 = textbook pianist)."""
    bad_swaps = bad_fifths = bad_wide12 = bad_hops = 0
    for hand in ('L', 'R'):
        m_dir = -1 if hand == 'L' else 1
        cs = sorted([c for c in m['contacts'] if c['hand'] == hand], key=lambda x: x['phases']['hold'][0])
        for i in range(len(cs) - 1):
            a, b = cs[i], cs[i + 1]
            gap_on = b['phases']['hold'][0] - a['phases']['hold'][0]
            gap = b['phases']['hold'][0] - a['phases']['hold'][1]
            dk = abs(int(b['keyId'][3:]) - int(a['keyId'][3:]))
            if a['keyId'] == b['keyId'] and a['finger'] != b['finger'] and gap_on >= 0.14 and gap < 0.40:
                bad_swaps += 1
            if {a['finger'], b['finger']} == {1, 2} and dk >= 8 and gap_on < 0.45:
                hi_hp = max(m_dir * int(a['keyId'][3:]), m_dir * int(b['keyId'][3:]))
                has_anchor = any(
                    o['finger'] in (4, 5)
                    and abs(o['phases']['hold'][0] - a['phases']['hold'][0]) <= 0.65
                    and m_dir * int(o['keyId'][3:]) > hi_hp + 2
                    for o in cs[max(0, i - 3):min(len(cs), i + 4)]
                )
                if not has_anchor:
                    bad_wide12 += 1
            if a['finger'] == b['finger'] != 1 and dk >= 3 and gap_on < 0.32:
                bad_hops += 1
        clusters = []
        for c in cs:
            if clusters and abs(c['phases']['hold'][0] - clusters[-1][0]['phases']['hold'][0]) < 0.035:
                clusters[-1].append(c)
            else:
                clusters.append([c])
        for g in clusters:
            if len(g) == 2:
                g.sort(key=lambda c: m_dir * int(c['keyId'][3:]))
                span = abs(int(g[1]['keyId'][3:]) - int(g[0]['keyId'][3:]))
                fs = (g[0]['finger'], g[1]['finger'])
                if (span == 7 and fs not in ((1, 5), (1, 4), (2, 5))) or (span >= 8 and fs != (1, 5)):
                    bad_fifths += 1
    total_notes = max(1, len(m['contacts']))
    return {
        'notes': total_notes,
        'badSwaps': bad_swaps,
        'badWideDyads': bad_fifths,
        'badWide12': bad_wide12,
        'badRapidHops': bad_hops,
        'totalIssues': bad_swaps + bad_fifths + bad_wide12 + bad_hops,
    }


def evaluate_motion(path, run_mesh=False, mesh_window=None, rig_override=None, window=None, strike_timing=False):
    raw = path.read_bytes()
    m = json.loads(raw)
    if window:
        m = tfa.window(m, *window)
    rig_rev = m.get('metadata', {}).get('rigRevision', 'blender-hands-v8')
    rig_ver = rig_override or (rig_rev.rsplit('-', 1)[1] if '-' in rig_rev else 'v8')
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, rig_ver)
    ov = load_overlay(hands)
    sch = BakedSchedule(m)
    hs = {s: HandSolver(hands[s], kb, sch, ov) for s in ('L', 'R')}
    poses = {s: np.array(m['hands'][s]['dofs'], float) for s in ('L', 'R')}
    dev = 'cuda' if torch.cuda.is_available() else 'cpu'
    sampled = dict(m, _dofs=poses)
    pad_strokes, wrist_strokes = [], []
    last_frame = m['t0'] + m['step']*(m['frameCount']-1)
    timing = None
    if strike_timing:
        by_id = note_on_timing(sampled, sch, kb, hands, hs)['perNote']
        offsets = [by_id[c['noteId']] for c in m['contacts'] if m['t0'] <= c['phases']['hold'][0] <= last_frame]
        reached = [abs(v) for v in offsets if v is not None]
        timing = dict(strikes=len(offsets), neverReached=len(offsets)-len(reached),
                      within8_4Ms=int(np.count_nonzero(np.asarray(reached) <= 8.4)),
                      absMedianMs=round(float(np.median(reached)), 2) if reached else None)
    for c in m['contacts']:
        start, bottom = c['phases']['press']
        if start < m['t0'] or bottom > last_frame or bottom <= start:
            continue
        s, f = c['hand'], c['finger']-1
        x0, x1 = (sample_dofs(sampled, s, t) for t in (start, bottom))
        q0, q1 = hands[s].fk(x0), hands[s].fk(x1)
        cloud = hs[s].tips[f]
        patch = cloud[np.argmin((cloud @ q1['R'][f, 2].T)[:, 1])]
        y0 = (q0['p'][f, 2] + q0['R'][f, 2] @ patch)[1]
        y1 = (q1['p'][f, 2] + q1['R'][f, 2] @ patch)[1]
        pad_strokes.append(1000*(y0-y1))
        wrist_strokes.append(1000*(x0[1]-x1[1]))

    an = tfa.audit(m, poses, hs, sch, kb, run_mesh=False)
    sl = np.array(list(an['holdPeakByNoteMm'].values()), float) if an['holdPeakByNoteMm'] else np.zeros(1)
    gp = np.array(list(an['strikeGapByNoteMm'].values()), float) if an['strikeGapByNoteMm'] else np.zeros(1)

    # Whole-trajectory kinematics, anatomy, tremor & expressiveness
    nf = m['frameCount']
    times = m['t0'] + m['step'] * np.arange(nf)
    kin = {}
    sph_chunks = {'L': [], 'R': []}
    for s in ('L', 'R'):
        X = poses[s]
        sgn = -1.0 if s == 'L' else 1.0
        th = gpu_refine.TorchHand(hs[s], dev)
        dx12_chunks = []
        with torch.no_grad():
            for i in range(0, len(X), 1000):
                sph, tips, _ = th.geometry(torch.tensor(X[i:i + 1000], dtype=torch.float32, device=dev))
                sph_chunks[s].append(sph)
                dx12_chunks.append(sgn * (tips[:, 1].mean(1)[:, 0] - tips[:, 0].mean(1)[:, 0]).cpu().numpy() * 1000.0)
        dx12 = np.concatenate(dx12_chunks)
        # Non-crossing mask (matching gpu_refine)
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
        w_acc = np.linalg.norm(X[2:, :3] - 2 * X[1:-1, :3] + X[:-2, :3], axis=1) * 1000.0
        a_acc = np.rad2deg(np.abs(X[2:, 3:8] - 2 * X[1:-1, 3:8] + X[:-2, 3:8]).max(1))
        f_acc = np.rad2deg(np.abs(X[2:, 8:28] - 2 * X[1:-1, 8:28] + X[:-2, 8:28]).max(1))
        abd_acc = np.rad2deg(np.abs(X[2:, 8:13] - 2 * X[1:-1, 8:13] + X[:-2, 8:13]).max(1))
        mcp = np.rad2deg(X[:, [16, 19, 22, 25]])
        pip = np.rad2deg(X[:, [17, 20, 23, 26]])
        abd24 = np.abs(np.rad2deg(X[:, 9:12])).max(1)
        roll_deg = np.rad2deg(X[:, 5])
        wflex_deg = np.rad2deg(X[:, 6])
        wy_mm = X[:, 1] * 1000.0
        act25 = np.zeros((nf, 4), bool)
        for c in m['contacts']:
            if c['hand'] == s and c['finger'] >= 2:
                a_i = max(0, int(round((c['phases']['hold'][0] - m['t0']) / m['step'])))
                b_i = min(nf, int(round((c['phases']['hold'][1] - m['t0']) / m['step'])) + 1)
                if b_i > a_i:
                    act25[a_i:b_i, c['finger'] - 2] = True
        pip_act_med = float(np.median(pip[act25])) if act25.any() else float(np.median(pip))
        pip_alive = float(np.percentile(pip, 90) - np.median(pip))
        kin[s] = {
            'wAccGt4Pct': float(100.0 * (w_acc > 4.0).mean()),
            'aAccGt2Pct': float(100.0 * (a_acc > 2.0).mean()),
            'fAccGt8Pct': float(100.0 * (f_acc > 8.0).mean()),
            'abdAccGt6Pct': float(100.0 * (abd_acc > 6.0).mean()),
            'mcpNegPct': float(100.0 * (mcp < 0.0).mean()),
            'mcpClawPct': float(100.0 * ((mcp > 50.0).any(1)).mean()),
            'mcpMaxDeg': float(mcp.max()),
            'abd24Gt15Pct': float(100.0 * (abd24 > 15.0).mean()),
            'pokerPct': float(100.0 * (((mcp > 30.0) & (pip < 5.0)).any(1)).mean()),
            'thumbTuckPct': float(100.0 * (dx12[nc] < 10.0).mean()) if nc.any() else 0.0,
            'rollSpanDeg': float(np.percentile(roll_deg, 95) - np.percentile(roll_deg, 5)),
            'wySpanMm': float(np.percentile(wy_mm, 95) - np.percentile(wy_mm, 5)),
            'wyMedMm': float(np.median(wy_mm)),
            'wyP5Mm': float(np.percentile(wy_mm, 5)),
            'wflexSpanDeg': float(np.percentile(wflex_deg, 95) - np.percentile(wflex_deg, 5)),
            'pipAliveDeg': pip_alive,
            'pipActMedDeg': pip_act_med,
        }

    rL = torch.tensor(hs['L'].sph_r, dtype=torch.float32, device=dev)
    rR = torch.tensor(hs['R'].sph_r, dtype=torch.float32, device=dev)
    rsum = rL[:, None] + rR[None, :]
    lr_mm, lr_t = 0.0, 0.0
    with torch.no_grad():
        for c_i, (sL, sR) in enumerate(zip(sph_chunks['L'], sph_chunks['R'])):
            d = torch.cdist(sL, sR) - rsum[None]
            pen = (-d).amax(dim=(1, 2))
            mx = float(pen.max().item()) * 1000.0
            if mx > lr_mm:
                lr_mm = mx
                lr_t = float(times[c_i * 1000 + int(pen.argmax().item())])
    wx_diff = poses['L'][:, 0] - poses['R'][:, 0]
    wcross_pct = float(100.0 * (wx_diff > 0.0).mean())
    wcross_max_mm = float(max(0.0, wx_diff.max()) * 1000.0)

    mesh_res = None
    if run_mesh:
        mw = json.loads(raw)
        if mesh_window or window:
            mw = tfa.window(mw, *(mesh_window or window))
        mp = {s: np.array(h['dofs'], float) for s, h in mw['hands'].items()}
        mesh_res = mesh_check(dict(mw, _dofs=mp), dict(schedule=BakedSchedule(mw), kb=kb, hands=hands), None, 1 / 120)

    idiom = idiom_audit(m)

    # Composite 0-100 Concert Realism Score
    slip_ok = float(100.0 * (sl <= 1.5).mean())
    gap_ok = float(100.0 * (gp <= 1.5).mean())
    s_contact = 25.0 * (0.50 * (slip_ok / 100.0) + 0.50 * (gap_ok / 100.0))

    ff = float(an['fingerProxyOverlapMm'])
    s_coll = 20.0 * max(0.0, 1.0 - ff / 10.0)
    if mesh_res is not None:
        ext_mm = float(mesh_res['collision']['depthMm'])
        own_mm = float(mesh_res['contactCompression']['depthMm'])
        case_mm = float(mesh_res['case']['depthMm'])
        s_coll = 20.0 * (
            0.35 * max(0.0, 1.0 - ff / 8.0)
            + 0.35 * max(0.0, 1.0 - max(0.0, ext_mm - 1.5) / 5.0)
            + 0.15 * max(0.0, 1.0 - max(0.0, own_mm - 1.2) / 3.0)
            + 0.15 * max(0.0, 1.0 - case_mm / 1.0)
        )
    s_coll = max(0.0, s_coll - min(8.0, 8.0 * lr_mm / 15.0) - min(4.0, 4.0 * wcross_pct / 25.0))

    tremor_pct = 0.5 * (kin['L']['fAccGt8Pct'] + kin['R']['fAccGt8Pct'] + kin['L']['abdAccGt6Pct'] + kin['R']['abdAccGt6Pct'])
    w_p95 = float(an['wristAccelP95MS2'])
    f_p95 = float(an['fingerAccelP95DegS2'])
    s_fluid = 15.0 * (
        0.40 * max(0.0, 1.0 - max(0.0, w_p95 - 5.5) / 8.0)
        + 0.30 * max(0.0, 1.0 - max(0.0, f_p95 - 3200.0) / 4500.0)
        + 0.30 * max(0.0, 1.0 - tremor_pct / 2.5)
    )

    mcp_neg = 0.5 * (kin['L']['mcpNegPct'] + kin['R']['mcpNegPct'])
    mcp_claw = 0.5 * (kin['L']['mcpClawPct'] + kin['R']['mcpClawPct'])
    mcp_max = max(kin['L']['mcpMaxDeg'], kin['R']['mcpMaxDeg'])
    abd_bad = 0.5 * (kin['L']['abd24Gt15Pct'] + kin['R']['abd24Gt15Pct'])
    poker = 0.5 * (kin['L']['pokerPct'] + kin['R']['pokerPct'])
    tuck = 0.5 * (kin['L']['thumbTuckPct'] + kin['R']['thumbTuckPct'])
    back_pct = float(an['backwardHeldPercent'] or 0.0)
    s_anat = 20.0 * (
        0.20 * max(0.0, 1.0 - mcp_neg / 40.0)
        + 0.20 * max(0.0, 1.0 - mcp_claw / 5.0)
        + 0.20 * max(0.0, 1.0 - abd_bad / 12.0)
        + 0.15 * max(0.0, 1.0 - poker / 8.0)
        + 0.15 * max(0.0, 1.0 - tuck / 4.0)
        + 0.10 * max(0.0, 1.0 - back_pct / 3.0)
    )

    idiom_rate = 100.0 * idiom['totalIssues'] / idiom['notes']
    s_idiom = 10.0 * max(0.0, 1.0 - idiom_rate / 10.0)

    roll_sp = 0.5 * (kin['L']['rollSpanDeg'] + kin['R']['rollSpanDeg'])
    wy_sp = 0.5 * (kin['L']['wySpanMm'] + kin['R']['wySpanMm'])
    wy_med = 0.5 * (kin['L']['wyMedMm'] + kin['R']['wyMedMm'])
    wy_p5 = 0.5 * (kin['L']['wyP5Mm'] + kin['R']['wyP5Mm'])
    wf_sp = 0.5 * (kin['L']['wflexSpanDeg'] + kin['R']['wflexSpanDeg'])
    pip_alive = 0.5 * (kin['L']['pipAliveDeg'] + kin['R']['pipAliveDeg'])
    pip_act = 0.5 * (kin['L']['pipActMedDeg'] + kin['R']['pipActMedDeg'])
    def bell(val, lo, hi):
        if lo <= val <= hi:
            return 1.0
        return max(0.0, 1.0 - (lo - val) / max(lo, 1e-6)) if val < lo else max(0.0, 1.0 - (val - hi) / max(hi, 1e-6))
    # Honest expressive + grounded-weight + living-finger score (catches floating wrists & frozen mannequin PIP!)
    s_expr = 10.0 * (
        0.22 * bell(wy_med, 19.5, 27.0)
        + 0.15 * bell(wy_p5, 11.0, 21.0)
        + 0.23 * bell(pip_alive, 5.5, 22.0)
        + 0.15 * bell(pip_act, 19.0, 38.0)
        + 0.13 * bell(roll_sp, 5.0, 22.0)
        + 0.12 * bell(wy_sp, 7.0, 26.0)
    )

    total_score = s_contact + s_coll + s_fluid + s_anat + s_idiom + s_expr
    return {
        'name': path.stem.replace('.motion', ''),
        'rig': rig_ver,
        'generator': m.get('metadata', {}).get('settings', {}).get('generator', 'unknown'),
        'notes': len(sl),
        'frames': nf,
        'windowSeconds': [float(times[0]), float(times[-1])],
        'keyBottomTiming': timing,
        'pressStroke': {'sampled':len(pad_strokes),
                        'padDropMedianMm':round(float(np.median(pad_strokes)), 2) if pad_strokes else None,
                        'wristDropMedianMm':round(float(np.median(wrist_strokes)), 2) if wrist_strokes else None},
        'slipLe15Pct': round(slip_ok, 1),
        'slipP95Mm': round(float(np.percentile(sl, 95)), 2),
        'slipMaxMm': round(float(sl.max()), 2),
        'gapLe15Pct': round(gap_ok, 1),
        'gapP95Mm': round(float(np.percentile(gp, 95)), 2),
        'ffMm': round(ff, 2),
        'lrMm': round(lr_mm, 2),
        'lrAtT': round(lr_t, 2),
        'wCrossPct': round(wcross_pct, 1),
        'wCrossMaxMm': round(wcross_max_mm, 1),
        'wAccP95': round(w_p95, 2),
        'fAccP95': round(f_p95, 0),
        'backPct': round(back_pct, 2),
        'mcpNegPct': round(mcp_neg, 1),
        'mcpClawPct': round(mcp_claw, 2),
        'mcpMaxDeg': round(mcp_max, 1),
        'abdGt15Pct': round(abd_bad, 2),
        'pokerPct': round(poker, 2),
        'tuckPct': round(tuck, 2),
        'tremorPct': round(tremor_pct, 2),
        'idiomIssues': idiom['totalIssues'],
        'idiomDetail': idiom,
        'rollSpanDeg': round(roll_sp, 1),
        'wySpanMm': round(wy_sp, 1),
        'wyMedMm': round(wy_med, 1),
        'wyP5Mm': round(wy_p5, 1),
        'wflexSpanDeg': round(wf_sp, 1),
        'pipAliveDeg': round(pip_alive, 1),
        'pipActMedDeg': round(pip_act, 1),
        'mesh': ({'extMm': round(mesh_res['collision']['depthMm'], 2), 'ownMm': round(mesh_res['contactCompression']['depthMm'], 2), 'caseMm': round(mesh_res['case']['depthMm'], 2), 'samples': mesh_res['samples']} if mesh_res else None),
        'scores': {
            'total': round(total_score, 1),
            'contact25': round(s_contact, 1),
            'collision20': round(s_coll, 1),
            'fluidity15': round(s_fluid, 1),
            'anatomy20': round(s_anat, 1),
            'idiom10': round(s_idiom, 1),
            'expressive10': round(s_expr, 1),
        },
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('fixtures', nargs='+')
    ap.add_argument('--mesh', action='store_true', help='Run 120 Hz Blender triangle mesh check')
    ap.add_argument('--mesh-window', type=float, nargs=2, default=None, metavar=('START', 'END'))
    ap.add_argument('--window', type=float, nargs=2, metavar=('START', 'END'),
                    help='Score the same time interval for every take')
    ap.add_argument('--strike-timing', action='store_true', help='Measure when each pad reaches fully depressed key height')
    ap.add_argument('--rig', default=None, choices=('v7', 'v8'))
    ap.add_argument('--json-out', '--json', dest='json_out', default=None)
    args = ap.parse_args()

    results = []
    for f in args.fixtures:
        res = evaluate_motion(resolve_path(f), run_mesh=args.mesh, mesh_window=args.mesh_window, rig_override=args.rig,
                              window=args.window, strike_timing=args.strike_timing)
        results.append(res)

    hdr = f"{'Take':34s} {'Score':>6s} | {'Slip<=1.5':>9s} {'Gap<=1.5':>8s} {'ff':>5s} {'lr':>5s} {'xCr%':>5s} | {'wAcc':>5s} {'Trem%':>5s} | {'MCP<0':>5s} {'Claw%':>5s} {'Abd15':>5s} {'Tck%':>5s} | {'Idiom':>5s} | {'WyMed/P5':>9s} {'PipAlv/Act':>10s}"
    print(hdr)
    print('-' * len(hdr))
    for r in results:
        sc = r['scores']
        wy_s = f"{r['wyMedMm']:4.1f}/{r['wyP5Mm']:4.1f}"
        pip_s = f"{r['pipAliveDeg']:4.1f}/{r['pipActMedDeg']:4.1f}"
        print(f"{r['name'][:34]:34s} {sc['total']:6.1f} | {r['slipLe15Pct']:8.1f}% {r['gapLe15Pct']:7.1f}% {r['ffMm']:5.2f} {r['lrMm']:5.2f} {r['wCrossPct']:4.1f}% | {r['wAccP95']:5.2f} {r['tremorPct']:5.2f} | {r['mcpNegPct']:4.1f}% {r['mcpClawPct']:4.1f}% {r['abdGt15Pct']:4.1f}% {r['tuckPct']:4.2f}% | {r['idiomIssues']:5d} | {wy_s:>9s} {pip_s:>10s}")
        if r['mesh']:
            ms = r['mesh']
            print(f"    120Hz mesh ({ms['samples']} samples): ext={ms['extMm']:.2f}mm own={ms['ownMm']:.2f}mm case={ms['caseMm']:.2f}mm")
        print(f"    breakdown: contact={sc['contact25']}/25 coll={sc['collision20']}/20 fluid={sc['fluidity15']}/15 anat={sc['anatomy20']}/20 idiom={sc['idiom10']}/10 expr={sc['expressive10']}/10 | mcpMax={r['mcpMaxDeg']}deg roll={r['rollSpanDeg']} wySp={r['wySpanMm']} | {r['idiomDetail']}")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
