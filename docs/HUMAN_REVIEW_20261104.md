# Human Review Analysis — November 4 Gemini Sales Run

**Experiment:** `week6-3b-gemini36-sales-bounded-20261104`

**Run:** `eval-9f1d02b3b7e0e29e030bc773`

**Review state:** `pending_review` (preserved; this document does not approve the run)

## Scope and evidence

This offline review uses the saved run manifest, its verification details, the separately saved `sales_accuracy.json`, the audited atom-level result, the saved ground-truth JSON, the frozen sales CSV, and the checked-in synthetic-data generator. The frozen CSV SHA-256 is `9eaac2098376e0aebfa09f1ffd16c9b8649d97f66dd4c0b4ba4923816262052d`. The source hashes are recorded in `eval/results/week6-3b-gemini36-sales-bounded-20261104/sales_accuracy_audited.json`. No model or provider was called and no run, report, reference, or ledger was changed.

## Review summary

The internal numeric verifier recorded 23 grounded, 10 weak, and 0 unsupported checks (33 total). This is ledger agreement, not independent factual accuracy. The deterministic semantic checker recorded 1 supported, 0 contradicted, and 18 uncertain claims. The independent audit split report prose into 41 atoms: 29 evaluable, 8 uncheckable, and 4 requiring human review. Its 26/26 numeric accuracy applies only to numeric atoms with an adequate independent reference. Seven S5 formula-dependent numeric atoms remain uncheckable, along with one vague headline. The run remains pending review.

## Numeric checks requiring attention

| Claim/check | Independent evidence and limitation | Recommendation |
|---|---|---|---|
| Summary says 3,000 dataset records (internal check weak) | Frozen CSV contains 3,000 rows; saved reference reports 3,000 distinct orders. Here IDs are unique, so both counts agree. | Accept the count; describe whether it is rows or distinct orders. |
| Missing `discount_pct` is 8.13% (weak in both caveat/next step) | 244 blank values / 3,000 rows = 8.133333%; the reported 8.13% is within 0.01 percentage points. | Accept the rounded numeric claim. Keep the missingness caveat. |
| Revenue IQR outliers: 127 (weak) | Recomputed from the frozen CSV using Pandas linear quartiles and Tukey 1.5×IQR; the independent reference gives 127. | Accept with the stated IQR method. |
| Unit-price IQR outliers: 102 (weak) | Same deterministic IQR procedure; recomputation gives 102. | Accept with the stated IQR method. |
| Top-5% high-value claims: 150 total, 86 West, 21.95% revenue share; next-step repeats 86 of 150 and “5%” (weak) | Using the documented 95th percentile with rows at or above the threshold gives 150 rows; 86 are West and their revenue share is 21.95%. “Top 5%” is a threshold convention that can include ties. | Accept the values with the threshold/tie rule disclosed. Do not infer why West has that count. |
| S5 pricing audit: 20 exact matches, 2,936 large discrepancies, mean difference $50.6684, max +$4,139.69, min −$23.67 (weak checks include both 2,936 statements) | These values reproduce the saved S5 code, but its expected-revenue rule is `units × unit_price × (1 − discount_pct/100)` with missing discounts set to zero. The frozen generator instead uses region and month multipliers and intentionally multiplies 25 rows by 12. Reapplying that generator rule yields 2,975 rows within $0.05 and 25 differing by more than $1. The S5 results are reproducible under S5’s formula, but do not independently establish pricing errors. | Do not accept “2,936 pricing discrepancies” as a data-quality fact. Correct or withdraw that interpretation. If retained, label it only as an output under the S5 formula and explain that the formula conflicts with the dataset generator. A domain owner would need to define the intended business revenue rule. |

The evaluator marks the five S5 values in the first pricing sentence, and the repeated 2,936 values in the caveat and next step, **uncheckable** for independent accuracy. Their conditional reproduction is retained in the audited JSON, not counted as accurate. The headline “Monthly Revenue Peaks in Late 2024” is also uncheckable because “late” is not a defined period. The 2024-10 maximum ($27,541.94), 2024-12 second-highest month ($27,095.86), and 2023-02 minimum ($12,078.20) are separately verified from monthly sums.

## Four evaluator items requiring human judgment

