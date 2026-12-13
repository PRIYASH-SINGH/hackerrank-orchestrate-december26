# TASKS.md

> The coding agent updates this after every task. Status: `[ ]` todo, `[~]` in progress, `[x]` done and verified.
> Rule: one phase at a time. After each phase, stop and wait for the user.

## Current phase: 4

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

## Phase 3 — Agent core, validator, repair loop, and 37-sample dev benchmark
- [x] System prompts (`code/prompts/planner_v1.txt`, `d10_extractor_v1.txt`, `repair_v1.txt`)
- [x] Deterministic Evidence Packer (`code/agent/packer.py`) + D10 extractor + `TraceLedger`
- [x] Single-pass structured-JSON planner + 2-pass repair loop (`code/agent/planner.py`)
- [x] Deterministic Hard-Constraint Validator + safe fallback (`code/agent/validator.py`)
- [x] CLI `--prewarm-media`, `--samples`, `--case-id`, `--scored` + checkpointing (`code/main.py`)
- [x] Dev-only 37-sample benchmark (`code/evaluation/sample_benchmark.py`): 37/37 hard-pass, 34/37 exact allocs

## Phase 4 — Hardening, Pre-Flight Checks, and Full Evaluator
- [x] Diagnosed `case_17` (per-scope `ad_limit` isolation) + hardened `planner_v2.txt` & `packer.py` (marginal efficiency ordering, cap waterfalling, mandatory `comparisons_json`/`creative_recommendations_json` checklist) -> 35/37 exact allocs, 6/7 comparisons, 7/7 creative recs
- [x] Separated trace dirs (`code/traces/samples/` vs `code/traces/scored/`)
- [x] 5-sample `gemini-3.1-flash-lite` parity check (5/5 hard-ok, 5/5 exact allocs)
- [x] Verified all 16/16 scored D10 free-text contribution extractions (`active_ad_limits` + `question`)
- [x] Built full Evaluator (`checks_hard.py`, `adversarial.py`, `judge.py`, `evaluator.py`, `main.py`, `judge_v1.txt`) + mocked unit tests (`20/20` passing)
- [x] Ran Evaluator on 37 samples: 37/37 hard/temporal/grounding, 3/3 adversarial, 11/12 Gemma 4 judge -> wrote `evaluation.md` & `usage_report.md`

## Phase 5 — Full 500-case Scored Run, Scored Eval, & Packaging (In Progress: 5B Done)
- [x] Phase 5A pre-flight: pushed `7fce73e`; audited 37 `planner_v2` traces; added strong->workhorse overflow (`D17`); defaulted bare `python3 code/main.py` to `--scored`; `planner_v2.txt` frozen; 0 hardcoding/evaluation-import hits; 23/23 mocked tests passing
- [x] Phase 5A 25-case scored canary (`--scored --limit 25`): 25/25 `checks_hard` pass, 0 fallbacks, 4.97s/case
- [x] Phase 5B: run `--scored` across remaining 475/500 requests -> root `output.csv` (500 rows) & backfilled 3 early canary D10 trace payloads (`500/500` standalone `checks_hard` pass)
- [x] Run Evaluator (`--scored --judge-limit 40`) -> final `evaluation.md` & `usage_report.md` (with canary/resumed reconciliation & dev-set/indicative labels)
- [x] Failure analysis on 3 Gemma 4 fails (`case_535`, `case_54`, `case_63`) & authored `code/README.md`
- [x] Phase 5B-fix: indivisible-block validator/packer fix (`10/500` targeted rerun, `<=25` gate, `490` byte-identical, `500/500` hard/temporal/grounding, `39/40` Gemma 4 indicative judge pass; `D18` logged)
- [x] Packaging Step 1/3: honest judge timeline/scope disclosures in `evaluation.md` & `code/README.md`, built & verified `code.zip`, and 0-hit secret scan (including full git history)
- [ ] Packaging Step 2–3/3: export agent traces (`agent-trace.zip`), package `chat_transcript.zip`, and verify submission artifacts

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
