"""planFingering: note validation, hand split and finger assignment.

Cost terms are ported from handoff-bundle/piano-hands/fingering.js (own/trans/SPAN/OFF and
splitPlayableHands). Additions: beam search whose state carries held notes (a finger holding a long note
is not reused), user locks (lockedHand/lockedFinger), and explicit statuses instead of dropping notes.
"""

import math
import os
from bisect import bisect_left, bisect_right
from itertools import accumulate, combinations
import motion_profile

SPAN = {12: 5, 13: 8, 14: 10, 15: 12, 23: 4, 24: 6, 25: 9, 34: 3, 35: 5, 45: 3}
ARP_SPAN = {12: 7, 13: 9, 14: 10, 15: 12, 23: 5, 24: 7, 25: 9, 34: 4, 35: 6, 45: 4}
OFF = [0, 2, 4, 5.5, 7]
BLACK = {1, 3, 6, 8, 10}
CHORD_WINDOW = 0.035
BEAM = 64
HOLD_EPS = 0.005
SAME_FINGER_S, SAME_FINGER_FAST = 0.32, 8.0   # extra cost for one finger on two different keys closer than this in time


def is_black(p):
    return p % 12 in BLACK


def validate(notes):
    ids = set()
    errors = []
    for n in notes:
        nid = n.get('id')
        if nid in ids:
            errors.append(f'duplicate id {nid}')
        ids.add(nid)
        for k in ('pitch', 'on', 'off', 'velocity'):
            if not isinstance(n.get(k), (int, float)) or not math.isfinite(n[k]):
                errors.append(f'{nid}: {k} not finite')
        if errors:
            continue
        if not (21 <= n['pitch'] <= 108) or n['pitch'] != int(n['pitch']):
            errors.append(f'{nid}: pitch out of 21..108')
        if not (n['off'] > n['on'] >= 0):
            errors.append(f'{nid}: need off > on >= 0')
        if not (0 < n['velocity'] <= 1):
            errors.append(f'{nid}: velocity must be in (0,1]')
        ch = n.get('channel', 0)
        if not isinstance(ch, int) or not 0 <= ch <= 15:
            errors.append(f'{nid}: channel must be int 0..15')
        if n.get('lockedFinger') is not None and n.get('lockedHand') not in ('L', 'R'):
            errors.append(f'{nid}: lockedFinger needs lockedHand')
        if n.get('lockedFinger') is not None and n['lockedFinger'] not in (1, 2, 3, 4, 5):
            errors.append(f'{nid}: lockedFinger must be 1..5')
    if errors:
        raise ValueError('; '.join(errors))


def group_onsets(notes):
    out = []
    for n in sorted(notes, key=lambda n: (n['on'], n['pitch'], str(n['id']))):
        if out and n['on'] - out[-1]['t'] < CHORD_WINDOW:
            out[-1]['notes'].append(n)
        else:
            out.append({'t': n['on'], 'notes': [n]})
    return out


def split_hands(notes):
    """Port of splitPlayableHands, honouring lockedHand."""
    side = {}
    for g in group_onsets(notes):
        chord = sorted(g['notes'], key=lambda n: n['pitch'])
        free = [n for n in chord if n.get('lockedHand') not in ('L', 'R')]
        for n in chord:
            if n.get('lockedHand') in ('L', 'R'):
                side[n['id']] = n['lockedHand']
        if not free:
            continue
        usual = sum(n['pitch'] < 60 for n in free)

        def excess(lo, hi):
            return 0 if hi - lo < 2 else max(0, free[hi - 1]['pitch'] - free[lo]['pitch'] - 12) + 3 * max(0, hi - lo - 5)

        def score(s):
            return 4 * (excess(0, s) + excess(s, len(free))) + abs(s - usual)
        split, best = usual, score(usual)
        if best > 0:
            for i in range(len(free) + 1):
                if 0 < i < len(free) and free[i - 1]['pitch'] == free[i]['pitch']:
                    continue
                c = score(i)
                if c < best:
                    split, best = i, c
        for i, n in enumerate(free):
            side[n['id']] = 'L' if i < split else 'R'
    return _settle_split(notes, side)


