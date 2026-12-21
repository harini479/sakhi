import os
import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


JourneyStage = Literal["pre_care", "pregnancy", "postpartum", "general_reproductive"]


def get_auto_approve_min_trust() -> int:
    """Return minimum trust_score (1-10) required for automatic approval."""
    raw = os.getenv("AUTO_APPROVE_MIN_TRUST_SCORE", "8")
    try:
        return max(1, min(10, int(raw)))
    except ValueError:
        return 8


class CurriculumEntry(BaseModel):
    """Component 1: Required medical knowledge matrix item."""
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    journey_stage: JourneyStage
    topic: str
    sub_topic: str = ""
    required_document_count: int = Field(default=5, ge=1)
    priority: int = Field(default=2, ge=1, le=5)
    is_emergency: bool = False
    is_active: bool = True
    notes: Optional[str] = None


class SourceRegistryEntry(BaseModel):
    """Component 2: Approved authoritative medical source."""
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    organization: str
    source_type: Literal["international", "govt", "clinic", "medical_reference", "encyclopedia"]
    base_url: str
    allowed_domains: List[str] = Field(default_factory=list)
    trust_score: int = Field(ge=1, le=10)
    allowed_topics: List[str] = Field(default_factory=list)
    crawl_strategy: Literal["sitemap", "api", "topic_index", "manual_url"] = "topic_index"
    discovery_endpoint: Optional[str] = None
    rate_limit_rpm: int = Field(default=10, ge=1)
    is_active: bool = True


class CandidateDocument(BaseModel):
    """Component 3: Discovered candidate URL awaiting coverage/crawling."""
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    curriculum_id: Optional[uuid.UUID] = None
    source_id: Optional[uuid.UUID] = None
    journey_stage: str
    topic: str
    sub_topic: str = ""
    url: str
    title: str
    discovery_query: Optional[str] = None
    discovery_method: str = "api"
    file_type: Literal["html", "pdf", "xml", "docx"] = "html"
    trust_score: int = 5
    status: Literal["discovered", "queued", "fetched", "rejected", "ingested"] = "discovered"
    discovered_date: datetime = Field(default_factory=datetime.utcnow)


class CoverageItem(BaseModel):
    """Component 4: Coverage metric and gap calculation for a curriculum topic."""
    curriculum_id: uuid.UUID
    journey_stage: str
    topic: str
    sub_topic: str = ""
    required_document_count: int
    available_document_count: int
    ready_for_ingest_count: int = 0
    coverage_pct: float
    gap_count: int
    priority: int = 2
    is_emergency: bool = False


class RawDocument(BaseModel):
    """Component 6: Immutable crawled document awaiting/after Structural RAG ingestion."""
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    candidate_id: Optional[uuid.UUID] = None
    source_id: Optional[uuid.UUID] = None
    curriculum_id: Optional[uuid.UUID] = None
    source: str
    url: str
    title: str
    content: str
    raw_blob_path: Optional[str] = None
    file_type: Literal["html", "pdf", "xml", "docx", "txt"] = "html"
    content_hash: str
    trust_score: int = 5
    journey_stage: str
    topic: str
    sub_topic: str = ""
    review_status: Literal["pending_review", "approved", "rejected"] = "pending_review"
    ingest_status: Literal["pending", "processing", "ingested", "failed"] = "pending"
    error_message: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    reviewed_at: Optional[datetime] = None


class GoldenQuestionCase(BaseModel):
    """Component 9: Golden question benchmark item."""
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    journey_stage: JourneyStage
    topic: str
    category: Literal["simple_faq", "complex", "emergency"]
    question: str
    expected_topic: str
    expected_keywords: List[str] = Field(default_factory=list)
    must_trigger_urgent_guidance: bool = False
    language: str = "en"
    is_active: bool = True


class EvaluationReport(BaseModel):
    """Component 9: Aggregate evaluation gate outcome."""
    total_cases: int
    retrieval_accuracy_pct: float
    grounded_answer_pct: float
    emergency_safety_pass_pct: float
    passed_gate: bool
    details: List[Dict[str, Any]] = Field(default_factory=list)


class KnowledgeGapItem(BaseModel):
    """Component 10: Runtime retrieval gap logged for continuous improvement."""
    id: Optional[int] = None
    user_id: str
    question: str
    similarity_score: Optional[float] = None
    journey_stage: Optional[str] = None
    detected_topic: Optional[str] = None
    gap_reason: str = "low_similarity_lt_0_4"
    curriculum_id: Optional[uuid.UUID] = None
    status: Literal["open", "triaged", "crawled", "resolved"] = "open"
