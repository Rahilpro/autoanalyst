# Mapping the project to your essay

| Essay section | What to say | Evidence from the project |
|---|---|---|
| Introduction | LLMs can now profile data, plan EDA, and draft reports | Pipeline diagram (README) |
| Techniques and tools | LLM-planned code executed in a sandbox; retrieval of only aggregate facts; structured JSON; charts drawn by trusted code | `analysis.py`, `sandbox.py`, `prompts.py` |
| Accuracy | Numeric ledger grounding is separate from factual accuracy; only independently adjudicated claims can support accuracy estimates | Numeric grounding counts, `insight_coverage` proxy, and manually adjudicated frozen-reference claims |
| Hallucination risk | Quantify raw vs final hallucination rate; show effect of verify-and-repair | `halluc_raw` vs `halluc_final`, repair on/off ablation |
| Interpretability | Every number links to a fact id, the code that produced it, and the data layer | Report appendices A and B |
| Human oversight | Review queue, reasons for escalation, audit trail, share of runs escalated | `needs_review`, `store.py` audit table |
| Versus manual analysis | Time and cost per report vs your timed manual analysis; what manual still does better | latency/cost table, `--manual-minutes` |
| Limitations | Verifier checks magnitudes not meaning; sandbox is defense in depth; synthetic data; model drift | README sections on security and verifier limits; EVALUATION threats |

Report only real-model results. Describe the mock provider as a test harness, never as a result.
