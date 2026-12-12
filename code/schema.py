"""Output contract models and row validator derived from dataset/output_json.md.
Exists as the single source of truth for output.csv columns, JSON shapes, and enums."""

from __future__ import annotations

import json
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

OUTPUT_COLUMNS: tuple[str, ...] = (
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
)

MetricStatus = Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]
SecondaryOperator = Literal["<=", ">="]
ComparisonStatus = Literal["analyzed", "proposed"]


class ScopeRef(BaseModel):
    """Nested scope reference object inside allocations_json and decision_metrics_json."""

    model_config = ConfigDict(extra="forbid")
    scope_id: str = Field(min_length=1)


class AllocationItem(BaseModel):
    """One funded placement entry in allocations_json."""

    model_config = ConfigDict(extra="forbid")
    ad_variant_id: str = Field(min_length=1)
    scope: ScopeRef
    allocation_usd: float = Field(ge=0.0)


class PrimaryMetric(BaseModel):
    """Primary objective metric entry inside decision_metrics_json."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    value: float | int | None
    unit: str = Field(min_length=1)
    status: MetricStatus


class SecondaryMetric(BaseModel):
    """Secondary guardrail metric entry inside decision_metrics_json."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    value: float | int | None
    unit: str = Field(min_length=1)
    status: MetricStatus
    operator: SecondaryOperator
    limit: float | int
    meets_limit: bool | None
    numerator: int | None = None
    denominator: int | None = None


class DecisionMetricItem(BaseModel):
    """One ad+scope metric entry in decision_metrics_json."""

    model_config = ConfigDict(extra="forbid")
    ad_variant_id: str = Field(min_length=1)
    scope: ScopeRef
    primary: PrimaryMetric
    secondary: SecondaryMetric
    spend_usd: float | None = None
    qualifying_outcomes: int | None = None


class CreativeRecommendationItem(BaseModel):
    """One creative edit/keep/new-idea entry in creative_recommendations_json."""

    model_config = ConfigDict(extra="forbid")
    ad_variant_id: str | None
    element: str = Field(min_length=1)
    proposed_change: str = Field(min_length=1)
    reference: str | None = None
    reason: str | None = None
    source_id: str | None = None


class ComparisonItem(BaseModel):
    """One completed A/B finding or proposed test in comparisons_json."""

    model_config = ConfigDict(extra="forbid")
    status: ComparisonStatus
    comparison_id: str | None
    arms: list[str]
    varied: list[str]
    held_fixed: list[str]
    finding: str | None = None
    decision_rule: str | None = None
    estimated_cost_usd: float | None = None
    available_for_test_usd: float | None = None
    fits_budget: bool | None = None
    fits_deadline: bool | None = None

    @model_validator(mode="after")
    def _check_status_fields(self) -> "ComparisonItem":
        if self.status == "analyzed":
            if not self.comparison_id:
                raise ValueError("analyzed comparison must include non-empty comparison_id")
            if not self.finding:
                raise ValueError("analyzed comparison must include non-empty finding")
        elif self.status == "proposed":
            if self.comparison_id is not None:
                raise ValueError("proposed comparison must have comparison_id = null")
            if not self.decision_rule:
                raise ValueError("proposed comparison must include non-empty decision_rule")
        return self


class EvidenceRefItem(BaseModel):
    """One cited source entry in evidence_refs_json."""

    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1)
    detail: str = Field(min_length=1)


def _parse_json_list(raw: Any, col_name: str, model_cls: type[BaseModel], errors: list[str]) -> list[Any]:
    """Parse a JSON array cell and validate each element against model_cls."""
    if isinstance(raw, list):
        parsed = raw
    elif isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            errors.append(f"{col_name}: invalid JSON ({exc})")
            return []
    else:
        errors.append(f"{col_name}: expected JSON string or list")
        return []

    if not isinstance(parsed, list):
        errors.append(f"{col_name}: top-level JSON value must be an array")
        return []

    validated: list[Any] = []
    for idx, item in enumerate(parsed):
        if not isinstance(item, dict):
            errors.append(f"{col_name}[{idx}]: expected object, got {type(item).__name__}")
            continue
        try:
            validated.append(model_cls.model_validate(item))
        except ValidationError as exc:
            errors.append(f"{col_name}[{idx}]: {exc.errors()[0]['msg']}")
    return validated


def validate_output_row(
    row: dict[str, Any],
    expected_budget_usd: float | None = None,
) -> tuple[bool, list[str]]:
    """Validate one output.csv row against the exact column, JSON, enum, and budget contract."""
    errors: list[str] = []

    missing_cols = [c for c in OUTPUT_COLUMNS if c not in row]
    if missing_cols:
        errors.append(f"Missing required columns: {missing_cols}")
        return False, errors

    extra_cols = [c for c in row.keys() if c not in OUTPUT_COLUMNS]
    if extra_cols:
        errors.append(f"Unexpected extra columns: {extra_cols}")

    if not isinstance(row["case_id"], str) or not row["case_id"].strip():
        errors.append("case_id: must be a non-empty string")

    if not isinstance(row["rationale"], str) or not row["rationale"].strip():
        errors.append("rationale: must be a non-empty string")

    try:
        unallocated = float(row["unallocated_budget_usd"])
        if unallocated < 0:
            errors.append(f"unallocated_budget_usd: must be >= 0, got {unallocated}")
    except (TypeError, ValueError):
        errors.append(f"unallocated_budget_usd: invalid number {row['unallocated_budget_usd']!r}")
        unallocated = 0.0

    allocations = _parse_json_list(row["allocations_json"], "allocations_json", AllocationItem, errors)
    _parse_json_list(row["decision_metrics_json"], "decision_metrics_json", DecisionMetricItem, errors)
    _parse_json_list(
        row["creative_recommendations_json"],
        "creative_recommendations_json",
        CreativeRecommendationItem,
        errors,
    )
    _parse_json_list(row["comparisons_json"], "comparisons_json", ComparisonItem, errors)
    _parse_json_list(row["evidence_refs_json"], "evidence_refs_json", EvidenceRefItem, errors)

    if expected_budget_usd is not None:
        alloc_total = sum(a.allocation_usd for a in allocations)
        if abs((alloc_total + unallocated) - expected_budget_usd) > 1e-6:
            errors.append(
                f"budget mismatch: allocations({alloc_total}) + unallocated({unallocated}) "
                f"!= expected({expected_budget_usd})"
            )

    return len(errors) == 0, errors
