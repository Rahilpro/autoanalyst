# Evaluation protocol

## Frozen inputs and references

The versioned input set is `eval/frozen/seed0-v1/`. It contains seed-0 CSV inputs, `manifest.json` with row counts, schemas, objectives and SHA-256 hashes, and `references.json` with deterministic reference values and calculation descriptions. Existing files under `examples/` and prior results are not overwritten.

The CSV missing-value policy is deterministic: blank fields are missing; exact `None` values found in delimited files are preserved as category values; the cleaner's existing other placeholder rules remain in effect. Numeric blank fields remain missing and numeric parsing is tested. If a literal `None` was intended to mean missing, normalize it to a blank before freezing the input. Churn has 512 `None` internet-service category values and 40 blank `total_charges` values.

The answer-key calculations are implemented in `eval/datasets.py` using pandas/numpy and are separate from the AutoAnalyst pipeline. They share the repository and numerical libraries, so they are not an independently audited external oracle. The benchmark uses synthetic data and does not establish performance on real or sensitive data.

## Conditions and reproducibility

The planned comparison is:

- Manual Python/SQL analysis: one analyst session per dataset, using the same frozen CSV, fixed objective, and report rubric.
- Gemini and OpenAI through AutoAnalyst: three repeats per dataset with verification/repair on and three with it off. This is 18 runs per model and 36 real-model runs total.
- Mock providers: integration checks only. They are labeled `mock_integration`, grouped separately, and excluded from real-model quality claims.

The harness uses the frozen seed-0 files, cache disabled, temperature 0, and records provider, resolved model, dataset hash, repeat, repair setting, Git revision, and relevant limits. Backend aliases, model-side nondeterminism, provider retry behavior, and reasoning-token accounting cannot be fully controlled. Three repeats support descriptive comparisons only.

Run the offline harness with mock providers only, for example:

```bash
AA_PROVIDER=mock .venv/bin/python -m eval.run_eval --datasets sales --providers mock --repeats 1 --no-ablation
```

This creates `eval/results/<experiment-id>/` with `experiment.json`, `verifier_benchmark.json`, incrementally saved `results.csv`, `results.md`, and per-run artifacts under `runs/<run-id>/lake/`. Existing experiment IDs are rejected. A still-running row after an interruption is evidence of an incomplete attempt, not a successful run.

`--estimate-only` computes a local cost forecast and does not construct a model or make a request. Its token assumptions are not usage measurements, and the forecast is not a cumulative budget cap.

## Metrics and denominators

| Metric | Definition |
|---|---|
| Numeric grounding | Ledger-grounded/weak/unsupported counts and grounding score among non-ignored extracted numbers. This measures agreement with the pipeline fact ledger, not independent factual accuracy. |
| Numeric truth coverage | `insight_coverage`: frozen reference values appearing somewhere in narrative text divided by reference insights. This is a value-presence proxy and does not establish correct entity/metric attribution. |
| Numeric factual accuracy | Left blank in automated run rows until claims are mapped and independently adjudicated against metric, entity, unit and period. Do not substitute grounding or coverage for accuracy. |
| Semantic classifications | Counts of supported, contradicted and uncertain verifier classifications. Contradiction rate uses determinate claims (supported + contradicted); uncertainty rate uses all semantic checks. Uncertain is not counted as a confirmed hallucination. |
| Labeled verifier precision/recall/F1 | Reported separately in `verifier_benchmark.json` for the fixed 12-case claim set. Numeric and semantic confusion matrices are separate; ground-truth uncertain semantic cases are excluded from binary confusion counts and reported separately. |
| Repair | Code and narrative repair attempts, and verified-success count/rate. Narrative success requires an initially unsupported numeric claim to be absent after repair and re-verification. |
| Step success | Successful planned analysis steps divided by planned steps; planning and run failures are reported separately. |
| Human review | Runs routed to review divided by non-failed runs. Review routing is distinct from later approval/rejection. |
| Latency | Wall time around `run_pipeline`; excludes dataset generation and manual work. |
| Tokens and cost | Provider-reported input/output token usage and a local estimated cost. Failed provider attempts may have unknown billable usage. |
| Reproducibility | Mean pairwise Jaccard similarity of covered frozen insight IDs across successful repeats in a condition. With three repeats, there are only three pairs. |

## Manual baseline protocol

For each dataset, use the exact file and objective recorded in the freeze manifest. Before viewing `references.json`, save the Python/SQL code, findings, caveats and a short report using the same expected metric list. Start an active-time timer when beginning the analysis and stop when the report is saved; record pauses separately. Record Python/SQL and library versions, cleaning decisions, exclusions, and caveats. Then compare each claim with the frozen reference by metric, entity, unit and population/period. Do not enter estimated or reconstructed time. One analyst per dataset is descriptive evidence, not a population-level manual benchmark.

## Budget and failure handling

The dry-run forecast assumes 20,000 input and 8,000 output tokens per run, 18 runs per model (three datasets × three repeats × two repair settings), and a 50% contingency. At the official rates checked on 2026-10-28—OpenAI GPT-5 mini $0.25/$2.00 and Gemini 3.8 Flash $0.75/$3.75 per million input/output tokens—the forecast is $0.378 for OpenAI plus $0.810 for Gemini, or $1.188 total and $1.782 including contingency. These are forecasts, not usage measurements. The [OpenAI model page](https://developers.openai.com/api/docs/models/gpt-5-mini) currently marks GPT-5 mini deprecated. [Google's pricing page](https://ai.google.dev/gemini-api/docs/pricing) lists Gemini 3.8 Flash introductory pricing through 2026-12-31, then higher rates from 2027-01-01. Recheck both model availability and prices before a pilot; the OpenAI estimate is illustrative until a non-deprecated model is selected and priced.

The existing per-run guard is not a strict per-request or experiment-wide cap: a request can cross the per-run threshold, failed retries may not report billable usage, and separate runs have independent counters. Its default is $1 per run, which does not impose the proposed $1.782 cumulative limit. Use a separately approved cumulative limit and stop between pilot batches; do not describe the estimate as a cap. The frozen healthcare dataset is synthetic but includes an email-shaped field; exclude or remove it before sending any data to an external model.

## Limitations

- Synthetic planted effects are easier than real datasets and do not represent external validity.
- Numeric value coverage can credit a number used for the wrong claim; human claim adjudication is needed for accuracy.
- The 12-case verifier benchmark is small and tailored to current explicit rules.
- Semantic checks cover a narrow deterministic grammar; causal claims and free-form paraphrases often remain uncertain.
- Three repeats do not justify strong significance claims.
- Manual time is self-reported and currently unmeasured.
- Model aliases/prices can change; save the exact returned model ID, date and provider invoice when available.
