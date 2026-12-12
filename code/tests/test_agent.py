"""Mocked unit tests for Phase 3 packer, D10 extractor, validator, and repair loop.
Exists to verify agent core logic and constraint enforcement with 0 live API calls."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

from agent.packer import pack_case_evidence
from agent.planner import AgentPlanOutput, run_case
from agent.validator import build_safe_fallback, validate_plan
from config import load_config
from llm.client import LLMResponse
from store.sqlite_store import SqliteStore

DATASET_DIR = Path(__file__).resolve().parent.parent.parent / "dataset"


def test_packer_and_d10_extractor_mocked(tmp_path: Path) -> None:
    """Packer retrieves <= as_of evidence, computes candidate metrics, and triggers D10 extractor on case_59."""
    cfg = load_config()
    cfg.cache_dir = tmp_path
    store = SqliteStore(DATASET_DIR)

    # Pre-seed creative cache or mock LLM for visual ads + D10 extraction
    mock_llm = MagicMock()
    mock_llm.generate.return_value = LLMResponse(
        text='{"summary": "Visual inspected"}',
        parsed={"summary": "Visual inspected", "observations": []},
        model="gemini-3.5-flash-lite",
    )
    mock_llm.generate_with_fallback.return_value = LLMResponse(
        text='{"per_ad_terms": [{"ad_id": "ad_101", "signed_contribution_per_order_usd": 6.0, "reservation_price_usd": 120.0}], "incentive_per_order_usd": 0.55, "notes": "ok"}',
        parsed={
            "per_ad_terms": [
                {"ad_id": "ad_101", "signed_contribution_per_order_usd": 6.0, "reservation_price_usd": 120.0}
            ],
            "incentive_per_order_usd": 0.55,
            "notes": "ok",
        },
        model="gemini-3.5-flash-lite",
    )

    packet, ledger = pack_case_evidence(store, mock_llm, cfg, "case_59")
    assert packet.d10_terms is not None
    assert packet.d10_terms.per_ad_terms[0].ad_id == "ad_101"
    assert len(ledger.entries) >= 8
    assert "case_59" in packet.valid_source_ids


def test_validator_catches_violations_and_safe_fallback_passes(tmp_path: Path) -> None:
    """Validator rejects ineligible/pending/overcap/uncited plans; safe fallback always validates."""
    cfg = load_config()
    cfg.cache_dir = tmp_path
    store = SqliteStore(DATASET_DIR)

    mock_llm = MagicMock()
    mock_llm.generate.return_value = LLMResponse(
        text='{"summary": "ok"}',
        parsed={"summary": "ok", "observations": []},
        model="gemini-3.5-flash-lite",
    )
    packet, _ = pack_case_evidence(store, mock_llm, cfg, "case_01")

    # Safe fallback must always pass validate_plan
    fb = build_safe_fallback(packet)
    assert validate_plan(fb, packet).ok

    # Inject violations: fund pending Seattle ad_12, exceed Boston ad_12 limit ($55), bad citation
    bad_row = dict(fb)
    bad_row["allocations_json"] = json.dumps(
        [
            {"ad_variant_id": "ad_12", "scope": {"scope_id": "scope_110"}, "allocation_usd": 70},
            {"ad_variant_id": "ad_12", "scope": {"scope_id": "scope_29"}, "allocation_usd": 110},
        ]
    )
    bad_row["unallocated_budget_usd"] = "0"
    bad_row["evidence_refs_json"] = json.dumps([{"source_id": "fake_future_id", "detail": "bad"}])

    res = validate_plan(bad_row, packet)
    assert not res.ok
    assert any("exceeds active ad_limit" in e for e in res.errors)
    assert any("pending" in e for e in res.errors)
    assert any("not found in <= as_of ledger" in e for e in res.errors)


def test_repair_loop_recovers_after_one_validation_failure(tmp_path: Path) -> None:
    """run_case repairs an initial invalid plan on retry #1 without live API calls."""
    cfg = load_config()
    cfg.cache_dir = tmp_path
    cfg.repo_root = tmp_path
    (tmp_path / "code" / "traces").mkdir(parents=True)
    store = SqliteStore(DATASET_DIR)

    # First inspect_creative call uses mock_llm.generate; planner calls mock_llm.generate too
    mock_llm = MagicMock()
    # Prepare valid fallback metrics for case_01
    mock_llm.generate.return_value = LLMResponse(
        text='{"summary": "ok"}',
        parsed={"summary": "ok", "observations": []},
        model="gemini-3.5-flash-lite",
    )
    packet, _ = pack_case_evidence(store, mock_llm, cfg, "case_01")
    eligible_sids = {s["scope_id"] for s in packet.eligible_scopes}
    dms = [
        {
            "ad_variant_id": c["ad_variant_id"],
            "scope": {"scope_id": c["scope"]["scope_id"]},
            "spend_usd": c["spend_usd"],
            "qualifying_outcomes": c["qualifying_outcomes"],
            "primary": c["primary"],
            "secondary": c["secondary"],
        }
        for c in packet.candidate_metrics
        if c["scope"]["scope_id"] in eligible_sids
    ]

    bad_plan = {
        "allocations_json": [{"ad_variant_id": "ad_12", "scope": {"scope_id": "scope_110"}, "allocation_usd": 999}],
        "unallocated_budget_usd": 0,
        "creative_recommendations_json": [],
        "comparisons_json": [],
        "evidence_refs_json": [{"source_id": "case_01", "detail": "budget"}],
        "rationale": "Initial bad over-budget plan.",
    }
    good_plan = {
        "allocations_json": [
            {"ad_variant_id": "ad_12", "scope": {"scope_id": "scope_110"}, "allocation_usd": 55},
            {"ad_variant_id": "ad_13", "scope": {"scope_id": "scope_29"}, "allocation_usd": 110},
        ],
        "unallocated_budget_usd": 15,
        "creative_recommendations_json": [],
        "comparisons_json": [],
        "evidence_refs_json": [{"source_id": "case_01", "detail": "budget"}],
        "rationale": "Valid repaired plan.",
    }

    # First call is planner initial (bad_plan), second call is repair #1 (good_plan)
    # Note: ad_13 visual inspection already cached in tmp_path from pack_case_evidence above!
    mock_llm.generate.side_effect = [
        LLMResponse(text=json.dumps(bad_plan), parsed=bad_plan, model="gemini-3.5-flash-lite", input_tokens=100, output_tokens=50),
        LLMResponse(text=json.dumps(good_plan), parsed=good_plan, model="gemini-3.5-flash-lite", input_tokens=120, output_tokens=60),
    ]

    res = run_case(store, mock_llm, cfg, "case_01", write_trace=True, trace_subdir="samples")
    assert res.validation.ok
    assert res.repair_attempts == 1
    assert res.used_fallback is False
    assert (tmp_path / "code" / "traces" / "samples" / "case_01.json").exists()
