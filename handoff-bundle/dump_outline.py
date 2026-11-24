# Writes class/field/method name outlines for the app's own code (Assembly-CSharp) from IL2CPP metadata v27. Names only, no types or logic.
import struct
m = open("Concert Creator_Data/il2cpp_data/Metadata/global-metadata.dat","rb").read()
H = struct.unpack_from("<%di" % 60, m, 0)
off = lambda i: (H[i], H[i+1])
so,_ = off(6)
def S(i): return m[so+i:m.index(b"\0",so+i)].decode("utf8","replace")
meth_o,meth_s = off(12); par_o,_ = off(22); fld_o,_ = off(24); td_o,td_s = off(40); im_o,im_s = off(42)
assert S(struct.unpack_from("<i",m,im_o)[0]).endswith(".dll"), "header layout differs"
# images
img = {}
for k in range(im_s//40):
    n,_,ts,tc = struct.unpack_from("<iiii",m,im_o+k*40); img[S(n)] = (ts,tc)
ts,tc = img["Assembly-CSharp.dll"]
out = []
for t in range(ts, ts+tc):
    v = struct.unpack_from("<16i8H2I", m, td_o+t*0x58)
    name, ns = S(v[0]), S(v[1]); fs, ms = v[8], v[9]; mc, pc, fc = v[16], v[17], v[18]
    out.append(f"\n{'%s.'%ns if ns else ''}{name}")
    for f in range(fs, fs+fc):
        out.append("  field  " + S(struct.unpack_from("<i",m,fld_o+f*12)[0]))
    for k in range(ms, ms+mc):
        mn,_,_,ps,_,_,_,_,_,pcnt = struct.unpack_from("<6i4H",m,meth_o+k*32) if False else (None,)*10
        r = struct.unpack_from("<6i4H", m, meth_o+k*32)
        ps_, pn = r[3], r[9]
        args = ", ".join(S(struct.unpack_from("<i",m,par_o+(ps_+j)*12)[0]) for j in range(pn))
        out.append(f"  method {S(r[0])}({args})")
open("extracted/assembly_csharp_outline.txt","w",encoding="utf8").write("\n".join(out))
print(tc, "types")
