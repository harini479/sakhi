# services/clinical_chat_service.py
"""
Clinical Chat Service — The heart of the Sakhi Post-Care Companion pipeline.

Pipeline:
1. Load Clinical Context (department, treatment stage)
2. Detect Language
3. Intent Decomposition (split into ≤3 intents)
4. For each intent:
   a. Clinical Rule Search (doctor-scoped)
   b. Emergency Check → immediate escalation
   c. Confidence Evaluation → clarify or escalate
   d. Medical Knowledge Retrieval (grounded in rule)
   e. Response Generation (grounded in knowledge)
   f. Safety Check
5. Combine responses
6. Return or escalate
"""
import logging
import asyncio
import re
from typing import Optional
from fastapi import BackgroundTasks

from modules.clinic_patient import get_patient_context, get_clinic_patient_id
from modules.clinic_registry import get_doctor_by_id
from modules.clinical_rule_search import (
    search_clinical_rules,
    evaluate_rule_confidence,
    is_emergency_rule,
    HIGH_CONFIDENCE_THRESHOLD,
)
from modules.medical_knowledge_search import (
    search_medical_knowledge,
    format_medical_context,
)
from modules.intent_decomposer import (
    decompose_intents,
    TOO_MANY_INTENTS_MESSAGE,
)
from modules.escalation import (
    create_escalation,
    notify_doctor_whatsapp,
    get_escalation_message,
    REASON_EMERGENCY,
    REASON_NO_RULE,
    REASON_LOW_CONFIDENCE,
    REASON_NO_KNOWLEDGE,
    REASON_SYSTEM_FAILURE,
    REASON_UNSAFE_RESPONSE,
)
from modules.response_builder import (
    detect_language_llm,
    generate_clinical_response,
    check_response_safety,
    contains_telugu_unicode,
    force_rewrite_to_tinglish,
)
from modules.conversation import save_user_message, save_sakhi_message, get_last_messages
from modules.masking_service import MaskingService
from modules.guardrails import get_guardrails
from modules.sakhi_clinical_prompt import (
    CLARIFICATION_PROMPT_TEMPLATE,
    EMERGENCY_RESPONSE_TEMPLATE,
    OUT_OF_SCOPE_RESPONSE,
)

logger = logging.getLogger(__name__)
guardrails = get_guardrails()


async def _safe_save_user_message(user_id: str, message: str, language: str) -> None:
    try:
        save_user_message(user_id, message, language)
    except Exception as e:
        logger.error(f"Failed to save user message: {e}")


async def _safe_save_sakhi_message(user_id: str, message: str, language: str) -> None:
    try:
        save_sakhi_message(user_id, message, language)
    except Exception as e:
        logger.error(f"Failed to save Sakhi message: {e}")


async def _finalize_reply(text: str, fallback_name: Optional[str] = None) -> str:
    """Clean masking tokens from response before sending to patient."""
    final_text = text

    safe_name = fallback_name.strip() if fallback_name and fallback_name.strip() else None
    if safe_name:
        final_text = re.sub(r"\{\{\s*PERSON_[a-zA-Z0-9]+\s*\}\}", safe_name, final_text)

    final_text = re.sub(r"<\s*[A-Z]+_[a-zA-Z0-9]+\s*>", "", final_text)
    final_text = re.sub(r"\s+([,!.?])", r"\1", final_text)
    final_text = re.sub(r"[ \t]{2,}", " ", final_text)
    final_text = re.sub(r"\n{3,}", "\n\n", final_text)
    return final_text.strip()


