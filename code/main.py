"""CLI entry point for the campaign budget agent.
Exists so `python3 code/main.py` supports --dry-run, --prewarm-media, --samples, --case-id, and --scored."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

from agent.planner import AgentResult, run_case
from config import AppConfig, load_config
from llm.client import GeminiClient
from schema import OUTPUT_COLUMNS
from store.sqlite_store import SqliteStore
from tools.inspect_creative import inspect_creative


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI flags for dry-run, media prewarming, single-case, sample, or scored runs."""
    parser = argparse.ArgumentParser(description="Campaign Budget Agent (HackerRank Orchestrate Dec-26)")
    parser.add_argument("--dry-run", action="store_true", help="Load dataset read-only and print counts.")
    parser.add_argument("--prewarm-media", action="store_true", help="Inspect all unique visual media once into cache.")
    parser.add_argument("--samples", action="store_true", help="Run agent on sample_marketing_requests.csv.")
    parser.add_argument("--scored", action="store_true", help="Run agent on all 500 scored requests -> output.csv.")
    parser.add_argument("--case-id", type=str, default=None, help="Run a single case_id.")
    parser.add_argument("--limit", type=int, default=None, help="Optional max cases to process.")
    parser.add_argument("--force", action="store_true", help="Ignore existing checkpoints and rerun cases.")
    parser.add_argument("--dataset-dir", type=Path, default=None, help="Optional override path to dataset/ directory.")
    return parser.parse_args(argv)


def _prewarm_media(store: SqliteStore, client: GeminiClient, cfg: AppConfig) -> int:
    """Inspect each unique media_paths tuple in ads.sqlite once and cache under .cache/."""
    with store._connect_ro("ads.sqlite") as conn:
        ad_ids = [r[0] for r in conn.execute("SELECT ad_id FROM ads ORDER BY ad_id").fetchall()]

    seen_media: set[tuple[str, ...]] = set()
    unique_ads: list[str] = []
    text_only_count = 0
    for aid in ad_ids:
        ad = store.get_ad(aid)
        if not ad.media_paths:
            text_only_count += 1
            continue
        key = tuple(p.replace("\\", "/").strip() for p in ad.media_paths)
        if key not in seen_media:
            seen_media.add(key)
            unique_ads.append(aid)

    cached_hits = 0
    live_calls = 0
    fallbacks = 0
    for idx, aid in enumerate(unique_ads, start=1):
        res = inspect_creative(
            store,
            client,
            aid,
            model=cfg.workhorse_models,
            cache_dir=cfg.cache_dir,
        )
        if res.get("used_metadata_fallback"):
            fallbacks += 1
        if res.get("cached"):
            cached_hits += 1
        else:
            live_calls += 1
        print(f"  [{idx}/{len(unique_ads)}] {aid} ({res.get('media_type')}) cached={res.get('cached')}")

    print(
        f"Media prewarm complete: text_only_skipped={text_only_count}, "
        f"unique_visual={len(unique_ads)}, live_calls={live_calls}, cached_hits={cached_hits}, fallbacks={fallbacks}"
    )
    return 0


def _load_checkpoint(cp_path: Path) -> dict[str, dict[str, Any]]:
    """Load completed case results from a JSONL checkpoint file."""
    if not cp_path.exists():
        return {}
    done: dict[str, dict[str, Any]] = {}
    with cp_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            done[obj["case_id"]] = obj
    return done


