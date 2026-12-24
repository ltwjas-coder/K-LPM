"""Independent cross-check via logged fields, intersections, and prefix sums."""
from collections import Counter
from csv import DictReader
from itertools import accumulate
from pathlib import Path
import json
import sys
from zipfile import ZipFile


def eq(a, b):
    if a != b:
        raise ValueError((a, b))


def table(name):
    with (Path(__file__).parent / "evidence" / (name+".csv")).open(encoding="utf8") as f:
        return list(DictReader(f))


def read(root):
    for host in ("A", "B"):
        path, = root.glob("tie137_"+host+"_20261223_*_summary.zip")
        with ZipFile(path) as z, z.open("slot02/raw/ledger.jsonl") as f:
            for line in f:
                run = json.loads(line)
                s = run["spec"]
                if s["policy"] not in ("shortest","split"):
                    continue
                rows = [r for r in run["rows"] if 30*10**9 <= r["due"]-run["origin"] < 120*10**9]
                yield (host,str(s["seed"]),s["scenario"]),s["policy"],rows


def main(root):
    recorded = table("anchors")
    def key(r):
        return r["host"],r["seed"],r["scene"],int(r["i"])
    items = {(key(r),r["policy"]): r for r in recorded}
    eq(len(items),len(recorded))
    eligible = {"shortest":set(),"split":set()}
    for g,pol,rows in read(root):
        c = list(accumulate((r["first"]-r["due"] for r in rows),initial=0))
        later = {}
        for pos in reversed(range(len(rows))):
            r = rows[pos]
            f,v,i = (r[k] for k in ("family","version","i"))
            if sum(r["q"]) == 0 and r["byhit"] != r["shortest"]:
                k = g+(i,)
                eligible[pol].add(k)
                a = items.pop((k,pol))
                n = len(rows)-pos-1
                eq(n,int(a["future_n"]))
                eq(c[pos]-c[pos-32] if pos>=32 else None, int(a["prior32_ns"]) if a["prior32_ns"] else None)
                eq(c[pos+33]-c[pos+1] if n>=32 else None, int(a["future32_ns"]) if a["future32_ns"] else None)
                for h in (1,8,16,32,64):
                    for label,slot in (("family",f),("exact",(f,v))):
                        count = sum(idx<=pos+h for idx in later.get(slot,[]))
                        eq(str(count) if n>=h else "",a[label+str(h)])
                if (f,v) in later and later[f,v][-1]-pos <= 32:
                    idx = later[f,v][-1]
                    x = rows[idx]
                    eq((idx-pos,x["hit"],int(x["side"]==r["shortest"]),int(x["cut"]>r["published"])),
                       tuple(int(a[j]) for j in ("return_step","return_hit","return_to_low","return_after_done")))
                else:
                    eq(a["return_step"],"")
            for slot in (f,(f,v)):
                later.setdefault(slot,[]).append(pos)
    eq(len(items),0)
    pairs = table("paired")
    eq(len({key(r) for r in pairs}),len(pairs))
    eq(eligible["shortest"] & eligible["split"],{key(r) for r in pairs})
    eq(Counter(r["class_s_split"] for r in pairs), Counter(HH=248,LH=198,HL=73,LL=47,no_return=213,short=49))
    eq(sum(r["net_two_requests_tokens"]=="0" and r["class_s_split"]!="short" for r in pairs),120)
    eq(sum(r["class_s_split"]=="LL" and r["s_return_after_done"]==r["split_return_after_done"]=="1" for r in pairs),44)
    print("OK",len(recorded),"anchors",len(pairs),"paired",len(pairs)-49,"complete")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv)>1 else Path("D:/klpm-results"))