SPLIT_WIN_S, SPLIT_REACH = 0.45, 12
# 'relsplit' (KEYTYR_EXP opt-in, 2026-11-23): a hand may let go of a key it struck earlier to take a note now. Transcribed
# MIDIs bake the sustain pedal into note lengths (Fujii Kaze, Shinunoga E-Wa: right-hand melody notes 3-10 s long, no pedal
# events), so the right hand looked busy holding 5-6 keys across 1.5 octaves and every inner chord note went left: L got
# C3+E4+G4 at 201.7 s and F2+C4+F4 at 205.2 s, rolled with 0.03 s holds. With the token, when the other hand cannot strike
# n's chord at all (more than 5 notes or SPLIT_REACH struck together), this hand's earlier holds that do not fit beside the
# chord count as released instead of as a stretch; finger_notes step 3 then lifts them (the sound keeps its soundEnd).
# Letting go is one hand motion however many keys it frees, so RELEASE_COST is paid once. Without the gate, the left hand
# dropped a held bass to take the lower note of right-hand octaves in tasks/technique-fixture.json (3.3-3.8 s).
# DEFAULT since 2026-11-24 (off: 'norelsplit', user OK). tasks/variant-bench-rsp2.json vs -fk1.json: fujii within
# 0.71 -> 0.87, contact max 80 -> 2.6 mm, keys 11.8 -> 7.7 mm; boyd, bigass, heart, spirit identical, tech keys 6.95 -> 6.78.
RELSPLIT = motion_profile.RELSPLIT
RELEASE_COST = 20.0
# 'reform' (2026-11-24): from a melody note into a block chord (3+ notes) the hand lifts and places a
# new shape, so the melodic crossing rules against notes just played do not apply. Fujii 205.2 s, right hand: E5 on 4,
# then 0.22 s later C4 F4 B4 got 1-2-3 (index and middle a tritone apart): own() 24.4 vs 3.4 for 1-2-5, but 1-2-5 paid the trans() 3->5
# crossing (+12), crossing fingers released 15 ms earlier (+24 each) and recent crossings (+6 each): beam 151 vs 206.
# Notes still held are checked as before (own() over held + new, live crossings); the hand-shift cost stays. Only after a
# single note: a first draft also skipped the checks after dyads, and Big Ass 191.4 s then kept F4 on 2 (thumb idle beside
# the left thumb on C#4), contact 0.35 -> 2.23 mm (tasks/variant-bench-reform1.json vs -def24k.json).
# DEFAULT since 2026-11-24 (off: 'noreform', user OK). tasks/variant-bench-reform3.json vs -rsp2.json/-def24k.json: fujii within
# 0.873 -> 0.891, keys 7.69 -> 7.68 mm, contact 2.626 -> 2.628 mm; bigass, boyd, heart, spirit, tech equal.
REFORM = motion_profile.REFORM
# 'letgo' (KEYTYR_EXP opt-in, 2026-11-24): a finger may let go of a key it has held for LETGO_S or more to play a new note
# (a pianist lifts it and lets the pedal hold the sound). Transcribed MIDIs bake the pedal into note lengths: Fujii 68.7 s,
# right index held F#5 for 12.7 s, so every melody note below it (F5 D5 F5 D5 A#4 C5, 0.22 s apart) went to the thumb
# with 0 ms between them (24 red SAME_FINGER_CLASH in the editor; auto-fix used to cut those notes). Reusing the finger
# marks the note 'conflict', and midi_note_plan.finger_notes then lifts the held key just before it (the sound keeps
# soundEnd). Held keys under LETGO_S still cost 250.
LETGO = motion_profile.LETGO
LETGO_S, LETGO_COST = 1.0, 8.0


def _keep_holds(n, mine):
    """Pitches one hand plays with n, and the ids of its earlier holds it lets go of: a hold (struck before n's chord, still
    down at n) stays only while it fits beside n's chord (5 notes, SPLIT_REACH); the most recent hold is tried first."""
    keep = [m['pitch'] for m in mine if m['on'] > n['on'] - CHORD_WINDOW and m['on'] < n['off'] - 0.01 and m['off'] > n['on'] + 0.01] + [n['pitch']]
    dropped = set()
    for m in sorted((m for m in mine if m['on'] <= n['on'] - CHORD_WINDOW and m['off'] > n['on'] + 0.01), key=lambda m: -m['on']):
        ps = keep + [m['pitch']]
        if len(ps) <= 5 and max(ps) - min(ps) <= SPLIT_REACH:
            keep.append(m['pitch'])
        else:
            dropped.add(m['id'])
    return keep, dropped


def _settle_split(notes, side):
    """A note near the middle goes to the hand that can reach it comfortably without stretching 9-12+ st across
    multiple voices while the other hand sits nearby. Balances simultaneous/local span, crossing avoidance, and
    register/voice continuity over a local musical window (only affects unlocked 1-track notes)."""
    ns = sorted(notes, key=lambda n: n['on'])
    starts = [n['on'] for n in ns]
    latest_off = list(accumulate((n['off'] for n in ns), max))
    for _ in range(3):
        changed = False
        for n in ns:
            if n.get('lockedHand') in ('L', 'R') or not 52 <= n['pitch'] <= 76:
                continue
            # Prefix maximum keeps earlier held notes in the window until they release.
            radius = max(1.2, SPLIT_WIN_S)
            first = bisect_right(latest_off, n['on'] - radius)
            last = bisect_left(starts, max(n['on'] + radius, n['off'] + 0.18))
            window = ns[first:last]
            near = [m for m in window if m is not n and m['on'] < n['on'] + SPLIT_WIN_S and m['off'] > n['on'] - SPLIT_WIN_S]
            ctx = [m for m in window if m is not n and m['on'] < n['on'] + 1.2 and m['off'] > n['on'] - 1.2]
            cost = {}
            if RELSPLIT:   # pitches each hand would strike together with n
                chord = {h: [m['pitch'] for m in window if m is not n and side[m['id']] == h and abs(m['on'] - n['on']) < CHORD_WINDOW] + [n['pitch']] for h in 'LR'}
            for h in ('L', 'R'):
                # Avoid rapid hand crossings (including notes within 0.18 s, not only exact overlap)
                together = [m['pitch'] for m in window if m is not n and side[m['id']] != h and m['on'] < n['off'] + 0.18 and m['off'] > n['on'] - 0.18]
                crossed = any(q < n['pitch'] for q in together) if h == 'L' else any(q > n['pitch'] for q in together)
                sim_h = [m['pitch'] for m in window if m is not n and side[m['id']] == h and m['on'] < n['off'] - 0.01 and m['off'] > n['on'] + 0.01] + [n['pitch']]
                near_h = [m['pitch'] for m in near if side[m['id']] == h] + [n['pitch']]
                released = 0
                o = chord[('R' if h == 'L' else 'L')] if RELSPLIT else ()
                if o and (len(o) > 5 or max(o) - min(o) > SPLIT_REACH):
                    sim_h, dropped = _keep_holds(n, [m for m in window if m is not n and side[m['id']] == h])
                    near_h = [m['pitch'] for m in near if side[m['id']] == h and m['id'] not in dropped] + [n['pitch']]
                    released = bool(dropped)
                ctx_h = [m['pitch'] for m in ctx if side[m['id']] == h]
                center_h = (sum(ctx_h) / len(ctx_h)) if ctx_h else (52.0 if h == 'L' else 68.0)
                span_sim = max(sim_h) - min(sim_h)
                span_near = max(near_h) - min(near_h)
                side_pref = 0.18 * max(0, n['pitch'] - 64) if h == 'L' else 0.18 * max(0, 60 - n['pitch'])
                # the other hand playing right next to this note at the same moment: the two hands would collide (Fur Elise
                # 112, 4.9 s: L2 on F#4 beside R2 on G#4, hands overlapping 10 mm, while the right hand could take it)
                inner = [abs(q - n['pitch']) for q in together if (q > n['pitch'] if h == 'L' else q < n['pitch'])]
                crowd = 5.0 * max(0, 4 - min(inner)) if inner else 0.0
                cost[h] = (
                    crowd + (100.0 if crossed else 0.0) + RELEASE_COST * released
                    + 30.0 * max(0, len(sim_h) - 5)
                    + 8.0 * max(0, span_sim - SPLIT_REACH) + 4.0 * max(0, span_near - SPLIT_REACH)
                    + 1.8 * max(0, span_sim - 8) + 0.9 * max(0, span_near - 9)
                    + 0.22 * abs(n['pitch'] - center_h) + side_pref
                )
            alt = 'L' if side[n['id']] == 'R' else 'R'
            if cost[alt] + 0.05 < cost[side[n['id']]]:
                side[n['id']] = alt
                changed = True
        if not changed:
            break
    return side


