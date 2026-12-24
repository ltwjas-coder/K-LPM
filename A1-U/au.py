"""Synchronous snapshot decisions using the published A1 and EVT implementations."""
from pathlib import Path
from random import Random
import sys
from time import monotonic_ns

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "A1"))
import a1
from a1 import require, router, NS
from audit import design, oracle, quantile
from paired import orders

FIVE = a1.CORE + ("A1T",)
SIX = FIVE + ("short_split",)
SINGLE = "first"
WARM, STOP, DRAIN = (s * NS for s in (30, 120, 150))


def extend(x):
    """Pure extra candidate. U includes the arrival's own miss count on each side."""
    q, h, p, u = (x[k] for k in ("q", "hits", "p", "u"))
    tie = q[0] == q[1] and h[0] == h[1] and p[0] == p[1]
    base = x["choices"]["A1"]
    candidate = x["choices"]["U"] if tie else base
    # A positive margin is the predicted work saved vs A1 at a triple tie.
    margin = u[base] - u[1-base] if tie else None
    changed = candidate != base
    require(changed == (tie and margin > 0), "inconsistent A1T")
    return dict(tie=tie, margin=margin, change=changed, A1T=candidate)


def coin(spec):
    """A separate deterministic stream, never used for trace or arm order."""
    key = tuple(spec[k] for k in ("host", "rep", "scenario", "seed", "trial"))
    return Random("A1-U/first/v1/" + repr(key)).getrandbits(1)


class Session(a1.Trial):
    """Use inherited consume/deliver/close. Select the actual arm before EVT registration."""
    def __init__(self, spec, rate, profile, table, origin, *, synthetic, clock=monotonic_ns):
        policy = spec["policy"]
        require(policy in SIX + (SINGLE,) and spec["host"] == profile["host"], "trial policy")
        require(spec["stage"] == "A1-U" and type(synthetic) is bool, "trial identity")
        super().__init__("A1", profile, table, clock)
        self.policy = policy
        self.spec = spec.copy()
        self.rate, self.origin, self.synthetic = rate, origin, synthetic
        self.target = self.assignment = None

    def arrive(self, due, family, version, size):
        bus, st = self.bus, self.state
        with bus.lock:
            i, cut = len(self.rows), bus.clock()
            dt = due - self.origin
            require(not self.closed and 0 <= dt < STOP and due <= cut and
                    (not i or self.rows[-1]["due"] <= due), "arrival order")
            require(0 <= family < 16 and version == i // 64 and size in (6144, 7168, 8192),
                    "request shape")
            self._consume(cut)
            r = dict(i=i, due=due, cut=cut, family=family, version=version, size=size,
                     snapshot=len(bus.events), fault=self.fault, status="drop")
            if len(bus.live) < a1.LIMIT:
                if self.fault:
                    q = [0, 0]
                    for s, _ in bus.live.values():
                        q[s] += 1
                    side = min((i % 2, 1-i % 2), key=q.__getitem__)
                    r.update(q=q, reason="fallback")
                else:
                    pending = [(s, self.misses[k]) for k, (s, seen) in bus.live.items() if not seen]
                    a = st.base.decide(i, family, version, size)
                    r.update(a1.choices(i, size, a, pending))
                    r.update(extend(r))
                    if self.policy == SINGLE:
                        side = r["choices"]["A1"]
                        if self.target is None and dt >= WARM and r["change"]:
                            self.target = i
                            self.assignment = coin(self.spec)
                            if self.assignment:
                                side = r["A1T"]
                    elif self.policy == "A1T":
                        side = r["A1T"]
                    else:
                        side = r["choices"][self.policy]
                    st.starts[i] = cut
                    st.base.pending[i] = side, family, version, a["own"][side]
                    self.misses[i] = size - a["hits"][side]
                bus.register(i, side)
                r.update(side=side, status="pending")
            self.rows.append(r)
            r["decision_ns"] = bus.clock() - cut
            return r

    def close(self):
        return dict(**super().close(), spec=self.spec, rate=self.rate, origin=self.origin,
                    synthetic=self.synthetic, target=self.target, assignment=self.assignment)


def window(rows, target, assignment):
    # No substitution of a later trigger. Only scheduled arrivals in the scored trace.
    if target is None:
        return dict(triggered=False, target=None, assignment=None, horizon=0)
    part = rows[target:target+33]
    good = [r["status"] == "ok" for r in part]
    tt = [(r["first"] - r["due"]) / 1e6 if ok else None for r, ok in zip(part, good)]
    cap = [min(t, 2000.) if t is not None else 2000. for t in tt]
    full = len(part) == 33
    return dict(triggered=True, target=target, assignment=assignment, horizon=len(part)-1,
                failed=good.count(False), target_failed=not good[0], target_ms=tt[0],
                follow_ms=sum(tt[1:]) if full and all(good[1:]) else None,
                total_ms=sum(tt) if full and all(good) else None,
                capped_target_ms=cap[0], capped_follow_ms=sum(cap[1:]) if full else None,
                capped_total_ms=sum(cap) if full else None)


