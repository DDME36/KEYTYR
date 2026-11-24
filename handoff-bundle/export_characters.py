"""Exports every skinned mesh of level1 (character parts with bones and skin weights) as .glb into extracted/Characters/.
Geometry + skeleton + skin only (no materials). Unity is left-handed, glTF right-handed: x is mirrored everywhere.
The scene stores some rigs in a posed state, so the skeleton is rebuilt in BIND pose from the mesh's own bind matrices
(bone world = inverse(bind matrix)); parent links come from the scene hierarchy (skipping non-bone nodes).
Self-check: world(bone) * bind matrix must be identity for every bone."""
import UnityPy, json, struct, os, math
from UnityPy.helpers.MeshHelper import MeshHandler

OUT = "extracted/Characters"; os.makedirs(OUT, exist_ok=True)
env = UnityPy.load("Concert Creator_Data/level1")
TR = {x.path_id: x for x in env.objects if x.type.name == "Transform"}
FATHER = {}

def father(pid):
    if pid not in FATHER:
        t = TR[pid].read(); FATHER[pid] = (t.m_Father.path_id if t.m_Father else 0, t.m_GameObject.read().m_Name)
    return FATHER[pid]

def mul(a, b): return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]
def inv(M):
    A = [r[:] + [1.0 if i == j else 0.0 for j in range(4)] for i, r in enumerate(M)]
    for c in range(4):
        p = max(range(c, 4), key=lambda r: abs(A[r][c])); A[c], A[p] = A[p], A[c]; pv = A[c][c]
        A[c] = [x / pv for x in A[c]]
        for r in range(4):
            if r != c: f = A[r][c]; A[r] = [x - f * y for x, y in zip(A[r], A[c])]
    return [r[4:] for r in A]
def colmajor(M): return [M[r][c] for c in range(4) for r in range(4)]
def pad4(b): return b + b"\0" * (-len(b) % 4)

