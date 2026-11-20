import uuid
from datetime import datetime
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field

# A strict map defining the expected hierarchy levels
HIERARCHY_LEVELS = {
    'h1': 1,
    'h2': 2,
    'h3': 3,
    'h1': 1,
    'h2': 2,
    'h3': 3,
    'section': 4,
    'leaf': 5
}
REVERSE_HIERARCHY = {v: k for k, v in HIERARCHY_LEVELS.items()}

class KnowledgeNode(BaseModel):
    """
    Reflects the highly strict PostgreSQL sakhi_knowledge_nodes table schema.
    """
    node_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    parent_id: Optional[uuid.UUID] = None
    node_level: str
    title: str
    content: Optional[str] = None
    question: Optional[str] = None # Primary search question (for RESS)
    search_text: Optional[str] = None # For combined vectorized string
    display_text: Optional[str] = None # For full-section answer display
    questions: List[str] = Field(default_factory=list)
    embedding: Optional[List[float]] = None
    order_index: int = 0
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

class DoclingBlock(BaseModel):
    """
    Physical layout block returned by Docling after PDF parsing.
    """
    text: str
    font_size: float
    bbox: tuple # (x0, y0, x1, y1)
    page_number: int
    label: str = "text"
