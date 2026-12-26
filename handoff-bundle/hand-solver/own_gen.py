"""Our own hand-motion generator: choreograph the wrist and the five fingertips, then fit the hand to them.
Design: tasks/OWN-GENERATOR-DESIGN-2026-11-17.md. No motion from outside projects is used.

  python own_gen.py <notes source .json> <name> [start s] [end s]

The notes source is any JSON with notes [{pitch, start, end, velocity 0..127}] (an export file works; only the notes are
read). Hand and finger come from our fingering.py. Steps: hand positions -> wrist path -> fingertip choreography ->
GPU fit -> gpu_refine (contact, collisions, smoothness) through retarget_hthesia.retarget_file.
"""
import json
import os
import sys
import time

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fingering  # noqa: E402
import motion_profile  # noqa: E402
from midi_note_plan import (
    CHORD_S, REPEAT_GAP_S, ROLL_SPAN, ROLL_STEP_S,
    detect_baked_sustain, finger_notes, has_sustain, pedal_down_fn, source_notes,
)
import gpu_refine as g  # noqa: E402
import hand_path  # noqa: E402
import rest_pose  # noqa: E402
import retarget_hthesia as rt  # noqa: E402
import solver  # noqa: E402
from calibrate import load_overlay  # noqa: E402
from keyboard import Keyboard  # noqa: E402
from rig import load_hands  # noqa: E402

FPS = 60.0
REACH_X_M, REACH_Z_M = 0.011, 0.010   # a finger plays its key with the hand close to its comfortable place (prevents >15 deg slant)
HELD_X_M = 0.018                # a finger already holding its key stays compact without dragging/twisting sideways
COMFORT = 4.0                   # pull of the hand toward the comfortable place (against 1/gap^3 between strikes)
HOLD_KEY_S = 0.3                # a note held this long also pins the hand at its release (the hand left early before)
LEAD_MIN_S, LEAD_MAX_S = 0.10, 0.60   # a finger starts gliding to its next key this long before the touch (0.35 looked unprepared)
READY_S = 0.10                  # ... and waits over the key, already at its lift height, this long before it falls
RELEASE_S = 0.12                # and goes back to rest this long after the note ends (0.25 kept the hand stretched
                                # across a leap: R5 F#5 -> R1 E4 at 15.3 s spanned 20 cm)
REST_H_M = 0.0130               # resting pad clearance baseline above white keys (keeps idle arch clear of black keys)
WRIST_BASE_Y_M = 0.0272 + 0.008           # grounded pianist wrist baseline above white key tops (sinks to 20-25 mm on strikes/chords)
TRAVEL_M = 0.009                # key dip at the contact spot
WHITE_IN_M = {1: 0.028, 2: 0.044, 3: 0.046, 4: 0.044, 5: 0.034}   # deeper inside reg1 [-50,-12]mm without wedging narrow black slots
BLACK_IN_M = 0.012              # ... near front of black keys so black-vs-white depth matches Concert Creator (~13-25mm)
SPOT_FOLLOW, SPOT_WIN_S = 0.85, 0.65    # a white-key spot slides smoothly toward where the hand already is in depth
LIFT_SOFT_M, LIFT_LOUD_M = 0.009, 0.022   # pad height above the key before a soft ... loud strike (was 4 mm for every note;
                                # gpu3 lifts 9-30 mm, median 18; pianists 0-30, median 5.5)
LIFT_VARIETY = 0.18             # note-to-note variation of the lift (fixed per note, the same on every run)
DOWN_S = 0.12                   # the pad falls onto its key over this long, speeding up (gpu3 0.2 s, pianists 0.08 s)
VEL_SOFT, VEL_LOUD = 0.35, 0.85 # MIDI velocity (0..1) that counts as soft / loud
BUSY_S = 0.6                    # strikes of one hand closer than this lift less (down to BUSY_MIN): fast passages stay near the keys
BUSY_MIN = 0.45
W_REST, W_ON = 0.06, 4.0        # light hover guide for free fingers so natural dome/tendon coupling governs without twisting into neighbours
W_PRIOR_WRIST, W_PRIOR_FINGER, W_ACC, W_JERK, LR = 0.35, 0.015, 0.08, 0.18, 0.5
ITERS = int(os.environ.get('OWN_FIT_ITERS', 350))
# 2026-11-17 eye check vs gpu3: fingers fanned to the +-25 deg limit and curled into a claw (knuckle -8 deg, middle joint
# 50-57 deg) while the hand did not turn. Spreading costs more now, turning the hand less, a backward knuckle a lot.
W_PRIOR_ABD, W_PRIOR_TURN, W_HYPER = 0.14, 0.08, 1.4
# playing posture: forearm nearly horizontal/parallel to the hand (~0 to +3 deg), hand gently level over keys.
# Keep in step with gpu_refine.ARM_PITCH_DEG / WRIST_FLEX_DEG / WRIST_Y_LIFT_M.
PLAY_PITCH_DEG, PLAY_ROLL_DEG = -18.5, 9.5
PLAY_WFLEX_DEG = -12.0                       # flat/parallel wrist angle matching level forearm (-18.5 deg)
PLAY_YAW_DEG = {'L': -3.5, 'R': 3.5}         # mirror-symmetric natural elbow-outward forearm yaw
PLAY_DEV_DEG = {'L': -5.5, 'R': 5.5}         # mirror-symmetric gentle wrist alignment matching level Concert Creator hand
PLAY_FLEX_DEG = {                            # calm relaxed pianist arch
    1: [4.5, 9.0, 5.8], 2: [11.5, 19.5, 12.7], 3: [11.5, 20.0, 13.0], 4: [12.5, 20.5, 13.3], 5: [13.0, 20.0, 13.0]}
# fingers 2-5 rest near-parallel like a relaxed pianist hand over the keys
PLAY_ABD_DEG = {'L': [3.0, 2.0, 0.0, -1.5, -3.0], 'R': [3.0, -2.0, 0.0, 1.5, 3.0]}
# 'close' (default since 2026-11-23; KEYTYR_EXP=noclose restores the old): the v8 rig's straight fingers fan out (index-middle tips 36-38 mm apart at 0 deg,
# middle-ring 28-29), so the old near-zero spreads left every idle hand looking splayed (index-to-little 84 mm). These
# fold index, ring and little toward the middle: tip gaps 24/22/20 mm, index-to-little 66 mm (gpu_refine.rest_abd_deg).
# 5 song windows: idle index-to-little 91 -> 79 mm, octave index-to-ring 70 -> 56 mm, notes on key equal or better
# (tasks/standard-bench-close-compare.json)
if 'noclose' not in os.environ.get('KEYTYR_EXP', ''):
    PLAY_ABD_DEG = {'L': [3.0, -12.0, 0.0, 6.0, 4.0], 'R': [3.0, 12.0, 0.0, -6.0, -4.0]}
# 'compact' (experiment, 2026-11-23; user: close white-key notes should be played with the hand drawn in, fingers curled,
# near the front of the keys): white keys struck 12 mm nearer the front (finger 3 was 46 mm in, at the black keys' front
# edge, for every note) and fingers 2-5 curled 5 deg more at the knuckle and 6 deg at the middle joint. choose_spots
# still slides a strike deeper when the hand is already in among the black keys.
if 'compact' in os.environ.get('KEYTYR_EXP', ''):
    WHITE_IN_M = {1: 0.020, 2: 0.032, 3: 0.034, 4: 0.032, 5: 0.024}
    PLAY_FLEX_DEG = {f: ([a + 5.0, b + 6.0, c] if f >= 2 else [a, b, c]) for f, (a, b, c) in PLAY_FLEX_DEG.items()}
# milder halves of 'compact' (it cost notes on key: 0.95 -> 0.91 Spirited, 0.97 -> 0.92 technique piece)
if 'shallow' in os.environ.get('KEYTYR_EXP', ''):
    WHITE_IN_M = {f: v - 0.007 for f, v in WHITE_IN_M.items()}
# 'curl' is the default since 2026-11-23 (5 windows: keys max lower on 4, finger overlap 0.17 -> 0 on the technique piece,
# notes on key equal on 3, Big Ass 0.98 -> 0.99, Spirited 0.95 -> 0.93; tasks/variant-bench-curl.json). KEYTYR_EXP=nocurl.
if 'nocurl' not in os.environ.get('KEYTYR_EXP', '') and 'compact' not in os.environ.get('KEYTYR_EXP', ''):
    PLAY_FLEX_DEG = {f: ([a + 4.0, b + 4.0, c] if f >= 2 else [a, b, c]) for f, (a, b, c) in PLAY_FLEX_DEG.items()}
# 'flat1' / 'flat2' (experiment, 2026-11-24; user: our fingers curl like claws next to Concert Creator's): fingers 2-5 rest
# with the middle joint 8 / 14 deg flatter and the end joint half that. Keep in step with gpu_refine.FLAT_PIP.
_TOKENS = motion_profile.EXP_TOKENS
BIOMECH = motion_profile.BIOMECH
# Active-playing naturalness v2 (off in classic/lookahead; individual opt-outs via KEYTYR_EXP).
PLAY_V2 = motion_profile.PLAY_V2
ROTATE_V2 = motion_profile.ROTATE_V2
TOUCH_V2 = motion_profile.TOUCH_V2
VARY_V2 = motion_profile.VARY_V2
WRIST_LEAD_V2 = motion_profile.WRIST_LEAD_V2
# V3 expressive biomechanics (off in classic/v2/lookahead; individual opt-outs via KEYTYR_EXP).
PLAY_V3 = motion_profile.PLAY_V3
CONTACT_AWARE_V3 = motion_profile.CONTACT_AWARE_V3
WEIGHT_TRANSFER_V3 = motion_profile.WEIGHT_TRANSFER_V3
INDEPENDENCE_V3 = motion_profile.INDEPENDENCE_V3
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
SINGLE_PEAK_LEAP_V41 = motion_profile.SINGLE_PEAK_LEAP_V41
CONTACT_SAFE_PREP_V41 = motion_profile.CONTACT_SAFE_PREP_V41
UNIFIED_ARTIC_V41 = motion_profile.UNIFIED_ARTIC_V41
# Plan-wrist step a (opt-in; default '0' preserves hard np.clip(wy, wy_lo_c, wy_hi_c)).
WRIST_SOFT_LIMIT = os.environ.get('KEYTYR_WRIST_SOFT_LIMIT', '0') == '1'
WRIST_SOFT_LIMIT_M = float(os.environ.get('KEYTYR_WRIST_SOFT_LIMIT_MM', '5.0')) / 1000.0
# Planning-level black-key slot coordination (opt-in; default '0' preserves baseline v2 exactly).
# Individual sub-flags enable ablation; KEYTYR_SLOT_COORD=1 turns all four parts on together.
SLOT_COORD = os.environ.get('KEYTYR_SLOT_COORD', '0') == '1'
SLOT_FRONT = SLOT_COORD or (os.environ.get('KEYTYR_SLOT_FRONT', '0') == '1')
SLOT_PREYAW = SLOT_COORD or (os.environ.get('KEYTYR_SLOT_PREYAW', '0') == '1')
SLOT_VERT = SLOT_COORD or (os.environ.get('KEYTYR_SLOT_VERT', '0') == '1')
SLOT_VELLOCK = SLOT_COORD or (os.environ.get('KEYTYR_SLOT_VELLOCK', '0') == '1')
SLOT_ANY = SLOT_PREYAW or SLOT_VERT or SLOT_VELLOCK
SLOT_FRONT_IN_M = {1: 0.026, 2: 0.032, 3: 0.034, 4: 0.032, 5: 0.026}
SLOT_VEL_W = 0.65
SLOT_CLEAR_Y_EXTRA_M = 0.0065
SLOT_WALL_PAD_M = 0.0058
# Thumb/pinky black-key Z-depth anchoring (opt-in; default '0' preserves baseline v2 exactly).
# Keeps neighbouring strikes deeper inside the keyboard around f=1/f=5 black-key presses instead
# of slamming the wrist 40-50 mm in and out every beat.
THUMB_BLK_ANCHOR = os.environ.get('KEYTYR_THUMB_BLK_ANCHOR', '0') == '1'
THUMB_BLK_MAX_IN_M = float(os.environ.get('KEYTYR_THUMB_BLK_MAX_IN_MM', '28.0')) / 1000.0
THUMB_BLK_W_F1 = float(os.environ.get('KEYTYR_THUMB_BLK_W_F1', '3.5'))
THUMB_BLK_W_F5 = float(os.environ.get('KEYTYR_THUMB_BLK_W_F5', '2.4'))
THUMB_BLK_WIN_S = float(os.environ.get('KEYTYR_THUMB_BLK_WIN_S', '0.48'))
# Deterministic phrase-arc dynamic variation (opt-in; default '0' preserves baseline v2 exactly).
# Varies cushion depth, wrist breath, and flex across repeated bars without random jitter.
PHRASE_DYN = os.environ.get('KEYTYR_PHRASE_DYN', '0') == '1'
# Prevent pedal early-release from cutting across intervening note groups or lifting chord fingers
# in empty air >0.34 s before the next strike (opt-in; default '0' preserves baseline v2 exactly).
CALM_CHORD_KEEP = os.environ.get('KEYTYR_CALM_CHORD_KEEP', '0') == '1'
# Phrase-level coupled torso -> shoulder -> elbow -> forearm planning before Stage-1 IK (opt-in; default '0').
ARM_PLAN = os.environ.get('KEYTYR_ARM_PLAN', '0') == '1'
# V5 — Natural Hand Planning (opt-in via KEYTYR_HAND_ENGINE=v5; modular flags for clean ablations).
PLAY_V5 = motion_profile.PLAY_V5
PHRASE_PLAN_V5 = motion_profile.PHRASE_PLAN_V5
ADAPT_DEPTH_V5 = motion_profile.ADAPT_DEPTH_V5
ARTIC_MEMORY_V5 = motion_profile.ARTIC_MEMORY_V5
PRED_CLEAR_V5 = motion_profile.PRED_CLEAR_V5
ANTI_SCISSOR_V5 = motion_profile.ANTI_SCISSOR_V5
FLAT_PIP = motion_profile.FLAT_PIP
if FLAT_PIP:
    PLAY_FLEX_DEG = {f: ([a, b - FLAT_PIP, c - FLAT_PIP / 2] if f >= 2 else [a, b, c]) for f, (a, b, c) in PLAY_FLEX_DEG.items()}
# 'lowhand' (experiment, 2026-11-24): the wrist rides LOW_HAND_M lower (baseline and floor), so pressing fingers need less
# knuckle bend to reach (Fujii 70.27 s left index: knuckle 42 deg from a wrist 28-37 mm over the white keys; Concert
# Creator's hands lie lower and flatter). Keep in step with gpu_refine.LOW_HAND_MM.
# 'together' (default since 2026-11-25, off: 'notogether'): idle fingers fold closer (home tip gaps toward ~18-20 mm). Keep
# in step with gpu_refine.TOGETHER (REST_ABD_DEG).
if 'notogether' not in _TOKENS:   # DEFAULT since 2026-11-25 (see gpu_refine.TOGETHER)
    PLAY_ABD_DEG = (
        {'L': [3.0, -13.0, 0.0, 8.5, 8.5], 'R': [3.0, 13.0, 0.0, -8.5, -8.5]}
        if PLAY_V2 else
        {'L': [3.0, -18.0, 0.0, 10.0, 9.0], 'R': [3.0, 18.0, 0.0, -10.0, -9.0]}
    )
if PLAY_V2 and 'compact' not in _TOKENS and 'shallow' not in _TOKENS:
    # Play white keys 4 mm nearer the front landing zone so middle/ring fingers aren't shoved unnecessarily into black-key slots;
    # choose_spots still glides smoothly deeper whenever a black key is in the musical neighbourhood.
    WHITE_IN_M = {1: 0.026, 2: 0.040, 3: 0.042, 4: 0.040, 5: 0.031}
    REACH_X_M = 0.0095
LOW_HAND_M = 0.008 if 'lowhand' in _TOKENS else (0.004 if 'lowhand1' in _TOKENS else 0.0)   # lowhand1: milder (tech within 0.96 -> 0.89 with 8 mm)
WRIST_BASE_Y_M -= LOW_HAND_M
# Keep 'steep' and 'wristh' ON in gpu_refine so fingers never hook/stab straight down; only 'lift' is set by choreography.
STYLE_RULES_OFF = ('lift',)
NEIGHBOUR = 0.30               # modest resting neighbour following without pulling idle fingers into chatter
# opt-in experiments (2026-11-23, user: octave hops shoot straight, idle fingers sit spread / sunk between black keys).
# KEYTYR_EXP=arc,... ; empty = the standard engine unchanged. Compared with tasks/technique-measure.py before adoption.
EXP = set(motion_profile.EXP_TOKENS)
PEDAL_MOVE_M = 0.030            # under the pedal a hand move this wide already gets a calm, early trip
HOLD_REACH_M = 0.055            # a held finger lets go (pedal keeps the sound) when a new strike needs the hand this much further
HANDS_CLEAR_M = 0.020           # planned gap between the two hands' home-pose outlines (sideways)
DEG = np.pi / 180
S_ = solver.smoothstep


def load_source(path):
    """Read either a .mid/.midi file (via midi_io) or an export .json file."""
    if str(path).lower().endswith(('.mid', '.midi')):
        import midi_io
        ns, ps, info = midi_io.read_midi(path)
        advisories = []
        ns = midi_io.piano_strikes(ns)
        out_notes = source_notes(midi_io.trim_restrikes(ns), advisories=advisories)
        dur = info['durationS'] + 2.0
        return {'t0': 0.0, 'fps': FPS, 'frames': int(round(dur * FPS)), 'notes': out_notes,
                'advisories': advisories,
                'pedals': [[p['t'], p['controller'], p['value'], p['channel']] for p in ps]}
    raw = json.load(open(path))
    # Support .motion.json strictly as a note-only source (discarding ALL hand frames and finger assignments)
    if 'frameCount' in raw and raw.get('notes') and 'on' in raw['notes'][0]:
        assign = raw.get('assignments', {})
        t0 = float(raw.get('t0', 0.0))
        out_notes = []
        for n in raw['notes']:
            vel = n.get('velocity', 0.7)
            vel_127 = int(round(vel * 127)) if vel <= 1.0 else int(round(vel))
            item = {'pitch': int(n['pitch']), 'channel': n.get('channel', 0), 'start': float(n['on']), 'end': float(n['off']), 'velocity': max(1, min(127, vel_127))}
            hand_l = assign.get(n.get('id', ''), {}).get('hand')
            if hand_l in ('L', 'R'):
                item['lockedHand'] = hand_l
            out_notes.append(item)
        pedals = [[float(p['t']), int(p.get('controller', 64)), int(p.get('value', 0)), p.get('channel', 0)] for p in raw.get('pedals', []) if isinstance(p, dict)]
        fps_in = round(1.0 / raw['step']) if raw.get('step') else FPS
        return {'t0': t0, 'fps': fps_in, 'frames': int(raw['frameCount']), 'notes': out_notes, 'pedals': pedals}
    return raw


def read_notes(src, start, end):
    d = load_source(src) if isinstance(src, str) else src
    t0 = d.get('t0', 0.0) + start
    min_s = 0.0 if start == 0.0 else 0.15
    out = []
    for n in sorted(d['notes'], key=lambda n: (n['start'], n['pitch'])):
        s = n['start'] - t0
        if min_s <= s < end - start - 0.05:
            item = {
                'pitch': n['pitch'], 'channel': n.get('channel', 0),
                'start': s, 'end': min(n['end'] - t0, end - start - 0.05),
                'soundStart': float(n.get('soundStart', n['start'])) - t0,
                'soundEnd': min(float(n.get('soundEnd', n['end'])) - t0, end - start - 0.05),
                'velocity': n['velocity'],
            }
            if n.get('lockedHand') in ('L', 'R'):
                item['lockedHand'] = n['lockedHand']
            if 'handLockSource' in n:
                item['handLockSource'] = n['handLockSource']
            out.append(item)
    return out


def is_black(k):
    return (k + 9) % 12 in (1, 3, 6, 8, 10)


def spot(kb, k, f, world_z=None):
    """World contact spot (pad's lowest point) on key k for finger f, key at rest. world_z: wanted depth (clipped to the
    key's front or rear contact region); default = the finger's usual spot."""
    lo, hi = kb.region_lo[k], kb.region_hi[k]
    R, o = kb.frame(k, 0.0)
    if world_z is None:
        front = o[2] + hi[2] + 0.012                       # the contact region ends 12 mm inside the key's front edge
        world_z = front - (BLACK_IN_M if is_black(k) else WHITE_IN_M[f])
    z_loc = world_z - o[2]
    if f >= 2 and kb.two[k] and z_loc < lo[2] - 0.004:
        lo2, hi2 = kb.region2_lo[k], kb.region2_hi[k]
        max_slot_in = 0.015 if PLAY_V2 else 0.028
        z = np.clip(z_loc, max(lo2[2] + 0.004, hi2[2] - max_slot_in), hi2[2] - 0.004)
        return o + R @ np.array([0.5 * (lo2[0] + hi2[0]), lo2[1], z])
    z = np.clip(z_loc, lo[2] + 0.004, hi[2] - 0.004)
    return o + R @ np.array([0.5 * (lo[0] + hi[0]), lo[1], z])


def _adj_black_walls(kb, k):
    """Return (lo_x, hi_x) inner-face X bounds (m) of adjacent black keys at black-key top height."""
    lo_x = float(kb.rest_pos[k - 1, 0] + kb.prim_top[k - 1, 0]) if (k - 1 >= 0 and not kb.white[k - 1]) else -1e3
    hi_x = float(kb.rest_pos[k + 1, 0] - kb.prim_top[k + 1, 0]) if (k + 1 < 88 and not kb.white[k + 1]) else 1e3
    return lo_x, hi_x


def _is_dga_key(k):
    return ((int(k) + 21) % 12) in (2, 7, 9)


def _slot_press_ids(sch, kb, side, SP):
    """Identify white-key presses (f >= 2) whose chosen spot sits near/inside a black-key slot."""
    black_front_z = float(np.median([kb.rest_pos[k, 2] + kb.prim_c[k, 0, 2] + kb.prim_h[k, 0, 2] for k in (40, 42, 45)]))
    out = {}
    for f in range(2, 6):
        for e in sch.finger[side][f]:
            k = int(e['key'])
            if is_black(k) or e['id'] not in SP:
                continue
            sp_z = float(SP[e['id']][2])
            dga = _is_dga_key(k)
            thresh_z = black_front_z + (0.020 if dga else 0.016)
            if sp_z < thresh_z:
                lo_x, hi_x = _adj_black_walls(kb, k)
                out[e['id']] = (lo_x, hi_x, dga)
    return out


