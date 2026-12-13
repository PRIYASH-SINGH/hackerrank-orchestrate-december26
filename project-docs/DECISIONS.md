# DECISIONS.md

> Log every non-obvious choice in 3-5 lines. This file is your cheat sheet for the AI interview: each entry answers "why did you do it this way?"
> Format: **Decision / Why / Alternatives rejected / Risk / Status**

## D1 — Language: Python
- **Why:** pandas, pydantic, pytest and LLM SDKs are the path of least resistance; the user understands the code well enough to defend it.
- **Alternatives rejected:** Java (more boilerplate for data work and eval tooling under a 24h limit).
- **Risk:** user is newer to Python; mitigated by simple code and docstrings.
- **Status:** proposed — user to confirm.

## D2 — Hybrid design: LLM reasons, code verifies
- **Why:** the task rewards reasoning over messy evidence, but budget and guardrail limits are hard constraints that must never be violated.
- **Alternatives rejected:** pure rules/regex engine (brittle, scores lower per the task statement); pure LLM with no validator (unsafe on constraints).
- **Risk:** repair loop may add latency; capped at 2 passes.
- **Status:** proposed.

## D3 — Evidence ledger with `evidence_id`
- **Why:** makes every claim checkable, which the evaluator and the interviewer can both inspect.
- **Alternatives rejected:** free-text rationale with no citations.
- **Risk:** more plumbing; worth it.
- **Status:** proposed.

## D4 — Fail safe: unsupported spend stays unallocated
- **Why:** the brief explicitly asks for it; wrong spending is worse than idle budget.
- **Risk:** too conservative lowers accuracy on labeled rows; tune on dev rows only.
- **Status:** proposed.

## D5 — Dev/holdout split of labeled requests
- **Why:** prevents reporting tuned rows as held-out.
- **Status:** proposed.

## D6 — `as_of` enforced in the data layer, not the prompt
- **Decision:** every SQLite query goes through one access layer that filters by the case's `as_of`; tools cannot see later rows.
- **Why:** scoring checks that plans follow from evidence available by `as_of`. A prompt instruction can be ignored; a code-level filter cannot.
- **Alternatives rejected:** telling the LLM "ignore later data" (unreliable); filtering only in the validator (too late, the agent already reasoned on leaked data).
- **Risk:** the filter must handle each table's date semantics (delivery date vs report date vs observation window); confirm in Phase 0.
- **Status:** proposed.

## D7 — Sample plans are dev data only
- **Decision:** the 37 sample plans are used to understand expected behavior and for dev scoring; we do not claim a holdout.
- **Why:** only 37 labels exist for 500 cases; honest reporting matters in the interview.
- **Status:** proposed.

## D8 — `ad_limits`: return both active and announced-upcoming limits
- **Decision:** `code/store/` and `get_ad_limits(scope_id, ad_id)` filter strictly by `reported_on <= as_of`, and label each row as **active** (`effective_on <= as_of`) vs **announced-upcoming** (`reported_on <= as_of < effective_on`).
- **Why:** `problem_statement.md` ("When to use an A/B comparison", line 32) states: *"Base today’s allocation on the evidence available by `as_of`."* And under "Evaluation" (lines 94–96): *"Did the agent retrieve the relevant brief and records from the correct scope and use the evidence available at the cutoff? ... Does the final plan follow the client's objective and respect eligibility, budget, and the secondary metric limit?"* In `ad_limits.sqlite`, all 68 rows with `reported_on <= as_of < effective_on` also have `effective_on > decision_deadline` (requests ask what spend is usable "before the next operating cutoff"), so applying an upcoming release early would violate the current active limit.
- **Alternatives rejected:** filtering out `effective_on > as_of` completely (hides context on why a cap may reopen later); treating `effective_on > as_of` as active today (over-allocates).
- **Risk:** validator must enforce active limits (`effective_on <= as_of`, latest `reported_on <= as_of` per `(scope_id, ad_id)`), not future releases.
- **Status:** accepted.

## D9 — Multi-snapshot replacement and NULL with `settles_on <= as_of`
- **Decision:** filter `reported_on <= as_of` first, then keep the **latest** snapshot (`ORDER BY reported_on DESC, report_id DESC`) per `(delivery_id, event)` in `outcome_reports` and `(delivery_id, metric)` in `secondary_reports`. Any remaining `NULL` `count`/`numerator` is treated as `pending` (`null`), never `0`.
- **Why:** SQL verification across all 537 cases (`outcome_reports` and `secondary_reports`) showed all 29 `outcome_reports` rows where `count IS NULL AND settles_on <= as_of` are superseded by a newer settled snapshot with `reported_on <= as_of` (and 0 `secondary_reports` rows have `numerator IS NULL AND settles_on <= as_of`).
- **Alternatives rejected:** taking the earliest row or filtering `count IS NOT NULL` before latest-snapshot selection (risks dropping `pending` status or mixing snapshots).
- **Risk:** tie-breaking if two snapshots share the same `reported_on`; resolved deterministically via `report_id DESC` (checked: settled row always has higher `report_id`).
- **Status:** accepted.

