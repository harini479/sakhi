import logging
import urllib.parse
from typing import Dict, Any, List

from openai import AsyncOpenAI
import httpx
import os

from modules.user_profile import get_user_by_phone
from supabase_client import async_supabase_select
from services.intent_extractor import extract_entities_and_intent
from services.post_care_service import process_symptom_track, process_education_track

logger = logging.getLogger(__name__)

_api_key = os.getenv("OPENAI_API_KEY")
_openai_http_client = httpx.AsyncClient(
    limits=httpx.Limits(max_keepalive_connections=50, max_connections=100),
    timeout=httpx.Timeout(30.0, connect=5.0),
)

client = AsyncOpenAI(
    api_key=_api_key,
    http_client=_openai_http_client,
)

async def _get_patient_details(phone_number: str) -> Dict[str, Any]:
    """Check if the user is a registered clinic patient by mobile number and return details."""
    import re
    digits = re.sub(r"\D", "", phone_number)
    last_10 = digits[-10:] if len(digits) >= 10 else digits

    candidates = list(dict.fromkeys([
        phone_number,
        f"+{phone_number.lstrip('+')}",
        f"+91{last_10}",
        f"91{last_10}",
        last_10
    ]))

    for cand in candidates:
        try:
            encoded = urllib.parse.quote(cand)
            rows = await async_supabase_select(
                table="opdesk_sakhi_clinic_patients", 
                select="id, assigned_doctor_id, name, clinic_id", 
                filters=f"mobile=eq.{encoded}"
            )
            if isinstance(rows, list) and len(rows) > 0:
                return rows[0]
        except Exception as e:
            logger.warning(f"Error querying sakhi_clinic_patients: {e}")

    return {}

async def _get_patient_timeline(patient_id: str) -> List[Dict[str, Any]]:
    """Fetch the recent timeline for the patient."""
    try:
        rows = await async_supabase_select(
            table="opdesk_sakhi_clinic_patient_timeline_view", 
            select="*", 
            filters=f"patient_id=eq.{patient_id}"
        )
        if isinstance(rows, list):
            # Sort by event_date descending to get latest
            rows.sort(key=lambda x: x.get("event_date", ""), reverse=True)
            return rows[:10]  # get top 10 most recent
    except Exception as e:
        logger.warning(f"Error querying sakhi_clinic_patient_timeline_view: {e}")
    return []

async def _extract_active_treatment_context(timeline: List[Dict[str, Any]]) -> str:
    """Extracts the active treatment directly from the timeline to preserve exact string matching, with LLM fallback."""
    if not timeline:
        return "None"
        
    # Prefer exact title from an active treatment event
    for event in timeline:
        if event.get("event_type") == "TREATMENT" and str(event.get("description", "")).strip().lower() == "active":
            title = event.get("title")
            if title:
                return title
                
    system_prompt = (
        "You are a medical records analyzer. Based on the provided patient timeline events, "
        "determine the patient's 'active treatment' or 'current procedure'.\n"
        "Return a short phrase (e.g., 'IVF treatment cycle', 'Knee replacement recovery', 'Prenatal care'). "
        "If there is no clear active treatment, return 'None'."
    )
    
    events_str = "\n".join([f"{e.get('event_date')} - {e.get('event_type')}: {e.get('title')} - {e.get('description')}" for e in timeline])
    
    try:
        response = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Timeline Events:\n{events_str}"},
            ],
            temperature=0.0
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Error extracting active treatment context: {e}")
        return "None"

import math

def _cosine_similarity(v1: List[float], v2: List[float]) -> float:
    dot_product = sum(a * b for a, b in zip(v1, v2))
    norm_v1 = math.sqrt(sum(a * a for a in v1))
    norm_v2 = math.sqrt(sum(b * b for b in v2))
    if norm_v1 == 0 or norm_v2 == 0:
        return 0.0
    return dot_product / (norm_v1 * norm_v2)

async def _verify_treatment_match(extracted_treatments: List[str], active_treatment: str) -> bool:
    """Semantic cross-reference using Embeddings to see if treatments match."""
    if not extracted_treatments or active_treatment == "None":
        return False
        
    treatments_str = ", ".join(extracted_treatments)
    
    try:
        # Generate embedding for the extracted treatments
        treatments_resp = await client.embeddings.create(
            input=treatments_str,
            model="text-embedding-3-small"
        )
        treatments_emb = treatments_resp.data[0].embedding
        
        # Generate embedding for the active treatment
        active_resp = await client.embeddings.create(
            input=active_treatment,
            model="text-embedding-3-small"
        )
        active_emb = active_resp.data[0].embedding
        
        similarity = _cosine_similarity(treatments_emb, active_emb)
        logger.info(f"[ROUTING ENGINE] Treatment Match Similarity: {similarity} ('{treatments_str}' vs '{active_treatment}')")
        
        # Threshold: 0.60 is usually a good semantic match threshold for text-embedding-3-small
        return similarity >= 0.60
    except Exception as e:
        logger.error(f"Error in treatment embedding matching: {e}")
        return False

SMALLTALK_PATTERNS = {
    "hi", "hello", "hey", "good morning", "good afternoon", "good evening",
    "thanks", "thank you", "bye", "goodbye", "how are you", "whats up",
    "namaste", "vanakkam", "ok", "okay", "hlo", "hai", "k", "gm", "gn"
}

