# Dumps each scene's object positions (Transform/RectTransform) to layout-export/<scene>.csv
import struct, sys, os, csv
D = "Concert Creator_Data"
def read(path):
    b = open(path, "rb").read()
    be = lambda o, n: int.from_bytes(b[o:o+n], "big")
    ver = be(8, 4)
    assert ver >= 22
    data_off = be(40, 8) if False else None
    # v22 header: 4 legacy u32, endian+3, then metadata_size u32, file_size i64, data_offset i64, unknown i64
    data_off = be(32, 8)
    o = 48
    e = "<" if b[16] == 0 else ">"
    p = b.index(b"\0", o); o = p + 1          # unity version
    o += 4                                     # platform
    o += 1                                     # type tree enabled (false here)
    n = struct.unpack_from(e+"i", b, o)[0]; o += 4
    types = []
    for _ in range(n):
        cid = struct.unpack_from(e+"i", b, o)[0]; o += 4 + 1 + 2
        if cid == 114: o += 16
        o += 16
        types.append(cid)                      # (no type tree, so no dependency list for non-ref types)
        # v21+: type dependencies array only present when has type tree
    cnt = struct.unpack_from(e+"i", b, o)[0]; o += 4
    objs = {}
    for _ in range(cnt):
        o = (o + 3) & ~3
        pid, bs, sz, ti = struct.unpack_from(e+"qqii", b, o)[0], struct.unpack_from(e+"q", b, o+8)[0], struct.unpack_from(e+"I", b, o+16)[0], struct.unpack_from(e+"i", b, o+20)[0]
        o += 24
        objs[pid] = (types[ti], data_off + bs, sz)
    return b, e, objs
def run(name):
    b, e, objs = read(os.path.join(D, name))
    f = lambda o, fmt: struct.unpack_from(e+fmt, b, o)
    names = {}
    for pid, (c, off, sz) in objs.items():
        if c == 1:
            k = f(off, "i")[0]; o = off + 4 + 12*k + 4
            l = f(o, "i")[0]; names[pid] = b[o+4:o+4+l].decode("utf8", "replace")
    tr = {}
    for pid, (c, off, sz) in objs.items():
        if c in (4, 224):
            go = f(off+4, "q")[0]
            r = f(off+12, "10f")
            k = f(off+52, "i")[0]
            father = f(off+56+12*k+4, "q")[0]
            extra = f(off+56+12*k+12, "10f") if c == 224 else [""]*10
            tr[pid] = (names.get(go, ""), father, r, extra, c)
    os.makedirs("layout-export", exist_ok=True)
    with open(f"layout-export/{name}.csv", "w", newline="", encoding="utf8") as fh:
        w = csv.writer(fh)
        w.writerow("id name parent_id kind rot_x rot_y rot_z rot_w pos_x pos_y pos_z scale_x scale_y scale_z anchor_min_x anchor_min_y anchor_max_x anchor_max_y anchored_x anchored_y size_w size_h pivot_x pivot_y".split())
        for pid, (n, fa, r, x, c) in tr.items():
            w.writerow([pid, n, fa, "ui" if c == 224 else "3d", *r, *x])
    print(name, len(tr))
if __name__ == "__main__":
  for n in ["level0","level1","level2","level3","level4"]:
    run(n)
