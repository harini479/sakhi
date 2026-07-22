import time
import os
from typing import Optional

TTL_SECONDS = int(os.getenv("HOSPITAL_WORKFLOW_SESSION_TTL_SECONDS", 1800))  # 30min

_sessions: dict = {}

def create_session(phone: str, workflow: str, place_id: str = None):
    _sessions[phone] = {
        "phone": phone,
        "workflow": workflow,          # "appointment" or "reschedule"
        "step": "START",
        "collectedData": {},
        "placeId": place_id,           # Stored for logging only (single-tenant testing)
        "regStep": None,               # None | "FIRST_NAME" | "LAST_NAME" | "DOB"
        "regData": {},                 # Temp storage for collected registration fields
        "expiresAt": time.time() + TTL_SECONDS
    }

def get_session(phone: str) -> Optional[dict]:
    session = _sessions.get(phone)
    if not session:
        return None
    if time.time() > session["expiresAt"]:
        del _sessions[phone]
        return None
    return session

def update_session(phone: str, **kwargs):
    session = _sessions.get(phone)
    if session:
        session.update(kwargs)
        session["expiresAt"] = time.time() + TTL_SECONDS  # Reset TTL on activity

def clear_session(phone: str):
    _sessions.pop(phone, None)

def has_active_session(phone: str) -> bool:
    return get_session(phone) is not None
