# Why can more cache hits make the whole request stream slower?

**Evidence and request-level checks from K-LPM experiments 1.19–1.37** · 24 December 2026

Cache hits reduce the input that a replica must recompute. Users also wait for admission, other requests in the batch and work left by earlier routing decisions. Even perfect knowledge of which replica is faster now can send the current request to the replica the next arrival needs most.

In an idle subgroup of 1.37A, the higher-hit rule won all 343 comparisons. Across the entire stream, it added **5.71 ms** to mean time to first token (TTFT). In the separate, prespecified 1.37B validation, Split increased actual hits in all 40 paired blocks and was slower than Shortest in 35. The two populations and policies differ. The first comparison is descriptive and the second tests a fixed policy.

## 1. Changing one rule

In [1.37A](../EXPERIMENT_LOG.md), guard_bayes combined a dynamic prefix directory, history and load protection. The idle_only variant preferred more predicted hits when both replicas had zero outstanding requests and broke ties by request parity. It kept the original rule elsewhere. Idle means no pending completion in the client's records.

We matched host, repeat, traffic scenario and arrival index, verifying relative arrival time, prefix family, version and input length. Each policy had 48 trials and 24,501 scored arrivals. Positive means idle_only was slower.

| Condition for the same scheduled arrival | Pairs | Mean TTFT difference | Contribution to overall difference |
|---|---:|---:|---:|
| Both runs saw idle replicas, agreed on unequal hit predictions and chose opposite sides | 343 | −32.93 ms | −0.461 ms |
| Other arrivals | 24,158 | +6.26 ms | +6.169 ms |
| All | 24,501 | **+5.71 ms** | **+5.707 ms** |

In all 343 pairs idle_only reused more tokens, an average gain of 1,024, and returned the first token earlier. Its weighted share was only 1.40%. Saving about 33 ms per occurrence saved 0.46 ms across all requests. The full means were 355.85 and 350.14 ms.

This **retrospective pairing** uses a shared arrival schedule and isolated prefix namespaces. Cache fills, batches and response histories could already differ. The other 24,158 pairs include divergent states. Their difference cannot all be attributed to the 343 switches. This subgroup cannot estimate a general win probability.

As a cross-check, split and rotate shared the guarded rule on unequal queues, differing only on ties. In 1.37A, split gained 39.93 cached tokens and added 7.285 ms to mean TTFT. All phase A comparisons are descriptive. [Trials](../shared/evidence/1.37/trials.csv) · [Decomposition](decomposition.csv)

## 2. Where did time go in validation?

In 1.37B the two replicas together received 70% of each host's calibrated completion rate. Output length was 16 tokens. Each host ran 20 new repeats. Average fixed-length Poisson, mixed-length Poisson and bursty mixed-length traffic equally within repeats. Each policy contributed 120 trials with 62,388 scored requests and zero scoring failures. Warm up for 30 seconds and score for 90. TTFT starts at scheduled arrival and ends at the first output token.

- **Shortest** chooses the replica with fewer client-visible in-flight requests and alternates by arrival index on ties.
- **Split** maximizes predicted hits when idle, minimizes estimated current plus in-flight work on nonempty ties and uses guard_bayes on unequal queues.

| Equally weighted trial statistics | Shortest | Split | Split − Shortest |
|---|---:|---:|---:|
| Actual hits, tokens/request | 2,622.24 | 2,668.08 | +45.84 |
| Absolute hit prediction error on selected side, tokens/request | 63.32 | 52.46 | −10.86 |
| Uncached input, tokens/request | 4,890.96 | 4,845.12 | −45.84 |
| Mean TTFT, ms | 360.91 | 368.23 | **+7.325** |
| Mean trial P99, ms | 1,256.25 | 1,256.66 | +0.42 |
| Completions in window, requests/s | 5.793 | 5.790 | −0.004 |
| First token within 2 seconds | 99.725% | 99.755% | +0.030 percentage points |

Differences use unrounded values. Both policies run the same hit estimator for diagnostics. Shortest ignores it for routing. **Lower observed error can reflect different states and destinations.** The predictors were never compared on identical states. Single dispatch leaves the other replica's simultaneous TTFT unobserved.

### Primary comparisons

Split took 7.325 ms longer on average, about 2.03%. Reversing the original control-minus-candidate direction gives a Bonferroni-adjusted two-sided 98.75% interval of **[+4.623, +9.960] ms**. Hits increased and selected-side error decreased in all 40 blocks. Mean TTFT rose in 35. Uncached input fell by about 0.94%, which cannot be converted proportionally to inference time.

