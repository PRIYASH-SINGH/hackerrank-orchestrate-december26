"""Hybrid campaign budget agent: deterministic evidence packer, LLM planner, and hard validator.
Exists to keep retrieval/math/validation deterministic and reasoning structured and traceable."""

from agent.packer import CaseEvidencePacket, D10ExtractedTerms, pack_case_evidence
from agent.planner import AgentPlanOutput, AgentResult, run_case
from agent.validator import ValidationResult, build_safe_fallback, validate_plan

__all__ = [
    "AgentPlanOutput",
    "AgentResult",
    "CaseEvidencePacket",
    "D10ExtractedTerms",
    "ValidationResult",
    "build_safe_fallback",
    "pack_case_evidence",
    "run_case",
    "validate_plan",
]
