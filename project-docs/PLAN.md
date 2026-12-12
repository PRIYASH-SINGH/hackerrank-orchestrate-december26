# PLAN.md — Campaign Budget Agent (HackerRank Orchestrate Dec-26: "Are the Campaigns Working?")

> v2. Rewritten after reading the real repo README. If this file conflicts with `problem_statement.md`, the problem statement wins. If it conflicts with `PROJECT_CONTEXT.md`, tell the user and ask.
> Read order: `PROJECT_CONTEXT.md` -> `AGENTS.md` -> `problem_statement.md` -> `dataset/output_json.md` -> this file -> `PRD.md`, `ARCHITECTURE.md`, `TASKS.md`, `DECISIONS.md`.

## 0. Operating rules for you (the coding agent)

1. **One phase at a time.** End each phase with: (a) summary in <10 lines, (b) the exact verification command, (c) ticked boxes in `TASKS.md`, (d) a git commit, (e) **STOP and wait for the user's go-ahead.**
2. **`problem_statement.md` and `dataset/output_json.md` are the source of truth** for schema, enums and JSON shapes. Never guess them.
3. **Never overwrite the repo's `AGENTS.md`.** It defines the per-turn `log.txt` logging that is a submission file. Append our "Project Rules" below the original content and follow its logging format on every turn.
4. **No hardcoded labels, case IDs, campaign IDs, client names, or file-specific answers.**
5. **LLM reasons; code verifies.** No regex/if-else decision engine. Deterministic code is for data access, statistics, validation and evals.
6. **`as_of` is a wall.** The data layer must make it impossible for any tool to return evidence dated after a request's `as_of`. Enforce it in code, not in the prompt.
7. **The user must be able to explain every file in a 30-minute interview.** Small modules, plain names, a 2-line docstring per module on *why it exists*.
8. Secrets only from environment variables. Never commit keys.
9. Log every defensible choice in `DECISIONS.md` as you make it.

## 1. Goal

For each of the **500** rows in `dataset/marketing_requests.csv`, produce one plan row in root `output.csv` with exactly these columns, in this order:

`case_id, allocations_json, unallocated_budget_usd, decision_metrics_json, creative_recommendations_json, comparisons_json, evidence_refs_json, rationale`

JSON columns hold arrays of objects; `[]` = empty, `null` = pending/undefined, `0` = measured zero.

Also deliver an **evaluator** that reviews the agent's full scored run (how it retrieved evidence, reasoned, decided) and writes `evaluation/evaluation.md` and `evaluation/usage_report.md` inside `code.zip`.

## 2. Problem model (confirm every line in Phase 0)

- 30 campaigns (briefs in `dataset/campaign_briefs/`); each request has a `case_id`, a `campaign_id`, a decision date / reporting cutoff (`as_of`), a budget, and metric rules.
- Requests live in `dataset/marketing_requests.csv` (and `sample_marketing_requests.csv`), briefs are Markdown in `dataset/campaign_briefs/`, and evidence tables live in **SQLite files**: ads + media, case scopes (markets, audiences, placements, eligibility, caps), delivery, outcome funnels, secondary-metric reports with observation windows, ad-specific limits, completed A/B tests, video segment metrics.
- Metrics are synthetic.

Likely traps (infer, then verify in the data):

| Trap | Agent must |
|---|---|
| Evidence after `as_of` | Never use it (hard-filter in the data layer) |
| Secondary metric not yet observed / window incomplete | Treat as pending (`null`), not as zero; hold budget back |
| Ineligible ad, placement, market, audience | Never allocate to it |
| Scope caps and ad-specific spend/fulfillment limits | Respect them; surface the binding limit |
| Engagement leader != objective leader | Optimize the client's stated objective, protect the secondary limit |
| Small samples / non-comparable A/B arms | Say what the evidence supports; otherwise propose a future test |
| Competitor ads in the catalog | Use as context only; never fund them |
| Budget arithmetic | allocations + unallocated == request budget, exactly |
| Creative matters (copy/image/video) | Inspect assets when they could change the recommendation; use video segment metrics where present |

