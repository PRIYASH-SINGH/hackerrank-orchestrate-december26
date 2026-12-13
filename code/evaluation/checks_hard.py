"""Deterministic audits for hard constraints, temporal integrity, and citation grounding.
Exists to verify 100% of cases in a run without LLM calls."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from agent.packer import D10ExtractedTerms, pack_case_evidence
from agent.validator import validate_plan
from config import AppConfig
from llm.client import GeminiClient
from store.sqlite_store import SqliteStore


class CaseAuditResult(BaseModel):
    """Per-case deterministic audit verdict."""

    case_id: str
    hard_ok: bool
    temporal_ok: bool
    grounding_ok: bool
    trace_present: bool
    errors: list[str] = Field(default_factory=list)


def _check_temporal_trace(trace_data: dict[str, Any], as_of: str) -> list[str]:
    """Verify no ledger entry or underlying SQLite record in a case trace is dated after as_of."""
    errs: list[str] = []
    if trace_data.get("as_of") and trace_data["as_of"] > as_of:
        errs.append(f"Trace as_of {trace_data['as_of']} > request as_of {as_of}")
    for entry in trace_data.get("ledger", []):
        res = entry.get("result", {})
        for key in ("deliveries", "reports", "active_limits", "upcoming_limits", "segments"):
            for item in res.get(key, []):
                for dcol in ("delivery_date", "reported_on"):
                    dval = item.get(dcol)
                    if dval and dval > as_of:
                        errs.append(f"Leak in {entry.get('tool_name')}: {dcol}={dval} > {as_of}")
    return errs


def run_deterministic_audits(
    pred_csv: Path,
    store: SqliteStore,
    cfg: AppConfig,
    *,
    sample: bool,
    trace_subdir: str,
    only_present: bool = False,
) -> list[CaseAuditResult]:
    """Audit every row in pred_csv against SqliteStore and its saved trace."""
    reqs = {r.case_id: r for r in store.load_requests(sample=sample)}
    with pred_csv.open("r", encoding="utf-8", newline="") as handle:
        preds = {r["case_id"]: r for r in csv.DictReader(handle)}

    trace_dir = cfg.repo_root / "code" / "traces" / trace_subdir
    results: list[CaseAuditResult] = []

    for cid, req in reqs.items():
        if cid not in preds:
            if only_present:
                continue
            results.append(
                CaseAuditResult(
                    case_id=cid,
                    hard_ok=False,
                    temporal_ok=False,
                    grounding_ok=False,
                    trace_present=False,
                    errors=[f"Missing prediction row for {cid}"],
                )
            )
            continue

        row = preds[cid]
        trace_path = trace_dir / f"{cid}.json"
        trace_present = trace_path.exists()
        trace_data = json.loads(trace_path.read_text(encoding="utf-8")) if trace_present else {}

        # Build deterministic packet with 0 live API calls (reusing cache/trace for D10 & creatives)
        packet = _build_audit_packet(store, cfg, cid, trace_data)
        val = validate_plan(row, packet)

        temporal_errs: list[str] = []
        grounding_errs: list[str] = []

        if trace_present:
            temporal_errs = _check_temporal_trace(trace_data, req.as_of)
            trace_sources: set[str] = set()
            for entry in trace_data.get("ledger", []):
                if entry.get("evidence_id"):
                    trace_sources.add(entry["evidence_id"])
                trace_sources.update(entry.get("source_ids", []))
            for ref in json.loads(row["evidence_refs_json"]):
                if ref["source_id"] not in trace_sources:
                    grounding_errs.append(f"Cited source_id {ref['source_id']} missing from trace ledger")
        else:
            temporal_errs.append(f"Missing trace file {trace_path.name}")
            grounding_errs.append("Cannot verify grounding without trace file")

        all_errs = list(val.errors) + temporal_errs + grounding_errs
        results.append(
            CaseAuditResult(
                case_id=cid,
                hard_ok=val.ok,
                temporal_ok=len(temporal_errs) == 0,
                grounding_ok=len(grounding_errs) == 0 and val.ok,
                trace_present=trace_present,
                errors=all_errs,
            )
        )
    return results


def _all_ads_text_or_cached(store: SqliteStore, cfg: AppConfig, case_id: str) -> bool:
    """Return True if all ads in case deliveries are text-only or already cached in creative_cache."""
    import hashlib

    req = store.get_request(case_id)
    scope_ids = [s.scope_id for s in store.get_case_scopes(case_id)]
    delivs = store.get_deliveries(scope_ids, req.as_of)
    cc_dir = cfg.cache_dir / "creative_cache"
    from tools.inspect_creative import DEFAULT_CREATIVE_PROMPT, _normalize_media_key

    ph = hashlib.sha256(DEFAULT_CREATIVE_PROMPT.encode("utf-8")).hexdigest()[:16]
    model_key = cfg.workhorse_models[0]
    for d in delivs:
        ad = store.get_ad(d.ad_id)
        if not ad.media_paths:
            continue
        mk = _normalize_media_key(ad.media_paths)
        digest = hashlib.sha256(f"{mk}|{model_key}|{ph}".encode("utf-8")).hexdigest()[:24]
        if not (cc_dir / f"media_{digest}.json").exists():
            return False
    return True


class _NoLiveSdk:
    """Stub SDK ensuring deterministic audit never triggers live network calls."""

    class _Fail:
        def __getattr__(self, name: str) -> Any:
            raise RuntimeError("Live API calls are disabled during deterministic audit")

    models = _Fail()
    files = _Fail()


def _build_audit_packet(store: SqliteStore, cfg: AppConfig, case_id: str, trace_data: dict[str, Any]) -> Any:
    """Recompute deterministic packet using trace d10_terms or cached D10/creatives (0 live API calls)."""
    d10_override = D10ExtractedTerms.model_validate(trace_data["d10_terms"]) if trace_data.get("d10_terms") else None
    if d10_override is not None and _all_ads_text_or_cached(store, cfg, case_id):
        packet, _ = pack_case_evidence(store, None, cfg, case_id, d10_terms_override=d10_override)
        return packet
    cache_client = GeminiClient(api_key="cache-only", cache_dir=cfg.cache_dir, sdk_client=_NoLiveSdk())
    try:
        packet, _ = pack_case_evidence(store, cache_client, cfg, case_id, d10_terms_override=d10_override)
        return packet
    except Exception:
        return _pack_store_only(store, cfg, case_id, d10_override=d10_override)


def _pack_store_only(
    store: SqliteStore, cfg: AppConfig, case_id: str, d10_override: D10ExtractedTerms | None = None
) -> Any:
    """Standalone deterministic packet builder working even without .cache/ (0 live API calls)."""
    from unittest.mock import MagicMock
    from llm.client import LLMResponse

    dummy = MagicMock()
    dummy.generate.return_value = LLMResponse(text='{"summary":"store-only audit"}', parsed={"summary": "store-only audit"}, model="audit")
    dummy.generate_with_fallback.return_value = LLMResponse(text='{"summary":"store-only audit"}', parsed={"summary": "store-only audit"}, model="audit")
    packet, _ = pack_case_evidence(store, dummy, cfg, case_id, d10_terms_override=d10_override)
    return packet
