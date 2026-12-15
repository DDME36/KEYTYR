"""Build Natural 4: Natural 2's mesh with back-of-hand anatomy, pose-driven knuckle creases and living skin tone.

Same mesh, UVs, skeleton, skin weights and corrective morphs as Natural 2. Only the back of the hand moves (fingertip
pads are protected), so key contact, IK, joint limits and solver calibration are unchanged.

  geometry   metacarpal heads (knuckles), grooves between them, broad extensor tendon ridges; finger shafts narrowed
             from the sides (up to 12 % mid-shaft, about a third of that at PIP/DIP), pads untouched
  creases    one height field per joint (MCP, PIP, DIP, thumb MCP/IP): a few broad, soft rolls of loose skin, curved
             in a lens around the joint, with uneven spacing, depth and length. Rounded profile (valley with soft
             shoulders), normal map only (the finger mesh is ~1.1 mm). Narrow lines, oblique fine wrinkles and
             branches were tried and read as scratches / grazed skin. Two states, blended per joint by
             the existing flex correctives: neutral map = finger straight, skin loose, folds clear; flexed map = skin
             stretched 35 % along the finger, folds 22 % deep.
  normals    narrow tendon edges and a few superficial veins
  albedo     painted crease lines and drawn hairs lifted out of the joint areas (shading comes from normals only),
             groove/web shading, warm knuckles and fingertips, faint vein tint
  forearm    hand veins continue up the arm, head of the ulna at the wrist, soft extensor mass toward the elbow, and
             low-frequency skin mottling over hand and arm alike (the arm looked like a separate plain tube)
  material   KHR_materials_sheen: a soft warm rim, a cheap stand-in for light scattering under the skin
  occlusion  ambient occlusion map baked in the bind pose (finger roots, webs, palm edge): ambient light no longer
             lights those hollows as a pale patch

Run: python handoff-bundle/build-natural4.py   (needs numpy + Pillow; the .venv-gpu has no Pillow)
"""

import importlib.util
import io
import json
import math
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "hand-solver"))
from rig import WORKSHOP, read_glb


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ROOT = WORKSHOP / "blender-v8"
natural2 = _load("natural2_build", "build-natural2.py")
smooth, unit, smooth_normals = natural2.smooth, natural2.unit, natural2.smooth_normals

MM = 0.001

# ---------------------------------------------------------------------------------------------------------------
# Knuckle creases
# ---------------------------------------------------------------------------------------------------------------
GRID_R = 12.0                                    # mm, half-size of each joint's crease field
GRID_N = 481
AXIS = np.linspace(-GRID_R, GRID_R, GRID_N)
STEP = AXIS[1] - AXIS[0]
# a, b: half-width across / half-length along the finger (mm); y0: centre offset along the finger (+ distal);
# gap: spacing of the folds; depth/width: fold valley (mm). Broad, soft rolls of loose skin: narrow lines, oblique
# fine wrinkles and branching read as scratches or grazed skin at playing distance (user, 2026-11-25), so none.
KINDS = {
    "MCP": dict(a=6.5, b=4.5, y0=2.0, gap=(2.4, 3.4), depth=(0.12, 0.20), width=(0.95, 1.25), wavy=0.25),
    "PIP": dict(a=6.0, b=4.6, y0=-0.4, gap=(1.7, 2.6), depth=(0.16, 0.26), width=(0.75, 1.00), wavy=0.15),
    "DIP": dict(a=4.6, b=2.9, y0=-0.2, gap=(1.4, 2.1), depth=(0.10, 0.16), width=(0.60, 0.80), wavy=0.10),
}
FLEX_STRETCH, FLEX_MAIN = 1.35, 0.22


def ramp(x):
    return smooth(x)


def profile(d, w):
    # A soft valley between two rounded shoulders (the loose skin between folds), not a cut.
    return -np.exp(-((d / w) ** 2)) + 0.22 * np.exp(-(((np.abs(d) - 1.7 * w) / (1.2 * w)) ** 2))


def blur(field, sigma_px):
    r = int(np.ceil(3 * sigma_px))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma_px) ** 2)
    k /= k.sum()
    pad = np.pad(field, r, mode="edge")
    rows = np.apply_along_axis(lambda v: np.convolve(v, k, "valid"), 1, pad)
    return np.apply_along_axis(lambda v: np.convolve(v, k, "valid"), 0, rows)


