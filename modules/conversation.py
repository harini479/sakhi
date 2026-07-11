# modules/conversation.py
import asyncio
from datetime import datetime
import uuid
import json
import logging

from supabase_client import async_supabase_insert, async_supabase_select
from app.utils.crypto import CryptoEngine


from modules.security import get_security_manager

async def _save_message(user_id: str, message: str, lang: str, message_type: str, chat_id: str | None = None):
    # Security: Apply Hybrid Masking
    sec_manager = get_security_manager()
    mask_async = getattr(sec_manager, "mask_hybrid_async", None)
    if asyncio.iscoroutinefunction(mask_async):
        masked_text = await mask_async(message, user_id)
    else:
        masked_text = sec_manager.mask_hybrid(message, user_id)

    payload = {
        "user_id": user_id,
        "message_text": masked_text,
        "message_type": message_type,
        "language": lang,
        "created_at": datetime.utcnow().isoformat(),
    }
    if chat_id:
        payload["chat_id"] = chat_id
    return await async_supabase_insert("sakhi_conversations_new", payload)


async def save_user_message(user_id: str, text: str, lang: str = "en"):
    return await _save_message(user_id, text, lang, "user")


async def save_sakhi_message(user_id: str, text: str, lang: str = "en"):
    chat_id = str(uuid.uuid4())
    return await _save_message(user_id, text, lang, "sakhi", chat_id=chat_id)


async def save_conversation(user_id: str, message: str, message_type: str, language: str):
    return await _save_message(user_id, message, language, message_type)


async def get_last_messages(user_id: str, limit: int = 5):
    """
    Fetch last N messages for a user ordered by created_at descending.
    Returns list of {"role": "user"|"sakhi", "content": "..."}.
    """
    rows = await async_supabase_select(
        "sakhi_conversations_new",
        select="user_id,message_text,message_type,language,created_at,chat_id",
        filters=f"user_id=eq.{user_id}",
        limit=50 # Grab more to sort
    )

    if not rows or not isinstance(rows, list):
        return []

    # Sort logic
    sorted_rows = sorted(rows, key=lambda r: r.get("created_at", ""), reverse=True)
    recent = sorted_rows[:limit]

    sec_manager = get_security_manager()
    
    history = []
    for r in reversed(recent):  # oldest to newest
        role = "user" if r.get("message_type") == "user" else "sakhi"
        masked_text = r.get("message_text", "") or ""
        
        # Restore same-user PII before prompt construction so placeholder tokens
        # never get reinforced back into the model context.
        unmask_async = getattr(sec_manager, "unmask_pii_async", None)
        if asyncio.iscoroutinefunction(unmask_async):
            context_text = await unmask_async(masked_text, user_id)
        else:
            context_text = sec_manager.unmask_pii(masked_text, user_id)
        context_text = sec_manager.unmask_medical_only(context_text)
        
        history.append({"role": role, "content": context_text})

    return history
