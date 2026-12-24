"""Synthetic clocks for interface tests. No service model or performance claims."""
from heapq import heappop, heappush
import json

from au import Session, NS, design, require


def fake(spec, rate, profile, table, *, fail=(), lag=10_000, side_blind=False):
    origin = 10**15
    now = [origin]
    rt = Session(spec, rate, profile, table, origin, synthetic=True, clock=lambda: now[0])
    queue = []

    def drain(t):
        while queue and queue[0][0] <= t:
            pub, idx, kind, stamp, success = heappop(queue)
            now[0] = pub
            rt.bus.publish(idx, kind, stamp, success)

    for i, (dt, f, v, size) in enumerate(design.trace(spec, rate)):
        due = origin + dt
        cut = due + 22_000
        drain(cut)
        now[0] = cut
        row = rt.arrive(due, f, v, size)
        if "side" not in row:
            continue
        start = cut + 10_000
        skew = 0 if side_blind else row["side"] * 97
        first = start + (180 + (41*i + skew) % 370) * 10**6
        end = first + lag + 160_000_000
        if i in fail:
            row.update(status="error", error="fixture")
        else:
            row.update(status="ok", start=start, first=first, end=end, hit=row["hits"][row["side"]],
                       tokens=16, initial=1)
            heappush(queue, (first+lag, i, "first", first, None))
        heappush(queue, (end+5000, i, "done", end, i not in fail))
    drain(float("inf"))
    log = rt.close()
    require(not log["fault"], "unexpected fixture fault")
    return json.loads(json.dumps(log, separators=(",", ":")))
