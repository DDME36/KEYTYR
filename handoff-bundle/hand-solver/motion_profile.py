"""One profile per process, shared by Studio's MIDI analyzer and the bake worker.

Set KEYTYR_HAND_ENGINE to one of:
  - classic   : baseline matching main (all V2/V3/V4 hand-animation extensions off)
  - v2        : V2.1 natural-motion engine (default on exp/hand-animation-v2)
  - v3        : V3.2 expressive biomechanics (V2.1 + 6 V3 systems + contact fidelity)
  - v4        : V4 pianist performance character (V3.2 base + visible attack dynamics,
                finger rebound, wrist phrasing, anticipation, weight transfer,
                articulation contrast, and selectable performance style)
  - lookahead : lookahead + natural-touch engine (V2/V3/V4 extensions off)

Set KEYTYR_STYLE (used by v4, default 'classical') to one of:
  - soft      : นุ่มนวล — finger-led low touch, gentle legato roll, silky slow attack
  - classical : คลาสสิก — balanced sculpted phrasing and clear articulation contrast
  - bold      : หนักแน่น — deep arm-weight drops, crisp high rebound, wide forearm roll

Comma-separated tokens in KEYTYR_EXP override individual flags on top of the
chosen engine (e.g. nobiomech, noplayv2, playv2, noplayv3, playv3, noplayv4,
playv4, noattackv4, noreboundv4, nophrasingv4, noanticipationv4,
noweightxferv4, noarticulationv4, nocontactaware, noweighttransfer,
noindependence, nostiffness, noprepv3, nocontinuity, restv1, restv2,
notorsosway, torsosway, noulnarcap, ulnarcap, nobakedsustain, bakedsustain).
"""
import os

VALID_ENGINES = ('classic', 'v2', 'v3', 'v4', 'v4.1', 'v5', 'v6', 'lookahead')
DEFAULT_ENGINE = 'v2'
VALID_STYLES = ('soft', 'classical', 'bold')
DEFAULT_STYLE = 'classical'
V6_ALLOWED_TOKENS = frozenset({
    'playv6', 'noplayv6',
    'fingeringv6', 'nofingeringv6',
    'plannerv6', 'noplannerv6',
    'routev6', 'noroutev6',
    'lossesv6', 'nolossesv6',
    'strictstage3v6', 'nostrictstage3v6',
    'norestpose', 'noarmangle',
    'restv5', 'norestv5',
    'torsosway', 'notorsosway',
    'ulnarcap', 'noulnarcap',
    'bakedsustain', 'nobakedsustain',
})

STYLE_SCALES = {
    'soft': {
        'wrist_y': 0.68,
        'wrist_flex': 0.70,
        'roll': 0.72,
        'attack_sink': 0.56,
        'rebound': 0.48,
        'anticipation': 0.72,
        'articulation': 0.76,
        'press_speed': 0.80,
    },
    'classical': {
        'wrist_y': 1.15,
        'wrist_flex': 1.15,
        'roll': 1.18,
        'attack_sink': 1.12,
        'rebound': 1.10,
        'anticipation': 1.12,
        'articulation': 1.08,
        'press_speed': 1.00,
    },
    'bold': {
        'wrist_y': 1.60,
        'wrist_flex': 1.55,
        'roll': 1.55,
        'attack_sink': 1.65,
        'rebound': 1.58,
        'anticipation': 1.48,
        'articulation': 1.42,
        'press_speed': 1.24,
    },
}


def style_profile(style=None):
    """Return a copy of the V4 multiplier profile for `style` (defaults to PERFORMANCE_STYLE)."""
    key = (style if style is not None else globals().get('PERFORMANCE_STYLE', DEFAULT_STYLE)) or DEFAULT_STYLE
    key = str(key).strip().lower()
    if key not in STYLE_SCALES:
        raise ValueError(f'Unknown KEYTYR_STYLE={key!r}; expected one of {VALID_STYLES}')
    return dict(STYLE_SCALES[key])


def parse_tokens(raw):
    """Parse a comma-separated KEYTYR_EXP string into a frozenset of exact tokens."""
    return frozenset(t.strip() for t in (raw or '').split(',') if t.strip())


