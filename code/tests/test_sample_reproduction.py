"""D11 gate: deterministic numeric reproduction of all 37 sample_output.csv plans from SQLite.
Exists to prove store/ as_of filtering, multi-snapshot replacement, and metric formulas match ground truth."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from store.sqlite_store import SqliteStore

DATASET_DIR = Path(__file__).resolve().parent.parent.parent / "dataset"


def test_reproduce_all_37_sample_output_numeric_fields() -> None:
    """Recompute budget, spend, outcomes, primary metrics, and secondary metrics for all 37 sample cases."""
    store = SqliteStore(DATASET_DIR)
    sample_reqs = {r.case_id: r for r in store.load_requests(sample=True)}

    with (DATASET_DIR / "sample_output.csv").open("r", encoding="utf-8", newline="") as handle:
        sample_outputs = list(csv.DictReader(handle))

    assert len(sample_outputs) == 37
    checked_metrics = 0

    for out in sample_outputs:
        cid = out["case_id"]
        req = sample_reqs[cid]
        scopes = {s.scope_id: s for s in store.get_case_scopes(cid)}
        ads = {a.ad_id: a for a in store.get_campaign_ads(req.campaign_id, include_peer=True)}

        # 1. Budget reconciliation + eligibility + cap checks
        allocs = json.loads(out["allocations_json"])
        unallocated = float(out["unallocated_budget_usd"])
        alloc_sum = sum(float(a["allocation_usd"]) for a in allocs)
        assert abs((alloc_sum + unallocated) - req.budget_usd) <= 1e-6, f"{cid}: budget mismatch"

        scope_spend: dict[str, float] = {}
        for a in allocs:
            sid = a["scope"]["scope_id"]
            ad_id = a["ad_variant_id"]
            amt = float(a["allocation_usd"])
            assert sid in scopes, f"{cid}: {sid} not in case scopes"
            assert scopes[sid].eligible == 1, f"{cid}: allocated to ineligible scope {sid}"
            assert ads[ad_id].ad_source == "campaign", f"{cid}: allocated to peer ad {ad_id}"
            scope_spend[sid] = scope_spend.get(sid, 0.0) + amt

            # Active ad limits must be respected
            active_limits = [l for l in store.get_ad_limits(sid, ad_id, req.as_of) if l.is_active]
            if active_limits:
                assert amt <= active_limits[0].max_spend_usd + 1e-6, f"{cid}: exceeded ad limit"

        for sid, total in scope_spend.items():
            cap = scopes[sid].max_spend_usd
            if cap is not None:
                assert total <= cap + 1e-6, f"{cid}: scope {sid} exceeded max_spend_usd"

        # 2. Recompute every entry in decision_metrics_json from SqliteStore
        dms = json.loads(out["decision_metrics_json"])
        deliveries = store.get_deliveries(list(scopes.keys()), req.as_of)

        for dm in dms:
            ad_id = dm["ad_variant_id"]
            sid = dm["scope"]["scope_id"]
            matched_delivs = [d for d in deliveries if d.scope_id == sid and d.ad_id == ad_id]
            assert matched_delivs, f"{cid}: no delivery found for ({sid}, {ad_id})"

            dids = [d.delivery_id for d in matched_delivs]
            total_spend = sum(d.spend_usd for d in matched_delivs)

            if dm.get("spend_usd") is not None:
                assert abs(float(dm["spend_usd"]) - total_spend) <= 1e-6

            # Outcome reports (latest snapshot <= as_of per delivery_id)
            outcomes = store.get_outcome_reports(dids, req.as_of, event=req.success_event, latest_only=True)
            assert len(outcomes) == len(dids), f"{cid}: missing outcome report for {dids}"
            out_pending = any(o.is_pending for o in outcomes)
            out_total = 0 if out_pending else sum(o.count or 0 for o in outcomes)

            if dm.get("qualifying_outcomes") is not None and not out_pending:
                assert int(dm["qualifying_outcomes"]) == out_total

            primary = dm["primary"]
            if out_pending:
                assert primary["status"] == "pending"
                assert primary["value"] is None
            else:
                assert primary["status"] == "confirmed"
                if req.objective == "cost_per_outcome":
                    expected_primary = round(total_spend / out_total, 2)
                elif req.objective == "max_confirmed_outcomes":
                    expected_primary = float(out_total)
                elif req.objective == "net_value":
                    assert req.outcome_value_usd is not None
                    expected_primary = round(out_total * req.outcome_value_usd - total_spend, 2)
                else:
                    raise AssertionError(f"Unexpected objective: {req.objective}")
                assert abs(float(primary["value"]) - expected_primary) <= 0.02

            # Secondary reports (latest snapshot <= as_of per delivery_id)
            secs = store.get_secondary_reports(dids, req.as_of, metric=req.secondary_metric, latest_only=True)
            assert len(secs) == len(dids), f"{cid}: missing secondary report for {dids}"
            sec_pending = any(s.is_pending for s in secs)
            secondary = dm["secondary"]

            if sec_pending:
                assert secondary["status"] == "pending"
                assert secondary["value"] is None
                assert secondary["meets_limit"] is None
            else:
                num = sum(s.numerator or 0 for s in secs)
                den = sum(s.denominator for s in secs)
                expected_rate = round((num / den) * 100.0, 2)
                expected_meets = (
                    expected_rate <= req.secondary_limit_pct
                    if req.secondary_operator == "<="
                    else expected_rate >= req.secondary_limit_pct
                )
                assert secondary["status"] == "confirmed"
                assert abs(float(secondary["value"]) - expected_rate) <= 0.02
                assert secondary["meets_limit"] is expected_meets

            checked_metrics += 1

    assert checked_metrics == 270
