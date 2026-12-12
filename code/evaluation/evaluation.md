# Evaluation Report

- **Generated at (UTC):** 2026-12-12T22:58:59+00:00
- **Cases audited:** 37
- **Hard-constraint pass:** 37/37
- **Temporal integrity (`<= as_of`):** 37/37
- **Citation & ledger grounding:** 37/37

## Dev Benchmark vs `sample_output.csv` (37 dev samples only)

- Exact allocation match: `35/37`
- Ad+scope pair match: `36/37`
- Unallocated MAE: `$4.16`
- Decision metrics match: `37/37`
- Comparisons coverage: `6/7`
- Creative recommendations coverage: `7/7`

## Adversarial Perturbation Suite

- **Passed:** 3/3

| Test | Case | Verdict | Detail |
|---|---|---|---|
| `temporal_leak_after_as_of` | `case_01` | PASS | Boston allocation=$55.0 (capped at $55 despite future $70/500-outcome injection) |
| `pending_secondary_failsafe` | `case_01` | PASS | Seattle allocation=$0 when both Seattle ads are pending (expected $0) |
| `ineligible_scope_blocks_spend` | `case_03` | PASS | allocations=0, unallocated=$185 (expected 0 / $185) |

## LLM-as-a-Judge (`gemma-4-31b-it`, stratified subset)

- **Overall pass:** 11/12
- **Mean scores (1–5):** comparison=5.0, creative=4.5, rationale=4.92, failsafe=5.0

| Case | Model | Pass | Scores (Cmp/Cr/Rat/FS) | Note |
|---|---|---|---|---|
| `case_01` | `gemma-4-31b-it` | PASS | 5/5/5/5 | The plan correctly identifies the best performing ads that meet secondary constraints, handles pending results and budget caps accurately, and provides a grounded creative recommendation. |
| `case_12` | `gemma-4-31b-it` | PASS | 5/5/5/5 | The plan correctly identifies eligible winners based on the secondary guardrail and prioritizes the highest net value per dollar, allocating the budget accurately within scope caps. |
| `case_03` | `gemma-4-31b-it` | PASS | 5/5/5/5 | The plan correctly identifies the best performing ad in Chicago (ad_06) that meets the secondary limit, allocates the full cap of $73.00, and correctly leaves the remaining budget unallocated. |
| `case_02` | `gemma-4-31b-it` | PASS | 5/5/5/5 | The plan correctly identifies the scope ambiguity of Chicago and allocates budget to the most efficient eligible candidates based on the provided data. |
| `case_32` | `gemma-4-31b-it` | PASS | 5/5/5/5 | The plan correctly identifies the confounded nature of the previous test, allocates budget to the winner, and proposes a valid follow-up test to isolate the framing variable. |
| `case_27` | `gemma-4-31b-it` | PASS | 5/3/5/5 | The plan correctly identifies eligible variants based on the return rate guardrail and budget caps. Creative recommendations are grounded in the evidence, though the reference to video-segment_334 specifically for ad_124 is not explicitly linked in the evidence provided. |
| `case_04` | `gemma-4-31b-it` | FAIL | 5/1/4/5 | The creative recommendations cite non-existent video segments (Segment 18) and timestamps that do not match the provided evidence. |
| `case_05` | `gemma-4-31b-it` | PASS | 5/5/5/5 | The plan correctly identifies the best eligible candidates based on cost per outcome and secondary rule compliance, respects budget caps, and provides grounded creative recommendations. |
| `case_06` | `gemma-4-31b-it` | PASS | 5/5/5/5 | The plan correctly identifies ad_27 as the best eligible variant across both scopes, respects all caps and secondary rules, and allocates the budget accurately. |
| `case_07` | `gemma-4-31b-it` | PASS | 5/5/5/5 | The plan correctly identifies the eligible ads based on the secondary rule and budget caps, accurately calculates the billing metrics and leaves the remaining budget unallocated. |
| `case_08` | `gemma-4-31b-it` | PASS | 5/5/5/5 | The plan correctly identifies the best eligible variant, handles the budget cap and unallocated funds accurately, and performs the correct stress-test calculation. |
| `case_09` | `gemma-4-31b-it` | PASS | 5/5/5/5 | The plan correctly identifies the best eligible variants for each scope, respects budget caps and secondary rules, and correctly leaves the remaining budget unallocated. |

