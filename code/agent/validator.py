"""Deterministic hard-constraint validator and safe fallback builder for agent plans.
Exists so no invalid, over-budget, ineligible, pending-funded, or uncited plan ever passes."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from agent.packer import CaseEvidencePacket, is_indivisible_block_case
from schema import validate_output_row


class ValidationResult(BaseModel):
    """Outcome of deterministic validation on one rendered output row."""

    ok: bool
    errors: list[str] = Field(default_factory=list)


def validate_plan(row: dict[str, Any], packet: CaseEvidencePacket) -> ValidationResult:
    """Validate schema, eligibility, caps, active ad limits, guardrails, exact metrics, and citations."""
    ok_schema, errors = validate_output_row(row, expected_budget_usd=packet.budget_usd)
    if not ok_schema:
        return ValidationResult(ok=False, errors=errors)

    eligible_caps = {s["scope_id"]: s.get("max_spend_usd") for s in packet.eligible_scopes}
    ended_ids = {s["scope_id"] for s in packet.ended_scopes}
    ineligible_ids = {s["scope_id"] for s in packet.ineligible_scopes}
    active_limits = {(l["scope_id"], l["ad_id"]): float(l["max_spend_usd"]) for l in packet.active_ad_limits}
    cand_map = {(c["ad_variant_id"], c["scope"]["scope_id"]): c for c in packet.candidate_metrics}
    valid_sources = set(packet.valid_source_ids)

    # Identify campaign vs peer ad IDs from creative_inspections / candidate_metrics.
    peer_ads = {c["ad_id"] for c in packet.creative_inspections if c.get("ad_source") == "peer"}

    # 1. Check allocations against eligibility, peer ads, scope caps, active ad limits, and guardrails.
    allocs = json.loads(row["allocations_json"])
    scope_totals: dict[str, float] = {}
    for a in allocs:
        sid = a["scope"]["scope_id"]
        aid = a["ad_variant_id"]
        amt = float(a["allocation_usd"])
        if amt <= 0:
            errors.append(f"Allocation for ({aid}, {sid}) must be > 0 (omit zero allocations).")
            continue
        if aid in peer_ads:
            errors.append(f"Cannot allocate to peer ad {aid}.")
        if sid in ended_ids:
            errors.append(f"Scope {sid} has max_spend_usd=0.0 (ended buy); cannot allocate.")
        elif sid in ineligible_ids or sid not in eligible_caps:
            errors.append(f"Scope {sid} is ineligible for case {packet.case_id}.")

        scope_totals[sid] = scope_totals.get(sid, 0.0) + amt

        if (sid, aid) in active_limits and amt > active_limits[(sid, aid)] + 1e-6:
            errors.append(
                f"Allocation ${amt} for ({aid}, {sid}) exceeds active ad_limit ${active_limits[(sid, aid)]}."
            )

        cand = cand_map.get((aid, sid))
        if cand is not None:
            sec = cand["secondary"]
            if sec["status"] == "pending":
                errors.append(f"Cannot allocate ${amt} to ({aid}, {sid}) while secondary metric is pending.")
            elif sec["meets_limit"] is False:
                errors.append(f"Cannot allocate ${amt} to ({aid}, {sid}): fails secondary limit.")

    for sid, total in scope_totals.items():
        cap = eligible_caps.get(sid)
        if cap is not None and total > float(cap) + 1e-6:
            errors.append(f"Total allocation ${total} in {sid} exceeds scope max_spend_usd ${cap}.")

    if is_indivisible_block_case(packet.question, packet.active_ad_limits):
        if len(allocs) > 1:
            errors.append(
                f"Indivisible-block request allows at most one complete block (booked {len(allocs)})."
            )
        for a in allocs:
            sid = a["scope"]["scope_id"]
            aid = a["ad_variant_id"]
            amt = float(a["allocation_usd"])
            if amt <= 0:
                continue
            if (sid, aid) not in active_limits:
                errors.append(
                    f"Indivisible-block request requires a signed block limit for ({aid}, {sid})."
                )
            elif abs(amt - active_limits[(sid, aid)]) > 1e-2:
                errors.append(
                    f"Partial block not allowed for ({aid}, {sid}): allocated ${amt} != signed block amount ${active_limits[(sid, aid)]}."
                )

    # 2. Check decision_metrics_json exact match against deterministically computed candidate_metrics.
    dms = json.loads(row["decision_metrics_json"])
    for dm in dms:
        aid = dm["ad_variant_id"]
        sid = dm["scope"]["scope_id"]
        cand = cand_map.get((aid, sid))
        if cand is None:
            errors.append(f"decision_metrics_json entry ({aid}, {sid}) has no matching ledger candidate.")
            continue
        exp_p = cand["primary"]
        got_p = dm["primary"]
        if got_p["status"] != exp_p["status"]:
            errors.append(f"({aid}, {sid}) primary.status={got_p['status']} != ledger {exp_p['status']}")
        elif exp_p["value"] is None and got_p["value"] is not None:
            errors.append(f"({aid}, {sid}) primary.value must be null when {exp_p['status']}, not {got_p['value']}")
        elif exp_p["value"] is not None and (
            got_p["value"] is None or abs(float(got_p["value"]) - float(exp_p["value"])) > 0.02
        ):
            errors.append(f"({aid}, {sid}) primary.value={got_p['value']} != ledger {exp_p['value']}")

        exp_s = cand["secondary"]
        got_s = dm["secondary"]
        if got_s["status"] != exp_s["status"]:
            errors.append(f"({aid}, {sid}) secondary.status={got_s['status']} != ledger {exp_s['status']}")
        elif exp_s["status"] == "pending":
            if got_s["value"] is not None or got_s["meets_limit"] is not None:
                errors.append(f"({aid}, {sid}) pending secondary metric must use null value and meets_limit, never 0")
        elif exp_s["value"] is not None and (
            got_s["value"] is None or abs(float(got_s["value"]) - float(exp_s["value"])) > 0.02
        ):
            errors.append(f"({aid}, {sid}) secondary.value={got_s['value']} != ledger {exp_s['value']}")
        if got_s["meets_limit"] != exp_s["meets_limit"]:
            errors.append(f"({aid}, {sid}) secondary.meets_limit={got_s['meets_limit']} != ledger {exp_s['meets_limit']}")

    # 3. Check evidence citations exist in TraceLedger (temporal integrity).
    refs = json.loads(row["evidence_refs_json"])
    if not refs:
        errors.append("evidence_refs_json must contain at least one citation from valid_source_ids.")
    for ref in refs:
        if ref["source_id"] not in valid_sources:
            errors.append(f"Cited source_id '{ref['source_id']}' not found in <= as_of ledger.")

    for cr in json.loads(row["creative_recommendations_json"]):
        src = cr.get("source_id")
        if src and src not in valid_sources:
            errors.append(f"Creative recommendation source_id '{src}' not found in <= as_of ledger.")

    return ValidationResult(ok=len(errors) == 0, errors=errors)


def build_safe_fallback(packet: CaseEvidencePacket) -> dict[str, Any]:
    """Fail-safe fallback plan leaving 100% of budget unallocated with exact ledger metrics."""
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
    refs = [{"source_id": packet.case_id, "detail": f"Safe fallback at as_of {packet.as_of}; budget held unallocated."}]
    return {
        "case_id": packet.case_id,
        "allocations_json": "[]",
        "unallocated_budget_usd": _fmt_num(packet.budget_usd),
        "decision_metrics_json": json.dumps(dms, ensure_ascii=False, separators=(",", ":")),
        "creative_recommendations_json": "[]",
        "comparisons_json": "[]",
        "evidence_refs_json": json.dumps(refs, ensure_ascii=False, separators=(",", ":")),
        "rationale": f"Hold budget (${packet.budget_usd}) unallocated after validation fallback at cutoff {packet.as_of}.",
    }


def _fmt_num(val: float) -> int | float:
    return int(val) if float(val).is_integer() else round(val, 2)
