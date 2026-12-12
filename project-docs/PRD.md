# PRD.md — Campaign Budget Agent

## Problem
A marketing agency has 30 client campaigns and 500 budget decisions to make. Each client has a budget, an objective, and a secondary metric to protect. Evidence is limited to what existed at each request's `as_of` date, is noisy, partly still pending, and A/B comparisons may not be comparable. The agency needs a defensible answer to: where should the next dollar go?

## Users
- **Agency strategist** (reads the plan, must trust it and explain it to a client).
- **Hackathon judges / AI interviewer** (read the code, output, evals, traces).

## Functional requirements
| ID | Requirement |
|----|-------------|
| F1 | For each request, retrieve the client brief (budget, primary metric, guardrail + limit). |
| F2 | Query performance by ad, variant, market, date range, with sample sizes and data maturity. |
| F3 | Inspect creative details (copy/image/video) when they could change the decision. |
| F4 | Compare options only when comparable; otherwise say so and propose a test. |
| F5 | Output: ads/variants to fund, where to run them, budget split, optional creative edit or test. |
| F6 | Leave unsupported spend **unallocated** and say why. |
| F7 | State what evidence would change the plan. |
| F8 | Never exceed budget; never fund anything projected to break the guardrail. |
| F9 | Produce root `output.csv`: 500 rows, 8 exact columns (see PROJECT_CONTEXT.md section 6). |
| F10 | Evaluator reviewing the whole run: evidence retrieval, reasoning, decision. Writes `evaluation/evaluation.md` and `evaluation/usage_report.md`. |
| F11 | One-command run for the agent and for the evaluator. |
| F12 | Never use evidence dated after `as_of`. |
| F13 | Maintain append-only `log.txt` and export traces per `AGENTS.md` and `agent_trace_instructions.md`. |

## Non-functional requirements
- Generalizes to unseen campaigns (no hardcoding).
- Reproducible: temperature <= 0.1, versioned prompts, cached tool results.
- Resumable runs; retries with backoff; no crash on one bad request.
- Every claim traceable to an `evidence_id`.

## Out of scope
UI, real ad-platform integration, live bidding, forecasting beyond observed spend ranges.

## Acceptance criteria
- 0 schema violations in `output.csv`; exactly 500 rows, one per `case_id`.
- 0 evidence citations dated after `as_of`.
- Hard-constraint eval = 100%.
- Evidence-coverage and grounding scores reported for all requests.
- Adversarial tests (click leader breaches guardrail, immature market, tiny sample, metric swap) all pass.
- Accuracy vs the 37 sample plans reported as dev-set results (no true holdout exists; say so).
- User can explain the design in a 30-minute interview.

## Success metrics
Decision accuracy on labeled rows · constraint violations (target 0) · grounding rate · comparison-validity rate · cost and latency per request.

## Open questions (fill in after Phase 0)
- Exact output columns and enums:
- Metrics and how the secondary limit and pending windows are computed:
- How "still coming in" data is marked:
- Media types and how they are referenced:
