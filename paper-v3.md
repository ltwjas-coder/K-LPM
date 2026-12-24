# Residual Batch-Aware Routing for Large Language Model Inference Using Client Events

*Draft V3. This paper covers experiments through 1.19. The [experiment log](EXPERIMENT_LOG.md) documents later single-dispatch studies.*

## Abstract

Some requests that have yet to return a first token are still queued, while others are close to completion. How can a router distinguish them? We run paired experiments on two servers with two replicas each. In fixed queues, changing the order of three equal-priority requests is enough to reverse the ranking of the replicas by time to first token as the token budget changes. For dynamic arrivals we propose Residual Batch-aware Routing (RBR). It estimates the composition and remaining duration of the active batch from client dispatch times, first-token receipts, input lengths and warmed prefix lengths. In two historical replays, routing by remaining duration reduced mean regret from 48.75 and 58.94 ms under the most recent response rule to 17.87 and 21.74 ms. In 41 dual dispatches where the target missed the next batch on at least one replica, however, mean regret increased from 76.00 to 125.29 ms. Remaining batch time can guide replica selection, but admission to the next batch limits its usefulness. These results concern single-token generation and offline dual-dispatch replay. Online single-dispatch validation remains necessary.

**Keywords** · LLM inference, request routing, prefix caching, batch scheduling, time to first token

## 1. Introduction

In one experiment, replica H had gone 110 ms without returning a first token, compared with 19 ms for L. If batches took similar times, H might seem closer to scheduling its next batch. Yet the estimated total durations based on pending work and cached prefixes were 417 ms for H and 175 ms for L. Subtracting elapsed time left 307 ms on H and 156 ms on L. When we sent the same target to both replicas, L returned its first token 124 ms earlier. Why was the replica with the longer response gap slower?

Replica selection depends on local scheduling. Prefix caching lets the model reuse computed key-value states, while the local scheduler decides which requests to prioritize. SGLang's RadixAttention supports prefix reuse across requests.[^1] Dexter et al. study the trade-off between reuse and waiting fairness in k-LPM.[^2] We keep longest prefix matching (LPM) fixed within replicas and ask what a router can infer before dispatch.

Routing methods use different levels of state detail. LMetric multiplies new prefill tokens by current batch size to score instances.[^3] BEA simulates batching from workload snapshots until the target produces a first token.[^4] simSched asynchronously replays outstanding requests using engine state.[^5] A router limited to dispatch and response events faces an ambiguity. A request without a first token may be well into execution or still awaiting scheduling. Treating it as entirely queued can count work already done.

We isolate batch workload, prefix distribution and request order in fixed queues, then test whether response timing complements work estimates under dynamic arrivals. RBR separates estimated residual time in the current batch from subsequent queueing. Finally, we use scheduling records to identify when current-batch estimates suffice and when they mislead.

## 2. Problem and measurement

### 2.1. Regret for one decision

In this study, time to first token (TTFT) runs from client dispatch to receipt of the first output token. Let H and L label logical workloads, T(H) and T(L) their measured delays, and p the probability of choosing H before dispatch. To observe both outcomes, the client freezes visible state and sends identical targets nearly simultaneously to two replicas on one host. We swap physical placements for each condition to reduce hardware bias.

Expected regret is **pT(H) + (1 − p)T(L) − min(T(H), T(L))**. A correct choice costs zero, a wrong one the absolute difference and a tied score half the difference under uniform random choice. For 600 and 800 ms, the slower choice costs 200 ms and a tie costs 100 ms. Mean regret includes correct decisions.

### 2.2. Work and response timing

The synthetic client knows each input length and warmed prefix length. Their difference gives the number of tokens requiring computation. We call dispatched background requests without a first token outstanding. Count chooses fewer outstanding requests, Reverse Count chooses more and FullToken sums uncached tokens of all outstanding requests and the target.

Ahead and Through insert the target among outstanding requests in descending order of prefix hits. Ahead counts only uncached tokens ahead of the target. Through forms batches subject to the request cap and token budget. If the next request would reach or exceed the budget, it starts another batch. Through sums work through the end of the target batch. Both choose the smaller sum using decision-time information. With dynamic arrivals, this approximation treats running work as still awaiting batching.

