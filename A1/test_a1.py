"""Local-only contract tests. No network endpoints or GPU services."""
import io
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from a1 import ALL, CORE, LIMIT, Trial, choices, evt, heat_payload, m2online, payload, prefix, router
from audit import audit, oracle
from paired import check_schedule, fixtures, simulate

PROFILES, TABLE, _ = router.frozen(None)
PROFILE = PROFILES["A", 8]


def reply(mark):
    return dict(n=8192, completion_tokens=16, hit=2048, first_tokens=1,
                start=mark(0), first=mark(1), ended=mark(2))


class Contracts(unittest.TestCase):
    def trial(self, arm="A1", **opts):
        t = Trial(arm, PROFILE, TABLE, **opts)
        self.assertIs(type(t.bus), evt.Journal)
        self.assertIs(type(t.state), m2online.State)
        return t

    def test_cartesian_policy(self):
        # Two parities, all hit patterns, both signs of queue gaps, unequal miss weights.
        for i, q0, q1, mask, length in product(range(2), range(4), range(4), range(4),
                                             (6144, 7168, 8192)):
            seen = {(2, 1, j) for j in (0, 1) if mask & (1 << j)}
            for p0, p1 in product(range(q0+1), range(q1+1)):
                base = router.Online(PROFILE, TABLE, "S")
                base.seen = dict.fromkeys(seen, 1)
                live, pending = {}, []
                for side, n, p in ((0, q0, p0), (1, q1, p1)):
                    for k in range(n):
                        key = len(live) + 10
                        miss = (3072, 6144)[(side+k) % 2]
                        cost = router.interp(PROFILE["target_ms"], 8192-miss)
                        live[key] = [side, 1, 0, cost, miss, k >= p]
                        base.pending[key] = side, 1, 0, cost
                        if k < p:
                            pending.append((side, miss))
                row = dict(i=i, family=2, version=1, size=length)
                expected, _, _ = oracle(row, live, seen, PROFILE)
                a = base.decide(i, 2, 1, length)
                self.assertEqual(choices(i, length, a, pending), expected)

    def test_conflict_and_ties(self):
        a = dict(q=[1, 1], hits=[2048, 3072], shortest=0, byhit=1, byown=1, bycost=0)
        x = choices(0, 8192, a, [(1, 4096)])
        self.assertEqual((x["reason"], x["choices"]["A1"], x["choices"]["H"]), ("veto", 0, 1))
        # Same P but different byte weights. U can prefer the lower-hit side.
        x = choices(0, 8192, a, [(0, 3072), (1, 6144)])
        self.assertEqual((x["choices"]["A1"], x["choices"]["U"]), (1, 0))
        x = choices(0, 8192, a, [(0, 4096), (1, 5120)])
        self.assertEqual(x["u"][0], x["u"][1])
        self.assertEqual(x["choices"]["U"], 0)
        a.update(hits=[2048, 2048], byown=0, byhit=0)
        x = choices(0, 8192, a, [(0, 6144)])
        self.assertEqual((x["reason"], x["choices"]["A1"]), ("progress", 1))

    def test_delayed_publication_and_reverse_order(self):
        now = [10]
        t = self.trial(clock=lambda: now[0])
        t.arrive(10, 0, 0, 8192)
        now[0] = 25
        t.arrive(25, 1, 0, 8192)
        now[0] = 35
        t.bus.publish(1, "first", 30)
        now[0] = 40
        r = t.arrive(40, 0, 1, 8192)
        self.assertEqual((r["p"], r["snapshot"], r["side"]), ([1, 0], 1, 1))
        now[0] = 50
        t.bus.publish(0, "first", 15)
        # Equal monotonic timestamp, publication precedes the next snapshot.
        r = t.arrive(50, 1, 1, 8192)
        self.assertEqual((r["p"], r["snapshot"]), ([0, 1], 2))

    def test_failure_no_cache_and_reuse(self):
        for arm in ALL:
            t = self.trial(arm)
            row = t.arrive(0, 1, 1, 8192)
            self.assertEqual((row["q"], row["p"]), ([0, 0], [0, 0]))
            def fail(_):
                raise TimeoutError()
            t.deliver(0, fail, 10**30)
            row = t.arrive(1, 1, 1, 8192)
            self.assertEqual((row["q"], row["p"], row["hits"]), ([0, 0], [0, 0], [2048, 2048]))
            t.deliver(1, reply, 10**30)
            row = t.arrive(2, 1, 1, 8192)
            self.assertEqual((row["snapshot"], row["hits"]), (3, [2048, 3072]))
            t.deliver(2, reply, 0)
            self.assertEqual(t.rows[2]["status"], "late")
            self.assertFalse(t.close()["fault"])
            self.assertEqual(self.trial(arm).arrive(0, 1, 1, 8192)["snapshot"], 0)

    def test_first_then_error_and_drop(self):
        t = self.trial()
        def partial(mark):
            mark(1)
            raise IOError()
        t.arrive(0, 0, 1, 8192)
        t.deliver(0, partial, 10**30)
        for k in range(LIMIT):
            r = t.arrive(k, 0, 1, 8192)
            self.assertEqual(r["hits"], [2048, 2048])
        r = t.arrive(LIMIT, 0, 1, 8192)
        self.assertEqual(r["status"], "drop")
        self.assertNotIn("side", r)
        with self.assertRaises(ValueError):
            t.close()
        for i in range(1, LIMIT + 1):
            t.deliver(i, reply, 10**30)
        self.assertFalse(t.close()["fault"])

    def test_anomalies_latch_S(self):
        for fault in ("missing", "duplicate", "unknown", "gap", "absent"):
            t = self.trial(progress=fault != "absent")
            t.arrive(0, 1, 0, 8192)
            if fault == "missing":
                t.bus.publish(0, "done", t.bus.clock(), True)
            if fault in ("duplicate", "gap"):
                t.bus.mark(0)(1)
                if fault == "duplicate":
                    t.bus.mark(0)(1)
                else:
                    t.bus.events[0][0] = 8
            if fault == "unknown":
                t.bus.publish(17, "done", t.bus.clock(), False)
            for i in range(1, 4):
                r = t.arrive(i, 0, 0, 8192)
                q = r["q"]
                self.assertEqual(r["side"], i % 2 if q[0] == q[1] else int(q[1] < q[0]))
                self.assertEqual(r["reason"], "fallback")
        t = self.trial()
        t.arrive(0, 0, 0, 8192)
        t.deliver(0, reply, 10**30)
        t.bus.publish(0, "done", t.bus.clock(), True)
        self.assertTrue(t.close()["fault"])

    def test_concurrent_send_and_reset(self):
        t = self.trial()
        with ThreadPoolExecutor(8) as pool:
            futures = []
            for i in range(48):
                r = t.arrive(i, i % 16, 0, 8192)
                futures.append(pool.submit(t.deliver, r["i"], reply, 10**30))
            for future in futures:
                future.result()
        out = t.close()
        self.assertEqual([e[0] for e in out["events"]], list(range(96)))
        self.assertEqual([e[5] for e in out["events"]], sorted(e[5] for e in out["events"]))
        self.assertFalse(out["fault"])
        with self.assertRaises(ValueError):
            t.arrive(50, 0, 0, 8192)

    def test_streaming_client_mock(self):
        # Boundary values below are in-memory examples, never a namespace assignment.
        for family in range(16):
            ids = prefix(1, 1791, family, 0)
            self.assertEqual(ids, m2online.traffic.prefix(1, 1791, family))
            self.assertEqual(payload(1, 1791, family, 0, 0, 8192),
                             m2online.traffic.body(ids, 1, 0, family, 8192))
            other = prefix(1, 2999, family, 0)
            self.assertEqual(other[1:], ids[1:])
            self.assertLess(other[0], 128000)
            self.assertNotEqual(other[0], ids[0])
            changed = prefix(1, 2999, family, 1)
            self.assertEqual(other[:2048], changed[:2048])
            self.assertNotEqual(other[2048], changed[2048])
            for side in (0, 1):
                heat = json.loads(heat_payload(1, 2999, family, side))["input_ids"]
                self.assertEqual(heat, other[:3072 if side == family % 2 else 2048] + [68000 + side])
        with self.assertRaises(ValueError):
            prefix(1, 3000, 0, 0)
        # Fully intercepted in memory, including final duplicate SSE metadata.
        stream = b"".join(b"data:" + json.dumps({"meta_info": dict(
            completion_tokens=k, cached_tokens=2048, prompt_tokens=8192)}).encode() + b"\n"
            for k in (0, 1, 16, 16)) + b"data:[DONE]\n"
        t = self.trial()
        t.arrive(0, 0, 0, 8192)
        with patch.object(m2online.run.urllib.request, "urlopen", return_value=io.BytesIO(stream)):
            body = payload(1, 0, 0, 0, 0, 8192)
            t.deliver(0, lambda mark: m2online.run.send("http://test.invalid", body, mark), 10**30)
        out = t.close()
        self.assertEqual([e[3] for e in out["events"]], ["first", "done"])
        self.assertEqual(out["events"][0][4], out["rows"][0]["first"])

    def test_pairing_rejects_tamper(self):
        for arms in CORE, ALL:
            specs = fixtures(arms)
            check_schedule(specs, arms)
            for key in ("namespace", "policy", "seed", "rep", "trial"):
                bad = deepcopy(specs)
                bad[1][key] = bad[0][key] if key in ("policy", "namespace", "trial") else 999
                with self.assertRaises(ValueError):
                    check_schedule(bad, arms)

    def test_metrics_preserve_failures(self):
        s = fixtures(CORE)[0]
        log = simulate(s, 2., PROFILE, TABLE, fail=lambda i, dt: i % 7 == 0, lag=10**7)
        u = audit(log, s, 2., PROFILE, synthetic=True)
        self.assertGreater(u["errors"], 0)
        self.assertEqual(u["errors"], u["failed"])
        self.assertEqual(u["slo"], u["completed"] / u["offered"])
        self.assertEqual(u["first_publish_p99_ms"], 10.)
        log = simulate(s, 2., PROFILE, TABLE, fail=lambda *_: True)
        u = audit(log, s, 2., PROFILE, synthetic=True)
        self.assertEqual((u["mean_ms"], u["slo"], u["capped_ms"]), (None, 0., 2000.))

    def test_audit_rejects_tamper(self):
        s = fixtures(CORE)[0]
        x = simulate(s, 1., PROFILE, TABLE)
        with self.assertRaises(ValueError):
            audit(x, s, 1., PROFILE)
        for key, val in (("side", 4), ("snapshot", -1), ("snapshot", 2), ("p", [1, 1]),
                         ("reason", "bad"), ("u", [0, 0]), ("first", 1), ("due", 0)):
            y = deepcopy(x)
            y["rows"][0][key] = val
            with self.assertRaises(ValueError):
                audit(y, s, 1., PROFILE, synthetic=True)
        for col, val in ((0, 7), (2, 4), (4, 0), (5, 0)):
            y = deepcopy(x)
            y["events"][0][col] = val
            with self.assertRaises(ValueError):
                audit(y, s, 1., PROFILE, synthetic=True)
        y = deepcopy(x)
        y["events"].pop()
        with self.assertRaises(ValueError):
            audit(y, s, 1., PROFILE, synthetic=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
