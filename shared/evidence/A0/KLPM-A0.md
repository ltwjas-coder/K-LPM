# A0 · Using execution progress in cache-aware routing

24 December 2026 · Historical replay and proposed experiments

A0 replays both 1.37 archives. It uses no 1.38 outcomes. The proposed A1 rule requires no fitted parameters. Keep the Bayesian parameters fixed and establish progress feedback before estimating remaining work. New policies must run on the queues and caches they create. Historical logs only measure opportunities to change a decision.

## Replay population

Use verified slot02 data from 1.37B on both hosts at 70% calibrated load. Each host has 20 repeats, three scenarios and three policies. Each policy has 120 trials. Score scheduled arrivals in [30, 120) seconds, retaining warm-up requests in flight. Replay completion feedback before each decision and verify counts, timing and Shortest choices.

Each policy supplies 62,388 states. Applying alternative rules leaves each original trajectory intact. The proxy `first < cut` assumes that receipt was visible before dispatch. The original program logged first-token time only at response completion. That field was unavailable for the live decision.

### Rotation and progress depend on the trajectory

Restrict to one request per replica and exactly one first token received. These shares show how often the rule points to the replica that returned a token. They do not estimate which side has lower TTFT.

| Original policy | Eligible states | Arrival parity | Earlier dispatch |
|---|---:|---:|---:|
| Shortest | 2,170 | 2,012 / 2,170 (92.72%) | 2,126 / 2,170 (97.97%) |
| Split | 1,938 | 1,363 / 1,938 (70.33%) | 1,913 / 1,938 (98.71%) |
| Guarded Bayesian | 1,887 | 898 / 1,887 (47.59%) | 1,848 / 1,887 (97.93%) |

Order prior requests by decision time `cut`. State composition depends on routing history. M2B evaluates earlier dispatch as a low-cost proxy.

### Conflicts between hits and progress

- On Shortest, short_split would change 9,351 choices. Predicted hits match in 4,913 (52.54%).
- Of 2,170 states with one first token, the old score switches toward more predicted hits 390 times, away from the side that returned a token in 363 and toward it in 27. The rate 363/390 (93.08%) is close to the baseline selection rate of 92.72%. It measures conflicts, not errors.
- In nonempty ties, favoring more predicted hits would change 2,992 Shortest decisions. In 1,277 (42.68%) it selects more requests awaiting a first token, 607/1,402 on host A and 670/1,590 on B.
- Delaying visibility by 10 or 50 ms leaves 1,247 or 1,096 conflicts. Completion order stays fixed and scheduling is unchanged.

## Proposed A1 rule

Let n count dispatched requests with no recorded completion, H the current predicted reusable tokens and P the in-flight requests without a published first token. P can include waiting, transmission and prefill. It cannot directly measure GPU time remaining.

1. Prefer smaller n.
2. On a tie let b be the Shortest parity choice and c the opposite side. Choose c only if Hc ≥ Hb and Pc ≤ Pb with at least one strict improvement. Otherwise retain b.
3. Increment n and P on dispatch. Decrement P on first-token publication, then n on completion. Update the directory on success. If a request fails before first token, remove both counts. Deduplicate by request ID and finish once.
4. Both idle implies P = 0 on both sides and favors hits. In a nonempty tie, conflict preserves the baseline even if it is busier. Fall back to Shortest and count fallbacks when progress is unavailable or faulty.

### Changes on Shortest states

| Scenario | States | Idle hit gain | Busy hit gain without higher P | Equal hits, lower P | Total |
|---|---:|---:|---:|---:|---:|
| Fixed-length Poisson | 20,791 | 362 | 576 | 381 | 1,319 |
| Mixed-length Poisson | 20,791 | 620 | 548 | 346 | 1,514 |
| Bursty mixed lengths | 20,806 | 467 | 591 | 761 | 1,819 |
| Total | 62,388 | 1,449 | 1,715 | 1,488 | 4,652 |

A1 changes 7.46% of decisions. With identical directory and tie handling, it differs from M1 H-only in 2,765 states, comprising 1,277 vetoes and 1,488 progress switches. Track both categories, consecutive switches and queue imbalance on new trajectories. M3 isolates one intervention.

### Integration

Version 1.38 exposes a first-token callback in `run.send` but `traffic.benchmark` registers completions only. Keep the original package intact. In a separate version, instrument every arm identically. Record raw receipt and publication times, monotonic event and snapshot sequence numbers, request ID and side. Order first-token and completion events under a lock. Consume only published events before the cutoff. Distinguish no events from collection failures. Check neighboring callbacks between decisions, failures, concurrent and delayed publication, and reset. Report callback overhead, publication delay and routing time per arm.

## Shared evidence and next steps

| Stage | Question and boundary |
|---|---|
| 1.38 | Preserve four policies and seeds. Check short_split against shortest on mean, P99 and stability. Include it as a strong control if it passes |
| A0 | Development replay only. The same script accepts two complete, failure-free 1.38 archives |
| M1 | Use H-only, W-only and H+W to select controls. Verify idle handling, ties and directory while preserving the design |
| A1 | Screen only the progress rule on development seeds. Share concurrent controls only when overhead, pairing and order remain balanced |
| M2A / M2B | Reuse evidence about progress and proxy reliability without repeating background, rotation, random, age and work controls |
| A2 | If needed, estimate conditional additional wait and use a conservative lower benefit bound. Require two-sided observations and fall back in sparse states |
| M3 / M4 | Share feedback trajectories and workload splits. Keep causal tests and generalization separate from independent validation |
| A3 | Freeze code, parameters, controls and metrics. Use unseen seeds and held-out trajectories without prior inspection |

The proposed primary comparison is overall mean TTFT against Shortest. Also test the strongest available control. Pair by host and repeat, resample complete blocks within host and predefine the multiplicity family. Retain the 1.38 criteria of a 2% P99 noninferiority margin, at most 1% throughput loss, no decrease in 2 s SLO attainment and zero scoring failures. Local improvements cannot establish system benefit when a primary or quality criterion fails. Confirm scenario-specific benefits independently.

## Reproduction

[Read-only script](klpm_a0_progress.py) · [Stratified counts](A0_counts.csv). The standard-library script has no server connection. After verifying both private archives against their original report, place them beside the script and run

```powershell
python -B ./klpm_a0_progress.py ./tie137_A_20261223_092748_summary.zip ./tie137_B_20261223_092751_summary.zip --csv ./A0_recheck.csv
```

For a verified 1.38 pair, all requests must succeed. Investigate any failure separately.

```powershell
$pair = @(Get-ChildItem -File -Filter 'factor138_*_summary.zip' | Sort-Object Name)
if ($pair.Count -ne 2) { throw 'Need exactly two 1.38 archives' }
python -B ./klpm_a0_progress.py $pair[0].FullName $pair[1].FullName --csv ./A0_on_138.csv
```

Group by host, scenario, trajectory, repeat and assumed delay. Filter `lag_ms=0` for the main results. Never add delay scenarios. `old_move` substitutes short_split for Shortest on ties. `one_phase_parity` replays parity and `one_phase_pick` counts actual selections of the replica that returned a first token. No unchosen TTFT is estimated.

| Input | SHA-256 |
|---|---|
| A | `12c6865bfd6918f8d6606fb4b5fb4aa1fc58f5c459b6005a02272937d424024b` |
| B | `078cf64696ea48e00958be2f1d0beacf9b63db658a00b6f19aa2a146de51cf4c` |