Hybrid distinguishes batches with equal new work and different cached context. For h cached tokens and u new tokens the causal attention pattern has uh + u(u + 1)/2 valid pairs per head per layer. On Through ties only, Hybrid minimizes accumulated pairs through the target batch. This describes computational structure without directly predicting GPU time.

LastReturn uses only background first tokens received before the decision. It chooses the longer elapsed time since the most recent first token. For continuously busy replicas with similar batch durations, that can signal an approaching scheduling opportunity. Idleness and long batches can also create long gaps. We check this interpretation against scheduler records.

### 2.3. Platform and samples

Each server has 8 NVIDIA RTX 6000D GPUs and runs two four-GPU tensor-parallel (TP4) replicas of Llama-3.1-8B-Instruct with SGLang 1.0.0. We disable chunked prefill and overlapping scheduling and generate one token per request. We warm prefixes before each measurement and drain requests afterward. Experiments 1.11–1.18 use 20 synthetic background requests and one target per replica. Experiment 1.19 reduces the background to four to inspect batch boundaries request by request.

Fixed queues release all requests together after arrival. Dynamic experiments remove this barrier. The target contains 8,192 tokens with 4,608 cached. Experiments 1.16 and 1.17 schedule 16 background requests before and 4 after the target. Experiment 1.18 varies earlier arrivals among 12, 16 and 18 and independently controls whether replicas share arrival schedules and input length sequences.

### 2.4. Pairing, controls and intervals

Experiment 1.11 averages physical placements within seed. Other fixed-queue experiments include treatment and control in each block, swapping placements for each condition. First average T(H) − T(L) over placements, then subtract the control average from the treatment average. A positive net difference means H is relatively slower. A wrong choice costs the absolute net difference and a tie half that amount. Dynamic experiments use individual dual-dispatch delays and separate identical-condition controls to estimate noise. The two regret scales are not directly comparable.

**Table 1. Dual-dispatch samples including controls and excluding warm-up**

| Experiment | Formal dual dispatches | Included in pairs | Pairing unit |
|---|---:|---:|---|
| 1.11 | 96 | 96 | 48 seeds |
| 1.12 | 96 | 96 | 24 blocks |
| Rank and workload extension | 1,352 | 1,352 | 338 blocks |
| 1.13 | 96 | 96 | 24 blocks |
| 1.14 | 17,620 | 17,088 | 534 blocks |
| 1.15 | 3,512 | 3,440 | 215 blocks |
| 1.16 | 3,054 | 3,012 | 753 blocks |
| 1.17 | 20,060 | 19,856 | 2,482 blocks |
| 1.18 | 3,034 | 2,960 | 74 cycles |
| 1.19 | 68,560 | 68,304 | 8,538 blocks |
| Total | 117,480 | 116,300 | Includes repeated configurations and swaps |

Multi-configuration comparisons require matching targets and physical swaps on the same host and round. Experiment 1.18 also requires complete cycles and 1.19 intersects blocks across budgets. Incomplete pairing excluded 1,180 dual dispatches, including 256 from 1.19. Later replays reuse these records. Valid observations remain even when predicted and actual batches differ. We bootstrap pairs within host, additionally stratifying by round for 1.17. Experiments 1.11–1.13 use 20,000 seed or block resamples. Experiments 1.15–1.18 in Sections 3 and 4 use 3,000 complete block or cycle resamples. Only the two primary tests of 1.18 adjust for multiple comparisons.

## 3. Batch composition in fixed queues

In asymmetric-cache experiment 1.11, targets have identical inputs and potentially different hits. Across 48 seeds, choosing by target hits cost 30.36 ms on average, Ahead cost 31.16 ms, adding the target itself cost 16.23 ms and Through cost 0.07 ms. To understand this synthetic result we control work, context and batch boundaries separately.

### 3.1. When requests behind the target matter

