"""
Fallback RAG chunk retriever and formatter used when LLM/OpenAI calls fail.
Retrieves matching knowledge chunks via keyword RPC or direct Supabase table
queries and returns those chunks cleanly without requiring OpenAI.
"""

import logging
import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from supabase_client import async_supabase_rpc, async_supabase_select

logger = logging.getLogger(__name__)

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
    "for", "from", "how", "i", "in", "is", "it", "me", "my", "of", "on",
    "or", "please", "tell", "that", "the", "this", "to", "what", "when",
    "where", "which", "who", "why", "with", "you", "your", "about",
}


def extract_keywords(query: str, max_terms: int = 4) -> List[str]:
    """Extract meaningful alphanumeric keywords from a user query."""
    tokens = re.findall(r"[a-zA-Z0-9\u0C00-\u0C7F]{2,}", (query or "").lower())
    keywords: List[str] = []
    for tok in tokens:
        if tok not in _STOPWORDS and tok not in keywords:
            keywords.append(tok)
        if len(keywords) >= max_terms:
            break
    return keywords


async def _search_table_ilike(
    table: str,
    columns: List[str],
    keywords: List[str],
    limit: int,
) -> List[Dict[str, Any]]:
    """Query a Supabase table using PostgREST OR ilike filters across keywords."""
    if not keywords:
        return []

    clauses = []
    for kw in keywords:
        encoded = urllib.parse.quote(kw)
        for col in columns:
            clauses.append(f"{col}.ilike.*{encoded}*")

    filters = f"or=({','.join(clauses)})"
    try:
        rows = await async_supabase_select(
            table=table,
            select="*",
            filters=filters,
            limit=limit,
        )
        return rows if isinstance(rows, list) else []
    except Exception as exc:
        logger.debug("Fallback table query skipped for %s: %s", table, exc)
        return []


async def retrieve_chunks_without_llm(
    query: str,
    match_count: int = 4,
) -> List[Dict[str, Any]]:
    """
    Retrieve knowledge chunks using keyword search only (zero OpenAI dependency).
    Tries the keyword RPC first, then falls back to direct table queries.
    """
    chunks: List[Dict[str, Any]] = []
    seen_texts = set()

    def _add_chunk(item: Dict[str, Any], source_type: str, title_key: str, text_keys: List[str]) -> None:
        text = ""
        for key in text_keys:
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                text = val.strip()
                break
        if not text:
            return
        fingerprint = text[:160].lower()
        if fingerprint in seen_texts:
            return
        seen_texts.add(fingerprint)

        normalized = dict(item)
        normalized["source_type"] = source_type
        normalized.setdefault("title", item.get(title_key) or "Knowledge Base")
        normalized.setdefault("content", text)
        normalized.setdefault("display_text", text)
        chunks.append(normalized)

    # 1. Existing Supabase keyword RPC (if available and migrated)
    try:
        rpc_rows = await async_supabase_rpc(
            "match_sakhi_knowledge_nodes_keyword",
            {"query_text": query, "match_count": match_count},
        )
        if isinstance(rpc_rows, list):
            for row in rpc_rows:
                _add_chunk(row, "DOCUMENT", "title", ["display_text", "content", "summary"])
    except Exception as exc:
        logger.warning("Keyword RPC fallback skipped: %s", exc)

    if len(chunks) >= match_count:
        return chunks[:match_count]

    keywords = extract_keywords(query)
    if not keywords:
        return chunks

    # 2. Direct queries against opdesk_sakhi_* tables (using exact schema columns)
    table_specs = [
        ("opdesk_sakhi_knowledge_nodes", "DOCUMENT", "title", ["display_text", "content"], ["title", "question", "content", "display_text"]),
        ("opdesk_sakhi_sections", "DOCUMENT", "header_path", ["content"], ["header_path", "content"]),
        ("opdesk_sakhi_knowledge_hub", "DOCUMENT", "title", ["summary", "content"], ["title", "summary", "content"]),
        ("opdesk_sakhi_faq", "FAQ", "question", ["answer"], ["question", "answer"]),
        ("opdesk_sakhi_bot_knowledge", "DOCUMENT", "question", ["answer", "content"], ["content"]),
        ("opdesk_sakhi_section_chunks", "DOCUMENT", "id", ["chunk_content"], ["chunk_content"]),
    ]

    for table, source_type, title_key, text_keys, search_cols in table_specs:
        if len(chunks) >= match_count:
            break
        rows = await _search_table_ilike(table, search_cols, keywords, limit=match_count)
        for row in rows:
            _add_chunk(row, source_type, title_key, text_keys)
            if len(chunks) >= match_count:
                break

    return chunks[:match_count]


def format_chunks_reply(
    chunks: List[Dict[str, Any]],
    target_lang: str = "English",
    user_name: Optional[str] = None,
) -> str:
    """Format retrieved chunks into a clean, readable chat reply without an LLM."""
    if not chunks:
        if target_lang == "Telugu":
            return "క్షమించండి, ప్రస్తుతం AI సేవ అందుబాటులో లేదు మరియు సంబంధిత సమాచారం కనుగొనబడలేదు. దయచేసి కొద్దిసేపటి తర్వాత మళ్లీ ప్రయత్నించండి."
        if target_lang == "Hindi":
            return "क्षमा करें, अभी AI सेवा उपलब्ध नहीं है और इस प्रश्न से जुड़ी जानकारी नहीं मिल पाई। कृपया थोड़ी देर बाद फिर प्रयास करें।"
        return (
            "I couldn't reach the AI generator right now and didn't find a matching "
            "knowledge-base entry for that question. Please try again shortly or consult your doctor."
        )

    greeting = f"Hi {user_name}, here" if user_name else "Here"
    lines = [f"{greeting} is the information I found from our medical knowledge base:\n"]

    for idx, chunk in enumerate(chunks[:3], start=1):
        title = (chunk.get("title") or "").strip()
        text = (chunk.get("display_text") or chunk.get("content") or chunk.get("answer") or "").strip()
        if not text:
            continue
        if len(text) > 700:
            text = text[:697].rstrip() + "..."
        if title and title.lower() not in text[:80].lower():
            lines.append(f"{idx}. *{title}*\n{text}")
        else:
            lines.append(f"{idx}. {text}")

    lines.append(
        "\nThis information is for educational purposes only. Please consult your doctor for personalized medical advice."
    )
    return "\n\n".join(lines)


async def build_chunk_fallback(
    query: str,
    existing_chunks: Optional[List[Dict[str, Any]]] = None,
    target_lang: str = "English",
    user_name: Optional[str] = None,
) -> Tuple[str, List[Dict[str, Any]]]:
    """Use already-retrieved chunks or fetch via keyword search and format the reply."""
    chunks = existing_chunks if existing_chunks else await retrieve_chunks_without_llm(query)
    reply = format_chunks_reply(chunks, target_lang=target_lang, user_name=user_name)
    return reply, chunks
