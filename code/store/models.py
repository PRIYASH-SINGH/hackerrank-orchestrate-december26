"""Pydantic domain models for requests, briefs, creatives, scopes, and reports.
Exists to enforce typed boundaries across the data store, tools, and tests."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class MarketingRequest(BaseModel):
    """One client budget decision request from marketing_requests.csv."""

    case_id: str
    campaign_id: str
    question: str
    as_of: str
    decision_deadline: str
    budget_usd: float
    objective: Literal["cost_per_outcome", "max_confirmed_outcomes", "net_value"]
    success_event: str
    outcome_value_usd: float | None = None
    incentive_cost_usd: float | None = None
    secondary_metric: str
    secondary_operator: Literal["<=", ">="]
    secondary_limit_pct: float


class CampaignBrief(BaseModel):
    """Markdown campaign brief parsed from dataset/campaign_briefs/."""

    campaign_id: str
    title: str
    filename: str
    content: str


class AdCreative(BaseModel):
    """Ad creative variant from ads.sqlite."""

    ad_id: str
    campaign_id: str
    ad_copy: str | None = None
    cta: str | None = None
    media_path: str = ""
    ad_source: Literal["campaign", "peer"]
    brand: str

    @property
    def media_paths(self) -> list[str]:
        """Split newline-delimited media paths (supporting text-only and carousel ads)."""
        return [p.strip() for p in self.media_path.splitlines() if p.strip()]


class CaseScope(BaseModel):
    """Market, audience, placement, eligibility, and spend cap from case_scopes.sqlite."""

    scope_id: str
    case_id: str | None = None
    country: str
    region: str
    audience: str
    platform: str
    channel: str
    device: str
    os: str
    language: str | None = None
    age_band: str
    eligible: int | None = None
    max_spend_usd: float | None = None


class DeliveryRecord(BaseModel):
    """Historical ad delivery metrics from delivery_report.sqlite."""

    delivery_id: str
    scope_id: str
    delivery_date: str
    impressions: int
    clicks: int
    interactions: int
    video_starts: int | None = None
    spend_usd: float
    ad_id: str


class OutcomeReport(BaseModel):
    """Funnel or qualifying outcome report snapshot from outcome_reports.sqlite."""

    report_id: str
    delivery_id: str
    event: str
    stage: Literal["funnel", "outcome"]
    count: int | None = None
    reported_on: str
    settles_on: str | None = None
    measurement_definition: str | None = None

    @property
    def is_pending(self) -> bool:
        """Return True when count is NULL (still inside review/settlement)."""
        return self.count is None


class SecondaryReport(BaseModel):
    """Secondary guardrail metric report snapshot from secondary_reports.sqlite."""

    report_id: str
    delivery_id: str
    metric: str
    numerator: int | None = None
    denominator: int
    window_days: int
    reported_on: str
    settles_on: str | None = None

    @property
    def is_pending(self) -> bool:
        """Return True when numerator is NULL (inside observation window)."""
        return self.numerator is None

    @property
    def rate_pct(self) -> float | None:
        """Compute percentage rate when settled and denominator > 0."""
        if self.numerator is None or self.denominator <= 0:
            return None
        return round((self.numerator / self.denominator) * 100.0, 2)


class AdLimit(BaseModel):
    """Ad-specific spend/capacity limit from ad_limits.sqlite, labeled by effective_on vs as_of."""

    limit_id: str
    scope_id: str
    ad_id: str
    max_spend_usd: float
    remaining_capacity: int | None = None
    effective_on: str
    reported_on: str
    reason: str
    is_active: bool = Field(description="True when effective_on <= as_of")
    is_upcoming: bool = Field(description="True when reported_on <= as_of < effective_on")


class AbTestArm(BaseModel):
    """One arm-delivery assignment row from ab_tests.sqlite."""

    comparison_id: str
    arm_id: str
    delivery_id: str
    assignment_method: str
    changed_element: str
    held_fixed: str
    reported_on: str


class VideoSegmentMetric(BaseModel):
    """Video segment playback and CTA click metrics from video_segment_metrics.sqlite."""

    segment_report_id: str
    delivery_id: str
    segment_start_ms: int
    segment_end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: int
    reported_on: str
