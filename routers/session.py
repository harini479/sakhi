# routers/session.py
import logging
from typing import Optional
from fastapi import APIRouter, HTTPException, Header, Query

from models.schemas import SessionCreateRequest, SessionContextUpdateRequest
from services.session_service import (
    create_session,
    get_session,
    update_session_context,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/session", tags=["session"])


def _extract_token(authorization: Optional[str] = None, token_param: Optional[str] = None) -> Optional[str]:
    if token_param:
        return token_param.strip()
    if authorization:
        parts = authorization.strip().split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1]
        return authorization.strip()
    return None


@router.post("")
async def api_create_session(req: SessionCreateRequest):
    """
    POST /api/v1/session
    Creates a new Buildathon MVP session tied to a contact email.
    """
    try:
        session = await create_session(
            email=req.email,
            language=req.language,
            selected_mode=req.selected_mode,
            consent=req.consent,
            treatment_context=req.treatment_context,
        )
        return session
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        logger.error(f"Error creating session: {e}")
        raise HTTPException(status_code=500, detail="Internal error creating session")


@router.get("")
async def api_get_session(
    authorization: Optional[str] = Header(None),
    session_token: Optional[str] = Query(None),
):
    """
    GET /api/v1/session
    Fetches the current session state and self-reported context without exposing private credentials.
    """
    token = _extract_token(authorization, session_token)
    if not token:
        raise HTTPException(status_code=401, detail="Session token required")

    session = await get_session(token)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found or expired")

    return {
        "session_token": session.get("session_token"),
        "masked_email": session.get("masked_email"),
        "selected_mode": session.get("selected_mode"),
        "effective_mode": session.get("effective_mode"),
        "language": session.get("language"),
        "consent": session.get("consent"),
        "treatment_context": session.get("treatment_context", {}),
        "provenance": session.get("provenance", "self_reported"),
        "created_at": session.get("created_at"),
    }


@router.patch("/context")
async def api_update_session_context(
    req: SessionContextUpdateRequest,
    authorization: Optional[str] = Header(None),
):
    """
    PATCH /api/v1/session/context
    Updates or clears the voluntary self-reported treatment context.
    """
    token = _extract_token(authorization, req.session_token)
    if not token:
        raise HTTPException(status_code=401, detail="Session token required")

    try:
        updated = await update_session_context(
            session_token=token,
            treatment_context=req.treatment_context,
            consent=req.consent,
        )
        return updated
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))
    except Exception as e:
        logger.error(f"Error updating context: {e}")
        raise HTTPException(status_code=500, detail="Internal error updating context")

