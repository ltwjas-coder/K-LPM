"""Paired shadow decisions, never a latency estimate. Historical 1.37B only."""
import csv
import io
import json
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from a1 import NS, ROOT, Trial, choices, require, router

sys.path[:0] = [str(ROOT / "A0-M1"), str(ROOT / "shared")]
import crosscheck as ref
import replay_u137 as old_u

LAGS = (0, 10, 50)
COMPARE = ("n", "idle_gain", "cache_only", "old_move", "busy_veto", "busy_keep",
           "same_hit_progress", "a1_move", "a1_vs_H", "a1_vs_HW", "veto_q11",
           "progress_q11", "exact_boundary_events")
COUNTS = COMPARE + ("busy_tie", "A1_ne_U", "same_hits_P_in_A1_ne_U", "U_agrees_on_A1_ne_H",
                    "U_ne_S", "A1_ne_U_one", "A1_ne_U_deep", "U_tie_in_A1_ne_U",
                    "U_more_P", "U_less_P", "U_same_P", "A1_flip_vs_zero", "U_flip_vs_zero")


def replay_evt(g, profile, table):
    """Inject proxy receive times into real EVT on S only. No historical EVT is claimed."""
    rows = g["rows"]
    now = [0]
    rt = Trial("S", profile, table, lambda: now[0])
    todo = sorted([(r["first"], r["i"], "first") for r in rows] +
                  [(r["published"], r["i"], "done") for r in rows])
    j = 0

    def flush(cut):
        nonlocal j
        while j < len(todo) and todo[j][0] < cut:
            at, i, kind = todo[j]
            now[0] = at
            rt.bus.publish(i, kind, at, True if kind == "done" else None)
            j += 1

    for r in rows:
        flush(r["cut"])
        now[0] = r["cut"]
        x = rt.arrive(r["due"], r["family"], r["version"], r["size"])
        require(all(x[k] == r[k] for k in ("q", "hits", "side")) and not x["fault"], "EVT S")
        x.update(status="ok")
    flush(float("inf"))
    log = rt.close()
    require(not log["fault"] and len(log["events"]) == 2*len(rows), "EVT tail")
    return log["rows"]


def shadow(g, profile, table):
    base = ref.check_trial(g, profile)
    stream = replay_evt(g, profile, table) if g["spec"]["policy"] == "shortest" else None
    live = {}
    totals = {ms: Counter(dict.fromkeys(COUNTS, 0)) for ms in LAGS}
    for r in g["rows"]:
        for k in r["feedback"]:
            del live[k]
        scored = 30*NS <= r["due"] - g["origin"] < 120*NS
        for ms in LAGS if scored else (0,):
            cut = r["cut"] - ms*10**6
            pending = [(v["side"], v["size"] - v["hits"][v["side"]])
                       for v in live.values() if v["first"] >= cut]
            feat = dict(r, byown=min((r["i"] % 2, 1 - r["i"] % 2), key=r["own"].__getitem__))
            x = choices(r["i"], r["size"], feat, pending)
            arm = x["choices"]
            a, u, s, h = (arm[k] for k in ("A1", "U", "S", "H"))
            if ms == 0:
                zero = (a, u)
                if stream is not None:
                    require(all(stream[r["i"]][k] == val for k, val in x.items()), "EVT projection")
            if not scored:
                continue
            z = totals[ms]
            m, n = r["q"]
            z["n"] += 1
            z["busy_tie"] += m == n > 0
            z["exact_boundary_events"] += sum(v["first"] == cut for v in live.values())
            z["idle_gain"] += x["reason"] == "idle_cache"
            z["cache_only"] += s != h
            z["old_move"] += arm["short_split"] != s
            z["busy_veto"] += x["reason"] == "veto"
            z["busy_keep"] += x["reason"] == "cache"
            z["same_hit_progress"] += x["reason"] == "progress"
            z["a1_move"] += a != s
            z["a1_vs_H"] += a != h
            z["a1_vs_HW"] += a != arm["short_split"]
            z["veto_q11"] += x["reason"] == "veto" and n == 1
            z["progress_q11"] += x["reason"] == "progress" and n == 1
            z["U_agrees_on_A1_ne_H"] += a != h and u == a
            z["U_ne_S"] += u != s
            z["A1_flip_vs_zero"] += a != zero[0]
            z["U_flip_vs_zero"] += u != zero[1]
            if a != u:
                require(m == n > 0, "U/A1 domain")
                z["A1_ne_U"] += 1
                z["A1_ne_U_one" if m == 1 else "A1_ne_U_deep"] += 1
                z["same_hits_P_in_A1_ne_U"] += x["hits"][0] == x["hits"][1] and x["p"][0] == x["p"][1]
                z["U_tie_in_A1_ne_U"] += x["u"][0] == x["u"][1]
                d = x["p"][u] - x["p"][a]
                z["U_more_P" if d > 0 else "U_less_P" if d < 0 else "U_same_P"] += 1
        live[r["i"]] = r
    for ms, z in totals.items():
        require(all(z[k] == base[ms][k] for k in COMPARE), "A0/M1 shadow mismatch")
        require(z["A1_ne_U"] == z["U_more_P"] + z["U_less_P"] + z["U_same_P"], "partition")
    return totals, base


