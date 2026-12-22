"""KEYTYR V6 Stage-2 Lean 10-Term GPU Loss Module.

Strictly orthogonal physical terms — zero stacked V2/V3/V4 loss soup, zero air_leap overwrite.
100% CUDA-Graph safe: zero .item(), zero .cpu(), zero dynamic Python indexing inside compute_v6_losses.
All velocity/acceleration/angular rate ceilings are normalized to per-second units using `dt`.
"""
from __future__ import annotations

import torch

__all__ = [
    "V6_WEIGHTS",
    "build_v6_static_tensors",
    "compute_v6_losses",
]

V6_WEIGHTS = {
    "contact": 10.0,
    "hold_roll": 28.0,
    "own_key_pad": 90.0,
    "keys": 45.0,
    "body": 200.0,
    "fingers": 36.0,
    "anatomy": 1.0,
    "wrist": 1.0,
    "character": 1.0,
    "continuity": 1.0,
    "prior": 1.0,
}


def build_v6_static_tensors(dev: torch.device, side: str, *, hand_anatomy) -> dict[str, torch.Tensor]:
    """Preallocate constant tensors on `dev` OUTSIDE the CUDA Graph capture loop."""
    return {
        "pair_min_t": torch.tensor(hand_anatomy.PAIR_MIN_DEG, dtype=torch.float32, device=dev)[None, :],
        "pair_cap_t": torch.tensor(hand_anatomy.PAIR_CAP_DEG, dtype=torch.float32, device=dev)[None, :],
        "oct_mcp_t": torch.tensor(hand_anatomy.OCTAVE_CANOPY_DEG["mcp"], dtype=torch.float32, device=dev)[None, :],
        "oct_pip_t": torch.tensor(hand_anatomy.OCTAVE_CANOPY_DEG["pip"], dtype=torch.float32, device=dev)[None, :],
        "oct_dip_t": torch.tensor(hand_anatomy.OCTAVE_CANOPY_DEG["dip"], dtype=torch.float32, device=dev)[None, :],
        "tendon_k_t": torch.tensor(hand_anatomy.TENDON_COUPLE_25, dtype=torch.float32, device=dev),
        "couple_lim_t": torch.tensor(hand_anatomy.COUPLE_LIM_DEG, dtype=torch.float32, device=dev)[None, :, :],
        "pair_couple_w_t": torch.tensor(hand_anatomy.PAIR_COUPLE_W, dtype=torch.float32, device=dev)[None, :],
    }


def _v6_key_pen_active(pts: torch.Tensor, act, box_sd_fn) -> tuple[torch.Tensor, torch.Tensor]:
    """2-tier physical key collision penalty + detached max penetration (mm) for true-unit early stop.

    act: 15-tuple (an, aq, flat_idx, ao, aR, pc0, ph0, pt0, pc1, ph1, pt1, arad, amarg, a_free_bk, a_free_pt).
    """
    z0 = pts.sum() * 0.0
    if act is None:
        return z0, z0.detach()
    an, aq, flat_idx, ao, aR, pc0, ph0, pt0, pc1, ph1, pt1, arad, amarg, a_free_bk, a_free_pt = act
    p = pts.reshape(-1, 3)[flat_idx]
    loc = torch.bmm((p - ao).unsqueeze(1), aR).squeeze(1)
    sd = torch.minimum(box_sd_fn(loc, pc0, ph0, pt0), box_sd_fn(loc, pc1, ph1, pt1)) - arad
    depth_mm = torch.relu(-sd * 1000.0)
    max_pen_mm = depth_mm.detach().max() if depth_mm.numel() else z0.detach()

    # Tier A: Idle fingertip grazing TOP crown of a black key (0..0.60 mm gently tolerated; solid > 0.60 mm steep!)
    top_y = pc0[:, 1] + ph0[:, 1]
    if a_free_bk is not None:
        on_top_bk = a_free_bk & ((loc[:, 1] - arad) >= (top_y - 0.0018))
    else:
        on_top_bk = torch.zeros_like(sd, dtype=torch.bool)

    # Tier B: Idle fingers near side walls / non-own white keys: 0.35 mm soft skin buffer, strict solid > 0.45 mm
    if a_free_pt is not None:
        idle_side = a_free_pt & (~on_top_bk)
    else:
        idle_side = torch.zeros_like(sd, dtype=torch.bool)

    eff_marg = torch.where(on_top_bk, torch.full_like(amarg, 0.05), amarg)
    eff_marg = torch.where(idle_side, torch.minimum(eff_marg, torch.full_like(amarg, 0.85)), eff_marg)
    pen = torch.relu(eff_marg - sd * 1000.0)
    pen_w = torch.where(on_top_bk, torch.full_like(pen, 0.20), torch.ones_like(pen))
    solid_lim = torch.where(on_top_bk, torch.full_like(pen, 0.60), torch.where(idle_side, torch.full_like(pen, 0.45), torch.full_like(pen, 0.35)))
    solid = torch.relu(depth_mm - solid_lim)
    return (pen_w * pen.pow(2) + 2.5 * solid.pow(2)).sum(), max_pen_mm


def compute_v6_losses(
    side: str,
    X: torch.Tensor,
    Zs: torch.Tensor,
    Z0_s: torch.Tensor,
    sph: torch.Tensor,
    tip_c: torch.Tensor,
    sub: torch.Tensor,
    mid,
    ext,
    d: dict,
    th_s,
    dt: float,
    *,
    act=None,
    exact_full: bool = False,
    helpers: dict,
    log: bool = False,
):
    """Evaluate all 10 orthogonal V6 physical loss terms for one hand `side`.

    Returns:
      side_total: scalar Tensor (pre-weighted sum ready for backward)
      parts: dict[str, float] (populated only when log=True)
      phys: dict[str, float] physical-unit mm metrics (populated only when log=True)
    """
    nf = X.shape[0]
    dev = X.device
    pw, R2, palm_axis, pf, P2 = ext
    sgn_s = -1.0 if side == "L" else 1.0
    zero = Zs.sum() * 0.0
    st = d["v6_st"]
    dt_s = max(float(dt), 1e-4)
    fps = 1.0 / dt_s

    # ------------------------------------------------------------------
    # 1. CONTACT (lowest pad point on moving key contact region)
    # ------------------------------------------------------------------
    tp = th_s.tip_subset(P2, R2, d["si"], d["sf"])  # (M, V, 3)
    if tp.shape[0] > 0:
        loc = torch.einsum("mva,mab->mvb", tp - d["ok"][:, None], d["Rk"])
        y = loc[..., 1]
        wv = torch.softmax(-y / (helpers["tau_mm"] * 1e-3), 1)
        c = (wv[..., None] * loc).sum(1)
        c = torch.stack([c[:, 0], y.min(1).values, c[:, 2]], 1)
        errs = []
        for lo_, hi_ in d["regs"]:
            p_proj = torch.minimum(torch.maximum(c, lo_), hi_)
            errs.append(((c - p_proj) * 1000.0).pow(2).sum(1))
        e2 = torch.minimum(errs[0], errs[1])
        e_mm = (e2 + 1e-9).sqrt()
        e2_hard = e2 + 2.0 * torch.relu(e_mm - 0.8).pow(2)
        # Give a missed pad priority over comfort without stiffening accurate contacts.
        e2_hard = e2_hard + 16.0 * torch.relu(e_mm - 2.0).pow(2)
        l_contact = (d["cw"] * e2_hard).sum() / nf

        # ------------------------------------------------------------------
        # 2. HOLD_ROLL (organic <= 0.55 mm micro-roll on sustained holds, strict on short holds)
        # ------------------------------------------------------------------
        row = d["row_si"]
        pt = loc[row, d["v_dyn"]]
        ev_idx = d["ev_idx"]
        hm = d["is_hold_exact"][:, None]
        pt_xz = pt[:, ::2]
        if d["n_ev"] > 0:
            sum_xz = torch.zeros((d["n_ev"], 2), dtype=pt.dtype, device=dev)
            sum_xz.index_add_(0, ev_idx, pt_xz * hm)
            has_h = d["ev_hold_cnt"] > 0.5
            mean_xz = torch.where(
                has_h[:, None],
                sum_xz / d["ev_hold_cnt"].clamp(min=1.0)[:, None],
                pt[d["ev_first"]][:, ::2].detach(),
            )
            ref_xz = torch.where(hm > 0.5, mean_xz[ev_idx], mean_xz[ev_idx].detach())
            drift_xz = (pt_xz - ref_xz) * 1000.0
            drift_mm = (drift_xz.pow(2).sum(-1) + 1e-6).sqrt()
            # Sustained holds (N >= 6 frames) get 0.55 mm organic pad-roll deadzone; short holds stay tight (0.35 mm)
            is_long_h = (d["ev_hold_cnt"][ev_idx] >= 6.0).float()
            roll_allow = 0.35 + 0.20 * is_long_h
            hp_mean = (
                d["hold_w"]
                * (
                    0.35 * drift_xz.pow(2).sum(-1)
                    + 5.5 * torch.relu(drift_mm - roll_allow).pow(2)
                    + 18.0 * torch.relu(drift_mm - 1.35).pow(2)
                )
            ).sum() / nf
            # Direct anchor drift from landing point (damped gradient on first frame via straight-through inv_m)
            f0_raw = pt[d["i_first"]][:, ::2]
            inv_m = (1.0 / (d["ev_hold_cnt"][ev_idx] - 1.0).clamp(min=1.0).square())[:, None]
            first_xz = f0_raw.detach() + inv_m * (f0_raw - f0_raw.detach())
            anc_mm = (((pt_xz - first_xz) * 1000.0).pow(2).sum(-1) + 1e-6).sqrt()
            ev_scale = (2.2 / d["ev_hold_cnt"][ev_idx].clamp(min=1.0).sqrt()).clamp(min=0.55, max=2.0)
            hp_anc = (
                d["is_hold_exact"] * ev_scale * (
                    2.0 * torch.relu(anc_mm - (0.45 + 0.15 * is_long_h)).pow(2)
                    + 9.0 * torch.relu(anc_mm - 1.25).pow(2)
                )
            ).sum() / nf
            step_xz = (pt[1:] - pt[:-1])[:, ::2] * 1000.0
            l_hold_step = (d["same_hold"] * step_xz.pow(2).sum(-1)).sum() / nf
            l_hold_roll = hp_mean + hp_anc + 0.85 * l_hold_step
            hold_slip_t = anc_mm.detach()
        else:
            l_hold_roll = zero
            hold_slip_t = zero.detach()

        # ------------------------------------------------------------------
        # 3. OWN_KEY_PAD (no plunging deeper than OWN_KEY_ALLOW_MM below own key surface)
        # ------------------------------------------------------------------
        l_own_key_pad = torch.relu((d["surf_y"] - c[:, 1]) * 1000.0 - helpers["own_key_allow_mm"]).pow(2).sum() / nf
        contact_err_t = e_mm.detach()
    else:
        l_contact = l_hold_roll = l_own_key_pad = zero
        contact_err_t = hold_slip_t = zero.detach()

    # ------------------------------------------------------------------
    # 4. KEYS (2-tier soft-graze vs solid collision, 60 Hz + 120 Hz mid-frames)
    # ------------------------------------------------------------------
    q_full = torch.cat([sph, sub.reshape(nf, -1, 3)], 1)
    q_mid = torch.cat([mid[0], mid[2].reshape(mid[0].shape[0], -1, 3)], 1)
    if exact_full or act is None:
        kp_f = helpers["key_pen"](d, q_full, d["rad_all"], d["skip_f"], slice(None), d["marg_f"]).pow(2).sum()
        kp_m = helpers["key_pen"](d, q_mid, d["rad_all"], d["skip_m"], slice(0, nf - 1), d["marg_m"]).pow(2).sum() if nf > 1 else zero
        l_keys = (0.5 * kp_f + 0.5 * kp_m) / nf
        keys_max_pen_t = zero.detach()
    else:
        kp_f, pen_f_mm = _v6_key_pen_active(q_full, act["kf"], helpers["box_sd"])
        kp_m, pen_m_mm = _v6_key_pen_active(q_mid, act["km"], helpers["box_sd"])
        l_keys = (0.5 * kp_f + 0.5 * kp_m) / nf
        keys_max_pen_t = torch.maximum(pen_f_mm, pen_m_mm)

    # ------------------------------------------------------------------
    # 5. BODY & INTRA-HAND FINGERS (60 Hz + 120 Hz mid-frames; L/R hands handled in shared outer block)
    # ------------------------------------------------------------------
    body_fn = helpers["body_pen"]
    l_body = body_fn(sph, pw, mid[0], th_s.r, act["body"] if (act is not None and not exact_full) else None, nf)
    if not exact_full and act is not None:
        fp = 0.5 * helpers["finger_pen_active"](sph, act["ff"], d["fmarg"]) + 0.5 * helpers["finger_pen_active"](mid[0], act["fm"], d["fmarg"])
    else:
        fp = zero
        for pts_f, w_f in ((sph, 0.5), (mid[0], 0.5)):
            if pts_f.shape[0] > 0:
                dist = (pts_f[:, d["pairA"]] - pts_f[:, d["pairB"]]).norm(dim=-1) - d["pairR"]
                fp = fp + w_f * torch.relu(d["fmarg"] - dist * 1000.0).square().sum()
    l_fingers = fp / nf

    # ------------------------------------------------------------------
    # 6. ANATOMY_ORDER (anti-scissor 3D ordering, d_abd bounds, thumb tuck, steepness, knuckle limits)
    # ------------------------------------------------------------------
    mcp_25 = Zs[:, 16:28:3]  # (nf, 4) deg
    pip_25 = Zs[:, 17:28:3]
    dip_25 = Zs[:, 18:28:3]
    free_mcp = d["free_mcp"]
    free_pip = d["free_pip"]
    not_press_25 = d["v6_not_press_25"]

    d_abd = sgn_s * (Zs[:, 10:13] - Zs[:, 9:12])
    scissor = (
        45.0 * torch.relu(st["pair_min_t"] - d_abd).pow(2).sum()
        + 120.0 * torch.relu((st["pair_min_t"] - 2.0) - d_abd).pow(2).sum()
        + 14.0 * torch.relu(d_abd - st["pair_cap_t"]).pow(2).sum()
        + 2.5 * torch.relu(Zs[:, 9:12].abs() - 22.0).pow(2).sum()
        + 1.5 * torch.relu(Zs[:, 12].abs() - 28.0).pow(2).sum()
    )
    # Rotation-invariant 3D palm-local ordering at PIP, DIP, and tip
    pfwd = torch.nn.functional.normalize(palm_axis[:, ::2], dim=-1)
    pright_x, pright_z = -pfwd[:, 1], pfwd[:, 0]
    pip_pos = sph.index_select(1, d["v6_pip_idx"])
    dip_pos = sph.index_select(1, d["v6_dip_idx"])
    for pts_o, min_gap_mm, w_o in ((pip_pos, 13.0, 22.0), (dip_pos, 11.5, 28.0), (tip_c[:, 1:5, :], 10.5, 34.0)):
        rel_o = pts_o - pw[:, None, :]
        lat_mm = (rel_o[..., 0] * pright_x[:, None] + rel_o[..., 2] * pright_z[:, None]) * 1000.0
        d_lat = sgn_s * (lat_mm[:, 1:] - lat_mm[:, :-1])
        scissor = scissor + w_o * torch.relu(min_gap_mm - d_lat).pow(2).sum()

    # Non-crossing thumb tuck guard
    t_lat = (tip_c[:, 0, 0] - tip_c[:, 1, 0]) * sgn_s * 1000.0
    nc_w = d.get("non_cross")
    thumb_tuck = 25.0 * ((nc_w if nc_w is not None else 1.0) * torch.relu(t_lat + 3.0).pow(2)).sum()

    # Distal steepness & knuckle limits (no hyperextension, no idle poker, no extreme MCP claw)
    steep_all = helpers["distal_curl_deg"](R2[:, 1:, :, 1], palm_axis)
    steep_pen = (
        torch.relu(steep_all - 68.0).pow(2)
        + 24.0 * torch.relu(steep_all - 76.0).pow(2)
        + 90.0 * torch.relu(steep_all - 86.0).pow(2)
    ).sum()
    oct_rel = 1.0 - 0.55 * d["v6_oct_lock"][:, None]
    knuckle = (
        40.0 * torch.relu(1.0 - mcp_25).pow(2).sum()
        + 3.5 * (free_mcp * oct_rel * torch.relu(7.0 - mcp_25).pow(2)).sum()
        + 8.0 * (free_mcp * torch.relu(mcp_25 - 28.0).pow(2)).sum()
        + 10.0 * (not_press_25 * torch.relu(mcp_25 - 40.0).pow(2)).sum()
        + 0.8 * torch.relu(pip_25 - 44.0).pow(2).sum()
    )
    # Wrist clearance floor above striking pads
    if tp.shape[0] > 0:
        tipy = tp[..., 1].min(1).values
        wh_h = (pw[d["si"], 1] - tipy) * 1000.0
        wristh_pen = 0.8 * (d["nt"] * torch.relu(d["wh_min"] - wh_h).pow(2)).sum()
    else:
        wristh_pen = zero
    l_anatomy = (0.04 * scissor + 0.04 * thumb_tuck + 0.025 * steep_pen + 0.04 * knuckle + 0.04 * wristh_pen) / nf

    # ------------------------------------------------------------------
    # 7. WRIST_MANIFOLD (SINGLE unified tracker to FK-verified V6Plan — zero V2/V4 soup!)
    # ------------------------------------------------------------------
    stiff_w = d["v6_wrist_stiff"]
    wx_err = (Zs[:, 0] - d["v6_wx"])
    wy_err = (Zs[:, 1] - d["v6_wy"])
    wz_err = (Zs[:, 2] - d["v6_wz"])
    wroll_err = (Zs[:, 5] - d["v6_wroll"])
    wflex_err = (Zs[:, 6] - d["v6_wflex"])
    wdev_err = (Zs[:, 7] - d["v6_wdev"])
    # Seated forearm yaw alignment & elbow pitch neutrality
    wyaw_err = Zs[:, 3] - d["v6_wyaw"]
    wpitch_err = Zs[:, 4] - d["v6_wpitch"]
    l_wrist = (
        0.09 * (stiff_w * (wx_err.pow(2) + 1.25 * wz_err.pow(2))).sum()
        + 0.14 * (stiff_w * wy_err.pow(2)).sum()
        + 0.12 * (stiff_w * wroll_err.pow(2)).sum()
        + 1.60 * torch.relu(wroll_err.abs() - 16.0).pow(2).sum()
        + 0.18 * (stiff_w * wflex_err.pow(2)).sum()
        + 0.20 * (stiff_w * wdev_err.pow(2)).sum()
        + 0.12 * wyaw_err.pow(2).sum()
        + 0.22 * wpitch_err.pow(2).sum()
    ) / nf

    # ------------------------------------------------------------------
    # 8. FINGER_CHARACTER (articulation + shape memory + tendon coupling + octave canopy + restrike + ready)
    # ------------------------------------------------------------------
    # Asymmetric juncturae tendinum spillover
    z5 = Zs[:, 13:28].view(nf, 5, 3)
    df = z5[:, 2:5, :2] - z5[:, 1:4, :2]
    tendon_pair = (
        torch.relu(df.abs() - st["couple_lim_t"]).pow(2).sum()
        + (st["pair_couple_w_t"] * (0.065 * df[:, :, 0].pow(2) + 0.035 * df[:, :, 1].pow(2))).sum()
    )
    # Contextual MCP/PIP/DIP equilibrium + shape memory + neighbor spillover (detached one-way)
    m_tgt = d["v6_mcp_tgt"][:, 1:5]
    p_tgt = d["v6_pip_tgt"][:, 1:5]
    ol_b = (0.85 * d["v6_oct_lock"])[:, None]
    m_tgt = torch.cat([m_tgt[:, :3] * (1.0 - ol_b) + st["oct_mcp_t"] * ol_b, m_tgt[:, 3:]], dim=1)
    p_tgt = torch.cat([p_tgt[:, :3] * (1.0 - ol_b) + st["oct_pip_t"] * ol_b, p_tgt[:, 3:]], dim=1)
    m_eq = m_tgt + 0.45 * ((mcp_25.detach() - m_tgt) @ st["tendon_k_t"].T).clamp(-6.0, 14.0)
    p_eq = p_tgt + 0.45 * ((pip_25.detach() - p_tgt) @ st["tendon_k_t"].T).clamp(-6.0, 16.0)
    mem_w = 0.65 + 0.65 * d["v6_mem_mask"][:, 1:5]
    char_shape = (
        0.32 * (mem_w * free_mcp * (mcp_25 - m_eq).pow(2)).sum()
        + 0.36 * (mem_w * free_pip * (pip_25 - p_eq).pow(2)).sum()
        + 0.25 * (free_pip * (dip_25 - (th_s.ratio.reshape(-1)[1:][None, :] * pip_25 + d["v6_dip_bias"][:, 1:5])).pow(2)).sum()
    )
    # Octave canopy anti-droop lock on inner fingers (2, 3, 4)
    ol_1 = d["v6_oct_lock"][:, None]
    fm_in, fp_in = free_mcp[:, :3], free_pip[:, :3]
    oct_pen = (
        4.0 * (ol_1 * fm_in * torch.relu(mcp_25[:, :3] - 16.0).pow(2)).sum()
        + 4.0 * (ol_1 * fp_in * torch.relu(pip_25[:, :3] - 20.0).pow(2)).sum()
        + 2.4 * (ol_1 * fp_in * torch.relu(dip_25[:, :3] - 12.5).pow(2)).sum()
        + 1.5 * (ol_1 * fm_in * (mcp_25[:, :3] - st["oct_mcp_t"]).pow(2)).sum()
        + 1.5 * (ol_1 * fp_in * (pip_25[:, :3] - st["oct_pip_t"]).pow(2)).sum()
    )
    # Gentle idle abduction equilibrium (neighbor-relative so idle fingers never fight active neighbors!)
    idle_abd = 0.30 * (d["free_abd"] * (Zs[:, 9:13] - d["rest_abd"]).pow(2)).sum()
    # Thumb relaxed posture when free
    free_th = 1.0 - d["v6_busy_th"]
    thumb_idle = 0.28 * (free_th * ((Zs[:, 8] - 3.0).pow(2) + (Zs[:, 13] - 4.5).pow(2) + (Zs[:, 14] - 9.0).pow(2))).sum()
    # Restrike vertical separation on same-key repeats
    rs_i = d.get("rs_i")
    if rs_i is not None and rs_i.numel() > 0:
        t_rs = th_s.tip_subset(P2, R2, rs_i, d["rs_f"])
        rs_y = torch.einsum("mva,ma->mv", t_rs - d["rs_o"][:, None], d["rs_R"][:, :, 1]).min(1).values
        rs_h = (rs_y - d["rs_top"]) * 1000.0
        l_restrike = torch.relu(d["rs_tgt"] - rs_h).pow(2).sum()
    else:
        l_restrike = zero
    # Slot-gated subtle lateral pre-aim (never pulls a low finger laterally through a black-key wall!)
    if d["pi"].numel() > 0:
        ptip = tip_c[d["pi"], d["pf_"]]
        aim_err = ((ptip[:, 0] - d["op"][:, 0]) * 1000.0).square()
        behind_bk = ((d["v6_bk_front"] + 0.008 - ptip[:, 2]) / 0.010).clamp(0.0, 1.0)
        above_bk = ((ptip[:, 1] - (d["v6_bk_top"] + 0.002)) / 0.008).clamp(0.0, 1.0)
        aim_gate = (1.0 - behind_bk * (1.0 - above_bk)).detach()
        l_ready = 0.03 * (d["prepWeight"] * aim_err * aim_gate).sum()
    else:
        l_ready = zero

    l_character = (0.04 * (tendon_pair + char_shape + oct_pen + idle_abd + thumb_idle) + 0.12 * l_restrike + l_ready) / nf

    # ------------------------------------------------------------------
    # 9. CONTINUITY (time-normalized /s velocity, accel, jerk, forearm & abd rate caps)
    # ------------------------------------------------------------------
    if nf > 2:
        vel_s = (Zs[1:] - Zs[:-1]) * fps                  # mm/s or deg/s
        acc_s = (Zs[2:] - 2.0 * Zs[1:-1] + Zs[:-2]) * (fps * fps)
        # Normalize back to 60 Hz reference units so loss magnitudes stay invariant across step rates!
        s_v = 1.0 / 60.0
        s_a = 1.0 / 3600.0
        s_j = 1.0 / 216000.0

        wsm = d["v6_wsm"]
        l_vel = 0.015 * ((vel_s * s_v).pow(2) * wsm).sum() / nf
        l_acc = 0.55 * ((acc_s * s_a).pow(2) * wsm).sum() / nf
        if nf > 3:
            jrk_s = (Zs[3:] - 3.0 * Zs[2:-1] + 3.0 * Zs[1:-2] - Zs[:-3]) * (fps ** 3)
            l_jrk = 1.35 * ((jrk_s * s_j).pow(2) * wsm).sum() / nf
        else:
            l_jrk = zero

        # Per-second speed ceilings (converted cleanly via dt/fps):
        # Wrist XYZ speed <= 390 mm/s (6.5 mm/fr @ 60 Hz); forearm yaw/pitch/dev <= 54 deg/s;
        # roll <= 144 deg/s; wflex <= 180 deg/s; finger abd <= 96 deg/s soft, 156 deg/s hard!
        w_spd_mms = vel_s[:, :3].norm(dim=-1)
        f_spd_dps = vel_s[:, 8:].abs()
        abd_dps = vel_s[:, 9:13].abs()
        caps_pen = (
            15.0 * (torch.relu(w_spd_mms - 390.0) * s_v).pow(2).sum()
            + 2.5 * (torch.relu(f_spd_dps - 540.0) * s_v).pow(2).sum()
            + 10.0 * (torch.relu(vel_s[:, 3].abs() - 54.0) * s_v).pow(2).sum()
            + 10.0 * (torch.relu(vel_s[:, 4].abs() - 54.0) * s_v).pow(2).sum()
            + 10.0 * (torch.relu(vel_s[:, 7].abs() - 54.0) * s_v).pow(2).sum()
            + 6.0 * (torch.relu(vel_s[:, 5].abs() - 144.0) * s_v).pow(2).sum()
            + 6.0 * (torch.relu(vel_s[:, 6].abs() - 180.0) * s_v).pow(2).sum()
            + 5.0 * (torch.relu(abd_dps - 96.0) * s_v).pow(2).sum()
            + 28.0 * (torch.relu(abd_dps - 156.0) * s_v).pow(2).sum()
        ) / nf
        # Acceleration ceiling on wrist XYZ (> 7.5 m/s^2 = 7,500 mm/s^2 -> smooth damper below 8 m/s^2 whiplash)
        w_acc_mms2 = acc_s[:, :3].norm(dim=-1)
        acc_cap_pen = 14.0 * (torch.relu(w_acc_mms2 - 7500.0) * s_a).pow(2).sum() / nf
        l_continuity = l_vel + l_acc + l_jrk + caps_pen + acc_cap_pen
    else:
        l_continuity = zero

    # ------------------------------------------------------------------
    # 10. PRIOR (tiny anchor to collision-free Stage 1a init)
    # ------------------------------------------------------------------
    l_prior = ((Zs - Z0_s).pow(2) * d["wprior"]).sum() / nf

    side_total = (
        V6_WEIGHTS["contact"] * l_contact
        + V6_WEIGHTS["hold_roll"] * l_hold_roll
        + V6_WEIGHTS["own_key_pad"] * l_own_key_pad
        + V6_WEIGHTS["keys"] * l_keys
        + V6_WEIGHTS["body"] * l_body
        + V6_WEIGHTS["fingers"] * l_fingers
        + V6_WEIGHTS["anatomy"] * l_anatomy
        + V6_WEIGHTS["wrist"] * l_wrist
        + V6_WEIGHTS["character"] * l_character
        + V6_WEIGHTS["continuity"] * l_continuity
        + V6_WEIGHTS["prior"] * l_prior
    )

    if not log:
        return side_total, None, None

    parts = {
        "contact": float(l_contact.detach()),
        "hold_roll": float(l_hold_roll.detach()),
        "own_key_pad": float(l_own_key_pad.detach()),
        "keys": float(l_keys.detach()),
        "body": float(l_body.detach()),
        "fingers": float(l_fingers.detach()),
        "anatomy": float(l_anatomy.detach()),
        "wrist": float(l_wrist.detach()),
        "character": float(l_character.detach()),
        "continuity": float(l_continuity.detach()),
        "prior": float(l_prior.detach()),
    }
    phys = {
        "contact_p95_mm": float(torch.quantile(contact_err_t, 0.95).item()) if contact_err_t.numel() > 0 else 0.0,
        "contact_max_mm": float(contact_err_t.max().item()) if contact_err_t.numel() > 0 else 0.0,
        "hold_slip_p95_mm": float(torch.quantile(hold_slip_t, 0.95).item()) if hold_slip_t.numel() > 0 else 0.0,
        "keys_max_pen_mm": float(keys_max_pen_t.item()),
    }
    return side_total, parts, phys
