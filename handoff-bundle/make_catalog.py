# Groups extracted files by keyword in their names -> extracted/CATALOG.md
import os, re, collections
cats = [("Character/body","cc_base|body|head|hair|eye|skin|shirt|dress|suit|shoe|face|teeth|tongue"),("Piano","piano|key|damper|hammer|string|pedal|soundboard|lid"),("Stage/room","floor|wall|ceiling|door|carpet|sofa|seat|stage|curtain|window|light|lamp|vase|chair"),("UI","button|icon|ui|panel|logo|arrow|slider|font|canvas|cursor"),("Sky/environment","sky|cloud|star|moon|sun|tree|grass|mountain|ground")]
rows = collections.defaultdict(lambda: collections.defaultdict(list))
for t in ("Texture2D","Mesh","AnimationClip","TextAsset"):
    for r,_,fs in os.walk(f"extracted/{t}"):
        for f in fs:
            n = re.sub(r"^\d+_","",os.path.splitext(f)[0]); low = n.lower()
            c = next((c for c,k in cats if re.search(k,low)),"Other")
            rows[c][t].append(os.path.join(r,f).replace("\\","/"))
with open("extracted/CATALOG.md","w",encoding="utf8") as o:
    o.write("# Catalog of extracted files (grouped by words in the file name; a guess)\n\n")
    for c in [x for x,_ in cats]+["Other"]:
        o.write(f"## {c}\n")
        for t,fs in rows[c].items():
            o.write(f"- {t}: {len(fs)} files, e.g. " + ", ".join(os.path.basename(x) for x in sorted(fs)[:5]) + "\n")
    o.write("\nAudio: extracted/audio (239 .fsb note samples). Positions: layout-export. All objects: inventory. Code names: extracted/code_names.txt\n")
print(open("extracted/CATALOG.md",encoding="utf8").read()[:1500])
