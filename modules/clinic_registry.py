# modules/clinic_registry.py
"""
Clinic Registry — Fetches clinic and doctor data from Supabase.
Used during onboarding (clinic selection) and context hydration.
"""
import logging
from typing import Optional

from supabase_client import async_supabase_select

logger = logging.getLogger(__name__)


async def get_all_clinics() -> list[dict]:
    """Fetch all active clinics for the onboarding selection list."""
    try:
        rows = await async_supabase_select(
            "clinics",
            select="id,name",
        )
        if rows and isinstance(rows, list):
            return rows
        return []
    except Exception as e:
        logger.error(f"Error fetching clinics: {e}")
        return []


async def get_clinic_by_id(clinic_id: str) -> Optional[dict]:
    """Fetch a single clinic by ID."""
    try:
        rows = await async_supabase_select(
            "clinics",
            select="*",
            filters=f"id=eq.{clinic_id}",
        )
        if rows and isinstance(rows, list) and rows:
            return rows[0]
        return None
    except Exception as e:
        logger.error(f"Error fetching clinic {clinic_id}: {e}")
        return None


async def get_doctors_for_clinic(clinic_id: str) -> list[dict]:
    """Fetch all active doctors for a given clinic."""
    try:
        rows = await async_supabase_select(
            "opdesk_sakhi_clinic_users",
            select="id,first_name,last_name,specialization,phone_number",
            filters=f"clinic_id=eq.{clinic_id}&role=eq.Doctor&is_active=eq.true",
        )
        if rows and isinstance(rows, list):
            # Format name and whatsapp_number for compatibility with existing code
            for row in rows:
                row["name"] = f"Dr. {row.get('first_name', '')} {row.get('last_name', '')}".strip()
                row["whatsapp_number"] = row.get("phone_number")
            return rows
        return []
    except Exception as e:
        logger.error(f"Error fetching doctors for clinic {clinic_id}: {e}")
        return []


async def get_doctor_by_id(doctor_id: str) -> Optional[dict]:
    """Fetch a single doctor by ID, including their whatsapp_number for escalations."""
    try:
        rows = await async_supabase_select(
            "opdesk_sakhi_clinic_users",
            select="*",
            filters=f"id=eq.{doctor_id}",
        )
        if rows and isinstance(rows, list) and rows:
            doc = rows[0]
            doc["name"] = f"Dr. {doc.get('first_name', '')} {doc.get('last_name', '')}".strip()
            doc["whatsapp_number"] = doc.get("phone_number")
            return doc
        return None
    except Exception as e:
        logger.error(f"Error fetching doctor {doctor_id}: {e}")
        return None
