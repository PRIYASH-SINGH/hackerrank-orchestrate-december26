"""Tests for code/schema.py output contract validation.
Exists to ensure every sample_output.csv row passes and malformed rows fail cleanly."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from schema import OUTPUT_COLUMNS, validate_output_row
from store.sqlite_store import SqliteStore

DATASET_DIR = Path(__file__).resolve().parent.parent.parent / "dataset"


def test_all_37_sample_output_rows_validate() -> None:
    """All 37 worked sample rows in sample_output.csv must pass validate_output_row."""
    store = SqliteStore(DATASET_DIR)
    budgets = {r.case_id: r.budget_usd for r in store.load_requests(sample=True)}

    with (DATASET_DIR / "sample_output.csv").open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert tuple(reader.fieldnames or ()) == OUTPUT_COLUMNS
        rows = list(reader)

    assert len(rows) == 37
    for row in rows:
        ok, errors = validate_output_row(row, expected_budget_usd=budgets[row["case_id"]])
        assert ok, f"{row['case_id']} failed schema validation: {errors}"


def test_validate_output_row_rejects_bad_inputs() -> None:
    """Malformed JSON, bad enum status, or budget mismatch must be rejected."""
    valid_row = {
        "case_id": "case_x",
        "allocations_json": json.dumps([{"ad_variant_id": "ad_1", "scope": {"scope_id": "s1"}, "allocation_usd": 50}]),
        "unallocated_budget_usd": "50",
        "decision_metrics_json": json.dumps(
            [
                {
                    "ad_variant_id": "ad_1",
                    "scope": {"scope_id": "s1"},
                    "primary": {"name": "cost_per_outcome", "value": 5, "unit": "USD", "status": "confirmed"},
                    "secondary": {
                        "name": "return_rate",
                        "value": 4,
                        "unit": "percent",
                        "status": "confirmed",
                        "operator": "<=",
                        "limit": 10,
                        "meets_limit": True,
                    },
                }
            ]
        ),
        "creative_recommendations_json": "[]",
        "comparisons_json": "[]",
        "evidence_refs_json": json.dumps([{"source_id": "s1", "detail": "ok"}]),
        "rationale": "Valid test rationale.",
    }
    ok, errs = validate_output_row(valid_row, expected_budget_usd=100.0)
    assert ok and not errs

    # Budget mismatch
    ok, errs = validate_output_row(valid_row, expected_budget_usd=120.0)
    assert not ok and any("budget mismatch" in e for e in errs)

    # Invalid metric status enum
    bad_status_row = dict(valid_row)
    bad_status_row["decision_metrics_json"] = valid_row["decision_metrics_json"].replace('"confirmed"', '"settled"', 1)
    ok, errs = validate_output_row(bad_status_row)
    assert not ok

    # Missing required column
    incomplete_row = {k: v for k, v in valid_row.items() if k != "rationale"}
    ok, errs = validate_output_row(incomplete_row)
    assert not ok