Split saved 1.942 ms against guard_bayes, interval [−0.447, +4.321] ms. The improvement remains uncertain. Against Shortest, the 2% P99 noninferiority margin was +24.708 ms, interval [−2.913, +51.996] ms. Failing noninferiority establishes neither significant deterioration nor equivalence. Fixed-rate throughput also cannot measure saturated capacity. [Original contrasts](../shared/evidence/1.37/contrasts.csv) · [Paired blocks](blocks.csv)

### Accounting for the 7.325 ms

Match scheduled arrivals and group by actual hit length under each policy. Give arrivals equal weight within trials and then weight trials equally. Multiply the within-group difference by its weighted share to obtain its contribution.

| Actual hits on Split | Pairs | Weighted share | Mean TTFT difference | Contribution |
|---|---:|---:|---:|---:|
| More | 7,629 | 12.25% | −25.91 ms | −3.173 ms |
| Equal | 49,911 | 79.99% | +8.48 ms | **+6.782 ms** |
| Fewer | 4,848 | 7.77% | +47.83 ms | +3.716 ms |
| Total | 62,388 | 100% | +7.325 ms | +7.325 ms |

**Equal hits account for the largest difference.** Input lengths also match, so the target's uncached token count cannot explain this component. Savings of 3.173 ms in the higher-hit group fell slightly short of the extra 3.716 ms in the lower-hit group. Policies affect group membership, limiting this calculation to an arithmetic decomposition.

### A hypothesis to test

Some in-flight requests await a first token and others are decoding subsequent tokens. Split reduced mean in-flight count at the chosen replica from 2.055 to 1.996 but increased the **count still awaiting a first token** from 0.969 to 0.999. Where Split selected more of these pending requests (15.18%), it averaged 144.09 ms slower. Where it selected fewer (12.23%), it averaged 136.68 ms faster. Total count and service phase carry different signals.

Client timestamps cannot reveal when the GPU can form its next batch. The cost proxy sums dispatch-time prefill estimates for every in-flight request and divides by 8. It ignores completed work and may charge prefill for requests already decoding. Test this separately. Both policies averaged about 0.156 ms between scheduled arrival and actual send and about 36 microseconds per decision. Extra scoring time appears too small to explain the observed gap. [State summaries](policies.csv)

## 3. Three links between a decision and sustained performance

**Waiting can outweigh reuse.** [Experiment 1.21](../shared/evidence/reports/1.21.txt) had 2,915 valid complete cycles. With 4,096 more hits than Y, X saved about 146 ms after scheduling. With about 100 ms extra waiting X returned the first token 46.04 ms earlier. With 168 or 268 ms extra, X was 22.42 or 122.50 ms later. The same approximate cache benefit can favor different replicas as waiting changes.

**Batch admission creates discontinuities.** [Experiment 1.19](../early-results/119/summary.csv) held five requests and their warmed hits fixed, changing only the order of three equal-priority requests. Raising the budget from 12,288 to 24,576 changed H from 222.76 ms faster to 191.45 ms slower. All 4,267 primary blocks reversed. In 614 complete valid cycles of [1.22C](../shared/evidence/reports/1.22C.txt), at exact capacity all targets missed the next batch on the side with long-hit later arrivals and all entered on the short-hit side. The waiting difference was 500.33 ms and the final TTFT difference 105.69 ms. With 3,072 spare tokens both entered. Total input length also differed for later requests, preventing attribution of the waiting gap to net cache savings.

**An immediate win can impose a later cost.** Single dispatch updates the selected replica, changing future work, first-token order, warmed prefixes and history weights. Dual dispatch estimates single-decision regret at a given load. Sustained single dispatch includes later state changes.

Consider a hypothetical serial server pair. A request arrives at 0 ms and needs 100 ms on A or 130 ms on B. A second arrives at 10 ms and needs 50 ms on A or 200 ms on B. Sending the first to A leaves the second waiting 90 ms plus 50 ms of service on its fastest option, A. Combined latency is 240 ms. Sending the first to B leaves A free for the second, totaling 180 ms. Spending 30 ms more on the first saves 90 ms on the second. This example illustrates the objectives without adding experimental data.

## 4. Why does the same directory improvement affect two policies differently?

The [1.34 audit](directory134.csv) switches from static to dynamic directories under zero history weight and Bayesian weights. At 70% regular arrivals each policy has 6,048 scored requests. Arrows run from static to dynamic.

| History | Selected hit MAE in tokens | Actual hits | Busier replica chosen | Mean TTFT in ms |
|---|---:|---:|---:|---:|
| Zero weight | 520.30 → 0 | 3,072 → 3,072 | 0 → 0 | 216.18 → 216.43 |
| Bayesian | 630.52 → 0 | 3,072 → 3,072 | 25.23% → 17.51% | 226.53 → 222.18 |