## 3. Phases

### Phase 0 — Recon (NO code)
- Read the docs in the order above. Open every SQLite file and list tables, columns, types, row counts, keys/joins, null rates, date ranges.
- Read `marketing_requests.csv` and `sample_marketing_requests.csv`. Compare `sample_output.csv` plans to the evidence to reverse-engineer what a "good" plan looks like.
- Write `docs/DATA_NOTES.md`: schemas, join map (`case_id` vs `campaign_id`), `as_of` semantics, metric definitions, output columns + JSON shapes copied verbatim from `output_json.md`, open questions.
- **Gate:** user confirms.

### Phase 1 — Skeleton, data layer, schema
- Python 3.11+, venv, `requirements.txt`, layout in section 4 (`code/store/` for data access).
- Read-only SQLite access layer (`code/store/`) with inclusive `<= as_of` enforcement and multi-snapshot replacement. Pydantic models for brief, request, plan.
- `schema.py`: output columns + JSON shapes from `output_json.md`; `validate_row()`.
- Config via env (`MODEL_NAME`, API key, temperature default 0.1, tool-call cap, concurrency).
- **Gate:** `python3 code/main.py --dry-run` loads everything and prints counts; a unit test proves no row with `reported_on > as_of` (or `delivery_date > as_of`) is ever returned; a deterministic D11 sample-reproduction test recomputes every verifiable numeric field of the 37 `sample_output.csv` rows; repo-level `.gitignore` covers `.env`, venvs, caches, `log.txt`, and submission zips.

### Phase 2 — Tools
Each returns JSON with an `evidence_id` that can be cited in `evidence_refs_json`.
- `get_brief(campaign_id)`, `get_request_context(case_id)` (budget, metric rules, as_of, scope)
- `get_scope(case_id)` (eligible markets/audiences/placements, caps)
- `query_delivery`, `query_outcomes`, `query_secondary` (with windows and denominators, pending flags)
- `get_ad_limits(scope_id, ad_id)` (returns both active `effective_on <= as_of` and announced-upcoming `reported_on <= as_of < effective_on` limits)
- `get_ab_results(...)` (completed comparisons only) and `compare_arms(...)` (diff, interval, sample sizes, comparability and confounders)
- `inspect_creative(ad_id, question)` (VLM/LLM over local media + copy)
- `get_video_segments(ad_id)` where available
- `propose_test(...)`
- Unit tests per tool. **Gate:** `pytest code/tests/tools` passes; user sees one sample output per tool.

### Phase 3 — Agent loop
- LLM with tool calling; prompts in `code/prompts/` (versioned files).
- Evidence ledger: every tool call/result stored with `evidence_id`.
- Required-evidence checklist before deciding: request context + scope; objective and secondary metric for every ad considered; pending/window status of secondary metric; limits; creative inspected when it could change the call; every comparison claim backed by `compare_arms` or marked unsupported.
- Tool-call cap with graceful fallback (decide on current evidence; widen `unallocated`).
- **Gate:** run 3 sample requests, print full traces, user reviews reasoning.

### Phase 4 — Plan, validation, rendering
- Agent returns a structured plan; deterministic **validator** only checks: eligibility, caps/limits, budget reconciliation to the cent, secondary-limit support, JSON shapes/enums, every claim cites an evidence id that exists in the ledger and has date `<= as_of`.
- Violations go back to the agent for repair (max 2), else safe fallback (fund less, leave more unallocated).
- Render to the 8 columns.
- **Gate:** all 37 sample requests run; 0 schema violations; compare to `sample_output.csv`.

### Phase 5 — Evaluator (graded deliverable)
See section 5. **Gate:** one command writes `evaluation/evaluation.md` and `evaluation/usage_report.md`.

### Phase 6 — Full scored run (500 cases)
- Resumable per-case cache, concurrency limit, retries with backoff, per-case timeout, token/cost tracking, never crash the batch on one bad case.
- Write root `output.csv`; re-validate; row count must be exactly 500.