def csv_text(rows):
    out = io.StringIO(newline="")
    w = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return out.getvalue()


def run(folder=Path("D:/klpm-results")):
    a0 = ROOT / "shared/evidence/A0/KLPM-A0-replay.zip"
    require(ref.digest(a0) == "5098df038d60b8e0f0e77a92241e6a140a85d23bc42fae3380e95256fbe94dc8", "A0")
    require(ref.digest(ref.M1) == ref.M1SHA, "M1")
    expected = ref.reference(a0)
    profiles, table, _ = router.frozen(ref.M1)
    report, summary, sources = [], defaultdict(Counter), {}
    dispatched = 0
    for host in "AB":
        path, = folder.glob(f"tie137_{host}_*_summary.zip")
        sources[path.name] = ref.digest(path)
        require(sources[path.name] == old_u.SHA[host] == ref.SHA137[host], "raw digest")
        checks, mine = Counter(), Counter()
        with zipfile.ZipFile(path) as z, z.open("slot02/raw/ledger.jsonl") as stream:
            state = json.loads(z.read("state.json"))
            info = json.loads(z.read("slot02/result.json"))
            require(state["state"] == "COMPLETED" and state["node"] == host and not state["errors"]
                    and info["strict_blocks"] == info["blocks"] == 180 and info["state"] == "OK",
                    "raw incomplete")
            for line in stream:
                g = json.loads(line)
                sp = g["spec"]
                require(sp["load"] == 70 and sp["stage"] == 1372, "stage")
                totals, base = shadow(g, profiles[host, 8], table)
                if sp["policy"] == "shortest":
                    old_u.analyze(g, checks)
                    mine.update(totals[0])
                    dispatched += len(g["rows"])
                for ms, z in totals.items():
                    row = dict(stage=1372, host=host, policy=sp["policy"], scene=sp["scenario"],
                               rep=sp["rep"], seed=sp["seed"], lag_ms=ms, **z)
                    prior = expected.pop(ref.key(row))
                    require(all(base[ms][k] == prior[k] for k in ref.FIELDS), "A0 counts")
                    summary[sp["policy"], ms].update(z)
                    report.append(row)
        require(checks["requests"] == mine["n"] and
                all(checks[k] == mine[k] for k in ("busy_tie", "A1_ne_U", "U_agrees_on_A1_ne_H",
                                                  "same_hits_P_in_A1_ne_U"))
                and checks["A1_ne_H"] == mine["a1_vs_H"], "U on S")
    require(not expected and len(report) == 1080, "unpaired A0")
    total = [dict(policy=p, lag_ms=ms, **z) for (p, ms), z in sorted(summary.items())]
    return {"shadow137.csv": csv_text(report), "summary137.csv": csv_text(total)}, dict(
        sources=sources, historical_trials=len(report)//3, reference_rows=len(report),
        reference_fields=len(ref.FIELDS), projection_fields=len(COMPARE),
        proxy_evt_S_including_warmup=dispatched, proxy_evt_events=dispatched*2)
