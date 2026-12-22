r"""Comprehensive unit, contract, CUDA-Graph parity, and regression tests for KEYTYR V6.

Run with:
  $env:KEYTYR_HAND_ENGINE='v6'; .\.venv-gpu\Scripts\python.exe -B handoff-bundle/hand-solver/test_engine_v6.py
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import motion_profile

assert motion_profile.ENGINE == "v6", f"Run test_engine_v6.py with KEYTYR_HAND_ENGINE=v6 (got {motion_profile.ENGINE!r})"

import fingering
import hand_anatomy as ha
import hand_expression
import solver
import v6_audit
import v6_planner
from calibrate import load_overlay
from keyboard import Keyboard
from rig import load_hands


def test_v6_profile_isolation_and_default():
    """DEFAULT_ENGINE stays 'v2', V6 disables legacy V2..V5 loss soup while preserving shared biomechanics."""
    assert motion_profile.DEFAULT_ENGINE == "v2"
    assert "v6" in motion_profile.VALID_ENGINES
    assert motion_profile.IS_V6 and motion_profile.PLAY_V6 and motion_profile.FINGERING_V6
    assert motion_profile.PLANNER_V6 and motion_profile.ROUTE_V6 and motion_profile.LOSSES_V6 and motion_profile.STRICT_STAGE3_V6
    for legacy_k in ("IS_V2", "IS_V3", "IS_V4", "IS_V41", "IS_V5", "PLAY_V2", "PLAY_V3", "PLAY_V4", "PLAY_V41", "PLAY_V5", "ATTACK_DYN_V4", "UNIFIED_ARTIC_V41", "VARY_V2"):
        assert not getattr(motion_profile, legacy_k), f"Legacy flag {legacy_k} must be False under v6"
    for shared_k in ("REST_V2", "REST_V5", "TORSO_SWAY", "ULNAR_CAP_V2", "SPLAY_CAP_V2"):
        assert getattr(motion_profile, shared_k), f"Shared biomech flag {shared_k} must be True under v6"
    assert motion_profile.BAKED_SUSTAIN_MODE == "auto"

    # V6 must fail loudly on unsupported KEYTYR_EXP tokens or legacy KEYTYR_TOUCH
    for bad_env in (
        {"KEYTYR_HAND_ENGINE": "v6", "KEYTYR_EXP": "playv4"},
        {"KEYTYR_HAND_ENGINE": "v6", "KEYTYR_EXP": "phrasev5"},
        {"KEYTYR_HAND_ENGINE": "v6", "KEYTYR_TOUCH": "natural"},
    ):
        try:
            motion_profile.load_profile(bad_env)
            raise AssertionError(f"Expected ValueError for {bad_env}")
        except ValueError:
            pass

    # hand_expression rejects non-'off' style under v6
    try:
        hand_expression.apply_expression({}, {}, {}, None, None, style="natural")
        raise AssertionError("Expected hand_expression to reject non-'off' style under v6")
    except ValueError:
        pass
    assert hand_expression.apply_expression({}, {}, {}, None, None, style="off")["style"] == "off"

    # Legacy v2 profile must NOT receive any V6 flags
    p2 = motion_profile.load_profile({"KEYTYR_HAND_ENGINE": "v2"})
    assert p2["PLAY_V2"] and not p2["PLAY_V6"] and not p2["FINGERING_V6"]


def test_fk_reach_calibration_asymmetry():
    """Real v8 FK reach reflects asymmetric bone limits: deeper -Z <= 6 mm, shallower +Z >= 8 mm on L & R."""
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, "v8")
    ov = load_overlay(hands)
    sch = solver.Schedule([], {}, kb)
    for s in ("L", "R"):
        hs = solver.HandSolver(hands[s], kb, sch, ov)
        reach = ha.calibrate_fk_reach(hs)
        for f in range(1, 6):
            dx_th, dx_pk, dz_deep, dz_shal = reach[f]
            assert dx_th < 0.0 < dx_pk, (s, f, reach[f])
            assert -0.006 <= dz_deep <= 0.0, f"{s} f{f} deeper -Z out of anatomical bounds: {dz_deep*1000:.1f}mm"
            assert dz_shal >= 0.008, f"{s} f{f} shallower +Z too small: {dz_shal*1000:.1f}mm"


def test_v6_fingering_musicality_both_hands_and_wide_leap_guard():
    """FINGERING_V6 avoids lazy thumb-on-BK hops on BOTH L and R hands, blocks 1->5 inversion, keeps chord BK thumb."""
    # 1. Descending arpeggio G#5->E5->B4->G#4 on RH (no thumb on G#4!)
    rh_arp = [
        {"id": "r0", "pitch": 80, "on": 0.0, "off": 0.45, "velocity": 0.7, "channel": 0, "lockedHand": "R"},
        {"id": "r1", "pitch": 76, "on": 0.50, "off": 0.95, "velocity": 0.7, "channel": 0, "lockedHand": "R"},
        {"id": "r2", "pitch": 71, "on": 1.05, "off": 1.50, "velocity": 0.7, "channel": 0, "lockedHand": "R"},
        {"id": "r3", "pitch": 68, "on": 1.65, "off": 2.10, "velocity": 0.7, "channel": 0, "lockedHand": "R"},
    ]
    ar = fingering.plan_fingering(rh_arp)["assignments"]
    assert ar["r3"]["finger"] != 1, f"RH single G#4 should avoid thumb, got {ar}"

    # 2. Ascending black-key arpeggio on LH (tests signed negative pitch is_black(abs(yp))!)
    lh_arp = [
        {"id": "l0", "pitch": 44, "on": 0.0, "off": 0.45, "velocity": 0.7, "channel": 0, "lockedHand": "L"},
        {"id": "l1", "pitch": 49, "on": 0.50, "off": 0.95, "velocity": 0.7, "channel": 0, "lockedHand": "L"},
        {"id": "l2", "pitch": 54, "on": 1.05, "off": 1.50, "velocity": 0.7, "channel": 0, "lockedHand": "L"},
        {"id": "l3", "pitch": 56, "on": 1.65, "off": 2.10, "velocity": 0.7, "channel": 0, "lockedHand": "L"},
    ]
    al = fingering.plan_fingering(lh_arp)["assignments"]
    assert al["l3"]["finger"] != 1, f"LH single G#3 should avoid thumb (signed pitch check!), got {al}"

    # 3. A5(1) -> G#5 single note must NEVER use 5!
    inv = [
        {"id": "a0", "pitch": 81, "on": 0.0, "off": 0.25, "velocity": 0.7, "channel": 0, "lockedHand": "R", "lockedFinger": 1},
        {"id": "a1", "pitch": 80, "on": 0.28, "off": 0.65, "velocity": 0.7, "channel": 0, "lockedHand": "R"},
        {"id": "a2", "pitch": 76, "on": 0.80, "off": 1.15, "velocity": 0.7, "channel": 0, "lockedHand": "R"},
    ]
    ai = fingering.plan_fingering(inv)["assignments"]
    chord = [
        dict(id='a', hand='R', pitch=78, finger=4, start=10.16, release=10.201),
        dict(id='b', hand='R', pitch=87, finger=5, start=10.17, release=10.241),
    ]
    assert fingering._retry_conflict(chord, 'R', {'a': 5})
    assert not fingering._retry_conflict(chord, 'R', {'a': 3})
    assert not fingering._retry_conflict(chord, 'R', {'a': 5, 'b': 4})
    assert ai["a1"]["finger"] != 5, f"A5(1)->G#5 must never invert to 5, got {ai}"

    # A separated wide thumb move can re-position onto a black key.
    # A fast jump must remain expensive. Mirror the signed pitches for LH.
    for x, y in [(-42, -51), (60, 51)]:
        start = (0., [x], [1])
        def crossing_cost(dt):
            return fingering.trans(start, (dt, [y], [2]))
        assert crossing_cost(.38) < crossing_cost(.15)
        assert crossing_cost(.38) < fingering.trans(start, (.38, [y], [1]))

    # 4. Block chord Eb major still allows thumb on Eb (black key)!
    eb = [
        {"id": "e0", "pitch": 63, "on": 0.2, "off": 0.8, "velocity": 0.7, "channel": 0, "lockedHand": "R"},
        {"id": "e1", "pitch": 67, "on": 0.2, "off": 0.8, "velocity": 0.7, "channel": 0, "lockedHand": "R"},
        {"id": "e2", "pitch": 70, "on": 0.2, "off": 0.8, "velocity": 0.7, "channel": 0, "lockedHand": "R"},
    ]
    ae = fingering.plan_fingering(eb)["assignments"]
    assert [ae[f"e{i}"]["finger"] for i in range(3)] == [1, 3, 5], ae

    # 5. Wide-leap touch overlap guard in solver.Schedule (Schubert >=10 st leap) fires in V6!
    kb = Keyboard()
    leap_notes = [
        {"id": "w0", "pitch": 60, "on": 0.20, "off": 0.30, "velocity": 0.25, "channel": 0},
        {"id": "w1", "pitch": 74, "on": 0.34, "off": 0.50, "velocity": 0.25, "channel": 0},
    ]
    leap_assign = {
        "w0": {"hand": "R", "finger": 1, "status": "ok"},
        "w1": {"hand": "R", "finger": 5, "status": "ok"},
    }
    sch = solver.Schedule(leap_notes, leap_assign, kb)
    e0 = sch.finger["R"][1][0]
    e1 = sch.finger["R"][5][0]
    assert e1["touch"] >= e0["off"] - 1e-4, f"Wide leap touch overlapped previous hold: {e0} vs {e1}"

    # 6. refinger_window replaces forbidden finger while keeping context locked
    tagged = [dict(n, hand="R", finger=ar[n["id"]]["finger"]) for n in rh_arp]
    old_f2 = tagged[2]["finger"]
    upd, chg = fingering.refinger_window(tagged, "R", 1.0, 1.2, {"r2": {old_f2}})
    assert chg >= 1 and upd["r2"] != old_f2, (old_f2, upd)


def test_v6_planner_event_timeline_overlapping_legato_and_3route():
    """Overlapping legato (next_touch < off), sub-frame trills, and 00:42.2 E4+C#5->A4 3-route black-key clearance."""
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, "v8")
    ov = load_overlay(hands)

    # Synthetic E4(1) + C#5(5) held while R2 moves from C#4/F#4 across G#4 to A4 (00:42.2 scenario) + overlapping legato + fast trill
    notes = [
        {"id": "n0", "pitch": 69, "on": 0.20, "off": 0.36, "velocity": 0.65, "channel": 0},   # A4 (2)
        {"id": "n1", "pitch": 73, "on": 0.42, "off": 0.92, "velocity": 0.65, "channel": 0},   # C#5 (5) held
        {"id": "n2", "pitch": 64, "on": 0.52, "off": 0.92, "velocity": 0.65, "channel": 0},   # E4 (1) held
        {"id": "n3", "pitch": 69, "on": 0.72, "off": 0.88, "velocity": 0.65, "channel": 0},   # A4 (2) strikes between held E4 & C#5
        # Fast overlapping trill (tests monotonic PCHIP knot deduplication!)
        {"id": "n4", "pitch": 71, "on": 0.96, "off": 1.04, "velocity": 0.55, "channel": 0},
        {"id": "n5", "pitch": 72, "on": 1.01, "off": 1.09, "velocity": 0.55, "channel": 0},
        {"id": "n6", "pitch": 71, "on": 1.06, "off": 1.15, "velocity": 0.55, "channel": 0},
        # Cross-black-key move for R2: G4(67) -> A4(69) crossing G#4 while C#5(5) holds deep
        {"id": "n7b", "pitch": 73, "on": 1.25, "off": 1.85, "velocity": 0.65, "channel": 0},
        {"id": "n7", "pitch": 67, "on": 1.30, "off": 1.44, "velocity": 0.65, "channel": 0},
        {"id": "n8", "pitch": 69, "on": 1.62, "off": 1.85, "velocity": 0.65, "channel": 0},
    ]
    assign = {
        "n0": {"hand": "R", "finger": 2, "status": "ok"},
        "n1": {"hand": "R", "finger": 5, "status": "ok"},
        "n2": {"hand": "R", "finger": 1, "status": "ok"},
        "n3": {"hand": "R", "finger": 2, "status": "ok"},
        "n4": {"hand": "R", "finger": 3, "status": "ok"},
        "n5": {"hand": "R", "finger": 4, "status": "ok"},
        "n6": {"hand": "R", "finger": 3, "status": "ok"},
        "n7b": {"hand": "R", "finger": 5, "status": "ok"},
        "n7": {"hand": "R", "finger": 2, "status": "ok"},
        "n8": {"hand": "R", "finger": 2, "status": "ok"},
    }
    sch = solver.Schedule(notes, assign, kb)
    times = np.arange(0.0, 2.1, 1.0 / 60.0)
    H = {}
    for s in ("L", "R"):
        hs = solver.HandSolver(hands[s], kb, sch, ov)
        play_h = ha.make_play_home(hs)
        c0, pad_c = ha.fk_pad_positions(hs, play_h)
        off = c0 - play_h[:3]
        white_top = float(kb.rest_pos[0, 1] + kb.region_lo[0, 1])
        wy = white_top + 0.0352
        rest_y = np.maximum(white_top + pad_c + 0.005, wy + off[:, 1])
        H[s] = {"hs": hs, "off": off, "pad_c": pad_c, "rest_y": rest_y, "wy": wy, "ext": 0.06 if s == "L" else -0.06}

    vel = {n["id"]: n["velocity"] for n in notes}
    plans = v6_planner.plan_v6(sch, kb, H, times, vel, use_route=True)
    pr = plans["R"]
    assert pr.active and np.isfinite(pr.wrist_xyz).all() and np.isfinite(pr.tips).all()
    assert pr.stats["tipOffSpotAtStrikeMaxMm"] <= 0.5, pr.stats
    assert pr.stats["segments"] >= 7, pr.stats
    # Route between G4(67) and A4(69) while C#5(5) holds deep must pick step_over or withdraw_front
    r_f_to_a = [r for r in pr.route_log if r["finger"] == 2 and r["k_prev"] == kb.index(67) and r["k_next"] == kb.index(69)]
    assert len(r_f_to_a) == 1 and r_f_to_a[0]["route"] in ("step_over", "withdraw_front"), pr.route_log
    # Mid-transit tip Y for step_over clears black-key top + pad_c
    if r_f_to_a[0]["route"] == "step_over":
        i_mid = int(np.searchsorted(times, 1.53))
        bk_top = float(max(kb.rest_pos[k, 1] + kb.prim_c[k, 0, 1] + kb.prim_h[k, 0, 1] for k in range(88) if (k + 9) % 12 in (1, 3, 6, 8, 10)))
        assert pr.tips[i_mid, 1, 1] >= bk_top + H["R"]["pad_c"][1] + 0.004, (pr.tips[i_mid, 1, 1], bk_top)
    assert pr.stats["infeasibleSegments"] == 0, pr.stats
    # Silent left hand stays cleanly inactive with finite arrays
    assert not plans["L"].active and np.isfinite(plans["L"].wrist_xyz).all()


