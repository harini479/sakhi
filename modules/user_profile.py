# modules/user_profile.py
import logging
logger = logging.getLogger(__name__)
import re
from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

from supabase_client import (
    generate_user_id,
    async_supabase_insert,
    async_supabase_select,
    async_supabase_update,
)
from modules.security import blind_index_phone


def _normalize_phone(phone: str | None) -> str | None:
    """
    Strip non-digits, remove leading +91/91 for consistency, keep remaining digits.
    """
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    if len(digits) > 10 and digits.startswith("91"):
        digits = digits[2:]
    return digits or None


async def create_user(
    name: str,
    email: str,
    password: str,
    phone_number: str | None = None,
    role: str | None = "USER",
    preferred_language: str | None = None,
    relation: str | None = None,
):
    """
    Insert a user into the 'opdesk_sakhi_users' table and return the inserted row.
    """
    user_id = generate_user_id()

    norm_phone = _normalize_phone(phone_number)
    hashed_phone = blind_index_phone(norm_phone) if norm_phone else None

    data = {
        "user_id": user_id,
        "name": name,
        "email": email,
        "phone_number": hashed_phone,
        # Store bcrypt hash expected by Supabase schema and pwd_context.verify().
        "password_hash": pwd_context.hash(password),
        "role": role,
        "preferred_language": preferred_language,
        "relation_to_patient": relation,
    }

    inserted = await async_supabase_insert("opdesk_sakhi_users", data)
    if isinstance(inserted, list) and inserted:
        return inserted[0]
    if isinstance(inserted, dict):
        return inserted
    raise Exception("Unexpected response while creating user")


async def update_relation(user_id: str, relation: str):
    if not user_id:
        raise ValueError("user_id is required")
    if not relation:
        raise ValueError("relation is required")
    match = f"user_id=eq.{user_id}"
    return await async_supabase_update("opdesk_sakhi_users", match, {"relation_to_patient": relation})


async def update_preferred_language(user_id: str, preferred_language: str):
    if not user_id:
        raise ValueError("user_id is required")
    if not preferred_language:
        raise ValueError("preferred_language is required")
    match = f"user_id=eq.{user_id}"
    return await async_supabase_update("opdesk_sakhi_users", match, {"preferred_language": preferred_language})


async def get_user_profile(user_id: str):
    """
    Fetch complete user profile.
    """
    rows = await async_supabase_select("opdesk_sakhi_users", select="*", filters=f"user_id=eq.{user_id}")

    if not rows or not isinstance(rows, list):
        return None

    return rows[0]


async def get_user_by_phone(phone_number: str):
    """
    Fetch user by phone_number (or phone).
    """
    if not phone_number:
        return None
    norm = _normalize_phone(phone_number)
    if not norm:
        return None
    hashed_phone = blind_index_phone(norm)
    # try phone_number first
    rows = await async_supabase_select("opdesk_sakhi_users", select="*", filters=f"phone_number=eq.{hashed_phone}")
    if rows and isinstance(rows, list) and rows:
        return rows[0]
    return None


async def resolve_user_id_by_phone(phone_number: str) -> str | None:
    user = await get_user_by_phone(phone_number)
    if user:
        return user.get("user_id")
    return None


async def create_partial_user(phone_number: str):
    """
    Create a minimal user record with just phone number to start onboarding.
    """
    user_id = generate_user_id()
    norm_phone = _normalize_phone(phone_number)
    hashed_phone = blind_index_phone(norm_phone)
    
    data = {
        "user_id": user_id,
        "phone_number": hashed_phone,
        "role": "USER",
    }
    
    # insert
    inserted = await async_supabase_insert("opdesk_sakhi_users", data)



    if isinstance(inserted, list) and inserted:
        return inserted[0]
    if isinstance(inserted, dict):
        return inserted
    return data

async def update_user_profile(user_id: str, updates: dict):
    """
    Update specific fields in user profile.
    """
    if not user_id:
        raise ValueError("user_id is required")
    
    match = f"user_id=eq.{user_id}"
    return await async_supabase_update("opdesk_sakhi_users", match, updates)


async def get_user_context(user_id: str) -> dict:
    """Retrieve the chat state context from sakhi_chat_states table."""
    if not user_id:
        raise ValueError("user_id is required")
    try:
        rows = await async_supabase_select("opdesk_sakhi_chat_states", select="context", filters=f"user_id=eq.{user_id}")
        if rows and isinstance(rows, list) and len(rows) > 0:
            val = rows[0].get("context")
            if val is None:
                return {}
            return val
    except Exception as e:
        logger.error(f"Error fetching user context: {e}")
        return {}
    return {}


async def update_user_context(user_id: str, context: dict):
    """
    Update the context JSON column for the user in sakhi_chat_states table.
    MERGES the new context with the existing one by first fetching.
    """
    if not user_id:
        raise ValueError("user_id is required")

    # Check if exists
    rows = await async_supabase_select("opdesk_sakhi_chat_states", select="user_id", filters=f"user_id=eq.{user_id}")
    current_context = await get_user_context(user_id)
    current_context.update(context)
    
    match = f"user_id=eq.{user_id}"
    if rows and len(rows) > 0:
        return await async_supabase_update("opdesk_sakhi_chat_states", match, {"context": current_context})
    else:
        return await async_supabase_insert("opdesk_sakhi_chat_states", {"user_id": user_id, "context": current_context})



async def login_user(email: str, password: str):
    """
    Authenticate user by email and password.
    Returns user profile if credentials are valid, None otherwise.
    """
    if not email:
        raise ValueError("email is required")
    if not password:
        raise ValueError("password is required")
    
    # Fetch user by email
    rows = await async_supabase_select("opdesk_sakhi_users", select="*", filters=f"email=eq.{email}")
    
    if not rows or not isinstance(rows, list) or len(rows) == 0:
        return None
    
    user = rows[0]
    
    # Check password (support both bcrypt hashes and legacy plain-text values)
    stored_password_hash = user.get("password_hash")
    if not stored_password_hash:
        return None

    if stored_password_hash.startswith(("$2a$", "$2b$", "$2y$")):
        if not pwd_context.verify(password, stored_password_hash):
            return None
    else:
        if stored_password_hash.strip() != password:
            return None
        try:
            await async_supabase_update(
                "opdesk_sakhi_users",
                f"user_id=eq.{user['user_id']}",
                {"password_hash": pwd_context.hash(password)},
            )
        except Exception:
            pass
    
    # Authentication successful
    return user
