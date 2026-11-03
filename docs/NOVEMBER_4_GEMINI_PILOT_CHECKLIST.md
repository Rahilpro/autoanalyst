# November 4 bounded Gemini pilot — offline checklist

**Prepared 3 November 2026. No attestation was created and no provider request was made.**

## Reset window and candidate identity

- November 4, 2026 00:00 America/Los_Angeles is **2026-11-04 08:00 UTC** (Pacific Standard Time, UTC−08:00).
- Candidate experiment ID: `week6-3b-gemini36-sales-bounded-20261104`. Its result directory was absent when checked; recheck immediately before execution.
- Use the frozen sales input only and verify SHA-256 `9eaac2098376e0aebfa09f1ffd16c9b8649d97f66dd4c0b4ba4923816262052d`.

## Operator checks after the reset

Do not prepare or validate the new attestation until the operator has checked and confirmed all of these for the new reset window:

- No project API calls since November 4, 00:00 Pacific; do not infer this from an empty usage chart.
- No billing account is linked; the active private key belongs to the selected dedicated project and has not been exposed.
- Exclusive use of that project, with this Mac as the sole execution host.
- `gemini-3.6-flash` remains available on Free Tier; check and record current model-specific RPM, input TPM, and RPD directly in AI Studio, along with the actual observation time and timezone.
- Recheck current official pricing; preserve unknowns rather than substituting zero.
- Create a new attestation using the actual November 4 reset boundary and fresh verification time. Do not copy the November 3 timestamps or old-project/day values. Validate offline first.

If any status, quota, project association, or usage condition is uncertain, stop before a provider request. Do not switch project, model, or billing tier.

## Run safeguards to verify before launch

- New unique experiment ID; result directory unused; Git worktree clean at the recorded revision.
- One sales run, one model, sequential execution, repair enabled, no provider/model fallback.
- Four total API attempts maximum across planning, analysis, narration, repair, and retry.
- Optional single retry for HTTP 503/504 only; every call separately reserves against the persistent project/reset-day ledger before starting and counts toward the same four-attempt cap.
- At least 15 seconds between request starts; SDK retries and automatic continuation remain disabled. Stop on HTTP 429 and on any local budget, quota, privacy, or attestation guard.
- Preserve the configured cumulative estimate budget and request/input-token ceilings. Unknown usage remains unknown; reserved bounds are not actual usage or provider billing.
- Failed-code capture stays **off** unless explicitly selected. If selected, it remains restricted to the hash-verified frozen sales file and private local capture directory.
- Confirm the new reset-day ledger identity is distinct from prior days. Preserve old ledgers; never reset or reuse them.

## Evidence to retain after an operator-authorized run

Save the attestation hash and observation timestamp, experiment manifest, results row, run/database status, report artifacts, stage timings, model/provider identifier, measured and unknown token usage, reservation events, repair diagnostics, independent accuracy output, and any human-review decision. Label a failed or incomplete run as such; do not infer accuracy when no completed report exists.