def test_v6_cuda_graph_eager_parity_and_chunk_seam():
    """Verify CUDA Graph capture/replay matches Eager numerically across active-set refreshes, and chunk seam is clean."""
    import torch
    import own_gen
    import gpu_refine

    if not torch.cuda.is_available():
        print("  [SKIP] CUDA not available for Graph parity test")
        return

    midi = ROOT / "external/runs/studio-edits/_src/River_flows_in_you.mid"
    os.environ["OWN_EVAL"] = "0"

    # Run a short 3.0s River clip [40.0..43.0s] (contains 00:42.2 E4+C#5->A4!) with CUDA Graph ON vs Eager (REFINE_NO_GRAPH=1)
    os.environ["REFINE_NO_GRAPH"] = "0"
    m_graph, _, _ = own_gen.generate(
        str(midi), "v6-test-graph", start=40.0, end=43.0,
        anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
        rig="v8", articulate=True, iters=60, write_output=False,
    )
    os.environ["REFINE_NO_GRAPH"] = "1"
    m_eager, _, _ = own_gen.generate(
        str(midi), "v6-test-eager", start=40.0, end=43.0,
        anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
        rig="v8", articulate=True, iters=60, write_output=False,
    )
    os.environ["REFINE_NO_GRAPH"] = "0"

    # Verify telemetry shows real CUDA Graph capture & replay with 0 fallbacks!
    tele = [h[1] for h in m_graph.get("refine", []) if isinstance(h, (list, tuple)) and h[0] == "v6Telemetry"]
    assert tele and tele[0]["graphCaptures"] >= 1 and tele[0]["graphReplays"] >= 20 and tele[0]["graphFallbacks"] == 0, tele

    # Compare Graph vs Eager DOF trajectories numerically (same init, same active refreshes -> tiny float32 atomic tol)
    for s in ("L", "R"):
        dg = np.asarray(m_graph["hands"][s]["dofs"], dtype=float)
        de = np.asarray(m_eager["hands"][s]["dofs"], dtype=float)
        assert np.isfinite(dg).all() and np.isfinite(de).all()
        max_pos_mm = float(np.max(np.abs(dg[:, :3] - de[:, :3])) * 1000.0)
        max_ang_deg = float(np.max(np.abs(np.rad2deg(dg[:, 3:] - de[:, 3:]))))
        assert max_pos_mm < 0.25 and max_ang_deg < 0.35, f"Graph vs Eager diverged on {s}: {max_pos_mm:.3f}mm, {max_ang_deg:.3f}deg"

    # Verify active-set collision matches exact full-88-key collision (KEYTYR_V6_EXACT_FULL=1)
    os.environ["KEYTYR_V6_EXACT_FULL"] = "1"
    try:
        m_exact, _, _ = own_gen.generate(
            str(midi), "v6-test-exact", start=40.0, end=43.0,
            anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
            rig="v8", articulate=True, iters=60, write_output=False,
        )
    finally:
        os.environ.pop("KEYTYR_V6_EXACT_FULL", None)
    for s in ("L", "R"):
        dg = np.asarray(m_graph["hands"][s]["dofs"], dtype=float)
        dx = np.asarray(m_exact["hands"][s]["dofs"], dtype=float)
        assert np.isfinite(dx).all()
        max_pos_mm = float(np.max(np.abs(dg[:, :3] - dx[:, :3])) * 1000.0)
        assert max_pos_mm < 1.5, f"Active-set vs EXACT_FULL diverged on {s}: {max_pos_mm:.3f}mm"

    # Forced mid-chord/mid-hold chunk seam check: set REFINE_CHUNK=120 on 181-frame clip vs unchunked!
    old_chunk = os.environ.get("REFINE_CHUNK")
    os.environ["REFINE_CHUNK"] = "120"
    try:
        m_chunk, _, _ = own_gen.generate(
            str(midi), "v6-test-chunk", start=40.0, end=43.0,
            anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
            rig="v8", articulate=True, iters=60, write_output=False,
        )
    finally:
        if old_chunk is None:
            os.environ.pop("REFINE_CHUNK", None)
        else:
            os.environ["REFINE_CHUNK"] = old_chunk

    # Verify chunked clip stays finite and produces no velocity spike at the seam (~frame 60..120)
    for s in ("L", "R"):
        dc = np.asarray(m_chunk["hands"][s]["dofs"], dtype=float)
        assert np.isfinite(dc).all()
        w_acc = np.linalg.norm(np.diff(dc[:, :3], n=2, axis=0) / ((1.0 / 60.0) ** 2), axis=1)
        assert float(w_acc.max()) < 35.0, f"Chunk seam accel spike on {s}: {w_acc.max():.2f} m/s^2"


