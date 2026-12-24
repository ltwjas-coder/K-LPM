"""Read-only 1.37B audit for M3. No counterfactual latencies, no GPU calls."""
import argparse
import csv
import hashlib
import json
import zipfile
from pathlib import Path
from statistics import mean

FILES = {
    "A": ("tie137_A_20261223_092748_summary.zip",
          "12c6865bfd6918f8d6606fb4b5fb4aa1fc58f5c459b6005a02272937d424024b"),
    "B": ("tie137_B_20261223_092751_summary.zip",
          "078cf64696ea48e00958be2f1d0beacf9b63db658a00b6f19aa2a146de51cf4c"),
}
SCENES = ("poisson_fixed", "poisson_mix", "burst_mix")
POLICIES = ("shortest", "split")
WINDOWS = (1, 8, 16, 32, 64)


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def archive(root, host):
    name, digest = FILES[host]
    path = root / name
    with path.open("rb") as f:
        h = hashlib.sha256()
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    check(h.hexdigest() == digest, f"unexpected archive {name}")
    with zipfile.ZipFile(path) as z, z.open("slot02/raw/ledger.jsonl") as stream:
        for line in stream:
            run = json.loads(line)
            if run["spec"]["policy"] in POLICIES:
                yield run


def scan(host, run):
    s = run["spec"]
    pol, scene = s["policy"], s["scenario"]
    key = dict(host=host, rep=s["rep"], seed=s["seed"], scene=scene, policy=pol)
    check((s["stage"], s["load"], run["warm"], run["measure"]) == (1372, 70, 30, 90), key)
    check(s["seed"] == 137200070 + 10000*(host == "B") + 100*s["rep"], key)
    rows = run["rows"]
    scored, agenda, pending, seen = [], [], {}, set()
    for i, r in enumerate(rows):
        delta = r["due"] - run["origin"]
        check(r["i"] == i and r["version"] == i//64 and r["status"] == "ok", key)
        check(0 <= delta < 120*10**9 and (i == 0 or r["due"] >= rows[i-1]["due"]), key)
        agenda.append((delta, r["family"], r["version"], r["size"]))
        for k in r["feedback"]:
            side, f, v = pending.pop(k)
            seen.add((f, v, side))
        q = [sum(t[0] == j for t in pending.values()) for j in range(2)]
        f, v = r["family"], r["version"]
        hits = [3072 if (f, v, j) in seen or (v == 0 and f % 2 == j) else 2048 for j in range(2)]
        shortest = min(range(2), key=lambda j: (q[j], j != i % 2))
        check(q == r["q"] and hits == r["hits"] and shortest == r["shortest"], key)
        if pol == "shortest":
            check(r["side"] == shortest, key)
        pending[i] = r["side"], f, v
        if delta >= 30*10**9:
            scored.append(r)
    trial = dict(**key, requests=len(scored), idle=0, idle_unequal=0, idle_switch=0,
                 busy_tie_switch=0, unequal_switch=0, first_i="", complete32=0, disjoint32=0)
    results, next_free = [], 0
    for pos, r in enumerate(scored):
        i = r["i"]
        idle = r["q"] == [0, 0]
        if not idle:
            trial["busy_tie_switch" if r["q"][0] == r["q"][1] else "unequal_switch"] += int(r["side"] != r["shortest"])
            continue
        trial["idle"] += 1
        h = r["hits"]
        high = int(h[1] > h[0]) if h[0] != h[1] else i % 2
        check(r["side"] == (i % 2 if pol == "shortest" else high), key)
        trial["idle_unequal"] += int(h[0] != h[1])
        if high == i % 2:
            continue
        if not results:
            trial["first_i"] = i
        trial["idle_switch"] += 1
        n = len(scored)-1-pos
        rest = scored[pos+1:pos+65]
        same = [x for x in rest if x["family"] == r["family"]]
        exact = [x for x in same if x["version"] == r["version"]]
        low = 1-high
        a = dict(**key, i=i, family=r["family"], version=r["version"], size=r["size"],
                 phase=i % 64, remaining_version=63-i % 64, low=low, observed_side=r["side"],
                 observed_hit=r["hit"], first=int(not results), future_n=n,
                 disjoint32=int(n >= 32 and i >= next_free))
        if a["disjoint32"]:
            next_free = i + 33
        trial["complete32"] += int(n >= 32)
        trial["disjoint32"] += a["disjoint32"]
        for w in WINDOWS:
            for label, group in (("family", same), ("exact", exact)):
                a[f"{label}{w}"] = sum(x["i"] <= i+w for x in group) if n >= w else ""
        # These follow-up observations belong only to the recorded policy.
        # They must not be used to select pairs for the experiment.
        ret = exact[0] if exact and exact[0]["i"] <= i+32 else None
        nxt = rest[0] if rest else None
        a.update(anchor_ns=r["first"]-r["due"],
                 return_ns=ret["first"]-ret["due"] if ret else "",
                 prior32_ns=sum(x["first"]-x["due"] for x in scored[pos-32:pos]) if pos >= 32 else "",
                 future32_ns=sum(x["first"]-x["due"] for x in rest[:32]) if n >= 32 else "",
                 next_gap_ms=round((nxt["due"]-r["due"])/1e6, 6) if nxt else "",
                 next_cut_before_done=int(nxt["cut"] < r["published"]) if nxt else "",
                 next_cut_before_first=int(nxt["cut"] < r["first"]) if nxt else "",
                 return_step=ret["i"]-i if ret else "",
                 return_after_done=int(ret["cut"] > r["published"]) if ret else "",
                 return_to_low=int(ret["side"] == low) if ret else "",
                 return_hit=ret["hit"] if ret else "",
                 return_low_before_done=int(ret["side"] == low and ret["cut"] < r["published"]) if ret else "")
        results.append(a)
    return trial, results, agenda


def summarize(rows):
    for pol in POLICIES:
        data = [r for r in rows if r["policy"] == pol]
        for pop in ("all", "first", "disjoint32"):
            for axis, val in [("all", "all"), ("host", "A"), ("host", "B"),
                              *(("scene", s) for s in SCENES), ("phase", "0-31"), ("phase", "32-63")]:
                def select(r):
                    if pop != "all" and not r[pop]:
                        return False
                    if axis == "phase":
                        return (r["phase"] < 32) == (val == "0-31")
                    return axis == "all" or r[axis] == val
                base = list(filter(select, data))
                for w in WINDOWS:
                    if pop == "disjoint32" and w != 32:
                        continue
                    sub = [r for r in base if r["future_n"] >= w]
                    fam, ver = f"family{w}", f"exact{w}"
                    nf = sum(r[fam] > 0 for r in sub)
                    nv = sum(r[ver] > 0 for r in sub)
                    out = dict(policy=pol, population=pop, axis=axis, value=val, horizon=w,
                               anchors=len(base), complete=len(sub), incomplete=len(base)-len(sub),
                               family_any=nf, exact_any=nv, changed_only=nf-nv, no_family=len(sub)-nf,
                               family_returns=sum(r[fam] for r in sub), exact_returns=sum(r[ver] for r in sub))
                    if w == 32:
                        ret = [r for r in sub if r[ver]]
                        low = [r for r in ret if r["return_to_low"]]
                        check(all(r["return_step"] != "" for r in ret), "return gap")
                        longer = [r for r in sub if r["future_n"] >= 64]
                        out.update(complete64_common=len(longer),
                                   exact32_common=sum(bool(r["exact32"]) for r in longer),
                                   exact64_common=sum(bool(r["exact64"]) for r in longer))
                        out.update(next_before_first=sum(r["next_cut_before_first"] for r in sub),
                                   next_before_done=sum(r["next_cut_before_done"] for r in sub),
                                   no_exact_before_done=sum(not r[ver] and r["next_cut_before_done"] for r in sub),
                                   first_return_after_done=sum(r["return_after_done"] for r in ret),
                                   first_return_low=len(low),
                                   first_return_low_hit3072=sum(r["return_hit"] >= 3072 for r in low),
                                   first_return_low_after_done=sum(r["return_after_done"] for r in low),
                                   expected_anchor_hit=sum(r["observed_hit"] == (2048 if pol == "shortest" else 3072) for r in sub))
                    yield out


def paired(rows):
    """Same planned request and same observed idle/hit direction in both histories."""
    index = {}
    for r in rows:
        k = tuple(r[key] for key in ("host", "seed", "scene", "i"))
        index.setdefault(k, {})[r["policy"]] = r
    for k, pair in sorted(index.items()):
        if len(pair) != 2:
            continue
        s, t = pair["shortest"], pair["split"]
        keys = ("host", "rep", "seed", "scene", "i", "family", "version", "size",
                "low", "future_n", "exact32", "family32", "return_step")
        check(all(s[field] == t[field] for field in keys), k)
        complete = s["future_n"] >= 32
        returned = s["return_step"] != ""
        label = ("short" if not complete else "no_return" if not returned else
                 "".join("L" if a["return_to_low"] else "H" for a in (s, t)))
        out = {key: s[key] for key in keys}
        out["class_s_split"] = label
        for name, a in (("s", s), ("split", t)):
            for field in ("observed_hit", "return_after_done", "return_hit"):
                out[f"{name}_{field}"] = a[field]
        delta = t["observed_hit"] - s["observed_hit"]
        out["split_minus_s_anchor_tokens"] = delta
        out["split_minus_s_return_tokens"] = t["return_hit"] - s["return_hit"] if returned else ""
        out["net_two_requests_tokens"] = delta + out["split_minus_s_return_tokens"] if returned else ""
        # Historical descriptions only. Not M3 potential outcomes. Sign matches the M3 plan.
        out["s_minus_split_anchor_ns"] = s["anchor_ns"]-t["anchor_ns"]
        out["s_minus_split_return_ns"] = s["return_ns"]-t["return_ns"] if returned else ""
        out["s_minus_split_prior32_ns"] = s["prior32_ns"]-t["prior32_ns"] if s["prior32_ns"] != "" else ""
        out["s_minus_split_future32_ns"] = s["future32_ns"]-t["future32_ns"] if complete else ""
        yield out


def descriptions(pairs):
    full = [r for r in pairs if r["class_s_split"] != "short"]
    both = [r for r in full if r["s_minus_split_prior32_ns"] != ""]
    groups = {"all": full, "both_windows": both, "both_A": [r for r in both if r["host"] == "A"],
              "both_B": [r for r in both if r["host"] == "B"]}
    for label in ("HH", "LH", "HL", "LL", "no_return"):
        groups[label] = [r for r in full if r["class_s_split"] == label]
    groups["LL_after_both"] = [r for r in groups["LL"] if r["s_return_after_done"] and r["split_return_after_done"]]
    last = {}
    disjoint = []
    for r in both:
        k = r["host"], r["seed"], r["scene"]
        if r["i"] > last.get(k, -65) + 64:
            last[k] = r["i"]
            disjoint.append(r)
    groups["disjoint65"] = disjoint
    for label, sub in groups.items():
        report = dict(group=label, n=len(sub),
                      anchor_faster_split=sum(r["s_minus_split_anchor_ns"] > 0 for r in sub),
                      return_cancel=sum(r["net_two_requests_tokens"] == 0 for r in sub))
        for part in ("anchor", "return", "prior32", "future32"):
            key = f"s_minus_split_{part}_ns"
            vals = [r[key] for r in sub if r[key] != ""]
            report[part + "_n"] = len(vals)
            report[part + "_mean_ms"] = round(mean(vals)/1e6, 6) if vals else ""
        yield report


def write(path, rows):
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=Path("D:/klpm-results"))
    p.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "evidence")
    args = p.parse_args()
    trials, rows = [], []
    for host in FILES:
        groups, agendas = set(), {}
        for run in archive(args.root, host):
            t, events, agenda = scan(host, run)
            k = t["rep"], t["scene"]
            check(agendas.setdefault(k, agenda) == agenda, f"arrival mismatch {host} {k}")
            check((*k, t["policy"]) not in groups, "duplicate trial")
            groups.add((*k, t["policy"]))
            trials.append(t)
            rows.extend(events)
        check(groups == {(i, scene, pol) for i in range(20) for scene in SCENES for pol in POLICIES}, host)
    totals = {}
    for pol in POLICIES:
        sub = [t for t in trials if t["policy"] == pol]
        totals[pol] = {k: sum(t[k] for t in sub) for k in ("requests", "idle", "idle_unequal",
            "idle_switch", "busy_tie_switch", "unequal_switch", "complete32", "disjoint32")}
        check(totals[pol]["requests"] == 62388, pol)
    check(totals["shortest"]["idle_switch"] == 1449, "prior S anchor count")
    print(json.dumps(totals, indent=2))
    args.out.mkdir(parents=True, exist_ok=True)
    pairs = list(paired(rows))
    for name, result in [("trials", trials), ("anchors", rows), ("summary", list(summarize(rows))),
                         ("paired", pairs), ("diagnostic", list(descriptions(pairs)))]:
        write(args.out / (name + ".csv"), result)


if __name__ == "__main__":
    main()
