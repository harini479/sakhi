# modules/escalation.py
"""
Escalation — Handles all escalation scenarios in the clinical pipeline.
Creates escalation records and notifies the doctor via WhatsApp.
"""
import logging
from typing import Optional

from supabase_client import async_supabase_insert
from modules.clinic_registry import get_doctor_by_id

logger = logging.getLogger(__name__)


# --- Escalation Reasons ---
REASON_EMERGENCY = "emergency_rule_triggered"
REASON_NO_RULE = "no_matching_clinical_rule"
REASON_LOW_CONFIDENCE = "low_confidence_after_clarification"
REASON_NO_KNOWLEDGE = "required_knowledge_not_found"
REASON_SYSTEM_FAILURE = "system_failure"
REASON_UNSAFE_RESPONSE = "response_safety_check_failed"


async def create_escalation(
    patient_id: Optional[str],
    doctor_id: Optional[str],
    clinic_id: Optional[str],
    user_id: str,
    reason: str,
    conversation_context: Optional[dict] = None,
) -> Optional[dict]:
    """
    Inserts an escalation record into sakhi_escalations.
    """
    try:
        data = {
            "user_id": user_id,
            "reason": reason,
            "status": "open",
        }
        if patient_id:
            data["patient_id"] = patient_id
        if doctor_id:
            data["doctor_id"] = doctor_id
        if clinic_id:
            data["clinic_id"] = clinic_id
        if conversation_context:
            data["conversation_context"] = conversation_context

        inserted = await async_supabase_insert("opdesk_sakhi_escalations", data)
        if isinstance(inserted, list) and inserted:
            logger.info(f"Escalation created: {inserted[0].get('id')} reason={reason}")
            return inserted[0]
        if isinstance(inserted, dict):
            logger.info(f"Escalation created: {inserted.get('id')} reason={reason}")
            return inserted
        return None
    except Exception as e:
        logger.error(f"Failed to create escalation: {e}")
        return None


async def notify_doctor_whatsapp(
    doctor_id: str,
    patient_name: str,
    reason: str,
    message_summary: str = "",
) -> bool:
    """
    Sends a WhatsApp notification to the doctor about an escalation.
    Uses the existing Node.js middleware for message delivery.
    """
    try:
        doctor = await get_doctor_by_id(doctor_id)
        if not doctor:
            logger.error(f"Cannot notify doctor: doctor {doctor_id} not found")
            return False

        whatsapp_number = doctor.get("whatsapp_number")
        if not whatsapp_number:
            logger.warning(f"Doctor {doctor_id} has no whatsapp_number, skipping notification")
            return False

        # Build notification message
        reason_labels = {
            REASON_EMERGENCY: "🚨 EMERGENCY",
            REASON_NO_RULE: "⚠️ No Matching Protocol",
            REASON_LOW_CONFIDENCE: "⚠️ Uncertain Query",
            REASON_NO_KNOWLEDGE: "⚠️ Knowledge Gap",
            REASON_SYSTEM_FAILURE: "❌ System Error",
            REASON_UNSAFE_RESPONSE: "⚠️ Safety Check Failed",
        }

        label = reason_labels.get(reason, "⚠️ Escalation")
        notification_text = (
            f"{label}\n\n"
            f"Patient: {patient_name or 'Unknown'}\n"
            f"Reason: {reason}\n"
        )
        if message_summary:
            notification_text += f"Message: {message_summary}\n"
        notification_text += "\nPlease review and respond to the patient."

        # Use the existing Node.js WhatsApp service
        from services.whatsapp_service import send_message_via_node
        await send_message_via_node(whatsapp_number, message=notification_text)

        logger.info(f"Doctor {doctor_id} notified via WhatsApp for escalation: {reason}")
        return True
    except Exception as e:
        logger.error(f"Failed to notify doctor via WhatsApp: {e}")
        return False


def get_escalation_message(reason: str) -> str:
    """
    Returns the patient-facing message for an escalation event.
    """
    messages = {
        REASON_EMERGENCY: (
            "🚨 This sounds like it could be urgent. "
            "I am immediately notifying your doctor's team. "
            "Please do not wait — if you feel this is a medical emergency, "
            "call your doctor or visit the nearest hospital right away."
        ),
        REASON_NO_RULE: (
            "I want to make sure you get the most accurate guidance. "
            "I'm connecting you with your doctor's team who can help you better "
            "with this specific question. They'll get back to you shortly."
        ),
        REASON_LOW_CONFIDENCE: (
            "I want to make sure I give you the right information. "
            "I've forwarded your question to your doctor's team. "
            "They'll respond to you soon."
        ),
        REASON_NO_KNOWLEDGE: (
            "I don't have specific guidance from your doctor about this topic. "
            "I'm connecting you with your doctor's team for accurate advice. "
            "They'll get back to you shortly."
        ),
        REASON_SYSTEM_FAILURE: (
            "I'm experiencing a temporary issue. "
            "I've notified your doctor's team about your question. "
            "They'll respond to you soon. We apologize for the inconvenience."
        ),
        REASON_UNSAFE_RESPONSE: (
            "I want to ensure you receive safe, accurate guidance. "
            "I'm connecting you with your doctor's team for this question. "
            "They'll get back to you shortly."
        ),
    }
    return messages.get(reason, messages[REASON_NO_RULE])
