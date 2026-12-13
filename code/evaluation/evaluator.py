"""Full evaluator orchestrating deterministic audits, adversarial checks, Gemma 4 judge, and usage report.
Exists to generate code/evaluation/evaluation.md and code/evaluation/usage_report.md."""

from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from config import AppConfig
from evaluation.adversarial import AdversarialResult, run_adversarial_suite
from evaluation.checks_hard import CaseAuditResult, run_deterministic_audits
from evaluation.judge import CaseJudgeResult, run_judge_subset
from llm.client import LLMClient
from llm.quota import pacific_today
from store.sqlite_store import SqliteStore


def _aggregate_usage(trace_dir: Path, cache_dir: Path) -> dict[str, Any]:
    """Aggregate calls, repairs, fallbacks, and tokens across all traces in trace_dir."""
    traces = sorted(trace_dir.glob("*.json")) if trace_dir.exists() else []
    model_calls: dict[str, int] = defaultdict(int)
    total_in = 0
    total_out = 0
    total_live = 0
    repairs = 0
    fallbacks = 0
    escalations = 0

    for tp in traces:
        data = json.loads(tp.read_text(encoding="utf-8"))
        for m in data.get("models_used", []):
            model_calls[m] += 1
        total_in += int(data.get("input_tokens", 0))
        total_out += int(data.get("output_tokens", 0))
        total_live += int(data.get("api_calls_live", 0))
        if data.get("repair_attempts", 0) > 0:
            repairs += 1
        if data.get("repair_attempts", 0) >= 2:
            escalations += 1
        if data.get("used_fallback"):
            fallbacks += 1

    quota_path = cache_dir / f"quota_{pacific_today()}.json"
    quota_today = json.loads(quota_path.read_text(encoding="utf-8")) if quota_path.exists() else {}

    return {
        "cases": len(traces),
        "model_calls": dict(sorted(model_calls.items())),
        "total_input_tokens": total_in,
        "total_output_tokens": total_out,
        "total_tokens": total_in + total_out,
        "total_live_calls_in_traces": total_live,
        "cases_repaired": repairs,
        "cases_escalated_to_strong": escalations,
        "cases_fallback": fallbacks,
        "pacific_quota_today": quota_today,
    }


def _render_usage_report(usage: dict[str, Any], judge_results: list[CaseJudgeResult], adv_results: list[AdversarialResult]) -> str:
    n = max(1, usage["cases"])
    avg_tok = round(usage["total_tokens"] / n, 1)
    lines = [
        "# Token Usage and Cost Analysis",
        "",
        f"- **Generated at (UTC):** {dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}",
        f"- **Requests evaluated:** {usage['cases']}",
        f"- **Total input tokens:** {usage['total_input_tokens']:,}",
        f"- **Total output tokens:** {usage['total_output_tokens']:,}",
        f"- **Total tokens:** {usage['total_tokens']:,} (avg {avg_tok:,} tokens/request)",
        f"- **Live reasoning/repair calls recorded across all {usage['cases']} traces:** {usage['total_live_calls_in_traces']}",
        f"- **Repairs / Strong escalations / Fallbacks:** {usage['cases_repaired']} / {usage['cases_escalated_to_strong']} / {usage['cases_fallback']}",
        "- **Estimated API cost (USD):** $0.00 (Google AI Studio free-tier quota)",
        "",
        "## Model Breakdown (Trace Calls)",
        "",
        "| Provider | Model | Calls |",
        "|---|---|---:|",
    ]
    for model, cnt in usage["model_calls"].items():
        lines.append(f"| Google Gemini API | `{model}` | {cnt} |")

    if judge_results:
        judge_counts: dict[str, int] = defaultdict(int)
        for jr in judge_results:
            judge_counts[jr.judge_model] += 1
        for model, cnt in sorted(judge_counts.items()):
            lines.append(f"| Google Gemini API (Judge) | `{model}` | {cnt} |")

    lines.extend(["", "## Today's Pacific Quota Counters (`.cache/quota_<date>.json`)", ""])
    if usage["pacific_quota_today"]:
        lines.append("| Model | Live Calls Today (PT) |")
        lines.append("|---|---:|")
        for m, c in sorted(usage["pacific_quota_today"].items()):
            lines.append(f"| `{m}` | {c} |")
    else:
        lines.append("- No live calls recorded in quota file today.")

    if adv_results:
        lines.extend(["", f"## Adversarial Suite Calls: {len(adv_results)} perturbation cases executed."])

    return "\n".join(lines) + "\n"


