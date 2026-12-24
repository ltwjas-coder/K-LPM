"""KLPM A0. Descriptive on-policy state counts only. Python 3.10+, no extra packages.
Run with two completed 1.37 or two 1.38 summary archives as positional arguments.
Optional --csv FILE saves counts by host, repetition, scene, trajectory and signal lag.
Use only after checking the official report. Never loads code from input archives.
"""
import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZipFile

PLANS = {
    '1.37': (1372, 'slot02/', 20, ('shortest', 'split', 'guard_bayes')),
    '1.38': (138, 'slot01/', 16, ('shortest', 'short_split', 'rotate', 'split')),
}
SCENES = ('poisson_fixed', 'poisson_mix', 'burst_mix')
DELAYS = (0, 10, 50)  # ms. Hypothetical event visibility delays, not measured jitter.
COLUMNS = ('n tie idle one one_early one_phase one_phase_parity one_phase_early '
           'one_phase_old one_phase_pick one_phase_cache_move one_phase_cache_against '
           'old_move old_same_hit cache_only idle_gain busy_gain busy_veto '
           'busy_keep same_hit_progress a1_move').split()


def check(ok, why):
    if not ok:
        raise ValueError(why)


def a1(i, q, hit, waiting):
    """Conservative change from Shortest on ties only. No outcome information."""
    if q[0] != q[1]:
        return int(q[0] > q[1])
    b = i % 2
    c = 1 - b
    if (hit[c] >= hit[b] and waiting[c] <= waiting[b]
            and (hit[c] > hit[b] or waiting[c] < waiting[b])):
        return c
    return b


def trial(log):
    check((log['warm'], log['measure']) == (30, 90) and not log.get('synthetic'),
          'wrong window or synthetic')
    rows = log['rows']
    out = {ms: Counter(dict.fromkeys(COLUMNS, 0)) for ms in DELAYS}
    pending = [{}, {}]
    last = 0
    for i, r in enumerate(rows):
        now = r['cut']
        check(i == r['i'] and now >= last and r['status'] == 'ok', 'require clean ordered trace')
        check(now <= r['start'] <= r['first'] <= r['end'] <= r['published'], 'clock order')
        for j in r['feedback']:
            check(0 <= j < i and rows[j]['published'] <= now, 'invalid completion')
            del pending[rows[j]['side']][j]
        q, hit = r['q'], r['hits']
        check(q == list(map(len, pending)), 'pending count')
        check(all(p['published'] >= now for group in pending for p in group.values()), 'missed completion')
        b = i % 2
        c = 1 - b
        tie = q[0] == q[1]
        ref = b if tie else int(q[0] > q[1])
        check(ref == r['shortest'], 'reference')
        if log['spec']['policy'] == 'shortest':
            check(r['side'] == ref, 'Shortest dispatch')
        t = r['due'] - log['origin']
        if 30_000_000_000 <= t < 120_000_000_000:
            for ms, cnt in out.items():
                cnt['n'] += 1
                if not tie:
                    continue
                cnt['tie'] += 1
                cnt['idle'] += q[0] == 0
                # Select events using only stamps strictly before this decision.
                cutoff = now - ms * 1_000_000
                waiting = [sum(p['first'] >= cutoff for p in group.values()) for group in pending]
                old = r['byhit'] if not q[0] else r['bycost']
                more = hit[c] > hit[b]
                same = hit[c] == hit[b]
                worse = waiting[c] > waiting[b]
                cnt['old_move'] += old != b
                cnt['old_same_hit'] += old != b and same
                cnt['cache_only'] += more
                cnt['idle_gain'] += more and q[0] == 0
                cnt['busy_gain'] += more and q[0] > 0
                cnt['busy_veto'] += more and worse
                cnt['busy_keep'] += more and q[0] > 0 and not worse
                cnt['same_hit_progress'] += same and waiting[c] < waiting[b]
                cnt['a1_move'] += a1(i, q, hit, waiting) != b
                if q[0] == 1:
                    cnt['one'] += 1
                    sent = [next(iter(group.values()))['cut'] for group in pending]
                    early = int(sent[1] < sent[0])
                    cnt['one_early'] += b == early
                    if waiting[0] != waiting[1]:
                        lead = int(waiting[1] < waiting[0])
                        cnt['one_phase'] += 1
                        cnt['one_phase_parity'] += b == lead
                        cnt['one_phase_early'] += early == lead
                        cnt['one_phase_old'] += old == lead
                        cnt['one_phase_pick'] += r['side'] == lead
                        cnt['one_phase_cache_move'] += old != b and more
                        cnt['one_phase_cache_against'] += old != b and more and b == lead
        pending[r['side']][i] = r
        last = now
    for j in log['tail']:
        del pending[rows[j]['side']][j]
    check(not any(pending), 'missing final feedback')
    for cnt in out.values():
        check(cnt['a1_move'] == cnt['idle_gain'] + cnt['busy_keep'] + cnt['same_hit_progress'],
              'A1 decomposition')
        check(cnt['busy_gain'] == cnt['busy_keep'] + cnt['busy_veto'], 'cache decomposition')
    return out