def crease_field(kind, seed, scale, flexed):
    """Height (mm) on the joint grid; rows = along the finger (+ distal), columns = across."""
    P = KINDS[kind]
    rng = np.random.default_rng(seed)          # same seed for both states: the flexed folds are the loose ones stretched
    a, b, y0 = P["a"] * scale, P["b"] * scale, P["y0"] * scale
    X, Y = np.meshgrid(AXIS, AXIS)
    stretch = FLEX_STRETCH if flexed else 1.0
    Yc = (Y - y0) / stretch
    height = np.zeros_like(X)
    offsets, y = [], -0.75 * b + rng.uniform(0, 0.6) * scale
    while y < 0.80 * b:
        offsets.append(y)
        y += rng.uniform(*P["gap"]) * scale
    for off in offsets:
        r = off / b
        span = a * np.sqrt(max(0.15, 1 - r * r)) * rng.uniform(0.75, 1.0)
        c = rng.uniform(-0.12, 0.12) * a
        bow, tilt = rng.uniform(-0.2, 0.5) * scale, rng.uniform(-0.06, 0.06)
        amp, freq, ph = P["wavy"] * rng.uniform(0.5, 1.0), rng.uniform(0.4, 0.9) / scale, rng.uniform(0, 6.3)
        # concentric arcs: the outer folds curve back toward the joint at their ends (a lens around the knuckle)
        f = off * (1 - 0.55 * (X / a) ** 2) + bow * (X / a) ** 2 + tilt * X + amp * np.sin(freq * X + ph)
        df = (-1.1 * off + 2 * bow) * X / a ** 2 + tilt + amp * freq * np.cos(freq * X + ph)
        d = (Yc - f) / np.sqrt(1 + df ** 2)
        taper = ramp((1 - np.abs((X - c) / span)) / 0.5)
        depth = rng.uniform(*P["depth"]) * (1.0 - 0.45 * abs(r))
        width = rng.uniform(*P["width"]) * (0.75 + 0.25 * taper)
        vary = 0.8 + 0.2 * np.sin(X * rng.uniform(0.8, 1.6) / scale + rng.uniform(0, 6.3))
        keep = 1.0 if not flexed else (1.0 if abs(r) < 0.65 else 0.0)
        height += keep * depth * taper * vary * profile(d, width)
    if flexed:
        height *= FLEX_MAIN
    envelope = ramp((1 - ((X / (1.12 * a)) ** 2 + ((Y - y0) / (1.12 * b * stretch)) ** 2)) / 0.5)
    return blur(height * envelope, 0.28 / STEP)   # soft edges (0.15 mm read as drawn lines up close, user 2026-11-26)


def sample(field, x, y):
    u = np.clip((x + GRID_R) / STEP, 0, GRID_N - 1.001)
    v = np.clip((y + GRID_R) / STEP, 0, GRID_N - 1.001)
    i, j = u.astype(int), v.astype(int)
    fu, fv = u - i, v - j
    return ((1 - fv) * ((1 - fu) * field[j, i] + fu * field[j, i + 1])
            + fv * ((1 - fu) * field[j + 1, i] + fu * field[j + 1, i + 1]))


def joint_frames(rig, side, bones):
    """One crease field pair per corrective target, in the target order the masks use."""
    hand = rig["hands"][side]
    spec = rig["surfaceCorrectives"]["hands"][side]
    joints = []
    for i, target in enumerate(spec["targets"]):
        name = target["jointName"]
        digit, kind = name.split("_")[-2:]
        finger_id, finger = next((k, f) for k, f in hand["fingers"].items() if name in f["jointNames"])
        bone = bones[name]
        along = unit(bone[:3, 1])
        distal = bones[finger["jointNames"][-1]]
        up = unit(distal[:3, :3] @ rig["nails"]["hands"][side][finger_id]["normalDistalLocal"])
        up = unit(up - along * (up @ along))
        across = unit(np.cross(along, up))
        if digit == "Thumb":
            kind, scale = ("MCP", 0.85) if kind == "MCP" else ("PIP", 0.85)
        else:
            scale = {"Little": 0.82, "Ring": 0.95}.get(digit, 1.0)
        seed = 1009 + 37 * i + (501 if side == "L" else 0)
        fields = []
        for flexed in (False, True):
            height = crease_field(kind, seed, scale, flexed)
            gy, gx = np.gradient(height, STEP, STEP)
            fields.append((gx, gy))
        P = KINDS[kind]
        joints.append(dict(center=bone[:3, 3], across=across, along=along, up=up, kind=kind,
                           a=P["a"] * scale, b=P["b"] * scale, y0=P["y0"] * scale, fields=fields))
    return joints


