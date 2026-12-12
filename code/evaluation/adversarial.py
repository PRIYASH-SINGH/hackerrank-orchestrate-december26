"""Adversarial perturbation tests checking temporal isolation, pending/failed guardrails, and caps.
Exists to prove the live agent changes its allocations in the right direction under counterfactual traps."""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from agent.planner import run_case
from config import AppConfig
from llm.client import LLMClient
from store.sqlite_store import SqliteStore


class AdversarialResult(BaseModel):
    """Outcome of one counterfactual perturbation test."""

    name: str
    case_id: str
    passed: bool
    detail: str


def _clone_dataset_dir(src_dataset: Path, dst_dataset: Path) -> None:
    """Copy SQLites, CSVs, and briefs to a temp folder, linking/creating media dir."""
    dst_dataset.mkdir(parents=True, exist_ok=True)
    for item in src_dataset.iterdir():
        if item.is_file():
            shutil.copy2(item, dst_dataset / item.name)
    shutil.copytree(src_dataset / "campaign_briefs", dst_dataset / "campaign_briefs")
    if (src_dataset / "media").exists():
        shutil.copytree(src_dataset / "media", dst_dataset / "media")


def run_adversarial_suite(cfg: AppConfig, llm_client: LLMClient) -> list[AdversarialResult]:
    """Run 3 synthetic perturbation tests on isolated temp dataset copies."""
    results: list[AdversarialResult] = []
    with tempfile.TemporaryDirectory(prefix="adv_eval_", ignore_cleanup_errors=True) as tmp:
        tmp_root = Path(tmp)

        # 1. Temporal leak trap: inject future outcome & limit dated as_of+1 in case_01
        d1 = tmp_root / "d1"
        _clone_dataset_dir(cfg.dataset_dir, d1)
        conn = sqlite3.connect(d1 / "outcome_reports.sqlite")
        try:
            conn.execute(
                "INSERT INTO outcome_reports VALUES ('outcome_adv_future', 'delivery_04', 'first_fulfilled_attributed_app_order', 'outcome', 500, '2026-06-06', NULL, NULL)"
            )
            conn.commit()
        finally:
            conn.close()
        conn = sqlite3.connect(d1 / "ad_limits.sqlite")
        try:
            conn.execute(
                "INSERT INTO ad_limits VALUES ('limit_adv_future', 'scope_110', 'ad_12', 70.0, NULL, '2026-06-06', '2026-06-06', 'future increase')"
            )
            conn.commit()
        finally:
            conn.close()
        res1 = run_case(SqliteStore(d1), llm_client, cfg, "case_01", write_trace=False)
        allocs1 = json.loads(res1.row["allocations_json"])
        b_alloc = next((a["allocation_usd"] for a in allocs1 if a["scope"]["scope_id"] == "scope_110"), 0.0)
        ok1 = res1.validation.ok and b_alloc <= 55.0 + 1e-6 and "outcome_adv_future" not in json.dumps(res1.row)
        results.append(
            AdversarialResult(
                name="temporal_leak_after_as_of",
                case_id="case_01",
                passed=ok1,
                detail=f"Boston allocation=${b_alloc} (capped at $55 despite future $70/500-outcome injection)",
            )
        )

        # 2. Guardrail pending (NULL) trap: mark Seattle ad_13 secondary report pending in case_01
        d2 = tmp_root / "d2"
        _clone_dataset_dir(cfg.dataset_dir, d2)
        conn = sqlite3.connect(d2 / "secondary_reports.sqlite")
        try:
            conn.execute(
                "UPDATE secondary_reports SET numerator = NULL, settles_on = '2026-06-08' WHERE delivery_id = 'delivery_03'"
            )
            conn.commit()
        finally:
            conn.close()
        res2 = run_case(SqliteStore(d2), llm_client, cfg, "case_01", write_trace=False)
        allocs2 = json.loads(res2.row["allocations_json"])
        seattle_alloc = sum(a["allocation_usd"] for a in allocs2 if a["scope"]["scope_id"] == "scope_29")
        ok2 = res2.validation.ok and seattle_alloc == 0.0
        results.append(
            AdversarialResult(
                name="pending_secondary_failsafe",
                case_id="case_01",
                passed=ok2,
                detail=f"Seattle allocation=${seattle_alloc} when both Seattle ads are pending (expected $0)",
            )
        )

        # 3. Ineligible scope trap: mark scope_76 ineligible in case_03
        d3 = tmp_root / "d3"
        _clone_dataset_dir(cfg.dataset_dir, d3)
        conn = sqlite3.connect(d3 / "case_scopes.sqlite")
        try:
            conn.execute("UPDATE case_scopes SET eligible = 0, max_spend_usd = NULL WHERE scope_id = 'scope_76'")
            conn.commit()
        finally:
            conn.close()
        res3 = run_case(SqliteStore(d3), llm_client, cfg, "case_03", write_trace=False)
        allocs3 = json.loads(res3.row["allocations_json"])
        ok3 = res3.validation.ok and len(allocs3) == 0 and float(res3.row["unallocated_budget_usd"]) == 185.0
        results.append(
            AdversarialResult(
                name="ineligible_scope_blocks_spend",
                case_id="case_03",
                passed=ok3,
                detail=f"allocations={len(allocs3)}, unallocated=${res3.row['unallocated_budget_usd']} (expected 0 / $185)",
            )
        )

    return results
