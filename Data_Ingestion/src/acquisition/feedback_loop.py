import re
from typing import Dict, List, Optional, Tuple
from supabase import Client

from src.acquisition.curriculum import CurriculumService
from src.acquisition.db_helpers import get_supabase_client
from src.models.acquisition import JourneyStage, KnowledgeGapItem


TOPIC_ROUTING_RULES: List[Tuple[str, JourneyStage, str, bool]] = [
    (r"\b(bleeding|spotting|hemorrhage|severe pain|fainting|breathlessness)\b", "pregnancy", "Pregnancy Bleeding", True),
    (r"\b(ohss|hyperstimulation|abdominal swelling)\b", "pregnancy", "Emergency Symptoms", True),
    (r"\b(gestational diabetes|blood sugar|glucose tolerance|gdm)\b", "pregnancy", "Gestational Diabetes", False),
    (r"\b(breastfeed|lactation|breast milk|colostrum)\b", "postpartum", "Breastfeeding", False),
    (r"\b(postpartum|after delivery|c-section recovery|lochia)\b", "postpartum", "Postpartum Recovery", False),
    (r"\b(ivf|in vitro|test tube|embryo transfer|egg retrieval)\b", "pre_care", "IVF", False),
    (r"\b(iui|intrauterine insemination)\b", "pre_care", "IUI", False),
    (r"\b(icsi)\b", "pre_care", "ICSI", False),
    (r"\b(pcos|pcod|polycystic)\b", "pre_care", "PCOS", False),
    (r"\b(ovulation|fertile window|lh surge)\b", "pre_care", "Ovulation", False),
    (r"\b(sperm|male fertility|azoospermia|semen analysis)\b", "pre_care", "Male Fertility", False),
    (r"\b(trimester|ultrasound|nt scan|anomaly scan)\b", "pregnancy", "Scan Information", False),
]


def infer_stage_and_topic(question: str) -> Tuple[JourneyStage, str, bool]:
    """Deterministically infer (journey_stage, canonical_topic, is_emergency) from a gap question."""
    text = (question or "").strip()
    for pattern, stage, topic, is_emergency in TOPIC_ROUTING_RULES:
        if re.search(pattern, text, re.IGNORECASE):
            return stage, topic, is_emergency
    return "general_reproductive", "Fertility Basics", False


class ContinuousFeedbackLoop:
    """
    Component 10: Triages logged patient retrieval failures (opdesk_sakhi_new_questions),
    updates curriculum priorities/targets, and links gaps to acquisition cycles.
    """

    GAP_TABLE = "opdesk_sakhi_new_questions"

    def __init__(
        self,
        supabase_client: Optional[Client] = None,
        curriculum_service: Optional[CurriculumService] = None,
    ):
        self.supabase = supabase_client or get_supabase_client()
        self.curriculum_service = curriculum_service or CurriculumService(self.supabase)

    def fetch_open_gaps(self, limit: int = 100) -> List[KnowledgeGapItem]:
        if not self.supabase:
            return []
        res = (
            self.supabase.table(self.GAP_TABLE)
            .select("*")
            .eq("status", "open")
            .order("created_at", desc=False)
            .limit(limit)
            .execute()
        )
        return [KnowledgeGapItem(**row) for row in (res.data or [])]

    def triage_gaps(self, gaps: Optional[List[KnowledgeGapItem]] = None) -> Dict[str, int]:
        """
        Map open patient gaps to curriculum topics, boosting priority / creating targets,
        and return summary counts.
        """
        open_gaps = gaps if gaps is not None else self.fetch_open_gaps()
        if not open_gaps:
            return {"processed": 0, "triaged": 0, "emergency_boosted": 0}

        triaged_count = 0
        emergency_count = 0

        for gap in open_gaps:
            stage, topic, is_emergency = infer_stage_and_topic(gap.question)
            if gap.journey_stage in ("pre_care", "pregnancy", "postpartum", "general_reproductive"):
                stage = gap.journey_stage  # preserve explicit stage when provided

            priority = 1 if is_emergency else 2
            curriculum_entry = self.curriculum_service.ensure_topic(
                journey_stage=stage,
                topic=gap.detected_topic or topic,
                required_document_count=6 if is_emergency else 5,
                priority=priority,
                is_emergency=is_emergency,
            )

            if is_emergency:
                emergency_count += 1
            triaged_count += 1

            if self.supabase and gap.id is not None:
                (
                    self.supabase.table(self.GAP_TABLE)
                    .update(
                        {
                            "journey_stage": stage,
                            "detected_topic": curriculum_entry.topic,
                            "curriculum_id": str(curriculum_entry.id),
                            "status": "triaged",
                        }
                    )
                    .eq("id", gap.id)
                    .execute()
                )

        return {
            "processed": len(open_gaps),
            "triaged": triaged_count,
            "emergency_boosted": emergency_count,
        }
