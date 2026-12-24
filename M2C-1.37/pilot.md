# M2C pilot · When progress and dispatch age disagree

This proposal uses [historical evidence](README.md) to plan a feasibility and variance pilot. Set the formal sample size afterward. The design preserves M1.

## Why randomize a single request?

M2A controls dispatch order for individual background requests. M2B tests sustained policies at one in-flight request per replica. M2C randomizes one target at greater depth. A1 evaluates whole trajectories and M3 examines later arrivals.

On Shortest in 1.37B, after 30 s warm-up and during 90 s scoring, find the first eligible state per trial with equal predicted hits. Age favors the earlier mean dispatch among all in-flight requests. P favors fewer requests awaiting first token.

| Trigger | All opportunities | Trials with an opportunity | Lower P chosen at first trigger |
|---|---:|---:|---:|
| Depth 2, age conflict | 45 | 37 / 120 | 1 / 37 |
| Depth 4–6, age conflict | 314 | 99 / 120 | 4 / 99 |
| Depth 4–6, age and W conflict | 73 | 45 / 120 | 5 / 45 |
| Depth ≥ 4, age conflict | 672 | 104 / 120 | 4 / 104 |

At the first 99 age conflicts, W agreed with P 61 times, strictly opposed it 20 times and nearly tied 18 times. Waiting specifically for both conflicts triggers 45 trials. The two filters can select different moments in one trial. Their counts overlap.

## Two-host design

- Keep the model, scheduler, two TP4 replicas per host and M1 inputs, outputs, warm-up, scoring and drain. Use 70% of calibrated capacity with fresh seeds and isolated prefixes outside M1 and algorithm validation.
- Each host runs 8 development blocks crossing fixed-length Poisson and bursty mixed lengths with the two trigger definitions. Use independent subseeds. This gives 32 trials per host, 64 total. Parallel warm-up plus scoring takes at least 64 minutes, excluding startup, prefill, drain and archiving.
- At depth 4–6 the two scenarios gave 36/40 and 39/40 age triggers and 18/40 and 20/40 simultaneous triggers. At similar rates, expect roughly 30 and 15 targets across 32 trials per condition. Consider mixed-length Poisson and 80% later. The 80% extension produced 42/45 and 17/45, with little evidence for improved simultaneous coverage.
- Use the same event mechanism and overhead across arms. Log request IDs, snapshot sequences, first-token receipt and publication under lock, completion, registration order, faults and fallback. Verify snapshot replay and cleanup. An old receipt timestamp cannot retroactively make a signal visible.

## One target per trial

1. Start with Shortest. Preselect the trigger definition for each trial. During scoring, reconstruct n, P, mean age and W from events published before the local monotonic cutoff.
2. Require equal n of 4, 5 or 6, equal predicted hits, unequal P and unequal mean age. Call the lower-P side L and the other R. Condition one requires R to have greater mean age. Condition two additionally requires W(L) − W(R) > 0.000001 ms to exclude numerical ties. Run conditions separately.
3. Lock the first eligible snapshot, then randomize 1:1 between L and R with an independent source. Blocking by host, scenario and condition is possible. Eligibility must precede randomization and cannot depend on actual hits, later tokens or target TTFT. Finish trials without triggers and count them in coverage.
4. Resume Shortest with the original open-loop schedule. Keep assigned targets regardless of errors, deviations, warm-up failures or event faults. Avoid retrospective selection by actual hits or successful guesses. Fall back and log failures. Separate unusable windows before assignment and preserve original labels afterward.
5. Record actual hits, scheduled arrival, send start, server receipt, batch admission and members, first token and completion. Validate clock and ID alignment before using server events. Without it, restrict claims to the client. Batch and eviction explanations require direct evidence.

## Decision criteria

The proposed primary estimate is mean target TTFT on R minus L under condition one, stratified by host and scenario. Positive favors lower P. Report condition two separately. Trigger times differ, so subtracting the estimates cannot isolate W. Adjust for multiplicity before promoting both to primary tests.

Report coverage, assignments, physical balance, timeouts, trigger delay, P and W gaps, publication lag and target variance by host and scenario. Include success rates and capped waits charging failures 2 s. Success-only TTFT is insufficient when failures occur. Estimate sample size from full pilot blocks and coverage. Set the smallest useful effect, error control and resource limit before using fresh seeds. Avoid scenario selection by pilot effect direction or stopping on significance.

- **Expand** when replay succeeds, both assignments are well represented and projected cost is feasible. Freeze comparisons, repetitions and stopping conditions.
- **Repair measurement** if timing is unstable. At 10 ms extra lag only 90 of 99 original first positions survive. At 50 ms, 100 trials trigger but only 55 positions agree. Check lifecycles and publication times.
- **Narrow the question** if condition two is sparse. Condition one addresses age conflict alone. If formal evidence excludes meaningful extra gains, restrict claims to congestion prediction.

Share A1 event semantics. Track depth, P gap and W direction on each A1 trajectory without repeating this intervention. Historical 1.37 results guide development only.

Filter the [opportunity table](opportunities.csv) by phase, depth, oppose, lag_ms, host and scene. The age filter denotes age conflict and both adds W. by30, by60 and by90 count from scoring start. same_first_zero compares first-trigger IDs in the same trial.