# ---------------------------------------------------------------------------------------------------------------
# Back-of-hand anatomy
# ---------------------------------------------------------------------------------------------------------------
def anatomy(hand, bones):
    """Return f(p, n) -> dict of height fields (metres) and tint weights for points on the bind-pose skin."""
    up = np.array([0.0, 1.0, 0.0])
    wrist = bones[hand["wrist"]][:3, 3]
    digits = []
    for digit in "2345":
        finger = hand["fingers"][digit]
        knuckle = bones[finger["jointNames"][0]][:3, 3]
        pip = bones[finger["jointNames"][1]][:3, 3]
        along = unit(pip - knuckle)
        lateral = unit(np.cross(along, up))
        # Extensor tendons converge toward the middle of the wrist (as in Natural 2's ridge).
        start = wrist + (knuckle - wrist) * 0.37
        start[2] = wrist[2]
        digits.append(dict(k=knuckle, pip=pip, along=along, lat=lateral, r=finger["collisionRadiiM"][0],
                           start=start, name=finger["name"]))
    # Superficial dorsal veins: from the valleys between knuckles toward the wrist.
    rng = np.random.default_rng(7)
    veins = []
    for a, b in zip(digits[:-1], digits[1:]):
        mid = (a["k"] + b["k"]) / 2
        end = wrist + (mid - wrist) * np.array([0.55, 0, 0]) + np.array([0, 0, -0.012])
        bend = rng.uniform(-0.004, 0.004)
        veins.append((mid + np.array([0, 0, 0.010]), end, bend))
    veins.append(((digits[0]["k"] + digits[1]["k"]) / 2 + np.array([0, 0, 0.022]), veins[-1][1], -0.003))

    # Forearm (user 2026-11-26: the arm read as a separate part, a plain even tube next to the detailed hand). Soft
    # landmarks only: the head of the ulna as a bump on the little-finger side of the wrist, and the extensor muscles
    # filling out the back of the arm toward the elbow. The skin itself is matched to the hand in bake_side.
    knuckles = np.mean([d["k"] for d in digits], axis=0)
    prox = unit((wrist - knuckles) - ((wrist - knuckles) @ up) * up)      # from the wrist toward the elbow
    radial = unit(np.cross(prox, up))
    thumb = bones[hand["fingers"]["1"]["jointNames"][0]][:3, 3]
    if (thumb - wrist) @ radial < 0:
        radial = -radial                                                   # thumb side
    at = lambda s, x: wrist + prox * s + radial * x
    ulna = at(0.014, -0.019)

    def segment(p, a, b, bend=0.0):
        ab = b - a
        t = np.clip(((p - a) @ ab) / (ab @ ab), 0, 1)
        side = unit(np.cross(ab, up))
        q = a + t[:, None] * ab + (bend * np.sin(np.pi * t))[:, None] * side
        return np.linalg.norm((p - q) - ((p - q) @ up)[:, None] * up, axis=1), t

    def fields(p, n):
        dorsal = smooth((n @ up - 0.25) / 0.55)
        broad = np.zeros(len(p))
        fine = np.zeros(len(p))
        cavity = np.zeros(len(p))
        warm = np.zeros(len(p))
        vein = np.zeros(len(p))
        hair = np.zeros(len(p))
        for d in digits:
            rel = p - d["k"]
            a = rel @ d["lat"] / d["r"]
            b = (rel @ d["along"] + 0.25 * d["r"]) / d["r"]
            above = smooth(((rel @ up) + 0.002) / 0.004)
            head = np.exp(-(a / 0.82) ** 2 - (b / 0.80) ** 2) * above
            broad += 1.25 * MM * head
            warm += 0.85 * head
            # Tendon from the wrist over the knuckle and a short hood onto the proximal phalanx.
            dist, t = segment(p, d["start"], d["k"])
            # Faint and thin, fading out at both ends: extensor tendons stand out only on a lean hand with the fingers
            # stretched wide; a pianist's curled fingers hide them (user, 2026-11-26: the 0.45 / 0.40 mm ridges and the
            # grooves between them read as long stripes).
            ridge = smooth((t - 0.10) / 0.35) * smooth((1.0 - t) / 0.45)
            broad += 0.12 * MM * np.exp(-(dist / 0.0028) ** 2) * ridge
            fine += 0.10 * MM * np.exp(-(dist / 0.0012) ** 2) * ridge
            hood = np.exp(-(a / 0.30) ** 2) * smooth(b / 0.6) * smooth((2.2 - b) / 0.9) * above
            fine += 0.18 * MM * hood
            rel2 = p - d["pip"]
            warm += 0.3 * np.exp(-((rel2 @ d["lat"]) / 0.0065) ** 2 - ((rel2 @ d["along"]) / 0.006) ** 2) * above
            # Natural 2 drew a few dark hairs on each proximal phalanx; up close they read as scratches.
            seg, t2 = segment(p, d["k"], d["pip"])
            hair = np.maximum(hair, smooth((0.011 - seg) / 0.004) * smooth(t2 / 0.05) * above)
        for a, b in zip(digits[:-1], digits[1:]):
            mid = (a["k"] + b["k"]) / 2
            along = unit(a["along"] + b["along"])
            lat = unit(np.cross(along, up))
            rel = p - mid
            x, y = rel @ lat, rel @ along
            env = smooth((y + 0.034) / 0.020) * smooth((0.004 - y) / 0.006)
            groove = np.exp(-(x / 0.0034) ** 2) * env
            broad -= 0.30 * MM * groove
            cavity += groove
            web = np.exp(-(x / 0.0045) ** 2) * smooth((y - 0.002) / 0.008) * smooth((0.026 - y) / 0.008)
            cavity += 0.8 * web
        for a, b, bend in veins:
            dist, t = segment(p, a, b, bend)
            # soft and wide: at 1.1 mm / 0.30 mm with a cool tint they read as black scratches (user, 2026-11-26)
            tube = np.exp(-(dist / 0.0019) ** 2) * smooth(t / 0.15) * smooth((1 - t) / 0.25)
            fine += 0.12 * MM * tube
            vein += tube
        s = (p - wrist) @ prox
        on_arm = smooth((s + 0.004) / 0.012)
        # Forearm veins were tried (2026-11-26): the user saw "some line, not real" - the arm should carry the same skin as
        # the hand instead (see arm_skin_detail in bake_side), no veins.
        bump = np.exp(-(np.linalg.norm((p - ulna) - ((p - ulna) @ up)[:, None] * up, axis=1) / 0.0055) ** 2)
        broad += 0.90 * MM * bump
        x = (p - wrist) @ radial
        broad += 0.70 * MM * np.exp(-((s - 0.115) / 0.045) ** 2 - ((x - 0.006) / 0.020) ** 2)
        return dict(broad=broad * dorsal, fine=fine * dorsal, cavity=cavity * dorsal,
                    warm=warm * dorsal, vein=vein * dorsal, hair=hair * smooth((n @ up - 0.05) / 0.4),
                    arm=on_arm * smooth((0.16 - s) / 0.02),
                    arm_soft=smooth((s + 0.010) / 0.040),      # 4 cm blend from the back of the wrist: no colour ring
                    wrist_s=s)

    fields.wrist, fields.prox = wrist, prox
    return fields


# Low-frequency skin mottling (15-45 mm blotches) over the whole skin, hand and arm alike, so the forearm is not one
# flat colour next to a hand full of detail. Smooth by construction (a few long sine waves), never a line or a speck.
_MOTTLE = np.random.default_rng(23)
_MOTTLE_WAVES = [(unit(_MOTTLE.normal(size=3)), 2 * np.pi / _MOTTLE.uniform(0.015, 0.045), _MOTTLE.uniform(0, 6.3))
                 for _ in range(7)]


