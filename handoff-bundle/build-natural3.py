"""Bake Natural 3 dorsal wrinkle fields on Natural 2's exact mesh and UV layout."""

import io
import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "hand-solver"))
from rig import WORKSHOP, read_glb

ROOT = WORKSHOP / "blender-v8"


def unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


def ramp(x):
    t = np.clip(x, 0, 1)
    return t * t * (3 - 2 * t)


def fold_field(kind, seed, flex):
    """A height field in mm. Branches meet their parent and disappear at their ends."""
    rng = np.random.default_rng(seed)
    axis = np.linspace(-1, 1, 257)
    x, y = np.meshgrid(axis, axis)
    y = y / (1 + flex * 0.20)
    height = np.zeros_like(x)
    offsets = [rng.uniform(-0.17, 0.10)]
    if kind != "DIP" or rng.random() < 0.8:
        offsets.append(offsets[0] + rng.uniform(0.22, 0.43))
    if kind == "PIP" or kind == "MCP" and rng.random() < 0.5:
        offsets.append(offsets[0] - rng.uniform(0.26, 0.45))
    for i, base in enumerate(offsets):
        span = rng.uniform(0.72, 0.95) if i == 0 else rng.uniform(0.34, 0.71)
        center = rng.uniform(-0.22, 0.22)
        phase, wave = rng.uniform(-3, 3), rng.uniform(2.3, 4.5)
        tilt = rng.uniform(-0.19, 0.19)
        bow = rng.uniform(0.12, 0.37) * rng.choice([-1, 1])
        depth = {"MCP": 0.080, "PIP": 0.130, "DIP": 0.085}[kind] * rng.uniform(
            0.79, 1.07
        )
        if i:
            depth *= rng.uniform(0.43, 0.80)
        width = {"MCP": 0.097, "PIP": 0.092, "DIP": 0.098}[kind] * rng.uniform(
            0.78, 1.22
        )

        def path(u):
            return (
                base
                + tilt * u
                + bow * (u - center) ** 2
                + 0.056 * np.sin(u * wave + phase)
                + 0.018 * np.sin(u * 9 - phase)
            )

        def profile(distance, scale):
            # A shallow trough with a broad rounded lip, not a pigment stroke.
            v = distance / scale
            return -0.92 * np.exp(-v * v) + 0.30 * np.exp(-(((v - 1.42) / 1.24) ** 2))

        weight = np.exp(-(((x - center) / span) ** 6))
        width_x = width * (1 + 0.21 * np.sin(x * 4 + phase))
        height += depth * weight * profile(y - path(x), width_x)
        for j in range(4 if i == 0 and kind != "DIP" else 2):
            direction = (-1, 1)[j % 2]
            start = center + direction * span * rng.uniform(-0.12, 0.52)
            reach = direction * rng.uniform(0.29, 0.64)
            u = (x - start) / reach
            end = rng.choice([-1, 1]) * rng.uniform(0.19, 0.45)
            branch = path(x) + end * u * (0.55 + 0.45 * u)
            taper = ramp(u / 0.17) * ramp((1 - u) / 0.42)
            height += depth * 0.49 * taper * profile(y - branch, width_x * 0.64)
    # Shallow oblique furrows interrupt the broad crown between the larger folds.
    count = {"MCP": 11, "PIP": 15, "DIP": 6}[kind]
    for _ in range(count):
        cx, cy = rng.uniform([-0.72, -0.48], [0.72, 0.48])
        length = rng.uniform(0.15, 0.36)
        u = (x - cx) / length
        bend = cy + rng.uniform(-0.23, 0.23) * u + rng.uniform(-0.05, 0.05) * u * u
        depth = rng.uniform(0.012, 0.026) * (0.70 if kind == "DIP" else 1)
        height += depth * np.exp(-(u**4)) * profile(y - bend, rng.uniform(0.041, 0.064))
    # Across a broad MCP crown the surrounding folds fan out; DIP markings are sparse.
    envelope = ramp((1 - abs(x)) / 0.13) * ramp((1 - abs(y)) / 0.18)
    residual = {"MCP": 0.20, "PIP": 0.15, "DIP": 0.12}[kind]
    return height * envelope * (residual if flex else 1)


def sample(field, x, y):
    u, v = [(np.clip(q, -1, 1) + 1) * 128 for q in (x, y)]
    i, j = np.minimum(u.astype(int), 255), np.minimum(v.astype(int), 255)
    a, b = u - i, v - j
    return (1 - b) * ((1 - a) * field[j, i] + a * field[j, i + 1]) + b * (
        (1 - a) * field[j + 1, i] + a * field[j + 1, i + 1]
    )


def dark_stroke_lift(pixels):
    # Grayscale closing fills fine dark valleys without averaging neighbouring UV islands.
    tone = Image.fromarray(pixels).convert("L")
    closed = tone.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.MinFilter(9))
    difference = np.asarray(closed, dtype=np.float32) - np.asarray(
        tone, dtype=np.float32
    )
    return np.clip(difference - 1, 0, 9)


