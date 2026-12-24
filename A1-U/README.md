# A1-U and the value of pending tokens in three-way ties

24 December 2026 · Offline development study

On the Shortest trace in 1.37B, using pending token volume to break a three-way tie would change 1,893 of 62,388 scored choices. In 1,845 of those cases (97.46%), the replica with less estimated work also had later average dispatch times among requests awaiting a first token. It may have made less progress. These logs cannot show the queue, batch or cache changes that would follow a different choice. The effect on overall time to first token (TTFT) remains open.

## Isolating the decision

A1 and U differ in multiple states. Add A1T to isolate the effect of pending work while retaining A1, U, S and H. Add short_split only if 1.38 passes its original criteria. Use one concurrent design, with all arms measured in the same study.

All arms choose the shorter queue when in-flight counts n differ. When n matches, the alternating choice follows the parity of the global arrival index.

| Arm | Rule on equal n |
|---|---|
| S | Alternate |
| H | Minimize the M1 prefill cost, maximize hits when both idle, alternate on ties |
| A1 | Switch from the alternating choice only if predicted hits h are at least as high, the unpublished first-token count P is at most as high and at least one improves strictly |
| A1T | Follow A1 except when h and P also match. Then minimize pending work, retaining A1 on a tie |
| U | Minimize current predicted misses plus pending work, alternating on ties |
| short_split (conditional) | M1 HW, including all estimated in-flight costs scaled by the batch limit |

n counts dispatched requests without recorded completion. Pending work B sums predicted misses **at dispatch** for in-flight requests without a published first token. Publication removes a term. Only successful completion updates the hit directory. When h matches, U ranks solely by B. B ignores completed prefill work and decode load. True remaining GPU work is unknown.

Suppose parity points left and both sides have n = 2, h = 2,048 and P = 1. Pending requests have 6,144 predicted misses on the left and 4,096 on the right. A1 chooses left, A1T and U choose right. At 4,096 on both sides, all three choose left. When P differs, A1T follows A1 and U may diverge.

## Two separate evaluations

### Sustained policies

Every arm routes from warm-up onward using its own state. Use 30 s warm-up, 90 s scoring, 30 s drain, 70% of calibrated capacity, fixed-length Poisson, mixed-length Poisson and bursty mixed-length arrivals, and 16 output tokens. Arms share arrival schedules, lengths, families and versions within host, repeat and scenario, with separate prefix namespaces. Williams sequences balance position and adjacent order. The fixtures cover one cycle each, ten repeats for five arms and six for six arms. Live sample sizes remain open.

| Primary mean TTFT difference | Meaning of a positive value |
|---|---|
| A1 − A1T | Using pending work on three-way ties reduces overall mean TTFT |
| U − A1 | A1 is faster overall than U |

Include all planned scoring arrivals regardless of eligibility. Measure from scheduled arrival. Compute mean and nearest-rank P99 over successes per trial. Pair within host and repeat, weighting scenarios and hosts equally. Resample complete repeat blocks within hosts 16,000 times. Report a two-sided 97.5% percentile interval for each primary difference. Only a strictly positive first interval supports incremental benefit.

Keep missing trials, mismatches, journal faults and fallbacks out of clean comparisons and report them. Count failures in the 2 s SLO denominator and charge 2 s in the capped mean. A trial without successes has no uncapped mean or corresponding interval. Review every failure before interpreting performance. Secondary outcomes include A1T − U, S and H controls, tail latency, throughput, hits, decision cost, publication lag and coverage by arm. Conditional means from different trajectories cannot identify intervention effects.

### One intervention

In `first` mode, start with A1. After warm-up, lock the first snapshot where n, h and P match and U strictly prefers the opposite side. Use an independent 1:1 draw, with 0 retaining A1 and 1 switching to U. Restore A1 afterward and allow states to diverge. Compare group 0 minus group 1 for the target, the next 32 arrivals, the combined 33 and capped outcomes. Keep trials without a trigger, failures after assignment and short windows. Never redraw or pad. Omit a contrast when a group or required value is missing. This tests feasibility separately from sustained policy performance.

## Historical coverage and dispatch age

[54 strata](evidence/scope.csv) · [1,080 trial records](evidence/trials.csv) · [Independent check](evidence/agecheck.json) · [Input hashes](evidence/inputs.json)

