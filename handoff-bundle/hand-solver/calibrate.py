"""Calibration overlay for the Blender v2 rig, measured from the GLB skin (bind pose) and rest skeleton.

Writes hand-solver/calibration-overlay.json. Does not modify the rig manifest or GLB.
Run:  .venv-model/Scripts/python.exe handoff-bundle/hand-solver/calibrate.py
"""

import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from rig import rig_paths, DEFAULT_BOUNDS_DEG, FINGER_NAMES, load_hands  # noqa: E402
from keyboard import LAYOUT_PATH, Keyboard  # noqa: E402

OVERLAY = HERE / ('calibration-overlay-trial.json' if os.environ.get('HAND_SOLVER_LAYOUT') else 'calibration-overlay.json')
BLENDER_DUMP = HERE / 'out' / 'blender-rest.json'
RIGID_W = 0.8         # contact cloud: distal-dominated skin (>= 0.95 left the pad belly unchecked: 2-4 mm in keys)
TIP_DEPTH_M = 0.05    # whole distal phalanx (was 14 mm of tip; a flat finger touched with skin outside it)
MAX_TIP_POINTS = 400


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def skin_data(hand, doc, accessor):
    """Bind-pose skin vertices, per-vertex weights as dense (N,17) in hand.bone_order, and IBMs."""
    node = next(n for n in doc['nodes'] if n.get('name') == f'Blender_{hand.side}_Hand')
    skin = doc['skins'][node['skin']]
    names = [doc['nodes'][j]['name'] for j in skin['joints']]
    remap = np.array([hand.bone_order.index(n) for n in names])
    ibm = accessor(skin['inverseBindMatrices']).reshape(-1, 4, 4).transpose(0, 2, 1)   # column-major
    ibm_ordered = np.empty_like(ibm); ibm_ordered[remap] = ibm
    prim = doc['meshes'][node['mesh']]['primitives'][0]
    pos = accessor(prim['attributes']['POSITION']).astype(float)
    joints = remap[accessor(prim['attributes']['JOINTS_0']).astype(int)]
    w = accessor(prim['attributes']['WEIGHTS_0']).astype(float)
    dense = np.zeros((len(pos), 17))
    np.add.at(dense, (np.repeat(np.arange(len(pos)), 4), joints.ravel()), w.ravel())
    return pos, dense, ibm_ordered, prim


def to_local(ibm, pts):
    return pts @ ibm[:3, :3].T + ibm[:3, 3]


def segment_distance(p, a, b):
    ab = b - a
    t = np.clip(((p - a) @ ab) / (ab @ ab), 0, 1)
    return np.linalg.norm(p - (a + t[:, None] * ab), axis=1)