def _build_slot_plan(sch, kb, side, off, times, SP):
    """Build per-frame slot locks, conflict relaxation, steady yaw/dev masks, and wall bounds."""
    nf = len(times)
    slot_ids = _slot_press_ids(sch, kb, side, SP)
    slot_lock = np.zeros(nf, dtype=float)
    slot_yaw_lock = np.zeros(nf, dtype=float)
    slot_f_w = np.zeros((nf, 4), dtype=float)
    slot_walls = np.zeros((nf, 4, 2), dtype=float)
    slot_walls[:, :, 0] = -1e3
    slot_walls[:, :, 1] = 1e3
    slot_knots = []
    if not slot_ids:
        return {
            'slot_ids': slot_ids, 'slot_lock': slot_lock, 'slot_yaw_lock': slot_yaw_lock,
            'slot_f_w': slot_f_w, 'slot_walls': slot_walls, 'slot_knots': slot_knots,
        }
    all_ev = [(e, f) for f in range(1, 6) for e in sch.finger[side][f] if e['id'] in SP]
    base_span = max(abs(off[4, 0] - off[0, 0]), 0.08)

    def _need_x(e_, f_, tr):
        xs_near = [SP[m['id']][0] for m, _ in all_ev if m['on'] <= tr + 0.18 and m['off'] >= tr - 0.18]
        span_x = (max(xs_near) - min(xs_near)) if len(xs_near) >= 2 else 0.0
        sc_x = float(np.clip(span_x / base_span, 1.0, 1.72))
        return float(SP[e_['id']][0] - off[f_ - 1, 0] * sc_x)

    black_top = float(np.median([spot(kb, k, 3)[1] for k in (40, 42, 45)]))
    for e, f in all_ev:
        if e['id'] not in slot_ids:
            continue
        lo_x, hi_x, dga = slot_ids[e['id']]
        nx_e = _need_x(e, f, e['on'])
        nz_e = float(SP[e['id']][2] - off[f - 1, 2])
        # Relax slot wrist lock smoothly whenever other fingers' overlapping OR rapid sequential notes require travel.
        relax = 1.0
        for o, fo in all_ev:
            if fo == f:
                continue
            if o['on'] <= e['off'] + 0.04 and o['off'] >= e['touch'] - 0.04:
                req_dx = abs(_need_x(o, fo, max(e['on'], o['on'])) - nx_e)
                if req_dx > 0.016:
                    rel_o = 1.0 - 0.94 * float(S_((req_dx - 0.016) / 0.030))
                    relax = min(relax, rel_o)
            else:
                dt_gap = max(float(o['on']) - float(e['off']), float(e['on']) - float(o['off']), 0.0)
                dt_on = abs(float(o['on']) - float(e['on']))
                if dt_gap <= 0.14 and dt_on >= 0.02:
                    req_vx = abs(_need_x(o, fo, float(o['on'])) - nx_e) / max(0.045, dt_on)
                    if req_vx > 0.12:
                        rel_v = 1.0 - float(S_((req_vx - 0.12) / 0.18))
                        relax = min(relax, rel_v)
        strength = (1.0 if dga else 0.78) * relax
        t_in = float(e['touch']) - 0.030
        t_out = float(e['off']) + 0.030
        a, b = times.searchsorted([t_in - 0.035, t_out + 0.035])
        if b > a:
            ts = times[a:b]
            env = S_((ts - (t_in - 0.035)) / 0.035) * (1.0 - S_((ts - t_out) / 0.035))
            slot_lock[a:b] = np.maximum(slot_lock[a:b], strength * env)
            slot_yaw_lock[a:b] = np.maximum(slot_yaw_lock[a:b], (0.90 if dga else 0.70) * relax * env)
        # Finger wall clearance guard applies when uncontested (relaxes smoothly on wide chords & rapid arpeggios).
        af, bf = times.searchsorted([float(e['touch']) - 0.025, float(e['off']) + 0.040])
        if bf > af:
            fk = f - 2
            tsf = times[af:bf]
            fw = S_((tsf - (float(e['touch']) - 0.025)) / 0.025) * (1.0 - S_((tsf - (float(e['off']) + 0.012)) / 0.028))
            fw = fw * relax
            upd = fw > slot_f_w[af:bf, fk]
            if upd.any():
                idx_u = np.flatnonzero(upd) + af
                slot_f_w[idx_u, fk] = fw[upd]
                slot_walls[idx_u, fk, 0] = lo_x
                slot_walls[idx_u, fk, 1] = hi_x
        slot_knots.append({
            'id': e['id'], 'f': f, 'touch': float(e['touch']), 'on': float(e['on']), 'off': float(e['off']),
            'need_x': nx_e, 'need_z': nz_e, 'relax': relax, 'dga': dga, 'black_top': black_top,
        })
    return {
        'slot_ids': slot_ids, 'slot_lock': slot_lock, 'slot_yaw_lock': slot_yaw_lock,
        'slot_f_w': slot_f_w, 'slot_walls': slot_walls, 'slot_knots': slot_knots,
        'black_top': black_top,
    }


def _slice_slot_plan(sp, a, b):
    if sp is None:
        return None
    return {
        'slot_lock': sp['slot_lock'][a:b],
        'slot_yaw_lock': sp['slot_yaw_lock'][a:b],
        'slot_f_w': sp['slot_f_w'][a:b],
        'slot_walls': sp['slot_walls'][a:b],
        'black_top': sp.get('black_top', 0.0125),
    }


def choose_spots(sch, kb, side, off):
    """-> {note id: world spot}. A key is played along a range of its length, not at one point: a white key is struck
    further in when the hand is already in among the black keys, so the hand does not pump in and out."""
    ev = [(e, f) for f in range(1, 6) for e in sch.finger[side][f]]
    if not ev:
        return {}
    if SLOT_FRONT:
        # Compute baseline v2 spots first; SLOT_COORD only pulls unneeded white keys forward toward the front
        # and NEVER pushes any note deeper into a black-key gap than v2 already requires.
        t_v2 = np.array([e['on'] for e, _ in ev])
        base_v2 = np.array([spot(kb, e['key'], f) for e, f in ev])
        need_v2 = base_v2[:, 2] - np.array([off[f - 1, 2] for _, f in ev])
        w_blk_v2 = 1.65 if PLAY_V2 else 2.0
        win_v2 = 0.52 if PLAY_V2 else SPOT_WIN_S
        w_v2 = np.array([w_blk_v2 if is_black(e['key']) else 1.0 for e, _ in ev])
        a_v2 = np.exp(-((t_v2[:, None] - t_v2[None]) / win_v2) ** 2) * w_v2[None]
        hand_v2 = (a_v2 @ need_v2) / a_v2.sum(1)
        v2_spots = []
        for i, (e, f) in enumerate(ev):
            want = spot(kb, e['key'], f, hand_v2[i] + off[f - 1, 2])
            blended_z = float(base_v2[i, 2] + SPOT_FOLLOW * (want[2] - base_v2[i, 2]))
            v2_spots.append(spot(kb, e['key'], f, blended_z))
        v2_spots = np.asarray(v2_spots, dtype=float)
        front_edge = float(np.median([kb.rest_pos[k, 2] + kb.region_hi[k, 2] + 0.012 for k in (39, 41, 43)]))
        blk_ev = [(e, f, v2_spots[i]) for i, (e, f) in enumerate(ev) if is_black(int(e['key']))]
        out = {}
        for i, (e, f) in enumerate(ev):
            k = int(e['key'])
            v2_z = float(v2_spots[i, 2])
            if is_black(k) or f == 1:
                out[e['id']] = v2_spots[i]
                continue
            front_z = float(spot(kb, k, f, front_edge - SLOT_FRONT_IN_M[f])[2])
            if not blk_ev:
                out[e['id']] = spot(kb, k, f, max(v2_z, front_z))
                continue
            ex = float(v2_spots[i, 0])
            sim_w = 0.0
            seq_w = 0.0
            for o, fo, osp in blk_ev:
                dx_bo = abs(float(osp[0]) - ex)
                ov_lo = max(float(e['on']) - 0.05, float(o['on']))
                ov_hi = min(float(e['off']) + 0.05, float(o['off']))
                if ov_hi > ov_lo and dx_bo <= 0.145:
                    sim_w = 1.0
                    break
                gap = max(float(o['on']) - float(e['off']), float(e['on']) - float(o['off']), 0.0)
                if gap <= 0.18 and dx_bo <= 0.085:
                    seq_w = max(seq_w, float(np.exp(-((gap / 0.12) ** 2))))
            if sim_w >= 1.0:
                out[e['id']] = v2_spots[i]
            else:
                # Pull forward smoothly toward the open front zone when no simultaneous black key demands the slot.
                keep_blk = min(1.0, seq_w * 0.85)
                target_z = front_z + keep_blk * (min(front_z, v2_z) - front_z)
                out[e['id']] = spot(kb, k, f, max(v2_z, target_z))
        return out
    if THUMB_BLK_ANCHOR:
        t = np.array([e['on'] for e, _ in ev])
        base = np.array([spot(kb, e['key'], f) for e, f in ev])
        need = base[:, 2] - np.array([off[f - 1, 2] for _, f in ev])
        f_arr = np.array([f for _, f in ev])
        is_blk = np.array([is_black(e['key']) for e, _ in ev])
        is_tb = is_blk & ((f_arr == 1) | (f_arr == 5))
        w_blk_v2 = 1.65 if PLAY_V2 else 2.0
        win_v2 = 0.52 if PLAY_V2 else SPOT_WIN_S
        w_v2 = np.where(is_blk, w_blk_v2, 1.0)
        a_v2 = np.exp(-((t[:, None] - t[None]) / win_v2) ** 2) * w_v2[None]
        hand_v2 = (a_v2 @ need) / a_v2.sum(1)
        if not is_tb.any():
            hand = hand_v2
            tb_prox = np.zeros(len(ev))
        else:
            win_tb = THUMB_BLK_WIN_S
            w_tb = w_v2.copy()
            w_tb[is_blk & (f_arr == 1)] = THUMB_BLK_W_F1
            w_tb[is_blk & (f_arr == 5)] = THUMB_BLK_W_F5
            a_tb_g = np.exp(-((t[:, None] - t[None]) / win_tb) ** 2)
            a_new = a_tb_g * w_tb[None]
            hand_new = (a_new @ need) / a_new.sum(1)
            tb_prox = a_tb_g[:, is_tb].max(axis=1)
            hand = hand_v2 + tb_prox * (hand_new - hand_v2)
        base_in = 0.015 if PLAY_V2 else 0.028
        max_in = THUMB_BLK_MAX_IN_M
        out = {}
        for i, (e, f) in enumerate(ev):
            k = e['key']
            follow = SPOT_FOLLOW + (1.0 - SPOT_FOLLOW) * float(tb_prox[i])
            blended_z = float(base[i, 2] + follow * ((hand[i] + off[f - 1, 2]) - base[i, 2]))
            if (not is_black(k)) and f >= 2 and kb.two[k] and tb_prox[i] > 0.05:
                lo, hi = kb.region_lo[k], kb.region_hi[k]
                R, o = kb.frame(k, 0.0)
                z_loc = blended_z - o[2]
                if z_loc < lo[2] - 0.004:
                    lo2, hi2 = kb.region2_lo[k], kb.region2_hi[k]
                    cap_in = base_in + (max_in - base_in) * float(tb_prox[i])
                    z = np.clip(z_loc, max(lo2[2] + 0.004, hi2[2] - cap_in), hi2[2] - 0.004)
                    out[e['id']] = o + R @ np.array([0.5 * (lo2[0] + hi2[0]), lo2[1], z])
                    continue
            out[e['id']] = spot(kb, k, f, blended_z)
        return out
    t = np.array([e['on'] for e, _ in ev])
    base = np.array([spot(kb, e['key'], f) for e, f in ev])
    need = base[:, 2] - np.array([off[f - 1, 2] for _, f in ev])                      # wrist depth each strike asks for
    w_blk = 1.65 if PLAY_V2 else 2.0
    win_s = 0.52 if PLAY_V2 else SPOT_WIN_S
    w = np.array([w_blk if is_black(e['key']) else 1.0 for e, _ in ev])                # black keys have little freedom
    a = np.exp(-((t[:, None] - t[None]) / win_s) ** 2) * w[None]
    hand = (a @ need) / a.sum(1)                                                      # where the hand is in depth around then
    out = {}
    for i, (e, f) in enumerate(ev):
        want = spot(kb, e['key'], f, hand[i] + off[f - 1, 2])
        blended_z = float(base[i, 2] + SPOT_FOLLOW * (want[2] - base[i, 2]))
        out[e['id']] = spot(kb, e['key'], f, blended_z)
    return out


def pianist_travel_s(d):
    """Time a pianist takes to move the hand d metres along the keys: 0.61 s for 89 mm (FurElise median, ruler/leaps.py)."""
    return float(np.clip(0.38 + 2.6 * d, 0.30, 0.90))


def early_release(notes, kb, offs, pedal_down=None, *, baked_sustain=False):
    """Single post-fingering release pass (audio soundEnd stays unchanged). Sets n['release']; -> count.

    Releases held keys when physically required (repeated same key, same finger's next note, crossed
    sequential fingers, consecutive multi-note chords, or a move exceeding HOLD_REACH_M). Additional
    V2 sustain-aware releases (chord-before-melody, slot lift, long inner hold, and chord-mate sync)
    fire only when real CC64 pedal covers the trimmed tail or `baked_sustain` is confirmed.
    (Titanic 45.2 s: L5 held E2 while 2 and 1 played B2 and E3, an octave; the hand could not reach and L2 missed by 48 mm.)"""
    need_x = lambda n: spot(kb, n['pitch'] - 21, n['finger'])[0] - offs[n['hand']][n['finger'] - 1, 0]
    count = 0
    # repeated same-key notes must visibly release and re-strike (prevents glued-down keys on fast repeats)
    by_pitch = {}
    for n in sorted((n for n in notes if n['hand'] in ('L', 'R') and n['finger']), key=lambda n: n['start']):
        by_pitch.setdefault(n['pitch'], []).append(n)
    for p_notes in by_pitch.values():
        for n, m in zip(p_notes, p_notes[1:]):
            latest = m['start'] - REPEAT_GAP_S
            if min(n['release'], n['end']) > latest:
                n['release'] = max(n['start'] + 0.035, latest); count += 1
    arp_span = fingering.ARP_SPAN
    for s in 'LR':
        hn = sorted((n for n in notes if n['hand'] == s and n['finger']), key=lambda n: n['start'])
        # Separate sequential multi-note chords cleanly so parallel dyads/chords lift as a unit
        cgroups = []
        for n in hn:
            if cgroups and n['start'] - cgroups[-1][0]['start'] < CHORD_S:
                cgroups[-1].append(n)
            else:
                cgroups.append([n])
        note_glen = {id(n): len(g) for g in cgroups for n in g}
        for gp, gn in zip(cgroups, cgroups[1:]):
            if len(gp) < 2:
                continue
            nxt_on = min(n['start'] for n in gn)
            dp_mean = abs(np.mean([n['pitch'] for n in gn]) - np.mean([n['pitch'] for n in gp]))
            if len(gn) >= 2:
                want_ch = 0.095 if dp_mean >= 2.0 else 0.070
                for n in gp:
                    if min(n['release'], n['end']) > nxt_on - want_ch:
                        n['release'] = max(n['start'] + 0.045, nxt_on - want_ch); count += 1
            elif PLAY_V2:
                # Lift a sustained block chord cleanly together before a following single note so one lingering
                # outer/black/slot finger doesn't anchor the hand and whip (only when sustained; audio unchanged).
                gp_start = min(n['start'] for n in gp)
                gp_has_blk = any(is_black(n['pitch'] - 21) for n in gp)
                gp_has_slot = any((n['finger'] in (2, 3, 4)) and ((n['pitch'] % 12) in (2, 7, 9)) for n in gp)
                gn_white = not is_black(gn[0]['pitch'] - 21)
                if nxt_on - gp_start >= 0.25 and (dp_mean >= 2.0 or (gp_has_blk and gn_white)):
                    want_ch = 0.115 if (gp_has_blk and gp_has_slot and dp_mean >= 2.0) else 0.095
                    to_trim = [n for n in gp if min(n['release'], n['end']) > nxt_on - want_ch]
                    if to_trim and all(
                        has_sustain(max(n['start'] + 0.080, nxt_on - want_ch), min(n['release'], n['end']),
                                    n.get('channel', 0), pedal_down=pedal_down, baked_sustain=baked_sustain)
                        for n in to_trim
                    ):
                        for n in to_trim:
                            n['release'] = max(n['start'] + 0.080, nxt_on - want_ch); count += 1
        for i, n in enumerate(hn):
            hold = min(n['release'], n['end'])
            is_slot_n = (n['finger'] in (2, 3, 4)) and ((n['pitch'] % 12) in (2, 7, 9))
            for m in hn[i + 1:]:
                if m['start'] >= hold + 0.24:
                    break
                dx = abs(need_x(m) - need_x(n))
                pedalled = pedal_down is not None and pedal_down(max(n['start'] + 0.12, m['start'] - pianist_travel_s(dx)), hold, n.get('channel', 0))
                if PLAY_V2 and m['start'] - n['start'] >= 0.14 and m['finger'] != n['finger']:
                    latest = max(n['start'] + (0.14 if is_slot_n else 0.16), m['start'] - 0.095)
                    if latest < hold and has_sustain(latest, hold, n.get('channel', 0),
                                                     pedal_down=pedal_down, baked_sustain=baked_sustain):
                        # Lift a sustained finger inside a narrow black-key slot (D/G/A) or a long sustained inner finger
                        # cleanly BEFORE another note shifts the hand laterally (eliminates slot-stuck hand sway; audio unchanged).
                        slot_pull = is_slot_n and dx > 0.022
                        baked_inner = (
                            (n['finger'] in (2, 3, 4))
                            and (hold - n['start'] >= 0.48)
                            and (m['start'] - n['start'] >= 0.18)
                            and (dx > 0.028 or (abs(m['pitch'] - n['pitch']) <= 2 and m['start'] < hold - 0.10))
                        )
                        if slot_pull or baked_inner:
                            n['release'] = hold = latest
                            count += 1
                            continue
                span_tbl = fingering.SPAN if pedalled else arp_span
                if (note_glen.get(id(n), 1) == 1 and note_glen.get(id(m), 1) == 1
                        and n['finger'] != m['finger']
                        and abs(m['pitch'] - n['pitch']) <= span_tbl[min(n['finger'], m['finger']) * 10 + max(n['finger'], m['finger'])]):
                    continue
                if m['start'] - n['start'] > CHORD_S and dx > (PEDAL_MOVE_M if pedalled else HOLD_REACH_M):
                    base_travel = float(np.clip(0.09 + 0.95 * max(0.0, dx - HOLD_REACH_M), LEAD_MIN_S, 0.22))
                    latest = max(n['start'] + 0.045, m['start'] - base_travel)
                    # under the pedal the sound rings anyway: a pianist lets go earlier and travels calmly over the
                    # keys, while never holding longer than the physical unpedalled reach limit allows
                    calm = max(base_travel, pianist_travel_s(dx))
                    if CALM_CHORD_KEEP:
                        intervening = any(x['start'] > n['start'] + CHORD_S and x['start'] < m['start'] - CHORD_S for x in hn)
                        calm = base_travel if intervening else min(calm, 0.34)
                    if pedal_down is not None and pedal_down(max(n['start'] + 0.12, m['start'] - calm), hold, n.get('channel', 0)):
                        latest = min(latest, max(n['start'] + 0.12, m['start'] - calm))
                    if latest < hold:
                        n['release'] = hold = latest
                        count += 1
        # the same finger's next note: let go early enough to glide there (45.2 s: L2 held B2 to 46.61 and had E3 at
        # 46.63, 71 mm away; the glide left the held key and the contact error was 46 mm)
        for f in range(1, 6):
            fn = [n for n in hn if n['finger'] == f]
            for n, m in zip(fn, fn[1:]):
                latest = m['start'] - LEAD_MIN_S - 0.035
                if min(n['release'], n['end']) > latest:
                    min_h = 0.020 if (m['start'] - n['start']) < 0.09 else 0.045
                    n['release'] = max(n['start'] + min_h, min(latest, m['start'] - 0.025)); count += 1
        # crossed sequential notes: physically release n just before m lands so fingers never tangle mid-hold
        m_dir = -1.0 if s == 'L' else 1.0
        for i, n in enumerate(hn):
            hold_n = min(n['release'], n['end'])
            for m in hn[i + 1:]:
                if m['start'] > hold_n + 0.12:
                    break
                dt_m = m['start'] - n['start']
                if dt_m <= CHORD_S or m['finger'] == n['finger']:
                    continue
                if (m_dir * (m['pitch'] - n['pitch'])) * (m['finger'] - n['finger']) < 0:
                    gap_c = 0.055 if (abs(m['pitch'] - n['pitch']) >= 3 or 1 not in (n['finger'], m['finger'])) else 0.025
                    latest = m['start'] - gap_c
                    if min(n['release'], n['end']) > latest:
                        n['release'] = max(n['start'] + 0.045, latest)
                        hold_n = min(n['release'], n['end'])
                        count += 1
                    break
        if PLAY_V2:
            # Sync chord-mate releases before a far leap (>120 mm) so one closer finger doesn't drag behind (e.g. Fujii L 135.64s).
            for gp, gn in zip(cgroups, cgroups[1:]):
                if len(gp) < 2:
                    continue
                nxt_on = min(n['start'] for n in gn)
                max_dx = max(abs(need_x(m) - need_x(n)) for n in gp for m in gn)
                if max_dx < 0.12:
                    continue
                rels = [min(n['release'], n['end']) for n in gp]
                r_min = min(rels)
                if r_min < nxt_on - 0.12 and max(rels) > r_min + 0.04:
                    for n in gp:
                        hold_cur = min(n['release'], n['end'])
                        target_r = max(n['start'] + 0.060, r_min + 0.025)
                        if hold_cur > target_r and (
                            any(abs(need_x(m) - need_x(n)) > HOLD_REACH_M for m in gn)
                            or has_sustain(target_r, hold_cur, n.get('channel', 0),
                                           pedal_down=pedal_down, baked_sustain=baked_sustain)
                        ):
                            n['release'] = target_r; count += 1
    return count


def _ballistic_arc(n):
    """Asymmetric C^2-smooth pianist lift envelope: brisk buoyant rise (~43%), silky cushioned descent."""
    if n < 2:
        return np.zeros(n)
    s = np.linspace(0.0, 1.0, n)
    return 119.0063 * (s ** 3) * ((1.0 - s) ** 4)


def _last_held(held_any, i0, i1):
    """Frames from i0 to the end of the last held frame in [i0, i1] (0 when nothing is held)."""
    h = np.nonzero(held_any[i0:i1 + 1])[0]
    return int(h[-1]) + 1 if len(h) else 0


