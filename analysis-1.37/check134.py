"""Check whether a better directory changed selected hits in experiment 1.34."""
from pathlib import Path
from collections import defaultdict
from statistics import fmean
import csv
import json
import sys
import zipfile

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("D:/klpm-results")
out = Path(__file__).resolve().parent
runs = defaultdict(dict)
for host in "AB":
    path, = root.glob(f"study136_{host}_*_summary.zip")
    with zipfile.ZipFile(path) as z, z.open("slot01/raw/ledger.jsonl") as f:
        for log in map(json.loads, f):
            spec = log["spec"]
            assert spec["stage"] == 134
            start = log["warm"] * 10**9
            stop = start + log["measure"] * 10**9
            for row in log["rows"]:
                time = row["due"] - log["origin"]
                if start <= time < stop:
                    assert row["status"] == "ok"
                    key = (host, spec["rep"], spec["seed"], row["i"], time, row["size"], row["version"], row["family"])
                    assert spec["policy"] not in runs[key]
                    runs[key][spec["policy"]] = row
assert len(runs) == 6048 and all(len(r) == 6 for r in runs.values())
results = []
for history in ("zero", "bayes"):
    left = "static_" + history
    right = "dyn_" + history
    pairs = [(g[left], g[right]) for g in runs.values()]
    assert all(a["hit"] == b["hit"] == 3072 for a, b in pairs)
    result = dict(history=history, n=len(pairs),
                  same_hit=sum(a["hit"] == b["hit"] for a, b in pairs),
                  same_side=sum(a["side"] == b["side"] for a, b in pairs),
                  both_follow_own_shortest=sum(a["side"] == a["shortest"] and b["side"] == b["shortest"]
                                               for a, b in pairs))
    for i, policy in enumerate(("static", "dynamic")):
        rows = [p[i] for p in pairs]
        result[policy+"_mean_hit"] = fmean(r["hit"] for r in rows)
        result[policy+"_mae"] = fmean(abs(r["hit"] - r["predicted"]) for r in rows)
        result[policy+"_ttft_ms"] = fmean((r["first"] - r["due"])/1e6 for r in rows)
        result[policy+"_busier_fraction"] = fmean(r["q"][r["side"]] > min(r["q"]) for r in rows)
    results.append(result)
with (out / "directory134.csv").open("w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(results[0]))
    w.writeheader()
    w.writerows(results)
print(*results, sep="\n")
