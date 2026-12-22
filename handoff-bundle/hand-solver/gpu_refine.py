"""Whole-trajectory refinement of both hands on the GPU (PyTorch autograd + Adam).

Every frame of both hands is one set of variables. One loss holds every requirement at once, so no stage undoes another:
  contact   lowest pad point of a pressing finger on its key's contact region (key moving on our schedule), touch..off
  slip      that point stays put on the key while held
  keys      collision spheres + tip skin of every finger outside the keys (a pressing pad may sink into its own key)
  body      spheres outside the piano case
  hands     left/right spheres apart; fingers of one hand apart
  couple    middle/ring and ring/little bend difference within COUPLE_DEG
  smooth    joint acceleration (and a little velocity)
  prior     stay near the initial motion (the retargeted source performance carries the style)
Joint limits by projection after each step. Units inside: mm and degrees, so weights compare.

Used by retarget_hthesia.retarget_file(..., refine=True); runs on CUDA when present, else CPU (slow).
"""

import os
import time
import motion_profile

import numpy as np
import torch

from gen.generate import RATIO
from solver import U4

W = {'contact': 10.0, 'slip': 2.0, 'keys': 20.0, 'body': 20.0, 'hands': 10.0, 'fingers': 12.0, 'couple': 0.08,
     'acc': 0.5, 'jerk': 1.2, 'wrist_smooth': 6.0, 'abd_smooth': 8.0, 'vel': 0.015, 'prior_f': 0.006, 'prior_w': 0.003, 'path_w': 0.05, 'wspeed': 5.0, 'fspeed': 2.5, 'wristh': 1.0, 'steep': 0.6, 'lift': 5.0,
     'ready': .225, 'fixed_pad': 3., 'thumb_contact': 10.0}  # thumb contact weight multiplier: the flat thumb lifted 2-3 mm off held keys once the wrist
                             # followed hand_path (clip 8-22: 84% -> 100% within 1.5 mm; key penetration 3.6 -> 4.5 mm)
W_LOCK = {'hold_pin': 42.0, 'hold_step': 6.0, 'own_key_pad': 90.0, 'good_support': 10.0, 'arm_calm': 1.0, 'restrike_lift': 120.0, 'natural_hand': 1.0,
          'grip_calm': 1500.0}   # acc of a still wrist is tiny (Boyd: term 0.03 of ~400 at 60, no effect)
OWN_KEY_ALLOW_MM = 0.20
FINGER_MARGIN_LOCK_MM = 3.0
ARM_VEL_CAP_DEG = 0.50
RESTRIKE_LIFT_MM = 9.0
# jerk: third-difference smoothing (removes the per-frame tremor the source carries); wrist_smooth: the wrist's 8 DOFs get
# acc and jerk weights this many times the fingers' (the optimizer otherwise shakes the wrist to settle contact/keys);
# abd_smooth: the same for the five finger spreads (their free fingers swing sideways ~3 Hz: Titanic ring at 11/14.5 s)
ITERS = int(os.environ.get('REFINE_ITERS', 420))
TIP_STRIDE = 3           # every 3rd vertex of the solver's tip sub-cloud (~15 per finger) for the key checks
LR = 0.3                 # Adam step in mm / deg
KEY_MARGIN_MM = 0.8      # clearance kept from keys that are not being pressed
PRESS_MARGIN_MM = float(os.environ.get('REFINE_PRESS_MARGIN', -2.5))   # a pressing finger may rest this deep on a neighbour key
                         # (the thumb plays on its side across the next white key; 1 mm does not move a key)
HAND_MARGIN_MM = 3.0
FINGER_MARGIN_MM = 2.2
COUPLE_DEG = 18.0
FREE_SIGMA = float(os.environ.get('REFINE_FREE_SIGMA', 10.0))   # frames: a finger that is not pressing starts from (and is
                          # held to) the source pose blurred this much. The free fingers copied the source's own restless
                          # motion; switching off the collision/coupling rules changed nothing (ablation 2026-11-16).
FREE_PAD = 10             # frames before touch / after end in which a finger still counts as busy
FREE_CAP_DEG = 3.0        # joint speed of a free finger above this (deg/frame) is penalized (W.fspeed)
# Style targets measured from real pianists (ruler/style_targets.json: FurElise statistics, 975 strikes; ours p2 in brackets):
WRIST_H_MIN_MM = float(os.environ.get('REFINE_WRIST_H', 22.0))   # wrist above the striking fingertip, fingers 2-5: median 36 (24)
STEEP_MAX_DEG = float(os.environ.get('REFINE_STEEP', 48.0))      # distal segment angle from flat: elongated pad touch (prevents vertical clawing)
LIFT_CAP_MM = float(os.environ.get('REFINE_LIFT', 3.0))          # fingertip above its key TOP before the strike; the ruler's 5.5 mm (ours 19) is
                                                                  # measured to the strike and includes key travel: pianists press from the key
LIFT_WIN_S = 0.25                                                 # ... over this long before touch
WRIST_CAP_MM = 8.0        # wrist speed above this (mm/frame) is penalized (W.wspeed): at big leaps the held finger pinned
                          # the hand, which then raced 18-20 mm/frame to the next key (Titanic L 54.2 s, R 15.25 s)
PAD_X_M, PAD_Z_M = 0.004, 0.002    # keep the pad this far inside the contact region (x sides, z ends)
NEAR_MARGIN_M = 0.015    # keys this close to a sphere's x extent are checked (refreshed every REFRESH iterations)
REFRESH = 200


def _default_chunk():
    raw = os.environ.get('REFINE_CHUNK', '').strip()
    if raw and raw.lower() != 'auto':
        return max(120, int(raw))
    if torch.cuda.is_available():
        try:
            gb = torch.cuda.get_device_properties(0).total_memory / (1024 ** 3)
            if gb >= 11.0:
                return 6400
            if gb >= 7.5:
                return 5400
            if gb >= 5.5:
                return 3200
            return 1350
        except Exception:
            return 1350
    return 900


CHUNK = _default_chunk()   # frames per GPU window (auto-sized from GPU VRAM unless REFINE_CHUNK is set)
# playing posture (dof degrees), shared with own_gen: forearm nearly horizontal/parallel to the hand (~0 to +3 deg),
# elbow raised level with the keys, wrist with slight natural drop.
ARM_PITCH_DEG, WRIST_FLEX_DEG = -18.5, -12.0
WRIST_Y_LIFT_M = 0.011                              # raised wrist/elbow so the forearm stays nearly horizontal
# resting spread of fingers 2-5 (deg), kept in step with own_gen.PLAY_ABD_DEG
REST_ABD_DEG = {'L': [2.0, 0.0, -1.5, -3.0], 'R': [-2.0, 0.0, 1.5, 3.0]}
if 'noclose' not in os.environ.get('KEYTYR_EXP', ''):   # idle fingers fold toward the middle finger (own_gen.PLAY_ABD_DEG 'close')
    REST_ABD_DEG = {'L': [-12.0, 0.0, 6.0, 4.0], 'R': [12.0, 0.0, -6.0, -4.0]}
OFF_PIN_S, OFF_PIN_GAIN = 0.09, 2.0                 # contact held harder this long before each finger lets go
OVERLAP = 60                                        # frames shared by neighbouring windows, cross-faded
TAU_MM = 0.5             # soft-min temperature of the lowest pad point (lateral position only; the height is the hard min)

DEG = np.pi / 180


def _rot(axis, ang):
    """Rodrigues: axis (...,3) broadcast to ang's shape, ang (...) -> (...,3,3)."""
    a = axis.expand(*ang.shape, 3)
    z = torch.zeros_like(ang)
    K = torch.stack([torch.stack([z, -a[..., 2], a[..., 1]], -1), torch.stack([a[..., 2], z, -a[..., 0]], -1),
                     torch.stack([-a[..., 1], a[..., 0], z], -1)], -2)
    s, c = torch.sin(ang)[..., None, None], torch.cos(ang)[..., None, None]
    return torch.eye(3, device=ang.device, dtype=ang.dtype) + s * K + (1 - c) * (K @ K)


def _skew_pair(axis):
    """Precompute skew-symmetric matrix K and K@K for a constant unit axis (..., 3)."""
    z = torch.zeros_like(axis[..., 0])
    K = torch.stack([
        torch.stack([z, -axis[..., 2], axis[..., 1]], -1),
        torch.stack([axis[..., 2], z, -axis[..., 0]], -1),
        torch.stack([-axis[..., 1], axis[..., 0], z], -1),
    ], -2)
    return K, K @ K


def _rot_pre(K, K2, eye3, ang):
    """Rodrigues rotation using precomputed K and K@K."""
    s = torch.sin(ang)[..., None, None]
    c1 = 1.0 - torch.cos(ang)[..., None, None]
    return eye3 + s * K + c1 * K2


def _pad(clouds):
    n = max(len(c) for c in clouds)
    return np.stack([np.concatenate([c, np.repeat(c[-1:], n - len(c), 0)]) for c in clouds])


class TorchHand:
    """Batched copy of rig.Hand.fk and solver.HandSolver.geometry (checked against them in self_check)."""

    def __init__(self, hs, dev):
        h = hs.h
        T = lambda a: torch.as_tensor(np.asarray(a, float), dtype=torch.float32, device=dev)
        self.hs, self.dev = hs, dev
        self.Rf0, self.Rw0, self.tw = T(h.R_forearm), T(h.R_wrist), T(h.t_wrist)
        self.Rj, self.tj = T(h.R_joint), T(h.t_joint)
        self.flex, self.abd = T(h.flex_axes), T(h.abd_axes)
        self.wf, self.wd = T(h.wrist_flex_axis), T(h.wrist_dev_axis)
        self.ex, self.ey, self.ez = T([1, 0, 0]), T([0, 1, 0]), T([0, 0, 1])
        self.eye3 = torch.eye(3, dtype=torch.float32, device=dev)
        self._k_ex = _skew_pair(self.ex)
        self._k_ey = _skew_pair(self.ey)
        self._k_ez = _skew_pair(self.ez)
        self._k_wf = _skew_pair(self.wf)
        self._k_wd = _skew_pair(self.wd)
        self._k_flex = [_skew_pair(self.flex[:, j]) for j in range(3)]
        self._k_abd = _skew_pair(self.abd)
        self.tips, self.tip_sub = T(_pad(hs.tips)), T(_pad([c[::TIP_STRIDE] for c in hs.tip_sub]))
        self.tip_mean = self.tips.mean(1)
        self.tip_dir = T(np.stack([c[np.argmax(np.linalg.norm(c, axis=1))] for c in hs.tips]))   # (5,3) distal joint -> fingertip end, local
        self.tipy = T(h.calib['tipY'] - hs.seg_r[:, 2])
        self.palm = T(hs.palm_segs)
        self.U4, self.u3 = T(U4), T([0.0, 0.5, 1.0])
        self.arm_u = T([0.25, 0.6, 1.0])
        self.r = T(hs.sph_r)
        self.ratio = T(RATIO)

    def fk(self, X):
        N = X.shape[0]
        Rf = _rot_pre(*self._k_ey, self.eye3, X[:, 3]) @ _rot_pre(*self._k_ex, self.eye3, X[:, 4]) @ _rot_pre(*self._k_ez, self.eye3, X[:, 5]) @ self.Rf0
        Rw = Rf @ self.Rw0 @ _rot_pre(*self._k_wf, self.eye3, X[:, 6]) @ _rot_pre(*self._k_wd, self.eye3, X[:, 7])
        pw = X[:, :3]
        pf = pw - (Rf @ self.tw[:, None])[..., 0]
        flex = X[:, 13:28].reshape(N, 5, 3)
        pR, pP = Rw[:, None].expand(N, 5, 3, 3), pw[:, None].expand(N, 5, 3)
        Rs, Ps = [], []
        for j in range(3):
            local = self.Rj[:, j] @ _rot_pre(*self._k_flex[j], self.eye3, flex[:, :, j])
            if j == 0:
                local = local @ _rot_pre(*self._k_abd, self.eye3, X[:, 8:13])
                local = torch.cat([(local[:, 0] @ _rot_pre(*self._k_ey, self.eye3, X[:, 28]))[:, None], local[:, 1:]], 1)
            P = pP + (pR @ self.tj[:, j][..., None])[..., 0]
            R = pR @ local
            Rs.append(R); Ps.append(P); pR, pP = R, P
        return Rf, pf, Rw, pw, torch.stack(Rs, 2), torch.stack(Ps, 2)    # R (N,5,3,3,3), P (N,5,3,3)

    def fit_targets(self, X):
        """Pad centres (N,5,3), distal rotations (N,5,3,3), and middle-knuckle palm axis (N,3) for Stage-1 fit."""
        _, _, _, pw, R, P = self.fk(X)
        R2, P2 = R[:, :, 2], P[:, :, 2]
        tip_c = P2 + torch.einsum('fb,nfab->nfa', self.tip_mean, R2)
        return tip_c, R2, P[:, 2, 0] - pw

    def tip_subset(self, P2, R2, fi, ff):
        """Transform tip clouds only for selected (frame, finger) pairs -> (M, V, 3)."""
        if len(fi) == 0:
            return P2.new_zeros((0, self.tips.shape[1], 3))
        return P2[fi, ff][:, None] + torch.bmm(self.tips[ff], R2[fi, ff].transpose(1, 2))

    def geometry(self, X, extra=False, need_tips=True, need_tip_c=True):
        """-> spheres (N,72,3), tip clouds (N,5,V,3) or centres (N,5,3) if need_tips=False, tip sub-clouds (N,5,Vs,3)."""
        N = X.shape[0]
        Rf, pf, Rw, pw, R, P = self.fk(X)
        R2, P2 = R[:, :, 2], P[:, :, 2]
        R2_t = R2.transpose(-1, -2)
        if need_tips:
            tips = P2[:, :, None] + torch.matmul(self.tips, R2_t)
        elif need_tip_c:
            tips = P2 + torch.einsum('fb,nfab->nfa', self.tip_mean, R2)
        else:
            tips = None
        sub = P2[:, :, None] + torch.matmul(self.tip_sub, R2_t)
        end = torch.stack([P[:, :, 1], P[:, :, 2], P2 + R2[..., 1] * self.tipy[None, :, None]], 2)   # (N,5,3,3)
        fsph = P[:, :, :, None] + self.u3[None, None, None, :, None] * (end - P)[:, :, :, None]
        pa = pw[:, None] + torch.einsum('sb,nab->nsa', self.palm[:, 0], Rw)
        pb = pw[:, None] + torch.einsum('sb,nab->nsa', self.palm[:, 1], Rw)
        palm = pa[:, :, None] + self.U4[None, None, :, None] * (pb - pa)[:, :, None]
        arm = pw[:, None] + self.arm_u[None, :, None] * (pf - pw)[:, None]
        sph = torch.cat([fsph.reshape(N, 45, 3), palm.reshape(N, -1, 3), arm], 1)
        if extra:
            if need_tips:
                return sph, tips, sub, (pw, R2, P[:, 2, 0] - pw, pf)
            return sph, tips, sub, (pw, R2, P[:, 2, 0] - pw, pf, P2)
        return sph, tips, sub


def full_x(Z, scale, ratio, dip_free=False, dip_bias=None):
    """Optimised variables (mm/deg) -> DOFs (m/rad) with DIP = ratio * PIP (or bounded independent DIP in V5)."""
    X = Z * scale
    f5 = X[:, 13:28].view(-1, 5, 3)
    distal = f5[:, :, 1] * ratio
    if dip_bias is not None:
        distal = distal + dip_bias
    if dip_free:
        # V5 Phase 4: thumb IP stays tendon-coupled; fingers 2-5 gain bounded independent DIP articulation
        # (±14 deg smooth tanh around contextual equilibrium, strictly inside anatomical [-2, 51.5] deg).
        diff = f5[:, 1:, 2] - distal[:, 1:]
        d25 = torch.clamp(distal[:, 1:] + 0.244 * torch.tanh(diff / 0.28), min=-0.035, max=0.90)
        distal = torch.cat([distal[:, :1], d25], dim=1)
    elif ratio.ndim == 2:
        # Retain thumb coupling. Other distal joints can yield within a bounded
        # residual around the contact-dependent tendon target.
        diff = f5[:, 1:, 2] - distal[:, 1:]
        distal = torch.cat([distal[:, :1], distal[:, 1:] + .085*torch.tanh(diff/.17)], dim=1)
    f5_out = torch.stack([f5[:, :, 0], f5[:, :, 1], distal], dim=2).reshape(-1, 15)
    return torch.cat([X[:, :13], f5_out, X[:, 28:]], 1)


def distal_curl_deg(distal, palm_axis):
    """Finger direction in the keyboard's sagittal plane. Backfolds exceed 90 degrees."""
    forward_axis = torch.nn.functional.normalize(palm_axis[:, ::2], dim=-1)
    forward = (distal[..., ::2] * forward_axis[:, None]).sum(-1)
    return torch.rad2deg(torch.atan2((-distal[..., 1]).clamp_min(.001), forward))


def _box_sd(local, c, h, top):
    """Signed distance of key-local points to tapered boxes. local (...,3), c/h (...,3), top (...)."""
    q = local - c
    hy = h[..., 1]
    u = torch.clamp((q[..., 1] + hy) / (2 * hy), 0, 1)
    dx = q[..., 0].abs() - (h[..., 0] + (top - h[..., 0]) * u)
    dy = q[..., 1].abs() - hy
    dz = q[..., 2].abs() - h[..., 2]
    d = torch.stack([dx, dy, dz], -1)
    out = torch.clamp(d, min=0).pow(2).sum(-1).add(1e-12).sqrt()
    return out + torch.clamp(d.max(-1).values, max=0)


# 'armweight' (default since 2026-11-23; KEYTYR_EXP=noarmweight turns it off): arm weight follows the dynamics inside the refinement. A sink planned in own_gen
# alone was smoothed away here (wrist height tracking 0.14-0.38 against the calm-arm velocity costs), so loud and soft
# strikes looked alike. Each strike group gets a sink of 2-16 mm (+2 per extra chord note, up to 4) by its loudness
# relative to this hand's own range in the window, peaking 30-60 ms after the key goes down and settling over 50-110 ms.
# Bench (tasks/variant-bench-armw.json, -armw3.json against -curl.json): loud-strike sink My Heart -5.8 -> -10.6 mm,
# Spirited -1.7 -> -5.5, technique -7.4 -> -10.9, Big Ass -4.1 -> -4.7, Boyd -2.1 -> -2.9; soft strikes nearly unchanged;
# notes on key equal on 4 windows, technique 0.969 -> 0.961 (one note 1.47 -> 1.55 mm); keys max within 0.1 mm.
# A looser pull (x1.0, floor 0.4) did not bring that note back and sank less, so x1.6 / 0.6 stay.
ARM_WEIGHT = motion_profile.ARM_WEIGHT
ARM_PULL, ARM_FLOOR = 1.6, 0.6   # pull of the sink target, share of the sink the wrist floor gives way

# Finger experiments (KEYTYR_EXP, 2026-11-23; user: idle middle/ring fingers stick out straight to dodge keys):
#  'tendon'   an idle finger's bend target follows its neighbours (middle-ring and ring-little 0.5, index-middle 0.25:
#             shared extensor tendons), and the idle-finger shape is held twice as firmly
#  'curlhide' over the black keys an idle finger dodges by curling its middle joint (+18 deg) instead of straightening
#             its knuckle (the old rule cut the knuckle bend by 65 %, which reads as a stiff pointing finger)
#  'midfront' a white key between two black keys is played in front of the black keys when no finger of that hand is
#             on a black key (the long middle finger landed 6-14 mm into the slot and curved around a black key)
_FX = os.environ.get('KEYTYR_EXP', '')
TENDON, CURL_HIDE, MID_FRONT = 'tendon' in _FX, 'curlhide' in _FX, 'midfront' in _FX
#  'slothop'   a finger moving to another key across a black key lifts 4 mm above the black-key top mid-way (it
#             skimmed the black key at 6 mm over the white top and looked like it slid across)
#  'handshare' a finger's sideways swing (abduction) faster than 1.2 deg/frame is costly, so the hand moves with it
#  'knuckle'   an idle finger keeps its knuckle bent at least 8 deg (idle knuckles sat at 3-5 deg against 11-23 deg
#             while pressing, so idle fingers pointed straight out)
#  DEFAULT since 2026-11-23 (off: 'noknuckle'). tasks/variant-bench-fk1.json vs base3, 6 windows: idle knuckle under
#  5 deg 67/75/76/40/64/55 % -> 2/11/15/14/16/17 % (boyd/bigass/heart/spirit/tech/fujii); within equal except bigass
#  0.99 -> 0.98 (one note 1.47 -> 1.58 mm); keysMm +0.2-0.4 on boyd/bigass/tech (bigass: left little finger clips
#  G#2 hopping F#2 -> F3), -0.2/-0.5 on heart/fujii. With 'tendon' (fk2) keys rose more (+0.77 mm summed), so tendon
#  stays opt-in. 'curlhide' is what dropped spirit within 0.93 -> 0.90 in the knuckle+curlhide+tendon set (fknk).
_TOKENS = motion_profile.EXP_TOKENS
BIOMECH = motion_profile.BIOMECH
# Active-playing naturalness v2 (off in classic/lookahead; individual opt-outs via KEYTYR_EXP).
PLAY_V2 = motion_profile.PLAY_V2
VARY_V2 = motion_profile.VARY_V2
SPLAY_CAP_V2 = motion_profile.SPLAY_CAP_V2
# V3 expressive biomechanics (off in classic/v2/lookahead; individual opt-outs via KEYTYR_EXP).
PLAY_V3 = motion_profile.PLAY_V3
CONTACT_AWARE_V3 = motion_profile.CONTACT_AWARE_V3
INDEPENDENCE_V3 = motion_profile.INDEPENDENCE_V3
STIFFNESS_V3 = motion_profile.STIFFNESS_V3
CONTINUITY_V3 = motion_profile.CONTINUITY_V3
# V4 pianist character extensions (off in classic/v2/v3/lookahead; individual opt-outs via KEYTYR_EXP).
PLAY_V4 = motion_profile.PLAY_V4
ATTACK_DYN_V4 = motion_profile.ATTACK_DYN_V4
REBOUND_V4 = motion_profile.REBOUND_V4
PHRASING_V4 = motion_profile.PHRASING_V4
ANTICIPATION_V4 = motion_profile.ANTICIPATION_V4
WEIGHT_XFER_V4 = motion_profile.WEIGHT_XFER_V4
ARTICULATION_V4 = motion_profile.ARTICULATION_V4
STYLE_V4 = motion_profile.style_profile()
# V4.1 targeted refinements (off in classic/v2/v3/v4/lookahead so V4 original remains untouched).
PLAY_V41 = motion_profile.PLAY_V41
SPAN_SAFE_V41 = motion_profile.SPAN_SAFE_V41
CONTACT_SAFE_PREP_V41 = motion_profile.CONTACT_SAFE_PREP_V41
UNIFIED_ARTIC_V41 = motion_profile.UNIFIED_ARTIC_V41
ANCHOR_SLIP_V411 = motion_profile.ANCHOR_SLIP_V411
# V5 — Natural Hand Planning modular flags (off unless KEYTYR_HAND_ENGINE=v5 or playv5).
PLAY_V5 = motion_profile.PLAY_V5
PHRASE_PLAN_V5 = motion_profile.PHRASE_PLAN_V5
ADAPT_DEPTH_V5 = motion_profile.ADAPT_DEPTH_V5
ARTIC_MEMORY_V5 = motion_profile.ARTIC_MEMORY_V5
PRED_CLEAR_V5 = motion_profile.PRED_CLEAR_V5
ANTI_SCISSOR_V5 = motion_profile.ANTI_SCISSOR_V5
OCTAVE_LOCK_V5 = motion_profile.OCTAVE_LOCK_V5
SOFT_BK_GRAZE_V5 = motion_profile.SOFT_BK_GRAZE_V5
PLAY_V6 = motion_profile.PLAY_V6
LOSSES_V6 = motion_profile.LOSSES_V6
#  'elbowik' (tried 2026-11-26, removed): the elbow-model forearm target (arm_model.py) as a stronger refine cost.
#  Forearms turned the right way, but spirit within 0.947 -> 0.912 and skim x1.8 (tasks/variant-bench-ek.json); the
#  forearm angle is now a post pass that keeps the hand exactly (forearm_pass.py, token 'armangle').
SLOT_HOP, HAND_SHARE, KNUCKLE = 'slothop' in _TOKENS, 'handshare' in _FX, motion_profile.KNUCKLE
#  'lowidle'   an idle finger over the white keys hovers LOW_IDLE_MM above them instead of ~17 mm. Idle fingers only had
#             joint-angle targets, so when the hand rode high they stayed up while the pressing ones bent 37-42 deg at the
#             knuckle to reach down: a claw from above (Fujii 70.27 s, left hand; idle tips 16-19 mm over the whole song,
#             user compared with Concert Creator 2026-11-24). Most idle frames (71-79 %) are over the black-key zone, where
#             the 19 mm floor (6.5 mm over the black tops) held them at 17 mm, so 'lowidle' also lowers that floor and its
#             target to LOW_IDLE_BLK_MM (3 mm over the black tops). One-sided pull: it never pushes a finger up, and the key
#             clearance (KEY_MARGIN_MM) still keeps it off the keys ('rest'/'rest2' cut that clearance and fingers sank).
LOW_IDLE, LOW_IDLE_MM, LOW_IDLE_BLK_MM, LOW_IDLE_W = 'lowidle' in _FX, 6.0, 15.5, 0.3
#  'curvepress' a pressing finger keeps its middle joint (PIP) bent at least CURVE_PIP_DEG. To reach, the refine bent
#             only the knuckle and kept the finger straight (Fujii 70.27 s: left index MCP 42 deg, PIP 13 deg) beside
#             curled idle fingers, which reads as a claw from above; the only floor was straight_poker's 12 deg.
CURVE_PRESS, CURVE_PIP_DEG = 'curvepress' in _FX, 24.0
#  'flat1' / 'flat2' idle fingers rest with the middle joint 8 / 14 deg flatter (own_gen.FLAT_PIP does the same to the
#             plan's home pose); flat2 also lowers straight_poker's 12 deg floor to 4 deg. User 2026-11-24: fingers curl
#             like claws even at rest, next to Concert Creator's.
FLAT_PIP = motion_profile.FLAT_PIP
#  'lowhand'  the wrist may sit LOW_HAND_MM nearer the striking pad (floors 20/14 mm -> 14/8 mm); own_gen.LOW_HAND_M lowers
#             the planned wrist path the refine tracks.
LOW_HAND_MM = 6.0 if 'lowhand' in _TOKENS else (4.0 if 'lowhand1' in _TOKENS else 0.0)
LOW_HAND_BLK_MM = 6.0 if 'lowhand' in _TOKENS else 0.0   # 'lowhand1' / 'biomech': white-key floor 4 mm lower, black-key floor unchanged
#  'idlegap'  fingers that are not pressing keep IDLE_GAP_MM from the keys instead of KEY_MARGIN_MM (0.8). With 'flat2' the
#             flatter idle fingers reached into neighbouring keys (keysMm bigass 4.38 -> 6.09, heart 3.59 -> 4.37 mm).
IDLE_GAP, IDLE_GAP_MM = 'idlegap' in _TOKENS, 2.0
TENDON_K = [[0.0, 0.25, 0.0, 0.0], [0.25, 0.0, 0.5, 0.0], [0.0, 0.5, 0.0, 0.5], [0.0, 0.0, 0.5, 0.0]]   # follower x leader, fingers 2-5
#  'together' (user 2026-11-25: fingers always spread; the middle finger sticks out while a neighbour presses, it should
#             move with the ring finger). Measured on the biomech default: an idle middle/ring finger next to a pressing
#             one bends its middle joint 10-16 deg (pressing neighbour 14-22), up to 82 % of those frames under 12 deg,
#             almost all over the black-key zone at 16-25 mm (the 19 mm black floor); tip gaps 27-32 / 26-30 mm idle or
#             playing (relaxed side by side ~18-20). So: strong middle-ring coupling (tendon path, TOGETHER_K), black floor
#             15.5 mm (3 mm over the black tops), idle fingers fold closer (REST_ABD_DEG / own_gen.PLAY_ABD_DEG, spread x2).
#  DEFAULT since 2026-11-25 as 'together2' (user OK; off: 'notogether'): black floor 17.5 mm (the first draft's 15.5 made
#  tips slide low over the black keys more). Bench `tasks/variant-bench-t2.json` / `-t2f.json` vs `-bm.json` / `-bmf.json`
#  (biomech): within fujii 66-74 0.804 -> 0.882, tech 0.953 -> 0.961, bigass/spirit/boyd equal; fujii contact max 10.5 -> 2.4,
#  slip 15.0 -> 4.5; bigass idle fast moves 25 -> 5 /min; idle index-to-little 79-85 -> 73-74 mm; middle finger nearly
#  straight next to a pressing neighbour R3 fujii 35 -> 9 %, tech 17 -> 1 %. Costs: tech keys 6.75 -> 7.22 (the C4-C5 octave
#  ring finger in C#5, an old spot), tech skim 194 -> 275 /min, tech finger overlap 0.12 -> 0.49 mm, boyd keys +0.25.
#  Clips (fujii, bigass, spirit) in the side-session notes. 'together' still selects the 15.5 mm first draft.
TOGETHER = motion_profile.TOGETHER
# 'octfan' (opt-in, 2026-11-27; user picture: on an octave the thumb and little finger stretch but index, middle and ring
#   stay bunched; on a real hand they fan out with the stretch, coupled by the hand's tendons and skin). On wide-span /
#   octave frames (wide_f, eased in and out over ~0.1 s) the idle fingers aim for a fanned spread instead of the
#   'together' fold, and the pull of neighbouring spreads toward each other is relaxed.
#   DEFAULT since 2026-11-27 (user OK; off: 'nooctfan'). tasks/variant-bench-base27*.json vs -octfan1*.json: octInner24
#   tech 50.4 -> 75.4, boyd 48.3 -> 71.5 mm; within equal or better on all 5 windows (tech 0.953 -> 0.961); keys equal
#   except fujii 5.89 -> 6.19 mm (its known R3-in-black-key spot); bigass skim +3 %, spirit skim 55 -> 60 /min.
OCT_FAN = motion_profile.OCT_FAN
# v8 already fans fingers at abd=0 (2-3: 16.3, 3-4: 9.4, 4-5: 10.6 deg), so keep octave fan modest.
FAN_ABD_DEG = (
    {'L': [4.0, 0.0, -4.0, -10.0], 'R': [-4.0, 0.0, 4.0, 10.0]}
    if SPLAY_CAP_V2 else
    {'L': [10.0, 0.0, -8.0, -13.0], 'R': [-10.0, 0.0, 8.0, 13.0]}
)
# Asymmetric v8 abduction hard bounds (deg) compensating for the 16.3/9.4/10.6 deg built-in zero-pose fan.
# Prevents impossible >40 deg index-middle splits while keeping full octave reach (R5 up to +28 deg).
ANAT_ABD_LO_DEG = {'R': [-14.0, -14.0, -16.0, -16.0], 'L': [-22.0, -14.0, -14.0, -28.0]}
ANAT_ABD_HI_DEG = {'R': [22.0, 14.0, 14.0, 28.0], 'L': [14.0, 14.0, 16.0, 16.0]}
TOGETHER_FLOOR_MM = 15.5 if 'together' in _TOKENS else 17.5
#  'octwrist' while thumb and little finger hold keys 10+ semitones apart (octaves), the wrist must stay OCT_WRIST_MM more
#             above the striking pad (20 -> 42 mm on white keys): the hand arches. Tech E4+E5 at 1.16 s: wrist 23 mm over
#             the white keys (~31 over the pad), the free ring finger trapped 5.9 mm below the key tops in C#5's front face
#             (keys 6.75 old default / 7.22 together2); lifting it needed knuckle hyperextension, which other terms forbid.
OCT_WRIST_MM = 22.0 if 'octwrist' in _TOKENS else 0.0
OCT_WRIST_W = 5.0   # octave rows weigh this much more in 'wristh' (x1: wrist unmoved; +22 x20: 23 -> 26 mm; +30 x80: 34 mm but bigass/spirit within fell)
# V3 anatomical juncturae tendinum matrix (follower x leader for fingers 2..5):
# index (extensor indicis) and pinky (extensor digiti minimi) are freer than the ring finger.
TOGETHER_K_V3 = [
    [0.0, 0.14, 0.0, 0.0],
    [0.16, 0.0, 0.50, 0.0],
    [0.0, 0.68, 0.0, 0.60],
    [0.0, 0.0, 0.44, 0.0],
]
# Pairwise (2-3, 3-4, 4-5) x (MCP, PIP) separation limits (deg) and base coupling weights in V3.
COUPLE_LIM_V3_DEG = [[26.0, 21.0], [18.0, 15.0], [21.0, 17.0]]
PAIR_COUPLE_W_V3 = [0.65, 1.30, 0.95]
TOGETHER_K = (
    TOGETHER_K_V3 if INDEPENDENCE_V3 else
    [[0.0, 0.28, 0.0, 0.0], [0.24, 0.0, 0.58, 0.0], [0.0, 0.62, 0.0, 0.56], [0.0, 0.0, 0.54, 0.0]]
    if PLAY_V2 else
    [[0.0, 0.4, 0.0, 0.0], [0.3, 0.0, 0.6, 0.0], [0.0, 0.6, 0.0, 0.5], [0.0, 0.0, 0.6, 0.0]]
)   # follower x leader (anatomical juncturae tendinum)