def rest_height(kb, off, pad_c):
    """-> resting pad-centre heights (5,), grounded wrist height that puts the hand in a natural pianist arch."""
    white_top = float(np.median([spot(kb, k, 3)[1] for k in (39, 41, 43)]))
    wrist_y = white_top + WRIST_BASE_Y_M
    rest_y = np.maximum(white_top + pad_c + 0.005, wrist_y + off[:, 1])
    return rest_y, float(wrist_y)


def _detect_thumb_crossings(sch, side):
    """Detect thumb-under and pivot-over transitions between thumb (1) and fingers 2-4."""
    sgn = -1.0 if side == 'L' else 1.0
    t_evs = sch.finger[side][1]
    o_evs = [eb for fb in (2, 3, 4) for eb in sch.finger[side][fb]]
    out = []
    for ea in t_evs:
        for eb in o_evs:
            dk = sgn * (ea['key'] - eb['key'])
            if not (0 < dk <= 9):
                continue
            gap_under = ea['touch'] - eb['end']
            gap_over = eb['touch'] - ea['end']
            if 0.02 <= (ea['on'] - eb['on']) <= 0.50 and -0.06 <= gap_under <= 0.35:
                out.append({
                    't_prev': eb['end'], 't_next': ea['touch'],
                    't_mid': 0.5 * (eb['end'] + ea['touch']),
                    'kind': 'under', 'dk': float(dk),
                })
            elif 0.02 <= (eb['on'] - ea['on']) <= 0.50 and -0.06 <= gap_over <= 0.35:
                out.append({
                    't_prev': ea['end'], 't_next': eb['touch'],
                    't_mid': 0.5 * (ea['end'] + eb['touch']),
                    'kind': 'over', 'dk': float(dk),
                })
    return out


def _crossing_roll_wave(sch, side, times):
    """Anticipatory forearm supination on thumb-under and gentle pronation on pivot-over (radians)."""
    wave = np.zeros(len(times))
    sgn = -1.0 if side == 'L' else 1.0
    for c in _detect_thumb_crossings(sch, side):
        sc = float(np.clip(c['dk'] / 5.0, 0.5, 1.0))
        if c['kind'] == 'under':
            env = np.exp(-0.5 * ((times - (c['t_next'] - 0.090)) / 0.065) ** 2)
            wave += (-sgn * 5.0 * DEG * sc) * env
        else:
            env = np.exp(-0.5 * ((times - (c['t_next'] - 0.075)) / 0.065) ** 2)
            wave += (sgn * 3.5 * DEG * sc) * env
    return wave


def _build_phrase(sch, side, vel):
    """Per-note phrasing metadata (shared with hand_expression), dynamic score [0,1], and deterministic seed."""
    from hand_expression import hand_seed, note_phrasing
    vel = vel or {}
    ev_in = []
    for f in range(1, 6):
        for e in sch.finger[side][f]:
            ev_in.append({
                'id': e['id'], 'on': float(e['on']), 'off': float(e['off']),
                'key': int(e['key']), 'f': f,
                'v': float(vel.get(e['id'], e.get('velocity', 0.5))),
            })
    by_id, dynamic = note_phrasing(ev_in)
    return by_id, dynamic, hand_seed(ev_in, side)


def contact_quiet_scale(held_env, multi_env=None):
    """Smooth attenuation factor in [0.20, 1.0] that calms decorative waves while fingertips contact keys."""
    h = np.clip(np.asarray(held_env, dtype=float), 0.0, 1.0)
    h_s = h * h * (3.0 - 2.0 * h)
    scale = 1.0 - 0.72 * h_s
    if multi_env is not None:
        m = np.clip(np.asarray(multi_env, dtype=float), 0.0, 1.0)
        m_s = m * m * (3.0 - 2.0 * m)
        scale = scale * (1.0 - 0.28 * m_s)
    return scale


def _strike_group_summary(sch, side, SP, ph_map):
    """Build time-ordered strike groups with mean spot x, span, count, max_off, and relative energy."""
    ev = sorted(((e, f) for f in range(1, 6) for e in sch.finger[side][f] if e['id'] in SP), key=lambda a: a[0]['on'])
    groups = []
    for e, _ in ev:
        x_e = float(SP[e['id']][0])
        er = float(ph_map.get(e['id'], {}).get('e_rel', 0.5))
        if groups and e['on'] - groups[-1]['t'] < CHORD_S:
            groups[-1]['xs'].append(x_e)
            groups[-1]['e_rel'] = max(groups[-1]['e_rel'], er)
            groups[-1]['max_off'] = max(groups[-1]['max_off'], float(e['off']))
        else:
            groups.append({'t': float(e['on']), 'xs': [x_e], 'e_rel': er, 'max_off': float(e['off'])})
    for grp in groups:
        xs = grp['xs']
        grp['x'] = float(np.mean(xs))
        grp['span'] = float(max(xs) - min(xs))
        grp['n'] = len(xs)
    return groups


def _c2_asym_gaussian(t, center, sig_pre, sig_post):
    """C^3-continuous asymmetric bell centered near `center`, smoothly transitioning sig_pre -> sig_post."""
    w = max(0.025, 0.75 * min(sig_pre, sig_post))
    u = np.clip((t - (center - w)) / (2.0 * w), 0.0, 1.0)
    s7 = (u ** 4) * (35.0 - 84.0 * u + 70.0 * u * u - 20.0 * (u ** 3))
    sig = sig_pre + (sig_post - sig_pre) * s7
    return np.exp(-0.5 * ((t - center) / sig) ** 2)


def classify_articulation(legato, dur, loud, space, n_strike):
    """Classify a strike/note into continuous [0, 1] scores: (lyrical, staccato, accent, chord_w, soft_w)."""
    leg = float(np.clip(legato, 0.0, 1.0))
    stac = float(np.clip((0.40 - leg) / 0.40, 0.0, 1.0)) * float(np.clip((0.23 - dur) / 0.14, 0.22, 1.0))
    accent = float(np.clip((loud - 0.52) / 0.48, 0.0, 1.0)) * (0.50 + 0.50 * float(np.clip(space, 0.0, 1.0)))
    chord_w = float(np.clip((n_strike - 1) / 2.0, 0.0, 1.0))
    if n_strike >= 2:
        accent = max(accent, 0.35 * chord_w * (0.45 + 0.55 * loud))
    lyrical = leg * (1.0 - 0.62 * accent) * (1.0 - 0.35 * chord_w)
    soft_w = float(np.clip((0.42 - loud) / 0.42, 0.0, 1.0)) * (1.0 - 0.70 * chord_w)
    return lyrical, stac, accent, chord_w, soft_w


def compute_weight_transfer(times, groups):
    """Smooth legato palm weight-transfer waves across connected strike groups.

    Returns (shift_x_m, sink_y_m, shift_z_m, roll_rad) of shape (len(times),).
    FK-verified roll sign: -roll lowers +X, +roll lowers -X.
    """
    t_arr = np.asarray(times, dtype=float)
    n = len(t_arr)
    shift_x = np.zeros(n, dtype=float)
    sink_y = np.zeros(n, dtype=float)
    shift_z = np.zeros(n, dtype=float)
    roll = np.zeros(n, dtype=float)
    if n == 0 or len(groups) < 2:
        return shift_x, sink_y, shift_z, roll
    v4_wx = WEIGHT_XFER_V4
    rs = STYLE_V4['roll'] if v4_wx else 1.0
    max_gap = 0.15 if v4_wx else 0.09
    for k in range(1, len(groups)):
        ga, gb = groups[k - 1], groups[k]
        t_b = float(gb['t'])
        dt = t_b - float(ga['t'])
        gap = t_b - float(ga.get('max_off', ga['t']))
        dx = float(gb['x']) - float(ga['x'])
        if gap > max_gap or dt < 0.055 or dt > 1.35 or not (0.008 <= abs(dx) <= 0.16):
            continue
        leg_w = float(S_((max_gap - gap) / (0.14 if v4_wx else 0.10)))
        if leg_w <= 1e-4:
            continue
        d_dir = 1.0 if dx > 0 else -1.0
        n_b = int(gb.get('n', 1))
        span_b = float(gb.get('span', 0.0))
        ch_lo = 0.08 if (v4_wx and SPAN_SAFE_V41) else (0.30 if v4_wx else 0.25)
        chord_sc = 1.0 if n_b == 1 else float(np.clip(1.0 - span_b / (0.11 if v4_wx else 0.09), ch_lo, 0.85 if v4_wx else 0.80))
        span_w = float(np.tanh(abs(dx) / 0.045))
        dyn_w = (0.72 + 0.45 * max(float(ga.get('e_rel', 0.5)), float(gb.get('e_rel', 0.5)))) if v4_wx else (0.70 + 0.35 * max(float(ga.get('e_rel', 0.5)), float(gb.get('e_rel', 0.5))))
        amp = leg_w * span_w * dyn_w * chord_sc
        dt_next = (float(groups[k + 1]['t']) - t_b) if k + 1 < len(groups) else max(dt, 0.28)
        sig_pre = float(np.clip(0.34 * dt, 0.036, 0.125)) if v4_wx else float(np.clip(0.32 * dt, 0.036, 0.115))
        sig_post = float(np.clip(0.34 * dt_next, 0.036, 0.130)) if v4_wx else float(np.clip(0.30 * dt_next, 0.036, 0.115))
        lead, lag = 0., .032
        if v4_wx and motion_profile.FLOW_N7:
            # Lead the wrist into connected runs. When direction reverses rapidly,
            # let the digits do more of the return instead of rocking the forearm.
            speed = float(S_((.32-dt)/.22))
            following = groups[k+1] if k+1<len(groups) else None
            turn = 0.
            if following and dt_next<.34 and following['t']-gb.get('max_off', t_b)<.09:
                turn = float(S_((.34-dt_next)/.23))*float(S_(-d_dir*(following['x']-gb['x'])/.045))
            ease = chord_sc*(1.-.45*turn)
            lead = min(.042, .18*dt)*ease
            lag = .032*(1.-.75*speed)-.5*lead
            sig_pre *= 1.+.42*ease
            sig_post *= 1.+.26*ease
            amp *= 1.-.42*turn-.12*speed
            leg_w *= 1.-.38*turn
        env = _c2_asym_gaussian(t_arr, t_b-lead, sig_pre, sig_post)
        roll_env = _c2_asym_gaussian(t_arr, t_b+lag, sig_pre, sig_post)
        if v4_wx:
            wide_hop_damp = (1.0 - 0.28 * float(S_((abs(dx) - 0.135) / 0.055))) if SPAN_SAFE_V41 else 1.0
            roll += (-d_dir * 8.8 * rs * DEG * amp * wide_hop_damp) * roll_env
            sink_y += (-0.0052 * rs * amp) * env
            shift_z += (-0.0040 * rs * amp) * env
            shift_x += (float(np.clip(0.11 * dx * rs, -0.011 * rs, 0.011 * rs)) * leg_w * chord_sc) * env
        else:
            roll += (-d_dir * 3.6 * DEG * amp) * roll_env
            sink_y += (-0.0022 * amp) * env
            shift_z += (-0.0018 * amp) * env
            shift_x += (float(np.clip(0.06 * dx, -0.005, 0.005)) * leg_w * chord_sc) * env
    if v4_wx:
        x_cap = 0.0125 * min(rs, 1.35)
        y_cap = 0.0068 * min(rs, 1.35)
        z_cap = 0.0050 * min(rs, 1.35)
        r_cap = (15.5 * min(rs, 1.38)) * DEG
        return (
            x_cap * np.tanh(shift_x / x_cap),
            -y_cap * np.tanh((-sink_y) / y_cap),
            -z_cap * np.tanh((-shift_z) / z_cap),
            r_cap * np.tanh(roll / r_cap),
        )
    return (
        0.0055 * np.tanh(shift_x / 0.0055),
        -0.0032 * np.tanh((-sink_y) / 0.0032),
        -0.0025 * np.tanh((-shift_z) / 0.0025),
        (5.5 * DEG) * np.tanh(roll / (5.5 * DEG)),
    )


def _rotation_roll_wave(sch, side, times, SP, ph_map, seed):
    """Continuous directional Taubman forearm rotation + subtle chord-voicing tilt (radians).

    FK-verified sign: +arm_roll lifts +X (lowers -X), -arm_roll lifts -X (lowers +X).
    """
    from hand_expression import organic_wave
    wave = np.zeros(len(times))
    groups = _strike_group_summary(sch, side, SP, ph_map)
    if not groups:
        return wave
    sgn = -1.0 if side == 'L' else 1.0
    v4_wx = WEIGHT_XFER_V4
    rs = STYLE_V4['roll'] if v4_wx else 1.0
    for k, grp in enumerate(groups):
        w_var = float(organic_wave(grp['t'], seed + 0.37 * k)) if VARY_V2 else 0.0
        # Voicing lean toward outer melody (R +X -> -roll) or bass (L -X -> +roll) on chords.
        span_max = (0.095 if SPAN_SAFE_V41 else 0.115) if v4_wx else 0.075
        if grp['n'] >= 2 and 0.020 <= grp['span'] < span_max:
            if v4_wx:
                lean_deg = (3.0 + 3.6 * grp['e_rel']) * rs * (1.0 + 0.22 * w_var)
                wave += (-sgn * lean_deg * DEG) * np.exp(-0.5 * ((times - grp['t']) / 0.090) ** 2)
            else:
                lean_deg = (1.4 + 1.5 * grp['e_rel']) * (1.0 + 0.22 * w_var)
                wave += (-sgn * lean_deg * DEG) * np.exp(-0.5 * ((times - grp['t']) / 0.075) ** 2)
        if k == 0:
            continue
        gp = groups[k - 1]
        dt = grp['t'] - gp['t']
        if dt < 0.045 or dt > 1.25:
            continue
        dx = grp['x'] - gp['x']
        if abs(dx) < 0.008:
            continue
        d_dir = 1.0 if dx > 0 else -1.0
        cd_lo = 0.0 if SPAN_SAFE_V41 else (0.18 if v4_wx else 0.0)
        chord_damp = (
            1.0 if grp['n'] == 1 else
            float(np.clip(1.0 - grp['span'] / (0.105 if v4_wx else 0.075), cd_lo, 0.80 if v4_wx else 0.72)) * (0.80 if (v4_wx and grp['n'] >= 3) else 0.75 if grp['n'] >= 3 else 1.0)
        )
        tempo_sc = float(np.clip((dt - 0.045) / 0.12, 0.36 if v4_wx else 0.30, 1.0)) * float(np.clip((1.25 - dt) / 0.45, 0.25, 1.0))
        dist_sc = float(np.tanh(abs(dx) / 0.040))
        if v4_wx:
            hit_deg = (6.5 + 9.2 * dist_sc) * rs * tempo_sc * chord_damp * (0.72 + 0.48 * grp['e_rel']) * (1.0 + 0.24 * w_var)
            if SPAN_SAFE_V41:
                wide_dx = float(S_((abs(dx) - 0.105) / 0.055))
                if WEIGHT_TRANSFER_V3 and wide_dx > 0.0:
                    # De-duplicate legato roll only on wide leaps/octaves so close melodies keep full forearm roll.
                    leg_pair = float(S_((0.14 - (grp['t'] - gp['max_off'])) / 0.14))
                    hit_deg *= (1.0 - 0.38 * leg_pair * wide_dx)
                hit_deg *= (1.0 - 0.26 * wide_dx)
            sig_hit = float(np.clip(0.38 * dt, 0.052, 0.155))
            wave += (-d_dir * hit_deg * DEG) * np.exp(-0.5 * ((times - (grp['t'] + 0.034)) / sig_hit) ** 2)
            if k >= 2 and (gp['x'] - groups[k - 2]['x']) * dx > 0 and dt >= 0.12:
                prep_deg = 0.48 * hit_deg
                t_prep = grp['t'] - min(0.105, 0.46 * dt)
                sig_prep = float(np.clip(0.25 * dt, 0.032, 0.078))
                wave += (d_dir * prep_deg * DEG) * np.exp(-0.5 * ((times - t_prep) / sig_prep) ** 2)
        else:
            hit_deg = (3.8 + 6.8 * dist_sc) * tempo_sc * chord_damp * (0.80 + 0.38 * grp['e_rel']) * (1.0 + 0.26 * w_var)
            if WEIGHT_TRANSFER_V3:
                # Complement continuous legato weight transfer instead of double-rolling the forearm.
                leg_pair = float(S_((0.09 - (grp['t'] - gp['max_off'])) / 0.10))
                hit_deg *= (1.0 - 0.35 * leg_pair)
            sig_hit = float(np.clip(0.36 * dt, 0.048, 0.145))
            # Peak right as weight settles into the keybed (after lateral travel finishes) so vx_sm doesn't cancel it.
            wave += (-d_dir * hit_deg * DEG) * np.exp(-0.5 * ((times - (grp['t'] + 0.036)) / sig_hit) ** 2)
            # Same-direction double rotation: brief opposite preparatory swing before throwing into the next note.
            if k >= 2 and (gp['x'] - groups[k - 2]['x']) * dx > 0 and dt >= 0.14:
                prep_deg = 0.42 * hit_deg
                t_prep = grp['t'] - min(0.095, 0.46 * dt)
                sig_prep = float(np.clip(0.24 * dt, 0.032, 0.072))
                wave += (d_dir * prep_deg * DEG) * np.exp(-0.5 * ((times - t_prep) / sig_prep) ** 2)
    lim_deg = (21.0 * min(rs, 1.32)) if v4_wx else 11.5
    return np.clip(wave, -lim_deg * DEG, lim_deg * DEG)


def _touch_pip_bias(sch, side, times, ph_map, dynamic, seed):
    """(nf, 4) rad PIP arch bias for fingers 2-5 from chord voicing, touch style, and slow variation."""
    from hand_expression import organic_wave
    nf = len(times)
    bias = np.zeros((nf, 4), dtype=float)
    v4_art = ARTICULATION_V4
    art_s = STYLE_V4['articulation'] if v4_art else 1.0
    for f in range(2, 6):
        fk = f - 2
        for e in sch.finger[side][f]:
            pm = ph_map.get(e['id'])
            if not pm:
                continue
            leg = pm['legato']
            stac = float(np.clip((0.35 - leg) / 0.35, 0.0, 1.0)) * float(np.clip((0.20 - pm['dur']) / 0.12, 0.25, 1.0))
            lyr = leg * (1.0 - 0.55 * pm['e_rel'])
            voice_deg = 0.0
            if pm['group_len'] >= 2:
                # Melody (R top) or bass (L bottom) slightly firmer; inner chord voices slightly softer.
                lead_rank = pm['rank_hi'] if side == 'R' else (1.0 - pm['rank_hi'])
                voice_deg = (lead_rank - 0.5) * (7.2 * art_s if v4_art else 4.8)
            touch_deg = ((5.8 * stac - 4.8 * lyr) * art_s + voice_deg) if v4_art else (3.2 * stac - 2.6 * lyr + voice_deg)
            a, b = times.searchsorted([e['touch'] - (0.12 if v4_art else 0.08), e['off'] + 0.12])
            if b <= a:
                continue
            sl = slice(a, b)
            ts = times[sl]
            env = S_((ts - (e['touch'] - (0.12 if v4_art else 0.08))) / (0.10 if v4_art else 0.08)) * (1.0 - S_((ts - e['off']) / 0.12))
            # Soft lyrical notes approach slightly flatter and gently curve in during the hold.
            hold_curl = ((4.2 * art_s if v4_art else 2.4) * lyr) * S_((ts - e['on']) / max(0.08, pm['dur'] * 0.65)) * np.where(ts >= e['on'], 1.0, 0.0)
            bias[sl, fk] += (touch_deg + hold_curl) * DEG * env
    if VARY_V2:
        for fk in range(4):
            bias[:, fk] += ((3.2 * art_s if v4_art else 2.4) * DEG) * organic_wave(times, seed + 6.7 * fk + 41.0, freqs=(0.10, 0.18))
    cap = (12.5 * min(art_s, 1.35)) if v4_art else 7.5
    return np.clip(bias, -cap * DEG, (cap + 1.0 if v4_art else 8.0) * DEG)


def _wrist_lead_while_holding(times, ev, G, T, pos, wrist_x, wrist_y, wflex_wave):
    """During the second half of a single-finger hold (>=0.25 s) before a far shift, glide the wrist partway ahead.

    The anchored fingertip stays pinned in gpu_refine (hold_pin), pivoting naturally without shifting the next strike.
    """
    strike_k = [k for k, q in enumerate(G) if q['n_strike'] > 0]
    count = 0
    for idx in range(len(strike_k) - 1):
        ka, kb = strike_k[idx], strike_k[idx + 1]
        ta, tb = float(T[ka]), float(T[kb])
        dx = float(pos[kb, 0] - pos[ka, 0])
        if abs(dx) < 0.055 or tb - ta < 0.27:
            continue
        held = [e for e, _ in ev if e['on'] <= ta + CHORD_S and e['off'] >= ta + 0.25]
        if len(held) != 1:
            continue
        t_rel = min(float(held[0]['off']), tb - 0.02)
        if any(e is not held[0] and e['on'] < t_rel - 0.02 and e['off'] > ta + 0.06 for e, _ in ev):
            continue
        hold_dur = t_rel - ta
        t_start = max(ta + 0.11, ta + 0.42 * hold_dur)
        if hold_dur < 0.25 or t_rel - t_start < 0.08:
            continue
        t_out = min(tb, t_rel + 0.18)
        if t_out <= t_rel + 1e-4:
            continue
        a, m, b = times.searchsorted([t_start, t_rel, t_out])
        env = np.zeros(max(0, b - a), dtype=float)
        if m > a:
            u = (times[a:m] - t_start) / (t_rel - t_start)
            env[:m - a] = u ** 3 * (10.0 - 15.0 * u + 6.0 * u ** 2)
        if b > m:
            u2 = (times[m:b] - t_rel) / (t_out - t_rel)
            env[m - a:] = 1.0 - u2 ** 3 * (10.0 - 15.0 * u2 + 6.0 * u2 ** 2)
        shift_x = float(np.clip(0.18 * dx, -0.014, 0.014))
        shift_y = float(min(0.004, 0.026 * abs(dx)))
        wrist_x[a:b] += shift_x * env
        wrist_y[a:b] += shift_y * env
        wflex_wave[a:b] += (2.2 * DEG) * env
        count += 1
    return count


