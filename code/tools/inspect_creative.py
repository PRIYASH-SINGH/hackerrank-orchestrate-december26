"""Inspect ad copy, images, carousels, or MP4 videos using VLM (or skip for text-only ads).
Exists to ground creative recommendations in visual facts, cached by normalized media_paths."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from llm.client import GeminiClient, LLMClient
from store.sqlite_store import SqliteStore
from tools.ledger import TraceLedger, attach_evidence

DEFAULT_CREATIVE_PROMPT = (
    "Inspect the attached ad visual/video objectively. Describe the opening scene (first 3 seconds if video), "
    "key visual elements, product or offer shown, any on-screen text or price/CTA cues, and any detail "
    "that could affect conversion or return/cancellation rates."
)


class CreativeObservation(BaseModel):
    """Structured objective VLM visual inspection summary."""

    summary: str
    opening_scene: str | None = None
    product_shown: str | None = None
    on_screen_text: list[str] = Field(default_factory=list)
    visual_elements: list[str] = Field(default_factory=list)
    cta_visible: str | None = None
    observations: list[str] = Field(default_factory=list)


def _normalize_media_key(rel_paths: list[str]) -> str:
    """Normalize relative media paths so shared assets share one cache key across ads."""
    return "|".join(p.replace("\\", "/").strip() for p in rel_paths if p.strip())


def inspect_creative(
    store: SqliteStore,
    llm_client: LLMClient | None,
    ad_id: str,
    *,
    question: str = DEFAULT_CREATIVE_PROMPT,
    model: str | list[str] = "gemini-3.5-flash-lite",
    cache_dir: Path | None = None,
    ledger: TraceLedger | None = None,
) -> dict[str, Any]:
    """Inspect an ad creative: 0-call shortcut for text-only; visual VLM cached by normalized media_paths."""
    ad = store.get_ad(ad_id)
    rel_paths = ad.media_paths
    model_chain = [model] if isinstance(model, str) else list(model)
    cache_model_key = model_chain[0]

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
    media_key = _normalize_media_key(rel_paths)
    prompt_hash = hashlib.sha256(question.encode("utf-8")).hexdigest()[:16]

    cpath: Path | None = None
    if cache_dir is not None:
        cc_dir = Path(cache_dir) / "creative_cache"
        cc_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(f"{media_key}|{cache_model_key}|{prompt_hash}".encode("utf-8")).hexdigest()[:24]
        cpath = cc_dir / f"media_{digest}.json"
        if cpath.exists():
            visual_cache = json.loads(cpath.read_text(encoding="utf-8"))
            payload = {
                "ad_id": ad.ad_id,
                "brand": ad.brand,
                "ad_source": ad.ad_source,
                "media_type": visual_cache["media_type"],
                "media_paths": rel_paths,
                "ad_copy": ad.ad_copy,
                "cta": ad.cta,
                "model": visual_cache["model"],
                "cached": True,
                "used_metadata_fallback": visual_cache.get("used_metadata_fallback", False),
                "inspection": visual_cache["inspection"],
                "source_ids": [ad.ad_id],
            }
            return attach_evidence(ledger, "inspect_creative", {"ad_id": ad_id}, payload, source_ids=[ad.ad_id])

    if llm_client is None:
        raise ValueError(f"llm_client is required to inspect visual ad {ad_id}")

    visual_prompt = f"Brand: {ad.brand} | Media Type: {media_type} | Files: {media_key}\nTask: {question}"

    used_metadata_fallback = False
    try:
        if isinstance(llm_client, GeminiClient):
            resp = llm_client.generate_with_fallback(
                model_chain,
                visual_prompt,
                media_paths=abs_paths,
                response_schema=CreativeObservation,
                temperature=0.1,
                est_tokens=2500 if is_video else 1200,
            )
        else:
            resp = llm_client.generate(
                model_chain[0],
                visual_prompt,
                media_paths=abs_paths,
                response_schema=CreativeObservation,
                temperature=0.1,
                est_tokens=2500 if is_video else 1200,
            )
        inspection = resp.parsed if isinstance(resp.parsed, dict) else {"summary": resp.text}
        used_model = resp.model
        was_cached = resp.cached
    except Exception as native_exc:
        if not is_video:
            raise
        # Graceful fallback without ffmpeg/OpenCV: rely on video_segment_metrics + copy/CTA metadata.
        used_metadata_fallback = True
        used_model = cache_model_key
        was_cached = False
        media_type = "video_metadata_fallback"
        inspection = {
            "summary": f"Native video inspection unavailable ({native_exc}); rely on video_segment_metrics and copy/CTA.",
            "opening_scene": None,
            "product_shown": None,
            "on_screen_text": [],
            "visual_elements": [],
            "cta_visible": ad.cta,
            "observations": [f"Fallback to metadata for {media_key}"],
        }

    if cpath is not None and not used_metadata_fallback:
        cpath.write_text(
            json.dumps(
                {
                    "media_key": media_key,
                    "media_type": media_type,
                    "model": used_model,
                    "used_metadata_fallback": used_metadata_fallback,
                    "inspection": inspection,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    payload = {
        "ad_id": ad.ad_id,
        "brand": ad.brand,
        "ad_source": ad.ad_source,
        "media_type": media_type,
        "media_paths": rel_paths,
        "ad_copy": ad.ad_copy,
        "cta": ad.cta,
        "model": used_model,
        "cached": was_cached,
        "used_metadata_fallback": used_metadata_fallback,
        "inspection": inspection,
        "source_ids": [ad.ad_id],
    }
    return attach_evidence(ledger, "inspect_creative", {"ad_id": ad_id}, payload, source_ids=[ad.ad_id])
