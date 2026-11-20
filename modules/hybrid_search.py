import math
import logging
from typing import List, Dict, Any, Tuple, Optional
from supabase_client import async_supabase_rpc
from rag import async_generate_embedding

logger = logging.getLogger(__name__)

# Constants for Hybrid Search
VECTOR_WEIGHT = 0.7
KEYWORD_WEIGHT = 0.3
INTEGRITY_THRESHOLD = 0.85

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

async def hybrid_search_query(
    user_question: str, 
    match_count: int = 5,
    match_threshold: float = 0.3
) -> Tuple[List[Dict[str, Any]], float]:
    """
    Executes a multi-lane retrieval (Hybrid RAG):
    - Lane A: Semantic (Vector) search.
    - Lane B: Keyword (TSVECTOR) search.
    - Fusion: Weighted combination of results.
    
    Returns:
        Tuple of (hydrated_results, best_score)
    """
    logger.info(f"Executing Hybrid RAG for: {user_question}")
    
    # 1. Generate Embedding for Lane A
    query_vector = await async_generate_embedding(user_question)
    
    # 2. Lane A: Semantic Search
    vector_results = []
    try:
        # Using Sakhi-prefixed RPC match_sakhi_knowledge_nodes_vector
        vector_results = await async_supabase_rpc("match_sakhi_knowledge_nodes_vector", {
            "query_embedding": query_vector,
            "match_threshold": match_threshold,
            "match_count": match_count
        }) or []
    except Exception as e:
        logger.error(f"Lane A (Semantic) failed: {e}")

    # 3. Lane B: Keyword Search
    keyword_results = []
    try:
        # Using Sakhi-prefixed RPC match_sakhi_knowledge_nodes_keyword
        keyword_results = await async_supabase_rpc("match_sakhi_knowledge_nodes_keyword", {
            "query_text": user_question,
            "match_count": match_count
        }) or []
    except Exception as e:
        logger.error(f"Lane B (Keyword) failed: {e}")

    # 4. Lane C: FAQ Search (for YouTube videos and infographics)
    faq_results = []
    try:
        faq_results = await async_supabase_rpc("match_faq", {
            "query_embedding": query_vector,
            "match_count": match_count
        }) or []
    except Exception as e:
        logger.error(f"Lane C (FAQ) failed: {e}")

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
        
        # Add metadata for GPS tracking (H1 > H2 > H3)
        breadcrumbs = node.get("metadata", {}).get("breadcrumbs", "")
        header = f"[{breadcrumbs}] {title}" if breadcrumbs else title
        
        part = f"--- ({level}) {header} ---\n{content}\n"
        context_parts.append(part)
        
    return "\n".join(context_parts)
