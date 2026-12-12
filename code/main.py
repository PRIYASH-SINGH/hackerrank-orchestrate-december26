"""CLI entry point for the campaign budget agent.
Exists so `python3 code/main.py` loads config and data store and writes output.csv."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from config import load_config
from store.sqlite_store import SqliteStore


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI flags for dry-run inspection or full run."""
    parser = argparse.ArgumentParser(description="Campaign Budget Agent (HackerRank Orchestrate Dec-26)")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Load dataset read-only, verify schemas/counts, and exit without LLM calls.",
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=None,
        help="Optional override path to dataset/ directory.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run dry-run check (Phase 1); full agent pipeline will be wired in Phase 3-6."""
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

    print("Agent pipeline not yet implemented (Phase 1 complete). Run with --dry-run.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