def own(hps, pitches, f):
    c = 0.0
    v2 = motion_profile.PLAY_V2 or motion_profile.PLAY_V6
    v6f = motion_profile.FINGERING_V6
    for i in range(len(f) - 1):
        d = hps[i + 1] - hps[i]
        mx = SPAN.get(f[i] * 10 + f[i + 1], 0)
        mn = f[i + 1] - f[i]
        over_w = 11.0 if (v2 and f[i + 1] - f[i] == 1 and f[i] >= 3) else 3.0
        c += over_w * max(0, d - mx) + 2 * max(0, mn - d) + 0.3 * abs(d - (OFF[f[i + 1] - 1] - OFF[f[i] - 1]))
        if v2 and d > mx + 2:
            c += 140.0 * (d - mx - 1)
        if v2 and f[i + 1] - f[i] == 1 and f[i] >= 2:
            # Avoid cramping tendon-bound non-thumb pairs (3-4, 4-5) to their anatomical limit when freer fingers exist.
            if f[i] == 3 and d >= 3:
                c += 3.4 if len(f) == 2 else 1.4
            elif f[i] == 4 and d >= 3:
                c += 2.6 if len(f) == 2 else 1.1
            elif f[i] == 2 and d >= 4 and len(f) == 2:
                c += 2.6
            if d == 1 and (is_black(pitches[i]) != is_black(pitches[i + 1])):
                c += 1.4
    for i in range(len(f)):
        for j in range(i + 2, len(f)):
            mx = SPAN.get(f[i] * 10 + f[j], 0)
            d = hps[j] - hps[i]
            c += 4 * max(0, d - mx)
            if v2 and d > mx + 2 and (1 not in (f[i], f[j]) or d > mx + 3):
                c += 140.0 * (d - mx - 1)
    wide_dyad = len(f) == 2 and (hps[-1] - hps[0]) >= 7
    chord = len(f) >= 3 or wide_dyad
    if len(f) >= 2:
        # chord shape: outer fingers should span the chord the way a relaxed hand does (C-E-G -> 1-3-5, not 1-2-3)
        c += 0.4 * abs((hps[-1] - hps[0]) - (OFF[f[-1] - 1] - OFF[f[0] - 1]))
    if len(f) == 3:
        d0, d1 = hps[1] - hps[0], hps[2] - hps[1]
        span3 = hps[2] - hps[0]
        if span3 >= 7 and (f[0] != 1 or f[2] != 5):
            c += 1.2
        if d1 >= 5 and d0 <= 4:
            if f[1] != 2:
                c += 0.35
        elif d0 >= 5 and d1 <= 4:
            if f[1] == 2:
                c += 0.35
        elif f[1] != 3:
            c += 0.25
    elif len(f) == 4 and (hps[-1] - hps[0]) >= 8:
        if f[0] != 1 or f[-1] != 5:
            c += 1.5
    if wide_dyad:
        ft = tuple(f)
        span = hps[-1] - hps[0]
        if span >= 10:
            if ft == (1, 4):
                c += 3.5
            elif ft != (1, 5):
                c += 24.0
        elif span == 9:
            if ft != (1, 5):
                c += 5.0
        elif span == 8:
            if ft == (1, 4):
                c += 1.5
            elif ft != (1, 5):
                c += 5.0
        else:  # span == 7 (perfect 5th): (2, 4) exceeds SPAN[24]=6 and splays inner fingers
            if ft not in ((1, 5), (1, 4), (2, 5)):
                c += 2.6
            elif ft == (1, 4):
                c += 0.25
            elif ft == (2, 5):
                c += 0.4
    for i, p in enumerate(pitches):
        if is_black(p):   # "no thumb on black keys" is a scale rule; block chords put the thumb there routinely
            if v6f:
                c += (0.3 if chord else 7.5) if f[i] == 1 else 0 if chord else 1.6 if f[i] == 5 else 0
            else:
                c += (0.3 if chord else 2.8) if f[i] == 1 else 0 if chord else 0.8 if f[i] == 5 else 0
        if f[i] == 4:
            c += 0.5
        if f[i] == 5:
            c += 0.3
    return c


def pos(hps, f):
    return sum(h - OFF[x - 1] for h, x in zip(hps, f)) / len(f)


