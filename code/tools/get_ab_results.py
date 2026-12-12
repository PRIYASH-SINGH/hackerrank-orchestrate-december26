"""Retrieve completed A/B comparisons available by as_of with pooled arm metrics.
Exists to aggregate multi-delivery arms and preserve exact outcome/secondary status."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from store.sqlite_store import SqliteStore
from tools.ledger import TraceLedger, attach_evidence


def get_ab_results(store: SqliteStore, case_id: str, ledger: TraceLedger | None = None) -> dict[str, Any]:
    """Return all A/B comparisons for case_id visible by as_of with per-arm metrics."""
    req = store.get_request(case_id)
    scope_ids = [s.scope_id for s in store.get_case_scopes(case_id)]
    delivs = {d.delivery_id: d for d in store.get_deliveries(scope_ids, req.as_of)}
    dids = list(delivs.keys())

    ab_rows = store.get_ab_tests(dids, req.as_of)
    outcomes = {
        o.delivery_id: o
        for o in store.get_outcome_reports(dids, req.as_of, event=req.success_event, latest_only=True)
    }
    secondaries = {
        s.delivery_id: s
        for s in store.get_secondary_reports(dids, req.as_of, metric=req.secondary_metric, latest_only=True)
    }

    by_comp: dict[str, dict[str, list[Any]]] = defaultdict(lambda: defaultdict(list))
    for row in ab_rows:
        by_comp[row.comparison_id][row.arm_id].append(row)

    comparisons: list[dict[str, Any]] = []
    source_ids: list[str] = []
    for comp_id in sorted(by_comp):
        source_ids.append(comp_id)
        arms_out: list[dict[str, Any]] = []
        for arm_id in sorted(by_comp[comp_id]):
            arm_rows = by_comp[comp_id][arm_id]
            arm_dids = [r.delivery_id for r in arm_rows]
            arm_delivs = [delivs[did] for did in arm_dids if did in delivs]
            ad_ids = sorted({d.ad_id for d in arm_delivs})
            arm_scopes = sorted({d.scope_id for d in arm_delivs})
            arm_dates = sorted({d.delivery_date for d in arm_delivs})

            spend = sum(d.spend_usd for d in arm_delivs)
            impr = sum(d.impressions for d in arm_delivs)
            clicks = sum(d.clicks for d in arm_delivs)

            arm_outcomes = [outcomes[did] for did in arm_dids if did in outcomes]
            out_pending = (len(arm_outcomes) != len(arm_dids)) or any(o.is_pending for o in arm_outcomes)
            qualifying = None if out_pending else sum(o.count or 0 for o in arm_outcomes)

            arm_secs = [secondaries[did] for did in arm_dids if did in secondaries]
            sec_pending = (len(arm_secs) != len(arm_dids)) or any(s.is_pending for s in arm_secs)
            sec_num = None if sec_pending else sum(s.numerator or 0 for s in arm_secs)
            sec_den = None if sec_pending else sum(s.denominator for s in arm_secs)
            sec_rate = round((sec_num / sec_den) * 100.0, 2) if (sec_num is not None and sec_den and sec_den > 0) else None
            meets_limit = None
            if sec_rate is not None:
                meets_limit = (
                    sec_rate <= req.secondary_limit_pct
                    if req.secondary_operator == "<="
                    else sec_rate >= req.secondary_limit_pct
                )

            cpo = round(spend / qualifying, 2) if (qualifying is not None and qualifying > 0) else None
            net_val = (
                round(qualifying * req.outcome_value_usd - spend, 2)
                if (qualifying is not None and req.outcome_value_usd is not None)
                else None
            )

            arms_out.append(
                {
                    "arm_id": arm_id,
                    "delivery_ids": arm_dids,
                    "ad_ids": ad_ids,
                    "scope_ids": arm_scopes,
                    "delivery_dates": arm_dates,
                    "spend_usd": round(spend, 2),
                    "impressions": impr,
                    "clicks": clicks,
                    "qualifying_outcomes": qualifying,
                    "cost_per_outcome": cpo,
                    "net_value": net_val,
                    "secondary_numerator": sec_num,
                    "secondary_denominator": sec_den,
                    "secondary_rate_pct": sec_rate,
                    "secondary_pending": sec_pending,
                    "meets_limit": meets_limit,
                    "assignment_method": arm_rows[0].assignment_method,
                    "changed_element": arm_rows[0].changed_element,
                    "held_fixed": arm_rows[0].held_fixed,
                    "reported_on": arm_rows[0].reported_on,
                }
            )
        comparisons.append({"comparison_id": comp_id, "arms": arms_out})

    payload = {
        "case_id": case_id,
        "as_of": req.as_of,
        "count": len(comparisons),
        "comparisons": comparisons,
        "source_ids": source_ids,
    }
    return attach_evidence(
        ledger,
        "get_ab_results",
        {"case_id": case_id},
        payload,
        source_ids=source_ids,
        as_of=req.as_of,
    )
