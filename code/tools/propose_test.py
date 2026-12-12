"""Deterministic builder and cost/timing feasibility calculator for proposed A/B tests.
Exists so proposed comparisons match output_json.md and check budget and deadline constraints."""

from __future__ import annotations

import datetime as dt
from typing import Any

from tools.ledger import TraceLedger, attach_evidence


def propose_test(
    arms: list[str],
    varied: list[str],
    held_fixed: list[str],
    decision_rule: str,
    *,
    arm_costs_usd: list[float] | None = None,
    one_time_fee_usd: float = 0.0,
    available_for_test_usd: float | None = None,
    delivery_days: int | None = None,
    reporting_window_days: int | None = None,
    as_of: str | None = None,
    result_needed_by: str | None = None,
    ledger: TraceLedger | None = None,
) -> dict[str, Any]:
    """Build a schema-valid proposed comparison dict plus optional cost/deadline feasibility."""
    proposal: dict[str, Any] = {
        "status": "proposed",
        "comparison_id": None,
        "arms": arms,
        "varied": varied,
        "held_fixed": held_fixed,
        "decision_rule": decision_rule,
    }

    if arm_costs_usd is not None:
        est_cost = round(sum(arm_costs_usd) + one_time_fee_usd, 2)
        proposal["estimated_cost_usd"] = est_cost
        if available_for_test_usd is not None:
            proposal["available_for_test_usd"] = round(available_for_test_usd, 2)
            proposal["fits_budget"] = est_cost <= available_for_test_usd + 1e-6

    estimated_settle_date: str | None = None
    if delivery_days is not None and reporting_window_days is not None and as_of is not None:
        start = dt.date.fromisoformat(as_of)
        settle = start + dt.timedelta(days=delivery_days + reporting_window_days)
        estimated_settle_date = settle.isoformat()
        if result_needed_by is not None:
            deadline = dt.date.fromisoformat(result_needed_by)
            proposal["fits_deadline"] = settle <= deadline

    payload = {
        "proposal": proposal,
        "estimated_settle_date": estimated_settle_date,
        "source_ids": [],
    }
    return attach_evidence(ledger, "propose_test", {"arms": arms, "varied": varied}, payload, source_ids=[], as_of=as_of)
