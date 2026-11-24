"""Reference for natural-looking piano fingers: joint limits, tendon links, neighbour coupling, finger spacing, smoothing.
Angles are degrees. Fingers: 0 thumb, 1 index, 2 middle, 3 ring, 4 pinky. Per finger: flex[3] = (MCP, PIP, DIP) and abduction.
Port to C# 1:1; run this file to check it."""
import math, random

LIMIT = {"mcp": (-10, 90), "pip": (0, 110), "dip": (0, 80)}  # typical human ranges
REST = [-40, -12, 0, 12, 26]  # side angle of each finger when relaxed (fanned out), index -> pinky increasing
ABD = [(-60, -25), (-22, -2), (-10, 10), (2, 22), (14, 40)]  # side-angle range per finger
# tendon coupling: when finger j bends by x, finger i is pulled by C[i][j]*x (ring is the most tied to its neighbours)
C = {1: {2: 0.15}, 2: {1: 0.12, 3: 0.25}, 3: {2: 0.30, 4: 0.20}, 4: {3: 0.25}}
DIP_FROM_PIP = 2 / 3  # the DIP joint follows the PIP joint through a shared tendon
MIN_GAP = 4.0  # least angle between neighbouring fingers, so they never overlap


def clamp(v, lo, hi): return max(lo, min(hi, v))


def solve(press, abd):
    """press[5]: 0..1 how far each finger is pressing/curled. abd[5]: wanted side angle (use REST when you have no preference). Returns [(mcp, pip, dip, abd)] x5."""
    # 1. neighbour coupling: a bending finger drags its neighbours part of the way
    eff = list(press)
    for i, row in C.items():
        for j, c in row.items():
            eff[i] = max(eff[i], c * press[j])
    # 2. joints from the one number, DIP tied to PIP, then limits
    out = []
    for i in range(5):
        e = eff[i]
        mcp = clamp(-5 + 55 * e, *LIMIT["mcp"])
        pip = clamp(10 + 80 * e, *LIMIT["pip"])
        dip = clamp(pip * DIP_FROM_PIP, *LIMIT["dip"])
        out.append([mcp, pip, dip, clamp(abd[i], *ABD[i])])
    return space(out)


def space(out):
    # keep neighbouring fingers apart (push both away from each other, stay in range)
    for _ in range(8):
        for i in range(1, 4):
            gap = out[i + 1][3] - out[i][3]  # spread is measured on one axis, so the gap is the difference
            if gap < MIN_GAP:
                push = (MIN_GAP - gap) / 2
                out[i][3] = clamp(out[i][3] - push, *ABD[i]); out[i + 1][3] = clamp(out[i + 1][3] + push, *ABD[i + 1])
    return out


class Smoother:
    """Critically damped spring per value: no overshoot, no jitter, speed capped so fingers never snap."""
    def __init__(self, n, omega=18.0, vmax=900.0):
        self.x = [0.0] * n; self.v = [0.0] * n; self.w = omega; self.vmax = vmax

    def step(self, target, dt):
        w = self.w
        for k, t in enumerate(target):
            a = w * w * (t - self.x[k]) - 2 * w * self.v[k]
            self.v[k] = clamp(self.v[k] + a * dt, -self.vmax, self.vmax)
            self.x[k] += self.v[k] * dt
        return list(self.x)


def pose_stream(press_seq, abd_seq, dt=1 / 60):
    """Run a whole performance: wanted presses per frame -> smooth, limited, non-overlapping joint angles per frame."""
    sm = Smoother(20); frames = []
    for press, abd in zip(press_seq, abd_seq):
        flat = [v for f in solve(press, abd) for v in f]
        if not frames: sm.x = flat[:]  # start at the first pose, not at zero
        x = sm.step(flat, dt)
        fixed = space([x[4 * i:4 * i + 4] for i in range(5)])  # smoothing can squeeze fingers together again
        frames.append([v for f in fixed for v in f])
    return frames


if __name__ == "__main__":
    random.seed(1)
    N = 600
    # a shaky input: ring finger pressing at 1 Hz with noise, others idle, spread asking for overlap
    press = [[0, 0, 0, 0.5 + 0.5 * math.sin(2 * math.pi * i / 60) + random.gauss(0, 0.08), 0] for i in range(N)]
    abd = [[REST[0], -12, -11, -10, -9] for _ in range(N)]  # asks fingers 1-4 to pile up
    raw = [[v for f in solve(p, a) for v in f] for p, a in zip(press, abd)]
    smooth = pose_stream(press, abd)
    jerk = lambda fr: sum(abs(fr[i][k] - 2 * fr[i - 1][k] + fr[i - 2][k]) for i in range(2, N) for k in range(20))
    assert jerk(smooth) < 0.25 * jerk(raw), "smoothing must cut jitter"
    for fr in smooth + raw:
        for i in range(5):
            mcp, pip, dip, a = fr[4 * i:4 * i + 4]
            assert LIMIT["mcp"][0] - 1 <= mcp <= LIMIT["mcp"][1] + 1 and 0 <= pip <= 111 and 0 <= dip <= 81
            assert abs(dip - pip * DIP_FROM_PIP) < 1e-6 or dip == LIMIT["dip"][1]
    for fr in raw + smooth:
        assert all(fr[4 * (i + 1) + 3] - fr[4 * i + 3] >= MIN_GAP - 1e-6 for i in range(1, 4)), "overlap"
    s = solve([0, 0, 0, 1, 0], [-12] * 5)
    assert s[2][1] > 10 and s[4][1] > 10 and s[1][1] <= s[2][1], "ring press must pull middle and pinky, index less"
    assert all(s[i + 1][3] - s[i][3] >= MIN_GAP - 1e-6 for i in range(1, 4)), "fingers must not overlap"
    print("ok: jitter", round(jerk(raw)), "->", round(jerk(smooth)), "| ring press drags middle", round(s[2][1], 1), "deg, pinky", round(s[4][1], 1), "deg")
