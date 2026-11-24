"""Keyboard descriptor: moving key frames, contact regions, colliders (box, boxUnion, taperedBox)."""

import json
import os
from pathlib import Path

import numpy as np

# HAND_SOLVER_LAYOUT selects another layout (e.g. trial-keyboard-layout.json); outputs then go to out-trial/
TRIAL = os.environ.get('HAND_SOLVER_LAYOUT')
LAYOUT_PATH = Path(TRIAL).resolve() if TRIAL else Path(__file__).resolve().parent.parent / 'hand-workshop' / 'keyboard-layout-v2.json'


def _prims(col):
    """Collision -> list of (centre, half extents, top half-width x) in moving-key-local."""
    if col['type'] == 'box':
        h = np.array(col['halfExtentsM'], float)
        return [(np.zeros(3), h, h[0])]
    if col['type'] == 'boxUnion':
        return [(np.array(b['centerLocalM'], float), np.array(b['halfExtentsM'], float), b['halfExtentsM'][0]) for b in col['boxes']]
    if col['type'] == 'taperedBox':   # half-width interpolates from base to top along Y; depth constant
        h = np.array([col['baseWidthM'] / 2, col['heightM'] / 2, col['depthM'] / 2])
        return [(np.zeros(3), h, col['topWidthM'] / 2)]
    raise ValueError(f"unsupported collision type {col['type']}")