## D10 — `net_value` formula and `incentive_cost_usd` handling
- **Decision:** when `outcome_value_usd` is given, `net_value = qualifying_outcomes * outcome_value_usd - spend_usd` (and ranking efficiency across capped scopes is `net_value / spend_usd`). When `incentive_cost_usd` is present (10 scored cases) or per-ad contribution terms appear in `question` (16 scored cases), the LLM extracts per-ad contribution/reservation terms into a validated schema and computes `net_value = projected_qualifying_outcomes * (signed_contribution_per_order - incentive_cost_usd) - reservation_price`, where `projected_qualifying_outcomes = floor(reservation_price * historical_outcomes / historical_spend)`.
- **Why:** reproduced all 270 `decision_metrics_json` entries and 37 budgets across `sample_output.csv` with 0 mismatches (`case_12`, `case_27`), and confirmed the exact incentive formula verbatim from the 10 `incentive_cost_usd` request texts in `marketing_requests.csv`.
- **Alternatives rejected:** subtracting `incentive_cost_usd` per funnel event (contradicts request wording: *"subtract the per-order incentive in this request"*) or regex parsing `question` (violates Rule 3).
- **Risk:** LLM extraction errors on the 16 free-text contribution rows; mitigated by pydantic validation in Phase 4.
- **Status:** accepted.

## D11 — Deterministic 37-sample numeric reproduction gate
- **Decision:** include a deterministic pytest suite (`code/tests/test_sample_reproduction.py`) that recomputes every verifiable numeric field (allocations sum + unallocated == budget, spend, qualifying outcomes, primary metric values/statuses, secondary metric rates/statuses/`meets_limit`) across all 37 `sample_output.csv` rows directly from `code/store/`.
- **Why:** verifies Phase 1 `store/` SQLite loading, inclusive `<= as_of` filtering, multi-snapshot replacement, and metric arithmetic against all 37 ground-truth samples (270 metric entries, 37 budgets) before any agent code runs.
- **Alternatives rejected:** relying only on the 5 manual Phase 0 walkthroughs.
- **Risk:** sample rows are dev data only (D7), so we still never tune rules on them or claim holdout accuracy.
- **Status:** accepted.

## D12 — LLM provider, call budget, and `.env` hygiene
- **Decision:** use Google AI Studio Gemini API (`MODEL_NAME`, `API_KEY`, optional `BASE_URL` via env vars, temperature `0.1`), budgeting `<= ~3` LLM calls per case (reasoning + optional VLM creative inspection + optional repair), with deterministic SQLite retrieval and LLM judge run on a sample (~30–50 cases). Keep `.env` gitignored.
- **Why:** Gemini supports native image/video multimodal inspection, structured JSON, and tool calling while keeping 500-case runtime cost/latency manageable; env vars allow swapping providers cleanly.
- **Alternatives rejected:** calling LLM per SQLite query or running LLM judge on all 500 cases when quota is tight.
- **Risk:** Google AI Studio free-tier RPM/RPD limits (still unverified by owner).
- **Status:** proposed — awaiting owner's verified rate limits.

## D13 — Phase 1 Python dependencies
- **Decision:** keep Phase 1 dependencies minimal: `pydantic>=2.0`, `python-dotenv>=1.0`, `pytest>=8.0` (using Python stdlib `sqlite3`, `csv`, `json`, `pathlib` instead of `pandas`).
- **Why:** `pydantic` enforces strict boundary schemas per `AGENTS.md`; `python-dotenv` loads `.env` config safely; `pytest` runs all unit/reproduction tests. Avoiding heavy data frames keeps code simple, fast, and easy to explain in the interview.
- **Alternatives rejected:** `pandas` / `sqlalchemy` (unnecessary boilerplate for 8 single-table SQLite files and small CSVs).
- **Risk:** none for Phase 1; LLM SDK (`google-genai` or `openai`) will be added in Phase 2/3 and logged separately.
- **Status:** accepted.

## D14 — Deterministic retrieval + ~1 reasoning call per case (no multi-turn tool loop)
- **Decision:** retrieve all mandatory case evidence deterministically in Python via the Phase 2 tools (`evidence_id` + trace recorder on every call), then make ~1 structured-JSON reasoning call per case (with optional VLM `inspect_creative` cached by `(ad_id, model, prompt_hash)` and rare repairs/escalations to the strong tier).
- **Why:** under real Gemini free-tier limits (1,000 RPD workhorse Flash Lite pool, 80 RPD strong tier, 14.4K RPD Gemma 4 judge with 16K TPM), a multi-turn LLM tool-calling loop across 500 cases would exhaust RPD/RPM limits and risk missing mandatory evidence checks. Deterministic pre-retrieval guarantees 100% evidence coverage and temporal integrity (`<= as_of`) while keeping LLM calls at ~1 per case.
- **Alternatives rejected:** open-ended multi-turn tool-calling loop per case (too many RPM/RPD calls and non-deterministic retrieval coverage).
- **Risk:** slightly larger single prompt per case; mitigated by concise formatted evidence packets and caching every LLM call in root `.cache/`.
- **Status:** accepted.

