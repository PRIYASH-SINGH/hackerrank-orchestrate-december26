"""LLM-as-a-Judge using Gemma 4 (0 Flash Lite calls) on a stratified subset of cases.
Exists to grade comparison validity, creative grounding, rationale coherence, and fail-safe discipline."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from agent.packer import pack_case_evidence
from config import AppConfig
from llm.client import GeminiClient, LLMClient
from store.sqlite_store import SqliteStore

_JUDGE_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "judge_v1.txt"


class JudgeVerdict(BaseModel):
    """Structured rubric verdict returned by Gemma 4 judge."""

    comparison_validity_score: int = Field(ge=1, le=5)
    creative_grounding_score: int = Field(ge=1, le=5)
    rationale_coherence_score: int = Field(ge=1, le=5)
    failsafe_calibration_score: int = Field(ge=1, le=5)
    overall_pass: bool
    verdict_note: str


class CaseJudgeResult(BaseModel):
    """Judge verdict tagged with case_id and model used."""

    case_id: str
    judge_model: str
    cached: bool
    verdict: JudgeVerdict


def select_stratified_cases(
    store: SqliteStore,
    case_ids: list[str],
    limit: int,
    *,
    priority_ids: list[str] | None = None,
) -> list[str]:
    """Select repaired/priority cases first, then diverse cases across pending, D10, A/B, video, and objectives."""
    reqs = [store.get_request(cid) for cid in case_ids]
    if limit >= len(reqs):
        return [r.case_id for r in reqs]

    selected: list[str] = []
    seen: set[str] = set()
    for cid in priority_ids or []:
        if cid in case_ids and cid not in seen and len(selected) < limit:
            seen.add(cid)
            selected.append(cid)

    buckets: dict[str, list[str]] = {
        "d10": [],
        "ab": [],
        "pending": [],
        "video": [],
        "net_value": [],
        "max_confirmed_outcomes": [],
        "cost_per_outcome": [],
    }
    for r in reqs:
        if r.case_id in seen:
            continue
        scope_ids = [s.scope_id for s in store.get_case_scopes(r.case_id)]
        dids = [d.delivery_id for d in store.get_deliveries(scope_ids, r.as_of)]
        if r.objective == "net_value" and r.outcome_value_usd is None:
            buckets["d10"].append(r.case_id)
        elif store.get_ab_tests(dids, r.as_of):
            buckets["ab"].append(r.case_id)
        elif any(s.is_pending for s in store.get_secondary_reports(dids, r.as_of, metric=r.secondary_metric)):
            buckets["pending"].append(r.case_id)
        elif store.get_video_segments(dids, r.as_of):
            buckets["video"].append(r.case_id)
        else:
            buckets[r.objective].append(r.case_id)

    while len(selected) < limit:
        added = False
        for key in ("d10", "ab", "pending", "video", "net_value", "max_confirmed_outcomes", "cost_per_outcome"):
            while buckets[key]:
                cid = buckets[key].pop(0)
                if cid not in seen:
                    seen.add(cid)
                    selected.append(cid)
                    added = True
                    break
            if len(selected) >= limit:
                break
        if not added:
            break
    return selected


def _compact_judge_prompt(row: dict[str, Any], store: SqliteStore, cfg: AppConfig) -> str:
    """Build a compact <2,500-token judge prompt keeping Gemma 4 safely inside 16K TPM."""
    from evaluation.checks_hard import _build_audit_packet

    cid = row["case_id"]
    trace_path = cfg.repo_root / "code" / "traces" / ("scored" if Path(cfg.output_csv_path).exists() else "samples") / f"{cid}.json"
    trace_data = json.loads(trace_path.read_text(encoding="utf-8")) if trace_path.exists() else {}
    pkt = _build_audit_packet(store, cfg, cid, trace_data)
    elig_cands = [
        {
            "ad": c["ad_variant_id"],
            "scope": c["scope"]["scope_id"],
            "cap": c["effective_max_allocation_usd"],
            **({"spend_usd": c["spend_usd"], "block_projected_outcomes": c["block_projected_outcomes"]} if "block_projected_outcomes" in c else {}),
            "p": c["primary"],
            "s": {"val": c["secondary"]["value"], "status": c["secondary"]["status"], "meets": c["secondary"]["meets_limit"]},
        }
        for c in pkt.candidate_metrics
        if c["scope_status"] in ("eligible", "ended")
    ]
    ab_short = [
        {
            "id": a["comparison_id"],
            "comparable": a["comparable_for_isolated_element"],
            "confounders": a["confounders"],
            "arm_a": {"ad": a["arm_a"]["ad_ids"], "cpo": a["arm_a"]["cost_per_outcome"], "sec": a["arm_a"]["secondary_rate_pct"], "meets": a["arm_a"]["meets_limit"]},
            "arm_b": {"ad": a["arm_b"]["ad_ids"], "cpo": a["arm_b"]["cost_per_outcome"], "sec": a["arm_b"]["secondary_rate_pct"], "meets": a["arm_b"]["meets_limit"]},
        }
        for a in pkt.ab_comparisons
    ]
    payload = {
        "case_id": cid,
        "budget": pkt.budget_usd,
        "objective": pkt.objective,
        "secondary_rule": f"{pkt.secondary_metric} {pkt.secondary_operator} {pkt.secondary_limit_pct}%",
        "question": pkt.question[:400],
        "candidates": elig_cands[:12],
        "ab": ab_short,
        "video_segments": [
            {"id": v["segment_report_id"], "range": v["timestamp_range"], "cta_per_100": v["cta_clicks_per_100_starts"]}
            for v in pkt.video_segments[:8]
        ],
        "plan": {
            "allocations": json.loads(row["allocations_json"]),
            "unallocated": row["unallocated_budget_usd"],
            "comparisons": json.loads(row["comparisons_json"]),
            "creative_recs": json.loads(row["creative_recommendations_json"]),
            "rationale": row["rationale"],
        },
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def run_judge_subset(
    pred_csv: Path,
    store: SqliteStore,
    llm_client: LLMClient,
    cfg: AppConfig,
    *,
    judge_limit: int = 12,
    priority_ids: list[str] | None = None,
) -> list[CaseJudgeResult]:
    """Run Gemma 4 judge on a stratified subset of pred_csv."""
    with pred_csv.open("r", encoding="utf-8", newline="") as handle:
        preds = {r["case_id"]: r for r in csv.DictReader(handle)}

    chosen = select_stratified_cases(store, list(preds.keys()), judge_limit, priority_ids=priority_ids)
    sys_prompt = _JUDGE_PROMPT_PATH.read_text(encoding="utf-8")
    out: list[CaseJudgeResult] = []

    for idx, cid in enumerate(chosen, start=1):
        prompt = _compact_judge_prompt(preds[cid], store, cfg)
        if isinstance(llm_client, GeminiClient):
            resp = llm_client.generate_with_fallback(
                cfg.judge_models,
                prompt,
                system_prompt=sys_prompt,
                response_schema=JudgeVerdict,
                temperature=0.0,
                est_tokens=min(3000, max(600, len(prompt) // 3)),
            )
        else:
            resp = llm_client.generate(
                cfg.judge_models[0],
                prompt,
                system_prompt=sys_prompt,
                response_schema=JudgeVerdict,
                temperature=0.0,
            )
        raw = resp.parsed if isinstance(resp.parsed, dict) else _fallback_parse_json(resp.text)
        verdict = JudgeVerdict.model_validate(raw)
        print(f"  [judge {idx}/{len(chosen)}] {cid} ({resp.model}, cached={resp.cached}) -> pass={verdict.overall_pass}", flush=True)
        out.append(CaseJudgeResult(case_id=cid, judge_model=resp.model, cached=resp.cached, verdict=verdict))
    return out


def _fallback_parse_json(text: str) -> dict[str, Any]:
    """Decode first JSON object from text if model appended extra commentary."""
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(text):
        if ch == "{":
            try:
                obj, _ = decoder.raw_decode(text[idx:])
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                continue
    return json.loads(text)