def trans(a, b):
    """a, b: (t, hps, fingers) of consecutive onsets (hps sorted thumb side first)."""
    gap = b[0] - a[0]
    shift = abs(pos(b[1], b[2]) - pos(a[1], a[2]))
    # moving the whole hand costs more the further it goes in a short time (a 6-key jump in 0.28 s cost 2.8, less than
    # crossing 3 over the thumb, so scales were played by hopping the hand)
    c = (0.5 + 0.06 * shift) * shift * min(1.2, max(0.2, 1.2 - gap))
    if len(a[2]) >= 2 and len(b[2]) >= 2:
        if (len(a[2]) == 2 and len(b[2]) == 2 and gap <= 1.0
                and (a[1][-1] - a[1][0]) >= 7 and (b[1][-1] - b[1][0]) >= 7
                and tuple(a[2]) != tuple(b[2])):
            c += 1.8
        return c   # chord to chord: the hand re-forms; melodic crossing/top-voice rules do not apply
    if REFORM and len(a[2]) == 1 and len(b[2]) >= 3:
        return c   # melody note into a block chord: the hand re-forms as well (see REFORM)
    if len(a[2]) >= 2 and len(b[2]) == 1:
        ia = 0 if b[1][0] <= a[1][0] else -1
        xp, xf, yp, yf = a[1][ia], a[2][ia], b[1][0], b[2][0]
    elif len(a[2]) == 1 and len(b[2]) >= 2:
        ib = 0 if a[1][0] <= b[1][0] else -1
        xp, xf, yp, yf = a[1][0], a[2][0], b[1][ib], b[2][ib]
    else:
        xp, xf, yp, yf = a[1][-1], a[2][-1], b[1][-1], b[2][-1]
    d = yp - xp
    if (len(a[2]) >= 2 or len(b[2]) >= 2) and abs(d) >= 7:
        return c   # large register jump out of / into a chord: the whole hand lifts and relocates
    if abs(d) >= 13:
        if xf == yf:
            c += SAME_FINGER_FAST * max(0.0, SAME_FINGER_S - gap) / SAME_FINGER_S
            c += 24.0 * max(0.0, 0.18 - gap) / 0.18
        return c
    # With time between the onsets the hand simply moves, so stretch and crossing rules fade out (0.15 s: full, 0.5 s:
    # none). Without this a 23-semitone leap after 0.6 s cost 37 by "stretch" and the search reused the same finger
    # instead, then held E4 with finger 3 under a B4 on finger 4 (Titanic right hand, 11 s). Held notes are still
    # checked for span and crossing in plan_hand (own()).
    tight = 1.0 - min(1.0, max(0.0, (gap - 0.15) / 0.35))
    if d == 0:
        swap_cost = 2.4 if gap >= 0.14 else 1.0
        return c + (0.3 if xf == yf else swap_cost)
    if (d > 0 and yf > xf) or (d < 0 and yf < xf):
        sp = ARP_SPAN if abs(d) >= 5 else SPAN
        if 1 in (xf, yf) and abs(d) >= 5:   # thumb-index/middle open naturally on broken chords without dragging the wrist
            c *= 0.45
        wide_pen = 0.0
        if len(a[2]) == 1 and len(b[2]) == 1 and 8 <= abs(d) <= 12 and gap <= 0.55:
            pair = (min(xf, yf), max(xf, yf))
            if abs(d) >= 9:
                if pair == (1, 2):
                    wide_pen = 3.8
                elif pair == (1, 4):
                    wide_pen = 1.2
                elif pair != (1, 5):
                    wide_pen = 2.8
            else:  # abs(d) == 8
                if pair == (1, 2):
                    wide_pen = 3.5
                elif pair not in ((1, 5), (1, 4)):
                    wide_pen = 2.5
        return c + 2.5 * tight * max(0, abs(d) - sp[min(xf, yf) * 10 + max(xf, yf)]) + wide_pen
    if xf == yf:
        # one finger on two different keys needs time to lift, move and land: at fast tempo it cannot (fast-scale fixture: 3-3-3-3 runs).
        # With time it is just the hand moving, so the cost fades like the others (it stayed 3 and made the search avoid
        # ending an arpeggio on the thumb: Titanic 25 s, left hand E2-B2-E3 got 4-1-3 with a crossing instead of 5-2-1).
        # (fades from 0.3 s to 1 s: at 0.34 s a fully faded cost gave 5-1-1, the thumb hopping from B2 to E3)
        c += 24.0 * max(0.0, 0.18 - gap) / 0.18
        if motion_profile.FINGERING_V6:
            # Penalize lazy same-finger hops across close intervals (<=4 st) or thumb onto black keys,
            # while permitting genuine slow hand relocations on wide white-key leaps (>=5 st, >=0.45s).
            slow = max(0.28, 1.0 - min(1.0, max(0.0, (gap - 0.50) / 0.80)))
            leap_relax = 0.45 if (abs(d) >= 5 and gap >= 0.42 and not is_black(abs(yp))) else 1.0
            bk_hop = 3.5 if (xf == 1 and is_black(abs(yp))) else 0.0   # abs(yp): LH hps are negated!
            return c + (5.2 * slow * leap_relax) + bk_hop + SAME_FINGER_FAST * max(0.0, SAME_FINGER_S - gap) / SAME_FINGER_S
        slow = max(0.15, 1.0 - min(1.0, max(0.0, (gap - 0.3) / 0.7)))
        return c + 3 * slow + SAME_FINGER_FAST * max(0.0, SAME_FINGER_S - gap) / SAME_FINGER_S
    # crossings: non-thumb crossings & 4/5-over-1 are avoided unless genuinely slow; thumb-under 2 raised to prevent 2-1-2-1 crab-walk
    nt_fade = 1.0 - min(1.0, max(0.0, (gap - 0.15) / 0.45))
    five_fade = 1.0 - min(1.0, max(0.0, (gap - 0.15) / 0.50))
    if 1 not in (xf, yf):
        return c + 6.0 + 12.0 * nt_fade
    if 5 in (xf, yf):
        if motion_profile.FINGERING_V6:
            return c + 1.5 + 26.5 * five_fade   # continuous ramp (zero discontinuity cliff) blocking 1<->5 inversions
        return c + 1.5 + 14.0 * five_fade
    jump4 = (5.5 * (1.0 - min(1.0, max(0.0, (gap - 0.15) / 0.40)))) if (4 in (xf, yf) and abs(d) >= 4) else 0.0
    wide_cross_v6 = (2.4 * max(0, abs(d) - 2)) if motion_profile.FINGERING_V6 else 0.0
    # Large interval after a detached thumb: allow relocating the arm
    # instead of forcing the same thumb to jump to another black key.
    if xf == 1 and yf in (2, 3) and abs(d) >= 7 and is_black(abs(yp)):
        wide_cross_v6 *= max(0., min(1., (.36 - gap) / .15))
    if d > 0:
        # the thumb passes under 2-4, most easily under 3; under 4 the hand had to swing during the held 4 and dragged it 13 mm
        # off its key (classical 023, left hand, 2026-11-21)
        return c + 1.5 + wide_cross_v6 + tight * (4.2 if xf == 2 else 1.8 if xf == 3 else 4.5) + jump4
    # a finger crossing over the thumb: 3 is natural, 2 and 4 harder
    if motion_profile.FINGERING_V6 and yf == 4:
        return c + 2.5 + wide_cross_v6 + (6.8 * five_fade) + jump4
    return c + 1.5 + wide_cross_v6 + tight * (1.8 if yf == 3 else 4.2 if yf == 2 else 3.5) + jump4


