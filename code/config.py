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
    output_csv_path: Path
    model_name: str = "gemini-2.5-flash"
    api_key: str = ""
    base_url: str = ""
    temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    max_tool_calls: int = Field(default=12, ge=1)
    concurrency: int = Field(default=4, ge=1)


def load_config(repo_root: Path | None = None) -> AppConfig:
    """Load configuration from .env (if present) and environment variables."""
    root = repo_root or Path(__file__).resolve().parent.parent
    load_dotenv(root / ".env", override=False)
    load_dotenv(root / "code" / ".env", override=False)

    dataset_dir = Path(os.getenv("DATASET_DIR", str(root / "dataset")))
    output_csv_path = Path(os.getenv("OUTPUT_CSV_PATH", str(root / "output.csv")))

    return AppConfig(
        repo_root=root,
        dataset_dir=dataset_dir,
        output_csv_path=output_csv_path,
        model_name=os.getenv("MODEL_NAME", "gemini-2.5-flash"),
        api_key=os.getenv("API_KEY", ""),
        base_url=os.getenv("BASE_URL", ""),
        temperature=float(os.getenv("TEMPERATURE", "0.1")),
        max_tool_calls=int(os.getenv("MAX_TOOL_CALLS", "12")),
        concurrency=int(os.getenv("CONCURRENCY", "4")),
    )
