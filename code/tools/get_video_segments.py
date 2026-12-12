"""Query video segment playback retention and CTA engagement available by as_of.
Exists so creative video opening edits cite exact MM:SS timestamps and segment CTA rates."""

from __future__ import annotations

from typing import Any

from store.sqlite_store import SqliteStore
from tools.ledger import TraceLedger, attach_evidence


def _format_ms(ms: int) -> str:
    """Format milliseconds into MM:SS (or MM:SS.s when not an exact second)."""
    total_sec = ms / 1000.0
    mins = int(total_sec // 60)
    secs = total_sec % 60
    if ms % 1000 == 0:
        return f"{mins:02d}:{int(secs):02d}"
    return f"{mins:02d}:{secs:04.1f}"


def get_video_segments(
    store: SqliteStore,
    case_id: str,
    ad_id: str | None = None,
    delivery_id: str | None = None,
    ledger: TraceLedger | None = None,
) -> dict[str, Any]:
    """Return video segment metrics <= as_of with formatted MM:SS timestamps and CTA rate."""
    req = store.get_request(case_id)
    scope_ids = [s.scope_id for s in store.get_case_scopes(case_id)]
    delivs = store.get_deliveries(scope_ids, req.as_of)
    if ad_id is not None:
        delivs = [d for d in delivs if d.ad_id == ad_id]
    if delivery_id is not None:
        delivs = [d for d in delivs if d.delivery_id == delivery_id]

    deliv_ad = {d.delivery_id: d.ad_id for d in delivs}
    segments = store.get_video_segments(list(deliv_ad.keys()), req.as_of)

    rows: list[dict[str, Any]] = []
    for seg in segments:
        retention_pct = (
            round((seg.playbacks_at_end / seg.playbacks_at_start) * 100.0, 2)
            if seg.playbacks_at_start > 0
            else None
        )
        cta_per_100 = (
            round((seg.cta_clicks / seg.playbacks_at_start) * 100.0, 2)
            if seg.playbacks_at_start > 0
            else None
        )
        rows.append(
            {
                **seg.model_dump(),
                "ad_id": deliv_ad.get(seg.delivery_id),
                "timestamp_range": f"{_format_ms(seg.segment_start_ms)}–{_format_ms(seg.segment_end_ms)}",
                "retention_pct": retention_pct,
                "cta_clicks_per_100_starts": cta_per_100,
            }
        )

    source_ids = [s.segment_report_id for s in segments]
    payload = {
        "case_id": case_id,
        "as_of": req.as_of,
        "count": len(rows),
        "segments": rows,
        "source_ids": source_ids,
    }
    return attach_evidence(
        ledger,
        "get_video_segments",
        {"case_id": case_id, "ad_id": ad_id, "delivery_id": delivery_id},
        payload,
        source_ids=source_ids,
        as_of=req.as_of,
    )
