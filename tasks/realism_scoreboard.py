r"""KEYTYR Phase 0 Realism Scoreboard (strictly read-only; zero motion edits; zero outside datasets).

Covers all fixed clips in `tasks/scoreboard_clips.json` (7 synthetic + River excerpt + titanic_hard).
Never reads `style_targets.json` or any outside human dataset; the `reference` column stays empty.

Usage:
  # Score one or more saved .motion.json takes (with 120 Hz Natural 7 skinned-mesh audit):
  .\.venv-gpu\Scripts\python.exe -B tasks\realism_scoreboard.py score --tag v2_run1 --slug-prefix p0-v2-r1 --mesh

  # Run pipeline for a tagged engine/exp across all manifest clips (no solver edits):
  .\.venv-gpu\Scripts\python.exe -B tasks\realism_scoreboard.py bake --tag v2_run1 --engine v2 --slug-prefix p0-v2-r1

  # Compare two scored JSONs (e.g., run-to-run noise floor or v2 vs v5.1):
  .\.venv-gpu\Scripts\python.exe -B tasks\realism_scoreboard.py diff --a <score_a.json> --b <score_b.json> --out <diff.json>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import runpy
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOLVER_DIR = ROOT / "handoff-bundle" / "hand-solver"
OUT_DIR = SOLVER_DIR / "runs-generator" / "out-hthesia"
MANIFEST_PATH = ROOT / "tasks" / "scoreboard_clips.json"
DEFAULT_SCORE_DIR = ROOT / "external" / "runs" / "phase0-scoreboard"
PIPE_SCRIPT = ROOT / "tasks" / "run-own-pipeline.py"

sys.path.insert(0, str(SOLVER_DIR))

# Provisional spike thresholds (reported alongside full percentile distributions!)
# Recalibrated from v2_run1 9-clip empirical distribution (60 Hz, dt = 1/60 s, dt^-3 = 216,000):
#   old 50,000 deg/s^3 (0.23 deg d3) flagged 15.71% of all joint-frames;
#   new 500,000 deg/s^3 (2.31 deg d3) flags ~1.10% (just above P98.9 overall; strike P99=623k, travel P99=649k, idle P99=40k).
PROVISIONAL_THRESHOLDS = {
    "wristAccMs2": 8.0,
    "wristJerkMs3": 300.0,
    "abdRateDegS": 180.0,
    "jointJerkDegS3": 500000.0,
    "jointJerkIdleDegS3": 100000.0,
    "strikeGapMissMm": 3.0,
    "wrongKeyPenMm": 2.0,
    "timingErrTolMs": 25.0,
}


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for ch in iter(lambda: f.read(65536), b""):
            h.update(ch)
    return h.hexdigest()


def _dist(arr: np.ndarray, *, digits: int = 2) -> dict:
    a = np.asarray(arr, dtype=float)
    a = a[np.isfinite(a)]
    if a.size == 0:
        return {"count": 0, "mean": None, "rms": None, "p5": None, "p50": None, "p90": None, "p95": None, "p99": None, "max": None}
    return {
        "count": int(a.size),
        "mean": round(float(a.mean()), digits),
        "rms": round(float(np.sqrt(np.mean(a * a))), digits),
        "p5": round(float(np.percentile(a, 5)), digits),
        "p50": round(float(np.percentile(a, 50)), digits),
        "p90": round(float(np.percentile(a, 90)), digits),
        "p95": round(float(np.percentile(a, 95)), digits),
        "p99": round(float(np.percentile(a, 99)), digits),
        "max": round(float(a.max()), digits),
    }


def _count_spikes(mask: np.ndarray) -> int:
    m = np.asarray(mask, dtype=bool)
    if m.size == 0:
        return 0
    return int(np.sum(m[1:] & ~m[:-1]) + (1 if m[0] else 0))


def _offdiag_mean_corr(mat: np.ndarray) -> tuple[list[list[float | None]], float | None]:
    """4x4 Pearson correlation matrix across fingers 2..5 (handles constant columns safely)."""
    if mat.shape[0] < 6:
        return [[None] * 4 for _ in range(4)], None
    stds = mat.std(axis=0)
    corr: list[list[float | None]] = []
    offs = []
    for i in range(4):
        row: list[float | None] = []
        for j in range(4):
            if i == j:
                row.append(1.0)
            elif stds[i] < 1e-6 or stds[j] < 1e-6:
                row.append(None)
            else:
                c = float(np.corrcoef(mat[:, i], mat[:, j])[0, 1])
                c = round(c, 4) if np.isfinite(c) else None
                row.append(c)
                if j > i and c is not None:
                    offs.append(c)
        corr.append(row)
    return corr, (round(float(np.mean(offs)), 4) if offs else None)


def _eval_contact_and_timing(m: dict, poses: dict, hs: dict, sch, kb) -> dict:
    """Missed notes, wrong-key contact count, timing error (ms), strike gap, hold slip."""
    import metrics as mmod
    import v6_audit

    hands_h = {s: hs[s].h for s in hs}
    m_view = dict(m, _dofs=poses)
    timing_res = mmod.note_on_timing(m_view, sch, kb, hands_h, hs)
    per_note = timing_res["perNote"]  # Already in milliseconds!
    never_reached = list(timing_res.get("neverReached", []))
    t_errs_ms = []
    missed_timing = 0
    for s in ("L", "R"):
        for f in range(1, 6):
            for e in sch.finger[s][f]:
                val = per_note.get(e["id"])
                if val is None or not np.isfinite(val):
                    missed_timing += 1
                else:
                    t_errs_ms.append(float(val))

    # Strike gap & hold slip from report or recomputed directly
    rpath = None
    if "_reportPath" in m:
        rpath = Path(m["_reportPath"])
    an = {}
    if rpath and rpath.exists():
        an = json.loads(rpath.read_text(encoding="utf-8")).get("anatomy", {})
    gap_vals = list((an.get("strikeGapByNoteMm") or {}).values())
    slip_vals = list((an.get("holdPeakByNoteMm") or {}).values())
    missed_gap = int(sum(1 for g in gap_vals if g > PROVISIONAL_THRESHOLDS["strikeGapMissMm"]))

    # Pairwise proxy penetration + wrong-key contacts (non-own key penetrated > 2.0 mm during press/hold)
    pw = v6_audit.pairwise_penetration_events(m, poses, hs, sch, kb, threshold_mm=PROVISIONAL_THRESHOLDS["wrongKeyPenMm"])
    wrong_key_hits = set()
    for ek in pw["events"]:
        parts = ek.split("|")
        if len(parts) == 4:
            wrong_key_hits.add((parts[1], parts[2], parts[3]))  # distinct (side, finger, wrong_key)
    pw_all = pw["summary"]["all"]

    return {
        "noteCount": len(m.get("notes", [])),
        "contactCount": len(m.get("contacts", [])),
        "missedByTiming": missed_timing,
        "neverReachedNoteIds": never_reached[:20],
        "missedByGapOver3mm": missed_gap,
        "wrongKeyEventsOver2mm": int(pw["summary"]["eventCount"]),
        "wrongKeyDistinctPairs": len(wrong_key_hits),
        "timingErrMs": _dist(np.abs(np.asarray(t_errs_ms, dtype=float)) if t_errs_ms else np.zeros(0), digits=2),
        "timingSignedMs": _dist(np.asarray(t_errs_ms, dtype=float) if t_errs_ms else np.zeros(0), digits=2),
        "strikeGapMm": _dist(np.asarray(gap_vals, dtype=float), digits=3),
        "holdSlipMm": _dist(np.asarray(slip_vals, dtype=float), digits=3),
        "proxyPenetration": pw_all,
        "handHandMaxMm": pw["summary"]["handHand"]["maxMm"],
        "fingerFingerMaxMm": pw["summary"]["fingerFinger"]["maxMm"],
    }


def _eval_mesh_full(m: dict, poses: dict, hs: dict, sch, kb) -> dict:
    """120 Hz Natural 7 skinned-mesh penetration audit across the entire clip."""
    import metrics as mmod

    asset = SOLVER_DIR.parent / "hand-workshop" / "blender-v8" / "hands-natural7.glb"
    hands_h = {s: hs[s].h for s in hs}
    for s in hands_h:
        hands_h[s].manifest = json.loads(asset.with_suffix(".rig.json").read_bytes())
    depth = {}
    with patch.object(mmod, "rig_paths", lambda v: (asset, None)):
        skins = {s: mmod.Skin(hands_h[s]) for s in hands_h}
        rep = mmod.mesh_check(
            dict(t0=float(m["t0"]), step=float(m["step"]), frameCount=int(m["frameCount"]), _dofs=poses),
            dict(schedule=sch, kb=kb, hands=hands_h),
            skins,
            1.0 / 120.0,
            depth,
        )
    by_side = {
        s: {
            "ownKeyMaxMm": round(float(max((d[0] for (sd, _), d in depth.items() if sd == s), default=0.0)), 3),
            "extKeyMaxMm": round(float(max((d[1] for (sd, _), d in depth.items() if sd == s), default=0.0)), 3),
            "handHandMaxMm": round(float(max((d[2] for (sd, _), d in depth.items() if sd == s), default=0.0)), 3),
        }
        for s in ("L", "R")
    }
    return {
        "asset": asset.name,
        "samples": rep.get("samples"),
        "vertices": rep.get("vertices"),
        "collisionMaxMm": round(float((rep.get("collision") or {}).get("depthMm", 0.0)), 3),
        "collisionInfo": rep.get("collision"),
        "contactCompressionMaxMm": round(float((rep.get("contactCompression") or {}).get("depthMm", 0.0)), 3),
        "contactCompressionInfo": rep.get("contactCompression"),
        "caseMaxMm": round(float((rep.get("case") or {}).get("depthMm", 0.0)), 3),
        "bySide": by_side,
    }


def _eval_kinematics_and_idle(m: dict, poses: dict, hs: dict, sch, kb) -> dict:
    """Wrist/joint jerk distributions, spike counts, joint-angle distributions, enslaving, idle-finger motion."""
    import torch
    from gpu_refine import TorchHand

    dt = float(m["step"])
    nf = int(m["frameCount"])
    times = float(m["t0"]) + np.arange(nf, dtype=float) * dt
    dur_min = max((nf - 1) * dt / 60.0, 1e-6)
    dof_names = list(m["metadata"]["dofNames"])

    # Build busy mask (approach..release) per hand/finger
    busy = {s: np.zeros((nf, 5), dtype=bool) for s in ("L", "R")}
    for c in m.get("contacts", []):
        p = c["phases"]
        a, b = times.searchsorted([p["approach"][0], p["release"][1]])
        busy[c["hand"]][a:b, c["finger"] - 1] = True

    blk = ~kb.white
    top_mm = (kb.rest_pos[:, 1] + kb.half[:, 1]) * 1000.0
    black_top_mm = float(np.median(top_mm[blk]))
    bz0 = float(np.median((kb.rest_pos[blk, 2] - kb.half[blk, 2]) * 1000.0))
    bz1 = float(np.median((kb.rest_pos[blk, 2] + kb.half[blk, 2]) * 1000.0))

    hands_out = {}
    for s in ("L", "R"):
        D = poses[s]
        if D.shape[0] < 5:
            continue
        w = D[:, :3]
        vw = np.diff(w, axis=0) / dt
        aw = np.diff(vw, axis=0) / dt
        jw = np.diff(aw, axis=0) / dt
        a_mag = np.linalg.norm(aw, axis=1)
        j_mag = np.linalg.norm(jw, axis=1)
        w_travel_m = float(np.linalg.norm(np.diff(w, axis=0), axis=1).sum())
        w_y_mm = w[:, 1] * 1000.0

        # Phase classification per frame (for wrist jerk phase split: strike > travel > idle)
        # strike = press/hold; travel = approach/release (outside strike); idle = no active contact phase.
        ph_code = np.zeros(nf, dtype=np.int8)  # 0=idle, 1=travel, 2=strike
        for c in m.get("contacts", []):
            if c["hand"] != s:
                continue
            p = c["phases"]
            a_ap, b_rl = times.searchsorted([p["approach"][0], p["release"][1]])
            a_pr, b_hd = times.searchsorted([p["press"][0], p["hold"][1]])
            ph_code[a_ap:b_rl] = np.maximum(ph_code[a_ap:b_rl], 1)
            ph_code[a_pr:b_hd] = np.maximum(ph_code[a_pr:b_hd], 2)
        # Each 3rd-difference jerk sample k spans frames [k, k+1, k+2, k+3]; take max priority across its stencil.
        j_phase = np.maximum.reduce([ph_code[:-3], ph_code[1:-2], ph_code[2:-1], ph_code[3:]])
        wrist_jerk_by_phase = {
            pname: _dist(j_mag[j_phase == pcode], digits=1)
            for pname, pcode in (("strike", 2), ("travel", 1), ("idle", 0))
        }
        phase_frames = {
            "strike": int((ph_code == 2).sum()),
            "travel": int((ph_code == 1).sum()),
            "idle": int((ph_code == 0).sum()),
        }

        # Per-joint angular kinematics (deg, deg/s, deg/s^3) + wrap/discontinuity audit
        deg = np.rad2deg(D[:, 3:])  # cols 3..28 -> 26 angular DOFs
        ang_names = dof_names[3:]
        per_joint_jerk = {}
        per_joint_angle = {}
        total_joint_spikes = 0
        total_joint_idle_spikes = 0
        wrap_jumps_120 = 0
        large_jumps_30 = []
        idle_j_mask = j_phase == 0
        for idx_a, jname in enumerate(ang_names):
            col = deg[:, idx_a]
            step_j = np.abs(np.diff(col))
            wrap_jumps_120 += int(np.sum(step_j > 120.0))
            if float(step_j.max()) > 30.0:
                wf = int(np.argmax(step_j))
                large_jumps_30.append({"joint": jname, "frame": wf, "maxStepDeg": round(float(step_j[wf]), 2)})
            v_j = np.diff(col) / dt
            a_j = np.diff(v_j) / dt
            j_j = np.abs(np.diff(a_j) / dt)
            j_dist = _dist(j_j, digits=0)
            spk = _count_spikes(j_j > PROVISIONAL_THRESHOLDS["jointJerkDegS3"])
            ispk = _count_spikes(j_j[idle_j_mask] > PROVISIONAL_THRESHOLDS["jointJerkIdleDegS3"]) if idle_j_mask.any() else 0
            total_joint_spikes += spk
            total_joint_idle_spikes += ispk
            per_joint_jerk[jname] = {**j_dist, "samplingRateHz": round(1.0 / dt, 2), "provisionalSpikes": spk, "provisionalIdleSpikes": ispk}
            per_joint_angle[jname] = {
                "p5": round(float(np.percentile(col, 5)), 2),
                "p50": round(float(np.percentile(col, 50)), 2),
                "p95": round(float(np.percentile(col, 95)), 2),
                "min": round(float(col.min()), 2),
                "max": round(float(col.max()), 2),
            }

        # Aggregate finger groups (f2..5 MCP, PIP, DIP, abd)
        abd_cols = [9, 10, 11, 12]
        mcp_cols = [16, 19, 22, 25]
        pip_cols = [17, 20, 23, 26]
        dip_cols = [18, 21, 24, 27]
        abd_deg = np.rad2deg(D[:, abd_cols])
        mcp_deg = np.rad2deg(D[:, mcp_cols])
        pip_deg = np.rad2deg(D[:, pip_cols])
        dip_deg = np.rad2deg(D[:, dip_cols])

        abd_rate = np.abs(np.diff(abd_deg, axis=0)) / dt
        abd_spikes = _count_spikes(np.any(abd_rate > PROVISIONAL_THRESHOLDS["abdRateDegS"], axis=1))
        mcp_over45_pct = round(float(np.any(mcp_deg > 45.0, axis=1).mean() * 100.0), 2)
        hyperext = {
            "mcpLt0Frames": int(np.any(mcp_deg < -0.5, axis=1).sum()),
            "pipLt0Frames": int(np.any(pip_deg < -0.5, axis=1).sum()),
            "dipLt0Frames": int(np.any(dip_deg < -0.5, axis=1).sum()),
        }
        pip_nz = pip_deg > 2.0
        dip_pip_ratio = (dip_deg[pip_nz] / pip_deg[pip_nz]) if pip_nz.any() else np.zeros(0)

        # Enslaving: between-finger correlation (f2..5) across all / active / free frames
        active_any = busy[s][:, 1:5].any(axis=1)
        free_all = ~active_any
        enslaving = {}
        for grp_name, mat in (("mcp", mcp_deg), ("pip", pip_deg), ("dip", dip_deg)):
            c_all, m_all = _offdiag_mean_corr(mat)
            c_act, m_act = _offdiag_mean_corr(mat[active_any])
            c_free, m_free = _offdiag_mean_corr(mat[free_all])
            enslaving[grp_name] = {
                "allMeanOffDiag": m_all, "allMatrix": c_all,
                "activeMeanOffDiag": m_act, "freeMeanOffDiag": m_free,
            }

        # Idle-finger world motion & groove share (via CPU TorchHand FK)
        th = TorchHand(hs[s], torch.device("cpu"))
        with torch.no_grad():
            _, tips_t, _ = th.geometry(torch.as_tensor(D, dtype=torch.float32))
        tp = tips_t.numpy() * 1000.0
        valid = np.abs(tp).sum(-1) > 0
        pad = np.nanmean(np.where(valid[..., None], tp, np.nan), axis=2)  # (nf, 5, 3) mm
        low_y = np.nanmin(np.where(valid, tp[..., 1], np.nan), axis=2)    # (nf, 5) mm

        idle_speeds = []
        idle_bends = []
        groove_hit = 0
        groove_tot = 0
        for fi in range(5):
            idf = ~busy[s][:, fi]
            if idf.sum() > 2:
                sp_f = np.linalg.norm(np.diff(pad[:, fi], axis=0) / dt, axis=1)
                pair_idle = idf[1:] & idf[:-1]
                if pair_idle.any():
                    idle_speeds.append(sp_f[pair_idle])
            if fi >= 1 and idf.any():
                idle_bends.append(mcp_deg[idf, fi - 1] + pip_deg[idf, fi - 1])
                in_bz = (pad[idf, fi, 2] >= bz0) & (pad[idf, fi, 2] <= bz1)
                groove_tot += int(in_bz.sum())
                groove_hit += int((in_bz & (low_y[idf, fi] < black_top_mm)).sum())

        idle_spd_all = np.concatenate(idle_speeds) if idle_speeds else np.zeros(0)
        idle_bend_all = np.concatenate(idle_bends) if idle_bends else np.zeros(0)

        hands_out[s] = {
            "wristTravelM": round(w_travel_m, 3),
            "wristTravelMPerMin": round(w_travel_m / dur_min, 2),
            "wristHeightMm": {
                "p5": round(float(np.percentile(w_y_mm, 5)), 2),
                "p50": round(float(np.percentile(w_y_mm, 50)), 2),
                "p95": round(float(np.percentile(w_y_mm, 95)), 2),
                "iqr": round(float(np.percentile(w_y_mm, 75) - np.percentile(w_y_mm, 25)), 2),
                "range": round(float(w_y_mm.max() - w_y_mm.min()), 2),
            },
            "samplingRateHz": round(1.0 / dt, 2),
            "dtSec": round(dt, 8),
            "phaseFrames": phase_frames,
            "wristAccMs2": _dist(a_mag, digits=2),
            "wristJerkMs3": {**_dist(j_mag, digits=1), "samplingRateHz": round(1.0 / dt, 2)},
            "wristJerkByPhaseMs3": wrist_jerk_by_phase,
            "angleWrapCheck": {"jumpsOver120Deg": wrap_jumps_120, "jumpsOver30Deg": large_jumps_30},
            "wristAccSpikesProv": _count_spikes(a_mag > PROVISIONAL_THRESHOLDS["wristAccMs2"]),
            "wristJerkSpikesProv": _count_spikes(j_mag > PROVISIONAL_THRESHOLDS["wristJerkMs3"]),
            "abdRateDegS": _dist(abd_rate.max(axis=1), digits=1),
            "abdSpikesProv": abd_spikes,
            "jointJerkSpikesTotalProv": total_joint_spikes,
            "jointJerkIdleSpikesTotalProv": total_joint_idle_spikes,
            "mcpOver45Frames": int(np.any(mcp_deg > 45.0, axis=1).sum()),
            "mcpOver45Pct": mcp_over45_pct,
            "hyperextension": hyperext,
            "dipPipRatio": _dist(dip_pip_ratio, digits=3),
            "enslaving": enslaving,
            "idleFingerSpeedMmS": _dist(idle_spd_all, digits=1),
            "idleFingerBendDeg": _dist(idle_bend_all, digits=1),
            "idleGrooveSharePct": round(100.0 * groove_hit / groove_tot, 2) if groove_tot else 0.0,
            "perJointJerkDegS3": per_joint_jerk,
            "perJointAngleDeg": per_joint_angle,
        }
    return hands_out


def cmd_bake(args) -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    env = os.environ.copy()
    env["KEYTYR_HAND_ENGINE"] = args.engine
    env["KEYTYR_EXP"] = args.exp
    env["OWN_EVAL"] = "0"
    print(f"=== BAKE tag={args.tag} engine={args.engine} exp={args.exp!r} ({len(manifest['clips'])} clips) ===", flush=True)
    timings = {}
    for c in manifest["clips"]:
        midi = ROOT / c["path"]
        assert sha256_file(midi) == c["sha256"], f"MIDI sha256 mismatch for {c['id']}"
        slug = f"{args.slug_prefix}-{c['id']}"
        cmd = [str(ROOT / ".venv-gpu/Scripts/python.exe"), "-B", str(PIPE_SCRIPT), str(midi), slug,
               "--start", str(c["start"]), "--end", str(c["end"]), "--rig", manifest["rig"], "--engine", args.engine]
        t0 = time.perf_counter()
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
        wall = round(time.perf_counter() - t0, 2)
        if proc.returncode != 0:
            print(proc.stdout[-2000:])
            print(proc.stderr[-2000:])
            raise RuntimeError(f"Bake failed: {slug} rc={proc.returncode}")
        timings[c["id"]] = wall
        print(f"  [OK] {slug:38s} wall={wall:5.2f}s", flush=True)
    out_t = DEFAULT_SCORE_DIR / f"bake-timings-{args.tag}.json"
    out_t.parent.mkdir(parents=True, exist_ok=True)
    out_t.write_text(json.dumps({"tag": args.tag, "engine": args.engine, "exp": args.exp, "timingsS": timings}, indent=2), encoding="utf-8")


def cmd_score(args) -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    T = runpy.run_path(str(ROOT / "tasks/trial-finger-anatomy.py"))
    kb = T["Keyboard"]()
    hands = T["load_hands"](kb.layout, manifest["rig"])[0]
    ov = T["load_overlay"](hands)
    BakedSchedule = T["BakedSchedule"]

    out_dir = Path(args.out).parent if args.out else DEFAULT_SCORE_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = Path(args.out) if args.out else (DEFAULT_SCORE_DIR / f"score-{args.tag}.json")

    timings_path = DEFAULT_SCORE_DIR / f"bake-timings-{args.tag}.json"
    bake_timings = json.loads(timings_path.read_text(encoding="utf-8")).get("timingsS", {}) if timings_path.exists() else {}

    result = {
        "schemaVersion": 2,
        "tag": args.tag,
        "slugPrefix": args.slug_prefix,
        "meshAuditEnabled": bool(args.mesh),
        "reference": None,  # Explicitly empty per owner Q3 (no outside datasets read)
        "provisionalThresholds": PROVISIONAL_THRESHOLDS,
        "metricDefinitions": {
            "jerkSamplingRate": "60.0 Hz (dt = 1/60 s); 3rd-order forward finite difference np.diff(x, n=3) / dt**3.",
            "wristJerkByPhaseMs3": "Hand frame phase: strike = any finger in press..hold; travel = any finger in approach..release (not strike); idle = remaining frames. Each jerk stencil [k..k+3] uses highest priority strike > travel > idle.",
            "missByTiming": "Count of scheduled finger notes where metrics.note_on_timing() returned None/non-finite: lowest fingertip point never reached <= (depressed key top + 0.3 mm) on the 1/1920 s search grid within [touch, min(off, on + 0.05 s)].",
            "idleGrooveSharePct": "Percentage of idle frames (outside approach..release) for fingers 2..5 where the mean fingertip pad Z lies within the black-key Z band [bz0, bz1] AND the lowest fingertip pad Y sits below black_top_mm.",
        },
        "manifestSha256": sha256_file(MANIFEST_PATH),
        "clips": {},
    }

    reuse_mesh = {}
    if getattr(args, "reuse_mesh_from", ""):
        prev = json.loads(Path(args.reuse_mesh_from).read_text(encoding="utf-8"))
        for cid_p, crec_p in prev.get("clips", {}).items():
            if crec_p.get("mesh") is not None:
                reuse_mesh[cid_p] = crec_p["mesh"]

    print(f"=== SCORE tag={args.tag} mesh={args.mesh} reuse_mesh={len(reuse_mesh)} ({len(manifest['clips'])} clips) ===", flush=True)
    for c in manifest["clips"]:
        slug = f"{args.slug_prefix}-{c['id']}"
        mpath = OUT_DIR / f"{slug}.motion.json"
        rpath = OUT_DIR / f"{slug}.report.json"
        assert mpath.exists(), f"Missing motion file: {mpath}"
        m = json.loads(mpath.read_text(encoding="utf-8"))
        m["_reportPath"] = str(rpath)
        sch = BakedSchedule(m)
        hs = {s: T["HandSolver"](h, kb, sch, ov) for s, h in hands.items()}
        poses = {s: np.asarray(h["dofs"], dtype=float) for s, h in m["hands"].items()}

        contact = _eval_contact_and_timing(m, poses, hs, sch, kb)
        kin = _eval_kinematics_and_idle(m, poses, hs, sch, kb)
        if c["id"] in reuse_mesh:
            mesh = reuse_mesh[c["id"]]
        else:
            mesh = _eval_mesh_full(m, poses, hs, sch, kb) if args.mesh else None

        clip_rec = {
            "id": c["id"],
            "slug": slug,
            "kind": c["kind"],
            "engine": m.get("metadata", {}).get("handEngine"),
            "frames": int(m["frameCount"]),
            "bakeWallS": bake_timings.get(c["id"]),
            "contact": contact,
            "mesh": mesh,
            "hands": kin,
            "reference": None,
        }
        result["clips"][c["id"]] = clip_rec
        lh, rh = kin.get("L", {}), kin.get("R", {})
        mesh_str = f"meshCol={mesh['collisionMaxMm']:.2f}mm comp={mesh['contactCompressionMaxMm']:.2f}mm" if mesh else "mesh=off"
        print(
            f"  {c['id']:22s} miss={contact['missedByTiming']}/{contact['missedByGapOver3mm']} "
            f"gapP95={contact['strikeGapMm']['p95']:.2f} max={contact['strikeGapMm']['max']:.2f} "
            f"slipP95={contact['holdSlipMm']['p95']:.2f} px>2={contact['proxyPenetration']['framesOver2Mm']} "
            f"{mesh_str} | "
            f"L(jRMS={lh.get('wristJerkMs3',{}).get('rms',0):.0f} mcp>45={lh.get('mcpOver45Pct',0):.1f}%) "
            f"R(jRMS={rh.get('wristJerkMs3',{}).get('rms',0):.0f} mcp>45={rh.get('mcpOver45Pct',0):.1f}%)",
            flush=True,
        )

    out_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Saved {out_path}", flush=True)


def cmd_diff(args) -> None:
    sa = json.loads(Path(args.a).read_text(encoding="utf-8"))
    sb = json.loads(Path(args.b).read_text(encoding="utf-8"))
    diffs = {"a": sa["tag"], "b": sb["tag"], "clips": {}, "summary": {}}
    max_pos_all, max_ang_all = 0.0, 0.0
    metric_deltas = {"gapMaxMm": [], "slipMaxMm": [], "proxyOver2": [], "meshColMm": [], "wristJerkRms": [], "jointJerkSpikes": [], "mcpOver45Pct": []}

    print(f"=== DIFF {sa['tag']} vs {sb['tag']} ===", flush=True)
    for cid in sa["clips"]:
        ca, cb = sa["clips"][cid], sb["clips"][cid]
        ma = json.loads((OUT_DIR / f"{ca['slug']}.motion.json").read_text(encoding="utf-8"))
        mb = json.loads((OUT_DIR / f"{cb['slug']}.motion.json").read_text(encoding="utf-8"))
        raw_diff = {}
        for s in ("L", "R"):
            da = np.asarray(ma["hands"][s]["dofs"], dtype=float)
            db = np.asarray(mb["hands"][s]["dofs"], dtype=float)
            if da.shape == db.shape:
                dp_mm = float(np.max(np.abs(da[:, :3] - db[:, :3])) * 1000.0)
                dang_deg = float(np.max(np.abs(np.rad2deg(da[:, 3:] - db[:, 3:]))))
                rms_p = float(np.sqrt(np.mean((da[:, :3] - db[:, :3]) ** 2)) * 1000.0)
                rms_a = float(np.sqrt(np.mean(np.rad2deg(da[:, 3:] - db[:, 3:]) ** 2)))
                max_pos_all = max(max_pos_all, dp_mm)
                max_ang_all = max(max_ang_all, dang_deg)
                raw_diff[s] = {"maxPosMm": round(dp_mm, 4), "rmsPosMm": round(rms_p, 4), "maxAngDeg": round(dang_deg, 4), "rmsAngDeg": round(rms_a, 4)}
            else:
                raw_diff[s] = {"shapeMismatch": [list(da.shape), list(db.shape)]}

        dg = round(float((cb["contact"]["strikeGapMm"]["max"] or 0) - (ca["contact"]["strikeGapMm"]["max"] or 0)), 3)
        ds = round(float((cb["contact"]["holdSlipMm"]["max"] or 0) - (ca["contact"]["holdSlipMm"]["max"] or 0)), 3)
        dp2 = int(cb["contact"]["proxyPenetration"]["framesOver2Mm"] - ca["contact"]["proxyPenetration"]["framesOver2Mm"])
        dm = round(float(((cb["mesh"] or {}).get("collisionMaxMm") or 0) - ((ca["mesh"] or {}).get("collisionMaxMm") or 0)), 3) if (ca["mesh"] and cb["mesh"]) else None
        wj_a = max(ca["hands"][s]["wristJerkMs3"]["rms"] or 0 for s in ca["hands"])
        wj_b = max(cb["hands"][s]["wristJerkMs3"]["rms"] or 0 for s in cb["hands"])
        js_a = sum(ca["hands"][s]["jointJerkSpikesTotalProv"] for s in ca["hands"])
        js_b = sum(cb["hands"][s]["jointJerkSpikesTotalProv"] for s in cb["hands"])
        m45_a = max(ca["hands"][s]["mcpOver45Pct"] for s in ca["hands"])
        m45_b = max(cb["hands"][s]["mcpOver45Pct"] for s in cb["hands"])

        metric_deltas["gapMaxMm"].append(dg)
        metric_deltas["slipMaxMm"].append(ds)
        metric_deltas["proxyOver2"].append(dp2)
        if dm is not None:
            metric_deltas["meshColMm"].append(dm)
        metric_deltas["wristJerkRms"].append(round(wj_b - wj_a, 1))
        metric_deltas["jointJerkSpikes"].append(js_b - js_a)
        metric_deltas["mcpOver45Pct"].append(round(m45_b - m45_a, 2))

        diffs["clips"][cid] = {
            "rawDofDiff": raw_diff,
            "metricDeltaBMinusA": {
                "strikeGapMaxMm": dg, "holdSlipMaxMm": ds, "proxyFramesOver2Mm": dp2,
                "meshCollisionMaxMm": dm, "maxSideWristJerkRmsMs3": round(wj_b - wj_a, 1),
                "totalJointJerkSpikesProv": js_b - js_a, "maxSideMcpOver45Pct": round(m45_b - m45_a, 2),
            },
        }
        print(
            f"  {cid:22s} maxPos={max(v.get('maxPosMm',0) for v in raw_diff.values()):7.4f}mm "
            f"maxAng={max(v.get('maxAngDeg',0) for v in raw_diff.values()):7.4f}deg | "
            f"dGap={dg:+.3f} dSlip={ds:+.3f} dPx>2={dp2:+d} dMesh={dm if dm is not None else 'n/a'} "
            f"dWjRMS={wj_b-wj_a:+.1f} dJSpk={js_b-js_a:+d}",
            flush=True,
        )

    diffs["summary"] = {
        "maxDofPosDiffMm": round(max_pos_all, 4),
        "maxDofAngDiffDeg": round(max_ang_all, 4),
        "maxAbsDelta": {k: round(float(max((abs(x) for x in v), default=0.0)), 4) for k, v in metric_deltas.items()},
        "meanDeltaBMinusA": {k: round(float(np.mean(v)) if v else 0.0, 4) for k, v in metric_deltas.items()},
    }
    if args.out:
        Path(args.out).write_text(json.dumps(diffs, indent=2), encoding="utf-8")
        print(f"Saved {args.out}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    pb = sub.add_parser("bake")
    pb.add_argument("--tag", required=True)
    pb.add_argument("--engine", required=True)
    pb.add_argument("--exp", default="")
    pb.add_argument("--slug-prefix", required=True)

    ps = sub.add_parser("score")
    ps.add_argument("--tag", required=True)
    ps.add_argument("--slug-prefix", required=True)
    ps.add_argument("--mesh", action="store_true")
    ps.add_argument("--reuse-mesh-from", default="")
    ps.add_argument("--out", default="")

    pd = sub.add_parser("diff")
    pd.add_argument("--a", required=True)
    pd.add_argument("--b", required=True)
    pd.add_argument("--out", default="")

    args = ap.parse_args()
    if args.cmd == "bake":
        cmd_bake(args)
    elif args.cmd == "score":
        cmd_score(args)
    elif args.cmd == "diff":
        cmd_diff(args)


if __name__ == "__main__":
    main()