async def _process_single_intent(
    intent: str,
    doctor_id: str,
    department: str,
    treatment_stage: str,
    patient_notes: str,
    target_lang: str,
    masked_history: list,
    user_name: Optional[str],
    user_id: str,
    clinic_id: str,
    patient_id: Optional[str],
) -> dict:
    """
    Process a single intent through the full clinical pipeline:
    Rule Search → Emergency Check → Confidence → Knowledge → Response → Safety
    """

    # ── Step 1: Clinical Rule Search ──
    rules = await search_clinical_rules(
        query=intent,
        clinic_id=clinic_id,
        doctor_id=doctor_id,
        department=department,
        treatment_stage=treatment_stage,
    )

    best_rule, confidence = evaluate_rule_confidence(rules)

    # ── Step 2: Emergency Check ──
    if best_rule and is_emergency_rule(best_rule):
        emergency_msg = best_rule.get("provisional_answer", "")
        response_text = EMERGENCY_RESPONSE_TEMPLATE.format(
            emergency_message=emergency_msg or "Please seek immediate medical attention."
        )

        # Create escalation + notify doctor in parallel
        asyncio.create_task(create_escalation(
            patient_id=patient_id,
            doctor_id=doctor_id,
            clinic_id=clinic_id,
            user_id=user_id,
            reason=REASON_EMERGENCY,
            conversation_context={"intent": intent, "rule_id": str(best_rule.get("id", ""))},
        ))
        asyncio.create_task(notify_doctor_whatsapp(
            doctor_id=doctor_id,
            patient_name=user_name or "Unknown",
            reason=REASON_EMERGENCY,
            message_summary=intent,
        ))

        return {
            "reply": response_text,
            "mode": "emergency",
            "escalated": True,
            "reason": REASON_EMERGENCY,
        }

    # ── Step 3: Confidence Evaluation ──
    if confidence == "none":
        # No rule found at all — escalate
        response_text = get_escalation_message(REASON_NO_RULE)

        asyncio.create_task(create_escalation(
            patient_id=patient_id,
            doctor_id=doctor_id,
            clinic_id=clinic_id,
            user_id=user_id,
            reason=REASON_NO_RULE,
            conversation_context={"intent": intent},
        ))
        asyncio.create_task(notify_doctor_whatsapp(
            doctor_id=doctor_id,
            patient_name=user_name or "Unknown",
            reason=REASON_NO_RULE,
            message_summary=intent,
        ))

        return {
            "reply": response_text,
            "mode": "escalation",
            "escalated": True,
            "reason": REASON_NO_RULE,
        }

    if confidence == "low":
        # Low confidence — return clarification (the caller handles the re-search)
        clarification = best_rule.get("clarifying_question") or CLARIFICATION_PROMPT_TEMPLATE
        return {
            "reply": clarification,
            "mode": "clarification",
            "escalated": False,
            "needs_clarification": True,
            "partial_rule": best_rule,
        }

    # ── Step 4: High confidence — Medical Knowledge Retrieval ──
    knowledge_results = await search_medical_knowledge(
        query=intent,
        clinic_id=clinic_id,
        doctor_id=doctor_id,
    )

    medical_context = format_medical_context(knowledge_results)

    # If no knowledge found at all, use the rule's provisional answer as context
    if not knowledge_results and best_rule:
        provisional = best_rule.get("provisional_answer", "")
        if provisional:
            medical_context = f"Doctor's guidance: {provisional}"
        else:
            # Escalate — knowledge gap
            response_text = get_escalation_message(REASON_NO_KNOWLEDGE)
            asyncio.create_task(create_escalation(
                patient_id=patient_id,
                doctor_id=doctor_id,
                clinic_id=clinic_id,
                user_id=user_id,
                reason=REASON_NO_KNOWLEDGE,
                conversation_context={"intent": intent, "rule_id": str(best_rule.get("id", ""))},
            ))
            asyncio.create_task(notify_doctor_whatsapp(
                doctor_id=doctor_id,
                patient_name=user_name or "Unknown",
                reason=REASON_NO_KNOWLEDGE,
                message_summary=intent,
            ))
            return {
                "reply": response_text,
                "mode": "escalation",
                "escalated": True,
                "reason": REASON_NO_KNOWLEDGE,
            }

    # ── Step 5: Generate Response ──
    response_text = await generate_clinical_response(
        prompt=intent,
        medical_context=medical_context,
        department=department,
        treatment_stage=treatment_stage,
        patient_notes=patient_notes,
        target_lang=target_lang,
        history=masked_history,
        user_name=user_name,
    )

    # ── Step 6: Safety Check ──
    safety = await check_response_safety(response_text, medical_context)
    if not safety.get("safe", True):
        logger.warning(f"Safety check failed: {safety.get('reason')}")
        response_text = get_escalation_message(REASON_UNSAFE_RESPONSE)
        asyncio.create_task(create_escalation(
            patient_id=patient_id,
            doctor_id=doctor_id,
            clinic_id=clinic_id,
            user_id=user_id,
            reason=REASON_UNSAFE_RESPONSE,
            conversation_context={"intent": intent, "unsafe_reason": safety.get("reason", "")},
        ))
        asyncio.create_task(notify_doctor_whatsapp(
            doctor_id=doctor_id,
            patient_name=user_name or "Unknown",
            reason=REASON_UNSAFE_RESPONSE,
            message_summary=intent,
        ))
        return {
            "reply": response_text,
            "mode": "escalation",
            "escalated": True,
            "reason": REASON_UNSAFE_RESPONSE,
        }

    return {
        "reply": response_text,
        "mode": "medical",
        "escalated": False,
    }