def compute_stiffness_profile(own_side, wide_f, wrist_x, fps):
    """Return smooth per-frame demand/stiffness in [0, 1] (0 = relaxed/narrow, 1 = wide/fast/dense)."""
    from scipy.ndimage import gaussian_filter1d
    own_arr = np.asarray(own_side)
    n = len(own_arr)
    if n == 0:
        return np.zeros(0, dtype=np.float32)
    n_act = (own_arr >= 0).sum(axis=1).astype(float)
    w_arr = np.clip(np.asarray(wide_f, dtype=float), 0.0, 1.0)
    wx = np.asarray(wrist_x, dtype=float)
    speed = np.abs(np.diff(wx, prepend=wx[0])) * float(fps) if n > 1 else np.zeros(n)
    load = np.clip(
        0.45 * w_arr
        + 0.20 * np.clip(n_act - 1.0, 0.0, 3.0) / 3.0
        + 0.35 * np.clip(speed / 0.45, 0.0, 1.0),
        0.0, 1.0,
    )
    sigma = max(0.5, 0.08 * float(fps))
    return np.clip(gaussian_filter1d(load, sigma=sigma, mode='nearest'), 0.0, 1.0).astype(np.float32)
if TOGETHER:
    REST_ABD_DEG = (
        {'L': [-13.0, 0.0, 8.5, 8.5], 'R': [13.0, 0.0, -8.5, -8.5]}
        if PLAY_V2 else
        {'L': [-18.0, 0.0, 10.0, 9.0], 'R': [18.0, 0.0, -10.0, -9.0]}
    )


def _arm_sink(sch, side, times):
    """(nf,) wrist sink in mm for one hand from its strike groups, MIDI velocities, and phrasing."""
    ev = sorted((e for f in range(1, 6) for e in sch.finger[side][f]), key=lambda e: e['on'])
    if not ev:
        return np.zeros(len(times))
    if PLAY_V2:
        from hand_expression import hand_seed, note_phrasing, organic_wave
        ph_in = []
        for idx, e in enumerate(ev):
            v = e.get('velocity')
            if v is None:
                v = float(np.clip((0.075 - (e['on'] - e['touch'])) / 0.04, 0.0, 1.0))
            ph_in.append({'id': e.get('id', idx), 'on': float(e['on']), 'off': float(e['off']), 'key': int(e.get('key', 40)), 'v': float(v)})
        ph_map, dynamic = note_phrasing(ph_in)
        seed = hand_seed(ph_in, side) + 7.1
        groups = []
        for item in ph_in:
            meta = ph_map[item['id']]
            en = meta['energy']
            if groups and item['on'] - groups[-1][0] < 0.035:
                groups[-1][1] = max(groups[-1][1], en)
                groups[-1][2] += 1
                groups[-1][3] = max(groups[-1][3], meta['legato'])
            else:
                groups.append([item['on'], en, 1, meta['legato']])
        sink = np.zeros(len(times))
        es = np.array([g[1] for g in groups])
        lo, hi = np.percentile(es, 20), np.percentile(es, 90)
        dyn_span = (9.5 + 3.5 * dynamic) if ATTACK_DYN_V4 else (11.0 + 4.5 * dynamic)
        sk_s = STYLE_V4['attack_sink'] if ATTACK_DYN_V4 else 1.0
        for gi, (t_on, en, n, leg) in enumerate(groups):
            lr = float(np.clip((en - lo) / max(hi - lo, 0.05), 0.0, 1.0))
            w_var = float(organic_wave(t_on, seed + 0.19 * gi)) if VARY_V2 else 0.0
            amp_var = 1.0 + 0.12 * w_var * (1.0 - 0.42 * lr)
            if ATTACK_DYN_V4:
                # Reinforce own_gen's attack drop without double-dipping below the keybed plane.
                amp = min(14.5, (0.4 + dyn_span * (lr ** 1.50) + 2.4 * min(2, n - 1)) * sk_s * amp_var)
                c = t_on + 0.026 + 0.030 * lr + (0.005 * w_var if VARY_V2 else 0.0)
                sg = max(0.028, (0.042 + 0.058 * lr + 0.016 * leg * (1.0 - 0.5 * lr)) * (1.0 + 0.10 * w_var))
            else:
                amp = (2.0 + dyn_span * lr ** 1.5 + 2.2 * min(2, n - 1)) * amp_var
                c = t_on + 0.030 + 0.028 * lr + (0.006 * w_var if VARY_V2 else 0.0)
                sg = max(0.032, (0.046 + 0.056 * lr + 0.016 * leg * (1.0 - 0.5 * lr)) * (1.0 + 0.10 * w_var))
            sink = np.maximum(sink, amp * np.exp(-0.5 * ((times - c) / sg) ** 2))
        return sink
    groups = []
    for e in ev:
        v = e.get('velocity') if motion_profile.LOOKAHEAD else None
        if v is None:  # Legacy contacts without MIDI dynamics.
            v = float(np.clip((0.075 - (e['on'] - e['touch'])) / 0.04, 0.0, 1.0))   # inverse of solver.press_time
        if groups and e['on'] - groups[-1][0] < 0.035:
            groups[-1][1] = max(groups[-1][1], v); groups[-1][2] += 1
        else:
            groups.append([e['on'], v, 1])
    sink = np.zeros(len(times))
    if not groups:
        return sink
    vs = np.array([g[1] for g in groups]); lo, hi = np.percentile(vs, 20), np.percentile(vs, 90)
    for t_on, v, n in groups:
        lr = float(np.clip((v - lo) / max(hi - lo, 0.05), 0.0, 1.0))
        amp = 2.0 + 14.0 * lr ** 1.5 + 2.0 * min(2, n - 1)
        c, sg = t_on + 0.03 + 0.03 * lr, 0.05 + 0.06 * lr
        sink = np.maximum(sink, amp * np.exp(-0.5 * ((times - c) / sg) ** 2))
    return sink


def slot_restrike_mm(gap_s):
    """Air clearance above the rising key, with full lift when there is time."""
    u = float(np.clip((gap_s - .025) / .070, 0., 1.))
    return 1.25 + (RESTRIKE_LIFT_MM - 1.25)*u*u*(3.-2.*u)


def slot_windows(times, fingers):
    """Gate only the free approach and exit around D, G and A, including thumbs."""
    weight = np.zeros((len(times),5))
    for f in range(1,6):
        for e in fingers[f]:
            if (e['key']+21)%12 not in (2,7,9):
                continue
            for t in (e['touch'],e['off']):
                lo,hi = times.searchsorted([t-.105,t+.105])
                u = np.clip(1.-np.abs(times[lo:hi]-t)/.105,0.,1.)
                weight[lo:hi,f-1] = np.maximum(weight[lo:hi,f-1],u*u*(3.-2.*u))
    return weight


def compact_position(times, events, source):
    """Soft lateral anchor only where the assigned fingers fit one hand position."""
    from scipy.ndimage import gaussian_filter1d
    n = len(times)
    fps = 1 / (times[1]-times[0])
    xs = source[:, 0]*1000
    goal, weight = xs.copy(), np.zeros(n)
    curl = np.zeros((n, 4))
    reuse = np.zeros_like(curl)
    load = np.zeros((n, 5))
    strikes = []
    for f in range(1, 6):
        prev = None
        for e in events[f]:
            t, off = e['on'], e['off']
            i = np.searchsorted(times, t)
            if i >= n or off < times[0]:
                continue
            strikes.append((t, off, f, e['key'], xs[i]))
            if f > 1:
                a,b = np.searchsorted(times, [e['touch']-.04, off+.08])
                u = times[a:b]
                load[a:b,f-1] = np.maximum(load[a:b,f-1],
                    np.clip((u-e['touch']+.02)/max(.045,t-e['touch']+.02),0,1)*np.clip((off+.07-u)/.07,0,1))
                if prev and .05 < e['touch']-prev['off'] < 1.3 and abs(e['key']-prev['key']) <= 4:
                    j = np.searchsorted(times, prev['off'])
                    u = np.linspace(0,1,i-j,endpoint=False)
                    curl[j:i,f-2] = np.clip(np.degrees((1-u)*source[j,14+3*(f-1)]+u*source[i,14+3*(f-1)]),15,39)
                    reuse[j:i,f-2] = 1
            prev = e
    strikes.sort()
    t0 = np.array([e[0] for e in strikes])
    for i,t in enumerate(times):
        a,b = t0.searchsorted([t-.42,t+.52])
        region = strikes[a:b]
        if len(region)<3 or len({e[2] for e in region})<2:
            continue
        pitches = [e[3] for e in region]
        centers = [e[4] for e in region]
        if np.ptp(pitches)>10 or np.ptp(centers)>68:
            continue
        if any(np.ptp([e[3] for e in region if e[2]==f])>3 for f in {e[2] for e in region}):
            continue
        goal[i] = np.median(centers)
        weight[i] = 1
    def blur(x, seconds):
        return gaussian_filter1d(x, seconds*fps, axis=0, mode='nearest')
    w = blur(weight,.12)
    r = blur(reuse,.045)
    ratio = RATIO[None,:] - .105*blur(load,.034)
    return w, blur(weight*goal,.12)/np.maximum(w,.001), r, blur(reuse*curl,.045)/np.maximum(r,.001), ratio