def _anticipate_wrist(times, ev, T, pos, target):
    """Bias the pre-IK wrist toward an approaching leap only after release."""
    count = 0
    events = iter(ev)
    nxt = next(events, None)
    held_until = -np.inf
    for k in range(1, len(T)):
        t = T[k]
        while nxt and nxt[0]['on'] < t - CHORD_S:
            held_until = max(held_until, nxt[0]['off'])
            nxt = next(events, None)
        distance = abs(pos[k, 0] - pos[k-1, 0])
        if distance < .055:
            continue
        lead = min(.42, .14 + 1.3 * distance)
        start = max(t - lead, T[k-1], held_until)
        if t - start < .085:
            continue
        a, b = times.searchsorted([start, t])
        u = (times[a:b] - start) / (t - start)
        # Zero value and derivative at both ends. Keep every strike target.
        bias = np.clip(.14 * (pos[k, 0] - pos[k-1, 0]), -.018, .018)
        target[a:b] += bias * (4 * u * (1 - u)) ** 3
        count += 1
    return count


def _soft_clip_y(y, lo, hi, w=None):
    """C^inf softplus floor/ceiling replacing hard np.clip(wy, lo, hi); keeps wy inside (lo, hi)."""
    w = WRIST_SOFT_LIMIT_M if w is None else w
    y1 = lo + w * np.logaddexp(0.0, (y - lo) / w)
    return hi - w * np.logaddexp(0.0, (hi - y1) / w)


def plan_wrist(sch, kb, side, off, wrist_y, times, SP, vel=None, slot_plan=None):
    """Steps 2-3: hand position per strike group (with the fingers still holding keys) -> minimum-jerk wrist (nf,3), wflex_wave (nf,), stats."""
    nf = len(times)
    fr = lambda t: int(np.clip(round((t - times[0]) * FPS), 0, nf - 1))
    ev = sorted(((e, f) for f in range(1, 6) for e in sch.finger[side][f]), key=lambda a: a[0]['on'])
    vel = vel or {}
    ph_map, dynamic, seed = _build_phrase(sch, side, vel) if PLAY_V2 else ({}, 0.0, 0.0)
    base_span = max(abs(off[4, 0] - off[0, 0]), 0.08)
    def need(e, f, t_ref=None):
        tr = e['on'] if t_ref is None else t_ref
        xs_near = [SP[m['id']][0] for m, _ in ev if m['on'] <= tr + 0.18 and m['off'] >= tr - 0.18]
        span_x = (max(xs_near) - min(xs_near)) if len(xs_near) >= 2 else 0.0
        sc_x = float(np.clip(span_x / base_span, 1.0, 1.72))
        return np.array([SP[e['id']][0] - off[f - 1, 0] * sc_x, SP[e['id']][2] - off[f - 1, 2]])
    G = []
    for e, f in ev:
        v_e = float(vel.get(e['id'], 0.6))
        pm = ph_map.get(e['id'], {})
        e_rel = float(pm.get('e_rel', v_e))
        leg_e = float(pm.get('legato', 0.5))
        sp_e = float(pm.get('space', 0.5))
        dur_e = max(0.02, float(e['off'] - e['on']))
        if G and e['on'] - G[-1]['t'] < CHORD_S:
            G[-1]['need'].append(need(e, f, G[-1]['t'])); G[-1]['blk'].append(float(is_black(e['key'])))
            G[-1]['vel'] = max(G[-1]['vel'], v_e); G[-1]['n_strike'] += 1
            G[-1]['e_rel'] = max(G[-1]['e_rel'], e_rel); G[-1]['legato'] = max(G[-1]['legato'], leg_e)
            G[-1]['space'] = max(G[-1]['space'], sp_e); G[-1]['dur'] = max(G[-1]['dur'], dur_e)
            G[-1]['max_off'] = max(G[-1]['max_off'], float(e['off']))
        else:
            G.append({'t': e['on'], 'need': [need(e, f, e['on'])], 'blk': [float(is_black(e['key']))], 'vel': v_e, 'n_strike': 1,
                      'e_rel': e_rel, 'legato': leg_e, 'space': sp_e, 'dur': dur_e, 'max_off': float(e['off'])})
    for q in G:
        q['held'] = [False] * len(q['need'])
    if not G:
        wrist = np.zeros((nf, 3)); wrist[:, 1] = wrist_y
        return wrist, np.zeros(nf), {'groups': 0}
    # the hand must still be there when a long note is let go (Titanic 20 s: the plan left while 5 and 2 were down, and
    # the hand snapped 47 mm after them at the release)
    ons = np.array(sorted(e['on'] for e, _ in ev))
    for e, f in ev:
        t = e['off'] - 0.02
        later = ons[ons > e['off']]
        trip = (later[0] - e['off']) if len(later) else 0.0
        if (e['off'] - e['on'] > HOLD_KEY_S or trip > 0.25) and all(abs(t - q['t']) > 2 * CHORD_S for q in G):
            G.append({'t': t, 'need': [], 'held': [], 'blk': [], 'vel': 0.4, 'n_strike': 0,
                      'e_rel': 0.3, 'legato': 0.5, 'space': 0.0, 'dur': 0.1, 'max_off': float(e['off'])})
    G.sort(key=lambda q: q['t'])
    for q in G:                                            # fingers still down on their keys count too
        for e, f in ev:
            if e['on'] < q['t'] - CHORD_S and e['off'] > q['t']:
                q['need'].append(need(e, f, q['t'])); q['held'].append(True); q['blk'].append(float(is_black(e['key'])))
    G = [q for q in G if q['need']]
    T = np.array([q['t'] for q in G])
    if G and SLOT_PREYAW and slot_plan and slot_plan['slot_ids']:
        slot_ids = slot_plan['slot_ids']
        for q in G:
            q['has_slot'] = False
            q['slot_relax'] = 1.0
        for e, f in ev:
            if e['id'] not in slot_ids:
                continue
            for q in G:
                if abs(q['t'] - e['on']) < CHORD_S:
                    q['has_slot'] = True
        slot_by_t = {round(k_['on'], 4): k_['relax'] for k_ in slot_plan['slot_knots']}
        for q in G:
            if q['has_slot']:
                q['slot_relax'] = min((v for t_k, v in slot_by_t.items() if abs(t_k - q['t']) < CHORD_S), default=1.0)
    # Lazy hand: each finger can play with the hand anywhere within REACH of its comfortable place, so a group allows a
    # range of hand positions. The hand moves as little as the ranges allow and drifts to the comfortable place only
    # when there is time.
    R = np.array([REACH_X_M, REACH_Z_M])
    RH = np.array([HELD_X_M, REACH_Z_M])
    if SLOT_PREYAW and slot_plan and slot_plan['slot_ids']:
        R_slot = np.array([0.0060, 0.0060])
        rr = []
        for q in G:
            if q.get('has_slot'):
                rl = float(q.get('slot_relax', 1.0))
                rq = R_slot + (1.0 - rl) * (R - R_slot)
                rr.append(np.where(np.array(q['held'])[:, None], RH, rq))
            else:
                rr.append(np.where(np.array(q['held'])[:, None], RH, R))
    else:
        rr = [np.where(np.array(q['held'])[:, None], RH, R) for q in G]
    lo = np.array([np.max(np.array(q['need']) - r, 0) for q, r in zip(G, rr)]); hi = np.array([np.min(np.array(q['need']) + r, 0) for q, r in zip(G, rr)])
    mid = 0.5 * (lo + hi); bad = lo > hi
    lo = np.where(bad, mid, lo); hi = np.where(bad, mid, hi)
    own = np.clip(np.array([np.mean(q['need'], 0) for q in G]), lo, hi)
    pos = own.copy()
    wgt = 1.0 / np.maximum(np.diff(T), 0.05) ** 3
    for _ in range(400):
        for k in range(len(G)):
            wl = wgt[k - 1] if k else 0.0
            wr = wgt[k] if k < len(G) - 1 else 0.0
            tg_ = (wl * pos[k - 1] + (wr * pos[k + 1] if wr else 0.0) + COMFORT * own[k]) / (wl + wr + COMFORT)
            pos[k] = np.clip(tg_, lo[k], hi[k])
    # 3. wrist path: minimum jerk through the group positions (x, z) + concert breathing vertical & flexion trajectory
    kf = np.array([fr(t) for t in T])
    wrist = np.zeros((nf, 3))
    w_key_sm = 0.15 * hand_path.W_KEY
    slot_lock = slot_plan['slot_lock'] if (SLOT_VELLOCK and slot_plan is not None) else None
    has_pre_knots = bool(SLOT_PREYAW and slot_plan is not None and slot_plan['slot_knots'])
    for ax, col in ((0, 0), (1, 2)):
        tg = np.interp(np.arange(nf), kf, pos[:, ax] * 1000)
        w = np.full(nf, hand_path.W_FREE); w[kf] = w_key_sm; w[0] = w[-1] = hand_path.W_KEY
        if has_pre_knots:
            # Pre-position wrist depth (Z) and lateral alignment (X) before finger enters the slot.
            for k_idx, q in enumerate(G):
                if not q.get('has_slot'):
                    continue
                rl = float(q.get('slot_relax', 1.0))
                if rl < 0.25:
                    continue
                dt_prev = (float(q['t']) - float(T[k_idx - 1])) if k_idx > 0 else 0.5
                if dt_prev < 0.14:
                    continue
                lead_pre = min(0.055, 0.30 * dt_prev)
                i_pre = fr(max(times[0], float(q['t']) - lead_pre))
                if i_pre < kf[k_idx] and i_pre > 0:
                    span_p = max(1, kf[k_idx] - i_pre)
                    u_p = np.linspace(0.0, 1.0, span_p)
                    ramp_p = u_p * u_p * (3.0 - 2.0 * u_p)
                    tg[i_pre:kf[k_idx]] = tg[i_pre:kf[k_idx]] + ramp_p * (pos[k_idx, ax] * 1000 - tg[i_pre:kf[k_idx]])
                    w[i_pre:kf[k_idx]] = np.maximum(w[i_pre:kf[k_idx]], (0.45 * w_key_sm) * rl * ramp_p)
        if slot_lock is not None:
            wv_gain = SLOT_VEL_W if ax == 0 else (0.8 * SLOT_VEL_W)
            w_vel_arr = hand_path.W_VEL + wv_gain * np.maximum(slot_lock[:-1], slot_lock[1:])
            wrist[:, col] = hand_path._solve(tg, w, w_vel=w_vel_arr) / 1000
        else:
            wrist[:, col] = hand_path._solve(tg, w) / 1000
    if slot_lock is not None:
        wrist_x_base = wrist[:, 0].copy()
        anticipations = _anticipate_wrist(times, ev, T, pos, wrist[:, 0]) if (motion_profile.LOOKAHEAD or WRIST_LEAD_V2) else 0
        wrist[:, 0] = wrist_x_base + (1.0 - 0.85 * slot_lock) * (wrist[:, 0] - wrist_x_base)
        wrist_x_pre = wrist[:, 0].copy()
    else:
        anticipations = _anticipate_wrist(times, ev, T, pos, wrist[:, 0]) if (motion_profile.LOOKAHEAD or WRIST_LEAD_V2) else 0
    pos_y = np.array([
        wrist_y
        + (-0.0032 + 0.0030 * (float(np.mean(q['blk'])) if q['blk'] else 0.0))
        + (-0.0014 if q['n_strike'] >= 2 else (-0.0005 if q['n_strike'] == 1 else -0.0008))
        for q in G
    ])
    tg_y = np.interp(np.arange(nf), kf, pos_y * 1000)
    w_y = np.full(nf, hand_path.W_FREE); w_y[kf] = w_key_sm; w_y[0] = w_y[-1] = hand_path.W_KEY
    wy = hand_path._solve(tg_y, w_y) / 1000
    wflex_wave = np.zeros(nf)
    arcs = np.zeros(nf)                                    # leap lift, kept out of the resting-height clip below
    leap_env = np.zeros(nf)                                # V4.1 single-peak ballistic leap mask
    if WRIST_LEAD_V2:
        if slot_lock is not None:
            wx_copy = wrist[:, 0].copy()
            _wrist_lead_while_holding(times, ev, G, T, pos, wx_copy, wy, wflex_wave)
            # Suppress hold-time lateral wrist lead when a finger is pinned inside a black-key slot.
            calm_s = 1.0 - 0.85 * slot_lock
            wrist[:, 0] = wrist_x_pre + calm_s * (wx_copy - wrist_x_pre)
        else:
            _wrist_lead_while_holding(times, ev, G, T, pos, wrist[:, 0], wy, wflex_wave)
    if SLOT_VERT and slot_plan is not None and slot_plan['slot_knots']:
        # Gentle vertical lift cue when entering or exiting a slot with lateral travel and free neighbouring fingers.
        for sk in slot_plan['slot_knots']:
            if sk['relax'] < 0.45:
                continue
            for t_b in (sk['touch'] - 0.045, sk['off'] + 0.032):
                i_b = fr(t_b)
                i_l = max(0, i_b - 6); i_r = min(nf - 1, i_b + 6)
                dx_b = abs(float(wrist[i_r, 0] - wrist[i_l, 0]))
                if dx_b > 0.018:
                    bump_h = min(0.0085, 0.004 + 0.09 * (dx_b - 0.018)) * sk['relax']
                    env_b = np.exp(-0.5 * ((times - t_b) / 0.048) ** 2)
                    wy += bump_h * env_b
    # Check active holds separately from release tails so rapid jumps between detached notes get buoyant arcs too
    busy_any = np.zeros(nf, bool)
    held_cnt = np.zeros(nf, int)
    for e, _ in ev:
        busy_any[fr(e['touch']):fr(e['end']) + 1] = True
        a_h, b_h = fr(e['on'] + 0.02), fr(e['off'] - 0.02)
        if b_h > a_h:
            held_cnt[a_h:b_h] += 1
    held_any = held_cnt > 0
    for k in range(len(G) - 1):
        i0, i1 = kf[k], kf[k + 1]
        if i1 - i0 > 5:
            dt = T[k + 1] - T[k]
            dx = abs(pos[k + 1, 0] - pos[k, 0])
            gap_free = not busy_any[min(nf - 1, i0 + 4):max(i0 + 5, i1 - 4)].any()
            mid_free = not held_any[min(nf - 1, i0 + 2):max(i0 + 3, i1 - 2)].any()
            u = np.linspace(0.0, 1.0, i1 - i0 + 1)
            shape_b = _ballistic_arc(i1 - i0 + 1)
            if mid_free and dx > 0.032:
                # Buoyant asymmetric leap arc + soft wrist-float lead (+wrist_flex relaxes fingers beneath rising wrist)
                if gap_free:
                    arc_h = min(0.052, 0.12 * dx + 0.16 * max(0.0, dx - 0.14))
                else:
                    arc_h = min(0.032, (0.09 * dx + 0.08 * max(0.0, dx - 0.12)) * float(np.clip(dt / 0.22, 0.45, 1.0)))
                arcs[i0:i1 + 1] = np.maximum(arcs[i0:i1 + 1], arc_h * shape_b)
                leap_env[i0:i1 + 1] = np.maximum(leap_env[i0:i1 + 1], np.clip(shape_b * 1.4, 0.0, 1.0))
                wflex_wave[i0:i1 + 1] += (min(11.0, 2.5 + 180.0 * arc_h) * DEG) * shape_b
                if dx > 0.055:
                    # Smooth Concert-Creator Z-pullback curve so the arch clears black keys while gathering mid-flight
                    wrist[i0:i1 + 1, 2] += min(0.020, 0.068 * dx) * (np.sin(np.pi * u) ** 2)
            elif gap_free and dt >= (0.24 if PHRASING_V4 else 0.35):
                # Concert phrase-boundary wrist breath: float up softly after release, retract slightly in Z, settle before entry
                ys_b = STYLE_V4['wrist_y'] if PHRASING_V4 else 1.0
                fs_b = STYLE_V4['wrist_flex'] if PHRASING_V4 else 1.0
                breath_h = min(0.028 * ys_b, (0.013 + 0.012 * min(1.0, (dt - 0.24) / 0.65)) * ys_b) if PHRASING_V4 else min(0.020, 0.010 + 0.010 * min(1.0, (dt - 0.35) / 0.8))
                wy[i0:i1 + 1] += breath_h * shape_b
                wflex_wave[i0:i1 + 1] += ((9.5 * fs_b if PHRASING_V4 else 6.5) * DEG) * shape_b
                wrist[i0:i1 + 1, 2] += min(0.012 * ys_b if PHRASING_V4 else 0.008, 0.45 * breath_h) * shape_b
            elif 'arc' in EXP and dx > 0.022 and (i1 - (i0 + _last_held(held_any, i0, i1))) >= 3:
                # detached hop (octaves, chord shifts): the keys are let go before the next group, so the hand rises a
                # little as it leaves and travels on a curve into the next keys instead of sliding flat (0.0055 m cap)
                r0 = i0 + _last_held(held_any, i0, i1)
                win_s = (i1 - r0) / FPS
                big = 'arc2' in EXP    # arc2: a lift the eye reads (about 15 mm for a 50 mm hop, 35 mm for an octave+)
                arc_h = (min(0.035, 0.20 * dx + 0.006) if big else min(0.030, 0.11 * dx + 0.004)) * float(np.clip(win_s / 0.12, 0.45, 1.0))
                sb = _ballistic_arc(i1 - r0 + 1)
                arcs[r0:i1 + 1] = np.maximum(arcs[r0:i1 + 1], arc_h * sb)
                wflex_wave[r0:i1 + 1] += (min(8.0, 2.0 + 150.0 * arc_h) * DEG) * sb
            elif dx > 0.025:
                arc_h = min(0.0055, 0.045 * dx)
                wy[i0:i1 + 1] += arc_h * shape_b
    from scipy.ndimage import gaussian_filter1d
    held_env = gaussian_filter1d(held_any.astype(float), sigma=1.8, mode='nearest')
    held_env_slow = gaussian_filter1d(held_any.astype(float), sigma=0.14 * FPS, mode='nearest') if CONTACT_AWARE_V3 else None
    multi_env = gaussian_filter1d((held_cnt >= 2).astype(float), sigma=0.14 * FPS, mode='nearest') if CONTACT_AWARE_V3 else None
    lift_free = 1.0 - (0.38 if TOUCH_V2 else 0.75) * np.clip(held_env, 0.0, 1.0)
    drop_free = 1.0 - (0.28 if TOUCH_V2 else 0.65) * np.clip(held_env, 0.0, 1.0)
    strike_groups = [q for q in G if q['n_strike'] > 0]
    # 'weight3': loudness judged against this hand's own range in the song (most songs sit in the middle velocities, so a
    # fixed 0.35-0.85 scale made every note "medium" and the weight never showed)
    g_vel = np.array([q['vel'] for q in strike_groups]) if strike_groups else np.zeros(1)
    v_lo, v_hi = np.percentile(g_vel, 20), np.percentile(g_vel, 90)
    strike_pos_x = [float(np.mean(q['need'], 0)[0]) for q in strike_groups]
    from hand_expression import organic_wave
    v4_phr = PHRASING_V4 or ATTACK_DYN_V4 or ARTICULATION_V4
    ys_v4 = STYLE_V4['wrist_y'] if PHRASING_V4 else 1.0
    fs_v4 = STYLE_V4['wrist_flex'] if PHRASING_V4 else 1.0
    sk_v4 = STYLE_V4['attack_sink'] if ATTACK_DYN_V4 else 1.0
    for idx_s, q in enumerate(strike_groups):
        ts = q['t']
        gap_prev = (ts - strike_groups[idx_s - 1]['t']) if idx_s else 0.6
        dx_prev = abs(strike_pos_x[idx_s] - strike_pos_x[idx_s - 1]) if idx_s else 0.0
        loud_v = float(np.clip((q['vel'] - VEL_SOFT) / (VEL_LOUD - VEL_SOFT), 0.0, 1.0))
        loud = ((0.35 * loud_v + 0.65 * q['e_rel']) if dynamic > 0.25 else q['e_rel']) if TOUCH_V2 else loud_v
        leg = q['legato'] if TOUCH_V2 else 0.5
        stac = (float(np.clip((0.35 - leg) / 0.35, 0.0, 1.0)) * float(np.clip((0.20 - q['dur']) / 0.12, 0.25, 1.0))) if TOUCH_V2 else 0.0
        w_var = float(organic_wave(ts, seed + 0.29 * idx_s)) if VARY_V2 else 0.0
        w_var2 = float(organic_wave(ts, seed + 0.53 * idx_s + 14.0)) if VARY_V2 else 0.0
        is_phrase = (idx_s == 0) or (gap_prev >= 0.35)
        chord_boost = 0.0032 * min(2, q['n_strike'] - 1)
        leap_fac = float(np.clip((dx_prev - 0.035) / 0.14, 0.0, 1.0))
        leap_boost = 0.0044 * leap_fac
        phrase_boost = 0.0035 if is_phrase else 0.0
        gap_sc = float(np.clip(gap_prev / 0.28, 0.22, 1.0))
        phr_e = 0.0
        if PHRASE_DYN:
            u_phr = ((idx_s % 8) / 7.0)
            phr_e = float(np.clip(0.55 * (2.0 * np.sin(np.pi * u_phr) - 1.0) + 0.45 * float(organic_wave(ts, seed + 19.0, freqs=(0.09, 0.17))), -1.0, 1.0))
        amp = (0.0036 + 0.0056 * loud + chord_boost + leap_boost + phrase_boost) * gap_sc * (1.0 + 0.30 * phr_e)
        n_held = sum(1 for h_ in q['held'] if h_)
        if n_held:
            amp *= (0.58 if (TOUCH_V2 and n_held == 1) else 0.25 if TOUCH_V2 else 0.20)
        dt_s = times - ts
        # Pre-strike buoyant lift + subtle Z pull-back followed by weighted wrist drop into the keybed
        if v4_phr:
            if UNIFIED_ARTIC_V41 and not ARTICULATION_V4:
                lyr_v4 = stac_v4 = acc_v4 = ch_v4 = soft_v4 = 0.0
            else:
                lyr_v4, stac_v4, acc_v4, ch_v4, soft_v4 = classify_articulation(leg, q['dur'], loud, q['space'], q['n_strike'])
            gap_sc_v4 = float(np.clip(gap_prev / 0.24, 0.38, 1.0))
            held_damp = 1.0 if n_held == 0 else (0.68 if n_held == 1 else 0.34)
            # Soft single notes are finger-led (calm poised wrist); accents/loud/chords mobilize wrist+arm weight.
            wt_drive = float(np.clip((1.0 - 0.80 * soft_v4) * (0.28 + 0.72 * loud + 0.55 * acc_v4 + 0.50 * ch_v4), 0.14, 1.85))
            lift_amp_v4 = (0.0024 + 0.0082 * wt_drive + 0.0055 * leap_fac + (0.0048 if is_phrase else 0.0) + 0.0038 * stac_v4) * gap_sc_v4 * held_damp * ys_v4
            drop_amp_v4 = (0.0014 + 0.0112 * (loud ** 1.25) + 0.0055 * acc_v4 + 0.0052 * ch_v4 + 0.0025 * leap_fac) * gap_sc_v4 * held_damp * sk_v4
            # Legato keeps wrist flowing horizontally without excessive vertical pre-lift bobbing.
            lift_amp_v4 *= (1.0 - 0.38 * lyr_v4)
            t_lift = 0.120 + 0.024 * q['space'] - 0.030 * stac_v4 + (0.015 * w_var2 if VARY_V2 else 0.0)
            sig_lift = max(0.028, 0.056 + 0.014 * lyr_v4 - 0.016 * stac_v4)
            lift_env = np.exp(-0.5 * ((dt_s + t_lift) / sig_lift) ** 2) * lift_free
            if SINGLE_PEAK_LEAP_V41:
                lift_env = lift_env * (1.0 - 0.65 * leap_env)
            t_drop = 0.032 + 0.026 * loud + 0.014 * lyr_v4 - 0.012 * stac_v4 + (0.006 * w_var if VARY_V2 else 0.0)
            sig_drop = max(0.026, 0.048 + 0.032 * loud + 0.020 * lyr_v4 - 0.016 * stac_v4)
            drop_env = np.exp(-0.5 * ((dt_s - t_drop) / sig_drop) ** 2) * drop_free
            wy += lift_amp_v4 * (1.0 + 0.16 * w_var) * lift_env - drop_amp_v4 * (1.0 + 0.14 * w_var2) * drop_env
            if not any(q['held']) and gap_prev >= 0.18:
                wrist[:, 2] += min(0.016 * ys_v4, 0.58 * lift_amp_v4 * (1.0 + 0.18 * w_var)) * lift_env
            flex_up = (3.0 + 7.2 * wt_drive + 4.8 * leap_fac + (3.6 if is_phrase else 0.0)) * gap_sc_v4 * held_damp * fs_v4 * DEG * (1.0 + 0.20 * w_var2)
            flex_dn = (2.2 + 7.8 * (loud ** 1.2) + 4.4 * acc_v4 + 4.2 * ch_v4) * gap_sc_v4 * held_damp * fs_v4 * DEG * (1.0 + 0.18 * w_var)
            wflex_wave += flex_up * (1.0 - 0.35 * lyr_v4) * lift_env - flex_dn * drop_env
            cq_k = 0.55 if SPAN_SAFE_V41 else 0.35
            chord_quiet = float(1.0 - cq_k * multi_env[fr(ts)]) if (CONTACT_AWARE_V3 and multi_env is not None) else 1.0
            # Sustained-note sink-and-bloom: cushion into keybed, then gracefully float the wrist upward through the hold.
            if q['dur'] >= 0.26 and n_held <= 1:
                if SPAN_SAFE_V41 and len(q['need']) >= 2:
                    q_xs = [float(p_[0]) for p_ in q['need']]
                    q_span = max(q_xs) - min(q_xs)
                    span_calm = 1.0 - 0.78 * float(S_((q_span - 0.080) / 0.055))
                else:
                    span_calm = 1.0
                bloom_sc = float(np.clip((q['dur'] - 0.24) / 0.50, 0.42, 1.0)) * (0.65 + 0.55 * loud + 0.25 * ch_v4) * (1.0 + 0.24 * w_var) * chord_quiet * span_calm
                t_sink = ts + 0.072
                t_bloom = ts + min(q['dur'] * 0.66, max(0.22, q['dur'] - 0.10))
                s_env = np.exp(-0.5 * ((times - t_sink) / 0.068) ** 2)
                b_sig = float(np.clip(q['dur'] * 0.25, 0.072, 0.22))
                b_env = np.exp(-0.5 * ((times - t_bloom) / b_sig) ** 2)
                wy += (-0.0085 * sk_v4 * bloom_sc) * s_env + (0.0130 * ys_v4 * bloom_sc) * b_env
                wflex_wave += (-7.2 * fs_v4 * DEG * bloom_sc) * s_env + (10.5 * fs_v4 * DEG * bloom_sc) * b_env
                wrist[:, 2] += (-0.0048 * ys_v4 * bloom_sc) * b_env * (1.0 - 0.45 * np.clip(held_env, 0.0, 1.0))
            gap_next = (strike_groups[idx_s + 1]['t'] - q['max_off']) if idx_s + 1 < len(strike_groups) else 0.55
            if n_held <= 1 and (gap_next >= 0.09 or stac_v4 > 0.30 or (q['n_strike'] >= 2 and gap_next >= 0.06)):
                # Clear pianist wrist circle / buoyant release follow-through on staccato, chords, and phrase ends.
                circ = max(
                    float(np.clip((gap_next - 0.08) / 0.24, 0.0, 1.0)),
                    0.85 * stac_v4,
                    0.72 * ch_v4 if gap_next >= 0.06 else 0.0,
                ) * (0.72 + 0.48 * loud + 0.22 * acc_v4) * (1.0 + 0.22 * w_var) * (0.72 if n_held == 1 else 1.0) * chord_quiet
                t_rel = q['max_off']
                rel_sig = float(np.clip(0.040 + 0.038 * min(gap_next, 0.45), 0.032, 0.088))
                rel_env = np.exp(-0.5 * ((times - (t_rel + 0.052)) / rel_sig) ** 2) * lift_free
                if SINGLE_PEAK_LEAP_V41:
                    rel_env = rel_env * (1.0 - 0.72 * leap_env)
                fwd_env = np.exp(-0.5 * ((times - (t_rel - 0.010)) / (0.85 * rel_sig)) ** 2) * drop_free
                wy += (0.0165 * ys_v4 * circ) * rel_env
                wflex_wave += (12.2 * fs_v4 * DEG * circ) * rel_env
                wrist[:, 2] += (-0.0078 * ys_v4 * circ) * fwd_env + (0.0098 * ys_v4 * circ) * rel_env
            continue
        if TOUCH_V2:
            t_lift = 0.125 + 0.020 * q['space'] - 0.025 * stac + (0.018 * w_var2 if VARY_V2 else 0.0)
            sig_lift = max(0.030, 0.058 + 0.012 * leg - 0.012 * stac)
            lift_env = np.exp(-0.5 * ((dt_s + t_lift) / sig_lift) ** 2) * lift_free
        else:
            lift_env = np.exp(-0.5 * ((dt_s + 0.13) / 0.062) ** 2) * lift_free
        if 'weight3' in EXP:
            lr = float(np.clip((q['vel'] - v_lo) / max(v_hi - v_lo, 0.05), 0.0, 1.0))
            drop_env = np.exp(-0.5 * ((dt_s - (0.040 + 0.030 * lr)) / (0.050 + 0.070 * lr)) ** 2) * drop_free
            amp_drop = (0.0020 + 0.0160 * lr ** 1.5 + 1.4 * chord_boost + 0.5 * leap_boost) * gap_sc * (0.20 if any(q['held']) else 1.0)
            wy += amp * (0.55 + 0.45 * lr) * lift_env - amp_drop * drop_env
        elif 'weight' in EXP:
            # arm weight follows the dynamics: a loud strike or chord sinks deeper and settles longer, a soft one floats
            # (the old drop was nearly the same 4-9 mm for every note, so loud and quiet passages looked alike)
            drop_env = np.exp(-0.5 * ((dt_s - (0.042 + 0.025 * loud)) / (0.056 + 0.055 * loud)) ** 2) * drop_free
            amp_drop = (0.0015 + 0.0115 * loud ** 1.3 + 1.4 * chord_boost + 0.5 * leap_boost) * gap_sc * (0.20 if any(q['held']) else 1.0)
            wy += amp * 1.00 * lift_env - amp_drop * drop_env
        elif TOUCH_V2:
            t_drop = 0.036 + 0.022 * loud + 0.012 * leg - 0.010 * stac + (0.008 * w_var if VARY_V2 else 0.0)
            sig_drop = max(0.028, 0.048 + 0.028 * loud + 0.018 * leg - 0.012 * stac)
            drop_env = np.exp(-0.5 * ((dt_s - t_drop) / sig_drop) ** 2) * drop_free
            lift_gain = (0.72 + 0.36 * q['space'] - 0.28 * leg) * (1.0 + 0.18 * w_var) * (1.0 + 0.18 * phr_e)
            if WEIGHT_TRANSFER_V3 and leg > 0.50:
                lift_gain *= (1.0 - 0.25 * (leg - 0.50) / 0.50)
            drop_gain = (0.68 + 0.52 * loud + 0.22 * min(2, q['n_strike'] - 1) - 0.15 * stac) * (1.0 + 0.15 * w_var2) * (1.0 + 0.24 * phr_e)
            wy += amp * (lift_gain * lift_env - drop_gain * drop_env)
        else:
            drop_env = np.exp(-0.5 * ((dt_s - 0.042) / 0.056) ** 2) * drop_free
            wy += amp * (1.00 * lift_env - 0.80 * drop_env)
        if not any(q['held']) and gap_prev >= 0.22:
            wrist[:, 2] += min(0.011, 0.52 * amp * (1.0 + 0.20 * w_var)) * lift_env
        flex_amp = (3.6 + 5.2 * loud + 2.4 * min(2, q['n_strike'] - 1) + 3.8 * leap_fac + (2.8 if is_phrase else 0.0)) * gap_sc * DEG * (1.0 + 0.24 * w_var2) if TOUCH_V2 else (3.2 + 4.2 * loud + 2.0 * min(2, q['n_strike'] - 1) + 3.5 * leap_fac + (2.4 if is_phrase else 0.0)) * gap_sc * DEG * (1.0 + 0.18 * w_var2)
        if n_held:
            flex_amp *= (0.60 if (TOUCH_V2 and n_held == 1) else 0.25 if TOUCH_V2 else 0.20)
        wflex_wave += flex_amp * (1.00 * lift_env - (0.78 if TOUCH_V2 else 0.70) * drop_env)
        if TOUCH_V2:
            chord_quiet = float(1.0 - 0.50 * multi_env[fr(ts)]) if (CONTACT_AWARE_V3 and multi_env is not None) else 1.0
            # Sustained-note sink-and-bloom: while holding a note (>=0.32 s), the wrist cushions down then gently floats up.
            if q['dur'] >= 0.32 and n_held <= 1:
                bloom_sc = float(np.clip((q['dur'] - 0.30) / 0.55, 0.35, 1.0)) * (0.65 + 0.45 * loud) * (1.0 + 0.28 * w_var) * chord_quiet
                t_sink = ts + 0.075
                t_bloom = ts + min(q['dur'] * 0.68, max(0.26, q['dur'] - 0.12))
                s_env = np.exp(-0.5 * ((times - t_sink) / 0.068) ** 2)
                b_sig = float(np.clip(q['dur'] * 0.24, 0.075, 0.22))
                b_env = np.exp(-0.5 * ((times - t_bloom) / b_sig) ** 2)
                wy += (-0.0055 * bloom_sc) * s_env + (0.0085 * bloom_sc) * b_env
                wflex_wave += (-4.8 * DEG * bloom_sc) * s_env + (6.8 * DEG * bloom_sc) * b_env
                wrist[:, 2] += (-0.0030 * bloom_sc) * b_env * (1.0 - 0.5 * np.clip(held_env, 0.0, 1.0))
            gap_next = (strike_groups[idx_s + 1]['t'] - q['max_off']) if idx_s + 1 < len(strike_groups) else 0.55
            if n_held <= 1 and (gap_next >= 0.12 or stac > 0.40 or (q['n_strike'] >= 2 and gap_next >= 0.08)):
                # Subtle pianist wrist circle: scoop slightly forward into the release, then float up & back.
                circ = max(
                    float(np.clip((gap_next - 0.10) / 0.28, 0.0, 1.0)),
                    0.62 * stac,
                    0.55 if (q['n_strike'] >= 2 and gap_next >= 0.08) else 0.0,
                ) * (0.72 + 0.42 * loud) * (1.0 + 0.26 * w_var) * (0.65 if n_held == 1 else 1.0) * chord_quiet
                t_rel = q['max_off']
                rel_sig = float(np.clip(0.044 + 0.040 * min(gap_next, 0.45), 0.036, 0.092))
                rel_env = np.exp(-0.5 * ((times - (t_rel + 0.055)) / rel_sig) ** 2) * lift_free
                fwd_env = np.exp(-0.5 * ((times - (t_rel - 0.010)) / (0.85 * rel_sig)) ** 2) * drop_free
                wy += (0.0115 * circ) * rel_env
                wflex_wave += (8.8 * DEG * circ) * rel_env
                wrist[:, 2] += (-0.0058 * circ) * fwd_env + (0.0072 * circ) * rel_env
    if PHRASE_DYN:
        phr_wave = organic_wave(times, seed + 23.0, freqs=(0.08, 0.15))
        # Neutral-to-lifted wrist breathing prevents dipping idle fingers into black/white keys.
        wy += 0.0036 * (0.5 + 0.5 * phr_wave) * (1.0 - 0.55 * np.clip(held_env, 0.0, 1.0))
        wflex_wave += (2.4 * DEG) * phr_wave
    if BIOMECH:
        for c in _detect_thumb_crossings(sch, side):
            sc = float(np.clip(c['dk'] / 5.0, 0.5, 1.0))
            if c['kind'] == 'under':
                wy += (0.005 * sc) * np.exp(-0.5 * ((times - (c['t_next'] - 0.060)) / 0.065) ** 2)
            else:
                wy += (0.004 * sc) * np.exp(-0.5 * ((times - (c['t_next'] - 0.055)) / 0.060) ** 2)
        # Subtle non-periodic phrase-breathing wrist motion, gated off during held notes
        free_breath = 1.0 - np.clip(held_env, 0.0, 1.0)
        if VARY_V2:
            bw = organic_wave(times, seed + 31.0, freqs=(0.17, 0.29, 0.47), amps=(0.50, 0.32, 0.18))
            live_w = contact_quiet_scale(held_env_slow, multi_env) if CONTACT_AWARE_V3 else (0.38 + 0.62 * free_breath)
            if PHRASING_V4:
                live_v4 = (0.25 + 0.75 * live_w) if SPAN_SAFE_V41 else (0.55 + 0.45 * live_w)
                wy += (0.0085 * ys_v4) * (0.5 + 0.5 * bw) * live_v4
                wrist[:, 2] += (0.0062 * ys_v4) * organic_wave(times, seed + 47.0, freqs=(0.12, 0.23), amps=(0.60, 0.40)) * (0.35 + 0.65 * free_breath)
                wflex_wave += (6.0 * fs_v4 * DEG) * organic_wave(times, seed + 61.0, freqs=(0.14, 0.26), amps=(0.58, 0.42)) * live_v4
            else:
                wy += 0.0052 * (0.5 + 0.5 * bw) * live_w
                wrist[:, 2] += 0.0044 * organic_wave(times, seed + 47.0, freqs=(0.12, 0.23), amps=(0.60, 0.40)) * free_breath
                wflex_wave += (3.8 * DEG) * organic_wave(times, seed + 61.0, freqs=(0.14, 0.26), amps=(0.58, 0.42)) * live_w
        else:
            wy += 0.0018 * (0.5 + 0.5 * np.sin(2.0 * np.pi * 0.75 * times + (0.0 if side == 'L' else 0.9))) * free_breath
    if WEIGHT_TRANSFER_V3 and PLAY_V2:
        wt_x, wt_y, wt_z, _ = compute_weight_transfer(times, _strike_group_summary(sch, side, SP, ph_map))
        if slot_lock is not None:
            calm_wt = 1.0 - 0.80 * slot_lock
            wrist[:, 0] += wt_x * calm_wt
            wy += wt_y
            wrist[:, 2] += wt_z * calm_wt
        else:
            wrist[:, 0] += wt_x
            wy += wt_y
            wrist[:, 2] += wt_z
    wy_lo_c = (0.010 if PHRASING_V4 else (0.011 if (EXP & {'weight', 'weight3'}) else (0.012 if TOUCH_V2 else 0.017))) + 0.011 - LOW_HAND_M
    wy_hi_c = (0.072 if PHRASING_V4 else (0.056 if TOUCH_V2 else 0.052)) + 0.011
    wy_cl = _soft_clip_y(wy, wy_lo_c, wy_hi_c) if WRIST_SOFT_LIMIT else np.clip(wy, wy_lo_c, wy_hi_c)
    if SINGLE_PEAK_LEAP_V41:
        # Combine phrasing height and ballistic leap arc without double-stacking above a graceful single crest.
        leap_ceil = wrist_y + 0.048 + 0.004 * min(ys_v4, 1.5)
        excess = np.maximum(0.0, (wy_cl + arcs) - leap_ceil)
        wy = wy_cl + arcs - excess * (0.85 * leap_env)
    else:
        wy = wy_cl + arcs
    wrist[:, 1] = wy
    step = np.abs(np.diff(wrist[:, 0])) * 1000
    reach = np.abs(pos - own) * 1000
    return wrist, wflex_wave, {'groups': len(G), 'anticipatedLeaps': anticipations, 'wristStepP99Mm': round(float(np.percentile(step, 99)), 1), 'wristStepMaxMm': round(float(step.max()), 1),
                               'coverShiftMaxMm': [round(float(reach[:, 0].max()), 1), round(float(reach[:, 1].max()), 1)]}


