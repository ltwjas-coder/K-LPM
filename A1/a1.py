"""A1 local routing component. No transport, server discovery or submission."""
from pathlib import Path
import sys
from time import monotonic_ns

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "M12/src"), str(ROOT / "M1/src")]
import evt
import m2online
import router
from router import require

CORE = ("S", "H", "U", "A1")
ALL = CORE + ("short_split",)
LIMIT = m2online.traffic.MAXQ
NS = 10**9


def prefix(seed, namespace, family, version):
    """Retain the M1 prefix layout. The assigned namespace changes only token zero."""
    require(type(namespace) is int and 0 <= namespace < 3000 and
            0 <= family < 16 and 0 <= version < 80, "prefix domain")
    bank = m2online.traffic.prefix(seed, 0, family, version)
    bank[0] = 80000 + namespace * 16 + family
    return bank


def payload(seed, namespace, family, version, i, size):
    """Pure construction, with the same untagged suffix and 16-token output as M1."""
    require(0 <= i < 5000 and version == i // 64 and size in (6144, 7168, 8192), "body")
    return m2online.traffic.body(prefix(seed, namespace, family, version), seed, i, family, size)


def heat_payload(seed, namespace, family, side):
    require(side in (0, 1), "heat side")
    end = 3072 if family % 2 == side else 2048
    ids = prefix(seed, namespace, family, 0)[:end] + [68000 + side]
    return m2online.run.payload(ids)


def choices(i, size, a, pending):
    """pending yields (side, predicted misses at dispatch) ONLY before first publication."""
    q, hits = a["q"], a["hits"]
    p = [0, 0]
    u = [size - h for h in hits]
    for side, misses in pending:
        p[side] += 1
        u[side] += misses
    require(all(0 <= p[j] <= q[j] for j in (0, 1)), "invalid P")
    b = a["shortest"]
    c = 1 - b
    arm = dict.fromkeys(ALL, b)
    why = "shorter"
    if q[0] == q[1]:
        require(b == i % 2, "S parity")
        arm["H"] = a["byown"] if q[0] else a["byhit"]
        arm["short_split"] = a["bycost"] if q[0] else a["byhit"]
        arm["U"] = c if u[c] < u[b] else b
        why = "parity"
        if hits[c] > hits[b]:
            if p[c] <= p[b]:
                arm["A1"] = c
                why = "cache" if q[0] else "idle_cache"
            else:
                why = "veto"
        elif hits[c] == hits[b] and p[c] < p[b]:
            arm["A1"] = c
            why = "progress"
    return dict(q=q, hits=hits, p=p, u=u, choices=arm, reason=why)


class Trial:
    """One journal per trial. Single arrival producer and concurrent streaming callbacks."""
    def __init__(self, policy, profile, table, clock=monotonic_ns, *, progress=True):
        require(policy in ALL and profile["cap"] == 8, "policy or profile")
        self.policy = policy
        self.bus = evt.Journal(clock)
        self.state = m2online.State({"stage": "A1", "policy": policy}, 0, profile, table)
        self.misses = {}
        self.rows = []
        self.fault = None if progress else "no_progress"
        self.closed = False

    def _consume(self, cut):
        bus, st = self.bus, self.state
        if bus.errors:
            self.fault = self.fault or "journal_error"
        if self.fault:
            return
        try:
            # Shared M2 consumer owns ordering, seen, completion and cache updates.
            st.consume(bus.events, len(bus.events), cut)
            require(st.base.pending.keys() == bus.live.keys(), "live IDs")
            require(all(st.base.pending[k][0] == side and (k in st.seen) == seen
                        for k, (side, seen) in bus.live.items()), "live projection")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            self.fault = "event_mismatch:" + type(exc).__name__

    def arrive(self, due, family, version, size):
        """Consume a prefix and register the actual choice under the same EVT lock."""
        bus, st = self.bus, self.state
        with bus.lock:
            i = len(self.rows)
            cut = bus.clock()
            require(not self.closed and due <= cut and (not i or self.rows[-1]["due"] <= due),
                    "trial closed or early/unordered dispatch")
            require(0 <= family < 16 and version >= 0 and size in (6144, 7168, 8192), "request")
            self._consume(cut)
            row = dict(i=i, due=due, cut=cut, family=family, version=version, size=size,
                       snapshot=len(bus.events), fault=self.fault, status="drop")
            if len(bus.live) < LIMIT:
                if self.fault:
                    # Stop trusting progress or cache projections. Journal.live still tracks
                    # dispatch/done under the lock. This trial cannot pass clean replay.
                    q = [0, 0]
                    for side, _ in bus.live.values():
                        q[side] += 1
                    side = i % 2 if q[0] == q[1] else int(q[0] > q[1])
                    row.update(q=q, reason="fallback")
                else:
                    waiting = [(side, self.misses[k]) for k, (side, seen) in bus.live.items()
                               if not seen]
                    a = st.base.decide(i, family, version, size)
                    row.update(choices(i, size, a, waiting))
                    side = row["choices"][self.policy]
                    st.starts[i] = cut
                    st.base.pending[i] = (side, family, version, a["own"][side])
                    self.misses[i] = size - a["hits"][side]
                bus.register(i, side)
                row.update(side=side, status="pending")
            self.rows.append(row)
            row["decision_ns"] = bus.clock() - cut
            return row

    def deliver(self, i, send, deadline):
        """Injected send(mark) must follow the existing run.send callback/result contract."""
        row = self.rows[i]
        require(row["status"] == "pending", "not pending")
        try:
            res = send(self.bus.mark(i))
            require(res["n"] == row["size"] and res["completion_tokens"] == 16
                    and type(res["hit"]) is int and 0 <= res["hit"] <= res["n"]
                    and 1 <= res["first_tokens"] <= 16, "bad response")
            row.update(status="ok" if res["ended"] <= deadline else "late", start=res["start"],
                       first=res["first"], end=res["ended"], hit=res["hit"],
                       initial=res["first_tokens"], tokens=16)
        except Exception as exc:
            row.update(status="error", error=type(exc).__name__)
        finally:
            self.bus.publish(i, "done", self.bus.clock(), row["status"] == "ok")

    def close(self):
        """Call after joining senders. Keep errors, including those after the last arrival."""
        with self.bus.lock:
            require(not self.closed, "already closed")
            self._consume(self.bus.clock())
            require(not self.bus.live and all(r["status"] != "pending" for r in self.rows),
                    "incomplete drain")
            self.closed = True
            return dict(policy=self.policy, rows=self.rows, events=self.bus.events,
                        errors=self.bus.errors, fault=self.fault,
                        fallbacks=sum(r.get("reason") == "fallback" for r in self.rows))
