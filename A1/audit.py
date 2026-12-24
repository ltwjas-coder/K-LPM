"""Independent replay of trial journals. Never run a client or infer counterfactual TTFT."""
from collections import Counter
from statistics import fmean

from a1 import ALL, LIMIT, NS, m2online, require, router

design = m2online.d
quantile = m2online.traffic.quantile


def oracle(row, live, seen, profile):
    """Independent reconstruction from completed prefix keys and live request tuples."""
    i, f, v, size = (row[k] for k in ("i", "family", "version", "size"))
    b = i % 2
    sides = (b, 1 - b)
    q, p, w = [0, 0], [0, 0], [0., 0.]
    hits = [3072 if (f, v, j) in seen or (not v and f % 2 == j) else 2048 for j in (0, 1)]
    miss = [size - h for h in hits]
    u = miss.copy()
    own = [router.interp(profile["target_ms"], 8192 - x) for x in miss]
    for side, _, _, cost, tokens, first in live.values():
        q[side] += 1
        w[side] += cost
        if not first:
            p[side] += 1
            u[side] += tokens
    s = min(sides, key=q.__getitem__)
    projected = dict.fromkeys(ALL, s)
    why = "shorter"
    if q[0] == q[1]:
        h = min(sides, key=own.__getitem__)
        require(h == max(sides, key=hits.__getitem__), "H calibration mismatch")
        projected["H"] = h
        projected["short_split"] = min(sides, key=lambda j: own[j] + w[j] / 8)
        projected["U"] = min(sides, key=u.__getitem__)
        dh = hits[1-b] - hits[b]
        dp = p[b] - p[1-b]
        if min(dh, dp) >= 0 and max(dh, dp) > 0:
            projected["A1"] = 1-b
            why = "progress" if not dh else ("cache" if q[b] else "idle_cache")
        else:
            why = "veto" if h != b else "parity"
    expected = dict(q=q, p=p, hits=hits, u=u, choices=projected, reason=why)
    return expected, own, miss


def audit(log, spec, rate, profile, *, synthetic=False):
    """Only clean EVT traces can enter paired summaries. Request failures stay in denominators."""
    require(log["synthetic"] is synthetic and log["spec"] == spec and log["rate"] == rate
            and log["policy"] == spec["policy"] and profile["host"] == spec["host"]
            and spec["stage"] == "A1" and spec["scenario"] in design.SCENARIOS
            and spec["load"] == 70 and spec["policy"] in ALL and profile["cap"] == 8, "identity")
    require(not log["errors"] and not log["fault"] and not log["fallbacks"], "EVT quality")
    origin = log["origin"]
    rows, events = log["rows"], log["events"]
    plan = design.trace(spec, rate)
    require(type(origin) is int and origin > 0 and len(rows) == len(plan), "trace length")
    begin, stop, deadline = (origin + n * NS for n in (30, 120, 150))
    live, seen, delays = {}, set(), []
    cursor = last_pub = last_end = 0

    def advance(end, cut):
        nonlocal cursor, last_pub
        require(type(end) is int and cursor <= end <= len(events), "snapshot bounds")
        while cursor < end:
            seq, k, side, kind, at, pub, ok = events[cursor]
            require(seq == cursor and type(k) is int and k in live and live[k][0] == side,
                    "EVT identity")
            r = rows[k]
            require(last_pub <= pub <= cut and last_end <= pub and
                    r["cut"] + r["decision_ns"] <= at <= pub, "event publication")
            if kind == "first":
                require(ok is None and not live[k][-1], "first lifecycle")
                if r["status"] != "error":
                    require(at == r["first"], "first stamp")
                live[k][-1] = True
                if begin <= r["due"] < stop:
                    delays.append((pub - at) / 1e6)
            else:
                require(kind == "done" and ok is (r["status"] == "ok"), "done")
                if r["status"] != "error":
                    require(live[k][-1] and r["end"] <= at, "missing first or early done")
                if ok:
                    seen.add((r["family"], r["version"], side))
                del live[k]
            last_pub = pub
            cursor += 1

    for i, (r, (dt, f, v, n)) in enumerate(zip(rows, plan)):
        cut = r["cut"]
        require((r["i"], r["due"], r["family"], r["version"], r["size"]) ==
                (i, origin + dt, f, v, n) and cut >= max(last_end, r["due"])
                and r["decision_ns"] >= 0 and r["fault"] is None, "arrival")
        advance(r["snapshot"], cut)
        last_end = cut + r["decision_ns"]
        require(cursor == len(events) or events[cursor][5] >= last_end, "omitted publication")
        if len(live) >= LIMIT:
            require(r["status"] == "drop" and "side" not in r, "overload")
            continue
        x, own, miss = oracle(r, live, seen, profile)
        side = x["choices"][spec["policy"]]
        require(all(r[k] == val for k, val in x.items()) and side == r["side"], "decision")
        require(r["status"] in ("ok", "late", "error"), "status")
        if r["status"] != "error":
            require(last_end <= r["start"] <= r["first"] <= r["end"] and
                    (r["end"] <= deadline) == (r["status"] == "ok") and
                    r["tokens"] == 16 and 1 <= r["initial"] <= 16 and
                    type(r["hit"]) is int and 0 <= r["hit"] <= n, "result")
        else:
            require(bool(r["error"]), "unexplained failure")
        live[i] = [side, f, v, own[side], miss[side], False]
    advance(len(events), float("inf"))
    require(not live, "missing tail")
    scored = [r for r in rows if begin <= r["due"] < stop]
    require(scored, "empty window")
    count = Counter(r["status"] for r in scored)
    ok = [r for r in scored if r["status"] == "ok"]
    tt = [(r["first"] - r["due"]) / 1e6 for r in ok]
    routed = [r for r in scored if "side" in r]
    decision = [r["decision_ns"] / 1000 for r in routed]
    depth = Counter()
    for r in routed:
        a, b = r["q"]
        level = "unequal" if a != b else ("idle" if not a else ("one" if a == 1 else "deep"))
        depth[level] += 1
        depth[level + "_" + r["reason"]] += 1
        depth[level + "_A1_ne_U"] += r["choices"]["A1"] != r["choices"]["U"]
        depth[level + "_changed"] += r["side"] != r["choices"]["S"]
    failed = len(scored) - len(ok)
    return dict(**spec, synthetic=synthetic, offered=len(scored), completed=len(ok), failed=failed,
                warm_failed=sum(r["status"] != "ok" for r in rows if r["due"] < begin),
                errors=count["error"], late=count["late"], drops=count["drop"], fallbacks=0,
                mean_ms=fmean(tt) if tt else None, p99_ms=quantile(tt, .99),
                mean_hit=fmean(r["hit"] for r in ok) if ok else None,
                slo=sum(t <= 2000 for t in tt) / len(scored),
                capped_ms=(sum(min(t, 2000) for t in tt) + 2000 * failed) / len(scored),
                rps=sum(r["status"] == "ok" and begin <= r["end"] < stop for r in rows) / 90,
                decision_us=fmean(decision) if decision else None,
                decision_p99_us=quantile(decision, .99), first_publish_p99_ms=quantile(delays, .99),
                coverage=dict(depth))
