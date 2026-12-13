# Campaign Budget Allocation Agent (`code/`)

Solution for **HackerRank Orchestrate · December 2026 ("Are the Campaigns Working?")**.

Given 500 marketing budget requests in `dataset/marketing_requests.csv`, the agent retrieves campaign evidence bounded strictly by each request's `as_of` cutoff, computes objective and guardrail metrics deterministically, reasons over creatives and A/B comparisons with an LLM, validates hard constraints, and writes `output.csv` at the repository root alongside per-case traces and evaluation reports.

---

## 1. Setup

- **Python**: Python **3.11+** required (developed and verified on **Python 3.14.5**).
- **Virtual environment & dependencies** (run from the repository root):

  **Windows (PowerShell)**:
  ```powershell
  python -m venv .venv
  .\.venv\Scripts\Activate.ps1
  .\.venv\Scripts\python.exe -m pip install -r code\requirements.txt
  ```

  **macOS / Linux**:
  ```bash
  python3 -m venv .venv
  source .venv/bin/activate
  python3 -m pip install -r code/requirements.txt
  ```

- **Environment variables & secrets**:
  Copy `code/.env.example` to `.env` at the repository root (or inside `code/`):
  ```ini
  MODEL_NAME=gemini-3.5-flash-lite
  API_KEY=<your-gemini-api-key>
  BASE_URL=
  TEMPERATURE=0.1
  MAX_TOOL_CALLS=12
  CONCURRENCY=4
  ```
  `code/config.py` loads `.env` from the repository root first (`override=False`), then `code/.env`, reading `API_KEY` (or `GEMINI_API_KEY`). **Never commit `.env` or print API keys.**

---

## 2. Reproducing `output.csv`, Tests, and Evaluator Reports

Run all commands from the **repository root** (`python` / `.\.venv\Scripts\python.exe` on Windows; `python3` on macOS/Linux):

- **Run mocked unit tests (0 live API calls)**:
  ```powershell
  .\.venv\Scripts\python.exe -m pytest code\tests -q
  ```
- **Pre-warm unique visual media cache (optional; <=80 visual media assets)**:
  ```powershell
  .\.venv\Scripts\python.exe code\main.py --prewarm-media
  ```
- **Generate scored `output.csv` (500 requests, resumable via `.cache/checkpoints/scored.jsonl`)**:
  ```powershell
  .\.venv\Scripts\python.exe code\main.py          # bare invocation defaults to --scored
  # or explicitly:
  .\.venv\Scripts\python.exe code\main.py --scored
  # macOS / Linux:
  python3 code/main.py
  ```
  Useful flags: `--dry-run` (read-only schema/count check), `--samples [--limit N]` (37 dev samples), `--case-id <id>`, `--force` (ignore checkpoints).
- **Generate evaluator reports (`code/evaluation/evaluation.md` and `code/evaluation/usage_report.md`)**:
  ```powershell
  .\.venv\Scripts\python.exe code\evaluation\main.py --scored --judge-limit 40
  # macOS / Linux:
  python3 code/evaluation/main.py --scored --judge-limit 40
  ```

---

## 3. Architecture

The system enforces a strict separation between **deterministic data/math/validation** and **LLM reasoning**:

1. **Temporal Data Layer (`code/store/sqlite_store.py`)**: Opens all seven SQLite databases in read-only mode (`file:...?mode=ro&uri=True`) and enforces inclusive `<= as_of` filtering in SQL (`delivery_date <= as_of`, `reported_on <= as_of`) so post-cutoff evidence is unretrievable.
2. **Evidence Tools & Trace Ledger (`code/tools/`)**: Nine typed, deterministic tools (`get_request_context`, `get_brief`, `get_scope`, `query_delivery`, `query_outcomes`, `query_secondary`, `get_ad_limits`, `get_video_segments`, `get_ab_results` / `compare_arms`, `propose_test`) plus VLM-backed `inspect_creative` (text-only ads skip VLM; carousels send all frames; MP4 videos poll Gemini Files API until `ACTIVE` with graceful metadata fallback). Every tool call mints a sequential `evidence_id` (`ev_0001`, ...) and appends a record to `TraceLedger`.
3. **Deterministic Case Evidence Packer (`code/agent/packer.py`)**:
   - Invokes the retrieval tools for the request's `case_id` and `as_of`.
   - For the 16 `net_value` requests whose contribution terms appear inside free-text `question` prose (rather than `outcome_value_usd`), calls a cached structured-JSON extractor (`d10_extractor_v1.txt`).
   - Precomputes exact candidate primary/secondary metrics (`cost_per_outcome`, `max_confirmed_outcomes`, `net_value`, `spend_usd`, `qualifying_outcomes`, guardrail denominator/numerator, pending status = `null`) so the planner never does arithmetic from raw SQL rows.
