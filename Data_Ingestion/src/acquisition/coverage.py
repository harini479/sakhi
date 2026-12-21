from typing import Dict, List, Optional
from supabase import Client
from src.acquisition.curriculum import CurriculumService
from src.acquisition.db_helpers import get_supabase_client
from src.models.acquisition import CoverageItem, CurriculumEntry, JourneyStage, RawDocument


class CoverageAnalysisEngine:
    """
    Component 4: Measures available vs required medical knowledge per curriculum topic
    so crawling stays strictly targeted at missing or under-covered topics.
    """

    VIEW = "v_opdesk_sakhi_curriculum_coverage"
    SNAPSHOT_TABLE = "opdesk_sakhi_coverage_snapshots"

    def __init__(
        self,
        supabase_client: Optional[Client] = None,
        curriculum_service: Optional[CurriculumService] = None,
    ):
        self.supabase = supabase_client or get_supabase_client()
        self.curriculum_service = curriculum_service or CurriculumService(self.supabase)

    @staticmethod
    def compute_from_records(
        curriculum_items: List[CurriculumEntry],
        raw_documents: List[RawDocument],
    ) -> List[CoverageItem]:
        """Deterministic in-memory coverage calculation matching SQL view semantics."""
        counts: Dict[str, int] = {}
        ready_counts: Dict[str, int] = {}

        for doc in raw_documents:
            if not doc.curriculum_id or doc.review_status != "approved":
                continue
            cid = str(doc.curriculum_id)
            if doc.ingest_status == "ingested":
                counts[cid] = counts.get(cid, 0) + 1
            elif doc.ingest_status == "pending":
                ready_counts[cid] = ready_counts.get(cid, 0) + 1

        report: List[CoverageItem] = []
        for entry in curriculum_items:
            if not entry.is_active:
                continue
            cid = str(entry.id)
            avail = counts.get(cid, 0)
            ready = ready_counts.get(cid, 0)
            req = max(1, entry.required_document_count)
            pct = min(100.0, round((avail / req) * 100.0, 2))
            gap = max(0, req - avail)
            report.append(
                CoverageItem(
                    curriculum_id=entry.id,
                    journey_stage=entry.journey_stage,
                    topic=entry.topic,
                    sub_topic=entry.sub_topic,
                    required_document_count=req,
                    available_document_count=avail,
                    ready_for_ingest_count=ready,
                    coverage_pct=pct,
                    gap_count=gap,
                    priority=entry.priority,
                    is_emergency=entry.is_emergency,
                )
            )

        return sorted(report, key=lambda x: (not x.is_emergency, x.priority, x.coverage_pct, x.topic))

    def analyze(self, journey_stage: Optional[JourneyStage] = None) -> List[CoverageItem]:
        """Fetch coverage metrics from Supabase view (or compute locally when offline)."""
        if not self.supabase:
            entries = self.curriculum_service.list_active(journey_stage=journey_stage)
            return self.compute_from_records(entries, [])

        query = self.supabase.table(self.VIEW).select("*").eq("is_active", True)
        if journey_stage:
            query = query.eq("journey_stage", journey_stage)
        response = (
            query.order("is_emergency", desc=True)
            .order("priority", desc=False)
            .order("coverage_pct", desc=False)
            .execute()
        )
        return [CoverageItem(**row) for row in (response.data or [])]

    def get_missing_topics(
        self,
        journey_stage: Optional[JourneyStage] = None,
        limit: Optional[int] = None,
    ) -> List[CoverageItem]:
        """Return only topics with gap_count > 0 ordered by urgency and priority."""
        gaps = [item for item in self.analyze(journey_stage=journey_stage) if item.gap_count > 0]
        return gaps[:limit] if limit is not None else gaps

    def save_snapshot(self, report: List[CoverageItem]) -> Optional[Dict]:
        """Persist aggregate coverage snapshot for auditability and trend tracking."""
        if not report:
            return None

        total_topics = len(report)
        total_required = sum(r.required_document_count for r in report)
        total_available = sum(min(r.available_document_count, r.required_document_count) for r in report)
        overall_pct = round((total_available / max(1, total_required)) * 100.0, 2)

        payload = {
            "total_topics": total_topics,
            "total_required_docs": total_required,
            "total_available_docs": total_available,
            "overall_coverage_pct": overall_pct,
            "topic_breakdown": [
                {
                    "journey_stage": r.journey_stage,
                    "topic": r.topic,
                    "sub_topic": r.sub_topic,
                    "required": r.required_document_count,
                    "available": r.available_document_count,
                    "coverage_pct": r.coverage_pct,
                    "gap": r.gap_count,
                    "is_emergency": r.is_emergency,
                }
                for r in report
            ],
        }
        if not self.supabase:
            return payload

        response = self.supabase.table(self.SNAPSHOT_TABLE).insert(payload).execute()
        rows = response.data or []
        return rows[0] if rows else payload
