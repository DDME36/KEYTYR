"""Shared physical note planning for MIDI analysis and hand generation."""
from bisect import bisect_left, bisect_right
from itertools import accumulate
import os
import re

import numpy as np
import fingering
import motion_profile

CHORD_S = 0.035                 # strikes of one hand this close together are one group
ROLL_SPAN, ROLL_STEP_S = 12, 0.04   # a one-hand block chord wider than an octave is rolled up from its lowest note, this far
                                # apart (For Elise 085: a right-hand 10th was played as a block and the little finger missed 16 mm)
REPEAT_GAP_S = 0.110            # minimum release-to-strike gap on a repeated key so the key and finger visibly re-articulate


def _is_explicit_hand_lock(note):
    return note.get('lockedHand') in ('L', 'R') and note.get('handLockSource', 'explicit') != 'inferred'


def pedal_down_fn(pedals):
    """Return whether sustain (CC64 >= 64) stays down on the given channel over the whole interval [t0, t1]."""
    events = {}
    for p in pedals or ():
        if isinstance(p, dict):
            t, controller, value, ch = float(p['t']), int(p['controller']), float(p['value']), int(p.get('channel', 0))
        else:
            t, controller, value, *rest = p
            t, controller, value, ch = float(t), int(controller), float(value), int(rest[0]) if rest else 0
        if controller == 64:
            events.setdefault(ch, []).append((t, value >= 64))
    for ev in events.values():
        ev.sort(key=lambda item: item[0])

    def down(t0, t1, channel=0):
        ev = events.get(channel, ())
        state = False
        for t, d in ev:
            if t > t0:
                break
            state = d
        return state and not any(t0 < t <= t1 and not d for t, d in ev)
    return down


def _baked_sustain_active(baked_sustain=False):
    mode = motion_profile.BAKED_SUSTAIN_MODE
    return mode == 'on' or (bool(baked_sustain) and mode != 'off')


def detect_baked_sustain(notes, pedals=None):
    """Detect zero-CC64 MIDIs whose sustain pedal was baked into overlapping note-off lengths.

    Honors motion_profile.BAKED_SUSTAIN_MODE ('off' | 'on' | 'auto'). In 'auto', returns False
    whenever any CC64 event is present, and otherwise requires unambiguous multi-finger
    impossibility (repeated >10 simultaneous notes or extreme >=12 s holds) so unpedalled
    counterpoint (e.g. Bach fugues) stays untouched.
    """
    mode = motion_profile.BAKED_SUSTAIN_MODE
    if mode == 'off':
        return False
    if mode == 'on':
        return True
    for p in pedals or ():
        ctrl = int(p['controller']) if isinstance(p, dict) else int(p[1])
        if ctrl == 64:
            return False
    if not notes or len(notes) < 20:
        return False
    events = []
    max_dur = 0.0
    very_long = 0
    for n in notes:
        s = float(n.get('start', n.get('on', 0.0)))
        e = float(n.get('end', n.get('off', s)))
        d = e - s
        if d > max_dur:
            max_dur = d
        if d >= 6.0:
            very_long += 1
        if d > 0.05:
            events.append((s, 1))
            events.append((e - 0.05, -1))
    events.sort(key=lambda item: (item[0], item[1]))
    active = 0
    over_ten = 0
    for _, delta in events:
        active += delta
        if delta > 0 and active > 10:
            over_ten += 1
            if over_ten >= 3:
                return True
    return max_dur >= 12.0 and very_long >= 2


def has_sustain(t0, t1, channel=0, *, pedal_down=None, baked_sustain=False):
    """Return True when [t0, t1] is sustained by real CC64 pedal or confirmed baked-sustain."""
    if _baked_sustain_active(baked_sustain):
        return True
    return pedal_down is not None and bool(pedal_down(t0, t1, channel))


def _trim_baked_sustain_holds(idx_h, start_map, phys_off, notes, side):
    """Trim stale note-off tails before fingering ONLY for confirmed zero-CC64 baked-sustain MIDIs.

    Prevents multi-second baked sustain tails (e.g. 30 s holds with no CC64) from pinning fingers
    during fingering; audio soundEnd stays untouched. General early release lives in own_gen.early_release.
    """
    grp_len_by_i = {idx_n: len(g) for g in _group_by_chord(idx_h, start_map) for idx_n in g}
    for k_i, i in enumerate(idx_h):
        if phys_off[i] - start_map[i] < 0.35:
            continue
        p_i = notes[i]['pitch']
        blk_i = fingering.is_black(p_i)
        for j in idx_h[k_i + 1:]:
            dt_ij = start_map[j] - start_map[i]
            if start_map[j] >= phys_off[i] - 0.12:
                break
            p_j = notes[j]['pitch']
            if dt_ij >= 0.16 and abs(p_j - p_i) == 1:
                if grp_len_by_i.get(j, 1) == 1 and (not blk_i) and fingering.is_black(p_j):
                    continue
                new_off = max(start_map[i] + 0.12, start_map[j] - 0.060)
                if new_off < phys_off[i]:
                    phys_off[i] = new_off
                break
    for k_i, i in enumerate(idx_h):
        if phys_off[i] - start_map[i] < 0.40:
            continue
        p_i = notes[i]['pitch']
        thumb_side = []
        for j in idx_h[k_i + 1:]:
            if start_map[j] >= phys_off[i] - 0.08:
                break
            if start_map[j] - start_map[i] < 0.14 or grp_len_by_i.get(j, 1) != 1:
                continue
            p_j = notes[j]['pitch']
            dp_th = (p_i - p_j) if side == 'R' else (p_j - p_i)
            if dp_th >= 2 and (not thumb_side or p_j != thumb_side[-1][1]):
                thumb_side.append((j, p_j, dp_th))
                if len(thumb_side) >= 2 and (grp_len_by_i.get(i, 1) == 1 or max(x[2] for x in thumb_side) >= 6):
                    new_off = max(start_map[i] + 0.14, start_map[thumb_side[0][0]] - 0.055)
                    if new_off < phys_off[i]:
                        phys_off[i] = new_off
                    break
    for gn in _group_by_chord(idx_h, start_map):
        t_gn = min(start_map[j] for j in gn)
        act = [i for i in idx_h if start_map[i] < t_gn - CHORD_S and phys_off[i] > t_gn + 0.06]
        if len(act) + len(gn) < 4:
            continue
        ps_all = [notes[i]['pitch'] for i in act] + [notes[j]['pitch'] for j in gn]
        has_bw = any(fingering.is_black(p) for p in ps_all) and any(not fingering.is_black(p) for p in ps_all)
        if (max(ps_all) - min(ps_all) < 8) and not has_bw:
            continue
        stale = sorted(
            [i for i in act if (phys_off[i] - start_map[i] >= 0.65) and (t_gn - start_map[i] >= 0.35)],
            key=lambda i: start_map[i],
        )
        cur_cnt = len(act) + len(gn)
        for i in stale:
            if cur_cnt <= 3:
                break
            new_off = max(start_map[i] + 0.18, t_gn - 0.060)
            if new_off < phys_off[i]:
                phys_off[i] = new_off
                cur_cnt -= 1