Experiment 1.12 prepares 21 requests of length 8,192 on each side. The target has 4,096 hits and ranks tenth under LPM. The cap is four requests and the budget 32,768 tokens. We hold the first nine requests and target work fixed and redistribute hits among remaining requests to keep total uncached tokens equal.

Under treatment, the final two requests in the target batch require 11,776 tokens on H and 8,704 on L. Under control their work is equal, with hit distribution differences deferred to later batches. For each block we average the H–L difference over placements, then subtract control from treatment.

Across 24 blocks and 96 dual dispatches, H was 141.98 ms slower under treatment and 0.70 ms faster under control. Using unrounded data, the mean within-block difference was 142.69 ms. All 24 blocks agreed in sign. The host-stratified 95% confidence interval was [141.29, 144.07] ms. Stopping the work estimate at the target misses computation affecting first-token delivery.

An extension put the target at ranks 6, 10 and 14, always second in its batch, and independently varied the work behind it in that batch. All 338 blocks had positive net differences. The mean increased with added work at every rank. These placements do not cover a target at the end of its batch.

**Table 2. Mean net difference in ms as later requests in the batch add work**

| Target rank | +1,024 tokens | +2,048 tokens | +3,072 tokens |
|---|---:|---:|---:|
| 6 | 41.82 | 96.04 | 142.34 |
| 10 | 39.53 | 95.16 | 141.31 |
| 14 | 39.71 | 95.91 | 141.44 |

### 3.2. Context matters at equal new tokens per batch

Experiment 1.13 holds new tokens per batch constant. The tenth-ranked target has 4,608 hits. The last two requests in its batch each compute 3,840 new tokens with 4,352 cached on H and 1,280 on L under treatment. Later batches compensate so total input, hits and new work match.

Through ties, yet the H target batch has 23,592,960 additional theoretical attention pairs per head per layer. All 24 blocks were positive, averaging 10.23 ms with a 95% interval of [9.72, 10.78] ms. The interval between scheduling records for batches three and four differed by 10.47 ms after the same control adjustment. Prefix length may also change memory access and kernel selection, precluding attribution solely to attention arithmetic.

### 3.3. Token budgets can reverse replica rankings

Experiment 1.14 crosses caps of 4 and 8 with budgets of 12,288, 16,384, 24,576 and 32,768 tokens. Boundary cases redistribute hits between two requests near the target and four later ones. Each block replays the same workload pair across all eight configurations. The budget changes target batch membership, allowing one allocation difference to produce opposite latency rankings.

Across 174 paired boundary blocks at cap 4, increasing the budget from 12,288 to 32,768 moved the mean net difference from −73.27 to +67.30 ms. Signs changed in 114 blocks. Requiring both magnitudes to exceed 10 ms in a post hoc noise check retained 67 reversals. At cap 8 the corresponding counts were 87 and 53. Section 3.5 fixes the request set to isolate order from cache allocation.

In 1.14 predicted and observed batching differed for 31 dual dispatches, all in mixed workloads. Of these, 30 entered paired analysis. Removing all 21 affected workloads across configurations for sensitivity changed mixed-group Through regret from 0.33 to 0.35 ms and Ahead from 36.62 to 33.96 ms.

### 3.4. Two tests with fresh seeds

Experiment 1.15 uses budgets of 12,288 or 32,768 for cap 4 and 16,384 or 24,576 for cap 8. In 72 mixed blocks Ahead and Through averaged 45.410 and 0.099 ms of net regret, a paired difference of 45.311 ms with a 95% interval of [31.478, 60.807] ms. Through tied in all four configurations across 73 context blocks. Hybrid reduced mean regret from 2.326 to 0.245 ms, a paired difference of 2.081 ms with a 95% interval of [1.734, 2.433] ms. These tests support estimating target batch boundaries and distinguishing context at equal work.

### 3.5. Reversals from ordering equal-priority requests alone

