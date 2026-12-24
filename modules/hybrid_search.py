import asyncio
import math
import logging
import re
import time
from typing import List, Dict, Any, Tuple, Optional
from supabase_client import async_supabase_rpc, async_supabase_select
from rag import async_generate_embedding

logger = logging.getLogger(__name__)

# Constants for Hybrid Search
VECTOR_WEIGHT = 0.7
KEYWORD_WEIGHT = 0.3
INTEGRITY_THRESHOLD = 0.85

# Backoff state when Supabase RPCs are missing/unmigrated (auto-retries after 5 min)
_RPC_BACKOFF_UNTIL: Dict[str, float] = {}
_RPC_BACKOFF_SECONDS = 300.0

# In-memory FAQ cache (opdesk_sakhi_faq has ~214 rows and no question_vector column)
_FAQ_CACHE: List[Dict[str, Any]] = []
_FAQ_CACHE_EXPIRES_AT: float = 0.0
_FAQ_CACHE_TTL_SECONDS = 600.0

_FAQ_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "could", "did", "do",
    "does", "explain", "for", "from", "how", "i", "in", "is", "it", "me", "meaning",
    "my", "of", "on", "or", "please", "tell", "that", "the", "this", "to", "was",
    "what", "whats", "when", "where", "which", "who", "why", "will", "with", "would",
    "you", "your", "about",
    # Common Tinglish/Hinglish question fillers
    "ante", "enti", "gurinchi", "cheppandi", "ela", "untundi", "untaya", "entha",
    "kya", "hai", "hain", "kaise", "kyu", "kyun", "kab", "ke", "ka", "ki", "ko",
    "se", "mein", "batao", "bataiye", "hota", "hoti", "chahiye", "mujhe", "aur",
}

def _rpc_is_backed_off(rpc_name: str) -> bool:
    return time.time() < _RPC_BACKOFF_UNTIL.get(rpc_name, 0.0)

def _note_rpc_schema_error(rpc_name: str, exc: Exception) -> None:
    msg = str(exc)
    if any(code in msg for code in ("PGRST202", "42703", "42883", "42P01")):
        _RPC_BACKOFF_UNTIL[rpc_name] = time.time() + _RPC_BACKOFF_SECONDS

def _tokenize_faq_text(text: str) -> List[str]:
    tokens = re.findall(r"[a-z0-9]{2,}", (text or "").lower())
    return [t for t in tokens if t not in _FAQ_STOPWORDS]

async def _get_faq_rows() -> List[Dict[str, Any]]:
    global _FAQ_CACHE, _FAQ_CACHE_EXPIRES_AT
    now = time.time()
    if _FAQ_CACHE and now < _FAQ_CACHE_EXPIRES_AT:
        return _FAQ_CACHE
    try:
        rows = await async_supabase_select(
            table="opdesk_sakhi_faq",
            select="id,question,answer,topic,category,youtube_link,infographic_url,authorized_yes_no",
            limit=1000,
        )
        if isinstance(rows, list) and rows:
            _FAQ_CACHE = rows
            _FAQ_CACHE_EXPIRES_AT = now + _FAQ_CACHE_TTL_SECONDS
    except Exception as exc:
        logger.warning(f"Direct opdesk_sakhi_faq load failed: {exc}")
    return _FAQ_CACHE

def _score_faq_row(query_tokens: List[str], clean_query: str, row: Dict[str, Any]) -> float:
    if not query_tokens:
        return 0.0
    question = (row.get("question") or "").strip().lower()
    topic = (row.get("topic") or "").strip().lower()
    answer = (row.get("answer") or "").strip().lower()
    category = (row.get("category") or "").strip().lower()

    q_tokens = set(_tokenize_faq_text(question))
    topic_tokens = set(_tokenize_faq_text(topic))
    ans_tokens = set(_tokenize_faq_text(answer))
    cat_tokens = set(_tokenize_faq_text(category))

    query_set = set(query_tokens)
    q_hits = len(query_set & q_tokens)
    t_hits = len(query_set & topic_tokens)
    a_hits = len(query_set & ans_tokens)
    c_hits = len(query_set & cat_tokens)

    if q_hits == 0 and t_hits == 0 and c_hits == 0:
        return 0.0

    q_coverage = q_hits / len(query_set)
    t_coverage = t_hits / len(query_set)
    a_coverage = a_hits / len(query_set)
    c_coverage = c_hits / len(query_set)

    # Prefer FAQs whose main topic/question closely matches the query without unrelated sub-topics
    topic_precision = (t_hits / len(topic_tokens)) if topic_tokens else 0.0
    q_precision = (q_hits / len(q_tokens)) if q_tokens else 0.0

    score = (
        0.42 * q_coverage
        + 0.28 * t_coverage
        + 0.14 * topic_precision
        + 0.08 * q_precision
        + 0.05 * a_coverage
        + 0.03 * c_coverage
    )

    if clean_query and clean_query in question:
        score += 0.20
    if topic and topic in query_set:
        score += 0.15

    # Small boost for authorized entries with attached media
    if (row.get("authorized_yes_no") or "").strip().lower() == "yes":
        score += 0.03
    if row.get("youtube_link") or row.get("infographic_url"):
        score += 0.02

    return min(score, 0.99)

