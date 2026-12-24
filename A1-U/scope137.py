"""Coverage and stability only. Never attach a TTFT to a shadow choice."""
from collections import Counter, defaultdict
import csv
import hashlib
import io
import json
from zipfile import ZipFile

from au import ROOT, NS, WARM, STOP, a1, extend, require

LAGS = (0, 10, 50)
NAMES = ("n tie idle_tie positive_p work_diff change one deep p_one gap_1024 gap_2048 gap_larger "
         "smaller_work_younger same_change_as_zero other_U boundary triggered full_window "
         "same_first_as_zero").split()


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def render(rows):
    out = io.StringIO(newline="")
    w = csv.DictWriter(out, list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return out.getvalue()


def measure(g):
    require((g["warm"], g["measure"]) == (30, 90) and "synthetic" not in g, "trial")
    live, first = {}, {}
    counts = {ms: Counter(dict.fromkeys(NAMES, 0)) for ms in LAGS}
    rows = g["rows"]
    for i, r in enumerate(rows):
        require(r["i"] == i and r["status"] == "ok" and
                r["cut"] <= r["first"] <= r["end"] <= r["published"], "response")
        for k in r["feedback"]:
            require(live.pop(k)["published"] <= r["cut"], "completion timing")
        q, hits = r["q"], r["hits"]
        require(q == [sum(t["side"] == j for t in live.values()) for j in (0, 1)], "queue")
        if WARM <= r["due"]-g["origin"] < STOP:
            for ms, z in counts.items():
                bound = r["cut"] - ms*10**6
                z["n"] += 1
                z["boundary"] += sum(t["first"] == bound for t in live.values())
                if q[0] != q[1]:
                    continue
                waiting, age = [], [0, 0]
                for t in live.values():
                    if t["first"] >= bound:
                        j = t["side"]
                        waiting.append((j, t["size"]-t["hits"][j]))
                        age[j] += r["cut"] - t["cut"]
                # The frozen 1.37 rows predate byown. It only affects the H comparator.
                byown = min((i % 2, 1-i % 2), key=r["own"].__getitem__)
                x = a1.choices(i, r["size"], dict(r, byown=byown), waiting)
                decision = extend(x)
                change = decision["change"]
                if ms == 0:
                    initial = change
                if not decision["tie"]:
                    z["other_U"] += x["choices"]["A1"] != x["choices"]["U"]
                    continue
                z["tie"] += 1
                z["idle_tie"] += q[0] == 0
                z["positive_p"] += x["p"][0] > 0
                z["work_diff"] += decision["margin"] != 0
                if not change:
                    continue
                s = i % 2
                require(x["p"][0] > 0 and decision["A1T"] == 1-s, "target")
                z["change"] += 1
                z["one" if q[0] == 1 else "deep"] += 1
                z["p_one"] += x["p"][0] == 1
                z["same_change_as_zero"] += initial
                z["smaller_work_younger"] += age[1-s] < age[s]
                gap = decision["margin"]
                require(gap > 0 and gap % 1024 == 0, "unexpected work gap")
                z[{1024:"gap_1024", 2048:"gap_2048"}.get(gap, "gap_larger")] += 1
                first.setdefault(ms, i)
        live[i] = r
    require(set(live) == set(g["tail"]) and len(live) == len(g["tail"]), "unapplied tail")
    for ms, idx in first.items():
        z = counts[ms]
        z["triggered"] = 1
        z["same_first_as_zero"] = int(first.get(0) == idx)
        z["full_window"] = int(idx+32 < len(rows) and rows[idx+32]["due"] < g["origin"]+STOP)
    return counts, first


def history(folder):
    meta = ROOT / "A1/evidence/historical.json"
    prior = ROOT / "A1/evidence/shadow137.csv"
    require(digest(meta) == "c80e523b7fb64186cb2bac16eb41cd6eac9774117ad407d11ec3ce151e026203" and
            digest(prior) == "37b45b4254ef89cd879c3d89b903c38e50d0fd345cdc710d92c0bd196978bffe",
            "A1 evidence changed")
    sources = json.loads(meta.read_text(encoding="utf8"))["sources"]
    def key(r):
        return tuple(str(r[k]) for k in ("host", "policy", "scene", "rep", "seed", "lag_ms"))
    with prior.open(encoding="utf-8-sig", newline="") as fp:
        expected = {key(r): r for r in csv.DictReader(fp)}
    rows, sums = [], defaultdict(Counter)
    for name, sha in sorted(sources.items()):
        host = name.split("_")[1]
        path = folder / name
        require(digest(path) == sha, "1.37 digest")
        with ZipFile(path) as z, z.open("slot02/raw/ledger.jsonl") as fp:
            state = json.loads(z.read("state.json"))
            require(state["state"] == "COMPLETED" and state["node"] == host and not state["errors"],
                    "1.37 state")
            for line in fp:
                g = json.loads(line)
                s = g["spec"]
                require(s["load"] == 70 and s["stage"] == 1372, "stage")
                counts, first = measure(g)
                for ms, x in counts.items():
                    row = dict(host=host, policy=s["policy"], scene=s["scenario"], rep=s["rep"],
                               seed=s["seed"], lag_ms=ms, first_i=first.get(ms, ""), **x)
                    old = expected.pop(key(row))
                    require(x["n"] == int(old["n"]) and x["change"] == int(old["same_hits_P_in_A1_ne_U"])
                            and x["change"] + x["other_U"] == int(old["A1_ne_U"]) and
                            x["boundary"] == int(old["exact_boundary_events"]), "reference mismatch")
                    rows.append(row)
                    for lab, scene in (("AB", "all"), (host, "all"), ("AB", s["scenario"])):
                        sums[s["policy"], ms, lab, scene].update(dict(rounds=1, **x))
    require(len(rows) == 1080 and not expected and len(sums) == 54, "historical coverage")
    totals = [dict(policy=p, lag_ms=m, host=h, scene=s, **c) for (p, m, h, s), c in sorted(sums.items())]
    return {"scope.csv": render(totals), "trials.csv": render(rows),
            "inputs.json": json.dumps(sources, indent=2, sort_keys=True) + "\n"}