def replay(log, spec, rate, profile, *, synthetic=False):
    """Reconstruct frozen A1 features via its independent oracle; rederive the tie rule."""
    from collections import Counter
    from statistics import fmean
    require(log["synthetic"] is synthetic and log["spec"] == spec and log["rate"] == rate
            and spec["stage"] == "A1-U" and spec["policy"] == log["policy"]
            and spec["policy"] in SIX + (SINGLE,) and spec["scenario"] in design.SCENARIOS
            and spec["host"] == profile["host"] and profile["cap"] == 8 and spec["load"] == 70,
            "log identity")
    require(not (log["errors"] or log["fault"] or log["fallbacks"]), "EVT fault: retain log")
    rows, events, origin = log["rows"], log["events"], log["origin"]
    trace = design.trace(spec, rate)
    require(type(origin) is int and origin > 0 and len(rows) == len(trace), "trace")
    live, seen, delays, counts = {}, set(), [], Counter()
    target = assignment = None
    cursor = prev = pub = 0

    def consume(end, cut):
        nonlocal cursor, pub
        require(type(end) is int and cursor <= end <= len(events), "snapshot bounds")
        while cursor < end:
            seq, j, side, kind, at, t, success = events[cursor]
            require(seq == cursor and type(j) is int and j in live and live[j][0] == side,
                    "EVT identity")
            old = rows[j]
            require(max(prev, pub) <= t <= cut and old["cut"] + old["decision_ns"] <= at <= t,
                    "EVT time")
            if kind == "first":
                require(not live[j][-1] and success is None, "first lifecycle")
                require(old["status"] == "error" or at == old["first"], "first timestamp")
                live[j][-1] = True
                if old["due"] >= origin + WARM:
                    delays.append((t-at)/1e6)
            else:
                require(kind == "done" and success is (old["status"] == "ok"), "completion")
                if old["status"] != "error":
                    require(live[j][-1] and old["end"] <= at, "missing first")
                if success:
                    seen.add((old["family"], old["version"], side))
                del live[j]
            cursor += 1
            pub = t

    for i, (r, (dt, f, v, n)) in enumerate(zip(rows, trace)):
        require((r["i"], r["due"], r["family"], r["version"], r["size"]) ==
                (i, origin + dt, f, v, n) and r["cut"] >= max(prev, r["due"]) and
                r["decision_ns"] >= 0 and r["fault"] is None, "arrival or fault")
        consume(r["snapshot"], r["cut"])
        prev = r["cut"] + r["decision_ns"]
        require(cursor == len(events) or events[cursor][5] >= prev, "missed publication")
        if len(live) >= a1.LIMIT:
            require(r["status"] == "drop" and "side" not in r, "overload drop")
            continue
        x, own, miss = oracle(r, live, seen, profile)
        require(all(r[k] == val for k, val in x.items()), "A1 replay")
        a = x["choices"]["A1"]
        same = len(set(zip(x["q"], x["hits"], x["p"]))) == 1
        work = [sum(z[4] for z in live.values() if not z[-1] and z[0] == s) for s in (0, 1)]
        margin = work[a] - work[1-a] if same else None
        move = same and margin > 0
        pick = 1-a if move else a
        require((r["tie"], r["margin"], r["change"], r["A1T"]) == (same, margin, move, pick),
                "triple tie projection")
        pol = spec["policy"]
        if pol == SINGLE:
            side = a
            if dt >= WARM and target is None and move:
                target, assignment = i, coin(spec)
                side = pick if assignment else a
        else:
            side = pick if pol == "A1T" else x["choices"][pol]
        require(r["side"] == side and r["status"] in ("ok", "late", "error"), "actual arm")
        if r["status"] == "error":
            require(bool(r["error"]), "error reason")
        else:
            require(prev <= r["start"] <= r["first"] <= r["end"] and
                    (r["end"] <= origin+DRAIN) == (r["status"] == "ok") and
                    r["tokens"] == 16 and 1 <= r["initial"] <= 16 and
                    type(r["hit"]) is int and 0 <= r["hit"] <= n, "response")
        live[i] = [side, f, v, own[side], miss[side], False]
        if dt >= WARM:
            counts["tie"] += same
            counts["work_diff"] += same and margin != 0
            counts["change"] += move
            counts["change_one"] += move and x["q"][0] == 1
            counts["change_deep"] += move and x["q"][0] > 1
            if move:
                ages = [sum(r["cut"] - rows[k]["cut"] for k, z in live.items()
                            if k != i and not z[-1] and z[0] == s) for s in (0, 1)]
                counts["smaller_work_younger"] += ages[pick] < ages[a]
                counts["p_one"] += x["p"][0] == 1
                counts["gap_1024"] += margin == 1024
            counts["other_U"] += not same and x["choices"]["U"] != a
            counts["actual_override"] += move and side != a
    consume(len(events), float("inf"))
    require(not live and (target, assignment) == (log["target"], log["assignment"]), "tail/target")
    scored = [r for r in rows if origin+WARM <= r["due"] < origin+STOP]
    require(scored, "empty scoring window")
    valid = [r for r in scored if r["status"] == "ok"]
    tt = [(r["first"]-r["due"])/1e6 for r in valid]
    failed = len(scored) - len(tt)
    decision = [r["decision_ns"]/1000 for r in scored if "side" in r]
    out = dict(spec=spec, synthetic=synthetic, offered=len(scored), completed=len(tt), failed=failed,
               outcomes=dict(Counter(r["status"] for r in scored)), coverage=dict(counts),
               warm_failed=sum(r["status"] != "ok" for r in rows if r["due"] < origin+WARM),
               mean_ms=fmean(tt) if tt else None, p99_ms=quantile(tt, .99),
               mean_hit=fmean(r["hit"] for r in valid) if tt else None,
               capped_ms=(sum(min(t, 2000) for t in tt) + failed*2000) / len(scored),
               slo=sum(t <= 2000 for t in tt)/len(scored),
               rps=sum(r["status"] == "ok" and WARM <= r["end"]-origin < STOP for r in rows)/90,
               dispatch_p95_ms=quantile([(r["start"]-r["due"])/1e6 for r in valid], .95),
               decision_p99_us=quantile(decision, .99), first_publish_p99_ms=quantile(delays, .99))
    if spec["policy"] == SINGLE:
        out["window"] = window(rows, target, assignment)
    return out