async def _search_faq_direct(query: str, match_count: int = 5) -> List[Dict[str, Any]]:
    rows = await _get_faq_rows()
    if not rows:
        return []
    query_tokens = _tokenize_faq_text(query)
    if not query_tokens:
        return []
    clean_query = " ".join(query_tokens)

    scored: List[Dict[str, Any]] = []
    for row in rows:
        sim = _score_faq_row(query_tokens, clean_query, row)
        if sim >= 0.30:
            item = dict(row)
            item["similarity"] = round(sim, 4)
            scored.append(item)

    scored.sort(key=lambda r: r.get("similarity", 0.0), reverse=True)
    return scored[:match_count]

def log_sigmoid_normalization(rank: float, k: float = 1.0, x0: float = 2.0) -> float:
    """
    Normalizes keyword rank using Log-Sigmoid scaling.
    Step A: Logarithmic dampening to handle non-linear growth.
    Step B: Sigmoid compression to squash into 0.0 - 1.0 range.
    """
    if rank <= 0:
        return 0.0
    
    # Step A: Logarithmic dampening
    log_rank = math.log(1 + rank)
    
    # Step B: Sigmoid compression
    # Formula: 1 / (1 + exp(-k * (log_rank - x0)))
    normalized = 1 / (1 + math.exp(-k * (log_rank - x0)))
    
    return normalized

async def _log_retrieval_gap(
    question: str,
    best_score: float,
    journey_stage: Optional[str] = None,
    user_id: str = "rag_system",
) -> None:
    """Component 10 hook: non-blocking logging of <0.4 and <0.85 retrieval misses."""
    try:
        from modules.user_rewards import NEW_QUESTION_THRESHOLD, store_new_question

        gap_reason = "low_similarity_lt_0_4" if best_score < NEW_QUESTION_THRESHOLD else "integrity_gate_lt_0_85"
        await store_new_question(
            user_id=user_id,
            question=question,
            similarity=best_score,
            journey_stage=journey_stage,
            gap_reason=gap_reason,
        )
    except Exception as exc:
        logger.debug(f"Gap logger skipped: {exc}")


