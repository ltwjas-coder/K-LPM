"""Offline validation entry point. Does not contact an inference service."""
import argparse
import ast
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
# The simulation record identifies the original experiment. The localized
# manifest covers the English documentation and validation files.
EDITION_SHA = "c47130fb99523332ebca795323db1cf757ce457bba2ec8de1a03e3d7d4d4467a"
BASE_SHA = "80f80e1f4583e29b5b1a42bbc61816bf4c2792f133c6f6af4ff9fbfb35eb21f9"


def guard(event, args):
    if event.startswith(("socket.", "subprocess.")) or event in ("os.system", "os.startfile"):
        raise RuntimeError("Offline verification only: " + event)


def dependencies():
    index = ROOT / "A1/SHA256.txt"
    if sha256(index.read_bytes()).hexdigest() != EDITION_SHA:
        raise ValueError("A1 manifest mismatch")
    files = ["A1/SHA256.txt"]
    for line in index.read_text(encoding="ascii").splitlines():
        digest, name = line.split("  ")
        if not name.startswith("A1/") or name in (
                "A1/a1.py", "A1/paired.py", "A1/audit.py", "A1/evidence/historical.json",
                "A1/evidence/shadow137.csv"):
            if sha256((ROOT / name).read_bytes()).hexdigest() != digest:
                raise ValueError("Dependency changed: " + name)
            files.append(name)
    for p in HERE.glob("*.py"):
        ast.parse(p.read_text(encoding="utf-8"), filename=str(p), feature_version=(3, 10))
    return files


def simulate_all():
    from au import router, require, FIVE, SIX, SINGLE
    from study import fixture_plan, analyze
    from fixtures import fake
    from scope137 import render
    import test_au
    suite = unittest.defaultTestLoader.loadTestsFromModule(test_au)
    names = [test._testMethodName for group in suite for test in group]
    results = unittest.TextTestRunner(verbosity=1).run(suite)
    require(results.wasSuccessful() and not results.skipped and len(names) == results.testsRun, "tests")
    profiles, table, _ = router.frozen(None)
    rates = {"A":5.6, "B":6.0}
    outputs = {}
    runs = []
    for arms in (FIVE, SIX, (SINGLE,)):
        counts = Counter()
        plan = fixture_plan(arms)
        name = "first" if arms == (SINGLE,) else str(len(arms))
        outputs["fixture-" + name + ".csv"] = render(plan)
        def journals():
            for s in plan:
                h = s["host"]
                log = fake(s, rates[h], profiles[h,8], table)
                counts["arrivals"] += len(log["rows"])
                counts["events"] += len(log["events"])
                counts["fallbacks"] += log["fallbacks"]
                yield log
        result = analyze(journals(), plan, arms, rates, profiles, synthetic=True)
        require(result["synthetic"] and not result["performance_claim_allowed"]
                and not (result["failed"] or result["warm_failed"] or counts["fallbacks"])
                and counts["events"] == 2*counts["arrivals"], "fixture issue")
        info = dict(arms=arms, synthetic=True, trials=len(plan), cells=result["pairs"],
                    scored=sum(r["offered"] for r in result["trials"]), failed=result["failed"], **counts)
        if arms == (SINGLE,):
            for k in ("assignments", "not_triggered", "short_window"):
                info[k] = result[k]
            require(min(info["assignments"]) > 0 and sum(info["assignments"]) +
                    info["not_triggered"] == len(plan), "randomization")
        else:
            for contrast in ("A1-A1T", "U-A1"):
                c = result["contrasts"][contrast]
                require(len(c["blocks"]) == len(plan)//(3*len(arms)) and
                        all(x is not None for x in c["mean_ms"].values()), "block count")
            info["bootstrap_per_primary"] = 16000
            for arm in arms:
                rows = [r for r in result["trials"] if r["spec"]["policy"] == arm]
                n = sum(r["coverage"]["change"] for r in rows)
                m = sum(r["coverage"]["actual_override"] for r in rows)
                require(n > 0 and 0 <= m <= n, "coverage")
                if arm != "short_split":
                    require(m == (n if arm in ("A1T","U") else 0), "tie selection")
            info["blocks_per_primary"] = len(c["blocks"])
        runs.append(info)
        print(info, flush=True)
    outputs["simulation.json"] = encoded(dict(tests=names, simulations=runs, base_manifest=BASE_SHA))
    return outputs


def encoded(x):
    return json.dumps(x, indent=2, sort_keys=True) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base", type=Path, default=Path("D:/klpm-results"))
    p.add_argument("--sim-only", action="store_true")
    p.add_argument("--save-new", type=Path, help="new folder only")
    args = p.parse_args()
    sys.addaudithook(guard)
    dependencies()
    outputs = simulate_all()
    if not args.sim_only:
        from scope137 import history
        from agecheck import verify_age
        data = history(args.base)
        outputs.update(data)
        counts = verify_age(args.base, data)
        outputs["agecheck.json"] = encoded(counts)
        print("1.37B check", counts, flush=True)
    if args.save_new:
        args.save_new.mkdir(exist_ok=False)
        for name, body in outputs.items():
            with (args.save_new / name).open("xb") as fp:
                fp.write(body.encode("utf8"))
    else:
        for name, body in outputs.items():
            if (HERE / "evidence" / name).read_bytes() != body.encode("utf8"):
                raise ValueError("Evidence mismatch: " + name)
    print("PASS", "new evidence" if args.save_new else "byte-identical", sorted(outputs))


if __name__ == "__main__":
    main()