def separate(wL, wR, extL, extR):
    """3D smart two-hand coordination: smooth lateral + depth stagger when hands crowd the middle register,
    and graceful vertical over-hand elevation (+24 mm) if hands genuinely cross."""
    gap_x = wR[:, 0] - wL[:, 0]
    v = np.maximum(0.0, extL - extR + HANDS_CLEAR_M - gap_x)
    if not v.any():
        return wL, wR, 0.0
    h = int(0.15 * FPS)
    k = np.exp(-0.5 * (np.arange(-2 * h, 2 * h + 1) / (h / 1.5)) ** 2); k /= k.sum()
    def smooth_env(arr):
        mx = np.array([arr[max(0, i - h):i + h + 1].max() for i in range(len(arr))])
        return np.maximum(np.convolve(np.pad(mx, 2 * h, mode='edge'), k, 'valid'), arr)
    wL, wR = wL.copy(), wR.copy()
    crossing = np.clip((0.030 - gap_x) / 0.045, 0.0, 1.0)
    if crossing.any():
        # Assign one consistent over-hand per connected crossing interval (bridging gaps <= 15 frames)
        # and extend its polarity onto the smooth_env wings so the over/under split never mid-crosses at 0.5/0.5.
        idx_c = np.flatnonzero(crossing > 0.01)
        intervals = []
        if len(idx_c):
            a0 = b0 = int(idx_c[0])
            for idx_k in idx_c[1:]:
                idx_k = int(idx_k)
                if idx_k - b0 <= 15:
                    b0 = idx_k
                else:
                    intervals.append((a0, b0))
                    a0 = b0 = idx_k
            intervals.append((a0, b0))
        n_f = len(gap_x)
        over_L = np.zeros(n_f, dtype=float)
        pad_w = 3 * h
        for idx_iv, (a, b) in enumerate(intervals):
            exc_L = float(np.mean(wL[a:b + 1, 0] + 0.12))
            exc_R = float(np.mean(0.12 - wR[a:b + 1, 0]))
            val = 1.0 if exc_L >= exc_R - 0.01 else 0.0
            lo_w = max(0, a - pad_w) if idx_iv == 0 else max((intervals[idx_iv - 1][1] + a) // 2 + 1, a - pad_w)
            hi_w = min(n_f - 1, b + pad_w) if idx_iv + 1 == len(intervals) else min((b + intervals[idx_iv + 1][0]) // 2, b + pad_w)
            over_L[lo_w:hi_w + 1] = val
        c_env = smooth_env(crossing)
        over_R = 1.0 - over_L
        wL[:, 1] += (0.042 * over_L - 0.004 * over_R) * c_env
        wR[:, 1] += (0.042 * over_R - 0.004 * over_L) * c_env
        wL[:, 2] += (-0.012 * over_L + 0.014 * over_R) * c_env
        wR[:, 2] += (-0.012 * over_R + 0.014 * over_L) * c_env
    lat = v * (1.0 - crossing)
    vs = smooth_env(lat)
    wL[:, 0] -= vs / 2; wR[:, 0] += vs / 2
    # Gentle depth stagger when hands crowd without crossing so thumbs pass cleanly
    crowd = np.clip(vs / 0.025, 0.0, 1.0) * (1.0 - crossing)
    wL[:, 2] += 0.011 * crowd; wR[:, 2] -= 0.011 * crowd
    return wL, wR, round(float(v.max()) * 1000, 1)


def choreograph(sch, kb, side, off, pad_c, times, wrist, rest_y, wrist_y, SP, vel, v5_plan=None, slot_plan=None):
    """Step 4: -> tips (nf,5,3) pad-centre targets, weight (nf,5), largest planned pad miss at a strike (m). off: (5,3)
    comfortable pad-centre offsets from the wrist (our home pose); pad_c: (5,) pad-centre height above the pad's lowest point."""
    nf = len(times)
    fr = lambda t: int(np.clip(round((t - times[0]) * FPS), 0, nf - 1))
    tips = np.zeros((nf, 5, 3)); weight = np.zeros((nf, 5)); worst = 0.0
    NUM, DEN, W_ACT, REST = np.zeros((5, nf, 3)), np.zeros((5, nf)), np.zeros((5, nf)), np.zeros((5, nf, 3))
    HT = np.array(sorted(e['on'] for f in range(1, 6) for e in sch.finger[side][f]))     # this hand's strike times
    ph_map, dynamic, seed = _build_phrase(sch, side, vel) if PLAY_V2 else ({}, 0.0, 0.0)
    from hand_expression import organic_wave
    white_top = float(np.median([spot(kb, k, 3)[1] for k in (39, 41, 43)]))
    black_top = float(np.median([spot(kb, k, 3)[1] for k in (40, 42, 45)]))
    black_front_z = float(np.median([kb.rest_pos[k, 2] + kb.prim_c[k, 0, 2] + kb.prim_h[k, 0, 2] for k in (40, 42, 45)]))
    all_ev = [(e_, f_) for f_ in range(1, 6) for e_ in sch.finger[side][f_]]
    ev_wpos = {e_['id']: np.array([SP[e_['id']][0] - off[f_ - 1, 0], SP[e_['id']][2] - off[f_ - 1, 2]]) for e_, f_ in all_ev}
    hold_any = [np.zeros(nf, bool) for _ in range(5)]
    for e_, f_ in all_ev:
        a_h, b_h = fr(e_['touch']), fr(e_['off'])
        hold_any[f_ - 1][a_h:b_h + 1] = True
    other_held = [np.zeros(nf, bool) for _ in range(5)]
    for f_ in range(5):
        for fo in range(5):
            if fo != f_:
                other_held[f_] |= hold_any[fo]
    for f in range(1, 6):
        rest = wrist + off[f - 1]
        rest[:, 1] = np.maximum(white_top + pad_c[f - 1] + 0.004, wrist[:, 1] + off[f - 1, 1])
        E = sorted(sch.finger[side][f], key=lambda e: (e['on'], e['touch']))
        A, W_list, Pk = [], [], []
        for i, e in enumerate(E):
            prev_end = E[i - 1]['end'] if i else -1e9
            prev_off = E[i - 1]['off'] if i else -1e9
            t_prev_guard = max(E[i - 1]['on'], times[fr(E[i - 1]['on'])]) if i else -1e9
            t_cur_lim = min(e['on'], times[fr(e['on'])])
            if e['touch'] - prev_off >= 0.025:
                lead = float(min(e['touch'] - prev_off, np.clip(e['touch'] - prev_end - 0.05, LEAD_MIN_S, LEAD_MAX_S)))
                if VARY_V2:
                    l_var = 1.0 + 0.15 * float(organic_wave(e['on'], seed + 1.9 * f + 0.31 * i))
                    r_var = 1.0 + 0.25 * float(organic_wave(e['on'], seed + 2.7 * f + 0.43 * i))
                    lead = float(np.clip(lead * l_var, min(LEAD_MIN_S, e['touch'] - prev_off), e['touch'] - prev_off))
                else:
                    r_var = 1.0
                pm_e = ph_map.get(e['id'], {})
                down_sc = 1.0
                if TOUCH_V2 and pm_e:
                    leg_t = pm_e['legato']
                    stac_t = float(np.clip((0.35 - leg_t) / 0.35, 0.0, 1.0)) * float(np.clip((0.20 - pm_e['dur']) / 0.12, 0.25, 1.0))
                    down_sc = 1.0 - 0.38 * stac_t + 0.18 * leg_t
                t_start = e['touch'] - lead
                my_w = ev_wpos[e['id']]
                c_offs = [
                    o['off'] for o, fo in all_ev
                    if fo != f and o['on'] < e['touch'] and o['off'] > t_start and o['off'] < e['touch'] + 0.015
                    and (abs(ev_wpos[o['id']][1] - my_w[1]) > 0.020 or abs(ev_wpos[o['id']][0] - my_w[0]) > 0.035)
                ]
                if c_offs:
                    t_start = max(t_start, min(e['touch'] - 0.10, max(c_offs) - 0.08))
                    lead = max(0.03, e['touch'] - t_start)
                    down = min(DOWN_S * down_sc, 0.55 * lead)
                    arrive = min(t_cur_lim, e['touch'] - down - min(READY_S * r_var, 0.20 * lead))
                else:
                    down = min(DOWN_S * down_sc, 0.5 * lead)             # the fall onto the key; shorter when there is little time
                    arrive = min(t_cur_lim, e['touch'] - down - min(READY_S * r_var, 0.25 * lead))   # over the key and at lift height before the fall starts
            else:
                # Tight same-finger roll / fast arpeggio: compress glide after previous strike frame so A[i] never erodes E[i-1] at strike
                t_avail = max(0.0, t_cur_lim - t_prev_guard)
                if t_cur_lim - prev_off >= 1.0 / FPS:
                    t_start = max(t_prev_guard + 1e-4, prev_off)
                else:
                    t_start = max(t_prev_guard + 1e-4, min(prev_off, t_prev_guard + 0.35 * t_avail))
                gap_g = max(1e-4, t_cur_lim - t_start)
                arrive = t_start + 0.55 * gap_g
                lead = max(0.010, e['on'] - t_start)
                down = max(0.008, min(DOWN_S, 0.45 * gap_g))
            pm = ph_map.get(e['id'], {})
            loud_v = float(np.clip((vel.get(e['id'], 0.5) - VEL_SOFT) / (VEL_LOUD - VEL_SOFT), 0, 1))
            slow_v = float(organic_wave(e['on'], seed + 1.3 * f + 0.17 * i)) if VARY_V2 else 0.0
            micro_v = float(np.sin(12.9898 * (i + 1) + 78.233 * f + (0.0 if side == 'L' else 1.7)))
            before = HT[HT < e['on'] - CHORD_S]
            busy = float(np.clip((e['on'] - before[-1]) / BUSY_S, BUSY_MIN, 1.0)) if len(before) else 1.0
            if (ANTICIPATION_V4 or REBOUND_V4 or ARTICULATION_V4) and pm:
                loud = (0.35 * loud_v + 0.65 * pm['e_rel']) if dynamic > 0.25 else pm['e_rel']
                if UNIFIED_ARTIC_V41 and not ARTICULATION_V4:
                    lyrical = stac = accent = chord_w = soft_w = 0.0
                else:
                    lyrical, stac, accent, chord_w, soft_w = classify_articulation(pm['legato'], pm['dur'], loud, pm['space'], pm['group_len'])
                ant_s = STYLE_V4['anticipation'] if ANTICIPATION_V4 else 1.0
                reb_s = STYLE_V4['rebound'] if REBOUND_V4 else 1.0
                vary = float(np.clip(1.0 + 0.26 * slow_v + 0.12 * micro_v, 0.60, 1.48)) if VARY_V2 else 1.0
                # Distinct articulation pre-strike anticipation heights (readable at 1x speed).
                base_lyr = 0.0026 + 0.0034 * loud
                base_med = 0.0088 + 0.0115 * loud
                base_stac = 0.0125 + 0.0105 * loud
                base_lift = (
                    base_med
                    + lyrical * (base_lyr - base_med)
                    + stac * (1.0 - lyrical) * (base_stac - base_med)
                    + 0.0075 * accent
                    + 0.0040 * chord_w
                ) * ant_s
                if pm['group_len'] >= 2:
                    lead_rank = pm['rank_hi'] if side == 'R' else (1.0 - pm['rank_hi'])
                    base_lift *= (0.85 + 0.32 * lead_rank)
                # Keep articulation legible even during fast passages instead of collapsing by 0.14x.
                busy_v4 = float(np.clip((e['on'] - before[-1]) / BUSY_S, 0.58, 1.0)) if len(before) else 1.0
                lead_v4 = float(np.clip(lead / 0.24, 0.48, 1.0))
                if CONTACT_SAFE_PREP_V41 and ANTICIPATION_V4:
                    # During rapid wide leaps onto narrow black keys, let the wrist arc carry the leap instead of
                    # cocking the fingertip 24 mm high right before landing (prevents tangential black-key slip).
                    jump_dx = abs(float(SP[e['id']][0] - wrist[fr(t_start), 0]))
                    fast_leap = float(S_((jump_dx - 0.080) / 0.060)) * float(S_((0.24 - (e['on'] - before[-1])) / 0.14)) if len(before) else 0.0
                    blk_cap = (0.0135 if is_black(e['key']) else 0.0175)
                    lift_raw = base_lift * vary * busy_v4 * lead_v4
                    lift = float(np.clip(lift_raw * (1.0 - 0.42 * fast_leap), 0.0022, blk_cap if fast_leap > 0.35 else 0.025))
                else:
                    lift = float(np.clip(base_lift * vary * busy_v4 * lead_v4, 0.0022, 0.028))
                neut = max(0.0, 1.0 - max(lyrical, stac))
                rel_s = float(np.clip(RELEASE_S * (1.28 * lyrical + 0.42 * stac + 0.92 * neut), 0.044, 0.165))
                # Distinct articulation post-release rebound height (m) decoupled from low lyrical lifts.
                reb_m = (
                    (0.0032 + 0.0022 * loud) * lyrical
                    + (0.0145 + 0.0095 * loud) * stac * reb_s
                    + (0.0075 + 0.0065 * loud) * neut * (0.55 + 0.45 * reb_s)
                    + (0.0065 * accent + 0.0055 * chord_w) * reb_s
                ) * (1.0 + 0.18 * slow_v)
                reb = float(np.clip(reb_m / max(lift, 0.0025), 0.25, 2.4))
            elif TOUCH_V2 and pm:
                loud = (0.35 * loud_v + 0.65 * pm['e_rel']) if dynamic > 0.25 else pm['e_rel']
                leg = pm['legato']
                stac = float(np.clip((0.35 - leg) / 0.35, 0.0, 1.0)) * float(np.clip((0.20 - pm['dur']) / 0.12, 0.25, 1.0))
                accent = float(np.clip((loud - 0.55) / 0.45, 0.0, 1.0)) * (0.45 + 0.55 * pm['space'])
                lyrical = leg * (1.0 - 0.60 * accent)
                vary = float(np.clip(1.0 + 0.30 * slow_v + 0.14 * micro_v, 0.55, 1.55)) if VARY_V2 else (1.0 + LIFT_VARIETY * micro_v)
                base_med = 0.0065 + 0.0110 * loud
                base_lyr = 0.0018 + 0.0030 * loud
                base_stac = 0.0075 + 0.0085 * loud
                base_lift = base_med + lyrical * (base_lyr - base_med) + stac * (1.0 - lyrical) * (base_stac - base_med) + 0.0045 * accent
                if pm['group_len'] >= 2:
                    lead_rank = pm['rank_hi'] if side == 'R' else (1.0 - pm['rank_hi'])
                    base_lift *= (0.86 + 0.30 * lead_rank)
                lift = base_lift * vary * busy * float(np.clip(lead / 0.32, 0.32, 1.0))
                neut = max(0.0, 1.0 - max(lyrical, stac))
                rel_s = float(np.clip(RELEASE_S * (1.18 * lyrical + 0.52 * stac + 0.95 * neut), 0.058, 0.16))
                reb = (0.35 * lyrical + 1.08 * stac + 0.60 * neut) * (1.0 + 0.22 * slow_v)
            else:
                vary = (1.0 + 0.18 * slow_v + 0.09 * micro_v) if VARY_V2 else (1.0 + LIFT_VARIETY * micro_v)
                lift = (LIFT_SOFT_M + (LIFT_LOUD_M - LIFT_SOFT_M) * loud_v) * vary * busy * float(np.clip(lead / 0.35, 0.35, 1.0))
                rel_s, reb, lyrical, stac, accent = RELEASE_S, 0.6, 0.0, 0.0, 0.0
            up = S_((times - t_start) / max(arrive - t_start, 1e-6))
            a_e = np.where(times <= max(e['off'], times[fr(e['on'])]), up, 1 - S_((times - e['off']) / rel_s))
            t_drop = max(e['touch'], arrive)
            drop_ramp = S_((times - (t_drop - down)) / max(down, 1e-6))
            if CONTACT_SAFE_PREP_V41 and ANTICIPATION_V4:
                far_pull = S_((np.abs(SP[e['id']][0] - wrist[:, 0]) - 0.095) / 0.055)
                held_prep = 0.13 - 0.07 * far_pull
                prep_cap = np.where(other_held[f - 1], held_prep, 0.52)
            else:
                prep_cap = np.where(other_held[f - 1], 0.28 if ANTICIPATION_V4 else 0.12, 0.56 if ANTICIPATION_V4 else 0.35)
            is_coord_slot = bool(SLOT_VERT and slot_plan and e['id'] in slot_plan['slot_ids'] and f >= 2)
            slot_rl_e = 1.0
            if is_coord_slot:
                for sk_e in slot_plan['slot_knots']:
                    if sk_e['id'] == e['id']:
                        slot_rl_e = float(sk_e['relax'])
                        break
                # Hold tip laterally centered over the slot before vertical entry and until vertical exit clears black keys.
                nxt_on_f = E[i + 1]['touch'] if i + 1 < len(E) else 1e9
                exit_hold_s = min(0.042, max(0.0, 0.5 * (nxt_on_f - e['off']))) * (0.35 + 0.65 * slot_rl_e)
                t_hold_end = max(e['off'], times[fr(e['on'])]) + exit_hold_s
                a_e = np.where(times <= t_hold_end, up, 1 - S_((times - t_hold_end) / max(0.04, rel_s)))
                if slot_rl_e > 0.35:
                    t_vert_in = max(t_start, t_drop - min(0.036, 0.55 * down))
                    align_boost = S_((times - (t_vert_in - 0.040)) / 0.040) * np.where(times <= t_hold_end, 1.0, 0.0)
                    prep_cap = np.maximum(prep_cap, np.where(other_held[f - 1], 0.35, 0.78) * align_boost * slot_rl_e)
            w_e = a_e * np.where(times <= e['off'], prep_cap + (1.0 - prep_cap) * drop_ramp, 1.0)
            u = np.clip((times - (t_drop - down)) / max(down, 1e-6), 0.0, 1.0)
            v = np.clip((times - t_drop) / max(e['on'] - t_drop, 1e-6), 0.0, 1.0)
            r = S_((times - e['off']) / max(e['end'] - e['off'] + 0.06 * (rel_s / RELEASE_S), 1e-6))
            sp = SP[e['id']]
            p = np.tile(sp, (nf, 1))
            ps_v4 = e.get('press_shape', 0.0) if ATTACK_DYN_V4 else 0.0
            v_dep = solver.attack_curve(v, ps_v4) if ps_v4 else (1.0 - (1.0 - v) ** 2)
            p[:, 1] = sp[1] + pad_c[f - 1] + np.where(times <= e['off'], lift * (1 - u * u) - TRAVEL_M * v_dep,
                                                      -TRAVEL_M * (1 - r) + reb * lift * r)
            if is_coord_slot:
                # Enter and exit vertically above black-key tops before lateral travel.
                clear_y = black_top + pad_c[f - 1] + SLOT_CLEAR_Y_EXTRA_M
                t_vert_in = max(t_start, t_drop - min(0.036, 0.55 * down))
                prev_x_gap = abs(float(sp[0] - SP[E[i - 1]['id']][0])) if i else abs(float(sp[0] - wrist[fr(t_start), 0]))
                if prev_x_gap > 0.010:
                    in_drop = S_((times - t_vert_in) / max(0.016, t_drop - t_vert_in))
                    ent_y = clear_y + (sp[1] + pad_c[f - 1] - clear_y) * in_drop
                    p[:, 1] = np.where(times < t_drop, np.maximum(p[:, 1], ent_y), p[:, 1])
                r_up = S_((times - e['off']) / 0.045)
                exit_y = sp[1] + pad_c[f - 1] - TRAVEL_M + (clear_y - (sp[1] + pad_c[f - 1] - TRAVEL_M)) * r_up
                p[:, 1] = np.where(times > e['off'], np.maximum(p[:, 1], exit_y), p[:, 1])
            if TOUCH_V2 and pm:
                is_slot_k = ((e['key'] + 9) % 12) in (2, 7, 9)
                in_slot_w = is_coord_slot or ((not is_black(e['key'])) and ((sp[2] < black_front_z + 0.014) or (is_slot_k and sp[2] < black_front_z + 0.022)) and (f >= 2))
                # Subtle curved Z approach and inward release caress (strictly zero across [t_drop, off] and at strike).
                # Never poke deeper into a black-key slot on approach when striking a deep white key.
                z_sc = 0.0 if in_slot_w else (0.45 if is_black(e['key']) else 1.0)
                z_gain_v4 = (1.35 * STYLE_V4['rebound']) if REBOUND_V4 else 1.0
                z_pre = -(0.0045 * lyrical + 0.0028 * accent + 0.0012) * z_sc * (1.0 - u) * np.where(times < min(t_drop, t_cur_lim), 1.0, 0.0)
                z_post_sc = (0.0 if is_coord_slot else 0.35) if in_slot_w else z_sc
                z_post = (0.0048 * max(lyrical, pm['space_next']) + 0.0068 * z_gain_v4 * stac + 0.0015) * z_post_sc * r * np.where(times > e['off'], 1.0, 0.0)
                p[:, 2] = sp[2] + z_pre + z_post
                if in_slot_w and not is_coord_slot:
                    # Lift cleanly straight UP above black-key tops before sliding sideways out of a narrow white-key slot.
                    r_up = S_((times - e['off']) / 0.045)
                    clear_y = black_top + pad_c[f - 1] + 0.0065
                    exit_y = sp[1] + pad_c[f - 1] - TRAVEL_M + (clear_y - (sp[1] + pad_c[f - 1] - TRAVEL_M)) * r_up
                    p[:, 1] = np.where(times > e['off'], np.maximum(p[:, 1], exit_y), p[:, 1])
            # V5 Phase 5 Predictive Clearance: apply smooth pre-slot approach lift above black-key crown
            if v5_plan and v5_plan.get('clear_plan'):
                ov_e = v5_plan['clear_plan']['tip_overrides'].get(e['id'])
                if ov_e and ov_e.get('pre_lift_extra_m', 0.0) > 0.0:
                    pre_m = (times >= e['touch'] - 0.16) & (times < e['touch'] - 0.025)
                    if pre_m.any():
                        u_c = (times[pre_m] - (e['touch'] - 0.16)) / 0.135
                        bell_c = np.sin(np.pi * np.clip(u_c, 0.0, 1.0)) ** 0.7
                        floor_c = black_top + pad_c[f - 1] + 0.0045 + ov_e['pre_lift_extra_m'] * bell_c
                        p[pre_m, 1] = np.maximum(p[pre_m, 1], floor_c)
            A.append(a_e); W_list.append(w_e); Pk.append(p)
        # a later note of the same finger takes over cleanly from all earlier notes (partition of unity, no multi-note leak)
        rem = np.ones(nf)
        for i in range(len(A) - 1, -1, -1):
            a_raw = A[i]
            A[i] = a_raw * rem
            W_list[i] = W_list[i] * rem
            rem = rem * (1.0 - a_raw)
        NUM[f - 1] = sum((a_[:, None] * p_ for a_, p_ in zip(A, Pk)), np.zeros((nf, 3)))
        DEN[f - 1] = sum(A, np.zeros(nf))
        W_ACT[f - 1] = sum(W_list, np.zeros(nf))
        REST[f - 1] = rest
    # resting fingers follow their neighbours' reach in 3D (tendon coupling) and gather compactly when idle
    on = np.minimum(1.0, DEN)
    active_p = np.where(DEN[..., None] > 0, NUM / np.maximum(DEN, 1e-9)[..., None], REST)
    reach = (active_p - REST) * on[..., None]   # (5,nf,3)
    sgn = -1.0 if side == 'L' else 1.0
    mean_rx = (on * reach[:, :, 0]).sum(0) / np.maximum(on.sum(0), 1.0)
    gather = np.array([0.009, 0.003, 0.0, -0.003, -0.005]) * sgn
    if 'gather' in EXP:   # idle fingers fold in closer (relaxed hand), the thumb and little finger most
        gather = np.array([0.014, 0.005, 0.0, -0.005, -0.009]) * sgn
    # 'hover': while the hand travels sideways (or is about to), idle fingers ride above the black keys instead of
    # sitting in the gaps between them, so the move never has to pop them out of a groove
    if 'hover' in EXP or PLAY_V2:
        from scipy.ndimage import gaussian_filter1d, maximum_filter1d
        vx = np.abs(np.gradient(wrist[:, 0]) * FPS)
        moving = maximum_filter1d((vx > 0.06).astype(float), size=int(0.25 * FPS), origin=-int(0.12 * FPS))
        moving = np.clip(gaussian_filter1d(moving, 3.0), 0.0, 1.0)
    else:
        moving = np.zeros(nf)
    # 'octave': thumb and little finger both down (octave, wide dyad): the idle 2-3-4 stay folded near the middle of
    # the hand instead of following the stretch outward like a fan (user 2026-11-23)
    span_on = np.minimum(on[0], on[4]) if 'octave' in EXP else np.zeros(nf)
    for f in range(5):
        share_x = 0.45 * mean_rx + sum((0.30 * NEIGHBOUR ** abs(f - j)) * reach[j, :, 0] for j in range(5) if j != f)
        fold = span_on * (1.0 if 1 <= f <= 3 else 0.0)
        REST[f, :, 0] += (np.clip(share_x, -0.018, 0.018) * (1.0 - 0.85 * fold) + gather[f] * (1.0 + 1.5 * fold)) * (1.0 - on[f])
        REST[f, :, 1] += 0.003 * fold * (1.0 - on[f])
        if f >= 1:
            share_z = sum((0.35 * NEIGHBOUR ** abs(f - j)) * reach[j, :, 2] for j in range(1, 5) if j != f)
            REST[f, :, 2] += np.clip(share_z, -0.010, 0.010) * (1.0 - on[f])
            blk_hover = np.maximum(S_((black_front_z + 0.016 - REST[f, :, 2]) / 0.024), moving)
            if 'rest' in EXP:
                # tendons: an idle finger next to a pressing one goes down with it and may rest ON the key surface
                # (touch without pressing, never through it); it no longer has to hover 4 mm above white keys and
                # 5.5 mm above black ones (user 2026-11-23: idle fingers hung stiffly in the air)
                dip_y = sum(0.55 * np.minimum(0.0, reach[j, :, 1]) for j in (f - 1, f + 1) if 1 <= j < 5)
                REST[f, :, 1] = np.maximum(rest_y[f] - 0.012, REST[f, :, 1] + np.clip(dip_y, -0.012, 0.0) * (1.0 - on[f]))
                min_rest_y = white_top + pad_c[f] + 0.0005 + blk_hover * (black_top - white_top)
            else:
                dip_k, dip_cap = (0.32, 0.0045) if PLAY_V2 else (0.24, 0.0035)
                dip_y = sum(dip_k * np.minimum(0.0, reach[j, :, 1]) for j in (f - 1, f + 1) if 1 <= j < 5)
                dip_gate = (1.0 - 0.45 * blk_hover) if PLAY_V2 else (1.0 - blk_hover)
                REST[f, :, 1] = np.maximum(rest_y[f] - dip_cap, REST[f, :, 1] + np.clip(dip_y, -dip_cap, 0.0) * dip_gate * (1.0 - on[f]))
                min_rest_y = white_top + pad_c[f] + 0.004 + blk_hover * (black_top - white_top + 0.0055)
            if VARY_V2:
                hv_y = organic_wave(times, seed + 4.3 * f + 19.0, freqs=(0.14, 0.24, 0.39))
                hv_z = organic_wave(times, seed + 5.9 * f + 29.0, freqs=(0.11, 0.20))
                REST[f, :, 1] += (0.0036 * hv_y) * (1.0 - on[f])
                REST[f, :, 2] += (0.0028 * hv_z) * (1.0 - on[f])
            REST[f, :, 1] = np.maximum(REST[f, :, 1], min_rest_y)
    tu_env = np.zeros(nf)
    po_env = np.zeros(nf)
    if BIOMECH:
        for c in _detect_thumb_crossings(sch, side):
            if c['kind'] == 'under':
                env = np.clip((times - (c['t_next'] - 0.22)) / 0.10, 0.0, 1.0) * np.clip(((c['t_next'] + 0.05) - times) / 0.08, 0.0, 1.0)
                tu_env = np.maximum(tu_env, env)
            else:
                env = np.clip((times - (c['t_next'] - 0.18)) / 0.08, 0.0, 1.0) * np.clip(((c['t_next'] + 0.06) - times) / 0.06, 0.0, 1.0)
                po_env = np.maximum(po_env, env)
        REST[0, :, 2] += (0.006 * tu_env) * (1.0 - on[0])
    min_dx = 0.011
    for _ in range(2):
        cur_x = (1.0 - on) * REST[:, :, 0] + on * active_p[:, :, 0]
        for f in range(4):
            gap = sgn * (cur_x[f + 1] - cur_x[f])
            need = np.maximum(0.0, min_dx - gap)
            if BIOMECH and f == 0:
                need = need * (1.0 - np.maximum(tu_env, po_env))
            w0, w1 = 1.0 - on[f], 1.0 - on[f + 1]
            ws = np.maximum(w0 + w1, 1e-6)
            REST[f, :, 0] -= sgn * need * (w0 / ws) * (w0 > 0)
            REST[f + 1, :, 0] += sgn * need * (w1 / ws) * (w1 > 0)
            cur_x = (1.0 - on) * REST[:, :, 0] + on * active_p[:, :, 0]
    for f in range(1, 6):
        num, den, rest = NUM[f - 1], DEN[f - 1], REST[f - 1]
        wr = np.maximum(0.0, 1.0 - den)
        tips[:, f - 1] = (wr[:, None] * rest + num) / (wr + den)[:, None]
        if f >= 2:
            blk_hover_f = np.maximum(S_((black_front_z + 0.016 - REST[f - 1, :, 2]) / 0.024), moving)
            w_rest_f = W_REST + 0.14 * blk_hover_f
        else:
            w_rest_f = W_REST
        weight[:, f - 1] = w_rest_f + (W_ON - w_rest_f) * np.minimum(1.0, W_ACT[f - 1])
        E = sorted(sch.finger[side][f], key=lambda e: (e['on'], e['touch']))
        for idx, e in enumerate(E):                        # the choreography itself must put the pad over its key
            i = fr(e['on'])
            if idx + 1 < len(E) and fr(E[idx + 1]['on']) == i:
                continue
            if den[i] < 1.05:
                worst = max(worst, float(np.linalg.norm(tips[i, f - 1, [0, 2]] - SP[e['id']][[0, 2]])))
    return tips, weight, worst


def pad_centres(th, X):
    """(N,5,3) pad centres: mean of each fingertip's skin point cloud."""
    return th.fit_targets(X)[0]


def _fit_chunk(th, hs, wrist, tips, weight, dev, wflex_wave=None, cross_roll_wave=None, extra_waves=None, v5_slice=None, slot_slice=None, arm_slice=None):
    """GPU fit of one chunk of DOF frames to the wrist and pad-centre targets with expressive forearm rotation & wrist cushion."""
    from scipy.ndimage import gaussian_filter1d
    T = lambda a: torch.as_tensor(np.asarray(a), dtype=torch.float32, device=dev)
    scale = np.full(29, DEG); scale[:3] = 1e-3
    st = T(scale)
    sgn = -1.0 if hs.side == 'L' else 1.0
    home_frame = np.tile(hs.home, (len(wrist), 1))
    # Seated pianist shoulder/elbow pivot yaw tracking
    if arm_slice is not None:
        home_frame[:, 3] = arm_slice['arm_yaw']
        home_frame[:, 4] = arm_slice['arm_pitch']
    elif BIOMECH:
        sh_x = -0.223 if hs.side == 'L' else 0.153
        home_frame[:, 3] = np.clip(-0.58 * np.arctan2(wrist[:, 0] - sh_x, 0.406), -0.34, 0.34)
    else:
        elbow_x = -0.24 if hs.side == 'L' else 0.24
        home_frame[:, 3] = np.clip(0.36 * (elbow_x - wrist[:, 0]), -0.32, 0.32)
    # Anticipatory Taubman forearm rotation + palm-led yaw aim, smoothly calmed while a finger is pinned in a slot or multi-hold
    w_act = np.clip((weight - W_REST) / (W_ON - W_REST), 0.0, 1.0)
    chord_damp = 1.0 - 0.80 * np.minimum(w_act[:, 0], w_act[:, 4])
    multi_pin = np.clip((w_act.sum(1) - 0.90) / 0.90, 0.0, 1.0)
    slot_pin = np.clip(w_act[:, 1:4].max(axis=1), 0.0, 1.0) * np.clip((-0.044 - tips[:, 1:4, 2].min(axis=1)) / 0.022, 0.0, 1.0)
    pin_env = gaussian_filter1d(np.maximum(multi_pin, slot_pin), sigma=2.5, mode='nearest') if PLAY_V2 else np.zeros(len(wrist))
    f_bias = ((w_act @ np.array([-1.0, -0.45, 0.0, 0.45, 1.0])) / (w_act.sum(1) + 0.40)) * chord_damp
    f_lead = np.roll(f_bias, -3); f_lead[-3:] = f_bias[-1]
    f_rot = gaussian_filter1d(f_lead, sigma=4.0, mode='nearest')
    slot_lock_np = slot_slice['slot_lock'] if (SLOT_VELLOCK and slot_slice is not None) else None
    slot_yaw_np = slot_slice['slot_yaw_lock'] if (SLOT_PREYAW and slot_slice is not None) else None
    if PLAY_V2:
        # Subtle palm-led yaw during free/single-note moves; calmed while a finger is pinned so the hand never wags around a slot.
        yaw_calm = (1.0 - 0.80 * pin_env) * ((1.0 - 0.85 * slot_yaw_np) if slot_yaw_np is not None else 1.0)
        home_frame[:, 3] = np.clip(home_frame[:, 3] - sgn * (2.4 * DEG) * f_rot * yaw_calm, -0.38, 0.38)
    vx_sm = gaussian_filter1d(np.gradient(wrist[:, 0]) * FPS, sigma=3.0, mode='nearest')
    vx_lag = np.roll(vx_sm, 2); vx_lag[:2] = vx_sm[0]
    f_rot_deg = (9.5 * STYLE_V4['roll']) if WEIGHT_XFER_V4 else (6.8 if ROTATE_V2 else 5.5)
    roll_gate = (1.0 - 0.24 * pin_env) if WEIGHT_XFER_V4 else ((1.0 - 0.55 * pin_env) if PLAY_V2 else 1.0)
    if slot_yaw_np is not None:
        roll_gate = roll_gate * (1.0 - 0.55 * slot_yaw_np)
    # With dynamic Taubman rotation active, only apply lateral-velocity banking on fast sweeps (>0.16 m/s)
    # so gentle stepwise motion isn't cancelled out right before landing.
    vx_bank = np.sign(vx_sm) * np.maximum(0.0, np.abs(vx_sm) - 0.16) if ROTATE_V2 else vx_sm
    home_frame[:, 5] = hs.home[5] + (-sgn * (f_rot_deg * DEG) * f_rot + np.clip(0.14 * vx_bank, -6.0 * DEG, 6.0 * DEG)) * roll_gate
    if arm_slice is not None and arm_slice.get('roll_cue') is not None:
        # Blend co-planned forearm roll with cross_roll_wave instead of double-stacking.
        cr_part = (cross_roll_wave if cross_roll_wave is not None else 0.0) * roll_gate
        blended_roll = 0.80 * cr_part + 0.20 * arm_slice['roll_cue'] * roll_gate
        blended_roll = np.clip(blended_roll, -17.5 * DEG, 17.5 * DEG)
        home_frame[:, 5] = np.clip(home_frame[:, 5] + blended_roll, -24.5 * DEG, 24.5 * DEG)
    elif cross_roll_wave is not None:
        home_frame[:, 5] += cross_roll_wave * roll_gate
    contact_gate = (
        contact_quiet_scale(
            gaussian_filter1d(w_act.max(axis=1), sigma=0.12 * FPS, mode='nearest'),
            gaussian_filter1d(multi_pin, sigma=0.12 * FPS, mode='nearest'),
        )
        if CONTACT_AWARE_V3 else 1.0
    )
    if extra_waves and extra_waves.get('roll_drift') is not None:
        home_frame[:, 5] += extra_waves['roll_drift'] * roll_gate * contact_gate
    if extra_waves and extra_waves.get('pitch') is not None:
        home_frame[:, 4] += extra_waves['pitch'] * contact_gate
    # Living finger-arch articulation + real anatomical juncturae tendinum coupling (ring strongly bound to middle & pinky)
    act_sm = gaussian_filter1d(w_act, sigma=2.5, axis=0, mode='nearest')
    pip_bias = extra_waves.get('pip_bias') if extra_waves else None
    tend_k = g.TOGETHER_K_V3 if INDEPENDENCE_V3 else ((0.0, 0.28, 0.0, 0.0), (0.24, 0.0, 0.58, 0.0), (0.0, 0.62, 0.0, 0.56), (0.0, 0.0, 0.54, 0.0))
    for fk in range(1, 5):
        if PLAY_V2:
            neigh = sum(tend_k[fk - 1][j] * act_sm[:, j + 1] for j in range(4) if tend_k[fk - 1][j] > 0.0)
            neigh_c = np.minimum(1.0, neigh)
            pip_add = (7.5 * DEG) * act_sm[:, fk] + (4.2 * DEG) * (1.0 - act_sm[:, fk]) * neigh_c
            if pip_bias is not None:
                pb_gate = (1.0 - 0.85 * act_sm[:, fk]) if CONTACT_AWARE_V3 else 1.0
                pip_add = pip_add + pip_bias[:, fk - 1] * pb_gate
            home_frame[:, 14 + 3 * fk] += pip_add
            home_frame[:, 15 + 3 * fk] += pip_add * 0.65
            # Sympathetic MCP flexion follows pressing neighbours downward (never lifting backward like a detached antenna!)
            home_frame[:, 13 + 3 * fk] += (-1.0 * DEG) * act_sm[:, fk] + (4.5 * DEG) * (1.0 - act_sm[:, fk]) * neigh_c
        else:
            neigh = np.zeros(len(wrist))
            if fk > 1:
                neigh += 0.30 * act_sm[:, fk - 1]
            if fk < 4:
                neigh += 0.30 * act_sm[:, fk + 1]
            pip_add = (7.5 * DEG) * act_sm[:, fk] + (2.5 * DEG) * (1.0 - act_sm[:, fk]) * np.minimum(1.0, neigh)
            if pip_bias is not None:
                pip_add = pip_add + pip_bias[:, fk - 1]
            home_frame[:, 14 + 3 * fk] += pip_add
            home_frame[:, 15 + 3 * fk] += pip_add * 0.65
            home_frame[:, 13 + 3 * fk] += (-1.5 * DEG) * act_sm[:, fk] - (1.0 * DEG) * (1.0 - act_sm[:, fk]) * np.minimum(1.0, neigh)
    if wflex_wave is not None:
        wf_lo, wf_hi = (-19.0 * DEG, 25.0 * DEG) if PHRASING_V4 else ((-11.0 * DEG, 15.5 * DEG) if PLAY_V2 else (-8.5 * DEG, 12.5 * DEG))
        home_frame[:, 6] = hs.home[6] + np.clip(wflex_wave, wf_lo, wf_hi)
    # Supple wrist lateral follow-through trails slightly behind fast lateral sweeps, calmed during held slots
    dev_gate = ((1.0 - 0.65 * pin_env) if PLAY_V2 else 1.0) * ((1.0 - 0.85 * slot_yaw_np) if slot_yaw_np is not None else 1.0)
    dev_rot_deg, dev_pos_k = (3.2, 0.28) if PLAY_V2 else (3.5, 0.32)
    if arm_slice is not None and arm_slice.get('wdev_comp') is not None:
        # Counter-deviate hand square over keys against forearm elbow yaw, clamped inside V2 ulnar bound.
        dev_base = arm_slice['wdev_comp'] * (1.0 - 0.35 * pin_env)
        home_frame[:, 7] = np.clip(
            hs.home[7] + dev_base + 0.35 * (sgn * (dev_rot_deg * DEG) * f_rot - np.clip(0.10 * vx_lag, -4.0 * DEG, 4.0 * DEG)) * dev_gate,
            -16.5 * DEG, 16.5 * DEG,
        )
    else:
        home_frame[:, 7] = np.clip(
            hs.home[7] + (sgn * (dev_rot_deg * DEG) * f_rot + dev_pos_k * (wrist[:, 0] - np.median(wrist[:, 0])) - np.clip(0.14 * vx_lag, -6.5 * DEG, 6.5 * DEG)) * dev_gate,
            -15.0 * DEG, 15.0 * DEG,
        )
    # V5 Stage-1 seeding: align initial DOF manifold with Phrase Plan (roll/dev) & Finger Articulation/Memory
    v5_dip_free = False
    v5_ratio_t = th.ratio
    v5_dip_bias_t = None
    if v5_slice is not None:
        if v5_slice.get('arm_roll') is not None:
            home_frame[:, 5] = hs.home[5] + np.clip(v5_slice['arm_roll'], -24.0 * DEG, 24.0 * DEG)
        if v5_slice.get('wrist_dev') is not None:
            home_frame[:, 7] = np.clip(hs.home[7] + v5_slice['wrist_dev'], -15.0 * DEG, 15.0 * DEG)
        fctx = v5_slice.get('finger_ctx')
        if fctx is not None:
            sw = fctx['strike_w']
            mw = fctx['mem_w']
            for fk_i in range(4):
                col_m = 16 + 3 * fk_i
                tgt_m = (1.0 - sw[:, fk_i]) * fctx['mem_mcp_deg'][:, fk_i] + sw[:, fk_i] * fctx['strike_mcp_deg'][:, fk_i]
                tgt_p = (1.0 - sw[:, fk_i]) * fctx['mem_pip_deg'][:, fk_i] + sw[:, fk_i] * fctx['strike_pip_deg'][:, fk_i]
                tgt_d = (1.0 - sw[:, fk_i]) * fctx['mem_dip_deg'][:, fk_i] + sw[:, fk_i] * fctx['strike_dip_deg'][:, fk_i]
                blend_f = np.clip(np.maximum(sw[:, fk_i], mw[:, fk_i]), 0.0, 1.0)
                home_frame[:, col_m] = home_frame[:, col_m] + blend_f * (tgt_m * DEG - home_frame[:, col_m])
                home_frame[:, col_m + 1] = home_frame[:, col_m + 1] + blend_f * (tgt_p * DEG - home_frame[:, col_m + 1])
                home_frame[:, col_m + 2] = home_frame[:, col_m + 2] + blend_f * (tgt_d * DEG - home_frame[:, col_m + 2])
            # Contextual thumb seeding (including anticipatory thumb-under preparation)
            tw_v5 = np.clip(fctx['th_w'], 0.0, 1.0)
            home_frame[:, 13] = home_frame[:, 13] + tw_v5 * (fctx['th_cmc_deg'] * DEG - home_frame[:, 13])
            home_frame[:, 14] = home_frame[:, 14] + tw_v5 * (fctx['th_mcp_deg'] * DEG - home_frame[:, 14])
            home_frame[:, 15] = home_frame[:, 15] + tw_v5 * (fctx['th_ip_deg'] * DEG - home_frame[:, 15])
            home_frame[:, 28] = home_frame[:, 28] + tw_v5 * (fctx['th_roll_deg'] * DEG - home_frame[:, 28])
            v5_dip_free = True
            v5_ratio_t = T(fctx['dip_ratio'])
            v5_dip_bias_t = T(fctx['dip_bias_deg'] * DEG)
    X0 = home_frame.copy(); X0[:, :3] = wrist
    Z = torch.nn.Parameter(T(X0 / scale))
    lo_np, hi_np = hs.lo.copy(), hs.hi.copy()
    if getattr(g, 'SPLAY_CAP_V2', False):
        lo_np[9:13] = np.maximum(lo_np[9:13], np.deg2rad(g.ANAT_ABD_LO_DEG[hs.side]))
        hi_np[9:13] = np.minimum(hi_np[9:13], np.deg2rad(g.ANAT_ABD_HI_DEG[hs.side]))
        lo_np[[16, 19, 22, 25]] = np.maximum(lo_np[[16, 19, 22, 25]], np.deg2rad(-2.0))
        hi_np[[16, 19, 22, 25]] = np.minimum(hi_np[[16, 19, 22, 25]], np.deg2rad(54.0))
    zh = T(home_frame / scale); zlo, zhi = T(lo_np / scale), T(hi_np / scale)
    dlo_t, dhi_t = T(lo_np[15:28:3]), T(hi_np[15:28:3])
    wp = torch.full((29,), W_PRIOR_FINGER, device=dev); wp[:3] = 0.0; wp[3:8] = W_PRIOR_WRIST
    wp[4] = 2.5                                            # hold forearm level near PLAY_PITCH_DEG instead of dropping the elbow
    if PLAY_V4:
        wp[5] = 1.65                                       # preserve V4 forearm weight-transfer rotation into Stage 2
        wp[6] = 1.85                                       # preserve V4 wrist phrasing circles & sink-and-bloom
    elif PLAY_V2:
        wp[5] = 0.55                                       # guide Taubman rotation without clamping IK freedom
        wp[6] = 0.65                                       # pass planned wrist circles & sink-and-bloom into Stage 2 refine
    wp[[3, 7]] = W_PRIOR_TURN; wp[8:13] = W_PRIOR_ABD      # turn the hand toward a far key instead of fanning the fingers
    wp_frame = wp[None, :].expand(len(wrist), -1).clone()
    slot_lock_t = T(slot_lock_np) if slot_lock_np is not None else None
    slot_yaw_t = T(slot_yaw_np) if slot_yaw_np is not None else None
    slot_fw_t = T(slot_slice['slot_f_w']) if (SLOT_PREYAW and slot_slice is not None) else None
    slot_walls_t = T(slot_slice['slot_walls']) if (SLOT_PREYAW and slot_slice is not None) else None
    slot_btop = float(slot_slice.get('black_top', 0.0125)) if (SLOT_PREYAW and slot_slice is not None) else 0.0125
    if slot_yaw_t is not None:
        wp_frame[:, 3] = wp_frame[:, 3] * (1.0 + 2.5 * slot_yaw_t)
        wp_frame[:, 7] = wp_frame[:, 7] * (1.0 + 2.5 * slot_yaw_t)
    if SPAN_SAFE_V41 and PLAY_V4:
        # Relax Stage-1 roll/flex stiffness specifically on wide octaves & multi-holds (not single-note melodies).
        wide_s1 = gaussian_filter1d(np.maximum(np.minimum(w_act[:, 0], w_act[:, 4]), multi_pin), sigma=2.5, mode='nearest')
        w1_t = T(np.clip(wide_s1, 0.0, 1.0))
        wp_frame[:, 5] = wp_frame[:, 5] * (1.0 - 0.65 * w1_t)
        wp_frame[:, 6] = wp_frame[:, 6] * (1.0 - 0.55 * w1_t)
    mcp = slice(16, 28, 3)                                 # fingers 2-5 knuckle flexion
    pip = slice(17, 28, 3)                                 # fingers 2-5 PIP flexion
    dip = slice(18, 28, 3)                                 # fingers 2-5 DIP flexion
    tendon_lim = (
        T(g.COUPLE_LIM_V3_DEG)[None, :, :]
        if INDEPENDENCE_V3 else
        T([22.0, 16.0, 16.0] if PLAY_V2 else [24.0, 20.0, 20.0])[None, :, None]
    )
    tw, tt, ww = T(wrist * 1000), T(tips * 1000), T(weight)
    w_act_t = T(w_act)
    w_xyz = T([1.0, 1.85 if PHRASING_V4 else 0.75, 1.0])   # preserve V4 phrasing height while letting subtle arm weight absorb
    n = len(wrist)
    use_graph = (dev.type == 'cuda') and (os.environ.get('REFINE_NO_GRAPH') != '1')
    lr_t = torch.tensor(LR, dtype=torch.float32, device=dev)
    sched = None
    if use_graph:
        try:
            opt = torch.optim.Adam([Z], lr=lr_t, fused=True, capturable=True)
        except (TypeError, RuntimeError):
            use_graph = False
    if not use_graph:
        try:
            opt = torch.optim.Adam([Z], lr=LR, fused=(dev.type == 'cuda'))
        except (TypeError, RuntimeError):
            opt = torch.optim.Adam([Z], lr=LR)
        sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, ITERS, eta_min=LR * 0.05)

    pair_min_s1 = T([-13.5, -7.2, -8.2])[None, :] if ANTI_SCISSOR_V5 else None
    def _fit_step():
        opt.zero_grad(set_to_none=False)
        X = g.full_x(Z, st, v5_ratio_t, dip_free=v5_dip_free, dip_bias=v5_dip_bias_t, distal_lo=dlo_t, distal_hi=dhi_t)
        tip_c, R2_g, palm_axis_g = th.fit_targets(X)
        e_t = (((tip_c * 1000 - tt).pow(2).sum(-1)) * ww).sum() / n
        if slot_lock_t is not None:
            e_w_mult = torch.stack([1.0 + 2.0 * slot_lock_t, torch.ones_like(slot_lock_t), 1.0 + 1.5 * slot_lock_t], dim=1)
            e_w = ((Z[:, :3] - tw).pow(2) * w_xyz * e_w_mult).sum() / n
        else:
            e_w = ((Z[:, :3] - tw).pow(2) * w_xyz).sum() / n
        slot_loss = 0.0
        if slot_lock_t is not None:
            vx_mm_s = torch.abs(Z[1:, 0] - Z[:-1, 0]) * FPS
            sl_pair = 0.5 * (slot_lock_t[:-1] + slot_lock_t[1:])
            slot_loss = slot_loss + (0.025 * (torch.relu(vx_mm_s - 55.0).pow(2) * sl_pair).sum() / n)
        if slot_yaw_t is not None:
            sy_pair = 0.5 * (slot_yaw_t[:-1] + slot_yaw_t[1:])
            slot_loss = slot_loss + (0.8 * ((Z[1:, 3] - Z[:-1, 3]).pow(2) + (Z[1:, 7] - Z[:-1, 7]).pow(2)) * sy_pair).sum() / n
            # Keep fingers 2-5 laterally centered inside adjacent black-key walls while below black-key tops.
            in_slot_h = torch.sigmoid((slot_btop + 0.006 - tip_c[:, 1:, 1]) / 0.003)
            tip_x_m = tip_c[:, 1:, 0]
            pen_lo = torch.relu((slot_walls_t[:, :, 0] + SLOT_WALL_PAD_M - tip_x_m) * 1000.0)
            pen_hi = torch.relu((tip_x_m - (slot_walls_t[:, :, 1] - SLOT_WALL_PAD_M)) * 1000.0)
            slot_loss = slot_loss + 3.5 * ((pen_lo.pow(2) + pen_hi.pow(2)) * slot_fw_t * in_slot_h).sum() / n
        acc = Z[2:] - 2 * Z[1:-1] + Z[:-2]
        jerk = Z[3:] - 3 * Z[2:-1] + 3 * Z[1:-2] - Z[:-3]
        d_abd = sgn * (Z[:, 10:13] - Z[:, 9:12])
        lig = (0.8 * torch.relu(-1.0 - d_abd).pow(2).sum() + 0.25 * torch.relu(d_abd - 9.0).pow(2).sum()
               + 0.04 * d_abd.pow(2).sum() + 0.08 * Z[:, 10].pow(2).sum()) / n
        if pair_min_s1 is not None:
            lig = lig + 6.0 * torch.relu(pair_min_s1 - d_abd).pow(2).sum() / n
        abd_lim = (0.6 * torch.relu(Z[:, 9:12].abs() - 10.0).pow(2).sum() + 0.4 * torch.relu(Z[:, 12].abs() - 14.0).pow(2).sum()) / n
        thumb_splay_s1 = (
            0.35 * (1.0 - w_act_t[:, 0]) * torch.relu(-4.0 - Z[:, 13]).pow(2)
            + 0.18 * (1.0 - w_act_t[:, 0]) * (Z[:, 13] - zh[:, 13]).pow(2)
            + (0.30 * torch.relu(-14.0 - Z[:, 13]).pow(2) + 0.25 * torch.relu(5.0 - Z[:, 14]).pow(2)
               if PLAY_V2 else 0.12 * torch.relu(Z[:, 8].abs() - 18.0).pow(2))
        ).sum() / n
        z5 = Z[:, 13:28].view(n, 5, 3)
        df = z5[:, 2:5, :2] - z5[:, 1:4, :2]
        tendon = (torch.relu(df.abs() - tendon_lim).pow(2).sum() + 0.01 * df.pow(2).sum()) / n
        # Stage-1 distal steepness + MCP claw guard matching real pianist touch (active steep 58-72 deg, hook wall >80 deg)
        steep_s1 = g.distal_curl_deg(R2_g[:, 1:, :, 1], palm_axis_g)
        steep_guard = (0.3 * torch.relu(steep_s1 - 68.0).pow(2).sum() + 6.0 * torch.relu(steep_s1 - 80.0).pow(2).sum()) / n
        mcp_cap = 1.5 * torch.relu(Z[:, mcp] - 40.0).pow(2).sum() / n
        pip_curl = torch.relu(Z[:, pip] - 42.0).pow(2).sum() / n
        straight_poker = 1.2 * torch.relu(12.0 - Z[:, pip]).pow(2).sum() / n
        total_curl = Z[:, mcp] + Z[:, pip] + Z[:, dip]
        curl_cap = 0.4 * torch.relu(total_curl - 82.0).pow(2).sum() / n
        loss = e_t + e_w + slot_loss + ((Z - zh).pow(2) * wp_frame).sum() / n + W_ACC * acc.pow(2).sum() / n + W_JERK * jerk.pow(2).sum() / n \
            + W_HYPER * torch.relu(1.0 - Z[:, mcp]).pow(2).sum() / n + lig + abd_lim + thumb_splay_s1 + 0.12 * tendon \
            + 0.15 * pip_curl + straight_poker + curl_cap + steep_guard + mcp_cap
        loss.backward()
        opt.step()
        with torch.no_grad():
            Z.data.clamp_(zlo, zhi)

    cg = None
    for it in range(ITERS):
        if sched is None:
            lr_t.fill_(LR * 0.05 + 0.5 * (LR - LR * 0.05) * (1.0 + float(np.cos(np.pi * it / ITERS))))
        if (not use_graph) or it == 0:
            _fit_step()
            if sched is not None:
                sched.step()
        else:
            if cg is None:
                try:
                    s_cap = torch.cuda.Stream()
                    s_cap.wait_stream(torch.cuda.current_stream())
                    with torch.cuda.stream(s_cap):
                        cg = torch.cuda.CUDAGraph()
                        with torch.cuda.graph(cg):
                            _fit_step()
                    torch.cuda.current_stream().wait_stream(s_cap)
                except RuntimeError as exc:
                    print(f'  own_gen fit CUDAGraph fallback to eager at iter {it}: {exc}', flush=True)
                    use_graph = False
                    cg = None
            if cg is not None:
                cg.replay()
            else:
                _fit_step()
    with torch.no_grad():
        X = g.full_x(Z, st, v5_ratio_t, dip_free=v5_dip_free, dip_bias=v5_dip_bias_t, distal_lo=dlo_t, distal_hi=dhi_t)
        err = (pad_centres(th, X) * 1000 - tt).norm(dim=-1)
        on = ww > 0.9 * W_ON
        e_on = float(err[on].median()) if on.any() else 0.0
    return X.double().cpu().numpy(), round(e_on, 2), round(float(err[~on].median()), 2)


def _slice_v5(v5_plan, a, b):
    if not v5_plan or not v5_plan.get('active'):
        return None
    out = {}
    for k in ('arm_roll', 'wrist_dev'):
        if v5_plan.get(k) is not None:
            out[k] = v5_plan[k][a:b]
    fctx = v5_plan.get('finger_ctx')
    if fctx is not None:
        out['finger_ctx'] = {
            k: (v[a:b] if isinstance(v, np.ndarray) else v)
            for k, v in fctx.items()
        }
    return out


def _slice_arm_plan(arm_plan, a, b):
    if not arm_plan:
        return None
    return {
        k: (v[a:b] if isinstance(v, np.ndarray) else v)
        for k, v in arm_plan.items()
    }


def fit(th, hs, wrist, tips, weight, dev, wflex_wave=None, cross_roll_wave=None, chunk=None, overlap=120, extra_waves=None, v5_plan=None, slot_plan=None, arm_plan=None):
    """GPU fit of all DOF frames, chunked for long songs so 8 GB VRAM never overflows."""
    if chunk is None:
        chunk = 8000 if (dev.type == 'cuda' and torch.cuda.get_device_properties(0).total_memory >= 7.5 * (1024 ** 3)) else 4500
    nf = len(wrist)
    if nf <= chunk + 2 * overlap:
        return _fit_chunk(th, hs, wrist, tips, weight, dev, wflex_wave=wflex_wave, cross_roll_wave=cross_roll_wave, extra_waves=extra_waves, v5_slice=_slice_v5(v5_plan, 0, nf), slot_slice=_slice_slot_plan(slot_plan, 0, nf), arm_slice=_slice_arm_plan(arm_plan, 0, nf))
    step = chunk - overlap
    out = np.zeros((nf, 29), float); wsum = np.zeros(nf); e_ons, e_rests = [], []
    for a in range(0, nf - overlap, step):
        b = nf if nf - a <= chunk + 2 * overlap else min(nf, a + chunk)
        w = np.ones(b - a)
        if a > 0:
            w[:overlap] = np.linspace(0, 1, overlap + 2)[1:-1]
        if b < nf:
            w[-overlap:] = np.linspace(1, 0, overlap + 2)[1:-1]
        wf_c = wflex_wave[a:b] if wflex_wave is not None else None
        cr_c = cross_roll_wave[a:b] if cross_roll_wave is not None else None
        ew_c = {k: (v[a:b] if v is not None else None) for k, v in extra_waves.items()} if extra_waves else None
        Xc, eo, er = _fit_chunk(th, hs, wrist[a:b], tips[a:b], weight[a:b], dev, wflex_wave=wf_c, cross_roll_wave=cr_c, extra_waves=ew_c, v5_slice=_slice_v5(v5_plan, a, b), slot_slice=_slice_slot_plan(slot_plan, a, b), arm_slice=_slice_arm_plan(arm_plan, a, b))
        out[a:b] += w[:, None] * Xc; wsum[a:b] += w; e_ons.append(eo); e_rests.append(er)
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        if b == nf:
            break
    return out / wsum[:, None], round(float(np.median(e_ons)), 2), round(float(np.median(e_rests)), 2)


def generate(source, name, start=0.0, end=None, refine=True, anatomical=False, hold_lock=False, calm_arm=False, natural_hand=False, rig='v7', articulate=False, iters=None, write_output=True):
    if os.environ.get('OWN_REFINE') == '0':
        refine = False
    dev = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    c = time.perf_counter()
    kb = Keyboard()
    src = load_source(source)
    end = end if end is not None else src.get('frames', 3600) / src.get('fps', 60)
    if rest_pose.RESTPOSE and start == 0.0 and src.get('notes'):
        # room to rest before a song that starts at once: frames begin at a negative time, notes keep their times
        first = min(n['start'] for n in src['notes']) - src.get('t0', 0.0)
        start = -round(max(0.0, rest_pose.LEAD_IN_S - first), 4)
    t0_src = src.get('t0', 0.0) + start
    min_s = 0.0 if start == 0.0 else 0.15
    plan_advisories = [
        dict(a, t=round(float(a['t']) - t0_src, 3))
        for a in src.get('advisories', ())
        if min_s <= float(a['t']) - t0_src < end - start - 0.05
    ]
    ped_all = src.get('pedals', ())
    baked_sustain = detect_baked_sustain(src['notes'], ped_all)
    notes, warn, moved = finger_notes(read_notes(src, start, end), advisories=plan_advisories, baked_sustain=baked_sustain)
    nf = int(round((end - start) * FPS)) + 1
    times = np.arange(nf) / FPS
    t_end = times[-1]
    blk = lambda k: (k + 9) % 12 in (1, 3, 6, 8, 10)
    d = {'song': f'own generator: {os.path.basename(source)} {start:g}-{end:g} s', 'source': 'own_gen.py (our fingering and choreography)', 'fps': FPS, 't0': 0.0,
         'frames': nf, 'hands': {}, 'notes': notes, 'bars': [], 'planAdvisories': plan_advisories,
         # sustain pedal from the source, so the sound rings on as written (it was dropped: notes cut off at key release)
         'pedals': [[round(pe[0] - src.get('t0', 0.0) - start, 4), *pe[1:]] for pe in src.get('pedals', [])
                    if 0.0 <= pe[0] - src.get('t0', 0.0) - start <= end - start],
         'keyboard': {'keys': [{'pitch': k + 21, 'black': blk(k), 'x0': float(kb.rest_pos[k, 0]) - 0.01, 'x1': float(kb.rest_pos[k, 0]) + 0.01} for k in range(88)]}}
    def schedule():
        """The same schedule retarget_file builds from these notes (key timing, touch/on/off/end per finger)."""
        sn, assign = [], {}
        for k, n in enumerate(notes):
            if n['start'] >= t_end - 0.05 or n['hand'] not in ('L', 'R') or not n['finger']:
                continue
            nid = f'h{k:05d}'
            sn.append({'id': nid, 'pitch': n['pitch'], 'on': n['start'], 'off': max(n['start'] + 0.03, min(n['release'], n['end'], t_end - 0.05)), 'velocity': n['velocity'] / 127, 'channel': n.get('channel', 0)})
            assign[nid] = {'hand': n['hand'], 'finger': n['finger'], 'status': 'ok'}
        return sn, solver.Schedule(sn, assign, kb)
    sn, sch = schedule()
    hands, *_ = load_hands(kb.layout, rig)
    overlay = load_overlay(hands)
    cache = {'fsig': np.array([n['finger'] or 0 for n in notes])}   # 0 = no finger found: a None made an object array the cache could not reload (Bink's Sake, 2026-11-23)
    stats = {'notes': len(sn), 'rig': rig, 'unassigned': sum(not n['finger'] for n in notes), 'fingeringWarnings': len(warn), 'crossingsRepaired': len(moved)}
    H = {}
    for s in 'LR':                                         # home-pose geometry of each hand
        hs = solver.HandSolver(hands[s], kb, sch, overlay)
        hs.home = hs.home.copy()                           # our playing posture (this solver object only)
        hs.home[3] = PLAY_YAW_DEG[s] * DEG
        hs.home[4] += PLAY_PITCH_DEG * DEG
        hs.home[5] += (PLAY_ROLL_DEG if s == 'L' else -PLAY_ROLL_DEG) * DEG
        hs.home[6] = PLAY_WFLEX_DEG * DEG
        hs.home[7] = PLAY_DEV_DEG[s] * DEG
        hs.home[8:13] = np.array(PLAY_ABD_DEG[s]) * DEG
        hs.home[28] = (8.0 if s == 'L' else -8.0) * DEG
        for f_i in range(1, 6):
            hs.home[13 + 3 * (f_i - 1):16 + 3 * (f_i - 1)] = np.array(PLAY_FLEX_DEG[f_i]) * DEG
        th = g.TorchHand(hs, dev)
        with torch.no_grad():
            Xh = torch.as_tensor(hs.home[None], dtype=torch.float32, device=dev)
            sph, cloud, _ = th.geometry(Xh)
            pc = cloud.mean(2)[0].cpu().numpy(); low = cloud[0, :, :, 1].min(1).values.cpu().numpy()
            xs = torch.cat([sph[0, :, 0], cloud[0, :, :, 0].reshape(-1)]).cpu().numpy() - hs.home[0]
            cache['vi_' + s] = np.array([int(cloud[0, f_k, :, 1].argmin().item()) for f_k in range(5)], dtype=np.int64)
        H[s] = {'hs': hs, 'th': th, 'off': pc - hs.home[:3], 'pad_c': pc[:, 1] - low, 'ext': xs.max() if s == 'L' else xs.min()}
    ped = [[float(pe[0]) - src.get('t0', 0.0) - start, *pe[1:]] for pe in ped_all]
    stats['bakedSustain'] = bool(baked_sustain)
    stats['earlyRelease'] = early_release(notes, kb, {s: H[s]['off'] for s in 'LR'}, pedal_down_fn(ped), baked_sustain=baked_sustain)
    sn, sch = schedule()
    vel = {n['id']: n['velocity'] for n in sn}
    W, WF = {}, {}
    V5_PLANS = {}
    SLOT_PLANS = {}
    for s in 'LR':
        H[s]['hs'].s = sch
        H[s]['rest_y'], wy = rest_height(kb, H[s]['off'], H[s]['pad_c'])
        H[s]['wy'] = wy
        base_sp = choose_spots(sch, kb, s, H[s]['off'])
        if PLAY_V5:
            import natural_plan
            vp = natural_plan.plan_hand_v5(
                sch, kb, s, H[s]['off'], H[s]['pad_c'], wy, times, vel,
                use_phrase=PHRASE_PLAN_V5,
                use_depth=ADAPT_DEPTH_V5,
                use_memory=ARTIC_MEMORY_V5,
                use_clear=PRED_CLEAR_V5,
                base_spots=base_sp,
            )
            V5_PLANS[s] = vp
            H[s]['SP'] = vp['spots'] if (vp['active'] and ADAPT_DEPTH_V5) else base_sp
            if vp['active'] and PHRASE_PLAN_V5 and vp['wrist_xyz'] is not None:
                W[s] = vp['wrist_xyz'].copy()
                WF[s] = vp['wrist_flex'].copy()
                stats[s] = {'groups': vp['stats']['groups'], 'v5': vp['stats']}
            else:
                SLOT_PLANS[s] = _build_slot_plan(sch, kb, s, H[s]['off'], times, H[s]['SP']) if SLOT_ANY else None
                W[s], WF[s], stats[s] = plan_wrist(sch, kb, s, H[s]['off'], wy, times, H[s]['SP'], vel=vel, slot_plan=SLOT_PLANS[s])
                if vp['active']:
                    stats[s]['v5'] = vp['stats']
        else:
            H[s]['SP'] = base_sp
            SLOT_PLANS[s] = _build_slot_plan(sch, kb, s, H[s]['off'], times, H[s]['SP']) if SLOT_ANY else None
            W[s], WF[s], stats[s] = plan_wrist(sch, kb, s, H[s]['off'], wy, times, H[s]['SP'], vel=vel, slot_plan=SLOT_PLANS[s])
    W['L'], W['R'], stats['handsPushMm'] = separate(W['L'], W['R'], H['L']['ext'], H['R']['ext'])
    arm_chain = None
    arm_chain_meta = None
    if ARM_PLAN:
        import arm_planner
        arm_chain = arm_planner.plan_arm_chain(times, W, sch, vel, {s: H[s]['SP'] for s in 'LR'}, play_pitch_deg=PLAY_PITCH_DEG)
        arm_chain_meta = arm_planner.pack_metadata(times, arm_chain)
        stats['armChain'] = {k: arm_chain_meta[k] for k in ('torsoSwayMaxCm', 'torsoLeanZMaxCm', 'torsoYawMaxDeg') if k in arm_chain_meta}
    for s in 'LR':
        vp_s = V5_PLANS.get(s) if PLAY_V5 else None
        sp_s = SLOT_PLANS.get(s) if SLOT_ANY else None
        if vp_s and vp_s.get('active') and vp_s.get('wrist_xyz') is not None:
            vp_s['wrist_xyz'] = W[s].copy()
        tips, weight, worst = choreograph(sch, kb, s, H[s]['off'], H[s]['pad_c'], times, W[s], H[s]['rest_y'], H[s]['wy'], H[s]['SP'], vel, v5_plan=vp_s, slot_plan=sp_s)
        assert np.isfinite(W[s]).all() and np.isfinite(tips).all()
        assert worst < 0.002, (s, worst)                   # self-check: the plan puts every pressing pad over its key
        cr_wave = _crossing_roll_wave(sch, s, times) if BIOMECH else None
        extra_waves = None
        if PLAY_V2 and not (vp_s and vp_s.get('active') and PHRASE_PLAN_V5):
            from hand_expression import organic_wave
            ph_map, dynamic, seed = _build_phrase(sch, s, vel)
            if ROTATE_V2:
                rot_w = _rotation_roll_wave(sch, s, times, H[s]['SP'], ph_map, seed)
                cr_lim1 = 23.0 * DEG if WEIGHT_XFER_V4 else 14.5 * DEG
                cr_wave = np.clip((cr_wave if cr_wave is not None else 0.0) + rot_w, -cr_lim1, cr_lim1)
            if WEIGHT_TRANSFER_V3:
                _, _, _, wt_roll = compute_weight_transfer(times, _strike_group_summary(sch, s, H[s]['SP'], ph_map))
                cr_lim2 = 24.5 * DEG if WEIGHT_XFER_V4 else 15.5 * DEG
                cr_wave = np.clip((cr_wave if cr_wave is not None else 0.0) + wt_roll, -cr_lim2, cr_lim2)
            roll_drift = None
            if VARY_V2:
                drift_w = (3.0 * DEG) * organic_wave(times, seed + 71.0, freqs=(0.11, 0.21))
                if CONTACT_AWARE_V3:
                    roll_drift = drift_w
                else:
                    cr_wave = np.clip((cr_wave if cr_wave is not None else 0.0) + drift_w, -15.5 * DEG, 15.5 * DEG)
            extra_waves = {
                'pitch': (2.0 * DEG) * organic_wave(times, seed + 83.0, freqs=(0.09, 0.17)) if VARY_V2 else None,
                'pip_bias': _touch_pip_bias(sch, s, times, ph_map, dynamic, seed) if TOUCH_V2 else None,
                'roll_drift': roll_drift,
            }
        cache[s], e_on, e_rest = fit(H[s]['th'], H[s]['hs'], W[s], tips, weight, dev, wflex_wave=WF[s], cross_roll_wave=cr_wave, extra_waves=extra_waves, v5_plan=vp_s, slot_plan=sp_s, arm_plan=(arm_chain.get(s) if arm_chain else None))
        stats[s].update(tipOffSpotAtStrikeMaxMm=round(worst * 1000, 2), fitTipErrOnKeyMm=e_on, fitTipErrRestMm=e_rest)
    if PLAY_V5 and V5_PLANS:
        d['_v5_plan'] = V5_PLANS
    cache_tag = f'{name}-{motion_profile.ENGINE}-{motion_profile.PERFORMANCE_STYLE}'
    if not write_output:
        cache_tag = f'{cache_tag}-{os.getpid()}'
    cpath = os.path.join(HERE, 'runs-generator', 'refine', f'own-{cache_tag}.npz')
    os.makedirs(os.path.dirname(cpath), exist_ok=True)
    np.savez(cpath, **cache)
    stats['planAndFitS'] = round(time.perf_counter() - c, 1)
    print('own_gen:', json.dumps(stats), flush=True)
    rt.PLAN_PATH = False; rt.FIX_CROSSINGS = False                  # the wrist path and the fingering are ours already
    saved_w = {k: g.W[k] for k in STYLE_RULES_OFF}
    for k in STYLE_RULES_OFF:                                       # see STYLE_RULES_OFF
        g.W[k] = 0.0
    do_eval = os.environ.get('OWN_EVAL', '1') != '0'
    rt_name = name if write_output else None
    try:
        motion, report, _ = rt.retarget_file(d, rt_name, do_eval=do_eval, refine=refine, init_cache=cpath, anticipate=False,
                                             anatomical=anatomical, hold_lock=hold_lock, calm_arm=calm_arm, natural_hand=natural_hand,
                                             rig=rig, articulate=articulate, iters=iters)
    finally:
        for k, v in saved_w.items():
            g.W[k] = v
        if (not write_output) and os.path.exists(cpath):
            try:
                os.remove(cpath)
            except OSError:
                pass
    if arm_chain_meta:
        motion.setdefault('metadata', {})['armChain'] = arm_chain_meta
    if start != 0.0 and motion.get('t0', 0.0) == 0.0:   # a window, or a rest-pose lead-in (negative start)
        motion['t0'] = start
        for n in motion.get('notes', ()):
            n['on'] = round(n['on'] + start, 6); n['off'] = round(n['off'] + start, 6)
        for pe in motion.get('pedals', ()):
            pe['t'] = round(pe['t'] + start, 6)
        for k in list(motion.get('soundEnd', {})):
            motion['soundEnd'][k] = round(motion['soundEnd'][k] + start, 6)
        for ct in motion.get('contacts', ()):
            for ph, ab in ct['phases'].items():
                ct['phases'][ph] = [round(ab[0] + start, 6), round(ab[1] + start, 6)]
        if name and write_output:
            import run
            run.write(name, report, motion)
    return motion, report, stats


if __name__ == '__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('source')
    parser.add_argument('name')
    parser.add_argument('start',type=float,nargs='?',default=0.0)
    parser.add_argument('end',type=float,nargs='?')
    parser.add_argument('--rig',default='v7',choices=('v7','v8'),help='Hand rig revision (v7 or v8)')
    parser.add_argument('--anatomical',action='store_true',help='Trial directional finger and preparation rules during refinement')
    parser.add_argument('--hold-lock',action='store_true',help='Tighten own-key compression, vertex hold-pinning, and finger clearance during refinement')
    parser.add_argument('--calm-arm',action='store_true',help='Damp high-frequency forearm whip and rapid wrist leaps')
    parser.add_argument('--articulate',action='store_true',help='Lift fingers visibly between repeated strikes')
    parser.add_argument('--natural-hand',action='store_true',help='Prevent non-crossing thumb tuck, backwards knuckles, and stiff idle fingers')
    parser.add_argument('--iters',type=int,default=None,help='GPU refinement iterations (default gpu_refine.ITERS)')
    args=parser.parse_args()
    generate(args.source,args.name,args.start,args.end,anatomical=args.anatomical,hold_lock=args.hold_lock,calm_arm=args.calm_arm,natural_hand=args.natural_hand,rig=args.rig,articulate=args.articulate,iters=args.iters)
