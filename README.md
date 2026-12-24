# K-LPM · Cache-aware routing and time to first token

**When a router can choose between two inference replicas, does reusing more cached tokens make the whole request stream faster?** K-LPM studies routing between replicas, each running SGLang with longest-prefix-match (LPM) scheduling. The experiments progress from sending the same request to both replicas and replaying routing decisions offline to sending each request to just one replica under continuous traffic.

[Experiment log](EXPERIMENT_LOG.md) · [Request-level analysis](analysis-1.37/README.md) · [Verification script](verify_results.py) · [Early paper draft](paper-v3.md) · [Experiment plan](EXPERIMENT_PLAN.md)

## Main result

On the synthetic workload in experiment 1.37B, Split reused **45.84 more tokens per request** than Shortest, yet increased mean time to first token (TTFT) by **7.325 ms**. Split increased cache hits in all 40 paired blocks and increased mean TTFT in 35.

| Metric | Shortest | Split | Split minus Shortest |
|---|---:|---:|---:|
| Cached tokens reused per request | 2,622.24 | 2,668.08 | +45.84 |
| Mean TTFT (ms) | 360.91 | 368.23 | +7.325 |
| Mean of trial P99 values (ms) | 1,256.25 | 1,256.66 | +0.417 |

We calculated differences before rounding. The two-sided 98.75% confidence interval for the increase in mean TTFT was **[+4.623, +9.960] ms**. The prespecified P99 noninferiority margin, `1.02 × P99(Shortest) − P99(Split)`, was +24.708 ms with an interval of [−2.913, +51.996] ms. Split did not pass this test. Against a second baseline, guard_bayes, Split saved an estimated 1.942 ms on average, with an interval of [−0.447, +4.321] ms.

**Shortest** chooses the replica with fewer outstanding requests and breaks ties by request index parity. **Split** favors the replica with more predicted cache hits when both are idle. For equal nonempty queues it considers the cost of the new request and the work already in flight. For unequal queues it uses a load guard. The policies differ in several decisions, so this comparison alone cannot identify the cause of the slowdown.

## Sample and statistical design

Experiment 1.37 covered 924 trials and 470,841 scored arrivals, with zero failures during scoring.

| Phase | Trials | Purpose |
|---|---:|---|
| A | 288 | Describe six policies. The higher-hit choice was faster in all 343 matched disagreements with both replicas idle. These covered only 1.40% of arrivals. |
| B | 360 | Test fixed policies. Each policy had 120 trials and 62,388 scored arrivals. |
| C | 276 | Explore two load levels using 92 complete groups of three policies. |

In phase B, each host ran two replicas. Open-loop traffic arrived at 70% of the host's calibrated completion rate. Each trial had 30 seconds of warm-up and 90 seconds of scoring, with output fixed at 16 tokens. We measured TTFT from scheduled arrival to receipt of the first output token.

We calculated metrics per trial and gave equal weight to three scenarios. Two used Poisson arrivals with fixed or variable input lengths. The third used bursty arrivals with variable lengths. Each host contributed 20 paired blocks. We resampled whole blocks within hosts 16,000 times and applied a Bonferroni correction to the four primary comparisons.

[Summary report](shared/evidence/reports/1.37.txt) · [Trial data](shared/evidence/1.37/trials.csv) · [Primary and secondary comparisons](shared/evidence/1.37/contrasts.csv) · [Paired blocks](analysis-1.37/blocks.csv) · [Post hoc groups](analysis-1.37/decomposition.csv)

## Reproduce the results locally

Run these commands from the repository root with Python 3.10 or later. We verified them with Python 3.13.2. They use only the standard library and run offline without a GPU, model weights or raw request logs.

```sh
python -B -X utf8 verify_results.py
python -B -X utf8 A1/verify.py --sim-only
python -B -X utf8 A1-U/verify_local.py --sim-only
python -B -X utf8 A1-LIT/overlap.py
```

The first command checks the [SHA-256 manifest](SHA256SUMS.txt), recomputes the four intervals from the trial data and verifies the cache and latency differences in every block. It prints the original tests as baseline minus candidate, then switches to the direction used in the table above for the last two lines.

```text
split - shortest: +45.84 tokens, +7.325 ms
More hits: 40/40 | Slower: 35/40
```

The second and third commands run 22 unit tests and offline simulations covering replica selection, event order, fallback behavior, pairing and output consistency. The fourth reconstructs disagreements between two selection rules from existing counts. Simulated timings cannot establish online performance.

## Guide to the evidence

| Question | Where to start | Scope |
|---|---|---|
| How does remaining batch time affect routing? | [RBR paper, draft V3](paper-v3.md) · [1.19 report](early-results/119/report.txt) | The draft ends at 1.19 and focuses on regret in dual dispatch and offline replay. |
| Do offline gains carry over to single dispatch? | [Reports for 1.20–1.37](shared/evidence/reports/) · [Corrected 1.27 report](shared/evidence/1.27/report.txt) | Each batch has its own sample and decision criteria. |
| Can first-token events supplement queue length? | [A0](shared/evidence/A0/KLPM-A0.md) · [A1](A1/README.md) · [Event journal](M12/src/evt.py) | Historical states let us check choices. Latency on the unchosen replica is unobserved. |
| Does estimated work help break a three-way tie? | [A1-U](A1-U/README.md) · [Disagreement analysis](A1-LIT/README.md) | A1T would redirect 1,893 of 62,388 decisions on the Shortest trace. The effect on a live stream remains unmeasured. |
| How does one choice affect later requests? | [Deep queues](M2C-1.37/README.md) · [Prefix revisits](M-LIT/README.md) | These analyses reuse 1.37. The traces may already have diverged, so the comparisons cannot isolate the effect of one routing change. |

## Release scope

This snapshot, dated 24 December 2026, includes research drafts, aggregate data, algorithm implementations and offline checks. It excludes raw request archives, server launch packages and internal coordination records. [Historical input hashes](A1/evidence/historical.json) identify the original sources. Full historical replay without `--sim-only` and some analysis scripts require those archives or internal experiment packages. The public data support the primary tests above but cannot reconstruct every request's execution.
