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

VALID_ENGINES = ('classic', 'v2', 'v3', 'v4', 'v4.1', 'lookahead')
DEFAULT_ENGINE = 'v2'
VALID_STYLES = ('soft', 'classical', 'bold')
DEFAULT_STYLE = 'classical'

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
    is_v41 = engine == 'v4.1'
    is_v4 = engine in ('v4', 'v4.1')
    is_v3 = engine in ('v3', 'v4', 'v4.1')
    is_v2 = engine in ('v2', 'v3', 'v4', 'v4.1')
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

    # V2 extensions — off in classic/lookahead unless explicitly opted in via KEYTYR_EXP.
    play_v2 = biomech and _flag(tokens, is_v2, on=('playv2',), off=('noplayv2',))
    rotate_v2 = play_v2 and _flag(tokens, True, off=('norotate',))
    touch_v2 = play_v2 and _flag(tokens, True, off=('notouchmix',))
    vary_v2 = play_v2 and _flag(tokens, True, off=('novary',))
    wrist_lead_v2 = play_v2 and _flag(tokens, True, off=('nowristlead',))
    splay_cap_v2 = play_v2 and _flag(tokens, True, off=('nosplaycap',))
    slot_safe = play_v2 and _flag(tokens, True, off=('noslotsafe',))
    rest_v2 = restpose and _flag(tokens, is_v2, on=('restv2',), off=('restv1',))
    torso_sway = armangle and _flag(tokens, is_v2, on=('torsosway',), off=('notorsosway',))
    ulnar_cap_v2 = _flag(tokens, is_v2, on=('ulnarcap',), off=('noulnarcap',))
    if 'nobakedsustain' in tokens:
        baked_sustain_mode = 'off'
    elif 'bakedsustain' in tokens:
        baked_sustain_mode = 'on'
    else:
        baked_sustain_mode = 'auto' if play_v2 else 'off'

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

    return {
        'ENGINE': engine,
        'PERFORMANCE_STYLE': style,
        'IS_V2': is_v2,
        'IS_V3': is_v3,
        'IS_V4': is_v4,
        'IS_V41': is_v41,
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
        'SPAN_SAFE_V41': span_safe_v41,
        'SINGLE_PEAK_LEAP_V41': single_peak_leap_v41,
        'CONTACT_SAFE_PREP_V41': contact_safe_prep_v41,
        'UNIFIED_ARTIC_V41': unified_artic_v41,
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
    return os.environ.get('KEYTYR_TOUCH') or ('natural' if LOOKAHEAD else 'off')