def encode(rgb):
    stream = io.BytesIO()
    Image.fromarray(np.uint8(np.clip(rgb, 0, 255).round())).save(stream, "PNG")
    return stream.getvalue()


def bake(doc, access, binary, rig, skin):
    names = [doc["nodes"][i]["name"] for i in skin["joints"]]
    side = names[0].split("_")[1]
    bones = dict(
        zip(
            names,
            np.linalg.inv(
                access(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
            ),
        )
    )
    spec = rig["surfaceCorrectives"]["hands"][side]
    node = next(n for n in doc["nodes"] if n["name"] == spec["meshName"])
    prim = doc["meshes"][node["mesh"]]["primitives"][0]
    attr = prim["attributes"]
    tri = access(prim["indices"]).reshape(-1, 3)
    pts, normals, uv = [
        access(attr[k])[tri] for k in ("POSITION", "NORMAL", "TEXCOORD_0")
    ]
    mat = doc["materials"][prim["material"]]
    mat["name"] = "Natural 3 / " + side
    pbr = mat["pbrMetallicRoughness"]
    textures = [mat["normalTexture"], pbr["baseColorTexture"]]
    views = [
        doc["images"][doc["textures"][t["index"]]["source"]]["bufferView"]
        for t in textures
    ]

    def embedded(index):
        view = doc["bufferViews"][index]
        start = view["byteOffset"]
        return np.array(
            Image.open(io.BytesIO(binary[start : start + view["byteLength"]])).convert(
                "RGB"
            )
        )

    neutral, albedo = map(embedded, views)
    flex = np.array(Image.open(ROOT / spec["wrinkle"]["flexedNormal"]).convert("RGB"))
    old_pigment = dark_stroke_lift(albedo)
    h, w = neutral.shape[:2]
    pixels = uv * np.array([w, h]) - 0.5
    index_image = Image.new("I", (w, h), -1)
    draw = ImageDraw.Draw(index_image)
    for i, corners in enumerate(pixels):
        draw.polygon(list(map(tuple, corners)), fill=i)
    faces = np.asarray(index_image)
    ua, ub = (pixels[:, 1:] - pixels[:, :1]).transpose(1, 0, 2)
    det = ua[:, 0] * ub[:, 1] - ua[:, 1] * ub[:, 0]
    divisor = np.where(abs(det) > 0.01, det, 1)[:, None]
    e1, e2 = (pts[:, 1:] - pts[:, :1]).transpose(1, 0, 2)
    tangent = (e1 * ub[:, 1, None] - e2 * ua[:, 1, None]) / divisor
    bitangent = (e2 * ua[:, 0, None] - e1 * ub[:, 0, None]) / divisor
    sign = np.sign(np.sum(np.cross(tangent, bitangent) * normals.mean(1), axis=1))
    joints = []
    masks = [np.zeros((h, w, 3), np.uint8) for _ in spec["wrinkle"]["maskTextures"]]
    for i, target in enumerate(spec["targets"]):
        name = target["jointName"]
        digit, kind = name.split("_")[-2:]
        kind = "DIP" if kind == "IP" else kind
        bone = bones[name]
        along = unit(bone[:3, 1])
        finger_id, finger = next(
            (key, f)
            for key, f in rig["hands"][side]["fingers"].items()
            if name in f["jointNames"]
        )
        distal = bones[finger["jointNames"][-1]]
        up = unit(
            distal[:3, :3] @ rig["nails"]["hands"][side][finger_id]["normalDistalLocal"]
        )
        up = unit(up - along * (up @ along))
        across = unit(np.cross(along, up))
        span, depth = {"MCP": (9.8, 8.8), "PIP": (7.2, 6.3), "DIP": (5.8, 4.9)}[kind]
        scale = {"Little": 0.82, "Thumb": 1.13, "Ring": 0.95}.get(digit, 1)
        span *= scale
        depth *= scale
        gradients = []
        for bent in [False, True]:
            height = fold_field(kind, 221 + i * 17 + int(side == "L") * 499, bent)
            dy, dx = np.gradient(height, depth / 128, span / 128)
            gradients.append((dx, dy))
        joints.append((bone[:3, 3], across, along, up, span, depth, gradients))
    for row in range(0, h, 96):
        yy, xx = np.nonzero(faces[row : row + 96] >= 0)
        yy += row
        f = faces[yy, xx]
        valid = abs(det[f]) > 0.01
        f, yy, xx = f[valid], yy[valid], xx[valid]
        dx, dy = (np.column_stack((xx, yy)) - pixels[f, 0]).T
        u = np.clip((dx * ub[f, 1] - dy * ub[f, 0]) / det[f], 0, 1)
        v = np.clip((dy * ua[f, 0] - dx * ua[f, 1]) / det[f], 0, 1 - u)
        bary = np.column_stack((1 - u - v, u, v))
        p = np.einsum("ij,ijk->ik", bary, pts[f])
        n = unit(np.einsum("ij,ijk->ik", bary, normals[f]))
        for k, (center, across, along, up, span, depth, grads) in enumerate(joints):
            d = (p - center) * 1000
            sel = np.flatnonzero((np.sum(d * d, axis=1) < 21**2) & ((n @ up) > 0.035))
            if not sel.size:
                continue
            local = d[sel]
            x, y = (local @ across) / span, (local @ along) / depth
            weight = (
                ramp((1.36 - abs(x)) / 0.36)
                * ramp((1.48 - abs(y)) / 0.44)
                * ramp((n[sel] @ up - 0.035) / 0.46)
                * ramp((local @ up + 1.6) / 3.8)
            )
            keep = weight > 0.001
            sel, x, y, weight = sel[keep], x[keep], y[keep], weight[keep, None]
            Y, X = yy[sel], xx[sel]
            T = unit(
                tangent[f[sel]]
                - n[sel] * np.sum(tangent[f[sel]] * n[sel], axis=1)[:, None]
            )
            B = np.cross(n[sel], T) * sign[f[sel], None]
            for tex, (gx, gy) in zip((neutral, flex), grads):
                slope = (
                    sample(gx, x, y)[:, None] * across
                    + sample(gy, x, y)[:, None] * along
                )
                old = tex[Y, X].astype(float) / 127.5 - 1
                old_slope = old[:, :2] / np.maximum(old[:, 2:], 0.40)
                # glTF normal maps use +Y along increasing texture V.
                new_slope = -np.column_stack(
                    (np.sum(slope * T, axis=1), np.sum(slope * B, axis=1))
                )
                result = old_slope * (1 - 0.975 * weight) + new_slope * weight
                tex[Y, X] = np.round(
                    127.5 * (unit(np.column_stack((result, np.ones(len(sel))))) + 1)
                )
            albedo[Y, X] = np.clip(
                albedo[Y, X] + 0.85 * weight * old_pigment[Y, X, None], 0, 255
            ).round()
            masks[k // 3][Y, X, k % 3] = np.rint(weight[:, 0] * 255)
    stem = f"natural3-{side.lower()}"
    # The legacy flex map also supports palmar flexion. Retain those mask samples.
    for i, original in enumerate(spec["wrinkle"]["maskTextures"]):
        path = f"{stem}-mask-{i}.png"
        image = Image.fromarray(masks[i]).resize((1024, 1024), Image.Resampling.LANCZOS)
        merged = np.maximum(
            np.asarray(image), np.asarray(Image.open(ROOT / original).convert("RGB"))
        )
        Image.fromarray(merged).save(ROOT / path)
        spec["wrinkle"]["maskTextures"][i] = path
    spec["wrinkle"].update(
        flexedNormal=f"{stem}-flex.png",
        neutralNormal="embedded glTF normal texture",
        restCreasesAlwaysVisible=False,
    )
    (ROOT / spec["wrinkle"]["flexedNormal"]).write_bytes(encode(flex))
    print(side, "baked", len(joints), "independent dorsal fields", flush=True)
    return {index: encode(im) for index, im in zip(views, (neutral, albedo))}


def main():
    source = ROOT / "hands-natural2.glb"
    doc, access = read_glb(source)
    raw = source.read_bytes()
    binary = raw[28 + struct.unpack_from("<I", raw, 12)[0] :]
    rig = json.loads((ROOT / "hands-natural2.rig.json").read_text())
    replacements = {}
    for skin in doc["skins"]:
        replacements.update(bake(doc, access, binary, rig, skin))
    blob = bytearray()
    for i, view in enumerate(doc["bufferViews"]):
        start = view.get("byteOffset", 0)
        data = replacements.get(i, binary[start : start + view["byteLength"]])
        blob.extend(bytes(-len(blob) % 4))
        view.update(byteOffset=len(blob), byteLength=len(data))
        blob.extend(data)
    doc["buffers"][0]["byteLength"] = len(blob)
    blob.extend(bytes(-len(blob) % 4))
    header = json.dumps(doc, separators=(",", ":")).encode()
    header += b" " * (-len(header) % 4)
    (ROOT / "hands-natural3.glb").write_bytes(
        struct.pack(
            "<4sIII4s", b"glTF", 2, 28 + len(header) + len(blob), len(header), b"JSON"
        )
        + header
        + struct.pack("<I4s", len(blob), b"BIN\0")
        + blob
    )
    (ROOT / "hands-natural3.rig.json").write_text(
        json.dumps(rig, indent=2) + "\n", encoding="utf8"
    )


if __name__ == "__main__":
    main()