class Keyboard:
    def __init__(self, path=LAYOUT_PATH):
        self.layout = json.loads(Path(path).read_text())
        self.revision = self.layout['revision']
        keys = self.layout['keys']
        assert len(keys) == 88 and [k['pitch'] for k in keys] == list(range(21, 109))
        self.pitch0 = 21
        self.white = np.array([k['white'] for k in keys])
        self.rest_pos = np.array([k['restPositionM'] for k in keys], float)
        self.half = np.array([k['geometry']['sizeM'] for k in keys], float) / 2   # overall extent (near/top tests)
        self.pivot = np.array([k['motion']['pivotLocalM'] for k in keys], float)
        self.max_angle = np.array([k['motion']['maxAngleRad'] for k in keys], float)
        for k in keys:
            assert k['motion']['axisLocal'] == [1, 0, 0] and k['collision']['frame'] == 'moving-key-local'
            assert np.allclose(np.array(k['restMatrix']).reshape(4, 4, order='F')[:3, :3], np.eye(3))
        # up to two primitives per key (single ones duplicated) so distances vectorise as (K, 2)
        pr = [_prims(k['collision']) for k in keys]
        assert all(1 <= len(p) <= 2 for p in pr)
        pr = [p if len(p) == 2 else p * 2 for p in pr]
        self.prim_c = np.array([[q[0] for q in p] for p in pr])
        self.prim_h = np.array([[q[1] for q in p] for p in pr])
        self.prim_top = np.array([[q[2] for q in p] for p in pr])
        self.two = ~(np.all(self.prim_c[:, 0] == self.prim_c[:, 1], 1) & np.all(self.prim_h[:, 0] == self.prim_h[:, 1], 1))
        # contact regions: up to two rectangles per key (v1 contactRegion or v2 contactRegions); nearest wins
        regs = [k.get('contactRegions') or [k['contactRegion']] for k in keys]
        assert all(1 <= len(r) <= 2 for r in regs)
        regs = [r if len(r) == 2 else r * 2 for r in regs]
        lo = lambda c: [c['xMin'], c['surfaceY'], c['zMin']]
        hi = lambda c: [c['xMax'], c['surfaceY'], c['zMax']]
        self.region_lo = np.array([lo(r[0]) for r in regs]); self.region_hi = np.array([hi(r[0]) for r in regs])
        self.region2_lo = np.array([lo(r[1]) for r in regs]); self.region2_hi = np.array([hi(r[1]) for r in regs])
        self.body = [(np.array(b['positionM']), np.array(b['sizeM']) / 2) for b in self.layout['bodyColliders']]
        # self-check against the descriptor's fully depressed matrices
        for i in (0, 1, 39, 87):
            assert np.allclose(self.matrix(i, self.max_angle[i]), np.array(keys[i]['fullyDepressedMatrix']).reshape(4, 4, order='F'), atol=1e-9)

    def project(self, ki, p):
        """Nearest point of key ki's playable top (front region or narrow rear region), key-local."""
        a = np.clip(p, self.region_lo[ki], self.region_hi[ki])
        b = np.clip(p, self.region2_lo[ki], self.region2_hi[ki])
        return a if np.sum((p - a) ** 2) <= np.sum((p - b) ** 2) else b

    def index(self, pitch):
        return int(pitch) - self.pitch0

    def frame(self, i, angle):
        """Rotation (3,3) and origin (3,) of key i's moving local frame at hinge angle (radians, +down)."""
        c, s = np.cos(angle), np.sin(angle)
        R = np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
        o = self.rest_pos[i] + self.pivot[i] - R @ self.pivot[i]
        return R, o

    def matrix(self, i, angle):
        R, o = self.frame(i, angle)
        M = np.eye(4); M[:3, :3] = R; M[:3, 3] = o
        return M

    def frames(self, idx, angles):
        """Vectorised frames for key indices idx (K,) and angles (K,) -> R (K,3,3), o (K,3)."""
        c, s = np.cos(angles), np.sin(angles)
        z, one = np.zeros_like(c), np.ones_like(c)
        R = np.stack([np.stack([one, z, z], -1), np.stack([z, c, -s], -1), np.stack([z, s, c], -1)], 1)
        o = self.rest_pos[idx] + self.pivot[idx] - np.einsum('kab,kb->ka', R, self.pivot[idx])
        return R, o

    def signed_distance(self, points, radii, idx, angles, frames=None):
        """Signed distance from spheres (P,3)/(P,) to key colliders idx at angles -> (P,K). Negative = penetration.

        shortcut: the tapered side uses the box distance at the point's height (exact inside the key, slightly
        under-estimates outside the slanted face, < 0.3 mm here); upgrade if black-key grazing becomes critical.
        """
        R, o = frames if frames is not None else self.frames(idx, angles)
        local = np.matmul(points[None, :, :] - o[:, None, :], R)              # (K,P,3) = R^T (p - o)
        best = self._prim_sd(local, idx, 0)
        two = self.two[idx]
        if two.any():
            best[two] = np.minimum(best[two], self._prim_sd(local[two], idx[two], 1))
        return best.T - radii[:, None]

    def _prim_sd(self, local, idx, j):
        c, h, top = self.prim_c[idx, j][:, None], self.prim_h[idx, j][:, None], self.prim_top[idx, j][:, None]
        qx, qy, qz = local[..., 0] - c[..., 0], local[..., 1] - c[..., 1], local[..., 2] - c[..., 2]
        hy = h[..., 1]
        u = np.clip((qy + hy) / (2 * hy), 0, 1)
        dx = np.abs(qx) - (h[..., 0] + (top - h[..., 0]) * u)
        dy = np.abs(qy) - hy
        dz = np.abs(qz) - h[..., 2]
        out = np.sqrt(np.maximum(dx, 0) ** 2 + np.maximum(dy, 0) ** 2 + np.maximum(dz, 0) ** 2)
        return out + np.minimum(np.maximum(np.maximum(dx, dy), dz), 0)

    def sd_grad(self, points, keys, R, o):
        """World gradient of the key signed distance at one point per key (points (P,3), keys (P,), R (P,3,3), o (P,3)).
        shortcut: ignores the taper's slope (black-key side faces lean ~8 deg); fine for a Gauss-Newton step."""
        local = np.einsum('pba,pb->pa', R, points - o)
        best_sd, best_g = np.full(len(points), np.inf), np.zeros((len(points), 3))
        for j in range(2):
            c, h, top = self.prim_c[keys, j], self.prim_h[keys, j], self.prim_top[keys, j]
            q = local - c
            u = np.clip((q[:, 1] + h[:, 1]) / (2 * h[:, 1]), 0, 1)
            heff = h.copy(); heff[:, 0] = h[:, 0] + (top - h[:, 0]) * u
            d = np.abs(q) - heff
            out = np.maximum(d, 0); no = np.linalg.norm(out, axis=1)
            sd = no + np.minimum(d.max(1), 0)
            g = np.where(no[:, None] > 0, np.sign(q) * out / np.maximum(no, 1e-12)[:, None], 0.0)
            inside = no == 0
            ax = d.argmax(1)
            g[inside, ax[inside]] = np.sign(q[inside, ax[inside]])
            better = sd < best_sd
            best_sd[better], best_g[better] = sd[better], g[better]
        return np.einsum('pab,pb->pa', R, best_g)

    def body_grad(self, points):
        """World gradient of the case distance (nearest body box) at each point."""
        best_sd, best_g = np.full(len(points), np.inf), np.zeros((len(points), 3))
        for c, h in self.body:
            q = points - c; d = np.abs(q) - h
            out = np.maximum(d, 0); no = np.linalg.norm(out, axis=1)
            sd = no + np.minimum(d.max(1), 0)
            g = np.where(no[:, None] > 0, np.sign(q) * out / np.maximum(no, 1e-12)[:, None], 0.0)
            inside = no == 0; ax = d.argmax(1)
            g[inside, ax[inside]] = np.sign(q[inside, ax[inside]])
            better = sd < best_sd
            best_sd[better], best_g[better] = sd[better], g[better]
        return best_g

    def body_distance(self, points, radii):
        out = []
        for c, h in self.body:
            q = np.abs(points - c) - h
            out.append(np.linalg.norm(np.maximum(q, 0), axis=-1) + np.minimum(q.max(-1), 0) - radii)
        return np.min(out, axis=0)

    def near(self, x_lo, x_hi):
        """Key indices whose box overlaps the X interval."""
        return np.nonzero((self.rest_pos[:, 0] + self.half[:, 0] >= x_lo) & (self.rest_pos[:, 0] - self.half[:, 0] <= x_hi))[0]
