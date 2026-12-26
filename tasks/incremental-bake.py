"""Priority 5: Incremental Bake — re-bake only a dirty time range and splice into a full-song .motion.json.

Preserves untouched frames bit-identically outside the quiet-snapped quintic cross-fade seams,
updates DOFs + quaternions via bake_changed_frames(), splices armChain if present, and checks
seam wrist/joint jerk continuity.

Usage:
  .venv-gpu\\Scripts\\python.exe tasks\\incremental-bake.py \\
      --base thi-doem-pun-v2 --midi external/runs/songs/thi-doem-pun.mid \\
      --start 26.0 --end 28.0 --out thi-doem-pun-inc-test --engine v2
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOLVER_DIR = ROOT / "handoff-bundle" / "hand-solver"
OUT_HT = SOLVER_DIR / "runs-generator" / "out-hthesia"
PIPE = ROOT / "tasks" / "run-own-pipeline.py"
PY = str(ROOT / ".venv-gpu" / "Scripts" / "python.exe")

sys.path.insert(0, str(SOLVER_DIR))
from keyboard import Keyboard  # noqa: E402
from motion import bake_changed_frames  # noqa: E402
from rig import load_hands  # noqa: E402


def _resolve_motion(slug_or_path: str) -> Path:
    p = Path(slug_or_path)
    if p.exists():
        return p
    if not slug_or_path.endswith(".motion.json"):
        p2 = OUT_HT / f"{slug_or_path}.motion.json"
        if p2.exists():
            return p2
    raise FileNotFoundError(f"Motion JSON not found: {slug_or_path}")


def _quintic(u: np.ndarray) -> np.ndarray:
    u = np.clip(u, 0.0, 1.0)
    return u * u * u * (10.0 - 15.0 * u + 6.0 * u * u)


def _diff_midi_range(old_mid: Path, new_mid: Path) -> tuple[float, float]:
    """Return [t_min, t_max] spanning changed note events between two MIDIs."""
    from midi_io import read_midi

    def note_set(path: Path) -> dict[tuple, int]:
        notes, _pedals, _info = read_midi(str(path))
        counts: dict[tuple, int] = {}
        for n in notes:
            key = (int(n["pitch"]), round(float(n["on"]), 4), round(float(n["off"]), 4), round(float(n.get("velocity", 0.5)), 4), int(n.get("channel", 0)))
            counts[key] = counts.get(key, 0) + 1
        return counts

    c0, c1 = note_set(old_mid), note_set(new_mid)
    ts: list[float] = []
    for k in set(c0) | set(c1):
        if c0.get(k, 0) != c1.get(k, 0):
            ts.extend([k[1], k[2]])
    if not ts:
        raise ValueError("No note differences detected between --diff-base-midi and --midi.")
    return min(ts), max(ts)


def _busy_density(motion: dict, t0: float, step: float, nf: int) -> np.ndarray:
    busy = np.zeros(nf, dtype=np.int32)
    for c in motion.get("contacts", []):
        ph = c.get("phases", {})
        a = float(ph.get("approach", [0, 0])[0])
        b = float(ph.get("release", [0, 0])[1])
        i0 = max(0, int(np.floor((a - t0) / step)))
        i1 = min(nf, int(np.ceil((b - t0) / step)) + 1)
        if i1 > i0:
            busy[i0:i1] += 1
    return busy


def _snap_quiet(busy: np.ndarray, target: int, half_win: int, lo: int, hi: int) -> int:
    a = max(lo, target - half_win)
    b = min(hi, target + half_win)
    if a > b:
        return int(np.clip(target, lo, hi))
    seg = busy[a:b + 1]
    min_v = int(seg.min())
    cands = np.where(seg == min_v)[0] + a
    return int(cands[np.argmin(np.abs(cands - target))])


def _seam_jerk(dofs: np.ndarray, step: float, idx: int, rad: int = 8) -> float:
    a = max(0, idx - rad)
    b = min(len(dofs), idx + rad)
    if b - a < 5:
        return 0.0
    jw = np.linalg.norm(np.diff(dofs[a:b, :3], n=3, axis=0) / (step ** 3), axis=1)
    return float(jw.max())


def _splice_notes_contacts(base: dict, patch: dict, t_l: float, t_r: float) -> None:
    """Replace notes/contacts/assignments/soundEnd cleanly inside [t_l, t_r) without duplicating IDs."""
    keep_notes = [n for n in base.get("notes", []) if not (t_l <= float(n["on"]) < t_r)]
    keep_ids = {n["id"] for n in keep_notes}
    used_ids = set(keep_ids)

    id_map: dict[str, str] = {}
    new_notes = []
    next_idx = 0
    for n in patch.get("notes", []):
        if t_l <= float(n["on"]) < t_r:
            nid = n["id"]
            if nid in used_ids:
                while f"inc_{next_idx:05d}" in used_ids:
                    next_idx += 1
                nid = f"inc_{next_idx:05d}"
                next_idx += 1
            id_map[n["id"]] = nid
            used_ids.add(nid)
            nc = dict(n)
            nc["id"] = nid
            new_notes.append(nc)

    merged_notes = sorted(keep_notes + new_notes, key=lambda x: (float(x["on"]), int(x["pitch"])))
    base["notes"] = merged_notes

    keep_asg = {k: v for k, v in base.get("assignments", {}).items() if k in keep_ids}
    for old_id, new_id in id_map.items():
        if old_id in patch.get("assignments", {}):
            keep_asg[new_id] = copy.deepcopy(patch["assignments"][old_id])
    base["assignments"] = keep_asg

    keep_se = {k: v for k, v in base.get("soundEnd", {}).items() if k in keep_ids}
    for old_id, new_id in id_map.items():
        if old_id in patch.get("soundEnd", {}):
            keep_se[new_id] = patch["soundEnd"][old_id]
    base["soundEnd"] = keep_se

    keep_contacts = [c for c in base.get("contacts", []) if c.get("noteId") in keep_ids]
    new_contacts = []
    for c in patch.get("contacts", []):
        if c.get("noteId") in id_map:
            cc = copy.deepcopy(c)
            cc["noteId"] = id_map[c["noteId"]]
            new_contacts.append(cc)
    base["contacts"] = sorted(
        keep_contacts + new_contacts,
        key=lambda c: float(c.get("phases", {}).get("hold", [0.0])[0]),
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", required=True, help="Base full-song slug or .motion.json path")
    ap.add_argument("--midi", required=True, help="Updated source MIDI file")
    ap.add_argument("--diff-base-midi", default=None, help="Old MIDI file to auto-detect dirty range")
    ap.add_argument("--start", type=float, default=None, help="Dirty start time (s)")
    ap.add_argument("--end", type=float, default=None, help="Dirty end time (s)")
    ap.add_argument("--pad", type=float, default=2.5, help="Context padding baked around dirty range (s)")
    ap.add_argument("--fade", type=float, default=0.45, help="Quintic cross-fade width (s)")
    ap.add_argument("--out", required=True, help="Output slug (written to out-hthesia/<out>.motion.json)")
    ap.add_argument("--engine", default=None, help="Hand engine override")
    ap.add_argument("--keep-temp", action="store_true", help="Keep temporary patch files")
    args = ap.parse_args()

    t_wall0 = time.perf_counter()
    base_path = _resolve_motion(args.base)
    base = json.loads(base_path.read_text(encoding="utf-8"))
    t0_b = float(base["t0"])
    step = float(base["step"])
    nf_b = int(base["frameCount"])
    t_end_b = t0_b + (nf_b - 1) * step

    if args.diff_base_midi:
        d0, d1 = _diff_midi_range(Path(args.diff_base_midi), Path(args.midi))
    elif args.start is not None and args.end is not None:
        d0, d1 = float(args.start), float(args.end)
    else:
        raise ValueError("Provide either --diff-base-midi or both --start and --end.")
    if d1 <= d0:
        raise ValueError(f"Invalid dirty range: [{d0}, {d1}]")

    # Bake [w0, w1] with context padding clamped inside base song range.
    w0 = max(0.0, d0 - float(args.pad))
    w1 = min(t_end_b, d1 + float(args.pad))
    tmp_slug = f"_inc_tmp_{os.getpid()}_{args.out}"
    cmd = [PY, "-B", str(PIPE), str(args.midi), tmp_slug, "--start", f"{w0:.4f}", "--end", f"{w1:.4f}"]
    if args.engine:
        cmd += ["--engine", args.engine]
    print(f"[INC] dirty=[{d0:.2f}, {d1:.2f}]s bake_window=[{w0:.2f}, {w1:.2f}]s fade={args.fade:.2f}s", flush=True)
    t_bake = time.perf_counter()
    subprocess.run(cmd, env=dict(os.environ), check=True)
    bake_s = time.perf_counter() - t_bake

    patch_path = OUT_HT / f"{tmp_slug}.motion.json"
    patch_rep = OUT_HT / f"{tmp_slug}.report.json"
    patch = json.loads(patch_path.read_text(encoding="utf-8"))
    t0_p = float(patch["t0"])
    step_p = float(patch["step"])
    if abs(step_p - step) > 1e-7:
        raise RuntimeError(f"Step mismatch: base={step}, patch={step_p}")
    nf_p = int(patch["frameCount"])

    # Map patch frame range onto base frame indices using exact timestamps.
    p_start = int(round((t0_p - t0_b) / step))
    p_end = p_start + nf_p  # exclusive
    ov_lo = max(0, p_start)
    ov_hi = min(nf_b, p_end)
    if ov_hi - ov_lo < 10:
        raise RuntimeError(f"Overlap too small: base=[{ov_lo}, {ov_hi})")

    fade_n = max(4, int(round(float(args.fade) / step)))
    snap_win = max(4, int(round(0.35 / step)))
    busy = _busy_density(base, t0_b, step, nf_b)

    at_song_start = (d0 - float(args.pad) <= 0.05) and (ov_lo == 0)
    at_song_end = (d1 + float(args.pad) >= t_end_b - 0.05) and (ov_hi == nf_b)
    i_l_target = max(ov_lo + fade_n, int(round((d0 - 0.5 * float(args.pad) - t0_b) / step)))
    i_r_target = min(ov_hi - fade_n, int(round((d1 + 0.5 * float(args.pad) - t0_b) / step)))
    i_l = ov_lo if at_song_start else _snap_quiet(busy, i_l_target, snap_win, ov_lo + fade_n, max(ov_lo + fade_n, int(round((d0 - t0_b) / step))))
    i_r = ov_hi if at_song_end else _snap_quiet(busy, i_r_target, snap_win, min(ov_hi - fade_n, int(round((d1 - t0_b) / step))), ov_hi - fade_n)

    if i_r <= i_l:
        raise RuntimeError(f"Invalid splice interval [{i_l}, {i_r}]")

    # Build weight alpha in [0, 1] over [ov_lo, ov_hi): 0 = base, 1 = patch.
    # Strictly 0 outside [s_lo, s_hi) so untouched frames stay bit-identical.
    s_lo = ov_lo if at_song_start else max(ov_lo, i_l - fade_n)
    s_hi = ov_hi if at_song_end else min(ov_hi, i_r + fade_n)
    alpha = np.zeros(ov_hi - ov_lo, dtype=float)
    alpha[(i_l - ov_lo):(i_r - ov_lo)] = 1.0
    if not at_song_start and i_l > s_lo:
        u = np.linspace(0.0, 1.0, i_l - s_lo, endpoint=False)
        alpha[(s_lo - ov_lo):(i_l - ov_lo)] = _quintic(u)
    if not at_song_end and s_hi > i_r:
        u = np.linspace(1.0, 0.0, s_hi - i_r, endpoint=False)
        alpha[(i_r - ov_lo):(s_hi - ov_lo)] = _quintic(u)

    kb = Keyboard()
    rig_ver = base.get("metadata", {}).get("rigRevision", "blender-hands-v8").rsplit("-", 1)[1]
    hands = load_hands(kb.layout, rig_ver)[0]

    merged = copy.deepcopy(base)
    poses_out: dict[str, np.ndarray] = {}
    seam_report: dict[str, dict] = {}
    for s in ("L", "R"):
        d_base = np.asarray(base["hands"][s]["dofs"], dtype=float)
        d_pat = np.asarray(patch["hands"][s]["dofs"], dtype=float)
        d_new = d_base.copy()
        a_view = alpha[:, None]
        pb_slice = d_pat[(ov_lo - p_start):(ov_hi - p_start)]
        d_new[ov_lo:ov_hi] = (1.0 - a_view) * d_base[ov_lo:ov_hi] + a_view * pb_slice
        assert np.isfinite(d_new).all(), f"Non-finite DOF after splice on {s}"
        poses_out[s] = d_new

        jl_b = _seam_jerk(d_base, step, i_l)
        jl_n = _seam_jerk(d_new, step, i_l)
        jr_b = _seam_jerk(d_base, step, i_r)
        jr_n = _seam_jerk(d_new, step, i_r)
        seam_report[s] = {
            "leftSeamJerkMs3BaseVsNew": [round(jl_b, 1), round(jl_n, 1)],
            "rightSeamJerkMs3BaseVsNew": [round(jr_b, 1), round(jr_n, 1)],
            "maxAbsDiffOutsideMm": float(
                np.abs(d_new[:s_lo, :3] - d_base[:s_lo, :3]).max() * 1000.0 if s_lo > 0 else 0.0
            ),
        }

    # Only recompute quaternions on frames where DOFs actually changed; untouched stay bit-identical.
    bake_changed_frames(merged, poses_out, hands)
    t_l = t0_b + i_l * step
    t_r = t0_b + i_r * step
    _splice_notes_contacts(merged, patch, t_l, t_r)
    # Splice 15 Hz armChain metadata if both base and patch include full-arm planning curves.
    ac_b = base.get("metadata", {}).get("armChain")
    ac_p = patch.get("metadata", {}).get("armChain")
    if ac_b and ac_p and ac_b.get("enabled") and ac_p.get("enabled"):
        fb = np.asarray(ac_b["frames"], dtype=float)
        fp = np.asarray(ac_p["frames"], dtype=float) + p_start
        ov_mask = (fb >= s_lo) & (fb < s_hi)
        if ov_mask.any():
            fb_ov = fb[ov_mask]
            ab_ov = np.interp(fb_ov, np.arange(ov_lo, ov_hi, dtype=float), alpha)
            ac_m = copy.deepcopy(ac_b)
            ts_b = np.asarray(ac_b["torsoShiftM"], dtype=float)
            ts_p = np.asarray(ac_p["torsoShiftM"], dtype=float)
            for c_i in range(3):
                ts_b[ov_mask, c_i] = (1.0 - ab_ov) * ts_b[ov_mask, c_i] + ab_ov * np.interp(fb_ov, fp, ts_p[:, c_i])
            ac_m["torsoShiftM"] = np.round(ts_b, 4).tolist()
            ty_b = np.asarray(ac_b["torsoYawDeg"], dtype=float)
            ty_p = np.asarray(ac_p["torsoYawDeg"], dtype=float)
            ty_b[ov_mask] = (1.0 - ab_ov) * ty_b[ov_mask] + ab_ov * np.interp(fb_ov, fp, ty_p)
            ac_m["torsoYawDeg"] = np.round(ty_b, 2).tolist()
            for s_k in ("L", "R"):
                if s_k in ac_b.get("hands", {}) and s_k in ac_p.get("hands", {}):
                    for field in ("shoulderM", "elbowM"):
                        vb = np.asarray(ac_b["hands"][s_k][field], dtype=float)
                        vp = np.asarray(ac_p["hands"][s_k][field], dtype=float)
                        for c_i in range(3):
                            vb[ov_mask, c_i] = (1.0 - ab_ov) * vb[ov_mask, c_i] + ab_ov * np.interp(fb_ov, fp, vp[:, c_i])
                        ac_m["hands"][s_k][field] = np.round(vb, 4).tolist()
            merged["metadata"]["armChain"] = ac_m

    spliced_frames = int(s_hi - s_lo)
    untouched_frames = int(nf_b - spliced_frames)
    merged.setdefault("metadata", {})["incrementalBake"] = {
        "base": base_path.name,
        "dirtyRangeS": [round(d0, 4), round(d1, 4)],
        "patchWindowS": [round(w0, 4), round(w1, 4)],
        "seamRangeS": [round(t_l, 4), round(t_r, 4)],
        "splicedFrames": spliced_frames,
        "untouchedFrames": untouched_frames,
        "untouchedPct": round(100.0 * untouched_frames / max(1, nf_b), 2),
        "patchBakeS": round(bake_s, 2),
        "totalWallS": round(time.perf_counter() - t_wall0, 2),
        "seams": seam_report,
    }

    out_path = OUT_HT / f"{args.out}.motion.json"
    out_path.write_text(json.dumps(merged), encoding="utf-8")
    if not args.keep_temp:
        for f in (patch_path, patch_rep):
            if f.exists():
                f.unlink()

    print(
        f"[INC_DONE] out={out_path.name} spliced={spliced_frames}/{nf_b} "
        f"({merged['metadata']['incrementalBake']['untouchedPct']:.1f}% untouched bit-identical) "
        f"bake={bake_s:.1f}s total={time.perf_counter() - t_wall0:.1f}s",
        flush=True,
    )
    print("  seams:", json.dumps(seam_report), flush=True)


if __name__ == "__main__":
    main()
