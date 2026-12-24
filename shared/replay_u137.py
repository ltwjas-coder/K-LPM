"""Read only 1.37B Shortest states. A1 and U are shadow choices, not TTFT estimates."""
from collections import Counter
from pathlib import Path
import hashlib
import json
import zipfile

BASE = Path("D:/klpm-results")
SHA = {"A": "12c6865bfd6918f8d6606fb4b5fb4aa1fc58f5c459b6005a02272937d424024b",
       "B": "078cf64696ea48e00958be2f1d0beacf9b63db658a00b6f19aa2a146de51cf4c"}


def analyze(g, out):
    live = {}
    for row in g["rows"]:
        for idx in row["feedback"]:
            del live[idx]
        n, m = row["q"]
        if 30e9 <= row["due"] - g["origin"] < 120e9:
            out["requests"] += 1
            if n == m and n > 0:
                out["busy_tie"] += 1
                s = row["i"] % 2
                c = 1 - s
                hits = row["hits"]
                p = [0, 0]
                cost = [row["size"] - v for v in hits]
                for prev in live.values():
                    j = prev["side"]
                    if prev["first"] >= row["cut"]:
                        p[j] += 1
                        cost[j] += prev["size"] - prev["hits"][j]
                h = c if hits[c] > hits[s] else s
                a = c if hits[c] >= hits[s] and p[c] <= p[s] and (hits[c],p[c]) != (hits[s],p[s]) else s
                u = c if cost[c] < cost[s] else s
                out["A1_ne_H"] += a != h
                out["U_agrees_on_A1_ne_H"] += a != h and u == a
                out["A1_ne_U"] += a != u
                out["same_hits_P_in_A1_ne_U"] += a != u and hits[0] == hits[1] and p[0] == p[1]
        live[row["i"]] = row


def main():
    total = Counter()
    for host, sha in SHA.items():
        path, = BASE.glob(f"tie137_{host}_*_summary.zip")
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError(f"Unexpected source: {path}")
        out = Counter()
        with zipfile.ZipFile(path) as z, z.open("slot02/raw/ledger.jsonl") as stream:
            for line in stream:
                g = json.loads(line)
                if g["spec"]["policy"] == "shortest":
                    out["rounds"] += 1
                    analyze(g, out)
        print(host, dict(out))
        total.update(out)
    print("AB", dict(total))


if __name__ == "__main__":
    main()
