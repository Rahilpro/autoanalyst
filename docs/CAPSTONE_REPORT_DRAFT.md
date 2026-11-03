# AutoAnalyst: Generative AI for Automated Data Analysis and Reporting

**EAS 559 capstone draft — 3 November 2026**
**Evidence status:** Offline integration is measured; real Gemini sales accuracy is not measured.

## 1. Abstract

AutoAnalyst uses a language model (LLM) to plan exploratory analyses and generate Python code, executes that code in a restricted subprocess, registers computed outputs as facts, and produces reports with numeric and semantic checks. This capstone asks whether that workflow makes model-assisted analysis traceable and reviewable. Evaluation uses a frozen synthetic sales dataset, deterministic Pandas reference values, and an offline mock provider. The latest mock run completed all four analysis steps and generated HTML and Markdown reports. Its independent factual accuracy was not measured. Three bounded Gemini sales attempts failed or remained incomplete; no complete real-model report exists. The exact cause of the November 3 S4 TypeError cannot be established because its generated code was not retained. The evidence supports offline integration only, not Gemini accuracy or general reliability.

## 2. Introduction and objectives

Plausible prose does not establish that an analysis is correct. A reviewable workflow should expose inputs, computations, evidence, uncertainty, and human decisions. The objectives are to run bounded LLM-proposed analyses, trace computed values to facts, separate numeric grounding from semantic verification, route unresolved claims for review, and evaluate report claims against a deterministic reference. Because no complete real Gemini report exists, real-model accuracy remains an open question.

## 3. Related research

ReAct interleaves language-model reasoning and task actions in external environments [1]. AutoAnalyst has a related plan-and-execute structure, but ReAct’s tasks and benchmarks do not measure this project. Self-Refine studies iterative feedback and model revision [2]; AutoAnalyst uses bounded repair calls but also requires deterministic checks and successful re-execution. Large Language Models as Tool Makers studies reusable generated tools [3], unlike AutoAnalyst’s per-run code tied to a dataset. These works provide context rather than comparative performance evidence. A broader literature review of analysis agents, hallucination measurement, and sandboxing remains necessary.

## 4. System architecture

The pipeline validates, cleans, and profiles input; filters columns flagged as sensitive from the model view; requests a structured analysis plan; and runs generated code in a sandbox subprocess. Successful outputs become step-linked facts. The narrator drafts a report, followed by numeric and semantic checks, repair, human-review routing, persistence, audit events, and HTML/Markdown rendering.

The system distinguishes numeric grounding against its own ledger, semantic classification, and accuracy against an independent deterministic reference. Grounding does not establish that a value is attributed to the right metric or entity. Human approval is oversight, not proof of factual correctness.

## 5. Data processing and sandbox security

The frozen seed-0 sales CSV contains 3,000 rows and eight columns: order ID, date, region, category, revenue, units, unit price, and discount percentage. Its SHA-256 is `9eaac2098376e0aebfa09f1ffd16c9b8649d97f66dd4c0b4ba4923816262052d`. Blank CSV fields are missing; 244 `discount_pct` cells are missing. The data are synthetic and do not represent a real business.

The sandbox combines AST screening, restricted imports and builtins, resource limits, and runtime audit hooks. Analysis code receives the cleaned artifact, with columns flagged as PII removed. This is defense in depth, not a hardened hostile-code boundary.

Failed-code capture is opt-in and restricted to the exact hash-verified frozen sales file. It screens operations, sensitive-looking content, and literals matching source values; approved code is stored in a Git-ignored directory with restrictive permissions. Prompts, rows, environment values, outputs, and raw exceptions are excluded. Replay uses the same cleaning path and sandbox. The scanner is heuristic and may miss sensitive content; Git ignore is not protection against a manual force-add.

## 6. LLM orchestration and repair

The LLM proposes steps and code, drafts narratives, and may repair selected failures. Repaired code must pass the same validation and execution path. Bounded Gemini mode allows four total provider attempts, reserves each against a persistent project/reset-day ledger, enforces at least 15 seconds between request starts, disables SDK retries and continuation, and prohibits paid fallback. One optional HTTP 503/504 retry consumes the same cap.