def _is_smalltalk(message: str) -> bool:
    if not message:
        return False
    import re
    clean = re.sub(r"[^\w\s]", "", message.lower()).strip()
    if clean in SMALLTALK_PATTERNS:
        return True
    words = clean.split()
    if len(words) <= 3 and any(kw in clean for kw in SMALLTALK_PATTERNS):
        return True
    return False

async def get_routing_context(phone_number: str, message: str) -> Dict[str, Any]:
    """
    Executes the zero-trust routing architecture.
    Returns the route ('pre-care' or 'post-care') and the injected system context.
    """
    try:
        # Phase 1: Entity Extraction
        extracted = await extract_entities_and_intent(message)
        primary_intent = extracted.get("primary_intent")
        treatments_mentioned = extracted.get("treatments_mentioned", [])
        symptoms_mentioned = extracted.get("symptoms_mentioned", [])
        
        # Defaults
        route = "pre-care"
        injected_context = None
        
        # Phase 2: State Retrieval
        user = await get_user_by_phone(phone_number)
        if not user:
            return {"route": route, "injected_context": injected_context}
            
        user_id = user.get("user_id") or user.get("id")
        patient = await _get_patient_details(phone_number)
        logger.info(f"[ROUTING ENGINE] Patient lookup for {phone_number}: {patient}")
        patient_id = patient.get("id")
        
        has_active_treatment = False
        active_treatment_desc = "None"
        
        if patient_id:
            timeline = await _get_patient_timeline(patient_id)
            logger.info(f"[ROUTING ENGINE] Timeline for {patient_id}: {timeline}")
            active_treatment_desc = await _extract_active_treatment_context(timeline)
            if active_treatment_desc.lower() != "none":
                has_active_treatment = True

        # Phase 3: Semantic Verification & Routing Decision Matrix
        is_patient = bool(patient_id)
        is_match = False
        
        if treatments_mentioned and has_active_treatment:
            is_match = await _verify_treatment_match(treatments_mentioned, active_treatment_desc)
        
        if treatments_mentioned:
            if is_patient:
                if has_active_treatment:
                    if is_match:
                        # Post-Care Education Track for their treatment
                        return await process_education_track(user_id, message, active_treatment_desc)
                    else:
                        # STRICT GUARDRAIL: Reject if not related to current treatment
                        return {
                            "reply": f"I can only assist you with questions related to your current treatment ({active_treatment_desc}). I cannot answer questions about other treatments.",
                            "mode": "post_care_rejected",
                            "route": "post-care",
                            "injected_context": None,
                            "primary_intent": primary_intent,
                            "active_treatment": active_treatment_desc
                        }
                else:
                    # Registered patient but no active treatment
                    return {
                        "reply": "You currently don't have any active treatments on file. Please contact your clinic for assistance.",
                        "mode": "post_care_rejected",
                        "route": "post-care",
                        "injected_context": None,
                        "primary_intent": primary_intent,
                        "active_treatment": "None"
                    }
            else:
                route = "pre-care"
                injected_context = "The user has no active treatments. Provide educational information for their new treatment inquiry."
                
        elif symptoms_mentioned:
            if is_patient:
                # Post-Care Symptom Track
                # For simplicity, extract department from patient details if available, or just pass 'General Medicine'
                department = patient.get("department", "General Medicine")
                return await process_symptom_track(user_id, message, department, active_treatment_desc)
            else:
                route = "pre-care"
                injected_context = "The user is reporting symptoms but has no active treatments on file. Provide general medical guidance."
                
        else:
            # General question or greeting
            if is_patient:
                patient_name = user.get("name") or patient.get("name")
                first_name = patient_name.split()[0] if patient_name else None
                
                if _is_smalltalk(message):
                    if has_active_treatment:
                        greeting = (
                            f"Hi {first_name}! 🌸 How are you feeling today with your {active_treatment_desc}?"
                            if first_name else
                            f"Hello! 🌸 How are you feeling today with your {active_treatment_desc}?"
                        )
                    else:
                        greeting = (
                            f"Hello {first_name}! 🌸 I am Sakhi, your clinic companion. How can I help you with your care today?"
                            if first_name else
                            "Hello! 🌸 I am Sakhi, your clinic companion. How can I help you with your care today?"
                        )
                    return {
                        "reply": greeting,
                        "mode": "post_care_greeting",
                        "route": "post-care",
                        "injected_context": None,
                        "primary_intent": "greeting",
                        "active_treatment": active_treatment_desc
                    }
                elif has_active_treatment:
                    # Post-Care Education Track
                    return await process_education_track(user_id, message, active_treatment_desc)
                else:
                    route = "post-care"
                    injected_context = "The patient is registered with the clinic but has no active treatment on file. Provide supportive clinical information."
            else:
                route = "pre-care"
                injected_context = None
                
        return {
            "reply": None,
            "mode": None,
            "route": route,
            "injected_context": injected_context,
            "primary_intent": primary_intent,
            "active_treatment": active_treatment_desc
        }
    except Exception as e:
        logger.error(f"[ROUTING ENGINE] Error in get_routing_context, fallback to pre-care: {e}", exc_info=True)
        return {
            "reply": None,
            "mode": None,
            "route": "pre-care",
            "injected_context": None,
            "primary_intent": "general_question",
            "active_treatment": "None"
        }