def _group_by_chord(idxs, start_map):
    cgroups = []
    for i in idxs:
        if cgroups and start_map[i] - start_map[cgroups[-1][0]] <= CHORD_S:
            cgroups[-1].append(i)
        else:
            cgroups.append([i])
    return cgroups


def _plan_roll(grp, nxt_on, notes, orig_start, start_map):
    """Group a wide single-hand chord into ascending roll tiers and compute step spacing."""
    t0 = min(start_map[i] for i in grp)
    ordered = sorted(grp, key=lambda i: (notes[i]['pitch'], orig_start[i]))
    tiers = [[ordered[0]]]
    for i in ordered[1:]:
        cur = tiers[-1]
        if (orig_start[cur[0]] - t0 >= 0.015
                and abs(orig_start[i] - orig_start[cur[-1]]) <= 0.004
                and notes[i]['pitch'] - notes[cur[0]]['pitch'] <= 4
                and len(cur) < 3):
            cur.append(i)
        else:
            tiers.append([i])
    n_steps = max(1, len(tiers) - 1)
    avail = nxt_on - t0
    if avail >= 0.050 + ROLL_STEP_S * n_steps:
        step_s = ROLL_STEP_S
    elif avail > 0.015:
        margin = min(0.050, max(0.008, 0.25 * avail))
        step_s = min(ROLL_STEP_S, max(0.005, (avail - margin) / n_steps))
    else:
        step_s = max(0.001, (avail * 0.6) / n_steps) if avail > 0.002 else 0.0
    if step_s * n_steps >= avail - 1e-4 and avail > 1e-3:
        step_s = max(0.0, (avail - max(0.002, 0.15 * avail)) / n_steps)
    return t0, ordered, tiers, step_s


def _trim_local_holds(idxs, local_start, local_off, notes):
    """Trim held notes before an unreachable subsequent note in one hand (>5 notes or >12 st span)."""
    trimmed_count = 0
    for k_i, i in enumerate(idxs):
        active = [i]
        for j_pos in range(k_i + 1, len(idxs)):
            j = idxs[j_pos]
            if local_start[j] >= local_off[i] - 0.005:
                break
            if local_start[j] <= local_start[i] + CHORD_S:
                active.append(j)
                continue
            active = [a for a in active if a == i or local_off[a] > local_start[j] + 0.005]
            ps = [notes[a]['pitch'] for a in active] + [notes[j]['pitch']]
            span = max(ps) - min(ps)
            if len(ps) > 5 or span > 12:
                # Cut just before the group containing j (so a rolled octave's lower note doesn't sit 6 ms inside the release).
                t_cut = local_start[j]
                for p_idx in range(j_pos - 1, k_i, -1):
                    cand_t = local_start[idxs[p_idx]]
                    if cand_t <= local_start[i] + CHORD_S or local_start[j] - cand_t >= CHORD_S:
                        break
                    t_cut = cand_t
                min_h = 0.025 if (t_cut - local_start[i]) < 0.08 else 0.055
                old_off = local_off[i]
                local_off[i] = max(local_start[i] + min_h, min(local_off[i], t_cut - 0.015))
                if old_off - local_off[i] > 0.03:
                    trimmed_count += 1
                break
            active.append(j)
    return local_off, trimmed_count


