"""Pair complete schedules, never match on a realized post-routing subgroup."""
from collections import Counter, defaultdict
from itertools import permutations
from random import Random
from statistics import fmean

from au import FIVE, SIX, SINGLE, design, orders, quantile, replay, require

PRIMARY = (("A1", "A1T"), ("U", "A1"))
AUX = ("p99_ms", "capped_ms", "rps", "slo", "mean_hit", "decision_p99_us", "first_publish_p99_ms")


def fixture_plan(arms):
    """IDs only for offline verification. No valid service namespaces or server launch path."""
    require(arms in (FIVE, SIX, (SINGLE,)), "fixture arm set")
    out = []
    for lab in ("A", "B"):
        rng = Random("A1-U/fixtures/" + lab + str(len(arms)))
        seq = {sc: orders(arms, rng) for sc in design.SCENARIOS}
        reps = 4 if arms == (SINGLE,) else len(next(iter(seq.values())))
        for rep in range(reps):
            seed = 1000*len(arms) + 100*(lab == "B") + rep + 1
            for scene in rng.sample(design.SCENARIOS, 3):
                for policy in (arms if arms == (SINGLE,) else seq[scene][rep]):
                    out.append(dict(stage="A1-U", host=lab, rep=rep, scenario=scene, load=70,
                                    policy=policy, seed=seed, trial=len(out),
                                    namespace=f"local-{len(arms)}-{len(out)}"))
    return out


def check_plan(plan, arms, *, synthetic):
    require(arms in (FIVE, SIX, (SINGLE,)), "arm set")
    k = len(arms)
    require(len({(s["host"], s["namespace"]) for s in plan}) == len(plan), "prefix reuse")
    require(all(s["host"] in ("A", "B") and s["stage"] == "A1-U" and s["load"] == 70
                and s["scenario"] in design.SCENARIOS and type(s["seed"]) is int
                and (str(s["namespace"]).startswith("local-") if synthetic else
                     type(s["namespace"]) is int and 0 <= s["namespace"] < 3000)
                for s in plan), "scope or source")
    seeds, sizes = set(), set()
    for lab in ("A", "B"):
        items = [s for s in plan if s["host"] == lab]
        n = len({s["rep"] for s in items})
        sizes.add(n)
        require(n > 0 and len(items) == 3*k*n and
                len({s["trial"] for s in items}) == len(items), "replications")
        for rep in range(n):
            subset = {s["seed"] for s in items if s["rep"] == rep}
            require(len(subset) == 1 and not (subset & seeds), "unpaired or reused seed")
            seeds |= subset
        for sc in design.SCENARIOS:
            periods, adjacent = Counter(), Counter()
            for rep in range(n):
                g = [s for s in items if (s["rep"], s["scenario"]) == (rep, sc)]
                names = [s["policy"] for s in g]
                require(sorted(names) == sorted(arms) and
                        [s["trial"] for s in g] == list(range(g[0]["trial"], g[0]["trial"]+k)),
                        "missing/duplicate arm or order")
                periods.update(enumerate(names))
                adjacent.update(zip(names, names[1:]))
            require(len(periods) == k*k and set(periods.values()) == {n//k} and
                    set(adjacent) == set(permutations(arms, 2)) and
                    all(v*k == n for v in adjacent.values()), "unbalanced design")
    require(len(sizes) == 1, "unbalanced hosts")


def interval(pairs):
    """Within-host resampling of whole, scene-averaged paired repetition blocks."""
    if not pairs or any(v is None for v in pairs.values()):
        return dict(estimate=None, lower=None, upper=None)
    strata = [[v for (lab, _), v in sorted(pairs.items()) if lab == host] for host in ("A", "B")]
    require(min(map(len, strata)) >= 2, "insufficient paired blocks")
    rng = Random(2401)
    draws = []
    for _ in range(16_000):
        draws.append(fmean(fmean(rng.choices(s, k=len(s))) for s in strata))
    return dict(estimate=fmean(map(fmean, strata)), lower=quantile(draws, .0125),
                upper=quantile(draws, .9875))


def averaged(x):
    return None if None in x else fmean(x)


def analyze(logs, plan, arms, rates, profiles, *, synthetic=False):
    """The plan and per-host rates are external to the journals. Reject partial pair sets."""
    check_plan(plan, arms, synthetic=synthetic)
    groups, trials = defaultdict(dict), []
    for spec, log in zip(plan, logs, strict=True):
        h = spec["host"]
        result = replay(log, spec, rates[h], profiles[h, 8], synthetic=synthetic)
        trials.append(result)
        groups[h, spec["rep"], spec["scenario"]][spec["policy"]] = result
    for g in groups.values():
        require(set(g) == set(arms) and len({r["offered"] for r in g.values()}) == 1, "pairing")
    failed = sum(r["failed"] for r in trials)
    warm_failed = sum(r["warm_failed"] for r in trials)
    out = dict(synthetic=synthetic, failed=failed, warm_failed=warm_failed, trials=trials,
               pairs=len(groups), performance_claim_allowed=False)
    if arms == (SINGLE,):
        records = [r["window"] for r in trials]
        out["not_triggered"] = sum(not x["triggered"] for x in records)
        out["short_window"] = sum(x["triggered"] and x["horizon"] < 32 for x in records)
        out["assignments"] = [sum(x["assignment"] == a for x in records) for a in (0, 1)]
        # Assignment arms are not same-trace pairs. Retain missing/short and failure flags.
        for field in ("target_ms", "follow_ms", "total_ms", "capped_target_ms",
                      "capped_follow_ms", "capped_total_ms"):
            cells = []
            for arm in (0, 1):
                v = [x[field] for x in records if x["assignment"] == arm]
                values = [t for t in v if t is not None]
                cells.append(dict(n=len(values), missing=len(v)-len(values),
                                  mean=fmean(values) if values else None))
            valid = all(c["n"] and not c["missing"] for c in cells)
            out[field] = dict(cells=cells, A1_minus_U=cells[0]["mean"]-cells[1]["mean"] if valid else None)
        return out
    out["contrasts"] = {}
    comparisons = PRIMARY + (("A1T", "U"), ("S", "A1"), ("H", "A1"))
    if "short_split" in arms:
        comparisons += (("short_split", "A1"),)
    for left, right in comparisons:
        entry = {}
        for field in ("mean_ms", *AUX):
            chunks = defaultdict(list)
            for (h, rep, _), group in groups.items():
                a, b = group[left][field], group[right][field]
                chunks[h, rep].append(None if a is None or b is None else a-b)
            require(all(len(v) == 3 for v in chunks.values()), "incomplete scenes")
            blocks = {k: averaged(v) for k, v in chunks.items()}
            if field == "mean_ms" and (left, right) in PRIMARY:
                entry[field] = interval(blocks)
                entry["blocks"] = [dict(host=h, rep=r, diff_ms=v) for (h, r), v in sorted(blocks.items())]
            else:
                entry[field] = averaged(list(blocks.values()))
        out["contrasts"][left+"-"+right] = entry
    # No automated acceptance. A failed request must be visible even when the mean exists.
    out["clean_for_review"] = not (synthetic or failed or warm_failed)
    return out
