import logging
from typing import Dict, Any
from supabase_client import async_supabase_insert
from services.routing_engine import _get_patient_details
from modules.conversation import get_last_messages

logger = logging.getLogger(__name__)

async def record_escalation(user_id: str, phone_number: str, mode: str, intent: str, system_reply: str):
    """
    Records an escalation event into the sakhi_escalations table.
    """
    try:
        # Fetch clinic_id and doctor_id if the user is a registered patient
        patient = await _get_patient_details(phone_number)
        if not patient or not patient.get("id"):
            logger.info(f"Skipping escalation record for unregistered patient/user {user_id} ({phone_number})")
            return

        clinic_id = patient.get("clinic_id")
        doctor_id = patient.get("assigned_doctor_id")
        patient_id = patient.get("id")

        # Get recent context (last 5 messages) for the conversation_context field
        recent_chats = get_last_messages(user_id, limit=5)
        
        # We can extract a summary directly from the system reply or intent
        summary = system_reply if system_reply else f"Escalated due to {intent}"

        escalation_data = {
            "patient_id": patient_id,
            "doctor_id": doctor_id,
            "clinic_id": clinic_id,
            "user_id": user_id,
            "reason": intent,
            "patient_escalation_summary": summary,
            "conversation_context": recent_chats,
            "status": "open"
        }

        # Insert into database
        await async_supabase_insert("opdesk_sakhi_escalations", escalation_data)
        logger.info(f"Successfully recorded escalation for user {user_id}")

    except Exception as e:
        logger.error(f"Failed to record escalation for user {user_id}: {e}")
