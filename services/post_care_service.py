import logging
import json
import math
from typing import Dict, Any, List
from openai import AsyncOpenAI
import httpx
import os

from supabase_client import async_supabase_select
from modules.lead_manager import _get_chat_state, _update_chat_state
from modules.safety_auditor import token_audit, anti_drift_check
from rag import async_generate_embedding

logger = logging.getLogger(__name__)

def cosine_similarity(v1: List[float], v2: List[float]) -> float:
    if not v1 or not v2 or len(v1) != len(v2):
        return -1.0
    dot_product = sum(a * b for a, b in zip(v1, v2))
    norm_v1 = math.sqrt(sum(a * a for a in v1))
    norm_v2 = math.sqrt(sum(b * b for b in v2))
    if norm_v1 == 0 or norm_v2 == 0:
        return 0.0
    return dot_product / (norm_v1 * norm_v2)

_api_key = os.getenv("OPENAI_API_KEY")
_openai_http_client = httpx.AsyncClient(
    limits=httpx.Limits(max_keepalive_connections=50, max_connections=100),
    timeout=httpx.Timeout(30.0, connect=5.0),
)

client = AsyncOpenAI(
    api_key=_api_key,
    http_client=_openai_http_client,
)

async def process_symptom_track(
    user_id: str, 
    message: str, 
    department: str, 
    treatment_stage: str
) -> Dict[str, Any]:
    """
    Implements Phase 3: The Symptom Track (1-Question Triage Gate).
    """
    # 1. Vectorize user message
    try:
        query_embedding = await async_generate_embedding(message)
    except Exception as e:
        logger.error(f"Error generating embedding for symptom: {e}")
        query_embedding = []

    # 2. Compare against clinical_rules filtered by dept/stage
    # We will simulate a pgvector query here. In production, use `async_supabase_rpc` calling match_clinical_rules
    # For now, we will do a direct select and fallback if RPC is missing
    rules = []
    try:
        from supabase_client import async_supabase_rpc
        # Assuming an RPC exists, if not we will just fetch rules by dept/stage
        match_result = await async_supabase_rpc(
            "match_clinical_rules_vector",
            {
                "query_embedding": query_embedding,
                "match_threshold": 0.5,
                "match_count": 1,
                "p_department": department,
                "p_treatment_stage": treatment_stage
            }
        )
        if isinstance(match_result, list) and match_result:
            rules = match_result
    except Exception as e:
        logger.warning(f"RPC match_clinical_rules failed or not found, falling back to direct select: {e}")
        # Fallback: direct select
        filters = f"treatment_stage=eq.{treatment_stage}"
        rules = await async_supabase_select("sakhi_clinical_rules", select="*", filters=filters)
        
        # Fallback Python-side vector matching
        if isinstance(rules, list) and query_embedding:
            for r in rules:
                emb = r.get("embedding")
                if isinstance(emb, str):
                    try:
                        emb = json.loads(emb)
                    except:
                        emb = []
                r["_sim"] = cosine_similarity(query_embedding, emb) if emb else -1.0
            rules.sort(key=lambda x: x.get("_sim", -1.0), reverse=True)

    if not rules or not isinstance(rules, list):
        return {
            "reply": "I'm sorry, I don't have enough clinical data for that symptom right now. Let me connect you to a care coordinator.",
            "mode": "escalation",
            "intent": "escalation"
        }

    best_rule = rules[0]
    
    # 3. Emergency Check
    if best_rule.get("emergency_flag"):
        return {
            "reply": "Please don't worry, but based on your symptoms, it's best to have a doctor look at this right away. Please contact your doctor or visit the nearest clinic just to be safe. We want to make sure everything is okay! 💜",
            "mode": "emergency",
            "intent": "emergency"
        }

    # 4. Provisional + 1 Rule
    provisional = best_rule.get("final_answer", "")
    clarifying_q = best_rule.get("clarifying_question", "")
    escalation_trigger = best_rule.get("escalation_trigger", "")

    # Save Mid-Triage State
    state = {
        "waiting_for_triage_reply": True,
        "escalation_trigger": escalation_trigger,
        "provisional_answer": provisional,
        "original_symptom": message
    }
    await _update_chat_state(user_id, state)

    # Only output the clarifying question first!
    final_reply = clarifying_q if clarifying_q else provisional

    return {
        "reply": final_reply,
        "mode": "post_care_triage",
        "intent": "symptom_triage"
    }

