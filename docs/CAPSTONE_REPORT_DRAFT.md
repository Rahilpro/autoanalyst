# AutoAnalyst: Generative AI for Automated Data Analysis and Reporting

**EAS 559 capstone report**

**Evidence cutoff: November 4, 2026**

## Abstract

This project evaluates an LLM-assisted workflow for exploratory data analysis and reporting. AutoAnalyst asks a model to plan analyses and generate Python, executes the code in a restricted subprocess, registers results as facts, and checks generated narratives before rendering reports. The evaluation combines a frozen synthetic sales dataset, deterministic Pandas references, mock integration runs, bounded Gemini trials, and human review. The November 4 Gemini run completed all six planned analysis steps in 71.084 seconds, but remained pending human review. An audit corrected sentence-level evaluator mapping errors and split the report into 41 atomic claims. Of 26 independently checkable numeric claims, 26 matched their references; eight atoms remained uncheckable and four required human judgment. The 100% figure applies only to that checked numeric subset. Seven pricing-rule values were reproducible under model-generated code but could not be validated as independent facts because the rule conflicted with the synthetic dataset’s documented generator. The results demonstrate an operational, reviewable workflow—not general factual accuracy or production readiness.

## 1. Introduction and research objective

LLMs can propose analyses and communicate results, but fluent explanations do not establish that a claim uses the right metric, entity, unit, or population. This project asks: can an automated analysis workflow make model-generated analysis more traceable and easier to review by tying code outputs to facts, checking numeric and semantic claims separately, and comparing claims with independent references?

The study focuses on implementation and a limited case evaluation. It does not estimate population-level model performance. Mock-provider results test the integration path; only the November 4 run produced a complete real-Gemini report, and that report is still pending review.

## 2. Related work

ReAct combines model reasoning with actions in external environments, including information retrieval and interactive tasks (Yao et al., 2023). AutoAnalyst has a related plan–execute structure, but generates dataset-specific code rather than using the paper’s benchmarks. Self-Refine uses iterative feedback and model revision (Madaan et al., 2023); AutoAnalyst’s repair loop is similarly iterative, while requiring repaired code to pass deterministic validation and sandbox execution. Large Language Models as Tool Makers separates tool construction and subsequent tool use (Cai et al., 2023). AutoAnalyst instead creates per-run analytical code and does not claim reusable tool learning. These papers motivate design choices; their reported benchmark results are not evidence for AutoAnalyst.

## 3. System architecture and data processing

The pipeline validates and cleans the input, profiles columns, filters sensitive-looking fields from model-facing context, requests an analysis plan, executes generated Python, registers successful outputs as step-linked facts, and generates a narrative and report. Numeric verification checks narrative values against the internal fact ledger. Deterministic semantic checks classify claims as supported, contradicted, or uncertain. Findings that cannot be certified are routed to human review. Reports and review decisions are persisted with run metadata and audit events.

The frozen seed-0 sales CSV contains 3,000 rows and eight fields: order ID, date, region, product category, revenue, units, unit price, and discount percentage. Its SHA-256 is `9eaac2098376e0aebfa09f1ffd16c9b8649d97f66dd4c0b4ba4923816262052d`. Blank fields are missing; 244 discount values are missing. These data are synthetic, not a sample of real business records. The stored reference gives $462,513.49 total revenue, 3,000 distinct orders, and $154.17 average order value.

Generated code passes static checks and runs in a constrained subprocess with restricted imports/builtins, resource limits, and runtime audit hooks. This is defense in depth, not a hardened boundary for hostile code. Failed-code capture is opt-in, hash-restricted to the frozen sales input, screened, and stored privately; it does not retain prompts, rows, secrets, or raw exceptions. Its sensitive-code detection is heuristic.

## 4. LLM orchestration, repair, and verification

The model supplies an analysis plan, code, and narrative. Repairs are bounded and must re-enter the same validation and execution path. For bounded Gemini pilots, each request reserves against a persistent project/day ledger before sending; the system caps total attempts, enforces request pacing, disables hidden SDK retries and continuation, and prohibits paid fallback. A provider error can leave usage unknown; reservations and token bounds are not measured consumption or provider billing.