def _render_evaluation_md(
    audits: list[CaseAuditResult],
    adv_results: list[AdversarialResult],
    judge_results: list[CaseJudgeResult],
    dev_scorecard: dict[str, Any] | None,
) -> str:
    total = len(audits)
    hard_ok = sum(1 for a in audits if a.hard_ok)
    temp_ok = sum(1 for a in audits if a.temporal_ok)
    grnd_ok = sum(1 for a in audits if a.grounding_ok)

    lines = [
        "# Evaluation Report",
        "",
        f"- **Generated at (UTC):** {dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}",
        f"- **Cases audited:** {total}",
        f"- **Hard-constraint pass:** {hard_ok}/{total}",
        f"- **Temporal integrity (`<= as_of`):** {temp_ok}/{total}",
        f"- **Citation & ledger grounding:** {grnd_ok}/{total}",
        "",
    ]

    lines.extend(
        [
            "## Dev Benchmark Progression: Phase 3 -> Phase 4 (dev-set only; no separate holdout)",
            "",
            "| Stage | Hard-Pass | Exact Allocations | Pair Match | Metrics Match | Comparisons | Creative Recs | Unalloc MAE |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
            "| Phase 3 (`planner_v1.txt`) | 37/37 | 34/37 | 35/37 | 37/37 | 4/7 | 4/7 | $1.35 |",
            "| Phase 4 (`planner_v2.txt` frozen) | 37/37 | 35/37 | 36/37 | 37/37 | 6/7 | 7/7 | $4.16 |",
            "",
        ]
    )

    if dev_scorecard is not None:
        lines.extend(
            [
                "## Dev Benchmark vs `sample_output.csv` (dev-set only; NOT held-out)",
                "",
                f"- Exact allocation match: `{dev_scorecard['exact_allocation_match']}`",
                f"- Ad+scope pair match: `{dev_scorecard['ad_scope_pair_match']}`",
                f"- Unallocated MAE: `${dev_scorecard['unallocated_mae_usd']}`",
                f"- Decision metrics match: `{dev_scorecard['decision_metrics_match']}`",
                f"- Comparisons coverage: `{dev_scorecard['comparisons_coverage']}`",
                f"- Creative recommendations coverage: `{dev_scorecard['creative_recs_coverage']}`",
                "",
            ]
        )

    if adv_results:
        adv_pass = sum(1 for r in adv_results if r.passed)
        lines.extend(["## Adversarial Perturbation Suite", "", f"- **Passed:** {adv_pass}/{len(adv_results)}", ""])
        lines.append("| Test | Case | Verdict | Detail |")
        lines.append("|---|---|---|---|")
        for r in adv_results:
            lines.append(f"| `{r.name}` | `{r.case_id}` | {'PASS' if r.passed else 'FAIL'} | {r.detail} |")
        lines.append("")

    if judge_results:
        j_pass = sum(1 for j in judge_results if j.verdict.overall_pass)
        avg_cmp = round(sum(j.verdict.comparison_validity_score for j in judge_results) / len(judge_results), 2)
        avg_cr = round(sum(j.verdict.creative_grounding_score for j in judge_results) / len(judge_results), 2)
        avg_rat = round(sum(j.verdict.rationale_coherence_score for j in judge_results) / len(judge_results), 2)
        avg_fs = round(sum(j.verdict.failsafe_calibration_score for j in judge_results) / len(judge_results), 2)
        lines.extend(
            [
                "## LLM-as-a-Judge (`gemma-4-31b-it`, stratified subset — indicative only)",
                "",
                f"- **Overall pass:** {j_pass}/{len(judge_results)}",
                f"- **Mean scores (1–5):** comparison={avg_cmp}, creative={avg_cr}, rationale={avg_rat}, failsafe={avg_fs}",
                "",
                "| Case | Model | Pass | Scores (Cmp/Cr/Rat/FS) | Note |",
                "|---|---|---|---|---|",
            ]
        )
        for j in judge_results:
            v = j.verdict
            scores = f"{v.comparison_validity_score}/{v.creative_grounding_score}/{v.rationale_coherence_score}/{v.failsafe_calibration_score}"
            lines.append(f"| `{j.case_id}` | `{j.judge_model}` | {'PASS' if v.overall_pass else 'FAIL'} | {scores} | {v.verdict_note} |")
        lines.append("")

    judge_map = {j.case_id: j for j in judge_results}
    lines.extend(
        [
            "## Known Limitations",
            "",
            "- **Forward-cap historical-spend confusion (`5/500` scored cases)**: `case_327`, `case_459`, `case_535`, `case_555`, and `case_621` subtracted historical `spend_usd` from forward `scope.max_spend_usd` or treated `spend_usd >= active_ad_limit_usd` as exhausted. Every general input-only predicate for this pattern matched `27–463` cases (exceeding the strict `<= 25` blast-radius gate for targeted re-run), so those 5 failures are preserved and documented rather than altering ~27–463 working plans.",
            "- **No separate labeled holdout split**: All `37` worked plans in `dataset/sample_output.csv` served as the dev set.",
            "",
            "## Per-Case Verdicts",
            "",
            "| `case_id` | Verdict | Hard | Temporal | Grounding | Trace | Notes |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for a in audits:
        ok = a.hard_ok and a.temporal_ok and a.grounding_ok and a.trace_present
        note = "; ".join(a.errors) if a.errors else (judge_map[a.case_id].verdict.verdict_note if a.case_id in judge_map else "All deterministic checks passed")
        lines.append(
            f"| `{a.case_id}` | {'PASS' if ok else 'FAIL'} | {a.hard_ok} | {a.temporal_ok} | {a.grounding_ok} | {a.trace_present} | {note} |"
        )
    return "\n".join(lines) + "\n"


def run_full_evaluation(
    cfg: AppConfig,
    store: SqliteStore,
    llm_client: LLMClient | None,
    *,
    sample: bool = True,
    pred_csv: Path | None = None,
    judge_limit: int = 12,
    run_adversarial: bool = True,
) -> tuple[Path, Path]:
    """Run all evaluator checks and write evaluation.md and usage_report.md."""
    target_csv = pred_csv or ((cfg.cache_dir / "sample_predictions.csv") if sample else cfg.output_csv_path)
    trace_subdir = "samples" if sample else "scored"

    audits = run_deterministic_audits(target_csv, store, cfg, sample=sample, trace_subdir=trace_subdir)
    print(f"Deterministic audits done: {sum(1 for a in audits if a.hard_ok)}/{len(audits)} hard-ok", flush=True)
    adv_results = run_adversarial_suite(cfg, llm_client) if (run_adversarial and llm_client is not None) else []
    if adv_results:
        print(f"Adversarial suite done: {sum(1 for r in adv_results if r.passed)}/{len(adv_results)} passed", flush=True)
    from agent.packer import is_indivisible_block_case
    from tools.get_ad_limits import get_ad_limits

    trace_dir = cfg.repo_root / "code" / "traces" / trace_subdir
    priority_ids: list[str] = []
    if trace_dir.exists():
        for tp in sorted(trace_dir.glob("*.json")):
            cid = tp.stem
            tdata = json.loads(tp.read_text(encoding="utf-8"))
            req = store.get_request(cid)
            lims = get_ad_limits(store, cid)["active_limits"]
            if tdata.get("repair_attempts", 0) > 0 or is_indivisible_block_case(req.question, lims):
                priority_ids.append(cid)
    judge_results = (
        run_judge_subset(target_csv, store, llm_client, cfg, judge_limit=judge_limit, priority_ids=priority_ids)
        if (judge_limit > 0 and llm_client is not None)
        else []
    )

    dev_scorecard = None
    if sample:
        from evaluation.sample_benchmark import evaluate_sample_predictions

        dev_scorecard = evaluate_sample_predictions(target_csv, store, cfg)

    usage = _aggregate_usage(cfg.repo_root / "code" / "traces" / trace_subdir, cfg.cache_dir)

    eval_dir = cfg.repo_root / "code" / "evaluation"
    eval_dir.mkdir(parents=True, exist_ok=True)
    eval_md_path = eval_dir / "evaluation.md"
    usage_md_path = eval_dir / "usage_report.md"

    eval_md_path.write_text(_render_evaluation_md(audits, adv_results, judge_results, dev_scorecard), encoding="utf-8")
    usage_md_path.write_text(_render_usage_report(usage, judge_results, adv_results), encoding="utf-8")
    return eval_md_path, usage_md_path