def _try_share_rim_note(notes, orig_start, phys_off, pre_hand, cand, orig_h, alt_h, sorted_all, starts_all, latest_off):
    """Evaluate moving an unlocked/inferred rim note cand from orig_h to alt_h using 2-hand local fingering."""
    if _is_explicit_hand_lock(notes[cand]):
        return False
    t_c = notes[cand]['start']
    p_c = notes[cand]['pitch']
    if alt_h == 'R' and p_c < 45:
        return False
    if alt_h == 'L' and p_c > 79:
        return False

    first = bisect_right(latest_off, t_c - 0.65)
    last = bisect_left(starts_all, t_c + 0.65)
    win_idxs = [i for i in sorted_all[first:last] if phys_off[i] > t_c - 0.65 and notes[i]['start'] < t_c + 0.65]

    sim_alt = [j for j in win_idxs if j != cand and pre_hand[j] == alt_h and notes[j]['start'] < t_c + CHORD_S and phys_off[j] > t_c - 0.015]
    grp_alt = [j for j in win_idxs if j != cand and pre_hand[j] == alt_h and abs(notes[j]['start'] - t_c) <= CHORD_S]
    sim_ps = [notes[j]['pitch'] for j in sim_alt] + [p_c]
    if len(sim_ps) > 5 or (max(sim_ps) - min(sim_ps) > ROLL_SPAN):
        return False
    grp_ps = [notes[j]['pitch'] for j in grp_alt] + [p_c]
    if len(grp_ps) > 5 or (max(grp_ps) - min(grp_ps) > ROLL_SPAN):
        return False

    sim_orig = [notes[j]['pitch'] for j in win_idxs if j != cand and pre_hand[j] == orig_h and notes[j]['start'] < t_c + 0.12 and phys_off[j] > t_c - 0.05]
    if sim_orig:
        if alt_h == 'R' and max(sim_orig) > p_c + 1:
            return False
        if alt_h == 'L' and min(sim_orig) < p_c - 1:
            return False

    prev_alt = [j for j in win_idxs if j != cand and pre_hand[j] == alt_h and notes[j]['start'] < t_c - 1e-4]
    if prev_alt:
        j_p = max(prev_alt, key=lambda j: (notes[j]['start'], notes[j]['pitch']))
        if t_c - notes[j_p]['start'] <= 0.115 and abs(p_c - notes[j_p]['pitch']) > ROLL_SPAN:
            return False
    next_alt = [j for j in win_idxs if j != cand and pre_hand[j] == alt_h and notes[j]['start'] > t_c + 1e-4]
    if next_alt:
        j_n = min(next_alt, key=lambda j: (notes[j]['start'], notes[j]['pitch']))
        if notes[j_n]['start'] - t_c <= 0.115 and abs(notes[j_n]['pitch'] - p_c) > ROLL_SPAN:
            return False

    near_alt = [j for j in win_idxs if j != cand and pre_hand[j] == alt_h and abs(notes[j]['start'] - t_c) <= 0.25]
    if near_alt:
        nearest_j = min(near_alt, key=lambda j: (abs(notes[j]['start'] - t_c), abs(notes[j]['pitch'] - p_c)))
        if abs(notes[nearest_j]['pitch'] - p_c) > 16:
            return False

    def score_plan(override):
        total_cost = 0.0
        total_warns = 0
        for h in ('L', 'R'):
            h_idxs = sorted(
                [j for j in win_idxs if override.get(j, pre_hand[j]) == h],
                key=lambda j: (notes[j]['start'], notes[j]['pitch']),
            )
            if not h_idxs:
                continue
            l_start = {j: notes[j]['start'] for j in h_idxs}
            l_off = {j: phys_off[j] for j in h_idxs}
            cgroups = _group_by_chord(h_idxs, l_start)
            extra_pen = 0.0
            for pos_g, g in enumerate(cgroups):
                ps_g = [notes[j]['pitch'] for j in g]
                span_g = max(ps_g) - min(ps_g)
                t_g = min(l_start[j] for j in g)
                if len(g) >= 2 and (span_g > ROLL_SPAN or len(g) > 5):
                    if min(abs(l_start[j] - t_c) for j in g) <= 0.15:
                        extra_pen += 85.0 + 18.0 * max(0, span_g - ROLL_SPAN) + 40.0 * max(0, len(g) - 5)
                    if span_g > ROLL_SPAN:
                        nxt_on = min((l_start[j] for ng in cgroups[pos_g + 1:] for j in ng if l_start[j] > t_g + CHORD_S), default=t_g + 1.0)
                        t0_g, _ord, tiers_g, step_sg = _plan_roll(g, nxt_on, notes, orig_start, l_start)
                        for r_idx, tier_g in enumerate(tiers_g):
                            for j in tier_g:
                                l_start[j] = t0_g + r_idx * step_sg
                                l_off[j] = max(l_off[j], l_start[j] + 0.025)
            h_idxs_ord = sorted(h_idxs, key=lambda j: (l_start[j], notes[j]['pitch']))
            cgroups_after = _group_by_chord(h_idxs_ord, l_start)
            for gp, gn in zip(cgroups_after, cgroups_after[1:]):
                t_gp = min(l_start[j] for j in gp)
                t_gn = min(l_start[j] for j in gn)
                if CHORD_S < t_gn - t_gp <= 0.115:
                    ps_pair = [notes[j]['pitch'] for j in gp + gn]
                    span_pair = max(ps_pair) - min(ps_pair)
                    if span_pair > ROLL_SPAN and (abs(t_gp - t_c) <= 0.15 or abs(t_gn - t_c) <= 0.15):
                        extra_pen += 120.0 + 15.0 * (span_pair - ROLL_SPAN)
            l_off, n_trim = _trim_local_holds(h_idxs_ord, l_start, l_off, notes)
            if h == alt_h:
                extra_pen += 20.0 * n_trim
            fn_h = [
                dict({'id': f'n{j:05d}', 'pitch': notes[j]['pitch'], 'on': l_start[j], 'off': l_off[j],
                      'velocity': min(1.0, max(0.02, notes[j]['velocity'] / 127)), 'channel': notes[j].get('channel', 0)},
                     **({'lockedFinger': notes[j]['lockedFinger']} if notes[j].get('lockedFinger') is not None else {}))
                for j in h_idxs_ord
            ]
            _, warns_h, cost_h = fingering.plan_hand(fn_h, h)
            # Local scoring cannot trim a long hold like the final planner can.
            # Before rejecting a hand swap, try a fingering that keeps that key down.
            if warns_h and fingering.LETGO:
                _, strict_warns, strict_cost = fingering.plan_hand(fn_h, h, allow_letgo=False)
                if len(strict_warns) < len(warns_h):
                    warns_h, cost_h = strict_warns, strict_cost
            total_cost += cost_h + 300.0 * len(warns_h) + extra_pen
            total_warns += len(warns_h)
        return total_cost, total_warns

    cost_a, warns_a = score_plan({})
    cost_b, warns_b = score_plan({cand: alt_h})
    return warns_b <= warns_a and cost_b + 20.0 < cost_a


def _record_advisory(advisories, item):
    if advisories is None:
        return
    key = (item.get('code'), item.get('t'), item.get('hand'), item.get('pitch'))
    if not any((a.get('code'), a.get('t'), a.get('hand'), a.get('pitch')) == key for a in advisories):
        advisories.append(item)


