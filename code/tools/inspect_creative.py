"""Inspect ad copy, images, carousels, or MP4 videos using VLM (or skip for text-only ads).
Exists to ground creative recommendations in actual visual/audio details, cached per (ad_id, model, prompt)."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from llm.client import LLMClient
from store.sqlite_store import SqliteStore
from tools.ledger import TraceLedger, attach_evidence

DEFAULT_CREATIVE_PROMPT = (
    "Inspect this ad creative carefully. Describe the opening scene (first 3 seconds if video), "
    "key visual elements, product or offer shown, any on-screen text or price/CTA cues, and any detail "
    "that could affect conversion or return/cancellation rates."
)


class CreativeObservation(BaseModel):
    """Structured VLM inspection summary for one ad creative."""

    summary: str
    opening_scene: str | None = None
    product_shown: str | None = None
    on_screen_text: list[str] = Field(default_factory=list)
    visual_elements: list[str] = Field(default_factory=list)
    cta_visible: str | None = None
    observations: list[str] = Field(default_factory=list)


def _extract_keyframes(video_path: Path, max_frames: int = 4) -> list[Path]:
    """Optional fallback to extract evenly spaced JPG frames via ffmpeg if installed."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return []
    out_dir = Path(tempfile.mkdtemp(prefix="kf_"))
    pattern = str(out_dir / "frame_%02d.jpg")
    cmd = [ffmpeg, "-y", "-i", str(video_path), "-vf", "fps=1/2", "-frames:v", str(max_frames), pattern]
    res = subprocess.run(cmd, capture_output=True, check=False)
    if res.returncode != 0:
        return []
    return sorted(out_dir.glob("frame_*.jpg"))


def inspect_creative(
    store: SqliteStore,
    llm_client: LLMClient | None,
    ad_id: str,
    *,
    question: str = DEFAULT_CREATIVE_PROMPT,
    model: str = "gemini-3.5-flash-lite",
    cache_dir: Path | None = None,
    ledger: TraceLedger | None = None,
) -> dict[str, Any]:
    """Inspect an ad creative: 0-call shortcut for text-only, VLM cached by (ad_id, model, prompt_hash)."""
    ad = store.get_ad(ad_id)
    rel_paths = ad.media_paths

    # Skip VLM completely for text-only ads.
    if not rel_paths:
        payload: dict[str, Any] = {
            "ad_id": ad.ad_id,
            "brand": ad.brand,
            "ad_source": ad.ad_source,
            "media_type": "text_only",
            "media_paths": [],
            "ad_copy": ad.ad_copy,
            "cta": ad.cta,
            "cached": True,
            "vlm_skipped": True,
            "inspection": {
                "summary": f"Text-only ad (no image/video attachment). Copy: {ad.ad_copy or ''}",
                "opening_scene": None,
                "product_shown": None,
                "on_screen_text": [],
                "visual_elements": [],
                "cta_visible": ad.cta,
                "observations": ["No visual attachment; inspect ad_copy and cta only."],
            },
            "source_ids": [ad.ad_id],
        }
        return attach_evidence(ledger, "inspect_creative", {"ad_id": ad_id}, payload, source_ids=[ad.ad_id])

    abs_paths = [store.dataset_dir / p for p in rel_paths]
    missing = [str(p) for p in abs_paths if not p.exists()]
    if missing:
        payload = {
            "ad_id": ad.ad_id,
            "media_type": "unavailable",
            "ad_copy": ad.ad_copy,
            "cta": ad.cta,
            "error": f"Missing local media file(s): {missing}",
            "source_ids": [ad.ad_id],
        }
        return attach_evidence(ledger, "inspect_creative", {"ad_id": ad_id}, payload, source_ids=[ad.ad_id])

    is_video = any(p.suffix.lower() == ".mp4" for p in abs_paths)
    media_type = "video" if is_video else ("carousel" if len(abs_paths) > 1 else "image")

    prompt_hash = hashlib.sha256(question.encode("utf-8")).hexdigest()[:16]
    cpath: Path | None = None
    if cache_dir is not None:
        cc_dir = Path(cache_dir) / "creative_cache"
        cc_dir.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha256(f"{ad_id}|{model}|{prompt_hash}".encode("utf-8")).hexdigest()[:24]
        cpath = cc_dir / f"{ad_id}_{key}.json"
        if cpath.exists():
            cached_payload = json.loads(cpath.read_text(encoding="utf-8"))
            cached_payload["cached"] = True
            return attach_evidence(ledger, "inspect_creative", {"ad_id": ad_id}, cached_payload, source_ids=[ad.ad_id])

    if llm_client is None:
        raise ValueError(f"llm_client is required to inspect visual ad {ad_id}")

    full_prompt = (
        f"Ad ID: {ad.ad_id} | Brand: {ad.brand} | Media Type: {media_type}\n"
        f"Ad Copy: {ad.ad_copy or '(none)'}\nCTA: {ad.cta or '(none)'}\n"
        f"Task: {question}"
    )

    used_keyframe_fallback = False
    try:
        resp = llm_client.generate(
            model,
            full_prompt,
            media_paths=abs_paths,
            response_schema=CreativeObservation,
            temperature=0.1,
            est_tokens=2500 if is_video else 1200,
        )
    except Exception as native_exc:
        if not is_video:
            raise
        keyframes = _extract_keyframes(abs_paths[0])
        if not keyframes:
            payload = {
                "ad_id": ad.ad_id,
                "brand": ad.brand,
                "ad_source": ad.ad_source,
                "media_type": "video_unavailable",
                "media_paths": rel_paths,
                "ad_copy": ad.ad_copy,
                "cta": ad.cta,
                "error": f"Native MP4 failed ({native_exc}) and keyframe extraction unavailable",
                "source_ids": [ad.ad_id],
            }
            return attach_evidence(ledger, "inspect_creative", {"ad_id": ad_id}, payload, source_ids=[ad.ad_id])
        used_keyframe_fallback = True
        resp = llm_client.generate(
            model,
            full_prompt + "\nNote: video provided as evenly spaced keyframes.",
            media_paths=keyframes,
            response_schema=CreativeObservation,
            temperature=0.1,
            est_tokens=1500,
        )

    inspection = resp.parsed if isinstance(resp.parsed, dict) else {"summary": resp.text}
    payload = {
        "ad_id": ad.ad_id,
        "brand": ad.brand,
        "ad_source": ad.ad_source,
        "media_type": media_type,
        "media_paths": rel_paths,
        "ad_copy": ad.ad_copy,
        "cta": ad.cta,
        "model": resp.model,
        "cached": resp.cached,
        "used_keyframe_fallback": used_keyframe_fallback,
        "inspection": inspection,
        "source_ids": [ad.ad_id],
    }
    if cpath is not None:
        cpath.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return attach_evidence(ledger, "inspect_creative", {"ad_id": ad_id}, payload, source_ids=[ad.ad_id])
