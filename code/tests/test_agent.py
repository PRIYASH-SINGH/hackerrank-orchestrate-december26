"""Mocked unit tests for Phase 3 packer, D10 extractor, validator, and repair loop.
Exists to verify agent core logic and constraint enforcement with 0 live API calls."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from agent.packer import pack_case_evidence
from agent.planner import AgentPlanOutput, run_case
from agent.validator import build_safe_fallback, validate_plan
from config import load_config
from llm.client import GeminiClient, LLMResponse
from llm.quota import ModelLimits, QuotaManager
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


def test_strong_tier_exhaustion_overflows_to_workhorse(tmp_path: Path) -> None:
    """When strong-tier RPD is exhausted on repair #2, planner overflows to Flash-Lite without failing."""
    cfg = load_config()
    cfg.cache_dir = tmp_path / ".cache"
    cfg.repo_root = tmp_path
    store = SqliteStore(DATASET_DIR)

    # Exhaust all strong-tier models immediately; leave workhorse open.
    overrides = {
        m: ModelLimits(rpm=10, tpm=100_000, rpd=0)
        for m in (cfg.strong_models + cfg.strong_nonblocking_fallback)
    }
    overrides["gemini-3.5-flash-lite"] = ModelLimits(rpm=20, tpm=250_000, rpd=10)
    qm = QuotaManager(cfg.cache_dir, overrides=overrides)

    bad_plan = {
        "allocations_json": [{"ad_variant_id": "ad_12", "scope": {"scope_id": "scope_110"}, "allocation_usd": 999}],
        "unallocated_budget_usd": 0,
        "creative_recommendations_json": [],
        "comparisons_json": [],
        "evidence_refs_json": [{"source_id": "case_01", "detail": "budget"}],
        "rationale": "Bad plan",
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
        "rationale": "Recovered on overflow.",
    }

    plan_calls = [0]

    def _fake_generate(model: str, contents: object, config: object) -> SimpleNamespace:
        # Visual creative inspection for ad_13
        if getattr(config, "response_json_schema", None) and "opening_scene" in json.dumps(config.response_json_schema):
            return SimpleNamespace(
                text='{"summary":"video"}',
                usage_metadata=SimpleNamespace(prompt_token_count=20, candidates_token_count=5),
            )
        plan_calls[0] += 1
        # Initial + repair #1 fail validation; repair #2 (overflow to workhorse) succeeds.
        payload = bad_plan if plan_calls[0] <= 2 else good_plan
        return SimpleNamespace(
            text=json.dumps(payload),
            usage_metadata=SimpleNamespace(prompt_token_count=50, candidates_token_count=20),
        )

    sdk = MagicMock()
    sdk.files.upload.return_value = SimpleNamespace(name="files/v", state=SimpleNamespace(name="ACTIVE"))
    sdk.models.generate_content.side_effect = _fake_generate
    client = GeminiClient(api_key="dummy", cache_dir=cfg.cache_dir, quota=qm, sdk_client=sdk)

    res = run_case(store, client, cfg, "case_01", write_trace=False)
    assert res.validation.ok
    assert res.repair_attempts == 2
    assert res.used_fallback is False
    assert res.models_used[-1] == "gemini-3.5-flash-lite"


def test_bare_main_defaults_to_scored(tmp_path: Path, monkeypatch) -> None:
    """Calling main([]) with no flags must default to --scored -> output_csv_path."""
    import main as cli_main

    cfg = load_config()
    cfg.cache_dir = tmp_path / ".cache"
    cfg.output_csv_path = tmp_path / "output.csv"
    captured: dict[str, object] = {}

    def _fake_run_batch(store, client, c, *, sample, limit, force, out_csv, cp_name):
        captured["sample"] = sample
        captured["out_csv"] = out_csv
        captured["cp_name"] = cp_name
        return 0

    monkeypatch.setattr(cli_main, "load_config", lambda: cfg)
    monkeypatch.setattr(cli_main, "GeminiClient", lambda *a, **kw: MagicMock())
    monkeypatch.setattr(cli_main, "_run_batch", _fake_run_batch)

    rc = cli_main.main([])
    assert rc == 0
    assert captured["sample"] is False
    assert captured["out_csv"] == cfg.output_csv_path
    assert captured["cp_name"] == "scored.jsonl"


