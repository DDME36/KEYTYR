# Lists every object (class, name, size) in every Unity data file -> inventory/<file>.csv, plus inventory/SUMMARY.csv
import os, csv, struct, glob
from export_layout import read, D
NAMED = {21:"Material",28:"Texture2D",43:"Mesh",49:"TextAsset",74:"AnimationClip",83:"AudioClip",91:"AnimatorController",128:"Font",213:"Sprite",115:"MonoScript",1:"GameObject",4:"Transform",224:"RectTransform",114:"MonoBehaviour"}
def name_of(b, e, cid, off):
    try:
        if cid == 1:
            k = struct.unpack_from(e+"i", b, off)[0]; o = off+4+12*k+4
        elif cid == 114:
            o = off+12+1+3+12            # gameobject, enabled(+pad), script ptr
        elif cid in (21,28,43,49,74,83,91,128,213,115):
            o = off
        else:
            return ""
        l = struct.unpack_from(e+"i", b, o)[0]
        return b[o+4:o+4+l].decode("utf8","replace") if 0 <= l < 300 else ""
    except Exception:
        return ""
os.makedirs("inventory", exist_ok=True)
summ = []
for p in sorted(glob.glob(D+"/level*")+glob.glob(D+"/*.assets")+[D+"/globalgamemanagers"]):
    if p.endswith(".resS"): continue
    n = os.path.basename(p)
    try: b, e, objs = read(p)
    except Exception as ex: print("skip", n, ex); continue
    cnt = {}
    with open(f"inventory/{n}.csv","w",newline="",encoding="utf8") as fh:
        w = csv.writer(fh); w.writerow(["path_id","class_id","class","name","size_bytes"])
        for pid,(c,off,sz) in objs.items():
            w.writerow([pid,c,NAMED.get(c,""),name_of(b,e,c,off),sz]); cnt[c]=cnt.get(c,0)+1
    summ.append((n,len(objs),os.path.getsize(p),dict(sorted(cnt.items(),key=lambda x:-x[1])[:6])))
    print(n,len(objs))
with open("inventory/SUMMARY.csv","w",newline="",encoding="utf8") as fh:
    w = csv.writer(fh); w.writerow(["file","objects","file_bytes","top_class_ids"]); w.writerows(summ)
