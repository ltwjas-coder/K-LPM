"""Run A1 checks without sockets or subprocesses. Existing evidence is read-only."""
import argparse
import ast
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEPS = {
    "M12/src/evt.py": "29f729eb11f23dc20aee4679d4e9f33de6864bd97175a6b85ca679ee29582775",
    "M12/src/m2online.py": "89209c3f9c756c40890b69a0f50c3ef9f6a97f0b44e43553e8602f2e412613f4",
    "M12/src/m2design.py": "a7025c5976c575014f196ac774971ff22459b0629856eda7192384a7f10e7980",
    "M1/src/router.py": "8b15596c6f8ffd6b722994d15d587a84d6bd9dee118273504521c960c52c3d3a",
    "M1/src/design.py": "ac7a1f3408189bb672141891e747dd6e1ad5b08a86b6f0b42cb666c798cece6b",
    "M1/src/traffic.py": "a04efb8ccf52ac27d1f504875bef93d220229b645f3167d6509dd2b260d31a54",
    "M1/src/run.py": "98bd600a032365d1485adcc9979723f107ae97a7e04033f40bef34b2f8a206f9",
    "M1/src/frozen129.json": "dafd1a2d1b4721f4d617f6b75028d95df9eeebcbacf37213206904a3444c230f",
}
SOURCES = {
    "M12/klpm_m12.zip": "2b59ac1b06877207b31b65c144f248b5c7f8f244e28cbc13d3f5bbd6c8831f17",
    "M1/klpm_m1.zip": "548326faf9709bf454564daa8790ffed61d73dcb99704e8f5aab2e5e4325cf4c",
    "A0-M1/crosscheck.py": "31251ac9a7d069a579db3b81580cd05853fcce16121282d930a50889da670f8a",
    "shared/replay_u137.py": "f9587d50f5c8a6a8b88fbb6407713bf47f782091af997f3d0433f9ea02d2f30e",
}


# SOURCES records the historical run. Validate English files separately.
LOCAL_CROSSCHECK = '72aaafd819723a30a392bb83ee0ba290825a1d50f514593bf2d1fccbde731727'
REPORT_EDITIONS = {'analysis_m1.py': ('51999a5182c9814f01b8c94b78daba34476a850dc02844b7c9ab29756209b5f6', 'e7f82187a3e034cdf8048216751645e43b4e418a4a50dd04fdc239e7540a0916'), 'stats_m1.py': ('45eae5a3e170bf65cf75416dbafb7ab9fee0586e03aca799d98e094f5d985d77', '86eb7bfdf4c0447a3e3564639820d034082e6432decaba09cbf5f24a588dfbe1')}

def check_inputs(full):
    for path, digest in (DEPS | SOURCES if full else DEPS).items():
        if path == 'A0-M1/crosscheck.py':
            digest = LOCAL_CROSSCHECK
        if sha256((ROOT / path).read_bytes()).hexdigest() != digest:
            raise ValueError("input mismatch: " + path)
    if full:
        for area, path in (("M1", "M1/klpm_m1.zip"), ("M12", "M12/klpm_m12.zip")):
            with ZipFile(ROOT / path) as z:
                for f in DEPS:
                    if f.split("/")[0] == area and (ROOT / f).read_bytes() != z.read(Path(f).name):
                        raise ValueError("frozen dependency drift: " + f)
                if area == "M1":
                    for name in ("analysis_m1.py", "stats_m1.py", "window129.py"):
                        original = z.read(name)
                        local = (ROOT / "M1/src" / name).read_bytes()
                        if name in REPORT_EDITIONS:
                            if (sha256(original).hexdigest(), sha256(local).hexdigest()) != REPORT_EDITIONS[name]:
                                raise ValueError("report edition mismatch: " + name)
                        elif original != local:
                            raise ValueError("frozen comparison code: " + name)
    for path in HERE.glob("*.py"):
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path), feature_version=(3, 10))


def guard(name, args):
    if name.startswith(("socket.", "subprocess.")) or name in ("os.system", "os.startfile"):
        raise RuntimeError("offline only: " + name)


def simulate_all():
    from a1 import ALL, CORE, require, router
    from paired import fixtures, paired_summary, simulate
    import test_a1
    suite = unittest.defaultTestLoader.loadTestsFromModule(test_a1)
    names = [t._testMethodName for group in suite for t in group]
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    require(result.wasSuccessful() and result.testsRun == len(names) and not result.skipped, "tests")
    profiles, table, _ = router.frozen(None)
    rates = {"A": 5.6, "B": 6.0}
    results = []
    for arms in (CORE, ALL):
        specs = fixtures(arms)
        counts = Counter()

        def journals():
            for spec in specs:
                host = spec["host"]
                log = simulate(spec, rates[host], profiles[host, 8], table)
                counts["arrivals"] += len(log["rows"])
                counts["events"] += len(log["events"])
                # Go through a serialization boundary to detect type/schema changes.
                yield json.loads(json.dumps(log, separators=(",", ":")))

        groups, delta = paired_summary(journals(), specs, arms, rates, profiles, synthetic=True)
        for g in groups.values():
            require(len({r["offered"] for r in g.values()}) == 1, "different arrivals")
            for r in g.values():
                counts["scored"] += r["offered"]
                counts["failed"] += r["failed"] + r["warm_failed"]
                counts["fallbacks"] += r["fallbacks"]
        require(not counts["failed"] and not counts["fallbacks"] and
                counts["events"] == 2*counts["arrivals"] and None not in delta.values(), "synthetic")
        row = dict(arms=arms, synthetic=True, trials=len(specs), paired_cells=len(groups),
                   contrasts_by_host_rep=len(delta), **counts)
        results.append(row)
        print(row, flush=True)
    return dict(tests=names, simulations=results, dependencies=DEPS)


def encoded(obj):
    return json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim-only", action="store_true", help="skip historical data")
    parser.add_argument("--base", type=Path, default=Path("D:/klpm-results"))
    parser.add_argument("--save-new", type=Path, help="write a new, previously absent directory")
    args = parser.parse_args()
    sys.addaudithook(guard)
    check_inputs(not args.sim_only)
    outputs = {"simulation.json": encoded(simulate_all())}
    if not args.sim_only:
        import replay137
        files, report = replay137.run(args.base)
        outputs.update(files)
        outputs["historical.json"] = encoded(dict(**report, dependencies=SOURCES))
        print(report, flush=True)
    if args.save_new:
        args.save_new.mkdir(exist_ok=False)
        for name, body in outputs.items():
            with (args.save_new / name).open("xb") as f:
                f.write(body.encode("utf-8"))
        print("PASS: new offline evidence", args.save_new)
    else:
        for name, body in outputs.items():
            if (HERE / "evidence" / name).read_bytes() != body.encode("utf-8"):
                raise ValueError("different result: " + name)
        print("PASS: offline evidence reproduced byte for byte", sorted(outputs))


if __name__ == "__main__":
    main()
