"""Query secondary guardrail reports visible by as_of with window and pending flags.
Exists to check secondary metric compliance without ever treating pending NULLs as zero."""

from __future__ import annotations

import math
from typing import Any

from store.sqlite_store import SqliteStore
from tools.ledger import TraceLedger, attach_evidence


def query_secondary(
    store: SqliteStore,
    case_id: str,
    delivery_ids: list[str] | None = None,
    metric: str | None = None,
    ledger: TraceLedger | None = None,
) -> dict[str, Any]:
    """Return latest secondary metric snapshots <= as_of with limit checks and pending flags."""
    req = store.get_request(case_id)
    if delivery_ids is None:
        scope_ids = [s.scope_id for s in store.get_case_scopes(case_id)]
        dids = [d.delivery_id for d in store.get_deliveries(scope_ids, req.as_of)]
    else:
        dids = delivery_ids

    target_metric = metric or req.secondary_metric
    reports = store.get_secondary_reports(dids, req.as_of, metric=target_metric, latest_only=True)

    rows: list[dict[str, Any]] = []
    for r in reports:
        rate = r.rate_pct
        if rate is None:
            meets_limit: bool | None = None
            status = "pending"
        else:
            status = "confirmed"
            meets_limit = (
                rate <= req.secondary_limit_pct
                if req.secondary_operator == "<="
                else rate >= req.secondary_limit_pct
            )
        max_tolerated = (
            math.floor((req.secondary_limit_pct / 100.0) * r.denominator)
            if req.secondary_operator == "<="
            else None
        )
        rows.append(
            {
                **r.model_dump(),
                "status": status,
                "is_pending": r.is_pending,
                "rate_pct": rate,
                "operator": req.secondary_operator,
                "limit_pct": req.secondary_limit_pct,
                "meets_limit": meets_limit,
                "max_tolerated_numerator": max_tolerated,
            }
        )

    source_ids = [r.report_id for r in reports]
    payload = {
        "case_id": case_id,
        "as_of": req.as_of,
        "secondary_metric": target_metric,
        "operator": req.secondary_operator,
        "limit_pct": req.secondary_limit_pct,
        "reports": rows,
        "source_ids": source_ids,
    }
    return attach_evidence(
        ledger,
        "query_secondary",
        {"case_id": case_id, "delivery_ids": dids, "metric": target_metric},
        payload,
        source_ids=source_ids,
        as_of=req.as_of,
    )
