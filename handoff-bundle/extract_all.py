# Extracts textures (PNG), meshes (OBJ), text files and animation clips (JSON) from every Unity data file into extracted/
import UnityPy, os, glob, json, sys
D = "Concert Creator_Data"
out = "extracted"
files = sorted(glob.glob(D+"/level*")+glob.glob(D+"/*.assets")+[D+"/globalgamemanagers"])
files = [f for f in files if not f.endswith(".resS")]
safe = lambda s: "".join(c if c.isalnum() or c in "-_.()# " else "_" for c in s)[:80]
cnt = {}
for f in files:
    base = os.path.basename(f)
    env = UnityPy.load(f)
    for o in env.objects:
        t = o.type.name
        if t not in ("Texture2D","Mesh","TextAsset","AnimationClip"): continue
        try:
            d = o.read()
            name = safe(d.m_Name or "unnamed")
            p = f"{out}/{t}/{base}"; os.makedirs(p, exist_ok=True)
            fn = f"{p}/{o.path_id}_{name}"
            if t == "Texture2D": d.image.save(fn+".png")
            elif t == "Mesh": open(fn+".obj","w").write(d.export())
            elif t == "TextAsset": open(fn+".bin","wb").write(d.m_Script.encode("utf-8","surrogateescape") if isinstance(d.m_Script,str) else bytes(d.m_Script))
            else: json.dump(o.read_typetree(), open(fn+".json","w"), default=str)
            cnt[t] = cnt.get(t,0)+1
        except Exception as ex:
            cnt["fail_"+t] = cnt.get("fail_"+t,0)+1
    print(base, cnt, flush=True)