def _future_reach(groups, index, hps, options):
    """Rank partial beams by remaining finger reach into fast, wide passages."""
    t, _ = groups[index]
    costs = dict.fromkeys(options, 0.)
    for when, future in groups[index+1:index+4]:
        dt = when - t
        if dt > .32:
            break
        low, high = min(future), max(future)
        span = max(high, max(hps)) - min(low, min(hps))
        if span < 10:
            continue
        horizon = min(.32, .12 + .012 * (span - 10))
        if dt >= horizon:
            continue
        for f in options:
            # Allow a wrist shift while the fingers travel, then charge for
            # the stretch that cannot be covered by the remaining fingers.
            reach = max(max(h - low - (SPAN[10 + x] if x > 1 else 0),
                            high - h - (SPAN[10*x + 5] if x < 5 else 0))
                        for h, x in zip(hps, f))
            costs[f] += .45 * (1 - dt / horizon) * min(8., max(0., reach - 32 * dt)) ** 2
    return costs


def plan_hand(notes, side, hold_tolerance=HOLD_EPS, *, allow_letgo=True, forbidden_by_id=None):
    m = -1 if side == 'L' else 1
    result, warnings = {}, []
    groups = group_onsets(notes)
    all_th = [(g['t'], [m * n['pitch'] for n in g['notes']]) for g in groups]
    beams = [(0.0, {}, None, (), [])]   # cost, holds{finger:(on,off,hp,pitch)}, prev (t,hps,f), recent ((t,hp,f),...), choices
    for gi, g in enumerate(groups):
        ns = sorted(g['notes'], key=lambda n: m * n['pitch'])
        win_hps = [hp for t_, hps_ in all_th if abs(t_ - g['t']) <= 0.48 for hp in hps_]
        win_lo, win_hi = (min(win_hps), max(win_hps)) if win_hps else (0, 0)
        is_arp = (win_hi - win_lo >= 7) and any(abs(b - a) >= 3 for a, b in zip(win_hps, win_hps[1:]))
        if len(ns) > 5:
            for n in ns[5:]:
                result[n['id']] = {'hand': side, 'finger': None, 'status': 'unassigned', 'reason': 'more than five simultaneous notes in one hand'}
                warnings.append(f"{n['id']}: more than five notes at t={g['t']:.3f} in hand {side}")
            ns = ns[:5]
        k = len(ns)
        locked = {i: n['lockedFinger'] for i, n in enumerate(ns) if n.get('lockedFinger') is not None}
        hps = [m * n['pitch'] for n in ns]
        pitches = [n['pitch'] for n in ns]
        options = [c for c in combinations(range(1, 6), k) if all(c[i] == f for i, f in locked.items())]
        if not options:   # locks contradict pitch order; keep the locks, fill the rest freely
            options = []
            free_f = [f for f in range(1, 6) if f not in locked.values()]
            for rest in combinations(free_f, k - len(locked)):
                it = iter(rest)
                options.append(tuple(locked[i] if i in locked else next(it) for i in range(k)))
            warnings.append(f"t={g['t']:.3f} {side}: locked fingers cross the pitch order")
        nxt = []
        preview = _future_reach(all_th, gi, hps, options) if motion_profile.LOOKAHEAD else None
        transitions = {}
        reform = REFORM and k >= 3 and gi > 0 and len(groups[gi - 1]['notes']) == 1
        for cost, holds, prev, recent, choices in beams:
            live = {f: h for f, h in holds.items() if h[1] > g['t'] + hold_tolerance}
            phys_live = {f: h for f, h in holds.items() if h[1] > g['t'] - 0.045}
            travel_hold = {f: h for f, h in holds.items() if h[1] > g['t'] - 0.12 or g['t'] - h[0] < 0.14}
            rec = tuple((t_, hp_, f_) for t_, hp_, f_ in recent if g['t'] - t_ <= 1.1)
            rec_map = {hp_: f_ for _, hp_, f_ in rec}
            for f in options:
                c = cost + preview[f] if preview is not None else cost
                clash = []
                for n_i, x in zip(ns, f):
                    if x in live and live[x][1] > n_i['on'] + hold_tolerance:
                        clash.append(x)
                    if x in travel_hold and travel_hold[x][3] != n_i['pitch']:
                        prev_on, prev_off, _, prev_pitch = travel_hold[x]
                        dt_on = n_i['on'] - prev_on
                        d_st = abs(n_i['pitch'] - prev_pitch)
                        if dt_on < 0.025 or int(round(n_i['on'] * 60.0)) == int(round(prev_on * 60.0)):
                            c += 400.0
                        else:
                            need_s = 0.015 + 0.008 * d_st
                            free_on = n_i['on'] - prev_off
                            hard_def = need_s - (dt_on - 0.025)
                            if hard_def > 0.0 and free_on < 0.010:
                                c += 360.0 * hard_def * d_st
                                if free_on < 0.005 and d_st >= 3:
                                    c += 80.0
                            elif dt_on < 0.10 and free_on < need_s:
                                c += 25.0 * (need_s - free_on) * min(d_st, 6)
                if clash:
                    if motion_profile.PLAY_V2 or motion_profile.PLAY_V6:
                        # A held finger that cannot physically coexist with the new chord (>12 st away or >=10 st wide chord)
                        # lets go cleanly under the pedal instead of forcing an impossible non-thumb stretch like 4-5 on an octave.
                        new_span = (max(hps) - min(hps)) if hps else 0
                        unreach_held = lambda x: (
                            allow_letgo and LETGO and (
                                g['t'] - live[x][0] >= LETGO_S
                                or any(abs(hp_ - live[x][2]) > 12 for hp_ in hps)
                                or (new_span >= 10 and x == 1 and g['t'] - live[x][0] >= 0.12)
                            )
                        )
                        long_held = sum(unreach_held(x) for x in clash)   # see LETGO
                    else:
                        long_held = sum(allow_letgo and LETGO and g['t'] - live[x][0] >= LETGO_S for x in clash)   # see LETGO
                    c += 250.0 * (len(clash) - long_held) + LETGO_COST * long_held
                # held + new notes together must be playable as one hand shape
                allh = sorted([(h[2], h[3], x) for x, h in live.items() if x not in f] + list(zip(hps, pitches, f)))
                fs = [a[2] for a in allh]
                c += own([a[0] for a in allh], [a[1] for a in allh], fs)
                if is_arp and k == 1:
                    hp0, f0 = hps[0], f[0]
                    if f0 == 5 and win_hi - hp0 >= 5:
                        c += 3.5
                    elif f0 == 4 and win_hi - hp0 >= 7:
                        c += 2.2
                    if f0 == 1 and hp0 - win_lo >= 3:
                        c += 3.0
                for hp_, x in zip(hps, f):
                    if hp_ in rec_map and rec_map[hp_] != x:
                        c += 1.6
                if forbidden_by_id:
                    for n_i, x in zip(ns, f):
                        forb = forbidden_by_id.get(n_i['id'])
                        if forb and x in forb:
                            c += 500.0
                for hp_, x in zip(hps, f):
                    if reform:
                        continue   # block chord after a melody note: no crossing against notes already let go (see REFORM)
                    for idx_r, (t_, rhp, rf) in enumerate(rec):
                        if 1 not in (x, rf) and g['t'] - t_ <= 0.50 and (hp_ - rhp) * (x - rf) < 0:
                            # Do not flag across a thumb pivot (thumb-under/finger-over already relocated the hand)
                            if not any(rm == 1 for _, _, rm in rec[idx_r + 1:]):
                                c += 6.0
                    for held_f, held_h in phys_live.items():
                        if held_f != x and held_f not in live and (hp_ - held_h[2]) * (x - held_f) < 0:
                            if 1 not in (x, held_f):
                                c += 24.0
                            elif 4 in (x, held_f) or 5 in (x, held_f):
                                c += 9.0
                            elif held_h[1] > g['t'] - 0.020 or abs(hp_ - held_h[2]) >= 3:
                                c += 5.0
                if fs != sorted(fs):
                    non_thumb_cross = any(
                        fs[u] > fs[v] and 1 not in (fs[u], fs[v])
                        for u in range(len(fs)) for v in range(u + 1, len(fs))
                    )
                    c += 50 if non_thumb_cross else 6   # crossing a held finger (heavy penalty for non-thumb crosses)
                if prev is not None:
                    # Every beam shares both chords and their times. Only the finger choices vary.
                    transition = (tuple(prev[2]), f)
                    if transition not in transitions:
                        transitions[transition] = trans(prev, (g['t'], hps, list(f)))
                    c += transitions[transition]
                nh = {x: h for x, h in holds.items() if h[1] > g['t'] - 0.12 or g['t'] - h[0] < 0.14}
                for x, n in zip(f, ns):
                    nh[x] = (n['on'], n['off'], m * n['pitch'], n['pitch'])
                nrec = (rec + tuple((g['t'], hp_, x) for hp_, x in zip(hps, f)))[-4:]
                nxt.append((c, nh, (g['t'], hps, list(f)), nrec, choices, (ns, f, clash)))
        nxt.sort(key=lambda b: b[0])
        # one beam per state: the future cost depends only on the last fingers and what is still held. Without this the
        # 64 beams were all histories ending in the same cheapest finger, and a choice that pays off two notes later was
        # lost (Titanic 44 s: A4-B4-C#5-E5 got 3-1-3-5 although 1-2-3-5 cost 6.7 less).
        seen, beams = set(), []
        for b in nxt:
            live_key = tuple(sorted((x, round(h[1], 3), h[2]) for x, h in b[1].items() if h[1] > g['t'] + hold_tolerance))
            recent_key = tuple(sorted((x, round(h[0], 3), h[3]) for x, h in b[1].items() if g['t'] - h[0] < 0.045))
            key = (tuple(b[2][2]), live_key, recent_key, tuple((hp_, f_) for _, hp_, f_ in b[3][-2:]))
            if key not in seen:
                seen.add(key)
                beams.append((*b[:4], b[4] + [b[5]]))
                if len(beams) == BEAM:
                    break
    if beams and beams[0][4]:
        for ns, f, clash in beams[0][4]:
            for n, x in zip(ns, f):
                status = 'locked' if n.get('lockedFinger') is not None else 'ok'
                entry = {'hand': side, 'finger': x, 'status': status}
                if x in clash:
                    entry['status'] = 'conflict'
                    entry['reason'] = 'finger still holding an earlier note'
                    warnings.append(f"{n['id']}: finger {x} reused while holding")
                result[n['id']] = entry
    return result, warnings, (beams[0][0] if beams else 0.0)


