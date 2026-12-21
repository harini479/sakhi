"""
knowledge_hub.py
-----------------
Proxy router for the Knowledge Hub recommendations panel.

The Sakhi frontend calls:
    GET /api/proxy/knowledge_hub/recommendations?lens=<topic>&lang=<lang>&limit=<n>

The frontend passes a 'lens' (topic category), a language code, and a limit.
This endpoint queries the Supabase knowledge_nodes table filtered by the lens
and returns a clean JSON list the frontend can render as recommendation cards.

If the table or RPC doesn't exist yet, it falls back to returning an empty
list so the frontend never receives HTML and never throws the JSON parse error.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from supabase_client import async_supabase_select

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/proxy", tags=["knowledge_hub"])


# ---------------------------------------------------------------------------
# Lens → Supabase filter mapping
# The lens values come from the Sakhi frontend and map to a topic/category
# column in the knowledge_nodes (or similar) table.
# ---------------------------------------------------------------------------
LENS_CATEGORY_MAP = {
    "medical": "medical",
    "social": "social",
    "financial": "financial",
    "nutrition": "nutrition",
    "emotional": "emotional",
    "fertility": "fertility",
    "pregnancy": "pregnancy",
    "postpartum": "postpartum",
}


@router.get("/knowledge_hub/recommendations")
async def get_knowledge_hub_recommendations(
    lens: Optional[str] = Query(default="medical", description="Topic category lens"),
    lang: Optional[str] = Query(default="en", description="Language code"),
    limit: Optional[int] = Query(default=7, ge=1, le=20, description="Max results"),
):
    """
    Returns topic-based knowledge card recommendations for the Sakhi frontend.

    Query params:
    - lens  : topic category (e.g. medical, social, financial, nutrition)
    - lang  : language code  (e.g. en, te)
    - limit : max number of results (default 7)

    Response shape (list of card objects):
    [
      {
        "id": "...",
        "title": "...",
        "summary": "...",
        "category": "...",
        "language": "en",
        "infographic_url": null,
        "youtube_link": null
      },
      ...
    ]
    """
    category = LENS_CATEGORY_MAP.get((lens or "").lower(), lens)

    try:
        # ----------------------------------------------------------------
        # Try fetching from sakhi_knowledge_nodes with a category filter.
        # Adjust the table name / column name if yours differ.
        # ----------------------------------------------------------------
        filters = f"category=eq.{category}&language=eq.{lang}"
        rows = await async_supabase_select(
            table="opdesk_sakhi_knowledge_nodes",
            select="id,title,summary,category,language,infographic_url,youtube_link",
            filters=filters,
            limit=limit,
        )

        if not isinstance(rows, list):
            rows = []

        logger.info(
            f"[KnowledgeHub] lens={lens} lang={lang} limit={limit} -> {len(rows)} results"
        )
        return JSONResponse(content=rows)

    except Exception as e:
        # ------------------------------------------------------------------
        # IMPORTANT: Always return valid JSON even on error.
        # The frontend expects a JSON array; returning HTML would break it.
        # ------------------------------------------------------------------
        logger.warning(
            f"[KnowledgeHub] Could not fetch recommendations "
            f"(lens={lens}, lang={lang}): {e}. Returning empty list."
        )
        return JSONResponse(
            content=[],
            status_code=200,   # 200 with empty list — frontend handles gracefully
        )