def calibrate_hand(hand, doc, accessor, manifest):
    pos, W, ibm, _ = skin_data(hand, doc, accessor)
    # bind pose vs rest node pose (root at origin)
    rest_world = hand.bone_world(hand.rest_dofs())
    rest_world[:, :3, 3] -= hand.root_t      # GLB bind space has the rig root at the origin
    bind_err = float(np.abs(np.linalg.inv(ibm) - rest_world).max())
    out = {'bindVsRestMaxAbs': bind_err, 'fingers': {}}
    lengths_glb = {}
    for f in range(5):
        fs = hand.spec['fingers'][str(f + 1)]
        base = 2 + 3 * f
        lens = [float(np.linalg.norm(hand.t_joint[f, j])) for j in (1, 2)]
        lengths_glb[f] = lens
        # tip cloud on the distal bone
        d = base + 2
        rigid = W[:, d] >= RIGID_W
        loc = to_local(ibm[d], pos[rigid])
        ytip = loc[:, 1].max()
        tip = loc[loc[:, 1] >= ytip - TIP_DEPTH_M]
        stride = max(1, int(np.ceil(len(tip) / MAX_TIP_POINTS)))
        tip_s = tip[::stride]
        n = np.asarray(fs['padNormalDistalLocal'], float); n /= np.linalg.norm(n)
        pad_skin = tip[np.argmax(tip @ n)]
        pad_manifest = np.asarray(fs['padOffsetDistalLocal'], float)
        # manifest pad: nearest skin vertex and side (outside = positive along that vertex's offset from bone axis)
        all_d = to_local(ibm[d], pos[W[:, d] > 0.5])
        near = all_d[np.argmin(np.linalg.norm(all_d - pad_manifest, axis=1))]
        axis_pt = np.array([0, pad_manifest[1], 0])
        outside = np.linalg.norm(pad_manifest - axis_pt) - np.linalg.norm(near - axis_pt)
        tip_weight = W[np.nonzero(rigid)[0]][:, d]
        # capsule radii per segment from vertices dominated by that bone
        radii = []
        for j in range(3):
            b = base + j
            sel = W[:, b] >= 0.6
            lp = to_local(ibm[b], pos[sel])
            end = np.array([0, lens[j] if j < 2 else ytip - 0.004, 0])
            dist = segment_distance(lp, np.zeros(3), end)
            radii.append({'p50': float(np.percentile(dist, 50)), 'p90': float(np.percentile(dist, 90)),
                          'max': float(dist.max()), 'vertices': int(sel.sum()), 'lengthM': float(end[1])})
        out['fingers'][str(f + 1)] = {
            'name': FINGER_NAMES[f],
            'segmentLengthsGlbM': [float(np.linalg.norm(hand.t_joint[f, 1])), float(np.linalg.norm(hand.t_joint[f, 2])), float(ytip)],
            'segmentLengthsManifestM': fs['segmentLengthsM'],
            'distalTipYLocalM': float(ytip),
            'tipCloudLocal': np.round(tip_s, 6).tolist(),
            'tipCloudVertexCount': int(len(tip)),
            'tipMinDistalWeight': float(tip_weight.min()),
            'padSkinLocal': pad_skin.tolist(),
            'padManifestLocal': pad_manifest.tolist(),
            'padManifestToSkinPadMm': float(np.linalg.norm(pad_manifest - pad_skin) * 1000),
            'padManifestOutsideSkinMm': float(outside * 1000),
            'capsuleRadii': radii,
            'capsuleRadiiManifestM': fs['collisionRadiiM'],
        }
    # palm: wrist-dominated vertices against segments wrist->each finger base and across the knuckles
    sel = W[:, 1] >= 0.6
    lp = to_local(ibm[1], pos[sel])
    bases = [hand.t_joint[f, 0] for f in range(5)]
    segs = [(np.zeros(3), b) for b in bases] + [(bases[1], bases[4])]
    dist = np.min([segment_distance(lp, a, b) for a, b in segs], axis=0)
    out['palm'] = {'segmentsWristLocal': [[a.tolist(), b.tolist()] for a, b in segs],
                   'radius': {'p50': float(np.percentile(dist, 50)), 'p90': float(np.percentile(dist, 90)), 'max': float(dist.max())},
                   'vertices': int(sel.sum())}
    sel = W[:, 0] >= 0.6
    lp = to_local(ibm[0], pos[sel])
    dist = segment_distance(lp, np.zeros(3), hand.t_wrist)
    out['forearm'] = {'radius': {'p50': float(np.percentile(dist, 50)), 'p90': float(np.percentile(dist, 90)), 'max': float(dist.max())},
                      'lengthM': float(np.linalg.norm(hand.t_wrist))}
    return out


def blender_comparison(hands):
    """Compare Blender pose-bone heads (from blender_dump.py) to GLB FK at rest.

    Blender Z-up -> glTF Y-up: v_gl = C v_bl. The .blend armature objects already sit at the scene offset,
    so heads compare directly with scene-space FK. The glTF exporter re-axes bones (+Y bone axis kept,
    constant -90 deg about X), so orientations compare as C R_bl C^T C == R_glb.
    """
    if not BLENDER_DUMP.exists():
        return {'status': 'not run', 'how': 'run blender_dump.py inside Blender first'}
    dump = json.loads(BLENDER_DUMP.read_text())
    C = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)
    res = {}
    for side, hand in hands.items():
        x0 = hand.rest_dofs()
        mats = hand.bone_world(x0)
        worst_p, worst_axis = 0.0, 0.0
        for i, name in enumerate(hand.bone_order):
            b = dump['bones'][name]
            p = C @ np.array(b['head'])
            worst_p = max(worst_p, float(np.linalg.norm(p - mats[i, :3, 3])))
            R = C @ np.array(b['matrix3']) @ C.T @ C
            worst_axis = max(worst_axis, float(np.degrees(np.arccos(np.clip((np.trace(R.T @ mats[i, :3, :3]) - 1) / 2, -1, 1)))))
        res[side] = {'maxHeadErrorMm': worst_p * 1000, 'maxOrientationErrorDeg': worst_axis}
    res['frame'] = dump.get('frame'); res['blenderVersion'] = dump.get('version')
    return res


def overlay_path(version):
    return OVERLAY if version == 'v7' else OVERLAY.with_stem(OVERLAY.stem + '-' + version)


def source_hashes(version):
    glb, manifest = rig_paths(version)
    return {'glbSha256': sha(glb), 'rigJsonSha256': sha(manifest), 'keyboardLayoutSha256': sha(LAYOUT_PATH)}


