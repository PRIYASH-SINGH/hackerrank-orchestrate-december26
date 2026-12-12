"""Mocked unit tests for the Phase 4 Evaluator (deterministic audits, judge, adversarial, reports).
Exists to verify evaluator logic and report generation with zero live API calls."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from unittest.mock import MagicMock

from config import load_config
from evaluation.checks_hard import _check_temporal_trace, run_deterministic_audits
from evaluation.evaluator import run_full_evaluation
from evaluation.judge import select_stratified_cases
from llm.client import LLMResponse
from store.sqlite_store import SqliteStore

DATASET_DIR = Path(__file__).resolve().parent.parent.parent / "dataset"


def test_temporal_trace_audit_detects_leak() -> None:
    """_check_temporal_trace catches any ledger record dated after as_of."""
    bad_trace = {
        "as_of": "2026-06-05",
        "ledger": [
            {
                "evidence_id": "ev_0001",
                "tool_name": "query_outcomes",
                "result": {"reports": [{"report_id": "r1", "reported_on": "2026-06-06"}]},
            }
        ],
    }
    errs = _check_temporal_trace(bad_trace, "2026-06-05")
    assert any("reported_on=2026-06-06 > 2026-06-05" in e for e in errs)


def test_stratified_selection_covers_objectives() -> None:
    """select_stratified_cases returns diverse subset of requested size."""
    store = SqliteStore(DATASET_DIR)
    sample_ids = [r.case_id for r in store.load_requests(sample=True)]
    picked = select_stratified_cases(store, sample_ids, 8)
    assert len(picked) == 8
    assert len(set(picked)) == 8


def test_evaluator_generates_reports_mocked(tmp_path: Path) -> None:
    """Full evaluator writes evaluation.md and usage_report.md on mocked trace/predictions."""
    cfg = load_config()
    cfg.repo_root = tmp_path
    cfg.cache_dir = tmp_path / ".cache"
    cfg.cache_dir.mkdir(parents=True)
    store = SqliteStore(DATASET_DIR)

    # Create a minimal 1-row prediction CSV using sample_output.csv's case_01 + matching trace
    with (DATASET_DIR / "sample_output.csv").open("r", encoding="utf-8", newline="") as handle:
        gold_rows = {r["case_id"]: r for r in csv.DictReader(handle)}

    pred_csv = tmp_path / "preds.csv"
    with pred_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(gold_rows["case_01"].keys()), lineterminator="\n")
        writer.writeheader()
        writer.writerow(gold_rows["case_01"])

    trace_dir = tmp_path / "code" / "traces" / "samples"
    trace_dir.mkdir(parents=True)
    refs = json.loads(gold_rows["case_01"]["evidence_refs_json"])
    (trace_dir / "case_01.json").write_text(
        json.dumps(
            {
                "case_id": "case_01",
                "as_of": "2026-06-05",
                "models_used": ["gemini-3.5-flash-lite"],
                "input_tokens": 500,
                "output_tokens": 100,
                "api_calls_live": 1,
                "repair_attempts": 0,
                "used_fallback": False,
                "ledger": [
                    {
                        "evidence_id": "ev_0001",
                        "tool_name": "get_request_context",
                        "source_ids": [r["source_id"] for r in refs],
                        "result": {},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    mock_llm = MagicMock()
    mock_llm.generate.return_value = LLMResponse(
        text='{"comparison_validity_score":5,"creative_grounding_score":5,"rationale_coherence_score":5,"failsafe_calibration_score":5,"overall_pass":true,"verdict_note":"Solid plan."}',
        parsed={
            "comparison_validity_score": 5,
            "creative_grounding_score": 5,
            "rationale_coherence_score": 5,
            "failsafe_calibration_score": 5,
            "overall_pass": True,
            "verdict_note": "Solid plan.",
        },
        model="gemma-4-31b-it",
    )

    # Audit only case_01 via deterministic helper
    audits = run_deterministic_audits(pred_csv, store, cfg, sample=True, trace_subdir="samples")
    c01_audit = next(a for a in audits if a.case_id == "case_01")
    assert c01_audit.hard_ok and c01_audit.temporal_ok and c01_audit.grounding_ok

    eval_md, usage_md = run_full_evaluation(
        cfg,
        store,
        mock_llm,
        sample=True,
        pred_csv=pred_csv,
        judge_limit=1,
        run_adversarial=False,
    )
    assert eval_md.exists() and "case_01" in eval_md.read_text(encoding="utf-8")
    assert usage_md.exists() and "gemini-3.5-flash-lite" in usage_md.read_text(encoding="utf-8")
