# AutoAnalyst: Generative AI for Automated Data Analysis and Reporting

**Evidence-based draft — 3 November 2026**  
**Status:** Offline integration evidence is available; real Gemini sales accuracy is not measured.

## 1. Abstract

AutoAnalyst is a Python system that uses an LLM to plan exploratory analyses, proposes Python code, runs that code in a restricted subprocess, registers computed outputs in a fact ledger, and generates a report with numeric and semantic verification. The project includes human review, run metadata, audit records, and a frozen synthetic evaluation set. The current evidence demonstrates offline pipeline integration on synthetic sales data and records three failed bounded Gemini sales attempts. It does not establish real-model sales accuracy: none produced a complete real-model report. A successful mock run is integration evidence only.

## 2. Introduction and research objectives

This capstone asks whether an LLM-assisted analysis workflow can produce traceable and reviewable reports while keeping computation, evidence, verification, and human decisions distinct. The objectives are to (1) execute model-proposed analyses under restrictions, (2) ground numerical narrative claims in computed facts, (3) classify semantic claims as supported, contradicted, or uncertain, (4) route problematic reports to review, and (5) evaluate report claims against deterministic references.

The principal research question is not whether an LLM can write a plausible report. It is whether the complete workflow can surface unsupported or incorrect claims and preserve enough evidence for a reviewer to inspect them.

## 3. Literature review and related work

ReAct studies the combination of language-model reasoning and task actions, including interaction with external environments. AutoAnalyst has a related plan-and-act shape: a model proposes analysis steps and code, while a separate execution layer runs the code and collects outputs. The systems and benchmarks differ, so ReAct results are not evidence of AutoAnalyst performance.

Self-Refine studies iterative model feedback and refinement. AutoAnalyst uses bounded repair prompts for failed code and unsupported numeric narrative claims, but its deterministic verification and sandbox controls are additional system components. This project does not claim that self-repair alone improves factual accuracy; repair success must be measured by re-execution and re-verification.

Large Language Models as Tool Makers explores generated tools used across tasks. AutoAnalyst instead evaluates per-run analysis code against one dataset and does not establish reuse or generalization of generated tools. The three papers motivate design comparisons, not direct performance comparisons. A broader literature review and additional sources on data-analysis agents, hallucination measurement, and sandboxing remain to be completed.

## 4. AutoAnalyst system architecture

The pipeline ingests and validates a dataset, cleans it, profiles it, constructs a privacy-filtered profile view, asks the selected provider for analysis steps, and executes those steps through `sandbox.py` and `sandbox_runner.py`. Successful results become facts with step provenance. The narrator generates a report from the fact ledger; numeric verification, deterministic semantic checks, repair, review routing, storage, and HTML/Markdown rendering follow. Pipeline/run records and audit actions are stored locally.

The system separates numerical grounding against its own fact ledger from accuracy against the independent frozen reference. Semantic uncertainty is not treated as a confirmed contradiction. Human approval records a review decision; it is not mathematical proof that a report is correct.

## 5. Data processing and sandbox methodology

The frozen sales input is `eval/frozen/seed0-v1/sales.csv`, freeze `seed0-v1`, with 3,000 rows and eight columns: `order_id`, `order_date`, `region`, `product_category`, `revenue`, `units`, `unit_price`, and `discount_pct`. The recorded SHA-256 is `9eaac2098376e0aebfa09f1ffd16c9b8649d97f66dd4c0b4ba4923816262052d`. The frozen policy treats blank CSV cells as missing; the reference records 244 missing `discount_pct` values.

Generated code is screened against an AST policy and executed in a subprocess with restricted imports/builtins, time and memory limits, and runtime audit hooks for file, network, and process access. The runner receives only the cleaned analysis artifact, with columns identified as PII removed. These mechanisms are defense in depth, not a formally verified or production-grade security boundary.

For future debugging, an opt-in diagnostic capture now accepts only the exact frozen sales file with the manifest hash. It rejects static-policy violations, secret/PII patterns, and code literals matching frozen data; approved failed code is written with mode `0600` inside a mode `0700` directory ignored by Git. It stores no provider prompt, environment, dataset rows, execution output, or raw exception. A failed code artifact is replayed only through the existing sandbox after hash and safety checks. This is a conservative filter, not a proof that arbitrary generated code is harmless.

