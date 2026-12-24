# A1 routing with a progress constraint

24 December 2026 · Offline development study

A1 and U disagree on 2,686 decisions on the Shortest trace in 1.37B. In 1,893 of them (70.48%), the predicted hit length and the count of requests awaiting their first token match across replicas. A1 keeps the alternating choice in these states. U also compares pending token volume. A comparison against H alone would miss this difference. Keep S, H and U as concurrent controls. No live A1 latency or throughput measurements are available.

## Run the checks

Use Python 3.10 or later from the repository root. The checks use the standard library and were tested on 3.13.2. The verifier blocks sockets and subprocesses and compares outputs byte for byte by default.

```sh
python -B -X utf8 A1/verify.py --sim-only
python -B -X utf8 A1/test_a1.py
```

The full command, `python -B -X utf8 A1/verify.py`, additionally needs the original M1, M12 and A0 archives and both registered 1.37 input archives. These are outside the public distribution. Use `--base DIR` to locate the input archives and `--save-new DIR` to write a new directory. Keep A1, M1 and M12 in their original relative positions.

## Policies

Let n count dispatched requests whose completion the router has yet to record. P counts those with no published first token. All arms choose the shorter queue when n differs. On a tie, let b be the global arrival index modulo 2, c the opposite replica and h the predicted hit length. Each arm evaluates every candidate on its own evolving state and commits only its actual choice.

| Arm | Rule for equal n | Implementation detail |
|---|---|---|
| S | Choose b | Shortest, even when both replicas are idle |
| H | Minimize the current prefill cost, maximize hits when idle, break ties with b | Uses the fixed M1 cost curve. Equivalent to hit priority on these data |
| U | Minimize current predicted misses plus the dispatch-time missed tokens of requests still awaiting first-token publication. Break ties with b | Remove a term at publication. When idle, maximize hits. This client proxy has no engine feedback per step and should be distinguished from LMETRIC |
| A1 | Choose c only if h(c) ≥ h(b), P(c) ≤ P(b) and at least one inequality is strict | Keep b on conflict. Favor hits when both replicas are idle |
| short_split | Add the current cost to the sum of all in-flight dispatch costs divided by 8. Minimize this score, favor hits when idle and break ties with b | Matches HW. W retains work after first token. Include only if 1.38 passes its original criteria |

[Routing and callbacks](a1.py) use `evt.Journal` and `m2online.State.consume` from M12 and `router.Online` from M1. Each trial starts with a new `Trial`. One arrival thread calls `arrive`. Under a single lock it records the cutoff and event prefix length, consumes published events and registers the choice. Concurrent senders use `deliver` with the `run.send` return convention. A first-token callback decrements P. Completion removes the request and updates the directory only on success. After all senders exit, `close` checks trailing events and outstanding work.

Missing progress feedback, duplicate callbacks, a successful response without a first token or a projection error switch subsequent decisions in that trial to S using actual `Journal.live` counts. Record errors and fallbacks. A known failure before the first token can be cleaned up normally. Retain diagnostic trials with corrupt logs, missing tails or channel faults separately from clean pairs.

The old `traffic.prefix` accepts namespace IDs up to 1791. A1 replaces only the first token of a local copy with `80000 + 16 × namespace + family`, below 128000. Checks cover byte equality over the original range, isolation across namespaces, warm-up lengths and version changes for all 16 families. Boundary tests reserve no IDs. Check vocabulary, assigned ranges and server validation before deployment.

## Validation

[Test record](evidence/simulation.json) · [Independent replay](audit.py) · [Paired simulation](paired.py) · [Tests](test_a1.py)

Eleven tests cover 2,400 input combinations, conflicts and ties, delayed or reordered publication, first token and completion between decisions, concurrent, duplicate and missing events, failures before and after the first token, timeouts, drops, resets, in-memory streaming, pairing and log tampering. Replay independently reconstructs state from events and successfully completed prefixes without using future responses.

