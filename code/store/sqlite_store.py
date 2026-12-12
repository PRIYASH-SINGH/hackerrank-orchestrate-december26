"""Read-only SQLite and CSV/brief loader enforcing inclusive <= as_of filtering.
Exists so no tool or agent loop can ever retrieve evidence reported after a request's as_of."""

from __future__ import annotations

from contextlib import contextmanager
import csv
import datetime as dt
import re
import sqlite3
from pathlib import Path
from typing import Iterator

from store.models import (
    AbTestArm,
    AdCreative,
    AdLimit,
    CampaignBrief,
    CaseScope,
    DeliveryRecord,
    MarketingRequest,
    OutcomeReport,
    SecondaryReport,
    VideoSegmentMetric,
)

_CAMPAIGN_ID_RE = re.compile(r"\*\*Campaign ID\*\*\s+`([^`]+)`")


def _validate_iso_date(value: str) -> str:
    """Verify YYYY-MM-DD format so SQLite lexical date comparisons are always valid."""
    dt.date.fromisoformat(value)
    return value


def _to_optional_float(raw: str) -> float | None:
    """Convert blank CSV numeric cell to None, else float."""
    stripped = raw.strip()
    return float(stripped) if stripped else None


class SqliteStore:
    """Central read-only data layer over dataset/ CSVs, briefs, and 8 SQLite databases."""

    def __init__(self, dataset_dir: Path) -> None:
        self.dataset_dir = Path(dataset_dir)
        if not self.dataset_dir.exists():
            raise FileNotFoundError(f"Dataset directory not found: {self.dataset_dir}")
        self._briefs_cache: dict[str, CampaignBrief] | None = None
        self._requests_cache: dict[str, MarketingRequest] | None = None

    @contextmanager
    def _connect_ro(self, db_filename: str) -> Iterator[sqlite3.Connection]:
        """Open a SQLite file in strict read-only URI mode and always close the handle."""
        db_path = (self.dataset_dir / db_filename).resolve()
        if not db_path.exists():
            raise FileNotFoundError(f"SQLite file not found: {db_path}")
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def load_requests(self, sample: bool = False) -> list[MarketingRequest]:
        """Load scored (marketing_requests.csv) or sample (sample_marketing_requests.csv) rows."""
        filename = "sample_marketing_requests.csv" if sample else "marketing_requests.csv"
        path = self.dataset_dir / filename
        with path.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        return [
            MarketingRequest(
                case_id=r["case_id"],
                campaign_id=r["campaign_id"],
                question=r["question"],
                as_of=_validate_iso_date(r["as_of"]),
                decision_deadline=_validate_iso_date(r["decision_deadline"]),
                budget_usd=float(r["budget_usd"]),
                objective=r["objective"],  # type: ignore[arg-type]
                success_event=r["success_event"],
                outcome_value_usd=_to_optional_float(r["outcome_value_usd"]),
                incentive_cost_usd=_to_optional_float(r["incentive_cost_usd"]),
                secondary_metric=r["secondary_metric"],
                secondary_operator=r["secondary_operator"],  # type: ignore[arg-type]
                secondary_limit_pct=float(r["secondary_limit_pct"]),
            )
            for r in rows
        ]

    def get_request(self, case_id: str, include_sample: bool = True) -> MarketingRequest:
        """Fetch a single MarketingRequest by case_id."""
        if self._requests_cache is None:
            all_reqs = self.load_requests(sample=False)
            if include_sample:
                all_reqs.extend(self.load_requests(sample=True))
            self._requests_cache = {r.case_id: r for r in all_reqs}
        if case_id not in self._requests_cache:
            raise KeyError(f"Unknown case_id: {case_id}")
        return self._requests_cache[case_id]

    def load_briefs(self) -> dict[str, CampaignBrief]:
        """Load all campaign brief Markdown files keyed by campaign_id."""
        if self._briefs_cache is not None:
            return self._briefs_cache
        briefs_dir = self.dataset_dir / "campaign_briefs"
        result: dict[str, CampaignBrief] = {}
        for md_path in sorted(briefs_dir.glob("*.md")):
            text = md_path.read_text(encoding="utf-8")
            match = _CAMPAIGN_ID_RE.search(text)
            if not match:
                raise ValueError(f"Could not find Campaign ID in brief: {md_path}")
            campaign_id = match.group(1)
            first_line = text.splitlines()[0].lstrip("# ").strip()
            result[campaign_id] = CampaignBrief(
                campaign_id=campaign_id,
                title=first_line,
                filename=md_path.name,
                content=text,
            )
        self._briefs_cache = result
        return result

    def get_brief(self, campaign_id: str) -> CampaignBrief:
        """Fetch a campaign brief by campaign_id."""
        briefs = self.load_briefs()
        if campaign_id not in briefs:
            raise KeyError(f"Unknown campaign_id: {campaign_id}")
        return briefs[campaign_id]

    def get_campaign_ads(self, campaign_id: str, include_peer: bool = True) -> list[AdCreative]:
        """Return all ads for a campaign, optionally including peer benchmark ads."""
        sql = "SELECT * FROM ads WHERE campaign_id = ?"
        params: list[object] = [campaign_id]
        if not include_peer:
            sql += " AND ad_source = 'campaign'"
        sql += " ORDER BY ad_id"
        with self._connect_ro("ads.sqlite") as conn:
            rows = conn.execute(sql, params).fetchall()
        return [AdCreative(**dict(r)) for r in rows]

    def get_ad(self, ad_id: str) -> AdCreative:
        """Fetch a single ad creative by ad_id."""
        with self._connect_ro("ads.sqlite") as conn:
            row = conn.execute("SELECT * FROM ads WHERE ad_id = ?", (ad_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown ad_id: {ad_id}")
        return AdCreative(**dict(row))

    def get_case_scopes(self, case_id: str, eligible_only: bool = False) -> list[CaseScope]:
        """Return all scopes belonging to a case_id."""
        sql = "SELECT * FROM case_scopes WHERE case_id = ?"
        if eligible_only:
            sql += " AND eligible = 1"
        sql += " ORDER BY scope_id"
        with self._connect_ro("case_scopes.sqlite") as conn:
            rows = conn.execute(sql, (case_id,)).fetchall()
        return [CaseScope(**dict(r)) for r in rows]

    def get_scope(self, scope_id: str) -> CaseScope:
        """Fetch a single scope by scope_id."""
        with self._connect_ro("case_scopes.sqlite") as conn:
            row = conn.execute("SELECT * FROM case_scopes WHERE scope_id = ?", (scope_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown scope_id: {scope_id}")
        return CaseScope(**dict(row))

    def get_deliveries(self, scope_ids: list[str], as_of: str) -> list[DeliveryRecord]:
        """Return deliveries in scope_ids with delivery_date <= as_of."""
        cutoff = _validate_iso_date(as_of)
        if not scope_ids:
            return []
        placeholders = ",".join("?" for _ in scope_ids)
        sql = (
            f"SELECT * FROM delivery_report "
            f"WHERE scope_id IN ({placeholders}) AND delivery_date <= ? "
            f"ORDER BY delivery_id"
        )
        with self._connect_ro("delivery_report.sqlite") as conn:
            rows = conn.execute(sql, [*scope_ids, cutoff]).fetchall()
        return [DeliveryRecord(**dict(r)) for r in rows]

    def get_peer_deliveries(self, campaign_id: str, as_of: str) -> list[DeliveryRecord]:
        """Return peer deliveries for a campaign with delivery_date <= as_of."""
        cutoff = _validate_iso_date(as_of)
        peer_ads = [a.ad_id for a in self.get_campaign_ads(campaign_id, include_peer=True) if a.ad_source == "peer"]
        if not peer_ads:
            return []
        placeholders = ",".join("?" for _ in peer_ads)
        sql = (
            f"SELECT * FROM delivery_report "
            f"WHERE ad_id IN ({placeholders}) AND delivery_date <= ? "
            f"ORDER BY delivery_id"
        )
        with self._connect_ro("delivery_report.sqlite") as conn:
            rows = conn.execute(sql, [*peer_ads, cutoff]).fetchall()
        return [DeliveryRecord(**dict(r)) for r in rows]

    def get_outcome_reports(
        self,
        delivery_ids: list[str],
        as_of: str,
        event: str | None = None,
        latest_only: bool = True,
    ) -> list[OutcomeReport]:
        """Return outcome reports with reported_on <= as_of, keeping latest snapshot per (delivery_id, event)."""
        cutoff = _validate_iso_date(as_of)
        if not delivery_ids:
            return []
        placeholders = ",".join("?" for _ in delivery_ids)
        sql = f"SELECT * FROM outcome_reports WHERE delivery_id IN ({placeholders}) AND reported_on <= ?"
        params: list[object] = [*delivery_ids, cutoff]
        if event is not None:
            sql += " AND event = ?"
            params.append(event)
        sql += " ORDER BY delivery_id, event, reported_on DESC, report_id DESC"

        with self._connect_ro("outcome_reports.sqlite") as conn:
            rows = conn.execute(sql, params).fetchall()

        reports = [OutcomeReport(**dict(r)) for r in rows]
        if not latest_only:
            return reports

        # D9: keep only the latest snapshot per (delivery_id, event) visible by as_of.
        seen: set[tuple[str, str]] = set()
        latest: list[OutcomeReport] = []
        for rep in reports:
            key = (rep.delivery_id, rep.event)
            if key not in seen:
                seen.add(key)
                latest.append(rep)
        return latest

    def get_secondary_reports(
        self,
        delivery_ids: list[str],
        as_of: str,
        metric: str | None = None,
        latest_only: bool = True,
    ) -> list[SecondaryReport]:
        """Return secondary reports with reported_on <= as_of, keeping latest snapshot per (delivery_id, metric)."""
        cutoff = _validate_iso_date(as_of)
        if not delivery_ids:
            return []
        placeholders = ",".join("?" for _ in delivery_ids)
        sql = f"SELECT * FROM secondary_reports WHERE delivery_id IN ({placeholders}) AND reported_on <= ?"
        params: list[object] = [*delivery_ids, cutoff]
        if metric is not None:
            sql += " AND metric = ?"
            params.append(metric)
        sql += " ORDER BY delivery_id, metric, reported_on DESC, report_id DESC"

        with self._connect_ro("secondary_reports.sqlite") as conn:
            rows = conn.execute(sql, params).fetchall()

        reports = [SecondaryReport(**dict(r)) for r in rows]
        if not latest_only:
            return reports

        # D9: keep only the latest snapshot per (delivery_id, metric) visible by as_of.
        seen: set[tuple[str, str]] = set()
        latest: list[SecondaryReport] = []
        for rep in reports:
            key = (rep.delivery_id, rep.metric)
            if key not in seen:
                seen.add(key)
                latest.append(rep)
        return latest

    def get_ad_limits(
        self,
        scope_id: str,
        ad_id: str | None,
        as_of: str,
    ) -> list[AdLimit]:
        """Return ad limits for a scope (and optional ad_id) with reported_on <= as_of, labeled active vs upcoming."""
        cutoff = _validate_iso_date(as_of)
        sql = "SELECT * FROM ad_limits WHERE scope_id = ? AND reported_on <= ?"
        params: list[object] = [scope_id, cutoff]
        if ad_id is not None:
            sql += " AND ad_id = ?"
            params.append(ad_id)
        sql += " ORDER BY reported_on DESC, effective_on DESC, limit_id DESC"

        with self._connect_ro("ad_limits.sqlite") as conn:
            rows = conn.execute(sql, params).fetchall()

        return [
            AdLimit(
                **dict(r),
                is_active=(r["effective_on"] <= cutoff),
                is_upcoming=(r["effective_on"] > cutoff),
            )
            for r in rows
        ]

    def get_limits_for_scopes(self, scope_ids: list[str], as_of: str) -> list[AdLimit]:
        """Return all ad limits across multiple scopes with reported_on <= as_of."""
        cutoff = _validate_iso_date(as_of)
        if not scope_ids:
            return []
        placeholders = ",".join("?" for _ in scope_ids)
        sql = (
            f"SELECT * FROM ad_limits "
            f"WHERE scope_id IN ({placeholders}) AND reported_on <= ? "
            f"ORDER BY scope_id, ad_id, reported_on DESC, effective_on DESC, limit_id DESC"
        )
        with self._connect_ro("ad_limits.sqlite") as conn:
            rows = conn.execute(sql, [*scope_ids, cutoff]).fetchall()
        return [
            AdLimit(
                **dict(r),
                is_active=(r["effective_on"] <= cutoff),
                is_upcoming=(r["effective_on"] > cutoff),
            )
            for r in rows
        ]

    def get_ab_tests(self, delivery_ids: list[str], as_of: str) -> list[AbTestArm]:
        """Return A/B test arm rows involving delivery_ids with reported_on <= as_of."""
        cutoff = _validate_iso_date(as_of)
        if not delivery_ids:
            return []
        placeholders = ",".join("?" for _ in delivery_ids)
        sql = (
            f"SELECT * FROM ab_tests "
            f"WHERE delivery_id IN ({placeholders}) AND reported_on <= ? "
            f"ORDER BY comparison_id, arm_id, delivery_id"
        )
        with self._connect_ro("ab_tests.sqlite") as conn:
            rows = conn.execute(sql, [*delivery_ids, cutoff]).fetchall()
        return [AbTestArm(**dict(r)) for r in rows]

    def get_video_segments(self, delivery_ids: list[str], as_of: str) -> list[VideoSegmentMetric]:
        """Return video segment metrics for delivery_ids with reported_on <= as_of."""
        cutoff = _validate_iso_date(as_of)
        if not delivery_ids:
            return []
        placeholders = ",".join("?" for _ in delivery_ids)
        sql = (
            f"SELECT * FROM video_segment_metrics "
            f"WHERE delivery_id IN ({placeholders}) AND reported_on <= ? "
            f"ORDER BY delivery_id, segment_start_ms"
        )
        with self._connect_ro("video_segment_metrics.sqlite") as conn:
            rows = conn.execute(sql, [*delivery_ids, cutoff]).fetchall()
        return [VideoSegmentMetric(**dict(r)) for r in rows]

    def counts(self) -> dict[str, int]:
        """Return raw row counts across CSVs, briefs, media, and all 8 SQLite tables for --dry-run."""
        table_dbs = [
            ("ads", "ads.sqlite", "ads"),
            ("case_scopes", "case_scopes.sqlite", "case_scopes"),
            ("delivery_report", "delivery_report.sqlite", "delivery_report"),
            ("outcome_reports", "outcome_reports.sqlite", "outcome_reports"),
            ("secondary_reports", "secondary_reports.sqlite", "secondary_reports"),
            ("ad_limits", "ad_limits.sqlite", "ad_limits"),
            ("ab_tests", "ab_tests.sqlite", "ab_tests"),
            ("video_segment_metrics", "video_segment_metrics.sqlite", "video_segment_metrics"),
        ]
        summary: dict[str, int] = {
            "scored_requests": len(self.load_requests(sample=False)),
            "sample_requests": len(self.load_requests(sample=True)),
            "campaign_briefs": len(self.load_briefs()),
            "media_files": sum(1 for p in (self.dataset_dir / "media").rglob("*") if p.is_file()),
        }
        for key, db_file, table_name in table_dbs:
            with self._connect_ro(db_file) as conn:
                summary[key] = int(conn.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0])
        return summary
