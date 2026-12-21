# services/session_service.py
import os
import re
import uuid
import logging
from datetime import datetime
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)

# Fast in-memory cache for active sessions (token -> session_data)
_ACTIVE_SESSIONS: Dict[str, Dict[str, Any]] = {}

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")


def validate_email(email: str) -> bool:
    if not email or not isinstance(email, str):
        return False
    return bool(EMAIL_REGEX.match(email.strip()))


def mask_email(email: str) -> str:
    if not email or "@" not in email:
        return "hidden@email.com"
    parts = email.split("@", 1)
    name = parts[0]
    domain = parts[1]
    if len(name) <= 2:
        masked_name = name[0] + "***"
    else:
        masked_name = name[0] + "***" + name[-1]
    return f"{masked_name}@{domain}"


def normalize_mode(mode_str: str) -> str:
    cleaned = (mode_str or "").strip().lower().replace("-", "_")
    if "post" in cleaned:
        return "post_care_self_reported"
    return "pre_care"


def create_session(
    email: str,
    language: str = "en",
    selected_mode: str = "pre_care",
    consent: bool = True,
    treatment_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Creates a new Buildathon MVP session tied to a contact email.
    Notice: Email is stored securely as a contact identifier and NOT as hospital verification.
    """
    cleaned_email = email.strip()
    if not validate_email(cleaned_email):
        raise ValueError("Invalid email format. Please provide a valid email address.")

    session_token = f"sk_sess_{uuid.uuid4().hex}"
    effective_mode = normalize_mode(selected_mode)
    
    ctx = treatment_context or {}
    ctx["provenance"] = "self_reported"

    session_data = {
        "session_token": session_token,
        "email": cleaned_email,
        "masked_email": mask_email(cleaned_email),
        "language": language.lower() if language else "en",
        "selected_mode": selected_mode,
        "effective_mode": effective_mode,
        "consent": bool(consent),
        "treatment_context": ctx,
        "provenance": "self_reported",
        "created_at": datetime.utcnow().isoformat(),
        "is_active": True,
    }

    # Store in memory cache for low-latency retrieval (<0.1ms)
    _ACTIVE_SESSIONS[session_token] = session_data

    return {
        "session_token": session_token,
        "masked_email": session_data["masked_email"],
        "selected_mode": selected_mode,
        "effective_mode": effective_mode,
        "language": session_data["language"],
        "consent": session_data["consent"],
        "treatment_context": ctx,
        "provenance": "self_reported",
        "created_at": session_data["created_at"],
    }


def get_session(session_token: str) -> Optional[Dict[str, Any]]:
    """Retrieve session data by session token."""
    if not session_token:
        return None
    return _ACTIVE_SESSIONS.get(session_token)


def update_session_context(
    session_token: str,
    treatment_context: Dict[str, Any],
    consent: bool = True,
) -> Dict[str, Any]:
    """Updates self-reported treatment context for an existing session."""
    session = get_session(session_token)
    if not session:
        raise ValueError("Session not found or expired.")

    updated_ctx = session.get("treatment_context") or {}
    updated_ctx.update(treatment_context or {})
    updated_ctx["provenance"] = "self_reported"

    session["treatment_context"] = updated_ctx
    session["consent"] = consent
    session["effective_mode"] = "post_care_self_reported"
    _ACTIVE_SESSIONS[session_token] = session

    return {
        "status": "updated",
        "session_token": session_token,
        "effective_mode": "post_care_self_reported",
        "treatment_context": updated_ctx,
        "provenance": "self_reported",
    }