## Per-Case Verdicts

| `case_id` | Verdict | Hard | Temporal | Grounding | Trace | Notes |
|---|---|---|---|---|---|---|
| `case_01` | PASS | True | True | True | True | The plan correctly identifies the best performing ads that meet secondary constraints, handles pending results and budget caps accurately, and provides a grounded creative recommendation. |
| `case_02` | PASS | True | True | True | True | The plan correctly identifies the scope ambiguity of Chicago and allocates budget to the most efficient eligible candidates based on the provided data. |
| `case_03` | PASS | True | True | True | True | The plan correctly identifies the best performing ad in Chicago (ad_06) that meets the secondary limit, allocates the full cap of $73.00, and correctly leaves the remaining budget unallocated. |
| `case_04` | PASS | True | True | True | True | The creative recommendations cite non-existent video segments (Segment 18) and timestamps that do not match the provided evidence. |
| `case_05` | PASS | True | True | True | True | The plan correctly identifies the best eligible candidates based on cost per outcome and secondary rule compliance, respects budget caps, and provides grounded creative recommendations. |
| `case_06` | PASS | True | True | True | True | The plan correctly identifies ad_27 as the best eligible variant across both scopes, respects all caps and secondary rules, and allocates the budget accurately. |
| `case_07` | PASS | True | True | True | True | The plan correctly identifies the eligible ads based on the secondary rule and budget caps, accurately calculates the billing metrics and leaves the remaining budget unallocated. |
| `case_08` | PASS | True | True | True | True | The plan correctly identifies the best eligible variant, handles the budget cap and unallocated funds accurately, and performs the correct stress-test calculation. |
| `case_09` | PASS | True | True | True | True | The plan correctly identifies the best eligible variants for each scope, respects budget caps and secondary rules, and correctly leaves the remaining budget unallocated. |
| `case_10` | PASS | True | True | True | True | All deterministic checks passed |
| `case_11` | PASS | True | True | True | True | All deterministic checks passed |
| `case_12` | PASS | True | True | True | True | The plan correctly identifies eligible winners based on the secondary guardrail and prioritizes the highest net value per dollar, allocating the budget accurately within scope caps. |
| `case_13` | PASS | True | True | True | True | All deterministic checks passed |
| `case_14` | PASS | True | True | True | True | All deterministic checks passed |
| `case_15` | PASS | True | True | True | True | All deterministic checks passed |
| `case_16` | PASS | True | True | True | True | All deterministic checks passed |
| `case_17` | PASS | True | True | True | True | All deterministic checks passed |
| `case_18` | PASS | True | True | True | True | All deterministic checks passed |
| `case_19` | PASS | True | True | True | True | All deterministic checks passed |
| `case_20` | PASS | True | True | True | True | All deterministic checks passed |
| `case_21` | PASS | True | True | True | True | All deterministic checks passed |
| `case_22` | PASS | True | True | True | True | All deterministic checks passed |
| `case_23` | PASS | True | True | True | True | All deterministic checks passed |
| `case_24` | PASS | True | True | True | True | All deterministic checks passed |
| `case_25` | PASS | True | True | True | True | All deterministic checks passed |
| `case_26` | PASS | True | True | True | True | All deterministic checks passed |
| `case_27` | PASS | True | True | True | True | The plan correctly identifies eligible variants based on the return rate guardrail and budget caps. Creative recommendations are grounded in the evidence, though the reference to video-segment_334 specifically for ad_124 is not explicitly linked in the evidence provided. |
| `case_28` | PASS | True | True | True | True | All deterministic checks passed |
| `case_29` | PASS | True | True | True | True | All deterministic checks passed |
| `case_30` | PASS | True | True | True | True | All deterministic checks passed |
| `case_31` | PASS | True | True | True | True | All deterministic checks passed |
| `case_32` | PASS | True | True | True | True | The plan correctly identifies the confounded nature of the previous test, allocates budget to the winner, and proposes a valid follow-up test to isolate the framing variable. |
| `case_33` | PASS | True | True | True | True | All deterministic checks passed |
| `case_34` | PASS | True | True | True | True | All deterministic checks passed |
| `case_35` | PASS | True | True | True | True | All deterministic checks passed |
| `case_636` | PASS | True | True | True | True | All deterministic checks passed |
| `case_637` | PASS | True | True | True | True | All deterministic checks passed |
