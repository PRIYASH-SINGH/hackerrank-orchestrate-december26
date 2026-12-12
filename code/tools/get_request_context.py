"""Retrieve request context (budget, as_of cutoff, objective, secondary rule, and D10 flags).
Exists to surface exact request constraints and flag free-text net_value / incentive cases."""

from __future__ import annotations

from typing import Any

from store.sqlite_store import SqliteStore
from tools.ledger import TraceLedger, attach_evidence


def get_request_context(store: SqliteStore, case_id: str, ledger: TraceLedger | None = None) -> dict[str, Any]:
    """Return typed request context plus D10 flags for net_value / incentive_cost_usd."""
    req = store.get_request(case_id)
    payload = {
        "case_id": req.case_id,
        "campaign_id": req.campaign_id,
        "question": req.question,
        "as_of": req.as_of,
        "decision_deadline": req.decision_deadline,
        "budget_usd": req.budget_usd,
        "objective": req.objective,
        "success_event": req.success_event,
        "outcome_value_usd": req.outcome_value_usd,
        "incentive_cost_usd": req.incentive_cost_usd,
        "secondary_metric": req.secondary_metric,
        "secondary_operator": req.secondary_operator,
        "secondary_limit_pct": req.secondary_limit_pct,
        "flags": {
            "zero_budget": req.budget_usd == 0.0,
            "has_incentive_cost": req.incentive_cost_usd is not None,
            "needs_question_term_extraction": (req.objective == "net_value" and req.outcome_value_usd is None),
        },
        "source_ids": [req.case_id],
    }
    return attach_evidence(
        ledger,
        "get_request_context",
        {"case_id": case_id},
        payload,
        source_ids=[req.case_id],
        as_of=req.as_of,
    )