def source_notes(ns, *, advisories=None, allow_auto_share=None):
    by_tr = {}
    explicit_by_tr = {}
    unlocked_by_tr = {}
    for n in ns:
        tr = n.get('track', 0)
        by_tr.setdefault(tr, []).append(n['pitch'])
        unlocked_by_tr.setdefault(tr, 0)
        if n.get('lockedHand') in ('L', 'R'):
            explicit_by_tr.setdefault(tr, set()).add(n['lockedHand'])
        else:
            unlocked_by_tr[tr] += 1
    hands = {tr: next(iter(hs)) for tr, hs in explicit_by_tr.items() if len(hs) == 1}
    trs = sorted(by_tr, key=lambda t: np.median(by_tr[t])) if len(by_tr) == 2 else []
    infer_both = len(trs) == 2 and not hands and all(not explicit_by_tr.get(t) for t in trs)
    if infer_both:
        hands = {trs[0]: 'L', trs[1]: 'R'}
    elif len(trs) == 2 and len(hands) == 1:
        named, other = (trs if trs[0] in hands else reversed(trs))
        if not explicit_by_tr.get(other):
            hands[other] = 'R' if hands[named] == 'L' else 'L'
    out_notes = []
    for n in ns:
        tr = n.get('track', 0)
        vel = max(1, min(127, int(round(n['velocity'] * 127))))
        item = {
            'pitch': n['pitch'], 'channel': n.get('channel', 0),
            'start': n['on'], 'end': n['off'],
            # Policy: physical key release uses trimmed 'end' -> 'release' so the key/finger re-articulates
            # before a restrike, while musical 'soundEnd' preserves the untrimmed 'sourceOff'.
            'soundStart': n.get('soundStart', n['on']), 'soundEnd': n.get('soundEnd', n.get('sourceOff', n['off'])),
            'velocity': vel,
        }
        if 'sourceOff' in n:
            item['sourceOff'] = n['sourceOff']
        if n.get('lockedHand') in ('L', 'R'):
            item['lockedHand'] = n['lockedHand']
            item['handLockSource'] = n.get('handLockSource', 'explicit')
        elif tr in hands and (len(trs) == 2 or unlocked_by_tr.get(tr, 0) == 0):
            item['lockedHand'] = hands[tr]
            item['handLockSource'] = 'inferred' if infer_both else 'explicit'
        out_notes.append(item)
    can_share = infer_both if allow_auto_share is None else bool(allow_auto_share)
    # Check impossible single-hand chords (>5 notes or >14 semitone span); auto-share ONLY when hands were inferred
    for n in sorted(out_notes, key=lambda x: (x['start'], x['pitch'])):
        for s, pick in (('R', min), ('L', max)):
            sim = [m for m in out_notes if m.get('lockedHand') == s and m['start'] < n['end'] - 0.05 and m['end'] > n['start'] + 0.05]
            if len(sim) > 5 or (sim and max(m['pitch'] for m in sim) - min(m['pitch'] for m in sim) > 14):
                cand = pick(sim, key=lambda m: m['pitch'])
                alt = 'L' if s == 'R' else 'R'
                span = max(m['pitch'] for m in sim) - min(m['pitch'] for m in sim)
                if not (can_share and cand.get('handLockSource') == 'inferred'):
                    _record_advisory(advisories, {
                        'code': 'LOCKED_HAND_WIDE_CHORD',
                        't': round(float(cand['start']), 3),
                        'hand': s,
                        'suggestedHand': alt,
                        'pitch': int(cand['pitch']),
                        'span': int(span),
                        'count': len(sim),
                        'message': f"Explicitly locked {s} chord at {cand['start']:.3f}s exceeds one-hand span ({span} st, {len(sim)} notes); consider moving pitch {cand['pitch']} to {alt}.",
                    })
                    continue
                oth = [m['pitch'] for m in out_notes if m.get('lockedHand') == alt and m['start'] < cand['end'] - 0.05 and m['end'] > cand['start'] + 0.05] + [cand['pitch']]
                if len(oth) <= 5 and max(oth) - min(oth) <= 14:
                    cand['lockedHand'] = alt
    return out_notes


def _separate_octave_restrikes(groups, notes, starts, ends, side, advisories):
    """Separate repeated octave keys grouped as a single onset by CHORD_S."""
    prior = float('-inf')
    for k, group in enumerate(groups):
        if k:
            prior = max(prior, *(ends[h] for h in groups[k-1]))
        if len(group) != 4:
            continue
        order = sorted(group, key=lambda i: (notes[i]['pitch'], starts[i]))
        a, b, c, d = [notes[i]['pitch'] for i in order]
        t = min(starts[i] for i in group)
        if a == b and c == d and d - a == 12:
            # Two short strikes on each key. Make room for release and
            # re-attack instead of asking four fingers to share two keys.
            if any(starts[j] < starts[i] for i, j in (order[:2], order[2:])):
                continue
            onset = [t - .020, t + .040, t - .020, t + .040]
        elif b == c and b - a == d - c == 12:
            # Two octaves sharing the middle key. Roll across the keyboard
            # with both middle attacks kept in their original order.
            onset = [t - .060, t - .010, t + .040, t + .090]
        else:
            continue
        if min(onset) < max(0., prior + .035):
            continue
        if k + 1 < len(groups) and min(starts[i] for i in groups[k+1]) < max(onset) + .080:
            continue
        if any(notes[i]['end'] < s + .030 for i, s in zip(order, onset)):
            continue
        if any(i not in group and n['pitch'] in (a, b, c, d)
               and starts[i] < max(onset) + .060 and ends[i] > min(onset) - .030
               for i, n in enumerate(notes)):
            continue
        for i, s in zip(order, onset):
            starts[i] = notes[i]['start'] = s
            ends[i] = max(ends[i], s + .030)
            if s < t:
                ends[i] = s + .030
        _record_advisory(advisories, dict(code='OCTAVE_RESTRIKE', hand=side,
            t=round(t, 4), message=f'{side} separated octave restrikes, audio unchanged.'))


def _separate_duplicate_pitches(groups, notes, starts, ends, side, advisories):
    """Push any remaining same-pitch ghost/stacked duplicates inside CHORD_S into a brief re-attack.

    Keeps audio (soundStart/soundEnd) untouched so two fingers are never forced onto the same key at once.
    """
    prior = float('-inf')
    for k, group in enumerate(groups):
        if k:
            prior = max(prior, *(ends[h] for h in groups[k - 1]))
        by_p = {}
        for i in sorted(group, key=lambda idx: (starts[idx], notes[idx].get('velocity', 0))):
            by_p.setdefault(notes[i]['pitch'], []).append(i)
        dups = [idxs for idxs in by_p.values() if len(idxs) >= 2]
        if not dups:
            continue
        t = min(starts[i] for i in group)
        nxt = min(starts[i] for i in groups[k + 1]) if k + 1 < len(groups) else float('inf')
        t_first = max(0.0, prior + 0.025, t - 0.015) if t - 0.015 >= prior + 0.025 else t
        t_second = t_first + 0.055
        if nxt < t_second + 0.045:
            continue
        moved = False
        for idxs in dups:
            first, later = idxs[0], idxs[1:]
            if any(notes[j]['end'] < t_second + 0.030 for j in later):
                continue
            starts[first] = notes[first]['start'] = t_first
            ends[first] = min(ends[first], t_first + 0.030)
            notes[first]['end'] = max(notes[first]['end'], ends[first])
            for tier_k, j in enumerate(later, 1):
                tj = t_first + 0.055 * tier_k
                if tj + 0.030 > notes[j]['end'] or tj + 0.040 > nxt:
                    break
                starts[j] = notes[j]['start'] = tj
                ends[j] = max(ends[j], tj + 0.030)
                moved = True
        if moved:
            _record_advisory(advisories, dict(
                code='DUPLICATE_PITCH_RESTRIKE', hand=side, t=round(t, 4),
                message=f'{side} separated same-key stacked hits, audio unchanged.',
            ))


