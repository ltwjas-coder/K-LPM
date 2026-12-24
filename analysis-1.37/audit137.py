"""Read-only KLPM 1.37 audit. Python 3.10+. Pass the source folder as argv[1]."""
import csv
import json
import math
import random
import sys
import zipfile
from collections import defaultdict
from pathlib import Path
from statistics import fmean

SOURCE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("D:/klpm-results")
OUT = Path(__file__).resolve().parent
A, B = 1371, 1372
SCENES = ("poisson_fixed", "poisson_mix", "burst_mix")
REPS = {A: 8, B: 20}
POLICIES = {A: ("guard_bayes", "idle_only", "busy_only", "rotate", "split", "shortest"),
            B: ("guard_bayes", "split", "shortest")}
COMPARISONS = {A: (("split", "rotate"), ("idle_only", "guard_bayes")),
               B: (("split", "shortest"), ("split", "guard_bayes"))}


def write(name, rows):
    with (OUT / name).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def single(pattern):
    (path,) = SOURCE.glob(pattern)
    return path


def summarize(log):
    assert (log["warm"], log["measure"], log["spec"]["load"]) == (30, 90, 70)
    start = log["origin"] + 30 * 10**9
    stop = start + 90 * 10**9
    previous = []
    records = []
    for r in log["rows"]:
        assert r["status"] == "ok" and r["tokens"] == 16
        previous = [p for p in previous if p["published"] > r["cut"]]
        j = r["side"]
        other = 1 - j
        q = r["q"]
        assert q == [sum(p["side"] == side for p in previous) for side in (0, 1)]
        # Client observation only. Does not identify GPU scheduling or prefill time.
        before_first = sum(p["side"] == j and p["first"] > r["cut"] for p in previous)
        previous.append(r)
        if not start <= r["due"] < stop:
            continue
        trajectory = (r["i"], r["family"], r["version"], r["size"], r["due"] - log["origin"])
        metrics = dict(mean_ms=(r["first"] - r["due"]) / 1e6,
                       mean_hit=r["hit"], cache_mae=abs(r["hit"] - r["predicted"]),
                       uncached=r["size"] - r["hit"], decision_us=r["decision_ns"]/1000,
                       dispatch_ms=(r["start"] - r["due"])/1e6,
                       busy_fraction=q[j] > q[other], chosen_pending=q[j],
                       chosen_before_first=before_first, any_before_first=before_first > 0,
                       equal_busy=q[j] == q[other] > 0,
                       busy_costly=q[j] == q[other] > 0 and r["simple"][j] > r["simple"][other],
                       idle_diff=sum(q) == 0 and r["hits"][j] != r["hits"][other],
                       idle_low=sum(q) == 0 and r["hits"][j] < r["hits"][other])
        records.append((trajectory, metrics, (sum(q) == 0, tuple(r["hits"]), j)))
    ttfts = sorted(r["mean_ms"] for _, r, _ in records)
    n = len(records)
    totals = {"offered", "idle_diff", "idle_low", "equal_busy", "busy_costly"}
    summary = {k: (sum if k in totals else fmean)(m[k] for _, m, _ in records)
               for k in records[0][1]}
    summary.update(offered=n, p99_ms=ttfts[math.ceil(.99*n) - 1],
                   slo_fraction=fmean(x <= 2000 for x in ttfts),
                   rps=sum(start <= r["end"] < stop for r in log["rows"]) / 90)
    return records, summary, totals


def compare(left, right):
    # Within each pair of trials, assign equal weight to all planned arrivals.
    groups = defaultdict(list)
    for (trace, x, sx), (other, y, sy) in zip(left, right, strict=True):
        assert trace == other
        diff = (x["mean_ms"] - y["mean_ms"], x["mean_hit"] - y["mean_hit"])
        for k in ("mean_hit", "chosen_before_first"):
            label = "higher" if x[k] > y[k] else "lower" if x[k] < y[k] else "equal"
            groups[k, label].append(diff)
        # Both runs show two idle replicas, same unequal predicted hits, opposite actions.
        # The runs may still have different cache contents and completion histories.
        matched = sx[0] and sy[0] and sx[1] == sy[1] and sx[1][0] != sx[1][1] and sx[2] != sy[2]
        if matched:
            assert sx[1][sx[2]] > sy[1][sy[2]]
        groups["idle_disagreement", "yes" if matched else "other"].append(diff)
    parts = {}
    for k in ("mean_hit", "chosen_before_first", "idle_disagreement"):
        for label in (("yes", "other") if k == "idle_disagreement" else ("higher", "equal", "lower")):
            diffs = groups[k, label]
            parts[k, label] = dict(n=len(diffs), fraction=len(diffs)/len(left),
                                   faster=sum(t<0 for t,h in diffs), higher_hit=sum(h>0 for t,h in diffs),
                                   hit_change=math.fsum(h for t,h in diffs)/len(left),
                                   contribution_ms=math.fsum(t for t,h in diffs)/len(left))
    return parts


