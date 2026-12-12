# AGENTS.md — Project Rules (APPEND to the repo's shipped AGENTS.md; do NOT replace it)

> The original `AGENTS.md` in the starter repo holds the chat-transcript logging rules. Keep that content untouched at the top. Paste everything below it under this heading.

## Project Rules

### Who the user is
- 3rd-year B.Tech student, codes mainly in Java, new to this Python stack. Explain Python idioms briefly when you use them.
- The user will be interviewed on this code. Prefer simple, readable code over clever code.

### Workflow
- Read `project-docs/PROJECT_CONTEXT.md` first, then `project-docs/PLAN.md`, then `project-docs/TASKS.md` for current status.
- Work **one phase at a time**. Finish, verify, update `TASKS.md`, then STOP and wait for confirmation.
- When a task has multiple steps, give the first step and wait for the response before the next.
- Keep replies to the point. Expand only when asked.

### Hard rules
0. Follow the per-turn `log.txt` logging format defined in the original section of this file, on every turn. Never edit or delete earlier log entries.
1. `problem_statement.md` and `dataset/output_json.md` define the schema. Never invent columns, enum values or JSON fields.
2. No hardcoded test labels, case IDs, campaign IDs, client names, or file-specific answers.
2b. Evidence dated after a request's `as_of` must be impossible to retrieve: enforce it in the data layer.
3. LLM does the reasoning; deterministic code only fetches data, computes statistics, validates and evaluates. No regex/if-else decision engine.
4. Secrets only from environment variables. Never print or commit keys.
5. Every claim in an agent rationale must cite an `evidence_id` from a tool result.
6. Never delete or rewrite transcript/log files.
7. Do not add dependencies without saying why in `DECISIONS.md`.

### Code style
- Python 3.11+, type hints, pydantic models at boundaries.
- One file per tool in `code/tools/`. Prompts live in `code/prompts/` as files.
- Every module starts with a 2-line docstring: what it does and why it exists.
- Tests with `pytest`; every tool and validator has at least one test.

### Definition of "done" for any task
Runs from a clean clone, has a test or a verification command, `TASKS.md` updated, any non-obvious choice logged in `DECISIONS.md`, and committed to git.

### Never do
- Never mark a task done without running the verification command.
- Never silently change the output schema.
- Never tune on a labeled row and report it as held-out.
