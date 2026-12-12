"""Single-pass structured-JSON planner with 2-pass targeted repair loop and trace recorder.
Exists to generate grounded campaign plans within free-tier quota and guarantee valid output."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from agent.packer import CaseEvidencePacket, pack_case_evidence
from agent.validator import ValidationResult, build_safe_fallback, validate_plan
from config import AppConfig
from llm.client import GeminiClient, LLMClient
from schema import (
    AllocationItem,
    ComparisonItem,
    CreativeRecommendationItem,
    DecisionMetricItem,
    EvidenceRefItem,
)
from store.sqlite_store import SqliteStore

_PLANNER_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "planner_v2.txt"
_REPAIR_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "repair_v1.txt"


class AgentPlanOutput(BaseModel):
    """Structured JSON schema returned by the Gemini planner (metrics attached from ledger)."""

    model_config = ConfigDict(extra="forbid")
    allocations_json: list[AllocationItem] = Field(default_factory=list)
    unallocated_budget_usd: float = Field(ge=0.0)
    creative_recommendations_json: list[CreativeRecommendationItem] = Field(default_factory=list)
    comparisons_json: list[ComparisonItem] = Field(default_factory=list)
    evidence_refs_json: list[EvidenceRefItem] = Field(default_factory=list)
    rationale: str = Field(min_length=1)


class AgentResult(BaseModel):
    """Rendered output row plus metadata for traces and usage accounting."""

    case_id: str
    row: dict[str, Any]
    validation: ValidationResult
    used_fallback: bool = False
    repair_attempts: int = 0
    models_used: list[str] = Field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    api_calls_live: int = 0


def _build_decision_metrics(packet: CaseEvidencePacket) -> list[dict[str, Any]]:
    """Build exact schema-compliant decision_metrics_json items from ledger candidate_metrics."""
    items: list[dict[str, Any]] = []
    for c in packet.candidate_metrics:
        if c.get("scope_status") not in ("eligible", "ended"):
            continue
        items.append(
            DecisionMetricItem(
                ad_variant_id=c["ad_variant_id"],
                scope={"scope_id": c["scope"]["scope_id"]},
                primary=c["primary"],
                secondary=c["secondary"],
                spend_usd=c["spend_usd"],
                qualifying_outcomes=c["qualifying_outcomes"],
            ).model_dump(exclude_none=False)
        )
    return items


def _render_row(case_id: str, plan: AgentPlanOutput, packet: CaseEvidencePacket) -> dict[str, Any]:
    """Render an AgentPlanOutput into the exact 8 compact single-line CSV columns."""
    unalloc = plan.unallocated_budget_usd
    unalloc_str = str(int(unalloc)) if float(unalloc).is_integer() else str(round(unalloc, 2))

    creative_recs: list[dict[str, Any]] = []
    for c in plan.creative_recommendations_json:
        d = c.model_dump(exclude_none=True)
        d["ad_variant_id"] = c.ad_variant_id  # Preserve null for new creative ideas.
        creative_recs.append(d)

    comparisons: list[dict[str, Any]] = []
    for c in plan.comparisons_json:
        d = c.model_dump(exclude_none=True)
        d["comparison_id"] = c.comparison_id  # Preserve null for proposed tests.
        comparisons.append(d)

    return {
        "case_id": case_id,
        "allocations_json": json.dumps(
            [a.model_dump() for a in plan.allocations_json], ensure_ascii=False, separators=(",", ":")
        ),
        "unallocated_budget_usd": unalloc_str,
        "decision_metrics_json": json.dumps(
            _build_decision_metrics(packet),
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        "creative_recommendations_json": json.dumps(creative_recs, ensure_ascii=False, separators=(",", ":")),
        "comparisons_json": json.dumps(comparisons, ensure_ascii=False, separators=(",", ":")),
        "evidence_refs_json": json.dumps(
            [e.model_dump() for e in plan.evidence_refs_json], ensure_ascii=False, separators=(",", ":")
        ),
        "rationale": " ".join(plan.rationale.split()),
    }


def _compact_packet_for_prompt(packet: CaseEvidencePacket) -> str:
    """Serialize CaseEvidencePacket concisely to keep prompt tokens lean and focused."""
    data = packet.model_dump(exclude={"ledger_entries"})
    # Keep only eligible + ended candidates in main table; summarize ineligible separately.
    data["candidate_metrics"] = [
        c for c in data["candidate_metrics"] if c.get("scope_status") in ("eligible", "ended")
    ]
    compact_creatives = []
    for c in data["creative_inspections"]:
        insp = c.get("inspection") or {}
        compact_creatives.append(
            {
                "ad_id": c["ad_id"],
                "ad_source": c.get("ad_source"),
                "brand": c.get("brand"),
                "media_type": c.get("media_type"),
                "ad_copy": c.get("ad_copy"),
                "cta": c.get("cta"),
                "summary": insp.get("summary"),
                "opening_scene": insp.get("opening_scene"),
                "product_shown": insp.get("product_shown"),
                "on_screen_text": insp.get("on_screen_text"),
            }
        )
    data["creative_inspections"] = compact_creatives
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def run_case(
    store: SqliteStore,
    llm_client: LLMClient,
    cfg: AppConfig,
    case_id: str,
    *,
    write_trace: bool = True,
    trace_subdir: str = "samples",
    model_override: list[str] | None = None,
) -> AgentResult:
    """Pack evidence, run 1 reasoning call + up to 2 repairs, validate, and save trace."""
    packet, ledger = pack_case_evidence(store, llm_client, cfg, case_id)
    sys_prompt = _PLANNER_PROMPT_PATH.read_text(encoding="utf-8")
    evidence_str = _compact_packet_for_prompt(packet)
    primary_models = model_override or cfg.workhorse_models

    models_used: list[str] = []
    in_tok = 0
    out_tok = 0
    live_calls = 0

    def _call(models: list[str], prompt: str, nb: list[str] | None = None) -> tuple[AgentPlanOutput | None, str]:
        nonlocal in_tok, out_tok, live_calls
        if isinstance(llm_client, GeminiClient):
            resp = llm_client.generate_with_fallback(
                models,
                prompt,
                system_prompt=sys_prompt,
                response_schema=AgentPlanOutput,
                temperature=cfg.temperature,
                est_tokens=max(1500, len(prompt) // 4),
                nonblocking_models=nb,
            )
        else:
            resp = llm_client.generate(
                models[0],
                prompt,
                system_prompt=sys_prompt,
                response_schema=AgentPlanOutput,
                temperature=cfg.temperature,
            )
        models_used.append(resp.model)
        in_tok += resp.input_tokens
        out_tok += resp.output_tokens
        if not resp.cached:
            live_calls += 1
        try:
            raw_obj = resp.parsed if isinstance(resp.parsed, dict) else json.loads(resp.text)
            return AgentPlanOutput.model_validate(raw_obj), resp.text
        except Exception as exc:
            return None, f"JSON/schema parse error: {exc} | raw={resp.text[:300]}"

    # Primary single-pass reasoning call on workhorse pool (or model_override).
    base_prompt = f"CASE EVIDENCE PACKET:\n{evidence_str}\n\nProduce the campaign plan JSON now."
    plan, raw_text = _call(primary_models, base_prompt)

    repair_attempts = 0
    used_fallback = False
    rendered: dict[str, Any]
    if plan is not None:
        rendered = _render_row(case_id, plan, packet)
        val = validate_plan(rendered, packet)
    else:
        rendered = {}
        val = ValidationResult(ok=False, errors=[raw_text])

    # Targeted repair loop: pass #1 on workhorse, pass #2 escalated to strong tier.
    repair_tpl = _REPAIR_PROMPT_PATH.read_text(encoding="utf-8")
    while not val.ok and repair_attempts < 2:
        repair_attempts += 1
        err_block = "\n".join(f"- {e}" for e in val.errors)
        repair_prompt = (
            f"Repair attempt #{repair_attempts}:\n"
            f"CASE EVIDENCE PACKET:\n{evidence_str}\n\n"
            f"PREVIOUS OUTPUT:\n{json.dumps(rendered, ensure_ascii=False) if rendered else raw_text}\n\n"
            + repair_tpl.format(errors=err_block)
        )
        if repair_attempts == 1:
            plan, raw_text = _call(primary_models, repair_prompt)
        else:
            try:
                plan, raw_text = _call(cfg.strong_models, repair_prompt, nb=cfg.strong_nonblocking_fallback)
            except Exception:
                # Overflow back to workhorse pool if strong-tier RPD is exhausted.
                plan, raw_text = _call(primary_models, repair_prompt)

        if plan is not None:
            rendered = _render_row(case_id, plan, packet)
            val = validate_plan(rendered, packet)
        else:
            val = ValidationResult(ok=False, errors=[raw_text])

    if not val.ok:
        rendered = build_safe_fallback(packet)
        val = validate_plan(rendered, packet)
        used_fallback = True

    result = AgentResult(
        case_id=case_id,
        row=rendered,
        validation=val,
        used_fallback=used_fallback,
        repair_attempts=repair_attempts,
        models_used=models_used,
        input_tokens=in_tok,
        output_tokens=out_tok,
        api_calls_live=live_calls,
    )

    if write_trace:
        trace_dir = cfg.repo_root / "code" / "traces" / trace_subdir
        trace_dir.mkdir(parents=True, exist_ok=True)
        trace_payload = {
            "case_id": case_id,
            "as_of": packet.as_of,
            "prompt_version": "planner_v2",
            "models_used": models_used,
            "repair_attempts": repair_attempts,
            "used_fallback": used_fallback,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "api_calls_live": live_calls,
            "d10_terms": packet.d10_terms.model_dump() if packet.d10_terms else None,
            "validation": val.model_dump(),
            "ledger": packet.ledger_entries,
            "final_row": rendered,
        }
        (trace_dir / f"{case_id}.json").write_text(
            json.dumps(trace_payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    return result
