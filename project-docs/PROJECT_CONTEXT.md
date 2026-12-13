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

## 11. Known risks and traps [Confirmed in Phase 0; see docs/DATA_NOTES.md]

Evidence after `as_of`; secondary metric still inside its observation window (pending, not zero); ineligible ads/placements; scope caps and per-ad limits; engagement leader differing from objective leader; non-comparable A/B arms and small samples; competitor ads in the catalog; exact budget reconciliation; creative details that change the recommendation; 500 cases means cost, latency and retries matter.

## 12. Status (updated after Phase 5B 500-Case Scored Run & Evaluation)

- **Phases 0–4, 5A Canary, and 5B (500-case run + audit + evaluation) are COMPLETE.** (`planner_v2.txt` frozen per `D17`).
- **5B Scored Output**: `output.csv` (`500` rows, `500/500` header/case_id/hard/temporal/grounding pass, `0` fallbacks). Full 500 traces = `529` live calls (`25` canary `29` calls + `475` resumed `500` calls), `25` repairs, `4` strong escalations, `2,432,736` tokens.
- **5B Evaluator**: `code/evaluation/evaluation.md` & `usage_report.md` updated (`3/3` adversarial PASS; Gemma 4 `gemma-4-31b-it` indicative judge `37/40` PASS across all 25 repaired + 15 stratified cases).
- **Next**: Packaging Steps 2–3/3 — export coding-agent traces (`agent-trace.zip`), build `chat_transcript.zip`, and final submission verification.
- **Packaging Step 1/3**: Added full judge timeline (`37/40 -> 30/40 -> 39/40`) and indivisible-block spec-only scope disclosures to `evaluation.md` & `code/README.md`, built `code.zip` cleanly (`500` scored traces, excluded caches/`.env`/samples), and passed full secret scan (`0` hits across `code.zip`, working tree, traces, `output.csv`, `log.txt`, and `git log -p --all`).
- **Phase 5B-fix (D18)**: Added indivisible-block validator checks & `packer.py` `block_projected_outcomes` (`planner_v2.txt` frozen; dropped `(b)` after narrowed predicates hit `27–463 > 25`). Re-ran only the `10` block cases (`10` calls, `0` repairs, `0` fallbacks; all `10/10` improved; `490` unaffected rows byte-identical). Verified `24/24` pytest, `0` hardcoding hits, `500/500` deterministic checks, `3/3` adversarial, and `39/40` indicative Gemma 4 pass (`case_535` + `4` sibling forward-cap cases documented as known limitation).
- Read order for a new AI: this file -> `AGENTS.md` -> `docs/DATA_NOTES.md` -> `problem_statement.md` -> `dataset/output_json.md` -> `project-docs/PLAN.md` -> `TASKS.md` -> `DECISIONS.md`. Then confirm to the owner what you understood and stop.

### Phase 0 findings (details in `docs/DATA_NOTES.md`)
- Data verified: 500 scored requests, 37 sample requests/outputs, 30 briefs (`.md`), 88 media files (60 `.jpg`, 28 `.mp4`; 6 carousels delimited by `\n`; 8 text-only ads), 8 SQLite tables, 0 orphan foreign keys. 45 `case_scopes` rows with `case_id IS NULL` are peer scopes.
- `marketing_requests.csv` is a CSV; briefs are Markdown; evidence tables are SQLite.
- **Future rows exist and must be filtered:** `reported_on > as_of` appears in `outcome_reports` (54), `secondary_reports` (71) and `ad_limits` (116).
- **Multi-snapshot replacement:** `outcome_reports` (167 pairs) and `secondary_reports` (76 pairs): the latest snapshot with `reported_on <= as_of` per key is the one that counts.
- **Pending, never zero:** `count IS NULL` / `numerator IS NULL` means pending (with `settles_on`).
- 16 scored `net_value` rows put per-ad contribution terms in the free-text `question` field.
- From 5 sample walkthroughs (`case_01, 02, 03, 12, 32`): inclusive `<= as_of` cutoff; eligibility at `scope_id` level (`eligible=1`; `max_spend_usd=0.0` means an ended buy); ranking by `net_value / spend_usd`; confounder detection in `ab_tests`. **Only 5 samples support these; Phase 1 must prove them against all 37 (see below).**

