"""PianoMotion10M output (MANO pose per frame) -> 3D hand joints.   Run with .venv-pm:

  python mano_fk.py <titanic-pm.npz from run_pm.py> <out joints.npz>

Needs external/PianoMotion10M/mano/MANO_RIGHT.pkl (the user downloads it from mano.is.tue.mpg.de; non-commercial licence).
As in their datasets/show.py: both hands use the RIGHT model with zero shape; the left hand is the result mirrored in x.
Output per hand (T, 21, 3) metres in their camera frame (x along the image, y down the image, z away from the camera),
joints ordered like FurElise: 0 wrist, 1-4 thumb, 5-8 index, 9-12 middle, 13-16 ring, 17-20 little (last = fingertip).
"""
import os
import sys

import numpy as np
import smplx
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
MANO = os.path.abspath(os.path.join(HERE, '..', '..', '..', 'external', 'PianoMotion10M', 'mano', 'MANO_RIGHT.pkl'))
TIP_VERTS = {'thumb': 744, 'index': 320, 'middle': 443, 'ring': 554, 'little': 671}     # usual MANO fingertip vertices
# smplx MANO joints: 0 wrist, 1-3 index, 4-6 middle, 7-9 little, 10-12 ring, 13-15 thumb
CHAINS = [([13, 14, 15], 'thumb'), ([1, 2, 3], 'index'), ([4, 5, 6], 'middle'), ([10, 11, 12], 'ring'), ([7, 8, 9], 'little')]


def joints(layer, h):
    """h: (T, 51) = translation 3, global rotation 3, finger pose 45."""
    t = torch.tensor(h, dtype=torch.float32)
    out = layer(global_orient=t[:, 3:6], hand_pose=t[:, 6:51], betas=torch.zeros(len(t), 10), transl=t[:, :3])
    J, V = out.joints[:, :16].detach().numpy(), out.vertices.detach().numpy()
    cols = [J[:, 0]]
    for idx, name in CHAINS:
        cols += [J[:, i] for i in idx] + [V[:, TIP_VERTS[name]]]
    return np.stack(cols, 1)


if __name__ == '__main__':
    if not os.path.exists(MANO):
        raise SystemExit(f'missing {MANO}: download MANO_RIGHT.pkl from mano.is.tue.mpg.de and put it there')
    z = np.load(sys.argv[1])
    layer = smplx.create(MANO, 'mano', use_pca=False, is_rhand=True, flat_hand_mean=False)
    R, L = joints(layer, z['right']), joints(layer, z['left'])
    L[..., 0] *= -1                                                    # their left hand = mirrored right model
    for name, J in (('right', R), ('left', L)):
        bones = np.linalg.norm(np.diff(J[:, [5, 6, 7, 8]], axis=1), axis=-1)            # index finger segments
        assert bones.std(0).max() < 1e-4, 'bone lengths change over time: wrong joint order'
        span = np.linalg.norm(J[:, 12] - J[:, 0], axis=1)
        print(f'{name}: index segments {np.round(bones.mean(0) * 1000, 1)} mm, wrist to middle tip median {np.median(span) * 1000:.0f} mm '
              f'(range {span.min() * 1000:.0f}-{span.max() * 1000:.0f})')
    np.savez(sys.argv[2], right=R, left=L, fps=float(z['fps']))
    print('wrote', sys.argv[2], R.shape)
