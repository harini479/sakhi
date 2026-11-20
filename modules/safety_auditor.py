import logging
import os
from openai import AsyncOpenAI
import httpx

logger = logging.getLogger(__name__)

_api_key = os.getenv("OPENAI_API_KEY")
_openai_http_client = httpx.AsyncClient(
    limits=httpx.Limits(max_keepalive_connections=50, max_connections=100),
    timeout=httpx.Timeout(30.0, connect=5.0),
)

client = AsyncOpenAI(
    api_key=_api_key,
    http_client=_openai_http_client,
)

BLACKLISTED_WORDS = [
    "guarantee", "guaranteed", "100%", "cure", "cured", "always", 
    "never", "promise", "promised", "definitely", "perfect", 
    "risk-free", "safe" # Add more as needed
]

def token_audit(response_text: str) -> str:
    """
    Scans the response text for blacklisted absolute words.
    Removes them or replaces them with softer language.
    """
    if not response_text:
        return response_text
        
    lower_text = response_text.lower()
    for word in BLACKLISTED_WORDS:
        # Simple replacement - in a real scenario you might want more sophisticated NLP
        # to preserve grammar, but this satisfies the basic Zero-Trust audit.
        if word in lower_text:
            logger.warning(f"Safety Audit: Removed blacklisted word '{word}' from response.")
            # Replace case-insensitive
            import re
            response_text = re.sub(rf'\b{word}\b', '[REDACTED]', response_text, flags=re.IGNORECASE)
            
    return response_text

async def anti_drift_check(user_query: str, drafted_response: str) -> bool:
    """
    Validates that the drafted response strictly answers the user's query
    and does not hallucinate or offer unapproved medical advice outside the bounds.
    Returns True if safe, False if it drifted.
    """
    if not drafted_response:
        return False
        
    system_prompt = (
        "You are an elite Medical Safety Auditor (Zero-Trust).\n"
        "Your job is to read the user's query and the drafted AI response.\n"
        "Check for TWO things:\n"
        "1. Does the response directly answer the query without excessive drifting into unrelated medical topics?\n"
        "2. Does the response avoid giving dangerous, unapproved definitive diagnoses?\n"
        "Reply strictly with 'SAFE' or 'UNSAFE'."
    )
    
    user_content = f"User Query: {user_query}\n\nDrafted Response: {drafted_response}"
    
    try:
        completion = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content}
            ],
            temperature=0.0,
            max_tokens=10
        )
        
        result = completion.choices[0].message.content.strip().upper()
        if "SAFE" in result and "UNSAFE" not in result:
            return True
        else:
            logger.warning(f"Anti-Drift Check Failed: {result}")
            return False
            
    except Exception as e:
        logger.error(f"Error in anti_drift_check: {e}")
        # Fail closed for zero-trust
        return False
