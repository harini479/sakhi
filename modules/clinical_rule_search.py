# modules/clinical_rule_search.py
"""
Clinical Rule Search — Rule Before Knowledge retrieval layer.
Searches the doctor-scoped clinical rules repository using vector similarity.
"""
import logging
from typing import Optional

from supabase_client import async_supabase_rpc
from rag import async_generate_embedding

logger = logging.getLogger(__name__)

# Confidence thresholds
HIGH_CONFIDENCE_THRESHOLD = 0.70
LOW_CONFIDENCE_THRESHOLD = 0.50


async def search_clinical_rules(
    query: str,
    clinic_id: str,
    doctor_id: str,
    department: str,
    treatment_stage: str,
    threshold: float = LOW_CONFIDENCE_THRESHOLD,
    match_count: int = 3,
) -> list[dict]:
    """
    Vector search on sakhi_clinical_rules, scoped by clinic + doctor + department + treatment_stage.

    Returns list of matched rules sorted by similarity, each containing:
    - id, scenario, emergency_flag, provisional_answer, clarifying_question,
      escalation_trigger, similarity
    """
    try:
        query_embedding = await async_generate_embedding(query)

        results = await async_supabase_rpc("match_clinical_rules_vector", {
            "query_embedding": query_embedding,
            "p_clinic_id": clinic_id,
            "p_doctor_id": doctor_id,
            "p_department": department,
            "p_treatment_stage": treatment_stage,
            "match_threshold": threshold,
            "match_count": match_count,
        })

        if results and isinstance(results, list):
            return results
        return []
    except Exception as e:
        logger.error(f"Clinical rule search error: {e}")
        return []


def evaluate_rule_confidence(rules: list[dict]) -> tuple[Optional[dict], str]:
    """
    Evaluates the search results and returns (best_rule, confidence_level).

    confidence_level:
    - "high"      → rule found with high similarity, proceed to knowledge retrieval
    - "low"       → rule found but low similarity, ask clarification
    - "none"      → no rules matched at all, escalate
    """
    if not rules:
        return None, "none"

    best_rule = rules[0]
    similarity = best_rule.get("similarity", 0.0)

    if similarity >= HIGH_CONFIDENCE_THRESHOLD:
        return best_rule, "high"
    elif similarity >= LOW_CONFIDENCE_THRESHOLD:
        return best_rule, "low"
    else:
        return None, "none"


def is_emergency_rule(rule: dict) -> bool:
    """Check if the matched rule is an emergency rule."""
    return bool(rule.get("emergency_flag", False))
