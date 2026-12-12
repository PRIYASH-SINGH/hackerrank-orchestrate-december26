"""Query historical ad deliveries available by the request's as_of cutoff.
Exists to surface spend, impressions, clicks, interactions, and peer context safely."""

from __future__ import annotations

from typing import Any

from store.sqlite_store import SqliteStore
from tools.ledger import TraceLedger, attach_evidence


def query_delivery(
    store: SqliteStore,
    case_id: str,
    scope_id: str | None = None,
    ad_id: str | None = None,
    include_peer: bool = False,
    ledger: TraceLedger | None = None,
) -> dict[str, Any]:
    """Return deliveries with delivery_date <= as_of and derived CTR/interaction metrics."""
    req = store.get_request(case_id)
    scopes = store.get_case_scopes(case_id)
    scope_ids = [scope_id] if scope_id is not None else [s.scope_id for s in scopes]
    ads_map = {a.ad_id: a for a in store.get_campaign_ads(req.campaign_id, include_peer=True)}

    delivs = store.get_deliveries(scope_ids, req.as_of)
    if include_peer and scope_id is None:
        delivs.extend(store.get_peer_deliveries(req.campaign_id, req.as_of))
    if ad_id is not None:
        delivs = [d for d in delivs if d.ad_id == ad_id]

    rows: list[dict[str, Any]] = []
    for d in delivs:
        ad = ads_map.get(d.ad_id)
        ctr_pct = round((d.clicks / d.impressions) * 100.0, 2) if d.impressions > 0 else None
        rows.append(
            {
                **d.model_dump(),
                "ad_source": ad.ad_source if ad else "unknown",
                "brand": ad.brand if ad else "unknown",
                "ctr_pct": ctr_pct,
            }
        )

    source_ids = [r["delivery_id"] for r in rows]
    payload = {
        "case_id": case_id,
        "as_of": req.as_of,
        "count": len(rows),
        "deliveries": rows,
        "source_ids": source_ids,
    }
    return attach_evidence(
        ledger,
        "query_delivery",
        {"case_id": case_id, "scope_id": scope_id, "ad_id": ad_id, "include_peer": include_peer},
        payload,
        source_ids=source_ids,
        as_of=req.as_of,
    )