def test_mid_batch_workhorse_failover_and_checkpoints(tmp_path: Path, monkeypatch) -> None:
    """When 3.5-flash-lite exhausts RPD mid-batch, scored run fails over cleanly to 3.1-flash-lite with checkpoints & traces."""
    import main as cli_main

    cfg = load_config()
    cfg.cache_dir = tmp_path / ".cache"
    cfg.repo_root = tmp_path
    cfg.output_csv_path = tmp_path / "output.csv"
    store = SqliteStore(DATASET_DIR)

    # Allow 2 calls on 3.5-flash-lite (case_36 D10 + case_36 planner), then force 3.1-flash-lite for case_37
    overrides = {
        "gemini-3.5-flash-lite": ModelLimits(rpm=50, tpm=500_000, rpd=2),
        "gemini-3.1-flash-lite": ModelLimits(rpm=50, tpm=500_000, rpd=20),
    }
    qm = QuotaManager(cfg.cache_dir, overrides=overrides)

    # Pre-seed creative cache for all visual ads (including peer) of first 2 scored cases so only planner/D10 calls hit quota
    from tools import query_delivery
    scored_2 = store.load_requests(sample=False)[:2]
    for r in scored_2:
        for d in query_delivery(store, r.case_id, include_peer=True)["deliveries"]:
            ad = store.get_ad(d["ad_id"])
            if ad.media_paths:
                import hashlib
                from tools.inspect_creative import DEFAULT_CREATIVE_PROMPT, _normalize_media_key

                cc_dir = cfg.cache_dir / "creative_cache"
                cc_dir.mkdir(parents=True, exist_ok=True)
                ph = hashlib.sha256(DEFAULT_CREATIVE_PROMPT.encode("utf-8")).hexdigest()[:16]
                mk = _normalize_media_key(ad.media_paths)
                dig = hashlib.sha256(f"{mk}|gemini-3.5-flash-lite|{ph}".encode("utf-8")).hexdigest()[:24]
                (cc_dir / f"media_{dig}.json").write_text(
                    json.dumps({"media_key": mk, "media_type": "image", "model": "gemini-3.5-flash-lite", "inspection": {"summary": "cached"}}),
                    encoding="utf-8",
                )

    def _fake_gen(model: str, contents: object, config: object) -> SimpleNamespace:
        schema_str = json.dumps(getattr(config, "response_json_schema", {}) or {})
        if "per_ad_terms" in schema_str:
            out = {"per_ad_terms": [{"ad_id": "ad_09", "signed_contribution_per_order_usd": 22.0, "reservation_price_usd": None}, {"ad_id": "ad_11", "signed_contribution_per_order_usd": 25.0, "reservation_price_usd": None}], "notes": "ok"}
        else:
            # Find which case_id is in prompt
            cid = scored_2[0].case_id if scored_2[0].case_id in str(contents) else scored_2[1].case_id
            req = store.get_request(cid)
            out = {
                "allocations_json": [],
                "unallocated_budget_usd": req.budget_usd,
                "creative_recommendations_json": [],
                "comparisons_json": [],
                "evidence_refs_json": [{"source_id": cid, "detail": "hold"}],
                "rationale": "Hold budget cleanly.",
            }
        return SimpleNamespace(text=json.dumps(out), usage_metadata=SimpleNamespace(prompt_token_count=40, candidates_token_count=15))

    sdk = MagicMock()
    sdk.models.generate_content.side_effect = _fake_gen
    client = GeminiClient(api_key="dummy", cache_dir=cfg.cache_dir, quota=qm, sdk_client=sdk)

    monkeypatch.setattr(cli_main, "load_config", lambda: cfg)
    monkeypatch.setattr(cli_main, "GeminiClient", lambda *a, **kw: client)

    rc = cli_main.main(["--scored", "--limit", "2"])
    assert rc == 0
    assert cfg.output_csv_path.exists()
    cp_lines = (cfg.cache_dir / "checkpoints" / "scored.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(cp_lines) == 2
    models_across = [m for line in cp_lines for m in json.loads(line)["models_used"]]
    assert "gemini-3.5-flash-lite" in models_across
    assert "gemini-3.1-flash-lite" in models_across
    for r in scored_2:
        assert (tmp_path / "code" / "traces" / "scored" / f"{r.case_id}.json").exists()


def test_indivisible_block_validator_and_selective_packer_annotations(tmp_path: Path) -> None:
    """Validator rejects partial/multi-block splits and packer annotates only block/forward-cap cases."""
    cfg = load_config()
    cfg.cache_dir = tmp_path
    store = SqliteStore(DATASET_DIR)

    mock_llm = MagicMock()
    mock_llm.generate.return_value = LLMResponse(
        text='{"summary": "ok"}',
        parsed={"summary": "ok", "observations": []},
        model="gemini-3.5-flash-lite",
    )

    # 1. Unaffected sample case has zero block/forward-cap annotations
    pkt_ok, _ = pack_case_evidence(store, mock_llm, cfg, "case_01")
    for c in pkt_ok.candidate_metrics:
        assert "block_projected_outcomes" not in c
        assert "forward_cap_note" not in c

    # 2. Indivisible-block case annotates block_projected_outcomes & enforces single complete block
    pkt_blk, _ = pack_case_evidence(store, mock_llm, cfg, "case_54")
    cands_blk = [c for c in pkt_blk.candidate_metrics if c["eligible"]]
    assert cands_blk[0]["block_projected_outcomes"] > cands_blk[1]["block_projected_outcomes"]
    assert "indivisible_block_rule" in cands_blk[0]

    fb_blk = build_safe_fallback(pkt_blk)
    bad_partial = dict(fb_blk)
    bad_partial["allocations_json"] = json.dumps(
        [{"ad_variant_id": cands_blk[0]["ad_variant_id"], "scope": cands_blk[0]["scope"], "allocation_usd": 89.0}]
    )
    bad_partial["unallocated_budget_usd"] = str(pkt_blk.budget_usd - 89.0)
    res_partial = validate_plan(bad_partial, pkt_blk)
    assert not res_partial.ok
    assert any("Partial block not allowed" in e for e in res_partial.errors)

    bad_multi = dict(fb_blk)
    bad_multi["allocations_json"] = json.dumps(
        [
            {"ad_variant_id": cands_blk[1]["ad_variant_id"], "scope": cands_blk[1]["scope"], "allocation_usd": cands_blk[1]["active_ad_limit_usd"]},
            {"ad_variant_id": cands_blk[0]["ad_variant_id"], "scope": cands_blk[0]["scope"], "allocation_usd": pkt_blk.budget_usd - cands_blk[1]["active_ad_limit_usd"]},
        ]
    )
    bad_multi["unallocated_budget_usd"] = "0"
    res_multi = validate_plan(bad_multi, pkt_blk)
    assert not res_multi.ok
    assert any("at most one complete block" in e for e in res_multi.errors)

    # Single complete block passes validator
    good_blk = dict(fb_blk)
    blk_amt = cands_blk[0]["active_ad_limit_usd"]
    good_blk["allocations_json"] = json.dumps(
        [{"ad_variant_id": cands_blk[0]["ad_variant_id"], "scope": cands_blk[0]["scope"], "allocation_usd": blk_amt}]
    )
    good_blk["unallocated_budget_usd"] = str(pkt_blk.budget_usd - blk_amt)
    assert validate_plan(good_blk, pkt_blk).ok

    # 3. Non-block cases (including single-scope forward-cap) remain completely untouched
    pkt_fwd, _ = pack_case_evidence(store, mock_llm, cfg, "case_535")
    for c in pkt_fwd.candidate_metrics:
        assert "block_projected_outcomes" not in c
        assert "forward_cap_note" not in c
