"""Retrieve the shared campaign brief for a campaign_id.
Exists to ground decisions in the client's stated campaign goal, audience, and budget."""

from __future__ import annotations

from typing import Any

from store.sqlite_store import SqliteStore
from tools.ledger import TraceLedger, attach_evidence


def get_brief(store: SqliteStore, campaign_id: str, ledger: TraceLedger | None = None) -> dict[str, Any]:
    """Fetch campaign brief Markdown metadata and text for campaign_id."""
    brief = store.get_brief(campaign_id)
    payload = {
        "campaign_id": brief.campaign_id,
        "title": brief.title,
        "filename": brief.filename,
        "content": brief.content,
        "source_ids": [brief.campaign_id],
    }
    return attach_evidence(ledger, "get_brief", {"campaign_id": campaign_id}, payload, source_ids=[brief.campaign_id])