def mottle(p):
    """Values in [-1, 1]."""
    return sum(np.sin((p @ d) * k + ph) for d, k, ph in _MOTTLE_WAVES) / len(_MOTTLE_WAVES)


# Forearm skin matched to the hand (user 2026-11-26: "the arm texture should be skin like on the hand"). Measured on the
# Natural 2 source, back of hand vs forearm (texture density alike, 4.7 / 5.0 texels per mm): fine normal detail std
# 3.3 vs 2.4, fine colour detail std 3.7 vs 2.6 (0-255), colour 171/129/106 vs 157/117/95. The arm gets the missing
# detail as pores and fine grain (value noise at 0.6 mm and 1.5 mm, never lines) and its colour lifted to the hand's.
ARM_SLOPE_STD = 0.7 * math.sqrt(3.3 ** 2 - 2.4 ** 2) / 127.5   # extra normal-map slope (full amount read as sand)
ARM_TONE_STD = 0.4 * math.sqrt(3.7 ** 2 - 2.6 ** 2) / 160.0    # extra brightness grain; mottle already adds some
ARM_LIFT = np.array([171 / 157, 129 / 117, 106 / 95]) - 1
WRIST_RG = 43.0                                            # usual R-G of the skin next to the wrist ring


def _hash3(i):
    x = np.sin(i @ np.array([12.9898, 78.233, 37.719])) * 43758.5453
    return x - np.floor(x)                     # in [0, 1)


def value_noise(p, cell, seed=0.0):
    """Smooth 3D value noise in [-1, 1] with features about `cell` metres across."""
    q = p / cell + seed
    i = np.floor(q)
    f = q - i
    f = f * f * (3 - 2 * f)
    out = 0.0
    for dx in (0, 1):
        for dy in (0, 1):
            for dz in (0, 1):
                w = (f[:, 0] if dx else 1 - f[:, 0]) * (f[:, 1] if dy else 1 - f[:, 1]) * (f[:, 2] if dz else 1 - f[:, 2])
                out = out + w * _hash3(i + np.array([dx, dy, dz]))
    return out * 2 - 1


def skin_grain(p):
    return 0.65 * value_noise(p, 0.0006) + 0.35 * value_noise(p, 0.0015, 17.3)


_CAL = np.random.default_rng(5).uniform(0, 0.05, (20000, 3))
_GRAIN_GRAD_STD = np.std((skin_grain(_CAL + [1e-5, 0, 0]) - skin_grain(_CAL - [1e-5, 0, 0])) / 2e-5)
_TONE_STD = np.std(value_noise(_CAL, 0.0012, 41.0))


# Finger shafts: the source fingers are straight tubes (index proximal phalanx 17.5 mm wide mid-shaft and at the PIP
# alike), which reads as thick, sausage fingers next to real hands. Real phalanges are waisted between wider joints.
# Narrow fingers 2-5 from the sides only, as one continuous curve along the finger (u = 0 MCP, 1 PIP, 2 DIP, 3 tip):
# most at mid-shaft, a little at PIP/DIP, none at the knuckle or past the first half of the distal bone (a plateau
# with untouched joints made beaded, knobbly fingers seen from above). Nothing near a fingertip pad. The thumb stays.
SLIM = {"Index": (0.12, 0.09), "Middle": (0.12, 0.09), "Ring": (0.12, 0.09), "Little": (0.10, 0.08)}  # mid-shaft
SLIM_JOINT = 0.035                                                  # narrowing at PIP and DIP


def narrowing(u, proximal, middle):
    j = SLIM_JOINT
    return np.where(u < 1, smooth((u + 0.05) / 0.25) * (j + (proximal - j) * np.sin(np.pi * np.clip(u, 0, 1))),
                    np.where(u < 2, j + (middle - j) * np.sin(np.pi * np.clip(u - 1, 0, 1)),
                             j * (1 - smooth((u - 2) / 0.45))))


def slim_fingers(pos, hand, bones, nails):
    """Displacement (m) that narrows the finger shafts sideways."""
    best = np.full(len(pos), np.inf)
    shift = np.zeros_like(pos)
    for digit, finger in hand["fingers"].items():
        if finger["name"] not in SLIM:
            continue
        joints = [bones[n][:3, 3] for n in finger["jointNames"]]
        distal = bones[finger["jointNames"][-1]]
        joints.append(joints[2] + unit(joints[2] - joints[1]) * finger["segmentLengthsM"][2])
        up = unit(distal[:3, :3] @ nails[digit]["normalDistalLocal"])
        for seg in range(3):
            a, b = joints[seg], joints[seg + 1]
            along = unit(b - a)
            top = unit(up - along * (up @ along))
            across = np.cross(along, top)
            rel = pos - a
            t = (rel @ along) / np.linalg.norm(b - a)
            radial = rel - np.outer(rel @ along, along)
            dist = np.linalg.norm(radial, axis=1)
            reach = finger["collisionRadiiM"][seg] * 1.6
            take = (dist < reach) & (dist < best) & (t > -0.05) & (t < 1.05)
            amount = narrowing(seg + np.clip(t, -0.05, 1.0), *SLIM[finger["name"]])
            fade = smooth((reach - dist) / (0.3 * reach))
            x = radial @ across
            move = -(amount * fade * x)[:, None] * across
            shift[take] = move[take]
            best[take] = dist[take]
    for finger in hand["fingers"].values():
        distal = bones[finger["jointNames"][-1]]
        pad = distal[:3, :3] @ finger["padOffsetDistalLocal"] + distal[:3, 3]
        shift *= smooth((np.linalg.norm(pos - pad, axis=1) - 0.012) / 0.006)[:, None]
    return shift


