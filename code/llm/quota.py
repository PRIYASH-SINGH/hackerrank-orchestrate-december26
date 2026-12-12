"""RPM, TPM, and Pacific-date RPD quota manager persisted in root .cache/.
Exists to enforce Gemini free-tier limits across retries and reruns without hitting hard 429s."""

from __future__ import annotations

import datetime as dt
import json
import threading
import time
from collections import deque
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel


class QuotaExhaustedError(RuntimeError):
    """Raised when a model's daily RPD quota is exhausted."""


class ModelLimits(BaseModel):
    """Per-model rate limits (requests/min, tokens/min, requests/day)."""

    rpm: int
    tpm: int
    rpd: int


# Exact model IDs verified via list_models(); family substring fallback handles new previews.
DEFAULT_LIMIT_RULES: list[tuple[str, ModelLimits]] = [
    ("gemini-3.5-flash-lite", ModelLimits(rpm=15, tpm=250_000, rpd=500)),
    ("gemini-3.1-flash-lite", ModelLimits(rpm=15, tpm=250_000, rpd=500)),
    ("flash-lite", ModelLimits(rpm=15, tpm=250_000, rpd=500)),
    ("gemma-4-26b-a4b-it", ModelLimits(rpm=30, tpm=16_000, rpd=14_400)),
    ("gemma-4-31b-it", ModelLimits(rpm=30, tpm=16_000, rpd=14_400)),
    ("gemma-4", ModelLimits(rpm=30, tpm=16_000, rpd=14_400)),
    ("gemini-4-hydrogen", ModelLimits(rpm=5, tpm=250_000, rpd=20)),
    ("gemini-3.8-flash", ModelLimits(rpm=5, tpm=250_000, rpd=20)),
    ("gemini-3.6-flash", ModelLimits(rpm=5, tpm=250_000, rpd=20)),
    ("gemini-3.5-flash", ModelLimits(rpm=5, tpm=250_000, rpd=20)),
]


def _us_pacific_offset(utc_now: dt.datetime) -> dt.timedelta:
    """Fallback US Pacific DST offset (2nd Sun Mar 10:00 UTC .. 1st Sun Nov 09:00 UTC)."""
    y = utc_now.year
    mar1 = dt.datetime(y, 3, 1, 10, tzinfo=dt.timezone.utc)
    dst_start = mar1 + dt.timedelta(days=(6 - mar1.weekday()) % 7 + 7)
    nov1 = dt.datetime(y, 11, 1, 9, tzinfo=dt.timezone.utc)
    dst_end = nov1 + dt.timedelta(days=(6 - nov1.weekday()) % 7)
    return dt.timedelta(hours=-7 if dst_start <= utc_now < dst_end else -8)


def pacific_today(now_utc: dt.datetime | None = None) -> str:
    """Return current YYYY-MM-DD in America/Los_Angeles (when Gemini RPD quotas reset)."""
    utc_dt = now_utc or dt.datetime.now(dt.timezone.utc)
    try:
        return utc_dt.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()
    except ZoneInfoNotFoundError:
        return (utc_dt + _us_pacific_offset(utc_dt)).date().isoformat()


def resolve_limits(model: str, overrides: dict[str, ModelLimits] | None = None) -> ModelLimits:
    """Resolve RPM/TPM/RPD limits for a model ID using overrides or family rules."""
    if overrides and model in overrides:
        return overrides[model]
    lower = model.lower()
    for needle, limits in DEFAULT_LIMIT_RULES:
        if needle in lower:
            return limits
    return ModelLimits(rpm=5, tpm=250_000, rpd=20)


class QuotaManager:
    """Thread-safe RPM/TPM sliding-window and Pacific-date persistent RPD tracker."""

    def __init__(self, cache_dir: Path, overrides: dict[str, ModelLimits] | None = None) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.overrides = overrides or {}
        self._lock = threading.Lock()
        self._windows: dict[str, deque[tuple[float, int]]] = {}

    def _rpd_file(self) -> Path:
        return self.cache_dir / f"quota_{pacific_today()}.json"

    def _load_rpd(self) -> dict[str, int]:
        path = self._rpd_file()
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def _save_rpd(self, counts: dict[str, int]) -> None:
        path = self._rpd_file()
        path.write_text(json.dumps(counts, indent=2, sort_keys=True), encoding="utf-8")

    def get_rpd_used(self, model: str) -> int:
        """Return calls recorded today (Pacific time) for model."""
        with self._lock:
            return self._load_rpd().get(model, 0)

    def acquire(self, model: str, est_tokens: int = 1000) -> None:
        """Block if RPM/TPM window is full; raise QuotaExhaustedError if RPD is reached."""
        limits = resolve_limits(model, self.overrides)
        while True:
            sleep_for = 0.0
            with self._lock:
                rpd_counts = self._load_rpd()
                if rpd_counts.get(model, 0) >= limits.rpd:
                    raise QuotaExhaustedError(f"Daily RPD limit ({limits.rpd}) reached for {model}")

                now = time.monotonic()
                win = self._windows.setdefault(model, deque())
                while win and (now - win[0][0]) >= 60.0:
                    win.popleft()

                used_rpm = len(win)
                used_tpm = sum(t for _, t in win)
                if used_rpm < limits.rpm and (used_tpm + est_tokens <= limits.tpm or used_rpm == 0):
                    win.append((now, est_tokens))
                    return

                oldest = win[0][0] if win else now
                sleep_for = max(0.5, 60.0 - (now - oldest) + 0.1)
            time.sleep(sleep_for)

    def record_usage(self, model: str, input_tokens: int, output_tokens: int) -> None:
        """Persist 1 request to today's Pacific RPD file and adjust latest TPM window entry."""
        total = max(0, input_tokens + output_tokens)
        with self._lock:
            counts = self._load_rpd()
            counts[model] = counts.get(model, 0) + 1
            self._save_rpd(counts)
            win = self._windows.get(model)
            if win and total > 0:
                ts, _ = win.pop()
                win.append((ts, total))