These local safeguards cannot guarantee provider availability, provider-side billing, or complete usage telemetry. Failed-call usage may remain unknown; reserved token bounds are not measured consumption. The November 3 repair requests returned HTTP 503 and the run ended without a report.

## 7. Numeric and semantic verification

Numeric grounding compares narrative numbers with registered facts. The separate sales evaluator maps a limited set of direct claims to frozen reference metrics using tolerance `max($0.01, 0.1% of reference)`. Unmapped claims remain uncheckable. Deterministic semantic checks classify claims as supported, contradicted, or uncertain; uncertainty is not counted as a confirmed hallucination. Causal, paraphrased, and ambiguous statements may require human review. No single score proves factual correctness.

## 8. Experimental methodology

Offline integration uses the frozen sales input, seed 0, and mock provider. A saved Pandas reference is calculated from the CSV, independently of pipeline facts, and tied to recorded hashes. Mock results are excluded from model-quality claims. A future real condition is one sequential Gemini 3.6 Flash sales run with repair enabled and fresh operator attestation. It has not been authorized or executed here. No manual findings or active-time measurement are available, so a human-baseline comparison is not yet possible.

## 9. Offline integration results

The latest mock evaluation is stored at `/tmp/autoanalyst-final-offline-signoff-r2/week6-final-signoff-mock-20261103-r2/`. The experiment, run manifest, and database all show `completed`; S1–S4 succeeded, 70 facts were registered, and HTML and Markdown reports were generated. Mock usage was 2,308 input and 1,062 output tokens; elapsed time was 3.264 seconds.

Internal numeric grounding was 1.0; semantic checks reported 27 supported, 0 contradicted, and 0 uncertain. The independent evaluator extracted 10 claims: 9 were uncheckable and 1 required manual review. It scored no numeric claims for this mock execution and returned `not_measured_mock`. Thus 100% internal grounding is not 100% factual accuracy. Mock token/cost results are not Gemini usage or billing evidence.

## 10. Real Gemini reliability observations

The table separates measured usage from reservation bounds. S1–S3 completion on October 30 and November 3 is operator-reported; aggregate saved rows did not preserve these step counts. “Unknown” means unavailable, not zero.

| Experiment | Provider/model and run status | Steps and failure | HTTP | Reserved attempts | Measured tokens (in/out) | Unknown usage | Latency | Reports / accuracy |
|---|---|---|---:|---:|---:|---|---:|---|
| Oct. 30 | Gemini / gemini-3.6-flash. DB failed; experiment manifest and CSV row remain stale `running`. Reconciliation interprets run as failed/incomplete. | Operator reported planning and S1–S3 succeeded; S4 failed in execution. Exact error unavailable. | 503 repair | 2 in shared ledger: plan + repair; local snapshot shows 0 | 1,331 / 3,895 planning | Repair usage unknown | 25.598 s in DB | No final manifest or HTML/MD; accuracy unavailable |
| Nov. 2 | Gemini / gemini-3.6-flash. Run failed; experiment stopped on failure. | Planning failed; no steps completed. | 503 | 1 | Unknown; stored zeros are legacy values, not measurements | Planning usage unknown | 4.318 s | No final report; accuracy unavailable |
| Nov. 3 | Gemini / gemini-3.6-flash. Run failed; experiment stopped on failure. | Operator reported S1–S3 succeeded; S4 TypeError. Original code/message absent. | 503 on both repairs | 3: plan + 2 repairs | 1,331 / 5,199 planning | Both repair calls unknown | 52.863 s | No final report; accuracy unavailable |
| Latest mock | Mock / mock-analyst-1. Completed in row, manifest, and DB. | S1–S4 succeeded (4/4). | N/A | 0 provider reservations | 2,308 / 1,062 mock tokens | None reported for mock | 3.264 s | HTML/MD generated; real accuracy not measured |

The November 3 ledger reserved 21,024 input/18,000 output tokens for planning and 21,024 input/12,000 output per repair; these are not actual usage. October 30 reserved 42,048 input tokens across two attempts. November 2 reserved 21,024 input/18,000 output. These reservations must not be substituted for measured tokens or billable cost.