## 6. LLM orchestration and repair mechanisms

The LLM produces a bounded plan and analysis code. A failed step can trigger a repair request; a repaired version must execute before its result is accepted. Bounded Gemini mode limits the total provider attempts, makes each attempt reserve against a persistent project/reset-day ledger, enforces request pacing, disables SDK retry/continuation, and prohibits paid fallback. One optional 503/504 retry remains separately opt-in. Provider unavailability may still stop the run before a report exists.

The persisted failure on 3 November records a sandbox `TypeError` at S4 and two repair requests that failed with HTTP 503. The original S4 code and detailed exception were not retained, so its exact runtime cause cannot be established retrospectively. The new capture path supports a later failure only when explicitly enabled and only when the code passes its retention checks.

## 7. Numeric and semantic verification

Numeric grounding checks narrative numbers against registered facts. The ground-truth evaluator separately maps a limited set of directly expressible narrative claims to frozen deterministic metrics, with a documented tolerance. Unmapped or ambiguous claims remain uncheckable or require manual review; the evaluator is not a general-purpose language understanding system.

Semantic verification uses deterministic checks and records supported, contradicted, or uncertain results. Uncertain claims remain separate from confirmed contradictions. Neither a high numeric grounding score nor human approval implies complete factual accuracy.

## 8. Experimental design

The offline integration condition uses the frozen sales file, seed 0, one repeat, a mock provider, and the existing pipeline. The independent reference is computed directly from the frozen CSV by pandas, not from AutoAnalyst's fact ledger. A real-model comparison is planned for a future bounded Gemini 3.6 Flash sales run. That run requires a fresh valid operator attestation, a new unused experiment ID, a clean committed revision, and an available quota window. It has not been executed as part of this validation.

For a later comparison, use the same frozen input and objective, disable cache, save exact provider/model identifiers and settings, preserve failed attempts, and report repeats descriptively. Manual analysis time must be measured by the analyst; no manual timing is currently available. Do not combine mock results with real-model quality estimates.

## 9. Offline integration results

A final mock evaluation was run on 3 November 2026 and stored outside the repository at `/tmp/autoanalyst-final-offline-signoff-r2/week6-final-signoff-mock-20261103-r2/`. The experiment, evaluation row, and database run completed successfully. All four analysis steps (S1–S4) succeeded, 70 facts were registered, and both HTML and Markdown reports were generated. Internal numeric grounding was 100%; semantic checks were 27 supported, zero contradicted, and zero uncertain. The mock run measured 2,308 input tokens, 1,062 output tokens, and 3.264 seconds end to end; these are mock integration measurements, not Gemini usage or timing.

The independent evaluator extracted 10 narrative claims, but evaluated none numerically; nine were uncheckable and one required manual review. Numeric accuracy was therefore not measured. It marked the run `not_measured_mock`. The reported step success rate was 4/4 for this one integration run. The mock cost estimates were $0; these are not provider-billing measurements.

## 10. Real Gemini experimental observations

Three real bounded attempts are relevant to this draft. On 30 October, the operator-reported run reached planning and S1–S3, then failed at S4 and received HTTP 503 during repair. Its saved evaluation row and experiment manifest currently show `running`, so its terminal status is not consistently represented by those artifacts. No complete real report is available.

On 2 November, the saved evaluation records a planning-stage `provider_unavailable` failure with HTTP 503 and terminal experiment status `stopped_on_failure`; reported request usage is not available in that row. On 3 November, the saved evaluation records execution-stage S4 failure with sanitized exception type `TypeError`, followed by two HTTP 503 repair failures. Three provider attempts are recorded; planning usage was measured at 1,331 input and 5,199 output tokens, while the two repair-call usage values are unknown. The experiment stopped with failure and no completed real sales report. The error message and original S4 code were not preserved.

Accordingly, there is no measured real Gemini sales accuracy, no completed real report to score, and no basis to infer S4's precise cause or Gemini's general sales-analysis reliability from these attempts. The provider errors are observations of availability for these attempts, not evidence of a persistent provider-wide outage.