def run(version='v7'):
    kb = Keyboard()
    hands, doc, accessor, manifest = load_hands(kb.layout, version)
    result = {
        'version': 1,
        'rigRevision': manifest['revision'],
        'keyboardRevision': kb.revision,
        'sources': source_hashes(version),
        'method': ('Skin vertices from the GLB bind pose, transformed into each bone frame with the inverse bind matrices. '
                   f'Tip cloud = skin vertices with distal weight >= {RIGID_W} within {TIP_DEPTH_M * 1000:.0f} mm of the tip; '
                   'contact uses the lowest tip-cloud point along the key normal (smooth min). '
                   'Capsule radii = 90th percentile distance of bone-dominated (w>=0.6) vertices to the bone segment.'),
        'dofBoundsDeg': DEFAULT_BOUNDS_DEG,
        'cloudParams': [RIGID_W, TIP_DEPTH_M],
        'dofBoundsSource': 'arm/wrist/abduction: design estimates for a seated pianist (not measured); finger flex: rig manifest flexLimitDesignDeg (design, deltas from rest).',
        'hands': {},
    }
    mirror = {}
    for side in ('L', 'R'):
        result['hands'][side] = calibrate_hand(hands[side], doc, accessor, manifest)
    # chirality: left rest skeleton should mirror the right across X=0 (scene X)
    mR, mL = hands['R'].bone_world(hands['R'].rest_dofs()), hands['L'].bone_world(hands['L'].rest_dofs())
    pr, pl = mR[:, :3, 3], mL[:, :3, 3]
    mirror['maxMirrorJointErrorMm'] = float(np.abs(pl * [-1, 1, 1] - pr).max() * 1000)
    mirror['leftThumbIsTowardTreble'] = bool(pl[2 + 0, 0] > pl[2 + 3 * 4, 0])
    mirror['rightThumbIsTowardBass'] = bool(pr[2, 0] < pr[2 + 12, 0])
    result['chirality'] = mirror
    result['blenderVsGlb'] = blender_comparison(hands) if version == 'v7' else {'status': 'not run'}
    overlay_path(version).write_text(json.dumps(result, indent=1))
    return result


def load_overlay(hands):
    """Attach calibration arrays to Hand objects. Rebuilds if sources changed."""
    version = hands['R'].asset_version
    path = overlay_path(version)
    data = json.loads(path.read_text()) if path.exists() else None
    stale = not data or data['sources'] != source_hashes(version)
    if stale or data.get('dofBoundsDeg') != DEFAULT_BOUNDS_DEG or (RIGID_W, TIP_DEPTH_M) != tuple(data.get('cloudParams', ())):
        data = run(version)
    for side, hand in hands.items():
        h = data['hands'][side]
        tips = [np.asarray(h['fingers'][str(f)]['tipCloudLocal']) for f in range(1, 6)]
        hand.calib = {
            'tips': tips,
            'tipY': np.array([h['fingers'][str(f)]['distalTipYLocalM'] for f in range(1, 6)]),
            # finger proxies at ~p70 (mean of p50/p90): p90 capsules were fatter than the skin and pushed fingers
            # off chord keys (proxy penalty 2/3 of chord-white's leftover cost while the skin cleared by 0.25 mm)
            'seg_r': np.array([[0.5 * (c['p50'] + c['p90']) for c in h['fingers'][str(f)]['capsuleRadii']] for f in range(1, 6)]),
            'palm_segs': np.asarray(h['palm']['segmentsWristLocal']),
            'palm_r': h['palm']['radius']['p90'],
            'forearm_r': h['forearm']['radius']['p90'],
        }
    return data


if __name__ == '__main__':
    r = run()
    summary = {s: {'bindVsRestMaxAbs': r['hands'][s]['bindVsRestMaxAbs'],
                   'padManifestToSkinPadMm': [round(r['hands'][s]['fingers'][str(f)]['padManifestToSkinPadMm'], 2) for f in range(1, 6)],
                   'padManifestOutsideSkinMm': [round(r['hands'][s]['fingers'][str(f)]['padManifestOutsideSkinMm'], 2) for f in range(1, 6)],
                   'capsuleP90Mm': [[round(c['p90'] * 1000, 1) for c in r['hands'][s]['fingers'][str(f)]['capsuleRadii']] for f in range(1, 6)],
                   'tipMinDistalWeight': [round(r['hands'][s]['fingers'][str(f)]['tipMinDistalWeight'], 3) for f in range(1, 6)],
                   'palmP90Mm': round(r['hands'][s]['palm']['radius']['p90'] * 1000, 1)} for s in ('L', 'R')}
    print(json.dumps({'summary': summary, 'chirality': r['chirality'], 'blenderVsGlb': r['blenderVsGlb']}, indent=1))
