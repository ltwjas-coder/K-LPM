"""Analyze local, pre-planned A1-U journals. No service, scheduler or transport."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

from verify_local import dependencies, guard, encoded


def run(config, ledger, simulated):
    from au import router, require
    from study import analyze
    plan = json.loads(config.read_bytes())
    require(plan["synthetic"] is simulated and plan["study"] == "A1-U", "source declaration")
    digest = sha256()
    profiles, _, _ = router.frozen(None)
    def logs():
        with ledger.open("rb") as stream:
            for line in stream:
                digest.update(line)
                yield json.loads(line)
    out = analyze(logs(), plan["specs"], tuple(plan["arms"]), plan["rates"],
                  profiles, synthetic=simulated)
    out["journal_sha256"] = digest.hexdigest()
    out["plan_sha256"] = sha256(config.read_bytes()).hexdigest()
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan", type=Path)
    p.add_argument("ledger", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--synthetic", action="store_true", help="only accept simulation inputs")
    args = p.parse_args()
    sys.addaudithook(guard)
    dependencies()
    result = run(args.plan, args.ledger, args.synthetic)
    with args.output.open("xb") as fp:
        fp.write(encoded(result).encode())
    print("Validated", len(result["trials"]), "trials. Synthetic:", result["synthetic"])


if __name__ == "__main__":
    main()
