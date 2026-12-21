import hashlib
from datetime import datetime
from typing import List, Optional
from supabase import Client

from src.acquisition.db_helpers import get_supabase_client
from src.acquisition.source_registry import SourceRegistryService
from src.models.acquisition import CandidateDocument, RawDocument


def compute_content_hash(content: str, raw_bytes: Optional[bytes] = None) -> str:
    """Compute deterministic SHA-256 digest for document deduplication."""
    hasher = hashlib.sha256()
    if raw_bytes is not None:
        hasher.update(raw_bytes)
    else:
        normalized = " ".join((content or "").split())
        hasher.update(normalized.encode("utf-8"))
    return hasher.hexdigest()


class RawKnowledgeRepository:
    """
    Component 6: Persists immutable raw medical source captures with SHA-256 deduplication
    and trust-gated auto-approval (no clinician reviewer bottleneck).
    """

    TABLE = "opdesk_sakhi_raw_documents"

    def __init__(self, supabase_client: Optional[Client] = None):
        self.supabase = supabase_client or get_supabase_client()

    def build_raw_document(
        self,
        *,
        candidate: Optional[CandidateDocument],
        source: str,
        url: str,
        title: str,
        content: str,
        file_type: str,
        trust_score: int,
        journey_stage: str,
        topic: str,
        sub_topic: str = "",
        raw_blob_path: Optional[str] = None,
        raw_bytes: Optional[bytes] = None,
    ) -> RawDocument:
        """Create a RawDocument model and apply trust-gated auto-approval."""
        content_hash = compute_content_hash(content, raw_bytes=raw_bytes)
        auto_approved = SourceRegistryService.is_auto_approvable(trust_score)
        review_status = "approved" if auto_approved else "pending_review"
        reviewed_at = datetime.utcnow() if auto_approved else None

        return RawDocument(
            candidate_id=candidate.id if candidate else None,
            source_id=candidate.source_id if candidate else None,
            curriculum_id=candidate.curriculum_id if candidate else None,
            source=source,
            url=url,
            title=title[:300],
            content=content,
            raw_blob_path=raw_blob_path,
            file_type=file_type,
            content_hash=content_hash,
            trust_score=trust_score,
            journey_stage=journey_stage,
            topic=topic,
            sub_topic=sub_topic,
            review_status=review_status,
            ingest_status="pending",
            reviewed_at=reviewed_at,
        )

    def save_raw_document(self, doc: RawDocument) -> RawDocument:
        """Upsert raw document by content_hash so duplicate content is never re-ingested."""
        if not self.supabase:
            return doc

        existing = (
            self.supabase.table(self.TABLE)
            .select("*")
            .eq("content_hash", doc.content_hash)
            .limit(1)
            .execute()
        )
        if existing.data:
            return RawDocument(**existing.data[0])

        payload = {
            "id": str(doc.id),
            "candidate_id": str(doc.candidate_id) if doc.candidate_id else None,
            "source_id": str(doc.source_id) if doc.source_id else None,
            "curriculum_id": str(doc.curriculum_id) if doc.curriculum_id else None,
            "source": doc.source,
            "url": doc.url,
            "title": doc.title,
            "content": doc.content,
            "raw_blob_path": doc.raw_blob_path,
            "file_type": doc.file_type,
            "content_hash": doc.content_hash,
            "trust_score": doc.trust_score,
            "journey_stage": doc.journey_stage,
            "topic": doc.topic,
            "sub_topic": doc.sub_topic,
            "review_status": doc.review_status,
            "ingest_status": doc.ingest_status,
            "reviewed_at": doc.reviewed_at.isoformat() if doc.reviewed_at else None,
        }
        response = self.supabase.table(self.TABLE).insert(payload).execute()
        rows = response.data or []
        return RawDocument(**rows[0]) if rows else doc

    def list_ready_for_ingestion(self, limit: int = 10, include_failed: bool = False) -> List[RawDocument]:
        """Fetch auto-approved documents waiting for Structural RAG ingestion."""
        if not self.supabase:
            return []
        statuses = ["pending", "failed"] if include_failed else ["pending"]
        response = (
            self.supabase.table(self.TABLE)
            .select("*")
            .eq("review_status", "approved")
            .in_("ingest_status", statuses)
            .order("trust_score", desc=True)
            .order("created_at", desc=False)
            .limit(limit)
            .execute()
        )
        return [RawDocument(**row) for row in (response.data or [])]

    def mark_ingest_status(
        self,
        raw_doc_id: str,
        status: str,
        error_message: Optional[str] = None,
    ) -> None:
        """Update ingest_status ('processing' | 'ingested' | 'failed') after pipeline run."""
        if not self.supabase:
            return
        update_payload = {
            "ingest_status": status,
            "updated_at": datetime.utcnow().isoformat(),
            "error_message": error_message,
        }
        (
            self.supabase.table(self.TABLE)
            .update(update_payload)
            .eq("id", str(raw_doc_id))
            .execute()
        )