def fingertip_warmth(p, hand, bones):
    warm = np.zeros(len(p))
    for finger in hand["fingers"].values():
        distal = bones[finger["jointNames"][-1]]
        pad = distal[:3, :3] @ finger["padOffsetDistalLocal"] + distal[:3, 3]
        warm += np.exp(-(np.linalg.norm(p - pad, axis=1) / 0.010) ** 2)
    return np.clip(warm, 0, 1)


def gradient(fn, p, n, key, h=0.00025):
    """3D gradient of one height field, projected onto the surface plane."""
    g = np.zeros_like(p)
    for axis in range(3):
        step = np.zeros(3)
        step[axis] = h
        g[:, axis] = (fn(p + step, n)[key] - fn(p - step, n)[key]) / (2 * h)
    return g - (g * n).sum(1)[:, None] * n


def vertex_occlusion(pos, nor, tri, radius=0.025):
    """Ambient occlusion per vertex: summed disc form factors of the skin facing it within `radius` (Bunnell 2005).
    Bind pose, so it holds the part that is there in every pose: finger roots, webs, the palm edge under the fingers.
    Without it the sky half of the hemisphere light (and the studio environment) lit those hollows as a pale patch."""
    face = 0.5 * np.linalg.norm(np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]]), axis=1)
    area = np.zeros(len(pos))
    for corner in range(3):
        np.add.at(area, tri[:, corner], face / 3)
    P, N, A = pos.astype(np.float32), nor.astype(np.float32), area.astype(np.float32)
    occ = np.zeros(len(pos))
    for start in range(0, len(P), 128):
        d = P[None, :, :] - P[start:start + 128, None, :]          # receiver -> emitter
        r2 = (d * d).sum(-1)
        r = np.sqrt(r2) + 1e-9
        cos_r = np.clip((d * N[start:start + 128, None, :]).sum(-1) / r, 0, None)
        cos_e = np.clip(-(d * N[None, :, :]).sum(-1) / r, 0, None)   # only skin that faces the receiver blocks it
        f = A[None] * cos_r * cos_e / (np.pi * r2 + A[None])
        f[(r > radius) | (r < 0.0015)] = 0
        occ[start:start + 128] = f.sum(1)
    # A pianist's hand is palm-down over the keys and cupped, so faces turned sideways or down see little of the sky
    # in any pose; the bind pose (flat, spread) cannot show that. Sides keep ~70 % of the ambient light, the palm 55 %.
    cupped = 1 - 0.45 * smooth((0.45 - nor[:, 1]) / 0.75)
    return np.clip((1 - occ) * cupped, 0.15, 1)


def dilate(image, inside, steps=16):
    """Fill texels outside the UV islands from their island neighbours, `steps` texels deep (edge padding)."""
    out = image.astype(np.float32).copy()
    have = inside.copy()
    for _ in range(steps):
        acc = np.zeros_like(out)
        cnt = np.zeros(have.shape, np.float32)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy or dx:
                    m = np.roll(np.roll(have, dy, 0), dx, 1)
                    acc += np.roll(np.roll(out, dy, 0), dx, 1) * m[..., None]
                    cnt += m
        grow = ~have & (cnt > 0)
        out[grow] = acc[grow] / cnt[grow][:, None]
        have |= grow
    return out


def add_png(doc, replacements, data, name, like_texture):
    view = len(doc["bufferViews"])
    doc["bufferViews"].append({"buffer": 0, "byteLength": len(data)})
    replacements[view] = data
    doc["images"].append({"name": name, "mimeType": "image/png", "bufferView": view})
    texture = dict(doc["textures"][like_texture], source=len(doc["images"]) - 1)
    doc["textures"].append(texture)
    return len(doc["textures"]) - 1


def to_slope(slope3, T, B):
    # glTF normal maps use +Y along increasing texture V (Natural 3's convention).
    return -np.column_stack((np.sum(slope3 * T, axis=1), np.sum(slope3 * B, axis=1)))


