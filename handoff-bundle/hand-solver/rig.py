"""Blender v2 hand rig: GLB reader, rest transforms, DOF layout and batched forward kinematics.

Conventions (shared with keyboard.py and the viewer):
- metres, seconds, radians internally; quaternions [x, y, z, w] (scipy order).
- scene frame: +X bass->treble, +Y up, +Z toward the player.
- each Piano_<side>_Rig root sits at keyboard-layout.json handSceneTranslationM (applied once, here).
- joint rotations are rest quaternion composed with a delta: q = q_rest * q_delta (never identity-based).
"""

import json
import struct
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
WORKSHOP = HERE.parent / 'hand-workshop'
GLB_PATH = WORKSHOP / 'blender-v8' / 'hands-v8.glb'
RIG_JSON = WORKSHOP / 'blender-v8' / 'hands-v8.rig.json'
RIG_REVISION = 'blender-hands-v8'
FINGER_NAMES = ('Thumb', 'Index', 'Middle', 'Ring', 'Little')
JOINTS = {1: ('CMC', 'MCP', 'IP')}
for _f in range(2, 6):
    JOINTS[_f] = ('MCP', 'PIP', 'DIP')

# DOF layout per hand (28). Angles are deltas from the rest pose.
DOF_NAMES = (['wrist_x', 'wrist_y', 'wrist_z', 'arm_yaw', 'arm_pitch', 'arm_roll', 'wrist_flex', 'wrist_dev']
             + [f'f{f}_abd' for f in range(1, 6)]
             + [f'f{f}_j{j}' for f in range(1, 6) for j in range(3)]
             + ['f1_roll'])   # thumb CMC axial roll: manifest fingers["1"].cmcRoll (v3)
NDOF = len(DOF_NAMES)
I_POS, I_ARM, I_WRIST, I_ABD, I_FLEX, I_ROLL = slice(0, 3), slice(3, 6), slice(6, 8), slice(8, 13), slice(13, 28), 28


def read_glb(path=GLB_PATH):
    raw = Path(path).read_bytes()
    magic, version, size = struct.unpack_from('<III', raw)
    if magic != 0x46546C67 or version != 2 or size != len(raw):
        raise ValueError(f'Invalid GLB header: {path}')
    length, kind = struct.unpack_from('<II', raw, 12)
    if kind != 0x4E4F534A:
        raise ValueError('GLB first chunk is not JSON')
    doc = json.loads(raw[20:20 + length])
    binary = raw[28 + length:]

    def accessor(index):
        item = doc['accessors'][index]
        comps = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}[item['type']]
        dtype = np.dtype({5126: '<f4', 5125: '<u4', 5123: '<u2', 5121: 'u1'}[item['componentType']])
        def read(spec, count, width, dt):
            view = doc['bufferViews'][spec['bufferView']]
            return np.ndarray((count, width), dtype=dt, buffer=binary,
                              offset=view.get('byteOffset', 0) + spec.get('byteOffset', 0),
                              strides=(view.get('byteStride', width * dt.itemsize), dt.itemsize))
        # Sparse morph targets may omit the base buffer entirely.
        arr = (read(item, item['count'], comps, dtype).copy() if 'bufferView' in item
               else np.zeros((item['count'], comps), dtype=dtype))
        if 'sparse' in item:
            sp = item['sparse']
            indices = sp['indices']
            dt = np.dtype({5121: 'u1', 5123: '<u2', 5125: '<u4'}[indices['componentType']])
            rows = read(indices, sp['count'], 1, dt)[:, 0]
            arr[rows] = read(sp['values'], sp['count'], comps, dtype)
        return arr
    return doc, accessor


def _rot(axis, angle):
    """Rotation matrices for a fixed unit axis and an array of angles -> (..., 3, 3)."""
    a = np.asarray(axis, float)
    ang = np.asarray(angle, float)[..., None, None]
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(ang) * K + (1 - np.cos(ang)) * (K @ K)


def _rot_batch(axes, angles):
    """Per-row axis (N,3) and angle (N,) -> (N,3,3)."""
    a = np.asarray(axes, float)
    z = np.zeros(len(a))
    K = np.stack([np.stack([z, -a[:, 2], a[:, 1]], -1), np.stack([a[:, 2], z, -a[:, 0]], -1),
                  np.stack([-a[:, 1], a[:, 0], z], -1)], 1)
    s, c = np.sin(angles)[:, None, None], np.cos(angles)[:, None, None]
    return np.eye(3) + s * K + (1 - c) * (K @ K)


