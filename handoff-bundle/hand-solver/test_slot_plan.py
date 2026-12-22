"""Slot planning invariants and optional regressions using local Glide takes."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

import slot_plan
from prepare_baked import BakedSchedule, HandSolver, Keyboard, load_hands, load_overlay


def test_slot_selection():
    times = np.arange(180) / 60
    lane = [
        {"key": pitch - 21, "touch": t, "end": t + 0.1, "id": str(pitch)}
        for pitch, t in [
            (21, 0.1),
            (60, 0.6),
            (62, 0.78),
            (63, 0.95),
            (67, 1.6),
            (69, 2.4),
        ]
    ]
    sch = SimpleNamespace(times=times, finger={"L": {2: lane, 3: [], 4: [], 5: []}})
    with (
        patch.object(slot_plan, "_distal_clouds", return_value={("L", 1): None}),
        patch.object(slot_plan, "_window", return_value=True) as window,
    ):
        assert slot_plan.plan_slots({"L": None}, {"L": None}, sch, None) == [
            "62",
            "67",
            "69",
        ]
        lo, hi = window.call_args_list[0].args[-2:]
        assert times[lo] >= lane[1]["end"] and times[hi - 1] <= lane[3]["touch"]
        assert window.call_args_list[1].args[-2] == times.searchsorted(1.6 - 0.16)


def check_take(path):
    m = json.loads(path.read_bytes())
    sch = BakedSchedule(m)
    kb = Keyboard()
    hands = load_hands(kb.layout, "v8")[0]
    overlay = load_overlay(hands)
    hs = {s: HandSolver(h, kb, sch, overlay) for s, h in hands.items()}
    original = {s: np.array(h["dofs"]) for s, h in m["hands"].items()}
    poses = {s: x.copy() for s, x in original.items()}
    changes = slot_plan.plan_slots(poses, hs, sch, kb)
    for s, x in poses.items():
        assert np.isfinite(x).all()
        assert np.array_equal(x[:, :9], original[s][:, :9])
        assert np.array_equal(x[:, 13:16], original[s][:, 13:16])
        assert abs(np.rad2deg(x - original[s])).max() <= 5.001
    if "liszt" in path.name:
        assert not changes
    if "titanic" in path.name:
        c = next(c for c in m["contacts"] if c["noteId"] == "h00009")
        assert c["noteId"] in changes
        before = sch.times < c["phases"]["press"][0]
        assert (
            abs(
                np.rad2deg(poses["R"][before, 22:25] - original["R"][before, 22:25])
            ).max()
            > 0.05
        )
    print(path.name, len(changes), "planned")


if __name__ == "__main__":
    test_slot_selection()
    for path in (Path(__file__).parent / "runs-generator/out-hthesia").glob(
        "studio-*-glide.motion.json"
    ):
        if path.stem.split("-")[-2] in ("titanic", "fujii", "schubert", "liszt"):
            check_take(path)
