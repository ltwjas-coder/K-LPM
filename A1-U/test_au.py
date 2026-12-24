"""Offline regressions for intervention scope, estimator and data integrity."""
import copy
import unittest
from itertools import product
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import au
from au import Session, extend, router, replay, window, FIVE, SIX, SINGLE, WARM, STOP, NS
from study import analyze, check_plan, fixture_plan, interval
from fixtures import fake

PROFILES, TABLE, _ = router.frozen(None)
P = PROFILES["A", 8]
RATES = {"A":5.6, "B":6.0}
SPEC = next(s for s in fixture_plan(FIVE) if s["policy"] == "A1T")
ONCE = fixture_plan((SINGLE,))[0]


def verify_log(log, spec=SPEC, rate=5.6):
    return replay(log, spec, rate, P, synthetic=True)


class Tests(unittest.TestCase):
    def test_rule(self):
        cases = changed = 0
        for i, n, m, h0, h1 in product(range(2), range(4), range(4), (2048,3072), (2048,3072)):
            for p, q in product(range(n+1), range(m+1)):
                for w0, w1 in product((3072,5120,6144), repeat=2):
                    b = i if n == m else int(n > m)
                    byhit = max((i,1-i), key=[h0,h1].__getitem__)
                    f = dict(q=[n,m], hits=[h0,h1], shortest=b, byhit=byhit, byown=byhit, bycost=b)
                    x = au.a1.choices(i, 8192, f, [(0,w0)]*p + [(1,w1)]*q)
                    y = extend(x)
                    tie = n == m and h0 == h1 and p == q
                    expected = x["choices"]["A1"]
                    if tie:
                        expected = min((b,1-b), key=[p*w0,q*w1].__getitem__)
                    self.assertEqual((y["tie"], y["A1T"]), (tie, expected))
                    self.assertEqual(y["change"], expected != x["choices"]["A1"])
                    changed += y["change"]
                    cases += 1
        self.assertEqual(cases, 7200)
        self.assertGreater(changed, 0)

    def test_force_equal_and_unequal(self):
        for arm in FIVE:
            s = dict(SPEC, policy=arm)
            rt = Session(s, 5.6, P, TABLE, 10, synthetic=True, clock=lambda: 20)
            rt.arrive(10, 0, 0, 8192)
            rt.arrive(11, 1, 0, 6144)
            # Two pending requests. Make the target hit the same on both sides by
            # using a previously unseen version in a separate direct projection.
            x = au.a1.choices(2, 7168, dict(q=[1,1], hits=[2048,2048], shortest=0,
                              byhit=0, byown=0, bycost=0), [(0,6144),(1,3072)])
            self.assertEqual(extend(x), dict(tie=True, change=True, A1T=1, margin=3072))
            rt.bus.publish(0,"first",20)
            r = rt.arrive(12, 0, 0, 6144)
            self.assertFalse(r["tie"])
            self.assertEqual(r["A1T"], r["choices"]["A1"])

    def test_same_work_and_age_only(self):
        x = au.a1.choices(4, 7168, dict(q=[2,2], hits=[2048,2048], shortest=0,
                          byhit=0, byown=0, bycost=0), [(0,6144),(1,5120),(0,3072),(1,4096)])
        self.assertEqual(extend(x), dict(tie=True, change=False, A1T=0, margin=0))

    def test_endogenous_paths_and_realized_side(self):
        x = fake(SPEC,5.6,P,TABLE)
        y = fake(dict(SPEC, policy="A1"),5.6,P,TABLE)
        j = next(r["i"] for r in x["rows"] if r["change"])
        self.assertEqual(x["rows"][:j], y["rows"][:j])
        self.assertNotEqual(x["rows"][j]["side"], y["rows"][j]["side"])
        self.assertTrue(any(a["q"] != b["q"] or a["hits"] != b["hits"]
                            for a,b in zip(x["rows"][j+1:], y["rows"][j+1:])))
        z = verify_log(x)["coverage"]
        self.assertEqual(z["change"], z["actual_override"])
        self.assertEqual(z["change"], z["change_one"]+z["change_deep"])

    def test_concurrent_sticky_fallback(self):
        t = Session(SPEC, 5.6, P, TABLE, 1, synthetic=True)
        def response(mark):
            return dict(n=8192, start=mark(0), first=mark(1), ended=mark(2), hit=2048,
                        first_tokens=1, completion_tokens=16)
        with ThreadPoolExecutor(6) as pool:
            jobs = []
            for j in range(24):
                t.arrive(1+j, j%16, 0, 8192)
                jobs.append(pool.submit(t.deliver,j,response,10**30))
            for job in jobs:
                job.result()
        t.bus.mark(0)(1)
        r = t.arrive(25,1,0,8192)
        self.assertEqual((r["side"], r["reason"]), (0,"fallback"))
        t.deliver(24, response, 10**30)
        log = t.close()
        self.assertEqual(log["fallbacks"], 1)
        with self.assertRaisesRegex(ValueError, "EVT fault"):
            verify_log(log)

    def test_audit_corruption(self):
        x = fake(SPEC,5.6,P,TABLE)
        j = next(r["i"] for r in x["rows"] if r["change"])
        with self.assertRaises(ValueError):
            replay(x,SPEC,5.6,P)
        for key in ("tie","margin","change","A1T","side","u","p","q","hits","snapshot","due","first"):
            y = copy.deepcopy(x)
            y["rows"][j][key] = -1
            with self.assertRaises(ValueError, msg=key):
                verify_log(y)
        for col in (0,1,2,4,5):
            y = copy.deepcopy(x)
            y["events"][0][col] = -1
            with self.assertRaises(ValueError):
                verify_log(y)
        x["events"].pop()
        with self.assertRaises(ValueError):
            verify_log(x)

    def test_one_intervention(self):
        seen = set()
        for spec in fixture_plan((SINGLE,))[:12]:
            log = fake(spec,5.6,P,TABLE)
            w = verify_log(log,spec)["window"]
            if not w["triggered"]:
                continue
            seen.add(w["assignment"])
            idx = next(r["i"] for r in log["rows"] if r["change"] and r["due"]-log["origin"] >= WARM)
            self.assertEqual(idx, w["target"])
            deviations = [r["i"] for r in log["rows"] if r["side"] != r["choices"]["A1"]]
            self.assertEqual(deviations, [idx] if w["assignment"] else [])
            log["assignment"] = 1-w["assignment"]
            with self.assertRaises(ValueError):
                verify_log(log,spec)
        self.assertEqual(seen, {0,1})

    def test_no_trigger_short_window_and_failed_target(self):
        self.assertFalse(window([],None,None)["triggered"])
        row = dict(status="ok", first=10**6, due=0)
        short = window([row]*32,0,0)
        self.assertEqual(short["horizon"],31)
        self.assertIsNone(short["total_ms"])
        complete = window([row]*33,0,0)
        self.assertEqual(complete["follow_ms"], 32)
        self.assertEqual(complete["total_ms"], 33)
        x = fake(ONCE,5.6,P,TABLE)
        idx = x["target"]
        self.assertIsNotNone(idx)
        y = fake(ONCE,5.6,P,TABLE,fail=(idx,))
        result = verify_log(y,ONCE)
        w = result["window"]
        self.assertEqual((w["target"],w["assignment"]), (idx,x["assignment"]))
        self.assertTrue(w["target_failed"])
        self.assertIsNone(w["total_ms"])
        self.assertEqual(w["capped_target_ms"],2000)
        self.assertEqual(result["failed"],1)
        self.assertEqual(result["slo"], (result["offered"]-1)/result["offered"])

    def test_invalid_plans(self):
        for arms in (FIVE,SIX):
            s = fixture_plan(arms)
            check_plan(s,arms,synthetic=True)
            with self.assertRaises(ValueError):
                check_plan(s,arms,synthetic=False)
            for key in ("seed","trial","policy","rep","namespace","load"):
                y = copy.deepcopy(s)
                y[1][key] = y[0][key] if key in ("trial","policy","namespace") else 77777
                with self.assertRaises(ValueError, msg=key):
                    check_plan(y,arms,synthetic=True)
            with self.assertRaises(ValueError):
                analyze([],s,arms,RATES,PROFILES,synthetic=True)

    def test_missing_and_stratified_intervals(self):
        values = {(h,r): 5 if h == "A" else -1 for h in "AB" for r in range(3)}
        self.assertEqual(interval(values),dict(estimate=2.,lower=2.,upper=2.))
        values["B",1] = None
        self.assertEqual(interval(values),dict(estimate=None, lower=None, upper=None))

    def test_known_global_differences(self):
        # Exact positive, negative and null contrasts on hand-constructed trial means.
        plan = fixture_plan(SIX)
        def artificial(log, s, *args, **kwargs):
            diff = {"poisson_fixed":-3,"poisson_mix":3,"burst_mix":6}[s["scenario"]]
            value = 150 + {"A1T":-diff,"U":-3}.get(s["policy"],0)
            return dict(mean_ms=value, offered=500, failed=0, warm_failed=0,
                        p99_ms=200.,capped_ms=value,rps=6.,slo=1.,mean_hit=2000,
                        decision_p99_us=0.,first_publish_p99_ms=0.)
        with patch("study.replay", side_effect=artificial):
            out = analyze(range(len(plan)), plan, SIX, RATES, PROFILES, synthetic=True)
        c = out["contrasts"]
        self.assertEqual(c["A1-A1T"]["mean_ms"]["lower"],2.)
        self.assertEqual(c["U-A1"]["mean_ms"]["upper"],-3.)
        self.assertEqual(c["S-A1"]["mean_ms"],0.)
        self.assertFalse(out["clean_for_review"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