1. **“Revenue drivers” in the summary.** A descriptive summary does not identify drivers or establish causation. Replace with neutral wording such as “revenue patterns” unless a separate causal design supports the claim.
2. **“2,936 … indicating potential data entry or calculation issues.”** The count follows an S5 formula that does not match the generator formula. The inference from that count to data-entry errors is unsupported. Correct/withdraw the interpretation; do not infer an error from the synthetic outlier construction.
3. **“Audit system logic responsible for the 2,936…”** This presumes the amount is an actual defect and asserts responsibility. Review the metric definition first; then phrase as an investigation question if still useful.
4. **“Investigate factors enabling the West region…”** The 86/150 values are reproducible, but “enabling” implies a causal mechanism. Accept the counts only; remove or qualify the causal framing.

## Semantic uncertainty review

The verifier marked 18 items uncertain, one supported, and none contradicted. “Uncertain” means the deterministic checker could not certify the semantics; it is not a confirmed hallucination. The table includes the supported item for completeness.

| Section | Classification | Claim | Review recommendation |
|---|---|---|---|
| Summary | Uncertain | Operational patterns, regional performance, pricing issues, and revenue drivers across 3,000 records | Accept the row count; revise “pricing issues” and “drivers” as above. |
| Finding 1 | Uncertain | West revenue $150,203.03 and average order value $210.07 | Numeric values match independent aggregates; accept the numbers, keep “dominates” scoped to measured metrics. |
| Finding 1 | Uncertain | 150 high-value orders, 86 West, 21.95% of revenue | Values match the stated percentile rule; accept with threshold and tie rule. |
| Finding 1 headline | Uncertain | “West Region Dominates Revenue and High-Value Orders” | “Dominates” is broad; qualify as highest revenue and largest share/count under measured metrics. |
| Finding 2 | Uncertain | 20 exact matches and 2,936 large pricing discrepancies | Formula outputs reproduce, but the rule is not independent truth; withdraw or relabel as conditional S5 calculation. |
| Finding 2 | Uncertain | Mean $50.6684; max +$4,139.69; min −$23.67 | Same formula limitation; do not present as verified pricing errors. |
| Finding 3 | Uncertain | Lowest month 2023-02, revenue $12,078.20 | Both month and amount match; accept. |
| Finding 3 | Uncertain | Highest month 2024-10, $27,541.94; followed by 2024-12, $27,095.86 | Values and second-place ranking match monthly sums; accept. |
| Finding 3 headline | Uncertain | “Monthly Revenue Peaks in Late 2024” | Replace “late” with the exact peak month, October 2024. |
| Finding 4 | Uncertain | Electronics share 26.27%, AOV $163.99 | Both match computed category metrics; accept with definitions. |
| Finding 4 | Uncertain | Apparel 25.22%, Grocery 25.14%, Home 23.37% | Shares match category revenue / total revenue; accept with denominator stated. |
| Finding 5 | Uncertain | Discounted count 2,053, average revenue $151.57 | Recomputed by discount-status grouping; accept, label the average as mean row revenue if intended. |
| Finding 5 | Uncertain | No Discount 703/$157.59; Missing 244/$166.22 | Counts/means match grouped CSV values; accept with “Missing” defined as blank `discount_pct`. |
| Caveat 1 | Supported | Missing discount percentage is 8.13% | Supported numerically; accept. |
| Caveat 2 | Uncertain | 2,936 pricing discrepancies indicate possible data-entry/calculation issues | Do not accept the interpretation; see S5 review above. |
| Caveat 3 | Uncertain | 127 revenue and 102 unit-price IQR outliers | Counts reproduce with the stated IQR rule; “outlier” is statistical, not proof of error. |
| Next step 1 | Uncertain | Audit logic responsible for 2,936 discrepancies | Do not assume fault; review the metric definition first. |
| Next step 2 | Uncertain | Investigate factors enabling West’s 86 of 150 top-5% orders | Counts reproduce; investigate descriptively, without asserting causal factors. |
| Next step 3 | Uncertain | Address missing discount data affecting 8.13% | Value is supported; deciding remediation requires an analyst/business owner. |

## Disposition

Accept the independently reproducible descriptive values listed above, with their metric definitions and denominators. Correct the S5 pricing narrative and vague/causal language before presenting the findings as substantive conclusions. Keep eight atoms uncheckable and four interpretive items under review. The audit provides evidence for a reviewer; it does not change the persisted `pending_review` state or constitute approval.