Reuse all 180 trials per host, 120 per original policy, with original seeds, schedules and prefixes. No exclusions or failures occurred in warm-up or scoring. Reconstruct in-flight state from completion feedback. Count a first token only when receipt plus assumed delay strictly precedes the cutoff. Every group agrees with A1 replay and the A1-LIT definition. No holdout data were used. Keep traces and delay assumptions separate. None measures a live A1, U or A1T run.

| Trace at zero delay | Three-way ties including idle | Ties with P > 0 | Different B | A1T changes | Switches to later dispatch | First triggers / full windows |
|---|---:|---:|---:|---:|---:|---:|
| Shortest | 11,105 | 5,504 | 3,264 | 1,893 | 1,845 (97.46%) | 120 / 119 |
| Split | 8,377 | 3,955 | 2,281 | 1,178 | 683 (57.98%) | 120 / 120 |
| guard_bayes | 9,619 | 4,495 | 2,694 | 1,305 | 759 (58.16%) | 120 / 120 |

- **Denominator.** Of 3,264 unequal workloads under Shortest, parity already chose the smaller side 1,371 times. The other 1,893 represent 3.03% of all decisions, with 1,204 at depth two or more per side. Work gaps of 1,024, 2,048 and more account for 1,150, 529 and 214 cases. U and A1 also disagree 793 times outside the three-way tie.
- **Age.** Compare average dispatch times only for the P pending requests. Equal P permits comparing sums. Independent reconstruction uses completion publication and first-token times without reading feedback lists, U scores or original hit estimates. Decision cutoff and actual send start give identical totals. At P = 1, 1,190 of 1,213 changes favor later dispatch. Later dispatch alone cannot predict target latency.
- **Breakdown.** The two hosts contribute 895/915 and 950/978. Changes by scenario are 414, 760 and 719. The only short window at zero delay occurred on host A, fixed-length Poisson, repeat 2, first disagreement at index 640.
- **Visibility.** Adding 10 or 50 ms yields 1,974 or 2,264 changes. Of the original 1,893 positions, 1,840 or 1,615 remain. Of 120 first positions, 112 or 81 remain. Measure real publication lag in future trials.

## Reproduction

[Selector and reconstruction](au.py) · [Paired analysis](study.py) · [Coverage](scope137.py) · [Age check](agecheck.py) · [Tests](test_au.py) · [Simulation record](evidence/simulation.json) · [Hashes](SHA256.txt)

The code reuses A1 selection, event consumption, send callbacks, cleanup, independent oracle and scheduling, M12 EVT and the fixed M1 directory. Decisions read published events and register a choice under one lock. Replay reconstructs hit estimates and in-flight records, then independently computes B. Eleven tests cover 7,200 rule inputs, concurrency, tampering, failures, windows, assignment, contrast direction and missing data. The artificial clocks yielded no normal-run failures or fallbacks. Fault injection was separate.

| Fixture | Trials | Arrivals including warm-up | EVT events | Coverage |
|---|---:|---:|---:|---|
| [Five arms](evidence/fixture-5.csv) | 300 | 209,235 | 418,470 | 20 complete blocks |
| [Six arms](evidence/fixture-6.csv) | 216 | 148,050 | 296,100 | 12 complete blocks |
| [First intervention](evidence/fixture-first.csv) | 24 | 16,939 | 33,878 | 13 retained A1, 11 switched to U |

From the repository root with Python 3.10+ and its standard library, run

```sh
python -B -X utf8 A1-U/verify_local.py --sim-only
```

The verifier blocks network and subprocesses and compares bytes by default. For full verification, replace `--sim-only` with `--base DIR` pointing to both original archives. `--save-new DIR` writes only to a new directory.

[Local analysis](analyze_local.py) takes a separate schedule JSON, trial JSONL in schedule order and a fresh output path. The schedule includes study (A1-U), synthetic, arms, rates by host and full specs. Each line is a `Session.close` result. Synthetic inputs require `--synthetic` and valid provenance and ID ranges. With low load and route-independent response times, both primary differences and intervals were zero. The analysis retained 16 of 24 trials without triggers.

Before new sampling, review 1.38, M12, sample sizes, seeds, prefix ranges, quality criteria and independent holdouts. Evaluate overall differences before interpreting age conflicts and first disagreements.
