"""Balanced development templates and synthetic EVT trials. No machine reservations."""
from collections import Counter, defaultdict
from heapq import heappush, heappop
from itertools import permutations
from random import Random
from statistics import fmean

from a1 import ALL, CORE, NS, Trial, require
from audit import audit, design


def orders(arms, rng):
    """Williams sequences. For odd k use the reversed sequences as well."""
    k = len(arms)
    labels = list(arms)
    rng.shuffle(labels)
    offsets = [0] + [(j+1)//2 if j % 2 else k - j//2 for j in range(1, k)]
    out = [tuple(labels[(j + d) % k] for d in offsets) for j in range(k)]
    if k % 2:
        out += [s[::-1] for s in out]
    rng.shuffle(out)
    return out


def fixtures(arms):
    require(arms in (CORE, ALL), "arm set")
    out = []
    for host in ("A", "B"):
        rng = Random("A1-fixture-" + host)
        schedule = {sc: orders(arms, rng) for sc in design.SCENARIOS}
        for rep in range(len(next(iter(schedule.values())))):
            # Small local fixture IDs only. No token generation or real prefix range.
            seed = 1 + rep + 100 * (host == "B")
            for scene in rng.sample(design.SCENARIOS, 3):
                for arm in schedule[scene][rep]:
                    out.append(dict(host=host, stage="A1", scenario=scene, rep=rep, load=70,
                                    policy=arm, trial=len(out), seed=seed,
                                    namespace=f"fixture-{len(arms)}-{len(out)}"))
    return out


def check_schedule(specs, arms):
    require(arms in (CORE, ALL), "arm set")
    n = len(arms)
    reps = n if n % 2 == 0 else 2 * n
    require(len(specs) == 2 * reps * 3 * n and
            len({(s["host"], s["namespace"]) for s in specs}) == len(specs), "size or prefixes")
    seeds = set()
    for host in ("A", "B"):
        local = [s for s in specs if s["host"] == host]
        require(len({s["trial"] for s in local}) == len(local), "trial identity")
        for rep in range(reps):
            group = [s for s in local if s["rep"] == rep]
            seed = {s["seed"] for s in group}
            require(len(group) == 3*n and len(seed) == 1 and not seed & seeds, "pairing")
            seeds.update(seed)
        for sc in design.SCENARIOS:
            pos, adj = Counter(), Counter()
            for rep in range(reps):
                group = [s for s in local if s["rep"] == rep and s["scenario"] == sc]
                names = [s["policy"] for s in group]
                require(sorted(names) == sorted(arms) and
                        [s["trial"] for s in group] == list(range(group[0]["trial"], group[0]["trial"] + n)),
                        "arm set/order")
                pos.update(enumerate(names))
                adj.update(zip(names, names[1:]))
            require(len(pos) == n*n and set(pos.values()) == {reps//n} and
                    set(adj) == set(permutations(arms, 2)) and set(adj.values()) == {reps//n},
                    "period or carryover imbalance")


def simulate(spec, rate, profile, table, *, fail=None, lag=7_000):
    """Exercise the real dispatch path on invented timestamps, including out-of-order returns."""
    origin = 10**15
    now = [origin]
    trial = Trial(spec["policy"], profile, table, lambda: now[0])
    todo = []

    def flush(until):
        while todo and todo[0][0] <= until:
            pub, i, kind, at, ok = heappop(todo)
            now[0] = pub
            trial.bus.publish(i, kind, at, ok)

    for i, (dt, f, v, n) in enumerate(design.trace(spec, rate)):
        due = origin + dt
        cut = due + 20_000
        flush(cut)
        now[0] = cut
        row = trial.arrive(due, f, v, n)
        if "side" not in row:
            continue
        start = cut + 50_000
        # Artificial overlap for lifecycle testing only. No inference performance model.
        first = start + (60 + ((i*43 + row["side"]*71) % 470)) * 10**6
        end = first + lag + 110_000_000
        bad = fail is not None and fail(i, dt)
        if bad:
            row.update(status="error", error="fixture")
        else:
            row.update(status="ok", start=start, first=first, end=end, hit=row["hits"][row["side"]],
                       tokens=16, initial=1)
            heappush(todo, (first + lag, i, "first", first, None))
        heappush(todo, (end + 8_000, i, "done", end, not bad))
    flush(float("inf"))
    return dict(**trial.close(), synthetic=True, spec=spec, rate=rate, origin=origin)


def paired_summary(logs, specs, arms, rates, profiles, *, synthetic=False):
    """Replay before pairing. Reject missing arms, mixed fixtures, and broken trials."""
    check_schedule(specs, arms)
    blocks = defaultdict(dict)
    for log, spec in zip(logs, specs, strict=True):
        host = spec["host"]
        result = audit(log, spec, rates[host], profiles[host, 8], synthetic=synthetic)
        blocks[host, spec["rep"], spec["scenario"]][spec["policy"]] = result
    deltas = defaultdict(list)
    for (host, rep, _), group in blocks.items():
        require(set(group) == set(arms), "unpaired")
        for arm in arms:
            if arm == "A1":
                continue
            x, y = group[arm]["mean_ms"], group["A1"]["mean_ms"]
            deltas[host, rep, arm].append(None if x is None or y is None else x-y)
    require(all(len(v) == 3 for v in deltas.values()), "scene mismatch")
    return blocks, {k: fmean(v) if None not in v else None for k, v in deltas.items()}