The three real attempts show interruption by provider failures, not a representative reliability rate. They do not establish that HTTP 503 caused the S4 TypeError. The stale October 30 status and legacy November 2 zeros are retained as data-quality limitations, not silently rewritten.

## 11. Independent accuracy evaluation

The saved reference reports total revenue **$462,513.49**, **3,000** orders, average order value **$154.17**, **12,136** units, and **244** missing discount values. It also records category, region, and monthly metrics, calculation definitions, units, grouping keys, missingness, and tolerance. The dataset hash ties these values to one input version.

A six-claim evaluator fixture tested a correct numeric total, incorrect total, correct category comparison, incorrect percentage change, unsupported number, and causal claim. It classified 2 correct, 2 incorrect, 1 uncheckable, and 1 requiring manual review. Claim coverage was 4/6 (66.7%). Numeric accuracy was 1/3 (33.3%) among uniquely checkable numeric claims; the category comparison counts toward claim coverage, not that numeric denominator. These are evaluator tests, **not Gemini accuracy**.

Regression tests confirm internal fact-ledger contents do not change claim classifications. The deterministic reference is independent of the pipeline ledger but maintained in the same project and not externally audited. The claim parser is incomplete; ambiguous real-report claims require human adjudication.

## 12. Limitations

Data are synthetic, so external validity is unknown. No completed Gemini report exists; real accuracy, semantics, cost, and end-to-end success remain unmeasured. Three attempts cannot estimate reliability. Missing S4 code prevents replay. The evaluator and semantic checker cover limited language. The sandbox and capture filter are not production-grade security. Failed usage may be unknown, and local budgets cannot enforce provider billing. Manual timing, repeats, and statistical comparisons are absent.

## 13. Conclusion

AutoAnalyst completes the frozen synthetic sales workflow with a mock provider, registers facts, produces reports, and keeps ledger grounding separate from accuracy. Controlled fixtures validate evaluator classifications. Three bounded Gemini attempts produced no completed report, and S4 remains unexplained. Offline integration is tested; real Gemini accuracy and reliability remain open empirical questions. Any future single run requires fresh project/quota confirmation and must be reported as one observation, not a benchmark conclusion.

## 14. References

1. Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., & Cao, Y. (2022; ICLR camera-ready version, 2023). *ReAct: Synergizing Reasoning and Acting in Language Models*. arXiv:2210.03629. https://arxiv.org/abs/2210.03629
2. Madaan, A., Tandon, N., Gupta, P., Hallinan, S., Gao, L., Wiegreffe, S., Alon, U., Dziri, N., Prabhumoye, S., Yang, Y., Gupta, S., Majumder, B. P., Hermann, K., Welleck, S., Yazdanbakhsh, A., & Clark, P. (2023). *Self-Refine: Iterative Refinement with Self-Feedback*. arXiv:2303.17651. https://arxiv.org/abs/2303.17651
3. Cai, T., Wang, X., Ma, T., Chen, X., & Zhou, D. (2023). *Large Language Models as Tool Makers*. arXiv:2305.17126. https://arxiv.org/abs/2305.17126

### Project evidence

- `docs/EVALUATION.md`; `docs/ESSAY_MAPPING.md` — protocol and metric definitions.
- `eval/frozen/seed0-v1/manifest.json`; `eval/ground_truth/sales-seed0-v1.json` — input identity and reference.
- `eval/results/week6-3b-gemini36-sales-bounded-20261030/`, `...20261102/`, `...20261103/` — preserved run evidence. The October 30 reconciliation identifies operator-supplied details and does not overwrite originals.
- `/tmp/autoanalyst-final-offline-signoff-r2/week6-final-signoff-mock-20261103-r2/` — mock artifacts only.
- `eval/sales_accuracy.py`, `src/autoanalyst/verifier.py`, `src/autoanalyst/analysis.py`, `src/autoanalyst/sandbox.py`, `src/autoanalyst/sandbox_runner.py` — evaluation and implementation.