EYE3 = np.eye(3)


def quat_to_matrix(q):
    """[x,y,z,w] (...,4) -> rotation matrices (...,3,3). NumPy only (SciPy's Rotation is not importable on this machine)."""
    q = np.asarray(q, float); q = q / np.linalg.norm(q, axis=-1, keepdims=True)
    x, y, z, w = (q[..., i] for i in range(4))
    return np.stack([np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], -1),
                     np.stack([2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], -1),
                     np.stack([2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], -1)], -2)


def matrix_to_quat(M):
    """Rotation matrices (...,3,3) -> [x,y,z,w] (...,4), w >= 0 (Shepperd's method)."""
    M = np.asarray(M, float)
    orig_shape = M.shape[:-2]
    m = M.reshape(-1, 3, 3)
    tr = m[:, 0, 0] + m[:, 1, 1] + m[:, 2, 2]
    out = np.empty((len(m), 4), dtype=float)
    b0 = tr > 0
    b1 = (~b0) & (m[:, 0, 0] >= m[:, 1, 1]) & (m[:, 0, 0] >= m[:, 2, 2])
    b2 = (~b0) & (~b1) & (m[:, 1, 1] >= m[:, 2, 2])
    b3 = (~b0) & (~b1) & (~b2)
    if b0.any():
        mb = m[b0]; s = 2.0 * np.sqrt(tr[b0] + 1.0)
        out[b0] = np.column_stack(((mb[:, 2, 1] - mb[:, 1, 2]) / s, (mb[:, 0, 2] - mb[:, 2, 0]) / s, (mb[:, 1, 0] - mb[:, 0, 1]) / s, 0.25 * s))
    if b1.any():
        mb = m[b1]; s = 2.0 * np.sqrt(1.0 + mb[:, 0, 0] - mb[:, 1, 1] - mb[:, 2, 2])
        out[b1] = np.column_stack((0.25 * s, (mb[:, 0, 1] + mb[:, 1, 0]) / s, (mb[:, 0, 2] + mb[:, 2, 0]) / s, (mb[:, 2, 1] - mb[:, 1, 2]) / s))
    if b2.any():
        mb = m[b2]; s = 2.0 * np.sqrt(1.0 + mb[:, 1, 1] - mb[:, 0, 0] - mb[:, 2, 2])
        out[b2] = np.column_stack(((mb[:, 0, 1] + mb[:, 1, 0]) / s, 0.25 * s, (mb[:, 1, 2] + mb[:, 2, 1]) / s, (mb[:, 0, 2] - mb[:, 2, 0]) / s))
    if b3.any():
        mb = m[b3]; s = 2.0 * np.sqrt(1.0 + mb[:, 2, 2] - mb[:, 0, 0] - mb[:, 1, 1])
        out[b3] = np.column_stack(((mb[:, 0, 2] + mb[:, 2, 0]) / s, (mb[:, 1, 2] + mb[:, 2, 1]) / s, 0.25 * s, (mb[:, 1, 0] - mb[:, 0, 1]) / s))
    out[out[:, 3] < 0] *= -1.0
    out /= np.linalg.norm(out, axis=1, keepdims=True)
    return out.reshape(orig_shape + (4,))


def quat_mul(a, b):
    ax, ay, az, aw = a; bx, by, bz, bw = b
    return np.array([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz])


def quat_inv(q):
    return np.array([-q[0], -q[1], -q[2], q[3]]) / np.dot(q, q)


def _kk(axes):
    """Skew matrices K and K@K for fixed unit axes (N,3): rotation = I + sin K + (1-cos) K@K."""
    a = np.asarray(axes, float).reshape(-1, 3)
    K = np.zeros((len(a), 3, 3))
    K[:, 0, 1], K[:, 0, 2], K[:, 1, 2] = -a[:, 2], a[:, 1], -a[:, 0]
    K[:, 1, 0], K[:, 2, 0], K[:, 2, 1] = a[:, 2], -a[:, 1], a[:, 0]
    return K, K @ K


def _rk(KK, ang):
    s = np.sin(ang)[..., None, None]
    return EYE3 + s * KK[0] + (1 - np.cos(ang))[..., None, None] * KK[1]


