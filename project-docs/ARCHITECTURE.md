# ARCHITECTURE.md

> Update this file whenever a component or contract changes. Keep it true.

## Overview

```
dataset/marketing_requests.csv (500 cases) + SQLite files in dataset/
        |
        v
  [Request loader + as_of-enforcing SQLite layer] --> [Agent loop (LLM + tool calling)] <--> [Tools]
                              |                                 get_brief
                              |                                 query_performance
                              |                                 get_data_freshness
                              |                                 compare_variants
                              |                                 inspect_creative (VLM)
                              |                                 propose_test
                              v
                     [Evidence ledger (evidence_id -> tool result)]
                              |
                              v
                     [Structured plan (JSON)]
                              |
                              v
        [Validator: budget, guardrail, schema, citations] --fail--> repair pass (max 2) --> safe fallback
                              | pass
                              v
                          output.csv

  Evaluator (separate): reads traces + ledger + output.csv + labels -> scorecard
```

## Principles
1. **LLM reasons, code verifies.** The validator never picks winners; it only rejects bad plans.
2. **Every claim has evidence.** Tools return `evidence_id`; the plan cites them; the evaluator re-checks numbers against the ledger.
3. **Fail safe.** When evidence is thin, fund less and leave more unallocated.
4. **Single source of truth for schema:** `code/schema.py`, derived from `problem_statement.md`.

## Components
| Component | Responsibility | Location |
|---|---|---|
| Data layer | Load CSVs, briefs, and read-only SQLite tables (`<= as_of`) into typed models | `code/store/` |
| LLM client | Provider-agnostic Gemini client, structured JSON, cache, Pacific quota tracker | `code/llm/` |
| Tools | Deterministic evidence retrieval & stats; each returns `evidence_id` + records trace | `code/tools/` |
| Agent pipeline | Deterministic evidence packer (`packer.py`), planner + 2-pass repair (`planner.py`), hard validator (`validator.py`) | `code/agent/` |
| Ledger | Record every tool invocation and citable `evidence_id` | `code/tools/ledger.py` |
| Prompts | Versioned system, D10 extraction, and repair prompts | `code/prompts/` |
| Validator | Deterministic eligibility, cap, budget, schema, citation and as_of checks | `code/schema.py`, `code/agent/validator.py` |
| Evaluator | Dev benchmark (`sample_benchmark.py`) + Phase 5 full-run checks & LLM judge | `code/evaluation/` |

## Tool contracts (names are provisional; fix exact fields after Phase 0 from the SQLite schemas)
Every tool takes the case's `as_of` implicitly from the data layer and can never return later evidence.
```
get_brief(campaign_id) / get_request_context(case_id) -> {evidence_id, budget, objective, secondary_limit, as_of, scope}
get_scope(case_id) -> {evidence_id, eligible markets/audiences/placements, caps}
query_delivery / query_outcomes (case_id, ad_id?, scope?) -> {evidence_id, rows[], sample_size}
query_secondary(case_id, ad_id?) -> {evidence_id, numerator, denominator, window, pending}
get_ad_limits(scope_id, ad_id) -> {evidence_id, active[], upcoming[]}
get_ab_results(case_id, ...) / compare_arms(a, b, metric) -> {evidence_id, diff, interval, n_a, n_b, comparable, confounders[]}
inspect_creative(ad_id, question) -> {evidence_id, answer, observations[]}
get_video_segments(ad_id) -> {evidence_id, segments[]}
propose_test(hypothesis, arms, metric, min_sample) -> {evidence_id, design}
```

## Plan -> output.csv (8 columns, exact order)
`case_id, allocations_json, unallocated_budget_usd, decision_metrics_json, creative_recommendations_json, comparisons_json, evidence_refs_json, rationale`
JSON column shapes come from `dataset/output_json.md`; define them in `code/schema.py` in Phase 1.

## Failure modes and handling
| Failure | Handling |
|---|---|
| LLM returns invalid JSON | Retry with the parse error; then safe fallback |
| Tool-call cap reached | Decide on current evidence; widen `unallocated` |
| Plan breaks budget/guardrail | Repair pass with violation list (max 2), then fallback |
| API rate limit/timeouts | Backoff and retry; per-request cache so reruns resume |
| Missing/corrupt media file | Tool returns an explicit "unavailable" result; agent must not invent details |

## Observability
Every case writes a trace (prompt version, model, tokens, tool calls, results, final plan, validator verdict) to `code/traces/`. Scored traces must ship inside `code.zip`; the evaluator, `usage_report.md` and the interview all rely on them.