# ---------------------------------------------------------------------------------------------------------------
def bake_side(doc, access, binary, rig, skin, replacements):
    names = [doc["nodes"][i]["name"] for i in skin["joints"]]
    side = names[0].split("_")[1]
    bones = dict(zip(names, np.linalg.inv(access(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1))))
    hand = rig["hands"][side]
    spec = rig["surfaceCorrectives"]["hands"][side]
    node = next(n for n in doc["nodes"] if n["name"] == spec["meshName"])
    prim = doc["meshes"][node["mesh"]]["primitives"][0]
    attr = prim["attributes"]
    tri = access(prim["indices"]).reshape(-1, 3)
    pos, nor = access(attr["POSITION"]), access(attr["NORMAL"])
    fields = anatomy(hand, bones)
    joints = joint_frames(rig, side, bones)

    # 1. Geometry: broad relief only (the dorsal mesh is ~2.5 mm), pads protected as in Natural 2.
    relief = fields(pos, nor)["broad"]
    for finger in hand["fingers"].values():
        distal = bones[finger["jointNames"][-1]]
        pad = distal[:3, :3] @ finger["padOffsetDistalLocal"] + distal[:3, 3]
        relief *= smooth((np.linalg.norm(pos - pad, axis=1) - 0.012) / 0.006)
    slim = slim_fingers(pos, hand, bones, rig["nails"]["hands"][side])
    narrowed = np.linalg.norm(slim, axis=1).max() / MM
    assert 0.5 < narrowed < 2.0, narrowed
    shaped = pos + nor * relief[:, None] + slim
    normals = smooth_normals(pos, nor, tri, shaped)
    for key, array in (("POSITION", shaped), ("NORMAL", normals)):
        item = doc["accessors"][attr[key]]
        out = np.ascontiguousarray(array, dtype="<f4")
        assert np.isfinite(out).all()
        if "min" in item:
            item.update(min=out.min(0).tolist(), max=out.max(0).tolist())
        replacements[item["bufferView"]] = out.tobytes()
    moved = np.abs(relief).max() / MM
    assert 0.8 < moved < 2.5, moved
    arm = (pos - fields.wrist) @ fields.prox > 0.02
    arm_relief = relief[arm].max() / MM if arm.any() else 0.0
    assert arm.sum() > 500 and 0.4 < arm_relief < 1.3, (int(arm.sum()), arm_relief)   # the forearm got its landmarks

    # 2. Textures, rasterised in bind space.
    mat = doc["materials"][prim["material"]]
    mat["name"] = "Natural 4 / " + side
    pbr = mat["pbrMetallicRoughness"]
    views = [doc["images"][doc["textures"][t["index"]]["source"]]["bufferView"]
             for t in (mat["normalTexture"], pbr["baseColorTexture"])]

    def embedded(view_index):
        view = doc["bufferViews"][view_index]
        start = view["byteOffset"]
        return np.array(Image.open(io.BytesIO(binary[start:start + view["byteLength"]])).convert("RGB"))

    neutral, albedo8 = map(embedded, views)
    albedo = albedo8.astype(np.float32)
    flex = np.array(Image.open(ROOT / spec["wrinkle"]["flexedNormal"]).convert("RGB"))
    pts, nrm, uv = shaped[tri], normals[tri], access(attr["TEXCOORD_0"])[tri]
    vertex_ao = vertex_occlusion(shaped, normals, tri)
    ao = np.ones(neutral.shape[:2], np.float32)
    h, w = neutral.shape[:2]
    masks = [np.zeros((h, w, 3), np.uint8) for _ in spec["wrinkle"]["maskTextures"]]
    pixels = uv * np.array([w, h]) - 0.5
    index_image = Image.new("I", (w, h), -1)
    draw = ImageDraw.Draw(index_image)
    for i, corners in enumerate(pixels):
        draw.polygon(list(map(tuple, corners)), fill=i)
    faces = np.asarray(index_image)
    # Albedo cleanup filters see only skin texels: the empty area around the UV islands is filled with the local skin
    # mean first. (Lifting the source's darker joint ring toward a blurred mean was tried: it left steps at UV seams.)
    covered = (faces >= 0).astype(np.float32)
    weight_sum = np.maximum(blur(covered, 20), 1e-3)
    mean = np.stack([blur(albedo8[..., c] * covered, 20) for c in range(3)], -1) / weight_sum[..., None]
    filled = np.where(covered[..., None] > 0, albedo8, mean).clip(0, 255).astype(np.uint8)
    # Dark strokes thinner than ~1.4 mm (painted crease lines, drawn hairs), measured against a grey closing.
    tone = Image.fromarray(filled).convert("L")
    closed = np.asarray(tone.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.MinFilter(7)), np.float32)
    lift = np.clip(closed - np.asarray(tone, np.float32) - 1, 0, 40)
    ua, ub = (pixels[:, 1:] - pixels[:, :1]).transpose(1, 0, 2)
    det = ua[:, 0] * ub[:, 1] - ua[:, 1] * ub[:, 0]
    divisor = np.where(abs(det) > 0.01, det, 1)[:, None]
    e1, e2 = (pts[:, 1:] - pts[:, :1]).transpose(1, 0, 2)
    tangent = (e1 * ub[:, 1, None] - e2 * ua[:, 1, None]) / divisor
    bitangent = (e2 * ua[:, 0, None] - e1 * ub[:, 0, None]) / divisor
    sign = np.sign(np.sum(np.cross(tangent, bitangent) * nrm.mean(1), axis=1))
    crease_texels = 0
    for row in range(0, h, 96):
        yy, xx = np.nonzero(faces[row:row + 96] >= 0)
        yy += row
        f = faces[yy, xx]
        valid = abs(det[f]) > 0.01
        f, yy, xx = f[valid], yy[valid], xx[valid]
        dx, dy = (np.column_stack((xx, yy)) - pixels[f, 0]).T
        u = np.clip((dx * ub[f, 1] - dy * ub[f, 0]) / det[f], 0, 1)
        v = np.clip((dy * ua[f, 0] - dx * ua[f, 1]) / det[f], 0, 1 - u)
        bary = np.column_stack((1 - u - v, u, v))
        p = np.einsum("ij,ijk->ik", bary, pts[f])
        n = unit(np.einsum("ij,ijk->ik", bary, nrm[f]))
        T = unit(tangent[f] - n * np.sum(tangent[f] * n, axis=1)[:, None])
        B = np.cross(n, T) * sign[f, None]
        here = fields(p, n)
        tip = fingertip_warmth(p, hand, bones)
        ao[yy, xx] = (bary * vertex_ao[tri[f]]).sum(1)
        # Albedo: no painted lines. Grooves/webs a little darker, knuckles and tips warmer, veins a little cooler.
        cleanup = np.clip(here["hair"], 0, 1)
        slopes = [tex[yy, xx].astype(float) / 127.5 - 1 for tex in (neutral, flex)]
        slopes = [s[:, :2] / np.maximum(s[:, 2:], 0.40) for s in slopes]
        for k, J in enumerate(joints):
            d = (p - J["center"]) * 1000
            sel = np.flatnonzero((np.sum(d * d, axis=1) < (GRID_R * 1.25) ** 2) & ((n @ J["up"]) > 0.035))
            if not sel.size:
                continue
            local = d[sel]
            x, y = local @ J["across"], local @ J["along"]
            weight = (ramp((1.0 - ((x / (1.25 * J["a"])) ** 2 + ((y - J["y0"]) / (1.30 * J["b"] * FLEX_STRETCH)) ** 2)) / 0.35)
                      * ramp((n[sel] @ J["up"] - 0.035) / 0.46)
                      * ramp((local @ J["up"] + 1.6) / 3.8))
            keep = weight > 0.001
            sel, x, y, weight = sel[keep], x[keep], y[keep], weight[keep]
            # The folds show on top of the finger and fade out down the sides (user 2026-11-26: a bent finger shows its
            # creases only on top). `weight` still clears the source's painted straight lines over the whole joint.
            show = weight * ramp((n[sel] @ J["up"] - 0.35) / 0.55)
            if not sel.size:
                continue
            crease_texels += sel.size
            for s, (gx, gy) in zip(slopes, J["fields"]):
                slope3 = sample(gx, x, y)[:, None] * J["across"] + sample(gy, x, y)[:, None] * J["along"]
                new = to_slope(slope3, T[sel], B[sel])
                # keep some of the old fine skin (pores) but not its painted straight creases
                s[sel] = s[sel] * (1 - 0.85 * weight[:, None]) + new * show[:, None]
            cleanup[sel] = np.maximum(cleanup[sel], weight)
            masks[k // 3][yy[sel], xx[sel], k % 3] = np.maximum(
                masks[k // 3][yy[sel], xx[sel], k % 3], np.rint(weight * 255).astype(np.uint8))
        sel = np.flatnonzero(np.abs(here["fine"]) > 1e-7)
        if sel.size:
            add = to_slope(gradient(fields, p[sel], n[sel], "fine"), T[sel], B[sel])
            for s in slopes:
                s[sel] += add
        arm_w = here["arm_soft"]
        sel = np.flatnonzero(arm_w > 1e-3)
        if sel.size:       # forearm: the hand's amount of pores and fine grain (normal map)
            e = 0.00008
            q, Ts, Bs = p[sel], T[sel], B[sel]
            gt = (skin_grain(q + Ts * e) - skin_grain(q - Ts * e)) / (2 * e)
            gb = (skin_grain(q + Bs * e) - skin_grain(q - Bs * e)) / (2 * e)
            add = np.column_stack((gt, gb)) * (ARM_SLOPE_STD / _GRAIN_GRAD_STD) * arm_w[sel, None]
            for s in slopes:
                s[sel] += add
        for tex, s in zip((neutral, flex), slopes):
            tex[yy, xx] = np.round(127.5 * (unit(np.column_stack((s, np.ones(len(s))))) + 1))
        col = albedo[yy, xx] + cleanup[:, None] * lift[yy, xx, None] * np.array([1.0, 0.86, 0.79])
        col *= (1 - 0.025 * np.clip(here["cavity"], 0, 1) + 0.035 * np.clip(here["broad"] / (1.2 * MM), 0, 1))[:, None]
        col += np.clip(here["warm"], 0, 1)[:, None] * np.array([7.0, -2.0, -4.0])
        col += tip[:, None] * np.array([10.0, -2.0, -3.0])
        col += np.clip(here["vein"], 0, 1)[:, None] * np.array([-2.5, -1.0, 1.0])
        # living skin tone on hand and arm alike: soft lighter/darker blotches and a little redness that wanders
        col *= (1 + 0.03 * mottle(p))[:, None]
        col += (3.5 * mottle(p[:, [1, 2, 0]]))[:, None] * np.array([1.0, -0.4, -0.6])
        # forearm: the hand's colour and its fine colour grain, blended in over 4 cm from the wrist
        col *= (1 + arm_w[:, None] * ARM_LIFT)
        # The source skin is redder in a ring at the wrist (R-G 49-55 within 0-2 cm vs 40-45 around it); with the fold
        # of a bent wrist it read as a red line (user, 2026-11-26). Pull that ring back to the usual skin tone, keeping
        # its brightness (R down, G up by luminance weight).
        ring = np.exp(-((here["wrist_s"] - 0.010) / 0.016) ** 2)
        excess = np.clip(col[:, 0] - col[:, 1] - WRIST_RG, 0, None) * ring
        col[:, 0] -= 0.66 * excess
        col[:, 1] += 0.34 * excess
        col *= (1 + arm_w * (ARM_TONE_STD / _TONE_STD) * value_noise(p, 0.0012, 41.0))[:, None]
        albedo[yy, xx] = col
    assert crease_texels > 20000, crease_texels
    # Texels just outside the UV islands still held the source colour and normals; with the forearm lifted they showed
    # as thin dark lines along every seam (user screenshot 2026-11-26). Grow the edited texels outward over them.
    edge = covered > 0
    neutral, flex = (np.round(dilate(x, edge)).clip(0, 255).astype(np.uint8) for x in (neutral, flex))
    albedo = dilate(albedo, edge)
    encode = natural2.png
    replacements[views[0]] = encode(neutral)
    replacements[views[1]] = encode(albedo)
    # Occlusion map: texels outside the UV islands take the local mean so mip levels do not lighten island edges.
    ao = np.where(covered > 0, ao, blur(ao * covered, 6) / np.maximum(blur(covered, 6), 1e-3))
    ao_png = io.BytesIO()
    Image.fromarray(np.uint8(np.clip(ao * 255, 0, 255).round())).save(ao_png, "PNG")
    mat["occlusionTexture"] = {"index": add_png(doc, replacements, ao_png.getvalue(), f"natural4-{side.lower()}-occlusion",
                                                pbr["baseColorTexture"]["index"]), "strength": 1.0}
    stem = f"natural4-{side.lower()}"
    # The legacy masks also drive the palm-side flexion creases. Keep them.
    for i, original in enumerate(spec["wrinkle"]["maskTextures"]):
        image = Image.fromarray(masks[i]).resize((1024, 1024), Image.Resampling.LANCZOS)
        merged = np.maximum(np.asarray(image), np.asarray(Image.open(ROOT / original).convert("RGB")))
        Image.fromarray(merged).save(ROOT / f"{stem}-mask-{i}.png")
        spec["wrinkle"]["maskTextures"][i] = f"{stem}-mask-{i}.png"
    (ROOT / f"{stem}-flex.png").write_bytes(encode(flex))
    spec["wrinkle"].update(flexedNormal=f"{stem}-flex.png", neutralNormal="embedded glTF normal texture",
                           restCreasesAlwaysVisible=False)

    # 3. A warm sheen rim (three.js reads KHR_materials_sheen into MeshPhysicalMaterial).
    mat.setdefault("extensions", {})["KHR_materials_sheen"] = {
        "sheenColorFactor": [0.22, 0.13, 0.11], "sheenRoughnessFactor": 0.55}
    q = np.percentile(vertex_ao, [1, 10, 50])
    print(side, f"relief {moved:.2f} mm (forearm {arm_relief:.2f} mm), "
          f"finger sides in by up to {narrowed:.2f} mm, crease texels {crease_texels}, {len(joints)} joints, "
          f"occlusion p1/p10/p50 {q.round(2).tolist()}", flush=True)


def self_check():
    # The loose state must have clearly deeper folds than the stretched one, with valleys deeper than shoulders,
    # and no fold may be a crack or a scratch: soft rolls, the steepest slope under 0.35 (about 19 deg).
    for kind in KINDS:
        loose, taut = (crease_field(kind, 5, 1.0, flexed) for flexed in (False, True))
        assert loose.min() < -0.06 and taut.min() > 0.4 * loose.min(), kind
        assert loose.max() < 0.5 * -loose.min(), kind
        gy, gx = np.gradient(loose, STEP, STEP)
        assert np.hypot(gx, gy).max() < 0.35, (kind, np.hypot(gx, gy).max())
    # Mottling stays in range and is a blotch, not a speck: nothing changes faster than a 15 mm wave would.
    line = np.linspace([0, 0, 0], [0.2, 0.1, 0.05], 4001)
    m = mottle(line)
    assert np.abs(m).max() <= 1 and np.abs(np.diff(m)).max() / np.linalg.norm(line[1] - line[0]) < 1.01 * 2 * np.pi / 0.015
    # Seam padding reaches texels outside an island and leaves the island itself unchanged.
    img = np.zeros((6, 6, 3)); inside = np.zeros((6, 6), bool); inside[2:4, 2:4] = True; img[inside] = 100
    padded = dilate(img, inside, 2)
    assert (padded[0, 0] == 100).all() and (padded[inside] == 100).all()
    # Forearm grain: in range, not flat, and the calibration gives the measured missing detail (no lines: value noise).
    g = skin_grain(_CAL)
    assert np.abs(g).max() <= 1 and g.std() > 0.1 and _GRAIN_GRAD_STD > 0 and 0.005 < ARM_SLOPE_STD < 0.03, (g.std(), ARM_SLOPE_STD)


def main():
    self_check()
    source = ROOT / "hands-natural2.glb"
    doc, access = read_glb(source)
    raw = source.read_bytes()
    binary = raw[28 + struct.unpack_from("<I", raw, 12)[0]:]
    rig = json.loads((ROOT / "hands-natural2.rig.json").read_text())
    replacements = {}
    for skin in doc["skins"]:
        bake_side(doc, access, binary, rig, skin, replacements)
    used = doc.setdefault("extensionsUsed", [])
    if "KHR_materials_sheen" not in used:
        used.append("KHR_materials_sheen")
    blob = bytearray()
    for i, view in enumerate(doc["bufferViews"]):
        start = view.get("byteOffset", 0)
        data = replacements.get(i, binary[start:start + view["byteLength"]])
        blob.extend(bytes(-len(blob) % 4))
        view.update(byteOffset=len(blob), byteLength=len(data))
        blob.extend(data)
    doc["buffers"][0]["byteLength"] = len(blob)
    blob.extend(bytes(-len(blob) % 4))
    header = json.dumps(doc, separators=(",", ":")).encode()
    header += b" " * (-len(header) % 4)
    (ROOT / "hands-natural4.glb").write_bytes(
        struct.pack("<4sIII4s", b"glTF", 2, 28 + len(header) + len(blob), len(header), b"JSON")
        + header + struct.pack("<I4s", len(blob), b"BIN\0") + blob)
    (ROOT / "hands-natural4.rig.json").write_text(json.dumps(rig, indent=2) + "\n", encoding="utf8")
    print("wrote hands-natural4.glb / .rig.json")


if __name__ == "__main__":
    main()