def export(smr):
    d = smr.read(); m = d.m_Mesh.read(); h = MeshHandler(m); h.process()
    if not h.m_BoneWeights or not d.m_Bones: return None
    bone_ids = [b.path_id for b in d.m_Bones]; assert all(bone_ids) and len(set(bone_ids)) == len(bone_ids), "null or repeated bone"
    nb = len(bone_ids); assert len(m.m_BindPose) == nb
    # bind matrices, mirrored x (conjugation by diag(-1,1,1,1)); bone world in bind pose = inverse of that
    IBM = []
    for bp in m.m_BindPose:
        M = [[getattr(bp, f"e{r}{c}") for c in range(4)] for r in range(4)]
        for r in range(4):
            for c in range(4):
                if (r == 0) != (c == 0): M[r][c] = -M[r][c]
        IBM.append(M)
    Wb = [inv(M) for M in IBM]; where = {p: i for i, p in enumerate(bone_ids)}
    # Mesh space is not always upright (some rigs lie on their back there). Rotate everything so the character stands, facing +z.
    R4 = [[1.0 if r == c else 0.0 for c in range(4)] for r in range(4)]
    nm = {father(p)[1]: i for p, i in where.items()}
    if all(k in nm for k in ("CC_Base_Pelvis", "CC_Base_Head", "CC_Base_L_Clavicle", "CC_Base_R_Clavicle")):
        P3 = lambda k: [Wb[nm[k]][r][3] for r in range(3)]
        sub = lambda a, b: [x - y for x, y in zip(a, b)]; dot = lambda a, b: sum(x * y for x, y in zip(a, b))
        nrm = lambda a: [x / math.sqrt(dot(a, a)) for x in a]
        cross = lambda a, b: [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
        up = nrm(sub(P3("CC_Base_Head"), P3("CC_Base_Pelvis"))); rt = sub(P3("CC_Base_R_Clavicle"), P3("CC_Base_L_Clavicle"))
        rt = nrm([x - dot(rt, up) * u for x, u in zip(rt, up)]); X = [-x for x in rt]; Z = cross(X, up)
        R4 = [X + [0.0], up + [0.0], Z + [0.0], [0.0, 0.0, 0.0, 1.0]]          # rows = new axes, so R4 maps mesh space to upright space
    R4i = [[R4[c][r] if r < 3 and c < 3 else (1.0 if r == c else 0.0) for c in range(4)] for r in range(4)]
    Wb = [mul(R4, w) for w in Wb]; IBM = [mul(M, R4i) for M in IBM]
    W = {p: Wb[i] for p, i in where.items()}                  # bind-pose world matrix of every known node
    # Scene ancestors that are not skinned bones (e.g. Upperarm, Forearm) are rebuilt as plain nodes from their twist/share-bone
    # children, whose rotation relative to them is not animated: world(v) = world(child) * inverse(local(child in v)).
    def local_in_scene(pid):
        t = TR[pid].read(); p, r, sc = t.m_LocalPosition, t.m_LocalRotation, t.m_LocalScale
        x, y, z, w = r.x, -r.y, -r.z, r.w; X, Y, Z = x + x, y + y, z + z
        R = [[1 - (y * Y + z * Z), x * Y - w * Z, x * Z + w * Y], [x * Y + w * Z, 1 - (x * X + z * Z), y * Z - w * X], [x * Z - w * Y, y * Z + w * X, 1 - (x * X + y * Y)]]
        s3 = (sc.x, sc.y, sc.z); t3 = (-p.x, p.y, p.z)
        return [[R[i][0] * s3[0], R[i][1] * s3[1], R[i][2] * s3[2], t3[i]] for i in range(3)] + [[0, 0, 0, 1]]
    kids = {}
    for pid in bone_ids: kids.setdefault(father(pid)[0], []).append(pid)
    virtual = []
    for pid in bone_ids:
        v = father(pid)[0]
        while v and v not in W and v not in virtual:
            cands = [c for c in kids.get(v, []) if c in W and ("Twist" in father(c)[1] or "Share" in father(c)[1])]
            if not cands: break
            Ws = [mul(W[c], inv(local_in_scene(c))) for c in cands]
            if max(abs(Ws[0][r][c] - o[r][c]) for o in Ws for r in range(4) for c in range(4)) > 1e-3: break   # children disagree: do not trust
            W[v] = Ws[0]; virtual.append(v); v = father(v)[0]; kids.setdefault(v, [])
            kids[v] = kids.get(v, [])
    def bone_parent(pid):
        f = father(pid)[0]
        while f and f not in W: f = father(f)[0]          # skip nodes we know nothing about
        return f
    order = bone_ids + virtual; idx = {p: i for i, p in enumerate(order)}
    nodes, roots, par = [], [], []
    for pid in order:
        f = bone_parent(pid); par.append(idx[f] if f else -1)
        nodes.append(dict(name=father(pid)[1] + ("" if pid in where else "_virtual"), matrix=colmajor(mul(inv(W[f]), W[pid]) if f else W[pid])))
    for i, f in enumerate(par):                          # second pass: a parent can come later in the list
        if f >= 0: nodes[f].setdefault("children", []).append(i)
        else: roots.append(i)
    # self-check: walk the exported chain and multiply by the bind matrix -> identity
    err = 0
    for j in range(nb):
        chain, k = [], j
        while k >= 0: chain.append(k); k = par[k]
        Wm = [[1.0 if r == c else 0.0 for c in range(4)] for r in range(4)]
        for k in reversed(chain):
            q = nodes[k]["matrix"]; Wm = mul(Wm, [[q[c * 4 + r] for c in range(4)] for r in range(4)])
        P = mul(Wm, IBM[j]); err = max(err, max(abs(P[r][c] - (1.0 if r == c else 0.0)) for r in range(4) for c in range(4)))
    # mesh data (x mirrored, winding flipped)
    V = h.m_Vertices; n = len(V)
    rot = lambda v: [sum(R4[i][k] * x for k, x in enumerate(v)) for i in range(3)]
    pos = [c for v in V for c in rot((-v[0], v[1], v[2]))]
    nor = [c for v in h.m_Normals for c in rot((-v[0], v[1], v[2]))] if h.m_Normals is not None and len(h.m_Normals) == n else None
    uv = [c for v in h.m_UV0 for c in (v[0], 1 - v[1])] if h.m_UV0 is not None and len(h.m_UV0) == n else None
    jt = [min(int(i), nb - 1) for q in h.m_BoneIndices for i in q]
    wt = [float(x) for q in h.m_BoneWeights for x in q]
    tris = []
    for sub in h.get_triangles():
        for a, b, c in sub: tris += [a, c, b]
    bin_, views, acc = b"", [], []
    def put(data, fmt, ctype, count, typ, target=None, extra=None):
        nonlocal bin_
        raw = pad4(struct.pack("<%d%s" % (len(data), fmt), *data)); off = len(bin_); bin_ += raw
        views.append(dict(buffer=0, byteOffset=off, byteLength=len(data) * struct.calcsize(fmt), **({"target": target} if target else {})))
        a = dict(bufferView=len(views) - 1, componentType=ctype, count=count, type=typ); a.update(extra or {}); acc.append(a); return len(acc) - 1
    xs = pos[0::3], pos[1::3], pos[2::3]
    attrs = {"POSITION": put(pos, "f", 5126, n, "VEC3", 34962, dict(min=[min(a) for a in xs], max=[max(a) for a in xs]))}
    if nor: attrs["NORMAL"] = put(nor, "f", 5126, n, "VEC3", 34962)
    if uv: attrs["TEXCOORD_0"] = put(uv, "f", 5126, n, "VEC2", 34962)
    attrs["JOINTS_0"] = put(jt, "H", 5123, n, "VEC4", 34962); attrs["WEIGHTS_0"] = put(wt, "f", 5126, n, "VEC4", 34962)
    ind = put(tris, "I", 5125, len(tris), "SCALAR", 34963); ib = put([x for M in IBM for x in colmajor(M)], "f", 5126, nb, "MAT4")
    nodes.append(dict(name=m.m_Name, mesh=0, skin=0))
    n_virtual = len(virtual)
    doc = dict(asset=dict(version="2.0", generator="export_characters.py"), scene=0, scenes=[dict(nodes=roots + [len(nodes) - 1])], nodes=nodes,
               meshes=[dict(name=m.m_Name, primitives=[dict(attributes=attrs, indices=ind)])],
               skins=[dict(joints=list(range(nb)), inverseBindMatrices=ib, skeleton=roots[0])],
               accessors=acc, bufferViews=views, buffers=[dict(byteLength=len(bin_))])
    js = json.dumps(doc).encode(); js += b" " * (-len(js) % 4)
    glb = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(bin_)) + struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(bin_), 0x004E4942) + bin_
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in m.m_Name)
    open(f"{OUT}/{smr.path_id}_{safe}.glb", "wb").write(glb)
    return m.m_Name, n, nb, err, n_virtual

ok = bad = 0
for o in env.objects:
    if o.type.name == "SkinnedMeshRenderer":
        try:
            r = export(o)
            if r:
                if o.path_id in (4315, 4317): print(r)
                assert r[3] < 1e-3, f"self-check failed {r}"; ok += 1
        except Exception as e:
            bad += 1; print("FAIL", o.path_id, repr(e)[:140])
print("exported", ok, "failed", bad)
