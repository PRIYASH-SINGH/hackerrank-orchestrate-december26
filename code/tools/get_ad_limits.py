"""Retrieve active and announced-upcoming ad_limits by (scope_id, ad_id) at as_of.
Exists per D8 so today's caps (effective_on <= as_of) are never confused with future releases."""

from __future__ import annotations

from typing import Any

from store.sqlite_store import SqliteStore
from tools.ledger import TraceLedger, attach_evidence


def get_ad_limits(
    store: SqliteStore,
    case_id: str,
    scope_id: str | None = None,
    ad_id: str | None = None,
    ledger: TraceLedger | None = None,
) -> dict[str, Any]:
    """Return active (effective_on <= as_of) and upcoming (effective_on > as_of) ad limits."""
    req = store.get_request(case_id)
    if scope_id is not None:
        raw_limits = store.get_ad_limits(scope_id, ad_id, req.as_of)
    else:
        scope_ids = [s.scope_id for s in store.get_case_scopes(case_id)]
        raw_limits = store.get_limits_for_scopes(scope_ids, req.as_of)
        if ad_id is not None:
            raw_limits = [l for l in raw_limits if l.ad_id == ad_id]

    # Latest active limit per (scope_id, ad_id) is the currently binding cap.
    latest_active: dict[tuple[str, str], dict[str, Any]] = {}
    upcoming: list[dict[str, Any]] = []
    for lim in raw_limits:
        item = lim.model_dump()
        if lim.is_active:
            key = (lim.scope_id, lim.ad_id)
            if key not in latest_active:
                latest_active[key] = item
        elif lim.is_upcoming:
            upcoming.append(item)

    active_list = list(latest_active.values())
    source_ids = [l["limit_id"] for l in active_list] + [l["limit_id"] for l in upcoming]
    payload = {
        "case_id": case_id,
        "as_of": req.as_of,
        "decision_deadline": req.decision_deadline,
        "active_limits": active_list,
        "upcoming_limits": upcoming,
        "source_ids": source_ids,
    }
    return attach_evidence(
        ledger,
        "get_ad_limits",
        {"case_id": case_id, "scope_id": scope_id, "ad_id": ad_id},
        payload,
        source_ids=source_ids,
        as_of=req.as_of,
    )
