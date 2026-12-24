"""Separate 0-lag check: interval sweep without feedback lists, U logger or A1 features."""
import csv
import io
import json
from collections import Counter
from heapq import heappop, heappush
from zipfile import ZipFile
from au import NS, require


def verify_age(folder, outputs):
    expected = {(r["host"], r["policy"], r["scene"], int(r["rep"])): r
                for r in csv.DictReader(io.StringIO(outputs["trials.csv"])) if r["lag_ms"] == "0"}
    result = Counter()
    for name in sorted(json.loads(outputs["inputs.json"])):
        host = name.split("_")[1]
        with ZipFile(folder / name) as z, z.open("slot02/raw/ledger.jsonl") as stream:
            for line in stream:
                g = json.loads(line)
                s = g["spec"]
                old = expected.pop((host, s["policy"], s["scenario"], s["rep"]))
                live, future, seen = {}, [], set()
                z0 = Counter()
                for i, r in enumerate(g["rows"]):
                    while future and future[0][0] <= r["cut"]:
                        _, k = heappop(future)
                        q = live.pop(k)
                        seen.add((q["family"], q["version"], q["side"]))
                    f, v = r["family"], r["version"]
                    predicted = [3072 if (f, v, j) in seen or (v == 0 and f%2 == j) else 2048
                                 for j in (0, 1)]
                    require(predicted == r["hits"], "independent directory")
                    if 30*NS <= r["due"]-g["origin"] < 120*NS and predicted[0] == predicted[1]:
                        b = i % 2
                        byside = [[q for q in live.values() if q["side"] == j] for j in (b, 1-b)]
                        if len(byside[0]) == len(byside[1]):
                            unfinished = [[q for q in group if q["first"] >= r["cut"]] for group in byside]
                            half = len(unfinished[0])
                            if half and half == len(unfinished[1]):
                                amounts = [sum(q["miss"] for q in group) for group in unfinished]
                                if amounts[0] > amounts[1]:
                                    z0["change"] += 1
                                    for field in ("cut", "start"):
                                        # Equal cardinalities, compare sums of timestamps directly.
                                        newer = sum(q[field] for q in unfinished[1]) > sum(q[field] for q in unfinished[0])
                                        z0[field] += newer
                                        z0[field+"_p_one"] += newer and half == 1
                    live[i] = dict(r, miss=r["size"]-predicted[r["side"]])
                    heappush(future, (r["published"], i))
                require(z0["change"] == int(old["change"]) and
                        z0["cut"] == int(old["smaller_work_younger"]), "age disagreement")
                for key, value in z0.items():
                    result[s["policy"]+"_"+key] += value
    require(not expected, "incomplete interval sweep")
    return dict(sorted(result.items()))
