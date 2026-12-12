"""Pydantic domain models for Talent Market Scout Agent."""

from talent_scout.models.analysis import BatchAnalysis, MarketStats, PostingExtraction
from talent_scout.models.brief import (
    ConfidenceLevel,
    EvidenceItem,
    HiringOutlook,
    Insight,
    MarketBrief,
    Recommendation,
)
from talent_scout.models.posting import FetchEvent, Posting
from talent_scout.models.request import (
    ClarificationResponse,
    HiringRequest,
    RequestAssessment,
    SearchPlan,
)

__all__ = [
    "BatchAnalysis",
    "ClarificationResponse",
    "ConfidenceLevel",
    "EvidenceItem",
    "FetchEvent",
    "HiringOutlook",
    "HiringRequest",
    "Insight",
    "MarketBrief",
    "MarketStats",
    "Posting",
    "PostingExtraction",
    "Recommendation",
    "RequestAssessment",
    "SearchPlan",
]
