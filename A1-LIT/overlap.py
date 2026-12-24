"""Read-only decomposition of two binary choices already counted on 1.37B."""
from collections import Counter, defaultdict
import csv
import hashlib
import io
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "A1" / "evidence"
HASH = {
    "shadow137.csv": "37b45b4254ef89cd879c3d89b903c38e50d0fd345cdc710d92c0bd196978bffe",
    "summary137.csv": "acbc672b325f6bbd91740ad9fed6f62b8bdf5701573fc6a06fe7fb93ccb28294",
}
FIELDS = ("n", "a1_move", "U_ne_S", "A1_ne_U", "same_hits_P_in_A1_ne_U")


def read(name):
    data = (SOURCE / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != HASH[name]:
        raise ValueError("Input changed: " + name)
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))


def split(row):
    n, a, u, diff, tied = (int(row[k]) for k in FIELDS)
    both, rem = divmod(a + u - diff, 2)
    x = dict(n=n, neither=n - a - u + both, both=both, A1_only=a - both,
             U_only=u - both, same_hits_P_U_only=tied, other_U_only=u - both - tied)
    if rem or min(x.values()) < 0 or x["A1_only"] + x["U_only"] != diff:
        raise ValueError("Inconsistent binary marginals")
    return x


def table():
    groups = defaultdict(Counter)
    rows = read("shadow137.csv")
    for row in rows:
        groups[row["policy"], row["lag_ms"]].update(split(row))
    if len(rows) != 1080 or len(groups) != 9:
        raise ValueError("Unexpected 1.37B coverage")
    results = []
    for row in read("summary137.csv"):
        policy, lag = row["policy"], row["lag_ms"]
        x = split(row)
        if dict(groups.pop((policy, lag))) != x:
            raise ValueError("Mismatch against grouped counts")
        results.append(dict(policy=policy, lag_ms=lag, **x))
    if groups:
        raise ValueError("Missing totals")
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, list(results[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(results)
    return out.getvalue().encode("utf-8")


if __name__ == "__main__":
    data = table()
    path = HERE / "overlap.csv"
    if path.exists() and data != path.read_bytes():
        raise ValueError("Existing breakdown differs")
    sys.stdout.buffer.write(data)
