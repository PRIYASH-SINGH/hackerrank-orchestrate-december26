"""Unit tests for code/llm/ (Pacific quota persistence, disk cache, fallback, MP4 polling).
Exists to verify quota safety and SDK behavior with zero live API calls."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import BaseModel

from llm.client import GeminiClient
from llm.quota import ModelLimits, QuotaExhaustedError, QuotaManager, pacific_today


class _DummySchema(BaseModel):
    answer: str


def test_pacific_today_dst_and_pst() -> None:
    """Pacific date resets at midnight America/Los_Angeles (07:00 UTC PDT, 08:00 UTC PST)."""
    # Summer (PDT = UTC-7): 06:59 UTC is still previous Pacific day
    assert pacific_today(dt.datetime(2026, 6, 5, 6, 59, tzinfo=dt.timezone.utc)) == "2026-06-04"
    assert pacific_today(dt.datetime(2026, 6, 5, 7, 1, tzinfo=dt.timezone.utc)) == "2026-06-05"
    # Winter (PST = UTC-8): 07:59 UTC is still previous Pacific day
    assert pacific_today(dt.datetime(2026, 1, 15, 7, 59, tzinfo=dt.timezone.utc)) == "2026-01-14"
    assert pacific_today(dt.datetime(2026, 1, 15, 8, 1, tzinfo=dt.timezone.utc)) == "2026-01-15"


def test_quota_manager_rpd_persistence_and_exhaustion(tmp_path: Path) -> None:
    """RPD counters persist to Pacific-dated JSON and raise QuotaExhaustedError at limit."""
    qm = QuotaManager(tmp_path, overrides={"m-test": ModelLimits(rpm=10, tpm=10_000, rpd=2)})
    qm.acquire("m-test", est_tokens=100)
    qm.record_usage("m-test", 50, 20)
    qm.acquire("m-test", est_tokens=100)
    qm.record_usage("m-test", 50, 20)

    # New instance reloads persisted Pacific-date file
    qm2 = QuotaManager(tmp_path, overrides={"m-test": ModelLimits(rpm=10, tpm=10_000, rpd=2)})
    assert qm2.get_rpd_used("m-test") == 2
    with pytest.raises(QuotaExhaustedError):
        qm2.acquire("m-test", est_tokens=100)


def test_gemini_client_caching_and_structured_json(tmp_path: Path) -> None:
    """Identical calls hit disk cache without touching SDK; JSON schema parses output."""
    sdk = MagicMock()
    sdk.models.generate_content.return_value = SimpleNamespace(
        text='{"answer": "ok"}',
        usage_metadata=SimpleNamespace(prompt_token_count=12, candidates_token_count=4),
    )
    client = GeminiClient(api_key="dummy", cache_dir=tmp_path, sdk_client=sdk)

    r1 = client.generate("gemini-3.5-flash-lite", "hello", response_schema=_DummySchema)
    assert not r1.cached
    assert r1.parsed == {"answer": "ok"}
    assert sdk.models.generate_content.call_count == 1

    r2 = client.generate("gemini-3.5-flash-lite", "hello", response_schema=_DummySchema)
    assert r2.cached
    assert r2.parsed == {"answer": "ok"}
    assert sdk.models.generate_content.call_count == 1


def test_gemini_client_mp4_polls_until_active_and_deletes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """MP4 upload polls Files API until ACTIVE and deletes the uploaded file after inference."""
    monkeypatch.setattr("llm.client.time.sleep", lambda _: None)
    vid = tmp_path / "sample.mp4"
    vid.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    sdk = MagicMock()
    sdk.files.upload.return_value = SimpleNamespace(name="files/abc", state=SimpleNamespace(name="PROCESSING"))
    sdk.files.get.return_value = SimpleNamespace(name="files/abc", state=SimpleNamespace(name="ACTIVE"))
    sdk.models.generate_content.return_value = SimpleNamespace(
        text="video ok",
        usage_metadata=SimpleNamespace(prompt_token_count=200, candidates_token_count=10),
    )

    client = GeminiClient(api_key="dummy", cache_dir=tmp_path, sdk_client=sdk)
    resp = client.generate("gemini-3.5-flash-lite", "describe video", media_paths=[vid])
    assert resp.text == "video ok"
    sdk.files.get.assert_called_once_with(name="files/abc")
    sdk.files.delete.assert_called_once_with(name="files/abc")


def test_gemini_client_fallback_on_429(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fallback chain retries 429 and moves to the next model in the tier."""
    monkeypatch.setattr("llm.client.time.sleep", lambda _: None)
    sdk = MagicMock()
    sdk.models.generate_content.side_effect = [
        RuntimeError("429 RESOURCE_EXHAUSTED"),
        RuntimeError("429 RESOURCE_EXHAUSTED"),
        RuntimeError("429 RESOURCE_EXHAUSTED"),
        SimpleNamespace(text="fallback ok", usage_metadata=SimpleNamespace(prompt_token_count=5, candidates_token_count=2)),
    ]
    client = GeminiClient(api_key="dummy", cache_dir=tmp_path, sdk_client=sdk)
    resp = client.generate_with_fallback(["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"], "hi")
    assert resp.model == "gemini-3.1-flash-lite"
    assert resp.text == "fallback ok"
