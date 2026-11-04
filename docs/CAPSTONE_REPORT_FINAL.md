---
title: "AutoAnalyst: Generative AI for Automated Data Analysis and Reporting"
author: "EAS 559 Capstone"
date: "November 4, 2026"
documentclass: article
fontsize: 12pt
geometry: margin=1in
header-includes:
  - \usepackage{booktabs}
  - \usepackage{longtable}
  - \linespread{1.667}
---

## Abstract and Introduction

This capstone asks whether an LLM-assisted analysis workflow can make findings traceable and reviewable. AutoAnalyst prompts a model to plan analysis and write Python, executes code in a restricted subprocess, registers outputs as facts, and verifies the narrative. The evaluation uses frozen synthetic sales data, deterministic Pandas references, mock integration, and bounded Gemini trials. On November 4, all six steps completed in 71.084 seconds. An audit found 26 of 26 checkable numeric atoms correct, with 70.73% coverage across 41 atoms. This 100% applies only to checked numeric claims; eight atoms remain uncheckable and four require human judgment. The 2,936 pricing-discrepancy result reproduces a model-selected formula that conflicts with the dataset generator. The run remains pending review. Evidence supports one limited case, not general accuracy or production readiness.

Fluent prose does not ensure a claim uses the correct metric, entity, unit, or population. This descriptive study assesses whether code execution, fact traceability, separate numeric and semantic checks, and independent references help identify such issues; it does not estimate performance across models or populations.

## Related Work

ReAct combines model reasoning with actions in external environments (Yao et al., 2023). AutoAnalyst similarly plans and executes, but generates dataset-specific code and was not tested on ReAct benchmarks. Self-Refine studies iterative feedback (Madaan et al., 2023); AutoAnalyst’s bounded repairs must also pass deterministic validation and sandbox execution. Large Language Models as Tool Makers separates tool creation and use (Cai et al., 2023), unlike AutoAnalyst’s per-run code. These works motivate design choices; their results do not measure AutoAnalyst.

## System Architecture and Methodology

AutoAnalyst validates, cleans, and profiles input, filters sensitive-looking fields, requests a plan, and executes generated Python in a constrained subprocess. Outputs become step-linked facts. A narrator drafts the report; numeric and semantic checks assess it; unresolved claims route to human review. Run metadata and audit events are persisted with HTML and Markdown reports.

The frozen seed-0 sales CSV has 3,000 rows and eight fields: order ID, date, region, category, revenue, units, unit price, and discount percentage. Its SHA-256 is `9eaac2098376e0aebfa09f1ffd16c9b8649d97f66dd4c0b4ba4923816262052d`; 244 discount values are blank. The saved reference reports $462,513.49 revenue, 3,000 distinct orders, and $154.17 average order value. These data are synthetic.

Generated code is screened and run with restricted imports/builtins, resource limits, and runtime audit hooks. This is defense in depth, not a hardened hostile-code boundary. Optional failed-code capture is hash-restricted to the synthetic sales file and privately stores screened artifacts; detection is heuristic.

The model proposes analysis and narrative; bounded repairs re-enter the same validation and sandbox. Gemini requests are reserved in a persistent project/day ledger, paced, and limited to four attempts. SDK retries, continuation, and paid fallback are disabled. Failed-call usage may be unknown; reservations are not measured consumption or billing.

Numeric grounding is agreement with the internal fact ledger, not independent accuracy. Independent evaluation compares claim atoms with frozen references by metric, entity, unit, and period. The rule-based semantic checker returns supported, contradicted, or uncertain; uncertainty is not a confirmed hallucination. Compound claims are split where recognized. Counts must match exactly; continuous values use `max($0.01, 0.1% of reference)`. Unmapped claims remain uncheckable; causal claims require review.

## Experimental Results

The mock completed four steps, registered 70 facts, and generated reports in 3.264 seconds. It is integration evidence only; independent accuracy was not measured.

Four Gemini 3.6 Flash runs are summarized below. Unsaved step details are operator-reported; unknown usage is not zero.

