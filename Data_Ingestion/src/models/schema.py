import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

# Strict map defining expected hierarchy levels
HIERARCHY_LEVELS = {
    "h1": 1,
    "h2": 2,
    "h3": 3,
    "section": 4,
    "content": 5,
}
REVERSE_HIERARCHY = {v: k for k, v in HIERARCHY_LEVELS.items()}


class KnowledgeNode(BaseModel):
    """
    Reflects the PostgreSQL opdesk_sakhi_knowledge_nodes RESS schema
    extended with medical acquisition provenance and journey metadata.
    """
    node_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    parent_id: Optional[uuid.UUID] = None
    node_level: str
    title: str
    content: Optional[str] = None
    question: Optional[str] = None        # Primary search question (for RESS)
    search_text: Optional[str] = None     # Combined vectorized string
    display_text: Optional[str] = None    # Full-section grounded display text
    questions: List[str] = Field(default_factory=list)
    embedding: Optional[List[float]] = None
    order_index: int = 0
    metadata: Dict[str, Any] = Field(default_factory=dict)

    # Acquisition & Provenance fields (Components 6-8)
    raw_doc_id: Optional[uuid.UUID] = None
    journey_stage: Optional[str] = None
    topic: Optional[str] = None
    source: Optional[str] = None
    source_url: Optional[str] = None
    trust_score: Optional[int] = None
    path: Optional[str] = None
    keywords: List[str] = Field(default_factory=list)
    medical_entities: List[str] = Field(default_factory=list)
    approval_status: str = "approved"

    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class DoclingBlock(BaseModel):
    """
    Physical or structured layout block returned by PDF/DOCX/HTML parsers.
    """
    text: str
    font_size: float
    bbox: tuple  # (x0, y0, x1, y1)
    page_number: int
    label: str = "text"