async def process_education_track(
    user_id: str, 
    message: str, 
    category: str
) -> Dict[str, Any]:
    """
    Implements Phase 4: The Education Track (Hierarchical RAG).
    """
    try:
        query_embedding = await async_generate_embedding(message)
    except Exception as e:
        logger.error(f"Error generating embedding for education: {e}")
        query_embedding = []

    # Targeted Retrieval with Confidence Gate
    docs = []
    similarity_score = 0.0
    try:
        from supabase_client import async_supabase_rpc
        match_result = await async_supabase_rpc(
            "match_medical_knowledge",
            {
                "query_embedding": query_embedding,
                "match_threshold": 0.85, # Confidence Gate
                "match_count": 3,
                "p_category": category
            }
        )
        if isinstance(match_result, list) and match_result:
            docs = match_result
            similarity_score = docs[0].get("similarity", 0.0)
    except Exception as e:
        logger.warning(f"RPC match_medical_knowledge failed, falling back to direct select: {e}")
        # Fallback: direct select
        filters = f"category=eq.{category}"
        docs = await async_supabase_select("sakhi_medical_knowledge", select="*", filters=filters)
        
        # Fallback Python-side vector matching
        if isinstance(docs, list) and query_embedding:
            for d in docs:
                emb = d.get("embedding")
                if isinstance(emb, str):
                    import json
                    try:
                        emb = json.loads(emb)
                    except:
                        pass
                if emb and len(emb) == len(query_embedding):
                    _sim = cosine_similarity(query_embedding, emb)
                    d["similarity"] = _sim
                else:
                    d["similarity"] = -1.0
                    
            docs.sort(key=lambda x: x.get("similarity", -1.0), reverse=True)
            if docs:
                similarity_score = docs[0].get("similarity", 0.0)

    # Confidence Gate Check
    if not docs or similarity_score < 0.60: # Slightly relaxed threshold for education fallbacks
        return {
            "reply": "I want to be absolutely sure about your recovery guidelines, but I don't have a confident match for this question. Let me transfer you to a human expert.",
            "mode": "escalation",
            "intent": "low_confidence_escalation"
        }

    # Phase 5: Action & Zero-Trust Validation
    context_str = "\n".join([doc.get("content", "") for doc in docs])
    
    system_prompt = (
        "You are an empathetic Post-Care Educational Assistant.\n"
        f"Answer the user's question using ONLY the following verified medical context:\n{context_str}"
    )

    try:
        completion = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": message}
            ],
            temperature=0.0
        )
        drafted_response = completion.choices[0].message.content.strip()
        
        # Token Audit
        audited_response = token_audit(drafted_response)
        
        # Anti-Drift Check
        is_safe = await anti_drift_check(message, audited_response)
        if not is_safe:
            return {
                "reply": "I want to make absolutely sure you get the best medical advice, so I'm passing your question to our care team. A coordinator will get back to you shortly to help! 😊",
                "mode": "escalation",
                "intent": "safety_drift_escalation"
            }
            
        return {
            "reply": audited_response,
            "mode": "post_care_education",
            "intent": "education"
        }
        
    except Exception as e:
        logger.error(f"Error in education track LLM generation: {e}")
        return {
            "reply": "I encountered an error generating your educational response.",
            "mode": "error",
            "intent": "error"
        }

async def evaluate_hard_stop(
    user_id: str,
    message: str,
    triage_state: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Implements Phase 3: The Hard Stop Evaluation.
    Evaluates the user's answer against the escalation trigger.
    """
    escalation_trigger = triage_state.get("escalation_trigger", "")
    
    if not escalation_trigger:
        # Fallback if state is malformed
        await _update_chat_state(user_id, {"waiting_for_triage_reply": False})
        return {
            "reply": "Thank you for the information. I have recorded it for your doctor.",
            "mode": "post_care_triage_complete",
            "intent": "triage_complete"
        }
        
    system_prompt = (
        "You are a Triage Evaluation Agent.\n"
        "The user is replying to a clarifying question about their symptom.\n"
        f"The Escalation Trigger condition is: '{escalation_trigger}'\n"
        "Evaluate the user's message. If their answer matches the escalation trigger, or is vague/alarming, return 'ESCALATE'.\n"
        "If their answer clearly indicates they do not meet the escalation trigger (e.g., they are fine, symptoms are mild), return 'CLEAR'."
    )
    
    try:
        completion = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": message}
            ],
            temperature=0.0,
            max_tokens=10
        )
        
        result = completion.choices[0].message.content.strip().upper()
        
        # Clear the triage state
        await _update_chat_state(user_id, {"waiting_for_triage_reply": False, "escalation_trigger": None})
        
        if "ESCALATE" in result:
            return {
                "reply": "Thank you for sharing that. Just to be extra safe, I'm going to have one of our care coordinators review this for you. They will reach out to you shortly to check in and help. 🌸",
                "mode": "escalation",
                "intent": "triage_escalation"
            }
        else:
            provisional = triage_state.get("provisional_answer", "")
            safe_reply = provisional if provisional else "Thank you for clarifying. Your symptoms appear to be within normal expected bounds. I have logged this for your doctor."
            
            return {
                "reply": safe_reply,
                "mode": "post_care_triage_complete",
                "intent": "triage_complete"
            }
            
    except Exception as e:
        logger.error(f"Error evaluating hard stop: {e}")
        # Fail closed for zero-trust
        await _update_chat_state(user_id, {"waiting_for_triage_reply": False})
        return {
            "reply": "I'm having a little trouble processing that, so I'm connecting you with a care coordinator who can help you better right now.",
            "mode": "escalation",
            "intent": "error_escalation"
        }
