# Can first-token progress guide routing with several requests in flight?

**A randomized M2C pilot is warranted.** With 4–6 requests per replica and equal predicted reuse, which signal lowers target TTFT when dispatch age and first-token progress disagree? Historical observations are highly imbalanced. Of 120 Shortest trials in 1.37B, 99 had an eligible decision. At the first such decision, the router followed age 95 times and the other side only 4 times. The outcome of the alternative action is unknown. M2B studies one request per replica. M1 retains its four arms and two primary contrasts. See the [pilot design](pilot.md).

## 1. Finding progress differences in 62,388 arrivals

We checked archive hashes, windows, dispatches, directory state, in-flight work, completion feedback and grouping for all 924 trials across three phases and two hosts. All 470,841 scoring requests succeeded. The main exploratory analysis uses the A0 population on Shortest in 1.37B at 70% of calibrated capacity. We examine 1.37A at the same load and the two 1.37C loads separately.

- **n** counts dispatched requests without recorded completion, including waiting and active work. Compare equal n across replicas. Server queue length can differ.
- **P** counts in-flight requests with no first token received strictly before the decision cutoff. Lower P means more first tokens received. The original implementation logged these timestamps only at completion. We reconstruct them offline.
- **Age** is the mean elapsed time from prior dispatch decisions to the current cutoff. Prefer the side with earlier mean dispatch. **W** sums estimated prefill times at dispatch and divides by 8. Prefer lower W with the original fallback on ties. A strict conflict excludes differences of at most 0.000001 ms.

Of 62,388 scored decisions, 12,599 (20.19%) had equal n ≥ 2. P differed in 7,678. Requiring equal predicted hits for the target leaves **5,370 (8.61%)**. Actual hits can still differ from predictions.

| n per replica | Busy ties | Equal hits, unequal P | P opposes age | P strictly opposes W | P opposes both |
|---|---:|---:|---:|---:|---:|
| 1 (M2B reference) | 5,710 | 1,434 | 29 | 363 | 0 |
| 2 | 3,510 | 1,264 | 45 | 386 | 2 |
| 3 | 2,360 | 896 | 87 | 278 | 14 |
| ≥ 4 | 6,729 | 3,210 | 672 | 1,047 | 146 |
| ≥ 2 | 12,599 | 5,370 | 804 | 1,711 | 162 |

Age conflicts rise from 2.02% at one request per side to 20.93% at four or more. Shortest chose lower P only 57 times in the 804 conflicts. At depth one, earlier dispatch and progress are hard to distinguish. [Depth counts](depth.csv) · [Opportunities](opportunities.csv)

A0 counted 2,297 multi-request disagreements between A1 and H, including 1,383 equal-hit progress switches and 914 vetoes when hits and progress conflicted. The 5,370 opportunities above include states in which the rules already agree.

## 2. Which existing requests finish first?

Freeze the set of existing requests at each decision. Using actual last-token times, compare the first completion, mean remaining time and last completion on each side. Later arrivals can affect those requests even though we exclude the arrivals from the sets. The table gives agreement rates over the same 5,370 states.

| Rule | First completion | Shorter mean remaining time | Earlier final completion |
|---|---:|---:|---:|
| Lower P | 77.84% | 73.17% | 66.96% |
| Earlier mean dispatch | 72.40% | 68.14% | 62.12% |
| Lower W | 61.86% | 60.17% | 57.65% |
| Arrival parity | 60.88% | 56.50% | 52.53% |

With a P gap of one, the lower-P side completed one request first in 71.52% of cases. With a gap of at least two the share rose to 92.70%. When P opposed both age and W, the lower-P side completed one first in only 83/162 states and cleared the original set first in 95/162. The overall 77.84% cannot be applied directly to that subset.

In 5,084/5,370 cases (94.67%), the new request received a first token before all old requests finished on its chosen side. Their execution can overlap. Client first- and last-token times do not reveal GPU batches, available slots or remaining prefill. [Completion order](race.csv) · [P combinations](P_pairs.csv)

## 3. Observed TTFT on selected replicas

Within a trial, match n, the unordered pair of P values, target input length and predicted hits. Require observations of both choices in each cell. Compute mean TTFT on the higher-P side minus the lower-P side, weighting cells by the product of the two counts divided by their sum. TTFT starts at scheduled arrival. These comparisons match different requests. No latency is available for an unchosen action.

