"""CLI entry point for running the Phase 4 Evaluator on sample or scored runs.
Exists so one command generates code/evaluation/evaluation.md and code/evaluation/usage_report.md."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from config import load_config
from evaluation.evaluator import run_full_evaluation
from llm.client import GeminiClient
from store.sqlite_store import SqliteStore


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Campaign Agent Evaluator")
    parser.add_argument("--samples", action="store_true", help="Evaluate the 37-sample run (default).")
    parser.add_argument("--scored", action="store_true", help="Evaluate the 500-case scored run in output.csv.")
    parser.add_argument("--judge-limit", type=int, default=12, help="Number of cases for Gemma 4 judge (0 to skip).")
    parser.add_argument("--no-adversarial", action="store_true", help="Skip adversarial perturbation tests.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    cfg = load_config()
    store = SqliteStore(cfg.dataset_dir)
    sample_mode = not args.scored
    client = GeminiClient(cfg.api_key, cfg.cache_dir) if (args.judge_limit > 0 or not args.no_adversarial) else None

    eval_md, usage_md = run_full_evaluation(
        cfg,
        store,
        client,
        sample=sample_mode,
        judge_limit=args.judge_limit,
        run_adversarial=not args.no_adversarial,
    )
    print(f"Wrote {eval_md} and {usage_md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