class Hand:
    """One hand's rest data and FK. All outputs are in scene space."""

    def __init__(self, side, doc, accessor, manifest, scene_translation):
        self.side = side
        nodes = doc['nodes']
        self.ids = {n['name']: i for i, n in enumerate(nodes) if 'name' in n}
        self.parents = {c: i for i, n in enumerate(nodes) for c in n.get('children', [])}
        spec = manifest['hands'][side]
        self.spec = spec
        self.manifest = manifest
        self.root_t = np.asarray(scene_translation, float)

        def trs(name):
            n = nodes[self.ids[name]]
            s = np.asarray(n.get('scale', [1, 1, 1]))
            if np.abs(s - 1).max() > 1e-5:
                raise ValueError(f'{name}: non-unit scale {s} is not supported by this FK')
            return np.asarray(n.get('translation', [0, 0, 0]), float), np.asarray(n.get('rotation', [0, 0, 0, 1]), float)

        self.forearm_name, self.wrist_name = spec['forearm'], spec['wrist']
        root = nodes[self.parents[self.ids[self.forearm_name]]]
        if any(k in root for k in ('translation', 'rotation', 'scale', 'matrix')):
            raise ValueError('Rig root carries a transform; the scene offset would be applied twice')
        self.t_forearm, self.q_forearm = trs(self.forearm_name)
        self.t_wrist, self.q_wrist = trs(self.wrist_name)
        self.R_forearm = quat_to_matrix(self.q_forearm)
        self.R_wrist = quat_to_matrix(self.q_wrist)
        self.joint_names, t, q, flex, abd = [], [], [], [], []
        self.limits_deg = []
        for f in range(1, 6):
            fs = spec['fingers'][str(f)]
            names = fs['jointNames']
            assert self.parents[self.ids[names[0]]] == self.ids[self.wrist_name]
            assert self.parents[self.ids[names[1]]] == self.ids[names[0]]
            assert self.parents[self.ids[names[2]]] == self.ids[names[1]]
            self.joint_names.append(names)
            rows = [trs(n) for n in names]
            t.append([r[0] for r in rows]); q.append([r[1] for r in rows])
            axes = np.asarray(fs['flexAxesLocal'], float)
            axes /= np.linalg.norm(axes, axis=1, keepdims=True)
            flex.append(axes)
            a = np.cross(axes[0], [0, 1, 0]); abd.append(a / np.linalg.norm(a))
            self.limits_deg.append(fs['flexLimitDesignDeg'])
        self.t_joint = np.asarray(t)            # (5,3,3) local translations
        self.q_joint = np.asarray(q)            # (5,3,4)
        self.R_joint = quat_to_matrix(self.q_joint.reshape(-1, 4)).reshape(5, 3, 3, 3)
        self.flex_axes = np.asarray(flex)       # (5,3,3)
        self.abd_axes = np.asarray(abd)         # (5,3)
        self.thumb_abd = spec['fingers']['1'].get('abduction')   # v7: own palmar-abduction axis and limits
        if self.thumb_abd:
            assert self.thumb_abd['jointName'] == self.joint_names[0][0]
            a = np.asarray(self.thumb_abd['axisLocal'], float); self.abd_axes[0] = a / np.linalg.norm(a)
        self.roll = spec['fingers']['1']['cmcRoll']
        assert self.roll['axisLocal'] == [0, 1, 0] and self.roll['jointName'] == self.joint_names[0][0]
        wa = np.asarray(spec['wristFlexAxisLocal'], float); self.wrist_flex_axis = wa / np.linalg.norm(wa)
        d = np.cross(self.wrist_flex_axis, [0, 1, 0]); self.wrist_dev_axis = d / np.linalg.norm(d)
        self.rest_wrist_world = self.root_t + self.t_forearm + self.R_forearm @ self.t_wrist
        self.bone_order = [self.forearm_name, self.wrist_name] + [n for names in self.joint_names for n in names]
        # fixed-axis rotation bases (fk is the solver's inner loop; profiling showed per-call rebuilds dominating)
        self._Kflex = [_kk(self.flex_axes[:, j]) for j in range(3)]
        self._Kabd = _kk(self.abd_axes)
        self._Kroll, self._Kwf, self._Kwd = _kk([0, 1, 0]), _kk(self.wrist_flex_axis), _kk(self.wrist_dev_axis)
        self._Ky, self._Kx, self._Kz = _kk([0, 1, 0]), _kk([1, 0, 0]), _kk([0, 0, 1])
        self.q_rest_bones = np.vstack([self.q_forearm, self.q_wrist, self.q_joint.reshape(-1, 4)])   # bone_order
        self.calib = None   # filled by calibration.load_overlay

    # ---- DOF handling -------------------------------------------------------------------------
    def rest_dofs(self):
        x = np.zeros(NDOF)
        x[I_POS] = self.rest_wrist_world
        return x

    def bounds(self, overlay=None):
        lo, hi = np.full(NDOF, -np.inf), np.full(NDOF, np.inf)
        b = (overlay or {}).get('dofBoundsDeg', DEFAULT_BOUNDS_DEG)
        for i, name in enumerate(DOF_NAMES[3:], 3):
            key = name if name in b else ('abd_thumb' if name == 'f1_abd' else 'abd' if name.endswith('abd') else None)
            if key:
                lo[i], hi[i] = np.radians(b[key])
        for f in range(5):
            for j in range(3):
                lo[13 + 3 * f + j], hi[13 + 3 * f + j] = np.radians(self.limits_deg[f][j])
        lo[13] = min(lo[13], np.radians(b.get('thumb_cmc_min', -90)))
        lo[I_ROLL], hi[I_ROLL] = np.radians(self.roll['limitDeg'])
        if self.thumb_abd:
            lo[8], hi[8] = np.radians(self.thumb_abd['limitDeg'])
        return lo, hi

    # ---- forward kinematics -------------------------------------------------------------------
    def fk(self, x):
        """Return dict of world rotations/positions.

        wrist: R (3,3), p (3,); joints: R (5,3,3,3), p (5,3,3); forearm: R, p.
        The wrist DOFs place the wrist joint directly; the forearm pivots about the wrist.
        """
        x = np.asarray(x, float)
        Rd = _rk(self._Ky, x[3])[0] @ _rk(self._Kx, x[4])[0] @ _rk(self._Kz, x[5])[0]   # intrinsic YXZ: yaw, pitch, roll
        Rf = Rd @ self.R_forearm
        Rw = Rf @ self.R_wrist @ _rk(self._Kwf, x[6])[0] @ _rk(self._Kwd, x[7])[0]
        pw = x[I_POS]
        pf = pw - Rf @ self.t_wrist
        flex = x[I_FLEX].reshape(5, 3)
        R = np.empty((5, 3, 3, 3)); P = np.empty((5, 3, 3))
        parentR = np.broadcast_to(Rw, (5, 3, 3)); parentP = np.broadcast_to(pw, (5, 3))
        for j in range(3):
            local = self.R_joint[:, j] @ _rk(self._Kflex[j], flex[:, j])
            if j == 0:
                local = local @ _rk(self._Kabd, x[I_ABD])
                local[0] = local[0] @ _rk(self._Kroll, x[I_ROLL])[0]
            P[:, j] = parentP + (parentR @ self.t_joint[:, j, :, None])[..., 0]
            R[:, j] = parentR @ local
            parentR, parentP = R[:, j], P[:, j]
        return {'forearm_R': Rf, 'forearm_p': pf, 'wrist_R': Rw, 'wrist_p': pw, 'R': R, 'p': P}

    def local_quats(self, x):
        """Full local rotations (rest composed with delta) for export, in bone_order. Also forearm local translation."""
        x = np.asarray(x, float)
        Rd = _rk(self._Ky, x[3])[0] @ _rk(self._Kx, x[4])[0] @ _rk(self._Kz, x[5])[0]   # intrinsic YXZ, same as fk
        Rf = Rd @ self.R_forearm
        mats = [Rf, self.R_wrist @ _rot(self.wrist_flex_axis, x[6]) @ _rot(self.wrist_dev_axis, x[7])]
        flex = x[I_FLEX].reshape(5, 3)
        for f in range(5):
            for j in range(3):
                m = self.R_joint[f, j] @ _rot(self.flex_axes[f, j], flex[f, j])
                if j == 0:
                    m = m @ _rot(self.abd_axes[f], x[8 + f])
                    if f == 0:
                        m = m @ _rot([0, 1, 0], x[I_ROLL])
                mats.append(m)
        quats = matrix_to_quat(np.asarray(mats))
        forearm_t_rig = x[I_POS] - Rf @ self.t_wrist - self.root_t
        return forearm_t_rig, quats

    def local_quats_batch(self, X):
        """Vectorized local_quats() over an array X (N, 29) -> (forearm_t_rig (N, 3), quats (N, 17, 4))."""
        X = np.asarray(X, float)
        n = len(X)
        if n == 0:
            return np.zeros((0, 3), dtype=float), np.zeros((0, 17, 4), dtype=float)
        Rd = _rk(self._Ky, X[:, 3]) @ _rk(self._Kx, X[:, 4]) @ _rk(self._Kz, X[:, 5])
        Rf = Rd @ self.R_forearm
        Rw_loc = self.R_wrist @ _rk(self._Kwf, X[:, 6]) @ _rk(self._Kwd, X[:, 7])
        flex = X[:, I_FLEX].reshape(n, 5, 3)
        mats = np.empty((n, 17, 3, 3), dtype=float)
        mats[:, 0] = Rf
        mats[:, 1] = Rw_loc
        for j in range(3):
            K0, K2 = self._Kflex[j]
            ang = flex[:, :, j][..., None, None]
            Rj = self.R_joint[:, j][None] @ (EYE3 + np.sin(ang) * K0[None] + (1.0 - np.cos(ang)) * K2[None])
            if j == 0:
                Ka0, Ka2 = self._Kabd
                a_ang = X[:, I_ABD][..., None, None]
                Rj = Rj @ (EYE3 + np.sin(a_ang) * Ka0[None] + (1.0 - np.cos(a_ang)) * Ka2[None])
                Kr0, Kr2 = self._Kroll[0][0], self._Kroll[1][0]
                r_ang = X[:, I_ROLL][:, None, None]
                Rj[:, 0] = Rj[:, 0] @ (EYE3 + np.sin(r_ang) * Kr0 + (1.0 - np.cos(r_ang)) * Kr2)
            mats[:, 2 + np.arange(5) * 3 + j] = Rj
        quats = matrix_to_quat(mats)
        forearm_t_rig = X[:, I_POS] - (Rf @ self.t_wrist) - self.root_t
        return forearm_t_rig, quats

    def bone_world(self, x):
        """4x4 world matrices for all 17 bones in bone_order (for skinning)."""
        k = self.fk(x)
        out = np.tile(np.eye(4), (17, 1, 1))
        out[0, :3, :3], out[0, :3, 3] = k['forearm_R'], k['forearm_p']
        out[1, :3, :3], out[1, :3, 3] = k['wrist_R'], k['wrist_p']
        out[2:, :3, :3] = k['R'].reshape(15, 3, 3)
        out[2:, :3, 3] = k['p'].reshape(15, 3)
        return out