def _spread_linked_octaves(groups, notes, starts, ends, side, advisories):
    """Roll the outer keys of two fast octave dyads sharing a repeated key.

    Keep both centre strikes, audio, and hand locks. Only borrow time from
    empty space on both sides. A chain with no space keeps its original timing.
    """
    prior_end = float('-inf')
    for k, (a, b) in enumerate(zip(groups, groups[1:])):
        if k:
            prior_end = max(prior_end, *(ends[h] for h in groups[k-1]))
        if len(a) != 2 or len(b) != 2:
            continue
        shared = {notes[i]['pitch'] for i in a} & {notes[i]['pitch'] for i in b}
        if len(shared) != 1:
            continue
        centre = shared.pop()
        outer = [i for i in a + b if notes[i]['pitch'] != centre]
        if len(outer) != 2:
            continue
        i, j = outer
        if {notes[i]['pitch'], notes[j]['pitch']} != {centre - 12, centre + 12}:
            continue
        t, u = starts[i], starts[j]
        if not CHORD_S < u - t < .105:
            continue
        shift = min(.060, (.175 - (u - t)) / 2)
        if t < shift or min(ends[j], notes[j]['end']) < u + shift + .030:
            continue
        if prior_end > t - shift - .045:
            continue
        if k + 2 < len(groups) and min(starts[h] for h in groups[k+2]) < u + shift + .080:
            continue
        # A key can also belong to the other hand. Never borrow its time.
        if any(h not in a + b and (
                (n['pitch'] == notes[i]['pitch'] and starts[h] < t and ends[h] > t - shift - .030)
                or (n['pitch'] == notes[j]['pitch'] and u < starts[h] < u + shift + .060))
               for h, n in enumerate(notes)):
            continue
        starts[i] = notes[i]['start'] = t - shift
        starts[j] = notes[j]['start'] = u + shift
        ends[i] = min(ends[i], starts[i] + .035)
        _record_advisory(advisories, dict(code='LINKED_OCTAVE_ROLL', hand=side,
            t=round(t, 4), shiftMs=round(shift * 1000, 2),
            message=f'{side} linked octaves: spread outer key contacts by ±{shift*1000:.1f} ms, audio unchanged.'))


