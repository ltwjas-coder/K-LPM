# Isolating downstream effects after M12

24 December 2026 · Proposed design · [Evidence and reproduction](README.md)

Review existing results first, analyze existing logs, then run small M3A and two-request M3B pilots. Expand only the branch justified by the evidence. Preserve 1.38 and M12 and evaluate A1-U separately. The proposed sizes and thresholds below do not change existing primary contrasts. No verified 1.38 or M12 measurements were available in this snapshot.

## 1. Decisions after validation

| Study | Checks and interpretation |
|---|---|
| 1.38 | T = S − short_split, M = 1.02 × P99(S) − P99(short_split), Q = split − short_split, I = T − (rotate − split). Retain two-sided 98.75% intervals and failure, throughput and SLO criteria. If only Q clears zero, emphasize enforcing shorter queues. If T and M have positive lower bounds and quality checks pass, include short_split in A1-U. An interaction spanning zero stays unresolved. |
| M1 | Keep two-sided 97.5% intervals for S − H and H − HW. Estimate S − HW on the same blocks with an exploratory 95% interval directly, without adding interval endpoints. Check hits, in-flight counts and switches by side. Strictly positive S − H and negative H − HW support offsetting costs. Net loss requires the upper bound of S − HW below zero. If S − H shows no improvement, check coverage, busy ties and interference. |
| M2A and M2B | Compare long minus short replica TTFT under both dispatch orders, manipulation success and variance. Preserve full-traffic random minus parity and W minus earlier dispatch. Report coverage when target effects have weak aggregate support. If random and parity differ materially, retain the original sequence phase. |
| M2C | Each gate gets 32 trials. Check event replay, receipt-to-publication lag, triggers, assignment, targets and failures. For gate one, positive R − L favors lower P on L. Report gate two separately. Resolve event loss, fallback and failures before scaling. If gate two is sparse, size only gate one. |
| [A1-U](../A1-U/README.md) | Isolate U at equal n, predicted hits and P. Among 1,893 relevant disagreements in 1.37B, 1,845 favored less work with later mean dispatch. Separate sustained routing and first disagreement from M2C unequal P and M3A idle unequal hits. Never pool them. |

For validated 1.38 and M1 logs, stratify each arm by idle, busy ties and unequal queues. Count changes relative to S on that arm's own states, selected hit error, observed hits and TTFT. For shared starts report the previous 32, target, next 32 and first same-version return. Preserve batch denominators. Adapt the [historical method](README.md) without reusing input hashes for different archives.

Keep the [M12 report](../M12/src/m2report.py) intact. Add a separate exploratory M2C table comparing randomized R and L for the first target, the following 32 and their sum. Split by gate, host and scenario. Record actual counts, missing arms, absent triggers, short windows and failures after assignment. Judge completeness from scheduled arrivals. Charge failures 2,000 ms and cap successes at 2,000 ms in a second metric. Trials lack paired alternate outcomes. Check clock, TP rank and coverage before using server events. Missing records do not establish nonadmission.

## 2. M3A changes only the first request

In a standardized idle state, direct the same first arrival to the warmer H₀ or lower-hit L₀. Then resume Shortest and measure the next 32 arrivals. Limit claims to this initial state, policy and window.

1. **Generate schedules.** Keep two TP4 replicas on each host, the same engine settings, open-loop rate at 70% of host capacity, three equally weighted scenarios and 16 output tokens. Generate the full indexed stream before taking 33 arrivals. Within 8 development blocks per scenario balance parity of i and the two halves of i mod 64, two blocks per combination. Randomize phase within each combination. Preserve family popularity, version boundaries, burst phase, input length and gaps. Select independently of delays and returns. Report standardized starts separately from natural coverage.
2. **Reset.** Drain and reset routing, events and reusable caches between isolated namespaces. Warm the first 2,048 tokens of all families on both sides. Only H₀ receives 3,072 for the target's current version. Match other directory entries. Fix warm-up order, verify responses and assign logical L₀ to i mod 2. Namespace isolation alone cannot ensure equal free capacity. Correct residual state before proceeding.
3. **Run three segments per physical assignment.** Force the first request to L₀ or H₀. Repeat one side as an A/A control. Balance the repeated side, prelabel primary and duplicate segments and randomize order. Swap physical sides and logical mapping for a second set. Route subsequent requests by each segment's current Shortest state with original parity (i+j) mod 2. Keep inputs and rules fixed and allow destinations to diverge.
4. **Log each request.** Save block, mirror, namespace, global index, family, version, length, schedule, snapshot, counts, hit predictions, physical and logical side, decision cost, send, first token, completion publication, actual hits and failures. Record first exact return distance and hits, first divergent choice and divergence count. Retain assignments even without divergence, expected hit differences or successful drain.

### Pilot and decision criteria