### Phase 7 — Hardening and packaging
- Compare >= 2 models on the sample set (accuracy, cost, latency). Ablate `compare_arms` and the validator.
- Failure analysis of the 5 worst cases.
- Solution README inside `code/` (setup, run commands for `output.csv` and the evaluator, how comparisons are used, how the evaluator reviews decisions, nondeterminism notes).
- Package per `SUBMISSION.md`; run the README's packaging command; move any older `code.zip` aside first.

## 4. Repo layout

```
code/
  main.py                  # python3 code/main.py -> ../output.csv
  README.md                # solution README (required in code.zip)
  requirements.txt  .env.example
  config.py  schema.py
  store/                   # sqlite access, as_of enforcement, models (NOT data/)
  tools/                   # one file per tool
  agent/                   # loop.py, ledger.py, plan.py
  prompts/
  evaluation/
    run.py  checks_hard.py  checks_evidence.py  judge.py  adversarial.py
    evaluation.md  usage_report.md       # generated
  traces/                  # scored agent traces (required in code.zip)
  tests/
docs/DATA_NOTES.md
project-docs/              # PLAN, PRD, ARCHITECTURE, TASKS, DECISIONS, PROJECT_CONTEXT
AGENTS.md  log.txt  output.csv
```

## 5. Evaluation spec

Evaluate the **whole run**, not only the final CSV.

1. **Hard constraints (deterministic, target 100%)**: 8 columns in order; 500 unique `case_id`; JSON shapes valid; only eligible ads/scopes/placements; caps and ad limits respected; allocations + unallocated == budget.
2. **Temporal integrity**: no cited evidence dated after `as_of` (check ledger and `evidence_refs_json`).
3. **Evidence retrieval (trace check)**: checklist coverage per case (see Phase 3).
4. **Grounding**: every number in `decision_metrics_json` and the rationale matches a ledger result; every citation resolves.
5. **Comparison validity (LLM judge + rubric)**: are claims supported by completed, comparable A/B results? Is a test proposed when they are not? Hand-check 10 verdicts and report judge/human agreement.
6. **Decision quality on the 37 samples**: compare to `sample_output.csv` per field. Only 37 labels exist, so treat them as dev data, report that honestly, and do not claim a holdout.
7. **Adversarial / metamorphic tests**: push an ad over its cap, mark the secondary metric pending, shrink a sample, make an ad ineligible, move `as_of` earlier -> plan must change in the right direction.
8. **`usage_report.md`**: model(s), prompt version, tokens, cost, latency, tool calls per case, retries/failures.

## 6. Definition of done / submission checklist

- [ ] root `output.csv`: exactly 500 rows, exact columns/order
- [ ] Hard-constraint and temporal-integrity evals: 100%
- [ ] `python3 code/main.py` and the evaluator reproduce results from a clean clone using `code/README.md`
- [ ] No hardcoded IDs/labels (grep `code/`)
- [ ] `code.zip` built per README command: contains `evaluation/evaluation.md`, `evaluation/usage_report.md`, scored traces, solution README, prompts, requirements, config template; excludes venv, node_modules, caches, `dataset/` (keep `code/store/`!)
- [ ] `log.txt` append-only, in the required format; `agent-trace.zip` exported per `agent_trace_instructions.md`; `chat_transcript.zip` = `log.txt` + `agent-trace.zip`
- [ ] Upload 3 files (code.zip, output.csv, chat_transcript.zip); complete the AI interview before its deadline
- [ ] User can explain the architecture, every tool, the evaluator, and 3 tradeoffs

## 7. Suggested timeboxes (24h)

P0 1h · P1 1.5h · P2 3h · P3 3h · P4 2h · P5 3.5h · P6 2h (500 cases: budget API time and cost) · P7 3h · buffer/submit 5h. If behind, cut: second-model comparison -> ablations -> `propose_test` sophistication. Never cut: `as_of` enforcement, validator, evaluator, logging/traces packaging.
