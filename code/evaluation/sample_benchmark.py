"""Dev-only benchmark comparing sample predictions against dataset/sample_output.csv.
Exists to measure hard-constraint pass rate, allocation overlap, metrics, and A/B/creative coverage."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from typing import Any

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agent.packer import pack_case_evidence
from agent.validator import validate_plan
from config import load_config
from store.sqlite_store import SqliteStore


def evaluate_sample_predictions(pred_csv: Path, store: SqliteStore, cfg: Any) -> dict[str, Any]:
    """Compare predicted sample rows against dataset/sample_output.csv and return scorecard."""
    with pred_csv.open("r", encoding="utf-8", newline="") as handle:
        preds = {r["case_id"]: r for r in csv.DictReader(handle)}

    with (store.dataset_dir / "sample_output.csv").open("r", encoding="utf-8", newline="") as handle:
        gold = {r["case_id"]: r for r in csv.DictReader(handle)}

    total = len(preds)
    hard_pass = 0
    exact_alloc_match = 0
    pair_overlap_match = 0
    unalloc_abs_errs: list[float] = []
    metric_exact_cases = 0
    ab_gold_cases = 0
    ab_pred_hit = 0
    cr_gold_cases = 0
    cr_pred_hit = 0
    mismatches: list[dict[str, Any]] = []

    for cid, p_row in preds.items():
        g_row = gold[cid]
        packet, _ = pack_case_evidence(store, None, cfg, cid)
        # Note: if creative_inspections wasn't cached, pack_case_evidence won't run here unless cached;
        # use validator on schema + ledger directly when packet is built.
        val = validate_plan(p_row, packet)
        if val.ok:
            hard_pass += 1

        p_allocs = {(a["ad_variant_id"], a["scope"]["scope_id"], float(a["allocation_usd"])) for a in json.loads(p_row["allocations_json"])}
        g_allocs = {(a["ad_variant_id"], a["scope"]["scope_id"], float(a["allocation_usd"])) for a in json.loads(g_row["allocations_json"])}
        if p_allocs == g_allocs:
            exact_alloc_match += 1

        p_pairs = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in json.loads(p_row["allocations_json"])}
        g_pairs = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in json.loads(g_row["allocations_json"])}
        if p_pairs == g_pairs:
            pair_overlap_match += 1

        unalloc_abs_errs.append(abs(float(p_row["unallocated_budget_usd"]) - float(g_row["unallocated_budget_usd"])))

        # Check decision_metrics_json primary/secondary match on shared keys
        p_dms = {(d["ad_variant_id"], d["scope"]["scope_id"]): d for d in json.loads(p_row["decision_metrics_json"])}
        g_dms = {(d["ad_variant_id"], d["scope"]["scope_id"]): d for d in json.loads(g_row["decision_metrics_json"])}
        dm_ok = set(g_dms.keys()).issubset(set(p_dms.keys()))
        if dm_ok:
            for k, gd in g_dms.items():
                pd = p_dms[k]
                if pd["primary"]["status"] != gd["primary"]["status"] or pd["secondary"]["status"] != gd["secondary"]["status"]:
                    dm_ok = False
                    break
                if pd["secondary"]["meets_limit"] != gd["secondary"]["meets_limit"]:
                    dm_ok = False
                    break
        if dm_ok:
            metric_exact_cases += 1

        g_comp = json.loads(g_row["comparisons_json"])
        p_comp = json.loads(p_row["comparisons_json"])
        if g_comp:
            ab_gold_cases += 1
            g_statuses = {c["status"] for c in g_comp}
            p_statuses = {c["status"] for c in p_comp}
            if g_statuses.issubset(p_statuses):
                ab_pred_hit += 1

        g_cr = json.loads(g_row["creative_recommendations_json"])
        p_cr = json.loads(p_row["creative_recommendations_json"])
        if g_cr:
            cr_gold_cases += 1
            if p_cr:
                cr_pred_hit += 1

        if p_allocs != g_allocs or not val.ok:
            mismatches.append(
                {
                    "case_id": cid,
                    "val_ok": val.ok,
                    "val_errors": val.errors,
                    "pred_allocs": sorted(p_allocs),
                    "gold_allocs": sorted(g_allocs),
                    "pred_unalloc": p_row["unallocated_budget_usd"],
                    "gold_unalloc": g_row["unallocated_budget_usd"],
                }
            )

    return {
        "total_evaluated": total,
        "hard_constraint_pass": f"{hard_pass}/{total}",
        "exact_allocation_match": f"{exact_alloc_match}/{total}",
        "ad_scope_pair_match": f"{pair_overlap_match}/{total}",
        "unallocated_mae_usd": round(sum(unalloc_abs_errs) / total, 2) if total else 0.0,
        "decision_metrics_match": f"{metric_exact_cases}/{total}",
        "comparisons_coverage": f"{ab_pred_hit}/{ab_gold_cases}",
        "creative_recs_coverage": f"{cr_pred_hit}/{cr_gold_cases}",
        "mismatches": mismatches,
    }


def main() -> int:
    cfg = load_config()
    store = SqliteStore(cfg.dataset_dir)
    pred_csv = cfg.cache_dir / "sample_predictions.csv"
    if not pred_csv.exists():
        print(f"No sample predictions found at {pred_csv}. Run `python code/main.py --samples` first.")
        return 1
    report = evaluate_sample_predictions(pred_csv, store, cfg)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