def _append_checkpoint(cp_path: Path, payload: dict[str, Any]) -> None:
    """Append one completed case result to the JSONL checkpoint."""
    cp_path.parent.mkdir(parents=True, exist_ok=True)
    with cp_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _write_output_csv(csv_path: Path, rows: list[dict[str, Any]]) -> None:
    """Write output rows in exact OUTPUT_COLUMNS order using UTF-8 and LF line endings."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(OUTPUT_COLUMNS), lineterminator="\n")
        writer.writeheader()
        for r in rows:
            writer.writerow({k: r[k] for k in OUTPUT_COLUMNS})


def _run_batch(
    store: SqliteStore,
    client: GeminiClient,
    cfg: AppConfig,
    *,
    sample: bool,
    limit: int | None,
    force: bool,
    out_csv: Path,
    cp_name: str,
) -> int:
    """Run agent across sample or scored requests with resumable JSONL checkpointing."""
    reqs = store.load_requests(sample=sample)
    if limit is not None:
        reqs = reqs[:limit]

    cp_path = cfg.cache_dir / "checkpoints" / cp_name
    done_map = {} if force else _load_checkpoint(cp_path)
    if force and cp_path.exists():
        cp_path.unlink()

    ordered_rows: list[dict[str, Any]] = []
    total_live_calls = 0
    total_in = 0
    total_out = 0
    fallback_count = 0
    repair_count = 0

    for idx, req in enumerate(reqs, start=1):
        if req.case_id in done_map:
            cp = done_map[req.case_id]
            ordered_rows.append(cp["row"])
            print(f"[{idx}/{len(reqs)}] {req.case_id}: resumed from checkpoint")
            continue

        try:
            res: AgentResult = run_case(
                store,
                client,
                cfg,
                req.case_id,
                write_trace=True,
                trace_subdir="samples" if sample else "scored",
            )
            ordered_rows.append(res.row)
            total_live_calls += res.api_calls_live
            total_in += res.input_tokens
            total_out += res.output_tokens
            if res.used_fallback:
                fallback_count += 1
            if res.repair_attempts > 0:
                repair_count += 1
            _append_checkpoint(
                cp_path,
                {
                    "case_id": req.case_id,
                    "row": res.row,
                    "used_fallback": res.used_fallback,
                    "repair_attempts": res.repair_attempts,
                    "models_used": res.models_used,
                    "api_calls_live": res.api_calls_live,
                    "input_tokens": res.input_tokens,
                    "output_tokens": res.output_tokens,
                },
            )
            print(
                f"[{idx}/{len(reqs)}] {req.case_id}: ok={res.validation.ok} "
                f"repairs={res.repair_attempts} fallback={res.used_fallback} live_calls={res.api_calls_live}",
                flush=True,
            )
        except Exception as exc:
            print(f"[{idx}/{len(reqs)}] {req.case_id}: ERROR {type(exc).__name__}: {exc}")
            return 1

    _write_output_csv(out_csv, ordered_rows)
    print(
        f"Wrote {len(ordered_rows)} rows to {out_csv} | live_calls={total_live_calls} "
        f"tokens=({total_in},{total_out}) repairs={repair_count} fallbacks={fallback_count}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    """Execute requested CLI mode."""
    args = parse_args(argv)
    cfg = load_config()
    dataset_dir = args.dataset_dir or cfg.dataset_dir
    store = SqliteStore(dataset_dir)

    if args.dry_run:
        counts = store.counts()
        print("Dry-run dataset counts (read-only):")
        for name, val in counts.items():
            print(f"  {name}: {val}")
        print(f"Config model={cfg.model_name}, temperature={cfg.temperature}, dataset_dir={dataset_dir}")
        return 0

    client = GeminiClient(cfg.api_key, cfg.cache_dir)

    if args.prewarm_media:
        return _prewarm_media(store, client, cfg)

    if args.case_id:
        sample_ids = {r.case_id for r in store.load_requests(sample=True)}
        subdir = "samples" if args.case_id in sample_ids else "scored"
        res = run_case(store, client, cfg, args.case_id, write_trace=True, trace_subdir=subdir)
        print(json.dumps(res.model_dump(), ensure_ascii=False, indent=2))
        return 0 if res.validation.ok else 1

    if args.samples:
        out_csv = cfg.cache_dir / "sample_predictions.csv"
        return _run_batch(
            store,
            client,
            cfg,
            sample=True,
            limit=args.limit,
            force=args.force,
            out_csv=out_csv,
            cp_name="samples.jsonl",
        )

    if args.scored:
        return _run_batch(
            store,
            client,
            cfg,
            sample=False,
            limit=args.limit,
            force=args.force,
            out_csv=cfg.output_csv_path,
            cp_name="scored.jsonl",
        )

    print("Specify --dry-run, --prewarm-media, --case-id, --samples, or --scored.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
