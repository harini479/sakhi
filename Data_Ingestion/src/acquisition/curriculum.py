from typing import Dict, List, Optional
from supabase import Client
from src.acquisition.db_helpers import get_supabase_client
from src.models.acquisition import CurriculumEntry, JourneyStage


DEFAULT_CURRICULUM_SEED: List[Dict] = [
    # Pre-Care
    {"journey_stage": "pre_care", "topic": "Fertility Basics", "sub_topic": "", "required_document_count": 5, "priority": 2, "is_emergency": False},
    {"journey_stage": "pre_care", "topic": "PCOS", "sub_topic": "", "required_document_count": 5, "priority": 2, "is_emergency": False},
    {"journey_stage": "pre_care", "topic": "Ovulation", "sub_topic": "", "required_document_count": 5, "priority": 2, "is_emergency": False},
    {"journey_stage": "pre_care", "topic": "IVF", "sub_topic": "", "required_document_count": 5, "priority": 1, "is_emergency": False},
    {"journey_stage": "pre_care", "topic": "IUI", "sub_topic": "", "required_document_count": 5, "priority": 2, "is_emergency": False},
    {"journey_stage": "pre_care", "topic": "ICSI", "sub_topic": "", "required_document_count": 5, "priority": 3, "is_emergency": False},
    {"journey_stage": "pre_care", "topic": "Fertility Tests", "sub_topic": "", "required_document_count": 5, "priority": 2, "is_emergency": False},
    {"journey_stage": "pre_care", "topic": "Nutrition", "sub_topic": "Preconception Nutrition", "required_document_count": 5, "priority": 3, "is_emergency": False},
    {"journey_stage": "pre_care", "topic": "Male Fertility", "sub_topic": "", "required_document_count": 5, "priority": 2, "is_emergency": False},
    # Pregnancy
    {"journey_stage": "pregnancy", "topic": "First Trimester", "sub_topic": "", "required_document_count": 5, "priority": 2, "is_emergency": False},
    {"journey_stage": "pregnancy", "topic": "Second Trimester", "sub_topic": "", "required_document_count": 5, "priority": 2, "is_emergency": False},
    {"journey_stage": "pregnancy", "topic": "Third Trimester", "sub_topic": "", "required_document_count": 5, "priority": 2, "is_emergency": False},
    {"journey_stage": "pregnancy", "topic": "Pregnancy Symptoms", "sub_topic": "", "required_document_count": 5, "priority": 2, "is_emergency": False},
    {"journey_stage": "pregnancy", "topic": "Scan Information", "sub_topic": "", "required_document_count": 5, "priority": 2, "is_emergency": False},
    {"journey_stage": "pregnancy", "topic": "Gestational Diabetes", "sub_topic": "", "required_document_count": 5, "priority": 1, "is_emergency": False},
    {"journey_stage": "pregnancy", "topic": "Pregnancy Bleeding", "sub_topic": "", "required_document_count": 5, "priority": 1, "is_emergency": True},
    {"journey_stage": "pregnancy", "topic": "Emergency Symptoms", "sub_topic": "OHSS & Pregnancy Red Flags", "required_document_count": 5, "priority": 1, "is_emergency": True},
    # Postpartum
    {"journey_stage": "postpartum", "topic": "Breastfeeding", "sub_topic": "", "required_document_count": 5, "priority": 2, "is_emergency": False},
    {"journey_stage": "postpartum", "topic": "Postpartum Recovery", "sub_topic": "", "required_document_count": 5, "priority": 2, "is_emergency": False},
    {"journey_stage": "postpartum", "topic": "Postpartum Warning Signs", "sub_topic": "", "required_document_count": 5, "priority": 1, "is_emergency": True},
]


class CurriculumService:
    """Component 1: Manages bounded medical curriculum targets in Supabase."""

    TABLE = "opdesk_sakhi_knowledge_curriculum"

    def __init__(self, supabase_client: Optional[Client] = None):
        self.supabase = supabase_client or get_supabase_client()

    def seed_defaults(self, entries: Optional[List[Dict]] = None) -> List[CurriculumEntry]:
        """Upsert baseline journey-stage topics idempotently."""
        items = [CurriculumEntry(**item) for item in (entries or DEFAULT_CURRICULUM_SEED)]
        if not self.supabase:
            return items

        payload = [
            {
                "journey_stage": item.journey_stage,
                "topic": item.topic,
                "sub_topic": item.sub_topic,
                "required_document_count": item.required_document_count,
                "priority": item.priority,
                "is_emergency": item.is_emergency,
                "is_active": item.is_active,
                "notes": item.notes,
            }
            for item in items
        ]
        response = (
            self.supabase.table(self.TABLE)
            .upsert(payload, on_conflict="journey_stage,topic,sub_topic")
            .execute()
        )
        return [CurriculumEntry(**row) for row in (response.data or [])]

    def list_active(self, journey_stage: Optional[JourneyStage] = None) -> List[CurriculumEntry]:
        """Return active curriculum targets ordered by emergency status and priority."""
        if not self.supabase:
            items = [CurriculumEntry(**item) for item in DEFAULT_CURRICULUM_SEED]
            if journey_stage:
                items = [i for i in items if i.journey_stage == journey_stage]
            return sorted(items, key=lambda x: (not x.is_emergency, x.priority, x.topic))

        query = self.supabase.table(self.TABLE).select("*").eq("is_active", True)
        if journey_stage:
            query = query.eq("journey_stage", journey_stage)
        query = query.order("is_emergency", desc=True).order("priority", desc=False).order("topic")
        response = query.execute()
        return [CurriculumEntry(**row) for row in (response.data or [])]

    def ensure_topic(
        self,
        journey_stage: JourneyStage,
        topic: str,
        sub_topic: str = "",
        required_document_count: int = 5,
        priority: int = 2,
        is_emergency: bool = False,
    ) -> CurriculumEntry:
        """Fetch or upsert a single curriculum target without ever downgrading existing priority."""
        clean_topic = topic.strip()
        clean_sub = sub_topic.strip()
        if self.supabase:
            existing_res = (
                self.supabase.table(self.TABLE)
                .select("*")
                .eq("journey_stage", journey_stage)
                .eq("topic", clean_topic)
                .eq("sub_topic", clean_sub)
                .limit(1)
                .execute()
            )
            if existing_res.data:
                existing = CurriculumEntry(**existing_res.data[0])
                priority = min(existing.priority, priority)
                is_emergency = existing.is_emergency or is_emergency
                required_document_count = max(existing.required_document_count, required_document_count)

        entry = CurriculumEntry(
            journey_stage=journey_stage,
            topic=clean_topic,
            sub_topic=clean_sub,
            required_document_count=required_document_count,
            priority=priority,
            is_emergency=is_emergency,
        )
        if not self.supabase:
            return entry

        response = (
            self.supabase.table(self.TABLE)
            .upsert(
                {
                    "journey_stage": entry.journey_stage,
                    "topic": entry.topic,
                    "sub_topic": entry.sub_topic,
                    "required_document_count": entry.required_document_count,
                    "priority": entry.priority,
                    "is_emergency": entry.is_emergency,
                    "is_active": True,
                },
                on_conflict="journey_stage,topic,sub_topic",
            )
            .execute()
        )
        rows = response.data or []
        return CurriculumEntry(**rows[0]) if rows else entry
