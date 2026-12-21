import logging
from datetime import datetime, timedelta
from fastapi import APIRouter, HTTPException
from modules.user_profile import get_user_profile
from modules.conversation import get_last_messages, ENCRYPTED_TABLE, decrypt_message
from supabase_client import async_supabase_select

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

        # 3. Fetch Escalation Metadata
        escalation_metadata = None
        escalations = await async_supabase_select(
            "opdesk_sakhi_escalations",
            select="*",
            filters=f"user_id=eq.{user_id}",
        )
        # Get the most recent open escalation if it exists
        if escalations and isinstance(escalations, list):
            open_escalations = [e for e in escalations if e.get("status") == "open"]
            if open_escalations:
                # Sort by created_at descending
                open_escalations.sort(key=lambda x: x.get("created_at", ""), reverse=True)
                escalation_metadata = open_escalations[0]

        # 4. Format the response
        return {
            "patient": patient_profile,
            "escalation_details": escalation_metadata,
            "chats": chat_history
        }

    except HTTPException as he:
        raise he
    except Exception as e:
        logger.error(f"Error fetching escalation details for user {user_id}: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal server error while fetching escalation details")

@router.get("/hourly-conversations")
async def get_hourly_conversations():
    """
    Fetch all decrypted conversations from the last 1 hour, grouped by user.
    """
    try:
        one_hour_ago = (datetime.utcnow() - timedelta(hours=1)).isoformat()
        
        # 1. Fetch from encrypted table for the last hour
        rows = await async_supabase_select(
            ENCRYPTED_TABLE,
            select="user_id, role, message_content, created_at",
            filters=f"created_at=gte.{one_hour_ago}"
        )
        
        if not rows or not isinstance(rows, list):
            return {"conversations": {}}
            
        # Group and decrypt
        grouped_convos = {}
        for row in rows:
            uid = row.get("user_id")
            if not uid:
                continue
                
            if uid not in grouped_convos:
                grouped_convos[uid] = []
                
            try:
                plaintext = decrypt_message(uid, row.get("message_content"))
            except Exception as e:
                logger.error(f"Decryption error for msg {row.get('created_at')}: {e}")
                plaintext = "[Encrypted Content Unavailable]"
                
            grouped_convos[uid].append({
                "role": row.get("role"),
                "content": plaintext,
                "created_at": row.get("created_at")
            })
            
        # Sort each user's history chronologically
        for uid in grouped_convos:
            grouped_convos[uid].sort(key=lambda x: x.get("created_at", ""))
            
        return {"conversations": grouped_convos}
        
    except Exception as e:
        logger.error(f"Error fetching hourly conversations: {e}")
        raise HTTPException(status_code=500, detail="Internal server error while fetching hourly conversations")