def _refine_window(hss, Xs, sch, kb, times, quiet=False, iters=None, planned=False, anatomical=False, hold_lock=False, preserve_source=False, changed_notes=None, calm_arm=False, articulate=False, natural_hand=False, v5_plan=None, v6_plan=None):
    """hss/Xs: {'L','R'} HandSolver and initial DOF frames (nf, 29). Returns refined {'L','R'} DOF frames (numpy)."""
    dev = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    c0 = time.perf_counter()
    use_v6_losses = bool(LOSSES_V6 and isinstance(v6_plan, dict) and not preserve_source)
    if use_v6_losses and dev.type == 'cuda':
        torch.cuda.reset_peak_memory_stats(dev)
    sides = [s for s in ('L', 'R') if s in Xs]
    Xs = {s: Xs[s].copy() for s in sides}
    nf = len(times)
    fps = 1.0 / (times[1] - times[0])
    T = lambda a, dt=torch.float32: torch.as_tensor(np.asarray(a), dtype=dt, device=dev)
    scale = np.full(29, DEG); scale[:3] = 1e-3
    scale_t = T(scale)
    th = {s: TorchHand(hss[s], dev) for s in sides}
    data, own, calm_ref = {}, {}, {}
    ang_all = sch.angles_matrix(np.arange(88), times) if hasattr(sch, 'angles_matrix') else np.array([sch.angles(np.arange(88), t) for t in times])        # (nf, 88) key hinge angles
    changed_set = set(changed_notes or ())

    def near_keys(s, Xnp):
        """Keys within NEAR_MARGIN_M of the hand's spheres per frame, padded; their frames, primitives, world AABBs and skip masks."""
        hs = hss[s]
        with torch.no_grad():
            sph0, _, _ = th[s].geometry(T(Xnp), need_tips=False)
            r = th[s].r
            xlo = (sph0[..., 0] - r).min(1).values.cpu().numpy(); xhi = (sph0[..., 0] + r).max(1).values.cpu().numpy()
        near = [kb.near(a_ - NEAR_MARGIN_M, b_ + NEAR_MARGIN_M) for a_, b_ in zip(xlo, xhi)]
        K = max(len(n) for n in near)
        kidx = np.zeros((nf, K), int); valid = np.zeros((nf, K), bool)
        for i, n in enumerate(near):
            kidx[i, :len(n)] = n; valid[i, :len(n)] = True
        R, o = kb.frames(kidx.ravel(), np.take_along_axis(ang_all, kidx, 1).ravel())
        ownk = own[s][:, :, None] == kidx[:, None, :]                        # (nf,5,K)
        sk_s = np.zeros((nf, len(hs.sph_r), K), bool)
        for f in range(5):
            # the whole distal segment may rest on its own key: the thumb plays flat on its side and the IP-joint
            # sphere (radius 7.8 mm, a capsule over-estimate) otherwise holds the pad ~6 mm above the key
            sk_s[:, ((hs.sph_j == 2) | ((hs.sph_j == 1) & (hs.sph_u == 1))) & (hs.sph_f == f)] = ownk[:, f][:, None]
        R_t = T(R).reshape(nf, K, 3, 3)
        o_t = T(o).reshape(nf, K, 3)
        pc_t = T(kb.prim_c[kidx])
        ph_t = T(kb.prim_h[kidx])
        pt_t = T(kb.prim_top[kidx])
        with torch.no_grad():
            he0 = torch.stack([torch.maximum(ph_t[..., 0, 0].abs(), pt_t[..., 0].abs()), ph_t[..., 0, 1].abs(), ph_t[..., 0, 2].abs()], -1)
            he1 = torch.stack([torch.maximum(ph_t[..., 1, 0].abs(), pt_t[..., 1].abs()), ph_t[..., 1, 1].abs(), ph_t[..., 1, 2].abs()], -1)
            R_abs = R_t.abs()
            wc0 = o_t + torch.einsum('nkij,nkj->nki', R_t, pc_t[..., 0, :])
            wh0 = torch.einsum('nkij,nkj->nki', R_abs, he0)
            wc1 = o_t + torch.einsum('nkij,nkj->nki', R_t, pc_t[..., 1, :])
            wh1 = torch.einsum('nkij,nkj->nki', R_abs, he1)
            k_lo = torch.minimum(wc0 - wh0, wc1 - wh1)
            k_hi = torch.maximum(wc0 + wh0, wc1 + wh1)
        slot_black = T(np.isin((kidx+21)%12,(1,3,6,8,10)),torch.bool) if (motion_profile.CLEAR_N7 or PRED_CLEAR_V5 or SOFT_BK_GRAZE_V5 or use_v6_losses) else None
        return dict(valid=T(valid, torch.bool), R=R_t, o=o_t, slot_black=slot_black,
                    pc=pc_t, ph=ph_t, pt=pt_t, k_lo=k_lo, k_hi=k_hi,
                    sk_s=T(sk_s, torch.bool), sk_t=T(ownk, torch.bool), K=K)

    def prep_key_masks(s):
        """Precompute static skip/margin/radius tensors for key_pen and broad-phase culling."""
        d = data[s]
        n_sub_pts = th[s].tip_sub.shape[1]
        if hold_lock:
            own_t_sub = d['sk_t'].repeat_interleave(n_sub_pts, 1)
            own_t_full = torch.cat([torch.zeros_like(d['sk_s']), own_t_sub], 1)
            skip_f = torch.cat([d['sk_s'], torch.zeros_like(own_t_sub)], 1) | ~d['valid'][:, None, :]
            marg_f = torch.where(own_t_full, -OWN_KEY_ALLOW_MM, d['marg'][:, :, None])
            marg_m = torch.where(
                own_t_full[:-1] | own_t_full[1:],
                -OWN_KEY_ALLOW_MM,
                torch.minimum(d['marg'][:-1], d['marg'][1:])[:, :, None],
            )
        else:
            skip_f = torch.cat([d['sk_s'], d['sk_t'].repeat_interleave(n_sub_pts, 1)], 1) | ~d['valid'][:, None, :]
            marg_f = d['marg'][:, :, None]
            marg_m = torch.minimum(d['marg'][:-1], d['marg'][1:])[:, :, None]
        if motion_profile.CLEAR_N7 and 'slot_gate' in d and hold_lock:
            # Extra skin allowance for the selected finger only. Never change
            # compression of an assigned black key, even across half-frames.
            gate = d['slot_gate']
            pf = d['slot_digits']
            by_point = gate[:,pf.clamp_min(0)]*(pf>=0)[None,:]
            extra = 1.65*by_point[:,:,None]*d['slot_black'][:,None,:]
            marg_f = marg_f + extra.masked_fill(own_t_full,0.)
            marg_m = marg_m + torch.minimum(extra[:-1],extra[1:]).masked_fill(own_t_full[:-1]|own_t_full[1:],0.)
        if PRED_CLEAR_V5 and 'v5_corridor' in d and hold_lock and d['slot_black'] is not None:
            # Phase 5 Predictive Multi-Phalanx Clearance: add smooth predictive margin across ALL finger
            # phalanges (proximal, middle, distal spheres + distal tip sub-cloud) against non-own black keys
            # at both 60 Hz frames and 120 Hz swept mid-frames. Never weakens collider geometry.
            cg = d['v5_corridor']
            pf = d['slot_digits']
            n_sph_v5 = len(hss[s].sph_f)
            # Per-phalanx margin scaling: tip sub-cloud 1.45 mm, distal spheres 1.35 mm, middle/proximal spheres 1.10 mm
            sph_j_t = T(hss[s].sph_j, torch.long)
            pt_w = torch.cat([
                torch.where(sph_j_t >= 2, 1.35, torch.where(sph_j_t >= 0, 1.10, 0.0)),
                torch.full((len(pf) - n_sph_v5,), 1.45, dtype=torch.float32, device=dev),
            ])
            by_pt = cg[:, pf.clamp_min(0)] * (pf >= 0).float()[None, :] * pt_w[None, :]
            extra_v5 = by_pt[:, :, None] * d['slot_black'][:, None, :]
            marg_f = marg_f + extra_v5.masked_fill(own_t_full, 0.0)
            marg_m = marg_m + torch.minimum(extra_v5[:-1], extra_v5[1:]).masked_fill(own_t_full[:-1] | own_t_full[1:], 0.0)
        d['skip_f'] = skip_f
        d['skip_m'] = skip_f[:-1] | skip_f[1:]
        d['marg_f'] = marg_f
        d['marg_m'] = marg_m
        d['rad_all'] = torch.cat([th[s].r, torch.zeros(n_sub_pts * 5, device=dev)])

    with torch.no_grad():
        from scipy.ndimage import gaussian_filter1d, maximum_filter1d
        nat_dx_src = {}
        changed_masks = {}
        slant_masks = {}
        sph_src_by_side = {}
        raw_focus_by_side = {}
        uncrossed_hands = (
            (Xs['R'][:, 0] - Xs['L'][:, 0]) > 0.14
            if ('L' in Xs and 'R' in Xs) else np.ones(nf, bool)
        )
        for s in sides:
            hs = hss[s]
            if calm_arm:
                arm_in = Xs[s][:, 3:8].copy()
                wy_in = Xs[s][:, 1].copy()
                if natural_hand:
                    if preserve_source:
                        r_lo, r_hi = np.deg2rad(4.0), np.deg2rad(20.0)
                    elif WEIGHT_XFER_V4:
                        r_lo, r_hi = (np.deg2rad(-7.0), np.deg2rad(28.0)) if SPAN_SAFE_V41 else (np.deg2rad(-12.0), np.deg2rad(28.5))
                    elif PLAY_V2:
                        r_lo, r_hi = np.deg2rad(-2.0), np.deg2rad(21.5)
                    else:
                        r_lo, r_hi = np.deg2rad(2.5), np.deg2rad(18.0)
                    if s == 'R':
                        r_lo, r_hi = -r_hi, -r_lo
                    arm_in[:, 2] = np.clip(arm_in[:, 2], r_lo, r_hi)
                    wf_lim = 7.0 if preserve_source else (22.0 if PHRASING_V4 else (17.5 if PLAY_V2 else 13.5))
                    wd_lim = 13.0 if preserve_source else 15.0
                    wf_lo_c = WRIST_FLEX_DEG - (16.5 if PHRASING_V4 else wf_lim)
                    wf_hi_c = WRIST_FLEX_DEG + wf_lim
                    arm_in[:, 3] = np.clip(arm_in[:, 3], np.deg2rad(wf_lo_c), np.deg2rad(wf_hi_c))
                    arm_in[:, 4] = np.clip(arm_in[:, 4], np.deg2rad(-wd_lim), np.deg2rad(wd_lim))
                    wy_lo = (0.015 if preserve_source else (0.013 if PHRASING_V4 else 0.013)) + WRIST_Y_LIFT_M
                    wy_hi = (0.032 if preserve_source else (0.098 if PHRASING_V4 else 0.088)) + WRIST_Y_LIFT_M
                    wy_in = np.where(uncrossed_hands, np.clip(wy_in, wy_lo, wy_hi), wy_in)
                sig_a = 10.0 if preserve_source else 5.0
                sig_roll = 10.0 if preserve_source else (1.2 if WEIGHT_XFER_V4 else (2.4 if PLAY_V2 else 5.0))
                sig_w = 8.0 if preserve_source else (1.0 if PHRASING_V4 else 1.8)
                sig_y = 8.0 if preserve_source else (1.2 if PHRASING_V4 else 2.0)
                arm_sm = np.concatenate([
                    gaussian_filter1d(arm_in[:, :2], sig_a, axis=0, mode='nearest'),
                    gaussian_filter1d(arm_in[:, 2:3], sig_roll, axis=0, mode='nearest'),
                    gaussian_filter1d(arm_in[:, 3:5], sig_w, axis=0, mode='nearest'),
                ], axis=1)
                wy_sm = gaussian_filter1d(wy_in, sig_y, axis=0, mode='nearest')
                calm_ref[s] = (arm_sm, wy_sm)
            # own key of each finger while it presses (touch..end): its pad may sink into that key only
            own[s] = np.full((nf, 5), -1)
            samples = []          # (frame, finger, key, weight, event number, on_frame)
            ev_meta = {}
            for f in range(1, 6):
                for ne, e in enumerate(sch.finger[s][f]):
                    i_on = int(np.clip(round((e['on'] - times[0]) * fps), 0, nf - 1))
                    uid = f * 10000 + ne
                    ev_meta[uid] = (e.get('id', ''), float(e['on']), float(e['off']), float(e['touch']), float(e['end']), f - 1)
                    for i in range(max(0, int(np.ceil((e['touch'] - times[0]) * fps - 1e-6)) - 1), nf):
                        t = times[i]
                        if t > e['end']:
                            break
                        if t < e['touch']:
                            continue
                        own[s][i, f - 1] = e['key']
                        w = 1.0 if t <= e['off'] else max(0.0, 1 - (t - e['off']) / max(e['end'] - e['off'], 1e-3))
                        samples.append((i, f - 1, e['key'], w, uid, i_on))
            rs_intervals_by_f = {f - 1: [] for f in range(1, 6)}
            rs_focus_spans = []
            rs_list = []
            rs_target_mm = []
            lift_apex_set = set()
            if articulate:
                rest_top_y = kb.rest_pos[:, 1] + kb.region_lo[:, 1]
                for f in range(1, 6):
                    evs_f = sch.finger[s][f]
                    for prev, nxt in zip(evs_f, evs_f[1:]):
                        same_key = (prev['key'] == nxt['key'])
                        max_gap = 0.30 if same_key else 0.38
                        if prev['end'] <= nxt['touch'] + 0.015 and nxt['touch'] - prev['off'] <= max_gap:
                            if nxt['touch'] >= times[0] and prev['off'] <= times[-1]:
                                rs_intervals_by_f[f - 1].append((prev['off'], nxt['touch']))
                                rs_focus_spans.append((prev['off'], nxt['on']))
                                t_mid = 0.5 * (max(prev['off'], prev['end']) + nxt['touch'])
                                free_cand = [i for i in range(nf) if own[s][i, f - 1] < 0 and prev['off'] + 0.008 <= times[i] <= nxt['touch'] - 0.008]
                                if free_cand:
                                    picked = sorted(free_cand, key=lambda idx: abs(times[idx] - t_mid))[:2]
                                else:
                                    tight_cand = [i for i in range(nf) if own[s][i, f - 1] < 0 and prev['off'] + 0.002 <= times[i] <= nxt['touch'] - 0.002]
                                    picked = [min(tight_cand, key=lambda idx: abs(times[idx] - (nxt['touch'] - 0.020)))] if tight_cand else []
                                if same_key:
                                    ref_k, tgt_mm = nxt['key'], RESTRIKE_LIFT_MM
                                    if motion_profile.ROUTE_N7 and not preserve_source and (ref_k+21)%12 in (2,7,9):
                                        tgt_mm = slot_restrike_mm(nxt['touch']-prev['off'])
                                else:
                                    ref_k = prev['key'] if rest_top_y[prev['key']] >= rest_top_y[nxt['key']] else nxt['key']
                                    tgt_mm = 6.0
                                    if SLOT_HOP:   # a black key lies between the two keys: clear its top
                                        k_a, k_b = sorted((prev['key'], nxt['key']))
                                        mid_blk = [k for k in range(k_a + 1, k_b) if (k + 9) % 12 in (1, 3, 6, 8, 10)]
                                        if mid_blk:
                                            ref_k, tgt_mm = mid_blk[0], 4.0
                                if (not same_key) and (not picked) and (0.045 <= nxt['on'] - prev['off'] <= 0.38):
                                    gap_frames = [i for i in range(nf) if prev['off'] + 0.004 < times[i] < nxt['on'] - 0.008]
                                    if gap_frames:
                                        t_ap = 0.5 * (prev['off'] + nxt['on'])
                                        apex = min(gap_frames, key=lambda idx: abs(times[idx] - t_ap))
                                        picked = [apex]
                                        tgt_mm = 7.0
                                        for gf in gap_frames:
                                            lift_apex_set.add((gf, f - 1))
                                for idx in picked:
                                    rs_list.append((idx, f - 1, ref_k))
                                    rs_target_mm.append(tgt_mm)
            pre = []              # (frame, finger, key) in the lift window before touch
            prep_weights = []
            pre_is_restrike = []
            pre_lift_tgt = []
            pre_lift_w = []
            rb_list = []          # V4 post-release finger rebound (frame, finger, key)
            rb_tgt_list = []
            rb_w_list = []
            lift_win_s = 0.25 if (ANTICIPATION_V4 and CONTACT_SAFE_PREP_V41 and not preserve_source) else (0.32 if (ANTICIPATION_V4 and not preserve_source) else LIFT_WIN_S)
            ph_pre, seed_pre = {}, 0.0
            if PLAY_V2 and not preserve_source:
                from hand_expression import classify_note_articulation, hand_seed, note_phrasing, organic_wave
                ev_p_in = []
                for f_p in range(1, 6):
                    for e_p in sch.finger[s][f_p]:
                        v_p = e_p.get('velocity')
                        if v_p is None:
                            v_p = float(np.clip((0.075 - (e_p['on'] - e_p['touch'])) / 0.04, 0.0, 1.0))
                        ev_p_in.append({'id': e_p.get('id', id(e_p)), 'on': float(e_p['on']), 'off': float(e_p['off']), 'key': int(e_p['key']), 'v': float(v_p)})
                if UNIFIED_ARTIC_V41:
                    ph_pre, _ = classify_note_articulation(ev_p_in)
                else:
                    ph_pre, _ = note_phrasing(ev_p_in)
                seed_pre = hand_seed(ev_p_in, s)
            other_own_cnt = (own[s] >= 0).sum(axis=1)
            hand_evs_sorted = sorted(
                [(float(e_h['on']), float(e_h['off']), int(e_h['key']), e_h.get('id', id(e_h)))
                 for f_h in range(1, 6) for e_h in sch.finger[s][f_h]],
                key=lambda x: x[0],
            )
            prev_hand_jump = {}
            for hi_, (hon, hoff, hkey, hid) in enumerate(hand_evs_sorted):
                if hi_ > 0:
                    p_on, p_off, p_key, _ = hand_evs_sorted[hi_ - 1]
                    prev_hand_jump[hid] = (abs(hkey - p_key), max(0.0, hon - p_off))
            for f in range(1, 6):
                last_end = -np.inf
                evs_f = sch.finger[s][f]
                for ie, e in enumerate(evs_f):
                    avail = e['touch'] - last_end
                    # V5.1: If the same finger returns to the same/adjacent key within 0.85s, keep gentle lateral
                    # poise earlier so it doesn't drift across a black key into the wrong slot and whip back!
                    near_reuse = (
                        ANTI_SCISSOR_V5 and not preserve_source and f >= 2 and ie > 0
                        and abs(e['key'] - evs_f[ie - 1]['key']) <= 2
                        and avail <= 0.85
                    )
                    eff_win_s = max(lift_win_s, 0.44) if near_reuse else lift_win_s
                    begin = max(last_end, e['touch'] - eff_win_s)
                    last_end = max(last_end, e['end'])
                    tgt_mm = 7.5
                    stac = acc_ = lyr = chord_w_e = 0.0
                    er = 0.5
                    if PLAY_V2 and not preserve_source:
                        pm_e = ph_pre.get(e.get('id', id(e)), {})
                        er = float(pm_e.get('e_rel', 0.5))
                        leg = float(pm_e.get('legato', 0.5))
                        dur = float(pm_e.get('dur', 0.25))
                        spc = float(pm_e.get('space', 0.4))
                        if UNIFIED_ARTIC_V41:
                            if ARTICULATION_V4:
                                stac = float(pm_e.get('staccato', 0.0))
                                acc_ = float(pm_e.get('accent', 0.0))
                                chord_w_e = float(pm_e.get('chord_w', 0.0))
                                lyr = float(pm_e.get('lyrical', 0.0))
                            else:
                                stac = acc_ = chord_w_e = lyr = 0.0
                        else:
                            if ANTICIPATION_V4:
                                stac = float(np.clip((0.40 - leg) / 0.40, 0.0, 1.0)) * float(np.clip((0.23 - dur) / 0.14, 0.22, 1.0))
                            else:
                                stac = float(np.clip((0.35 - leg) / 0.35, 0.0, 1.0)) * float(np.clip((0.20 - dur) / 0.12, 0.25, 1.0))
                            acc_ = float(np.clip((er - (0.52 if ANTICIPATION_V4 else 0.55)) / (0.48 if ANTICIPATION_V4 else 0.45), 0.0, 1.0)) * (0.48 + 0.52 * spc if ANTICIPATION_V4 else 0.45 + 0.55 * spc)
                            chord_w_e = float(np.clip((pm_e.get('group_len', 1) - 1) / 2.0, 0.0, 1.0))
                            lyr = leg * (1.0 - 0.60 * acc_) * (1.0 - 0.30 * chord_w_e if ANTICIPATION_V4 else 1.0)
                        if ANTICIPATION_V4:
                            ant_s = STYLE_V4['anticipation']
                            base_lyr = 2.8 + 3.2 * er
                            base_med = 9.5 + 8.5 * er
                            base_stac = 14.0 + 9.5 * er
                            tgt_mm = (base_med + lyr * (base_lyr - base_med) + stac * (1.0 - lyr) * (base_stac - base_med) + 7.5 * acc_ + 3.5 * chord_w_e) * ant_s
                        else:
                            base_lyr = 3.2 + 3.0 * er
                            base_med = 8.0 + 7.0 * er
                            base_stac = 11.5 + 8.0 * er
                            tgt_mm = base_med + lyr * (base_lyr - base_med) + stac * (1.0 - lyr) * (base_stac - base_med) + 4.5 * acc_
                        if pm_e.get('group_len', 1) >= 2:
                            rk = pm_e['rank_hi'] if s == 'R' else (1.0 - pm_e['rank_hi'])
                            tgt_mm *= (0.85 + 0.32 * rk)
                        if VARY_V2:
                            sv = float(organic_wave(e['on'], seed_pre + 1.3 * f + 0.17 * ie))
                            mv = float(np.sin(12.9898 * (ie + 1) + 78.233 * f + (0.0 if s == 'L' else 1.7)))
                            tgt_mm *= float(np.clip(1.0 + 0.30 * sv + 0.12 * mv, 0.55, 1.52))
                        max_tgt_mm = 22.5 if (ANTICIPATION_V4 and CONTACT_SAFE_PREP_V41) else (27.0 if ANTICIPATION_V4 else 22.0)
                        if CONTACT_SAFE_PREP_V41 and ANTICIPATION_V4:
                            avail_sc = float(np.clip(avail / 0.20, 0.38, 1.0))
                            hj_dk, hj_gap = prev_hand_jump.get(e.get('id', id(e)), (0, 1.0))
                            if hj_dk >= 10 and hj_gap < 0.22:
                                # Fast wide hand leap: wrist arc carries the flight so the fingertip lands without tangential slip.
                                max_tgt_mm = min(max_tgt_mm, 11.5 if ((e['key'] + 9) % 12 in (1, 3, 6, 8, 10)) else 14.5)
                            tgt_mm = float(np.clip(tgt_mm * avail_sc, 2.4, max_tgt_mm))
                        else:
                            tgt_mm = float(np.clip(tgt_mm * float(np.clip(avail / (0.14 if ANTICIPATION_V4 else 0.16), 0.55 if ANTICIPATION_V4 else 0.45, 1.0)), 2.4, max_tgt_mm))
                    is_blk_e = (e['key'] + 9) % 12 in (1, 3, 6, 8, 10)
                    crosses_blk = False
                    if PLAY_V2 and not preserve_source and (not is_blk_e) and ie > 0:
                        kp = evs_f[ie - 1]['key']
                        if kp != e['key']:
                            ka, kb_ = sorted((kp, e['key']))
                            crosses_blk = any((kk + 9) % 12 in (1, 3, 6, 8, 10) for kk in range(ka + 1, kb_))
                    for i in range(max(0, int(np.ceil((e['touch'] - eff_win_s - times[0]) * fps))), nf):
                        if times[i] >= e['touch']:
                            break
                        pre.append((i, f - 1, e['key']))
                        if articulate:
                            pre_is_restrike.append(any(a_rs - 1e-6 <= times[i] <= b_rs + 1e-6 for a_rs, b_rs in rs_intervals_by_f[f - 1]))
                        if anatomical:
                            u = np.clip((times[i]-begin)/max(e['touch']-begin,1e-5),0,1)
                            if near_reuse and (e['touch'] - times[i]) > lift_win_s:
                                # Gentle early lateral poise keeping the finger on the right side of neighboring black keys
                                pw_i = 0.28 * (u * u * (3 - 2 * u)) if own[s][i, f - 1] < 0 else 0.0
                            else:
                                pw_i = u*u*(3-2*u) if own[s][i,f-1]<0 else 0.
                            prep_weights.append(pw_i)
                        if PLAY_V2 and not preserve_source:
                            tau = e['touch'] - times[i]
                            lo_t, hi_t = (0.035, 0.21) if (ANTICIPATION_V4 and CONTACT_SAFE_PREP_V41) else ((0.025, 0.22) if ANTICIPATION_V4 else (0.035, 0.19))
                            if own[s][i, f - 1] < 0 and lo_t <= tau <= hi_t:
                                bell = float(np.sin(np.pi * (tau - lo_t) / (hi_t - lo_t)) ** 2)
                                if CONTACT_SAFE_PREP_V41 and ANTICIPATION_V4 and other_own_cnt[i] > 0:
                                    bell *= 0.15
                            else:
                                bell = 0.0
                            # Never pull a finger down below black-key tops while crossing over a black key into a slot.
                            t_i = max(tgt_mm, 15.5) if (crosses_blk and tau > 0.055 and f >= 2) else tgt_mm
                            pre_lift_tgt.append(t_i)
                            pre_lift_w.append(bell)
                    if REBOUND_V4 and not preserve_source:
                        nxt_touch = evs_f[ie + 1]['touch'] if ie + 1 < len(evs_f) else 1e9
                        nxt_same_k = (ie + 1 < len(evs_f)) and (evs_f[ie + 1]['key'] == e['key'])
                        if (not nxt_same_k) and (nxt_touch - e['off'] >= 0.095):
                            reb_s = STYLE_V4['rebound']
                            neut_r = max(0.0, 1.0 - max(lyr, stac))
                            rb_mm = (
                                (3.2 + 2.4 * er) * lyr
                                + (15.5 + 8.5 * er) * stac * reb_s
                                + (8.0 + 6.5 * er) * neut_r * (0.55 + 0.45 * reb_s)
                                + (6.5 * acc_ + 5.0 * chord_w_e) * reb_s
                            )
                            rb_mm = float(np.clip(rb_mm, 3.0, 26.5))
                            # Clear black keys if the next note on this finger crosses a black key.
                            nxt_cross_blk = False
                            if (not is_blk_e) and ie + 1 < len(evs_f) and evs_f[ie + 1]['key'] != e['key']:
                                ka2, kb2 = sorted((e['key'], evs_f[ie + 1]['key']))
                                nxt_cross_blk = any((kk + 9) % 12 in (1, 3, 6, 8, 10) for kk in range(ka2 + 1, kb2))
                            t_r0 = e['off'] + 0.025
                            t_r1 = min(e['off'] + 0.145, nxt_touch - 0.035)
                            if t_r1 > t_r0 + 0.015:
                                i_ra = max(0, int(np.ceil((t_r0 - times[0]) * fps)))
                                for i in range(i_ra, nf):
                                    ti = times[i]
                                    if ti >= t_r1:
                                        break
                                    if own[s][i, f - 1] >= 0:
                                        continue
                                    if any(a_rs - 1e-6 <= ti <= b_rs + 1e-6 for a_rs, b_rs in rs_intervals_by_f[f - 1]):
                                        continue
                                    u_r = (ti - t_r0) / (t_r1 - t_r0)
                                    rb_bell = float(np.sin(np.pi * u_r) ** 2)
                                    rb_list.append((i, f - 1, e['key']))
                                    rb_tgt_list.append(max(rb_mm, 15.5) if (nxt_cross_blk and f >= 2) else rb_mm)
                                    rb_w_list.append(rb_bell)
            pre = np.array(pre, int).reshape(-1, 3)
            rb_arr = np.array(rb_list, int).reshape(-1, 3)
            rs_arr = np.array(rs_list, int).reshape(-1, 3)
            samples = np.array(samples, float).reshape(-1, 6)
            if lift_apex_set and len(samples):
                for _row in range(len(samples)):
                    if (int(samples[_row, 0]), int(samples[_row, 1])) in lift_apex_set:
                        samples[_row, 3] = 0.0
            si, sf, sk = samples[:, 0].astype(int), samples[:, 1].astype(int), samples[:, 2].astype(int)
            Rk, ok = kb.frames(sk, ang_all[si, sk])
            regs = []
            for lo_a, hi_a in ((kb.region_lo, kb.region_hi), (kb.region2_lo, kb.region2_hi)):
                lo_, hi_ = lo_a[sk].copy(), hi_a[sk].copy()
                mx = np.minimum(PAD_X_M, 0.45 * (hi_[:, 0] - lo_[:, 0])); mz = np.minimum(PAD_Z_M, 0.45 * (hi_[:, 2] - lo_[:, 2]))
                lo_[:, 0] += mx; hi_[:, 0] -= mx; lo_[:, 2] += mz; hi_[:, 2] -= mz
                regs.append((T(lo_), T(hi_)))
            ev = samples[:, 4]
            i_on_arr = samples[:, 5]
            i0 = np.arange(len(samples))
            for u in np.unique(ev):
                m = np.flatnonzero(ev == u)
                i0[m] = m[np.argmin(np.abs(si[m] - i_on_arr[m]))]
            same = T(ev[1:] == ev[:-1]) * T((si[1:] == si[:-1] + 1))
            is_blk_s = np.isin((sk + 9) % 12, (1, 3, 6, 8, 10))
            own_pos = own[s] >= 0
            k_hi = np.where(own_pos, own[s], -1).max(axis=1)
            k_lo = np.where(own_pos, own[s], 999).min(axis=1)
            wide_raw = (own_pos.sum(axis=1) >= 2) & ((k_hi - k_lo) >= 10)
            wide_mask = maximum_filter1d(wide_raw.astype(float), size=9, mode='nearest') > 0.5
            oct_lock_raw = wide_mask.astype(np.float32)
            if OCTAVE_LOCK_V5:
                # Also lock inner-finger octave bridge during rapid broken octaves / wide outer-finger leaps (>=10 st within 0.30s)
                ev_all_s = sorted(((e['on'], e['key'], ff_) for ff_ in range(1, 6) for e in sch.finger[s][ff_]), key=lambda x: x[0])
                for ia in range(len(ev_all_s) - 1):
                    ta_e, ka_e, fa_e = ev_all_s[ia]
                    tb_e, kb_e, fb_e = ev_all_s[ia + 1]
                    if 0.0 <= tb_e - ta_e <= 0.30 and abs(kb_e - ka_e) >= 10:
                        if (fa_e == 1 and fb_e in (4, 5)) or (fb_e == 1 and fa_e in (4, 5)):
                            i_a = max(0, int(np.floor((ta_e - 0.04 - times[0]) * fps)))
                            i_b = min(nf, int(np.ceil((tb_e + 0.06 - times[0]) * fps)) + 1)
                            oct_lock_raw[i_a:i_b] = np.maximum(oct_lock_raw[i_a:i_b], 0.88)
            oct_lock_arr = np.clip(gaussian_filter1d(oct_lock_raw, 3.5, mode='nearest') * 1.15, 0.0, 1.0).astype(np.float32)
            fan_src = np.maximum(wide_mask.astype(float), (oct_lock_raw > 0.5).astype(float)) if OCTAVE_LOCK_V5 else wide_mask.astype(float)
            pinky_wide_w = np.where((sf == 4) & wide_mask[si], 2.4, 1.0)
            thumb_w = 3.5 if (hold_lock and natural_hand) else W['thumb_contact']
            w_samples = samples[:, 3] * np.where(sf == 0, thumb_w, pinky_wide_w)
            own_blk = (own_pos & np.isin((np.where(own_pos, own[s], 0) + 9) % 12, (1, 3, 6, 8, 10))).any(axis=1)
            front_w = ((~is_blk_s) & kb.two[sk] & (sf > 0) & ~own_blk[si]).astype(np.float32)
            data[s] = dict(si=T(si, torch.long), sf=T(sf, torch.long), w=T(w_samples), Rk=T(Rk), ok=T(ok), regs=regs,
                           same=same, i0=T(i0, torch.long), hold=T(samples[:, 3] >= 1.0), lo=T(hs.lo / scale), hi=T(hs.hi / scale),
                           is_blk_s=T(is_blk_s, torch.bool), is_two_s=T((~is_blk_s) & kb.two[sk], torch.bool), front_w=T(front_w),
                           wide_f=T(wide_mask.astype(np.float32), torch.float32),
                           oct_lock=T(oct_lock_arr, torch.float32),
                           fan_f=T(np.clip(gaussian_filter1d(fan_src, 6.0, mode='nearest') * 1.25, 0.0, 1.0).astype(np.float32), torch.float32))
            ch_mask = np.zeros(nf, bool)
            if changed_set:
                for _uid, (nid_, _on, _off, ev_t0, ev_t1, _fi) in ev_meta.items():
                    if nid_ in changed_set:
                        ch_mask[(times >= ev_t0 - 0.12) & (times <= ev_t1 + 0.12)] = True
            changed_masks[s] = ch_mask
            if natural_hand:
                abd_src_deg = np.abs(np.rad2deg(Xs[s][:, 9:13]))
                mcp_src_all = np.rad2deg(Xs[s][:, [16, 19, 22, 25]])
                pip_src_all = np.rad2deg(Xs[s][:, [17, 20, 23, 26]])
                slant_masks[s] = (
                    (abd_src_deg[:, :3].max(1) > 13.0)
                    | (abd_src_deg[:, 3] > 18.0)
                    | ((mcp_src_all > 30.0) & (pip_src_all < 5.0)).any(1)
                )
            else:
                slant_masks[s] = np.zeros(nf, bool)
            if hold_lock:
                sample_times = times[si]
                sample_on = np.array([ev_meta[int(u)][1] for u in ev], float) if len(ev) else np.zeros(0, float)
                sample_off = np.array([ev_meta[int(u)][2] for u in ev], float) if len(ev) else np.zeros(0, float)
                is_hold_exact = (sample_times >= sample_on - 1e-6) & (sample_times <= sample_off + 1e-6)
                is_press_hold = sample_times <= sample_off + 1e-6
                i_first = np.arange(len(samples))
                u_evs = np.unique(ev)
                ev_idx = np.zeros(len(samples), np.int64)
                ev_first = np.zeros(len(u_evs), np.int64)
                ev_hold_cnt = np.zeros(len(u_evs), np.float32)
                for ei, u in enumerate(u_evs):
                    m = np.flatnonzero(ev == u)
                    after_on = sample_times[m] >= sample_on[m] - 1e-6
                    f_idx0 = m[int(np.argmax(after_on))] if after_on.any() else m[0]
                    i_first[m] = f_idx0
                    ev_idx[m] = ei
                    ev_first[ei] = f_idx0
                    ev_hold_cnt[ei] = float(is_hold_exact[m].sum())
                is_first_on = (np.arange(len(si)) == i_first) & (sample_times >= sample_on - 1e-6)
                is_near_on = (np.abs(sample_times - sample_on) <= (1.0 / fps + 1e-6))
                # the last ~90 ms before the finger lets go: smoothing pulled the coming lift into the hold, so the pad was
                # 2-2.7 mm above a key that was still down (demo / fe023 left hand, 2026-11-21)
                is_near_off = (sample_times <= sample_off + 1e-6) & (sample_times >= sample_off - OFF_PIN_S)
                same_hold = (ev[1:] == ev[:-1]) & (si[1:] == si[:-1] + 1) & is_press_hold[1:] & is_press_hold[:-1]
                # frames where this hand holds keys and is not striking or letting go: the arm and wrist should be still
                # there (own engine, 2026-11-20: the user saw the hand shake while holding)
                grip = np.zeros(nf, bool)
                grip[si[is_hold_exact]] = True
                for k_s in np.flatnonzero(is_near_on | (np.abs(sample_times - sample_off) <= 0.05)):
                    grip[max(0, si[k_s] - 3):si[k_s] + 4] = False
                data[s].update(i_first=T(i_first, torch.long), grip=T(grip, torch.float32),
                               ev_idx=T(ev_idx, torch.long),
                               ev_first=T(ev_first, torch.long),
                               ev_hold_cnt=T(ev_hold_cnt, torch.float32),
                               n_ev=len(u_evs),
                               is_hold_exact=T(is_hold_exact, torch.float32),
                               is_press_hold=T(is_press_hold, torch.float32),
                               is_first_on=T(is_first_on, torch.float32),
                               is_near_on=T(is_near_on, torch.float32),
                               is_near_off=T(is_near_off, torch.float32),
                               same_hold=T(same_hold, torch.float32),
                               surf_y=T(kb.region_lo[sk, 1]))
            if anatomical or hold_lock:
                # Include the thumb passing under non-adjacent fingers. MCP base
                # spheres share tissue in the web and are excluded by the rig mask.
                a,b = np.where(hs.ff[:,None] & hs.ff[None,:] & (hs.sph_f[:,None]<hs.sph_f[None,:]))
                data[s].update(pairA=T(a,torch.long),pairB=T(b,torch.long),pairR=T(hs.sph_r[a]+hs.sph_r[b]))
            data[s].update(near_keys(s, Xs[s]))
            sgn_num = -1.0 if s == 'L' else 1.0
            if natural_hand:
                crossing_mask = np.zeros(nf, bool)
                t_evs = sch.finger[s][1]
                o_evs = [eb for fb in (2, 3, 4) for eb in sch.finger[s][fb]]
                dk_max = 9 if BIOMECH else 5
                g_max = 0.35 if BIOMECH else 0.14
                t_pre = 0.22 if BIOMECH else 0.12
                t_post = 0.12 if BIOMECH else 0.10
                for ea in t_evs:
                    if ea['end'] < times[0] - 0.25 or ea['touch'] > times[-1] + 0.25:
                        continue
                    for eb in o_evs:
                        dk = sgn_num * (ea['key'] - eb['key'])
                        if not (0 < dk <= dk_max):
                            continue
                        g_ab = eb['touch'] - ea['end']
                        g_ba = ea['touch'] - eb['end']
                        if -0.05 <= g_ab <= g_max:
                            t_mid = 0.5 * (ea['end'] + eb['touch'])
                            crossing_mask[(times >= t_mid - t_pre) & (times <= t_mid + t_post)] = True
                        elif -0.05 <= g_ba <= g_max:
                            t_mid = 0.5 * (eb['end'] + ea['touch'])
                            crossing_mask[(times >= t_mid - t_pre) & (times <= t_mid + t_post)] = True
                data[s]['non_cross'] = T((~crossing_mask).astype(np.float32))
                _, tip_c_nat0, _ = th[s].geometry(T(Xs[s]), need_tips=False)
                nat_dx_src[s] = sgn_num * (tip_c_nat0[:, 1, 0] - tip_c_nat0[:, 0, 0]).cpu().numpy() * 1000.0
            if hold_lock and preserve_source:
                sph_src, clouds_src, sub_src, ext_src = th[s].geometry(T(Xs[s]), extra=True)
                sph_src_by_side[s] = sph_src
                good_mask = np.zeros(len(si), np.float32)
                anchor_pt_3d = np.zeros((len(si), 3), np.float32)
                v_src_arr = np.zeros(len(si), np.int64)
                raw_focus = np.zeros(nf, float)
                if len(si):
                    source_pad = clouds_src[data[s]['si'], data[s]['sf']]
                    loc_src = torch.einsum('mvj,mjk->mvk', source_pad - data[s]['ok'][:, None], data[s]['Rk'])
                    onset_src = loc_src[data[s]['i_first']]
                    v_src = onset_src[..., 1].argmin(1)
                    row = torch.arange(len(si), device=dev)
                    pt_src_all = loc_src[row, v_src]
                    # Clamp good anchors tangentially to the contact region and vertically near surfaceY.
                    pt_min = pt_src_all.clone()
                    pt_min[:, 1] = torch.clamp(pt_min[:, 1], min=data[s]['surf_y'] - 0.0005, max=data[s]['surf_y'] + 0.0005)
                    rects_t = torch.stack([torch.stack([pt_min[:, 0].clamp(lo_[:, 0], hi_[:, 0]), pt_min[:, 1], pt_min[:, 2].clamp(lo_[:, 2], hi_[:, 2])], 1)
                                           for lo_, hi_ in regs])
                    best_t = (rects_t - pt_min[None]).square().sum(-1).argmin(0)
                    clamped_3d = rects_t[best_t, row].cpu().numpy()
                    # Measure input strike gap against the un-shrunk playable key regions (matching audit/landing).
                    raw_regs = ((T(kb.region_lo[sk]), T(kb.region_hi[sk])), (T(kb.region2_lo[sk]), T(kb.region2_hi[sk])))
                    raw_rects = torch.stack([pt_src_all.clamp(min=lo_, max=hi_) for lo_, hi_ in raw_regs])
                    gap_mm_all = (((raw_rects - pt_src_all[None]).square().sum(-1)).min(0).values + 1e-12).sqrt().cpu().numpy() * 1000
                    pt_src_np = pt_src_all.cpu().numpy()
                    v_src_np = v_src.cpu().numpy()
                    steep_src_np = distal_curl_deg(ext_src[1][:, 1:, :, 1], ext_src[2]).cpu().numpy()
                    surf_y_np = kb.region_lo[sk, 1]
                    min_y_np = loc_src[..., 1].min(1).values.cpu().numpy()
                    bad_own_si = si[(surf_y_np - min_y_np) * 1000 > 1.5]
                    if len(bad_own_si):
                        raw_focus[bad_own_si] = 1.0
                    for u in np.unique(ev):
                        m = np.flatnonzero(ev == u)
                        nid, ev_on, ev_off, ev_touch, ev_end, f_idx = ev_meta[int(u)]
                        idx0 = i_first[m[0]]
                        hold_idx = m[is_hold_exact[m]]
                        src_slip_mm = float(np.linalg.norm((pt_src_np[hold_idx] - pt_src_np[idx0])[:, [0, 2]], axis=1).max() * 1000) if len(hold_idx) else 0.0
                        src_gap_mm = float(gap_mm_all[idx0])
                        src_back = bool(f_idx > 0 and len(hold_idx) and (steep_src_np[si[hold_idx], f_idx - 1] > 90.0).any())
                        is_changed = (nid in changed_set) or (natural_hand and bool((changed_masks[s][si[m]] | slant_masks[s][si[m]]).any()))
                        if (not is_changed) and (src_slip_mm <= 1.5) and (src_gap_mm <= 1.5) and (not src_back):
                            ph_m = m[is_press_hold[m]]
                            good_mask[ph_m] = 1.0
                            v_src_arr[m] = v_src_np[idx0]
                            anchor_pt_3d[m] = clamped_3d[idx0]
                        else:
                            raw_focus[(times >= ev_touch - 0.35) & (times <= ev_end + 0.35)] = 1.0
                    if lift_apex_set:
                        for k_si in range(len(si)):
                            if (int(si[k_si]), int(sf[k_si])) in lift_apex_set:
                                good_mask[k_si] = 0.0
                pts_src = torch.cat([sph_src, sub_src.reshape(nf, -1, 3)], 1)
                rad_src = torch.cat([th[s].r, torch.zeros(sub_src.shape[1] * sub_src.shape[2], device=dev)])
                local_src = torch.einsum('nkqa,nkab->nkqb', pts_src[:, None] - data[s]['o'][:, :, None], data[s]['R'])
                pc_, ph_, pt_ = data[s]['pc'], data[s]['ph'], data[s]['pt']
                sd_src = torch.minimum(_box_sd(local_src, pc_[:, :, None, 0], ph_[:, :, None, 0], pt_[:, :, None, 0]),
                                       _box_sd(local_src, pc_[:, :, None, 1], ph_[:, :, None, 1], pt_[:, :, None, 1]))
                sd_src = sd_src.transpose(1, 2) - rad_src[None, :, None]
                own_t_sub0 = data[s]['sk_t'].repeat_interleave(sub_src.shape[2], 1)
                own_any = torch.cat([data[s]['sk_s'], own_t_sub0], 1)
                valid3 = data[s]['valid'][:, None, :]
                ext_pen_mm = (-sd_src * 1000).masked_fill(own_any | ~valid3, -1e9).amax((1, 2))
                own_sub_pen_mm = (-sd_src[:, len(hs.sph_r):] * 1000).masked_fill(~(own_t_sub0 & valid3), -1e9).amax((1, 2))
                ff_gap_mm = (((sph_src[:, data[s]['pairA']] - sph_src[:, data[s]['pairB']]).norm(dim=-1) - data[s]['pairR']) * 1000).min(dim=1).values
                bad_geo = ((ext_pen_mm > 0.5) | (own_sub_pen_mm > 1.5) | (ff_gap_mm < 2.5)).cpu().numpy()
                r_geo = max(1, int(round(0.15 * fps)))
                if bad_geo.any():
                    raw_focus = np.maximum(raw_focus, maximum_filter1d(bad_geo.astype(float), size=2 * r_geo + 1, mode='nearest'))
                if articulate:
                    for a_s, b_s in rs_focus_spans:
                        raw_focus[(times >= a_s - 0.10) & (times <= b_s + 0.10)] = 1.0
                if calm_arm and nf > 1:
                    arm_sm, wy_sm = calm_ref[s]
                    arm_diff = np.abs(np.diff(Xs[s][:, 3:8], axis=0)).max(1) > np.deg2rad(0.75)
                    wsp_src = np.linalg.norm(np.diff(Xs[s][:, :3], axis=0), axis=1) > 0.0085
                    arm_bad = (
                        (np.abs(Xs[s][:, 3:8] - arm_sm).max(1) > np.deg2rad(4.0))
                        | (np.abs(Xs[s][:, 1] - wy_sm) > 0.006)
                    )
                    arm_bad[1:] |= arm_diff | wsp_src
                    arm_bad[:-1] |= arm_diff | wsp_src
                    if arm_bad.any():
                        r_arm = max(1, int(round(0.30 * fps)))
                        raw_focus = np.maximum(raw_focus, maximum_filter1d(arm_bad.astype(float), size=2 * r_arm + 1, mode='nearest'))
                if natural_hand:
                    dx_12_src = nat_dx_src[s]
                    mcp_src_deg = np.rad2deg(Xs[s][:, [16, 19, 22, 25]]).min(1)
                    nat_bad = ((~crossing_mask) & (dx_12_src < 14.0)) | (mcp_src_deg < 0.0) | slant_masks[s]
                    if nat_bad.any():
                        r_nat = max(1, int(round(0.20 * fps)))
                        raw_focus = np.maximum(raw_focus, maximum_filter1d(nat_bad.astype(float), size=2 * r_nat + 1, mode='nearest'))
                raw_focus_by_side[s] = raw_focus
                r_edge = max(1, int(round(0.06 * fps)))
                focus_np = np.clip(gaussian_filter1d(maximum_filter1d(raw_focus, size=2 * r_edge + 1, mode='nearest'), sigma=max(1.0, 0.08 * fps), mode='nearest'), 0.0, 1.0)
                data[s].update(good_mask=T(good_mask, torch.float32), anchorPoint3d=T(anchor_pt_3d, torch.float32),
                               anchorVertexSrc=T(v_src_arr, torch.long), focus_w=T(focus_np, torch.float32))
            elif anatomical and not hold_lock:
                data[s]['prepWeight'] = T(prep_weights)
                # Choose one skin vertex and one key-local point per strike. The soft
                # pad centroid can migrate several centimetres while staying on a long key.
                if len(si):
                    _, clouds, _ = th[s].geometry(T(Xs[s]))
                    source_pad = clouds[data[s]['si'],data[s]['sf']]
                    local = torch.einsum('mvj,mjk->mvk',source_pad-data[s]['ok'][:,None],data[s]['Rk'])
                    onset = local[data[s]['i0']]
                    vertices = onset[...,1].argmin(1)
                    row = torch.arange(len(si),device=dev)
                    seed = onset[row,vertices]
                    rects = torch.stack([seed.clamp(min=lower,max=upper) for lower,upper in regs])
                    best = (rects-seed).square().sum(-1).argmin(0)
                    data[s].update(anchorVertex=vertices,anchorPoint=rects[best,row],anchorWeight=T(samples[:,3]))
            if anatomical and hold_lock:
                data[s]['prepWeight'] = T(prep_weights)

            Rp, op = kb.frames(pre[:, 2], ang_all[pre[:, 0], pre[:, 2]])
            data[s].update(pi=T(pre[:, 0], torch.long), pf_=T(pre[:, 1], torch.long), Rp=T(Rp), op=T(op), top_p=T(kb.region_lo[pre[:, 2], 1]),
                           nt=T((sf > 0) & (samples[:, 3] > 0.5)))     # contact samples of fingers 2-5 while held
            if motion_profile.ROUTE_N7 and not preserve_source:
                black = np.flatnonzero(np.isin((np.arange(88)+21)%12, (1,3,6,8,10)))
                data[s]['slot_gate'] = T(slot_windows(times, sch.finger[s]))
                data[s]['black_top'] = float(np.median(kb.rest_pos[black,1]+kb.region_lo[black,1]))
                data[s]['black_front'] = float(np.median(kb.rest_pos[black,2]+kb.prim_c[black,0,2]+kb.prim_h[black,0,2]))
            if motion_profile.STAY_N7 and not preserve_source:
                # Let an idle finger keep its curl between nearby assignments.
                # Use detached endpoints so a rest preference cannot tug a contact.
                bridge = []
                for f in range(2,6):
                    lane = sch.finger[s][f]
                    for prev, nxt in zip(lane, lane[1:]):
                        dt = nxt['touch'] - prev['off']
                        if not .1 < dt < 1.3 or abs(nxt['key']-prev['key']) > 4:
                            continue
                        a = round((prev['off']-times[0])*fps)
                        b = round((nxt['touch']-times[0])*fps)
                        if a < 0 or b >= nf or np.ptp(Xs[s][a:b+1,0]) > .12:
                            continue
                        for j in range(a+1,b):
                            if own[s][j,f-1] < 0:
                                edge = min(j-a,b-j)/(.075*fps)
                                bridge.append((a,b,j,14+3*(f-1),min(1.,edge)**2))
                if bridge:
                    spans = np.asarray(bridge)
                    data[s]['curl_span'] = tuple(T(x,torch.long) for x in spans[:,:4].T) + (T(spans[:,4]),)
            if motion_profile.PLACE_N7 and not preserve_source:
                weight, goal, reuse, curl, ratio = compact_position(times, sch.finger[s], Xs[s])
                data[s].update(anchor_w=T(weight), anchor_x=T(goal), reuse=T(reuse), next_curl=T(curl))
                th[s].ratio = T(ratio)
            if motion_profile.ARCH_N7 and not preserve_source:
                # Prepare a curved finger, then yield at PIP as the knuckle drives
                # the key. Reduce the request on held neighbours and wide spans.
                from scipy.ndimage import gaussian_filter1d
                busy = gaussian_filter1d(other_own_cnt.astype(float), .038*fps, mode='nearest')
                arch = np.zeros((nf, 4))
                lift = np.zeros(nf)
                for finger in range(2, 6):
                    previous = -np.inf
                    for event in sch.finger[s][finger]:
                        touch, down = event['touch'], event['on']
                        start = max(previous, touch - .165)
                        previous = event['off']
                        if touch - start < .045:
                            continue
                        lo, hi = np.searchsorted(times, [start, down + .09])
                        if hi <= lo:
                            continue
                        span = slice(lo, hi)
                        t = times[span]
                        strength = np.clip((event.get('velocity') or .6), 0, 1)
                        peak = touch - .034
                        sigma = np.where(t < peak, .066, .050)
                        wave = np.exp(-.5*((t-peak)/sigma)**2)
                        wave *= np.clip((t-start)/.045, 0, 1)
                        wave *= np.clip(1.12 - .42*busy[span], .06, 1.)
                        arch[span, finger-2] = np.maximum(arch[span, finger-2], wave*(.7+.3*strength))
                        lift[span] = np.maximum(lift[span], wave*(3+4*strength))
                data[s]['arch'] = T(gaussian_filter1d(arch, .018*fps, axis=0))
                data[s]['arch_lift'] = T(gaussian_filter1d(lift, .036*fps))
            if PLAY_V2 and not preserve_source and len(pre_lift_tgt):
                data[s]['pl_tgt'] = T(pre_lift_tgt)
                data[s]['pl_w'] = T(pre_lift_w)
            if REBOUND_V4 and not preserve_source and len(rb_arr):
                Rrb, orb = kb.frames(rb_arr[:, 2], ang_all[rb_arr[:, 0], rb_arr[:, 2]])
                data[s].update(
                    rb_i=T(rb_arr[:, 0], torch.long),
                    rb_f=T(rb_arr[:, 1], torch.long),
                    rb_R=T(Rrb),
                    rb_o=T(orb),
                    rb_top=T(kb.region_lo[rb_arr[:, 2], 1]),
                    rb_tgt=T(rb_tgt_list),
                    rb_w=T(rb_w_list),
                )
            if articulate:
                data[s]['lift_cap'] = T(np.where(pre_is_restrike, 13.0, LIFT_CAP_MM))
                data[s]['rs_i'] = T(rs_arr[:, 0], torch.long)
                data[s]['rs_f'] = T(rs_arr[:, 1], torch.long)
                if len(rs_arr):
                    Rr, or_ = kb.frames(rs_arr[:, 2], ang_all[rs_arr[:, 0], rs_arr[:, 2]])
                    data[s]['rs_R'] = T(Rr)
                    data[s]['rs_o'] = T(or_)
                    data[s]['rs_top'] = T(kb.region_lo[rs_arr[:, 2], 1])
                    data[s]['rs_tgt'] = T(rs_target_mm)
                else:
                    data[s]['rs_R'] = torch.zeros((0, 3, 3), dtype=torch.float32, device=dev)
                    data[s]['rs_o'] = torch.zeros((0, 3), dtype=torch.float32, device=dev)
                    data[s]['rs_top'] = torch.zeros(0, dtype=torch.float32, device=dev)
                    data[s]['rs_tgt'] = torch.zeros(0, dtype=torch.float32, device=dev)
            n_sph = len(hs.sph_f)
            pf = np.concatenate([hs.sph_f, np.repeat(np.arange(5), th[s].tip_sub.shape[1])])   # finger of each checked point
            if (motion_profile.CLEAR_N7 and 'slot_gate' in data[s]) or PRED_CLEAR_V5:
                data[s]['slot_digits'] = T(pf,torch.long)
            # Load V5 plan tensors for side s before prep_key_masks so Phase 5 margins apply immediately
            vp_s = (v5_plan.get(s) if (isinstance(v5_plan, dict) and s in v5_plan and v5_plan[s].get('active')) else None)
            if vp_s is not None and not preserve_source:
                if PHRASE_PLAN_V5 and vp_s.get('wrist_xyz') is not None:
                    data[s]['v5_wxyz'] = T(vp_s['wrist_xyz'] * 1000.0)
                    data[s]['v5_wstiff'] = T(vp_s['wrist_stiff'])
                    data[s]['v5_roll'] = T(np.rad2deg(hss[s].home[5] + vp_s['arm_roll']))
                    data[s]['v5_wflex'] = T(np.rad2deg(hss[s].home[6] + vp_s['wrist_flex']))
                    data[s]['v5_wdev'] = T(np.rad2deg(hss[s].home[7] + vp_s['wrist_dev']))
                if ADAPT_DEPTH_V5 and vp_s.get('spot_bands') and len(si):
                    sb = vp_s['spot_bands']
                    z_lo_w = np.array([sb.get(ev_meta[int(u)][0], (-0.11, -0.01))[0] for u in ev], dtype=float)
                    z_hi_w = np.array([sb.get(ev_meta[int(u)][0], (-0.11, -0.01))[1] for u in ev], dtype=float)
                    data[s]['v5_z_lo_loc'] = T(z_lo_w - kb.rest_pos[sk, 2])
                    data[s]['v5_z_hi_loc'] = T(z_hi_w - kb.rest_pos[sk, 2])
                if ARTIC_MEMORY_V5 and vp_s.get('finger_ctx') is not None:
                    fc = vp_s['finger_ctx']
                    data[s].update(
                        v5_mem_mcp=T(fc['mem_mcp_deg']),
                        v5_mem_pip=T(fc['mem_pip_deg']),
                        v5_mem_dip=T(fc['mem_dip_deg']),
                        v5_mem_w=T(fc['mem_w']),
                        v5_st_mcp=T(fc['strike_mcp_deg']),
                        v5_st_pip=T(fc['strike_pip_deg']),
                        v5_st_dip=T(fc['strike_dip_deg']),
                        v5_st_w=T(fc['strike_w']),
                        v5_th_cmc=T(fc['th_cmc_deg']),
                        v5_th_mcp=T(fc['th_mcp_deg']),
                        v5_th_ip=T(fc['th_ip_deg']),
                        v5_th_roll=T(fc['th_roll_deg']),
                        v5_th_w=T(fc['th_w']),
                        v5_dip_bias=T(fc['dip_bias_deg'] * DEG),
                        v5_dip_free=True,
                    )
                    th[s].ratio = T(fc['dip_ratio'])
                if PRED_CLEAR_V5 and vp_s.get('clear_plan') is not None:
                    cp = vp_s['clear_plan']
                    data[s].update(
                        v5_corridor=T(cp['corridor_gate']),
                        v5_hover_floor=T(cp['hover_floor_mm']),
                        v5_slot_x=T(cp['slot_center_x']),
                        v5_slot_xw=T(cp['slot_center_w']),
                        v5_bk_front=float(cp['bk_front']),
                        v5_bk_top=float(cp['bk_top']),
                    )
            pressing = np.where(pf[None] >= 0, own[s][:, np.maximum(pf, 0)] >= 0, False)       # (nf, Q)
            data[s]['free_pt'] = T((~pressing) & (pf[None] >= 0), torch.bool)
            data[s]['not_press_25'] = T((own[s][:, 1:5] < 0).astype(np.float32))
            if natural_hand:
                is_sph = np.arange(len(pf)) < n_sph
                press_m = np.where(
                    is_sph,
                    np.where(pf == 0, PRESS_MARGIN_MM, -1.5),
                    np.where(pf == 0, -1.8, 0.0 if use_v6_losses else -0.2),
                )
                _xt = {t_.strip() for t_ in os.environ.get('KEYTYR_EXP', '').split(',') if t_.strip()}   # exact tokens so 'restv1'/'norestpose' never trigger 'rest'
                free_key_marg = 0.3 if 'rest2' in _xt else 0.0 if 'rest' in _xt else IDLE_GAP_MM if IDLE_GAP else KEY_MARGIN_MM
                data[s]['marg'] = T(np.where(pressing, press_m[None, :], free_key_marg))
            else:
                data[s]['marg'] = T(np.where(pressing, PRESS_MARGIN_MM, KEY_MARGIN_MM))
            prep_key_masks(s)
            free_pad = 5 if natural_hand else FREE_PAD
            busy = maximum_filter1d((own[s] >= 0).astype(float), 2 * free_pad + 1, axis=0, mode='nearest')
            free = 1.0 - np.clip(gaussian_filter1d(busy, 2.0, axis=0, mode='nearest') * 1.2, 0, 1)     # (nf,5), eased
            Fw = np.zeros((nf, 29))
            for f in range(5):
                Fw[:, [8 + f, 13 + 3 * f, 14 + 3 * f, 15 + 3 * f]] = free[:, f:f + 1]
            Fw[:, 28] = free[:, 0]
            data[s]['Fw'] = T(Fw)
            if not use_v6_losses:
                free_sig = min(FREE_SIGMA, 3.0) if (PLAY_V2 and not preserve_source) else FREE_SIGMA
                if free_sig > 0:
                    blur_w = Fw * data[s]['focus_w'].cpu().numpy()[:, None] if (hold_lock and preserve_source) else Fw
                    Xs[s] = Xs[s] + blur_w * (gaussian_filter1d(Xs[s], free_sig, axis=0, mode='nearest') - Xs[s])
            if use_v6_losses:
                import hand_anatomy as ha
                import v6_losses as v6l
                vp6 = v6_plan.get(s)
                play_h6 = ha.make_play_home(hs)
                sh_x6 = -0.223 if s == 'L' else 0.153
                w_xyz6 = vp6.wrist_xyz if (vp6 is not None and vp6.active) else Xs[s][:, :3]
                wyaw6 = np.clip(-0.58 * np.arctan2(w_xyz6[:, 0] - sh_x6, 0.406), -0.34, 0.34)
                pip_idx6 = [int(np.flatnonzero((hs.sph_f == f_i) & (hs.sph_j == 1))[0]) for f_i in range(1, 5)]
                dip_idx6 = [int(np.flatnonzero((hs.sph_f == f_i) & (hs.sph_j == 2))[0]) for f_i in range(1, 5)]
                bk_ids6 = [k_i for k_i in range(88) if (k_i + 9) % 12 in (1, 3, 6, 8, 10)]
                bk_front6 = float(max(kb.rest_pos[k_i, 2] + kb.prim_c[k_i, 0, 2] + kb.prim_h[k_i, 0, 2] for k_i in bk_ids6))
                bk_top6 = float(max(kb.rest_pos[k_i, 1] + kb.prim_c[k_i, 0, 1] + kb.prim_h[k_i, 0, 1] for k_i in bk_ids6))
                wsm6 = np.ones(29, dtype=np.float32); wsm6[:3] = 3.0; wsm6[3:8] = 3.5; wsm6[8:13] = 2.2
                data[s].update(
                    v6_st=v6l.build_v6_static_tensors(dev, s, hand_anatomy=ha),
                    v6_pip_idx=torch.tensor(pip_idx6, dtype=torch.long, device=dev),
                    v6_dip_idx=torch.tensor(dip_idx6, dtype=torch.long, device=dev),
                    v6_not_press_25=T((own[s][:, 1:5] < 0).astype(np.float32)),
                    v6_busy_th=T((own[s][:, 0] >= 0).astype(np.float32)),
                    v6_oct_lock=T(vp6.oct_lock if (vp6 is not None and vp6.active) else np.zeros(nf, dtype=np.float32)),
                    v6_wx=T(w_xyz6[:, 0] * 1000.0),
                    v6_wy=T(w_xyz6[:, 1] * 1000.0),
                    v6_wz=T(w_xyz6[:, 2] * 1000.0),
                    v6_wroll=T(np.rad2deg(play_h6[5] + (vp6.wrist_roll if (vp6 is not None and vp6.active) else 0.0))),
                    v6_wflex=T(np.rad2deg(play_h6[6] + (vp6.wrist_flex if (vp6 is not None and vp6.active) else 0.0))),
                    v6_wdev=T(np.rad2deg(play_h6[7] + (vp6.wrist_dev if (vp6 is not None and vp6.active) else 0.0))),
                    v6_wyaw=T(np.rad2deg(wyaw6)),
                    v6_wpitch=T(np.full(nf, np.rad2deg(play_h6[4]), dtype=np.float32)),
                    v6_wrist_stiff=T(vp6.wrist_stiff if (vp6 is not None and vp6.active) else np.ones(nf, dtype=np.float32)),
                    v6_mcp_tgt=T(vp6.mcp_tgt if (vp6 is not None and vp6.active) else np.tile([4.5, 15.5, 15.5, 16.5, 17.0], (nf, 1))),
                    v6_pip_tgt=T(vp6.pip_tgt if (vp6 is not None and vp6.active) else np.tile([9.0, 15.5, 16.0, 16.5, 16.0], (nf, 1))),
                    v6_dip_bias=T(vp6.dip_bias if (vp6 is not None and vp6.active) else np.zeros((nf, 5), dtype=np.float32)),
                    v6_mem_mask=T(vp6.mem_mask if (vp6 is not None and vp6.active) else np.zeros((nf, 5), dtype=np.float32)),
                    v6_bk_front=bk_front6,
                    v6_bk_top=bk_top6,
                    v6_wsm=T(wsm6)[None, :],
                    fmarg=FINGER_MARGIN_LOCK_MM if hold_lock else FINGER_MARGIN_MM,
                    v5_dip_free=True,
                    v5_dip_bias=T((vp6.dip_bias if (vp6 is not None and vp6.active) else np.zeros((nf, 5), dtype=np.float32)) * DEG),
                )
            if hold_lock:
                data[s]['v_dyn'] = torch.zeros(len(si), dtype=torch.long, device=dev)
        if len(sides) == 2 and hold_lock and preserve_source and 'L' in sph_src_by_side and 'R' in sph_src_by_side:
            lr_d = torch.cdist(sph_src_by_side['L'], sph_src_by_side['R']) - th['L'].r[None, :, None] - th['R'].r[None, None, :]
            lr_bad = (lr_d.amin(dim=(1, 2)) * 1000 < 4.5).cpu().numpy()
            if lr_bad.any():
                r_lr = max(1, int(round(0.25 * fps)))
                lr_dil = maximum_filter1d(lr_bad.astype(float), size=2 * r_lr + 1, mode='nearest')
                r_edge = max(1, int(round(0.06 * fps)))
                for s_lr in ('L', 'R'):
                    rf = np.maximum(raw_focus_by_side[s_lr], lr_dil)
                    fn = np.clip(gaussian_filter1d(maximum_filter1d(rf, size=2 * r_edge + 1, mode='nearest'), sigma=max(1.0, 0.08 * fps), mode='nearest'), 0.0, 1.0)
                    data[s_lr]['focus_w'] = T(fn, torch.float32)
        body = [(T(c), T(h)) for c, h in kb.body]
    Z, Z0 = {}, {}
    air_leaps = {}
    for s in sides:
        Xs_init = Xs[s].copy()
        z0_np = Xs[s].copy()
        air_leap = np.zeros(nf, bool)
        if calm_arm and not use_v6_losses:
            arm_sm, wy_sm = calm_ref[s]
            blend = data[s]['focus_w'].cpu().numpy() if (hold_lock and preserve_source) else np.ones(nf)
            if PHRASE_PLAN_V5 and 'v5_wxyz' in data[s] and not preserve_source:
                # V5 Phase 2: preserve the C2-smooth phrase-planned wrist height, depth, roll & flexion
                # instead of overwriting them with calm_ref's heavy low-pass blur!
                Xs_init[:, 3:5] = Xs[s][:, 3:5] + blend[:, None] * (arm_sm[:, :2] - Xs[s][:, 3:5])
                z0_np[:, 3:5] = arm_sm[:, :2]
            else:
                Xs_init[:, 3:8] = Xs[s][:, 3:8] + blend[:, None] * (arm_sm - Xs[s][:, 3:8])
                Xs_init[:, 1] = Xs[s][:, 1] + blend * (wy_sm - Xs[s][:, 1])
                z0_np[:, 3:8] = arm_sm
                z0_np[:, 1] = wy_sm
            air = (own[s] < 0).all(axis=1)
            i = 0
            while i < nf:
                if not air[i]:
                    i += 1
                    continue
                j = i
                while j < nf and air[j]:
                    j += 1
                if i > 0 and j < nf and 2 <= j - i <= 45:
                    dx = float(np.hypot(Xs[s][j, 0] - Xs[s][i - 1, 0], Xs[s][j, 2] - Xs[s][i - 1, 2]))
                    max_step = float(np.linalg.norm(np.diff(Xs[s][i - 1:j + 1, :3], axis=0), axis=1).max())
                    if dx > 0.045 or max_step > 0.0085:
                        u = np.arange(1, j - i + 1, dtype=float) / (j - i + 1)
                        su = u ** 3 * (10.0 - 15.0 * u + 6.0 * u ** 2)
                        p0, p1 = Xs[s][i - 1, :3], Xs[s][j, :3]
                        interp = p0[None, :] + su[:, None] * (p1 - p0)[None, :]
                        if dx > 0.075:
                            interp[:, 1] += min(0.014, 0.08 * dx) * np.sin(np.pi * u)
                        Xs_init[i:j, :3] = interp
                        z0_np[i:j, :3] = interp
                        air_leap[i:j] = True
                i = j
        if natural_hand and not use_v6_losses:
            fw_np = data[s]['Fw'].cpu().numpy()
            foc = (data[s]['focus_w'].cpu().numpy() > 0.5)[:, None] if (hold_lock and preserve_source) else np.ones((nf, 1), bool)
            ch_m = changed_masks[s]
            rest_abd_np = np.deg2rad(REST_ABD_DEG[s])
            rest_mcp_np = np.deg2rad([12.0, 13.0, 14.0, 15.0])
            rest_pip_np = np.deg2rad([18.0, 19.0, 20.0, 21.0])
            # Clean extreme P2 finger postures on free fingers & changed-finger windows (skip overwrite for clean pure-code choreography)
            mcp_cols = [16, 19, 22, 25]
            pip_cols = [17, 20, 23, 26]
            dip_cols = [18, 21, 24, 27]
            z0_np[:, mcp_cols] = np.maximum(z0_np[:, mcp_cols], np.deg2rad(2.0))
            if preserve_source:
                for k_f, (mc, pc, dc, ac) in enumerate(zip(mcp_cols, pip_cols, dip_cols, (9, 10, 11, 12))):
                    f_free = fw_np[:, mc]
                    clean_w = f_free * np.where(ch_m, 0.75, 0.45)
                    extreme_f = (f_free > 0.5) & ((Xs[s][:, mc] < np.deg2rad(0.0)) | (Xs[s][:, mc] > np.deg2rad(30.0)) | (np.abs(Xs[s][:, ac]) > np.deg2rad(8.0)) | ch_m)
                    if extreme_f.any():
                        ew = np.where(extreme_f, np.maximum(clean_w, 0.65), clean_w) * (foc[:, 0] | ch_m)
                        Xs_init[:, mc] = Xs_init[:, mc] + ew * (rest_mcp_np[k_f] - Xs_init[:, mc])
                        Xs_init[:, pc] = Xs_init[:, pc] + ew * (rest_pip_np[k_f] - Xs_init[:, pc])
                        Xs_init[:, dc] = Xs_init[:, pc] * RATIO[k_f + 1]
                        Xs_init[:, ac] = Xs_init[:, ac] + ew * (rest_abd_np[k_f] - Xs_init[:, ac])
                        z0_np[:, mc] = z0_np[:, mc] + ew * (rest_mcp_np[k_f] - z0_np[:, mc])
                        z0_np[:, pc] = z0_np[:, pc] + ew * (rest_pip_np[k_f] - z0_np[:, pc])
                        z0_np[:, dc] = z0_np[:, pc] * RATIO[k_f + 1]
                        z0_np[:, ac] = z0_np[:, ac] + ew * (rest_abd_np[k_f] - z0_np[:, ac])
                abd_m = (fw_np[:, 9:13] > 0.7) & foc
                Xs_init[:, 9:13] = Xs_init[:, 9:13] + abd_m * 0.5 * (rest_abd_np[None, :] - Xs_init[:, 9:13])
                z0_np[:, 9:13] = z0_np[:, 9:13] + abd_m * 0.5 * (rest_abd_np[None, :] - z0_np[:, 9:13])
            non_cross_bool = data[s]['non_cross'].cpu().numpy() > 0.5
            # Clean free thumb stuck at extreme stick-out / tuck angles from P2
            if preserve_source:
                th_free = fw_np[:, 13]
                th_bad = non_cross_bool & (th_free > 0.5) & ((Xs[s][:, 13] < np.deg2rad(-10.0)) | (Xs[s][:, 13] > np.deg2rad(16.0)) | (Xs[s][:, 8] > np.deg2rad(14.0)) | ch_m)
                if th_bad.any():
                    tw = np.where(th_bad, np.where(ch_m, 0.75, 0.60) * th_free, 0.0) * (foc[:, 0] | ch_m)
                    th_tgts = {8: np.deg2rad(4.0), 13: 0.0, 14: np.deg2rad(8.0), 15: np.deg2rad(8.0 * RATIO[0]), 28: np.deg2rad(8.0 if s == 'L' else -8.0)}
                    for ci, tv in th_tgts.items():
                        Xs_init[:, ci] = Xs_init[:, ci] + tw * (tv - Xs_init[:, ci])
                        z0_np[:, ci] = z0_np[:, ci] + tw * (tv - z0_np[:, ci])
            tangled = non_cross_bool & ((nat_dx_src[s] < 10.0) | (np.rad2deg(Xs[s][:, 13]) > 25.0))
            if tangled.any():
                u_t = np.clip(gaussian_filter1d(maximum_filter1d(tangled.astype(float), size=5, mode='nearest'), sigma=2.0, mode='nearest'), 0.0, 1.0)
                tgt_vals = {
                    8: np.deg2rad(5.0),
                    13: 0.0,
                    14: np.deg2rad(6.0),
                    15: np.deg2rad(6.0 * RATIO[0]),
                    28: np.deg2rad(8.0 if s == 'L' else -8.0),
                }
                for ci, tv in tgt_vals.items():
                    Xs_init[:, ci] = Xs_init[:, ci] + u_t * (tv - Xs_init[:, ci])
                    z0_np[:, ci] = z0_np[:, ci] + u_t * (tv - z0_np[:, ci])
                Xs_init[:, 9:13] = Xs_init[:, 9:13] + u_t[:, None] * (rest_abd_np[None, :] - Xs_init[:, 9:13])
                z0_np[:, 9:13] = z0_np[:, 9:13] + u_t[:, None] * (rest_abd_np[None, :] - z0_np[:, 9:13])
                sev_roll = non_cross_bool & (nat_dx_src[s] < 6.0)
                if sev_roll.any():
                    u_roll = np.clip(gaussian_filter1d(maximum_filter1d(sev_roll.astype(float), size=5, mode='nearest'), sigma=2.0, mode='nearest'), 0.0, 1.0)
                    roll_tgt = np.deg2rad((12.5 if preserve_source else 9.5) * (1.0 if s == 'L' else -1.0))
                    Xs_init[:, 5] = Xs_init[:, 5] + u_roll * (roll_tgt - Xs_init[:, 5])
                    z0_np[:, 5] = z0_np[:, 5] + u_roll * (roll_tgt - z0_np[:, 5])
            sl_m = slant_masks[s]
            if sl_m.any():
                u_sl = np.clip(gaussian_filter1d(maximum_filter1d(sl_m.astype(float), size=5, mode='nearest'), sigma=2.0, mode='nearest'), 0.0, 1.0)
                abd_cap = np.deg2rad([9.0, 9.0, 9.0, 13.0])[None, :]
                clamped_abd = np.clip(Xs_init[:, 9:13], -abd_cap, abd_cap)
                Xs_init[:, 9:13] = Xs_init[:, 9:13] + u_sl[:, None] * (clamped_abd - Xs_init[:, 9:13])
                z0_np[:, 9:13] = np.clip(z0_np[:, 9:13], -abd_cap, abd_cap)
                for k_f, (mc, pc, dc) in enumerate(zip(mcp_cols, pip_cols, dip_cols)):
                    stiff = sl_m & (Xs_init[:, mc] > np.deg2rad(30.0)) & (Xs_init[:, pc] < np.deg2rad(8.0))
                    if stiff.any():
                        u_st = np.clip(gaussian_filter1d(maximum_filter1d(stiff.astype(float), size=5, mode='nearest'), sigma=2.0, mode='nearest'), 0.0, 1.0)
                        Xs_init[:, pc] = Xs_init[:, pc] + u_st * (np.deg2rad(16.0) - Xs_init[:, pc])
                        Xs_init[:, dc] = Xs_init[:, pc] * RATIO[k_f + 1]
                        Xs_init[:, mc] = Xs_init[:, mc] + u_st * (np.minimum(Xs_init[:, mc], np.deg2rad(32.0)) - Xs_init[:, mc])
                        z0_np[:, pc] = np.maximum(z0_np[:, pc], np.deg2rad(12.0))
            realign_m = ch_m | sl_m
            if realign_m.any():
                with torch.no_grad():
                    _, tips_ch0, _ = th[s].geometry(T(np.clip(Xs_init, hss[s].lo, hss[s].hi)), need_tips=False)
                    tip_x0 = tips_ch0[:, :, 0].cpu().numpy()   # (nf, 5)
                k_all = np.arange(len(kb.region_lo))
                R0_k, o0_k = kb.frames(k_all, np.zeros(len(k_all)))
                mid_loc = 0.5 * (kb.region_lo + kb.region_hi)
                key_wx = o0_k[:, 0] + np.einsum('kij,kj->ki', R0_k, mid_loc)[:, 0]
                has_press = (own[s] >= 0).any(axis=1)
                obs_idx, obs_dx = [], []
                for fi_ in range(nf):
                    if not has_press[fi_]:
                        continue
                    if not realign_m[fi_]:
                        obs_idx.append(fi_); obs_dx.append(0.0)
                    else:
                        fs_on = np.flatnonzero(own[s][fi_] >= 0)
                        dx_f = key_wx[own[s][fi_, fs_on]] - tip_x0[fi_, fs_on]
                        obs_idx.append(fi_); obs_dx.append(float(np.clip(dx_f.mean(), -0.06, 0.06)))
                if obs_idx:
                    dx_full = np.interp(np.arange(nf), obs_idx, obs_dx)
                    ch_env = gaussian_filter1d(maximum_filter1d(realign_m.astype(float), size=19, mode='nearest'), sigma=4.0, mode='nearest')
                    dx_shift = gaussian_filter1d(dx_full, sigma=3.0, mode='nearest') * np.clip(ch_env, 0.0, 1.0)
                    Xs_init[:, 0] = Xs_init[:, 0] + dx_shift
                    z0_np[:, 0] = z0_np[:, 0] + dx_shift
        air_leaps[s] = air_leap
        lo_s = hss[s].lo.copy()
        hi_s = hss[s].hi.copy()
        if SPLAY_CAP_V2 and natural_hand and not preserve_source:
            lo_s[9:13] = np.maximum(lo_s[9:13], np.deg2rad(ANAT_ABD_LO_DEG[s]))
            hi_s[9:13] = np.minimum(hi_s[9:13], np.deg2rad(ANAT_ABD_HI_DEG[s]))
            # Keep knuckles from hyperextending backwards or folding flat-sideways to 65 deg.
            lo_s[[16, 19, 22, 25]] = np.maximum(lo_s[[16, 19, 22, 25]], np.deg2rad(-2.0))
            hi_s[[16, 19, 22, 25]] = np.minimum(hi_s[[16, 19, 22, 25]], np.deg2rad(54.0))
            data[s]['lo'] = T(lo_s / scale)
            data[s]['hi'] = T(hi_s / scale)
        Xs_init = np.clip(Xs_init, lo_s, hi_s)
        z0_np = np.clip(z0_np, lo_s, hi_s)
        Z[s] = torch.nn.Parameter(T(Xs_init / scale))
        Z0[s] = T(z0_np / scale)
    wprior = torch.ones(29, device=dev) * W['prior_f']; wprior[:8] = W['prior_w']
    if PLAY_V2 and not preserve_source:
        wprior[13:28] = 0.032                     # preserve clean Stage-1 touch shapes & lift contrast without beating contact/keys
    if planned:                                   # Xs wrist x/z is the hand_path plan: hold it
        wprior[0] = wprior[2] = W['path_w']
    if 'holdy' in os.environ.get('KEYTYR_EXP', ''):   # experiment: hold the initial (own_gen planned) wrist height: hop arcs, lifts
        wprior[1] = W['path_w']
    for s in sides:
        if hold_lock and preserve_source:
            data[s]['wprior'] = wprior[None, :] * (1.0 + 20.0 * (1.0 - data[s]['focus_w'])[:, None])
        else:
            data[s]['wprior'] = wprior[None, :].expand(nf, -1).clone()
        if calm_arm and air_leaps[s].any():
            data[s]['wprior'][T(air_leaps[s], torch.bool), :3] *= 0.05
        if natural_hand and (changed_masks[s] | slant_masks[s]).any():
            data[s]['wprior'][T(changed_masks[s] | slant_masks[s], torch.bool), 0] *= 0.15
    wsm = torch.ones(29, device=dev); wsm[:8] = W['wrist_smooth']; wsm[8:13] = W['abd_smooth']
    if calm_arm:
        if preserve_source:
            wsm[:3] = 16.0
            wsm[1] = 12.0
            wsm[3:8] = 28.0
        else:
            wsm[:3] = 16.0
            wsm[1] = 3.2 if PHRASING_V4 else 7.0
            wsm[3:8] = 20.0
            if PLAY_V4:
                wsm[5] = 4.2 if WEIGHT_XFER_V4 else 10.5
                wsm[6] = 3.4 if PHRASING_V4 else 8.0
            elif PLAY_V2:
                wsm[5] = 10.5
                wsm[6] = 8.0
            else:
                wsm[6] = 12.0
    if natural_hand:
        wsm[8:13] = 18.0
        wsm[13:28] = 2.2 if preserve_source else (1.15 if (REBOUND_V4 or ANTICIPATION_V4) else 1.45)
    EXACT_FULL = os.environ.get('REFINE_EXACT_FULL') == '1'
    USE_GRAPH = (dev.type == 'cuda') and (not EXACT_FULL) and (os.environ.get('REFINE_NO_GRAPH') != '1')
    KEY_BUF_MM = 18.0
    FINGER_BUF_MM = 18.0
    HAND_BUF_MM = 25.0
    BODY_BUF_MM = 25.0
    n_it = iters or ITERS
    lr_t = torch.tensor(LR, dtype=torch.float32, device=dev)
    hw_t = torch.tensor(W['hands'], dtype=torch.float32, device=dev)
    sched = None
    if USE_GRAPH:
        try:
            opt = torch.optim.Adam(list(Z.values()), lr=lr_t, fused=True, capturable=True)
        except (TypeError, RuntimeError):
            USE_GRAPH = False
    if not USE_GRAPH:
        try:
            opt = torch.optim.Adam(list(Z.values()), lr=LR, fused=(dev.type == 'cuda'))
        except (TypeError, RuntimeError):
            opt = torch.optim.Adam(list(Z.values()), lr=LR)
        sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, n_it, eta_min=LR * 0.025)

    # Precompute static per-window tensors once outside the optimization loop (zero per-iter CPU->GPU copies)
    rest_mcp_t = torch.tensor([12.0, 13.0, 14.0, 15.0] if preserve_source else [11.5, 12.0, 12.5, 13.0], dtype=torch.float32, device=dev)[None, :]
    # Natural relaxed hand cascade: ring and pinky droop slightly softer/more curled at PIP than index.
    pip_casc = [0.0, 1.5, 4.0, 6.0] if (PLAY_V2 and not preserve_source) else [0.0, 0.0, 0.0, 0.0]
    rest_pip_t = torch.tensor([18.0, 19.0, 20.0, 21.0] if preserve_source else [19.5 - FLAT_PIP + pip_casc[0], 20.0 - FLAT_PIP + pip_casc[1], 20.5 - FLAT_PIP + pip_casc[2], 20.0 - FLAT_PIP + pip_casc[3]], dtype=torch.float32, device=dev)[None, :]
    grip_w_t = torch.tensor(
        [1.0, 0.04, 0.88, 1.0, 0.88, 0.05, 0.03, 1.0] if (SPAN_SAFE_V41 and (PHRASING_V4 or WEIGHT_XFER_V4) and not preserve_source)
        else ([1.0, 0.02, 0.85, 1.0, 0.85, 0.04, 0.02, 1.0] if ((PHRASING_V4 or WEIGHT_XFER_V4) and not preserve_source)
              else ([1.0, 0.12, 1.0, 1.35, 1.0, 0.35, 0.12, 1.35] if (PLAY_V2 and not preserve_source) else [1.0] * 8)),
        dtype=torch.float32, device=dev,
    )[None, :]
    pair_cap_t = torch.tensor([12.5, 12.5, 22.0], dtype=torch.float32, device=dev)[None, :]
    pair_min_t = torch.tensor([-12.5, -6.8, -7.8], dtype=torch.float32, device=dev)[None, :]
    pip_idx_t = torch.tensor([12, 21, 30, 39], dtype=torch.long, device=dev)
    dip_idx_t = torch.tensor([15, 24, 33, 42], dtype=torch.long, device=dev)
    oct_mcp_t = torch.tensor([10.5, 10.5, 11.5], dtype=torch.float32, device=dev)[None, :]
    oct_pip_t = torch.tensor([14.0, 14.5, 16.0], dtype=torch.float32, device=dev)[None, :]
    oct_dip_t = torch.tensor([8.0, 8.5, 9.5], dtype=torch.float32, device=dev)[None, :]
    couple_lim_t = (
        torch.tensor(COUPLE_LIM_V3_DEG, dtype=torch.float32, device=dev)[None, :, :]
        if (INDEPENDENCE_V3 and not preserve_source) else
        torch.tensor([22.0, 16.0, 16.0] if PLAY_V2 else [24.0, 20.0, 20.0], dtype=torch.float32, device=dev)[None, :, None]
    )
    kt_t = torch.tensor(TOGETHER_K if TOGETHER else TENDON_K, dtype=torch.float32, device=dev) if (TENDON or TOGETHER) else None
    exp_toks = {t_.strip() for t_ in os.environ.get('KEYTYR_EXP', '').split(',') if t_.strip()}
    couple_exp_gain = 3.0 if 'rest2' in exp_toks else 5.0 if 'rest' in exp_toks else 1.0
    holdy_exp_gain = 40.0 if 'holdy2' in exp_toks else 6.0 if 'holdy' in exp_toks else 1.0
    fold_exp = 'fold' in exp_toks
    blk_floor = 13.0 if (SOFT_BK_GRAZE_V5 and not preserve_source) else (14.5 if 'rest2' in exp_toks else 13.0 if 'rest' in exp_toks else LOW_IDLE_BLK_MM if LOW_IDLE else TOGETHER_FLOOR_MM if TOGETHER else 19.0)   # 'rest'/V5 soft graze: idle fingers may drape softly at black-key crown level (12.5 mm)
    c19 = torch.full((nf,), 19.0, dtype=torch.float32, device=dev)
    c0406 = torch.full((nf,), 0.406, dtype=torch.float32, device=dev)
    for s in sides:
        d = data[s]
        d['row_si'] = torch.arange(len(d['si']), device=dev)
        if hold_lock:
            if natural_hand:
                cw = d['w'] * torch.where(d['is_first_on'] > 0.5, 4.5, torch.where(d['is_near_on'] > 0.5, 2.4, 1.0))
            else:
                cw = d['w'] * torch.where(d['is_first_on'] > 0.5, 6.0, torch.where(d['is_near_on'] > 0.5, 2.5, 1.0))
            d['cw'] = cw * (1.0 + OFF_PIN_GAIN * d['is_near_off'])
            d['hold_w'] = torch.where(d['is_hold_exact'] > 0.5, 1.0, 0.4 * d['is_press_hold'])
        else:
            d['cw'] = d['w']
        d['wh_min'] = torch.where(d['is_blk_s'], 14.0 - LOW_HAND_BLK_MM, 20.0 - LOW_HAND_MM) if (natural_hand and not preserve_source) else WRIST_H_MIN_MM
        if ARM_WEIGHT and not preserve_source:
            sink = _arm_sink(sch, s, times)
            d['sink'] = T(sink)
            d['sink_w'] = T(np.clip(sink / (3.0 if ATTACK_DYN_V4 else 4.0), 0.0, 1.0))
            d['wh_min'] = d['wh_min'] - (0.65 if ATTACK_DYN_V4 else ARM_FLOOR) * d['sink'][d['si']]   # the wrist may come nearer the striking pad while it sinks
        if OCT_WRIST_MM and natural_hand and not preserve_source:   # see OCT_WRIST_MM
            o = own[s]
            oct_f = (o[:, 0] >= 0) & (o[:, 4] >= 0) & (np.abs(o[:, 4] - o[:, 0]) == 12)   # exact octaves (>= 10 also hit wide pop chords: bigass/spirit within fell)
            oct_row = T(oct_f.astype(np.float32))[d['si']]
            d['wh_min'] = d['wh_min'] + OCT_WRIST_MM * oct_row
            d['wh_w'] = 1.0 + OCT_WRIST_W * oct_row   # the plain weight (1.0) lost to the other terms: wrist unmoved
        if hold_lock and natural_hand and not preserve_source and 'grip' in d:
            d['g_m'] = (d['grip'][1:-1] * d['grip'][2:] * d['grip'][:-2])[:, None]
        d['free_mcp'] = d['Fw'][:, 16:28:3]
        d['free_pip'] = d['Fw'][:, 17:28:3]
        d['free_th'] = d['Fw'][:, 13]
        d['free_abd'] = d['Fw'][:, 9:13]
        d['hand_idle'] = d['Fw'][:, 13:28:3].min(dim=1).values
        # V3 per-frame static tensors (precomputed outside CUDA graph).
        if INDEPENDENCE_V3 and not preserve_source:
            fm = d['free_mcp']
            act_pair = torch.maximum(1.0 - fm[:, :3], 1.0 - fm[:, 1:])
            base_pw = torch.tensor(PAIR_COUPLE_W_V3, dtype=torch.float32, device=dev)[None, :]
            d['pair_w'] = (base_pw * (1.0 - 0.35 * act_pair))[:, :, None]
        near_st = torch.zeros(nf, dtype=torch.float32, device=dev)
        if hold_lock and len(d['si']) > 0 and 'is_near_on' in d:
            on_idx = d['si'][d['is_near_on'] > 0.5]
            if len(on_idx) > 0:
                near_st[on_idx] = 1.0
        d['near_strike'] = near_st
        if STIFFNESS_V3 and not preserve_source:
            st_np = compute_stiffness_profile(own[s], d['wide_f'].cpu().numpy(), Xs[s][:, 0], fps)
            st_t = T(st_np)
            d['stiff'] = st_t
            # Never stiffen wrist/abduction on active strike frames or active finger DOFs so
            # dynamic stiffness never resists planting the fingertip on the exact strike spot.
            w_rel_s = 1.0 - near_st[:, None]
            st_w = st_t[:, None] * (0.20 + 0.80 * d['hand_idle'][:, None]) * w_rel_s
            st_abd = st_t[:, None] * d['Fw'][:, 8:13] * w_rel_s
            st_flx = st_t[:, None] * d['Fw'][:, 13:28]
            wsm_f = wsm[None, :].expand(nf, -1).clone()
            wsm_f[:, :3] = wsm_f[:, :3] * (0.94 + 0.30 * st_w)
            wsm_f[:, 3:8] = wsm_f[:, 3:8] * (0.90 + 0.48 * st_w)
            wsm_f[:, 8:13] = wsm_f[:, 8:13] * (0.92 + 0.40 * st_abd)
            wsm_f[:, 13:28] = wsm_f[:, 13:28] * (1.06 - 0.24 * st_flx)
            d['wsm_f'] = wsm_f
        elif CONTINUITY_V3 and not preserve_source:
            d['wsm_f'] = wsm[None, :].expand(nf, -1).clone()
        if CONTINUITY_V3 and not preserve_source:
            # Gate extra continuity boost and hinge guards per-DOF: full strength on free fingers and
            # airborne wrist motion, eased off on active contacts/strikes (additive over wsm_f, never compounding).
            w_rel_c = 1.0 - near_st[:, None]
            c_dof = d['Fw'].clone()
            c_dof[:, :8] = (0.10 + 0.90 * d['hand_idle'][:, None]) * w_rel_c
            c_dof[:, 8:] = c_dof[:, 8:] * w_rel_c
            d['w_cont_dof'] = c_dof
            wsm_j = d['wsm_f'].clone()
            wsm_j[:, :13] = wsm_j[:, :13] + (0.35 * c_dof[:, :13]) * wsm[None, :13]
            d['wsm_j'] = wsm_j
        d['rest_abd'] = T(REST_ABD_DEG[s])[None, :]
        if OCT_FAN:
            fan_row = d['fan_f'][:, None]
            d['rest_abd'] = d['rest_abd'] + fan_row * (T(FAN_ABD_DEG[s])[None, :] - d['rest_abd'])
        if VARY_V2 and natural_hand and not preserve_source:
            # Slow, tendon-coupled deterministic drift on idle finger posture (precomputed outside CUDA graph).
            from hand_expression import hand_seed, organic_wave
            all_ev_s = [e for f in range(1, 6) for e in sch.finger[s][f]]
            sd_s = hand_seed(all_ev_s, s)
            w_mcp = np.stack([organic_wave(times, sd_s + 3.1 * fi, freqs=(0.11, 0.19, 0.31)) for fi in range(4)], axis=1)
            w_pip = np.stack([organic_wave(times, sd_s + 5.7 * fi + 11.0, freqs=(0.09, 0.17, 0.27)) for fi in range(4)], axis=1)
            w_abd = np.stack([organic_wave(times, sd_s + 8.3 * fi + 23.0, freqs=(0.08, 0.15)) for fi in range(4)], axis=1)
            if INDEPENDENCE_V3:
                k_c = np.eye(4) + 0.55 * np.asarray(TOGETHER_K_V3, dtype=float)
            else:
                k_c = np.array([[1.0, 0.25, 0.0, 0.0], [0.25, 1.0, 0.38, 0.0], [0.0, 0.38, 1.0, 0.35], [0.0, 0.0, 0.35, 1.0]])
            k_c = k_c / k_c.sum(axis=1, keepdims=True)
            c_gate = (0.25 + 0.75 * d['hand_idle'][:, None]) if CONTACT_AWARE_V3 else 1.0
            d['rest_mcp'] = rest_mcp_t + T((w_mcp @ k_c.T) * 6.5) * c_gate
            d['rest_pip'] = rest_pip_t + T((w_pip @ k_c.T) * 8.0) * c_gate
            abd_gate = (1.0 - d['fan_f'][:, None]) if OCT_FAN else 1.0
            d['rest_abd'] = d['rest_abd'] + T(w_abd * 3.4) * abd_gate * c_gate
        else:
            d['rest_mcp'] = rest_mcp_t
            d['rest_pip'] = rest_pip_t
    hist = []

    def key_pen(d, pts, rad, skip, sl, marg):
        local = torch.einsum('nkqa,nkab->nkqb', pts[:, None] - d['o'][sl][:, :, None], d['R'][sl])
        pc, ph, pt = d['pc'][sl], d['ph'][sl], d['pt'][sl]
        sd = torch.minimum(_box_sd(local, pc[:, :, None, 0], ph[:, :, None, 0], pt[:, :, None, 0]),
                           _box_sd(local, pc[:, :, None, 1], ph[:, :, None, 1], pt[:, :, None, 1]))
        sd = sd.transpose(1, 2) - rad[None, :, None]                          # (n,Q,K)
        if marg.ndim == 2:
            marg = marg[:, :, None]
        return torch.relu(marg - sd * 1000).masked_fill(skip, 0)

    def build_key_active(d, pts, rad, skip, sl, marg, buf_mm=KEY_BUF_MM):
        """Broad-phase AABB + exact distance culling of (frame, point, key) pairs within buf_mm of margin."""
        if pts.shape[0] == 0 or d['K'] == 0:
            return None
        m_max = max(float(marg.max()), 2.0)
        pad = rad[None, :, None] + (buf_mm + m_max + 1.0) * 1e-3
        k_lo, k_hi = d['k_lo'][sl], d['k_hi'][sl]
        cand = (~skip) & (pts[:, :, None, 0] >= k_lo[:, None, :, 0] - pad) & (pts[:, :, None, 0] <= k_hi[:, None, :, 0] + pad)
        cand = cand & (pts[:, :, None, 2] >= k_lo[:, None, :, 2] - pad) & (pts[:, :, None, 2] <= k_hi[:, None, :, 2] + pad)
        cand = cand & (pts[:, :, None, 1] >= k_lo[:, None, :, 1] - pad) & (pts[:, :, None, 1] <= k_hi[:, None, :, 1] + pad)
        an, aq, ak = cand.nonzero(as_tuple=True)
        if an.numel() == 0:
            return None
        p = pts[an, aq]
        ao = d['o'][sl][an, ak]
        aR = d['R'][sl][an, ak]
        loc = torch.bmm((p - ao).unsqueeze(1), aR).squeeze(1)
        pc, ph, pt = d['pc'][sl][an, ak], d['ph'][sl][an, ak], d['pt'][sl][an, ak]
        arad = rad[aq]
        sd = torch.minimum(_box_sd(loc, pc[:, 0], ph[:, 0], pt[:, 0]),
                           _box_sd(loc, pc[:, 1], ph[:, 1], pt[:, 1])) - arad
        amarg = marg[an, aq, ak]
        keep = (amarg - sd * 1000.0) > -buf_mm
        if not keep.any():
            return None
        a_free_bk = None
        a_free_pt = None
        if (SOFT_BK_GRAZE_V5 or use_v6_losses) and (d['slot_black'] is not None) and ('free_pt' in d):
            a_free_bk = (d['slot_black'][sl][an, ak] & d['free_pt'][sl][an, aq])[keep]
        if use_v6_losses and ('free_pt' in d):
            a_free_pt = d['free_pt'][sl][an, aq][keep]
        return (
            an[keep], aq[keep], an[keep] * pts.shape[1] + aq[keep], ao[keep], aR[keep],
            pc[keep, 0], ph[keep, 0], pt[keep, 0],
            pc[keep, 1], ph[keep, 1], pt[keep, 1],
            arad[keep], amarg[keep], a_free_bk, a_free_pt,
        )

    def key_pen_active(pts, act):
        if act is None:
            return pts.sum() * 0.0
        an, aq, flat_idx, ao, aR, pc0, ph0, pt0, pc1, ph1, pt1, arad, amarg, a_free_bk, _a_free_pt = act
        p = pts.reshape(-1, 3)[flat_idx]
        loc = torch.bmm((p - ao).unsqueeze(1), aR).squeeze(1)
        sd = torch.minimum(_box_sd(loc, pc0, ph0, pt0), _box_sd(loc, pc1, ph1, pt1)) - arad
        if SOFT_BK_GRAZE_V5 and a_free_bk is not None:
            # Allow idle fingers to lightly drape/rest on the TOP crown of non-own black keys without
            # rigid hover-dodging, while keeping 100% strict protection on black-key side walls & solid depth.
            top_y = pc0[:, 1] + ph0[:, 1]
            on_top_bk = a_free_bk & ((loc[:, 1] - arad) >= (top_y - 0.0018))
            eff_marg = torch.where(on_top_bk, torch.full_like(amarg, 0.05), amarg)
            pen = torch.relu(eff_marg - sd * 1000.0)
            pen_w = torch.where(on_top_bk, torch.full_like(pen, 0.25), torch.ones_like(pen))
            solid_lim = torch.where(on_top_bk, torch.full_like(pen, 0.55), torch.full_like(pen, 0.45))
            solid = torch.relu(-sd * 1000.0 - solid_lim)
            return (pen_w * pen.pow(2) + 2.4 * solid.pow(2)).sum()
        pen = torch.relu(amarg - sd * 1000.0)
        if PRED_CLEAR_V5:
            # Separate gentle lateral skin grazing (<=0.45 mm) from true solid penetration (>0.45 mm)
            # while keeping exact unmodified key & finger collider geometry.
            solid = torch.relu(-sd * 1000.0 - 0.45)
            return (pen.pow(2) + 2.2 * solid.pow(2)).sum()
        return pen.pow(2).sum()

    def build_finger_active(pts, pairA, pairB, pairR, fmarg, buf_mm=FINGER_BUF_MM):
        if pts.shape[0] == 0 or pairA.numel() == 0:
            return None
        dist_mm = ((pts[:, pairA] - pts[:, pairB]).norm(dim=-1) - pairR) * 1000.0
        fn, fp = (dist_mm < fmarg + buf_mm).nonzero(as_tuple=True)
        if fn.numel() == 0:
            return None
        return fn, pairA[fp], pairB[fp], pairR[fp]

    def finger_pen_active(pts, act, fmarg):
        if act is None:
            return pts.sum() * 0.0
        fn, pA, pB, pR = act
        dist = (pts[fn, pA] - pts[fn, pB]).norm(dim=-1) - pR
        return torch.relu(fmarg - dist * 1000.0).square().sum()

    def _body_sd_all(pts, rad_v):
        bd = []
        for bc, bh in body:
            q = (pts - bc).abs() - bh
            bd.append(torch.clamp(q, min=0).pow(2).sum(-1).add(1e-12).sqrt() + torch.clamp(q.max(-1).values, max=0) - rad_v)
        return torch.stack(bd).min(0).values

    def build_body_active(sph, pw, mid_sph, r, body_marg, buf_mm=BODY_BUF_MM):
        if not body:
            empty = torch.empty(0, dtype=torch.long, device=dev)
            return empty, empty
        d_sph = _body_sd_all(sph, r) * 1000.0
        m_sph = d_sph.amin(dim=1) < (body_marg + buf_mm)
        if natural_hand:
            d_wr = _body_sd_all(pw, 0.022) * 1000.0
            bf = torch.nonzero(m_sph | (d_wr < (body_marg + buf_mm)), as_tuple=True)[0]
            if mid_sph.shape[0]:
                d_mid = _body_sd_all(mid_sph, r) * 1000.0
                bm = torch.nonzero(d_mid.amin(dim=1) < (body_marg + buf_mm), as_tuple=True)[0]
            else:
                bm = torch.empty(0, dtype=torch.long, device=dev)
        else:
            bf = torch.nonzero(m_sph, as_tuple=True)[0]
            bm = None
        return bf, bm

    def build_hands_active(geoL, geoR, rL, rR, hmarg, buf_mm=HAND_BUF_MM):
        if geoL.shape[0] == 0:
            return torch.empty(0, dtype=torch.long, device=dev)
        pad_m = (hmarg + buf_mm) * 1e-3
        l_lo = (geoL[..., 0] - rL).min(1).values
        l_hi = (geoL[..., 0] + rL).max(1).values
        r_lo = (geoR[..., 0] - rR).min(1).values
        r_hi = (geoR[..., 0] + rR).max(1).values
        c_idx = torch.nonzero(((l_hi + pad_m) >= r_lo) & ((r_hi + pad_m) >= l_lo), as_tuple=True)[0]
        if c_idx.numel() == 0:
            return c_idx
        dd = (torch.cdist(geoL[c_idx], geoR[c_idx]) - rL[None, :, None] - rR[None, None, :]) * 1000.0
        return c_idx[dd.amin(dim=(1, 2)) < (hmarg + buf_mm)]

    def losses(s, X, Zs, sph, tip_c, sub, mid, ext, act=None, log=False):
        d, hs = data[s], hss[s]
        L = {}
        pw, R2, palm_axis, pf, P2 = ext
        # contact: lowest pad point of each pressing finger, key-local
        tp = th[s].tip_subset(P2, R2, d['si'], d['sf'])                     # (M,V,3)
        loc = torch.einsum('mva,mab->mvb', tp - d['ok'][:, None], d['Rk'])  # R^T (p - o)
        y = loc[..., 1]
        wv = torch.softmax(-y / (TAU_MM * 1e-3), 1)
        c = (wv[..., None] * loc).sum(1)
        c = torch.stack([c[:, 0], y.min(1).values, c[:, 2]], 1)
        errs = []
        for lo_, hi_ in d['regs']:
            p = torch.minimum(torch.maximum(c, lo_), hi_)
            errs.append(((c - p) * 1000).pow(2).sum(1))
        e2 = torch.minimum(errs[0], errs[1])
        if hold_lock:
            e_mm = (e2 + 1e-9).sqrt()
            e2 = e2 + 2.0 * torch.relu(e_mm - 0.8).pow(2)
        L['contact'] = (d['cw'] * e2).sum() / nf
        if anatomical and not hold_lock and len(tp):
            point = loc[d['row_si'], d['anchorVertex']]
            tangent = (point - d['anchorPoint'])[:, ::2] * 1000
            # Vertical contact uses the lowest point of the rolling pad. Pin only the
            # tangential coordinates and bound the gradient for unreachable source anchors.
            drift = torch.nn.functional.huber_loss(tangent, torch.zeros_like(tangent), delta=5., reduction='none')
            L['fixed_pad'] = (d['anchorWeight'] * drift.sum(-1)).sum() / nf
        if hold_lock and len(tp):
            row = d['row_si']
            pt = loc[row, d['v_dyn']]
            if natural_hand and d['n_ev'] > 0:
                ev_idx = d['ev_idx']
                hm = d['is_hold_exact'][:, None]
                pt_xz = pt[:, ::2]
                sum_xz = torch.zeros((d['n_ev'], 2), dtype=pt.dtype, device=dev)
                sum_xz.index_add_(0, ev_idx, pt_xz * hm)
                has_h = d['ev_hold_cnt'] > 0.5
                mean_xz = torch.where(
                    has_h[:, None],
                    sum_xz / d['ev_hold_cnt'].clamp(min=1.0)[:, None],
                    pt[d['ev_first']][:, ::2].detach(),
                )
                ref_xz = torch.where(hm > 0.5, mean_xz[ev_idx], mean_xz[ev_idx].detach())
                drift_xz = (pt_xz - ref_xz) * 1000.0
                drift_mm = (drift_xz.pow(2).sum(-1) + 1e-6).sqrt()
                hp_loss = (d['hold_w'] * (2.5 * drift_xz.pow(2).sum(-1) + 6.0 * torch.relu(drift_mm - 0.35).pow(2))).sum() / nf
                if ANCHOR_SLIP_V411 or PLAY_V5:
                    # Direct tangential (X, Z) drift from first-hold landing anchor on exact hold frames.
                    # Forward value uses exact pt[i_first], while backward gradient into i_first is damped
                    # by inv_m = 1 / max(1, N - 1)^2 via straight-through detach:
                    #   - N = 2 holds get inv_m = 1.0 (exact symmetric pair, fixing 2-frame slip);
                    #   - Medium/long holds (N >= 6) smoothly approach detached landing anchor (inv_m -> 0),
                    #     preventing downstream hold frames from pulling i_first off the key (gap safety).
                    # Strictly key-plane (X, Z) excess > 0.55 mm preserves pad rolling (Y/pitch), phrasing, & release.
                    f0_raw = pt[d['i_first']][:, ::2]
                    inv_m = (1.0 / (d['ev_hold_cnt'][ev_idx] - 1.0).clamp(min=1.0).square())[:, None]
                    first_xz = f0_raw.detach() + inv_m * (f0_raw - f0_raw.detach())
                    anc_xz = (pt_xz - first_xz) * 1000.0
                    anc_mm = (anc_xz.pow(2).sum(-1) + 1e-6).sqrt()
                    ev_scale = (2.4 / d['ev_hold_cnt'][ev_idx].clamp(min=1.0).sqrt()).clamp(min=0.55, max=2.0)
                    hp_loss = hp_loss + (
                        d['is_hold_exact'] * ev_scale * (
                            1.8 * torch.relu(anc_mm - 0.55).pow(2) + 7.5 * torch.relu(anc_mm - 1.10).pow(2)
                        )
                    ).sum() / nf
                L['hold_pin'] = hp_loss
            else:
                drift_xz = (pt - pt[d['i_first']])[:, ::2] * 1000
                drift_mm = (drift_xz.pow(2).sum(-1) + 1e-6).sqrt()
                L['hold_pin'] = (d['hold_w'] * (drift_xz.pow(2).sum(-1) + 2.0 * torch.relu(drift_mm - 0.8).pow(2))).sum() / nf
            step_xz = (pt[1:] - pt[:-1])[:, ::2] * 1000
            L['hold_step'] = (d['same_hold'] * step_xz.pow(2).sum(-1)).sum() / nf
            L['own_key_pad'] = torch.relu((d['surf_y'] - c[:, 1]) * 1000 - OWN_KEY_ALLOW_MM).pow(2).sum() / nf
            if preserve_source:
                pt_src = loc[row, d['anchorVertexSrc']]
                L['good_support'] = (d['good_mask'] * ((pt_src - d['anchorPoint3d']) * 1000).pow(2).sum(-1)).sum() / nf
        elif hold_lock:
            z0 = c.sum() * 0.0
            L['hold_pin'] = L['hold_step'] = L['own_key_pad'] = z0
            if preserve_source:
                L['good_support'] = z0

        # style (ruler): wrist high enough above the striking pad, pad not too steep, no high lift before a strike
        tipy = tp[..., 1].min(1).values
        h = (pw[d['si'], 1] - tipy) * 1000
        L['wristh'] = (d['nt'] * d.get('wh_w', 1.0) * torch.relu(d['wh_min'] - h).pow(2)).sum() / nf
        if anatomical:
            steep_all = distal_curl_deg(R2[:, 1:, :, 1], palm_axis)
        else:
            dvec_all = torch.einsum('nfab,fb->nfa', R2[:, 1:5], th[s].tip_dir[1:5])
            steep_all = torch.rad2deg(torch.asin(torch.clamp(-dvec_all[..., 1] / dvec_all.norm(dim=-1).add(1e-9), -0.999, 0.999)))
        steep_lim = 68.0 if (natural_hand and not preserve_source) else STEEP_MAX_DEG
        steep_pen = torch.relu(steep_all - steep_lim).pow(2)
        if hold_lock and preserve_source:
            steep_pen = steep_pen * (0.25 + 0.75 * d['focus_w'][:, None])
        if anatomical:
            if hold_lock:
                hook_lim = 76.0 if (natural_hand and not preserve_source) else 78.0
                hook_w = 24.0 if (natural_hand and not preserve_source) else 18.0
                steep_pen = steep_pen + hook_w * torch.relu(steep_all - hook_lim).square()
                if natural_hand and not preserve_source:
                    steep_pen = steep_pen + 90.0 * torch.relu(steep_all - 86.0).square()
            else:
                steep_pen = steep_pen + 3.0 * torch.relu(steep_all - 82.).square()
        L['steep'] = steep_pen.sum() / nf
        play_lift_pen = c.sum() * 0.0
        rebound_pen = c.sum() * 0.0
        has_pre = len(d['pi']) > 0
        if has_pre and (W['lift'] != 0.0 or log or 'pl_w' in d):
            tq = th[s].tip_subset(P2, R2, d['pi'], d['pf_'])
            yq = torch.einsum('mva,ma->mv', tq - d['op'][:, None], d['Rp'][:, :, 1]).min(1).values
            h_pre_mm = (yq - d['top_p']) * 1000.0
            cross_over_w = None
            if ANTI_SCISSOR_V5 and PRED_CLEAR_V5 and 'v5_bk_top' in d and not preserve_source:
                # When a preparing finger is laterally offset inside the black-key zone, let it step cleanly
                # OVER the black-key crown instead of forcing it low and making it U-turn around the front nose!
                ptip_l = tip_c[d['pi'], d['pf_']]
                lat_off_mm = (ptip_l[:, 0] - d['op'][:, 0]).abs() * 1000.0
                in_bk_z = ((d['v5_bk_front'] + 0.014 - ptip_l[:, 2]) / 0.014).clamp(0.0, 1.0)
                is_f25 = (d['pf_'] >= 1).float()
                cross_over_w = (is_f25 * in_bk_z * ((lat_off_mm - 7.5) / 8.0).clamp(0.0, 1.0)).detach()
            if W['lift'] != 0.0 or log:
                lift_cap = d['lift_cap'] if articulate else LIFT_CAP_MM
                if cross_over_w is not None:
                    lift_cap = torch.maximum(lift_cap if isinstance(lift_cap, torch.Tensor) else torch.full_like(h_pre_mm, lift_cap), 12.0 + 11.0 * cross_over_w)
                L['lift'] = torch.relu(h_pre_mm - lift_cap).pow(2).sum() / nf
            else:
                L['lift'] = c.sum() * 0.0
            if 'pl_w' in d:
                pl_gain = 2.4 if (ANTICIPATION_V4 and not preserve_source) else 0.35
                pl_tgt_eff = d['pl_tgt']
                if cross_over_w is not None:
                    pl_tgt_eff = torch.maximum(pl_tgt_eff, 18.0 * cross_over_w)
                play_lift_pen = pl_gain * (d['pl_w'] * (h_pre_mm - pl_tgt_eff).pow(2)).sum()
        else:
            L['lift'] = c.sum() * 0.0
        if 'rb_w' in d:
            trb = th[s].tip_subset(P2, R2, d['rb_i'], d['rb_f'])
            yrb = torch.einsum('mva,ma->mv', trb - d['rb_o'][:, None], d['rb_R'][:, :, 1]).min(1).values
            h_rb_mm = (yrb - d['rb_top']) * 1000.0
            rebound_pen = 2.0 * (d['rb_w'] * (h_rb_mm - d['rb_tgt']).pow(2)).sum()
        if articulate:
            if len(d['rs_i']):
                rs_tips = th[s].tip_subset(P2, R2, d['rs_i'], d['rs_f'])
                rs_y = torch.einsum('mva,ma->mv', rs_tips - d['rs_o'][:, None], d['rs_R'][:, :, 1]).min(1).values
                L['restrike_lift'] = torch.relu(d['rs_tgt'] - (rs_y - d['rs_top']) * 1000).pow(2).sum() / nf
            else:
                L['restrike_lift'] = c.sum() * 0.0
        dc = (c[1:] - c[:-1])[:, ::2] * 1000
        dc0 = (c - c[d['i0']].detach())[:, ::2] * 1000
        L['slip'] = (d['same'] * d['w'][1:] * dc.pow(2).sum(1)).sum() / nf + (0.25 * d['hold'] * dc0.pow(2).sum(1)).sum() / nf
        # keys: spheres and tip sub-clouds vs near keys, at the frames and half-way between them (a fast hand can pass a
        # key corner between two clear frames; the metrics sample at 120 Hz)
        if act is not None:
            k_sum = sph.sum() * 0.0
            if act['kf'] is not None:
                pts = torch.cat([sph, sub.reshape(nf, -1, 3)], 1)
                k_sum = k_sum + key_pen_active(pts, act['kf'])
            if act['km'] is not None:
                pm = torch.cat([mid[0], mid[2].reshape(mid[0].shape[0], -1, 3)], 1)
                k_sum = k_sum + key_pen_active(pm, act['km'])
            L['keys'] = k_sum / nf
        else:
            pts = torch.cat([sph, sub.reshape(nf, -1, 3)], 1)                 # (nf,Q,3)
            pm = torch.cat([mid[0], mid[2].reshape(nf - 1, -1, 3)], 1)
            pen = key_pen(d, pts, d['rad_all'], d['skip_f'], slice(None), d['marg_f'])
            pen_m = key_pen(d, pm, d['rad_all'], d['skip_m'], slice(0, nf - 1), d['marg_m'])
            L['keys'] = (pen.pow(2).sum() + pen_m.pow(2).sum()) / nf
        body_marg = 2.5 if natural_hand else KEY_MARGIN_MM
        if not body:
            L['body'] = sph.sum() * 0.0
        elif act is not None:
            bf, bm = act['body']
            if natural_hand:
                if bf.numel() > 0:
                    bd_pen = torch.relu(body_marg - _body_sd_all(sph[bf], th[s].r) * 1000)
                    bd_wr_pen = torch.relu(body_marg - _body_sd_all(pw[bf], 0.022) * 1000)
                    b_ov = torch.maximum(bd_pen.amax(dim=1), bd_wr_pen)
                    n_bov = (b_ov.detach() > 0).float().sum().clamp(min=4.0)
                    loss_b = (0.5 * bd_pen.pow(2).sum() + 2.0 * bd_wr_pen.pow(2).sum()) / nf \
                        + 1.5 * torch.nn.functional.huber_loss(b_ov, torch.zeros_like(b_ov), delta=5.0, reduction='sum') / n_bov
                else:
                    loss_b = sph.sum() * 0.0
                if bm is not None and bm.numel() > 0:
                    bd_m_pen = torch.relu(body_marg - _body_sd_all(mid[0][bm], th[s].r) * 1000)
                    loss_b = loss_b + 0.5 * bd_m_pen.pow(2).sum() / nf
                L['body'] = loss_b
            else:
                L['body'] = torch.relu(body_marg - _body_sd_all(sph[bf], th[s].r) * 1000).pow(2).sum() / nf if bf.numel() > 0 else sph.sum() * 0.0
        else:
            bd_all = _body_sd_all(sph, th[s].r)
            if natural_hand:
                bd_pen = torch.relu(body_marg - bd_all * 1000)
                bd_m_pen = torch.relu(body_marg - _body_sd_all(mid[0], th[s].r) * 1000)
                bd_wr_pen = torch.relu(body_marg - _body_sd_all(pw, 0.022) * 1000)
                b_ov = torch.maximum(bd_pen.amax(dim=1), bd_wr_pen)
                n_bov = (b_ov.detach() > 0).float().sum().clamp(min=4.0)
                L['body'] = (
                    0.5 * bd_pen.pow(2).sum()
                    + 0.5 * bd_m_pen.pow(2).sum()
                    + 2.0 * bd_wr_pen.pow(2).sum()
                ) / nf + 1.5 * torch.nn.functional.huber_loss(b_ov, torch.zeros_like(b_ov), delta=5.0, reduction='sum') / n_bov
            else:
                L['body'] = torch.relu(body_marg - bd_all * 1000).pow(2).sum() / nf
        if anatomical or hold_lock:
            fmarg = FINGER_MARGIN_LOCK_MM if hold_lock else FINGER_MARGIN_MM
            if act is not None:
                fp = 0.5 * finger_pen_active(sph, act['ff'], fmarg) + 0.5 * finger_pen_active(mid[0], act['fm'], fmarg)
            else:
                fp = 0.
                for points, weight in ((sph, .5), (mid[0], .5)):
                    distance = (points[:, d['pairA']] - points[:, d['pairB']]).norm(dim=-1) - d['pairR']
                    fp = fp + weight * torch.relu(fmarg - distance * 1000).square().sum()
        else:
            fp = 0.
            for A, B in hs.ff_idx:
                dd = (sph[:, A, None] - sph[:, None, B]).norm(dim=-1) - th[s].r[A][:, None] - th[s].r[B][None]
                fp = fp + torch.relu(FINGER_MARGIN_MM - dd * 1000).pow(2).sum()
        L['fingers'] = fp / nf
        z5 = Zs[:, 13:28].view(nf, 5, 3)
        df = z5[:, 2:5, :2] - z5[:, 1:4, :2]
        if INDEPENDENCE_V3 and not preserve_source:
            pair_w = d['pair_w']
            cp = (
                torch.relu(df.abs() - couple_lim_t).pow(2).sum()
                + (pair_w[:, :, 0] * (0.065 * df[:, :, 0].pow(2) + 0.035 * df[:, :, 1].pow(2))).sum()
            )
        elif PLAY_V2 and not preserve_source:
            cp = torch.relu(df.abs() - couple_lim_t).pow(2).sum() + 0.065 * df[:, :, 0].pow(2).sum() + 0.035 * df[:, :, 1].pow(2).sum()
        else:
            cp = torch.relu(df.abs() - couple_lim_t).pow(2).sum() + 0.02 * df.pow(2).sum()
        sgn_s = -1.0 if s == 'L' else 1.0
        d_abd = sgn_s * (Zs[:, 10:13] - Zs[:, 9:12])
        wide_f = d['wide_f']
        d_abd_cap = 9.0 + 4.0 * wide_f[:, None]
        pull = 0.1
        if OCT_FAN:
            d_abd_cap = d_abd_cap + 6.0 * d['fan_f'][:, None]
            pull = 0.1 * (1.0 - 0.85 * d['fan_f'][:, None])
        cp = cp + 3.0 * torch.relu(-1.0 - d_abd).pow(2).sum() + 1.0 * torch.relu(d_abd - d_abd_cap).pow(2).sum() \
            + (pull * d_abd.pow(2)).sum() + 0.2 * Zs[:, 10].pow(2).sum()
        pip_curl = Zs[:, 17:28:3]
        pip_cap = 42.0 if (natural_hand and not preserve_source) else 35.0
        cp = cp + 0.6 * torch.relu(pip_curl - pip_cap).pow(2).sum()
        if anatomical:
            # Only idle fingers follow this relaxed arch. The contact and preparation
            # masks let a playing finger move independently of its neighbours.
            free = d['free_pip']
            if ARTIC_MEMORY_V5 and 'v5_mem_pip' in d and not preserve_source:
                # Respect contextual shape memory directly on short reuses (mem_w > 0.9) without letting
                # stretched neighboring fingers drag a poised finger straighter mid-gap!
                rp_src = d['v5_mem_pip']
                nb_w = torch.clamp(1.0 - (d['v5_mem_w'] - 0.85) * 4.0, 0.15, 1.0)
                rest = torch.stack([
                    rp_src[:, 0],
                    (1.0 - 0.18 * nb_w[:, 1]) * rp_src[:, 1] + 0.18 * nb_w[:, 1] * pip_curl[:, 2],
                    (1.0 - 0.32 * nb_w[:, 2]) * rp_src[:, 2] + 0.20 * nb_w[:, 2] * pip_curl[:, 1] + 0.12 * nb_w[:, 2] * pip_curl[:, 3],
                    (1.0 - 0.18 * nb_w[:, 3]) * rp_src[:, 3] + 0.18 * nb_w[:, 3] * pip_curl[:, 2],
                ], dim=1)
            elif FLAT_PIP > 0:
                rp_src = d['rest_pip']
                rp0 = rp_src[:, 0].expand(nf)
                rest = torch.stack([rp0, .8 * rp_src[:, 1] + .2 * pip_curl[:, 2],
                                    .6 * rp_src[:, 2] + .25 * pip_curl[:, 1] + .15 * pip_curl[:, 3],
                                    .8 * rp_src[:, 3] + .2 * pip_curl[:, 2]], dim=1)
            else:
                rest = torch.stack([c19, .8*19.+.2*pip_curl[:,2],
                                    .6*20.+.25*pip_curl[:,1]+.15*pip_curl[:,3],
                                    .8*22.+.2*pip_curl[:,2]], dim=1)
            cp = cp + .8*(free*(pip_curl-rest).square()).sum()
            # Ease the unoccupied pad laterally above its next key before touch.
            if has_pre:
                aim_err = ((tip_c[d['pi'], d['pf_'], 0] - d['op'][:, 0]) * 1000).square()
                if PRED_CLEAR_V5 and 'v5_bk_top' in d:
                    # Slot-aware lateral aim: don't drag a low finger sideways through black-key walls;
                    # wait smoothly until tip clears black-key crown before pulling laterally!
                    ptip = tip_c[d['pi'], d['pf_']]
                    behind_bk = ((d['v5_bk_front'] + 0.008 - ptip[:, 2]) / 0.010).clamp(0.0, 1.0)
                    above_bk = ((ptip[:, 1] - (d['v5_bk_top'] + 0.002)) / 0.008).clamp(0.0, 1.0)
                    aim_floor = 0.35 if ANTI_SCISSOR_V5 else 0.0
                    aim_gate = (1.0 - behind_bk * (1.0 - above_bk)).clamp(min=aim_floor).detach()
                    aim_err = aim_err * aim_gate
                aim = d['prepWeight'] * aim_err
                if hold_lock and preserve_source:
                    aim = aim * (0.25 + 0.75 * d['focus_w'][d['pi']])
                L['ready'] = (aim.sum() * (2.6 if (ANTICIPATION_V4 and not preserve_source) else 1.0)) / nf
        L['couple'] = cp / nf * couple_exp_gain   # 'rest': tendon coupling followed firmly
        acc = Zs[2:] - 2 * Zs[1:-1] + Zs[:-2]
        wsm_acc = d['wsm_f'][1:-1] if ((STIFFNESS_V3 or CONTINUITY_V3) and not preserve_source) else wsm
        L['acc'] = (acc.pow(2) * wsm_acc).sum() / nf
        if hold_lock and natural_hand and not preserve_source and 'g_m' in d:
            L['grip_calm'] = (d['g_m'] * grip_w_t * acc[:, :8].pow(2)).sum() / nf
        jerk = Zs[3:] - 3 * Zs[2:-1] + 3 * Zs[1:-2] - Zs[:-3]
        wsm_jrk = d['wsm_j'][1:-2] if (CONTINUITY_V3 and not preserve_source) else wsm_acc[:len(jerk)] if wsm_acc.ndim == 2 else wsm
        L['jerk'] = (jerk.pow(2) * wsm_jrk).sum() / nf
        L['vel'] = (Zs[1:] - Zs[:-1]).pow(2).sum() / nf
        free_cap = (2.0 if preserve_source else 2.8) if natural_hand else FREE_CAP_DEG
        L['fspeed'] = (torch.relu((Zs[1:] - Zs[:-1]).abs() - free_cap).pow(2) * d['Fw'][1:]).sum() / nf
        wsp = (Zs[1:, :3] - Zs[:-1, :3]).pow(2).sum(1).add(1e-9).sqrt()      # wrist speed, mm/frame
        w_cap = 6.5 if calm_arm else WRIST_CAP_MM
        L['wspeed'] = torch.relu(wsp - w_cap).pow(2).sum() / nf
        if calm_arm:
            arm_vel = Zs[1:, 3:8] - Zs[:-1, 3:8]
            wy_vel = Zs[1:, 1] - Zs[:-1, 1]
            av_w = 4.0 if preserve_source else 2.2
            if preserve_source:
                vel_cost = (
                    av_w * arm_vel.pow(2).sum()
                    + 25.0 * torch.relu(arm_vel.abs() - 0.80).pow(2).sum()
                    + 1.5 * wy_vel.pow(2).sum()
                    + 4.0 * torch.relu(wy_vel.abs() - 3.5).pow(2).sum()
                )
            elif PLAY_V4:
                yp_vel = arm_vel[:, :2]
                roll_vel = arm_vel[:, 2]
                wf_vel = arm_vel[:, 3]
                wd_vel = arm_vel[:, 4]
                vel_cost = (
                    2.0 * (yp_vel.pow(2).sum() + wd_vel.pow(2).sum())
                    + 22.0 * (torch.relu(yp_vel.abs() - 0.90).pow(2).sum() + torch.relu(wd_vel.abs() - 0.90).pow(2).sum())
                    + (0.32 if WEIGHT_XFER_V4 else 1.20) * roll_vel.pow(2).sum()
                    + (12.0 if WEIGHT_XFER_V4 else 20.0) * torch.relu(roll_vel.abs() - (2.80 if WEIGHT_XFER_V4 else 1.40)).pow(2).sum()
                    + (0.22 if PHRASING_V4 else 0.75) * wf_vel.pow(2).sum()
                    + (6.0 if PHRASING_V4 else 8.0) * torch.relu(wf_vel.abs() - (3.8 if PHRASING_V4 else 2.2)).pow(2).sum()
                    + (0.18 if PHRASING_V4 else 0.45) * wy_vel.pow(2).sum()
                    + (3.0 if PHRASING_V4 else 4.0) * torch.relu(wy_vel.abs() - (7.8 if PHRASING_V4 else 5.2)).pow(2).sum()
                )
            elif PLAY_V2:
                yp_vel = arm_vel[:, :2]
                roll_vel = arm_vel[:, 2]
                wf_vel = arm_vel[:, 3]
                wd_vel = arm_vel[:, 4]
                vel_cost = (
                    2.2 * (yp_vel.pow(2).sum() + wd_vel.pow(2).sum())
                    + 25.0 * (torch.relu(yp_vel.abs() - 0.80).pow(2).sum() + torch.relu(wd_vel.abs() - 0.80).pow(2).sum())
                    + 1.20 * roll_vel.pow(2).sum()
                    + 20.0 * torch.relu(roll_vel.abs() - 1.40).pow(2).sum()
                    + 0.75 * wf_vel.pow(2).sum()
                    + 8.0 * torch.relu(wf_vel.abs() - 2.2).pow(2).sum()
                    + 0.45 * wy_vel.pow(2).sum()
                    + 4.0 * torch.relu(wy_vel.abs() - 5.2).pow(2).sum()
                )
            else:
                arm_a_vel = arm_vel[:, :3]
                wf_vel = arm_vel[:, 3]
                wd_vel = arm_vel[:, 4]
                vel_cost = (
                    2.2 * (arm_a_vel.pow(2).sum() + wd_vel.pow(2).sum())
                    + 25.0 * (torch.relu(arm_a_vel.abs() - 0.80).pow(2).sum() + torch.relu(wd_vel.abs() - 0.80).pow(2).sum())
                    + 1.1 * wf_vel.pow(2).sum()
                    + 10.0 * torch.relu(wf_vel.abs() - 1.8).pow(2).sum()
                    + 0.50 * wy_vel.pow(2).sum()
                    + 4.0 * torch.relu(wy_vel.abs() - 5.0).pow(2).sum()
                )
            pitch_neutral = ARM_PITCH_DEG
            roll_deg = 12.5 if preserve_source else 9.5
            roll_neutral = roll_deg if s == 'L' else -roll_deg
            if not preserve_source:
                if PHRASE_PLAN_V5 and 'v5_wxyz' in d:
                    # V5 Phase 2 replaces legacy wy_track (Z0 - sink) & wf_track & roll_track with its unified
                    # phrase manifold below so arm_sink never double-stacks or fights the DP wrist plan!
                    wy_track = Zs.sum() * 0.0
                    wf_track = Zs.sum() * 0.0
                else:
                    hi_w = d['hand_idle']
                    easy_f = (1.0 - (0.90 if SPAN_SAFE_V41 else 0.65) * d['wide_f']) if PLAY_V2 else 1.0
                    wy_base = (2.40 * easy_f + 0.80 * hi_w) if PHRASING_V4 else ((0.48 * easy_f + 0.24 * hi_w) if PLAY_V2 else (0.14 + 0.24 * hi_w))
                    wy_track = (wy_base * (Zs[:, 1] - Z0[s][:, 1]).pow(2)).sum()
                    if 'sink' in d:   # arm weight: around each strike the wrist is drawn down by the planned sink, firmly
                        arm_pull_eff = 2.4 if ATTACK_DYN_V4 else ARM_PULL
                        wy_tgt = (Z0[s][:, 1] - d['sink']).clamp(min=14.0) if ATTACK_DYN_V4 else (Z0[s][:, 1] - d['sink'])
                        if 'arch_lift' in d:
                            wy_tgt = wy_tgt + d['arch_lift'] * easy_f
                        wy_track = ((wy_base + arm_pull_eff * d['sink_w']) * (Zs[:, 1] - wy_tgt).pow(2)).sum()
                    if holdy_exp_gain != 1.0:   # experiment: hold the planned wrist height (hop arcs)
                        wy_track = wy_track * holdy_exp_gain
                    if PHRASING_V4:
                        wf_track = ((2.40 * easy_f + 0.80 * hi_w) * (Zs[:, 6] - Z0[s][:, 6]).pow(2)).sum()
                    elif PLAY_V2:
                        wf_track = ((0.55 * easy_f + 0.25 * hi_w) * (Zs[:, 6] - Z0[s][:, 6]).pow(2)).sum()
                    else:
                        wf_track = ((0.22 * hi_w) * (Zs[:, 6] - Z0[s][:, 6]).pow(2)).sum()
            else:
                wy_track = 0.25 * (Zs[:, 1] - Z0[s][:, 1]).pow(2).sum()
                wf_track = Zs.sum() * 0.0
            wf_flat_w = 0.25 if preserve_source else (0.004 if PHRASING_V4 else (0.02 if PLAY_V2 else 0.05))
            roll_flat_w = 0.10 if (preserve_source or not PLAY_V2) else (0.006 if WEIGHT_XFER_V4 else 0.03)
            roll_track = (
                Zs.sum() * 0.0
                if (PHRASE_PLAN_V5 and 'v5_wxyz' in d and not preserve_source)
                else ((0.45 + 3.15 * (1.0 - 0.88 * d['wide_f'])) * (Zs[:, 5] - Z0[s][:, 5]).pow(2)).sum()
                if (WEIGHT_XFER_V4 and SPAN_SAFE_V41 and not preserve_source)
                else ((1.20 + 2.40 * (1.0 - 0.55 * d['wide_f'])) * (Zs[:, 5] - Z0[s][:, 5]).pow(2)).sum()
                if (WEIGHT_XFER_V4 and not preserve_source)
                else ((0.55 + 1.15 * (1.0 - 0.65 * d['wide_f'])) * (Zs[:, 5] - Z0[s][:, 5]).pow(2)).sum()
                if (PLAY_V2 and not preserve_source)
                else (1.0 if preserve_source else 0.6) * (Zs[:, 5] - Z0[s][:, 5]).pow(2).sum()
            )
            posture_cost = (
                (1.0 if preserve_source else 0.6) * (Zs[:, 3] - Z0[s][:, 3]).pow(2).sum()
                + (1.2 if preserve_source else 0.30) * (Zs[:, 4] - Z0[s][:, 4]).pow(2).sum()
                + roll_track
                + wy_track
                + wf_track
                + 0.65 * (Zs[:, 4] - pitch_neutral).pow(2).sum()
                + 0.90 * torch.relu(Zs[:, 4] - (pitch_neutral + 3.0)).pow(2).sum()
                + wf_flat_w * (Zs[:, 6] - WRIST_FLEX_DEG).pow(2).sum()
                + roll_flat_w * (Zs[:, 5] - roll_neutral).pow(2).sum()
            )
            if natural_hand:
                sh_x = -0.223 if s == 'L' else 0.153
                fa_vec = pw - pf
                fa_tilt_deg = torch.rad2deg(torch.atan2(fa_vec[:, 0], (-fa_vec[:, 2]).clamp_min(1e-3)))
                tgt_fa_tilt = 0.58 * torch.rad2deg(torch.atan2(pw[:, 0] - sh_x, c0406))
                fa_err = (fa_tilt_deg - tgt_fa_tilt).abs()
                wf_cap = 9.0 if preserve_source else (26.0 if PHRASING_V4 else (18.5 if PLAY_V2 else 15.0))
                wd_cap = 13.0 if preserve_source else 12.0
                posture_cost = posture_cost + (
                    0.08 * (fa_tilt_deg - tgt_fa_tilt).pow(2).sum()
                    + 0.35 * torch.relu(fa_err - 4.0).pow(2).sum()
                    + 0.25 * torch.relu((Zs[:, 6] - WRIST_FLEX_DEG).abs() - wf_cap).pow(2).sum()
                    + 0.30 * torch.relu(Zs[:, 7].abs() - wd_cap).pow(2).sum()
                    + 0.03 * Zs[:, 7].pow(2).sum()
                )
            idle_calm = Zs.sum() * 0.0
            if natural_hand and not preserve_source:
                hand_idle_h = d['hand_idle']
                idle_acc_m = (hand_idle_h[1:-1] * hand_idle_h[:-2] * hand_idle_h[2:])[:, None]
                idle_calm = 4.0 * (idle_acc_m * acc[:, :8].pow(2)).sum() + 1.5 * (d['Fw'][1:-1, 8:] * acc[:, 8:].pow(2)).sum()
            if 'anchor_w' in d:
                w = d['anchor_w'] * (1-d['wide_f'])
                posture_cost = posture_cost + (.95*w*(Zs[:,0]-d['anchor_x']).square()).sum()
                vel_cost = vel_cost + 13*(w[1:]*w[:-1]*torch.diff(Zs[:,0]).square()).sum()
            if PHRASE_PLAN_V5 and 'v5_wxyz' in d and not preserve_source:
                # Phase 2 Phrase-Level Hand Planning manifold: carry DP-planned wrist X/Y/Z, roll, flex & dev
                # directly into Stage 1C. Relax lateral/depth pull smoothly while any finger holds a key
                # so V5 never tugs a pinned pad off its key (preserving low holdSlip while keeping vertical phrasing alive!).
                easy_v5 = 1.0 - 0.85 * d['wide_f']
                hold_rel = 1.0 - 0.75 * (1.0 - d['hand_idle'])
                st_v5 = d['v5_wstiff']
                wxyz_t = d['v5_wxyz']
                wx_w = 1.55 * st_v5[:, 0] * easy_v5 * hold_rel
                wy_w = 2.65 * st_v5[:, 1] * easy_v5 * (1.0 - 0.50 * d['near_strike'])
                wz_w = 1.85 * st_v5[:, 2] * easy_v5 * hold_rel
                posture_cost = posture_cost + (
                    (wx_w * (Zs[:, 0] - wxyz_t[:, 0]).square()).sum()
                    + (wy_w * (Zs[:, 1] - wxyz_t[:, 1]).square()).sum()
                    + (wz_w * (Zs[:, 2] - wxyz_t[:, 2]).square()).sum()
                    + (1.80 * easy_v5 * (Zs[:, 5] - d['v5_roll']).square()).sum()
                    + (1.90 * easy_v5 * (Zs[:, 6] - d['v5_wflex']).square()).sum()
                    + (1.10 * easy_v5 * (Zs[:, 7] - d['v5_wdev']).square()).sum()
                )
                # Suppress twitchy lateral chasing inside high-confidence compact zones & fore-aft Z pumping
                comp_w = torch.relu(st_v5[:, 0] - 0.90) * easy_v5 * (0.45 + 0.55 * hold_rel)
                vel_cost = vel_cost + (
                    16.0 * (comp_w[1:] * comp_w[:-1] * torch.diff(Zs[:, 0]).square()).sum()
                    + 2.4 * (easy_v5[1:] * easy_v5[:-1] * hold_rel[1:] * torch.diff(Zs[:, 2]).square()).sum()
                )
            L['arm_calm'] = (vel_cost + posture_cost + idle_calm) / nf
        if natural_hand:
            non_cross = d['non_cross']
            dx_12_mm = sgn_s * (tip_c[:, 1, 0] - tip_c[:, 0, 0]) * 1000.0
            thumb_tuck = (non_cross * torch.relu(12.0 - dx_12_mm).pow(2)).sum()
            thumb_curl = 2.0 * (non_cross * torch.relu(Zs[:, 13] - 16.0).pow(2)).sum()
            mcp_25 = Zs[:, 16:28:3]
            pip_25 = Zs[:, 17:28:3]
            free_mcp = d['free_mcp']
            free_pip = d['free_pip']
            knuckle_hyper = 14.0 * torch.relu(1.0 - mcp_25).pow(2).sum()
            if not preserve_source:
                knuckle_hyper = knuckle_hyper + 2.5 * torch.relu(mcp_25 - 42.0).pow(2).sum()
            else:
                knuckle_hyper = knuckle_hyper + 1.5 * torch.relu(mcp_25 - 48.0).pow(2).sum()
            straight_poker = (1.5 if preserve_source else 2.5) * torch.relu((8.0 if preserve_source else 12.0 - max(0.0, FLAT_PIP - 6.0)) - pip_25).pow(2).sum()
            if 'arch' in d:
                a = d['arch'] * (1 - .92*d['wide_f'][:, None])
                straight_poker = straight_poker + (2.6*a*torch.relu(15.0 + 18.0*a - pip_25).square()).sum()
            abd_inner_cap = 10.0 + 3.5 * d['wide_f'][:, None]
            abd_pinky_cap = 14.0 + 6.0 * d['wide_f']
            scissor_guard = (
                2.5 * torch.relu(Zs[:, 9:12].abs() - abd_inner_cap).pow(2).sum()
                + 1.5 * torch.relu(Zs[:, 12].abs() - abd_pinky_cap).pow(2).sum()
            )
            if SPLAY_CAP_V2 and not preserve_source:
                # Strong pairwise bone-angle guard (compensating for v8's 16.3/9.4/10.6 deg built-in fan).
                scissor_guard = scissor_guard + 12.0 * torch.relu(d_abd - pair_cap_t).pow(2).sum()
            if ANTI_SCISSOR_V5 and not preserve_source:
                # Prevent anatomical scissor crossings (e.g. index jumping over middle during 3-over-1 scale crossovers):
                # 1) Strong lower-bound guard on d_abd relative to v8's built-in 16.3/9.4/10.6 deg zero-pose fan.
                scissor_guard = (
                    scissor_guard
                    + 45.0 * torch.relu(pair_min_t - d_abd).pow(2).sum()
                    + 120.0 * torch.relu((pair_min_t - 2.0) - d_abd).pow(2).sum()
                )
                # 2) Rotation-invariant 3D palm-local lateral ordering (f2 < f3 < f4 < f5 on R; reversed on L) at PIP, DIP & tip.
                pfwd = torch.nn.functional.normalize(palm_axis[:, ::2], dim=-1)
                pright_x, pright_z = -pfwd[:, 1], pfwd[:, 0]
                pip_25_pos = sph.index_select(1, pip_idx_t)
                dip_25_pos = sph.index_select(1, dip_idx_t)
                for pts_ord, min_gap_mm, w_ord in (
                    (pip_25_pos, 13.0, 22.0),
                    (dip_25_pos, 11.5, 28.0),
                    (tip_c[:, 1:5, :], 10.5, 34.0),
                ):
                    rel_o = pts_ord - pw[:, None, :]
                    lat_mm = (rel_o[..., 0] * pright_x[:, None] + rel_o[..., 2] * pright_z[:, None]) * 1000.0
                    d_lat = sgn_s * (lat_mm[:, 1:] - lat_mm[:, :-1])
                    scissor_guard = scissor_guard + w_ord * torch.relu(min_gap_mm - d_lat).pow(2).sum()
                # 3) Keep idle fingers in a natural curved arch (neither stiff straight stick < 7 deg nor diving > 26 deg),
                #    and prevent mid-air approaching fingers from curling violently back (> 38 deg) to U-turn around black keys.
                oct_rel = (1.0 - 0.55 * d['oct_lock'][:, None]) if OCTAVE_LOCK_V5 else 1.0
                knuckle_hyper = (
                    knuckle_hyper
                    + 3.6 * (free_mcp * oct_rel * torch.relu(7.0 - mcp_25).pow(2)).sum()
                    + 9.0 * (free_mcp * torch.relu(mcp_25 - 26.0).pow(2)).sum()
                    + 18.0 * (d['not_press_25'] * torch.relu(mcp_25 - 38.0).pow(2)).sum()
                )
            id_sc = 1.0 if preserve_source else (0.44 if (REBOUND_V4 or ANTICIPATION_V4) else (0.72 if PLAY_V2 else 0.45))
            over_blk = torch.clamp(((-0.036 if PLAY_V2 else -0.042) - tip_c[:, 1:5, 2]) / (0.026 if PLAY_V2 else 0.024), 0.0, 1.0).detach()
            rm_base = d['rest_mcp']
            rp_base = d['rest_pip']
            if PLAY_V2 and not preserve_source and not CURL_HIDE:
                # Over black keys, keep a relaxed curved pianist arch instead of flattening MCP by 65% into a stiff stick!
                rest_mcp_eff = rm_base * (1.0 - 0.18 * over_blk)
                rest_pip_eff = rp_base + 7.5 * over_blk
            else:
                rest_mcp_eff = rm_base * (1.0 - (0.25 if CURL_HIDE else 0.65) * over_blk)
                rest_pip_eff = rp_base + 18.0 * over_blk if CURL_HIDE else rp_base
            if kt_t is not None:   # neighbours' bend away from rest pulls an idle finger's target along (detached: one-way per step)
                c_lo, c_pip_hi = (-6.0, 24.0) if PLAY_V2 else (-8.0, 25.0)
                rest_mcp_eff = rest_mcp_eff + ((mcp_25.detach() - rm_base) @ kt_t.T).clamp(c_lo, 20.0)
                rest_pip_eff = rest_pip_eff + ((pip_25.detach() - rp_base) @ kt_t.T).clamp(c_lo, c_pip_hi)
            if 'curl_span' in d:
                start_i, end_i, mid_i, joint_i, fade = d['curl_span']
                target = torch.minimum(Zs[start_i,joint_i], Zs[end_i,joint_i]).detach().clamp(0,31)
                deficit = torch.relu(target-2.5-Zs[mid_i,joint_i])
                straight_poker = straight_poker + (3.6*fade*(1-.8*d['wide_f'][mid_i])*deficit.square()).sum()
            if 'reuse' in d:
                mix = .78*d['reuse']*(1-d['wide_f'][:,None])
                rest_pip_eff = torch.lerp(rest_pip_eff, d['next_curl'], mix)
                distal_err = Zs[:,18:28:3] - th[s].ratio[:,1:]*pip_25
                straight_poker = straight_poker + .38*distal_err.square().sum()
            dome_stiff = (1.0 - 0.30 * d['stiff'][:, None]) if (STIFFNESS_V3 and not preserve_source) else 1.0
            if ARTIC_MEMORY_V5 and 'v5_mem_mcp' in d and not preserve_source:
                # Phase 4: Replace fixed constant rest-pose pull with contextual inter-note shape memory
                # + anatomical neighbor tendon coupling + functional MCP/PIP/DIP strike articulation!
                dip_25 = Zs[:, 18:28:3]
                mem_m = d['v5_mem_mcp']
                mem_p = d['v5_mem_pip']
                mem_d = d['v5_mem_dip']
                if OCTAVE_LOCK_V5:
                    # During octaves & wide outer-finger spans, pull inner-finger (2-4) equilibrium smoothly
                    # toward a firm, slightly open octave canopy instead of deep curled shape memory.
                    ol_b = (0.85 * d['oct_lock'])[:, None]
                    mem_m = torch.cat([mem_m[:, :3] * (1.0 - ol_b) + oct_mcp_t * ol_b, mem_m[:, 3:]], dim=1)
                    mem_p = torch.cat([mem_p[:, :3] * (1.0 - ol_b) + oct_pip_t * ol_b, mem_p[:, 3:]], dim=1)
                    mem_d = torch.cat([mem_d[:, :3] * (1.0 - ol_b) + oct_dip_t * ol_b, mem_d[:, 3:]], dim=1)
                if kt_t is not None:
                    mem_m = mem_m + 0.45 * ((mcp_25.detach() - mem_m) @ kt_t.T).clamp(-6.0, 14.0)
                    mem_p = mem_p + 0.45 * ((pip_25.detach() - mem_p) @ kt_t.T).clamp(-6.0, 16.0)
                mw_v5 = d['v5_mem_w']
                idle_dome = (
                    0.34 * (mw_v5 * free_mcp * (mcp_25 - mem_m).pow(2)).sum()
                    + 0.38 * (mw_v5 * free_pip * (pip_25 - mem_p).pow(2)).sum()
                    + 0.24 * (mw_v5 * free_pip * (dip_25 - mem_d).pow(2)).sum()
                )
                # Functional strike posture guidance (curved vs flatter lyrical vs staccato vs chord weight)
                # Gentle weight so contact accuracy & hold_pin ALWAYS take priority while 1x visual character stands out!
                sw_v5 = d['v5_st_w'] * (1.0 - 0.75 * d['wide_f'][:, None])
                idle_dome = idle_dome + (
                    0.16 * (sw_v5 * (mcp_25 - d['v5_st_mcp']).pow(2)).sum()
                    + 0.24 * (sw_v5 * (pip_25 - d['v5_st_pip']).pow(2)).sum()
                    + 0.26 * (sw_v5 * (dip_25 - d['v5_st_dip']).pow(2)).sum()
                )
            else:
                idle_dome = id_sc * (2.0 if (TENDON or TOGETHER) else 1.0) * (
                    0.35 * (dome_stiff * free_mcp * (mcp_25 - rest_mcp_eff).pow(2)).sum()
                    + 0.25 * (dome_stiff * free_pip * (pip_25 - rest_pip_eff).pow(2)).sum()
                )
            if OCTAVE_LOCK_V5 and not preserve_source:
                # Hard anti-droop ceiling & calm bridge lock for idle inner fingers (2-4) during octaves/wide spans.
                dip_25_ol = Zs[:, 18:28:3]
                ol_1 = d['oct_lock'][:, None]
                fm_in = free_mcp[:, :3]
                fp_in = free_pip[:, :3]
                idle_dome = idle_dome + (
                    4.2 * (ol_1 * fm_in * torch.relu(mcp_25[:, :3] - 16.0).pow(2)).sum()
                    + 4.2 * (ol_1 * fp_in * torch.relu(pip_25[:, :3] - 20.0).pow(2)).sum()
                    + 2.4 * (ol_1 * fp_in * torch.relu(dip_25_ol[:, :3] - 12.5).pow(2)).sum()
                    + 1.6 * (ol_1 * fm_in * (mcp_25[:, :3] - oct_mcp_t).pow(2)).sum()
                    + 1.6 * (ol_1 * fp_in * (pip_25[:, :3] - oct_pip_t).pow(2)).sum()
                )
                if nf > 1:
                    ol_v = (d['oct_lock'][1:] * d['oct_lock'][:-1])[:, None]
                    idle_dome = idle_dome + 3.5 * (
                        ol_v * fm_in[1:] * fm_in[:-1]
                        * ((mcp_25[1:, :3] - mcp_25[:-1, :3]).pow(2) + (pip_25[1:, :3] - pip_25[:-1, :3]).pow(2))
                    ).sum()
            if fold_exp:   # experiment: idle fingers keep their curled dome firmly
                idle_dome = idle_dome * 4.0
            sub_min_y = sub[:, 1:5, :, 1].amin(dim=2)
            blk_hover_w = 0.55 if (SOFT_BK_GRAZE_V5 and not preserve_source) else (2.2 if (PLAY_V2 and not preserve_source) else 3.0)
            blk_hover_pen = blk_hover_w * (free_mcp * over_blk * torch.relu(blk_floor - sub_min_y * 1000.0).pow(2)).sum()
            if 'slot_gate' in d and nf >= 3:
                # Penalize lateral speed only while the same tip points are low
                # AND behind the black-key fronts. Release smoothly as they clear.
                low = ((d['black_top']+.005-sub[...,1])/.009).clamp(0,1)
                deep = ((d['black_front']+.006-sub[...,2])/.012).clamp(0,1)
                inside = (low*deep).amax(dim=2).detach()
                gate = d['slot_gate']
                vx = torch.diff(tip_c[:,:,0],dim=0)*(1000.*fps/60.)
                slot_acc = torch.diff(tip_c,n=2,dim=0)*(1000.*(fps/60.)**2)
                risk = torch.minimum(inside[:-1],inside[1:])*gate[:-1]
                lateral = (risk*torch.relu(vx.abs()-1.2).square()).sum()
                turn = (gate[1:-1]*(.18+.82*inside[1:-1])*slot_acc.square().sum(-1)).sum()
                blk_hover_pen = blk_hover_pen + 4.*lateral + 3.*turn
            if PRED_CLEAR_V5 and 'v5_corridor' in d and nf >= 3:
                # Phase 5 Predictive Multi-Phalanx Clearance:
                # 1) Pre-slot vertical hover corridor above black-key crowns before descending / exiting
                # 2) Gentle slot midline centering inside narrow D/G/A slots (keeps distal+middle phalanges off walls)
                # 3) Smooth lateral velocity & turning acceleration calm inside low black-key corridors (all neighbors!)
                sub_min_y_all = sub[:, :, :, 1].amin(dim=2)
                hf_mm = d['v5_hover_floor']
                has_hf = (hf_mm > 1.0).float()
                blk_hover_pen = blk_hover_pen + 3.2 * (has_hf * torch.relu(hf_mm - sub_min_y_all * 1000.0).pow(2)).sum()
                sc_w = d['v5_slot_xw']
                blk_hover_pen = blk_hover_pen + 0.55 * (sc_w * ((tip_c[:, :, 0] - d['v5_slot_x']) * 1000.0).pow(2)).sum()
                low_v5 = ((d['v5_bk_top'] + 0.005 - sub[..., 1]) / 0.009).clamp(0.0, 1.0)
                deep_v5 = ((d['v5_bk_front'] + 0.007 - sub[..., 2]) / 0.012).clamp(0.0, 1.0)
                inside_v5 = (low_v5 * deep_v5).amax(dim=2).detach()
                cg_v5 = d['v5_corridor']
                vx_v5 = torch.diff(tip_c[:, :, 0], dim=0) * (1000.0 * fps / 60.0)
                acc_v5 = torch.diff(tip_c, n=2, dim=0) * (1000.0 * (fps / 60.0) ** 2)
                risk_v5 = torch.minimum(inside_v5[:-1], inside_v5[1:]) * cg_v5[:-1]
                blk_hover_pen = blk_hover_pen + (
                    4.5 * (risk_v5 * torch.relu(vx_v5.abs() - 1.0).square()).sum()
                    + 2.8 * (cg_v5[1:-1] * (0.20 + 0.80 * inside_v5[1:-1]) * acc_v5.square().sum(-1)).sum()
                )
            slot_depth_pen = sph.sum() * 0.0
            if not preserve_source and len(tp):
                if ADAPT_DEPTH_V5 and 'v5_z_lo_loc' in d:
                    # Phase 3 Adaptive Hand Depth: set landing spot cleanly inside planned depth corridor,
                    # easing off during pinned holds so depth preference NEVER drags an already-landed pad!
                    over_deep = torch.relu((d['v5_z_lo_loc'] - c[:, 2]) * 1000.0)
                    over_shal = torch.relu((c[:, 2] - d['v5_z_hi_loc']) * 1000.0)
                    w_dep = d['w'] * (1.0 - 0.85 * d['is_hold_exact']) if ('is_hold_exact' in d) else d['w']
                    slot_depth_pen = 0.70 * (w_dep * (over_deep.pow(2) + over_shal.pow(2))).sum()
                else:
                    w_slot = d['is_two_s'].float() * (d['sf'] > 0).float() * d['w']
                    if PLAY_V2:
                        # Keep pure white-key contacts shallow (<=15 mm past black fronts), but don't fight simultaneous
                        # black-key chords where longer middle/index fingers anatomically sit 20-32 mm inside the slot.
                        w_pure = d['front_w'] * d['w']
                        w_with_blk = w_slot * (1.0 - d['front_w'])
                        slot_lim_pure = d['regs'][1][1][:, 2] - 0.015
                        slot_lim_blk = d['regs'][1][1][:, 2] - 0.032
                        slot_depth_pen = (
                            0.55 * (w_pure * torch.relu((slot_lim_pure - c[:, 2]) * 1000.0).pow(2)).sum()
                            + 0.15 * (w_with_blk * torch.relu((slot_lim_blk - c[:, 2]) * 1000.0).pow(2)).sum()
                        )
                    else:
                        slot_lim_z = d['regs'][1][1][:, 2] - 0.028
                        slot_depth_pen = 0.25 * (w_slot * torch.relu((slot_lim_z - c[:, 2]) * 1000.0).pow(2)).sum()
                    if MID_FRONT:   # pad no deeper than the front contact region (8 mm before the black-key fronts)
                        front_z = d['regs'][0][0][:, 2]
                        slot_depth_pen = slot_depth_pen + 0.5 * (d['front_w'] * d['w'] * torch.relu((front_z - c[:, 2]) * 1000.0).pow(2)).sum()
            free_th = d['free_th']
            rot_rest = 8.0 if s == 'L' else -8.0
            thumb_splay = sph.sum() * 0.0
            if not preserve_source:
                thumb_splay = (
                    0.25 * (free_th * torch.relu(dx_12_mm - 26.0).pow(2)).sum()
                    + 0.35 * (free_th * torch.relu(-5.0 - Zs[:, 13]).pow(2)).sum()
                )
                if PLAY_V2:
                    # Prevent hyper-extended L-shaped active thumb (th_cmc=-30 deg, th_mcp=0 deg): share wide reach with wrist/palm.
                    thumb_splay = thumb_splay + (
                        0.45 * torch.relu(-14.0 - Zs[:, 13]).pow(2).sum()
                        + 0.35 * torch.relu(5.0 - Zs[:, 14]).pow(2).sum()
                    )
            th_cmc_rest = 0.0 if preserve_source else 4.5
            th_mcp_rest = 8.0 if preserve_source else 9.0
            th_abd_rest = 4.0 if preserve_source else 3.0
            if ARTIC_MEMORY_V5 and 'v5_th_cmc' in d and not preserve_source:
                th_wt = torch.maximum(free_th * 0.55, d['v5_th_w'] * 0.45)
                idle_thumb = (
                    0.50 * (th_wt * (Zs[:, 13] - d['v5_th_cmc']).pow(2)).sum()
                    + 0.35 * (th_wt * (Zs[:, 14] - d['v5_th_mcp']).pow(2)).sum()
                    + 0.25 * (th_wt * (Zs[:, 8] - th_abd_rest).pow(2)).sum()
                    + 0.32 * (th_wt * (Zs[:, 28] - d['v5_th_roll']).pow(2)).sum()
                )
            else:
                idle_thumb = (1.0 if preserve_source else 0.55) * (
                    0.60 * (free_th * (Zs[:, 13] - th_cmc_rest).pow(2)).sum()
                    + 0.35 * (free_th * (Zs[:, 14] - th_mcp_rest).pow(2)).sum()
                    + 0.30 * (free_th * (Zs[:, 8] - th_abd_rest).pow(2)).sum()
                    + 0.30 * (free_th * (Zs[:, 28] - rot_rest).pow(2)).sum()
                )
            free_abd = d['free_abd']
            rest_abd_eff = d['rest_abd']
            if ANTI_SCISSOR_V5 and not preserve_source:
                # Neighbor-relative idle spread: if an active neighbor shifts sideways (e.g. middle finger crossing
                # left over thumb at -14 deg), idle neighbors follow smoothly instead of pulling across it!
                u_rest = sgn_s * rest_abd_eff
                u_cur = sgn_s * Zs[:, 9:13].detach()
                u_eff = torch.stack([
                    torch.minimum(u_rest[:, 0], u_cur[:, 1] + 11.0),
                    torch.clamp(u_rest[:, 1], min=u_cur[:, 0] - 11.0, max=u_cur[:, 2] + 5.5),
                    torch.clamp(u_rest[:, 2], min=u_cur[:, 1] - 5.5, max=u_cur[:, 3] + 6.5),
                    torch.maximum(u_rest[:, 3], u_cur[:, 2] - 6.5),
                ], dim=1)
                rest_abd_eff = sgn_s * u_eff
            idle_spread = (0.45 if preserve_source else 0.36) * (2.0 if TOGETHER else 1.0) * (free_abd * (Zs[:, 9:13] - rest_abd_eff).pow(2)).sum()
            if fold_exp:   # experiment: idle fingers fold back to their rest spread firmly
                idle_spread = idle_spread * 8.0
            hand_idle = d['hand_idle']
            roll_rest = (12.0 if preserve_source else 9.0) * (1.0 if s == 'L' else -1.0)
            dev_rest = (-5.0 if preserve_source else -4.5) * (1.0 if s == 'L' else -1.0)
            wf_pause = (Zs[:, 6] - WRIST_FLEX_DEG) if preserve_source else (Zs[:, 6] - Z0[s][:, 6])
            roll_pause = (Zs[:, 5] - Z0[s][:, 5]) if (WEIGHT_XFER_V4 and not preserve_source) else (Zs[:, 5] - roll_rest)
            pause_posture = (1.0 if preserve_source else 0.35) * (
                0.40 * (hand_idle * (Zs[:, 4] - ARM_PITCH_DEG).pow(2)).sum()
                + 0.30 * (hand_idle * roll_pause.pow(2)).sum()
                + 0.25 * (hand_idle * wf_pause.pow(2)).sum()
                + 0.20 * (hand_idle * (Zs[:, 7] - dev_rest).pow(2)).sum()
            )
            joint_snap = 18.0 * torch.relu((Zs[1:, 3:] - Zs[:-1, 3:]).abs() - 8.0).pow(2).sum()
            wrist_warp = 60.0 * torch.relu(wsp - 16.0).pow(2).sum()
            fx_terms = sph.sum() * 0.0   # KEYTYR_EXP finger experiments
            if (HAND_SHARE or (PLAY_V2 and not preserve_source)) and nf > 1:   # one finger swinging sideways alone: let the wrist carry part of the move
                abd_rate = (Zs[1:, 9:13] - Zs[:-1, 9:13]).abs()
                hs_w, hs_cap = (0.5, 1.2) if HAND_SHARE else (0.35, 1.35)
                fx_terms = fx_terms + hs_w * torch.relu(abd_rate - hs_cap).pow(2).sum()
                if ANTI_SCISSOR_V5 and not preserve_source:
                    # Strong biomechanical anti-whip ceiling on lateral abduction speed (stops 5-6 deg/frame finger flicks)
                    fx_terms = fx_terms + (
                        5.5 * torch.relu(abd_rate - 1.5).pow(2).sum()
                        + 38.0 * torch.relu(abd_rate - 2.5).pow(2).sum()
                    )
                    if nf > 3:
                        abd_swing3 = (Zs[3:, 9:13] - Zs[:-3, 9:13]).abs()
                        fx_terms = fx_terms + 12.0 * torch.relu(abd_swing3 - 6.0).pow(2).sum()
            if KNUCKLE:
                fx_terms = fx_terms + 1.5 * (free_mcp * torch.relu(8.0 - mcp_25).pow(2)).sum()
            if CURVE_PRESS:   # see CURVE_PRESS: a pressing finger stays curved, not a straight stick off a bent knuckle
                fx_terms = fx_terms + 2.5 * ((1.0 - free_pip) * torch.relu(CURVE_PIP_DEG - pip_25).pow(2)).sum()
            if LOW_IDLE:   # see LOW_IDLE: idle fingertips hover low over the keys, not held up (claw)
                hover_mm = LOW_IDLE_MM + (LOW_IDLE_BLK_MM - LOW_IDLE_MM) * over_blk
                li_gate = torch.cat([(1.0 - d['oct_lock'][:, None]).expand(-1, 3), torch.ones((nf, 1), device=dev)], dim=1) if (OCTAVE_LOCK_V5 and not preserve_source) else 1.0
                fx_terms = fx_terms + LOW_IDLE_W * (free_mcp * li_gate * torch.relu(sub_min_y * 1000.0 - hover_mm).pow(2)).sum()
            if BIOMECH and nf > 1:   # suppress >8.5 mm/frame (510 mm/s) strictly-idle vertical warps without affecting strikes
                idle_vy_mm = (tip_c[1:, 1:5, 1] - tip_c[:-1, 1:5, 1]).abs() * 1000.0
                fx_terms = fx_terms + 4.0 * (free_mcp[1:] * free_mcp[:-1] * torch.relu(idle_vy_mm - 8.5).pow(2)).sum()
            if CONTINUITY_V3 and not preserve_source and nf > 3:
                # Soft peak-acceleration and peak-jerk hinge guards so fast transitions stay C2-smooth
                # without pulling against active hold_pin anchors or strike frames.
                ea = d['w_cont_dof'][1:-1]
                ej = d['w_cont_dof'][1:-2]
                acc_w_cap = 6.2 if PHRASING_V4 else 4.5
                jrk_w_cap = 4.2 if PHRASING_V4 else 2.5
                fx_terms = fx_terms + (
                    1.2 * (ea[:, :3] * torch.relu(acc[:, :3].abs() - (4.8 if PHRASING_V4 else 3.2)).pow(2)).sum()
                    + 1.5 * (ea[:, 3:] * torch.relu(acc[:, 3:].abs() - acc_w_cap).pow(2)).sum()
                    + 2.5 * (ej[:, 3:8] * torch.relu(jerk[:, 3:8].abs() - jrk_w_cap).pow(2)).sum()
                    + 0.8 * (ej[:, 8:] * torch.relu(jerk[:, 8:].abs() - 6.0).pow(2)).sum()
                )
            L['natural_hand'] = (6.0 * thumb_tuck + thumb_splay + 1.0 * thumb_curl + knuckle_hyper + straight_poker + scissor_guard + idle_dome + blk_hover_pen + slot_depth_pen + idle_thumb + idle_spread + fx_terms + pause_posture + joint_snap + wrist_warp + play_lift_pen + rebound_pen) / nf
        L['prior'] = ((Zs - Z0[s]).pow(2) * d['wprior']).sum() / nf
        return L

    freeze_it = int(0.75 * n_it)
    refresh_every = min(REFRESH, max(1, n_it // 2)) if natural_hand else REFRESH
    act_side = {}
    act_hands = None
    hmarg = 5.0 if natural_hand else HAND_MARGIN_MM

    def _full_x_side(s, Z_in):
        d_s = data[s]
        return full_x(Z_in, scale_t, th[s].ratio, dip_free=bool(d_s.get('v5_dip_free', False)), dip_bias=d_s.get('v5_dip_bias'))

    def _body_pen_v6(sph_b, pw_b, mid_sph_b, r_b, act_b, nf_b):
        if not body:
            return sph_b.sum() * 0.0
        bmarg = 2.5
        if act_b is not None:
            bf, bm = act_b
            if bf.numel() > 0:
                bd_pen = torch.relu(bmarg - _body_sd_all(sph_b[bf], r_b) * 1000.0)
                bd_wr_pen = torch.relu(bmarg - _body_sd_all(pw_b[bf], 0.022) * 1000.0)
                b_ov = torch.maximum(bd_pen.amax(dim=1), bd_wr_pen)
                n_bov = (b_ov.detach() > 0).float().sum().clamp(min=4.0)
                lb = (0.5 * bd_pen.pow(2).sum() + 2.0 * bd_wr_pen.pow(2).sum()) / nf_b \
                    + 1.5 * torch.nn.functional.huber_loss(b_ov, torch.zeros_like(b_ov), delta=5.0, reduction='sum') / n_bov
            else:
                lb = sph_b.sum() * 0.0
            if bm is not None and bm.numel() > 0:
                lb = lb + 0.5 * torch.relu(bmarg - _body_sd_all(mid_sph_b[bm], r_b) * 1000.0).pow(2).sum() / nf_b
            return lb
        bd_pen = torch.relu(bmarg - _body_sd_all(sph_b, r_b) * 1000.0)
        bd_m_pen = torch.relu(bmarg - _body_sd_all(mid_sph_b, r_b) * 1000.0) if mid_sph_b.shape[0] > 0 else sph_b.sum() * 0.0
        bd_wr_pen = torch.relu(bmarg - _body_sd_all(pw_b, 0.022) * 1000.0)
        b_ov = torch.maximum(bd_pen.amax(dim=1), bd_wr_pen)
        n_bov = (b_ov.detach() > 0).float().sum().clamp(min=4.0)
        return (0.5 * bd_pen.pow(2).sum() + (0.5 * bd_m_pen.pow(2).sum() if mid_sph_b.shape[0] > 0 else 0.0) + 2.0 * bd_wr_pen.pow(2).sum()) / nf_b \
            + 1.5 * torch.nn.functional.huber_loss(b_ov, torch.zeros_like(b_ov), delta=5.0, reduction='sum') / n_bov

    v6_helpers = {
        'tau_mm': TAU_MM,
        'own_key_allow_mm': OWN_KEY_ALLOW_MM,
        'key_pen': key_pen,
        'box_sd': _box_sd,
        'body_pen': _body_pen_v6,
        'finger_pen_active': finger_pen_active,
        'distal_curl_deg': distal_curl_deg,
    }
    if use_v6_losses:
        import v6_losses as _v6l_mod
    else:
        _v6l_mod = None
    dt_step = float(times[1] - times[0]) if nf > 1 else (1.0 / 60.0)

    def _run_step(log_flag):
        opt.zero_grad(set_to_none=False)
        total, parts, phys_agg, geo, mid_geo = 0, {}, {}, {}, {}
        for s in sides:
            X = _full_x_side(s, Z[s])
            sph, tip_c, sub, ext = th[s].geometry(X, extra=True, need_tips=False)
            if EXACT_FULL:
                mid = th[s].geometry(0.5 * (X[1:] + X[:-1]), need_tips=False, need_tip_c=False)
            else:
                m_idx = act_side[s]['mid_idx']
                if m_idx.numel() > 0:
                    mid = th[s].geometry(0.5 * (X[m_idx + 1] + X[m_idx]), need_tips=False, need_tip_c=False)
                else:
                    mid = (X.new_zeros((0, len(th[s].r), 3)), None, X.new_zeros((0, 5, th[s].tip_sub.shape[1], 3)))
            geo[s] = sph
            mid_geo[s] = mid[0]
            if use_v6_losses:
                s_tot, s_parts, s_phys = _v6l_mod.compute_v6_losses(
                    s, X, Z[s], Z0[s], sph, tip_c, sub, mid, ext, data[s], th[s], dt_step,
                    act=None if EXACT_FULL else act_side[s], exact_full=EXACT_FULL, helpers=v6_helpers, log=log_flag,
                )
                total = total + s_tot
                if log_flag:
                    for k, v in s_parts.items():
                        parts[k] = parts.get(k, 0.0) + v
                    for k, v in s_phys.items():
                        phys_agg[k] = max(phys_agg.get(k, 0.0), v)
                continue
            L = losses(s, X, Z[s], sph, tip_c, sub, mid, ext, act=None if EXACT_FULL else act_side[s], log=log_flag)
            for k, v in L.items():
                if k == 'prior':
                    wk = 1.0
                elif k in W_LOCK:
                    wk = W_LOCK[k]
                elif k == 'wspeed' and calm_arm:
                    wk = 3.0 * W[k]
                elif k == 'fingers' and hold_lock:
                    wk = (3.0 if natural_hand else 2.0) * W[k]
                elif k == 'keys' and natural_hand:
                    wk = 2.5 * W[k]
                elif k == 'body' and natural_hand:
                    wk = 10.0 * W[k]
                else:
                    wk = W[k]
                if wk:                            # a term switched off must not send gradients either: asin'(1) = inf in
                    total = total + wk * v        # 'steep' times weight 0 is NaN (own_gen v5, a fingertip pointing straight down)
                if log_flag:
                    parts[k] = parts.get(k, 0) + float(v.detach())
        if len(sides) == 2:
            hands_pen_t = geo['L'].sum().detach() * 0.0
            if EXACT_FULL:
                dd_mm = (torch.cdist(geo['L'], geo['R']) - th['L'].r[None, :, None] - th['R'].r[None, None, :]) * 1000.0
                if log_flag and dd_mm.numel():
                    hands_pen_t = torch.maximum(hands_pen_t, torch.relu(-dd_mm.detach()).max())
                pen_lr = torch.relu(hmarg - dd_mm)
                Lh = torch.nn.functional.huber_loss(pen_lr, torch.zeros_like(pen_lr), delta=8.0, reduction='sum') / nf
                if natural_hand:
                    ov_f = torch.relu(2.8 - dd_mm).amax(dim=(1, 2))
                    n_ov = (ov_f.detach() > 0).float().sum().clamp(min=8.0)
                    Lh = Lh + (0.65 * torch.nn.functional.huber_loss(ov_f, torch.zeros_like(ov_f), delta=6.0, reduction='sum') + 0.45 * torch.relu(ov_f - 3.3).pow(2).sum()) / n_ov
                    dd_m_mm = (torch.cdist(mid_geo['L'], mid_geo['R']) - th['L'].r[None, :, None] - th['R'].r[None, None, :]) * 1000.0
                    if log_flag and dd_m_mm.numel():
                        hands_pen_t = torch.maximum(hands_pen_t, torch.relu(-dd_m_mm.detach()).max())
                    pen_m = torch.relu(hmarg - dd_m_mm)
                    Lh_m = torch.nn.functional.huber_loss(pen_m, torch.zeros_like(pen_m), delta=8.0, reduction='sum') / nf
                    ov_m = torch.relu(2.8 - dd_m_mm).amax(dim=(1, 2))
                    n_ov_m = (ov_m.detach() > 0).float().sum().clamp(min=8.0)
                    Lh_m = Lh_m + (0.65 * torch.nn.functional.huber_loss(ov_m, torch.zeros_like(ov_m), delta=6.0, reduction='sum') + 0.45 * torch.relu(ov_m - 3.3).pow(2).sum()) / n_ov_m
                    Lh = 0.5 * Lh + 0.5 * Lh_m
            else:
                h_idx, hm_L, hm_R = act_hands
                if h_idx.numel() > 0:
                    dd_mm = (torch.cdist(geo['L'][h_idx], geo['R'][h_idx]) - th['L'].r[None, :, None] - th['R'].r[None, None, :]) * 1000.0
                    if log_flag and dd_mm.numel():
                        hands_pen_t = torch.maximum(hands_pen_t, torch.relu(-dd_mm.detach()).max())
                    pen_lr = torch.relu(hmarg - dd_mm)
                    Lh_f = torch.nn.functional.huber_loss(pen_lr, torch.zeros_like(pen_lr), delta=8.0, reduction='sum') / nf
                    if natural_hand:
                        ov_f = torch.relu(2.8 - dd_mm).amax(dim=(1, 2))
                        n_ov = (ov_f.detach() > 0).float().sum().clamp(min=8.0)
                        Lh_f = Lh_f + (0.65 * torch.nn.functional.huber_loss(ov_f, torch.zeros_like(ov_f), delta=6.0, reduction='sum') + 0.45 * torch.relu(ov_f - 3.3).pow(2).sum()) / n_ov
                else:
                    Lh_f = geo['L'].sum() * 0.0
                if natural_hand:
                    if hm_L is not None and hm_L.numel() > 0:
                        dd_m_mm = (torch.cdist(mid_geo['L'][hm_L], mid_geo['R'][hm_R]) - th['L'].r[None, :, None] - th['R'].r[None, None, :]) * 1000.0
                        if log_flag and dd_m_mm.numel():
                            hands_pen_t = torch.maximum(hands_pen_t, torch.relu(-dd_m_mm.detach()).max())
                        pen_m = torch.relu(hmarg - dd_m_mm)
                        Lh_m = torch.nn.functional.huber_loss(pen_m, torch.zeros_like(pen_m), delta=8.0, reduction='sum') / nf
                        ov_m = torch.relu(2.8 - dd_m_mm).amax(dim=(1, 2))
                        n_ov_m = (ov_m.detach() > 0).float().sum().clamp(min=8.0)
                        Lh_m = Lh_m + (0.65 * torch.nn.functional.huber_loss(ov_m, torch.zeros_like(ov_m), delta=6.0, reduction='sum') + 0.45 * torch.relu(ov_m - 3.3).pow(2).sum()) / n_ov_m
                    else:
                        Lh_m = mid_geo['L'].sum() * 0.0
                    Lh = 0.5 * Lh_f + 0.5 * Lh_m
                else:
                    Lh = Lh_f
            total = total + hw_t * Lh
            if log_flag:
                parts['hands'] = float(Lh.detach())
                phys_agg['hands_max_pen_mm'] = float(hands_pen_t.item())
        total.backward()
        opt.step()
        with torch.no_grad():
            for s in sides:
                Z[s].data.clamp_(data[s]['lo'], data[s]['hi'])
        if log_flag:
            tot_val = float(total.detach())
            return tot_val, parts, phys_agg
        return None, None, None

    cg = None
    graph_captures = 0
    graph_replays = 0
    graph_fallbacks = 0

    def _drop_graph():
        nonlocal cg
        if cg is not None:
            torch.cuda.synchronize()
            cg.reset()
            cg = None

    active_extra_iters = {k for k in (10, 25, 45, 75, 120, 180, 250, 330) if k < n_it}
    for it in range(n_it):
        log = (it % 100 == 0) or (it == n_it - 1) or (it >= 300 and it % 50 == 0)
        ramp = min(1.0, (it + 1) / 30.0) if natural_hand else 1.0
        hw_val = (6.0 * ramp * W['hands']) if natural_hand else W['hands']
        hw_t.fill_(hw_val)
        if sched is None:
            lr_t.fill_(LR * 0.025 + 0.5 * (LR - LR * 0.025) * (1.0 + float(np.cos(np.pi * it / n_it))))
        if it and it % refresh_every == 0:              # the hands moved: recompute the keys near them
            _drop_graph()
            for s in sides:
                data[s].update(near_keys(s, _full_x_side(s, Z[s].detach()).cpu().numpy()))
                prep_key_masks(s)
        if hold_lock and it <= freeze_it and it % 25 == 0:
            with torch.no_grad():
                for s in sides:
                    d = data[s]
                    if len(d['si']):
                        X_cur = _full_x_side(s, Z[s].detach())
                        _, _, _, _, R_cur, P_cur = th[s].fk(X_cur)
                        tp_cur = th[s].tip_subset(P_cur[:, :, 2], R_cur[:, :, 2], d['si'], d['sf'])
                        loc_cur = torch.einsum('mva,mab->mvb', tp_cur - d['ok'][:, None], d['Rk'])
                        d['v_dyn'].copy_(loc_cur[d['i_first'], :, 1].argmin(dim=1))
        need_active = (not EXACT_FULL) and (
            (it == 0)
            or (it % refresh_every == 0)
            or (it in active_extra_iters)
        )
        if need_active:
            _drop_graph()
            key_buf = 16.0 if it < 25 else (9.0 if it < 75 else 5.0)
            ff_buf = 16.0 if it < 25 else (9.0 if it < 75 else 6.0)
            hand_buf = 25.0 if it < 25 else (16.0 if it < 75 else 10.0)
            body_buf = 25.0 if it < 25 else 14.0
            with torch.no_grad():
                geo_cur, mid_cur = {}, {}
                for s in sides:
                    d = data[s]
                    Xc = _full_x_side(s, Z[s].detach())
                    sph_c, _, sub_c, ext_c = th[s].geometry(Xc, extra=True, need_tips=False)
                    mid_c = th[s].geometry(0.5 * (Xc[1:] + Xc[:-1]), need_tips=False)
                    geo_cur[s] = sph_c
                    mid_cur[s] = mid_c[0]
                    pts_s = torch.cat([sph_c, sub_c.reshape(nf, -1, 3)], 1)
                    pm_s = torch.cat([mid_c[0], mid_c[2].reshape(nf - 1, -1, 3)], 1)
                    act_s = {
                        'kf': build_key_active(d, pts_s, d['rad_all'], d['skip_f'], slice(None), d['marg_f'], buf_mm=key_buf),
                        'km': build_key_active(d, pm_s, d['rad_all'], d['skip_m'], slice(0, nf - 1), d['marg_m'], buf_mm=key_buf),
                        'body': build_body_active(sph_c, ext_c[0], mid_c[0], th[s].r, 2.5 if natural_hand else KEY_MARGIN_MM, buf_mm=body_buf),
                    }
                    if anatomical or hold_lock:
                        fmarg = FINGER_MARGIN_LOCK_MM if hold_lock else FINGER_MARGIN_MM
                        act_s['ff'] = build_finger_active(sph_c, d['pairA'], d['pairB'], d['pairR'], fmarg, buf_mm=ff_buf)
                        act_s['fm'] = build_finger_active(mid_c[0], d['pairA'], d['pairB'], d['pairR'], fmarg, buf_mm=ff_buf)
                    act_side[s] = act_s
                hm_idx = None
                h_idx = None
                if len(sides) == 2:
                    h_idx = build_hands_active(geo_cur['L'], geo_cur['R'], th['L'].r, th['R'].r, hmarg, buf_mm=hand_buf)
                    hm_idx = build_hands_active(mid_cur['L'], mid_cur['R'], th['L'].r, th['R'].r, hmarg, buf_mm=hand_buf) if natural_hand else None
                for s in sides:
                    act_s = act_side[s]
                    parts_m = []
                    if act_s['km'] is not None:
                        parts_m.append(act_s['km'][0])
                    if 'fm' in act_s and act_s['fm'] is not None:
                        parts_m.append(act_s['fm'][0])
                    if act_s['body'][1] is not None and act_s['body'][1].numel() > 0:
                        parts_m.append(act_s['body'][1])
                    if hm_idx is not None and hm_idx.numel() > 0:
                        parts_m.append(hm_idx)
                    if parts_m:
                        mid_idx = torch.unique(torch.cat(parts_m), sorted=True)
                        remap = torch.empty(nf - 1, dtype=torch.long, device=dev)
                        remap[mid_idx] = torch.arange(len(mid_idx), device=dev)
                        if act_s['km'] is not None:
                            km = act_s['km']
                            an_m = remap[km[0]]
                            Q_m = len(th[s].r) + 5 * th[s].tip_sub.shape[1]
                            act_s['km'] = (an_m, km[1], an_m * Q_m + km[1], *km[3:])
                        if 'fm' in act_s and act_s['fm'] is not None:
                            fm = act_s['fm']
                            act_s['fm'] = (remap[fm[0]], *fm[1:])
                        bf, bm = act_s['body']
                        if bm is not None and bm.numel() > 0:
                            act_s['body'] = (bf, remap[bm])
                        act_s['mid_idx'] = mid_idx
                        act_s['mid_remap'] = remap
                    else:
                        act_s['mid_idx'] = torch.empty(0, dtype=torch.long, device=dev)
                        act_s['mid_remap'] = None
                if len(sides) == 2:
                    if hm_idx is not None and hm_idx.numel() > 0:
                        act_hands = (h_idx, act_side['L']['mid_remap'][hm_idx], act_side['R']['mid_remap'][hm_idx])
                    else:
                        act_hands = (h_idx, None, None)
        if (not USE_GRAPH) or log or need_active:
            tot_val, parts, phys_agg = _run_step(log)
            if sched is not None:
                sched.step()
        else:
            if cg is None:
                try:
                    s_cap = torch.cuda.Stream()
                    s_cap.wait_stream(torch.cuda.current_stream())
                    with torch.cuda.stream(s_cap):
                        cg_new = torch.cuda.CUDAGraph()
                        with torch.cuda.graph(cg_new):
                            _run_step(False)
                    torch.cuda.current_stream().wait_stream(s_cap)
                    cg = cg_new
                    graph_captures += 1
                except RuntimeError as exc:
                    print(f'  CUDAGraph capture fallback to eager at iter {it}: {exc}', flush=True)
                    USE_GRAPH = False
                    graph_fallbacks += 1
                    cg = None
            if cg is not None:
                cg.replay()
                graph_replays += 1
            else:
                tot_val, parts, phys_agg = _run_step(False)
        if log:
            if not np.isfinite(tot_val):          # stop at once: a NaN window cost a 12-minute run before anyone saw it
                raise FloatingPointError(f'refine loss is not finite at iteration {it}: {parts}')
            prev_it, prev_loss, _ = hist[-1] if hist else (it, None, None)
            hist.append((it, tot_val, {k: round(v, 3) for k, v in parts.items()}))
            if not quiet and (it % 100 == 0 or it == n_it - 1):
                print(f'  refine {it:4d} loss {tot_val:10.3f} ' + ' '.join(f'{k} {v:.2f}' for k, v in parts.items()), flush=True)
            if prev_loss is not None and it >= 350 and it < n_it - 10:
                rel_drop = (prev_loss - tot_val) / max(prev_loss, 1e-6)
                thresh = 0.008 if (it - prev_it) <= 50 else 0.015
                if use_v6_losses:
                    # Physical-unit mm early stopping (Orchestrator Section 4.5): NEVER stop when rel_drop < 0!
                    if (0.0 <= rel_drop < thresh
                            and phys_agg.get('contact_p95_mm', 99.0) < 1.35
                            and phys_agg.get('contact_max_mm', 99.0) <= 3.0
                            and phys_agg.get('keys_max_pen_mm', 99.0) < 1.50
                            and phys_agg.get('hands_max_pen_mm', 0.0) < 0.50):
                        if not quiet:
                            print(f'  refine {it:4d} converged early (loss {tot_val:.3f}, drop {100*rel_drop:.2f}%, phys {phys_agg})', flush=True)
                        break
                elif (rel_drop < thresh and parts.get('contact', 99.0) < 8.0
                        and parts.get('keys', 99.0) < 2.0 and parts.get('hands', 0.0) < 0.15):
                    if not quiet:
                        print(f'  refine {it:4d} converged early (loss {tot_val:.3f}, drop {100*rel_drop:.2f}%)', flush=True)
                    break
    _drop_graph()
    out = {}
    with torch.no_grad():
        for s in sides:
            out[s] = _full_x_side(s, Z[s]).double().cpu().numpy()
    if not quiet:
        print(f'  refine: {it + 1} iterations, {nf} frames x {len(sides)} hands on {dev}, {time.perf_counter() - c0:.1f} s', flush=True)
    hist.append(('wallS', round(time.perf_counter() - c0, 1), str(dev)))
    if use_v6_losses:
        peak_mb = round(torch.cuda.max_memory_allocated(dev) / (1024.0 ** 2), 1) if dev.type == 'cuda' else 0.0
        hist.append(('v6Telemetry', {
            'iters': int(it + 1),
            'graphCaptures': int(graph_captures),
            'graphReplays': int(graph_replays),
            'graphFallbacks': int(graph_fallbacks),
            'peakVramMB': peak_mb,
            'exactFull': bool(EXACT_FULL),
        }))
    return out, hist



def _window_has_contacts(sch, t_lo, t_hi):
    for s in sch.finger:
        for evs in sch.finger[s].values():
            for e in evs:
                if e['end'] >= t_lo and e['touch'] <= t_hi:
                    return True
    return False


def _plan_windows(nf, chunk, overlap, sch, times):
    """Split [0, nf) into overlapping windows of ~chunk frames, nudging seams up to [-6s, +3s] toward quiet gaps."""
    if nf <= chunk + 2 * overlap:
        return [(0, nf)]
    busy = np.zeros(nf, dtype=np.int32)
    t0 = float(times[0])
    fps = 1.0 / float(times[1] - times[0])
    for s in sch.finger:
        for evs in sch.finger[s].values():
            for e in evs:
                i0 = max(0, int(np.floor((e['touch'] - t0) * fps)))
                i1 = min(nf, int(np.ceil((e['end'] - t0) * fps)) + 1)
                if i1 > i0:
                    busy[i0:i1] += 1
    pref = np.concatenate(([0], np.cumsum(busy)))
    windows = []
    a = 0
    while nf - a > chunk + 2 * overlap:
        b_nom = min(nf, a + chunk)
        lo = max(a + 2 * overlap, b_nom - 360)
        hi = min(nf - 2 * overlap, b_nom + 180)
        if lo <= hi:
            cand = np.arange(lo, hi + 1)
            seam_busy = pref[cand] - pref[cand - overlap]
            min_b = int(seam_busy.min())
            best_cands = cand[seam_busy == min_b]
            b = int(best_cands[np.argmin(np.abs(best_cands - b_nom))])
        else:
            b = b_nom
        windows.append((a, b))
        a = b - overlap
    windows.append((a, nf))
    return windows


def _slice_v5_plan(v5_plan, a, b):
    if not isinstance(v5_plan, dict):
        return None
    out = {}
    for s, vp in v5_plan.items():
        if not isinstance(vp, dict) or not vp.get('active'):
            out[s] = vp
            continue
        cp = dict(vp)
        for k in ('wrist_xyz', 'wrist_flex', 'arm_roll', 'wrist_dev', 'wrist_stiff'):
            if isinstance(vp.get(k), np.ndarray):
                cp[k] = vp[k][a:b]
        if isinstance(vp.get('finger_ctx'), dict):
            cp['finger_ctx'] = {k: (v[a:b] if isinstance(v, np.ndarray) else v) for k, v in vp['finger_ctx'].items()}
        if isinstance(vp.get('clear_plan'), dict):
            cp['clear_plan'] = {k: (v[a:b] if isinstance(v, np.ndarray) else v) for k, v in vp['clear_plan'].items()}
        out[s] = cp
    return out


def _slice_v6_plan(v6_plan, a, b):
    if not isinstance(v6_plan, dict):
        return None
    return {s: (vp.slice(a, b) if (vp is not None and vp.active) else vp) for s, vp in v6_plan.items()}


def refine(hss, Xs, sch, kb, times, quiet=False, iters=None, planned=False, anatomical=False, hold_lock=False, preserve_source=False, changed_notes=None, calm_arm=False, articulate=False, natural_hand=False, v5_plan=None, v6_plan=None):
    """Refine in overlapping time windows of CHUNK frames (VRAM bound); overlaps are linearly cross-faded."""
    nf = len(times)
    n_it = iters or ITERS
    chunk = _default_chunk()
    if not quiet:                                   # read by the app's build runner for a real progress bar and time left
        print(f'  refine plan: {nf} frames, {n_it} iterations, chunk {chunk}, overlap {OVERLAP}', flush=True)
    if nf <= chunk + 2 * OVERLAP:
        if not _window_has_contacts(sch, float(times[0]) - 0.5, float(times[-1]) + 0.5):
            if not quiet:
                print(f'  refine: 0 active notes in {nf} frames, skipped (0.0 s)', flush=True)
            return {s: Xs[s].copy() for s in Xs}, [('silentSkip', nf), ('wallS', 0.0, 'skip')]
        return _refine_window(hss, Xs, sch, kb, times, quiet, n_it, planned, anatomical, hold_lock, preserve_source, changed_notes, calm_arm, articulate, natural_hand, v5_plan=v5_plan, v6_plan=v6_plan)
    out = {s: np.zeros_like(Xs[s], dtype=float) for s in Xs}
    wsum = np.zeros(nf)
    hist, c0 = [], time.perf_counter()
    for a, b in _plan_windows(nf, chunk, OVERLAP, sch, times):
        w = np.ones(b - a)
        if a > 0:
            w[:OVERLAP] = np.linspace(0, 1, OVERLAP + 2)[1:-1]
        if b < nf:
            w[-OVERLAP:] = np.linspace(1, 0, OVERLAP + 2)[1:-1]
        if not _window_has_contacts(sch, float(times[a]) - 0.5, float(times[b - 1]) + 0.5):
            r, h = {s: Xs[s][a:b].copy() for s in Xs}, [('silentSkip', b - a), ('wallS', 0.0, 'skip')]
            tag = 'silent skip, '
        else:
            r, h = _refine_window(hss, {s: Xs[s][a:b] for s in Xs}, sch, kb, times[a:b], quiet, n_it, planned, anatomical, hold_lock, preserve_source, changed_notes, calm_arm, articulate, natural_hand, v5_plan=_slice_v5_plan(v5_plan, a, b), v6_plan=_slice_v6_plan(v6_plan, a, b))
            tag = ''
        for s in r:
            out[s][a:b] += w[:, None] * r[s]
        wsum[a:b] += w
        hist.append(('window', a, b, h))
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        if not quiet:
            print(f'  window {a}-{b} done ({tag}{time.perf_counter() - c0:.0f} s)', flush=True)
    for s in out:
        out[s] /= wsum[:, None]
    hist.append(('wallS', round(time.perf_counter() - c0, 1), 'chunked'))
    return out, hist

def self_check(hs, n=5, seed=0):
    """Torch FK/geometry equals the NumPy rig (max abs difference in metres)."""
    rng = np.random.default_rng(seed)
    th = TorchHand(hs, torch.device('cpu'))
    X = np.tile(hs.home, (n, 1)) + rng.normal(0, 0.2, (n, 29)) * np.r_[np.full(3, 0.05), np.ones(26)]
    X[:, 15:28:3] = X[:, 14:28:3] * RATIO
    sph, tips, sub = th.geometry(torch.as_tensor(X, dtype=torch.float32))
    worst = 0.0
    for i in range(n):
        k, tp, _, sp = hs.geometry(X[i])
        worst = max(worst, np.abs(sph[i].numpy() - sp).max(), max(np.abs(tips[i, f, :len(tp[f])].numpy() - tp[f]).max() for f in range(5)))
    return worst
