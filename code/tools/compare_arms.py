"""Deterministic statistical comparison helper for two A/B test arms.
Exists to compute lift, 95% confidence interval, sample sizes, and confounder flags."""

from __future__ import annotations

import math
from typing import Any

from store.sqlite_store import SqliteStore
from tools.get_ab_results import get_ab_results
from tools.ledger import TraceLedger, attach_evidence


def _two_proportion_stats(k1: int, n1: int, k2: int, n2: int) -> dict[str, Any]:
    """Compute rate difference (p2 - p1), 95% Wald CI, and two-sided z-test p-value."""
    if n1 <= 0 or n2 <= 0:
        return {"diff": None, "ci_95": None, "p_value": None}
    p1 = k1 / n1
    p2 = k2 / n2
    diff = p2 - p1
    se = math.sqrt((p1 * (1.0 - p1) / n1) + (p2 * (1.0 - p2) / n2))
    ci_low = round(diff - 1.96 * se, 6)
    ci_high = round(diff + 1.96 * se, 6)

    pooled = (k1 + k2) / (n1 + n2)
    se_pool = math.sqrt(pooled * (1.0 - pooled) * (1.0 / n1 + 1.0 / n2))
    if se_pool > 0:
        z = abs(diff) / se_pool
        p_val = round(math.erfc(z / math.sqrt(2.0)), 4)
    else:
        p_val = 1.0
    return {"diff": round(diff, 6), "ci_95": [ci_low, ci_high], "p_value": p_val}


def compare_arms(
    store: SqliteStore,
    case_id: str,
    comparison_id: str,
    ledger: TraceLedger | None = None,
) -> dict[str, Any]:
    """Compare arms in comparison_id: lift, CI, sample sizes, comparability, and confounders."""
    req = store.get_request(case_id)
    ab_data = get_ab_results(store, case_id, ledger=None)
    comp = next((c for c in ab_data["comparisons"] if c["comparison_id"] == comparison_id), None)
    if comp is None:
        raise KeyError(f"Comparison {comparison_id} not found for {case_id} by {req.as_of}")
    arms = comp["arms"]
    if len(arms) != 2:
        raise ValueError(f"Expected 2 arms in {comparison_id}, found {len(arms)}")

    a, b = arms[0], arms[1]
    confounders: list[str] = []

    if abs(a["spend_usd"] - b["spend_usd"]) > 1.0:
        confounders.append(f"Unequal arm spend (${a['spend_usd']} vs ${b['spend_usd']})")
    if set(a["scope_ids"]) != set(b["scope_ids"]):
        confounders.append(f"Different scopes ({a['scope_ids']} vs {b['scope_ids']})")
    if a["secondary_pending"] or b["secondary_pending"]:
        confounders.append("One or more arms have pending secondary guardrail results")

    # Check if ad creatives differ across multiple attributes (copy, CTA, media_path) or multi-element note.
    ads_a = [store.get_ad(aid) for aid in a["ad_ids"]]
    ads_b = [store.get_ad(aid) for aid in b["ad_ids"]]
    if len(ads_a) == 1 and len(ads_b) == 1:
        ad1, ad2 = ads_a[0], ads_b[0]
        changed_dims: list[str] = []
        if (ad1.ad_copy or "") != (ad2.ad_copy or ""):
            changed_dims.append("ad_copy")
        if (ad1.cta or "") != (ad2.cta or ""):
            changed_dims.append("cta")
        if ad1.media_path != ad2.media_path:
            changed_dims.append("media")
        if len(changed_dims) > 1:
            confounders.append(f"Multiple creative dimensions differ simultaneously: {changed_dims}")

    changed_text = f"{a['changed_element']} {b['changed_element']}".lower()
    if "both " in changed_text or " and " in changed_text and "changed" in changed_text:
        if any(phrase in changed_text for phrase in ("both ", "several ", "multiple ")):
            confounders.append("Recorded changed_element indicates multiple attributes varied together")

    # Statistical comparison on outcome rate per impression (and per click when clicks > 0)
    oa = a["qualifying_outcomes"]
    ob = b["qualifying_outcomes"]
    outcome_rate_impr = (
        _two_proportion_stats(oa, a["impressions"], ob, b["impressions"])
        if (oa is not None and ob is not None)
        else {"diff": None, "ci_95": None, "p_value": None}
    )

    cpo_diff = (
        round(b["cost_per_outcome"] - a["cost_per_outcome"], 2)
        if (a["cost_per_outcome"] is not None and b["cost_per_outcome"] is not None)
        else None
    )
    outcome_lift_pct = (
        round(((ob - oa) / oa) * 100.0, 2) if (oa is not None and ob is not None and oa > 0) else None
    )

    comparable = len(confounders) == 0
    payload = {
        "case_id": case_id,
        "comparison_id": comparison_id,
        "as_of": req.as_of,
        "arm_a": a,
        "arm_b": b,
        "sample_sizes": {
            a["arm_id"]: {
                "impressions": a["impressions"],
                "clicks": a["clicks"],
                "outcomes": oa,
                "secondary_denominator": a["secondary_denominator"],
            },
            b["arm_id"]: {
                "impressions": b["impressions"],
                "clicks": b["clicks"],
                "outcomes": ob,
                "secondary_denominator": b["secondary_denominator"],
            },
        },
        "outcome_lift_pct_b_vs_a": outcome_lift_pct,
        "cost_per_outcome_diff_b_minus_a": cpo_diff,
        "outcome_per_impression_stats": outcome_rate_impr,
        "comparable_for_isolated_element": comparable,
        "confounders": confounders,
        "source_ids": [comparison_id, *a["delivery_ids"], *b["delivery_ids"]],
    }
    return attach_evidence(
        ledger,
        "compare_arms",
        {"case_id": case_id, "comparison_id": comparison_id},
        payload,
        source_ids=payload["source_ids"],
        as_of=req.as_of,
    )
