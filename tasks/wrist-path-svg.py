"""Side-view chart of one hand's wrist path (along the keys vs height) for several motions, as an SVG.

  python tasks/wrist-path-svg.py OUT.svg HAND T0 T1 NAME[=label] [NAME[=label] ...]

Height is drawn 3x so a 10 mm lift is visible next to a 160 mm octave move. No plotting library needed.
"""
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('tm', ROOT / 'tasks/technique-measure.py')
tm = importlib.util.module_from_spec(spec); spec.loader.exec_module(tm)

out, hand, t0, t1 = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])
series = []
for arg in sys.argv[5:]:
    name, _, label = arg.partition('=')
    m = json.loads((tm.SOLVER / 'runs-generator/out-hthesia' / f'{name}.motion.json').read_bytes())
    times = m['t0'] + np.arange(m['frameCount']) * m['step']
    P, _ = tm.pads_world(m)
    w = P[hand][2]
    sel = (times >= t0) & (times <= t1)
    series.append((label or name, w[sel, 0], w[sel, 1]))
xs = np.concatenate([s[1] for s in series]); ys = np.concatenate([s[2] for s in series])
W, H, pad = 900, 360, 40
x0, x1 = xs.min() - 5, xs.max() + 5
y0, y1 = ys.min() - 3, ys.max() + 3
sx = (W - 2 * pad) / (x1 - x0); sy = sx * 3
H = int(min(520, max(220, (y1 - y0) * sy + 2 * pad + 30)))
X = lambda v: pad + (v - x0) * sx
Y = lambda v: H - pad - (v - y0) * sy
colors = ['#9aa6b5', '#e5be79', '#67c28e', '#72c8ff']
parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Sarabun,sans-serif">',
         f'<rect width="{W}" height="{H}" fill="#0b0c10"/>',
         f'<text x="{pad}" y="24" fill="#eef2f7" font-size="15">Wrist path, {hand} hand, {t0:g}-{t1:g} s (side view, height x3)</text>']
for i, (label, x, y) in enumerate(series):
    pts = ' '.join(f'{X(a):.1f},{Y(b):.1f}' for a, b in zip(x, y))
    c = colors[i % len(colors)]
    parts.append(f'<polyline points="{pts}" fill="none" stroke="{c}" stroke-width="2" stroke-linejoin="round"/>')
    parts.append(f'<text x="{W - pad - 260}" y="{24 + 18 * (i + 1)}" fill="{c}" font-size="14">{label}: lift {np.ptp(y):.1f} mm</text>')
parts.append(f'<text x="{pad}" y="{H - 12}" fill="#99a7b9" font-size="12">along the keys (mm) -&gt;   1 grid = 20 mm</text>')
for gx in np.arange(np.ceil(x0 / 20) * 20, x1, 20):
    parts.insert(2, f'<line x1="{X(gx):.1f}" y1="{pad}" x2="{X(gx):.1f}" y2="{H - pad}" stroke="#1d232c"/>')
parts.append('</svg>')
Path(out).write_text('\n'.join(parts), encoding='utf-8')
print(out, [(s[0], round(float(np.ptp(s[2])), 1)) for s in series])