Experiment 1.19 sends the same five requests to each side with identical prefix warm-up per request. The target arrives last and ranks second after sorting by hits. The first two require 2,048 and 3,584 new tokens, totaling 5,632. Each remaining request has 1,024 hits and ties break by arrival order. In the primary experiment their new token counts are 7,168, 3,072, 3,072 on H and 3,072, 3,072, 7,168 on L.

Batches contain at most four requests and strictly fewer tokens than the budget. The first request that does not fit ends the batch. At 12,288, the third request on H would bring work to 12,800, leaving only 5,632 in the target batch. L admits two small requests for 11,776. At 24,576 both hit the four-request cap. H now processes 15,872 versus 11,776 on L.

Hosts alternate budgets in opposite orders. Each complete block has eight dual dispatches across two budgets, different-order treatment versus same-order control and two placements. In 4,267 primary blocks, mean net differences were −222.761 and +191.450 ms, a swing of 414.211 ms. Every block was below −10 ms at low budget and above +10 ms at high budget. Raising both thresholds to 20 ms left the result unchanged. Median absolute time difference in same-order controls was 0.449 ms.

Shrinking the large request to 6,656 exactly fills the low budget, still requiring a new batch. All 1,423 blocks reversed. At 6,144 it fit and none of 1,424 blocks met the reversal criterion. With three equal lengths none of another 1,424 reversed. Order and batch records matched the design throughout. Repetition measures reproducibility for these shapes. The reversal rate in natural traffic remains unknown.

## 4. Replica selection with dynamic arrivals

### 4.1. Configuration and snapshot freshness

Experiment 1.16 compares steady and bursty arrivals under cap 4 with budget 12,288 and cap 8 with budget 24,576. Across 2,408 treatment dual dispatches, Through reduced mean regret relative to Ahead by 41.85 ms, 95% interval [26.96, 57.02] ms. A snapshot 250 ms older raised Through regret by 13.80 ms, 95% interval [2.61, 25.56] ms. The configurations vary cap and budget together.

Experiment 1.17 crosses steady and bursty traffic with caps of 4 or 8 and budgets of 12,288 or 24,576. Retain blocks valid under all four configurations with physical swaps within host and round. Of 20,060 dual dispatches, 15,888 entered treatment, 3,968 identical-condition controls and 204 lacked complete pairing.

In treatment, Through lowered mean regret from 135.52 to 89.67 ms relative to Ahead. Resampling whole blocks by host and round gave a paired difference of 45.86 ms, 95% confidence interval [40.60, 51.30] ms. Aging the snapshot by 250 ms raised Through regret by 16.02 ms, 95% interval [11.55, 20.64] ms.

At cap 8 with budget 12,288, Ahead minus Through was just 1.64 ms, 95% interval [−3.83, 7.05] ms. Doubling the budget at the same cap raised the difference to 105.72 ms, 95% interval [91.15, 119.46] ms. A larger request cap alone cannot guarantee greater value from estimating whole batches.

### 4.2. Why might the replica with more outstanding requests be faster?

Across 11,711 measurements with unequal counts in 1.17, the replica with more outstanding requests averaged 705.57 ms and the one with fewer averaged 811.55 ms. This reversal motivated a closer look at response timing. A batch of responses removes several outstanding requests at once. Counts then rise as requests arrive before the next responses. High counts can therefore reflect both load and elapsed time since the last response.

### 4.3. Does timing remain informative after traffic changes?

Experiment 1.18 independently varies whether the replicas share background arrival schedules and input length sequences, with an identical-condition control. Each host contributes 37 complete cycles covering two traffic patterns, five conditions, the two configurations from 1.16 and two placements. Of 3,034 dual dispatches, 2,960 enter complete-cycle analysis. Group II in Table 3 contains 592 measurements with independent schedules and lengths.

**Table 3. Mean offline regret in ms. Lower is better.**

| Rule | 1.16 treatment | 1.17 treatment | 1.18 independent group II |
|---|---:|---:|---:|
| Count | 160.60 | 151.48 | 131.42 |
| Reverse Count | 89.87 | 73.36 | 128.57 |
| FullToken | 138.53 | 125.42 | 115.75 |
| Ahead | 145.34 | 135.52 | 122.15 |
| Through | 103.49 | 89.67 | 93.60 |
| LastReturn | 48.75 | 43.08 | 58.94 |