async def process_clinical_chat(
    user_id: str,
    clinic_id: str,
    doctor_id: str,
    message: str,
    language: str,
    user: dict,
    background_tasks: BackgroundTasks,
) -> dict:
    """
    Main entry point for the clinical chat pipeline.
    Replaces the old process_normal_chat_flow.
    """
    # ── Save user message ──
    asyncio.create_task(_safe_save_user_message(user_id, message, language))

    # ── Load clinical context ──
    patient_context = await get_patient_context(user_id, clinic_id)
    department = patient_context.get("department", "General")
    treatment_stage = patient_context.get("treatment_stage", "General")
    patient_notes = patient_context.get("notes", "")

    # ── Get patient clinic record ID ──
    patient_id = await get_clinic_patient_id(user_id, clinic_id)

    # ── Conversation history ──
    history = get_last_messages(user_id, limit=5)

    # ── PII Masking ──
    masker = MaskingService()
    masked_message = masker.mask(message)
    masked_history = []
    for h in history:
        mh = h.copy()
        if "content" in mh:
            mh["content"] = masker.mask(mh["content"])
        masked_history.append(mh)

    # ── Detect Language ──
    detected_lang = await detect_language_llm(masked_message)
    if detected_lang.lower() == "tinglish":
        target_lang = "Tinglish"
    elif detected_lang.lower() in ["telugu", "te"]:
        target_lang = "Telugu"
    else:
        target_lang = "English"

    # ── User name ──
    real_name = user.get("name")
    user_name = real_name.strip() if real_name and real_name.strip() else None

    # ── Intent Decomposition ──
    decomp = await decompose_intents(masked_message, masked_history)
    intents = decomp.get("intents", [masked_message])
    too_many = decomp.get("too_many", False)

    if too_many:
        # Ask patient to focus — don't process
        reply = TOO_MANY_INTENTS_MESSAGE
        background_tasks.add_task(_safe_save_sakhi_message, user_id, reply, target_lang)
        return {
            "reply": reply,
            "mode": "clarification",
            "language": target_lang,
            "intent": "too_many_intents",
        }

    # ── Process each intent ──
    all_replies = []
    any_escalated = False
    escalation_reason = None

    for intent in intents:
        result = await _process_single_intent(
            intent=intent,
            doctor_id=doctor_id,
            department=department,
            treatment_stage=treatment_stage,
            patient_notes=patient_notes,
            target_lang=target_lang,
            masked_history=masked_history,
            user_name=user_name,
            user_id=user_id,
            clinic_id=clinic_id,
            patient_id=patient_id,
        )

        # Handle clarification (one max)
        if result.get("needs_clarification"):
            # For now, return the clarification immediately
            # The next message from the patient will be re-processed
            reply_text = result["reply"]
            reply_text = masker.unmask(reply_text)
            reply_text = await _finalize_reply(reply_text, fallback_name=real_name)
            reply_text = guardrails.clean_output(reply_text)

            background_tasks.add_task(_safe_save_sakhi_message, user_id, reply_text, target_lang)
            return {
                "reply": reply_text,
                "mode": "clarification",
                "language": target_lang,
                "intent": intent,
            }

        if result.get("escalated"):
            any_escalated = True
            escalation_reason = result.get("reason")

        reply_text = result.get("reply", "")
        reply_text = masker.unmask(reply_text)
        reply_text = await _finalize_reply(reply_text, fallback_name=real_name)
        all_replies.append(reply_text)

    # ── Combine responses ──
    if len(all_replies) == 1:
        final_reply = all_replies[0]
    else:
        # Join multiple intent responses with separator
        final_reply = "\n\n---\n\n".join(all_replies)

    # ── Clean output ──
    final_reply = guardrails.clean_output(final_reply)

    # ── Save Sakhi response ──
    background_tasks.add_task(_safe_save_sakhi_message, user_id, final_reply, target_lang)

    # ── Determine mode ──
    if any_escalated:
        mode = "escalation"
    else:
        mode = "medical"

    return {
        "reply": final_reply,
        "mode": mode,
        "language": target_lang,
        "intent": intents[0] if intents else message,
        "escalated": any_escalated,
    }
