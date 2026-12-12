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

## Template
### Dn — Title
- **Decision:**
- **Why:**
- **Alternatives rejected:**
- **Risk:**
- **Status:** proposed / accepted / reversed (why)