Numeric grounding and independent accuracy answer different questions. Grounding measures agreement with AutoAnalyst’s own fact ledger, which can contain an incorrectly labeled or interpreted fact. Independent accuracy compares a report atom to a frozen-data reference by metric, entity, unit, and period. The semantic checker is rule-based and limited: “uncertain” means it could not certify meaning, not that a statement is a confirmed hallucination. Neither a 100% numeric subset score nor human approval proves complete factual correctness.

## 5. Experimental methodology

The input, schema, objective, and SHA-256 are frozen. References are calculated with deterministic Pandas/NumPy operations, independently of the pipeline fact ledger, and stored with methods and tolerances. The project and libraries are shared, so this is not an externally audited oracle. The saved sales reference is authoritative for its included metrics; new derived metrics are recomputed from the unchanged frozen CSV and their formulas are disclosed.

The evaluator extracts narrative statements, maps supported metric labels to references, and splits compound statements into atomic claims where deterministic patterns identify each metric/entity. Integer counts require exact agreement; continuous values use the saved tolerance policy, `max($0.01, 0.1% of reference)`. Unmapped or formula-dependent statements remain uncheckable, and causal interpretations require review. Coverage includes uncheckable and manual-review atoms in its denominator. Numeric accuracy uses only checkable numeric atoms. Original sentence-level and audited atom-level coverage therefore have different denominators.

Mock runs validate integration only. Four historical Gemini attempts are single observations; none establish provider reliability, statistical performance, or cross-model comparisons. No timed manual baseline or repeat-run benchmark is available.

## 6. Offline integration results

The latest frozen-sales mock run completed its four planned analysis steps, registered 70 facts, and produced HTML and Markdown reports. It recorded 2,308 input and 1,062 output mock tokens and 3.264 seconds elapsed. Its independent evaluator did not measure numeric accuracy: nine statements were uncheckable and one required review. The mock is an integration fixture, not a model-quality result.

The project’s automated suite passed **329 tests** on November 4; Ruff and `git diff --check` also passed. These checks support tested behaviors and do not establish production readiness.

## 7. Real Gemini observations

All real attempts used `gemini-3.6-flash` with bounded Free Tier controls. The October and November 2–3 rows below preserve the prior run evidence; where saved artifacts were incomplete, the limitation is stated. November 4 produced a full report but remains pending review.

| Date | Result and steps | Provider failures / attempts | Usage and artifacts |
|---|---|---|---|
| Oct. 30 | Incomplete; operator-reported plan and S1–S3 succeeded; S4 failed. Exact original S4 code was not saved. | Repair returned HTTP 503. Two reservations: planning and repair. | Planning tokens were recorded; repair usage unknown. No confirmed final report. |
| Nov. 2 | Planning failed; no analysis steps. | Planning HTTP 503; one reserved attempt. | Usage unknown. No report. |
| Nov. 3 | Incomplete; operator-reported S1–S3 succeeded; S4 raised TypeError. Original generated code unavailable. | Repair returned HTTP 503 twice; three reservations including planning. | Planning tokens were recorded; repair usage unknown. No report. |
| Nov. 4 | All **6/6 steps** succeeded; total duration **71.084 seconds**. Run status is `pending_review`. | Initial planning returned HTTP 503; one bounded planning retry succeeded after the required delay, followed by successful narration. Three provider request attempts total. | Successful calls measured 4,966 input / 9,785 output tokens; failed request usage is unknown. Report generated; total billable cost is unconfirmed. |

The first three attempts show provider failures and incomplete runs, not a measured failure rate. The November 3 TypeError cannot be replayed because its code was not persisted. November 4 demonstrates that a complete pipeline report can be generated after a bounded planning retry; one successful run does not establish repeatability. The run’s status is not changed to approved.

## 8. Independent audit of November 4 claims

The original saved evaluation classified 4 of 18 sentences as incorrect, 14 as uncheckable, and reported 0% accuracy. The audit found mapping defects: compound sentences were treated as indivisible; percentage claims could be compared with counts; and some entity/metric references were not resolved uniquely. The lowest-month value and both 8.13% missingness statements match the independent data, so their original incorrect/uncheckable labels were evaluator errors.