def audit(paths):
    records = []
    nodes = set()
    exp = None
    for path in paths:
        with path.open('rb') as fp:
            h = hashlib.sha256()
            for block in iter(lambda: fp.read(1 << 20), b''):
                h.update(block)
            print(path.name, h.hexdigest())
        with ZipFile(path) as z:
            check(len(z.namelist()) == len(set(z.namelist())) and
                  sum(i.file_size for i in z.infolist()) < 1536 * 1024**2, 'archive structure')
            st = json.loads(z.read('state.json'))
            node = st['node']
            check(node in ('A', 'B') and node not in nodes and st['state'] == 'COMPLETED'
                  and not st['errors'], 'require one completed archive per host')
            nodes.add(node)
            if exp is None:
                exp = st['experiment']
            check(exp in PLANS and st['experiment'] == exp, 'unmatched experiment')
            stage, slot, reps, policies = PLANS[exp]
            result = json.loads(z.read(slot + 'result.json'))
            expect = {(p, sc, i) for p in policies for sc in SCENES for i in range(reps)}
            check(result['host'] == node and result['state'] == 'OK'
                  and result['stage'] == stage and result['blocks'] == result['strict_blocks'] == len(expect),
                  'incomplete stage')
            with z.open(slot + 'raw/ledger.jsonl') as ledger:
                for line in ledger:
                    log = json.loads(line)
                    s = log['spec']
                    key = s['policy'], s['scenario'], s['rep']
                    check(key in expect and s['stage'] == stage and s['load'] == 70, 'unexpected trial')
                    expect.remove(key)
                    for ms, cnt in trial(log).items():
                        records.append(dict(stage=stage, host=node, policy=key[0], scene=key[1],
                                            rep=key[2], seed=s['seed'], lag_ms=ms, **cnt))
            check(not expect, 'missing trials')
    check(nodes == {'A','B'}, 'host coverage')
    return records


def grouped(records, names):
    buckets = defaultdict(Counter)
    for row in records:
        buckets[tuple(row[k] for k in names)].update({k: row[k] for k in COLUMNS})
    return sorted(buckets.items())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('archives', type=Path, nargs=2)
    p.add_argument('--csv', type=Path)
    args = p.parse_args()
    records = audit(args.archives)
    for key, cnt in grouped(records, ('policy','lag_ms')):
        print(key, json.dumps(dict(cnt)))
    if args.csv:
        with args.csv.open('x', encoding='utf-8-sig', newline='') as fp:
            w = csv.DictWriter(fp, fieldnames=list(records[0]))
            w.writeheader()
            w.writerows(records)
    print('State overlap diagnostics only. No causal or counterfactual TTFT estimates.')


if __name__ == '__main__':
    main()