def _flag(tokens, default, *, on=(), off=()):
    if any(t in tokens for t in off):
        return False
    if any(t in tokens for t in on):
        return True
    return bool(default)


def load_profile(env=None):
    """Resolve the full engine and feature-flag map from `env` (defaults to os.environ)."""
    src = os.environ if env is None else env
    raw_engine = (src.get('KEYTYR_HAND_ENGINE') or '').strip().lower()
    engine = raw_engine or DEFAULT_ENGINE
    if engine not in VALID_ENGINES:
        raise ValueError(f'Unknown KEYTYR_HAND_ENGINE={engine!r}; expected one of {VALID_ENGINES}')
    raw_style = (src.get('KEYTYR_STYLE') or '').strip().lower()
    style = raw_style or DEFAULT_STYLE
    if style not in VALID_STYLES:
        raise ValueError(f'Unknown KEYTYR_STYLE={style!r}; expected one of {VALID_STYLES}')
    tokens = parse_tokens(src.get('KEYTYR_EXP', ''))
    is_v6 = engine == 'v6'
    if is_v6:
        # Allow the 8 v4.1-only opt-in tokens to resolve cleanly to False in load_profile()
        # (preserving the existing test_engine_v41.py contract across VALID_ENGINES);
        # run-own-pipeline.py / serve-viewer.py still reject them at CLI/API boundaries.
        v41_probe_tokens = frozenset((
            'anchorslipv411', 'flown7', 'archn7', 'placen7',
            'stayn7', 'routen7', 'clearn7', 'planslotn7',
        ))
        bad_tokens = tokens - V6_ALLOWED_TOKENS - v41_probe_tokens
        if bad_tokens:
            raise ValueError(
                f"Unsupported KEYTYR_EXP token(s) for engine 'v6': {sorted(bad_tokens)}; "
                f"supported: {sorted(V6_ALLOWED_TOKENS)}"
            )
        raw_touch = (src.get('KEYTYR_TOUCH') or '').strip().lower()
        if raw_touch and raw_touch != 'off':
            raise ValueError(f"Engine 'v6' does not support legacy KEYTYR_TOUCH={raw_touch!r}; leave unset or set 'off'")
    is_v5 = engine == 'v5'
    is_v41_exact = engine == 'v4.1'
    is_v41 = engine in ('v4.1', 'v5')
    is_v4 = engine in ('v4', 'v4.1', 'v5')
    is_v3 = engine in ('v3', 'v4', 'v4.1', 'v5')
    is_v2 = engine in ('v2', 'v3', 'v4', 'v4.1', 'v5')
    lookahead = engine == 'lookahead'

    # Baseline (main) defaults — active in classic unless opted out via KEYTYR_EXP.
    biomech = _flag(tokens, True, off=('nobiomech',))
    relsplit = _flag(tokens, True, off=('norelsplit',))
    reform = _flag(tokens, True, off=('noreform',))
    letgo = biomech and _flag(tokens, True, off=('noletgo',))
    restpose = _flag(tokens, True, off=('norestpose',))
    armangle = _flag(tokens, True, off=('noarmangle',))
    smooth_exp = _flag(tokens, True, off=('nosmooth',))
    arm_weight = _flag(tokens, True, off=('noarmweight',))
    together = _flag(tokens, True, off=('notogether',))
    oct_fan = _flag(tokens, True, off=('nooctfan',))
    knuckle = _flag(tokens, True, off=('noknuckle',))
    flat_pip = 14.0 if 'flat2' in tokens else (8.0 if ('flat1' in tokens or biomech) else 0.0)

    # V2 extensions — off in classic/lookahead/v6 unless explicitly opted in via KEYTYR_EXP.
    # Shared non-loss biomechanics (REST_V2, TORSO_SWAY, ULNAR_CAP_V2, SPLAY_CAP_V2, BAKED_SUSTAIN_MODE)
    # are explicitly enabled for v6 so v6 decouples from V2-V5 loss soup without reverting to classic limits.
    play_v6 = biomech and _flag(tokens, is_v6, on=('playv6',), off=('noplayv6',))
    fingering_v6 = _flag(tokens, is_v6, on=('fingeringv6',), off=('nofingeringv6',))
    planner_v6 = play_v6 and _flag(tokens, True, on=('plannerv6',), off=('noplannerv6',))
    route_v6 = play_v6 and _flag(tokens, True, on=('routev6',), off=('noroutev6',))
    losses_v6 = play_v6 and _flag(tokens, True, on=('lossesv6',), off=('nolossesv6',))
    strict_stage3_v6 = play_v6 and _flag(tokens, True, on=('strictstage3v6',), off=('nostrictstage3v6',))

    play_v2 = biomech and _flag(tokens, is_v2, on=('playv2',), off=('noplayv2',))
    rotate_v2 = play_v2 and _flag(tokens, True, off=('norotate',))
    touch_v2 = play_v2 and _flag(tokens, True, off=('notouchmix',))
    vary_v2 = play_v2 and _flag(tokens, True, off=('novary',))
    wrist_lead_v2 = play_v2 and _flag(tokens, True, off=('nowristlead',))
    splay_cap_v2 = (play_v2 or play_v6) and _flag(tokens, True, off=('nosplaycap',))
    slot_safe = play_v2 and _flag(tokens, True, off=('noslotsafe',))
    rest_v2 = restpose and _flag(tokens, is_v2 or is_v6, on=('restv2',), off=('restv1',))
    torso_sway = armangle and _flag(tokens, is_v2 or is_v6, on=('torsosway',), off=('notorsosway',))
    ulnar_cap_v2 = _flag(tokens, is_v2 or is_v6, on=('ulnarcap',), off=('noulnarcap',))
    if 'nobakedsustain' in tokens:
        baked_sustain_mode = 'off'
    elif 'bakedsustain' in tokens:
        baked_sustain_mode = 'on'
    else:
        baked_sustain_mode = 'auto' if (play_v2 or play_v6) else 'off'

    # V3 extensions — off in classic/v2/lookahead unless explicitly opted in via KEYTYR_EXP.
    play_v3 = play_v2 and _flag(tokens, is_v3, on=('playv3',), off=('noplayv3',))
    contact_aware_v3 = play_v3 and _flag(tokens, True, off=('nocontactaware',))
    weight_transfer_v3 = play_v3 and _flag(tokens, True, off=('noweighttransfer',))
    independence_v3 = play_v3 and _flag(tokens, True, off=('noindependence',))
    stiffness_v3 = play_v3 and _flag(tokens, True, off=('nostiffness',))
    prep_v3 = play_v3 and _flag(tokens, True, off=('noprepv3',))
    continuity_v3 = play_v3 and _flag(tokens, True, off=('nocontinuity',))

    # V4 pianist character extensions — off in classic/v2/v3/lookahead unless explicitly opted in.
    play_v4 = play_v3 and _flag(tokens, is_v4, on=('playv4',), off=('noplayv4',))
    attack_dyn_v4 = play_v4 and _flag(tokens, True, off=('noattackv4',))
    rebound_v4 = play_v4 and _flag(tokens, True, off=('noreboundv4',))
    phrasing_v4 = play_v4 and _flag(tokens, True, off=('nophrasingv4',))
    anticipation_v4 = play_v4 and _flag(tokens, True, off=('noanticipationv4',))
    weight_xfer_v4 = play_v4 and _flag(tokens, True, off=('noweightxferv4',))
    articulation_v4 = play_v4 and _flag(tokens, True, off=('noarticulationv4',))

    # V4.1 targeted refinements — off in classic/v2/v3/v4/lookahead so V4 original remains untouched.
    play_v41 = play_v4 and _flag(tokens, is_v41, on=('playv41',), off=('noplayv41',))
    span_safe_v41 = play_v41 and _flag(tokens, True, off=('nospansafev41',))
    single_peak_leap_v41 = play_v41 and _flag(tokens, True, off=('nosinglepeakv41',))
    contact_safe_prep_v41 = play_v41 and _flag(tokens, True, off=('nocontactsafeprepv41',))
    unified_artic_v41 = play_v41 and _flag(tokens, True, off=('nounifiedarticv41',))

    # V5 — Natural Hand Planning (experimental opt-in via KEYTYR_HAND_ENGINE=v5 or playv5).
    # Each of the four subsystems is independently toggleable for clean ablations:
    #   PHRASE_PLAN_V5  (phrasev5 / nophrasev5) : Phase 2 adaptive-lookahead phrase DP planner
    #   ADAPT_DEPTH_V5  (depthv5  / nodepthv5)  : Phase 3 context-aware adaptive hand depth & zones
    #   ARTIC_MEMORY_V5 (memoryv5 / nomemoryv5) : Phase 4 MCP/PIP/DIP + thumb articulation & shape memory
    #   PRED_CLEAR_V5   (clearv5  / noclearv5)  : Phase 5 predictive multi-phalanx black-key clearance
    play_v5 = play_v41 and _flag(tokens, is_v5, on=('playv5',), off=('noplayv5',))
    phrase_plan_v5 = play_v5 and _flag(tokens, True, on=('phrasev5',), off=('nophrasev5',))
    adapt_depth_v5 = play_v5 and _flag(tokens, True, on=('depthv5',), off=('nodepthv5',))
    artic_memory_v5 = play_v5 and _flag(tokens, True, on=('memoryv5',), off=('nomemoryv5',))
    pred_clear_v5 = play_v5 and _flag(tokens, True, on=('clearv5',), off=('noclearv5',))
    slot_polish_v5 = play_v5 and _flag(tokens, False, on=('slotv5',), off=('noslotv5',))
    # V5.1 anatomical refinements (default ON in v5, OFF in classic/v2/v3/v4/v4.1; individually toggleable):
    #   ANTI_SCISSOR_V5  (antiscissorv5 / noantiscissorv5) : prevent index-middle / ring-pinky scissor crossings
    #   OCTAVE_LOCK_V5   (octavelockv5  / nooctavelockv5)  : keep inner fingers (2-4) locked in open arch on wide/octave spans
    #   SOFT_BK_GRAZE_V5 (softbkgrazev5 / nosoftbkgrazev5) : allow idle fingertips to rest/drape softly on black-key tops
    #   REST_V5          (restv5        / norestv5)        : multi-style contextual rest & mid-song prepared hover
    anti_scissor_v5 = play_v5 and _flag(tokens, True, on=('antiscissorv5',), off=('noantiscissorv5',))
    octave_lock_v5 = play_v5 and _flag(tokens, True, on=('octavelockv5',), off=('nooctavelockv5',))
    soft_bk_graze_v5 = play_v5 and _flag(tokens, True, on=('softbkgrazev5',), off=('nosoftbkgrazev5',))
    rest_v5 = restpose and _flag(tokens, is_v5 or is_v6, on=('restv5',), off=('norestv5', 'restv1', 'restv2'))
    # Phase 4 forbids decorative sine-wave illusions of naturalness: disable VARY_V2 by default when ARTIC_MEMORY_V5 is on.
    if artic_memory_v5 and 'vary' not in tokens:
        vary_v2 = False

    return {
        'ENGINE': engine,
        'PERFORMANCE_STYLE': style,
        'IS_V2': is_v2,
        'IS_V3': is_v3,
        'IS_V4': is_v4,
        'IS_V41': is_v41,
        'IS_V5': is_v5,
        'IS_V6': is_v6,
        'LOOKAHEAD': lookahead,
        'EXP_TOKENS': tokens,
        'BIOMECH': biomech,
        'RELSPLIT': relsplit,
        'REFORM': reform,
        'LETGO': letgo,
        'RESTPOSE': restpose,
        'ARMANGLE': armangle,
        'SMOOTH_EXP': smooth_exp,
        'ARM_WEIGHT': arm_weight,
        'TOGETHER': together,
        'OCT_FAN': oct_fan,
        'KNUCKLE': knuckle,
        'FLAT_PIP': flat_pip,
        'PLAY_V2': play_v2,
        'ROTATE_V2': rotate_v2,
        'TOUCH_V2': touch_v2,
        'VARY_V2': vary_v2,
        'WRIST_LEAD_V2': wrist_lead_v2,
        'SPLAY_CAP_V2': splay_cap_v2,
        'SLOT_SAFE': slot_safe,
        'REST_V2': rest_v2,
        'TORSO_SWAY': torso_sway,
        'ULNAR_CAP_V2': ulnar_cap_v2,
        'BAKED_SUSTAIN_MODE': baked_sustain_mode,
        'PLAY_V3': play_v3,
        'CONTACT_AWARE_V3': contact_aware_v3,
        'WEIGHT_TRANSFER_V3': weight_transfer_v3,
        'INDEPENDENCE_V3': independence_v3,
        'STIFFNESS_V3': stiffness_v3,
        'PREP_V3': prep_v3,
        'CONTINUITY_V3': continuity_v3,
        'PLAY_V4': play_v4,
        'ATTACK_DYN_V4': attack_dyn_v4,
        'REBOUND_V4': rebound_v4,
        'PHRASING_V4': phrasing_v4,
        'ANTICIPATION_V4': anticipation_v4,
        'WEIGHT_XFER_V4': weight_xfer_v4,
        'ARTICULATION_V4': articulation_v4,
        'PLAY_V41': play_v41,
        'ANCHOR_SLIP_V411': is_v41_exact and _flag(tokens, False, on=('anchorslipv411',), off=('noanchorslipv411',)),
        'PLAN_SLOT_N7': is_v41_exact and _flag(tokens, False, on=('planslotn7',), off=('noplanslotn7',)),
        'CLEAR_N7': is_v41_exact and _flag(tokens, False, on=('clearn7',), off=('noclearn7',)),
        'ROUTE_N7': is_v41_exact and _flag(tokens, False, on=('routen7',), off=('norouten7',)),
        'STAY_N7': is_v41_exact and _flag(tokens, False, on=('stayn7',), off=('nostayn7',)),
        'PLACE_N7': is_v41_exact and _flag(tokens, False, on=('placen7',), off=('noplacen7',)),
        'ARCH_N7': is_v41_exact and _flag(tokens, False, on=('archn7',), off=('noarchn7',)),
        'FLOW_N7': is_v41_exact and _flag(tokens, False, on=('flown7',), off=('noflown7',)),
        'SPAN_SAFE_V41': span_safe_v41,
        'SINGLE_PEAK_LEAP_V41': single_peak_leap_v41,
        'CONTACT_SAFE_PREP_V41': contact_safe_prep_v41,
        'UNIFIED_ARTIC_V41': unified_artic_v41,
        'PLAY_V5': play_v5,
        'PHRASE_PLAN_V5': phrase_plan_v5,
        'ADAPT_DEPTH_V5': adapt_depth_v5,
        'ARTIC_MEMORY_V5': artic_memory_v5,
        'PRED_CLEAR_V5': pred_clear_v5,
        'SLOT_POLISH_V5': slot_polish_v5,
        'ANTI_SCISSOR_V5': anti_scissor_v5,
        'OCTAVE_LOCK_V5': octave_lock_v5,
        'SOFT_BK_GRAZE_V5': soft_bk_graze_v5,
        'REST_V5': rest_v5,
        'PLAY_V6': play_v6,
        'FINGERING_V6': fingering_v6,
        'PLANNER_V6': planner_v6,
        'ROUTE_V6': route_v6,
        'LOSSES_V6': losses_v6,
        'STRICT_STAGE3_V6': strict_stage3_v6,
    }


_PROFILE = load_profile()
_PROFILE_KEYS = tuple(_PROFILE)
globals().update(_PROFILE)


def as_dict():
    """JSON-serializable snapshot of the active engine profile."""
    return {
        k: (sorted(globals()[k]) if isinstance(globals()[k], frozenset) else globals()[k])
        for k in _PROFILE_KEYS
    }


def touch_style():
    raw = (os.environ.get('KEYTYR_TOUCH') or '').strip().lower()
    if globals().get('IS_V6'):
        if raw and raw != 'off':
            raise ValueError(f"Engine 'v6' does not support legacy KEYTYR_TOUCH={raw!r}; leave unset or set 'off'")
        return 'off'
    return raw or ('natural' if LOOKAHEAD else 'off')
