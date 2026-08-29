import logging
from fastapi import APIRouter, HTTPException
from modules.user_profile import get_user_profile
from modules.conversation import get_last_messages

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/escalation", tags=["escalation"])

@router.get("/patient/{user_id}")
async def get_patient_escalation_details(user_id: str):
    """
    Fetch patient demographics and their decrypted chat history.
    Used by the doctor dashboard to review escalated cases.
    """
    try:
        # 1. Fetch Patient Profile
        patient_profile = await get_user_profile(user_id)
        if not patient_profile:
            raise HTTPException(status_code=404, detail="Patient not found")

        # 2. Fetch Chat History (get_last_messages automatically handles decryption)
        # We increase the limit to give the doctor enough context
        chat_history = get_last_messages(user_id, limit=50)

        # 3. Format the response
        return {
            "patient": patient_profile,
            "chats": chat_history
        }

    except HTTPException as he:
        raise he
    except Exception as e:
        logger.error(f"Error fetching escalation details for user {user_id}: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal server error while fetching escalation details")
