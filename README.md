# AutoAnalyst

Automated data analysis and reporting with LLMs, built so that **every number in the report is traced to computed results** and risky reports go to a human before they are trusted.

Capstone project supporting the essay *Generative AI for Automated Data Analysis and Reporting* (EAS 559).

## The idea in one paragraph
A plain "upload a CSV and ask an LLM for insights" tool lets the model invent numbers. Here the LLM may only (1) plan analyses as small pandas programs and (2) write prose. All numbers come from the deterministic profiler or from that code running in a sandbox, and each is stored in a **fact ledger** with an ID. The narrative must cite fact IDs; a **verifier** extracts every number from the text and matches it to the ledger. Unsupported numbers trigger one automatic repair attempt, and anything still unsupported (or any failed step) puts the run in a **human review queue** with an audit trail.

## Architecture
```mermaid
flowchart LR
  A[Raw file] --> B[Bronze: raw copy]
  B --> C[Validate]
  C --> D[Silver: clean Parquet]
  D --> E[Profile -> facts, PII redacted]
  E --> F[LLM plans steps]
  F --> G[Sandbox runs code -> facts]
  G --> H[LLM writes narrative citing fact ids]
  H --> I[Verifier]
  I -->|unsupported numbers| J[Repair once] --> I
  I --> K{All traced?}
  K -->|yes| L[Gold: HTML + Markdown report]
  K -->|no| M[Human review queue + audit] --> L
```
Layers map to modules in `src/autoanalyst/`: `profiling`, `validation`, `llm`, `analysis` + `sandbox`, `verifier`, `narrator`, `report`, `store`, `pipeline`, `cli`, `api`.

## Quickstart (offline, no API key)
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[llm,api,ui,dev,eval]"
python -m eval.datasets                      # writes examples/*.csv
autoanalyst run examples/sales.csv --provider mock-noisy
open data_lake/gold/*/report.html            # macOS; use xdg-open on Linux
pytest
```
`mock-noisy` is an offline stand-in that fabricates numbers on purpose, so you can watch the verifier catch and repair them.

## Using real models (Gemini, OpenAI, Anthropic)
```bash
cp .env.example .env        # then paste your key(s); .env is git-ignored
autoanalyst check --provider gemini         # 1 tiny call: confirms key, model name, JSON mode
autoanalyst run examples/sales.csv --provider gemini
```
| Provider | Key variable | Default model (override with `--model` or `AA_MODEL`) |
|---|---|---|
| `gemini` | `GEMINI_API_KEY` | `gemini-3.8-flash` |
| `openai` | `OPENAI_API_KEY` | `gpt-5-mini` |
| `anthropic` | `ANTHROPIC_API_KEY` | `claude-sonnet-5-5` |

Model names and prices change often. If `check` fails with a "model not found" error, look up the current name in the provider's docs and pass `--model`. Cost figures in `llm.py` (`PRICES`) are approximate and editable. Gemini bills thinking tokens as output; the adapter counts them.
Every run is capped by `AA_MAX_COST_USD` (default `1.0`). Only aggregate statistics are sent to the model: raw rows are never sent, and columns that look like PII are redacted (heuristic, not a guarantee).

## Interfaces
- **CLI:** `autoanalyst run | runs | review list/approve/reject | check | serve`
- **REST API:** `autoanalyst serve` (set `AA_API_KEY` to require an `X-API-Key` header). `POST /analyze`, `GET /runs`, `GET /runs/{id}/report`, `POST /reviews/{id}/approve`.
- **Streamlit:** `streamlit run app/streamlit_app.py` (analyse, review queue, run/cost history).
- **Airflow:** `dags/autoanalyst_dag.py` (inbox folder, hourly). Reference implementation, not executed in CI.
- **Docker:** `docker compose up --build` (non-root, read-only filesystem, dropped capabilities). Not built in the authoring environment.

## Design decisions
- **Facts, not trust.** The LLM never produces a fact. This makes "hallucination rate" a measurable quantity.
- **Charts are rendered by trusted code** from validated data specs; the LLM never writes plotting code.
- **Blocked code is never "repaired".** Failed (but allowed) code gets one repair attempt; code the sandbox blocked does not, so a model cannot probe the sandbox by iteration.
- **Graceful degradation.** Invalid model output falls back to a template report built from profile facts, flagged for review.
- **Parquet instead of Delta Lake** and **SQLite instead of Postgres** keep it runnable on a laptop; both are swap-in points.

## Security model (read this before trusting it)
Generated code runs in a subprocess with: AST screening (imports, dunder access, file/network helpers), restricted builtins and imports, CPU/memory/file-size limits, an empty environment, and a runtime audit hook that blocks sockets, process creation, file writes, and reads outside an allowlist. Tests (`tests/test_sandbox.py`) attack each layer, including a bypass of the static check.
**This is defense in depth, not a proof of isolation.** Do not run it on untrusted inputs without container-level isolation (the provided compose file helps; a no-network worker for the sandbox is the next step).

## What the verifier does and does not catch
Catches: invented numbers, wrong values, rounding beyond stated precision, wrong units/scales, LLM arithmetic (sums, ratios, percent changes not in the ledger), citations of non-existent facts, and flags sign flips.
Does **not** catch: a correct number attached to the wrong entity, direction words ("increased"), causal claims, omitted important findings, or integers 0 to 10 and calendar years (ignored by design). It measures fidelity to computed results, not whether the analysis was the right one.

## Evaluation
`python -m eval.run_eval --providers gemini,openai --models gemini-3.8-flash,gpt-5-mini --repeats 3 --manual-minutes sales=45,churn=40,healthcare=50`
Compares conditions (provider x verify-and-repair on/off) on three seeded datasets with planted ground truth. See `docs/EVALUATION.md` for metric definitions and threats to validity, and `docs/ESSAY_MAPPING.md` for how results map to essay sections.
`eval/results/` contains output from the **offline mock only**. It validates the harness, not any model.

## Verification status of this repository
- Verified: 61 automated tests (verifier, sandbox attacks, profiling, pipeline with scripted LLMs, review flow, API, provider adapters against fakes), lint, Streamlit smoke test, offline evaluation run.
- **Not verified:** calls to real Gemini/OpenAI/Anthropic endpoints, the Docker build, the Airflow DAG. Run `autoanalyst check` first; expect to tune prompts once you see real model output.

## Model card (the system, not an LLM)
Intended use: first-draft exploratory analysis of tabular data with human review. Not for: regulated or high-stakes decisions without expert sign-off, untrusted uploads without container isolation, or datasets containing sensitive personal data you are not allowed to process.

## Related work
Open-source projects such as the GMU "Data Detectors" SecureGPT reporting notebook demonstrate LLM-generated summaries and chart code; this project differs by sandboxing, claim verification, human review, and a measurement harness. No code from other projects is reused.
