# modules/conversation.py
import asyncio
from datetime import datetime
import uuid
import json
import logging
<<<<<<< HEAD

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
=======
# Import Security Module - Ensure this module exists!
from modules.security import encrypt_message, decrypt_message
# Reverting to Main DB client
from supabase_client import supabase_insert, supabase_select 

logger = logging.getLogger(__name__)

# TABLE CONSTANTS
# We divert to a dedicated table for encrypted logs to avoid polluting legacy plaintext tables
ENCRYPTED_TABLE = "sakhi_encrypted_chats"

def _save_message(user_id: str, message: str, lang: str, message_type: str, chat_id: str | None = None):
    """
    Encrypts the message and stores only the ciphertext (+nonce) in the database.
    Retains 'user_id' and metadata for routing/history, but content is opaque.
    """
    if not message:
        print("DEBUG: _save_message called with empty message")
        return None

    print(f"DEBUG: Attempting to save message for user: {user_id}") # DEBUG TRACE

    try:
        # 1. Encrypt Content
        # Returns: single Base64 string (IV prepended)
        encrypted_payload_b64 = encrypt_message(user_id, message)
        
        # 2. Prepare DB Record
        record = {
            "user_id": user_id,
            "role": message_type,  # 'user' or 'sakhi'/'assistant'
            "message_content": encrypted_payload_b64, # Prepended IV + Ciphertext
            "nonce": "", # No longer used separately
            "language": lang,
            "created_at": datetime.utcnow().isoformat(),
        }
        
        if chat_id:
            record["chat_id"] = chat_id
            
        # 3. Insert into Secure Table
        res = supabase_insert(ENCRYPTED_TABLE, record)
        print(f"DEBUG: Successfully inserted record into {ENCRYPTED_TABLE}")
        return res
        
    except Exception as e:
        # LOGGING AND PRINTING for debug visibility
        error_msg = f"❌ CRITICAL DB ERROR in _save_message: {e}"
        print(error_msg) # Force output to console
        logger.error(error_msg)
        # We do NOT save plaintext fallback. We fail safe (log error, save nothing).
        # Re-raise exception so main.py knows it failed!
        raise e
>>>>>>> ec1691a89e5115c36cfda612bd476fa58758c617


async def save_user_message(user_id: str, text: str, lang: str = "en"):
    return await _save_message(user_id, text, lang, "user")


async def save_sakhi_message(user_id: str, text: str, lang: str = "en"):
    chat_id = str(uuid.uuid4())
<<<<<<< HEAD
    return await _save_message(user_id, text, lang, "sakhi", chat_id=chat_id)
=======
    # Standardize intent/role to match usage. 'sakhi' effectively means 'assistant'.
    return _save_message(user_id, text, lang, "sakhi", chat_id=chat_id)
>>>>>>> ec1691a89e5115c36cfda612bd476fa58758c617


async def save_conversation(user_id: str, message: str, message_type: str, language: str):
    return await _save_message(user_id, message, language, message_type)


async def get_last_messages(user_id: str, limit: int = 5):
    """
<<<<<<< HEAD
    Fetch last N messages for a user ordered by created_at descending.
    Returns list of {"role": "user"|"sakhi", "content": "..."}.
    """
    rows = await async_supabase_select(
        "sakhi_conversations_new",
        select="user_id,message_text,message_type,language,created_at,chat_id",
=======
    Fetch encrypted history, Decrypt per-message, and return Plaintext to the runtime.
    """
    # 1. Fetch Encrypted Rows
    rows = supabase_select(
        ENCRYPTED_TABLE,
        select="user_id, role, message_content, nonce, created_at", # Select columns explicitly
>>>>>>> ec1691a89e5115c36cfda612bd476fa58758c617
        filters=f"user_id=eq.{user_id}",
        limit=50, 
    )

    if not rows or not isinstance(rows, list):
        return []

    # 2. Sort & Decrypt
    # Sort by time Descending (newest first) -> take limit -> reverse back to Oldest-First
    sorted_rows = sorted(rows, key=lambda r: r.get("created_at", ""), reverse=True)
    recent = sorted_rows[:limit]

    sec_manager = get_security_manager()
    
    history = []
<<<<<<< HEAD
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
=======
    for r in reversed(recent):
        role = r.get("role")
        
        # Decrypt
        try:
            payload_b64 = r.get("message_content")
            plaintext = decrypt_message(user_id, payload_b64)
        except Exception as e:
            logger.error(f"Decryption error for msg {r.get('created_at')}: {e}")
            plaintext = "[Encrypted Content Unavailable]"

        history.append({"role": role, "content": plaintext})
>>>>>>> ec1691a89e5115c36cfda612bd476fa58758c617

    return history
