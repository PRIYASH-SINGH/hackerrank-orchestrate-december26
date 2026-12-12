"""Environment-based runtime configuration for the campaign budget agent.
Exists so paths, model settings, and secrets come from env vars rather than hardcoded constants."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv
from pydantic import BaseModel, Field


class AppConfig(BaseModel):
    """Typed application settings loaded from environment variables."""

    repo_root: Path
    dataset_dir: Path
    cache_dir: Path
    output_csv_path: Path
    model_name: str = "gemini-3.5-flash-lite"
    workhorse_models: list[str] = Field(default_factory=lambda: ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"])
    strong_models: list[str] = Field(
        default_factory=lambda: ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash"]
    )
    strong_nonblocking_fallback: list[str] = Field(default_factory=lambda: ["gemini-3.5-flash"])
    judge_models: list[str] = Field(default_factory=lambda: ["gemma-4-31b-it", "gemma-4-26b-a4b-it"])
    api_key: str = ""
    base_url: str = ""
    temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    max_tool_calls: int = Field(default=12, ge=1)
    concurrency: int = Field(default=4, ge=1)


def load_config(repo_root: Path | None = None) -> AppConfig:
    """Load configuration from repo-root .env (if present) and environment variables."""
    root = repo_root or Path(__file__).resolve().parent.parent
    load_dotenv(root / ".env", override=False)
    load_dotenv(root / "code" / ".env", override=False)

    dataset_dir = Path(os.getenv("DATASET_DIR", str(root / "dataset")))
    cache_dir = Path(os.getenv("CACHE_DIR", str(root / ".cache")))
    output_csv_path = Path(os.getenv("OUTPUT_CSV_PATH", str(root / "output.csv")))
    api_key = os.getenv("API_KEY") or os.getenv("GEMINI_API_KEY", "")

    return AppConfig(
        repo_root=root,
        dataset_dir=dataset_dir,
        cache_dir=cache_dir,
        output_csv_path=output_csv_path,
        model_name=os.getenv("MODEL_NAME", "gemini-3.5-flash-lite"),
        api_key=api_key,
        base_url=os.getenv("BASE_URL", ""),
        temperature=float(os.getenv("TEMPERATURE", "0.1")),
        max_tool_calls=int(os.getenv("MAX_TOOL_CALLS", "12")),
        concurrency=int(os.getenv("CONCURRENCY", "4")),
    )