| Matching rule | Requests | Observed difference in ms |
|---|---:|---:|
| Basic within-trial match | 626 | +149.44 |
| Also match physical replica | 367 | +140.38 |
| Retain only correct hit predictions | 512 | +150.74 |
| Also match selected W in 10 ms bins | 289 | +124.81 |
| Also match selected mean age in 100 ms bins | 121 | +86.73 |
| Match both age and W bins | 53 | +44.46 |
| Basic match restricted to age conflict | 6 | Insufficient |
| Basic match restricted to both conflicts | 0 | Unavailable |

Basic matching covers 626/5,370 (11.66%). Mean TTFT was 392.93 ms on lower P and 542.37 ms on higher P. Of 40 host-repeat blocks, 37 agreed in sign. Resampling entire repeats with replacement within host 16,000 times gave an exploratory 95% interval of [+117.85, +180.57] ms. Host A and B differences were +153.53 and +146.43 ms. Split and Guarded Bayesian traces yielded +160.96 and +173.06 ms under the same planned traffic. These are dependent observations.

Mean age was 77.70 ms shorter on the higher-P side. Matching restrictions change the sample. Neither the gap between 149.44 and 44.46 nor the interval resolves selection and unobserved batch effects. **Do not interpret +149.44 ms as a switching benefit or multiply it by coverage to forecast overall gains.** [Statistics](matched_ttft.csv) · [245 basic cells](matched_cells.csv)

## 4. Overall progress versus which replica leads

Fit a piecewise linear model for observed TTFT on the chosen side using 8,875 Shortest states with multiple requests and equal predicted hits in 1.37B, including equal P. Evaluate unequal P only in A and C, outside fitting. Entries are mean absolute errors in ms. Lower is better.

| Test population | Requests | History | Add unordered P | Identify selected P | Extra reduction |
|---|---:|---:|---:|---:|---:|
| 1.37A, 70% | 2,017 | 125.84 | 107.39 | 107.04 | 0.36 |
| 1.37C, 55% | 1,012 | 103.28 | 87.20 | 86.83 | 0.37 |
| 1.37C, 80% | 2,745 | 184.83 | 155.53 | 153.01 | 2.52 |

History includes host, selected side, input, predicted hits, n, both W values, mean and extreme ages and dispatch counts over several windows. Unordered P adds only its minimum and maximum. Differences use unrounded estimates. Dispatch history can indirectly identify the leader. Removing age features increases the incremental reductions to 15.99, 14.71 and 17.51 ms. Adding direction-by-depth and other interactions gives full-model errors of 106.91, 86.27 and 152.69 ms.

P carries progress information. History and aggregate state explain much of it. Direction adds most at high load in this model. Lower prediction error alone cannot establish a latency gain or the need for a live feedback channel. A and C have been used for exploration. [Predictions](prediction.csv)

## 5. Pilot population

Depth 4–6 preserves most trigger trials while avoiding harder-to-interpret deeper queues. Keep depth ≥ 7 for an extension. Client depth need not equal the server batch cap. With one intervention per trial, n ≥ 4 yields 104/120 trigger trials, 4–6 yields 99/120 and n = 2 yields 37/120.

Prioritize age conflict and examine simultaneous W conflict separately. If P helps forecast overall difficulty without materially improving target choices, narrow the claim. A1 must evaluate sustained routing and M3 must measure downstream costs.

## Reproduction

The following Python 3.10+ standard-library commands require the private archives and regenerate derived CSVs. Use a separate working copy.

```sh
python -B M2C-1.37/extract137.py /path/to/results
python -B M2C-1.37/analyze.py
python -B M2C-1.37/predict.py
python -B M2C-1.37/opportunities.py
python -B M2C-1.37/verify.py /path/to/results
```

[Extraction](extract137.py) · [Matching](analyze.py) · [Prediction](predict.py) · [Triggers](opportunities.py) · [Independent verification](verify.py)

The last script independently checks denominators, first completions, within-trial mean differences and first triggers from raw logs. The archives and intermediate `ties137.csv.gz` are excluded.

B70, A70, C55 and C80 denote phase and calibrated load. The host field identifies the machine. Filter `phase=B70` and `policy=shortest`. In race.csv use next_n, mean_n and clear_n as denominators. In matched_ttft.csv, trial requires the same trial and across relaxes the repeat. In prediction.csv choose `subset=P_different` and models history, unordered and p. Phase C retains 47 complete groups at 55% and 45 at 80% with different scenario mixes. No 1.38 results or changes to M1 enter this analysis.