def plan_fingering(notes, *, hold_tolerance=HOLD_EPS):
    """Set hold_tolerance to zero for exact physical press/hold intervals."""
    if not math.isfinite(hold_tolerance) or hold_tolerance < 0:
        raise ValueError('hold_tolerance must be a finite, nonnegative time in seconds')
    validate(notes)
    side = split_hands(notes)
    assignments, warnings, cost = {}, [], {}
    for s in ('L', 'R'):
        r, w, c = plan_hand([n for n in notes if side[n['id']] == s], s, hold_tolerance)
        assignments.update(r); warnings += w; cost[s] = c
    for n in notes:
        if n.get('lockedHand') and assignments[n['id']]['hand'] != n['lockedHand']:
            raise AssertionError('locked hand not respected')
    return {'assignments': assignments, 'warnings': warnings, 'cost': cost}


def plan_baked_fingering(motion, *, hold_tolerance=0.):
    """Keep the baked hands and locks, and reserve each digit from press to end of hold."""
    contacts = {c['noteId']: c for c in motion['contacts']}
    notes = []
    for n in motion['notes']:
        c = contacts[n['id']]
        start = max(0., c['phases']['press'][0])
        physical = dict(n, on=start, off=max(start+1e-6, c['phases']['hold'][1]), lockedHand=c['hand'])
        if motion['assignments'][n['id']].get('status') == 'locked':
            physical['lockedFinger'] = c['finger']
        notes.append(physical)
    return plan_fingering(notes, hold_tolerance=hold_tolerance)