4. **Single-Pass Structured Planner (`code/agent/planner.py` + `code/prompts/planner_v2.txt`)**: Sends the compact packed evidence + ledger citations to the Gemini workhorse pool using `google-genai` structured JSON output (`response_schema`).
5. **Hard-Constraint Validator & Targeted Repair Loop (`code/agent/validator.py`, `planner.py`)**:
   - Deterministically validates schema integrity, `eligible == 1` & positive cap compliance, cent-exact budget reconciliation (`sum(allocations) + unallocated_budget_usd == budget_usd`), scope/active-`ad_limit` ceilings, `null` vs `0` discipline on pending secondary metrics, ledger `evidence_id` existence, and exact numeric fidelity in `decision_metrics_json`.
   - On failure: runs Repair #1 on the workhorse pool with exact error diagnostics; if still invalid, runs Repair #2 escalated to the strong tier (overflowing back to Flash-Lite workhorse if strong-tier RPD is exhausted, per `D17`).
   - If all attempts fail, emits a deterministic zero-allocation safe fallback (`0` fallbacks triggered across all 500 scored cases).

---

## 4. How Completed A/B Comparisons and Proposed Future Tests Are Used

- **Completed A/B comparisons (`get_ab_results` / `compare_arms`)**: Only tests with `reported_on <= as_of` are surfaced. For each pair, deterministic statistics compute arm spend, outcomes, primary CPO/efficiency, secondary guardrail pass status, outcome-rate lift, 95% Wilson/normal confidence intervals, and **comparability/confounder flags** (differing markets, audiences, platforms, placements, devices, or uneven spend). When `comparable_for_isolated_element` is true and outcomes are mature, the comparison directly backs creative/winner claims in `comparisons_json`. When confounded or non-comparable, the planner records `non_comparable` and avoids causal claims.
- **Proposed future tests (`propose_test`)**: Whenever a request asks for a follow-up experiment or evidence is thin, pending (`null`), or confounded, the planner emits a structured `status="proposed"` entry in `comparisons_json` specifying `arms`, `varied`, `held_fixed`, `decision_rule`, `estimated_cost_usd`, remaining `available_for_test_usd`, `fits_budget` (against remaining unallocated budget), and `fits_deadline` (against `decision_deadline - as_of`).

---

## 5. How the Evaluator Reviews Decisions (`code/evaluation/`)

Running `code/evaluation/main.py --scored --judge-limit 40` writes two reports from the generated `output.csv` and `code/traces/scored/`:

1. **100% Deterministic Audits (`checks_hard.py`) — `500/500` PASS**:
   - Hard-constraint validation, budget reconciliation, and eligibility/cap checks (`500/500`).
   - Temporal integrity (`reported_on <= as_of` across every trace ledger entry and output row: `500/500`).
   - Citation & ledger grounding (every cited `evidence_id` exists in `TraceLedger` and `decision_metrics_json` matches computed ledger numbers: `500/500`, `0` violations).
2. **Adversarial Perturbation Suite (`adversarial.py`) — `3/3` PASS**:
   - Synthetic future-row injection (`reported_on > as_of`) confirms zero leakage.
   - Pending secondary metric injection (`NULL`) confirms fail-safe unallocated shift.
   - Ineligible scope perturbation confirms zero spend placed on blocked scopes.
3. **LLM-as-a-Judge (`judge.py`, `gemma-4-31b-it` — *indicative only*) — `39/40` PASS**:
   - Graded a stratified 40-case sample (repaired cases + all 10 indivisible-block cases + varied cases across D10 net value, A/B, pending guardrails, and video) using a compact `<2,500`-token prompt outside the Flash-Lite planner family (`comparison=4.75`, `creative=4.95`, `rationale=4.88`, `failsafe=4.95` mean /5). Explicitly labeled **indicative only**.
