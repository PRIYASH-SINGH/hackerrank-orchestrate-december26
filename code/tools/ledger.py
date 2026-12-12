"""Lightweight evidence ledger and trace recorder for deterministic tool invocations.
Exists so every tool result gets a citable evidence_id and feeds Phase 3-5 traces and evals."""

from __future__ import annotations

import datetime as dt
from typing import Any
from pydantic import BaseModel, Field


class LedgerEntry(BaseModel):
    """One recorded tool invocation and its citable source IDs."""

    evidence_id: str
    tool_name: str
    args: dict[str, Any]
    source_ids: list[str] = Field(default_factory=list)
    as_of: str | None = None
    result: dict[str, Any]
    recorded_at: str


class TraceLedger:
    """In-memory per-case trace recorder assigning sequential evidence IDs."""

    def __init__(self, case_id: str = "", as_of: str | None = None) -> None:
        self.case_id = case_id
        self.as_of = as_of
        self.entries: list[LedgerEntry] = []

    def record(
        self,
        tool_name: str,
        args: dict[str, Any],
        result: dict[str, Any],
        source_ids: list[str] | None = None,
        as_of: str | None = None,
    ) -> str:
        """Assign an evidence_id, store the tool output, and return the evidence_id."""
        eid = f"ev_{len(self.entries) + 1:04d}"
        enriched = dict(result)
        enriched["evidence_id"] = eid
        entry = LedgerEntry(
            evidence_id=eid,
            tool_name=tool_name,
            args=args,
            source_ids=list(source_ids or []),
            as_of=as_of or self.as_of,
            result=enriched,
            recorded_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        )
        self.entries.append(entry)
        return eid


def attach_evidence(
    ledger: TraceLedger | None,
    tool_name: str,
    args: dict[str, Any],
    result: dict[str, Any],
    source_ids: list[str] | None = None,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Attach an evidence_id (from ledger or standalone) to a tool result dict."""
    out = dict(result)
    if ledger is not None:
        out["evidence_id"] = ledger.record(tool_name, args, out, source_ids=source_ids, as_of=as_of)
    else:
        out["evidence_id"] = f"{tool_name}_1"
    return out
