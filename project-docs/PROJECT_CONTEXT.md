# PROJECT_CONTEXT.md — Full handoff for any AI working on this project

> Purpose: if you are an AI that has never seen this project, this file plus the files it points to is everything you need. Read it fully, then follow section 12.
> Evidence labels: **[README]** = read from the repo README. **[Plan]** = our own design decision, changeable. **[Unverified]** = not yet confirmed; check in Phase 0. `problem_statement.md` outranks everything here.

## 1. Summary

HackerRank Orchestrate (December 2026 edition, "Are the Campaigns Working?") is a 24-hour hackathon. We build an **AI agent** that tells a marketing agency where to spend clients' remaining campaign budgets, and an **evaluator** that reviews the agent's whole run. The agent outputs 500 plans (one per request) to `output.csv`. After submission there is a 30-minute AI interview (camera on) in which an AI interviewer reads our submission and asks about our approach, decisions and AI usage. Results are announced December 15, 2026. [README + task brief]

## 2. The owner

- 3rd-year B.Tech CS student; primary language is Java, so Python code must be simple and explainable. He must defend every design choice in the interview.
- Collaboration style: wants one step at a time (do a step, wait for his response), concise answers unless he asks for depth, and direct pushback instead of flattery.
- Builds with Google Antigravity; this repo is a fork at `https://github.com/PRIYASH-SINGH/hackerrank-orchestrate-december26` (upstream: `interviewstreet/hackerrank-orchestrate-december26`). [README]

## 3. The task [README]

Across 30 client campaigns, decide **which ads to fund, where to run them, and how much to spend**, using each client's goal, the metric they must protect, and only the evidence available at the decision date (`as_of`). Inspect copy, image or video when it could change the recommendation. Use completed A/B comparisons to explain what the evidence supports, or propose a future test when more evidence is needed. Leave unsupported spend unallocated and say what would change the plan.

## 4. Repo layout [README]

```
code/                         # our agent + evaluator go here (Python starter files provided; any language allowed)
dataset/                      # all inputs (see section 5)
AGENTS.md                     # rules for AI coding tools + per-turn log.txt logging format. DO NOT REPLACE.
README.md  SUBMISSION.md  agent_trace_instructions.md  problem_statement.md
```

Our additions: `project-docs/` (planning docs), `docs/DATA_NOTES.md` (Phase 0 output), `log.txt` (beside `AGENTS.md`, append-only), root `output.csv`.

## 5. Dataset [README]

Figures are synthetic. Each request is a separate client decision. Use `case_id` to find that request's evidence and `campaign_id` to find the shared brief.

| Path | Contents |
|---|---|
| `dataset/marketing_requests.csv` | 500 scored requests: decision dates, budgets, metric rules |
| `dataset/sample_marketing_requests.csv` | 37 sample requests |
| `dataset/sample_output.csv` | 37 worked plans, matched to samples by `case_id` |
| `dataset/campaign_briefs/` | goals, audiences, success criteria, budgets, deadlines for 30 campaigns |
| `dataset/ads.sqlite` | client and competitor ad copy, CTA labels, media paths |
| `dataset/media/` | creative assets referenced by the catalog |
| `dataset/case_scopes.sqlite` | markets, audiences, placements, eligibility, scope caps |
| `dataset/delivery_report.sqlite` | ads that ran, delivery dates, impressions, engagement, spend |
| `dataset/outcome_reports.sqlite` | funnel counts and qualifying outcomes by reporting date |
| `dataset/secondary_reports.sqlite` | secondary-metric counts, denominators, observation windows |
| `dataset/ad_limits.sqlite` | ad-specific spending and fulfillment limits |
| `dataset/ab_tests.sqlite` | completed A/B comparisons and deliveries assigned to each arm |
| `dataset/video_segment_metrics.sqlite` | playback and CTA engagement by timestamp range for selected videos |
| `dataset/output.csv` | blank submission template (header only) |
| `dataset/output_json.md` | field guide for the JSON columns (**read it**) |

## 6. Output contract [README]

Root `output.csv`, exactly 500 data rows (one per scored `case_id`), these columns in this order:

```
case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
```

Each `_json` column is a JSON array of objects. `[]` = empty array, `null` = pending or undefined value, `0` = measured zero. Exact object shapes and enums: `dataset/output_json.md` and `problem_statement.md`. [Unverified: shapes not yet read.]

## 7. How we are scored [README]

- Plans use **eligible** ads and placements; reconcile to the request budget; support the client's objective and **secondary limit**.
- Metrics, creative recommendations, comparison findings or test proposals, citations and rationale must **follow from the evidence available by `as_of`**.
- The evaluator must review how the agent retrieved evidence, reasoned about results, and reached its decision.
- From earlier editions (not confirmed for December) [Unverified]: scoring also weighed agent design, the AI interview, output accuracy and AI fluency from the chat transcript.

