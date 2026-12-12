"""Tests proving inclusive <= as_of enforcement and D8/D9 snapshot/limit semantics.
Exists to guarantee no tool or query can ever leak post-cutoff evidence."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from store.sqlite_store import SqliteStore

DATASET_DIR = Path(__file__).resolve().parent.parent.parent / "dataset"


def test_inclusive_as_of_and_no_future_rows_across_all_537_cases() -> None:
    """Every row returned across all 500 scored + 37 sample requests must have date <= as_of."""
    store = SqliteStore(DATASET_DIR)
    all_requests = store.load_requests(sample=False) + store.load_requests(sample=True)
    assert len(all_requests) == 537

    saw_same_day_limit = False
    saw_same_day_secondary = False

    for req in all_requests:
        scopes = store.get_case_scopes(req.case_id)
        scope_ids = [s.scope_id for s in scopes]
        deliveries = store.get_deliveries(scope_ids, req.as_of)
        for d in deliveries:
            assert d.delivery_date <= req.as_of
        delivery_ids = [d.delivery_id for d in deliveries]

        for rep in store.get_outcome_reports(delivery_ids, req.as_of, latest_only=False):
            assert rep.reported_on <= req.as_of

        for sec in store.get_secondary_reports(delivery_ids, req.as_of, latest_only=False):
            assert sec.reported_on <= req.as_of
            if sec.reported_on == req.as_of:
                saw_same_day_secondary = True

        for lim in store.get_limits_for_scopes(scope_ids, req.as_of):
            assert lim.reported_on <= req.as_of
            assert lim.is_active == (lim.effective_on <= req.as_of)
            assert lim.is_upcoming == (lim.effective_on > req.as_of)
            if lim.reported_on == req.as_of:
                saw_same_day_limit = True

        for ab in store.get_ab_tests(delivery_ids, req.as_of):
            assert ab.reported_on <= req.as_of

        for vid in store.get_video_segments(delivery_ids, req.as_of):
            assert vid.reported_on <= req.as_of

    # Confirm inclusive boundary (date == as_of) actually returns same-day records.
    assert saw_same_day_limit
    assert saw_same_day_secondary


def test_future_rows_blocked_in_synthetic_fixture(tmp_path: Path) -> None:
    """Synthetic fixture injecting post-as_of rows into every time-stamped table must hide them."""
    # Copy dataset SQLites + CSVs + briefs into tmp_path cleanly (skipping large media/)
    for item in DATASET_DIR.iterdir():
        if item.is_file():
            shutil.copy2(item, tmp_path / item.name)
    shutil.copytree(DATASET_DIR / "campaign_briefs", tmp_path / "campaign_briefs")
    (tmp_path / "media").mkdir()

    cutoff = "2026-06-05"
    target_scope = "scope_29"
    target_delivery = "delivery_03"

    # Inject one future row into each of the 6 time-stamped SQLite databases
    with sqlite3.connect(tmp_path / "delivery_report.sqlite") as conn:
        conn.execute(
            "INSERT INTO delivery_report VALUES ('delivery_future', ?, '2026-06-06', 100, 10, 10, 5, 50.0, 'ad_13')",
            (target_scope,),
        )
    with sqlite3.connect(tmp_path / "outcome_reports.sqlite") as conn:
        conn.execute(
            "INSERT INTO outcome_reports VALUES ('outcome_future', ?, 'first_fulfilled_attributed_app_order', 'outcome', 999, '2026-06-06', NULL, NULL)",
            (target_delivery,),
        )
    with sqlite3.connect(tmp_path / "secondary_reports.sqlite") as conn:
        conn.execute(
            "INSERT INTO secondary_reports VALUES ('sec_future', ?, 'seven_day_uninstall_rate', 99, 100, 7, '2026-06-06', NULL)",
            (target_delivery,),
        )
    with sqlite3.connect(tmp_path / "ad_limits.sqlite") as conn:
        conn.execute(
            "INSERT INTO ad_limits VALUES ('lim_future', ?, 'ad_13', 1.0, NULL, '2026-06-06', '2026-06-06', 'future')",
            (target_scope,),
        )
        conn.execute(
            "INSERT INTO ad_limits VALUES ('lim_upcoming_today', ?, 'ad_13', 99.0, NULL, '2026-06-08', '2026-06-05', 'announced today effective later')",
            (target_scope,),
        )
    with sqlite3.connect(tmp_path / "ab_tests.sqlite") as conn:
        conn.execute(
            "INSERT INTO ab_tests VALUES ('ab_future', 'arm_01', ?, 'rand', 'x', 'y', '2026-06-06')",
            (target_delivery,),
        )
    with sqlite3.connect(tmp_path / "video_segment_metrics.sqlite") as conn:
        conn.execute(
            "INSERT INTO video_segment_metrics VALUES ('vid_future', ?, 0, 1000, 100, 50, 99, '2026-06-06')",
            (target_delivery,),
        )

    store = SqliteStore(tmp_path)
    assert "delivery_future" not in [d.delivery_id for d in store.get_deliveries([target_scope], cutoff)]
    assert "outcome_future" not in [r.report_id for r in store.get_outcome_reports([target_delivery], cutoff, latest_only=False)]
    assert "sec_future" not in [r.report_id for r in store.get_secondary_reports([target_delivery], cutoff, latest_only=False)]

    lims = store.get_ad_limits(target_scope, "ad_13", cutoff)
    lim_ids = {l.limit_id: l for l in lims}
    assert "lim_future" not in lim_ids
    assert "lim_upcoming_today" in lim_ids
    assert lim_ids["lim_upcoming_today"].is_upcoming is True
    assert lim_ids["lim_upcoming_today"].is_active is False

    assert "ab_future" not in [a.comparison_id for a in store.get_ab_tests([target_delivery], cutoff)]
    assert "vid_future" not in [v.segment_report_id for v in store.get_video_segments([target_delivery], cutoff)]


def test_invalid_as_of_rejected() -> None:
    """Non-ISO date strings must raise ValueError instead of silently mis-comparing."""
    store = SqliteStore(DATASET_DIR)
    with pytest.raises(ValueError):
        store.get_deliveries(["scope_29"], "not-a-date")