Under zero history, both trajectories followed their respective Shortest choices for 6,047 pairs and all 6,048 pairs had identical hits. Correcting prediction error left almost no reuse opportunity. The Bayesian arm gained no hits either, but chose busier replicas less often and improved primary P99. A better directory may help load assessment. These means are descriptive. The 0.25 ms difference alone cannot confirm degradation.

- [1.23](../shared/evidence/reports/1.23.txt) reduced mean regret from 2.276 to 1.349 ms with a piecewise model on 4,224 held-out-length dual dispatches. Sustained feedback was unmeasured.
- [1.34–1.36](../shared/evidence/reports/1.34-1.36.txt) show conditions where cache awareness helps. At 70% regular load, a dynamic directory lowered Bayesian mean trial P99 by 34.00 ms. At 90% in 1.35, load protection lowered P99 by 28.84 ms while mean TTFT rose from 292.75 to 310.49 ms. With three scenarios equally weighted, 1.36 found no confirmed P99 advantage over Shortest.
- [1.37B by scenario](policies.csv) shows Split mean TTFT increases of 13.93, 7.62 and 0.42 ms for fixed Poisson, mixed Poisson and bursty mixed traffic. In the last case mean trial P99 fell by 34.03 ms. Treat these as descriptive and evaluate mean, tail, SLO and throughput separately.

## 5. Related work

| Study | Relevant finding and boundary |
|---|---|
| [SGLang, Theorem 3.1](https://arxiv.org/html/2312.07104v2#S3) | Given a known batch and cache capacity for the longest request, depth-first prefix traversal can optimize hits. Online arrivals disrupt order. The objective differs from multi-replica mean TTFT. |
| [Dexter et al., k-LPM §5.1](https://arxiv.org/html/2502.04677v4#S5.SS1) | Restricting longest-prefix priority improved P99 at several rates, balancing reuse and fairness within replicas. |
| [Preble §4.2](https://arxiv.org/html/2407.00023v1#S4.SS2) | Routing changes residency, recomputation after eviction and future choices. Experiment 1.37 lacks direct eviction measurements. |
| [DualMap §4.2 and appendix](https://arxiv.org/html/2602.06502v1#S4.SS2) | Under skewed Tool and Agent workloads, concentrated affinity can build queues and reduce TTFT attainment. Similar hotspots here remain unverified. |
| [ServiceDebt §4.3, preprint](https://arxiv.org/html/2612.15521v1#S4.SS3) | On Qwen3-4B at 8 requests/s, improved offline prediction still trailed Token Pressure alone and benefited from integration with Preble-E2. Settings and mechanisms differ. |

## 6. Distinguishing explanations

The [1.38 design](../EXPERIMENT_PLAN.md) has no accepted two-host results in this edition. Its four arms test three questions.

1. With shorter queues mandatory, compare short_split with shortest to isolate tie handling.
2. With state-aware ties fixed, compare short_split with split to isolate unequal queues.
3. Compare the first tie benefit with rotate minus split to test interaction. Keep the original mean TTFT, P99 noninferiority, failure, SLO and throughput criteria.

A subsequent independent control could separate unfinished prefill and decoding pressure by first-token status. Record predicted next scheduling times and validate them against later scheduler records. Retain the original policy and use fresh traffic for validation after tuning.

## Reproduction

At the repository root run `python -B -X utf8 verify_results.py` for all four primary tests from public tables.

The following optional analyses need private archives and regenerate CSVs. In a separate working copy, from this directory run `python -B audit137.py /path/to/results`. This standard-library script reads both tie137 archives and the original trials.csv and contrasts.csv. It rebuilds 648 fixed-phase trials and 334,170 scored requests, excluding C. It resamples paired blocks within host 16,000 times to reproduce the four intervals. Request groups are exploratory.

Run `python -B check134.py /path/to/results` for the directory comparison from both study136 archives.

[1.34 script](check134.py) · [1.37 script](audit137.py) · [Policies](policies.csv) · [Blocks](blocks.csv) · [Decomposition](decomposition.csv) · [1.37 report](../shared/evidence/reports/1.37.txt)

The decomposition uses left minus right. Each partition (mean_hit, chosen_before_first or idle_disagreement) independently sums to the overall difference. Never add across partitions. Count is the actual number of pairs. Fraction weights trials equally. Findings concern synthetic traffic on two hosts with two replicas each. Generalization to production and other models requires new evidence.
