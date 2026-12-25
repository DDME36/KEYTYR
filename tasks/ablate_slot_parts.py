"""Run 4-part ablation of KEYTYR_SLOT_COORD (front, preyaw, vert, vellock) across all 9 scoreboard clips.

Scores each single part with realism_scoreboard (proxy + contact + jerk, mesh=False for speed)
and computes slot-press metrics against baseline v2 (score-before-p11-v2.json) and combined
(score-p11-slotcoord3.json). Never commits or changes defaults.
"""
from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOLVER_DIR = ROOT / "handoff-bundle" / "hand-solver"
OUT_HT = SOLVER_DIR / "runs-generator" / "out-hthesia"
OUT_DIR = ROOT / "external" / "runs" / "slot-diag"
PY = str(ROOT / ".venv-gpu" / "Scripts" / "python.exe")
SB = str(ROOT / "tasks" / "realism_scoreboard.py")
BASE_SCORE = ROOT / "external" / "runs" / "phase1-diag" / "score-before-p11-v2.json"
COMB_SCORE = OUT_DIR / "score-p11-slotcoord3.json"

PARTS = [
    ("front", "KEYTYR_SLOT_FRONT", "p11-sf"),
    ("preyaw", "KEYTYR_SLOT_PREYAW", "p11-sp"),
    ("vert", "KEYTYR_SLOT_VERT", "p11-sv"),
    ("vellock", "KEYTYR_SLOT_VELLOCK", "p11-sl"),
]


def slot_summary_for_prefix(prefix: str, clip_ids: list[str], T, kb, hands, ov, dsm) -> dict:
    per_clip = {}
    tot_slot = tot_dga = tot_un = tot_pen = 0
    for cid in clip_ids:
        mp = OUT_HT / f"{prefix}-{cid}.motion.json"
        m = json.loads(mp.read_text(encoding="utf-8"))
        sch = T["BakedSchedule"](m)
        hs = {s: T["HandSolver"](h, kb, sch, ov) for s, h in hands.items()}
        poses = {s: np.asarray(h["dofs"], dtype=float) for s, h in m["hands"].items()}
        n_slot = n_dga = n_un = n_pen = 0
        vxs, clrs, abds = [], [], []
        for s in ("L", "R"):
            evs = [o for ef in sch.finger[s].values() for o in ef]
            for f in range(1, 6):
                for e in sch.finger[s][f]:
                    k = int(e["key"])
                    if not kb.white[k]:
                        continue
                    adj = dsm._adj_black_keys(kb, k)
                    blk = any(
                        dsm.is_black_pitch(o["key"] + 21) and o["on"] <= e["off"] + 0.20 and o["off"] >= e["on"] - 0.20
                        for o in evs
                    )
                    mf = dsm._measure_press_on_pose(poses[s], hs[s], sch, kb, e, f, float(m["t0"]), float(m["step"]), adj)
                    if not mf or mf["inSlotFrames"] < 2:
                        continue
                    n_slot += 1
                    vxs.append(mf["wXSpeedMaxMmS"])
                    clrs.append(mf["minClearMm"])
                    abds.append(mf["abdDeltaDeg"])
                    if dsm.slot_kind(k + 21) == "DGA":
                        n_dga += 1
                        if not blk:
                            n_un += 1
                    if mf["minClearMm"] < 0.0:
                        n_pen += 1
        tot_slot += n_slot
        tot_dga += n_dga
        tot_un += n_un
        tot_pen += n_pen
        per_clip[cid] = {
            "slot": n_slot, "dga": n_dga, "noBlk": n_un, "pen": n_pen,
            "medVx": round(float(np.median(vxs)), 1) if vxs else 0.0,
            "minClr": round(float(np.min(clrs)), 2) if clrs else 0.0,
            "medAbd": round(float(np.median(abds)), 1) if abds else 0.0,
        }
    return {"totals": {"slot": tot_slot, "dga": tot_dga, "noBlk": tot_un, "pen": tot_pen}, "clips": per_clip}


def score_totals(score_path: Path) -> dict:
    d = json.loads(score_path.read_text(encoding="utf-8"))
    mt = mg = px2 = px3 = spk = idl = wr_spk = 0
    w_sum = 0.0
    per_clip = {}
    for cid, c in d["clips"].items():
        cm = c["contact"]["missedByTiming"]
        cg = c["contact"]["missedByGapOver3mm"]
        p2 = c["contact"]["proxyPenetration"]["framesOver2Mm"]
        p3 = c["contact"]["proxyPenetration"]["framesOver3Mm"]
        wl = c["hands"]["L"]["wristJerkMs3"]["rms"]
        wr = c["hands"]["R"]["wristJerkMs3"]["rms"]
        js = c["hands"]["L"]["jointJerkSpikesTotalProv"] + c["hands"]["R"]["jointJerkSpikesTotalProv"]
        ji = c["hands"]["L"]["jointJerkIdleSpikesTotalProv"] + c["hands"]["R"]["jointJerkIdleSpikesTotalProv"]
        ws = c["hands"]["L"]["wristJerkSpikesProv"] + c["hands"]["R"]["wristJerkSpikesProv"]
        mt += cm; mg += cg; px2 += p2; px3 += p3; spk += js; idl += ji; wr_spk += ws; w_sum += wl + wr
        per_clip[cid] = {
            "missT": cm, "missG": cg, "never": sorted(c["contact"]["neverReachedNoteIds"]),
            "px2": p2, "px3": p3, "wRMS_L": wl, "wRMS_R": wr, "spk": js, "idle": ji, "wrSpk": ws,
            "gapMax": c["contact"]["strikeGapMm"]["max"],
            "slipP95": c["contact"]["holdSlipMm"]["p95"],
            "meshCol": c["mesh"]["collisionMaxMm"] if c.get("mesh") else None,
        }
    return {
        "totals": {
            "missT": mt, "missG": mg, "px2": px2, "px3": px3,
            "sumWRMS": round(w_sum, 1), "wrSpk": wr_spk, "spk500k": spk, "idle100k": idl,
        },
        "clips": per_clip,
    }


