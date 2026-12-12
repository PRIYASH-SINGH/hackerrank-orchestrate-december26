"""Pytest configuration adding code/ to sys.path so store, schema, and config import cleanly.
Exists so tests run from either repo root or code/ without shadowing stdlib 'code'."""

from __future__ import annotations

import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = CODE_DIR.parent
DATASET_DIR = REPO_ROOT / "dataset"

if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))