### Corrections to apply to PLAN.md (problem_statement.md wins)
1. The `as_of` cutoff is **inclusive** (`<= as_of`), not "strictly predates".
2. `ad_limits` is keyed by `(scope_id, ad_id)` with `reported_on` / `effective_on`; the tool is `get_ad_limits(scope_id, ad_id)`, not `get_ad_limits(ad_id)`.
3. "SQLite, not CSV" applies to evidence tables only; requests are CSV, briefs are Markdown.
4. Rename the planned Python package `code/data/` to **`code/store/`**: the submission rule excludes a `data/` corpus, and a zip pattern could drop a package with that name. `dataset/` and local caches stay excluded; everything else in `code/` ships.

## 13. Decisions after Phase 0 (record each in DECISIONS.md; verify against `problem_statement.md`)

- **D8 — ad limits:** tools return both *active* limits (`effective_on <= as_of`) and *announced-upcoming* limits (`reported_on <= as_of < effective_on`), clearly labeled. Which ones bind a given allocation is decided by the request's spend period / `decision_deadline` as defined in `problem_statement.md`. Do not guess; read it and cite the passage in DECISIONS.md.
- **D9 — NULL with `settles_on <= as_of`:** resolve by running SQL, not by asking: check whether a newer snapshot with `reported_on <= as_of` always supersedes. If any remain NULL at `as_of`, treat as pending (never 0).
- **D10 — `net_value` formula:** take the definition from `problem_statement.md` / `output_json.md`. Then **empirically confirm** by reproducing the numeric fields of all 37 `sample_output.csv` rows, including the 10 rows with `incentive_cost_usd`. Pick whichever reading (per qualifying outcome vs per funnel event) reproduces the samples exactly. For the 16 rows with contribution terms in `question`, extract terms with the LLM into a validated schema (no regex engine), then check them against samples where available.
- **D11 — sample reproduction test:** before any agent code is trusted, a deterministic test must recompute every verifiable numeric field of the 37 sample plans from the data. This is the guard against Phase 0 conclusions that were inferred from only 5 samples.
- **D12 — LLM provider:** Gemini API key from Google AI Studio is the working choice (needs image/video input, JSON output, tool calling). Provider and model are env vars (`MODEL_NAME`, `API_KEY`, optional `BASE_URL`) so it can be swapped. The owner must read the real free-tier limits from the AI Studio rate-limit page and report them; they are unverified. Budget **<= ~3 LLM calls per case** (one reasoning call, one creative-inspection call only when needed, one repair call). Evidence retrieval is deterministic code. The evaluator's LLM judge runs on a sample of cases (about 30–50), not all 500. `.env` is gitignored: the fork is public.

## 14. Next step: Phase 1 (only after the owner says go)

Skeleton, `store/` SQLite layer with `as_of` enforced (inclusive) and multi-snapshot replacement, pydantic models, `schema.py` from `output_json.md`, env config, `--dry-run`. Extra gates: (a) a test proving no row with `reported_on > as_of` is ever returned; (b) the D11 sample-reproduction test; (c) the repo-level `.gitignore` covers `.env`, venvs, caches. Commit and STOP.

## 14b. Still open (needs the owner)
- Real free-tier limits for the chosen Gemini model(s).
- Whether the owner wants a different provider if the quota is too low for 500 cases.

## 15. Document map

`docs/DATA_NOTES.md` Phase 0 findings (source of truth for data semantics) · `project-docs/PLAN.md` phases and eval spec · `PRD.md` requirements and acceptance · `ARCHITECTURE.md` components and contracts · `TASKS.md` live checklist · `DECISIONS.md` decision log (interview cheat sheet) · `AGENTS.md` project rules (appended to the shipped file) · `docs/DATA_NOTES.md` (to be created in Phase 0).