def main():
    sys.path.insert(0, str(ROOT / "tasks"))
    sys.path.insert(0, str(SOLVER_DIR))
    import diag_slot_motion as dsm
    from calibrate import load_overlay
    from keyboard import Keyboard
    from rig import load_hands

    T = runpy.run_path(str(ROOT / "tasks" / "trial-finger-anatomy.py"))
    kb = Keyboard()
    hands, _, _, _ = load_hands(kb.layout, version="v8")
    ov = load_overlay(hands)

    base_sc = score_totals(BASE_SCORE)
    clip_ids = list(base_sc["clips"].keys())
    comb_sc = score_totals(COMB_SCORE)

    results = {
        "baseline_v2": {"score": base_sc, "slot": slot_summary_for_prefix("p0-v2-r1", clip_ids, T, kb, hands, ov, dsm)},
        "combined_all4": {"score": comb_sc, "slot": slot_summary_for_prefix("p11-slotc3", clip_ids, T, kb, hands, ov, dsm)},
    }

    for name, env_k, prefix in PARTS:
        print(f"\n=== ABLATION PART: {name} ({env_k}=1) ===", flush=True)
        env = dict(os.environ)
        for k in ("KEYTYR_EXP", "KEYTYR_SLOT_COORD", "KEYTYR_SLOT_FRONT", "KEYTYR_SLOT_PREYAW", "KEYTYR_SLOT_VERT", "KEYTYR_SLOT_VELLOCK"):
            env.pop(k, None)
        env["KEYTYR_HAND_ENGINE"] = "v2"
        env["KEYTYR_CALM_FREE_SAFE"] = "0"
        env["KEYTYR_WRIST_FEAS"] = "0"
        env["KEYTYR_FOREARM_BISECT"] = "0"
        env["KEYTYR_WRIST_SOFT_LIMIT"] = "0"
        env[env_k] = "1"
        out_json = OUT_DIR / f"score-abl-{name}.json"
        if not out_json.exists():
            subprocess.run([PY, "-B", SB, "bake", "--tag", f"abl_{name}", "--engine", "v2", "--slug-prefix", prefix], env=env, check=True)
            subprocess.run([PY, "-B", SB, "score", "--tag", f"abl_{name}", "--slug-prefix", prefix, "--out", str(out_json)], env=env, check=True)
        sc = score_totals(out_json)
        sl = slot_summary_for_prefix(prefix, clip_ids, T, kb, hands, ov, dsm)
        results[name] = {"score": sc, "slot": sl}
        print(f"  TOTALS {name:10s}: {sc['totals']} | slot={sl['totals']}", flush=True)

    summary_path = OUT_DIR / "ablation_4parts_summary.json"
    summary_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nSAVED {summary_path}")

    print("\n=== SUMMARY TABLE (vs baseline v2) ===")
    bt = results["baseline_v2"]["score"]["totals"]
    bs = results["baseline_v2"]["slot"]["totals"]
    print(f"{'config':14s} {'missT':>7s} {'missG':>6s} {'px>2':>7s} {'px>3':>7s} {'sumWRMS':>9s} {'wrSpk':>6s} {'spk500k':>8s} {'idle':>6s} | {'slot':>6s} {'DGA':>5s} {'noBlk':>6s} {'penP':>6s}")
    for key in ("baseline_v2", "front", "preyaw", "vert", "vellock", "combined_all4"):
        t = results[key]["score"]["totals"]
        s = results[key]["slot"]["totals"]
        print(f"{key:14s} {t['missT']:3d}({t['missT']-bt['missT']:+d}) {t['missG']:3d} {t['px2']:4d}({t['px2']-bt['px2']:+3d}) {t['px3']:4d}({t['px3']-bt['px3']:+3d}) {t['sumWRMS']:7.1f} {t['wrSpk']:4d} {t['spk500k']:4d}({t['spk500k']-bt['spk500k']:+3d}) {t['idle100k']:4d} | {s['slot']:4d} {s['dga']:4d} {s['noBlk']:4d} {s['pen']:4d}")

    print("\n=== NEW MISSED NOTES BY PART ===")
    for name in ("front", "preyaw", "vert", "vellock", "combined_all4"):
        diffs = []
        for cid in clip_ids:
            bn = set(results["baseline_v2"]["score"]["clips"][cid]["never"])
            nn = set(results[name]["score"]["clips"][cid]["never"])
            if bn != nn:
                diffs.append(f"{cid}(-{sorted(bn-nn)} +{sorted(nn-bn)})")
        print(f"  {name:14s}: " + ("; ".join(diffs) if diffs else "NONE"))


if __name__ == "__main__":
    main()