## D15 — Phase 2 dependencies: `google-genai` SDK
- **Decision:** add `google-genai>=1.0` to `code/requirements.txt` as the primary Gemini backend (using native `google.genai.Client` rather than an OpenAI-compatible `BASE_URL`), with `API_KEY` / `GEMINI_API_KEY` loaded from root `.env`.
- **Why:** native `google-genai` supports `response_mime_type` / `response_schema`, `models.list()`, inline `.jpg` bytes/parts, and Files API `.mp4` upload + `ACTIVE` polling (which OpenAI-compat endpoints break).
- **Alternatives rejected:** routing Gemini through an OpenAI-compat `BASE_URL` (breaks native MP4 video and schema support).
- **Risk:** free-tier rate limits; mitigated by a file-backed RPM/TPM/RPD quota manager keyed by `America/Los_Angeles` Pacific date in root `.cache/`.
- **Status:** accepted.

## D16 — Normalized `media_paths` VLM cache & ledger-attached `decision_metrics_json`
- **Decision:** key `inspect_creative` visual cache by normalized `media_paths` (`|model|prompt_hash`) rather than `ad_id` (reducing 213 visual ads to 80 unique assets), and attach `decision_metrics_json` deterministically from `packer.py`'s `candidate_metrics` rather than having the LLM transcribe precomputed numbers.
- **Why:** during the 5-sample smoke test, 3/4 repair calls were caused purely by LLM numeric transcription typos in `decision_metrics_json`; attaching precomputed ledger metrics cut output tokens by ~87% and dropped repair calls to 0 on the 5-sample smoke test (5/37 across all 37 samples).
- **Alternatives rejected:** caching VLM per `ad_id` (213 calls instead of 80) and asking Flash Lite to transcribe 10+ metric dicts per case.
- **Risk:** none on reasoning integrity — the LLM still makes all budget allocation, comparison, creative, citation, and rationale decisions, and `validate_plan` still checks `decision_metrics_json`.
- **Status:** accepted.

## D17 — `planner_v2.txt` freeze, strong-tier overflow, and evaluation disclosure
- **Decision:** freeze `code/prompts/planner_v2.txt` before the 500-case scored run; if the strong tier (`gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3.5-flash`) exhausts RPD during repair #2, overflow back to the Flash-Lite workhorse pool rather than failing; explicitly label the 37-sample benchmark as **dev-set only** and the Gemma 4 judge as **indicative only** in `evaluation.md`.
- **Why:** auditing all 37 `planner_v2` sample traces showed `11/37` (29.7%) needed repair #1 and `6/37` (16.2%, ~81 extrapolated over 500 cases) escalated to repair #2, which exceeds the 60/day (51 remaining) strong-tier RPD. Overflowing to Flash-Lite preserves repair recovery without aborting or forcing premature safe fallback. Freezing `planner_v2.txt` prevents overfitting on dev samples.
- **Alternatives rejected:** aborting or skipping repair #2 when strong-tier RPD hits 0; modifying prompts after inspecting scored cases.
- **Risk:** slightly lower repair success rate on strong-exhausted overflow cases; mitigated by workhorse `gemini-3.1-flash-lite` parity (5/5 exact in Phase 4).
- **Status:** accepted.

## D18 — Phase 5B-fix: Selective indivisible-block enforcement (`<=25` gate) and exclusion of broad forward-cap trigger
- **Decision:** add general indivisible-block hard checks in `code/agent/validator.py` (enforcing at most one complete block and no partial placements) plus `packer.py` `block_projected_outcomes` (`floor(block_quote * outcomes / spend_usd)`) on the `10/500` indivisible-block cases, leaving `planner_v2.txt` frozen; drop the `(b)` forward-cap `packer.py` note after every general input-only `(b)` predicate matched `27–463` cases (`> 25` blast-radius gate), preserving `490/500` byte-identical rows and documenting the `5` forward-cap subtraction failures as a known limitation.
- **Why:** `problem_statement.md` and `37/37` `sample_output.csv` rows confirm `max_spend_usd` and `ad_limits` are forward-only caps. The `10`-case targeted rerun improved all `10/10` block cases cleanly (`0` repairs, `0` fallbacks, `500/500` deterministic pass, `39/40` indicative Gemma 4 pass) while ensuring zero regression on `490` untouched cases.
- **Alternatives rejected:** running `37–463` cases for `(b)` (exceeds the strict `<= 25` blast-radius gate); editing `planner_v2.txt` (would change prompts across all 500 cases).
- **Risk:** `5/500` historical-spend subtraction failures remain in `output.csv`; mitigated by explicit disclosure in `code/evaluation/evaluation.md` and `code/README.md`.
- **Status:** accepted.

## Template
### Dn — Title
- **Decision:**
- **Why:**
- **Alternatives rejected:**
- **Risk:**
- **Status:** proposed / accepted / reversed (why)
