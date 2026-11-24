# Pulls out the reusable data: piano/instrument audio (.fsb) and every code name (classes, methods, fields).
import os, struct, glob
from export_layout import read, D
os.makedirs("extracted/audio", exist_ok=True)
n = 0
for p in sorted(glob.glob(D+"/*.assets")):
    b, e, objs = read(p)
    base = os.path.basename(p)
    for pid,(c,off,sz) in objs.items():
        if c != 83: continue
        blob = b[off:off+sz]
        l = struct.unpack_from(e+"i", blob, 0)[0]; name = blob[4:4+l].decode("utf8","replace")
        i = blob.rfind(b".resource")
        if i < 0: i = blob.rfind(b".resS")
        if i < 0: continue
        o = blob.rfind(struct.pack(e+"i", i + (9 if blob[i:i+9]==b".resource" else 5) - blob.rfind(b"/",0,i) - 1 if False else 0), 0, i)  # placeholder, replaced below
        # source string: find its length prefix by scanning back for a plausible i32
        for ln in range(5, 80):
            s = i + (9 if blob[i:i+9]==b".resource" else 5) - ln
            if s >= 4 and struct.unpack_from(e+"i", blob, s-4)[0] == ln:
                src = blob[s:s+ln].decode(); o = (s+ln+3)&~3
                offs, size = struct.unpack_from(e+"qq", blob, o)
                data = open(os.path.join(D, os.path.basename(src)),"rb").read()[offs:offs+size]
                safe = "".join(ch if ch.isalnum() or ch in "-_#()." else "_" for ch in name)
                open(f"extracted/audio/{base}__{pid}__{safe}.fsb","wb").write(data); n += 1
                break
print("audio clips written:", n)
m = open(D+"/il2cpp_data/Metadata/global-metadata.dat","rb").read()
so, ss = struct.unpack_from("<ii", m, 24)
names = sorted(set(m[so:so+ss].split(b"\0")))
open("extracted/code_names.txt","wb").write(b"\n".join(x for x in names if x))
print("code names:", len(names))