| Simulation | Trials | Host × repeat × scenario groups | Arrivals including warm-up | Scored | EVT events |
|---|---:|---:|---:|---:|---:|
| Four arms | 96 | 24 | 67,416 | 49,868 | 134,832 |
| Five arms | 300 | 60 | 208,810 | 156,230 | 417,620 |

Both normal simulations had zero failures and fallbacks. Separate fault injection gave missing mean and P99, zero SLO attainment and a 2,000 ms capped mean when all requests failed. Artificial clocks preclude performance comparisons. The four-arm design uses a four-repeat Williams sequence. Five arms use ten forward and reverse repeats. Checks cover identical arrivals within groups, full arm sets, adjacent order, position balance and isolated IDs. Fixture sizes do not set future sample sizes.

## Replay of 1.37B

[Script](replay137.py) · [Inputs and counts](evidence/historical.json) · [Groups](evidence/shadow137.csv) · [Summary](evidence/summary137.csv) · [SHA-256](SHA256.txt)

Both hosts retain their 180 trials, original seeds and prefixes, 70% arrival rate and three scenarios. Each original policy has 120 trials and 62,388 scored states. No warm-up or scoring failures or exclusions occurred. The original logs expose first-token time at completion. We approximate visibility by `first + assumed delay < cut` while retaining original completion feedback. We report 0, 10 and 50 ms separately. No event landed exactly on a cutoff. This adds no independent observations.

- All 21 A0 counts matched in 1,080 groups. We checked 13 additional fields per group. U matched the previous script on each host under Shortest at zero delay. Feeding all 83,469 arrivals including warm-up and 166,938 proxy publications through EVT verified queues, hits, progress, U scores and candidate choices at each step. Replay cannot measure actual publication overhead.
- At zero delay on Shortest, A1 changed 4,652 S choices. Both replicas were idle in 1,449 cases. Another 1,715 improved hits on busy replicas without increasing P, and 1,488 improved progress at equal hits. Of 2,765 disagreements with H, A1 vetoed a higher-hit choice with higher P 1,277 times and switched on progress 1,488 times.
- U agreed with A1 in 2,753 of those 2,765 cases. Across all 62,388 decisions they disagreed 2,686 times (4.31%), all within 18,309 nonempty ties. Each replica had one request in 876 cases and at least two in 1,810. Relative to A1, U chose higher P in 23 cases, lower P in 315 and equal P in 2,348, including 1,893 with equal hits.

| Trace | Delay in ms | A1 vs U | A1 changes from 0 ms | U changes from 0 ms |
|---|---:|---:|---:|---:|
| Shortest | 0 | 2,686 | 0 | 0 |
| Shortest | 10 | 2,778 | 295 | 393 |
| Shortest | 50 | 3,146 | 1,242 | 1,802 |
| Split | 0 | 2,421 | 0 | 0 |
| Split | 10 | 2,469 | 323 | 397 |
| Split | 50 | 2,743 | 1,382 | 1,684 |
| guard_bayes | 0 | 2,600 | 0 | 0 |
| guard_bayes | 10 | 2,650 | 328 | 416 |
| guard_bayes | 50 | 2,886 | 1,651 | 1,961 |

Added delay changes more U choices than A1 choices in every fixed trace. This motivates measuring publication lag. Single-dispatch logs lack the other replica's TTFT, so these counts cannot estimate wins or savings on a new trajectory.

## Before live evaluation

Check 1.38 and M12 separately by host. Verify the actual LMETRIC version, feedback semantics, timing and tie order. Set development seeds, namespace ranges, repetitions, criteria and stopping rules before collecting data. Reserve A3 for independent validation.

Give all arms the same event channel. Measure TTFT from scheduled arrival, compute mean and nearest-rank P99 per trial over successes, include failures in the 2 s SLO denominator and count completions inside the measurement window for throughput. Pair control minus A1 by host and repeat, weighting scenarios equally. Report missing blocks, failures, fallback, publication lag, decision overhead and disagreement depth on each policy's trajectory.
