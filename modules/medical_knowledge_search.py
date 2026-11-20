# modules/medical_knowledge_search.py
"""
Medical Knowledge Search — Retrieves doctor-approved medical content.
Only called AFTER a clinical rule has been identified.
"""
import logging
from typing import Optional

from supabase_client import async_supabase_rpc
from rag import async_generate_embedding

logger = logging.getLogger(__name__)


async def search_medical_knowledge(
    query: str,
    clinic_id: str,
    doctor_id: str,
    threshold: float = 0.5,
    match_count: int = 5,
) -> list[dict]:
    """
    Vector search on sakhi_medical_knowledge, scoped by clinic and doctor.

    Returns list of matched knowledge chunks sorted by similarity:
    - id, category, sub_category, content, similarity
    """
    try:
        query_embedding = await async_generate_embedding(query)

        results = await async_supabase_rpc("match_medical_knowledge_vector", {
            "query_embedding": query_embedding,
            "p_clinic_id": clinic_id,
            "p_doctor_id": doctor_id,
            "match_threshold": threshold,
            "match_count": match_count,
        })

        if results and isinstance(results, list):
            return results
        return []
    except Exception as e:
        logger.error(f"Medical knowledge search error: {e}")
        return []


def format_medical_context(results: list[dict]) -> str:
    """
    Formats retrieved medical knowledge chunks into a context string for the LLM.
    """
    if not results:
        return "No relevant medical knowledge found in the doctor's repository."

    parts = []
    for item in results:
        category = item.get("category", "General")
        sub_cat = item.get("sub_category", "")
        content = item.get("content", "")
        similarity = item.get("similarity", 0.0)

        header = f"[{category}"
        if sub_cat:
            header += f" > {sub_cat}"
        header += f"] (relevance: {similarity:.2f})"

        parts.append(f"--- {header} ---\n{content}\n")

    return "\n".join(parts)