def interval(blocks):
    # Same resampling plan as the four predeclared B comparisons in stats137.py.
    rng = random.Random(1372026)
    a, b = ([blocks[h, i] for i in range(20)] for h in "AB")
    draws = sorted((sum(rng.choices(a, k=20))+sum(rng.choices(b, k=20)))/40
                   for _ in range(16000))
    return draws[99], draws[-101]


def main():
    report = single("tie137_report_*/trials.csv").parent
    with (report / "trials.csv").open(encoding="utf-8-sig") as f:
        ref = {(r["host"], int(r["stage"]), int(r["rep"]), r["scenario"], r["policy"]): r
               for r in csv.DictReader(f)}
    with (report / "contrasts.csv").open(encoding="utf-8-sig") as f:
        tests = [r for r in csv.DictReader(f) if r["primary"] == "True"]
    rounds, pairs = {}, {}
    for host in "AB":
        with zipfile.ZipFile(single(f"tie137_{host}_*_summary.zip")) as z:
            for stage in (A, B):
                pending = defaultdict(dict)
                with z.open(f"slot0{stage % 10}/raw/ledger.jsonl") as f:
                    for line in f:
                        log = json.loads(line)
                        spec = log["spec"]
                        key = (host, stage, spec["rep"], spec["scenario"])
                        pol = spec["policy"]
                        idx = key + (pol,)
                        assert spec["stage"] == stage and idx not in rounds
                        data, stats, totals = summarize(log)
                        assert int(ref[idx]["seed"]) == spec["seed"]
                        for name, value in stats.items():
                            if name in ref[idx]:
                                assert abs(value - float(ref[idx][name])) < 1e-7, (idx, name)
                        rounds[idx] = stats
                        pending[key][pol] = data
                        if len(pending[key]) == len(POLICIES[stage]):
                            group = pending.pop(key)
                            for x, y in COMPARISONS[stage]:
                                pairs[key + (x, y)] = compare(group[x], group[y])
                assert not pending
    summary, splits, blocks_out = [], [], []
    for stage in (A, B):
        for scene in ("equal_mix", *SCENES):
            scenes = SCENES if scene == "equal_mix" else (scene,)
            keys = [(h, stage, rep, sc) for h in "AB" for rep in range(REPS[stage]) for sc in scenes]
            for pol in POLICIES[stage]:
                rows = [rounds[key + (pol,)] for key in keys]
                row = {k: (sum if k in totals else fmean)(v[k] for v in rows) for k in rows[0]}
                summary.append(dict(stage=stage, scenario=scene, policy=pol, trials=len(rows), **row))
            for x, y in COMPARISONS[stage]:
                groups = [pairs[key + (x, y)] for key in keys]
                delta = fmean(rounds[k + (x,)]["mean_ms"] - rounds[k + (y,)]["mean_ms"] for k in keys)
                for field, label in groups[0]:
                    data = [g[field, label] for g in groups]
                    share = fmean(p["fraction"] for p in data)
                    contribution = fmean(p["contribution_ms"] for p in data)
                    splits.append(dict(stage=stage, scenario=scene, left=x, right=y, field=field,
                                       left_vs_right=label, count=sum(p["n"] for p in data),
                                       fraction=share, mean_delta_ms=contribution/share if share else "",
                                       faster_count=sum(p["faster"] for p in data),
                                       higher_hit_count=sum(p["higher_hit"] for p in data),
                                       mean_delta_hit=fmean(p["hit_change"] for p in data)/share if share else "",
                                       contribution_ms=contribution, total_delta_ms=delta))
                for subset in (splits[-8:-5], splits[-5:-2], splits[-2:]):
                    assert abs(sum(v["contribution_ms"] for v in subset)-delta) < 1e-7
    assert len(tests) == 4
    for test in tests:
        base, metric = test["baseline"], test["metric"]
        factor, name = (1.02, "p99_ms") if metric == "p99_margin_ms" else (1., "mean_ms")
        values = {}
        for h in "AB":
            for rep in range(20):
                keys = [(h, B, rep, sc) for sc in SCENES]
                def mean(pol, field):
                    return fmean(rounds[k + (pol,)][field] for k in keys)
                values[h, rep] = factor * mean(base, name) - mean("split", name)
                if name == "mean_ms":
                    ds = {f"split_minus_{field}": mean("split", field) - mean(base, field)
                          for field in ("mean_ms", "mean_hit", "cache_mae", "chosen_before_first")}
                    blocks_out.append(dict(host=h, rep=rep, baseline=base, **ds))
        estimate = fmean(values.values())
        low, high = interval(values)
        for field, value in zip(("estimate_ms", "low_ms", "high_ms"), (estimate, low, high)):
            assert abs(value-float(test[field])) < 1e-7
        print(base, metric, estimate, low, high)
    assert len(rounds) == 648
    write("policies.csv", summary)
    write("decomposition.csv", splits)
    write("blocks.csv", blocks_out)
    print(f"Verified {len(rounds)} trials and {sum(x['offered'] for x in rounds.values())} scored requests.")


if __name__ == "__main__":
    main()
