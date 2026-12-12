"""Query funnel and qualifying outcome reports visible by as_of with D9 snapshot replacement.
Exists to retrieve confirmed vs pending (null, never 0) outcomes and compute primary metrics."""

from __future__ import annotations

from typing import Any

from store.sqlite_store import SqliteStore
from tools.ledger import TraceLedger, attach_evidence


def query_outcomes(
    store: SqliteStore,
    case_id: str,
    delivery_ids: list[str] | None = None,
    event: str | None = None,
    include_funnel: bool = True,
    ledger: TraceLedger | None = None,
) -> dict[str, Any]:
    """Return latest outcome/funnel snapshots <= as_of, keeping pending NULLs as None."""
    req = store.get_request(case_id)
    if delivery_ids is None:
        scope_ids = [s.scope_id for s in store.get_case_scopes(case_id)]
        dids = [d.delivery_id for d in store.get_deliveries(scope_ids, req.as_of)]
    else:
        dids = delivery_ids

    target_event = event if not include_funnel else None
    reports = store.get_outcome_reports(dids, req.as_of, event=target_event, latest_only=True)
    if event is not None and include_funnel:
        reports = [r for r in reports if r.event == event or r.stage == "funnel"]

    rows = [
        {
            **r.model_dump(),
            "is_pending": r.is_pending,
            "is_success_event": (r.event == req.success_event),
        }
        for r in reports
    ]
    source_ids = [r.report_id for r in reports]
    payload = {
        "case_id": case_id,
        "as_of": req.as_of,
        "success_event": req.success_event,
        "reports": rows,
        "source_ids": source_ids,
    }
    return attach_evidence(
        ledger,
        "query_outcomes",
        {"case_id": case_id, "delivery_ids": dids, "event": event},
        payload,
        source_ids=source_ids,
        as_of=req.as_of,
    )
