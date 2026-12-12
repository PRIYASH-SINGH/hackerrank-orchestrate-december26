"""Retrieve case scopes split into active-eligible, ended-eligible (cap 0), and ineligible.
Exists to prevent allocating to ineligible scopes, ended buys, or peer scopes."""

from __future__ import annotations

from typing import Any

from store.sqlite_store import SqliteStore
from tools.ledger import TraceLedger, attach_evidence


def get_scope(
    store: SqliteStore,
    case_id: str,
    include_peer_context: bool = False,
    ledger: TraceLedger | None = None,
) -> dict[str, Any]:
    """Return eligible, ended (max_spend_usd==0), and ineligible scopes for case_id."""
    req = store.get_request(case_id)
    scopes = store.get_case_scopes(case_id)

    eligible_fundable: list[dict[str, Any]] = []
    ended_eligible: list[dict[str, Any]] = []
    ineligible: list[dict[str, Any]] = []
    for s in scopes:
        item = s.model_dump()
        if s.eligible == 1:
            if s.max_spend_usd is not None and s.max_spend_usd == 0.0:
                ended_eligible.append(item)
            else:
                eligible_fundable.append(item)
        else:
            ineligible.append(item)

    peer_scopes: list[dict[str, Any]] = []
    if include_peer_context:
        peer_delivs = store.get_peer_deliveries(req.campaign_id, req.as_of)
        seen_peer_sids: set[str] = set()
        for d in peer_delivs:
            if d.scope_id not in seen_peer_sids:
                seen_peer_sids.add(d.scope_id)
                peer_scopes.append(store.get_scope(d.scope_id).model_dump())

    source_ids = [s.scope_id for s in scopes] + [p["scope_id"] for p in peer_scopes]
    payload: dict[str, Any] = {
        "case_id": case_id,
        "as_of": req.as_of,
        "eligible_scopes": eligible_fundable,
        "ended_scopes": ended_eligible,
        "ineligible_scopes": ineligible,
        "peer_scopes": peer_scopes,
        "source_ids": source_ids,
    }
    return attach_evidence(
        ledger,
        "get_scope",
        {"case_id": case_id, "include_peer_context": include_peer_context},
        payload,
        source_ids=source_ids,
        as_of=req.as_of,
    )
