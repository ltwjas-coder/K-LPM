"""Reproduce the four 1.37B tests from public, per-trial summaries, offline."""
import csv
from collections import Counter
from hashlib import sha256
from itertools import product
from math import isclose
from pathlib import Path
from random import Random
from statistics import fmean

ROOT = Path(__file__).resolve().parent
STUDY = ROOT / "shared/evidence/1.37"
SCENES = ("poisson_fixed", "poisson_mix", "burst_mix")
BLOCKS = list(product("AB", range(20)))
BASELINES = ("guard_bayes", "shortest")


def check(ok, context):
    if not ok:
        raise ValueError(context)


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def check_manifest():
    entries = (ROOT / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    for line in entries:
        digest, name = line.split("  ", 1)
        check(sha256((ROOT / name).read_bytes()).hexdigest() == digest, name)
    print(f"SHA-256 OK: {len(entries)} files")


def load_trials():
    records = rows(STUDY / "trials.csv")
    check(Counter(r["stage"] for r in records) == {"1371": 288, "1372": 360, "1373": 276},
          "Missing or extra trials in A/B/C")
    check(sum(int(r["offered"]) for r in records) == 470841, "Scored arrivals")
    check(all(r["completed"] == r["offered"] and float(r["failed_fraction"]) == 0
              for r in records), "Failed requests")
    data = {}
    for r in records:
        if r["stage"] != "1372":
            continue
        key = r["host"], int(r["rep"]), r["scenario"], r["policy"]
        check(key not in data and r["load"] == "70", key)
        data[key] = r
    policies = (*BASELINES, "split")
    for h, i in BLOCKS:
        for scene in SCENES:
            group = [data[h, i, scene, p] for p in policies]
            check(len({(r["seed"], r["offered"]) for r in group}) == 1, (h, i, scene))
    for p in policies:
        check(sum(int(r["offered"]) for r in data.values() if r["policy"] == p) == 62388, p)
    print("1.37 A/B/C: 924 trials, 470841 scored arrivals, 0 failures")
    print("1.37B: 40 paired blocks, 3 scenarios, 62388 scored arrivals per policy")
    return data


def interval(values):
    # Match audit137.py, including the order statistics of the original test.
    rng = Random(1372026)
    a, b = values[:20], values[20:]
    draws = sorted((sum(rng.choices(a, k=20)) + sum(rng.choices(b, k=20))) / 40
                   for _ in range(16000))
    return draws[99], draws[-101]


def main():
    check_manifest()
    data = load_trials()

    def means(policy, column):
        return [fmean(float(data[h, i, sc, policy][column]) for sc in SCENES)
                for h, i in BLOCKS]

    def difference(base, column, scale=1.0):
        return [scale * x - y for x, y in zip(means(base, column), means("split", column))]

    primary = [r for r in rows(STUDY / "contrasts.csv") if r["primary"] == "True"]
    expected = set(product(BASELINES, ("mean_ms", "p99_margin_ms")))
    for r in primary:
        base, metric = r["baseline"], r["metric"]
        expected.remove((base, metric))
        check((r["stage"], r["candidate"], r["level"], r["blocks"], r["seed"], r["draws"]) ==
              ("1372", "split", "0.9875", "40", "1372026", "16000"), "Contrast settings")
        values = (difference(base, "mean_ms") if metric == "mean_ms"
                  else difference(base, "p99_ms", 1.02))
        estimate = fmean(values)
        lo, hi = interval(values)
        for key, v in zip(("estimate_ms", "low_ms", "high_ms"), (estimate, lo, hi)):
            check(isclose(v, float(r[key]), rel_tol=0, abs_tol=1e-7), (base, metric, key))
        check(str(lo > 0) == r["passed"], (base, metric, "decision"))
        print(f"{base} vs split | {metric}: {estimate:+.3f} [{lo:+.3f}, {hi:+.3f}] ms")
    check(not expected, "Missing primary comparisons")

    # The README uses the opposite direction to show the added waiting time.
    hits = [-v for v in difference("shortest", "mean_hit")]
    delays = [-v for v in difference("shortest", "mean_ms")]
    saved = {(r["host"], int(r["rep"])): r for r in rows(ROOT / "analysis-1.37/blocks.csv")
             if r["baseline"] == "shortest"}
    for block, dh, dt in zip(BLOCKS, hits, delays):
        for k, x in (("split_minus_mean_hit", dh), ("split_minus_mean_ms", dt)):
            check(isclose(float(saved[block][k]), x, abs_tol=1e-7), (block, k))
    print(f"split - shortest: {fmean(hits):+.2f} tokens, {fmean(delays):+.3f} ms")
    print(f"More hits: {sum(x > 0 for x in hits)}/40 | Slower: {sum(x > 0 for x in delays)}/40")


if __name__ == "__main__":
    main()