In the 510 unequal-count measurements in II, the side with more requests was only 3.30 ms faster on average. In a planned comparison, Through reduced mean regret versus Reverse Count by 34.97 ms, with a 97.5% confidence interval of [1.97, 70.95] ms. The Through minus Reverse Count difference was 30.42 ms lower in II than under shared schedules and lengths, with a 97.5% interval of [−71.38, 8.15] ms. This interval includes zero, leaving the role of traffic independence in the ranking change uncertain.

LastReturn arose from a retrospective observation in 1.17, outside the two prespecified primary tests of 1.18. In II it reduced mean regret versus Through by 34.66 ms (37.03%). Resampling complete cycles within host gave an exploratory 97.5% interval of [1.86, 64.71] ms. Even among 82 equal-count observations, LastReturn averaged 46.44 ms versus 97.20 ms for Through. This small subgroup only checks whether timing can still distinguish equal counts.

In II the respective reductions for steady and bursty traffic were 21.24 and 48.07 ms, and those for hosts A and B were 22.58 and 46.74 ms. These subgroups share cycles and cannot serve as independent replications. The 1.16 timing result in Table 3 was also retrospective.

### 4.4. Where does the latency difference arise?

After routing, we read server scheduling records. We split TTFT at the median target batch timestamp across the four tensor-parallel processes. The first part covers dispatch to that record and the second covers the record to client receipt. For both, subtract chosen from unchosen time, retaining negative differences for mistakes.

Across the 592 observations in II, the replica chosen by LastReturn returned its first token 142.10 ms earlier on average. Of that difference, 138.90 ms preceded the scheduling record and 3.20 ms followed it. This compares replicas within a dual dispatch. Table 3 compares rules using regret relative to the faster replica.

The server records a batch after the scheduler prepares its plan. That timestamp cannot precisely locate GPU execution boundaries. Most of the difference precedes the target batch record, but this decomposition cannot separate residual execution time, queueing behind earlier batches and client transport.

## 5. Estimating remaining time from client events

### 5.1. Separating the active batch from the queue

Section 3 shows how later requests change target batch size. Section 4 shows the importance of time before that batch under dynamic arrivals. RBR first infers which requests are running, then estimates their remaining service time. Scoring uses only known lengths, warmed hits, batching limits and client dispatch and first-token events available at the decision. Later arrivals and server records enter only evaluation and diagnostics.

Let t be decision time. For each replica, define b as the later of the most recent first-token receipt and the earliest dispatch among outstanding requests. Without prior receipts, use the earliest outstanding dispatch. This bound prevents idle time from counting as progress. Among requests dispatched by b and still outstanding at t, sort by LPM with dispatch order breaking ties. Pack the first batch under the request cap and strict token budget to estimate the active batch. With no outstanding requests, set remaining time to zero.

### 5.2. Batch duration

Let U be total uncached tokens in a batch and A the sum of attention pairs defined in Section 2.2. Fit duration on 15,888 treatment dual dispatches from 1.17. Within each replica, sort first-token receipts and group records within 5 ms of the first receipt in their group. Use the last receipt as the end and the later of the previous group end and this group's earliest dispatch as the start. The first group uses only its earliest dispatch.

This gives 102,732 approximate batches. Nonnegative least squares yields the duration in milliseconds, with coefficients rounded to four decimal places.

**C = 5.1793 + 36.4598 × U / 1,024 + 0.8092 × A / 1,024²**

Mean absolute error on the fitting sample is 8.12 ms. Grouping responses can split or merge real batches. This error measures fit to client intervals only.

### 5.3. Routing score

For the inferred batch set R = max(0, C − (t − b)). Remove that batch from outstanding requests, insert the target and repack through its batch. Let Q sum estimated durations of full batches ahead of the target, B be the duration of the target's entire batch and T the duration of the target alone. Choose the replica with the lower score.

**S = R + T + λ(Q + B − T)**, with 0 ≤ λ ≤ 1.

