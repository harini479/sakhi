# modules/clinic_patient.py
"""
Clinic Patient — Manages patient ↔ clinic ↔ doctor relationships
and loads clinical context (department, treatment stage).
"""
import logging
from typing import Optional
import uuid

from supabase_client import (
    async_supabase_select,
    async_supabase_insert,
)

logger = logging.getLogger(__name__)


async def _get_short_phone(user_id: str) -> Optional[str]:
    from modules.user_profile import get_user_profile
    user = await get_user_profile(user_id)
    if not user or not user.get("phone_number"):
        return None
    phone = user["phone_number"].replace("+", "").strip()
    return phone[-10:] if len(phone) >= 10 else phone


async def get_patient_clinics(user_id: str) -> list[dict]:
    """
    Returns all clinic associations for a user from sakhi_clinic_patients.
    """
    try:
        short_phone = await _get_short_phone(user_id)
        if not short_phone:
            return []

        rows = await async_supabase_select(
            "opdesk_sakhi_clinic_patients",
            select="id,clinic_id,assigned_doctor_id,status,clinics(name)",
            filters=f"mobile=like.*{short_phone}*&status=eq.Active",
        )
        if rows and isinstance(rows, list):
            for r in rows:
                r["doctor_id"] = r.get("assigned_doctor_id")
                # Map clinics object
                r["sakhi_clinics"] = r.get("clinics")
            return rows
        return []
    except Exception as e:
        logger.error(f"Error fetching patient clinics for {user_id}: {e}")
        return []


async def get_patient_doctor(user_id: str, clinic_id: str) -> Optional[dict]:
    """
    Returns the assigned doctor for a patient at a specific clinic.
    Joins with sakhi_clinic_users to get doctor details.
    """
    try:
        short_phone = await _get_short_phone(user_id)
        if not short_phone:
            return None

        rows = await async_supabase_select(
            "opdesk_sakhi_clinic_patients",
            select="assigned_doctor_id,opdesk_sakhi_clinic_users!assigned_doctor_id(id,first_name,last_name,specialization,phone_number)",
            filters=f"mobile=like.*{short_phone}*&clinic_id=eq.{clinic_id}&status=eq.Active",
        )
        if rows and isinstance(rows, list) and rows:
            patient_record = rows[0]
            doctor_info = patient_record.get("opdesk_sakhi_clinic_users")
            if doctor_info:
                doc = doctor_info
                doc["name"] = f"Dr. {doc.get('first_name', '')} {doc.get('last_name', '')}".strip()
                doc["whatsapp_number"] = doc.get("phone_number")
                return doc
            return {"id": patient_record.get("assigned_doctor_id")}
        return None
    except Exception as e:
        logger.error(f"Error fetching doctor for user {user_id} at clinic {clinic_id}: {e}")
        return None


async def get_clinic_patient_id(user_id: str, clinic_id: str) -> Optional[str]:
    """Get the sakhi_clinic_patients.id for a user at a clinic."""
    try:
        short_phone = await _get_short_phone(user_id)
        if not short_phone:
            return None

        rows = await async_supabase_select(
            "opdesk_sakhi_clinic_patients",
            select="id",
            filters=f"mobile=like.*{short_phone}*&clinic_id=eq.{clinic_id}&status=eq.Active",
        )
        if rows and isinstance(rows, list) and rows:
            return rows[0].get("id")
        return None
    except Exception as e:
        logger.error(f"Error fetching clinic patient id: {e}")
        return None


async def register_patient_to_clinic(
    user_id: str, clinic_id: str, doctor_id: Optional[str] = None
) -> Optional[dict]:
    """
    Creates a row in sakhi_clinic_patients linking a user to a clinic.
    """
    try:
        from modules.user_profile import get_user_profile
        user = await get_user_profile(user_id)
        phone = user.get("phone_number", "")
        name = user.get("name", "WhatsApp User")
        
        data = {
            "uhid": f"WA-{str(uuid.uuid4())[:8].upper()}",
            "name": name,
            "mobile": phone[-10:] if len(phone) >= 10 else phone,
            "clinic_id": clinic_id,
            "status": "Active"
        }
        if doctor_id:
            data["assigned_doctor_id"] = doctor_id

        inserted = await async_supabase_insert("opdesk_sakhi_clinic_patients", data)
        if isinstance(inserted, list) and inserted:
            return inserted[0]
        if isinstance(inserted, dict):
            return inserted
        return data
    except Exception as e:
        logger.error(f"Error registering patient to clinic: {e}")
        return None


async def get_patient_context(user_id: str, clinic_id: str) -> dict:
    """
    Fetches the patient's recent history from the timeline view,
    extracts the current treatment stage, and gets the department from the assigned doctor.
    """
    try:
        patient_id = await get_clinic_patient_id(user_id, clinic_id)
        if not patient_id:
            return {}

        # Fetch recent timeline events (last 5)
        timeline_rows = await async_supabase_select(
            "opdesk_sakhi_clinic_patient_timeline_view",
            select="event_date,event_type,title,description",
            filters=f"patient_id=eq.{patient_id}&clinic_id=eq.{clinic_id}&order=event_date.desc",
            limit=5,
        )

        treatment_stage = "Initial Assessment"
        notes_lines = []
        
        if timeline_rows and isinstance(timeline_rows, list):
            # Find the most recent TREATMENT event for the stage
            for row in timeline_rows:
                if row.get("event_type") == "TREATMENT" and treatment_stage == "Initial Assessment":
                    treatment_stage = row.get("title", "Initial Assessment")
                
                # Build the notes block
                date_str = row.get("event_date", "")[:10]  # Just YYYY-MM-DD
                ev_type = row.get("event_type", "")
                title = row.get("title", "")
                desc = row.get("description", "")
                notes_lines.append(f"[{date_str}] {ev_type} - {title}: {desc}")

        notes = "\n".join(notes_lines)

        # Get department from the assigned doctor
        department = "General"
        doctor_info = await get_patient_doctor(user_id, clinic_id)
        if doctor_info:
            department = doctor_info.get("specialization", "General")

        return {
            "department": department,
            "treatment_stage": treatment_stage,
            "notes": notes,
        }
    except Exception as e:
        logger.error(f"Error fetching patient context: {e}")
        return {}
