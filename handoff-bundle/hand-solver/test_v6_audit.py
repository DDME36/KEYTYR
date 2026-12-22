"""Unit tests for v6_audit.py pairwise contact rights and born/resolved event diffing."""
from __future__ import annotations

import sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from keyboard import Keyboard
from rig import load_hands
from calibrate import load_overlay
import solver
import v6_audit


def test_pairwise_contact_rights_catches_idle_hit_on_active_key():
    """An idle finger plunging into a key pressed by ANOTHER finger MUST still be detected."""
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, "v8")
    ov = load_overlay(hands)
    notes = [
        {"id": "n1", "pitch": 60, "on": 0.20, "off": 0.60, "velocity": 0.7, "channel": 0},
    ]
    assign = {"n1": {"hand": "R", "finger": 1, "status": "ok"}}
    sch = solver.Schedule(notes, assign, kb)
    hs = {s: solver.HandSolver(hands[s], kb, sch, ov) for s in ("L", "R")}
    times = np.arange(0.0, 0.80, 1.0 / 60.0)
    sch.times = times

    # Synthetic contact list matching motion.json format: R1 presses Key60 (index 39)
    k_c4 = kb.index(60)
    contacts = [
        {
            "noteId": "n1",
            "hand": "R",
            "finger": 1,
            "keyId": f"Key{60}",
            "phases": {
                "approach": [0.08, 0.16],
                "press": [0.16, 0.20],
                "hold": [0.20, 0.60],
                "release": [0.60, 0.64],
            },
        }
    ]
    rights = v6_audit.build_pairwise_rights(contacts, times, tight=True)
    i_hold = int(np.searchsorted(times, 0.35))
    # Only (0, k_c4) — thumb R1 — is allowed on C4; index R2 (part=1) is NOT allowed!
    assert (0, k_c4) in rights["R"][i_hold]
    assert (1, k_c4) not in rights["R"][i_hold]

    # Position R hand so R2 (index) physically plunges directly into C4 while R1 holds C4
    pose = hs["R"].home.copy()
    fk0 = hs["R"].h.fk(pose)
    # Place index fingertip center directly inside C4 body (4 mm below pressed surface)
    R_k, o_k = kb.frame(k_c4, sch.key_angle(k_c4, float(times[i_hold])))
    c4_center = o_k + R_k @ np.array([0.0, kb.region_lo[k_c4, 1] - 0.005, 0.5 * (kb.region_lo[k_c4, 2] + kb.region_hi[k_c4, 2])])
    f2_tip0 = fk0["p"][1, 2] + hs["R"].tips[1].mean(0) @ fk0["R"][1, 2].T
    pose[:3] += c4_center - f2_tip0

    ext_m, _, _, evs = v6_audit.pairwise_penetration_frame(
        pose, hs["R"], kb, sch, float(times[i_hold]), rights["R"][i_hold], threshold_mm=1.0
    )
    assert (1, k_c4) in evs and evs[(1, k_c4)] > 2.0, f"Expected R2 collision on R1's active key C4, got {evs}"
    assert (0, k_c4) not in evs, f"R1 should retain contact right on its own key C4, got {evs}"


def test_diff_penetration_events_tracks_born_and_resolved_at_zero_net_delta():
    """Even if net count is identical (1 -> 1), diff must report 1 born and 1 resolved."""
    before = {
        "events": {"10|R|f1|k40": 2.4},
        "summary": {"all": {"framesOver2Mm": 1}},
    }
    after = {
        "events": {"10|R|f2|k42": 2.6},
        "summary": {"all": {"framesOver2Mm": 1}},
    }
    d = v6_audit.diff_penetration_events(before, after)
    assert d["netEventDelta"] == 0
    assert d["bornCount"] == 1 and d["topBorn"][0]["key"] == "10|R|f2|k42"
    assert d["resolvedCount"] == 1 and d["topResolved"][0]["key"] == "10|R|f1|k40"


if __name__ == "__main__":
    test_pairwise_contact_rights_catches_idle_hit_on_active_key()
    test_diff_penetration_events_tracks_born_and_resolved_at_zero_net_delta()
    print("test_v6_audit.py: ALL PASSED")
