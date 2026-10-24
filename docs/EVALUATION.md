# Evaluation design

## Question
Does LLM-automated analysis produce reports that are accurate, complete and cheap enough to be useful, and does verification plus human review reduce the risk?

## Conditions
Provider/model (at least two) x verify-and-repair {on, off}. Datasets: `sales`, `churn`, `healthcare` (seeded synthetic, ground truth planted and computed independently in `eval/datasets.py`). Add one or two real public datasets for the essay and write their answer keys by hand.

## Metrics
| Metric | Definition |
|---|---|
| `hallucination_rate_raw` | unsupported numbers / numbers checked, in the model's first narrative draft |
| `hallucination_rate_final` | same after repair (equals raw when repair is off) |
| `claim_accuracy` | 1 - `hallucination_rate_final` (fidelity of the report to computed results) |
| `insight_coverage` | planted insights whose true value (to displayed precision, right sign) appears in the final narrative / total planted insights |
| `step_success_rate` | analysis steps that executed / steps planned |
| `needs_review` | share of runs routed to a human |
| `reproducibility` | mean pairwise Jaccard of covered-insight sets across repeats on the same dataset |
| `latency_s`, `cost_usd`, `tokens` | wall time, LLM spend and tokens per report |
| human time | **you** time a manual analysis of each dataset and pass `--manual-minutes` |

## Scoring rubric for human spot checks (optional, recommended for 10 reports)
For each finding: 2 = correct and meaningful, 1 = correct but trivial or vague, 0 = wrong or misleading. Report the mean and note disagreements.

## Threats to validity (put these in the essay)
- Synthetic data has clean planted effects; real data is messier.
- Coverage is number matching, a proxy: it can miss a correct insight phrased without the number, and cannot detect a right number with a wrong explanation.
- `claim_accuracy` measures fidelity to the model's own computed facts. A wrong query still yields "faithful" wrong numbers; planted ground truth (coverage) is what catches those.
- Few repeats and temperature 0 understate variance. Use 5 or more repeats for stronger claims.
- Manual time is self-reported and depends on the person.
- Prices and model versions change; record the model string and date with every result.