- **Size.** Per host, 8 blocks × 3 scenarios × 2 mirrors × 3 segments gives 144 segments and 4,752 scoring requests. Both hosts give 288 and 9,504, excluding warm-up and calibration. Use 16 independent host-specific blocks. Exclude A/A duplicates from primary effects. Budget using measured reset cost.
- **Sign.** Define dⱼ as TTFT starting on L₀ minus TTFT starting on H₀ at position j. Report first − due, first − start and start − due. F₃₂ sums d₁ through d₃₂. G₃₂ = d₀ + F₃₂. Report d₀, F₃₂, G₃₂ and G₃₂/33. Cumulative waiting sums requests and can exceed elapsed time. Windows of 1, 8 and 16 describe the trajectory only.
- **Validity.** Replay schedules, order and choices. Require idle starts and complete events. Audit failures, actual hit differences and same-side drift. Retain the batch and fix measurement for treatment-linked faults, residual state or substantial ordering bias. Report failures and capped waits for all assignments first. Scored failures preclude success-only superiority claims.
- **Planning.** Estimate A/A variability and block variances of d₀ and G₃₂/33 from an independent pilot. Budget at 10 ms immediate and 1 ms per request, with 0.5 and 2 ms sensitivity. These are planning effects. Combine mirrors first and average scenarios equally within host. Simulate joint interval success using centered whole-block residuals under fixed effects. Target at least 80% and stress-test 25% higher variance. Fix block count, cap and seeds in advance. If underfunded, report the minimum detectable difference. Avoid selecting scenarios or extending runs by observed significance.
- **Inference.** Use two-sided 97.5% intervals with 16,000 whole-block draws within host. Immediate benefit with cumulative loss requires the lower bound of d₀ above zero and the upper bound of G₃₂/33 below zero. Two positive lower bounds imply retained benefit. If intervals cross zero, report plausible gains and losses. Investigate A/A drift near the target effect.

## 3. M3B tests whether a missed opportunity warms a second replica

Prespecify the return time and destination in a two-request test using the M3A initial state.

| Factor | Levels |
|---|---|
| First destination | L₀ or H₀ |
| Second content | Same family and version, or replace the final 1,024 prefix tokens in a new version. Keep body length constant and use a different private suffix |
| Forced second destination | Original L₀ or H₀ |

Per host, 4 blocks × 2 mirrors × 8 combinations gives 64 segments and 128 scored requests. Choose one long gap from independent host calibration, identical across arms. Verify drain, randomize order and reset each segment. Combined with M3A this gives 208 segments and 4,880 scored requests per host, excluding warm-up.

**Prediction.** For a same-version return to L₀, sending the first request to L₀ should provide roughly 1,024 extra hits on return and favor negative d₁ if it leaves a reusable copy. Rewriting the version or returning to H₀ should remove this gain. Compare same-version d₁ minus rewritten d₁ at each destination, then compare these differences. Report combined hits and d₀ + d₁. A hit change without a latency change supports cache availability only.

Expand to a 2 × 2 × 2 design if M3A shows or cannot exclude meaningful downstream loss. Cross short versus drained intervals, same version versus matched rewrite and predetermined routes versus dynamic Shortest. Pair L₀/H₀ within every cell. Generate identical fixed routes before treatment. Apply a rewrite consistently to the designated return and later same-version requests while preserving other sharing relationships.

- Persistence at long gaps with fixed destinations supports replica warming.
- Extra loss at short gaps without exact reuse under fixed routes supports timing interference. Server events must distinguish queueing from batching.
- A changed cumulative difference under dynamic Shortest suggests feedback from later dispatches. Interactions preclude adding these contrasts as isolated mediation effects.

## 4. Connecting to full traffic

If 1.38 primarily implicates unequal queues, prioritize Q and I. If M1 implicates busy-tie cost estimation, examine M2A/B/C coverage and errors. If M3A retains local gains despite weaker overall performance, investigate busy ties and sustained policies before expanding idle reversals. Defer M3C load sweeps.

If coverage and interaction remain unresolved, consider four concurrent arms. Always choose shorter on unequal queues. Toggle H independently for idle and busy ties with parity as fallback. This gives S, idle only, busy only and H. Estimate both effects and interaction at trial level. Phase 1.37A retained the old rule elsewhere and M1 varied H/W. Check for equivalent concurrent arms first. Multiplying coverage by segment effects cannot reconstruct a whole trajectory.

For M4, use the [FreeInference data description](https://huggingface.co/datasets/harvardMadsys/freeinference_agentic_trace) to assess common block prefixes, first eligible return distance, rewrites and bursts. Verify block scope, model and time coverage. Split chronologically with disjoint sessions. Reconstruct synthetic tokens and report filtering at the 8,320 context limit. Separate open-loop and dependency-driven session replay. Share splits with A3 without inspecting the final holdout.

The existing evidence supports divergence between actual hits and mean TTFT. To explain why, isolate a single randomized decision, measure immediate and later costs and vary return content or timing. Report bounds and conditions for retained benefit even if no reversal appears.