4. **37-Sample Dev Benchmark (`sample_benchmark.py` — *dev-set only*)**:
   - Reported for engineering progression (`Phase 3` baseline -> `Phase 4` `planner_v2.txt` improvement across 37 `sample_output.csv` rows), explicitly labeled **dev-set only (no separate holdout)**.
5. **Usage Telemetry (`evaluation/usage_report.md`)**:
   - Reconciles all **529** live planner/repair calls across the final 500 scored traces (`gemini-3.5-flash-lite=260`, `gemini-3.1-flash-lite=265`, `gemini-4-hydrogen=4`; `25` repairs, `4` strong escalations, `0` fallbacks; `2,434,623` total tokens). Note: the 10-case Phase 5B-fix targeted rerun replaced the 10 indivisible-block traces cleanly (`10` live calls, `0` repairs, `0` fallbacks), leaving all 490 other rows byte-identical.

---

## 6. Nondeterminism, Caching, and Model Routing

- **API caching outside `code/`**: General LLM completions, `D10` free-text extraction outputs, `inspect_creative` visual inspections (keyed by normalized `media_paths`, costing `<=80` unique media calls), and Pacific-date (`America/Los_Angeles`) quota counters live under root `.cache/`, which is **excluded from `code.zip`**.
- **Clean-clone reproducibility**: Re-running from a clean `code.zip` without `.cache/` executes live Gemini API calls (typically `~1` call/case + up to `80` unique creative inspections + `40` Gemma 4 judge calls if evaluation runs). Even with `TEMPERATURE=0.1` (`0.0` for judge), wording, repair counts (`25/500`), and borderline choices may vary slightly across reruns.
- **Quota-dependent fallback routing (`code/llm/quota.py`)**: Tracked per Pacific calendar day (`America/Los_Angeles`). Primary reasoning routes across `workhorse_models` (`gemini-3.5-flash-lite` -> `gemini-3.1-flash-lite`); Repair #2 escalates to `strong_models` (`gemini-4-hydrogen` -> `gemini-3.8-flash` -> `gemini-3.6-flash`, non-blocking `gemini-3.5-flash`), overflowing back to the workhorse pool if strong-tier RPD is exhausted (`D17`). Different quota states shift which pool handles a call.

---

## 7. Honest Limitations

- **Known Residual Failures (5/500 Forward vs Cumulative Cap Confusion)**:
  - On `case_327`, `case_459`, `case_535`, `case_555`, and `case_621`, the planner subtracted historical `spend_usd` from forward `scope.max_spend_usd` or treated `spend_usd >= active_ad_limit_usd` as exhausted (even though `problem_statement.md` and all `37/37` sample rows confirm caps are forward-only). Every general input-only predicate for this pattern matched `27–463` scored cases (exceeding our strict `<= 25` targeted rerun gate), so `(b)` was intentionally excluded to preserve `490/500` byte-identical rows, and these 5 cases remain documented as a known limitation.
  - **Resolved Indivisible-Block Defect (`10/500`)**: The earlier indivisible-block defects (`case_54`, `case_63` multi/partial blocks plus `8` rate-ranked smaller-block selections) were fixed via `validator.py` hard checks + `packer.py` `block_projected_outcomes`. Because the 37 dev samples contain zero indivisible-block cases, the indivisible-block rule was verified against `problem_statement.md` and the request / `ad_limits` contract only.
- **Judge Timeline & Caveat (`gemma-4-31b-it`, indicative only)**:
  1. **Pre-fix scored run (`37/40` PASS)**: Failed `case_54`, `case_63`, and `case_535`.
  2. **Post-10-case-fix initial judge run (`30/40` PASS)**: `_compact_judge_prompt` in `judge.py` omitted `spend_usd` and `block_projected_outcomes`, so Gemma 4 falsely flagged `9/10` fixed block cases against raw outcomes.
  3. **Post-fix judge run after updating `judge.py` (`39/40` PASS)**: Adding those two packet fields resolved all 9 false flags (`10/10` block cases PASS; only `case_535` fails). Under compact `<2,500`-token prompts (`16K` TPM limit), the Gemma 4 judge remains strictly **indicative only**.
- **No Held-Out Labeled Validation Split**: All 37 labeled rows in `dataset/sample_output.csv` were used as the Phase 3–4 dev set; 500-case scored quality rests on 100% deterministic audits, adversarial perturbations, and the 40-case indicative judge subset.
