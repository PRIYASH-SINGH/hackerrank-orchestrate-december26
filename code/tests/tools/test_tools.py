"""Unit tests for every Phase 2 tool in code/tools/ (zero live API calls).
Exists to verify evidence_id ledger tracking, as_of enforcement, stats, and VLM caching."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from llm.client import LLMResponse
from store.sqlite_store import SqliteStore
from tools import (
    TraceLedger,
    compare_arms,
    get_ab_results,
    get_ad_limits,
    get_brief,
    get_request_context,
    get_scope,
    get_video_segments,
    inspect_creative,
    propose_test,
    query_delivery,
    query_outcomes,
    query_secondary,
)

DATASET_DIR = Path(__file__).resolve().parent.parent.parent.parent / "dataset"


def test_core_retrieval_tools_and_ledger() -> None:
    """Core retrieval tools return valid evidence_ids, D10 flags, and respect as_of."""
    store = SqliteStore(DATASET_DIR)
    ledger = TraceLedger(case_id="case_01", as_of="2026-06-05")

    req = get_request_context(store, "case_01", ledger=ledger)
    assert req["evidence_id"] == "ev_0001"
    assert req["flags"]["needs_question_term_extraction"] is False

    # D10 flags on scored net_value / incentive cases
    req_36 = get_request_context(store, "case_36")
    assert req_36["flags"]["needs_question_term_extraction"] is True
    req_59 = get_request_context(store, "case_59")
    assert req_59["flags"]["has_incentive_cost"] is True

    brief = get_brief(store, req["campaign_id"], ledger=ledger)
    assert brief["evidence_id"] == "ev_0002"
    assert "Starbucks" in brief["title"]

    scope = get_scope(store, "case_01", include_peer_context=True, ledger=ledger)
    assert len(scope["eligible_scopes"]) == 2
    assert len(scope["peer_scopes"]) >= 1

    # Ended scope (max_spend_usd == 0.0) in case_03
    scope_03 = get_scope(store, "case_03")
    assert any(s["scope_id"] == "scope_115" for s in scope_03["ended_scopes"])

    deliv = query_delivery(store, "case_01", ledger=ledger)
    assert deliv["count"] == 4

    outcomes = query_outcomes(store, "case_01", ledger=ledger)
    assert all(r["reported_on"] <= "2026-06-05" for r in outcomes["reports"])

    secs = query_secondary(store, "case_01", ledger=ledger)
    assert all(r["reported_on"] <= "2026-06-05" for r in secs["reports"])
    d4_sec = next(r for r in secs["reports"] if r["delivery_id"] == "delivery_04")
    assert d4_sec["is_pending"] is True and d4_sec["rate_pct"] is None

    lims = get_ad_limits(store, "case_01", scope_id="scope_110", ad_id="ad_12", ledger=ledger)
    assert len(lims["active_limits"]) == 1
    assert lims["active_limits"][0]["max_spend_usd"] == 55.0

    # D8 active vs upcoming limits on case_62
    lims_62 = get_ad_limits(store, "case_62", scope_id="scope_674", ad_id="ad_135")
    assert lims_62["active_limits"][0]["max_spend_usd"] == 0.0
    assert len(lims_62["upcoming_limits"]) == 1
    assert lims_62["upcoming_limits"][0]["max_spend_usd"] == 125.0

    assert len(ledger.entries) == 7


def test_ab_results_compare_arms_video_and_propose_test() -> None:
    """A/B comparison helper computes stats + confounders; video segments and propose_test format cleanly."""
    store = SqliteStore(DATASET_DIR)

    # Isolated Boston A/B test (case_01)
    ab_01 = get_ab_results(store, "case_01")
    assert ab_01["count"] == 1
    cmp_01 = compare_arms(store, "case_01", "ab-test_01")
    assert cmp_01["comparable_for_isolated_element"] is True
    assert cmp_01["cost_per_outcome_diff_b_minus_a"] == 3.0
    assert cmp_01["outcome_per_impression_stats"]["ci_95"] is not None

    # Confounded CHAGEE A/B test (case_32: varied both flavor and cup count)
    cmp_32 = compare_arms(store, "case_32", "ab-test_32")
    assert cmp_32["comparable_for_isolated_element"] is False
    assert cmp_32["confounders"]

    # Video segments
    vids = get_video_segments(store, "case_01", ad_id="ad_13")
    seg_02 = next(s for s in vids["segments"] if s["segment_report_id"] == "video-segment_02")
    assert seg_02["timestamp_range"] == "00:03–00:04"
    assert seg_02["cta_clicks"] == 36

    # Test proposal with cost & deadline check
    prop = propose_test(
        arms=["A", "B"],
        varied=["opening shot"],
        held_fixed=["copy", "audience"],
        decision_rule="Switch if CPO drops and uninstalls <= 10%.",
        arm_costs_usd=[25.0, 25.0],
        available_for_test_usd=60.0,
        delivery_days=2,
        reporting_window_days=3,
        as_of="2026-06-05",
        result_needed_by="2026-06-12",
    )
    assert prop["proposal"]["estimated_cost_usd"] == 50.0
    assert prop["proposal"]["fits_budget"] is True
    assert prop["proposal"]["fits_deadline"] is True


def test_inspect_creative_text_carousel_video_and_cache(tmp_path: Path) -> None:
    """inspect_creative skips VLM for text-only, passes all carousel frames, and caches by (ad_id, model, prompt)."""
    store = SqliteStore(DATASET_DIR)

    # 1. Text-only ad -> 0 VLM calls even with llm_client=None
    res_text = inspect_creative(store, None, "ad_12", cache_dir=tmp_path)
    assert res_text["vlm_skipped"] is True
    assert res_text["media_type"] == "text_only"

    # 2. Carousel ad (ad_103 has 3 images) -> passes all 3 frames, caches result
    mock_llm = MagicMock()
    mock_llm.generate.return_value = LLMResponse(
        text='{"summary": "Three tea cups carousel"}',
        parsed={"summary": "Three tea cups carousel", "observations": ["shows 3 cups"]},
        model="gemini-3.5-flash-lite",
        input_tokens=300,
        output_tokens=20,
    )
    res_car1 = inspect_creative(store, mock_llm, "ad_103", cache_dir=tmp_path)
    assert res_car1["media_type"] == "carousel"
    assert len(mock_llm.generate.call_args.kwargs["media_paths"]) == 3
    assert mock_llm.generate.call_count == 1

    # Second call for same ad_id hits creative cache (0 extra LLM calls)
    res_car2 = inspect_creative(store, mock_llm, "ad_103", cache_dir=tmp_path)
    assert res_car2["cached"] is True
    assert mock_llm.generate.call_count == 1

    # Different ad_id sharing the exact same media_path (ad_104 shares ad_103's 3-frame carousel) also hits cache!
    res_car_shared = inspect_creative(store, mock_llm, "ad_104", cache_dir=tmp_path)
    assert res_car_shared["cached"] is True
    assert res_car_shared["ad_id"] == "ad_104"
    assert mock_llm.generate.call_count == 1

    # 3. Video ad (ad_13) -> calls generate with .mp4 path
    res_vid = inspect_creative(store, mock_llm, "ad_13", cache_dir=tmp_path)
    assert res_vid["media_type"] == "video"
    assert mock_llm.generate.call_count == 2