The weight λ affects only subsequent queueing and other requests in the target batch. At λ = 1 all estimated work counts. At λ = 0 only remaining active time and target cost remain. In 1.16 and 1.18 the target has identical length and hits across replicas. T cancels and the simplified rule can compare R directly. Unequal hits require separate validation of these forms.

A search on 1.17 in steps of 0.05 minimized average regret at λ = 0.35. We fixed this value for discounted RBR and kept both endpoints as controls. This score ranks replicas without calibrating end-to-end latency. In the opening example from 1.18, H's longer response gap offset only part of its greater batch duration.

## 6. Historical replay and errors

### 6.1. How much does subtracting elapsed time help?

We scored each of the 2,408 treatment dual dispatches from 1.16 and the 592 in group II of 1.18 before reading either measured delay. A linear baseline converts Through at 10.5 ms per 1,024 tokens and subtracts the latest response gap, with the coefficient also chosen on 1.17. One control rebatches every outstanding request with the duration model. Another separates the active batch but charges its full duration.

**Table 4. Mean regret on the same historical records in ms**

| Score | 1.16 treatment | 1.18 independent group II |
|---|---:|---:|
| Through | 103.49 | 93.60 |
| LastReturn | 48.75 | 58.94 |
| Linear combination of work and response gap | 45.67 | 54.89 |
| Rebatch all requests | 105.11 | 95.99 |
| Separate the active batch without subtracting elapsed time | 94.59 | 91.42 |
| Full RBR (λ = 1) | 37.71 | 36.53 |
| Simplified RBR (λ = 0) | 17.87 | 21.74 |
| Discounted RBR (λ = 0.35) | 20.69 | 19.95 |

Relative to LastReturn, simplified RBR reduced mean regret by 30.88 and 37.21 ms, with 97.5% intervals of [23.91, 38.10] and [15.21, 63.02] ms. Replacing total active batch duration with residual time while retaining all subsequent work lowered regret in II from 91.42 to 36.53 ms. Recognizing the active batch without accounting for progress overstates remaining work.

Discounted RBR raised the correct-choice rate in II from 73.14% under LastReturn to 83.28%. Simplified minus discounted regret was −2.82 ms in 1.16, interval [−5.69, −0.17], and +1.79 ms in II, interval [−3.01, 6.75]. The ordering differs by dataset. Evidence for a fixed discount over the simplified rule is insufficient.

Intervals use 5,000 paired resamples within host over 602 complete blocks and 74 complete cycles respectively. Differences precede rounding. Both datasets informed design, so these exploratory replays carry no multiple-comparison adjustment. Independence in II describes how the two background streams were generated.

### 6.2. Why does the advantage disappear when the target misses the next batch?

We checked proxies against scheduling records only where all four tensor-parallel processes agreed on batch boundaries around the decision and timestamps were ordered correctly. In II, 1,181 of 1,184 replica observations were classifiable. Estimated active batch membership exactly matched the last pre-decision scheduling record in 1,125 cases (95.26%). This measures agreement with scheduling records. Actual GPU execution remains unobserved.

Define the next batch as the first one recorded after the decision. A dual dispatch misses it if the target is scheduled later on either replica. Three unclassifiable dispatches remain in Table 4. The final two rows of Table 5 subdivide the 41 misses using observed send and admission order.

**Table 5. Mean regret by observed admission in ms**

| Admission | Dual dispatches | LastReturn | Simplified | Discounted |
|---|---:|---:|---:|---:|
| Both enter the next batch | 548 | 57.99 | 14.11 | 12.72 |
| At least one misses | 41 | 76.00 | 125.29 | 118.12 |
| Of those, a later higher-hit request enters first | 14 | 110.89 | 104.28 | 83.30 |
| Of those, no such event observed | 27 | 57.91 | 136.18 | 136.18 |

Across the 41 dual dispatches, 43 replica sides each missed one batch. On 14 sides a later-sent background request with a longer cached prefix entered first. Removing those requests from the recorded batch would have left room for the target under static count and token checks on all 14 sides. Another 22 sides lacked capacity without later requests entering first. The remaining 7 had enough static capacity yet did not admit the target.