## 8. Required deliverables [README]

| File | Contents |
|---|---|
| `code.zip` | contents of `code/`: runnable agent, evaluator, tools, prompts, requirements, config template, solution README, **scored agent traces**, `evaluation/evaluation.md`, `evaluation/usage_report.md`. Excludes venv, node_modules, caches, local data. Build with the README command from the repo root. |
| `output.csv` | the 500 plans |
| `chat_transcript.zip` | `log.txt` + `agent-trace.zip` (exported coding-agent sessions, per `agent_trace_instructions.md`) |

Solution README must explain: setup, commands to reproduce `output.csv` and evaluator results, how the agent uses comparisons, how the evaluator reviews decisions, and any nondeterminism. Run command for the starter: `python3 code/main.py`.

`log.txt` format: per turn `User Prompt`, `Agent Response Summary`, `Actions`, `Context`; mark summaries, omissions, redactions. Exact rules are in `AGENTS.md` ("Development transcript"). Submission can be uploaded on the challenge page or via the Orchestrate MCP; see `SUBMISSION.md`.

## 9. Hard rules

1. No hardcoded test labels, case/campaign IDs, or file-specific answers.
2. Must read the provided data files and local media; must include an evaluation workflow.
3. Avoid purely deterministic or regex solutions; the task wants LLM/VLM reasoning. [task brief]
4. Never use evidence dated after `as_of`. Enforce this in the data layer.
5. Never overwrite the shipped `AGENTS.md`; always keep `log.txt` current.
6. Secrets only via environment variables.

## 10. Design [Plan]

- **Hybrid**: an LLM agent with tool calling does the reasoning; deterministic code fetches data, computes statistics, validates and evaluates. The validator never picks winners; it only rejects invalid plans (eligibility, caps, budget to the cent, JSON shape, citations).
- **Tools** over the SQLite files: brief/request context, scope, delivery, outcomes, secondary metrics (with window and pending flags), ad limits, A/B results and a comparison helper (difference, interval, sample sizes, comparability), creative inspection (VLM), video segments, test proposal.
- **Evidence ledger**: each tool result gets an `evidence_id`; the plan cites these in `evidence_refs_json`; the evaluator re-checks numbers and dates against the ledger.
- **Fail safe**: thin or pending evidence means fund less and leave more unallocated.
- **Evaluator**: hard-constraint checks, temporal-integrity checks, trace/evidence-coverage checks, grounding checks, LLM judge for comparison validity, comparison to the 37 sample plans (dev data only), adversarial perturbation tests, plus a usage/cost report.
- Language: Python 3.11+. Details and phases: `project-docs/PLAN.md`.

## 11. Known risks and traps [Unverified until Phase 0]

Evidence after `as_of`; secondary metric still inside its observation window (pending, not zero); ineligible ads/placements; scope caps and per-ad limits; engagement leader differing from objective leader; non-comparable A/B arms and small samples; competitor ads in the catalog; exact budget reconciliation; creative details that change the recommendation; 500 cases means cost, latency and retries matter.

## 12. Status and what to do next

- Done: repo forked; planning docs written (PLAN v2, PRD, ARCHITECTURE, TASKS, DECISIONS, AGENTS additions).
- **Current phase: 0 (recon, no code).** Read in this order: this file -> `AGENTS.md` -> `problem_statement.md` -> `dataset/output_json.md` -> `SUBMISSION.md` -> `agent_trace_instructions.md` -> `project-docs/PLAN.md`. Then inspect all SQLite files and the CSVs and write `docs/DATA_NOTES.md`. Stop and wait for the owner.

## 13. Open questions (resolve in Phase 0 or ask the owner)

- Exact JSON object shapes, enums and required fields per JSON column.
- Meaning of `as_of`, the "reporting cutoff", and the metric rules in each request.
- How eligibility and scope caps combine with ad-specific limits.
- How secondary-metric observation windows determine "pending".
- What the sample plans reveal about expected allocation, comparison and creative-recommendation behavior.
- Which LLM/VLM provider and API keys the owner has for the runtime agent, and any budget cap (500 cases).
- Whether any rules for the AI Interview or usage reporting appear in `SUBMISSION.md`.

## 14. Document map

`project-docs/PLAN.md` phases and eval spec · `PRD.md` requirements and acceptance · `ARCHITECTURE.md` components and contracts · `TASKS.md` live checklist · `DECISIONS.md` decision log (interview cheat sheet) · `AGENTS.md` project rules (appended to the shipped file) · `docs/DATA_NOTES.md` (to be created in Phase 0).