The revised atomic audit evaluated **41 atoms**: **29 evaluable**, **8 uncheckable**, and **4 requiring manual review**. Coverage is **29/41 = 70.73%**. Of **26 independently checkable numeric atoms, 26 matched** (**100% of this numeric subset**); no checked numeric atom was incorrect. The other seven numeric atoms are the S5 pricing values and repeats; the eighth uncheckable atom is a vague headline. The four review atoms concern “revenue drivers,” potential data-entry issues, presumed responsibility for the 2,936 result, and causal factors “enabling” West’s high-value orders.

The S5 code computed expected revenue as units × unit price × (1 − discount percentage), treating missing discounts as zero. Its 2,936 count and related values reproduce under that formula. However, the frozen generator defines revenue with regional and month multipliers and intentionally multiplies 25 rows by 12. Recomputing that documented generator rule yields 2,975 rows within five cents and 25 with differences over $1. The 2,936 is therefore a reproducible output of S5’s chosen formula, not independent evidence of 2,936 pricing errors. The audit leaves those atoms uncheckable and recommends correcting or withdrawing the interpretation.

The run’s separate verifier reported **23 grounded, 10 weak, and 0 unsupported** numeric checks; semantics were **1 supported, 0 contradicted, and 18 uncertain**. These are internal verifier classifications, not the independent audit. Uncertainty is not counted as confirmed hallucination. The report remains pending human review. Full atom mappings and source hashes are in `eval/results/week6-3b-gemini36-sales-bounded-20261104/sales_accuracy_audited.json`; the detailed reviewer rationale is in `docs/HUMAN_REVIEW_20261104.md`.

## 9. Limitations and conclusion

The dataset is synthetic and intentionally contains planted structure; results may not generalize to real data. Only one complete real-model report exists. Seven pricing atoms cannot support an independent accuracy claim under the current metric definition, and most semantic claims remain uncertain. The rule-based evaluator covers specific labels and phrasings rather than general language. The audit’s 100% result is conditioned on the 26 checkable numeric atoms and must be reported with its 70.73% claim coverage and abstentions. Token usage for failed calls and final provider billing are not fully known. No manual comparison, multiple real-model repeats, or statistical uncertainty estimate is available.

AutoAnalyst demonstrates a tested workflow for planning, sandbox execution, evidence-linked reporting, verification, and human review. The evidence supports a narrow statement: the checkable numeric claims in this one audited Gemini report matched their frozen references, while the pricing interpretation and many semantic claims remain unresolved. The work is suitable for a transparent capstone case study, not a general accuracy or production-readiness claim.

## References

Cai, T., Wang, X., Ma, T., Chen, X., & Zhou, D. (2023). *Large Language Models as Tool Makers*. arXiv:2305.17126. [https://arxiv.org/abs/2305.17126](https://arxiv.org/abs/2305.17126)

Madaan, A., Tandon, N., Gupta, P., Hallinan, S., Gao, L., Wiegreffe, S., Alon, U., Dziri, N., Prabhumoye, S., Yang, Y., Gupta, S., Majumder, B. P., Hermann, K., Welleck, S., Yazdanbakhsh, A., & Clark, P. (2023). *Self-Refine: Iterative Refinement with Self-Feedback*. arXiv:2303.17651. [https://arxiv.org/abs/2303.17651](https://arxiv.org/abs/2303.17651)

Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., & Cao, Y. (2023). *ReAct: Synergizing Reasoning and Acting in Language Models*. International Conference on Learning Representations (ICLR). arXiv:2210.03629. [https://arxiv.org/abs/2210.03629](https://arxiv.org/abs/2210.03629)

## Reproducibility artifacts

- Frozen input and schema: `eval/frozen/seed0-v1/manifest.json` and `sales.csv`.
- Saved deterministic reference: `eval/ground_truth/sales-seed0-v1.json`.
- November 4 run: `eval/results/week6-3b-gemini36-sales-bounded-20261104/runs/eval-9f1d02b3b7e0e29e030bc773/`.
- Original evaluation is preserved as `sales_accuracy.json`; audited output is separate as `sales_accuracy_audited.json`.
- Human-review analysis: `docs/HUMAN_REVIEW_20261104.md`.
- Evaluation definitions and limits: `docs/EVALUATION.md`.