def _retry_conflict(notes, side, updated):
    """A retry cannot rely on early release: the physical schedule is already fixed."""
    held = {}
    for n in sorted(notes, key=lambda n: n.get('on', n.get('start', 0.0))):
        if n.get('hand') != side or not n.get('finger'):
            continue
        f = updated.get(n['id'], n['finger'])
        changed = f != n['finger']
        on = n.get('on', n.get('start', 0.0))
        off = n.get('off', min(n.get('release', float('inf')), n.get('end', on + .05)))
        active = [(end, pitch, moved) for end, pitch, moved in held.get(f, ()) if end > on + 1e-7]
        if any(pitch != n['pitch'] and (changed or moved) for _, pitch, moved in active):
            return True
        active.append((max(off, on + .03), n['pitch'], changed))
        held[f] = active
    return False


def refinger_window(notes, side, t_lo, t_hi, forbidden_by_id, *, context_s=1.2, hold_tolerance=HOLD_EPS):
    """Re-solve fingering for a short local window [t_lo, t_hi] on `side` with before/after context locked.

    Used by Stage 1 -> Stage 0 infeasibility feedback when an active finger set has no physically
    feasible FK pose. Notes outside [t_lo, t_hi] within +/-context_s keep their existing finger locked.
    Returns (updated_fingers_by_id, changed_count).
    """
    win_notes = []
    for n in notes:
        if n.get('hand') != side or not n.get('finger'):
            continue
        t_on = float(n.get('on', n.get('start', 0.0)))
        t_off = float(n.get('off', min(n.get('release', n.get('end', t_on + 0.05)), n.get('end', t_on + 0.05))))
        if t_off < t_lo - context_s or t_on > t_hi + context_s:
            continue
        item = {
            'id': n['id'],
            'pitch': int(n['pitch']),
            'on': t_on,
            'off': max(t_on + 0.02, t_off),
            'velocity': float(n.get('velocity', 0.5)),
            'channel': int(n.get('channel', 0)),
            'lockedHand': side,
        }
        if t_on < t_lo - 1e-4 or t_on > t_hi + 1e-4:
            item['lockedFinger'] = int(n['finger'])
        elif n.get('lockedFinger') is not None:
            item['lockedFinger'] = int(n['lockedFinger'])
        win_notes.append(item)
    if not win_notes:
        return {}, 0
    res, _, _ = plan_hand(win_notes, side, hold_tolerance=hold_tolerance, forbidden_by_id=forbidden_by_id)
    updated, changed = {}, 0
    orig = {n['id']: int(n['finger']) for n in notes if n.get('hand') == side and n.get('finger')}
    for nid, entry in res.items():
        if entry.get('finger') is not None:
            f_new = int(entry['finger'])
            updated[nid] = f_new
            if orig.get(nid) != f_new:
                changed += 1
    if changed and _retry_conflict(notes, side, updated):
        return {}, 0
    return updated, changed


