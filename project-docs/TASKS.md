# TASKS.md

> The coding agent updates this after every task. Status: `[ ]` todo, `[~]` in progress, `[x]` done and verified.
> Rule: one phase at a time. After each phase, stop and wait for the user.

## Current phase: 2

## Phase 0 — Recon (no code)
- [x] Read `PROJECT_CONTEXT.md`, `AGENTS.md`, `problem_statement.md`, `dataset/output_json.md`, `SUBMISSION.md`, `agent_trace_instructions.md`
- [x] Inspect every SQLite file (tables, columns, joins, nulls, date ranges), both request CSVs, `campaign_briefs/`, `media/`
- [x] Compare `sample_output.csv` plans against the evidence
- [x] Write `docs/DATA_NOTES.md` (schemas, joins, nulls, date ranges, exact output columns/enums)
- [x] List open questions
- [x] User confirms notes

## Phase 1 — Skeleton and data layer
- [x] Project layout, venv, `requirements.txt`, `.gitignore`
- [x] `code/store/` SQLite access layer with inclusive `<= as_of` enforced + multi-snapshot replacement + test proving no later row is returned
- [x] Pydantic models + D11 37-sample numeric reproduction test
- [x] `schema.py` + `validate_output_row()`
- [x] `config.py` (env-based) + `.env.example`
- [x] `--dry-run` prints data counts

## Phase 2 — Tools
- [x] `code/llm/` client (Google GenAI SDK, structured JSON, root `.cache/` cache, Pacific-date quota manager, tier fallback)
- [x] `get_brief` / `get_request_context` / `get_scope`
- [x] `query_delivery` / `query_outcomes` / `query_secondary`
- [x] `get_ad_limits`
- [x] `get_ab_results` / `compare_arms`
- [x] `inspect_creative` / `get_video_segments`
- [x] `propose_test`
- [x] Tool unit tests pass (14/14 mocked) + 4-call live API capability probe passes

## Phase 3 — Agent loop
- [ ] System prompt file (versioned)
- [ ] Tool-calling loop + ledger
- [ ] Required-evidence checklist
- [ ] Tool-call cap + fallback
- [ ] One request traced end to end

## Phase 4 — Decision and validation
- [ ] Structured plan model
- [ ] Validator (eligibility, caps/limits, budget to the cent, schema, citations, as_of)
- [ ] Repair pass + safe fallback
- [ ] Render to `output.csv` columns

## Phase 5 — Evaluator
- [ ] Hard-constraint checks
- [ ] Evidence-coverage and grounding checks
- [ ] LLM judge for comparison validity (+ 10 hand-checked verdicts)
- [ ] Labeled-row accuracy with dev/holdout split
- [ ] Adversarial tests (guardrail breach, immature data, tiny sample, metric swap)
- [ ] One command writes `evaluation/evaluation.md` and `evaluation/usage_report.md`
- [ ] Temporal-integrity check (no evidence after `as_of`)

## Phase 6 — Full run
- [ ] Resumable run over all 500 cases (cache, concurrency limit, retries, cost tracking)
- [ ] Root `output.csv` re-validated, exactly 500 rows

## Phase 7 — Hardening and docs
- [ ] Model comparison (>= 2 models) with cost/latency
- [ ] Ablations
- [ ] Failure analysis of 5 worst cases
- [ ] Solution README in `code/`, final `DECISIONS.md`
- [ ] `code.zip`, `chat_transcript.zip` (log.txt + agent-trace.zip) per `SUBMISSION.md`
- [ ] Packaging checklist from `PLAN.md` section 6

## Blockers / notes
-
