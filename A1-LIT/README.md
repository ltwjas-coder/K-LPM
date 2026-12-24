# Where progress-aware routing can improve

24 December 2026 · Literature review and reuse of 1.37B development counts

**Start where queue length, predicted hits and the number of requests awaiting a first token all tie.** A1 then alternates and U can still compare pending tokens. Of 2,351 cases where only U changed the alternating choice on Shortest, 1,893 (80.52%) fit this description. Evaluate overall differences under concurrent controls before attributing an effect to one decision.

## Related methods

Here n counts dispatched requests without registered completion, P counts those without first-token publication and h is predicted reuse for the arriving request. U adds current predicted misses to the dispatch-time misses of the P requests. A1 and U both prefer smaller n. [Implementation](../A1/a1.py) · [Definitions](../A1/README.md)

| Source | Mechanism | Implication |
|---|---|---|
| [PressureCache, §3.7, equations 22–32](https://arxiv.org/html/2612.13943v1#S3.SS7) | Register predicted uncached tokens at dispatch and remove at first content or termination. Without the pressure penalty, score pending prefill plus current misses. Also filter hot replicas, relax saturation constraints and break ties by instance ID. | Closely related to U. Queue priority, parity and event definitions differ. The sum alone cannot support a novelty claim. |
| [NVIDIA Dynamo v1.7.1, Active Load Modeling](https://docs.nvidia.com/dynamo/v1.7.1/knowledge-base/modular-components/router/routing-concepts) | Retain effective prefill through first output by default. Optional AIS discounts aggregate backlog using expected duration and earliest active request time, handling out-of-order completions. Routing also considers decode, cache benefit and load. | Compare continuous discounts against U. Avoid crediting the same elapsed time to every queued request. |
| [llm-d Token Load Scorer](https://github.com/llm-d/llm-d-router/blob/main/pkg/epp/framework/plugins/scheduling/scorer/tokenload/README.md) | Combine in-flight and current uncached tokens, normalize and clip at a threshold. | Both sides may saturate. The scorer description alone does not establish identical event semantics. |
| [LMetric, OSDI 2026](https://www.usenix.org/conference/osdi26/presentation/zhang-dingyan) · [§5.1](https://arxiv.org/html/2603.15202v3#S5.SS1) · [Code](https://github.com/blitz-serving/blitz-router) | Multiply P-token, including queued prefill, by batch size BS. A modified vLLM supplies per-step metrics. | Replacing BS with n+1 only on equal n gives identical multipliers and U's ranking. A reproduction requires actual engine feedback, queue and running sets, update timing and tie handling. |

PressureCache considers a predicted hit fraction of at least 0.8 hot. The [input design](../M1/src/design.py) and [directory](../M1/src/router.py) here permit at most 3,072 / 6,144 = 0.5. The hot set would always be empty. With the pressure penalty off, this leaves workload comparison across all candidates. The bound applies to the client prediction only.

## Why equal totals can hide different waits

1. **Composition.** [ServiceDebt, §§2–4](https://arxiv.org/html/2612.15521v1) separates idle cost from interference. With controlled prefix reuse and similar remaining tokens, increasing background concurrency from one to four raised probe TTFT from 176.3 to 295.8 ms. Its model uses ages and workload distributions and falls back outside calibrated concurrency. At 8 requests/s on Qwen3-4B the standalone estimator reduced offline error yet trailed Token Pressure online. Varying concurrency leaves the equal-n question open.
2. **Admission.** [BEA, §4.1](https://arxiv.org/html/2607.18253v2#S4.SS1) uses step snapshots of resident requests and remaining prompt tokens to simulate budgets, admission limits and KV space through the first token. EVT has client observations only. Experiments 1.19 and 1.22C motivate checking actual admission in M2-BATCH. P and U alone cannot reconstruct batches.
3. **Load.** [DualMap, §3.2](https://arxiv.org/html/2602.06502v1#S3.SS2) favors affinity until a predicted TTFT objective violation. [Fairway](https://arxiv.org/html/2611.02082v1) increases fairness as waiting grows relative to prefill. [k-LPM](https://arxiv.org/html/2502.04677v4) periodically serves the oldest request. The latter two schedule within a replica. Here the primary metric is overall mean TTFT. A better 2 s SLO attainment rate need not lower it.
4. **Future arrivals.** [Preble, §4.2](https://arxiv.org/html/2407.00023v1#S4.SS2) estimates eviction costs and adjusts load after dispatch. [CacheRoute](https://arxiv.org/html/2608.19677v1) plans placement using hot-key demand. Affinity alone improved hits without increasing capacity in its controlled 8B test. In [1.37B](../EXPERIMENT_LOG.md), Split gained 45.84 cached tokens per request over Shortest and added 7.325 ms to mean TTFT. M3A proposes following 32 subsequent arrivals. Eviction would require separate evidence.

## Which decisions differ?

With two replicas, any two deviations from S must agree. If A1 and U deviate a and u times and disagree d times, their common deviations number (a + u − d) / 2. Each row projects all three rules at zero added delay on 62,388 states. Keep rows and lag assumptions separate.

| Trace | Both keep S | Both switch | A1 only | U only | U only with equal h and P | Share of U only |
|---|---:|---:|---:|---:|---:|---:|
| Shortest | 55,385 | 4,317 | 335 | 2,351 | 1,893 | 80.52% |
| Split | 54,225 | 5,742 | 362 | 2,059 | 1,178 | 57.21% |
| guard_bayes | 53,682 | 6,106 | 367 | 2,233 | 1,305 | 58.44% |

On Shortest, 1,893 represents 3.03% of arrivals and 70.48% of A1/U disagreements. The earlier 2,753/2,765 agreement conditions on A1 differing from H. The 80.52% share varies by trajectory and cannot predict coverage under live A1.

## Evaluation order

Keep S, H, U and A1. On each arm's own trajectory, measure when n, h and P tie and U strictly favors the opposite side. Separate one request per side from at least two. Report host, scenario, publication lag and fallback. Compare full policies concurrently. Conditioning on states they create can bias subgroup comparisons. Decide on short_split after 1.38.

If coverage is stable, randomize the first eligible choice between S and U after locking the snapshot. Resume one common policy afterward. Compare cumulative TTFT for the target and the next 32, S start minus U start. Keep absent triggers, failures and short windows. Treat this proposal separately from unequal P in M2C and idle hit differences in M3A.

If delay often reverses U, compare static U with a discount for the oldest active request on identical states. Even equal P and total work can conceal different compositions. For example, [6144, 3072] and [5120, 4096] each total 9216 across two requests. Check order, batching and progress before interpreting maxima. Fall back outside calibration. Consult M2A, M2C and M2-BATCH before A2.

This targeted review establishes neither priority nor superiority over U. Published results refer to their respective setups.

[Decomposition](overlap.csv) · [Script](overlap.py) · [Summary](../A1/evidence/summary137.csv) · [1,080 groups](../A1/evidence/shadow137.csv). Run `python -B -X utf8 A1-LIT/overlap.py` at the root. It verifies both input hashes and all groups against nine summary rows. Output SHA-256 is `85f5f1a01e0d08fc5972aa4968b8d3f77a3fe896040b1f7a9ab67601fbc76822`. No new requests or counterfactual latencies were generated.
