import os
import httpx
import logging

logger = logging.getLogger(__name__)

HOSPITAL_BACKEND_URL = os.getenv("HOSPITAL_BACKEND_URL", "http://localhost:3005")
SECRET = os.getenv("HOSPITAL_BACKEND_INTERNAL_SECRET", "")

HEADERS = {"X-Internal-Secret": SECRET, "Content-Type": "application/json"}

async def run_workflow_step(phone: str, workflow: str, step: str, collected_data: dict, user_input: str) -> dict:
    """Drives one step of the appointment/reschedule workflow."""
    endpoint = f"{HOSPITAL_BACKEND_URL}/api/workflows/{workflow}"
    payload = {
        "phone": phone,
        "step": step,
        "collectedData": collected_data,
        "payloadText": user_input,
        "messageText": user_input,
        "language": "EN"          # Testing: English only
    }
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            resp = await client.post(endpoint, json=payload, headers=HEADERS)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.error(f"Error in run_workflow_step: {e}")
            raise

async def register_patient(phone: str, first_name: str, last_name: str = None, dob: str = None) -> dict:
    """Self-registers a patient via WhatsApp before first booking."""
    endpoint = f"{HOSPITAL_BACKEND_URL}/api/workflows/register"
    payload = {
        "phone": phone,
        "firstName": first_name,
        "lastName": last_name,
        "dateOfBirth": dob
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            resp = await client.post(endpoint, json=payload, headers=HEADERS)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.error(f"Error in register_patient: {e}")
            raise

async def check_patient_exists(phone: str) -> bool:
    """Returns True if this phone is already registered as a patient."""
    endpoint = f"{HOSPITAL_BACKEND_URL}/api/workflows/preferences/{phone}"
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            resp = await client.get(endpoint, headers=HEADERS)
            if resp.status_code == 404:
                return False
            data = resp.json()
            # If preferredLanguage comes back, patient record exists. 
            # The backend returns 200 OK with preferredLanguage: None if patient is not found.
            return data.get("preferredLanguage") is not None or "patientId" in data or data.get("exists") is True
        except Exception as e:
            logger.error(f"Error in check_patient_exists: {e}")
            return False
