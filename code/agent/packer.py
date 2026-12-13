"""Deterministic Case Evidence Packer with D10 LLM term extractor and D11 metric math.
Exists to enforce <= as_of retrieval, log every evidence_id to TraceLedger, and precompute exact metrics."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from config import AppConfig
from llm.client import LLMClient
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
    query_delivery,
    query_outcomes,
    query_secondary,
)

_D10_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "d10_extractor_v1.txt"


def is_indivisible_block_case(question: str, active_limits: list[dict[str, Any]]) -> bool:
    """Return True when request rules or active ad limits specify indivisible complete blocks."""
    q_low = (question or "").lower()
    if "no partial block" in q_low or "at most one complete block" in q_low:
        return True
    for lim in active_limits:
        reason_low = str(lim.get("reason") or "").lower()
        if "indivisible" in reason_low or "no partial placement" in reason_low or "full block price" in reason_low:
            return True
    return False


class AdContributionTerm(BaseModel):
    """Per-ad economic contribution terms extracted from free-text request question."""

    ad_id: str
    signed_contribution_per_order_usd: float
    reservation_price_usd: float | None = None


class D10ExtractedTerms(BaseModel):
    """Structured D10 extraction output for net_value rows lacking CSV outcome_value_usd."""

    per_ad_terms: list[AdContributionTerm] = Field(default_factory=list)
    incentive_per_order_usd: float | None = None
    notes: str = ""


class CaseEvidencePacket(BaseModel):
    """Complete as_of-filtered evidence packet passed to the single-pass planner."""

    case_id: str
    campaign_id: str
    as_of: str
    decision_deadline: str
    budget_usd: float
    objective: str
    success_event: str
    secondary_metric: str
    secondary_operator: str
    secondary_limit_pct: float
    question: str
    brief_title: str
    brief_summary: str
    eligible_scopes: list[dict[str, Any]]
    ended_scopes: list[dict[str, Any]]
    ineligible_scopes: list[dict[str, Any]]
    peer_scopes: list[dict[str, Any]]
    candidate_metrics: list[dict[str, Any]]
    active_ad_limits: list[dict[str, Any]]
    upcoming_ad_limits: list[dict[str, Any]]
    ab_comparisons: list[dict[str, Any]]
    video_segments: list[dict[str, Any]]
    creative_inspections: list[dict[str, Any]]
    peer_deliveries: list[dict[str, Any]]
    d10_terms: D10ExtractedTerms | None = None
    valid_source_ids: list[str]
    ledger_entries: list[dict[str, Any]]


def _extract_d10_terms(
    llm_client: LLMClient | None,
    cfg: AppConfig,
    question: str,
    candidate_ads: list[dict[str, Any]],
    incentive_cost_usd: float | None,
    active_ad_limits: list[dict[str, Any]] | None = None,
) -> D10ExtractedTerms | None:
    """Use cached structured-JSON LLM call to extract D10 per-ad contribution terms (no regex)."""
    if llm_client is None:
        return None
    sys_prompt = _D10_PROMPT_PATH.read_text(encoding="utf-8")
    user_prompt = (
        f"Request incentive_cost_usd: {incentive_cost_usd}\n"
        f"Question:\n{question}\n\n"
        f"Active ad limits:\n{active_ad_limits or []}\n\n"
        f"Candidate ads:\n{candidate_ads}"
    )
    resp = llm_client.generate_with_fallback(
        cfg.workhorse_models,
        user_prompt,
        system_prompt=sys_prompt,
        response_schema=D10ExtractedTerms,
        temperature=0.0,
        est_tokens=800,
    )
    if isinstance(resp.parsed, dict):
        return D10ExtractedTerms.model_validate(resp.parsed)
    return None


def pack_case_evidence(
    store: SqliteStore,
    llm_client: LLMClient | None,
    cfg: AppConfig,
    case_id: str,
    *,
    d10_terms_override: D10ExtractedTerms | None = None,
) -> tuple[CaseEvidencePacket, TraceLedger]:
    """Run all Phase 2 tools deterministically for case_id and precompute D11 candidate metrics."""
    req_ctx = get_request_context(store, case_id)
    ledger = TraceLedger(case_id=case_id, as_of=req_ctx["as_of"])

    # Re-record initial context under ledger so ev_0001 starts cleanly.
    req_ctx = get_request_context(store, case_id, ledger=ledger)
    brief = get_brief(store, req_ctx["campaign_id"], ledger=ledger)
    scope_res = get_scope(store, case_id, include_peer_context=True, ledger=ledger)
    deliv_res = query_delivery(store, case_id, include_peer=True, ledger=ledger)
    out_res = query_outcomes(store, case_id, ledger=ledger)
    sec_res = query_secondary(store, case_id, ledger=ledger)
    lim_res = get_ad_limits(store, case_id, ledger=ledger)
    ab_res = get_ab_results(store, case_id, ledger=ledger)
    vid_res = get_video_segments(store, case_id, ledger=ledger)

    ab_comparisons: list[dict[str, Any]] = []
    for comp in ab_res["comparisons"]:
        ab_comparisons.append(compare_arms(store, case_id, comp["comparison_id"], ledger=ledger))

    # Inspect creatives for every ad that appeared in the case's deliveries (cached by media_paths).
    case_delivs = [d for d in deliv_res["deliveries"] if d["ad_source"] == "campaign"]
    peer_delivs = [d for d in deliv_res["deliveries"] if d["ad_source"] == "peer"]
    ran_ad_ids = sorted({d["ad_id"] for d in deliv_res["deliveries"]})

    creative_inspections: list[dict[str, Any]] = []
    for aid in ran_ad_ids:
        creative_inspections.append(
            inspect_creative(
                store,
                llm_client,
                aid,
                model=cfg.workhorse_models,
                cache_dir=cfg.cache_dir,
                ledger=ledger,
            )
        )

    # D10 free-text net_value extractor (only triggered on the 16 scored rows with missing outcome_value_usd).
    d10_terms: D10ExtractedTerms | None = d10_terms_override
    if d10_terms is None and (
        req_ctx["flags"]["needs_question_term_extraction"] or req_ctx["flags"]["has_incentive_cost"]
    ):
        ad_meta = [
            {"ad_id": c["ad_id"], "ad_copy": c.get("ad_copy"), "brand": c.get("brand")}
            for c in creative_inspections
            if c.get("ad_source") == "campaign"
        ]
        d10_terms = _extract_d10_terms(
            llm_client,
            cfg,
            req_ctx["question"],
            ad_meta,
            req_ctx["incentive_cost_usd"],
            active_ad_limits=lim_res["active_limits"],
        )
    d10_by_ad = {t.ad_id: t for t in (d10_terms.per_ad_terms if d10_terms else [])}

    # Build lookup maps from ledger-verified tool outputs.
    out_by_did_success = {
        r["delivery_id"]: r for r in out_res["reports"] if r["event"] == req_ctx["success_event"]
    }
    sec_by_did = {r["delivery_id"]: r for r in sec_res["reports"]}
    active_lim_map = {(l["scope_id"], l["ad_id"]): l for l in lim_res["active_limits"]}
    upcoming_lim_map = {(l["scope_id"], l["ad_id"]): l for l in lim_res["upcoming_limits"]}
    scope_meta = {
        s["scope_id"]: {**s, "scope_status": "eligible"} for s in scope_res["eligible_scopes"]
    }
    for s in scope_res["ended_scopes"]:
        scope_meta[s["scope_id"]] = {**s, "scope_status": "ended"}
    for s in scope_res["ineligible_scopes"]:
        scope_meta[s["scope_id"]] = {**s, "scope_status": "ineligible"}

    # Group campaign deliveries by (scope_id, ad_id) and compute exact D11 metrics.
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for d in case_delivs:
        grouped.setdefault((d["scope_id"], d["ad_id"]), []).append(d)

    objective = req_ctx["objective"]
    primary_unit = "USD" if objective in ("cost_per_outcome", "net_value") else "count"
    candidate_metrics: list[dict[str, Any]] = []

    for (sid, aid), grp in sorted(grouped.items()):
        s_info = scope_meta.get(sid, {})
        dids = [d["delivery_id"] for d in grp]
        spend = round(sum(d["spend_usd"] for d in grp), 2)

        outs = [out_by_did_success[did] for did in dids if did in out_by_did_success]
        out_pending = (len(outs) != len(dids)) or any(o["is_pending"] for o in outs)
        qualifying = None if out_pending else sum(int(o["count"]) for o in outs)

        # Primary metric computation
        nv_per_dollar: float | None = None
        projected_outcomes: int | None = None
        if out_pending:
            p_val: float | int | None = None
            p_status = "pending"
        elif objective == "cost_per_outcome":
            if qualifying and qualifying > 0:
                p_val = round(spend / qualifying, 2)
                p_status = "confirmed"
            else:
                p_val = None
                p_status = "unavailable"
        elif objective == "max_confirmed_outcomes":
            p_val = int(qualifying or 0)
            p_status = "confirmed"
        elif objective == "net_value":
            if req_ctx["outcome_value_usd"] is not None:
                p_val = round((qualifying or 0) * float(req_ctx["outcome_value_usd"]) - spend, 2)
                nv_per_dollar = round(p_val / spend, 4) if spend > 0 else None
                p_status = "confirmed"
            elif aid in d10_by_ad:
                term = d10_by_ad[aid]
                inc = req_ctx["incentive_cost_usd"] or (d10_terms.incentive_per_order_usd if d10_terms else 0.0) or 0.0
                if term.reservation_price_usd is not None and spend > 0:
                    projected_outcomes = math.floor(term.reservation_price_usd * (qualifying or 0) / spend)
                    p_val = round(
                        projected_outcomes * (term.signed_contribution_per_order_usd - inc)
                        - term.reservation_price_usd,
                        2,
                    )
                    p_status = "projected"
                else:
                    p_val = round(
                        (qualifying or 0) * (term.signed_contribution_per_order_usd - inc) - spend,
                        2,
                    )
                    nv_per_dollar = round(p_val / spend, 4) if spend > 0 else None
                    p_status = "confirmed"
            else:
                p_val = None
                p_status = "unavailable"
        else:
            p_val = None
            p_status = "unavailable"

        # Secondary metric computation
        secs = [sec_by_did[did] for did in dids if did in sec_by_did]
        sec_pending = (len(secs) != len(dids)) or any(s["is_pending"] for s in secs)
        if sec_pending:
            sec_num = None
            sec_den = sum(int(s["denominator"]) for s in secs) if secs else None
            sec_rate = None
            sec_status = "pending"
            meets_limit = None
            settles_on = next((s.get("settles_on") for s in secs if s.get("settles_on")), None)
        else:
            sec_num = sum(int(s["numerator"]) for s in secs)
            sec_den = sum(int(s["denominator"]) for s in secs)
            sec_rate = round((sec_num / sec_den) * 100.0, 2) if sec_den > 0 else None
            sec_status = "confirmed" if sec_rate is not None else "unavailable"
            settles_on = None
            if sec_rate is None:
                meets_limit = None
            elif req_ctx["secondary_operator"] == "<=":
                meets_limit = sec_rate <= req_ctx["secondary_limit_pct"]
            else:
                meets_limit = sec_rate >= req_ctx["secondary_limit_pct"]

        act_lim = active_lim_map.get((sid, aid))
        upc_lim = upcoming_lim_map.get((sid, aid))
        scope_cap = s_info.get("max_spend_usd")
        effective_max = scope_cap
        ad_limit_below_scope_cap = False
        if act_lim is not None:
            lim_val = float(act_lim["max_spend_usd"])
            if scope_cap is None or lim_val < float(scope_cap):
                ad_limit_below_scope_cap = True
            effective_max = lim_val if effective_max is None else min(effective_max, lim_val)

        cand_item: dict[str, Any] = {
            "ad_variant_id": aid,
            "scope": {"scope_id": sid},
            "region": s_info.get("region"),
            "scope_status": s_info.get("scope_status", "unknown"),
            "eligible": s_info.get("eligible") == 1,
            "scope_max_spend_usd": scope_cap,
            "active_ad_limit_usd": act_lim["max_spend_usd"] if act_lim else None,
            "ad_limit_below_scope_cap": ad_limit_below_scope_cap,
            "upcoming_ad_limit": upc_lim,
            "effective_max_allocation_usd": effective_max,
            "delivery_ids": dids,
            "spend_usd": spend,
            "qualifying_outcomes": qualifying,
            "projected_outcomes": projected_outcomes,
            "net_value_per_dollar": nv_per_dollar,
            "secondary_settles_on": settles_on,
            "primary": {
                "name": objective,
                "value": p_val,
                "unit": primary_unit,
                "status": p_status,
            },
            "secondary": {
                "name": req_ctx["secondary_metric"],
                "value": sec_rate,
                "unit": "percent",
                "status": sec_status,
                "operator": req_ctx["secondary_operator"],
                "limit": req_ctx["secondary_limit_pct"],
                "meets_limit": meets_limit,
                "numerator": sec_num,
                "denominator": sec_den,
            },
        }
        candidate_metrics.append(cand_item)

    # Selective (a) indivisible-block projection + ranking (0 impact on other 490 cases).
    indiv_block = is_indivisible_block_case(req_ctx["question"], lim_res["active_limits"])
    if indiv_block:
        for c in candidate_metrics:
            blk = c.get("active_ad_limit_usd")
            sp = float(c.get("spend_usd") or 0.0)
            q_out = c.get("qualifying_outcomes")
            if blk is not None and sp > 0 and q_out is not None:
                c["indivisible_block_usd"] = float(blk)
                c["block_projected_outcomes"] = math.floor(float(blk) * int(q_out) / sp)
                c["indivisible_block_rule"] = (
                    "At most one complete block at active_ad_limit_usd; NO partial blocks or multi-block splits. "
                    "Choose the single affordable guardrail-passing block maximizing block_projected_outcomes."
                )

    # Sort candidates so eligible, guardrail-passing, best-objective options appear first.
    def _sort_key(c: dict[str, Any]) -> tuple[int, int, float]:
        is_elig = 0 if (c["eligible"] and c["scope_status"] == "eligible") else 1
        passes = 0 if c["secondary"]["meets_limit"] is True else (1 if c["secondary"]["status"] == "pending" else 2)
        pval = c["primary"]["value"]
        if indiv_block and c.get("block_projected_outcomes") is not None:
            obj_rank = -float(c["block_projected_outcomes"])
        elif pval is None:
            obj_rank = 1e9
        elif objective == "cost_per_outcome":
            obj_rank = float(pval)
        elif objective == "net_value" and c["net_value_per_dollar"] is not None:
            obj_rank = -float(c["net_value_per_dollar"])
        else:
            obj_rank = -float(pval)
        return (is_elig, passes, obj_rank)

    candidate_metrics.sort(key=_sort_key)

    valid_ids: set[str] = set()
    for entry in ledger.entries:
        valid_ids.add(entry.evidence_id)
        valid_ids.update(entry.source_ids)

    packet = CaseEvidencePacket(
        case_id=case_id,
        campaign_id=req_ctx["campaign_id"],
        as_of=req_ctx["as_of"],
        decision_deadline=req_ctx["decision_deadline"],
        budget_usd=req_ctx["budget_usd"],
        objective=objective,
        success_event=req_ctx["success_event"],
        secondary_metric=req_ctx["secondary_metric"],
        secondary_operator=req_ctx["secondary_operator"],
        secondary_limit_pct=req_ctx["secondary_limit_pct"],
        question=req_ctx["question"],
        brief_title=brief["title"],
        brief_summary=brief["content"][:500],
        eligible_scopes=scope_res["eligible_scopes"],
        ended_scopes=scope_res["ended_scopes"],
        ineligible_scopes=scope_res["ineligible_scopes"],
        peer_scopes=scope_res["peer_scopes"],
        candidate_metrics=candidate_metrics,
        active_ad_limits=lim_res["active_limits"],
        upcoming_ad_limits=lim_res["upcoming_limits"],
        ab_comparisons=ab_comparisons,
        video_segments=vid_res["segments"],
        creative_inspections=creative_inspections,
        peer_deliveries=peer_delivs,
        d10_terms=d10_terms,
        valid_source_ids=sorted(valid_ids),
        ledger_entries=[e.model_dump() for e in ledger.entries],
    )
    return packet, ledger