## 11. Independent sales accuracy methodology

`eval/ground_truth/sales-seed0-v1.json` records the frozen input hash, schema, objective, missing values, units, definitions, grouping keys, filters, rounding tolerance, and deterministic pandas methodology. Selected values are: total revenue **$462,513.49**, distinct order count **3,000**, average order value **$154.17**, total units **12,136**, and missing discounts **244**. Category, region, and monthly values and month-over-month changes are also stored in the reference file.

The evaluator distinguishes correct numeric claims, incorrect claims, uncheckable claims, contradictory comparisons, and claims requiring manual review. Accuracy on checked claims and coverage over all claims use separate denominators. Grounding against internal facts remains a separate metric. The mock run's claim set did not yield a numeric accuracy estimate.

## 12. Limitations and future work

- The datasets are synthetic; findings do not establish external validity or performance on sensitive/real-world data.
- Only one successful mock sales run is reported here. Mock behavior is not model behavior.
- Real Gemini attempts did not produce a complete report, so real accuracy and end-to-end real-model success remain unmeasured.
- The original S4 generated code is missing; the November 3 `TypeError` cannot be replayed.
- The October 30 result artifacts show a stale `running` state despite the reported failure; this historical inconsistency is preserved rather than rewritten.
- The deterministic semantic checker and claim mapper cover a narrow subset of language. Human adjudication is needed for ambiguous, causal, or unmapped claims.
- The frozen reference is deterministic but maintained in the same project, not independently audited by an external evaluator.
- The sandbox is defense in depth, not a hardened hostile-code isolation boundary.
- The diagnostic code filter is conservative heuristic screening and cannot prove retention safety for arbitrary code. Capture stays off unless explicitly enabled.
- The bounded quota and cost controls are local safeguards, not provider-side billing guarantees; project quota and provider availability can change.
- No manual baseline time has been measured. Planned model repeats and statistical comparisons are not yet complete.

## 13. Conclusion

The current evidence supports a limited conclusion: the offline mock pipeline can complete a frozen synthetic sales workflow, produce reports, register facts, and run numeric and semantic checks. It does not support a claim that real Gemini generated an accurate sales report. Three real bounded attempts failed before a complete report, and the exact S4 code-level cause is unavailable. The next useful evidence is a new, separately authorized bounded run after the code revision is clean and committed, the reset-window attestation is fresh, and the operator accepts the remaining provider-availability risk. If a new analysis step fails, the opt-in local capture and sandbox replay path may provide more diagnostic evidence without contacting the model again.

## 14. References

### Research literature

1. Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., & Cao, Y. (2022). *ReAct: Synergizing Reasoning and Acting in Language Models*. arXiv:2210.03629. https://arxiv.org/abs/2210.03629
2. Madaan, A., Tandon, N., Gupta, P., Hallinan, S., Gao, L., Wiegreffe, S., Alon, U., Dziri, N., Prabhumoye, S., Yang, Y., Gupta, S., Majumder, B. P., Hermann, K., Welleck, S., Yazdanbakhsh, A., & Clark, P. (2023). *Self-Refine: Iterative Refinement with Self-Feedback*. arXiv:2303.17651. https://arxiv.org/abs/2303.17651
3. Cai, T., Wang, X., Ma, T., Chen, X., & Zhou, D. (2023). *Large Language Models as Tool Makers*. arXiv:2305.17126. https://arxiv.org/abs/2305.17126

### Project evidence

- `docs/EVALUATION.md` — frozen-input protocol, metric definitions, and limitations.
- `docs/ESSAY_MAPPING.md` — mapping from project evidence to essay topics.
- `eval/frozen/seed0-v1/manifest.json` and `eval/ground_truth/sales-seed0-v1.json` — frozen input identity and independent deterministic reference.
- `eval/sales_accuracy.py` — claim extraction and conservative accuracy scoring implementation.
- `src/autoanalyst/analysis.py`, `src/autoanalyst/sandbox.py`, and `src/autoanalyst/sandbox_runner.py` — planning/execution and sandbox implementation.
- Offline mock artifacts: `/tmp/autoanalyst-final-offline-signoff/week6-final-signoff-mock-20261103/` (local temporary output; not a historical real-model artifact).