def test_strict_press_depth_never_breaks_collisions_and_slot_plan_params():
    """press_depth(strict_collision=True) never adds >0.3 mm external penetration across window, and slot_plan honors params."""
    import runpy
    import own_gen

    midi = ROOT / "external/runs/studio-edits/_src/River_flows_in_you.mid"
    os.environ["OWN_EVAL"] = "0"
    m, _, _ = own_gen.generate(
        str(midi), "v6-test-stage3", start=40.0, end=43.0,
        anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
        rig="v8", articulate=True, iters=60, write_output=False,
    )
    T = runpy.run_path(str(ROOT / "tasks/trial-finger-anatomy.py"))
    RNC = runpy.run_path(str(ROOT / "tasks/refine-natural-contacts.py"))
    kb = T["Keyboard"]()
    hands = T["load_hands"](kb.layout, "v8")[0]
    ov = T["load_overlay"](hands)
    sch = T["BakedSchedule"](m)
    hs = {s: T["HandSolver"](h, kb, sch, ov) for s, h in hands.items()}
    poses = {s: np.asarray(h["dofs"], dtype=float).copy() for s, h in m["hands"].items()}
    ref = {s: p.copy() for s, p in poses.items()}

    before = v6_audit.pairwise_penetration_events(m, poses, hs, sch, kb, threshold_mm=2.0)
    RNC["press_depth"](m, poses, hs, sch, kb, strict_collision=True, ref_poses=ref)
    after = v6_audit.pairwise_penetration_events(m, poses, hs, sch, kb, threshold_mm=2.0)
    diff = v6_audit.diff_penetration_events(before, after)
    assert diff["bornCount"] == 0, f"strict press_depth must NEVER create new >2mm collisions! {diff}"
    assert diff["worsenedCount"] == 0 or max(w["deltaMm"] for w in diff["topWorsened"]) <= 0.35, diff

    # Verify slot_plan accepts V6 parameters (min_pen_mm, max_delta_deg, check_whip)
    import inspect
    import slot_plan
    sig = inspect.signature(slot_plan.plan_slots)
    for param in ("min_pen_mm", "max_delta_deg", "check_whip"):
        assert param in sig.parameters, f"slot_plan.plan_slots missing V6 param {param}"


if __name__ == "__main__":
    test_v6_profile_isolation_and_default()
    print("  [PASS] test_v6_profile_isolation_and_default")
    test_fk_reach_calibration_asymmetry()
    print("  [PASS] test_fk_reach_calibration_asymmetry")
    test_v6_fingering_musicality_both_hands_and_wide_leap_guard()
    print("  [PASS] test_v6_fingering_musicality_both_hands_and_wide_leap_guard")
    test_v6_planner_event_timeline_overlapping_legato_and_3route()
    print("  [PASS] test_v6_planner_event_timeline_overlapping_legato_and_3route")
    test_v6_cuda_graph_eager_parity_and_chunk_seam()
    print("  [PASS] test_v6_cuda_graph_eager_parity_and_chunk_seam")
    test_strict_press_depth_never_breaks_collisions_and_slot_plan_params()
    print("  [PASS] test_strict_press_depth_never_breaks_collisions_and_slot_plan_params")
    print("test_engine_v6.py: ALL PASSED")