DEFAULT_BOUNDS_DEG = {
    # Design estimates for a seated pianist, not measured ranges. Recorded in the calibration overlay.
    # arm_roll +-45 (was 25): v7's thumb folds toward the little finger, so lowering it onto a key in an
    # octave needs forearm rotation; real pronation/supination is ~70-90 deg each way.
    'arm_yaw': [-40, 40], 'arm_pitch': [-28, 25], 'arm_roll': [-45, 45],
    'wrist_flex': [-35, 35], 'wrist_dev': [-20, 20],
    # abduction widened from +-15 / +-30: with those the octave chord C4-E4-G4-C5 (1-2-3-5) ended 1.5-8 mm
    # off the keys; +-25 / +-40 reach it. Still estimates; needs anatomical review on the mesh.
    # +-30 / little +-40 helped a single chord keyframe but made full runs worse (total score 27.1 -> 30.9).
    'abd': [-25, 25], 'abd_thumb': [-40, 40],
    'f5_abd': [-35, 35],   # little finger spreads further than the others; +-25 capped the octave span (~160 mm)
    # solver override of the manifest's thumb CMC lower flex limit (-8): renders at -20/-30 still look human,
    # and -8 left C in C-E-G-C 5 mm out of reach. Design estimate; reported to Codex for the rig manifest.
    'thumb_cmc_min': -30,
    # thumb_roll comes from the manifest (cmcRoll.limitDeg) in Hand.bounds
}


def rig_paths(version):
    if version not in ('v7', 'v8'):
        raise ValueError(f'Unsupported hand asset {version}')
    folder = WORKSHOP / f'blender-{version}'
    return folder/f'hands-{version}.glb', folder/f'hands-{version}.rig.json'


def load_hands(keyboard_layout, version='v8'):
    glb, rig_json = rig_paths(version)
    doc, accessor = read_glb(glb)
    manifest = json.loads(rig_json.read_text())
    if manifest.get('revision') != 'blender-hands-' + version:
        raise ValueError(f"Unexpected rig revision {manifest.get('revision')}")
    T = keyboard_layout['handSceneTranslationM']
    hands = {s: Hand(s, doc, accessor, manifest, T) for s in ('L', 'R')}
    for hand in hands.values():
        hand.asset_version = version
    return hands, doc, accessor, manifest
