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

## Week 6.3A pilot preflight

The one-run-per-model sales pilot estimates $0.136 for GPT-5.6 Terra ($2/$12 per million input/output tokens) plus $0.045 for Gemini 3.8 Flash ($0.75/$3.75), using 20,000 input and 8,000 output tokens per model run. Total forecast is $0.181, or $0.2715 with 50% contingency. These are assumptions, not measured usage or billed costs. Prices were checked on 2026-10-28 against the [OpenAI model/pricing pages](https://developers.openai.com/api/docs/models/gpt-5.6-terra) and [Google pricing page](https://ai.google.dev/gemini-api/docs/pricing); Gemini introductory pricing ends 2026-12-31. The preceding 36-run forecast refers to the earlier gpt-5-mini candidate, which official OpenAI documentation currently marks deprecated; it is not the proposed pilot budget.

The harness requires explicit `--budget-usd` for real-model runs. It reserves an upper token-based cost estimate before each request, including retries and repair calls, serializes reservations with an OS file lock, enforces a cumulative attempt count, and persists `budget.json`. Failed and interrupted attempts keep their full reservation if usage is unknown. The estimate is not provider billing or a provider-side hard ceiling; the existing $1 per-run guard remains separate.

The prepared pilot uses a $10 cumulative estimate budget, at most 40 provider request attempts across both models, one repeat per model, repair enabled, and concurrency 1. Its candidates, dataset hash, settings, stop rules, and approval flags are in `eval/pilots/week6-3a-sales.json`. The offline validator does not execute it. GPT-5.6 Terra is listed for Chat Completions and Gemini 3.8 Flash as stable, but account access was not tested. Locally observed SDK versions are openai 3.36.0 and google-genai 2.32.0; the declared dependency minimums remain broad. Both adapters now disable hidden SDK retries so individual calls are visible to this budget accounting.

For continuation after interruption, use a new experiment ID and `--continue-budget-from <prior-experiment>/budget.json`; this copies the previous ledger, including retained reservations, without changing the old experiment. Existing IDs are never reused. Healthcare is synthetic but contains an email-shaped column; email and ID-like columns are omitted from model profiling prompts and the dataframe used by generated analysis code. Keep that field excluded if the dataset is later sent to any external system.

### Gemini Free Tier pilot

Gemini 3.8 Flash is listed at $0 input/output for eligible Free Tier use; its paid-tier equivalent is $0.75/$3.75 per million input/output tokens as checked on 2026-10-28. Project tier and model quota are account-specific and cannot be discovered offline. Before a free-tier run, an operator must check AI Studio and provide a recent JSON attestation confirming the selected project is Free Tier, project billing is disabled, this model is available, and the remaining request/token quota is sufficient. Missing, stale, paid-tier, unpriced, or under-quota evidence blocks execution before creating the run or provider client. The CLI does not verify the attestation against Google or inspect credentials; the API key must belong to the project that was checked.

Free mode only accepts frozen sales, Gemini 3.8 Flash, one repeat, repair enabled, a fresh experiment ID, and an explicit paid-tier-equivalent budget. `budget.json` reserves at paid rates and counts every retry and repair call; it also caps cumulative prompt input bounds by the attested remaining daily token quota. Result `cost_usd` is the conditional billable estimate (zero in attested free mode); `paid_tier_equivalent_cost_usd` is the separate paid-rate comparison estimate. `billable_cost_usd` is zero only conditional on the attested no-billing project; `provider_invoice_cost_usd` remains empty pending invoice reconciliation. Unknown prices never become zero. There is no automatic paid-tier fallback. A local attestation cannot prevent changes to project status or quota after it was checked.

The JSON attestation requires `schema_version`, `provider`, `model_id`, `usage_tier`, `project_billing_enabled`, `model_available_in_free_tier`, `model_quota_confirmed`, `operator_confirmed`, `evidence_source`, `checked_at_utc`, `pricing_verified_at`, `free_rate_usd_per_million_tokens`, `paid_equivalent_rate_usd_per_million_tokens`, and a `quota` object with `remaining_requests_today`, `remaining_input_tokens_today`, `requests_per_minute`, and `input_tokens_per_minute`. Populate it from the currently selected project's AI Studio billing and rate-limit views. Pricing and check timestamps must be from the current date; the check expires after 24 hours. Do not put API keys or other secrets in the file.

Google documents that rate limits vary by project and are displayed in AI Studio; the values are not guaranteed. The Free Tier can use submitted content to improve Google products, so this pilot is restricted to the frozen synthetic sales dataset. Recheck the official [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing), [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits), and [billing](https://ai.google.dev/gemini-api/docs/billing) pages immediately before execution.

## Limitations

- Synthetic planted effects are easier than real datasets and do not represent external validity.
- Numeric value coverage can credit a number used for the wrong claim; human claim adjudication is needed for accuracy.
- The 12-case verifier benchmark is small and tailored to current explicit rules.
- Semantic checks cover a narrow deterministic grammar; causal claims and free-form paraphrases often remain uncertain.
- Three repeats do not justify strong significance claims.
- Manual time is self-reported and currently unmeasured.
- Model aliases/prices can change; save the exact returned model ID, date and provider invoice when available.

## Independent frozen-sales claim evaluation

`eval/ground_truth/sales-seed0-v1.json` is generated by `eval/sales_accuracy.py` directly from the unchanged frozen sales CSV. It records the CSV SHA-256, schema, missingness, definitions, filters/grouping keys, units, deterministic Pandas calculations, monthly trends and percentage changes. Regenerate to a new path (the default refuses to overwrite an existing file):

```bash
.venv/bin/python -m eval.sales_accuracy --write-ground-truth
```

To compare a saved `run.json` report, explicitly identify its provenance so a mock run cannot be counted as real-model accuracy:

```bash
.venv/bin/python -m eval.sales_accuracy --evaluate-report <run.json> --execution-class real_model --out <new-metrics.json>
```

Only uniquely mapped single-number claims and explicit category/region ordering comparisons are scored automatically. Numeric tolerance is max($0.01, 0.1% of the reference); a reported money amount is normally rounded to cents. Multi-number or unmapped claims are uncheckable, while causal language is marked for manual review. Those claims remain in total-claim and coverage denominators. `numeric_accuracy_checked` is correct numeric claims divided by checked numeric claims; `claim_coverage` is evaluated claims divided by all extracted narrative statements. Internal numeric grounding, semantic classifications, and execution-step success are reported in separate fields. This rule-based evaluator has not been validated as a general natural-language parser; manually adjudicate ambiguous paraphrases and report its abstentions.

No successful real Gemini sales report is currently available, so real-model accuracy remains **not yet measured**. Mock outputs must be passed as `--execution-class mock_integration` and are explicitly marked not measured.

## Optional bounded Gemini transient retry

Bounded Free Tier execution defaults to no transient retries. `--retry-gemini-transient-once` opts in to at most one additional attempt for HTTP 503 or 504 only. Each attempt reserves independently against the same project/reset-day ledger before it can start; a failed or interrupted reservation is retained. The persistent four-attempt ceiling applies across planning, analysis, narration, repairs and retries. Retry backoff is at least 15 seconds, and the shared ledger enforces at least 15 seconds between all request starts. SDK retries and Gemini automatic continuation remain disabled. HTTP 429, other HTTP errors, local guard failures, validation failures and sandbox failures are not retried. This local control does not establish provider-side billing or quota guarantees.

## Opt-in failed-code diagnostics

The evaluation CLI accepts `--capture-failed-analysis-code` only when the selected input is the frozen sales dataset. Capture is off by default. The helper verifies the frozen file hash, screens code with the existing static policy, and refuses sensitive-looking content or string/numeric literals found in frozen rows. Accepted artifacts are written under `eval/results/.failed-code-captures/` with directory/file modes `0700`/`0600`; `eval/results/` is Git-ignored. The JSON contains code and allowlisted failure metadata only, not provider prompts, dataset rows, environment values, results, or raw exception text. Unsafe or uncertain captures are refused. This is heuristic privacy screening, not proof of non-disclosure.

Replay an accepted artifact offline through the same cleaned frozen-sales input and existing sandbox:

```bash
.venv/bin/python -m eval.replay_sandbox eval/results/.failed-code-captures/<code-sha256>.json
```

Replay output contains sanitized status/category metadata only. It does not contact a provider or return computed result values. Historical failures whose generated code was not captured cannot be reconstructed by this mechanism.
