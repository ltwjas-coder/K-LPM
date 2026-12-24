# What happens after one request reuses 1,024 more tokens?

24 December 2026 · Historical analysis · [Pilot design](m3-pilot.md) · [Research plan](../EXPERIMENT_PLAN.md)

In 1.37B, 779 matched arrivals found both replicas idle under both policies, agreed on the better predicted hit, went to opposite replicas and had a complete follow-up window. Split was faster in 778 cases, by 33.73 ms on average. Yet in the 739 pairs with full windows on both sides, Split had **already accumulated 191.84 ms more waiting** over the preceding 32 arrivals. The next 32 cannot isolate the effect of this decision.

One hypothesis is that choosing the lower-hit replica warms a second copy of the long prefix. In 47 pairs, the first same-version return went to the originally lower-hit replica on both traces. The initial hit advantage disappeared over the two requests combined. Another 213 complete windows had no such return. These observations suggest controls for a future experiment.

## Evidence informing the design

Review date 24 December 2026. Treat arXiv work as preprints. The serving stacks, hardware and models differ. We use the proposed mechanisms without borrowing thresholds or effect sizes. See the [algorithm review](../A1-LIT/README.md).

| Evidence | Design implication |
|---|---|
| [ServiceDebt, December 2026](https://arxiv.org/html/2612.15521v1) varied composition at similar remaining token pressure. At 8 requests/s a more accurate offline estimator lost locality and trailed Token Pressure online. Results changed under another scheduler. | Separate M2C single decisions from A1-U sustained policies. M2-BATCH could vary composition at fixed work. |
| [CacheRoute, August 2026](https://arxiv.org/abs/2608.19677) reports capacity gains from affinity and two 32B counterexamples where recoverable KV work failed to offset skew. | Keep the shorter-queue factor in 1.38. Report hits, coverage and net change in M1. Fixed-rate mean TTFT cannot establish capacity. |
| [A Year in LLM Serving, v2 §7.1.2](https://arxiv.org/html/2608.13573v2) discusses duplicate prefixes and capacity. [CoRE/APP, December 2026](https://arxiv.org/html/2612.16206v1) models rewrites and intervening requests. | Duplication could lower future cost at a second replica. Track family and version separately, including return side, hits and latency. Eviction requires residency evidence. |
| [PressureCache, December 2026](https://arxiv.org/abs/2612.13943) reports tail variation under equivalent policies. Pressure detection, rerouting and latency improvement are distinct. [Bojinov et al.](https://arxiv.org/abs/2009.00148) discuss carryover. | Add same-side A/A repeats, random order, physical swaps, independent resets and block variance. Isolated segments avoid assuming effects end at request 32. |
| [LMetric, OSDI 2026](https://www.usenix.org/conference/osdi26/presentation/zhang-dingyan) combines prefill tokens and batch size. [Dynamo v1.8.0](https://docs.nvidia.com/dynamo/v1.8.0/knowledge-base/modular-components/router/routing-concepts) distinguishes first-output removal from continuous discounting. | Record n, P, estimated misses U and engine batch size separately. Check publication lag in M2C. Client records cannot establish remaining GPU work. |
| [FreeInference](https://huggingface.co/datasets/harvardMadsys/freeinference_agentic_trace) describes sessions, timing, rewrites and chained 16-token block IDs without raw text. | Audit return distances, prefix continuity and rewrites in M4. Synthetic reconstruction tests structure only. Gateway latency is not transferable. |

## Separating three questions

Prediction accuracy compares predicted and actual hits on the selected side. Local decision quality compares target TTFT across alternative destinations from a shared start through controlled pairs or randomization. System performance measures sustained mean, tail, failures, throughput and SLO attainment. More hits alone establish neither lower prediction error nor faster choices.

The [full paired analysis](../analysis-1.37/README.md) uses 40 host-repeat blocks with equal scenario weights. Split gained 45.84 cached tokens per request and added 7.325 ms to mean TTFT, with a 98.75% interval of [4.623, 9.960] ms. The 49,911 equal-hit pairs contributed 6.782 ms arithmetically. This does not identify a queue or cache mechanism.

Here we reuse only Shortest and Split in 1.37B. Each policy contributes 2 hosts × 20 repeats × 3 scenarios, 120 trials and 62,388 successful scoring arrivals. Load was 70% of calibrated capacity with 16 output tokens. Retain warm-up to reconstruct feedback, in-flight counts and the directory. Score scheduled arrivals in [30, 120) seconds. TTFT is first-token receipt minus scheduled arrival. Weight starts equally here. Windows can overlap and weights differ from the full block analysis.

### Coverage and return opportunities

Find arrivals with both replicas idle, predicted hits of 3,072 on H₀ and 2,048 on L₀ and parity pointing to L₀. Keep labels fixed afterward. Shortest chooses L₀, Split H₀. Identify starts separately on each trajectory before matching.

| Observation | Shortest | Split |
|---|---:|---:|
| Both idle | 7,990 | 7,729 |
| Idle with unequal predicted hits | 2,741 | 3,548 |
| Eligible starts | 1,449 | 1,795 |
| Complete next 32 / short window | 1,368 / 81 | 1,701 / 94 |
| Family returns in complete window | 1,164 | 1,463 |
| Same version returns | 973 | 1,186 |
| Family only, version changed | 191 | 277 |
| No family return | 204 | 238 |
| Next decision precedes recorded completion | 1,059 | 1,244 |
| No exact return and next decision before completion | 305 | 363 |

- **Coverage.** Shortest starts account for 2.32%. Split overrides shortest-plus-parity on its own states 10,185 times, including 1,795 idle, 6,857 busy ties and 1,533 unequal queues. Idle decisions account for 17.62%. This breakdown describes a single trajectory.
- **Version changes.** Every 64 arrivals the last 1,024 prefix tokens change. Among complete Shortest windows, 85.09% have family returns but only 71.13% have version returns. The latter count is 579/677 in the first half of a version and 394/691 in the second. Resetting the index to zero removes within-window transitions. The first start alone yields 75/120, while greedy nonoverlapping segments of 33 yield 568/811.
- **Window length.** Among 1,266 starts with 64 subsequent arrivals, exact returns within 8, 16, 32 and 64 arrivals number 494, 724, 898 and 947. Doubling 32 adds only 49. This supports the observation window without bounding the duration of latency effects.
- **Overlap.** Among 395 complete windows without a same-version return, 305 had another decision before recorded completion. Client overlap cannot establish shared GPU batching.

[Trials](evidence/trials.csv) · [Starting points and returns](evidence/anchors.csv) · [Strata and windows](evidence/summary.csv)

### Matching the same arrival

Match scheduled arrival, family, version and input length within trial. Of 828 shared starts, 49 have fewer than 32 subsequent arrivals and remain in the audit. Of 779 complete windows, 566 have same-version returns. All start with **Split minus Shortest** equal to +1,024 cached tokens.

| Shortest return | Split return | Pairs | First-return hit difference | Combined difference |
|---|---|---:|---:|---:|
| H₀ | H₀ | 248 | 0 | +1,024 |
| L₀ | H₀ | 198 | 0 | +1,024 |
| H₀ | L₀ | 73 | −1,024 | 0 |
| L₀ | L₀ | 47 | −1,024 | 0 |
| No return | No return | 213 | N/A | N/A |

In 120/566 pairs the combined hit advantage disappeared. Of 47 pairs returning to L₀ on both traces, 44 returned after both starting completions were registered. Across those 47 pairs Split was 32.32 ms faster at the start and 40.99 ms slower on return. Previous dispatches and completions affect return destination. Prespecify that destination to avoid selecting by outcome.

### Differences before the starting decision

The latency contrast now uses **Shortest minus Split**, positive when Split is faster. Sum TTFT over each set of 32 arrivals excluding the start, then average across starts. Times are in ms.

| Shared starts | Count | Previous 32 | Start | Next 32 |
|---|---:|---:|---:|---:|
| Both windows complete | 739 | −191.84 | +33.70 | −239.34 |
| Host A | 386 | −151.84 | +33.91 | −276.38 |
| Host B | 353 | −235.57 | +33.48 | −198.83 |
| Greedy nonoverlapping 65-request windows within trial | 391 | −240.53 | +33.85 | −210.86 |

Both policies were already active in the preceding window. Removing overlaps changes even the relative sizes of the before and after differences. Neither the follow-up difference nor a before-after subtraction identifies the effect of one decision. This exploratory reuse warrants no independent-sample significance test.

[Pairs](evidence/paired.csv) · [Diagnostics](evidence/diagnostic.csv) · [Pilot design](m3-pilot.md)

## Reproduction and limits

These standard-library commands require the original private archives. The first regenerates summaries. The second independently checks counts and sums using `byhit`, reverse indices and cumulative sums. Missing fields stay blank. Paired labels follow Shortest then Split. Short windows remain separate even with early returns.

```sh
python -B -X utf8 M-LIT/window_audit.py --root /path/to/results --out M-LIT/recomputed
python -B -X utf8 M-LIT/check_audit.py /path/to/results
```

[Recompute](window_audit.py) · [Cross-check](check_audit.py) · [Hashes](SHA256SUMS.txt). Only `slot02/raw/ledger.jsonl` is read. No archive code runs.

- tie137_A_20261223_092748_summary.zip — `12c6865bfd6918f8d6606fb4b5fb4aa1fc58f5c459b6005a02272937d424024b`
- tie137_B_20261223_092751_summary.zip — `078cf64696ea48e00958be2f1d0beacf9b63db658a00b6f19aa2a146de51cf4c`

No new requests or independent samples were added. Idle means zero requests in flight at the router. Without server admission and KV residency data, GPU idleness, batch boundaries, eviction and true queueing time remain unknown.