if __name__ == '__main__':
    # self-check: C major scale up in the right hand uses a thumb-under (finger 1 after 3 or 4)
    scale = [60, 62, 64, 65, 67, 69, 71, 72]
    ns = [{'id': f'n{i}', 'pitch': p, 'on': i * 0.25, 'off': i * 0.25 + 0.2, 'velocity': 0.7, 'channel': 0} for i, p in enumerate(scale)]
    a = plan_fingering(ns)['assignments']
    fs = [a[f'n{i}']['finger'] for i in range(8)]
    print('scale fingers', fs)
    assert fs[0] == 1 and fs.count(1) == 2, fs
    ns.append({'id': 'lock', 'pitch': 74, 'on': 2.0, 'off': 2.2, 'velocity': 0.7, 'channel': 0, 'lockedHand': 'R', 'lockedFinger': 2})
    assert plan_fingering(ns)['assignments']['lock']['finger'] == 2
    # block chords use chord shapes, thumb allowed on black keys: D and Eb major -> 1-3-5
    ch = [{'id': f'c{i}', 'pitch': p, 'on': 0.5 + 0.8 * (i // 3), 'off': 0.9 + 0.8 * (i // 3), 'velocity': 0.7, 'channel': 0}
          for i, p in enumerate([62, 66, 69, 63, 67, 70])]
    a = plan_fingering(ch)['assignments']
    assert [a[f'c{i}']['finger'] for i in range(6)] == [1, 3, 5, 1, 3, 5], a
    locked = [dict(ns[0], id='first', off=.203, lockedHand='R', lockedFinger=1),
              dict(ns[1], id='next', on=.200, lockedHand='R', lockedFinger=1)]
    assert not plan_fingering(locked)['warnings']
    assert plan_fingering(locked, hold_tolerance=0)['assignments']['next']['status'] == 'conflict'
    locked[0]['off'] = .200
    assert not plan_fingering(locked, hold_tolerance=0)['warnings']
    # relsplit: right-hand melody held for seconds (pedal baked into the MIDI), then C3 | E4 G4 B4: E4 and G4 go right
    held = [{'id': f'h{i}', 'pitch': p, 'on': i * 0.4, 'off': 6.0, 'velocity': 0.7, 'channel': 0} for i, p in enumerate([83, 81, 74, 76, 79])]
    ch = [{'id': f'k{p}', 'pitch': p, 'on': 2.2, 'off': 2.6, 'velocity': 0.7, 'channel': 0} for p in (48, 64, 67, 71)]
    RELSPLIT, was = True, RELSPLIT
    sides = split_hands(held + ch)
    # ... and a held left-hand bass is not dropped to take the lower note of right-hand octaves (they fit in one hand)
    octs = [{'id': f'o{i}{p}', 'pitch': p + 12 * j, 'on': 0.26 + 0.24 * i, 'off': 0.46 + 0.24 * i, 'velocity': 0.7, 'channel': 0}
            for i, p in enumerate([67, 67, 67, 72, 72, 72]) for j in (0, 1)]
    bass = [{'id': 'bass', 'pitch': 43, 'on': 0.24, 'off': 2.0, 'velocity': 0.7, 'channel': 0}]
    oct_sides = split_hands(bass + octs)
    RELSPLIT = was
    assert [sides[f'k{p}'] for p in (48, 64, 67, 71)] == ['L', 'R', 'R', 'R'], sides
    assert oct_sides['bass'] == 'L' and all(oct_sides[o['id']] == 'R' for o in octs), oct_sides
    # reform: melody D5 E5 G5 E5 D5 E5, released 15 ms before C4 F4 B4 (Fujii 205.2 s): the chord gets 1-2-5, not 1-2-3
    mel = [{'id': f'm{i}', 'pitch': p, 'on': 0.217 * i, 'off': 1.287, 'velocity': 0.7, 'channel': 0} for i, p in enumerate([74, 76, 79, 76, 74, 76])]
    for i in (0, 1, 3):
        mel[i]['off'] = mel[i]['on'] + 0.15
    blk = [{'id': f'b{p}', 'pitch': p, 'on': 1.302, 'off': 1.7, 'velocity': 0.7, 'channel': 0} for p in (60, 65, 71)]
    was, got = REFORM, {}
    for REFORM in (False, True):
        r_ = plan_hand(mel + blk, 'R')[0]
        got[REFORM] = [r_[f'b{p}']['finger'] for p in (60, 65, 71)]
    REFORM = was
    print('reform chord', got)
    assert got[True] == [1, 2, 5] and got[False] == [1, 2, 3], got
    # letgo: Fujii 68.69 s, F#5 held 12.8 s (pedal baked in) while G5 A#5 G5 F5 G5 F5 D5 play on: without letgo F5 F5 D5
    # all go to the thumb with no gap between them; with it the hand lets go of F#5 and the F5s get another finger
    line = [(78, 0.0, 12.82), (79, 0.87, 1.30), (82, 1.08, 1.30), (79, 1.30, 1.74), (77, 1.52, 1.74), (79, 1.74, 2.61),
            (77, 1.95, 2.17), (74, 2.17, 2.39)]
    line = [{'id': f'l{i}', 'pitch': p, 'on': a, 'off': b, 'velocity': 0.7, 'channel': 0} for i, (p, a, b) in enumerate(line)]
    line[0].update(lockedHand='R', lockedFinger=2)   # in the song the notes before put F#5 on R2
    was, thumbs = LETGO, {}
    for LETGO in (False, True):
        r_ = plan_hand(line, 'R')[0]
        thumbs[LETGO] = [r_[f'l{i}']['finger'] for i in (4, 6, 7)]
    LETGO = was
    print('letgo F5 F5 D5 fingers', thumbs)
    assert thumbs[False] == [1, 1, 1] and thumbs[True].count(1) <= 1, thumbs
    # wide_dyad regression: list f passed by plan_hand must match tuple f
    assert own([63, 73], [63, 73], [1, 5]) == own([63, 73], [63, 73], (1, 5))
    assert own([63, 73], [63, 73], [1, 5]) < 5.0 < own([63, 73], [63, 73], [2, 5])
    print('ok')