| Date | Outcome | Attempts and failure | Usage/report |
|---|---|---|---|
| Oct. 30 | Incomplete; planning/S1–S3 reportedly succeeded; S4 failed. | Repair HTTP 503; two reservations. | Planning use measured; repair unknown; no final report. |
| Nov. 2 | Planning failed; no steps. | Planning HTTP 503; one reservation. | Usage unknown; no report. |
| Nov. 3 | Incomplete; S1–S3 reportedly succeeded; S4 TypeError. | Two repair 503s; three reservations total. | Planning use measured; repair unknown; no report. |
| Nov. 4 | S1–S6 succeeded; 71.084 sec.; `pending_review`. | Planning HTTP 503; one paced retry succeeded, then narration; three requests. | Successful calls: 4,966 input / 9,785 output tokens; failed-call use and total bill unknown. Report generated. |

These incomplete attempts are not a reliability estimate. November 3’s TypeError cannot be reproduced without its code. One November 4 recovery does not establish repeatability; that run remains pending review.

## Independent Verification

The sentence-level evaluator marked 0/4 checked claims correct and 14/18 uncheckable. Audit found unsplit compound claims, wrong mappings, and percent/count mismatches. Frozen data verified monthly extrema, West revenue/AOV, category and discount-status metrics, IQR counts, and missingness. Original evidence is preserved; audited results are separate.

Atomic evaluation produced **41 atoms: 29 evaluable, 8 uncheckable, and 4 requiring review**. Coverage is **29/41 = 70.73%**. **26/26 checkable numeric atoms matched** their references; 100% is limited to that subset, not overall report accuracy. Seven pricing-rule atoms and one vague headline remain uncheckable. Three other evaluated atoms check the monthly minimum, maximum, and second-highest month.

S5 defines expected revenue as units × unit price × (1 − discount), setting missing discounts to zero. Its 2,936 count and related values reproduce under that formula. The frozen generator instead applies region and month multipliers and intentionally multiplies 25 rows by 12. Under that rule, 2,975 rows match within $0.05 and 25 differ by more than $1. Thus 2,936 is an S5 calculation, not independent evidence of pricing errors. The pricing atoms remain uncheckable; the data-entry inference should be withdrawn unless a business rule supports it.

Internally, the verifier recorded 23 grounded, 10 weak, and 0 unsupported numeric checks; semantic checks were 1 supported, 0 contradicted, and 18 uncertain. These are not independent accuracy. Four review items concern “revenue drivers,” data-entry implications, presumed responsibility for S5, and causal factors “enabling” West’s high-value orders. The separate memo documents evidence and recommendations. Human approval is oversight, not proof.

The suite passed **329 automated tests**; Ruff and `git diff --check` passed. Tests validate implementation behavior, not model accuracy.

## Limitations and Conclusion

Synthetic data contain planted structure. One complete Gemini report, no manual baseline or repeats, and unknown failed-call usage limit inference. The rule-based evaluator leaves pricing and semantic claims unresolved; the sandbox is not production-grade. In this run, 26 checked numeric atoms matched references, but that subset is not overall accuracy. Pricing interpretation remains unverified, and the run remains pending review.

\newpage

## References

Cai, T., Wang, X., Ma, T., Chen, X., & Zhou, D. (2023). *Large Language Models as Tool Makers*. arXiv:2305.17126. https://arxiv.org/abs/2305.17126

Madaan, A., Tandon, N., Gupta, P., Hallinan, S., Gao, L., Wiegreffe, S., Alon, U., Dziri, N., Prabhumoye, S., Yang, Y., Gupta, S., Majumder, B. P., Hermann, K., Welleck, S., Yazdanbakhsh, A., & Clark, P. (2023). *Self-Refine: Iterative Refinement with Self-Feedback*. arXiv:2303.17651. https://arxiv.org/abs/2303.17651

Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., & Cao, Y. (2023). *ReAct: Synergizing Reasoning and Acting in Language Models*. International Conference on Learning Representations. arXiv:2210.03629. https://arxiv.org/abs/2210.03629

## Reproducibility artifacts

Frozen input: `eval/frozen/seed0-v1/`; reference: `eval/ground_truth/sales-seed0-v1.json`. November 4 run and report: `eval/results/week6-3b-gemini36-sales-bounded-20261104/runs/eval-9f1d02b3b7e0e29e030bc773/`. Original accuracy: `sales_accuracy.json`; separate audit: `sales_accuracy_audited.json`; human-review memo: `docs/HUMAN_REVIEW_20261104.md`.