A decision-time Q above zero predicts at least one whole batch ahead of the target. Only 4 of the 43 misses met this condition. For the remaining 39, the model predicted admission, including 21 where it correctly inferred active batch membership. Identifying the active batch does not suffice to predict the next one.

Discounted RBR's excess loss relative to LastReturn concentrated in the 27 cases without observed overtaking by a later higher-hit request. Detecting later arrivals alone cannot cover them. Client send order does not guarantee server receipt order. Removing requests statically cannot reproduce scheduling. These retrospective groups suggest hypotheses and are unavailable as live routing conditions.

### 6.3. Delayed and incomplete observations

We kept measured outcomes fixed while changing event visibility. Delaying every receipt by 20 ms and hiding those moved beyond the decision raised mean discounted regret in II from 19.95 to 41.64 ms. Independently hiding each historical request with 50% probability over ten repetitions gave mean regret of 68.84, 67.55 and 67.39 ms for discounted RBR, simplified RBR and the linear baseline respectively. Partial traffic visibility can erase the advantage seen with complete records.

## 7. Limitations and directions for validation

Batch boundaries can reverse the faster replica in fixed queues. In dynamic traffic, fully counting subsequent work can reduce accuracy. Fixed queues expose a known request set to the scheduler. In dynamic systems both errors in earlier batch inference and future arrivals change the target batch. A longer prediction horizon can compound error.

Future controlled tests should separate progress and reuse. Experiment 1.20 could fix queueing conditions and vary target phase against short and long batches so that the response gap and estimated residual time favor opposite replicas. Experiment 1.21 could increase target hits incrementally on the side with longer waits until reuse offsets the delay. Scheduling records should verify both manipulations.

For missed admissions, control queued work, later high-hit arrivals and when the target reaches the scheduler separately. Estimate unexpected miss risk only if the next batch is predicted to have room. Otherwise the adjustment could count known waiting twice. Fix the score before testing any correction on fresh traffic.

These experiments use synthetic prefixes, fixed LPM, single-token generation and prefill without overlap. Deployed routers may lack shared events and must estimate reuse in real time. Dual dispatch processes the target on both replicas and cannot capture how successive single choices reshape queues and caches. Offline regret reductions cannot be converted to reductions in online mean TTFT or its 99th percentile.

## 8. Conclusion

Ordering equal-priority requests and changing the batch budget can reverse replica rankings for an identical request set. Estimating remaining active batch time from client events reduced mean regret relative to the latest response gap alone in two dynamic replays. Most gains came when the target could enter the next batch on both sides. When at least one side missed, both simplified and discounted RBR had higher mean regret than LastReturn. Identifying these requests before dispatch is central to deciding how much weight subsequent work should receive.

[^1]: Lianmin Zheng et al., “[SGLang: Efficient Execution of Structured Language Model Programs](https://arxiv.org/abs/2312.07104),” arXiv:2312.07104, abstract.
[^2]: Gregory Dexter et al., “[LLM Query Scheduling with Prefix Reuse and Latency Constraints](https://arxiv.org/abs/2502.04677),” NeurIPS 38 (2025), abstract.
[^3]: Dingyan Zhang et al., “[Simple is Better: Multiplication May Be All You Need for LLM Request Scheduling](https://arxiv.org/abs/2603.15202),” arXiv:2603.15202 (2026), abstract.
[^4]: Shivam Patel et al., “[Mind the Delay: Latency-aware Query Routing for Heterogeneous LLM pools](https://arxiv.org/abs/2607.18253),” arXiv:2607.18253v2 (2026), sec. 4.1.
[^5]: Erfan Mehraban, “[simSched: Request Scheduler for LLM Inference Using Asynchronous Engine Replay](https://theses.lib.sfu.ca/file/thesis/etd24609-erfan-mehraban-master-thesis.pdf),” master’s thesis, Simon Fraser University, 2026, sec. 7.1.