async def hybrid_search_query(
    user_question: str, 
    match_count: int = 5,
    match_threshold: float = 0.3,
    journey_stage: Optional[str] = None,
    log_gaps: bool = True,
    search_query: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], float]:
    """
    Executes a multi-lane retrieval (Hybrid RAG):
    - Lane A: Semantic (Vector) search.
    - Lane B: Keyword (TSVECTOR) search.
    - Lane C: FAQ search + direct opdesk_sakhi_faq fallback for YouTube/infographic media.
    - Fusion: Weighted combination of results.
    
    Returns:
        Tuple of (hydrated_results, best_score)
    """
    effective_query = (search_query or "").strip() or user_question
    logger.info(f"Executing Hybrid RAG for: {user_question} (effective: {effective_query})")
    
    # 1. Generate Embedding for Lane A (skip vector lanes if OpenAI embedding fails)
    query_vector = None
    try:
        query_vector = await async_generate_embedding(effective_query)
    except Exception as e:
        logger.warning(f"Embedding generation failed, continuing with keyword/table fallback: {e}")

    # 2. Lane A: Semantic Search
    vector_results = []
    if query_vector is not None and not _rpc_is_backed_off("match_sakhi_knowledge_nodes_vector"):
        try:
            # Using Sakhi-prefixed RPC match_sakhi_knowledge_nodes_vector
            rpc_params: Dict[str, Any] = {
                "query_embedding": query_vector,
                "match_threshold": match_threshold,
                "match_count": match_count
            }
            if journey_stage:
                rpc_params["filter_journey_stage"] = journey_stage
            vector_results = await async_supabase_rpc("match_sakhi_knowledge_nodes_vector", rpc_params) or []
        except Exception as e:
            _note_rpc_schema_error("match_sakhi_knowledge_nodes_vector", e)
            logger.error(f"Lane A (Semantic) failed: {e}")

    # 3. Lane B: Keyword Search
    keyword_results = []
    if not _rpc_is_backed_off("match_sakhi_knowledge_nodes_keyword"):
        try:
            # Using Sakhi-prefixed RPC match_sakhi_knowledge_nodes_keyword
            kw_params: Dict[str, Any] = {
                "query_text": effective_query,
                "match_count": match_count
            }
            if journey_stage:
                kw_params["filter_journey_stage"] = journey_stage
            keyword_results = await async_supabase_rpc("match_sakhi_knowledge_nodes_keyword", kw_params) or []
        except Exception as e:
            _note_rpc_schema_error("match_sakhi_knowledge_nodes_keyword", e)
            logger.error(f"Lane B (Keyword) failed: {e}")

    # 4. Lane C: FAQ Search (for YouTube videos and infographics)
    faq_results = []
    if query_vector is not None and not _rpc_is_backed_off("match_faq"):
        try:
            faq_results = await async_supabase_rpc("match_faq", {
                "query_embedding": query_vector,
                "match_count": match_count
            }) or []
        except Exception as e:
            _note_rpc_schema_error("match_faq", e)
            logger.error(f"Lane C (FAQ) RPC failed, falling back to direct opdesk_sakhi_faq search: {e}")

    if not faq_results:
        faq_results = await _search_faq_direct(effective_query, match_count=match_count)
        if not faq_results and effective_query != user_question:
            faq_results = await _search_faq_direct(user_question, match_count=match_count)

    # 5. Weighted Fusion Gate
    fused_results = {}
    
    # Process Vector Results
    for res in vector_results:
        node_id = res['node_id']
        sim = res.get('similarity', 0.0)
        fused_results[node_id] = {
            "node_data": res,
            "vector_score": sim,
            "keyword_score": 0.0,
            "final_score": 0.7 * sim
        }
        
    # Process Keyword Results & Fuse
    for res in keyword_results:
        node_id = res['node_id']
        rank = res.get('rank', 0.0)
        node_keyword = log_sigmoid_normalization(rank)
        
        if node_id in fused_results:
            fused_results[node_id]["keyword_score"] = node_keyword
            fused_results[node_id]["final_score"] += 0.3 * node_keyword
        else:
            fused_results[node_id] = {
                "node_data": res,
                "vector_score": 0.0,
                "keyword_score": node_keyword,
                "final_score": 0.3 * node_keyword
            }

    # Sort and filter by Hard Gate
    sorted_nodes = sorted(
        fused_results.values(), 
        key=lambda x: x["final_score"], 
        reverse=True
    )
    
    # 6. Result Consolidation
    final_results = []
    best_score = 0.0
    if sorted_nodes:
        best_score = sorted_nodes[0]["final_score"]
        
        # Take top matches (now consolidated as Section nodes)
        top_matches = sorted_nodes[:match_count]
        
        for match in top_matches:
            node = match["node_data"]
            # We add the score for potential ranking/transparency downstream
            node["_fusion_score"] = match["final_score"]
            node["source_type"] = "DOCUMENT"
            final_results.append(node)

    # Merge FAQ results to ensure we have access to YouTube links and infographics
    if faq_results:
        faq_best_sim = max((item.get("similarity", 0.0) for item in faq_results), default=0.0)
        best_score = max(best_score, faq_best_sim)
        
        for item in faq_results:
            # Map FAQ keys to hybrid format compatibility
            item["source_type"] = "FAQ"
            item["node_level"] = "FAQ"
            item["title"] = item.get("question", "FAQ")
            item["content"] = item.get("answer") or ""
            item["_fusion_score"] = item.get("similarity", 0.0)
            final_results.append(item)

    if not final_results:
        try:
            from modules.rag_fallback import retrieve_chunks_without_llm
            final_results = await retrieve_chunks_without_llm(effective_query, match_count=match_count)
        except Exception as e:
            logger.error(f"Non-LLM chunk fallback failed: {e}")

    if log_gaps and best_score < INTEGRITY_THRESHOLD and user_question.strip():
        try:
            asyncio.create_task(_log_retrieval_gap(user_question, best_score, journey_stage=journey_stage))
        except Exception:
            pass

    return final_results, best_score

def format_hybrid_context(nodes: List[Dict[str, Any]], best_score: float) -> str:
    """
    Formats the hydrated nodes into a context string for the LLM.
    Includes a warning if below the integrity threshold.
    """
    if not nodes:
        return "No relevant information found."
        
    context_parts = []
    
    if best_score < INTEGRITY_THRESHOLD:
        context_parts.append("!!! SYSTEM NOTE: CONFIDENCE BELOW THRESHOLD. REDIRECTING TO EXPERT IF NECESSARY. !!!")

    for node in nodes:
        level = node.get("node_level", "UNKNOWN").upper()
        title = node.get("title", "No Title")
        
        # New RESS Model: Prefer 'display_text' (cited medical answer) Over 'content'
        content = node.get("display_text") or node.get("content", "")
        
        # Add metadata for GPS tracking (H1 > H2 > H3) + source provenance
        metadata = node.get("metadata") or {}
        breadcrumbs = metadata.get("breadcrumbs", "")
        header = f"[{breadcrumbs}] {title}" if breadcrumbs else title
        source_name = node.get("source")
        source_url = node.get("source_url")
        topic = node.get("topic")
        provenance_parts = []
        if source_name:
            provenance_parts.append(f"Source: {source_name}")
        if topic:
            provenance_parts.append(f"Topic: {topic}")
        if source_url:
            provenance_parts.append(f"URL: {source_url}")
        provenance_line = f"\n[{' | '.join(provenance_parts)}]" if provenance_parts else ""

        part = f"--- ({level}) {header} ---{provenance_line}\n{content}\n"
        context_parts.append(part)
        
    return "\n".join(context_parts)
