# Planned experiments

These questions and decision criteria reflect the plan as of 24 December 2026. The [experiment log](EXPERIMENT_LOG.md) covers completed measurements. This edition contains no new validated online performance findings for 1.38, M1, M2 or the subsequent algorithms.

## 1.38 · Separate the effects of queue length and tie-breaking

Split changed two routing decisions in 1.37B. The next experiment crosses the rules for unequal queues with the rules for ties.

| Unequal numbers of outstanding requests | Break ties by request parity | Break ties by estimated cost |
|---|---|---|
| Retain the original load guard | rotate | split |
| Always choose the shorter queue | shortest | short_split |

We estimate the benefit of cost-based tie-breaking as the mean TTFT of shortest minus that of short_split. The benefit of always choosing the shorter queue is the mean TTFT of split minus that of short_split. The interaction is the first benefit minus the mean difference between rotate and split. The tail metric is `1.02 × P99(shortest) − P99(short_split)`.

Each of these four comparisons uses a two-sided 98.75% interval. To advance, a candidate must meet all four conditions.

- The lower bounds for both the mean saving and the P99 margin are positive.
- No scored request fails.
- Throughput falls by at most 1%.
- The share of requests meeting the two-second service level objective does not fall.

## M1 and M2 · Time cost of outstanding requests

M1 always chooses the shorter queue when lengths differ. For ties it compares rotation (S), the estimated cost of the incoming request (H), estimated in-flight work (W) and their sum (HW). The primary contrasts are S minus H and H minus HW in mean TTFT, each with a two-sided 97.5% interval. W does not subtract work already completed. M1 and 1.38 use separate paired blocks.

| Phase | Question | Design |
|---|---|---|
| M2A | How do a background request's head start and workload jointly affect the target? | Vary length, time gap, target destination and physical replica in a crossed design. |
| M2B | With one outstanding request on each replica and equal predicted hits for the target, which replica should receive it? | Compare rotation, random choice, dispatch order and W. Evaluate TTFT across all requests. |
| M2C | In deep queues, what if first-token progress and dispatch order point to different replicas? | [Randomize the first eligible opportunity](M2C-1.37/pilot.md). Retain failures and trials with no trigger. Use the pilot to assess feasibility. |

M12 combines M1 and M2 in a single schedule. Count each sample once. [M1 design](M1/src/design.py) · [M2 design](M12/src/m2design.py) · [Event journal](M12/src/evt.py) · [State and replay](M12/src/m2online.py)

## Routing algorithms and subsequent requests

- [A1](A1/README.md) compares outstanding counts, predicted cache hits and the number of requests whose first-token events have yet to be published. All policies use the same event journal and consume only events published by the decision cutoff. They record event anomalies and fall back to a predefined rule.
- [A1-U](A1-U/README.md) adds A1T, which uses pending tokens only when all three quantities tie. The prespecified full-stream mean contrasts are A1 minus A1T and U minus A1. Analyze one-time interventions separately from sustained policies. U is a client-side estimate.
- [M3](M-LIT/m3-pilot.md) proposes changing only the first routing decision and measuring the wait for that request, the next 32 requests and the combined window. Where needed, control for prefix version, arrival gap and physical replica. This design remains a proposal.
- Before independent validation, separate development and holdout data and freeze the algorithm, sample size, stopping rule and performance criteria. Historical diagnostics add no new observations.