def finger_notes(notes, *, rolled_groups=None, advisories=None, baked_sustain=False):
    """Our fingering -> export-style notes with hand and finger.

    Pre-fingering trims only hard physical impossibilities (>5 notes, >12 st span,
    same-key overlaps). Speculative sustain trimming only runs when `baked_sustain`
    is confirmed on a zero-CC64 MIDI in V2; all pedal-aware early release lives in
    `own_gen.early_release`.
    """
    orig_start = [float(n.get('soundStart', n['start'])) for n in notes]
    orig_end = [float(n.get('soundEnd', n['end'])) for n in notes]
    phys_off = [max(n['end'], n['start'] + 0.03) for n in notes]
    # 1. Clean overlapping same-pitch notes (common in DAW-exported MIDIs) BEFORE fingering so one key isn't double-assigned
    by_p = {}
    for i, n in enumerate(notes):
        by_p.setdefault(n['pitch'], []).append(i)
    for idxs in by_p.values():
        idxs.sort(key=lambda i: notes[i]['start'])
        for i, j in zip(idxs, idxs[1:]):
            if phys_off[i] > notes[j]['start'] - REPEAT_GAP_S:
                phys_off[i] = max(notes[i]['start'] + 0.03, min(phys_off[i], notes[j]['start'] - REPEAT_GAP_S))
    # 2. Preliminary hand assignment (works for BOTH 2-track lockedHand and 1-track unlocked MIDIs)
    if all(n.get('lockedHand') in ('L', 'R') for n in notes):
        pre_hand = [n['lockedHand'] for n in notes]
    else:
        tmp_fn = [
            dict({'id': f'n{i:05d}', 'pitch': n['pitch'], 'on': n['start'], 'off': phys_off[i],
                  'velocity': min(1.0, max(0.02, n['velocity'] / 127)), 'channel': n.get('channel', 0)},
                 **({'lockedHand': n['lockedHand']} if n.get('lockedHand') in ('L', 'R') else {}))
            for i, n in enumerate(notes)
        ]
        side_map = fingering.split_hands(tmp_fn)
        pre_hand = [side_map[f'n{i:05d}'] for i in range(len(notes))]
    # 2a. Before rolling, check if an unlocked / auto-inferred wide chord or rapid broken leap shares cleanly with the opposite hand
    shared_hand = {}
    sorted_all = sorted(range(len(notes)), key=lambda i: (notes[i]['start'], notes[i]['pitch']))
    starts_all = [notes[i]['start'] for i in sorted_all]
    latest_off = list(accumulate((phys_off[i] for i in sorted_all), max)) if sorted_all else []
    start_map = [n['start'] for n in notes]

    def _share_candidate(cand_idx, orig_h, alt_h):
        pre_hand[cand_idx] = alt_h
        shared_hand[cand_idx] = alt_h
        if notes[cand_idx].get('handLockSource') == 'inferred':
            notes[cand_idx]['lockedHand'] = alt_h

    for s in ('L', 'R'):
        alt = 'L' if s == 'R' else 'R'
        pick = min if s == 'R' else max
        idx_h = sorted([i for i in range(len(notes)) if pre_hand[i] == s], key=lambda i: (notes[i]['start'], notes[i]['pitch']))
        for grp in _group_by_chord(idx_h, start_map):
            ps = [notes[i]['pitch'] for i in grp]
            span = max(ps) - min(ps)
            if len(grp) >= 2 and (span > ROLL_SPAN or len(grp) > 5):
                cand = pick(grp, key=lambda i: notes[i]['pitch'])
                if _is_explicit_hand_lock(notes[cand]):
                    if span > 14 or len(grp) > 5:
                        _record_advisory(advisories, {
                            'code': 'LOCKED_HAND_WIDE_CHORD',
                            't': round(float(notes[cand]['start']), 3),
                            'hand': s,
                            'suggestedHand': alt,
                            'pitch': int(notes[cand]['pitch']),
                            'span': int(span),
                            'count': len(grp),
                            'message': f"Explicitly locked {s} chord at {notes[cand]['start']:.3f}s exceeds one-hand span ({span} st, {len(grp)} notes); consider moving pitch {notes[cand]['pitch']} to {alt}.",
                        })
                elif cand not in shared_hand and _try_share_rim_note(
                    notes, orig_start, phys_off, pre_hand, cand, s, alt, sorted_all, starts_all, latest_off
                ):
                    _share_candidate(cand, s, alt)
        # Rapid unreachable broken leaps in hand s (e.g. Schubert 33 -> 51 in 47-48 ms)
        idx_h = sorted([i for i in range(len(notes)) if pre_hand[i] == s], key=lambda i: (notes[i]['start'], notes[i]['pitch']))
        cgroups = _group_by_chord(idx_h, start_map)
        for gp, gn in zip(cgroups, cgroups[1:]):
            gp_cur = [i for i in gp if pre_hand[i] == s]
            gn_cur = [i for i in gn if pre_hand[i] == s]
            if not gp_cur or not gn_cur:
                continue
            t_gp = min(notes[i]['start'] for i in gp_cur)
            t_gn = min(notes[i]['start'] for i in gn_cur)
            if not (CHORD_S < t_gn - t_gp <= 0.115):
                continue
            comb = gp_cur + gn_cur
            ps_comb = [notes[i]['pitch'] for i in comb]
            span_comb = max(ps_comb) - min(ps_comb)
            if span_comb > ROLL_SPAN and (max(phys_off[i] for i in gp_cur) > t_gn - 0.080 or t_gn - t_gp <= 0.085):
                cand = pick(comb, key=lambda i: notes[i]['pitch'])
                if cand not in shared_hand and not _is_explicit_hand_lock(notes[cand]) and _try_share_rim_note(
                    notes, orig_start, phys_off, pre_hand, cand, s, alt, sorted_all, starts_all, latest_off
                ):
                    _share_candidate(cand, s, alt)
    # 2b. Block chords too wide for one hand (span > ROLL_SPAN) are rolled from the bottom up, as a pianist does; step 3
    # then lets the low notes go before the top ones strike, never overlapping or overtaking the next note onset.
    rolled = 0
    for s in ('L', 'R'):
        idx_h = sorted([i for i in range(len(notes)) if pre_hand[i] == s], key=lambda i: (notes[i]['start'], notes[i]['pitch']))
        start_map = [n['start'] for n in notes]
        cgroups = _group_by_chord(idx_h, start_map)
        if motion_profile.LOOKAHEAD or motion_profile.PLAY_V2:
            if motion_profile.LOOKAHEAD:
                _spread_linked_octaves(cgroups, notes, start_map, phys_off, s, advisories)
            # Separate same-key stacked hits (e.g. 12-18 ms ghost octave doubles) so two fingers
            # are never forced onto the same key simultaneously (audio soundStart/soundEnd stays untouched).
            _separate_octave_restrikes(cgroups, notes, start_map, phys_off, s, advisories)
            idx_h.sort(key=lambda i: (start_map[i], notes[i]['pitch']))
            cgroups = _group_by_chord(idx_h, start_map)
        if motion_profile.PLAY_V2:
            _separate_duplicate_pitches(cgroups, notes, start_map, phys_off, s, advisories)
            idx_h.sort(key=lambda i: (start_map[i], notes[i]['pitch']))
            cgroups = _group_by_chord(idx_h, start_map)
        for pos_g, grp in enumerate(cgroups):
            ps = [notes[i]['pitch'] for i in grp]
            span = max(ps) - min(ps)
            if len(grp) >= 2 and span > ROLL_SPAN:
                t0 = min(start_map[i] for i in grp)
                nxt_on = min((start_map[j] for ng in cgroups[pos_g + 1:] for j in ng if start_map[j] > t0 + CHORD_S), default=t0 + 1.0)
                t0, ordered, tiers, step_s = _plan_roll(grp, nxt_on, notes, orig_start, start_map)
                n_steps = max(1, len(tiers) - 1)
                for r, tier in enumerate(tiers):
                    for i in tier:
                        notes[i]['start'] = t0 + r * step_s
                        notes[i]['end'] = max(notes[i]['end'], notes[i]['start'] + 0.03)
                        phys_off[i] = max(phys_off[i], notes[i]['start'] + 0.025)
                if rolled_groups is not None:
                    rolled_groups.append(grp)
                _record_advisory(advisories, {
                    'code': 'ROLLED_CHORD_TIMING',
                    't': round(float(t0), 3),
                    'hand': s,
                    'pitches': [int(notes[i]['pitch']) for i in ordered],
                    'span': int(span),
                    'stepMs': round(step_s * 1000, 1),
                    'totalRollMs': round(step_s * n_steps * 1000, 1),
                    'compressed': bool(step_s < ROLL_STEP_S - 1e-4),
                    'nextOn': round(float(nxt_on), 3) if nxt_on < t0 + 0.99 else None,
                })
                rolled += 1
    if rolled:
        print(f'rolled {rolled} chord(s) wider than {ROLL_SPAN} semitones in one hand', flush=True)
    # 2c. Opt-in physical wrist-speed feasibility check (KEYTYR_WRIST_FEAS=1):
    # if two consecutive groups in one hand require an impossible lateral wrist speed (>1.45 m/s),
    # try sharing a rim note to the opposite hand first; if blocked, physically separate the second
    # group within available headroom while keeping audio soundStart/soundEnd untouched.
    if os.environ.get('KEYTYR_WRIST_FEAS', '0') == '1':
        _wk_off = (0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0)
        _key_x = lambda p: ((p // 12) * 7.0 + _wk_off[p % 12]) * 0.0235
        max_group_mps = 1.45
        start_map = [n['start'] for n in notes]
        for s in ('L', 'R'):
            alt = 'L' if s == 'R' else 'R'
            pick = min if s == 'R' else max
            idx_h = sorted([i for i in range(len(notes)) if pre_hand[i] == s], key=lambda i: (notes[i]['start'], notes[i]['pitch']))
            cgroups = _group_by_chord(idx_h, start_map)
            for pos_g in range(len(cgroups) - 1):
                gp = [i for i in cgroups[pos_g] if pre_hand[i] == s]
                gn = [i for i in cgroups[pos_g + 1] if pre_hand[i] == s]
                if not gp or not gn:
                    continue
                t_gp = min(notes[i]['start'] for i in gp)
                t_gn = min(notes[i]['start'] for i in gn)
                dt_g = t_gn - t_gp
                if not (CHORD_S < dt_g <= 0.14):
                    continue
                dx_m = abs(sum(_key_x(notes[i]['pitch']) for i in gn) / len(gn) - sum(_key_x(notes[i]['pitch']) for i in gp) / len(gp))
                req_v = dx_m / max(dt_g, 1e-3)
                if req_v <= max_group_mps:
                    continue
                # First try reassigning an unlocked rim note from the pair to the opposite hand.
                cand = pick(gp + gn, key=lambda i: notes[i]['pitch'])
                if (cand not in shared_hand and not _is_explicit_hand_lock(notes[cand])
                        and _try_share_rim_note(notes, orig_start, phys_off, pre_hand, cand, s, alt, sorted_all, starts_all, latest_off)):
                    _share_candidate(cand, s, alt)
                    continue
                nxt_after = min((notes[j]['start'] for ng in cgroups[pos_g + 2:] for j in ng if pre_hand[j] == s and notes[j]['start'] > t_gn + CHORD_S), default=t_gn + 1.0)
                max_avail = (nxt_after - t_gp) - 0.055
                need_dt = min(dx_m / max_group_mps, t_gn - t_gp + 0.090, max_avail)
                if need_dt > dt_g + 0.005:
                    shift = need_dt - dt_g
                    for i in gp:
                        if phys_off[i] > t_gp + need_dt - 0.015:
                            phys_off[i] = max(notes[i]['start'] + 0.028, t_gp + need_dt - 0.015)
                    for i in gn:
                        notes[i]['start'] += shift
                        notes[i]['end'] = max(notes[i]['end'], notes[i]['start'] + 0.030)
                        phys_off[i] = max(phys_off[i], notes[i]['start'] + 0.030)
                        start_map[i] = notes[i]['start']
                    _record_advisory(advisories, {
                        'code': 'PHYSICAL_LEAP_ROLL',
                        't': round(float(t_gp), 3),
                        'hand': s,
                        'dxMm': round(dx_m * 1000.0, 1),
                        'origGapMs': round(dt_g * 1000.0, 1),
                        'reqSpeedMps': round(req_v, 2),
                        'shiftMs': round(shift * 1000.0, 1),
                        'message': f'Physically delayed {s} group by {shift*1000:.1f} ms (audio soundStart/soundEnd unchanged) for {dx_m*1000:.0f} mm leap.',
                    })
    # 3. Rolled / broken chords held by sustain pedal (>5 notes or >12 st span):
    # release earlier notes just before an unreachable simultaneous note strikes (audio keeps full n['end'] + pedal).
    start_map = [n['start'] for n in notes]
    for s in ('L', 'R'):
        idx_h = sorted([i for i in range(len(notes)) if pre_hand[i] == s], key=lambda i: (notes[i]['start'], notes[i]['pitch']))
        # 3a. Separate consecutive overlapping multi-note chords/octaves whose union exceeds one hand's span,
        # or where a lingering hold on the thumb side forces a wide new chord onto non-thumb fingers (2-5).
        cgroups = _group_by_chord(idx_h, start_map)
        for gi, gp in enumerate(cgroups):
            if len(gp) < 2 and not motion_profile.PLAY_V2:
                continue
            p_gp = [notes[i]['pitch'] for i in gp]
            span_gp = max(p_gp) - min(p_gp)
            max_off = max(phys_off[i] for i in gp)
            for gj in range(gi + 1, len(cgroups)):
                gn = cgroups[gj]
                nxt_on = min(notes[i]['start'] for i in gn)
                if nxt_on >= max_off - 0.005:
                    break
                if len(gn) < 2:
                    continue
                still = [i for i in gp if phys_off[i] > nxt_on + 0.005]
                if not still:
                    continue
                p_gn = [notes[i]['pitch'] for i in gn]
                span_gn = max(p_gn) - min(p_gn)
                sep_adj = False
                if len(gp) >= 2 and gj == gi + 1:
                    comb = p_gp + p_gn
                    sep_adj = len(comb) > 5 or (max(comb) - min(comb) > 12) or (span_gp >= 9 and span_gn >= 9 and set(p_gp) != set(p_gn))
                thumb_blocked = any(notes[i]['pitch'] < min(p_gn) for i in still) if s == 'R' else any(notes[i]['pitch'] > max(p_gn) for i in still)
                sep_thumb = thumb_blocked and (span_gn >= 10 or (span_gn >= 8 and set(p_gp).isdisjoint(p_gn)))
                if sep_adj or sep_thumb:
                    for i in (gp if sep_adj else still):
                        if phys_off[i] > nxt_on - 0.025:
                            phys_off[i] = max(notes[i]['start'] + 0.045, min(phys_off[i], nxt_on - 0.025))
        _trim_local_holds(idx_h, start_map, phys_off, notes)
        if motion_profile.PLAY_V2 and _baked_sustain_active(baked_sustain):
            _trim_baked_sustain_holds(idx_h, start_map, phys_off, notes, s)
    fn = []
    for i, n in enumerate(notes):
        item = {'id': f'n{i:05d}', 'pitch': n['pitch'], 'on': n['start'], 'off': phys_off[i],
                'velocity': min(1.0, max(0.02, n['velocity'] / 127)), 'channel': n.get('channel', 0)}
        if i in shared_hand:
            item['lockedHand'] = shared_hand[i]
        elif n.get('lockedHand') in ('L', 'R'):
            item['lockedHand'] = n['lockedHand']
        fn.append(item)
    plan = fingering.plan_fingering(fn)
    clash_re = re.compile(r'^(n\d+):\s+finger\s+(\d+)\s+reused while holding')

    def _same_frame_conflicts(cur_fn, cur_plan):
        out_cf = []
        for h_s in ('L', 'R'):
            items_h = []
            for idx_n, f_item in enumerate(cur_fn):
                a_item = cur_plan['assignments'].get(f_item['id'], {})
                if a_item.get('hand') == h_s and a_item.get('finger'):
                    items_h.append((idx_n, f_item, int(a_item['finger'])))
            items_h.sort(key=lambda it: (it[1]['on'], it[1]['pitch']))
            for pos_a, (ia, fa, fga) in enumerate(items_h):
                fr_a = int(round(fa['on'] * 60.0))
                for ib, fb, fgb in items_h[pos_a + 1:]:
                    fr_b = int(round(fb['on'] * 60.0))
                    dt_ab = fb['on'] - fa['on']
                    if dt_ab >= 0.020 and fr_b != fr_a:
                        break
                    if fga == fgb and fa['pitch'] != fb['pitch']:
                        out_cf.append((h_s, fga, ia, ib))
        return out_cf

    def _regroup_cluster(h_s, ia, ib, cur_fn, cur_plan):
        m_dir = -1 if h_s == 'L' else 1
        t_lo = notes[ia]['start'] - 0.045
        t_hi = notes[ib]['start'] + 0.045
        cluster = [
            idx_n for idx_n, f_item in enumerate(cur_fn)
            if cur_plan['assignments'].get(f_item['id'], {}).get('hand') == h_s
            and t_lo <= notes[idx_n]['start'] <= t_hi
        ]
        cluster.sort(key=lambda idx_n: (m_dir * notes[idx_n]['pitch'], notes[idx_n]['start']))
        if not (2 <= len(cluster) <= 5):
            return False
        cluster_set = set(cluster)
        # Fingers already held from before t_lo whose physical release overlaps t_lo
        busy_f = {
            int(cur_plan['assignments'][cur_fn[k]['id']]['finger'])
            for k in range(len(cur_fn))
            if k not in cluster_set
            and cur_plan['assignments'].get(cur_fn[k]['id'], {}).get('hand') == h_s
            and cur_plan['assignments'].get(cur_fn[k]['id'], {}).get('finger')
            and notes[k]['start'] < t_lo < phys_off[k] - 0.005
        }
        prev_cands = [
            (notes[k]['start'], m_dir * notes[k]['pitch'], int(cur_plan['assignments'][cur_fn[k]['id']]['finger']))
            for k in range(len(cur_fn))
            if k not in cluster_set
            and cur_plan['assignments'].get(cur_fn[k]['id'], {}).get('hand') == h_s
            and cur_plan['assignments'].get(cur_fn[k]['id'], {}).get('finger')
            and t_lo - 0.50 <= notes[k]['start'] < t_lo
        ]
        prev_st = max(prev_cands, key=lambda x: x[0]) if prev_cands else None
        nxt_cands = [
            (notes[k]['start'], m_dir * notes[k]['pitch'], int(cur_plan['assignments'][cur_fn[k]['id']]['finger']))
            for k in range(len(cur_fn))
            if k not in cluster_set
            and cur_plan['assignments'].get(cur_fn[k]['id'], {}).get('hand') == h_s
            and cur_plan['assignments'].get(cur_fn[k]['id'], {}).get('finger')
            and t_hi < notes[k]['start'] <= t_hi + 0.50
        ]
        nxt_st = min(nxt_cands, key=lambda x: x[0]) if nxt_cands else None
        hps = [m_dir * notes[idx_n]['pitch'] for idx_n in cluster]
        ps = [notes[idx_n]['pitch'] for idx_n in cluster]
        t_mid = float(np.mean([notes[idx_n]['start'] for idx_n in cluster]))
        best_cost, best_f = float('inf'), None
        from itertools import combinations
        for cand in combinations(range(1, 6), len(cluster)):
            if any(notes[idx_n].get('lockedFinger') is not None and cand[pos] != notes[idx_n]['lockedFinger'] for pos, idx_n in enumerate(cluster)):
                continue
            cost = fingering.own(hps, ps, cand) + 300.0 * sum(1 for fg in cand if fg in busy_f)
            if prev_st is not None:
                cost += fingering.trans((prev_st[0], [prev_st[1]], [prev_st[2]]), (t_mid, hps, list(cand)))
            if nxt_st is not None:
                cost += fingering.trans((t_mid, hps, list(cand)), (nxt_st[0], [nxt_st[1]], [nxt_st[2]]))
            if cost < best_cost:
                best_cost, best_f = cost, cand
        if best_f is None:
            return False
        changed_local = False
        for idx_n, fg in zip(cluster, best_f):
            if cur_fn[idx_n].get('lockedFinger') != fg:
                cur_fn[idx_n]['lockedFinger'] = fg
                changed_local = True
        return changed_local

    for _pass in range(5):
        sf_clashes = _same_frame_conflicts(fn, plan)
        if not plan['warnings'] and not sf_clashes:
            break
        changed = False
        for h_s, _fg, ia, ib in sf_clashes:
            if _regroup_cluster(h_s, ia, ib, fn, plan):
                changed = True
        for w in plan['warnings']:
            m_w = clash_re.match(w)
            if not m_w:
                continue
            nid, f_num = m_w.group(1), int(m_w.group(2))
            j = int(nid[1:])
            h_j = plan['assignments'].get(nid, {}).get('hand')
            if h_j not in ('L', 'R'):
                continue
            t_j = notes[j]['start']
            for i in range(len(notes)):
                if i == j or notes[i]['start'] >= t_j:
                    continue
                ai = plan['assignments'].get(f'n{i:05d}')
                if ai and ai.get('hand') == h_j and ai.get('finger') == f_num and phys_off[i] > t_j - 0.008:
                    dt_ij = t_j - notes[i]['start']
                    if dt_ij >= 0.025:
                        if dt_ij >= 0.14:
                            gap_trim, min_hold = 0.065, 0.045
                        elif dt_ij >= 0.065:
                            gap_trim, min_hold = 0.025, 0.035
                        else:
                            gap_trim, min_hold = 0.005, 0.020
                        new_off = max(notes[i]['start'] + min_hold, min(phys_off[i], t_j - gap_trim))
                        if new_off < phys_off[i] - 1e-4:
                            phys_off[i] = new_off
                            fn[i]['off'] = new_off
                            changed = True
        if not changed:
            break
        plan = fingering.plan_fingering(fn)

    for h_s, fga, ia, ib in _same_frame_conflicts(fn, plan):
        dt_ms = round((notes[ib]['start'] - notes[ia]['start']) * 1000.0, 2)
        fr_b = int(round(notes[ib]['start'] * 60.0))
        _record_advisory(advisories, {
            'code': 'SAME_FINGER_FRAME_CONFLICT',
            't': round(float(notes[ib]['start']), 4),
            'frame': fr_b,
            'hand': h_s,
            'finger': int(fga),
            'pitches': [int(notes[ia]['pitch']), int(notes[ib]['pitch'])],
            'dtMs': dt_ms,
            'message': f"{h_s}{fga} booked for pitches {notes[ia]['pitch']} and {notes[ib]['pitch']} {dt_ms:.2f} ms apart (frame {fr_b}).",
        })
        w_msg = f"n{ib:05d}: finger {fga} same-frame conflict (pitches {notes[ia]['pitch']}/{notes[ib]['pitch']} at t={notes[ib]['start']:.3f}s)"
        if w_msg not in plan['warnings']:
            plan['warnings'].append(w_msg)

    out = [dict(n, press=n['start'], release=min(n['end'], phys_off[i]),
                soundStart=orig_start[i], soundEnd=orig_end[i],
                hand=plan['assignments'][f['id']]['hand'], finger=plan['assignments'][f['id']]['finger'])
           for i, (n, f) in enumerate(zip(notes, fn))]
    return out, plan['warnings'], []


